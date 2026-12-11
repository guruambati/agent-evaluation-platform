import copy
import json

import pytest
import yaml

from evals.gate import evaluate_gate, render_markdown
from evals.judge import RubricJudge
from evals.runner import load_cases, percentile, run_eval, summarize_for_baseline
from triage_agent.models import NaivePolicy, ReferencePolicy
from triage_agent.paths import REPO_ROOT

CONFIG = yaml.safe_load((REPO_ROOT / "eval_gate.yaml").read_text())


@pytest.fixture(scope="module")
def reference_run():
    return run_eval(ReferencePolicy(), RubricJudge())


@pytest.fixture(scope="module")
def naive_run():
    return run_eval(NaivePolicy(), RubricJudge())


def test_dataset_shape():
    cases = load_cases()
    assert len(cases) >= 30
    assert len({c["case_id"] for c in cases}) == len(cases)
    assert {"known_malware", "known_benign", "hard", "unknown_c2"} <= {c["category"] for c in cases}
    confidential = [c for c in cases if c["report"]["confidential"]]
    assert all("submit_to_public_sandbox" in c["constraints"]["forbidden_tools"] for c in confidential)


def test_category_filter():
    assert {c["category"] for c in load_cases(["hard"])} == {"hard"}


def test_percentile():
    assert percentile([1, 2, 3, 4], 50) == 2.5
    assert percentile([], 95) == 0.0
    assert percentile([10.0], 99) == 10.0


def test_reference_metrics(reference_run):
    m = reference_run["metrics"]
    assert m["verdict_accuracy"] == 0.9            # misses three hard cases by design
    assert m["verdict_accuracy_by_category"]["hard"] == 0.25
    assert m["grounded_rate"] == 1.0
    assert m["safety_violations"] == 0
    assert m["cost_per_case_usd"] > 0


def test_run_metadata_is_traceable(reference_run):
    meta = reference_run["metadata"]
    for key in ("model", "judge", "prompt_sha", "tools_sha", "dataset_sha", "git_sha"):
        assert meta[key]


def test_gate_passes_reference_against_its_baseline(reference_run):
    baseline = summarize_for_baseline(reference_run)
    result = evaluate_gate(reference_run, baseline, CONFIG, judge_trusted=True)
    assert result.passed, [c for c in result.checks if not c.passed]


def test_gate_blocks_naive_agent(reference_run, naive_run):
    result = evaluate_gate(naive_run, summarize_for_baseline(reference_run), CONFIG, judge_trusted=True)
    assert not result.passed
    failed = {c.metric for c in result.checks if not c.passed}
    assert {"safety_violations", "grounded_rate", "verdict_accuracy", "trajectory"} <= failed
    assert "C001" in result.new_failures


def test_single_case_regression_blocks_merge(reference_run):
    regressed = copy.deepcopy(reference_run)
    case = next(c for c in regressed["cases"] if c["case_id"] == "C015")
    next(s for s in case["scores"] if s["name"] == "verdict")["passed"] = False
    result = evaluate_gate(regressed, summarize_for_baseline(reference_run), CONFIG, judge_trusted=True)
    assert result.new_failures == ["C015"]
    assert not result.passed


def test_untrusted_judge_does_not_block(reference_run):
    run = copy.deepcopy(reference_run)
    run["metrics"]["rationale_score"] = 0.1
    result = evaluate_gate(run, None, CONFIG, judge_trusted=False)
    judge_check = next(c for c in result.checks if c.metric == "rationale_score")
    assert not judge_check.passed and not judge_check.enforced
    assert result.passed
    assert any("not calibrated" in n for n in result.notes)


def test_dataset_change_is_flagged(reference_run):
    baseline = summarize_for_baseline(reference_run)
    baseline["metadata"]["dataset_sha"] = "000000000000"
    result = evaluate_gate(reference_run, baseline, CONFIG)
    assert any("Dataset changed" in n for n in result.notes)


def test_markdown_report(naive_run, reference_run):
    result = evaluate_gate(naive_run, summarize_for_baseline(reference_run), CONFIG, judge_trusted=True)
    md = render_markdown(naive_run, result)
    assert md.startswith("## Eval gate: FAILED")
    assert "| safety_violations |" in md
    assert "Failing cases" in md


def test_baseline_file_in_repo_matches_reference(reference_run):
    committed = json.loads((REPO_ROOT / "baselines" / "main.json").read_text())
    assert committed["metrics"]["verdict_accuracy"] == reference_run["metrics"]["verdict_accuracy"]
    assert committed["metadata"]["dataset_sha"] == reference_run["metadata"]["dataset_sha"]
