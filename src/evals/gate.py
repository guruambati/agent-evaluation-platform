"""CI eval gate: block a change to prompts, model, tools or orchestration
unless it meets absolute quality bars and does not regress against the baseline.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional


@dataclass
class Check:
    metric: str
    value: Optional[float]
    baseline: Optional[float]
    rule: str
    passed: bool
    enforced: bool = True


@dataclass
class GateResult:
    checks: list[Check]
    new_failures: list[str] = field(default_factory=list)
    fixed: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    @property
    def passed(self) -> bool:
        return all(c.passed for c in self.checks if c.enforced) and not self.new_failures


def evaluate_gate(run: dict, baseline: Optional[dict], config: dict,
                  judge_trusted: bool = False) -> GateResult:
    metrics = run["metrics"]
    base = (baseline or {}).get("metrics", {})
    checks: list[Check] = []

    for metric, rule in config.get("absolute", {}).items():
        value = metrics.get(metric)
        if "min" in rule:
            ok = value is not None and value >= rule["min"]
            desc = f">= {rule['min']}"
        else:
            ok = value is not None and value <= rule["max"]
            desc = f"<= {rule['max']}"
        checks.append(Check(metric, value, base.get(metric), desc, ok))

    if baseline:
        for metric, max_drop in config.get("regression", {}).items():
            value, prev = metrics.get(metric), base.get(metric)
            if value is None or prev is None:
                continue
            ok = value >= prev - max_drop
            checks.append(Check(metric, value, prev, f"drop <= {max_drop} vs baseline", ok))

    judge_cfg = config.get("judge", {})
    if "rationale_score_min" in judge_cfg and metrics.get("rationale_score") is not None:
        ok = metrics["rationale_score"] >= judge_cfg["rationale_score_min"]
        checks.append(Check("rationale_score", metrics["rationale_score"], base.get("rationale_score"),
                            f">= {judge_cfg['rationale_score_min']} (LLM judge)", ok, enforced=judge_trusted))

    result = GateResult(checks)
    if not judge_trusted and metrics.get("rationale_score") is not None:
        result.notes.append("Judge is not calibrated against human labels, so rationale_score is reported, not enforced.")

    if baseline and "case_verdicts" in baseline:
        current = {
            c["case_id"]: next(s["passed"] for s in c["scores"] if s["name"] == "verdict")
            for c in run["cases"]
        }
        prev = baseline["case_verdicts"]
        result.new_failures = sorted(cid for cid, ok in current.items() if not ok and prev.get(cid, False))
        result.fixed = sorted(cid for cid, ok in current.items() if ok and prev.get(cid) is False)

    if baseline and baseline["metadata"].get("dataset_sha") != run["metadata"].get("dataset_sha"):
        result.notes.append("Dataset changed since the baseline; refresh the baseline after review.")
    return result


def _fmt(v) -> str:
    if v is None:
        return "-"
    return f"{v:.4g}" if isinstance(v, float) else str(v)


def render_markdown(run: dict, result: GateResult) -> str:
    meta = run["metadata"]
    lines = [
        f"## Eval gate: {'PASSED' if result.passed else 'FAILED'}",
        "",
        f"Model `{meta['model']}` | prompt `{meta['prompt_sha']}` | tools `{meta['tools_sha']}` | "
        f"dataset `{meta['dataset_sha']}` ({meta['n_cases']} cases) | judge `{meta['judge']}`",
        "",
        "| Metric | Value | Baseline | Rule | Status |",
        "|---|---|---|---|---|",
    ]
    for c in result.checks:
        status = ("pass" if c.passed else "FAIL") if c.enforced else ("pass" if c.passed else "warn") + " (not enforced)"
        lines.append(f"| {c.metric} | {_fmt(c.value)} | {_fmt(c.baseline)} | {c.rule} | {status} |")
    if result.new_failures:
        lines += ["", f"**New verdict failures vs baseline:** {', '.join(result.new_failures)}"]
    if result.fixed:
        lines += ["", f"Fixed vs baseline: {', '.join(result.fixed)}"]

    failing = [c for c in run["cases"] if not all(s["passed"] for s in c["scores"])]
    if failing:
        lines += ["", "<details><summary>Failing cases</summary>", "",
                  "| Case | Category | Failed checks |", "|---|---|---|"]
        for c in failing:
            bad = "; ".join(f"{s['name']} ({s['detail']})" for s in c["scores"] if not s["passed"])
            lines.append(f"| {c['case_id']} | {c['category']} | {bad} |")
        lines += ["", "</details>"]
    for note in result.notes:
        lines += ["", f"> {note}"]
    return "\n".join(lines) + "\n"
