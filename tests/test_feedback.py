import json

import pytest

from evals.feedback import promote_trace
from evals.runner import load_cases, run_eval
from triage_agent.models import ReferencePolicy
from triage_agent.paths import DATA_DIR

TRACE = json.loads((DATA_DIR / "production_traces" / "INC-2026-0412.json").read_text())


def test_promote_adds_case_with_provenance(tmp_data_dir):
    case = promote_trace(TRACE, tmp_data_dir)
    assert case["case_id"] == "P001"
    assert case["provenance"] == "production:INC-2026-0412"
    assert case["expected"]["verdict"] == "suspicious"
    assert case["expected"]["techniques"] == ["T1562.001"]
    assert case["constraints"]["required_tools"] == ["get_report", "lookup_hash", "map_attack", "check_network_iocs"]


def test_promoted_miss_now_fails_the_eval(tmp_data_dir):
    promote_trace(TRACE, tmp_data_dir)
    run = run_eval(ReferencePolicy(), data_dir=tmp_data_dir)
    prod = next(c for c in run["cases"] if c["case_id"] == "P001")
    verdict = next(s for s in prod["scores"] if s["name"] == "verdict")
    assert not verdict["passed"]  # the production bug is now a visible regression case
    assert len(load_cases(data_dir=tmp_data_dir)) == 31


def test_duplicate_promotion_rejected(tmp_data_dir):
    promote_trace(TRACE, tmp_data_dir)
    with pytest.raises(ValueError, match="already in"):
        promote_trace(TRACE, tmp_data_dir)


@pytest.mark.parametrize("mutate,msg", [
    (lambda t: t["analyst_label"].update(verdict="dunno"), "analyst verdict"),
    (lambda t: t["report"].pop("signer"), "missing keys"),
    (lambda t: t["report"].update(sha256="xyz"), "valid SHA-256"),
])
def test_bad_traces_rejected(tmp_data_dir, mutate, msg):
    trace = json.loads(json.dumps(TRACE))
    mutate(trace)
    with pytest.raises(ValueError, match=msg):
        promote_trace(trace, tmp_data_dir)
