"""Repository paths. Override the data root with AGENT_EVAL_DATA_DIR."""
from __future__ import annotations

import os
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = Path(os.environ.get("AGENT_EVAL_DATA_DIR", REPO_ROOT / "datasets"))
PROMPTS_DIR = REPO_ROOT / "prompts"
