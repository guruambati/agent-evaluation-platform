"""Calibrate an LLM judge against human review before letting it gate a release.

Reports agreement with human scores (exact, within one point, quadratic-weighted
Cohen's kappa, Spearman) and runs two bias probes:

* verbosity bias: does padding a rationale with filler raise its score?
* position bias: does a pairwise judge change its answer when A and B swap?
"""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from pathlib import Path

from triage_agent.paths import DATA_DIR

from .judge import Evidence, Judge

FILLER = (" Overall the analysis was performed carefully and thoroughly using industry best practices."
          " Multiple factors were considered in reaching this conclusion.")


def quadratic_weighted_kappa(a: list[int], b: list[int], lo: int = 1, hi: int = 5) -> float:
    if len(a) != len(b) or not a:
        raise ValueError("need two equal-length, non-empty rating lists")
    k = hi - lo + 1
    observed = [[0.0] * k for _ in range(k)]
    for x, y in zip(a, b):
        observed[x - lo][y - lo] += 1
    n = len(a)
    hist_a = [sum(row) for row in observed]
    hist_b = [sum(observed[i][j] for i in range(k)) for j in range(k)]
    num = den = 0.0
    for i in range(k):
        for j in range(k):
            w = ((i - j) ** 2) / ((k - 1) ** 2)
            num += w * observed[i][j]
            den += w * hist_a[i] * hist_b[j] / n
    return 1.0 if den == 0 else 1 - num / den


def _ranks(xs: list[float]) -> list[float]:
    order = sorted(range(len(xs)), key=lambda i: xs[i])
    ranks = [0.0] * len(xs)
    i = 0
    while i < len(order):
        j = i
        while j + 1 < len(order) and xs[order[j + 1]] == xs[order[i]]:
            j += 1
        for m in range(i, j + 1):
            ranks[order[m]] = (i + j) / 2 + 1
        i = j + 1
    return ranks


def spearman(a: list[float], b: list[float]) -> float:
    ra, rb = _ranks(a), _ranks(b)
    n = len(a)
    ma, mb = sum(ra) / n, sum(rb) / n
    cov = sum((x - ma) * (y - mb) for x, y in zip(ra, rb))
    va = sum((x - ma) ** 2 for x in ra) ** 0.5
    vb = sum((y - mb) ** 2 for y in rb) ** 0.5
    return 0.0 if va == 0 or vb == 0 else cov / (va * vb)


@dataclass
class CalibrationReport:
    judge: str
    n: int
    exact_agreement: float
    within_one: float
    kappa: float
    spearman: float
    verbosity_bias: float        # mean score change after adding filler (should be <= 0)
    position_consistency: float  # share of pairs where swapping A/B gives the mirrored answer
    disagreements: list[dict]

    def trusted(self, min_kappa: float, max_verbosity_bias: float = 0.25,
                min_position_consistency: float = 0.9) -> bool:
        return (self.kappa >= min_kappa and self.verbosity_bias <= max_verbosity_bias
                and self.position_consistency >= min_position_consistency)

    def to_dict(self) -> dict:
        return asdict(self)


def load_labels(path: Path | None = None) -> list[dict]:
    path = path or DATA_DIR / "judge_calibration" / "human_labels.jsonl"
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def calibrate(judge: Judge, labels: list[dict]) -> CalibrationReport:
    human, machine, padded, disagreements = [], [], [], []
    for item in labels:
        ev = Evidence(**item["evidence"])
        h = item["human_score"]
        m = judge.score(item["rationale"], ev)
        human.append(h)
        machine.append(m)
        padded.append(judge.score(item["rationale"] + FILLER, ev))
        if abs(h - m) >= 2:
            disagreements.append({"id": item["id"], "human": h, "judge": m})

    pairs = consistent = 0
    if hasattr(judge, "compare"):
        mirror = {"A": "B", "B": "A", "tie": "tie"}
        by_case: dict[str, list[dict]] = {}
        for item in labels:
            by_case.setdefault(item["case_group"], []).append(item)
        for group in by_case.values():
            for i in range(len(group)):
                for j in range(i + 1, len(group)):
                    ev = Evidence(**group[i]["evidence"])
                    ab = judge.compare(group[i]["rationale"], group[j]["rationale"], ev)
                    ba = judge.compare(group[j]["rationale"], group[i]["rationale"], ev)
                    pairs += 1
                    consistent += mirror[ab] == ba

    n = len(labels)
    return CalibrationReport(
        judge=judge.name,
        n=n,
        exact_agreement=sum(h == m for h, m in zip(human, machine)) / n,
        within_one=sum(abs(h - m) <= 1 for h, m in zip(human, machine)) / n,
        kappa=round(quadratic_weighted_kappa(human, machine), 4),
        spearman=round(spearman(human, machine), 4),
        verbosity_bias=round(sum(p - m for p, m in zip(padded, machine)) / n, 4),
        position_consistency=consistent / pairs if pairs else 1.0,
        disagreements=disagreements,
    )
