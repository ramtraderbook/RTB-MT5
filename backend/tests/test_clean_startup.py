"""Fresh-interpreter regressions for provider-free composition roots."""

from __future__ import annotations

import subprocess
import sys

import pytest


@pytest.mark.parametrize(
    "probe",
    (
        "import rtb.requests",
        "from rtb.api.app import create_app; assert callable(create_app)",
    ),
)
def test_provider_free_imports_succeed_in_a_fresh_interpreter(probe: str) -> None:
    """Pytest's shared module cache must not conceal startup import cycles."""
    completed = subprocess.run(
        [sys.executable, "-c", probe],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )

    assert completed.returncode == 0, (
        f"fresh-interpreter probe failed: {probe!r}\n"
        f"stdout={completed.stdout!r}\nstderr={completed.stderr!r}"
    )
