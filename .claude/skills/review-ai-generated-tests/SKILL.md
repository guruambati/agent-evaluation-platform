---
name: review-ai-generated-tests
description: Review pytest code written by an AI assistant before it is merged. Use when a PR adds or changes generated tests, or when asked to check tests for hallucinated assertions, duplicates or flakiness.
---

# Review AI-generated tests

Generated tests often pass while proving nothing. Check them the same way every time.

## Steps

1. Static audit:
   `python -m test_quality audit <test files or folders>`
   Any `error` finding (no assertion, tautology, undefined name) blocks the PR.
   `warning` findings (weak assertion, duplicate) need a reason to keep.
2. Mutation check by hand for each new test: break the code under test in the way
   the test claims to catch (flip a condition, change a constant). Run the test.
   If it still passes, the test is not testing what its name says.
3. Flake check: run the new tests 5 times on the same commit and compare:
   `for i in 1 2 3 4 5; do pytest <files> --junitxml=results/run_$i.xml; done`
   `python -m test_quality flaky results/run_*.xml`
   Any test marked `flaky` blocks the PR.
4. Check that expected values come from a spec, a fixture or a hand calculation,
   not from running the code and pasting its output back into the assertion.

## Report

List each test as keep, fix or delete, with one line of reason.
