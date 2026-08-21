from __future__ import annotations

import tomllib
from pathlib import Path

import yaml

ROOT = Path(__file__).parents[2]


def test_python_lock_and_scoped_type_gate_are_explicit() -> None:
    config = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))

    assert config["project"]["requires-python"] == ">=3.14,<3.15"
    assert "pyright==1.1.411" in config["project"]["optional-dependencies"]["dev"]
    assert config["tool"]["pyright"] == {
        "include": ["backend/src/rtb/telemetry"],
        "extraPaths": ["backend/src"],
        "pythonVersion": "3.14",
        "pythonPlatform": "Windows",
        "typeCheckingMode": "standard",
    }
    assert "format" not in config["tool"]["ruff"]

    lock = (ROOT / "uv.lock").read_text(encoding="utf-8")
    assert 'requires-python = "==3.14.*"' in lock
    assert "sha256:" in lock


def test_windows_ci_runs_every_declared_gate_and_isolates_real_mt5() -> None:
    workflow_path = ROOT / ".github" / "workflows" / "ci.yml"
    workflow = workflow_path.read_text(encoding="utf-8")
    parsed = yaml.safe_load(workflow)
    triggers = parsed.get("on", parsed.get(True))

    for command in (
        "uv lock --check",
        "uv sync --locked --all-extras",
        "python -m pytest -q backend/tests/test_ci_migrations.py",
        "python -m pytest -q",
        "ruff check backend/src backend/tests",
        "pyright --project pyproject.toml",
        "npm ci",
        "npm test",
        "npm run lint",
        "npm run build",
        "npm run test:e2e",
    ):
        assert command in workflow
    assert "windows-latest" in workflow
    assert 'python-version: "3.14"' in workflow
    assert 'node-version: "24"' in workflow
    assert set(triggers) == {"workflow_dispatch"}
    assert "pull_request" not in triggers
    assert "push" not in triggers
    dispatch_inputs = triggers["workflow_dispatch"]["inputs"]
    assert dispatch_inputs["run_real_mt5"] == {
        "description": "Run the isolated demo-terminal test lane",
        "required": False,
        "default": False,
        "type": "boolean",
    }
    assert "runs-on: [self-hosted, Windows, rtb-mt5-demo]" in workflow
    assert '-m "mt5live or real_terminal"' in workflow
    assert "ruff format" not in workflow
