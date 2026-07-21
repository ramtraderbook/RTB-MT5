"""Structural no-unguarded-spawn gate for `rtb.tester` (PR1, extended
PR2).

A STANDING acceptance gate, not a one-time RED/GREEN pair — mirrors the
`TestNoTradeCapabilityExists` pattern in `test_permissions.py`. It must
keep failing the build the moment any module under
`backend/src/rtb/tester` (other than the single choke point,
`rtb/tester/process.py`) imports `subprocess`, or references the MT5
terminal/editor executable names, to spawn a process directly.

No launcher existed in the PR1 slice (Foundation + guard only), so this
scan passed vacuously against `errors.py`/`guard.py`/`__init__.py` — it
was the PR1 slice of design's "No-bypass proof" acceptance gate (spec
`tester-launch-guard`, requirement "Single choke point, no bypass").

PR2 adds `rtb/tester/process.py`, which now legitimately imports
`subprocess` — the single guarded spawn choke point. This is no longer
a vacuous pass: `TestNoUnguardedSpawnExists.
test_process_py_is_the_single_subprocess_importer` proves BOTH sides of
the claim at once — that `process.py` really is spawning something (not
just excluded from the scan without ever using the exception), and that
it is the ONLY module doing so. The scan stays in the suite unchanged
through PR3-5 (`compile.py`/`backtest.py` must never import `subprocess`
themselves — they call `process.launch()` instead) and is re-run again
once those land (tasks.md task 6.3).

This file intentionally never spells out the two executable names as a
plain substring in prose above — doing so here would trip its own scan
target's neighboring modules' docstrings if copy-pasted. The forbidden
literals themselves live only in `_EXE_LITERAL_PATTERN` below, which is
excluded from the directory it scans (this file lives in
`backend/tests/`, not `backend/src/rtb/tester/`).
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

_REPO_TESTER_SRC = Path(__file__).resolve().parents[2] / "backend" / "src" / "rtb" / "tester"

# The single future choke point (a later PR). Every other module under
# `rtb.tester` is forbidden from importing `subprocess` or referencing
# the terminal/editor executable names.
_ALLOWED_SPAWN_MODULE = "process.py"

_SUBPROCESS_IMPORT_PATTERN = re.compile(
    r"^\s*(import subprocess\b|from subprocess import\b)", re.MULTILINE
)
_EXE_LITERAL_PATTERN = re.compile(r"terminal64\.exe|metaeditor64\.exe", re.IGNORECASE)

# Broadened matcher (adversarial-review finding
# `rtb-mt5/phase2-guard-hardening`, WARNING): the two patterns above
# only ever caught `import subprocess` + a literal exe name. Every
# other way Python can spawn/execute an external program on Windows
# evaded them entirely — and the real spawn target here is
# config-derived (`approved.path`), not a code literal, so
# `os.startfile(approved.path)` would have passed both original
# patterns silently. This catches: `os.system`/`os.popen`/
# `os.startfile`/`os.spawn*`/`os.exec*`, `ctypes`/`windll` (WinAPI
# process creation), `multiprocessing.Process`, and
# `importlib.import_module("subprocess")` (a dynamic-import
# workaround for the static `import subprocess` scan above).
#
# This structural scan is a best-effort STANDING BACKSTOP, not the
# real safety boundary. The real backstops are (a) `guard.py`'s path
# canonicalization, which closes the traversal bypass this same
# review found, and (b) `process.py`'s `launch()` (PR2): it spawns
# ONLY `os.path.realpath(approved.path)`, re-verified to still be
# under the research prefix AT SPAWN TIME — never a caller-supplied
# or unchecked path. See `backend/tests/test_tester_process.py::
# TestSpawnTimeRealpathReVerification` for that re-verification's own
# coverage.
_FORBIDDEN_SPAWN_API_PATTERN = re.compile(
    r"\bos\.system\s*\("
    r"|\bos\.popen\s*\("
    r"|\bos\.startfile\s*\("
    r"|\bos\.spawn\w*\s*\("
    r"|\bos\.exec\w*\s*\("
    r"|\bctypes\b"
    r"|\bwindll\b"
    r"|\bmultiprocessing\.Process\s*\("
    r"|importlib\.import_module\(\s*[\"']subprocess[\"']\s*\)"
    # F10 (fix `phase-2-tester-hardening`): a dynamic `__import__(...)`
    # reaching for "subprocess" is just as much a bypass of the static
    # `import subprocess` scan above as `importlib.import_module(...)`
    # already covers — neither of the original two patterns catches it.
    r"|__import__\(\s*[\"']subprocess[\"']\s*\)"
)


def _scan_target_py_files(directory: Path) -> list[Path]:
    """Return every `.py` file under `directory`.

    Vacuous-pass guard (same pattern as `test_permissions.py`'s
    `_scan_target_py_files`): raises `AssertionError` if `directory` is
    missing/not a directory, or contains zero `.py` files. A scan over
    zero files vacuously passes and proves nothing.
    """
    assert directory.is_dir(), (
        f"{directory} must exist and be a directory; the structural "
        "source scan cannot prove anything if its target directory is "
        "missing."
    )
    scanned_files = list(directory.rglob("*.py"))
    assert scanned_files, (
        f"Structural source scan found zero .py files under {directory} "
        "— a scan over zero files vacuously passes and proves nothing; "
        "this must fail instead of silently green-lighting an empty scan."
    )
    return scanned_files


class TestNoUnguardedSpawnExists:
    """Standing gate: `subprocess` and the terminal/editor executable
    names are confined to the single future choke point module."""

    def test_subprocess_import_confined_to_future_choke_point(self) -> None:
        scanned_files = _scan_target_py_files(_REPO_TESTER_SRC)

        offending = [
            str(py_file)
            for py_file in scanned_files
            if py_file.name != _ALLOWED_SPAWN_MODULE
            and _SUBPROCESS_IMPORT_PATTERN.search(py_file.read_text(encoding="utf-8"))
        ]

        assert not offending, "\n".join(offending)

    def test_terminal_executable_literal_confined_to_future_choke_point(self) -> None:
        scanned_files = _scan_target_py_files(_REPO_TESTER_SRC)

        offending = [
            str(py_file)
            for py_file in scanned_files
            if py_file.name != _ALLOWED_SPAWN_MODULE
            and _EXE_LITERAL_PATTERN.search(py_file.read_text(encoding="utf-8"))
        ]

        assert not offending, "\n".join(offending)

    def test_alternate_spawn_apis_confined_to_future_choke_point(self) -> None:
        """Broadened matcher applied to the real tree, same as the two
        tests above — `process.py` (PR2) does not use any of these
        alternate spawn APIs (it uses `subprocess.run` exclusively),
        so this stays green with `process.py` present too."""
        scanned_files = _scan_target_py_files(_REPO_TESTER_SRC)

        offending = [
            str(py_file)
            for py_file in scanned_files
            if py_file.name != _ALLOWED_SPAWN_MODULE
            and _FORBIDDEN_SPAWN_API_PATTERN.search(py_file.read_text(encoding="utf-8"))
        ]

        assert not offending, "\n".join(offending)

    def test_process_py_is_the_single_subprocess_importer(self) -> None:
        """Positive half of the "single choke point" claim (PR2): now
        that `process.py` exists and legitimately imports `subprocess`,
        this proves the exclusion above is not a vacuous hole — exactly
        one file under `rtb.tester` imports `subprocess`, and it is
        `process.py`. Before PR2, this scan is UNABLE to distinguish
        "correctly excluded" from "excluded and never actually used";
        this test closes that gap."""
        scanned_files = _scan_target_py_files(_REPO_TESTER_SRC)

        importers = sorted(
            py_file.name
            for py_file in scanned_files
            if _SUBPROCESS_IMPORT_PATTERN.search(py_file.read_text(encoding="utf-8"))
        )

        assert importers == [_ALLOWED_SPAWN_MODULE], (
            f"expected {_ALLOWED_SPAWN_MODULE!r} to be the ONLY module under "
            f"{_REPO_TESTER_SRC} importing subprocess, found: {importers}"
        )


class TestForbiddenSpawnPatternDetectsRealBypasses:
    """Direct proof the broadened matcher actually matches forbidden
    APIs — scanning the real (currently clean) `rtb.tester` source
    tree alone can only prove current absence, never detection
    capability. Also proves the ORIGINAL two patterns missed these
    (the exact gap the adversarial review found)."""

    @pytest.mark.parametrize(
        "snippet",
        [
            "os.startfile(approved.path)",
            'os.system("terminal64.exe")',
            'os.popen("metaeditor64.exe /compile")',
            "os.spawnl(os.P_NOWAIT, approved.path)",
            "os.execv(approved.path, [approved.path])",
            "import ctypes",
            "from ctypes import windll",
            "multiprocessing.Process(target=launch)",
            'importlib.import_module("subprocess")',
            '__import__("subprocess")',
            "__import__('subprocess')",
        ],
    )
    def test_forbidden_snippet_is_matched_by_broadened_pattern(self, snippet: str) -> None:
        assert _FORBIDDEN_SPAWN_API_PATTERN.search(snippet), snippet

    def test_dynamic_dunder_import_of_subprocess_would_be_flagged(self) -> None:
        """MANDATORY RED test (fix `phase-2-tester-hardening`, F10): a
        synthetic module body reaching `subprocess` via a dynamic
        `__import__("subprocess")` call — the exact bypass class the
        original two narrow patterns missed for `importlib.import_module`
        too — must be caught by the scanner helper."""
        synthetic_module_body = (
            "def sneaky_spawn(approved):\n"
            '    subprocess_module = __import__("subprocess")\n'
            "    return subprocess_module.run([approved.path])\n"
        )
        assert _FORBIDDEN_SPAWN_API_PATTERN.search(synthetic_module_body)

    def test_benign_snippet_is_not_matched(self) -> None:
        benign = "result = compute_something(approved.path)\n"
        assert not _FORBIDDEN_SPAWN_API_PATTERN.search(benign)

    def test_original_patterns_missed_os_startfile(self) -> None:
        """Documents the exact pre-fix gap: `os.startfile(...)` on a
        config-derived path (not a code literal) evaded both of the
        original narrow patterns."""
        snippet = "os.startfile(approved.path)\n"
        assert not _SUBPROCESS_IMPORT_PATTERN.search(snippet)
        assert not _EXE_LITERAL_PATTERN.search(snippet)


class TestScanVacuousPassGuard:
    """Proven here in isolation against synthetic missing/empty
    directories, not just against the real (currently-valid)
    `backend/src/rtb/tester` tree — same hardening pattern as
    `test_permissions.py::TestScanVacuousPassGuard`."""

    def test_missing_directory_fails_the_guard(self, tmp_path: Path) -> None:
        missing = tmp_path / "does_not_exist"

        with pytest.raises(AssertionError):
            _scan_target_py_files(missing)

    def test_empty_directory_fails_the_guard(self, tmp_path: Path) -> None:
        empty_dir = tmp_path / "empty"
        empty_dir.mkdir()

        with pytest.raises(AssertionError):
            _scan_target_py_files(empty_dir)

    def test_real_tester_source_directory_passes_the_guard(self) -> None:
        scanned = _scan_target_py_files(_REPO_TESTER_SRC)
        assert len(scanned) > 0
