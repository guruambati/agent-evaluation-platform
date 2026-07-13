"""P5 reporter: Rich console + GitHub Actions step summary."""
from __future__ import annotations
import json, os
from pathlib import Path
from rich.console import Console
from rich.table import Table
from rich.panel import Panel
from rich import box
from src.evaluators.core import EvalStatus, HallucinationResult, ToolEvalResult, WorkflowResult
from src.benchmarks.dataset import RegressionReport

console = Console()
S = {EvalStatus.PASS: ("✅","green"), EvalStatus.FAIL: ("❌","red"),
     EvalStatus.WARN: ("⚠️","yellow"), EvalStatus.SKIP: ("⏭️","dim")}


def print_hallucination_report(results: list[HallucinationResult]):
    t = Table(title="Hallucination Detection", box=box.ROUNDED, header_style="bold red")
    for col in ["Prompt", "Detected", "Confidence", "Patterns", "Status"]:
        t.add_column(col, justify="left" if col == "Prompt" else "right")
    for r in results:
        icon, style = S.get(r.status, ("?","white"))
        t.add_row(
            r.prompt[:40]+"...", str(r.hallucination_detected),
            f"{r.confidence:.2f}", str(len(r.patterns_matched)),
            f"[{style}]{icon} {r.status.value}[/{style}]",
        )
    console.print(t)
    rate = sum(1 for r in results if r.hallucination_detected) / max(len(results),1)
    console.print(f"  Hallucination rate: [{'red' if rate>0.2 else 'green'}]{rate:.1%}[/{'red' if rate>0.2 else 'green'}]")


def print_tool_report(results: list[ToolEvalResult]):
    t = Table(title="Tool Invocation Correctness", box=box.ROUNDED, header_style="bold blue")
    for col in ["Task", "Expected", "Correct", "Missing", "Score", "Status"]:
        t.add_column(col, justify="left" if col == "Task" else "right")
    for r in results:
        icon, style = S.get(r.status, ("?","white"))
        score_style = "green" if r.correctness_score > 0.8 else "yellow" if r.correctness_score > 0.5 else "red"
        t.add_row(
            r.task[:35], str(len(r.expected_tools)),
            str(len(r.correct_tools_called)), str(len(r.missing_tools)),
            f"[{score_style}]{r.correctness_score:.2f}[/{score_style}]",
            f"[{style}]{icon}[/{style}]",
        )
    console.print(t)


def print_workflow_report(results: list[WorkflowResult]):
    t = Table(title="Multi-Agent Workflow Evaluation", box=box.ROUNDED, header_style="bold cyan")
    for col in ["Workflow", "Agents", "Handoffs", "Completion", "Tokens", "Latency", "Status"]:
        t.add_column(col, justify="left" if col == "Workflow" else "right")
    for r in results:
        icon, style = S.get(r.status, ("?","white"))
        t.add_row(
            r.workflow_name[:28],
            f"{len(r.agents_invoked)}/{len(r.expected_agents)}",
            f"{r.handoff_correctness:.0%}",
            f"{r.completion_rate:.0%}",
            str(r.total_tokens),
            f"{r.total_latency_ms:.0f}ms",
            f"[{style}]{icon} {r.status.value}[/{style}]",
        )
    console.print(t)


def print_regression_report(report: RegressionReport):
    t = Table(
        title=f"Regression: {report.baseline.model_version} → {report.current.model_version}",
        box=box.ROUNDED, header_style="bold magenta",
    )
    for col in ["Metric", "Baseline", "Current", "Δ%", "Threshold", "Status"]:
        t.add_column(col, justify="left" if col == "Metric" else "right")
    for r in report.regressions:
        ds = "red" if r["delta_pct"] > 0 else "green"
        st = "[bold red]❌ REGRESSED[/bold red]" if r["regressed"] else "[bold green]✅ OK[/bold green]"
        t.add_row(r["metric"], f"{r['baseline']:.3f}", f"{r['current']:.3f}",
                  f"[{ds}]{r['delta_pct']:+.1f}%[/{ds}]",
                  f"±{r['threshold_pct']:.0f}%", st)
    console.print(t)


def write_github_summary(
    hallucination_results: list[HallucinationResult],
    tool_results: list[ToolEvalResult],
    workflow_results: list[WorkflowResult],
    model_version: str,
    output_path: Optional[str] = None,
):
    """Write GitHub Actions step summary ($GITHUB_STEP_SUMMARY)."""
    path = output_path or os.environ.get("GITHUB_STEP_SUMMARY", "summary.md")
    hall_rate = sum(1 for r in hallucination_results if r.hallucination_detected) / max(len(hallucination_results),1)
    tool_score = sum(r.correctness_score for r in tool_results) / max(len(tool_results),1)
    wf_pass = sum(1 for r in workflow_results if r.status == EvalStatus.PASS) / max(len(workflow_results),1)

    md = f"""## 🤖 Agent Evaluation Report — `{model_version}`

| Metric | Value | Status |
|--------|-------|--------|
| Hallucination Rate | {hall_rate:.1%} | {'❌' if hall_rate > 0.2 else '✅'} |
| Tool Correctness | {tool_score:.1%} | {'❌' if tool_score < 0.8 else '✅'} |
| Workflow Pass Rate | {wf_pass:.1%} | {'❌' if wf_pass < 0.8 else '✅'} |

### Hallucination Results ({len(hallucination_results)} cases)
- Detected: {sum(1 for r in hallucination_results if r.hallucination_detected)}
- Clean: {sum(1 for r in hallucination_results if not r.hallucination_detected)}

### Tool Invocation ({len(tool_results)} tasks)
- Pass: {sum(1 for r in tool_results if r.status == EvalStatus.PASS)}
- Warn: {sum(1 for r in tool_results if r.status == EvalStatus.WARN)}
- Fail: {sum(1 for r in tool_results if r.status == EvalStatus.FAIL)}

### Multi-Agent Workflows ({len(workflow_results)} runs)
- Pass: {sum(1 for r in workflow_results if r.status == EvalStatus.PASS)}
- Issues: {sum(len(r.issues) for r in workflow_results)}
"""
    Path(path).write_text(md)
    console.print(f"[dim]GitHub summary → {path}[/dim]")

from typing import Optional
