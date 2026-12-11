"""Find flaky tests by comparing JUnit XML results from repeated runs of the same commit."""
from __future__ import annotations

import xml.etree.ElementTree as ET
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path


@dataclass
class TestOutcome:
    __test__ = False  # not a pytest test class

    test_id: str
    outcome: str          # passed | failed | error | skipped
    message: str = ""
    duration_s: float = 0.0


def parse_junit(path_or_xml: str | Path) -> list[TestOutcome]:
    text = Path(path_or_xml).read_text() if not str(path_or_xml).lstrip().startswith("<") else str(path_or_xml)
    root = ET.fromstring(text)
    outcomes = []
    for tc in root.iter("testcase"):
        test_id = f"{tc.get('classname', '')}::{tc.get('name')}"
        outcome, message = "passed", ""
        for tag in ("failure", "error", "skipped"):
            el = tc.find(tag)
            if el is not None:
                outcome = "failed" if tag == "failure" else tag
                message = (el.get("message") or el.text or "").strip()
                break
        outcomes.append(TestOutcome(test_id, outcome, message, float(tc.get("time", 0) or 0)))
    return outcomes


@dataclass
class FlakeReport:
    test_id: str
    runs: int
    failures: int
    status: str           # stable_pass | stable_fail | flaky

    @property
    def failure_rate(self) -> float:
        return self.failures / self.runs if self.runs else 0.0


def detect_flaky(runs: list[list[TestOutcome]]) -> list[FlakeReport]:
    history: dict[str, list[str]] = defaultdict(list)
    for run in runs:
        for o in run:
            if o.outcome != "skipped":
                history[o.test_id].append(o.outcome)
    reports = []
    for test_id, outcomes in sorted(history.items()):
        fails = sum(o != "passed" for o in outcomes)
        status = "stable_pass" if fails == 0 else "stable_fail" if fails == len(outcomes) else "flaky"
        reports.append(FlakeReport(test_id, len(outcomes), fails, status))
    return reports
