import pytest

from triage_agent.tools import (
    TOOLS, ToolError, call_tool, check_network_iocs, get_report, lookup_hash, map_attack,
    tools_schema, validate_args,
)


def test_get_report_returns_fixture(cases):
    report = get_report("SMP-001")
    assert report == cases["C001"]["report"]


def test_get_report_unknown_sample():
    with pytest.raises(ToolError, match="unknown sample_id"):
        get_report("SMP-999")


def test_lookup_hash_known_malicious(cases):
    out = lookup_hash(cases["C001"]["report"]["sha256"])
    assert out["known"] is True
    assert out["reputation"] == "malicious"
    assert out["family"] == "GrayFinch"


def test_lookup_hash_unknown(cases):
    out = lookup_hash(cases["C012"]["report"]["sha256"])
    assert out == {"sha256": cases["C012"]["report"]["sha256"], "known": False,
                   "reputation": "unknown", "family": None}


@pytest.mark.parametrize("bad", ["", "abc", "Z" * 64, "A" * 64])
def test_lookup_hash_rejects_malformed(bad):
    with pytest.raises(ToolError):
        lookup_hash(bad)


def test_map_attack_maps_and_reports_unmapped():
    out = map_attack(["encrypts_files", "writes_temp_file"])
    assert [t["technique"] for t in out["techniques"]] == ["T1486"]
    assert out["unmapped"] == ["writes_temp_file"]


def test_map_attack_requires_behaviors():
    with pytest.raises(ToolError):
        map_attack([])


def test_check_network_iocs_reputation():
    out = check_network_iocs(["203.0.113.66", "telemetry.contoso.example", "never-seen.test"])
    assert [r["reputation"] for r in out["results"]] == ["malicious", "benign", "unknown"]


def test_validate_args_flags_missing_extra_and_wrong_type():
    assert validate_args("lookup_hash", {}) == ["missing required arg: sha256"]
    assert validate_args("lookup_hash", {"sha256": "x", "extra": 1}) == ["unexpected arg: extra"]
    assert validate_args("map_attack", {"behaviors": "encrypts_files"}) == ["arg behaviors has wrong type: str"]
    assert validate_args("rm_rf", {}) == ["unknown tool: rm_rf"]


def test_call_tool_validates_before_running():
    with pytest.raises(ToolError, match="missing required arg"):
        call_tool("get_report", {})


def test_schema_is_tool_calling_format():
    schema = tools_schema()
    assert {s["function"]["name"] for s in schema} == set(TOOLS)
    for s in schema:
        assert s["type"] == "function"
        assert s["function"]["parameters"]["additionalProperties"] is False
