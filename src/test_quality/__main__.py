"""python -m test_quality <audit|flaky|triage> ..."""
from __future__ import annotations

import argparse
import json
import sys
from dataclasses import asdict
from pathlib import Path

from .assertion_audit import audit_paths
from .flaky import detect_flaky, parse_junit
from .triage import triage_failures


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="test_quality")
    sub = p.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("audit", help="static audit of (AI-generated) pytest files")
    a.add_argument("paths", nargs="+", type=Path)
    f = sub.add_parser("flaky", help="compare repeated JUnit runs")
    f.add_argument("junit", nargs="+", type=Path)
    t = sub.add_parser("triage", help="label failures in a JUnit file")
    t.add_argument("junit", type=Path)
    t.add_argument("--history", nargs="*", type=Path, default=[], help="JUnit files from reruns")
    args = p.parse_args(argv)

    if args.cmd == "audit":
        findings = audit_paths(args.paths)
        print(json.dumps([asdict(x) for x in findings], indent=2))
        return 1 if any(x.severity == "error" for x in findings) else 0
    if args.cmd == "flaky":
        reports = detect_flaky([parse_junit(j) for j in args.junit])
        print(json.dumps([asdict(r) | {"failure_rate": r.failure_rate} for r in reports], indent=2))
        return 0
    failures = [o for o in parse_junit(args.junit) if o.outcome in ("failed", "error")]
    history = detect_flaky([parse_junit(h) for h in args.history]) if args.history else None
    print(json.dumps([asdict(x) for x in triage_failures(failures, history)], indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
