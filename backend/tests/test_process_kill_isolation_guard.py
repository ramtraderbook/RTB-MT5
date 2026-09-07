"""Standing structural guard: no module under `backend/src/rtb` may
ever terminate a process by IMAGE NAME or by enumerate-and-kill —
process termination is PID-scoped only (PR5/WU-2, Phase 4, task 4
mandatory RED test 3).

Recorded incident (Engram `rtb-mt5/terminal-isolation-process-kill`,
CRITICAL): a prior real-terminal validation run killed the user's
OTHER, unrelated MT5 terminal (a separate, live-strategy installation)
because process handling used `taskkill /IM terminal64.exe` — an
IMAGE-NAME kill that terminates EVERY `terminal64.exe` process on the
machine, not just the one this system spawned. This is a first-class
safety-isolation violation, at the level of the OOS write-once lock.

Phase 4c (change `phase-4c-real-terminal-compat`, PR4, task 4.3) adds
`rtb.tester.process`'s isolation-safe already-running-terminal
preflight — a READ-ONLY `Get-CimInstance Win32_Process` enumeration
feeding ONLY a refusal decision, never a kill decision. This standing
gate already re-scans the FULL tree (including that new code) every
time it runs, so no scan-target change was needed to "cover" it;
`TestNoImageNameKillExists.
test_process_py_enumeration_is_present_and_still_pid_scoped_kill_only`
below is the explicit MANDATORY RED test proving BOTH that the
enumeration code genuinely exists (not a vacuous pass) AND that adding
it introduced no forbidden image-name/broad-kill pattern.

This is a STANDING acceptance gate, not a one-time RED/GREEN pair —
same pattern as `test_tester_structural_guard.py`'s
`TestNoUnguardedSpawnExists`. It scans the FULL `backend/src/rtb` tree
(broader than just `rtb.tester`) for any image-name/broad-enumeration
kill pattern: `taskkill /IM`, `taskkill /F /IM`, a bare `/IM ` switch,
`Get-Process ... | Stop-Process`, `Stop-Process -Name`, or
`pkill <something>terminal<something>`. The ONLY permitted process
termination anywhere in this codebase is the PID-scoped
`taskkill /T /F /PID <pid>` in `rtb.tester.process.kill_tree()`, always
targeting the exact PID this system's own `subprocess.Popen` call
returned — never an image name, never a discovered/enumerated foreign
process.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

_REPO_SRC_ROOT = Path(__file__).resolve().parents[2] / "backend" / "src" / "rtb"

_IMAGE_NAME_KILL_PATTERN = re.compile(
    r"taskkill[^\n]{0,60}/IM\b"  # taskkill ... /IM ... (any order/flags)
    r"|/IM\s+\S"  # a bare /IM switch with a value (image-name kill)
    r"|Get-Process\b[^\n]{0,120}\|\s*Stop-Process\b"  # PowerShell enumerate-and-kill
    r"|Stop-Process\b[^\n]{0,60}-Name\b"  # PowerShell kill-by-name
    r"|pkill\b[^\n]{0,60}terminal",  # POSIX-style kill-by-name (defense in depth)
    re.IGNORECASE,
)

# The single permitted termination call site. Every other module under
# `backend/src/rtb` must be completely clean of the pattern above.
_ALLOWED_KILL_MODULE = "process.py"


def _scan_target_py_files(directory: Path) -> list[Path]:
    """Return every `.py` file under `directory`.

    Vacuous-pass guard (same pattern as
    `test_tester_structural_guard.py::_scan_target_py_files`): raises
    `AssertionError` if `directory` is missing/not a directory, or
    contains zero `.py` files — a scan over zero files vacuously passes
    and proves nothing."""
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


class TestNoImageNameKillExists:
    """Standing gate: no image-name/broad-enumeration process kill
    exists anywhere under `backend/src/rtb`."""

    def test_no_module_under_rtb_kills_by_image_name(self) -> None:
        scanned_files = _scan_target_py_files(_REPO_SRC_ROOT)

        offending = [
            str(py_file)
            for py_file in scanned_files
            if _IMAGE_NAME_KILL_PATTERN.search(py_file.read_text(encoding="utf-8"))
        ]

        assert not offending, (
            "found image-name/broad process-kill pattern(s) — process "
            "termination MUST be PID-scoped only "
            "(taskkill /T /F /PID <our own spawned pid>), NEVER by image "
            "name or enumerate-and-kill:\n" + "\n".join(offending)
        )

    def test_process_py_uses_pid_scoped_kill_only(self) -> None:
        """Positive proof, mirroring
        `test_tester_structural_guard.py`'s
        `test_process_py_is_the_single_subprocess_importer`: the one
        module that legitimately terminates a process (`process.py`)
        contains the PID-scoped `/PID` kill call, and does NOT trip the
        forbidden image-name pattern above."""
        process_py = _REPO_SRC_ROOT / "tester" / _ALLOWED_KILL_MODULE
        assert process_py.is_file(), f"expected {process_py} to exist"
        source = process_py.read_text(encoding="utf-8")

        assert "/PID" in source, (
            f"{process_py} is expected to contain the PID-scoped taskkill "
            "call (taskkill /T /F /PID <pid>) — found none"
        )
        assert not _IMAGE_NAME_KILL_PATTERN.search(source), (
            f"{process_py} unexpectedly matches the forbidden "
            "image-name/broad-kill pattern"
        )

    def test_process_py_enumeration_is_present_and_still_pid_scoped_kill_only(
        self,
    ) -> None:
        """MANDATORY RED test (PR4, task 4.3): extends this standing
        gate's coverage to the new PR4 already-running-terminal
        preflight enumeration path (`PowerShellProcessLister`,
        `Get-CimInstance Win32_Process`) — proves BOTH that the
        enumeration code genuinely exists (not a vacuous pass, this
        test fails before PR4's `PowerShellProcessLister` is
        implemented) AND that adding it did not introduce any
        image-name/broad-kill pattern anywhere in `process.py`."""
        process_py = _REPO_SRC_ROOT / "tester" / _ALLOWED_KILL_MODULE
        source = process_py.read_text(encoding="utf-8")

        assert "Get-CimInstance" in source, (
            f"expected {process_py} to contain the PR4 read-only "
            "process-enumeration call (Get-CimInstance Win32_Process) "
            "for the already-running-terminal preflight"
        )
        assert not _IMAGE_NAME_KILL_PATTERN.search(source), (
            f"{process_py}'s new PR4 enumeration path unexpectedly "
            "matches the forbidden image-name/broad-kill pattern"
        )


def test_independent_tick_probe_has_no_order_mutation_surface() -> None:
    """The isolated evidence worker must remain a read-only tick observer."""
    source = (_REPO_SRC_ROOT / "tester" / "independent_tick_probe.py").read_text(encoding="utf-8")
    assert "_read_owned_tick_stream_in_process" in source
    assert not re.search(r"\b(?:order_send|order_send_async|OrderSend|CTrade)\b", source)


class TestForbiddenImageNameKillPatternDetectsRealBypasses:
    """Direct proof the pattern actually matches forbidden snippets —
    scanning the real (currently-clean) tree alone can only prove
    current absence, never detection capability. This is the "RED if
    you temporarily add a `taskkill /IM`, GREEN clean" demonstration,
    expressed as a permanent regression test rather than a one-time
    manual step."""

    @pytest.mark.parametrize(
        "snippet",
        [
            'subprocess.run(["taskkill", "/IM", "terminal64.exe"])',
            'subprocess.run(["taskkill", "/F", "/IM", "terminal64.exe"])',
            'os.system("taskkill /F /IM metatester64.exe")',
            "Get-Process terminal64 | Stop-Process -Force",
            'subprocess.run(["Stop-Process", "-Name", "terminal64"])',
            'subprocess.run(["pkill", "-f", "terminal64"])',
        ],
    )
    def test_forbidden_snippet_is_matched(self, snippet: str) -> None:
        assert _IMAGE_NAME_KILL_PATTERN.search(snippet), snippet

    def test_pid_scoped_kill_is_not_matched(self) -> None:
        """The one permitted pattern must NEVER be flagged by this
        guard."""
        benign = 'subprocess.run(["taskkill", "/T", "/F", "/PID", str(pid)])'
        assert not _IMAGE_NAME_KILL_PATTERN.search(benign)

    def test_unrelated_snippet_is_not_matched(self) -> None:
        benign = "result = compute_something(approved.path)\n"
        assert not _IMAGE_NAME_KILL_PATTERN.search(benign)


class TestScanVacuousPassGuard:
    """Proven in isolation against synthetic missing/empty directories,
    not just the real (currently-valid) `backend/src/rtb` tree — same
    hardening pattern as `test_tester_structural_guard.py`'s
    `TestScanVacuousPassGuard`."""

    def test_missing_directory_fails_the_guard(self, tmp_path: Path) -> None:
        missing = tmp_path / "does_not_exist"

        with pytest.raises(AssertionError):
            _scan_target_py_files(missing)

    def test_empty_directory_fails_the_guard(self, tmp_path: Path) -> None:
        empty_dir = tmp_path / "empty"
        empty_dir.mkdir()

        with pytest.raises(AssertionError):
            _scan_target_py_files(empty_dir)

    def test_real_rtb_source_directory_passes_the_guard(self) -> None:
        scanned = _scan_target_py_files(_REPO_SRC_ROOT)
        assert len(scanned) > 0
