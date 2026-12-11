"""Rule-based CI failure triage.

Labels each failed test as infra, flaky, test_bug or product_regression and
records the evidence. The agent skill in .claude/skills/triage-ci-failure runs
this first; the model writes the summary but may not change a label without
citing new evidence. That keeps an LLM from confidently mislabelling a real
regression as "flaky".
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from .flaky import FlakeReport, TestOutcome

INFRA_PATTERNS = [
    r"ConnectionError", r"ConnectTimeout", r"ReadTimeout", r"TimeoutError", r"Connection refused",
    r"Name or service not known", r"Temporary failure in name resolution", r"\b50[234]\b",
    r"No space left on device", r"rate limit", r"\b429\b",
]
TEST_BUG_PATTERNS = [
    r"\bNameError\b", r"\bImportError\b", r"ModuleNotFoundError", r"fixture '.+' not found",
    r"TypeError: .*(missing|unexpected) .*argument", r"\bAttributeError\b: module",
]


@dataclass
class Triage:
    test_id: str
    label: str            # infra | flaky | test_bug | product_regression
    confidence: str       # high | medium
    evidence: str


def triage_failures(failures: list[TestOutcome], history: list[FlakeReport] | None = None) -> list[Triage]:
    flaky_ids = {f.test_id: f for f in (history or []) if f.status == "flaky"}
    results = []
    for f in failures:
        msg = f.message
        if (m := next((p for p in INFRA_PATTERNS if re.search(p, msg, re.I)), None)):
            results.append(Triage(f.test_id, "infra", "high", f"message matches infra pattern /{m}/"))
        elif f.test_id in flaky_ids:
            h = flaky_ids[f.test_id]
            results.append(Triage(f.test_id, "flaky", "high" if h.runs >= 5 else "medium",
                                  f"failed {h.failures}/{h.runs} reruns on the same commit"))
        elif (m := next((p for p in TEST_BUG_PATTERNS if re.search(p, msg)), None)):
            results.append(Triage(f.test_id, "test_bug", "high", f"message matches /{m}/ (test code is broken)"))
        else:
            results.append(Triage(f.test_id, "product_regression", "medium" if not msg else "high",
                                  f"assertion failed with no infra or flake signal: {msg[:120]}"))
    return results
