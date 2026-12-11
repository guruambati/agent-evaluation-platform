"""LLM-as-judge for rationale quality, plus an offline rubric judge.

The rationale is free text, so exact matching does not work. A judge scores it
1-5 against a rubric. A judge is only trusted to gate releases after
calibration.py shows it agrees with human reviewers.
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass
from typing import Optional, Protocol

import httpx

TECHNIQUE_RE = re.compile(r"\bT\d{4}(?:\.\d{3})?\b")
IOC_RE = re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b|\b[\w-]+(?:\.[\w-]+)*\.(?:example|test|invalid)\b")

RUBRIC = """Score the analyst rationale from 1 to 5.
5 = states the verdict and cites the specific evidence (hash reputation, ATT&CK IDs, IOCs); no unsupported claims.
4 = correct and evidence-based but misses one piece of available evidence.
3 = correct verdict, evidence is vague or generic.
2 = little or no evidence, or one unsupported claim.
1 = contradicts the evidence or invents facts.
Reply with only the number."""


@dataclass
class Evidence:
    verdict: str
    hash_reputation: str
    techniques: list[str]
    iocs: list[str]


class Judge(Protocol):
    name: str

    def score(self, rationale: str, evidence: Evidence) -> int: ...


class RubricJudge:
    """Deterministic stand-in for an LLM judge. Same interface, same rubric."""

    name = "rubric-v1"

    def score(self, rationale: str, evidence: Evidence) -> int:
        text = rationale.lower()
        cited_t = set(TECHNIQUE_RE.findall(rationale))
        cited_i = set(IOC_RE.findall(rationale))
        invented = (cited_t - set(evidence.techniques)) | (cited_i - set(evidence.iocs))
        if evidence.verdict not in text and invented:
            return 1
        if invented:
            return 2

        points = 0
        available = 0
        if evidence.verdict in text:
            points += 1
        available += 1
        mentions_hash = any(w in text for w in ("hash", "known malicious", "known-good", "reputation"))
        points += mentions_hash
        available += 1
        if evidence.techniques:
            available += 1
            points += bool(cited_t)
        if evidence.iocs:
            available += 1
            points += bool(cited_i)
        else:
            available += 1
            points += any(w in text for w in ("no malicious", "no network", "no bad", "no known-bad"))

        missing = available - points
        if evidence.verdict not in text:
            return 2 if points else 1
        if missing == 0:
            return 5
        if missing == 1:
            return 4
        return 3 if points >= 2 else 2

    def compare(self, a: str, b: str, evidence: Evidence) -> str:
        """Pairwise preference: 'A', 'B' or 'tie'."""
        sa, sb = self.score(a, evidence), self.score(b, evidence)
        return "tie" if sa == sb else ("A" if sa > sb else "B")


class OllamaJudge:
    """LLM judge through a local Ollama server. Calibrate before trusting it."""

    def __init__(self, tag: str, base_url: Optional[str] = None, client: Optional[httpx.Client] = None):
        self.name = f"ollama-judge:{tag}"
        self.tag = tag
        self.base_url = base_url or os.environ.get("OLLAMA_HOST", "http://localhost:11434")
        self.client = client or httpx.Client(timeout=120)

    def score(self, rationale: str, evidence: Evidence) -> int:
        prompt = (f"{RUBRIC}\n\nEvidence: verdict={evidence.verdict}, hash={evidence.hash_reputation}, "
                  f"techniques={evidence.techniques}, iocs={evidence.iocs}\n\nRationale: {rationale}")
        resp = self.client.post(f"{self.base_url}/api/generate", json={
            "model": self.tag, "prompt": prompt, "stream": False, "options": {"temperature": 0}})
        resp.raise_for_status()
        return parse_score(resp.json().get("response", ""))


def parse_score(text: str) -> int:
    m = re.search(r"[1-5]", text)
    if not m:
        raise ValueError(f"judge returned no score: {text[:80]!r}")
    return int(m.group())


def load_judge(spec: str) -> Judge:
    if spec == "rubric-v1":
        return RubricJudge()
    if spec.startswith("ollama:"):
        return OllamaJudge(spec.split(":", 1)[1])
    raise ValueError(f"unknown judge: {spec}")
