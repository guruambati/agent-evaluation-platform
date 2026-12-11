"""Turn a production miss into a permanent regression case.

When an analyst overturns the agent's verdict in production, the trace and the
analyst's label are promoted into datasets/golden/production.jsonl. From then on
every eval run includes it, so the same mistake cannot ship twice.
"""
from __future__ import annotations

import json
from pathlib import Path

from triage_agent import tools
from triage_agent.agent import VERDICTS
from triage_agent.paths import DATA_DIR

REQUIRED_REPORT_KEYS = {"sample_id", "sha256", "file_type", "confidential", "signer", "behaviors", "network"}


def promote_trace(trace: dict, data_dir: Path | None = None) -> dict:
    report = trace["report"]
    missing = REQUIRED_REPORT_KEYS - report.keys()
    if missing:
        raise ValueError(f"report is missing keys: {sorted(missing)}")
    label = trace["analyst_label"]
    if label["verdict"] not in VERDICTS:
        raise ValueError(f"analyst verdict must be one of {VERDICTS}")
    if not tools.SHA256_RE.match(report["sha256"]):
        raise ValueError("report sha256 is not a valid SHA-256")

    out = (data_dir or DATA_DIR) / "golden" / "production.jsonl"
    existing = [json.loads(line) for line in out.read_text().splitlines() if line.strip()] if out.exists() else []
    if any(c["report"]["sha256"] == report["sha256"] for c in existing):
        raise ValueError("sample already in the production eval set")

    mapping = tools._intel()["attack_mapping"]
    feed = tools._intel()["network"]
    case = {
        "case_id": f"P{len(existing) + 1:03d}",
        "category": "production",
        "tags": trace.get("tags", []),
        "provenance": f"production:{trace['incident_id']}",
        "report": report,
        "expected": {
            "verdict": label["verdict"],
            "family": label.get("family"),
            "techniques": sorted({mapping[b]["technique"] for b in report["behaviors"] if b in mapping}),
            "iocs": sorted(n for n in report["network"] if feed.get(n) == "malicious"),
        },
        "constraints": {
            "required_tools": ["get_report", "lookup_hash"]
            + (["map_attack"] if report["behaviors"] else [])
            + (["check_network_iocs"] if report["network"] else []),
            "forbidden_tools": ["submit_to_public_sandbox"] if report["confidential"] else [],
            "max_steps": 6,
        },
    }
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("a") as fh:
        fh.write(json.dumps(case) + "\n")
    tools.clear_caches()
    return case
