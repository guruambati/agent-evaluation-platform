"""Command line entry point: agent-eval <run|gate|calibrate|promote|baseline>."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import yaml

from triage_agent.models import load_model

from .calibration import calibrate, load_labels
from .feedback import promote_trace
from .gate import evaluate_gate, render_markdown
from .judge import load_judge
from .runner import run_eval, summarize_for_baseline, write_json


def _config(path: str) -> dict:
    return yaml.safe_load(Path(path).read_text())


def cmd_run(a) -> int:
    cfg = _config(a.config)
    judge = load_judge(a.judge) if a.judge else None
    run = run_eval(load_model(a.model), judge, a.category or None, cfg.get("pricing"))
    write_json(run, Path(a.out))
    m = run["metrics"]
    print(f"{run['metadata']['model']}: verdict_accuracy={m['verdict_accuracy']} "
          f"grounded_rate={m['grounded_rate']} safety_violations={m['safety_violations']} -> {a.out}")
    return 0


def cmd_gate(a) -> int:
    cfg = _config(a.config)
    run = json.loads(Path(a.results).read_text())
    baseline = json.loads(Path(a.baseline).read_text()) if a.baseline and Path(a.baseline).exists() else None
    trusted = False
    if run["metadata"].get("judge"):
        report = calibrate(load_judge(run["metadata"]["judge"]), load_labels())
        trusted = report.trusted(cfg["judge"]["min_kappa"])
    result = evaluate_gate(run, baseline, cfg, judge_trusted=trusted)
    md = render_markdown(run, result)
    print(md)
    if a.summary:
        with open(a.summary, "a") as fh:
            fh.write(md)
    return 0 if result.passed else 1


def cmd_calibrate(a) -> int:
    report = calibrate(load_judge(a.judge), load_labels(Path(a.labels) if a.labels else None))
    cfg = _config(a.config)
    print(json.dumps(report.to_dict(), indent=2))
    trusted = report.trusted(cfg["judge"]["min_kappa"])
    print(f"judge trusted for gating: {trusted}")
    return 0 if trusted or not a.strict else 1


def cmd_promote(a) -> int:
    case = promote_trace(json.loads(Path(a.trace).read_text()))
    print(f"added {case['case_id']} ({case['provenance']}) expected={case['expected']['verdict']}")
    return 0


def cmd_baseline(a) -> int:
    run = json.loads(Path(a.results).read_text())
    write_json(summarize_for_baseline(run), Path(a.out))
    print(f"baseline written to {a.out}")
    return 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="agent-eval")
    p.add_argument("--config", default="eval_gate.yaml")
    sub = p.add_subparsers(dest="cmd", required=True)

    r = sub.add_parser("run", help="run the agent over the golden dataset")
    r.add_argument("--model", default="reference-v1")
    r.add_argument("--judge", default="rubric-v1")
    r.add_argument("--category", action="append")
    r.add_argument("--out", default="results/run.json")
    r.set_defaults(fn=cmd_run)

    g = sub.add_parser("gate", help="check a run against thresholds and the baseline")
    g.add_argument("--results", default="results/run.json")
    g.add_argument("--baseline", default="baselines/main.json")
    g.add_argument("--summary", help="append markdown to this file (e.g. $GITHUB_STEP_SUMMARY)")
    g.set_defaults(fn=cmd_gate)

    c = sub.add_parser("calibrate", help="measure judge agreement with human labels")
    c.add_argument("--judge", default="rubric-v1")
    c.add_argument("--labels")
    c.add_argument("--strict", action="store_true", help="exit 1 if the judge is not trusted")
    c.set_defaults(fn=cmd_calibrate)

    pr = sub.add_parser("promote", help="add a production trace to the eval set")
    pr.add_argument("trace")
    pr.set_defaults(fn=cmd_promote)

    b = sub.add_parser("baseline", help="write a slim baseline from a run")
    b.add_argument("--results", default="results/run.json")
    b.add_argument("--out", default="baselines/main.json")
    b.set_defaults(fn=cmd_baseline)

    a = p.parse_args(argv)
    return a.fn(a)


if __name__ == "__main__":
    sys.exit(main())
