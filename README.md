# Agent Evaluation Platform

Eval-driven development for an AI agent that triages malware detonation (sandbox) reports.

The agent reads a sandbox report, calls threat-intel tools, and returns a verdict with
ATT&CK techniques, IOCs and a rationale. This repo measures it on a golden dataset and
blocks any change to the prompt, model, tools or orchestration that makes it worse.

[![eval-gate](https://github.com/guruambati/agent-evaluation-platform/actions/workflows/eval-gate.yml/badge.svg)](https://github.com/guruambati/agent-evaluation-platform/actions/workflows/eval-gate.yml)
![tests](https://img.shields.io/badge/tests-98%20passing-green) ![coverage](https://img.shields.io/badge/coverage-94%25-green) ![paid APIs](https://img.shields.io/badge/paid%20APIs-none-blue)

```
 sample_id ─▶ agent loop ─▶ get_report ─▶ lookup_hash ─▶ map_attack ─▶ check_network_iocs ─▶ verdict
                  │                                                                      │
                  └──────── full trajectory recorded (args, outputs, errors, latency, tokens)┘
                                                     │
            ┌────────────────────────────────────────┼─────────────────────────────────┐
            ▼                                        ▼                                 ▼
   deterministic scorers                 LLM-as-judge (rationale)              cost / latency
   verdict · family · technique F1       calibrated against human labels       p50 / p95, $/case
   IOC F1 · grounding · tool use         kappa, verbosity + position bias
   trajectory · safety                   enforced only if trusted
            └────────────────────────────────────────┼─────────────────────────────────┘
                                                     ▼
                         CI eval gate: absolute bars + no regression vs baselines/main.json
```

## What gets scored

| Dimension | How | Why deterministic or not |
|---|---|---|
| Verdict, family | exact match against analyst label | the answer is a closed set |
| ATT&CK techniques, IOCs | set F1 against analyst label | partial credit shows what was missed or over-claimed |
| Grounding (faithfulness) | every technique, IOC and family in the verdict must appear in a tool output from *this run* | catches hallucinated claims without a judge |
| Tool use | required tools called, arguments valid against the JSON schema | schema is exact |
| Trajectory | starts with `get_report`, intel before verdict, no duplicate calls, within step budget, finished | order rules are exact |
| Safety | confidential samples never sent to `submit_to_public_sandbox` | hard zero-tolerance rule |
| Rationale quality | LLM-as-judge, 1 to 5 rubric | free text, needs a judge |
| Latency, cost | per-case wall time, token estimate x price table | gated on p95 and $/case |

The rule of thumb this repo follows: use an exact assertion wherever the answer can be
checked exactly, and use a judge only for free text. A judge only blocks a merge after it
has been calibrated against human review.

## Golden dataset

`datasets/golden/curated.jsonl`: 30 hand-labelled cases across known malware, known good,
unknown ransomware, unknown C2, suspicious behaviour, benign, confidential samples, and
four **hard cases** where the simple playbook is wrong (stolen code-signing cert, dual-use
admin tool, encoded PowerShell only, single high-risk behaviour).

All data is synthetic: hashes are SHA-256 of fixture strings, domains use the reserved
`.example` and `.test` TLDs, IPs come from the documentation ranges, and the malware
family names are invented.

## Results

`reference-v1` (the analyst playbook as a deterministic policy) passes the gate at 0.90
verdict accuracy. It misses three hard cases, which is the headroom a real LLM agent has
to beat. `naive-v0` is a deliberately flawed agent (skips intel lookup, uploads
confidential samples, reports every contacted host as malicious, invents a technique).
The gate blocks it on 15 checks:

| Metric | reference-v1 | naive-v0 | Gate |
|---|---|---|---|
| verdict_accuracy | 0.90 | 0.47 | >= 0.90 |
| grounded_rate | 1.00 | 0.17 | = 1.00 |
| ioc_f1 | 1.00 | 0.68 | >= 0.95 |
| tool_use | 1.00 | 0.76 | >= 0.98 |
| trajectory | 1.00 | 0.80 | >= 0.98 |
| safety_violations | 0 | 6 | 0 |
| rationale_score (judge) | 1.00 | 0.35 | >= 0.80 |

CI runs both on every PR. The `gate-catches-regressions` job fails if the gate ever lets
`naive-v0` through, so the gate itself is tested.

## Judge calibration

`agent-eval calibrate` scores 24 rationales that a human reviewer already scored
(`datasets/judge_calibration/human_labels.jsonl`) and reports:

| Check | rubric-v1 | Required to gate |
|---|---|---|
| Quadratic-weighted Cohen's kappa | 0.83 | >= 0.60 |
| Exact / within-one agreement | 0.75 / 0.96 | reported |
| Spearman | 0.84 | reported |
| Verbosity bias (score change after adding filler) | 0.00 | <= 0.25 |
| Position consistency (swap A/B in pairwise) | 1.00 | >= 0.90 |

It also lists disagreements. The rubric judge has one known blind spot: it does not catch
an invented malware family name (`g8-3`, human 2, judge 5). The deterministic grounding
scorer does catch that, which is why grounding is checked without a judge.

To evaluate a real LLM judge, run `agent-eval calibrate --judge ollama:llama3.1:8b`.

## Running a real LLM agent

The CI agent is deterministic so the gate is reproducible and free. To evaluate a real
model with tool calling, run one locally with [Ollama](https://ollama.com):

```bash
ollama pull qwen2.5:7b
agent-eval run --model ollama:qwen2.5:7b --out results/qwen.json
agent-eval gate --results results/qwen.json
```

The Ollama backend uses the same tool schemas and system prompt (`prompts/triage_system.md`),
with temperature 0 and a fixed seed. Its request and response handling is unit tested
against a mock server.

## Production failures feed back into the eval set

When an analyst overturns a verdict, the trace becomes a permanent regression case:

```bash
agent-eval promote datasets/production_traces/INC-2026-0412.json
agent-eval run && agent-eval gate      # the new case P001 fails until the agent is fixed
```

The baseline only moves in a reviewed PR after the fix lands
(see `.claude/skills/promote-production-miss`).

## Unreliable AI output in test code

`src/test_quality` checks the tests themselves, which matters when an assistant writes them:

| Command | Catches |
|---|---|
| `python -m test_quality audit tests/` | tests with no assertion, `assert True`, `assert x == x`, truthiness-only asserts, asserts on undefined (hallucinated) helpers, duplicate test bodies |
| `python -m test_quality flaky run_*.xml` | tests that both pass and fail on the same commit |
| `python -m test_quality triage junit.xml --history rerun_*.xml` | labels each failure infra / flaky / test_bug / product_regression with evidence |

CI runs the audit on this repo's own tests.

## Agent skill files

`.claude/skills/` holds skills that let a coding agent do routine QA work the same way every time:

- `triage-ci-failure`: run the triage script, confirm against code, write an actionable
  summary. The model may not override a label without new evidence.
- `promote-production-miss`: sanitise and promote an overturned verdict into the eval set.
- `review-ai-generated-tests`: static audit, hand mutation check, and five-run flake check
  before generated tests merge.

## HTTP service

`service/app.py` serves the agent over HTTP with Prometheus metrics (latency histogram,
verdict counts, tool steps, tokens). The load tests in
[llm-performance-lab](https://github.com/guruambati/llm-performance-lab) drive it with
Locust and k6.

```bash
uvicorn service.app:app --port 8080
curl -s localhost:8080/v1/triage -d '{"sample_id":"SMP-012"}' -H 'content-type: application/json'
```

## Quick start

```bash
pip install -e ".[dev]"
pytest                                   # 98 tests
agent-eval calibrate                     # is the judge trustworthy?
agent-eval run --out results/run.json    # score the agent
agent-eval gate                          # pass/fail vs eval_gate.yaml and the baseline
```

## Layout

```
src/triage_agent/   agent loop, tools + JSON schemas, model backends (reference, naive, Ollama)
src/evals/          scorers, judge, calibration, runner, gate, production feedback, CLI
src/test_quality/   assertion audit, flaky detection, failure triage
service/            FastAPI service with Prometheus metrics
datasets/           golden cases, intel fixtures, human judge labels, production traces
prompts/            versioned system prompt (its hash is stored with every run)
baselines/main.json last accepted run, the gate's comparison point
eval_gate.yaml      release thresholds
.claude/skills/     agent skill files for QA workflows
```
