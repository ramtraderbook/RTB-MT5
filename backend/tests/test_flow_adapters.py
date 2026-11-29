"""Regression tests for `rtb.flow.adapters` (change
`rtb-flow-slice2-loop-adapters-hardening`, design.md § D1 -- Unit 2,
closing ledger IDs C1, M1a, M1b, W1, W2).

Every test here constructs an `ApprovedTarget` rooted under `tmp_path`
(never the fixed `C:/MT5/Research-*` prefix), mirroring
`test_tester_backtest.py`'s own `_research_terminal_under()` pattern --
no real terminal, MetaEditor, or research-mode process is ever spawned.
`rtb.tester.compile.compile_ea`/`rtb.tester.backtest.run_backtest` are
monkeypatched directly on the `rtb.flow.adapters` module namespace where
a test needs to observe or short-circuit them, exactly like this
module's own docstring describes for the one gated `@real_terminal`
test -- these unit tests instead prove the SAME staging/cleanup contract
completely offline."""

from __future__ import annotations

import codecs
import os
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pytest

import rtb.flow.adapters as adapters_module
from rtb.flow.adapters import (
    _safe_rmtree,
    _snapshot_log,
    _stage_ex5_for_backtest,
    diagnostic_log_text_for_this_run,
    make_real_compile_fn,
    make_real_diagnostic_fn,
    make_real_smoke_fn,
)
from rtb.flow.errors import GenerationConfigError
from rtb.registry.models import Mode, TerminalConfig
from rtb.tester.backtest import _relativize_expert
from rtb.tester.errors import CompileError
from rtb.tester.guard import ApprovedTarget


def _research_terminal_under(tmp_path: Path, *, terminal_id: str = "research_01") -> ApprovedTarget:
    """Mirrors `test_tester_backtest.py::_research_terminal_under()`:
    builds an `ApprovedTarget` rooted at `tmp_path`, never the fixed
    `C:/MT5/Research-*` prefix, so every test below stays fully
    contained under pytest's own tmp directory."""
    terminal_root = tmp_path / "Research-01"
    exe_path = terminal_root / "terminal64.exe"
    terminal = TerminalConfig(
        id=terminal_id, path=str(exe_path), mode=Mode.RESEARCH, installed=True
    )
    return ApprovedTarget(terminal, research_prefix=str(tmp_path))


@pytest.mark.parametrize("encoding", ["utf-16-le", "utf-16", "utf-8"])
@pytest.mark.parametrize("diagnostic", [False, True])
def test_failed_smoke_captures_only_new_agent_payloads(tmp_path, monkeypatch, encoding, diagnostic):
    from types import SimpleNamespace

    approved = _research_terminal_under(tmp_path)
    expert = tmp_path / "workspace" / "Experts" / "strategy.ex5"
    expert.parent.mkdir(parents=True)
    expert.write_bytes(b"binary")
    kernel = expert.parent.parent / "Include/RTB/StrategyContext.mqh"
    kernel.parent.mkdir(parents=True)
    kernel.write_text('#define RTB_KERNEL_VERSION "1.15.0"', encoding="utf-8")
    name = f"{datetime.now(UTC):%Y%m%d}.log"
    log = Path(approved.path).parent / "Tester/Agent-127.0.0.1-3000/logs" / name
    log.parent.mkdir(parents=True)
    old = "RTB|1.15.0|bbatr_state|reason=old;end=1\r\n"
    log.write_bytes(old.encode(encoding))
    parent_log = log.parent.parent.parent / "logs" / name
    parent_log.parent.mkdir(parents=True)
    parent_log.write_text("RTB|1.15.0|bbatr_state|reason=parent;end=1", encoding="utf-8")
    if not diagnostic:
        def unexpected_read(*args):
            raise AssertionError("default smoke must not inspect logs")
        monkeypatch.setattr(adapters_module, "_smoke_log_snapshot", unexpected_read)

    def run(target, staged, **kwargs):
        marker = str(staged.relative_to(Path(approved.path).parent / "MQL5"))
        with log.open("ab") as stream:
            stream.write(("testing of " + marker + " from 2022.01.03 to 2022.01.17 "
                          "started with inputs:\r\n"
                          "RTB|1.15.0|bbatr_state|reason=geometry;end=1\r\n"
                          "RTB|1.15.0|SIGNAL_EVAL|bar_time=2022.01.03 01:00:00;"
                          "shift=1;signal=none;own_count=0;max_positions=1;lot=0;"
                          "geometry=0;end=1\r\n")
                         .encode("utf-16-le" if encoding == "utf-16" else encoding))
        return tmp_path / "job/report.htm"

    monkeypatch.setattr(adapters_module, "run_backtest", run)
    monkeypatch.setattr(adapters_module, "parse_report", lambda _: SimpleNamespace(
        metrics=SimpleNamespace(total_trades=0)))
    smoke = make_real_smoke_fn(approved, symbol="XAUUSD", period="H1",
                              from_date="2022-01-03", to_date="2022-01-17", min_trades=30)
    result = smoke(expert, {"InpDiagnosticMode": diagnostic})
    assert result.passed is False and result.trades == 0
    artifact = expert.parent.parent / ".rtb-verification/smoke-diagnostics.json"
    if not diagnostic:
        assert result.diagnostics is None and not artifact.exists()
        return
    assert result.diagnostics["status"] == "captured"
    text = artifact.read_text(encoding="utf-8")
    assert "geometry" in text and "reason=old" not in text and "reason=parent" not in text
    assert "run_limits" not in result.diagnostics
    assert result.diagnostics["record_count"] == 2
    assert result.diagnostics["parse_status"] == "parsed"
    assert result.diagnostics["signal_eval_count"] == 1
    assert '"geometry": 0.0' in text


_SPARSE_ALLOCATION_CEILING = 1024 * 1024
"""Physical bytes a 1 GiB sparse journal may occupy: only its head and tail
are written, so anything near the logical size means the hole was allocated."""


def _allocated_bytes(path: Path) -> int:
    """Bytes the filesystem actually allocated for `path` (not its logical size)."""
    if os.name != "nt":
        return path.stat().st_blocks * 512
    import ctypes
    from ctypes import wintypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    get_size = kernel32.GetCompressedFileSizeW
    get_size.argtypes = [wintypes.LPCWSTR, ctypes.POINTER(wintypes.DWORD)]
    get_size.restype = wintypes.DWORD
    high = wintypes.DWORD(0)
    low = get_size(str(path), ctypes.byref(high))
    if low == 0xFFFFFFFF and ctypes.get_last_error() != 0:
        raise ctypes.WinError(ctypes.get_last_error())
    return (high.value << 32) + low


def _mark_sparse(stream) -> None:
    """Make an open, still-empty file sparse so a seek past its end is a hole.

    Windows needs FSCTL_SET_SPARSE BEFORE the file is extended, or NTFS
    allocates every skipped byte. A volume without sparse support is an
    explicit skip, never a silent 1 GiB allocation; a failed request on a
    supporting volume raises. Elsewhere the seek already leaves a hole and
    the caller's allocation assertion is the check.
    """
    if os.name != "nt":
        return
    import ctypes
    import msvcrt
    from ctypes import wintypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    flags = wintypes.DWORD(0)
    volume = os.path.splitdrive(os.path.abspath(stream.name))[0] + "\\"
    if not kernel32.GetVolumeInformationW(
        volume, None, 0, None, None, ctypes.byref(flags), None, 0
    ):
        raise ctypes.WinError(ctypes.get_last_error())
    if not flags.value & 0x00000040:  # FILE_SUPPORTS_SPARSE_FILES
        pytest.skip(f"volume {volume} does not support sparse files")
    device_io_control = kernel32.DeviceIoControl
    device_io_control.argtypes = [
        wintypes.HANDLE, wintypes.DWORD, wintypes.LPVOID, wintypes.DWORD,
        wintypes.LPVOID, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD), wintypes.LPVOID,
    ]
    device_io_control.restype = wintypes.BOOL
    returned = wintypes.DWORD(0)
    handle = wintypes.HANDLE(msvcrt.get_osfhandle(stream.fileno()))
    if not device_io_control(
        handle, 0x000900C4, None, 0, None, 0, ctypes.byref(returned), None  # FSCTL_SET_SPARSE
    ):
        raise ctypes.WinError(ctypes.get_last_error())


@pytest.mark.parametrize("semantic", [False, True])
def test_smoke_sparse_history_uses_bounded_anchors(tmp_path, monkeypatch, semantic):
    approved = _research_terminal_under(tmp_path)
    root = Path(approved.path).parent
    path = root / "Tester/Agent-127.0.0.1-3000/logs" / f"{datetime.now(UTC):%Y%m%d}.log"
    path.parent.mkdir(parents=True)
    with path.open("wb") as stream:
        _mark_sparse(stream)
        stream.write(b"\xff\xfe" + "old\n".encode("utf-16-le"))
        stream.seek(1024**3 - 8)
        stream.write("old\n".encode("utf-16-le"))
    assert path.stat().st_size == 1024**3
    assert _allocated_bytes(path) <= _SPARSE_ALLOCATION_CEILING
    original_open = Path.open
    reads = []

    class BoundedReader:
        def __init__(self, stream):
            self.stream = stream

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return self.stream.__exit__(*args)

        def __getattr__(self, name):
            return getattr(self.stream, name)

        def read(self, count=-1):
            assert 0 <= count <= 8 * 1024 * 1024 + 1
            reads.append(count)
            return self.stream.read(count)

    def bounded_open(target, mode="r", *args, **kwargs):
        stream = original_open(target, mode, *args, **kwargs)
        return BoundedReader(stream) if target == path and mode == "rb" else stream

    monkeypatch.setattr(Path, "open", bounded_open)
    before = (adapters_module._snapshot_log(path) if semantic else
              adapters_module._smoke_log_snapshot(approved))
    assert before is not None
    assert reads == [4096, 4096]
    expert = tmp_path / "workspace/Experts/strategy.ex5"
    expert.parent.mkdir(parents=True)
    staged = root / "MQL5/Experts/RTB/test/strategy.ex5"
    with path.open("ab") as stream:
        stream.write(("testing of Experts/RTB/test/strategy.ex5 from a to b started with inputs:\n"
                      "RTB|1.15.0|bbatr_state|reason=new;end=1\n"
                      "test Experts/RTB/test/strategy.ex5 on XAUUSD,H1 thread finished\n"
                      ).encode("utf-16-le"))
    if semantic:
        text = diagnostic_log_text_for_this_run(path, before)
        assert "reason=new" in text and "old" not in text
        assert reads == [4096, 4096, 4096, 4096, 8 * 1024 * 1024 + 1]
        return
    result = adapters_module._capture_smoke_diagnostics(
        approved, expert, staged, tmp_path / "job/report.htm", before, "digest")
    assert result["status"] == "captured"
    assert result["logs"][0]["before_size"] == 1024**3
    assert "preimage_sha256" not in result["logs"][0]
    assert reads == [4096, 4096, 4096, 4096, 8 * 1024 * 1024 + 1]


