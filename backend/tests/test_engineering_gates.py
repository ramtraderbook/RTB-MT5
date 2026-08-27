from __future__ import annotations

import tomllib
from pathlib import Path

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


def test_local_gates_are_documented_and_hosted_actions_are_absent() -> None:
    workflow_path = ROOT / ".github" / "workflows" / "ci.yml"
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    instructions = (ROOT / "CLAUDE.md").read_text(encoding="utf-8")
    readme_prose = " ".join(readme.split())

    for command in (
        "uv lock --check",
        "uv sync --locked --all-extras",
        "python -m pytest -q backend/tests/test_local_migration_gates.py",
        "python -m pytest -q",
        "ruff check backend/src backend/tests",
        "pyright --project pyproject.toml",
        "npm ci",
        "npm test",
        "npm run lint",
        "npm run build",
        "npm run test:e2e",
    ):
        assert command in readme
    assert not workflow_path.exists()
    assert "GitHub is used as source-code backup only" in readme_prose
    assert "hosted Actions is intentionally disabled" in readme_prose
    assert "Local gates are the sole ordinary authority" in instructions
    assert "It never migrates `research.db`." in instructions
