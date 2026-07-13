# 🤖 Agent Evaluation Platform

Evaluation harness for AI agents — hallucination detection, tool invocation correctness, multi-agent workflow validation, regression tracking, and GitHub Actions CI integration.

![Python](https://img.shields.io/badge/Python-3.10%2B-yellow) ![pytest](https://img.shields.io/badge/9%20tests-passing-green) ![CI](https://img.shields.io/badge/GitHub%20Actions-integrated-blue)

---

## What's Evaluated

| Dimension | Implementation | Notes |
|-----------|----------------|-------|
| **Hallucination detection** | Regex pattern matching + ground-truth token overlap | Heuristic — see note |
| **Tool call correctness** | Expected vs actual tools, required arg validation | Real logic |
| **Multi-agent handoffs** | Agent sequencing, handoff accuracy, completion rate | Real scoring |
| **Regression tracking** | Snapshot comparison with per-metric thresholds | Real persistence |
| **GitHub Actions gate** | Fails PR if `regression_report.json` shows regression | Real CI |
| **Agent steps** | `simulate_agent_step()` with async timing | Simulated execution |

> **Hallucination detector note:** The current implementation uses **heuristic pattern matching** (suspicious citation patterns, ground-truth token overlap). In production this should be replaced with an NLI model or LLM-as-judge call — the interface and test suite are designed for that swap. See `src/evaluators/core.py` line 61.

> **Agent simulation note:** `simulate_agent_step()` uses `asyncio.sleep` to model realistic latency. The evaluation logic (handoff scoring, completion rate, issue detection) is real and works identically with live agent calls.

---

## Quickstart

```bash
pip install -r requirements.txt

python eval.py --model agent-v2.0
python eval.py --model agent-v2.0 --compare agent-v1.0   # regression check
python eval.py --model agent-v2.0 --fast                  # CI mode
```

---

## GitHub Actions Integration

```yaml
- name: Evaluate agent
  run: python eval.py --model agent-${{ github.sha }} --fast --summary "$GITHUB_STEP_SUMMARY"

- name: Fail PR on regression
  run: |
    python3 -c "
    import json, sys
    data = json.load(open('regression_report.json'))
    sys.exit(1 if data['has_regressions'] else 0)
    "
```

---

## Plugging in a Real Agent

```python
# Replace simulate_agent_step() with calls to your real agent:
from your_agent import run_agent

async def real_agent_step(agent_id, role, prompt, tools, handoff_to):
    t0 = time.perf_counter()
    result = await run_agent(prompt=prompt, tools=tools)
    return AgentStep(
        agent_id=agent_id, role=role,
        input_tokens=result.input_tokens,
        output_tokens=result.output_tokens,
        tool_calls=[ToolCall(name=t.name, arguments=t.args) for t in result.tool_calls],
        handoff_to=handoff_to,
        latency_ms=(time.perf_counter() - t0) * 1000,
    )
```

---

## Upgrading Hallucination Detection

```python
# src/evaluators/core.py — replace heuristic with LLM-as-judge:
async def detect_hallucination_llm(prompt, response, ground_truth=None):
    judge_prompt = f"""Does this response contain hallucinations?
    Question: {prompt}
    Response: {response}
    {f'Ground truth: {ground_truth}' if ground_truth else ''}
    Answer JSON: {{"hallucinated": bool, "confidence": float, "reason": str}}"""

    result = await openai_client.chat.completions.create(
        model="gpt-4o-mini",
        messages=[{"role": "user", "content": judge_prompt}],
        response_format={"type": "json_object"},
    )
    return json.loads(result.choices[0].message.content)
```

---

## Regression Thresholds

| Metric | Threshold | Direction |
|--------|-----------|-----------|
| Pass rate | −5% | Higher is better |
| Hallucination rate | +5% | Lower is better |
| Tool correctness | −8% | Higher is better |
| Mean latency | +20% | Lower is better |