@pytest.mark.parametrize("fault", ["prefix", "tail", "shrink", "missing", "oversize", "odd"])
def test_smoke_anchor_delta_refusals(tmp_path, fault):
    path = tmp_path / "journal.log"
    path.write_bytes(b"\xff\xfe" + ("old\n" * 2048).encode("utf-16-le"))
    before = adapters_module._bounded_smoke_log(path)
    if fault == "missing":
        path.rename(tmp_path / "rotated.log")
    else:
        with path.open("r+b") as stream:
            if fault == "prefix":
                stream.write(b"xx")
            elif fault == "tail":
                stream.seek(before[1] - 4)
                stream.write(b"xx")
            elif fault == "shrink":
                stream.truncate(2)
            elif fault == "oversize":
                stream.truncate(before[1] + 8 * 1024 * 1024 + 1)
            else:
                stream.seek(0, 2)
                stream.write(b"x")
    if fault == "odd":
        # Byte collection succeeds; the capture decoder refuses the odd boundary.
        assert adapters_module._bounded_smoke_log(path, before) == b"x"
    else:
        with pytest.raises(ValueError):
            adapters_module._bounded_smoke_log(path, before)


@pytest.mark.parametrize("fault", ["rotation", "oversize", "permission", "unattributed",
                                   "partial", "parse"])
def test_smoke_capture_refuses_untrusted_deltas(tmp_path, monkeypatch, fault):
    import json

    approved = _research_terminal_under(tmp_path)
    root = Path(approved.path).parent
    path = root / "Tester/Agent-127.0.0.1-3000/logs" / f"{datetime.now(UTC):%Y%m%d}.log"
    path.parent.mkdir(parents=True)
    path.write_bytes(b"previous\n")
    before = adapters_module._smoke_log_snapshot(approved)
    expert = tmp_path / "workspace/Experts/strategy.ex5"
    expert.parent.mkdir(parents=True)
    staged = root / "MQL5/Experts/RTB/test/strategy.ex5"
    delta = ("testing of Experts/RTB/test/strategy.ex5 from 2022.01.03 to 2022.01.17 "
             "started with inputs:\n"
             "RTB|1.15.0|bbatr_state|reason=geometry;end=1\n")
    if fault == "rotation":
        path.write_bytes(b"rewritten\n")
    elif fault == "oversize":
        path.write_bytes(b"x" * (adapters_module._SMOKE_LOG_LIMIT + 1))
    elif fault == "permission":
        def denied(*_, **_kwargs):
            raise PermissionError("not returned")
        monkeypatch.setattr(adapters_module, "_bounded_smoke_log", denied)
    else:
        if fault == "unattributed":
            delta = delta.split("\n", 1)[1]
        if fault == "partial":
            delta = delta.rstrip("\n")
        if fault == "parse":
            delta = delta.replace(";end=1", "")
        with path.open("ab") as stream:
            stream.write(delta.encode("utf-8"))
    result = adapters_module._capture_smoke_diagnostics(
        approved, expert, staged, tmp_path / "job/report.htm", before, "binary-digest")
    if fault == "parse":
        assert result["status"] == "captured" and result["parse_status"] == "unavailable"
        document = json.loads(Path(result["artifact_path"]).read_text())
        assert "reason=geometry" in document["payload"]
    else:
        assert result["status"] == "unavailable"
        assert "not returned" not in str(result)


@pytest.mark.parametrize("case", ["lookalike", "wrong-basename", "after-finish",
                                  "other-start", "repeat", "cross-log", "windows",
                                  "finish-boundary", "wrong-finish"])
def test_smoke_capture_execution_boundaries(tmp_path, case):
    import json

    approved = _research_terminal_under(tmp_path)
    root = Path(approved.path).parent
    path = root / "Tester/Agent-127.0.0.1-3000/logs" / f"{datetime.now(UTC):%Y%m%d}.log"
    path.parent.mkdir(parents=True)
    path.write_bytes(b"old\n")
    before = adapters_module._smoke_log_snapshot(approved)
    expert = tmp_path / "workspace/Experts/strategy.ex5"
    expert.parent.mkdir(parents=True)
    staged = root / "MQL5/Experts/RTB/test/strategy.ex5"
    marker = "Experts/RTB/test/strategy.ex5"
    def start(name):
        return f"testing of {name} from 2022.01.03 to 2022.01.17 started with inputs:\n"

    def finish(name):
        return f"test {name} on XAUUSD,H1 thread finished\n"
    payload = "RTB|1.15.0|bbatr_state|reason=new;end=1\n"
    if case == "windows":
        delta = start(marker.upper().replace("/", "\\")) + payload + finish(marker)
    elif case == "lookalike":
        delta = start(marker + ".other") + payload
    elif case == "wrong-basename":
        delta = start(marker.replace("strategy.ex5", "wrong.ex5")) + payload
    elif case == "after-finish":
        delta = start(marker) + finish(marker) + payload
    elif case == "other-start":
        delta = start(marker) + payload + start("Experts/other.ex5") + payload
    elif case in ("repeat", "cross-log"):
        delta = start(marker) + payload + finish(marker)
        if case == "repeat":
            delta += start(marker) + payload
        else:
            other = next(p for p in before if p != path)
            other.write_bytes((start(marker) + payload).encode())
    elif case == "wrong-finish":
        delta = start(marker) + finish(marker + ".other") + payload
    else:
        delta = start(marker) + payload + finish(marker)
    with path.open("ab") as stream:
        stream.write(delta.encode())
    result = adapters_module._capture_smoke_diagnostics(
        approved, expert, staged, tmp_path / "job/report.htm", before, "digest")
    if case in ("windows", "finish-boundary"):
        assert result["status"] == "captured"
        assert json.loads(Path(result["artifact_path"]).read_text())["payload"] == payload
    else:
        assert result["status"] == "unavailable"


@pytest.mark.parametrize("diagnostic", [False, True])
def test_run_limits_clones_forward_timeout_without_state_leaks(tmp_path, monkeypatch, diagnostic):
    from dataclasses import FrozenInstanceError
    from types import SimpleNamespace

    from rtb.flow.run_limits import DEFAULT_TESTER_RUN_LIMITS, TesterRunLimits

    approved = _research_terminal_under(tmp_path)
    expert = tmp_path / "workspace/Experts/strategy.ex5"
    expert.parent.mkdir(parents=True)
    expert.write_bytes(b"fake")
    observed = []
    fail = False
    log = _agent_log(Path(approved.path).parent)

    def run(target, staged, **kwargs):
        observed.append(dict(kwargs))
        if fail:
            raise RuntimeError("fake tester failure")
        if diagnostic:
            log.parent.mkdir(parents=True, exist_ok=True)
            with log.open("ab") as stream:
                stream.write(_agent_frame(Path(approved.path).parent, staged,
                                          "RTB|diagnostic evidence\n").encode())
        return tmp_path / "report.htm"

    monkeypatch.setattr(adapters_module, "run_backtest", run)
    monkeypatch.setattr(adapters_module, "parse_report", lambda _: SimpleNamespace(
        metrics=SimpleNamespace(total_trades=1)))
    factory = make_real_diagnostic_fn if diagnostic else make_real_smoke_fn
    extra = {} if diagnostic else {"min_trades": 1}
    original = factory(approved, symbol="EURUSD", period="H1", from_date=date(2024, 1, 1),
                       to_date=date(2024, 1, 2), deposit=25_000.0, **extra)
    a = original.with_limits(TesterRunLimits(timeout_seconds=600))
    b = a.with_limits(TesterRunLimits(timeout_seconds=900))
    default_clone = b.with_limits(DEFAULT_TESTER_RUN_LIMITS)
    assert original is not a and a is not b and default_clone is not original
    with pytest.raises((FrozenInstanceError, AttributeError)):
        a.limits = DEFAULT_TESTER_RUN_LIMITS
    for invalid in (None, {}, 600, True):
        with pytest.raises(GenerationConfigError, match="TesterRunLimits"):
            original.with_limits(invalid)
    inputs = {"InpRiskPerTrade": 50.0, "InpDiagnosticMode": False}
    for adapter in (a, b, original, default_clone):
        adapter(expert, inputs)
    fail = True
    with pytest.raises(RuntimeError, match="fake tester failure"):
        a(expert, inputs)
    fail = False
    original(expert, inputs)
    assert [kw.get("timeout") for kw in observed] == [600, 900, None, None, 600, None]
    assert all(kw["deposit"] == 25_000.0 for kw in observed)
    assert all(kw["inputs"]["InpRiskPerTrade"] == 50.0 for kw in observed)
    assert inputs == {"InpRiskPerTrade": 50.0, "InpDiagnosticMode": False}
    assert original.limits == DEFAULT_TESTER_RUN_LIMITS


