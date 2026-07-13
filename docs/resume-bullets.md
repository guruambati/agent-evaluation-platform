# Resume Bullets — Agent Evaluation Platform

## Senior level
- Built comprehensive AI agent evaluation platform covering hallucination detection, tool invocation correctness, multi-agent handoff validation, and version regression tracking; integrated as GitHub Actions PR gate blocking deployments on metric regressions
- Designed extensible hallucination detector using pattern matching and ground-truth token overlap with documented upgrade path to NLI/LLM-as-judge; evaluation interface unchanged by underlying detector swap
- Implemented multi-agent workflow evaluator scoring agent sequencing, handoff accuracy, and completion rate across arbitrary workflow definitions; surfaces choreography bugs invisible to single-agent testing

## Mid level
- Developed Python agent evaluation harness validating hallucination rate, tool call correctness, and multi-agent workflow completion; regression tracking blocks CI on >5% pass rate drop or >8% tool correctness drop
- Built GitHub Actions evaluation pipeline generating step summaries and regression reports; sys.exit(1) on detected regressions gates model releases automatically

## Technical summary line
**Agent Evaluation Platform:** Python · asyncio · Rich · pytest · GitHub Actions · LLM evaluation · hallucination detection · regression tracking
