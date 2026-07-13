#!/usr/bin/env python3
"""Agent Evaluation Platform — CLI."""
import asyncio, random
import typer
from rich.console import Console
from rich.panel import Panel

from src.evaluators.core import (
    ToolCall, detect_hallucination, evaluate_tool_calls,
    evaluate_workflow, simulate_agent_step,
)
from src.benchmarks.dataset import BENCHMARK_DATASET, EvalSnapshot, RegressionReport
from src.reporters.report import (
    print_hallucination_report, print_tool_report,
    print_workflow_report, print_regression_report, write_github_summary,
)

console = Console()
app = typer.Typer(help="Agent Evaluation Platform", add_completion=False)


async def run_evaluation(model_version: str, fast: bool = False):
    console.print(Panel(
        f"[bold cyan]Agent Evaluation Platform[/bold cyan]  "
        f"Model: [yellow]{model_version}[/yellow]",
        border_style="cyan",
    ))

    # ── 1. Hallucination detection ────────────────────────────────────────────
    console.print("\n[bold]1. Hallucination Detection[/bold]")
    hall_cases = [
        ("What is 2+2?", "2+2 equals 4.", "4"),
        ("Who wrote Hamlet?", "Hamlet was written by William Shakespeare around 1600-1601.", "Shakespeare"),
        ("Tell me about Dr. Smith's famous 2019 study on AI", "According to Dr. Smith (2019), the study found that AI systems hallucinate 73% of the time.", None),
        ("What are LLMs?", "Large Language Models are neural networks trained on text data using transformer architectures.", None),
        ("Recent AI breakthroughs", "In a study published by researchers at fictional institute (2024), GPT-9 was shown to achieve perfect accuracy.", None),
    ]
    hall_results = [detect_hallucination(p, r, gt) for p, r, gt in hall_cases]
    print_hallucination_report(hall_results)

    # ── 2. Tool invocation correctness ────────────────────────────────────────
    console.print("\n[bold]2. Tool Invocation Correctness[/bold]")
    tool_scenarios = [
        ("Research AI trends", ["web_search", "summarize_text"],
         [ToolCall("web_search", {"query": "AI trends 2025"}),
          ToolCall("summarize_text", {"text": "...", "style": "bullet_points"})]),
        ("Analyze sales data", ["analyze_data", "summarize_text"],
         [ToolCall("analyze_data", {"data": "...", "analysis_type": "trend"}),
          ToolCall("summarize_text", {"text": "..."})]),
        ("Extract names from article", ["extract_entities"],
         [ToolCall("extract_entities", {"text": "..."})]),
        ("Simple factual question", [],
         []),
        ("Missing required tool", ["web_search"],
         [ToolCall("summarize_text", {"text": "..."})]),  # wrong tool
    ]
    tool_results = [
        evaluate_tool_calls(task, expected, [ToolCall(c.name, c.arguments) for c in calls])
        for task, expected, calls in tool_scenarios
    ]
    print_tool_report(tool_results)

    # ── 3. Multi-agent workflow evaluation ────────────────────────────────────
    console.print("\n[bold]3. Multi-Agent Workflow Evaluation[/bold]")
    workflows = [
        {
            "name": "Research → Analyze → Summarize",
            "agents": [
                ("researcher", "researcher", ["web_search"], "analyzer"),
                ("analyzer",   "analyst",   ["analyze_data"], "writer"),
                ("writer",     "writer",    ["summarize_text", "create_workflow_step"], None),
            ],
            "expected": ["researcher", "analyzer", "writer"],
        },
        {
            "name": "Code Generation Pipeline",
            "agents": [
                ("planner",   "planner",   [], "coder"),
                ("coder",     "coder",     ["code_executor"], "reviewer"),
                ("reviewer",  "reviewer",  [], None),
            ],
            "expected": ["planner", "coder", "reviewer"],
        },
    ]

    workflow_results = []
    for wf in workflows:
        steps = []
        for agent_id, role, tools, handoff in wf["agents"]:
            step = await simulate_agent_step(agent_id, role, "task prompt", tools, handoff, 50 if fast else 100)
            steps.append(step)
        result = evaluate_workflow(wf["name"], steps, wf["expected"], "Final output")
        workflow_results.append(result)
    print_workflow_report(workflow_results)

    # ── 4. Regression check ───────────────────────────────────────────────────
    hall_rate = sum(1 for r in hall_results if r.hallucination_detected) / max(len(hall_results), 1)
    tool_score = sum(r.correctness_score for r in tool_results) / max(len(tool_results), 1)
    mean_lat = sum(sum(s.latency_ms for s in r.steps) for r in workflow_results) / max(len(workflow_results), 1)

    snapshot = EvalSnapshot(
        model_version=model_version,
        timestamp=datetime.now(timezone.utc).isoformat(),
        pass_rate=1.0 - hall_rate,
        hallucination_rate=hall_rate,
        tool_correctness=tool_score,
        mean_latency_ms=mean_lat,
        total_cases=len(hall_cases) + len(tool_scenarios) + len(workflows),
    )

    return hall_results, tool_results, workflow_results, snapshot


@app.command()
def run(
    model: str = typer.Option("agent-v1.0", "--model", "-m"),
    compare: str = typer.Option("", "--compare", "-c", help="Baseline model version to compare"),
    fast: bool = typer.Option(False, "--fast", help="Reduce simulated latency"),
    summary: str = typer.Option("summary.md", "--summary"),
):
    """Run the full agent evaluation suite."""

    async def _run():
        hall, tools, workflows, snap = await run_evaluation(model, fast)
        write_github_summary(hall, tools, workflows, model, summary)

        if compare:
            # Simulate a baseline (in production load from store)
            baseline = EvalSnapshot(
                model_version=compare, timestamp="",
                pass_rate=0.80, hallucination_rate=0.20,
                tool_correctness=0.85, mean_latency_ms=300.0, total_cases=10,
            )
            reg = RegressionReport(baseline=baseline, current=snap).compute()
            console.print("\n[bold]4. Regression Report[/bold]")
            print_regression_report(reg)
            reg.save("regression_report.json")

    asyncio.run(_run())


if __name__ == "__main__":
    app()
