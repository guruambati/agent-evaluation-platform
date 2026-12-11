# Working in this repo

- Install: `pip install -e ".[dev]"`. Tests: `pytest`. Eval: `agent-eval run && agent-eval gate`.
- Any change to `prompts/`, `src/triage_agent/` or tool schemas must be followed by an
  eval run; paste the gate table into the PR.
- Never edit `datasets/golden/*.jsonl` expected values to make a run pass.
- `baselines/main.json` changes only in a PR whose purpose is moving the baseline.
- Prefer deterministic scorers. Use the LLM judge only for free text, and only enforce
  it when `agent-eval calibrate` says it is trusted.
- Skills for common tasks live in `.claude/skills/`.
