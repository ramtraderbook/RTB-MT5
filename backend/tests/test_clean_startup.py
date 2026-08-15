"""Fresh-interpreter regressions for provider-free composition roots."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

_BACKEND_SRC = Path(__file__).resolve().parents[1] / "src"


@pytest.mark.parametrize(
    ("probe_name", "probe"),
    (
        ("requests-package", "import rtb.requests"),
        (
            "api-factory",
            "\n".join(
                (
                    "from pathlib import Path",
                    "from rtb.api.app import create_app",
                    "from rtb.api.deps import ApiSettings",
                    "db_path = Path(sys.argv[1])",
                    "registry_path = Path(sys.argv[2])",
                    "settings = ApiSettings(db_path=db_path, registry_path=registry_path)",
                    "app = create_app(settings)",
                    "assert app.state.settings is settings",
                    "assert not db_path.exists()",
                    "assert not registry_path.exists()",
                )
            ),
        ),
    ),
    ids=("requests-package", "api-factory"),
)
def test_provider_free_imports_succeed_in_a_fresh_interpreter(
    probe_name: str, probe: str, tmp_path: Path
) -> None:
    """Pytest's shared module cache must not conceal startup import cycles."""
    completed = subprocess.run(
        [
            sys.executable,
            "-c",
            "\n".join(
                (
                    "import sys",
                    "from pathlib import Path",
                    "import rtb",
                    "expected_source = Path(sys.argv[3]).resolve()",
                    "assert Path(rtb.__file__).resolve().is_relative_to(expected_source)",
                    probe,
                )
            ),
            str(tmp_path / "startup.db"),
            str(tmp_path / "terminals.yaml"),
            str(_BACKEND_SRC),
        ],
        capture_output=True,
        cwd=tmp_path,
        env={**os.environ, "PYTHONPATH": str(_BACKEND_SRC)},
        text=True,
        timeout=60,
        check=False,
    )

    assert completed.returncode == 0, (
        f"fresh-interpreter probe failed: {probe_name}\n"
        f"stdout={completed.stdout!r}\nstderr={completed.stderr!r}"
    )
