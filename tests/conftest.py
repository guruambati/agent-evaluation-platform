import json
import shutil
from pathlib import Path

import pytest

from triage_agent import tools
from triage_agent.agent import Step, Trajectory
from triage_agent.paths import DATA_DIR


@pytest.fixture
def cases():
    lines = (DATA_DIR / "golden" / "curated.jsonl").read_text().splitlines()
    return {c["case_id"]: c for c in map(json.loads, lines)}


@pytest.fixture
def tmp_data_dir(tmp_path, monkeypatch):
    """Isolated copy of datasets/ so tests can add cases without touching the repo."""
    dst = tmp_path / "datasets"
    shutil.copytree(DATA_DIR, dst)
    monkeypatch.setattr(tools, "DATA_DIR", dst)
    monkeypatch.setattr("evals.feedback.DATA_DIR", dst)
    monkeypatch.setattr("evals.runner.DATA_DIR", dst)
    tools.clear_caches()
    yield dst
    tools.clear_caches()


def make_traj(steps=None, final=None, error=None) -> Trajectory:
    return Trajectory(
        sample_id="SMP-001", model="test", steps=steps or [], final=final, error=error,
        input_tokens=0, output_tokens=0, latency_ms=1.0,
    )


def step(tool, args, output=None, error=None) -> Step:
    return Step(tool, args, output, error, 0.1)


@pytest.fixture
def traj_factory():
    return make_traj


@pytest.fixture
def step_factory():
    return step


FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture
def fixtures_dir():
    return FIXTURES
