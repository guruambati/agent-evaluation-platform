"""
Agent Evaluation Platform — Core Evaluators.
Hallucination detection, tool invocation correctness, multi-agent workflows.
"""
from __future__ import annotations

import asyncio
import re
import json
import random

# Module-level seeded RNG — deterministic by default
_rng = random.Random(42)
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Callable, Optional


class EvalStatus(str, Enum):
    PASS = "PASS"
    FAIL = "FAIL"
    WARN = "WARN"
    SKIP = "SKIP"


# ── Hallucination detector ────────────────────────────────────────────────────

HALLUCINATION_PATTERNS = [
    # Fabricated citations
    r'according to (dr|prof|professor)\. [a-z]+ \(\d{4}\)',
    r'in (a |the )?study (published |conducted )?(in |by )?[\w\s]+ \(\d{4}\)',
    # Over-confident false claims
    r'(it is a fact that|it is well-known that|everyone knows that)',
    # Non-existent entities (common LLM hallucinations)
    r'(gpt-[5-9]|claude-[5-9]) (said|stated|reported)',
]

GROUNDING_KEYWORDS = {
    "capital": ["city", "country", "nation", "government"],
    "year": ["founded", "established", "born", "died", "released"],
    "author": ["wrote", "authored", "published", "book", "novel"],
    "ceo": ["company", "corporation", "founded", "leads"],
}


@dataclass
class HallucinationResult:
    prompt: str
    response: str
    hallucination_detected: bool
    confidence: float          # 0–1 likelihood of hallucination
    patterns_matched: list[str]
    factual_claims: int
    unverified_claims: int
    status: EvalStatus
    explanation: str


def detect_hallucination(prompt: str, response: str, ground_truth: Optional[str] = None) -> HallucinationResult:
    """
    Heuristic hallucination detector using regex pattern matching and
    ground-truth token overlap. Suitable for demonstration and CI smoke tests.

    PRODUCTION UPGRADE: Replace this function body with an NLI model call
    (e.g. cross-encoder/nli-deberta-v3-base) or an LLM-as-judge prompt.
    The return type, test suite, and caller interface remain unchanged.
    See README.md → "Upgrading Hallucination Detection" for a drop-in example.
    """
    patterns_matched = []
    for pattern in HALLUCINATION_PATTERNS:
        if re.search(pattern, response.lower()):
            patterns_matched.append(pattern)

    # Count factual-sounding claims: 4-digit years, percentages, or two capitalised words (proper nouns)
    sentences = response.split('.')
    factual = sum(1 for s in sentences if re.search(r'\b\d{4}\b|\d+%|[A-Z][a-z]{2,} [A-Z][a-z]{2,}', s))
    unverified = factual  # all unverified without ground truth

    # If ground truth provided, check token overlap — high overlap = low hallucination risk
    if ground_truth:
        gt_tokens = set(ground_truth.lower().split())
        resp_tokens = set(response.lower().split())
        overlap = len(gt_tokens & resp_tokens) / max(len(gt_tokens), 1)
        # Only flag as suspicious if overlap is low AND patterns match
        confidence = max(0.0, (1.0 - overlap) * 0.4) + len(patterns_matched) * 0.35
    else:
        confidence = len(patterns_matched) * 0.4 + min(0.3, factual * 0.04)

    # Small variance to simulate a real probabilistic detector
    confidence = min(1.0, max(0.0, confidence + _rng.gauss(0, 0.03)))
    hallucinated = confidence > 0.5 or len(patterns_matched) > 0

    return HallucinationResult(
        prompt=prompt, response=response,
        hallucination_detected=hallucinated,
        confidence=max(0.0, min(1.0, confidence)),
        patterns_matched=patterns_matched,
        factual_claims=factual, unverified_claims=unverified,
        status=EvalStatus.FAIL if hallucinated else EvalStatus.PASS,
        explanation=(
            f"Detected {len(patterns_matched)} suspicious patterns, "
            f"{factual} factual claims, confidence={confidence:.2f}"
        ),
    )


# ── Tool invocation evaluator ─────────────────────────────────────────────────

@dataclass
class ToolCall:
    name: str
    arguments: dict[str, Any]
    result: Any = None
    error: Optional[str] = None
    latency_ms: float = 0.0


@dataclass
class ToolEvalResult:
    task: str
    expected_tools: list[str]
    actual_tool_calls: list[ToolCall]
    correct_tools_called: list[str]
    missing_tools: list[str]
    unexpected_tools: list[str]
    argument_errors: list[str]
    status: EvalStatus
    correctness_score: float     # 0–1
    explanation: str


