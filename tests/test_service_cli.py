import json

from fastapi.testclient import TestClient

from evals.cli import main
from service.app import app

client = TestClient(app)


def test_healthz():
    r = client.get("/healthz")
    assert r.status_code == 200 and r.json()["samples"] >= 30


def test_triage_endpoint():
    r = client.post("/v1/triage", json={"sample_id": "SMP-012"})
    assert r.status_code == 200
    body = r.json()
    assert body["verdict"] == "malicious"
    assert body["techniques"] == ["T1486", "T1490"]


def test_triage_unknown_sample_404():
    assert client.post("/v1/triage", json={"sample_id": "nope"}).status_code == 404


def test_triage_validates_body():
    assert client.post("/v1/triage", json={}).status_code == 422


def test_metrics_exposed():
    client.post("/v1/triage", json={"sample_id": "SMP-001"})
    text = client.get("/metrics").text
    assert "triage_latency_seconds_bucket" in text
    assert 'triage_verdicts_total{verdict="malicious"}' in text


def test_cli_run_and_gate(tmp_path, monkeypatch):
    from triage_agent.paths import REPO_ROOT
    monkeypatch.chdir(REPO_ROOT)
    out = tmp_path / "run.json"
    summary = tmp_path / "summary.md"
    assert main(["run", "--out", str(out)]) == 0
    assert json.loads(out.read_text())["metrics"]["safety_violations"] == 0
    assert main(["gate", "--results", str(out), "--summary", str(summary)]) == 0
    assert "Eval gate: PASSED" in summary.read_text()


def test_cli_gate_fails_naive(tmp_path, monkeypatch):
    from triage_agent.paths import REPO_ROOT
    monkeypatch.chdir(REPO_ROOT)
    out = tmp_path / "naive.json"
    main(["run", "--model", "naive-v0", "--out", str(out)])
    assert main(["gate", "--results", str(out)]) == 1


def test_cli_calibrate(monkeypatch, capsys):
    from triage_agent.paths import REPO_ROOT
    monkeypatch.chdir(REPO_ROOT)
    assert main(["calibrate", "--strict"]) == 0
    assert "judge trusted for gating: True" in capsys.readouterr().out
