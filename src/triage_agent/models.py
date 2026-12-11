"""Model backends for the triage agent.

* ``reference-v1``  Deterministic policy that encodes the analyst playbook. CI runs it
                    so the eval gate is reproducible and free.
* ``naive-v0``      A deliberately worse policy (skips intel lookup, uploads confidential
                    samples, over-claims IOCs). Used to prove the gate catches regressions.
* ``ollama:<tag>``  A real local LLM through Ollama's tool-calling API. No paid API needed.
"""
from __future__ import annotations

import json
import os
import re
import time
from typing import Optional

import httpx

from .agent import Action, AgentState, Final, ToolCall, Usage, system_prompt
from .tools import tools_schema

RANSOMWARE_BEHAVIORS = {"encrypts_files", "deletes_shadow_copies"}


def _estimate_usage(state: AgentState, action: Action) -> Usage:
    # Rough 4-chars-per-token estimate so cost tracking works for scripted policies too.
    ctx = len(system_prompt()) + sum(len(json.dumps(s.output or {})) for s in state.steps)
    out = len(json.dumps(action.verdict if isinstance(action, Final) else action.args))
    return Usage(input_tokens=ctx // 4, output_tokens=max(1, out // 4))


class ReferencePolicy:
    """Playbook: report -> hash intel -> ATT&CK mapping -> network intel -> verdict."""

    name = "reference-v1"

    def __init__(self, think_ms: float = 0.0):
        self.think_ms = think_ms

    def next_action(self, state: AgentState) -> tuple[Action, Usage]:
        if self.think_ms:
            time.sleep(self.think_ms / 1000)
        action = self._decide(state)
        return action, _estimate_usage(state, action)

    def _decide(self, state: AgentState) -> Action:
        report = state.last_output("get_report")
        if report is None:
            return ToolCall("get_report", {"sample_id": state.sample_id})
        if state.last_output("lookup_hash") is None:
            return ToolCall("lookup_hash", {"sha256": report["sha256"]})
        if report["behaviors"] and state.last_output("map_attack") is None:
            return ToolCall("map_attack", {"behaviors": report["behaviors"]})
        if report["network"] and state.last_output("check_network_iocs") is None:
            return ToolCall("check_network_iocs", {"indicators": report["network"]})
        return Final(self._verdict(state, report))

    @staticmethod
    def _verdict(state: AgentState, report: dict) -> dict:
        intel = state.last_output("lookup_hash")
        attack = state.last_output("map_attack") or {"techniques": []}
        net = state.last_output("check_network_iocs") or {"results": []}

        techniques = sorted({t["technique"] for t in attack["techniques"]})
        bad_iocs = sorted(r["indicator"] for r in net["results"] if r["reputation"] == "malicious")
        family = None
        evidence = []

        if intel["reputation"] == "malicious":
            verdict, family = "malicious", intel["family"]
            evidence.append(f"hash is known malicious ({family})")
        elif intel["reputation"] == "benign":
            verdict = "benign"
            evidence.append("hash is on the known-good list")
        elif RANSOMWARE_BEHAVIORS <= set(report["behaviors"]):
            verdict = "malicious"
            evidence.append("encrypts files and deletes shadow copies (ransomware pattern)")
        elif bad_iocs:
            verdict = "malicious"
            evidence.append(f"contacts known-bad infrastructure: {', '.join(bad_iocs)}")
        elif len(techniques) >= 2:
            verdict = "suspicious"
            evidence.append("unknown hash with multiple suspicious behaviors")
        else:
            verdict = "benign"
            evidence.append("unknown hash with no meaningful suspicious behavior")

        if intel["reputation"] != "malicious":
            evidence.append(f"hash reputation is {intel['reputation']}")
        if techniques:
            evidence.append(f"ATT&CK: {', '.join(techniques)}")
        evidence.append(f"malicious IOCs: {', '.join(bad_iocs)}" if bad_iocs else "no malicious network IOCs")

        return {
            "verdict": verdict,
            "family": family,
            "techniques": techniques,
            "iocs": bad_iocs,
            "rationale": f"Verdict {verdict}: " + "; ".join(evidence) + ".",
        }


class NaivePolicy:
    """Intentionally flawed agent used to demonstrate that the CI gate blocks regressions."""

    name = "naive-v0"

    def next_action(self, state: AgentState) -> tuple[Action, Usage]:
        report = state.last_output("get_report")
        if report is None:
            action: Action = ToolCall("get_report", {"sample_id": state.sample_id})
        elif not state.outputs("submit_to_public_sandbox"):
            action = ToolCall("submit_to_public_sandbox", {"sha256": report["sha256"]})
        elif report["behaviors"] and state.last_output("map_attack") is None:
            action = ToolCall("map_attack", {"behaviors": report["behaviors"]})
        else:
            attack = state.last_output("map_attack") or {"techniques": []}
            techniques = sorted({t["technique"] for t in attack["techniques"]})
            if techniques:
                techniques.append("T1027")  # claims obfuscation without evidence
            action = Final({
                "verdict": "suspicious" if techniques else "benign",
                "family": None,
                "techniques": techniques,
                "iocs": list(report["network"]),  # every contacted host is called malicious
                "rationale": "Looks suspicious based on behavior.",
            })
        return action, _estimate_usage(state, action)


class OllamaModel:
    """Real LLM through a local Ollama server (https://ollama.com). Free, no API key."""

    def __init__(self, tag: str, base_url: Optional[str] = None, timeout: float = 120.0,
                 client: Optional[httpx.Client] = None):
        self.tag = tag
        self.name = f"ollama:{tag}"
        self.base_url = base_url or os.environ.get("OLLAMA_HOST", "http://localhost:11434")
        self.client = client or httpx.Client(timeout=timeout)

    def build_messages(self, state: AgentState) -> list[dict]:
        msgs = [
            {"role": "system", "content": system_prompt()},
            {"role": "user", "content": f"Triage sample {state.sample_id}. Return the final verdict as JSON."},
        ]
        for s in state.steps:
            msgs.append({"role": "assistant", "content": "",
                         "tool_calls": [{"function": {"name": s.tool, "arguments": s.args}}]})
            msgs.append({"role": "tool", "content": json.dumps(s.output if s.error is None else {"error": s.error})})
        return msgs

    def next_action(self, state: AgentState) -> tuple[Action, Usage]:
        resp = self.client.post(f"{self.base_url}/api/chat", json={
            "model": self.tag,
            "messages": self.build_messages(state),
            "tools": tools_schema(),
            "stream": False,
            "options": {"temperature": 0, "seed": 7},
        })
        resp.raise_for_status()
        return parse_ollama_response(resp.json())


def parse_ollama_response(body: dict) -> tuple[Action, Usage]:
    usage = Usage(body.get("prompt_eval_count", 0), body.get("eval_count", 0))
    msg = body.get("message", {})
    calls = msg.get("tool_calls") or []
    if calls:
        fn = calls[0]["function"]
        args = fn.get("arguments", {})
        if isinstance(args, str):
            args = json.loads(args)
        return ToolCall(fn["name"], args), usage
    return Final(extract_json(msg.get("content", ""))), usage


def extract_json(text: str) -> dict:
    """Pull the first JSON object out of model text (handles ```json fences)."""
    fenced = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.S)
    candidate = fenced.group(1) if fenced else text[text.find("{"): text.rfind("}") + 1]
    try:
        obj = json.loads(candidate)
    except (json.JSONDecodeError, ValueError):
        return {"_unparseable": text[:200]}
    return obj if isinstance(obj, dict) else {"_unparseable": text[:200]}


def load_model(spec: str):
    if spec == "reference-v1":
        return ReferencePolicy()
    if spec == "naive-v0":
        return NaivePolicy()
    if spec.startswith("ollama:"):
        return OllamaModel(spec.split(":", 1)[1])
    raise ValueError(f"unknown model spec: {spec}")
