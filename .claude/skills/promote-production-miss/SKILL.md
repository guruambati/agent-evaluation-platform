---
name: promote-production-miss
description: Add a production triage mistake to the golden eval set. Use when an analyst overturns the agent's verdict and wants it covered by the CI eval gate.
---

# Promote a production miss into the eval set

Every production mistake becomes a permanent regression case, so the same mistake
cannot ship twice.

## Steps

1. Get the incident trace as JSON with `incident_id`, `report` and `analyst_label`
   (see `datasets/production_traces/INC-2026-0412.json` for the format).
2. Check it before promoting:
   - the analyst label is one of `malicious`, `suspicious`, `benign`
   - the SHA-256 is 64 lowercase hex characters
   - the report contains no customer names, hostnames or file paths. If it does,
     stop and ask for a sanitised copy.
3. Promote it: `agent-eval promote <trace.json>`
4. Run the eval: `agent-eval run --out results/run.json && agent-eval gate`
5. The new case will usually fail. That is expected; it is the bug. Open a PR with
   the new case and the gate output, and link the incident.
6. Do not update `baselines/main.json` in the same PR. The baseline moves only after
   a fix makes the new case pass and a reviewer approves.

## Never

- Edit `expected` to match what the agent said.
- Promote a trace without an analyst label.
- Delete existing golden cases to make the gate pass.
