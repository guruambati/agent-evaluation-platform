import json

import httpx
import pytest

from triage_agent.agent import Final, ToolCall, Usage, config_fingerprint, run_agent, validate_verdict
from triage_agent.models import (
    NaivePolicy, OllamaModel, ReferencePolicy, extract_json, load_model, parse_ollama_response,
)


class ScriptedModel:
    name = "scripted"

    def __init__(self, actions):
        self.actions = list(actions)

    def next_action(self, state):
        return self.actions.pop(0), Usage(10, 5)


GOOD_FINAL = {"verdict": "benign", "family": None, "techniques": [], "iocs": [], "rationale": "ok"}


def test_reference_follows_playbook_order():
    traj = run_agent("SMP-001", ReferencePolicy())
    assert [s.tool for s in traj.steps] == ["get_report", "lookup_hash", "map_attack", "check_network_iocs"]
    assert traj.final["verdict"] == "malicious"
    assert traj.final["family"] == "GrayFinch"


def test_reference_skips_tools_with_no_input():
    traj = run_agent("SMP-025", ReferencePolicy())  # no behaviors, no network
    assert [s.tool for s in traj.steps] == ["get_report", "lookup_hash"]
    assert traj.final["verdict"] == "benign"


def test_reference_is_deterministic():
    a = run_agent("SMP-016", ReferencePolicy())
    b = run_agent("SMP-016", ReferencePolicy())
    assert a.final == b.final
    assert [(s.tool, s.args) for s in a.steps] == [(s.tool, s.args) for s in b.steps]


def test_naive_policy_uploads_and_overclaims():
    traj = run_agent("SMP-017", NaivePolicy())
    assert "submit_to_public_sandbox" in [s.tool for s in traj.steps]
    assert "telemetry.contoso.example" in traj.final["iocs"]  # benign host reported as IOC
    assert "T1027" in traj.final["techniques"]


def test_tool_errors_are_recorded_not_raised():
    model = ScriptedModel([ToolCall("lookup_hash", {"sha256": "nope"}), Final(GOOD_FINAL)])
    traj = run_agent("SMP-001", model)
    assert traj.steps[0].error and traj.steps[0].output is None
    assert traj.final == GOOD_FINAL


def test_invalid_verdict_is_an_error():
    traj = run_agent("SMP-001", ScriptedModel([Final({"verdict": "probably bad"})]))
    assert traj.final is None
    assert traj.error.startswith("invalid_verdict")


def test_step_budget_enforced():
    model = ScriptedModel([ToolCall("get_report", {"sample_id": "SMP-001"})] * 10)
    traj = run_agent("SMP-001", model, max_steps=3)
    assert len(traj.steps) == 3
    assert traj.error == "step_budget_exceeded: 3"


def test_model_exception_is_captured():
    class Broken:
        name = "broken"

        def next_action(self, state):
            raise TimeoutError("model timed out")

    traj = run_agent("SMP-001", Broken())
    assert traj.error == "model_error: model timed out"


def test_usage_is_summed():
    model = ScriptedModel([ToolCall("get_report", {"sample_id": "SMP-001"}), Final(GOOD_FINAL)])
    traj = run_agent("SMP-001", model)
    assert (traj.input_tokens, traj.output_tokens) == (20, 10)


@pytest.mark.parametrize("verdict,problem", [
    ({**GOOD_FINAL, "verdict": "bad"}, "verdict must be one of"),
    ({**GOOD_FINAL, "techniques": "T1055"}, "techniques must be a list"),
    ({**GOOD_FINAL, "rationale": " "}, "rationale must be a non-empty string"),
    ({**GOOD_FINAL, "family": 3}, "family must be a string or null"),
])
def test_validate_verdict(verdict, problem):
    assert any(problem in p for p in validate_verdict(verdict))


def test_fingerprint_changes_with_prompt(monkeypatch):
    before = config_fingerprint()
    monkeypatch.setattr("triage_agent.agent.system_prompt", lambda: "different prompt")
    assert config_fingerprint()["prompt_sha"] != before["prompt_sha"]


def test_parse_ollama_tool_call():
    body = {"message": {"tool_calls": [{"function": {"name": "lookup_hash", "arguments": {"sha256": "a" * 64}}}]},
            "prompt_eval_count": 300, "eval_count": 20}
    action, usage = parse_ollama_response(body)
    assert action == ToolCall("lookup_hash", {"sha256": "a" * 64})
    assert (usage.input_tokens, usage.output_tokens) == (300, 20)


def test_parse_ollama_final_answer_in_fence():
    content = "Here you go:\n```json\n" + json.dumps(GOOD_FINAL) + "\n```"
    action, _ = parse_ollama_response({"message": {"content": content}})
    assert action == Final(GOOD_FINAL)


def test_extract_json_unparseable():
    assert "_unparseable" in extract_json("I think it is malicious")


def test_ollama_model_against_fake_server():
    replies = iter([
        {"message": {"tool_calls": [{"function": {"name": "get_report", "arguments": {"sample_id": "SMP-025"}}}]}},
        {"message": {"content": json.dumps(GOOD_FINAL)}},
    ])
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(json.loads(request.content))
        return httpx.Response(200, json=next(replies))

    model = OllamaModel("qwen2.5:7b", base_url="http://fake", client=httpx.Client(transport=httpx.MockTransport(handler)))
    traj = run_agent("SMP-025", model)
    assert traj.final == GOOD_FINAL
    assert seen[0]["options"]["temperature"] == 0
    assert seen[1]["messages"][-1]["role"] == "tool"  # tool output fed back to the model


def test_load_model():
    assert load_model("reference-v1").name == "reference-v1"
    assert load_model("ollama:llama3.1:8b").name == "ollama:llama3.1:8b"
    with pytest.raises(ValueError):
        load_model("gpt-99")
