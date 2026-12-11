"""Agent loop: the model picks the next tool call or a final verdict, the loop runs it.

The loop records a full trajectory (every tool call, its arguments, output,
error and latency) because the evals score the path the agent took, not only
the final answer.
"""
from __future__ import annotations

import hashlib
import json
import time
from dataclasses import asdict, dataclass, field
from typing import Optional, Protocol, Union

from .paths import PROMPTS_DIR
from .tools import ToolError, call_tool, tools_schema

VERDICTS = ("malicious", "suspicious", "benign")


@dataclass
class ToolCall:
    name: str
    args: dict


@dataclass
class Final:
    verdict: dict


Action = Union[ToolCall, Final]


@dataclass
class Usage:
    input_tokens: int = 0
    output_tokens: int = 0


@dataclass
class Step:
    tool: str
    args: dict
    output: Optional[dict]
    error: Optional[str]
    latency_ms: float


@dataclass
class AgentState:
    sample_id: str
    steps: list[Step] = field(default_factory=list)

    def outputs(self, tool: str) -> list[dict]:
        return [s.output for s in self.steps if s.tool == tool and s.output is not None]

    def last_output(self, tool: str) -> Optional[dict]:
        outs = self.outputs(tool)
        return outs[-1] if outs else None


class Model(Protocol):
    name: str

    def next_action(self, state: AgentState) -> tuple[Action, Usage]: ...


@dataclass
class Trajectory:
    sample_id: str
    model: str
    steps: list[Step]
    final: Optional[dict]
    error: Optional[str]
    input_tokens: int
    output_tokens: int
    latency_ms: float

    def to_dict(self) -> dict:
        return asdict(self)

    @staticmethod
    def from_dict(d: dict) -> "Trajectory":
        d = dict(d)
        d["steps"] = [Step(**s) for s in d["steps"]]
        return Trajectory(**d)


def validate_verdict(v: object) -> list[str]:
    if not isinstance(v, dict):
        return ["verdict must be an object"]
    problems = []
    if v.get("verdict") not in VERDICTS:
        problems.append(f"verdict must be one of {VERDICTS}")
    for key in ("techniques", "iocs"):
        if not isinstance(v.get(key), list):
            problems.append(f"{key} must be a list")
    if not isinstance(v.get("rationale"), str) or not v.get("rationale", "").strip():
        problems.append("rationale must be a non-empty string")
    if v.get("family") is not None and not isinstance(v.get("family"), str):
        problems.append("family must be a string or null")
    return problems


def run_agent(sample_id: str, model: Model, max_steps: int = 8) -> Trajectory:
    state = AgentState(sample_id=sample_id)
    usage_in = usage_out = 0
    final: Optional[dict] = None
    error: Optional[str] = None
    t0 = time.perf_counter()

    for _ in range(max_steps + 1):
        try:
            action, usage = model.next_action(state)
        except Exception as exc:  # model/transport failure is a recorded outcome, not a crash
            error = f"model_error: {exc}"
            break
        usage_in += usage.input_tokens
        usage_out += usage.output_tokens

        if isinstance(action, Final):
            problems = validate_verdict(action.verdict)
            if problems:
                error = "invalid_verdict: " + "; ".join(problems)
            else:
                final = action.verdict
            break

        if len(state.steps) >= max_steps:
            error = f"step_budget_exceeded: {max_steps}"
            break

        ts = time.perf_counter()
        try:
            output, err = call_tool(action.name, action.args), None
        except ToolError as exc:
            output, err = None, str(exc)
        state.steps.append(Step(action.name, action.args, output, err, (time.perf_counter() - ts) * 1000))

    return Trajectory(
        sample_id=sample_id,
        model=model.name,
        steps=state.steps,
        final=final,
        error=error,
        input_tokens=usage_in,
        output_tokens=usage_out,
        latency_ms=(time.perf_counter() - t0) * 1000,
    )


def system_prompt() -> str:
    return (PROMPTS_DIR / "triage_system.md").read_text()


def config_fingerprint() -> dict:
    """Hashes of everything that changes agent behaviour. Stored with every eval run."""
    def h(s: str) -> str:
        return hashlib.sha256(s.encode()).hexdigest()[:12]

    return {
        "prompt_sha": h(system_prompt()),
        "tools_sha": h(json.dumps(tools_schema(), sort_keys=True)),
    }
