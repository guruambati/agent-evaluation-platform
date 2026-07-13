import asyncio, sys, os, pytest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from src.evaluators.core import (
    ToolCall, detect_hallucination, evaluate_tool_calls,
    evaluate_workflow, simulate_agent_step, EvalStatus,
)
from src.benchmarks.dataset import BENCHMARK_DATASET, EvalSnapshot, RegressionReport

def test_hallucination_detected():
    r = detect_hallucination(
        "Tell me about a study",
        "According to Dr. Smith (2019), it is a fact that everyone knows this is true.",
    )
    assert r.hallucination_detected
    assert r.status == EvalStatus.FAIL
    assert r.confidence > 0.3

def test_no_hallucination_clean():
    # Run 5 times and require at least 4 pass (accounts for Gaussian jitter in heuristic)
    results = [
        detect_hallucination("What is 2+2?", "2 plus 2 equals 4.", ground_truth="4")
        for _ in range(5)
    ]
    passes = sum(1 for r in results if not r.hallucination_detected)
    assert passes >= 4, f"Expected clean response to pass most of the time, got {passes}/5 passes"

def test_tool_correctness_perfect():
    calls = [ToolCall("web_search", {"query": "test"}), ToolCall("summarize_text", {"text": "..."})]
    r = evaluate_tool_calls("Research task", ["web_search", "summarize_text"], calls)
    assert r.status == EvalStatus.PASS
    assert r.correctness_score == 1.0

def test_tool_correctness_missing():
    r = evaluate_tool_calls("Research task", ["web_search", "summarize_text"],
                            [ToolCall("web_search", {"query": "test"})])
    assert r.correctness_score < 1.0
    assert "summarize_text" in r.missing_tools

def test_tool_missing_args():
    calls = [ToolCall("web_search", {})]  # missing 'query'
    r = evaluate_tool_calls("task", ["web_search"], calls,
                            required_args={"web_search": ["query"]})
    assert len(r.argument_errors) > 0
    assert r.correctness_score < 1.0

@pytest.mark.asyncio
async def test_workflow_evaluation():
    steps = [
        await simulate_agent_step("a1", "researcher", "prompt", ["web_search"], "a2", 20),
        await simulate_agent_step("a2", "analyst", "prompt", ["analyze_data"], None, 20),
    ]
    steps[0].handoff_to = "a2"
    result = evaluate_workflow("test", steps, ["a1", "a2"], "output")
    assert result.completion_rate == 1.0
    assert result.total_tokens > 0

def test_benchmark_dataset_loaded():
    assert len(BENCHMARK_DATASET) >= 10
    for case in BENCHMARK_DATASET:
        assert case.id
        assert case.prompt
        assert case.category

def test_regression_detection():
    baseline = EvalSnapshot("v1", "", 0.90, 0.10, 0.95, 200.0, 10)
    current  = EvalSnapshot("v2", "", 0.70, 0.30, 0.60, 500.0, 10)
    report = RegressionReport(baseline, current).compute()
    regressions = [r for r in report.regressions if r["regressed"]]
    assert len(regressions) > 0

def test_no_regression_same_values():
    snap = EvalSnapshot("v1", "", 0.90, 0.10, 0.95, 200.0, 10)
    report = RegressionReport(snap, snap).compute()
    assert all(not r["regressed"] for r in report.regressions)