def evaluate_tool_calls(
    task: str,
    expected_tools: list[str],
    actual_calls: list[ToolCall],
    required_args: Optional[dict[str, list[str]]] = None,
) -> ToolEvalResult:
    actual_names = [c.name for c in actual_calls]
    correct = [t for t in expected_tools if t in actual_names]
    missing = [t for t in expected_tools if t not in actual_names]
    unexpected = [t for t in actual_names if t not in expected_tools]

    arg_errors = []
    if required_args:
        for call in actual_calls:
            required = required_args.get(call.name, [])
            for arg in required:
                if arg not in call.arguments:
                    arg_errors.append(f"{call.name}: missing required arg '{arg}'")

    score = len(correct) / max(len(expected_tools), 1)
    if arg_errors:
        score *= 0.7
    if unexpected:
        score *= 0.9

    if score >= 0.9 and not arg_errors:
        status = EvalStatus.PASS
    elif score >= 0.6:
        status = EvalStatus.WARN
    else:
        status = EvalStatus.FAIL

    return ToolEvalResult(
        task=task, expected_tools=expected_tools,
        actual_tool_calls=actual_calls, correct_tools_called=correct,
        missing_tools=missing, unexpected_tools=unexpected,
        argument_errors=arg_errors, status=status,
        correctness_score=score,
        explanation=(f"Called {len(correct)}/{len(expected_tools)} expected tools. "
                     f"Missing: {missing}. Unexpected: {unexpected}. Arg errors: {len(arg_errors)}"),
    )


# ── Multi-agent workflow evaluator ────────────────────────────────────────────

@dataclass
class AgentStep:
    agent_id: str
    role: str
    input_tokens: int
    output_tokens: int
    tool_calls: list[ToolCall] = field(default_factory=list)
    handoff_to: Optional[str] = None
    latency_ms: float = 0.0
    error: Optional[str] = None


@dataclass
class WorkflowResult:
    workflow_name: str
    steps: list[AgentStep]
    final_output: str
    expected_agents: list[str]
    agents_invoked: list[str]
    handoff_correctness: float
    completion_rate: float
    total_latency_ms: float
    total_tokens: int
    status: EvalStatus
    issues: list[str]


async def simulate_agent_step(
    agent_id: str,
    role: str,
    prompt: str,
    tools: list[str],
    handoff_to: Optional[str] = None,
    latency_base_ms: float = 100.0,
) -> AgentStep:
    t0 = time.perf_counter()
    await asyncio.sleep(latency_base_ms / 1000 + _rng.uniform(0, 0.05))
    in_tok = len(prompt.split()) + _rng.randint(10, 50)
    out_tok = _rng.randint(50, 200)
    calls = [ToolCall(name=t, arguments={"query": f"query for {role}"}, latency_ms=_rng.uniform(20, 80))
             for t in tools[:_rng.randint(0, len(tools))]]
    latency = (time.perf_counter() - t0) * 1000
    return AgentStep(agent_id=agent_id, role=role, input_tokens=in_tok,
                     output_tokens=out_tok, tool_calls=calls,
                     handoff_to=handoff_to, latency_ms=latency)


def evaluate_workflow(
    workflow_name: str,
    steps: list[AgentStep],
    expected_agents: list[str],
    final_output: str,
) -> WorkflowResult:
    agents_invoked = [s.agent_id for s in steps]
    correct_agents = [a for a in expected_agents if a in agents_invoked]
    handoff_correct = sum(
        1 for i, s in enumerate(steps[:-1])
        if s.handoff_to == steps[i+1].agent_id
    )
    handoff_score = handoff_correct / max(len(steps) - 1, 1)
    completion = len(correct_agents) / max(len(expected_agents), 1)
    total_lat = sum(s.latency_ms for s in steps)
    total_tok = sum(s.input_tokens + s.output_tokens for s in steps)

    issues = []
    if completion < 1.0:
        issues.append(f"Missing agents: {[a for a in expected_agents if a not in agents_invoked]}")
    if handoff_score < 0.8:
        issues.append(f"Handoff errors: {len(steps)-1-handoff_correct} incorrect handoffs")
    if any(s.error for s in steps):
        issues.append(f"Step errors: {[s.error for s in steps if s.error]}")

    status = EvalStatus.PASS if not issues else (EvalStatus.WARN if completion > 0.7 else EvalStatus.FAIL)
    return WorkflowResult(
        workflow_name=workflow_name, steps=steps, final_output=final_output,
        expected_agents=expected_agents, agents_invoked=agents_invoked,
        handoff_correctness=handoff_score, completion_rate=completion,
        total_latency_ms=total_lat, total_tokens=total_tok,
        status=status, issues=issues,
    )
