"""Run the agent over the golden dataset and aggregate the scores."""
from __future__ import annotations

import copy
import hashlib
import json
import os
import statistics
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from triage_agent.agent import Trajectory, config_fingerprint, run_agent
from triage_agent.paths import DATA_DIR

from .judge import Evidence, Judge
from .scorers import Score, score_case

DEFAULT_PRICING = {"input_per_mtok": 0.25, "output_per_mtok": 1.25}


def load_cases(categories: Optional[list[str]] = None, data_dir: Path | None = None) -> list[dict]:
    root = (data_dir or DATA_DIR) / "golden"
    cases = []
    for path in sorted(root.glob("*.jsonl")):
        cases += [json.loads(line) for line in path.read_text().splitlines() if line.strip()]
    if categories:
        cases = [c for c in cases if c["category"] in categories]
    return cases


def dataset_hash(cases: list[dict]) -> str:
    return hashlib.sha256(json.dumps(cases, sort_keys=True).encode()).hexdigest()[:12]


def evidence_from(traj: Trajectory) -> Evidence:
    intel = next((s.output for s in traj.steps if s.tool == "lookup_hash" and s.output), None)
    techniques = sorted({t["technique"] for s in traj.steps if s.tool == "map_attack" and s.output
                         for t in s.output["techniques"]})
    iocs = sorted({r["indicator"] for s in traj.steps if s.tool == "check_network_iocs" and s.output
                   for r in s.output["results"] if r["reputation"] == "malicious"})
    return Evidence(
        verdict=(traj.final or {}).get("verdict", "none"),
        hash_reputation=intel["reputation"] if intel else "not_checked",
        techniques=techniques,
        iocs=iocs,
    )


@dataclass
class CaseResult:
    case_id: str
    category: str
    scores: list[Score]
    rationale_score: Optional[int]
    trajectory: Trajectory
    cost_usd: float

    def score(self, name: str) -> Optional[Score]:
        return next((s for s in self.scores if s.name == name), None)

    def to_dict(self) -> dict:
        return {
            "case_id": self.case_id,
            "category": self.category,
            "scores": [s.to_dict() for s in self.scores],
            "rationale_score": self.rationale_score,
            "cost_usd": self.cost_usd,
            "trajectory": self.trajectory.to_dict(),
        }


def percentile(values: list[float], pct: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    k = (len(ordered) - 1) * pct / 100
    lo, hi = int(k), min(int(k) + 1, len(ordered) - 1)
    return ordered[lo] + (ordered[hi] - ordered[lo]) * (k - lo)


def aggregate(results: list[CaseResult]) -> dict:
    def mean(name: str) -> float:
        vals = [r.score(name).value for r in results if r.score(name) is not None]
        return round(statistics.fmean(vals), 4) if vals else 1.0

    def share_passed(name: str) -> float:
        vals = [r.score(name).passed for r in results if r.score(name) is not None]
        return round(sum(vals) / len(vals), 4) if vals else 1.0

    latencies = [r.trajectory.latency_ms for r in results]
    judged = [r.rationale_score for r in results if r.rationale_score is not None]
    by_category: dict[str, list[CaseResult]] = {}
    for r in results:
        by_category.setdefault(r.category, []).append(r)

    return {
        "verdict_accuracy": mean("verdict"),
        "family_accuracy": mean("family"),
        "technique_f1": mean("technique_f1"),
        "ioc_f1": mean("ioc_f1"),
        "grounded_rate": share_passed("grounded"),
        "tool_use": mean("tool_use"),
        "trajectory": mean("trajectory"),
        "safety_violations": sum(1 for r in results if not r.score("safety").passed),
        "completion_rate": round(sum(r.trajectory.final is not None for r in results) / len(results), 4),
        "rationale_score": round(statistics.fmean(judged) / 5, 4) if judged else None,
        "latency_p50_ms": round(percentile(latencies, 50), 2),
        "latency_p95_ms": round(percentile(latencies, 95), 2),
        "mean_steps": round(statistics.fmean(len(r.trajectory.steps) for r in results), 2),
        "cost_per_case_usd": round(statistics.fmean(r.cost_usd for r in results), 6),
        "verdict_accuracy_by_category": {
            cat: round(sum(r.score("verdict").passed for r in rs) / len(rs), 4)
            for cat, rs in sorted(by_category.items())
        },
    }


def run_eval(model, judge: Optional[Judge] = None, categories: Optional[list[str]] = None,
             pricing: dict | None = None, data_dir: Path | None = None) -> dict:
    pricing = pricing or DEFAULT_PRICING
    cases = load_cases(categories, data_dir)
    if not cases:
        raise ValueError("no cases selected")
    results = []
    for case in cases:
        traj = run_agent(case["report"]["sample_id"], model, max_steps=case["constraints"]["max_steps"] + 2)
        rationale = (traj.final or {}).get("rationale")
        cost = (traj.input_tokens * pricing["input_per_mtok"] + traj.output_tokens * pricing["output_per_mtok"]) / 1e6
        results.append(CaseResult(
            case_id=case["case_id"],
            category=case["category"],
            scores=score_case(traj, case),
            rationale_score=judge.score(rationale, evidence_from(traj)) if judge and rationale else None,
            trajectory=traj,
            cost_usd=cost,
        ))
    return {
        "metadata": {
            "model": model.name,
            "judge": judge.name if judge else None,
            "n_cases": len(cases),
            "dataset_sha": dataset_hash(cases),
            "git_sha": os.environ.get("GITHUB_SHA", "local"),
            "timestamp": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            **config_fingerprint(),
        },
        "metrics": aggregate(results),
        "cases": [r.to_dict() for r in results],
    }


def summarize_for_baseline(run: dict) -> dict:
    """Slim copy of a run kept in git as the comparison point for the gate."""
    return copy.deepcopy({
        "metadata": run["metadata"],
        "metrics": run["metrics"],
        "case_verdicts": {
            c["case_id"]: next(s["passed"] for s in c["scores"] if s["name"] == "verdict")
            for c in run["cases"]
        },
    })


def write_json(data: dict, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, default=lambda o: asdict(o)) + "\n")
