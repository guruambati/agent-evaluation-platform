---
name: triage-ci-failure
description: Triage a failed CI test run. Use when a pipeline fails and someone asks whether it is a real regression, a flaky test, an infra problem or a broken test.
---

# Triage a CI failure

The label comes from the deterministic triage script, not from your judgment.
Your job is to run it, check the evidence, and write a short summary a human can act on.

## Steps

1. Get the JUnit XML for the failed run (CI artifact `junit.xml`, or run
   `pytest --junitxml=results/junit.xml`).
2. If the failure might be flaky, rerun the failing tests on the same commit at least 5 times:
   `for i in 1 2 3 4 5; do pytest <failing tests> --junitxml=results/rerun_$i.xml; done`
3. Run the triage script:
   `python -m test_quality triage results/junit.xml --history results/rerun_*.xml`
4. For each failure, read the label and evidence it returns. Open the failing test and
   the code under test to confirm.
5. Write the summary (format below).

## Rules

- Do not change a label unless you can cite evidence the script did not see
  (for example, a known outage, or a commit that changed the asserted value).
  If you do change one, say what the script said, what you changed it to, and why.
- Never label a failure `flaky` from a single run. Flaky needs reruns on the same commit.
- Never retry a `product_regression` until it passes and call it fixed.
- If the script's label and the code disagree, report both and ask a human.

## Summary format

```
CI run <id> on <commit>: <N> failures
- <test id>: <label> (<confidence>) - <one-line evidence> - <suggested owner/action>
Recommended action: <block release | rerun | fix test | escalate infra>
```
