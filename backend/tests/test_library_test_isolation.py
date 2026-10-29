"""The conftest guard watches the real program library for added, removed or changed files.

`conftest._program_library_root_untouched` fails any test that changes the
real strategy library root. These checks pin the two things it relies on: the
path it watches is the one production writes to by default, and its snapshot
notices a file being added or removed, or a change of its size or modification
time (metadata only; a rewrite that keeps both is not detected). They run against a
temporary root only; nothing here touches the real library.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from rtb.mcp.session import DEFAULT_STRATEGY_LIBRARY_ROOT
from tests.conftest import PROGRAM_LIBRARY_ROOT, snapshot_library_root


def test_the_guard_watches_the_production_default_library_root() -> None:
    assert PROGRAM_LIBRARY_ROOT.resolve() == DEFAULT_STRATEGY_LIBRARY_ROOT.resolve()


def test_an_absent_root_snapshots_as_empty(tmp_path) -> None:
    assert snapshot_library_root(tmp_path / "missing") == {}


def test_the_snapshot_changes_when_a_file_is_added_rewritten_or_removed(tmp_path) -> None:
    root = tmp_path / "strategy-library"
    descriptor = root / "origins" / "a.json"
    descriptor.parent.mkdir(parents=True)
    descriptor.write_text("{}", encoding="utf-8")
    original = snapshot_library_root(root)
    assert original == {"origins/a.json": (2, descriptor.stat().st_mtime_ns)}

    added = root / "sources" / "blob"
    added.parent.mkdir()
    added.write_bytes(b"x")
    assert snapshot_library_root(root) != original
    added.unlink()
    assert snapshot_library_root(root) == original

    descriptor.write_text('{"k":1}', encoding="utf-8")
    assert snapshot_library_root(root) != original

    descriptor.unlink()
    assert snapshot_library_root(root) == {}


def test_a_same_size_rewrite_is_detected_by_its_modification_time(tmp_path) -> None:
    root = tmp_path / "strategy-library"
    descriptor = root / "a.json"
    root.mkdir()
    descriptor.write_text("{}", encoding="utf-8")
    original = snapshot_library_root(root)
    stamp = descriptor.stat().st_mtime_ns
    descriptor.write_text("[]", encoding="utf-8")
    os.utime(descriptor, ns=(stamp + 1_000_000_000, stamp + 1_000_000_000))
    assert snapshot_library_root(root) != original


def _integrity_probe(project: Path, case: str, fixture_source: str | None = None):
    """Exercise the real shared fixtures, only against synthetic protected paths."""
    project.mkdir()
    source = fixture_source
    if source is None:
        source = Path(__file__).with_name("conftest.py").read_text(encoding="utf-8")
    (project / "shared_conftest.py").write_text(source, encoding="utf-8")
    (project / "pytest.ini").write_text("[pytest]\n", encoding="utf-8")
    (project / "conftest.py").write_text(
        "from pathlib import Path\n"
        "import shared_conftest as shared\n"
        "pytest_plugins = ('shared_conftest',)\n"
        "def pytest_configure(config):\n"
        "    repo = Path(__file__).parent / 'repository'\n"
        "    (repo / 'backend/tests').mkdir(parents=True)\n"
        "    (repo / 'config').mkdir()\n"
        "    (repo / 'config/active-research.json').write_text('{}')\n"
        "    shared.__file__ = str(repo / 'backend/tests/conftest.py')\n"
        "    shared.PROGRAM_LIBRARY_ROOT = repo / 'library'\n"
        "    shared.PROGRAM_LIBRARY_ROOT.mkdir()\n"
        "    (shared.PROGRAM_LIBRARY_ROOT / 'existing').write_text('retained')\n",
        encoding="utf-8",
    )
    bodies = {
        "stat": (
            "    monkeypatch.setattr(Path, 'stat', fail)\n"
            "    with pytest.raises(OSError, match='probe'):\n"
            "        Path('unused').stat()\n"
        ),
        "realpath": (
            "    monkeypatch.setattr(os.path, 'realpath', fail)\n"
            "    with pytest.raises(OSError, match='probe'):\n"
            "        os.path.realpath('unused')\n"
        ),
        "writes": (
            "    (tmp_path / 'payload').write_text('temporary')\n"
            "    monkeypatch.setattr(os, 'unlink', forbid)\n"
            "    with pytest.raises(AssertionError, match='probe'):\n"
            "        os.unlink('unused')\n"
        ),
        "library": "    (shared.PROGRAM_LIBRARY_ROOT / 'unexpected').write_text('changed')\n",
        "binding": (
            "    binding = Path(shared.__file__).parents[2] / 'config/active-research.json'\n"
            "    binding.write_text('changed')\n"
        ),
    }
    (project / "test_probe.py").write_text(
        "import os\nfrom pathlib import Path\nimport pytest\nimport shared_conftest as shared\n"
        "def fail(*args, **kwargs):\n    raise OSError('probe')\n"
        "def forbid(*args, **kwargs):\n    raise AssertionError('probe')\n"
        "def test_probe(monkeypatch, tmp_path):\n" + bodies[case],
        encoding="utf-8",
    )
    result = subprocess.run(
        [sys.executable, "-B", "-m", "pytest", "-q", "-p", "no:cacheprovider",
         "--basetemp", str(project / "pytest"), "test_probe.py"],
        cwd=project, capture_output=True, text=True, timeout=60, check=False,
    )
    # Persist subprocess attribution through the outer launcher's captured output.
    print(json.dumps({"case": case, "exit": result.returncode,
                      "stdout": result.stdout, "stderr": result.stderr}))
    return result


@pytest.mark.parametrize("case", ["stat", "realpath", "writes"])
def test_integrity_snapshots_follow_normal_monkeypatch_cleanup(tmp_path, case) -> None:
    result = _integrity_probe(tmp_path / "probe", case)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "1 passed" in result.stdout


@pytest.mark.parametrize("case", ["library", "binding"])
def test_integrity_snapshots_still_reject_synthetic_mutation(tmp_path, case) -> None:
    result = _integrity_probe(tmp_path / "probe", case)
    assert result.returncode == 1, result.stdout + result.stderr
    message = "test wrote into the real program strategy library" if case == "library" else (
        "research binding changed during test")
    assert message in result.stdout
    assert "1 passed" in result.stdout and "1 error" in result.stdout