@pytest.mark.parametrize("cap", [1, 17, 8 * 1024 * 1024, 128 * 1024 * 1024])
def test_selected_capture_bound_controls_actual_read(tmp_path, monkeypatch, cap):
    path = tmp_path / "log"
    path.write_bytes(b"old\n")
    before = adapters_module._bounded_smoke_log(path)
    delta = b"x" * min(cap, 17)
    with path.open("ab") as stream:
        stream.write(delta)
    original_open = Path.open
    reads = []

    class Reader:
        def __init__(self, stream):
            self.stream = stream

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return self.stream.__exit__(*args)

        def __getattr__(self, name):
            return getattr(self.stream, name)

        def read(self, count):
            reads.append(count)
            # A read spy avoids allocating the maximum policy's requested buffer.
            return self.stream.read(min(count, 64))

    def opened(target, mode="r", *args, **kwargs):
        stream = original_open(target, mode, *args, **kwargs)
        return Reader(stream) if target == path and mode == "rb" else stream

    monkeypatch.setattr(Path, "open", opened)
    assert adapters_module._bounded_smoke_log(
        path, before, capture_limit_bytes=cap) == delta
    assert reads == [4, 4, cap + 1]
    if cap <= 17:
        with path.open("ab") as stream:
            stream.write(b"x")
        with pytest.raises(ValueError, match="invalid-delta-size"):
            adapters_module._bounded_smoke_log(path, before, capture_limit_bytes=cap)


@pytest.mark.parametrize("diagnostic", [False, True])
@pytest.mark.parametrize("overflow", [False, True])
def test_custom_capture_limits_reach_both_real_closures(
    tmp_path, monkeypatch, diagnostic, overflow
):
    from types import SimpleNamespace

    from rtb.flow.run_limits import TesterRunLimits

    approved = _research_terminal_under(tmp_path)
    root = Path(approved.path).parent
    expert = tmp_path / "workspace/Experts/strategy.ex5"
    expert.parent.mkdir(parents=True)
    expert.write_bytes(b"fake")
    cap = 2048
    payload = "RTB|1.15.0|event|reason=new;end=1\n"
    log = _agent_log(root)
    log.parent.mkdir(parents=True)
    log.write_bytes(b"old\n")

    def run(target, staged, **kwargs):
        assert "timeout" not in kwargs
        marker = str(staged.relative_to(root / "MQL5"))
        text = (f"testing of {marker} from a to b started with inputs:\n" + payload +
                f"test {marker} on EURUSD,H1 thread finished\n")
        text += " " * (cap - len(text.encode()) - 1) + "\n"
        with log.open("ab") as stream:
            stream.write(text.encode() + (b"\n" if overflow else b""))
        return tmp_path / "job/report.htm"

    monkeypatch.setattr(adapters_module, "run_backtest", run)
    monkeypatch.setattr(adapters_module, "parse_report", lambda _: SimpleNamespace(
        metrics=SimpleNamespace(total_trades=1)))
    factory = make_real_diagnostic_fn if diagnostic else make_real_smoke_fn
    adapter = factory(approved, symbol="EURUSD", period="H1", from_date=date(2024, 1, 1),
                      to_date=date(2024, 1, 2), **({} if diagnostic else {"min_trades": 1}))
    adapter = adapter.with_limits(TesterRunLimits(capture_limit_bytes=cap))
    if diagnostic and overflow:
        with pytest.raises(GenerationConfigError, match="capture refused"):
            adapter(expert, {"InpDiagnosticMode": True})
        return
    result = adapter(expert, {"InpDiagnosticMode": True})
    if diagnostic:
        assert payload in result and "old" not in result
    elif overflow:
        assert result.diagnostics["status"] == "unavailable"
    else:
        metadata = result.diagnostics
        assert metadata["status"] == "captured"
        assert metadata["run_limits"] == {"timeout_seconds": 300.0, "capture_limit_bytes": cap}
        assert Path(metadata["artifact_path"]).is_file()


@pytest.mark.parametrize("fault", ["shrink", "identity", "prefix", "tail", "oversize"])
def test_diagnostic_capture_reports_safe_specific_cause(tmp_path, fault):
    path = tmp_path / "20261103.log"
    original = b"a" * 5000 + b"\n"
    path.write_bytes(original)
    before = _snapshot_log(path)
    if fault == "identity":
        path.rename(tmp_path / "old.log")
        path.write_bytes(original + b"new\n")
        cause = "log identity changed"
    elif fault == "shrink":
        path.write_bytes(b"short\n")
        cause = f"log shrank: {len(original)} -> 6 bytes"
    elif fault in ("prefix", "tail"):
        with path.open("r+b") as stream:
            stream.seek(0 if fault == "prefix" else len(original) - 2)
            stream.write(b"z")
        cause = "log anchor changed"
    else:
        with path.open("ab") as stream:
            stream.write(b"12345")
        cause = "append exceeds capture limit"
    with pytest.raises(GenerationConfigError) as caught:
        diagnostic_log_text_for_this_run(path, before, capture_limit_bytes=4)
    message = str(caught.value)
    assert message.startswith("diagnostic capture refused: incomplete or changed log")
    assert cause in message
    assert str(path) not in message
    assert caught.value.__cause__ is not None


def test_diagnostic_capture_preserves_normal_append(tmp_path):
    path = tmp_path / "20261103.log"
    path.write_bytes(b"old\n")
    before = _snapshot_log(path)
    with path.open("ab") as stream:
        stream.write(b"new\n")
    assert diagnostic_log_text_for_this_run(path, before) == "new\n"


@pytest.mark.parametrize("fault", ["missing", "odd", "partial", "prefix", "identity"])
def test_semantic_capture_refuses_incomplete_or_changed_evidence(tmp_path, fault):
    path = tmp_path / "log"
    path.write_bytes(b"\xff\xfe" + "old\n".encode("utf-16-le"))
    before = adapters_module._snapshot_log(path)
    if fault == "missing":
        path.rename(tmp_path / "rotated")
    elif fault == "identity":
        path.rename(tmp_path / "rotated")
        path.write_bytes(b"\xff\xfe" + "old\nnew\n".encode("utf-16-le"))
    elif fault == "prefix":
        path.write_bytes(b"\xff\xfe" + "bad\nnew\n".encode("utf-16-le"))
    else:
        with path.open("ab") as stream:
            stream.write(b"x" if fault == "odd" else "partial".encode("utf-16-le"))
    with pytest.raises(GenerationConfigError, match="capture refused"):
        diagnostic_log_text_for_this_run(path, before)


@pytest.mark.parametrize("policy", ["default", "timeout-only", "custom-capture"])
@pytest.mark.parametrize("overflow", [False, True])
def test_raw_capture_limit_allows_derived_json_expansion(tmp_path, monkeypatch, policy, overflow):
    import hashlib
    import io
    import json
    from types import SimpleNamespace

    import rtb.flow.diagnostics as diagnostics
    import rtb.flow.verification as verification
    from rtb.flow.run_limits import DEFAULT_TESTER_RUN_LIMITS, TesterRunLimits

    limits = (TesterRunLimits(timeout_seconds=600) if policy == "timeout-only" else
              TesterRunLimits(capture_limit_bytes=2048) if policy == "custom-capture" else
              DEFAULT_TESTER_RUN_LIMITS)
    approved = _research_terminal_under(tmp_path)
    root = Path(approved.path).parent
    path = root / "Tester/Agent-127.0.0.1-3000/logs" / f"{datetime.now(UTC):%Y%m%d}.log"
    expert = tmp_path / "workspace/Experts/strategy.ex5"
    expert.parent.mkdir(parents=True)
    staged = root / "MQL5/Experts/RTB/test/strategy.ex5"
    artifact = expert.parent.parent / ".rtb-verification/smoke-diagnostics.json"
    history = b"old\n"
    current = history
    reported_size = len(current)
    reads, saved, parsed = [], [], []
    original_open, original_stat, original_write = Path.open, os.fstat, Path.write_bytes
    fake_fd = -12345

    class Reader(io.BytesIO):
        def fileno(self):
            return fake_fd

        def read(self, count=-1):
            assert 0 <= count <= limits.capture_limit_bytes + 1
            reads.append(count)
            return super().read(count)

    def opened(target, mode="r", *args, **kwargs):
        if target == path and mode == "rb":
            return Reader(current)
        return original_open(target, mode, *args, **kwargs)

    def stat(fd):
        return (SimpleNamespace(st_dev=1, st_ino=2, st_size=reported_size)
                if fd == fake_fd else original_stat(fd))

    def write(target, encoded):
        if target == artifact:
            saved.append(encoded)
            return len(encoded)
        return original_write(target, encoded)

    monkeypatch.setattr(Path, "open", opened)
    monkeypatch.setattr(os, "fstat", stat)
    monkeypatch.setattr(Path, "write_bytes", write)
    monkeypatch.setattr(verification, "read_workspace_kernel_version", lambda _: "1.15.0")
    monkeypatch.setattr(
        diagnostics, "parse_diagnostic_log", lambda raw, **_: parsed.append(raw) or [])
    monkeypatch.setattr(diagnostics, "extract_signal_evals", lambda _: [])
    before = {path: adapters_module._bounded_smoke_log(path)}
    assert reads == [len(history), len(history)]
    # In-memory bytes only: escaping expands a valid <8 MiB append beyond 8 MiB JSON.
    payload = "RTB|1.15.0|event|reason=" + "\\" * (1000 if policy == "custom-capture" else
                                                 4_500_000) + ";end=1\n"
    delta = ("testing of Experts/RTB/test/strategy.ex5 from a to b started with inputs:\n" +
             payload + "test Experts/RTB/test/strategy.ex5 on EURUSD,H1 thread finished\n").encode()
    assert len(delta) <= limits.capture_limit_bytes
    current = history + delta
    reported_size = (len(history) + limits.capture_limit_bytes + 1 if overflow else len(current))
    result = adapters_module._capture_smoke_diagnostics(
        approved, expert, staged, tmp_path / "job/report.htm", before, "digest", limits=limits)
    if overflow:
        assert result["status"] == "unavailable"
        assert not parsed and not saved
        assert reads == [len(history), len(history)]
        return
    assert result["status"] == "captured"
    assert parsed == [payload] and len(saved) == 1
    assert reads == [len(history)] * 4 + [limits.capture_limit_bytes + 1]
    assert len(saved[0]) > limits.capture_limit_bytes
    assert json.loads(saved[0])["payload"] == payload
    assert result["artifact_sha256"] == hashlib.sha256(saved[0]).hexdigest()
    assert result["logs"][0]["delta_sha256"] == hashlib.sha256(delta).hexdigest()
    if policy == "default":
        assert "run_limits" not in result
    else:
        assert result["run_limits"]["capture_limit_bytes"] == limits.capture_limit_bytes
        assert json.loads(saved[0])["evidence"]["capture_limit_basis"] == (
            "new-appended-raw-log-bytes-per-file")


