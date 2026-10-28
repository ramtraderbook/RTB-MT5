"""The test suite's own temporary storage is retained only for failures.

`pyproject.toml` sets `tmp_path_retention_policy = "failed"`. Under pytest's
documented semantics a passing test's `tmp_path` is removed when the test
finishes, and the whole session basetemp is removed when every test passed
and no `--basetemp` was given. Directories made with `tmp_path_factory.mktemp`
and files written elsewhere are NOT covered by the per-test removal, and a
user-supplied `--basetemp` is never removed at session end, so this is test
hygiene, not production cleanup.

The behavioural check runs a tiny throwaway project in a subprocess with the
repository's own retention settings, so it observes what pytest actually does
with them rather than restating the configuration.
"""

from __future__ import annotations

import subprocess
import sys
import tomllib
from pathlib import Path

import pytest

_REPOSITORY_ROOT = Path(__file__).resolve().parents[2]
_RETENTION_KEYS = ("tmp_path_retention_policy", "tmp_path_retention_count")


def _repository_retention() -> dict[str, object]:
    with (_REPOSITORY_ROOT / "pyproject.toml").open("rb") as stream:
        options = tomllib.load(stream)["tool"]["pytest"]["ini_options"]
    return {key: options[key] for key in _RETENTION_KEYS if key in options}


def test_the_repository_keeps_only_failed_test_temporaries(request: pytest.FixtureRequest) -> None:
    assert request.config.getini("tmp_path_retention_policy") == "failed"


def test_a_passing_tmp_path_is_removed_and_a_failing_one_is_kept(tmp_path: Path) -> None:
    project = tmp_path / "project"
    project.mkdir()
    ini = ["[pytest]"] + [f"{key} = {value}" for key, value in _repository_retention().items()]
    (project / "pytest.ini").write_text("\n".join(ini) + "\n", encoding="utf-8")
    (project / "test_probe.py").write_text(
        "def test_passes(tmp_path):\n"
        "    (tmp_path / 'marker').write_text('kept only on failure')\n"
        "\n"
        "def test_fails(tmp_path):\n"
        "    (tmp_path / 'marker').write_text('kept only on failure')\n"
        "    assert False\n",
        encoding="utf-8",
    )
    basetemp = tmp_path / "basetemp"
    completed = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider",
         f"--basetemp={basetemp}", "test_probe.py"],
        cwd=project, capture_output=True, text=True, timeout=120, check=False,
    )

    assert completed.returncode == 1, completed.stdout + completed.stderr
    assert "1 failed, 1 passed" in completed.stdout
    assert not (basetemp / "test_passes0").exists()
    assert (basetemp / "test_fails0" / "marker").read_text() == "kept only on failure"
