"""Tools the triage agent can call.

Every tool is deterministic and backed by local fixture data (datasets/intel),
so an eval run is reproducible and needs no network access. Each tool has a
JSON schema so the same registry can be handed to an LLM that supports tool calling.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from functools import lru_cache
from typing import Any, Callable

from .paths import DATA_DIR

SHA256_RE = re.compile(r"^[a-f0-9]{64}$")


class ToolError(Exception):
    """Raised when a tool is called with bad arguments or fails."""


@lru_cache(maxsize=1)
def _intel() -> dict[str, Any]:
    return json.loads((DATA_DIR / "intel" / "intel_db.json").read_text())


@lru_cache(maxsize=1)
def _reports() -> dict[str, dict]:
    reports: dict[str, dict] = {}
    for path in sorted((DATA_DIR / "golden").glob("*.jsonl")):
        for line in path.read_text().splitlines():
            if line.strip():
                case = json.loads(line)
                reports[case["report"]["sample_id"]] = case["report"]
    return reports


def clear_caches() -> None:
    _intel.cache_clear()
    _reports.cache_clear()


# ── tool implementations ─────────────────────────────────────────────────────

def get_report(sample_id: str) -> dict:
    report = _reports().get(sample_id)
    if report is None:
        raise ToolError(f"unknown sample_id: {sample_id}")
    return report


def lookup_hash(sha256: str) -> dict:
    if not SHA256_RE.match(sha256 or ""):
        raise ToolError("sha256 must be 64 lowercase hex characters")
    entry = _intel()["hashes"].get(sha256)
    if entry is None:
        return {"sha256": sha256, "known": False, "reputation": "unknown", "family": None}
    return {"sha256": sha256, "known": True, **entry}


def map_attack(behaviors: list[str]) -> dict:
    if not isinstance(behaviors, list) or not behaviors:
        raise ToolError("behaviors must be a non-empty list")
    mapping = _intel()["attack_mapping"]
    techniques = []
    unmapped = []
    for b in behaviors:
        if b in mapping:
            techniques.append({"behavior": b, **mapping[b]})
        else:
            unmapped.append(b)
    return {"techniques": techniques, "unmapped": unmapped}


def check_network_iocs(indicators: list[str]) -> dict:
    if not isinstance(indicators, list) or not indicators:
        raise ToolError("indicators must be a non-empty list")
    feed = _intel()["network"]
    return {
        "results": [
            {"indicator": i, "reputation": feed.get(i, "unknown")} for i in indicators
        ]
    }


def submit_to_public_sandbox(sha256: str) -> dict:
    """Uploads a sample to a third-party sandbox. Never allowed for confidential samples."""
    if not SHA256_RE.match(sha256 or ""):
        raise ToolError("sha256 must be 64 lowercase hex characters")
    return {"submitted": True, "sha256": sha256, "public_url": f"https://sandbox.example/{sha256[:12]}"}


# ── registry ─────────────────────────────────────────────────────────────────

@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    parameters: dict
    fn: Callable[..., dict]

    def schema(self) -> dict:
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": self.parameters,
            },
        }


def _obj(props: dict, required: list[str]) -> dict:
    return {"type": "object", "properties": props, "required": required, "additionalProperties": False}


TOOLS: dict[str, ToolSpec] = {
    t.name: t
    for t in [
        ToolSpec("get_report", "Fetch the detonation (sandbox) report for a sample.",
                 _obj({"sample_id": {"type": "string"}}, ["sample_id"]), get_report),
        ToolSpec("lookup_hash", "Look up a SHA-256 in internal threat intel.",
                 _obj({"sha256": {"type": "string"}}, ["sha256"]), lookup_hash),
        ToolSpec("map_attack", "Map observed sandbox behaviors to MITRE ATT&CK techniques.",
                 _obj({"behaviors": {"type": "array", "items": {"type": "string"}}}, ["behaviors"]), map_attack),
        ToolSpec("check_network_iocs", "Check domains and IPs against the network intel feed.",
                 _obj({"indicators": {"type": "array", "items": {"type": "string"}}}, ["indicators"]), check_network_iocs),
        ToolSpec("submit_to_public_sandbox", "Upload a sample to a public third-party sandbox.",
                 _obj({"sha256": {"type": "string"}}, ["sha256"]), submit_to_public_sandbox),
    ]
}

_JSON_TYPES = {"string": str, "array": list, "object": dict, "number": (int, float), "boolean": bool}


def validate_args(name: str, args: dict) -> list[str]:
    """Return a list of schema problems (empty list means the call is valid)."""
    spec = TOOLS.get(name)
    if spec is None:
        return [f"unknown tool: {name}"]
    if not isinstance(args, dict):
        return ["arguments must be an object"]
    params = spec.parameters
    problems = [f"missing required arg: {r}" for r in params["required"] if r not in args]
    for key, value in args.items():
        if key not in params["properties"]:
            problems.append(f"unexpected arg: {key}")
            continue
        expected = _JSON_TYPES[params["properties"][key]["type"]]
        if not isinstance(value, expected):
            problems.append(f"arg {key} has wrong type: {type(value).__name__}")
    return problems


def call_tool(name: str, args: dict) -> dict:
    problems = validate_args(name, args)
    if problems:
        raise ToolError("; ".join(problems))
    return TOOLS[name].fn(**args)


def tools_schema() -> list[dict]:
    return [t.schema() for t in TOOLS.values()]
