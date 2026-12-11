import textwrap

from test_quality.assertion_audit import audit_source
from test_quality.flaky import TestOutcome, detect_flaky, parse_junit
from test_quality.triage import triage_failures

GENERATED = textwrap.dedent('''
    from app import add

    def test_runs():
        add(1, 2)

    def test_always_true():
        assert True

    def test_self_compare():
        x = add(1, 2)
        assert x == x

    def test_truthy_only():
        assert add(1, 2)

    def test_hallucinated_helper():
        assert verify_sum(add(1, 2), 3)

    def test_good():
        assert add(1, 2) == 3

    def test_good_copy():
        assert add(1, 2) == 3

    def test_raises():
        import pytest
        with pytest.raises(TypeError):
            add("a", 1)

    def test_mock(mocker):
        m = mocker.Mock()
        m(1)
        m.assert_called_once_with(1)
''')


def kinds(findings, test):
    return {f.kind for f in findings if f.test == test}


def test_audit_finds_each_problem():
    f = audit_source(GENERATED, "gen.py", fixtures={"mocker"})
    assert kinds(f, "test_runs") == {"no_assertion"}
    assert kinds(f, "test_always_true") == {"tautology"}
    assert kinds(f, "test_self_compare") == {"tautology"}
    assert kinds(f, "test_truthy_only") == {"weak_assertion"}
    assert "undefined_name" in kinds(f, "test_hallucinated_helper")
    assert kinds(f, "test_good_copy") == {"duplicate"}


def test_audit_accepts_good_tests():
    f = audit_source(GENERATED, "gen.py", fixtures={"mocker"})
    for name in ("test_good", "test_raises", "test_mock"):
        assert kinds(f, name) == set(), name


def test_audit_passes_this_repos_own_tests():
    from pathlib import Path
    from test_quality.assertion_audit import audit_paths
    errors = [x for x in audit_paths([Path(__file__).parent]) if x.severity == "error"]
    assert errors == []


JUNIT = """<testsuite>
  <testcase classname="t.api" name="test_ok" time="0.1"/>
  <testcase classname="t.api" name="test_fail" time="0.2"><failure message="AssertionError: assert 2 == 3"/></testcase>
  <testcase classname="t.api" name="test_err" time="0.2"><error message="ConnectionError: Connection refused"/></testcase>
  <testcase classname="t.api" name="test_skip"><skipped message="no gpu"/></testcase>
</testsuite>"""


def test_parse_junit():
    outcomes = {o.test_id: o.outcome for o in parse_junit(JUNIT)}
    assert outcomes == {"t.api::test_ok": "passed", "t.api::test_fail": "failed",
                        "t.api::test_err": "error", "t.api::test_skip": "skipped"}


def test_detect_flaky():
    runs = [
        [TestOutcome("a", "passed"), TestOutcome("b", "failed"), TestOutcome("c", "failed")],
        [TestOutcome("a", "passed"), TestOutcome("b", "passed"), TestOutcome("c", "failed")],
        [TestOutcome("a", "passed"), TestOutcome("b", "passed"), TestOutcome("c", "failed")],
    ]
    status = {r.test_id: (r.status, r.failures) for r in detect_flaky(runs)}
    assert status == {"a": ("stable_pass", 0), "b": ("flaky", 1), "c": ("stable_fail", 3)}


def test_triage_labels():
    failures = [
        TestOutcome("infra", "error", "httpx.ConnectTimeout: timed out"),
        TestOutcome("flaky", "failed", "AssertionError: assert 1 == 2"),
        TestOutcome("broken", "error", "NameError: name 'clinet' is not defined"),
        TestOutcome("real", "failed", "AssertionError: verdict benign != malicious"),
    ]
    history = detect_flaky([[TestOutcome("flaky", "passed")]] * 4 + [[TestOutcome("flaky", "failed")]])
    labels = {t.test_id: t.label for t in triage_failures(failures, history)}
    assert labels == {"infra": "infra", "flaky": "flaky", "broken": "test_bug", "real": "product_regression"}


def test_triage_never_calls_single_failure_flaky():
    t = triage_failures([TestOutcome("x", "failed", "AssertionError")], history=None)
    assert t[0].label == "product_regression"
