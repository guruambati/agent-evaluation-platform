# Interview Notes — Agent Evaluation Platform

## What this project demonstrates
Evaluation harness design — the infrastructure AMD and similar companies use to qualify models before release. This maps directly to "evaluation harnesses" mentioned in AI QA job descriptions.

## Key talking points

### "How does your hallucination detector work?"
"The current implementation is a heuristic — regex patterns for suspicious citations plus ground-truth token overlap scoring. I've deliberately left clear comments and a drop-in upgrade path to an LLM-as-judge in the README. In production I'd use a cross-encoder NLI model or call GPT-4 with a structured judge prompt. The interface is the same either way."

### On tool correctness evaluation
"The tool evaluator checks three things: did the agent call the right tools, did it call them with the required arguments, and did it avoid calling unnecessary tools. Each gets a score contribution. This catches the most common agent failure mode — calling the wrong tool or omitting a required argument."

### On the GitHub Actions gate
"The CI workflow writes a regression_report.json. The last step reads it and calls sys.exit(1) if has_regressions is true. This makes regressions block the PR automatically — same pattern used in production ML pipelines."

### On multi-agent handoffs
"The handoff evaluator checks that agent A's handoff_to field matches agent B's agent_id. It scores what fraction of handoffs were correct. This catches choreography bugs — where the orchestrator routes to the wrong specialist."

## Questions they might ask

**Q: What's "LLM-as-judge" and why is it better than regex?**
You ask a capable model (GPT-4) to evaluate another model's output. It can understand semantics, not just patterns. The tradeoff is cost and latency — you're making an extra API call per evaluation. For high-stakes decisions it's worth it.

**Q: How would you build a ground-truth dataset?**
Human annotators label a sample of real queries with correct answers and expected tool calls. Store in a structured format (JSON, Hugging Face dataset). Use that as the benchmark_cases.json. Refresh quarterly as the product evolves.

**Q: How do you prevent the eval set from leaking into training?**
Keep the eval dataset in a separate private repository. Don't include it in any training data pipelines. Version it separately from the model artifacts.

**Q: How would you scale this to 10,000 eval cases?**
Parallelize with asyncio.gather (already doing this). For truly large sets: batch calls, use cheaper judge models for screening, escalate uncertain cases to the expensive judge. Cache results by prompt hash.