class TestRealAdapterStagingResolvesUnderExperts:
    """C1 (design.md ledger, cross-agent Judgment Day round 1): the
    WORKSPACE `.ex5` `make_real_smoke_fn`/`make_real_diagnostic_fn` used
    to hand `run_backtest()` never resolves under `<terminal_dir>/MQL5/
    Experts` -- `rtb.tester.backtest._relativize_expert()` (invoked
    BEFORE any process is spawned) fails closed with `BacktestError`
    for exactly that shape, so the real adapter path could never reach
    SMOKE/SEMANTIC/GENERATED against a real terminal. Proven here by
    calling the REAL `_relativize_expert()` from inside a monkeypatched
    `run_backtest()` -- exactly the check the real function performs
    before ever spawning anything."""

    def test_smoke_fn_hands_run_backtest_a_path_relativize_expert_accepts(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        approved = _research_terminal_under(tmp_path)
        terminal_dir = Path(approved.path).parent

        workspace_ex5 = tmp_path / "workspace" / "cand-c1" / "Experts" / "strat-c1.ex5"
        workspace_ex5.parent.mkdir(parents=True)
        workspace_ex5.write_bytes(b"fake-workspace-ex5-bytes")

        captured: dict[str, object] = {}

        def _fake_run_backtest(approved_arg, ex5_path, **kwargs):
            # This is EXACTLY what the real `run_backtest()` does at
            # `backtest.py:250`, before ever spawning a process -- if the
            # handed-in `ex5_path` does not resolve under
            # `<terminal_dir>/MQL5/Experts`, this raises `BacktestError`
            # fail-closed.
            captured["relative"] = _relativize_expert(ex5_path, terminal_dir)
            report_path = tmp_path / "report.htm"
            report_path.write_bytes(b"<html></html>")
            return report_path

        class _FakeMetrics:
            total_trades = 5

        class _FakeReport:
            metrics = _FakeMetrics()

        monkeypatch.setattr(adapters_module, "run_backtest", _fake_run_backtest)
        monkeypatch.setattr(adapters_module, "parse_report", lambda path: _FakeReport())

        smoke_fn = make_real_smoke_fn(
            approved,
            symbol="EURUSD",
            period="M15",
            from_date=date.today() - timedelta(days=1),
            to_date=date.today(),
            min_trades=1,
        )

        report = smoke_fn(workspace_ex5, {})

        assert report.passed is True
        # Staged under `rtb-generation/<candidate_id>/` (round 3, #6:
        # keyed on `candidate_id`, NOT the `.ex5` stem/`strategy_id` --
        # see `_stage_ex5_for_backtest`'s own docstring).
        assert captured["relative"] == "rtb-generation\\cand-c1\\strat-c1.ex5"
        # The staged copy never survives past the call (the shared
        # `rtb-generation` staging PARENT may legitimately remain --
        # `_safe_rmtree` only ever removes the per-run candidate
        # subdirectory).
        assert not (terminal_dir / "MQL5" / "Experts" / "rtb-generation" / "cand-c1").exists()

    def test_diagnostic_fn_hands_run_backtest_a_path_relativize_expert_accepts(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        approved = _research_terminal_under(tmp_path)
        terminal_dir = Path(approved.path).parent

        workspace_ex5 = tmp_path / "workspace" / "cand-c1-diag" / "Experts" / "strat-c1-diag.ex5"
        workspace_ex5.parent.mkdir(parents=True)
        workspace_ex5.write_bytes(b"fake-workspace-ex5-bytes")

        captured: dict[str, object] = {}

        def _fake_run_backtest(approved_arg, ex5_path, **kwargs):
            captured["relative"] = _relativize_expert(ex5_path, terminal_dir)
            log_dir = _agent_log(terminal_dir).parent
            log_dir.mkdir(parents=True, exist_ok=True)
            log_path = _agent_log(terminal_dir)
            log_path.write_bytes(_agent_frame(terminal_dir, ex5_path,
                                             "RTB|diagnostic evidence\n").encode())

        monkeypatch.setattr(adapters_module, "run_backtest", _fake_run_backtest)

        diagnostic_fn = make_real_diagnostic_fn(
            approved,
            symbol="EURUSD",
            period="M15",
            from_date=date.today() - timedelta(days=1),
            to_date=date.today(),
        )

        text = diagnostic_fn(workspace_ex5, {})

        assert text == "RTB|diagnostic evidence\n"
        assert captured["relative"] == "rtb-generation\\cand-c1-diag\\strat-c1-diag.ex5"
        assert not (terminal_dir / "MQL5" / "Experts" / "rtb-generation" / "cand-c1-diag").exists()


class TestCompileStagingCopytreeFailureCleansUp:
    """M1a (design.md ledger): `shutil.copytree()` used to run OUTSIDE
    the `try`/`finally` that removes the staged copy -- a copytree that
    fails PARTWAY (disk full, one unreadable file among many) left a
    PARTIAL staged copy behind with no cleanup at all, since the
    exception propagated before `finally` was ever entered."""

    def test_partial_copytree_failure_still_removes_the_staged_copy(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        approved = _research_terminal_under(tmp_path)
        staging_root = Path(approved.path).parent

        project_dir = tmp_path / "workspace" / "cand-m1a"
        (project_dir / "Experts").mkdir(parents=True)
        mq5_path = project_dir / "Experts" / "strat-m1a.mq5"
        mq5_path.write_text("// source\n", encoding="utf-8")

        staged_project_dir_holder: dict[str, Path] = {}

        def _partial_then_failing_copytree(src, dst, *args, **kwargs):
            # Simulates a copytree that gets partway through before
            # failing -- creates SOME content at `dst`, then raises.
            Path(dst).mkdir(parents=True, exist_ok=True)
            (Path(dst) / "partial-file.txt").write_text("partial copy\n", encoding="utf-8")
            staged_project_dir_holder["path"] = Path(dst)
            raise OSError("disk full mid-copy (simulated)")

        monkeypatch.setattr(adapters_module.shutil, "copytree", _partial_then_failing_copytree)

        compile_fn = make_real_compile_fn(approved, staging_root)

        with pytest.raises(OSError, match="disk full mid-copy"):
            compile_fn(mq5_path)

        staged_project_dir = staged_project_dir_holder["path"]
        assert not staged_project_dir.exists(), (
            "M1a: a copytree failure must still trigger cleanup of the partially-staged copy"
        )


class TestCompileStagingRejectsEmptyCandidateName:
    """M1b (design.md ledger): `project_dir.name == ""` (a `.mq5` two
    levels directly under a filesystem root) collapses
    `staged_project_dir` onto `dedicated_staging_root` ITSELF --
    `dedicated_staging_root / ""` IS `dedicated_staging_root`. The
    pre-existing containment check (`is_relative_to`) passes VACUOUSLY
    (a path is always relative to itself), so `_safe_rmtree(
    staged_project_dir, owned_root=dedicated_staging_root)` goes on to
    wipe the OWNED ROOT ITSELF -- destroying every OTHER candidate's
    staged copy concurrently in progress under the same
    `dedicated_staging_root`.

    `compile_ea` is monkeypatched to raise immediately (never actually
    compiling anything), and `shutil.copytree` to a safe no-op that
    never reads its `src` argument -- this test proves the `_safe_rmtree`
    wipe specifically, and stays filesystem-safe regardless of whether
    the guard it exercises is present (this test's OWN RED run, with the
    guard absent, would otherwise reach a `shutil.copyfile()` call
    targeting a REAL path outside `tmp_path` -- e.g. `<drive>:\\Experts\\
    x.ex5` -- if `compile_ea`/`copytree` were not both stubbed out)."""

    def test_empty_candidate_name_does_not_wipe_the_staging_root(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        approved = _research_terminal_under(tmp_path)
        staging_root = Path(approved.path).parent

        def _fake_copytree(src, dst, *args, **kwargs):
            # Deliberately ignores `src` -- this test's `mq5_path` below
            # has a `project_dir` at the filesystem root, and this stub
            # must never actually attempt to read from it.
            Path(dst).mkdir(parents=True, exist_ok=True)

        def _fake_compile_ea_short_circuits(*args, **kwargs):
            raise CompileError("fake compile short-circuit for M1b test safety")

        monkeypatch.setattr(adapters_module.shutil, "copytree", _fake_copytree)
        monkeypatch.setattr(adapters_module, "compile_ea", _fake_compile_ea_short_circuits)

        compile_fn = make_real_compile_fn(approved, staging_root)

        dedicated_staging_root = staging_root.resolve() / "rtb-generation"
        dedicated_staging_root.mkdir(parents=True)
        sibling_marker = dedicated_staging_root / "sibling-candidate-marker.txt"
        sibling_marker.write_text("must survive", encoding="utf-8")

        drive_root = Path(staging_root.resolve().anchor)
        empty_name_mq5_path = drive_root / "Experts" / "x.mq5"
        assert empty_name_mq5_path.parent.parent.name == "", (
            "fixture assumption: mq5_path.parent.parent must be a bare filesystem root"
        )

        with pytest.raises(GenerationConfigError):
            compile_fn(empty_name_mq5_path)

        assert sibling_marker.is_file(), (
            "M1b: an empty candidate directory name must never wipe the shared staging root"
        )
        assert sibling_marker.read_text(encoding="utf-8") == "must survive"


class TestSafeRmtreeRemovesStrayFile:
    """W2 (design.md ledger): `_safe_rmtree()` used to check only
    `resolved_path.is_dir()` -- a stray FILE (not a directory) sitting at
    the staged path was silently left in place, so a caller relying on
    that slot being GONE afterward (`make_real_compile_fn`'s own
    "clear this slot before `copytree()`" use) would go on to hit a raw,
    untyped `FileExistsError` from `shutil.copytree()` outside this
    module's documented taxonomy."""

    def test_stray_file_at_the_staged_path_is_removed(self, tmp_path: Path) -> None:
        owned_root = tmp_path / "rtb-generation"
        owned_root.mkdir()
        stray_file = owned_root / "cand-w2"
        stray_file.write_bytes(b"a file sitting where a directory was expected")

        _safe_rmtree(stray_file, owned_root=owned_root)

        assert not stray_file.exists()

    def test_stray_file_outside_owned_root_is_still_refused(self, tmp_path: Path) -> None:
        """Control: W2 widens what gets REMOVED inside `owned_root`; it
        must not weaken the pre-existing out-of-tree refusal."""
        owned_root = tmp_path / "rtb-generation"
        owned_root.mkdir()
        outside_file = tmp_path / "outside-file.txt"
        outside_file.write_bytes(b"must never be touched")

        with pytest.raises(GenerationConfigError):
            _safe_rmtree(outside_file, owned_root=owned_root)

        assert outside_file.is_file()


class TestDiagnosticLogRunCorrelation:
    """W1 (design.md ledger): the candidate diagnostic log used to be
    chosen by DATE ALONE, with no correlation to THIS run -- a stale log
    already on disk from an EARLIER run (same symbol/period/day) could
    be returned as if it were this run's own evidence."""

    def test_stale_preexisting_log_is_never_returned_when_run_backtest_does_not_touch_it(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        approved = _research_terminal_under(tmp_path)
        terminal_dir = Path(approved.path).parent
        log_dir = _agent_log(terminal_dir).parent
        log_dir.mkdir(parents=True)
        today_name = _agent_log(terminal_dir).name
        stale_log = log_dir / today_name
        stale_log.write_bytes(b"RTB|stale evidence from an EARLIER run\n")
        # Force a definitively OLDER mtime so this run's own (absent)
        # write can never accidentally land at or before it.
        import os as _os

        old_time = stale_log.stat().st_mtime - 3600
        _os.utime(stale_log, (old_time, old_time))

        def _fake_run_backtest_does_not_touch_the_log(approved_arg, ex5_path, **kwargs):
            # Simulates a run that produced NO diagnostic log at all
            # (or wrote it somewhere this adapter's guess never finds) --
            # the pre-existing stale log is left completely untouched.
            return None

        monkeypatch.setattr(
            adapters_module, "run_backtest", _fake_run_backtest_does_not_touch_the_log
        )

        workspace_ex5 = tmp_path / "workspace" / "cand-w1" / "Experts" / "strat-w1.ex5"
        workspace_ex5.parent.mkdir(parents=True)
        workspace_ex5.write_bytes(b"fake-workspace-ex5-bytes")

        diagnostic_fn = make_real_diagnostic_fn(
            approved,
            symbol="EURUSD",
            period="M15",
            from_date=date.today() - timedelta(days=1),
            to_date=date.today(),
        )

        with pytest.raises(
            GenerationConfigError, match="THAT WAS WRITTEN BY THIS RUN|no diagnostic"
        ):
            diagnostic_fn(workspace_ex5, {})

    def test_a_freshly_written_log_is_returned(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Control: a log genuinely written DURING this run (a strictly
        newer mtime than any pre-existing candidate) is still returned
        normally."""
        approved = _research_terminal_under(tmp_path)
        terminal_dir = Path(approved.path).parent
        log_dir = _agent_log(terminal_dir).parent
        log_dir.mkdir(parents=True)
        today_name = _agent_log(terminal_dir).name
        log_path = log_dir / today_name

        def _fake_run_backtest_writes_the_log(approved_arg, ex5_path, **kwargs):
            log_path.write_bytes(_agent_frame(terminal_dir, ex5_path,
                                             "RTB|fresh evidence from THIS run\n").encode())

        monkeypatch.setattr(adapters_module, "run_backtest", _fake_run_backtest_writes_the_log)

        workspace_ex5 = tmp_path / "workspace" / "cand-w1-fresh" / "Experts" / "strat-w1-fresh.ex5"
        workspace_ex5.parent.mkdir(parents=True)
        workspace_ex5.write_bytes(b"fake-workspace-ex5-bytes")

        diagnostic_fn = make_real_diagnostic_fn(
            approved,
            symbol="EURUSD",
            period="M15",
            from_date=date.today() - timedelta(days=1),
            to_date=date.today(),
        )

        text = diagnostic_fn(workspace_ex5, {})

        assert text == "RTB|fresh evidence from THIS run\n"


class TestStageEx5ForBacktestHelper:
    """Direct unit coverage for the shared `_stage_ex5_for_backtest()`
    staging helper both `make_real_smoke_fn`/`make_real_diagnostic_fn`
    reuse (D1)."""

    def test_stages_under_terminal_experts_and_returns_owning_dir(self, tmp_path: Path) -> None:
        approved = _research_terminal_under(tmp_path)
        terminal_dir = Path(approved.path).parent
        workspace_ex5 = tmp_path / "workspace" / "cand-stage" / "Experts" / "strat-stage.ex5"
        workspace_ex5.parent.mkdir(parents=True)
        workspace_ex5.write_bytes(b"fake-bytes")

        staged_ex5_path, staged_candidate_dir = _stage_ex5_for_backtest(workspace_ex5, approved)

        # Round 3, #6: keyed on `candidate_id` (`cand-stage`), not the
        # `.ex5` stem (`strat-stage`).
        expected_root = terminal_dir / "MQL5" / "Experts" / "rtb-generation" / "cand-stage"
        assert staged_candidate_dir.resolve() == expected_root.resolve()
        assert staged_ex5_path.is_file()
        assert staged_ex5_path.read_bytes() == b"fake-bytes"

        _safe_rmtree(staged_candidate_dir, owned_root=staged_candidate_dir.parent)
        assert not staged_candidate_dir.exists()


class TestStageEx5CleansUpAfterItsOwnFailure:
    """#5 (round 3, cross-agent Judgment Day, parent-verification
    follow-up -- M1a reintroduced): `_stage_ex5_for_backtest()` used to
    `mkdir(parents=True)` under `<terminal>/MQL5/Experts` then
    `copyfile()` with NO `try`/`finally` of its own -- both callers
    (`make_real_smoke_fn`/`make_real_diagnostic_fn`) only enter THEIR
    OWN `try:` block AFTER this function already returns, so a failure
    INSIDE this function (a missing source `.ex5`, a permission error
    mid-copy) leaked the just-created staging directory into the REAL
    terminal tree with nothing to ever clean it up."""

    def test_missing_source_ex5_leaves_nothing_behind_in_the_real_terminal_tree(
        self, tmp_path: Path
    ) -> None:
        approved = _research_terminal_under(tmp_path)
        terminal_dir = Path(approved.path).parent
        experts_root = terminal_dir / "MQL5" / "Experts"

        # Never actually created -- `shutil.copyfile()` raises a genuine
        # `FileNotFoundError` (an `OSError`), exactly like the reported
        # control. The candidate directory and the strategy stem share
        # the SAME name deliberately, so this assertion holds regardless
        # of which segment the staging directory is keyed on (`candidate_
        # id` after `#6`'s fix, or `strategy_id`/stem before it).
        missing_ex5 = tmp_path / "workspace" / "gone" / "Experts" / "gone.ex5"

        before = list(experts_root.rglob("*")) if experts_root.exists() else []
        assert before == []

        with pytest.raises(OSError):
            _stage_ex5_for_backtest(missing_ex5, approved)

        # The shared `rtb-generation` staging root persisting EMPTY is
        # expected (mirrors `make_real_compile_fn`'s own
        # `dedicated_staging_root` -- a persistent shared parent, never
        # itself removed by a per-candidate cleanup) -- what must NEVER
        # survive is the per-candidate leaf directory this failed staging
        # attempt created (the coordinator's own reproduction: `[
        # 'rtb-generation', 'rtb-generation\\gone-strategy']` -- the
        # SECOND entry is the leak this fix closes).
        leaked_candidate_dir = experts_root / "rtb-generation" / "gone"
        assert not leaked_candidate_dir.exists(), "leaked into the real terminal tree"


class TestStagingKeyedOnCandidateIdNotStrategyId:
    """#6 (round 3, cross-agent Judgment Day, parent-verification
    follow-up -- staging key collision): `_stage_ex5_for_backtest()` used
    to key its staging directory on `Path(ex5_path).stem` (=
    `strategy_id`), NOT `candidate_id` -- two DIFFERENT candidates of the
    SAME strategy (a routine case: the same design re-attempted across
    `candidate_id`s) shared ONE staging directory and stomped each
    other's binary, so one candidate's SMOKE/SEMANTIC evidence could
    silently come from ANOTHER candidate's `.ex5`."""

    def test_two_candidates_sharing_a_strategy_id_do_not_collide(self, tmp_path: Path) -> None:
        approved = _research_terminal_under(tmp_path)

        ex5_a = tmp_path / "workspace" / "candidate-a" / "Experts" / "shared-strategy.ex5"
        ex5_a.parent.mkdir(parents=True)
        ex5_a.write_bytes(b"candidate-A-bytes")

        ex5_b = tmp_path / "workspace" / "candidate-b" / "Experts" / "shared-strategy.ex5"
        ex5_b.parent.mkdir(parents=True)
        ex5_b.write_bytes(b"candidate-B-bytes")

        staged_a_path, staged_a_dir = _stage_ex5_for_backtest(ex5_a, approved)
        assert staged_a_path.read_bytes() == b"candidate-A-bytes"

        staged_b_path, staged_b_dir = _stage_ex5_for_backtest(ex5_b, approved)
        assert staged_b_path.read_bytes() == b"candidate-B-bytes"

        assert staged_a_dir != staged_b_dir
        # A's own staged copy must still read A's own bytes -- staging B
        # must never have stomped it.
        assert staged_a_path.read_bytes() == b"candidate-A-bytes"

        _safe_rmtree(staged_a_dir, owned_root=staged_a_dir.parent)
        _safe_rmtree(staged_b_dir, owned_root=staged_b_dir.parent)


class TestStageEx5RejectsReservedWindowsDeviceName:
    """#7 (round 3, cross-agent Judgment Day, parent-verification
    follow-up): D6 (the Windows-reserved-device-name guard) was never
    wired into this staging path -- a `candidate_id` shaped like a
    reserved device name (`con`, `nul`, ...) reached `mkdir()` and
    crashed with a raw, untyped `NotADirectoryError` instead of this
    module's own documented `GenerationConfigError`."""

    def test_reserved_device_name_candidate_id_is_refused_typed(self, tmp_path: Path) -> None:
        approved = _research_terminal_under(tmp_path)
        # `con` is ITSELF refused by Windows as a real directory name (the
        # OS raises before this module's own code ever runs) -- this
        # guard is lexical (checked BEFORE any filesystem access), so the
        # `ex5_path` below is deliberately never created on disk; the
        # refusal must fire from the PATH SHAPE alone.
        ex5_path = tmp_path / "workspace" / "con" / "Experts" / "strat.ex5"

        with pytest.raises(GenerationConfigError):
            _stage_ex5_for_backtest(ex5_path, approved)


class TestDiagnosticLogFreshnessPredicateIsSound:
    """#8 (round 3, cross-agent Judgment Day, parent-verification
    follow-up -- W1's freshness predicate was unsound): the ORIGINAL
    round-2 W1 fix compared `st_mtime` alone (`current_mtime >
    previous_mtime`) -- on a host where a same-tick rewrite leaves
    `st_mtime`/`st_mtime_ns` UNCHANGED, that predicate DISCARDS this
    run's own fresh log as if it were stale. Size growth is independent
    evidence of a rewrite even when mtime granularity cannot prove one."""

    def test_rewrite_growth_without_mtime_change_refuses_bounded_capture(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        approved = _research_terminal_under(tmp_path)
        terminal_dir = Path(approved.path).parent
        log_dir = _agent_log(terminal_dir).parent
        log_dir.mkdir(parents=True)
        today_name = _agent_log(terminal_dir).name
        log_path = log_dir / today_name

        stale_content = b"RTB|old short content\n"
        log_path.write_bytes(stale_content)
        frozen_mtime_ns = log_path.stat().st_mtime_ns

        def _fake_run_backtest_rewrites_without_advancing_mtime(
            approved_arg, ex5_path, **kwargs
        ) -> None:
            fresh_content = b"RTB|fresh evidence from THIS run, strictly longer than before\n"
            log_path.write_bytes(fresh_content)
            # #8 repro: force the mtime back to what it was BEFORE the
            # rewrite -- simulating a host/filesystem where a same-tick
            # rewrite leaves `st_mtime_ns` unchanged.
            os.utime(log_path, ns=(frozen_mtime_ns, frozen_mtime_ns))

        monkeypatch.setattr(
            adapters_module, "run_backtest", _fake_run_backtest_rewrites_without_advancing_mtime
        )

        workspace_ex5 = tmp_path / "workspace" / "cand-w1-sametick" / "Experts" / "strat.ex5"
        workspace_ex5.parent.mkdir(parents=True)
        workspace_ex5.write_bytes(b"fake-workspace-ex5-bytes")

        diagnostic_fn = make_real_diagnostic_fn(
            approved,
            symbol="EURUSD",
            period="M15",
            from_date=date.today() - timedelta(days=1),
            to_date=date.today(),
        )

        # Bounded capture cannot authenticate replacement historical content.
        with pytest.raises(GenerationConfigError, match="capture refused"):
            diagnostic_fn(workspace_ex5, {})

    def test_stale_log_with_unchanged_size_and_mtime_is_still_rejected(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Control: a log that is genuinely untouched (same size, same
        mtime_ns) must still be refused -- #8 widens what counts as
        FRESH, it must not accept a truly stale log."""
        approved = _research_terminal_under(tmp_path)
        terminal_dir = Path(approved.path).parent
        log_dir = _agent_log(terminal_dir).parent
        log_dir.mkdir(parents=True)
        today_name = _agent_log(terminal_dir).name
        log_path = log_dir / today_name
        log_path.write_bytes(b"RTB|stale evidence from an earlier run\n")

        def _fake_run_backtest_does_not_touch_the_log(approved_arg, ex5_path, **kwargs) -> None:
            return None

        monkeypatch.setattr(
            adapters_module, "run_backtest", _fake_run_backtest_does_not_touch_the_log
        )

        workspace_ex5 = tmp_path / "workspace" / "cand-w1-truly-stale" / "Experts" / "strat.ex5"
        workspace_ex5.parent.mkdir(parents=True)
        workspace_ex5.write_bytes(b"fake-workspace-ex5-bytes")

        diagnostic_fn = make_real_diagnostic_fn(
            approved,
            symbol="EURUSD",
            period="M15",
            from_date=date.today() - timedelta(days=1),
            to_date=date.today(),
        )

        with pytest.raises(GenerationConfigError, match="could not be correlated|no diagnostic"):
            diagnostic_fn(workspace_ex5, {})


class TestDiagnosticLogAttributesOnlyThisRunsRecords:
    """The pre-run snapshot proves the log was TOUCHED by this run; it
    never proved every record in it CAME from this run. On the "grew"
    branch the adapter used to return the whole file, and MT5 names its
    tester log by date and APPENDS to it -- so the second and every later
    diagnostic run on the same calendar day inherited every earlier run's
    records as its own evidence.

    Measured against a real `research_01` terminal (2026-07-29): two
    identical consecutive runs over the same 30-day EURUSD M15 window
    reported `records_observed` `13056` then `15168` -- a growth of
    exactly `2112`, which is the window's own bar count (22 trading days
    x 96 M15 bars). One run's real evidence is 2112 records; the rest was
    carried in.

    The carried-in records come from whatever EA ran earlier, usually a
    DIFFERENT design -- so this could verify a design on evidence it
    never earned, refute one on a bar it never produced, and attribute
    another run's structural violations to it."""

    def test_an_appended_log_yields_only_the_bytes_this_run_added(self, tmp_path: Path) -> None:
        log_path = tmp_path / "20260729.log"
        earlier_run = b"RTB|1.4.0|SIGNAL_EVAL|bar_time=A;end=1\n"
        log_path.write_bytes(earlier_run)
        before = _snapshot_log(log_path)

        this_run = b"RTB|1.4.0|SIGNAL_EVAL|bar_time=B;end=1\n"
        with log_path.open("ab") as handle:
            handle.write(this_run)

        text = diagnostic_log_text_for_this_run(log_path, before)

        assert text == this_run.decode("utf-8")
        assert "bar_time=A" not in text

    def test_a_log_rewritten_longer_refuses_bounded_attribution(self, tmp_path: Path) -> None:
        """Growth is not append proof; changed anchors must refuse, not slice."""
        log_path = tmp_path / "20260729.log"
        log_path.write_bytes(b"stale\n")
        before = _snapshot_log(log_path)

        rewritten = b"RTB|1.4.0|SIGNAL_EVAL|bar_time=B;end=1\nand more from this run\n"
        log_path.write_bytes(rewritten)

        with pytest.raises(GenerationConfigError, match="capture refused"):
            diagnostic_log_text_for_this_run(log_path, before)

    def test_an_appended_utf16_log_decodes_its_tail_with_the_files_own_codec(
        self, tmp_path: Path
    ) -> None:
        """The tail starts past the BOM, so sniffing it in isolation
        would mis-detect the encoding. It must be decoded with the codec
        the FILE's own BOM established."""
        log_path = tmp_path / "20260729.log"
        earlier_run = "RTB|1.4.0|SIGNAL_EVAL|bar_time=A;end=1\n"
        log_path.write_bytes(codecs.BOM_UTF16_LE + earlier_run.encode("utf-16-le"))
        before = _snapshot_log(log_path)

        this_run = "RTB|1.4.0|SIGNAL_EVAL|bar_time=B;end=1\n"
        with log_path.open("ab") as handle:
            handle.write(this_run.encode("utf-16-le"))

        text = diagnostic_log_text_for_this_run(log_path, before)

        assert text == this_run
        assert "bar_time=A" not in text

    def test_an_untouched_log_is_not_attributed_to_this_run(self, tmp_path: Path) -> None:
        log_path = tmp_path / "20260729.log"
        log_path.write_bytes(b"RTB|1.4.0|SIGNAL_EVAL|bar_time=A;end=1\n")
        before = _snapshot_log(log_path)

        assert diagnostic_log_text_for_this_run(log_path, before) is None

    def test_a_log_created_by_this_run_yields_the_whole_file(self, tmp_path: Path) -> None:
        log_path = tmp_path / "20260729.log"
        created = b"RTB|1.4.0|SIGNAL_EVAL|bar_time=B;end=1\n"
        log_path.write_bytes(created)

        assert diagnostic_log_text_for_this_run(log_path, None) == created.decode("utf-8")

    def test_an_appended_bomless_utf16_log_is_not_mis_decoded_as_utf8(
        self, tmp_path: Path
    ) -> None:
        """A BOM-less UTF-16LE log encodes ASCII as `X\x00`, and a NUL
        byte is valid UTF-8 -- so a tail sniffed in ISOLATION decodes as
        UTF-8 successfully, yielding a NUL-riddled string with no
        exception to fall back from. The codec must be resolved against
        the WHOLE file, whose bytes do not decode as UTF-8."""
        log_path = tmp_path / "20260729.log"
        # The non-ASCII byte lives ONLY in the prefix, and the tail is
        # PURE ASCII. That split is what makes this test discriminate:
        # `\u00c5` encodes to `C5 00`, which is INVALID UTF-8, so a tail
        # containing it would make even a buggy isolation-sniff raise and
        # fall back to utf-16-le -- passing the test while the bug is
        # present. A pure-ASCII UTF-16LE tail instead decodes as UTF-8
        # SUCCESSFULLY (into NULs), with no exception to fall back from,
        # so only resolving the codec from the WHOLE file gets it right.
        earlier_run = "RTB|1.4.0|SIGNAL_EVAL|bar_time=\u00c5;end=1\n"
        log_path.write_bytes(earlier_run.encode("utf-16-le"))
        before = _snapshot_log(log_path)

        this_run = "RTB|1.4.0|SIGNAL_EVAL|bar_time=B;end=1\n"
        with log_path.open("ab") as handle:
            handle.write(this_run.encode("utf-16-le"))

        text = diagnostic_log_text_for_this_run(log_path, before)

        assert text == this_run
        assert "\x00" not in text

    def test_an_mtime_touch_without_a_content_change_is_not_this_runs_evidence(
        self, tmp_path: Path
    ) -> None:
        """An advanced mtime at the same size used to be trusted on its
        own. A metadata-only touch (antivirus, a backup or indexing pass
        -- all routine on this Windows host) then re-imported an earlier
        run's records as this run's, reaching the very defect this class
        exists to close through the mtime path instead of the size path.
        The digest is what separates a real rewrite from a bare touch."""
        log_path = tmp_path / "20260729.log"
        earlier_run = b"RTB|1.4.0|SIGNAL_EVAL|bar_time=A;end=1\n"
        log_path.write_bytes(earlier_run)
        before = _snapshot_log(log_path)

        touched_ns = log_path.stat().st_mtime_ns + 1_000_000_000
        os.utime(log_path, ns=(touched_ns, touched_ns))
        assert log_path.stat().st_mtime_ns == touched_ns
        assert log_path.read_bytes() == earlier_run

        assert diagnostic_log_text_for_this_run(log_path, before) is None

    def test_a_same_size_rewrite_with_different_content_refuses_attribution(
        self, tmp_path: Path
    ) -> None:
        """Bounded append-only attribution deliberately refuses rewritten history."""
        log_path = tmp_path / "20260729.log"
        log_path.write_bytes(b"RTB|1.4.0|SIGNAL_EVAL|bar_time=A;end=1\n")
        before = _snapshot_log(log_path)

        rewritten = b"RTB|1.4.0|SIGNAL_EVAL|bar_time=B;end=1\n"
        assert len(rewritten) == before[1]
        log_path.write_bytes(rewritten)
        touched_ns = log_path.stat().st_mtime_ns + 1_000_000_000
        os.utime(log_path, ns=(touched_ns, touched_ns))

        with pytest.raises(GenerationConfigError, match="capture refused"):
            diagnostic_log_text_for_this_run(log_path, before)

    def test_a_same_size_same_tick_rewrite_refuses_attribution(
        self, tmp_path: Path
    ) -> None:
        """Changed anchors refuse even when metadata cannot reveal the rewrite."""
        log_path = tmp_path / "20260729.log"
        log_path.write_bytes(b"RTB|1.4.0|SIGNAL_EVAL|bar_time=A;end=1\n")
        before = _snapshot_log(log_path)

        rewritten = b"RTB|1.4.0|SIGNAL_EVAL|bar_time=B;end=1\n"
        assert len(rewritten) == before[1]
        frozen_mtime = log_path.stat().st_mtime_ns
        log_path.write_bytes(rewritten)
        os.utime(log_path, ns=(frozen_mtime, frozen_mtime))
        assert log_path.stat().st_size == before[1]
        assert log_path.stat().st_mtime_ns == frozen_mtime

        with pytest.raises(GenerationConfigError, match="capture refused"):
            diagnostic_log_text_for_this_run(log_path, before)


class TestAuthoringCapital:
    @pytest.mark.parametrize(
        ("with_root", "limit", "substitute"),
        ((False, False, False), (True, False, False), (True, True, False), (True, True, True)),
    )
    def test_smoke_and_diagnostic_forward_an_explicit_deposit_unchanged(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, with_root: bool, limit: bool,
        substitute: bool,
    ) -> None:
        from hashlib import sha256

        approved = _research_terminal_under(tmp_path)
        terminal_dir = Path(approved.path).parent
        ex5_path = tmp_path / "workspace" / "candidate-capital" / "Experts" / "strategy.ex5"
        ex5_path.parent.mkdir(parents=True)
        ex5_path.write_bytes(b"fake-ex5")
        from dataclasses import replace

        from rtb.tester import pending_registry
        from tests.test_professional_evidence import _profile

        custody = {}
        if with_root:
            root = tmp_path / "common"
            (root / "Files").mkdir(parents=True)
            monkeypatch.setattr(pending_registry, "_observe_custody", lambda path, **_policy: None)
            custody["pending_registry_authority"] = (
                pending_registry.PendingRegistryAuthority.from_profile(
                    replace(_profile(), deposit=25_000.0, commondata_path=str(root))
                )
            )
        deposits: list[object] = []

        def _fake_run_backtest(_approved, _ex5_path, **kwargs):
            assert ("require_limit_completion" in kwargs) is limit
            assert ("expected_limit_ex5_sha256" in kwargs) is limit
            if limit:
                assert kwargs["require_limit_completion"] is True
                assert kwargs["expected_limit_ex5_sha256"] == sha256(b"fake-ex5").hexdigest()
            assert ("pending_registry_authority" in kwargs) is with_root
            if with_root:
                assert kwargs["pending_registry_authority"] is custody["pending_registry_authority"]
            deposits.append(kwargs["deposit"])
            if len(deposits) == 2:
                log_dir = _agent_log(terminal_dir).parent
                log_dir.mkdir(parents=True, exist_ok=True)
                _agent_log(terminal_dir).write_text(
                    _agent_frame(terminal_dir, _ex5_path, "RTB|diagnostic evidence\n"),
                    encoding="utf-8")
            report_path = tmp_path / "report.htm"
            report_path.write_bytes(b"<html></html>")
            return report_path

        monkeypatch.setattr(adapters_module, "run_backtest", _fake_run_backtest)
        monkeypatch.setattr(
            adapters_module,
            "parse_report",
            lambda _path: type(
                "Report", (), {"metrics": type("Metrics", (), {"total_trades": 1})()}
            )(),
        )
        smoke = make_real_smoke_fn(
            approved, symbol="EURUSD", period="H1", from_date=date(2024, 1, 1),
            to_date=date(2024, 1, 2), min_trades=1, deposit=25_000.0, **custody,
        )
        diagnostic = make_real_diagnostic_fn(
            approved, symbol="EURUSD", period="H1", from_date=date(2024, 1, 1),
            to_date=date(2024, 1, 2), deposit=25_000.0, **custody,
        )

        if limit:
            expected = sha256(ex5_path.read_bytes()).hexdigest()
            smoke = smoke.with_limit_completion(expected).with_limits(smoke.limits)
            diagnostic = diagnostic.with_limits(diagnostic.limits).with_limit_completion(expected)
        if substitute:
            stage = adapters_module._stage_ex5_for_backtest
            owned = []

            def substituted(expert, target):
                staged, directory = stage(expert, target)
                owned.append(directory)
                staged.write_bytes(b"substituted-ex5")
                return staged, directory

            monkeypatch.setattr(adapters_module, "_stage_ex5_for_backtest", substituted)
            for adapter in (smoke, diagnostic):
                with pytest.raises(GenerationConfigError, match="LIMIT staged expert"):
                    adapter(ex5_path, {})
            assert not deposits and owned and all(not path.exists() for path in owned)
            return
        assert smoke(ex5_path, {}).passed is True
        assert diagnostic(ex5_path, {}) == "RTB|diagnostic evidence\n"
        assert deposits == [25_000.0, 25_000.0]

    def test_adapters_cannot_arm_limit_without_captured_custody(self, tmp_path, monkeypatch):
        approved = _research_terminal_under(tmp_path)
        def unexpected_dispatch(*_args, **_kwargs):
            pytest.fail("tester must not be called")

        monkeypatch.setattr(adapters_module, "run_backtest", unexpected_dispatch)
        options = dict(symbol="EURUSD", period="H1", from_date=date(2024, 1, 1),
                       to_date=date(2024, 1, 2))
        for adapter in (make_real_smoke_fn(approved, min_trades=1, **options),
                        make_real_diagnostic_fn(approved, **options)):
            with pytest.raises(GenerationConfigError, match="LIMIT.*captured pending custody"):
                adapter.with_limit_completion("a" * 64)

    @pytest.mark.parametrize("deposit", (0.0, -1.0, float("nan"), float("inf")))
    def test_invalid_deposit_is_refused_before_any_tester_call(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, deposit: float
    ) -> None:
        approved = _research_terminal_under(tmp_path)
        monkeypatch.setattr(
            adapters_module,
            "run_backtest",
            lambda *_args, **_kwargs: pytest.fail("tester must not be called"),
        )

        with pytest.raises(GenerationConfigError, match="deposit"):
            make_real_smoke_fn(
                approved, symbol="EURUSD", period="H1", from_date=date(2024, 1, 1),
                to_date=date(2024, 1, 2), min_trades=1, deposit=deposit,
            )
        with pytest.raises(GenerationConfigError, match="deposit"):
            make_real_diagnostic_fn(
                approved, symbol="EURUSD", period="H1", from_date=date(2024, 1, 1),
                to_date=date(2024, 1, 2), deposit=deposit,
            )

    def test_legacy_factory_calls_continue_to_use_the_documented_default_deposit(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        approved = _research_terminal_under(tmp_path)
        ex5_path = tmp_path / "workspace" / "candidate-legacy-capital" / "Experts" / "strategy.ex5"
        ex5_path.parent.mkdir(parents=True)
        ex5_path.write_bytes(b"fake-ex5")
        captured: dict[str, object] = {}

        def _fake_run_backtest(_approved, _ex5_path, **kwargs):
            captured["deposit"] = kwargs["deposit"]
            report_path = tmp_path / "report.htm"
            report_path.write_bytes(b"<html></html>")
            return report_path

        monkeypatch.setattr(adapters_module, "run_backtest", _fake_run_backtest)
        monkeypatch.setattr(
            adapters_module,
            "parse_report",
            lambda _path: type(
                "Report", (), {"metrics": type("Metrics", (), {"total_trades": 1})()}
            )(),
        )
        smoke = make_real_smoke_fn(
            approved, symbol="EURUSD", period="H1", from_date=date(2024, 1, 1),
            to_date=date(2024, 1, 2), min_trades=1,
        )

        assert smoke(ex5_path, {}).passed is True
        assert captured["deposit"] == 10_000.0


class TestExplicitAuthoringInputs:
    def test_smoke_forwards_the_explicit_design_input_map_unchanged(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        approved = _research_terminal_under(tmp_path)
        ex5_path = tmp_path / "workspace" / "candidate-inputs" / "Experts" / "strategy.ex5"
        ex5_path.parent.mkdir(parents=True)
        ex5_path.write_bytes(b"fake-ex5")
        explicit_inputs = {"InpRiskPerTrade": 50.0, "InpDiagnosticMode": False}
        captured: dict[str, object] = {}

        def _fake_run_backtest(_approved, _ex5_path, **kwargs):
            captured["inputs"] = kwargs["inputs"]
            report_path = tmp_path / "report.htm"
            report_path.write_bytes(b"<html></html>")
            return report_path

        class _Metrics:
            total_trades = 1

        monkeypatch.setattr(adapters_module, "run_backtest", _fake_run_backtest)
        monkeypatch.setattr(
            adapters_module,
            "parse_report",
            lambda _path: type("Report", (), {"metrics": _Metrics()})(),
        )

        smoke = make_real_smoke_fn(
            approved,
            symbol="XAUUSD",
            period="H1",
            from_date=date(2024, 1, 1),
            to_date=date(2024, 1, 2),
            min_trades=1,
        )

        assert smoke(ex5_path, explicit_inputs).passed is True
        assert captured["inputs"] is explicit_inputs

    def test_diagnostic_forces_its_flag_while_preserving_explicit_design_inputs(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        approved = _research_terminal_under(tmp_path)
        terminal_dir = Path(approved.path).parent
        ex5_path = (
            tmp_path / "workspace" / "candidate-diagnostic-inputs" / "Experts" / "strategy.ex5"
        )
        ex5_path.parent.mkdir(parents=True)
        ex5_path.write_bytes(b"fake-ex5")
        explicit_inputs = {"InpRiskPerTrade": 50.0, "InpDiagnosticMode": False}
        captured: dict[str, object] = {}

        def _fake_run_backtest(_approved, _ex5_path, **kwargs):
            captured["inputs"] = kwargs["inputs"]
            log_dir = _agent_log(terminal_dir).parent
            log_dir.mkdir(parents=True, exist_ok=True)
            _agent_log(terminal_dir).write_text(
                    _agent_frame(terminal_dir, _ex5_path, "RTB|diagnostic evidence\n"),
                    encoding="utf-8")
            return tmp_path / "report.htm"

        monkeypatch.setattr(adapters_module, "run_backtest", _fake_run_backtest)
        diagnostic = make_real_diagnostic_fn(
            approved,
            symbol="XAUUSD",
            period="H1",
            from_date=date(2024, 1, 1),
            to_date=date(2024, 1, 2),
        )

        assert diagnostic(ex5_path, explicit_inputs) == "RTB|diagnostic evidence\n"
        assert captured["inputs"] == {"InpRiskPerTrade": 50.0, "InpDiagnosticMode": True}


def _agent_log(root):
    return root / "Tester/Agent-127.0.0.1-3000/logs" / f"{datetime.now(UTC):%Y%m%d}.log"


def _agent_frame(root, staged, payload):
    marker = staged.relative_to(root / "MQL5")
    return (f"testing of {marker} from a to b started with inputs:\n" + payload +
            f"test {marker} on EURUSD,H1 thread finished\n")


@pytest.mark.parametrize("case", ["complete", "missing", "stale", "foreign", "repeat",
                                  "unfinished", "cross-date", "partial", "rewrite", "touch",
                                  "split-rollover", "terminal-only", "wrong-finish"])
def test_diagnostic_selects_complete_agent_not_clipped_terminal(tmp_path, monkeypatch, case):
    from rtb.flow.diagnostics import parse_diagnostic_log
    from rtb.flow.errors import DiagnosticParseError

    approved = _research_terminal_under(tmp_path)
    root = Path(approved.path).parent
    expert = tmp_path / "workspace/Experts/strategy.ex5"
    expert.parent.mkdir(parents=True)
    expert.write_bytes(b"fake")
    agent = _agent_log(root)
    agent.parent.mkdir(parents=True)
    payload = "RTB|1.15.0|bbatr_state|reason=" + "x" * 520 + ";end=1\n"
    clipped = payload[:511] + "\n"
    with pytest.raises(DiagnosticParseError, match="end=1"):
        parse_diagnostic_log(clipped, expected_kernel_version="1.15.0")
    if case not in ("missing", "terminal-only"):
        agent.write_text(payload, encoding="utf-8")
    emitted = []
    monkeypatch.setattr(adapters_module, "_emit_operator_report",
                        lambda *args, **kwargs: emitted.append(kwargs))

    def run(target, staged, **kwargs):
        terminal = root / "Tester/logs" / agent.name
        terminal.parent.mkdir(parents=True)
        terminal.write_text(payload if case == "terminal-only" else clipped, encoding="utf-8")
        frame = _agent_frame(root, staged, payload)
        if case == "foreign":
            frame = _agent_frame(root, staged.with_name("foreign.ex5"), payload)
        if case == "wrong-finish":
            frame = frame.replace(
                f"test {staged.relative_to(root / 'MQL5')} on", "test Experts/foreign.ex5 on")
        if case == "repeat":
            frame += frame
        if case == "split-rollover":
            frame, finish = frame.rsplit("test ", 1)
            other = agent.with_name(f"{datetime.now(UTC).date() + timedelta(days=1):%Y%m%d}.log")
            other.write_text("test " + finish, encoding="utf-8")
        if case == "unfinished":
            frame = frame.rsplit("test ", 1)[0]
        if case == "partial":
            frame = frame.rstrip("\n")
        if case == "rewrite":
            agent.write_text("rewritten\n", encoding="utf-8")
        if case == "touch":
            os.utime(agent, None)
        if case not in ("missing", "stale", "touch", "rewrite", "terminal-only"):
            with agent.open("a", encoding="utf-8") as stream:
                stream.write(frame)
        if case == "cross-date":
            other = agent.with_name(f"{datetime.now(UTC).date() + timedelta(days=1):%Y%m%d}.log")
            other.write_text(frame, encoding="utf-8")
        return tmp_path / "report.htm"

    monkeypatch.setattr(adapters_module, "run_backtest", run)
    adapter = make_real_diagnostic_fn(approved, symbol="EURUSD", period="H1",
                                    from_date=date(2024, 1, 1), to_date=date(2024, 1, 2))
    if case == "complete":
        text = adapter(expert, {})
        assert text == payload
        assert len(parse_diagnostic_log(text, expected_kernel_version="1.15.0")) == 1
        assert emitted[0]["stage"] == "diagnostic"
        assert emitted[0]["journal_text"] == payload
        assert emitted[0]["report_path"] == tmp_path / "report.htm"
        assert emitted[0]["design_root"] == expert.parent.parent
    else:
        with pytest.raises(GenerationConfigError):
            adapter(expert, {})
        assert not emitted
    assert not (root / "MQL5/Experts/rtb-generation/workspace").exists()


# MT5 build observed 2026-11-01 wrote the finish line of EURUSD H4 diagnostic runs
# with an empty symbol/timeframe context ("... on  thread finished"); the start line
# still named EURUSD,H4. The expert path, not the context, attributes the run.
_EMPTY_CONTEXT_START = ("CS\t0\t09:30:44.351\tTester\tEURUSD,H4: testing of {name} from "
                        "2022.01.01 00:00 to 2025.10.31 00:00 started with inputs:")
_EMPTY_CONTEXT_FINISH = "CS\t0\t09:30:45.039\tTester\ttest {name} on  thread finished"


def test_a_finish_line_with_an_empty_market_context_still_closes_its_own_run():
    marker = r"Experts\rtb-generation\design-001\design-001.ex5"
    payload = "RTB|1.15.0|SIGNAL_EVAL|bar_time=2022.01.03 00:00:00"
    delta = "\n".join([_EMPTY_CONTEXT_START.format(name=marker), payload,
                       _EMPTY_CONTEXT_FINISH.format(name=marker)]) + "\n"

    selected, starts = adapters_module._select_agent_payloads(
        delta, adapters_module.ntpath.normcase(marker), require_finish=True)

    assert starts == 1
    assert len(selected) == 1 and selected[0].endswith(payload)


def test_an_empty_context_finish_for_another_expert_is_still_refused():
    marker = r"Experts\rtb-generation\design-001\design-001.ex5"
    other = r"Experts\rtb-generation\design-002\design-002.ex5"
    delta = "\n".join([_EMPTY_CONTEXT_START.format(name=marker),
                       _EMPTY_CONTEXT_FINISH.format(name=other)]) + "\n"

    with pytest.raises(ValueError, match="unmatched-execution-finish"):
        adapters_module._select_agent_payloads(
            delta, adapters_module.ntpath.normcase(marker), require_finish=True)


def test_limit_adapter_input_transform_and_guards_survive_arming():
    """Reused LIMIT targets keep the native adapter (magic rewrite) and the post-mint
    guards installed before the verifier arms the authenticated build."""
    from rtb.flow.adapters import _LimitedAdapter

    seen = []

    def run(ex5_path, inputs, limits, **policy):
        seen.append((dict(inputs), policy))
        return "report"

    order = []
    adapter = _LimitedAdapter(run, _pending_custody_recheck=lambda: order.append("custody"))
    owned = adapter.with_input_transform(lambda m: {**m, "InpMagicNumber": 77})
    guarded = owned.with_limit_smoke_guards(
        lambda path, inputs: order.append(("prepare", inputs["InpMagicNumber"])),
        lambda: order.append("launch"),
    )
    armed = guarded.with_limit_completion("a" * 64)
    assert type(owned) is type(guarded) is type(armed) is _LimitedAdapter
    assert armed(Path("x.ex5"), {"InpMagicNumber": 1}) == "report"
    (inputs, policy), = seen
    assert inputs == {"InpMagicNumber": 77}
    assert policy["require_limit_completion"] is True
    assert policy["expected_ex5_sha256"] == "a" * 64
    policy["before_limit_launch"]()
    assert order == ["custody", ("prepare", 1), "launch"]
