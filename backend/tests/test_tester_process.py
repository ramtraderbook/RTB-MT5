"""Tests for the Strategy Tester process-control launcher (PR2, Phase 2;
PR5/WU-2, Phase 4 — process-tree kill + terminal isolation).

Covers spec `tester-process-control` scenarios: dependency-injected
launch (`FakeRunner` only, zero real terminals), timeout enforcement,
per-job isolated working directories, and non-zero exit surfaced (not
swallowed). Also covers the PR2 FORWARD CONSTRAINT recorded in Engram
`rtb-mt5/phase2-guard-hardening` (adversarial-review finding #3,
before this launcher was built): `launch()` requires an
`ApprovedTarget` — never a raw string — and independently re-verifies
`os.path.realpath(approved.path)` against the research prefix AT SPAWN
TIME, never trusting that a token's path is still valid.

`FakeRunner` here is a real, standalone `ProcessRunner` double (not a
mock) — it implements the same `run()` signature production code uses,
so every test below exercises `launch()` completely without spawning
any real terminal. `TestSubprocessRunner` is the sole exception: it
directly unit-tests the production `ProcessRunner` using a trivial
Python subprocess (never `terminal64.exe`/`metaeditor64.exe`) so the
real `subprocess.run` wiring itself is proven correct once, in
isolation.

These are the MANDATORY RED tests (tasks 2.7-2.10 plus this PR's
explicit type/spawn-time-reverification/timeout/non-zero-exit
requirements): written before `rtb.tester.process` existed, they fail
at collection/import time (`ModuleNotFoundError`) until `process.py` is
implemented (task 2.11).

`TestProcessTreeKillOnTimeout`, `TestBoundedDrainNeverHangs`,
`TestForeignProcessNeverTargeted`, and `TestRefuseForeignPidGuard`
(PR5/WU-2, Phase 4, tasks 4.1-4.2) are the MANDATORY RED tests for the
CRITICAL terminal-isolation incident (Engram
`rtb-mt5/terminal-isolation-process-kill`): a prior real-terminal
validation killed the user's OTHER, unrelated MT5 terminal (a
live-strategy terminal) by using `taskkill /IM terminal64.exe` — an
image-name kill that terminates EVERY installation, not just the one
this system spawned. These tests use only dummy Python child processes
spawned by the test itself — never a real MT5 terminal — and prove:
(1) our own spawned process TREE is fully terminated on timeout via a
PID-scoped `taskkill /T /F /PID <our pid>`, with no orphaned
descendants; (2) the post-kill drain is time-bounded so the timeout
path itself can never hang, even if the tree-kill fails to reach a
descendant; (3) a process this system did NOT spawn is never touched,
even while a same-process-run timeout/kill is in flight; (4) the
internal kill-target guard clause refuses (raises) rather than ever
invoking `kill_tree` on a PID that does not match the one this system
itself spawned.

`TestForeignTerminalPreflightRefusesAndNeverKills`,
`TestOwnTrackedPidPreflightBoundedWaitThenRefuse`,
`TestNoRunningTerminalPreflightProceeds`, and
`TestPreflightEnumerationIsReadOnly` (Phase 4c
`phase-4c-real-terminal-compat`, PR4, tasks 4.1-4.2) are the MANDATORY
RED tests for the isolation-safe already-running-terminal preflight —
the SAME incident's forward-looking safeguard: enumeration feeds ONLY
a refusal decision, never a kill/wait-then-kill decision. Every test
below injects a fake `ProcessLister` (`_FakeProcessLister`) — NO real
MT5 terminal is enumerated or spawned by any of these. The autouse
`_no_real_process_enumeration` and `_reset_spawned_pids_registry`
fixtures below also protect every PRE-EXISTING test in this file: they
call `process.launch()` without injecting a `process_lister` at all,
which (by design) now falls back to the production
`PowerShellProcessLister` — and `_approved()`'s literal path
(`C:/MT5/Research-01/terminal64.exe`) is not a made-up placeholder, it
is the ACTUAL install path of the real research terminal from the
incident, so a real, unpatched default here would make this entire
file's outcome depend on whether that real terminal happens to be
running on this machine at test time.
"""

from __future__ import annotations

import ast
import base64
import hashlib
import importlib
import inspect
import json
import os
import subprocess
import sys
import threading
import time
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest

from rtb.registry.models import Mode, TerminalConfig
from rtb.tester import process
from rtb.tester.attestation import TickAttestationError, TickRecord, canonical_tick_stream
from rtb.tester.errors import (
    ForeignTerminalRunningError,
    GuardRefusal,
    ProcessEnumerationError,
    ProcessExitCodeError,
    ProcessLaunchError,
)
from rtb.tester.exploratory import canonical_m1_ohlc_identity
from rtb.tester.guard import ApprovedTarget
from rtb.tester.journal import RotatingJournal
from rtb.tester.tick_divergence import (
    build_tick_segment_evidence,
    parse_tick_segment_evidence_json,
)

_RESEARCH_PREFIX = "C:/MT5/Research-"


@pytest.mark.parametrize("symbol", ["XAUUSD+", "US30!", "GBPUSD&", "A.*[x]", " café "])
def test_progress_ini_observes_exact_writer_symbol(tmp_path: Path, symbol: str) -> None:
    from datetime import date

    from rtb.tester.config_gen import BacktestConfig, write_tester_ini

    config = tmp_path / "tester.ini"
    write_tester_ini(BacktestConfig(
        expert="example.ex5", symbol=symbol, period="H1", from_date=date(2020, 1, 1),
        to_date=date(2020, 1, 2), report="report",
    ), config)
    journal, report = tmp_path / "agent.log", tmp_path / "report.htm"
    runner = process.OwnedProcessRunner(
        owner_name="fake", terminal_data_dir=tmp_path, lease_sha256="a" * 64,
        journal_path=journal, launcher=object(),
    )
    observer = runner._progress_observer_from_command([f"/config:{config}"], report)
    assert observer is not None
    observer.begin()
    journal.write_text(
        f"a\tb\tc\tTester\t{symbol},H1: testing of Experts\\example.ex5 from "
        "2020.01.01 00:00 to 2020.01.02 00:00 started with inputs:\n"
        f"a\tb\tc\tTester\ttest Experts\\example.ex5 on {symbol},H1 thread finished\n",
        encoding="utf-8",
    )
    report.write_text("report", encoding="utf-8")
    assert observer.sample().phase == "finalization"
    wrong_journal, wrong_report = tmp_path / 'wrong.log', tmp_path / 'wrong.htm'
    runner.journal_path = wrong_journal
    wrong = runner._progress_observer_from_command([f'/config:{config}'], wrong_report)
    assert wrong is not None
    wrong.begin()
    wrong_journal.write_text(
        f'a\tb\tc\tTester\t{symbol}x,H1: testing of Experts\\example.ex5 from '
        '2020.01.01 00:00 to 2020.01.02 00:00 started with inputs:\n', encoding='utf-8',
    )
    wrong_report.write_text('report', encoding='utf-8')
    assert wrong.sample().phase == 'unknown'


@pytest.mark.parametrize(
    ("sample", "expected"),
    [
        (None, "phase=unknown backlog=unknown report=unknown"),
        (SimpleNamespace(phase="unknown", backlog=True, report_present=None),
         "phase=unknown backlog=true report=unknown"),
        (SimpleNamespace(phase="calculation", backlog=False, report_present=False),
         "phase=calculation backlog=false report=missing"),
        (SimpleNamespace(phase="finalization", backlog=False, report_present=True),
         "phase=finalization backlog=false report=present"),
        (SimpleNamespace(phase="secret", backlog="secret", report_present="secret"),
         "phase=unknown backlog=unknown report=unknown"),
    ],
)
def test_progress_timeout_exposes_only_allowlisted_state(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, sample: object, expected: str,
) -> None:
    _identity_realpath(monkeypatch)
    runner = FakeRunner(process.ProcessResult(None, "", "", True))
    runner.progress_supervision = True
    runner.progress_state = sample
    runner.stop_reason = "authorized_total_deadline"
    with pytest.raises(process.ProcessTimeoutError) as raised:
        process.launch(_approved(), args=[], cwd=tmp_path, runner=runner, timeout=900,
                       research_prefix=_RESEARCH_PREFIX)
    message = str(raised.value)
    command = [str(_approved().path).replace('/', '\\'), '/portable']
    assert message == (
        f"terminal 'research_01' authorized total deadline expired ({expected}) "
        f"(command: {command!r}, job dir: {tmp_path.absolute()})"
    )
    assert "secret" not in message


def test_progress_timeout_before_spawn_and_legacy_message(tmp_path: Path, monkeypatch) -> None:
    _identity_realpath(monkeypatch)
    runner = process.OwnedProcessRunner(
        owner_name="fake", terminal_data_dir=tmp_path, lease_sha256="a" * 64,
        journal_path=tmp_path / "journal", launcher=object(), runtime_deadline=1,
        progress_supervision=True,
    )
    monkeypatch.setattr(process.time, "monotonic", lambda: 2.0)
    with pytest.raises(process.ProcessTimeoutError) as raised:
        process.launch(_approved(), args=[], cwd=tmp_path, runner=runner, timeout=900,
                       research_prefix=_RESEARCH_PREFIX)
    command = [str(_approved().path).replace('/', '\\'), '/portable']
    assert str(raised.value) == (
        "terminal 'research_01' authorized total deadline expired "
        "(phase=unknown backlog=unknown report=unknown) "
        f"(command: {command!r}, job dir: {tmp_path.absolute()})"
    )
    legacy = FakeRunner(process.ProcessResult(None, '', '', True))
    legacy.progress_state = SimpleNamespace(phase='finalization', backlog=True, report_present=True)
    legacy.stop_reason = 'runtime_timeout'
    with pytest.raises(process.ProcessTimeoutError) as raised:
        process.launch(_approved(), args=[], cwd=tmp_path, runner=legacy, timeout=900,
                       research_prefix=_RESEARCH_PREFIX)
    assert str(raised.value) == (
        f"terminal 'research_01' timed out after 900s (command: {command!r}, "
        f"job dir: {tmp_path.absolute()})"
    )


def test_progress_inactivity_timeout_message_is_exact(tmp_path: Path, monkeypatch) -> None:
    _identity_realpath(monkeypatch)
    runner = FakeRunner(process.ProcessResult(None, '', '', True))
    runner.progress_supervision = True
    runner.stop_reason = 'possible_report_finalization_stall'
    runner.inactivity_timeout_seconds = 900
    runner.progress_state = SimpleNamespace(
        phase='finalization', backlog=False, report_present=True,
    )
    with pytest.raises(process.ProcessTimeoutError) as raised:
        process.launch(_approved(), args=[], cwd=tmp_path, runner=runner, timeout=900,
                       research_prefix=_RESEARCH_PREFIX)
    command = [str(_approved().path).replace('/', '\\'), '/portable']
    assert str(raised.value) == (
        "terminal 'research_01' possible report finalization stall after 900 seconds "
        "without observable report progress (phase=finalization backlog=false report=present) "
        f"(command: {command!r}, job dir: {tmp_path.absolute()})"
    )


def test_progress_runtime_timeout_fallback_message_is_exact(tmp_path: Path, monkeypatch) -> None:
    _identity_realpath(monkeypatch)
    runner = FakeRunner(process.ProcessResult(None, '', '', True))
    runner.progress_supervision = True
    runner.stop_reason = 'runtime_timeout'
    runner.progress_state = None
    with pytest.raises(process.ProcessTimeoutError) as raised:
        process.launch(_approved(), args=[], cwd=tmp_path, runner=runner, timeout=900,
                       research_prefix=_RESEARCH_PREFIX)
    command = [str(_approved().path).replace('/', '\\'), '/portable']
    assert str(raised.value) == (
        "terminal 'research_01' timed out after 900s "
        "(phase=unknown backlog=unknown report=unknown) "
        f"(command: {command!r}, job dir: {tmp_path.absolute()})"
    )


@pytest.mark.parametrize('symbol', ['', 'EURUSD\x01', 'EURUSD\t'])
def test_progress_ini_refuses_empty_or_control_symbol(tmp_path: Path, symbol: str) -> None:
    config = tmp_path / 'tester.ini'
    config.write_text('[Tester]\nExpert=example.ex5\nSymbol=' + symbol +
                      '\nPeriod=H1\nFromDate=2020.01.01\nToDate=2020.01.02\n',
                      encoding='utf-8')
    runner = process.OwnedProcessRunner(
        owner_name='fake', terminal_data_dir=tmp_path, lease_sha256='a' * 64,
        journal_path=tmp_path / 'journal', launcher=object(),
    )
    assert runner._progress_observer_from_command([f'/config:{config}'], tmp_path / 'r') is None


@pytest.mark.parametrize('symbol', ['EURUSD\r', 'EURUSD\n', 'EURUSD\t', 'EURUSD\x01'])
def test_progress_ini_writer_rejects_controls_before_write(tmp_path: Path, symbol: str) -> None:
    from datetime import date

    from rtb.tester.config_gen import BacktestConfig, write_tester_ini
    from rtb.tester.errors import ConfigError

    existing = tmp_path / 'existing.ini'
    existing.write_bytes(b'unchanged')
    target = tmp_path / 'new.ini'
    with pytest.raises(ConfigError):
        write_tester_ini(BacktestConfig(
            expert='example.ex5', symbol=symbol, period='H1', from_date=date(2020, 1, 1),
            to_date=date(2020, 1, 2), report='report',
        ), target)
    assert not target.exists()
    assert existing.read_bytes() == b'unchanged'


def test_progress_ini_duplicate_and_control_only_disable_observer(tmp_path: Path) -> None:
    runner = process.OwnedProcessRunner(
        owner_name='fake', terminal_data_dir=tmp_path, lease_sha256='a' * 64,
        journal_path=tmp_path / 'journal', launcher=object(),
    )
    config = tmp_path / 'tester.ini'
    base = ('[Tester]\nExpert=example.ex5\nSymbol=EURUSD\nPeriod=H1\n'
            'FromDate=2020.01.01\nToDate=2020.01.02\nReport=result\n')
    command = [f'/config:{config}']
    config.write_text(base, encoding='utf-8')
    assert runner._progress_observer_from_command(command, tmp_path / 'result.htm') is not None
    for malformed in (base + 'Symbol=GBPUSD\n', base.replace('EURUSD', 'EURUSD\t')):
        config.write_text(malformed, encoding='utf-8')
        assert runner._progress_observer_from_command(command, tmp_path / 'result.htm') is None
        assert runner._report_path_from_command(command) == tmp_path / 'result.htm'


@pytest.mark.parametrize(('case', 'state'), [
    ('begin', 'phase=unknown backlog=unknown report=unknown'),
    ('sample', 'phase=unknown backlog=unknown report=unknown'),
    ('ini', 'phase=unknown backlog=unknown report=unknown'),
    ('unknown', 'phase=unknown backlog=true report=unknown'),
    ('calculation', 'phase=calculation backlog=false report=missing'),
    ('finalization', 'phase=finalization backlog=false report=present'),
    ('stall', 'phase=finalization backlog=false report=present'),
    ('malicious', 'phase=unknown backlog=unknown report=unknown'),
])
def test_progress_public_owned_loop_diagnostics(tmp_path: Path, monkeypatch, case, state) -> None:
    _identity_realpath(monkeypatch)
    clock = [1.0]
    monkeypatch.setattr(process.time, 'monotonic', lambda: clock[0])
    calls = []

    class Observer:
        def begin(self):
            if case == 'begin':
                raise OSError('secret')

        def sample(self):
            if case == 'sample':
                raise OSError('secret')
            values = {
                'unknown': ('unknown', True, None),
                'calculation': ('calculation', False, False),
                'finalization': ('finalization', False, True),
                'stall': ('finalization', False, True),
                'malicious': ('secret', 'secret', 'secret'),
            }
            phase, backlog, present = values[case]
            return SimpleNamespace(phase=phase, backlog=backlog, report_present=present,
                                   inactivity_authority=case == 'stall', token=0)

    class Owned:
        def resume(self): calls.append('resume')
        def request_termination(self): calls.append('terminate')
        def close(self): calls.append('close')
        def communicate_tree(self, **options):
            if 'runtime_deadline' in options:
                if 'on_poll' in options:
                    for _ in range(11 if case == 'stall' else 1):
                        options['on_poll']()
                        clock[0] += 100
                clock[0] = 2000.0
                raise TimeoutError('secret')
            return 0, '', ''

    class Launcher:
        def start_attested(self, *_args, **_kwargs):
            return Owned(), object()

    runner = process.OwnedProcessRunner(
        owner_name='fake', terminal_data_dir=tmp_path, lease_sha256='a' * 64,
        journal_path=tmp_path / 'journal', report_path=tmp_path / 'report',
        launcher=Launcher(), progress_observer=None if case == 'ini' else Observer(),
        progress_supervision=True, inactivity_timeout_seconds=900, runtime_deadline=2000,
    )
    args = []
    if case == 'ini':
        config = tmp_path / 'unsupported.ini'
        config.write_text('[Tester]\nExpert=example.ex5\nSymbol=EURUSD\nPeriod=H7\n'
                          'FromDate=2020.01.01\nToDate=2020.01.02\n', encoding='utf-8')
        args = [f'/config:{config}']
    with pytest.raises(process.ProcessTimeoutError) as raised:
        process.launch(_approved(), args=args, cwd=tmp_path, runner=runner, timeout=900,
                       research_prefix=_RESEARCH_PREFIX)
    command = [str(_approved().path).replace('/', '\\'), *args, '/portable']
    cause = (
        'possible report finalization stall after 900 seconds without observable report progress'
        if case == 'stall' else 'authorized total deadline expired'
    )
    assert str(raised.value) == (
        f"terminal 'research_01' {cause} ({state}) "
        f"(command: {command!r}, job dir: {tmp_path.absolute()})"
    )
    assert 'secret' not in str(raised.value)
    assert calls == ['resume', 'terminate', 'close']
    assert runner.stop_reason == (
        'possible_report_finalization_stall' if case == 'stall' else 'authorized_total_deadline'
    )
    assert runner.artifact_evidence is None


def test_chunked_tick_reader_preserves_order_without_boundary_replay() -> None:
    import numpy as np

    calls: list[tuple[datetime, datetime]] = []
    observed: list[TickRecord] = []
    dtype = [
        ("time", "i8"), ("time_msc", "i8"), ("bid", "f8"), ("ask", "f8"),
        ("last", "f8"), ("volume", "u8"), ("volume_real", "f8"), ("flags", "u4"),
    ]

    def copy_ticks_range(_symbol, start, end, _flags):
        calls.append((start, end))
        values = []
        for instant in (start, end):
            time_msc = int(instant.timestamp() * 1000)
            tick = TickRecord(time_msc // 1000, time_msc, 1.0, 1.1, 1.05, 2, 2.0, 2)
            observed.append(tick)
            values.append(tuple(getattr(tick, name) for name, _kind in dtype))
        return np.array(values, dtype=dtype)

    start = datetime(2019, 1, 1, tzinfo=UTC)
    end = start + timedelta(days=70)
    evidence = process.copy_ticks_range_chunked(
        copy_ticks_range, "EURUSD", start, end, -1, chunk_days=31, timeframe="M15",
    )

    assert len(calls) == 3
    assert all(next_start > prior_end for (_, prior_end), (next_start, _) in zip(
        calls[:-1], calls[1:], strict=True,
    ))
    expected = canonical_tick_stream(observed)
    assert evidence.payload is None
    assert (evidence.count, evidence.digest) == (expected.count, expected.digest)
    assert evidence.segment_evidence_json is not None
    assert parse_tick_segment_evidence_json(evidence.segment_evidence_json) == (
        build_tick_segment_evidence(
            observed, symbol="EURUSD", timeframe="M15", start_utc=start,
            end_utc=end + timedelta(milliseconds=1)))


def test_chunked_tick_reader_never_concatenates_the_complete_union(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import numpy as np

    dtype = [
        ("time", "i8"), ("time_msc", "i8"), ("bid", "f8"), ("ask", "f8"),
        ("last", "f8"), ("volume", "u8"), ("volume_real", "f8"), ("flags", "u4"),
    ]

    def copy_ticks_range(_symbol, start, _end, _flags):
        time_msc = int(start.timestamp() * 1000)
        return np.array(
            [(time_msc // 1000, time_msc, 1.0, 1.1, 1.05, 2, 2.0, 2)], dtype=dtype,
        )

    monkeypatch.setattr(np, "concatenate", lambda *_a, **_k: pytest.fail("full union allocated"))
    start = datetime(2019, 1, 1, tzinfo=UTC)
    evidence = process.copy_ticks_range_chunked(
        copy_ticks_range, "EURUSD", start, start + timedelta(days=70), -1,
        chunk_days=31,
    )
    assert evidence.count == 3 and evidence.payload is None


def test_chunked_tick_reader_preserves_same_millisecond_duplicates() -> None:
    from rtb.tester.mql_tick_reader import MQL_TICK_CHANGED_FIELDS

    start = datetime(2019, 1, 1, tzinfo=UTC)
    time_msc = int(start.timestamp() * 1000)
    ticks = (
        {
            "time": time_msc // 1000, "time_msc": time_msc,
            "bid": 1.0, "ask": 1.1, "last": 1.05, "volume": 2,
            "volume_real": 2.0, "flags": 2,
        },
        {
            "time": time_msc // 1000, "time_msc": time_msc,
            "bid": 1.01, "ask": 1.11, "last": 1.06, "volume": 3,
            "volume_real": 3.0, "flags": sum(set(MQL_TICK_CHANGED_FIELDS.values())),
        },
    )
    evidence = process.copy_ticks_range_chunked(
        lambda *_args: ticks, "EURUSD", start, start + timedelta(days=1), -1,
    )
    expected = canonical_tick_stream(tuple(TickRecord(**tick) for tick in ticks))
    assert (evidence.count, evidence.digest) == (expected.count, expected.digest)


def test_chunked_tick_reader_adds_bounded_sanitized_chunk_context() -> None:
    import numpy as np

    start = datetime(2020, 1, 1, tzinfo=UTC)
    end = start + timedelta(days=1)
    time_msc = int(start.timestamp() * 1000)
    rows = np.array(
        [(time_msc // 1000, time_msc, 123.456, float("inf"), 0.0, 0, 0.0, 2)],
        dtype=[
            ("time", "i8"), ("time_msc", "i8"), ("bid", "f8"), ("ask", "f8"),
            ("last", "f8"), ("volume", "u8"), ("volume_real", "f8"), ("flags", "u4"),
        ],
    )
    unsafe_symbol = "GBPJPY password=credential C:\\private\\account123456"

    with pytest.raises(TickAttestationError) as captured:
        process.copy_ticks_range_chunked(
            lambda *_args: rows, unsafe_symbol, start, end, -1,
        )

    message = str(captured.value)
    assert message == (
        "CopyTicksRange contains invalid tick values "
        "(row_index=0, field=ask:nonfinite) "
        "(symbol='[redacted]', start=2020-01-01T00:00:00Z, "
        "end=2020-01-02T00:00:00Z, flags=-1)"
    )
    assert isinstance(captured.value.__cause__, TickAttestationError)
    assert message.count("symbol=") == 1 and len(message) < 300
    for secret in ("123.456", "credential", "private", "account123456"):
        assert secret not in message

    with pytest.raises(TickAttestationError, match=r"symbol='GBPJPY'"):
        process.copy_ticks_range_chunked(lambda *_args: rows, "GBPJPY", start, end, -1)


def test_independent_tick_probe_output_round_trip_and_rejects_duplicate_result() -> None:
    request, request_id = process._canonical_tick_probe_request(
        "C:/MT5/Research-01/terminal64.exe", "EURUSD",
        datetime(2025, 1, 1, tzinfo=UTC), datetime(2025, 1, 2, tzinfo=UTC), -1, None, 1.0,
    )
    del request
    result = json.dumps({
        "kind": "result", "request_sha256": request_id, "count": 1, "digest": "a" * 64,
        "segment_evidence_json": None,
        "daily_bid_extrema": [{"day": "2025-01-01", "bid_min": "-0x0.0p+0",
                                "bid_max": "0x0.0p+0", "ask_min": "0x1.0p+0",
                                "ask_max": "0x1.199999999999ap+0"}],
    }, sort_keys=True, separators=(",", ":"))
    checkpoints: list[int] = []
    evidence = process._parse_tick_probe_output(
        json.dumps({"kind": "progress", "observed_count": 1}, sort_keys=True, separators=(",", ":"))
        + "\n" + result, request_id=request_id, on_progress=checkpoints.append,
    )
    assert evidence.payload is None and evidence.daily_bid_extrema[0].bid_min.hex() == "-0x0.0p+0"
    assert checkpoints == [1]
    with pytest.raises(TickAttestationError):
        process._parse_tick_probe_output(
            result + "\n" + result, request_id=request_id, on_progress=None,
        )
    with pytest.raises(TickAttestationError, match="identity"):
        process._parse_tick_probe_output(
            result, request_id="b" * 64, on_progress=None,
        )


def _tick_probe_result(
    request_id: str, *, extrema_count: int = 1, segment_evidence_json: str | None = None,
    count: int | None = None,
) -> str:
    extrema = [
        {
            "day": (datetime(2020, 1, 1, tzinfo=UTC) + timedelta(days=index)).date().isoformat(),
            "bid_min": "0x1.0000000000000p+0",
            "bid_max": "0x1.199999999999ap+0",
            "ask_min": "0x1.3333333333333p+0",
            "ask_max": "0x1.4cccccccccccdp+0",
        }
        for index in range(extrema_count)
    ]
    return json.dumps(
        {
            "kind": "result",
            "request_sha256": request_id,
            "count": extrema_count if count is None else count,
            "digest": "a" * 64,
            "segment_evidence_json": segment_evidence_json,
            "daily_bid_extrema": extrema,
        },
        sort_keys=True,
        separators=(",", ":"),
    )


def _canonical_large_segment_evidence() -> str:
    from rtb.tester.attestation import CANONICAL_TICK_FIELDS
    from rtb.tester.tick_divergence import (
        TICK_SEGMENT_EVIDENCE_SCHEMA,
        TickSegmentEvidence,
        TickSegmentStreamEvidence,
    )

    start = datetime(2020, 1, 1, tzinfo=UTC)
    total_ticks, segment_count = 355_477_990, 1_767
    base_count, remainder = divmod(total_ticks, segment_count)
    digest = "a" * 64
    segments = tuple(
        TickSegmentEvidence(
            (start + timedelta(days=index)).isoformat().replace("+00:00", "Z"),
            (start + timedelta(days=index + 1)).isoformat().replace("+00:00", "Z"),
            base_count + (index < remainder), digest, digest,
            {name: (base_count + (index < remainder), digest) for name in CANONICAL_TICK_FIELDS},
        )
        for index in range(segment_count)
    )
    return TickSegmentStreamEvidence(
        TICK_SEGMENT_EVIDENCE_SCHEMA, "EURUSD", "H1", start.isoformat().replace("+00:00", "Z"),
        (start + timedelta(days=segment_count)).isoformat().replace("+00:00", "Z"), segments,
    ).canonical_json()


def test_independent_tick_probe_accepts_measured_evidence_capacity() -> None:
    _request, request_id = process._canonical_tick_probe_request(
        "C:/MT5/Research-01/terminal64.exe", "EURUSD",
        datetime(2020, 1, 1, tzinfo=UTC), datetime(2024, 11, 3, tzinfo=UTC), -1, "H1", 1.0,
    )
    progress = "\n".join(
        json.dumps(
            {"kind": "progress", "observed_count": count}, sort_keys=True, separators=(",", ":"),
        )
        for count in range(1, 712)
    )
    result = _tick_probe_result(
        request_id, extrema_count=1_273, segment_evidence_json=_canonical_large_segment_evidence(),
        count=355_477_990,
    )
    output = progress + "\n" + result
    from rtb.tester.independent_tick_probe import MAX_OUTPUT_BYTES, MAX_RESULT_BYTES

    observed: list[int] = []
    assert 1_794_000 <= len(result.encode()) <= 1_795_000
    assert len(result.encode()) > 512 * 1024
    assert len(output.encode()) <= MAX_OUTPUT_BYTES
    assert len(result.encode()) <= MAX_RESULT_BYTES
    assert process._parse_tick_probe_output(
        output, request_id=request_id, on_progress=observed.append,
    ).count == 355_477_990
    assert observed == list(range(1, 712))


@pytest.mark.parametrize("progress", [(1, 1), (2, 1)])
def test_independent_tick_probe_rejects_non_monotonic_progress(
    progress: tuple[int, int],
) -> None:
    _request, request_id = process._canonical_tick_probe_request(
        "C:/MT5/Research-01/terminal64.exe", "EURUSD",
        datetime(2025, 1, 1, tzinfo=UTC), datetime(2025, 1, 2, tzinfo=UTC), -1, None, 1.0,
    )
    output = "\n".join(
        [
            json.dumps(
                {"kind": "progress", "observed_count": item},
                sort_keys=True,
                separators=(",", ":"),
            )
            for item in progress
        ] + [_tick_probe_result(request_id)]
    )
    with pytest.raises(TickAttestationError, match="progress is malformed"):
        process._parse_tick_probe_output(output, request_id=request_id, on_progress=None)


def test_independent_tick_probe_rejects_oversized_output() -> None:
    _request, request_id = process._canonical_tick_probe_request(
        "C:/MT5/Research-01/terminal64.exe", "EURUSD",
        datetime(2025, 1, 1, tzinfo=UTC), datetime(2025, 1, 2, tzinfo=UTC), -1, None, 1.0,
    )
    oversized_output = "x" * (3 * 1024 * 1024 + 1)
    assert len(oversized_output.encode()) > 3 * 1024 * 1024
    with pytest.raises(TickAttestationError, match="output is oversized"):
        process._parse_tick_probe_output(
            oversized_output, request_id=request_id, on_progress=None,
        )


def test_independent_tick_probe_result_oversized_error_crosses_parent(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
) -> None:
    from rtb.tester import independent_tick_probe

    request, request_id = process._canonical_tick_probe_request(
        "C:/MT5/Research-01/terminal64.exe", "EURUSD",
        datetime(2025, 1, 1, tzinfo=UTC), datetime(2025, 1, 2, tzinfo=UTC), -1, None, 1.0,
    )
    encoded = base64.urlsafe_b64encode(json.dumps(
        request, sort_keys=True, separators=(",", ":"),
    ).encode()).decode()
    oversized_segment = "x" * (2 * 1024 * 1024)
    monkeypatch.setattr(
        process, "_read_owned_tick_stream_in_process",
        lambda *_args, **_kwargs: SimpleNamespace(
            daily_bid_extrema=(), count=0, digest="a" * 64,
            segment_evidence_json=oversized_segment,
        ),
    )
    assert independent_tick_probe.main([encoded]) == 2
    error = capsys.readouterr().out.strip()
    item = json.loads(error)
    expected_result = independent_tick_probe._canonical({
        "kind": "result", "request_sha256": request_id, "count": 0, "digest": "a" * 64,
        "segment_evidence_json": oversized_segment, "daily_bid_extrema": [],
    })
    assert len(expected_result.encode()) > 2 * 1024 * 1024
    assert item == {
        "kind": "error", "phase": "result", "reason_code": "result_oversized",
        "observed_bytes": len(expected_result.encode()),
        "limit_bytes": independent_tick_probe.MAX_RESULT_BYTES,
    }

    class Owned:
        ownership_verified = True
        def resume(self): pass
        def request_termination(self): pass
        def communicate_tree(self, **_kwargs):
            return 2, error, "provider password=secret C:/private"
        def close(self): pass

    class Launcher:
        def start(self, *_args, **_kwargs): return Owned()

    monkeypatch.setattr("rtb.owned_process.OwnedProcessLauncher", Launcher)
    with pytest.raises(TickAttestationError) as captured:
        process.read_owned_tick_stream(
            "C:/MT5/Research-01/terminal64.exe", "EURUSD",
            datetime(2025, 1, 1, tzinfo=UTC), datetime(2025, 1, 2, tzinfo=UTC), -1,
        )
    message = str(captured.value)
    assert "phase=exit" in message
    assert "child_phase=result reason_code=result_oversized" in message
    assert f"observed_bytes={item['observed_bytes']} limit_bytes={item['limit_bytes']}" in message
    assert "secret" not in message and "private" not in message

    def reader_failure(*_args, **_kwargs):
        raise RuntimeError("password=secret C:/private/provider output")

    monkeypatch.setattr(process, "_read_owned_tick_stream_in_process", reader_failure)
    assert independent_tick_probe.main([encoded]) == 2
    assert capsys.readouterr().out.strip() == (
        '{"kind":"error","phase":"reader","reason_code":"reader_failed"}'
    )


@pytest.mark.parametrize(
    ("code", "output", "phase"),
    [
        (2, '{"kind":"error","phase":"reader","reason_code":"reader_failed","extra":1}', "exit"),
        (2, '{"kind":"error","phase":"reader","reason_code":"reader_failed"}\n'
            '{"kind":"result"}', "exit"),
        (0, '{"kind":"error","phase":"reader","reason_code":"reader_failed"}', "output"),
    ],
)
def test_independent_tick_probe_refuses_malformed_or_wrong_exit_error_output(
    monkeypatch: pytest.MonkeyPatch, code: int, output: str, phase: str,
) -> None:
    class Owned:
        ownership_verified = True
        def resume(self): pass
        def request_termination(self): pass
        def communicate_tree(self, **_kwargs): return code, output, "password=secret C:/private"
        def close(self): pass

    class Launcher:
        def start(self, *_args, **_kwargs): return Owned()

    monkeypatch.setattr("rtb.owned_process.OwnedProcessLauncher", Launcher)
    with pytest.raises(TickAttestationError, match=f"phase={phase}") as captured:
        process.read_owned_tick_stream(
            "C:/MT5/Research-01/terminal64.exe", "EURUSD",
            datetime(2025, 1, 1, tzinfo=UTC), datetime(2025, 1, 2, tzinfo=UTC), -1,
        )
    assert "reader_failed" not in str(captured.value)
    assert "secret" not in str(captured.value) and "private" not in str(captured.value)


def test_independent_tick_probe_live_progress_is_monotonic_and_not_duplicated(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _request, request_id = process._canonical_tick_probe_request(
        "C:/MT5/Research-01/terminal64.exe", "EURUSD",
        datetime(2025, 1, 1, tzinfo=UTC), datetime(2025, 1, 2, tzinfo=UTC), -1, None, 1.0,
    )
    output = "\n".join([
        json.dumps(
            {"kind": "progress", "observed_count": 1}, sort_keys=True, separators=(",", ":"),
        ),
        json.dumps(
            {"kind": "progress", "observed_count": 2}, sort_keys=True, separators=(",", ":"),
        ),
        _tick_probe_result(request_id),
    ])

    class Owned:
        ownership_verified = True
        def resume(self): pass
        def request_termination(self): pass
        def stdout_snapshot(self): return output
        def communicate_tree(self, **_kwargs):
            time.sleep(0.15)
            return 0, output, ""
        def close(self): pass

    class Launcher:
        def start(self, *_args, **_kwargs): return Owned()

    observed: list[int] = []
    monkeypatch.setattr("rtb.owned_process.OwnedProcessLauncher", Launcher)
    assert process.read_owned_tick_stream(
        "C:/MT5/Research-01/terminal64.exe", "EURUSD",
        datetime(2025, 1, 1, tzinfo=UTC), datetime(2025, 1, 2, tzinfo=UTC), -1,
        on_progress=observed.append,
        timeout=1.0,
    ).count == 1
    assert observed == [1, 2]


def test_independent_tick_probe_owner_and_failure_phases_are_exact(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    starts: list[str] = []

    class Owned:
        def __init__(self, *, verified: bool, code: int, output: str) -> None:
            self.ownership_verified = verified
            self.code, self.output = code, output
            self.calls: list[str] = []

        def resume(self): self.calls.append("resume")
        def request_termination(self): self.calls.append("terminate")
        def communicate_tree(self, **_kwargs): return self.code, self.output, ""
        def close(self): self.calls.append("close")

    owned = Owned(verified=True, code=3, output="")

    class Launcher:
        def start(self, owner, *_args, **_kwargs):
            starts.append(owner)
            return owned

    monkeypatch.setattr("rtb.owned_process.OwnedProcessLauncher", Launcher)
    with pytest.raises(TickAttestationError, match="phase=exit"):
        process.read_owned_tick_stream(
            "C:/MT5/Research-01/terminal64.exe", "EURUSD",
            datetime(2025, 1, 1, tzinfo=UTC), datetime(2025, 1, 2, tzinfo=UTC), -1,
        )
    assert starts and starts[0].startswith("Global\\rtb-independent-tick-")
    assert not any(character in starts[0] for character in "\r\n\t")
    assert owned.calls == ["resume", "terminate", "close"]
    owned.ownership_verified, owned.code = False, 0
    with pytest.raises(TickAttestationError, match="phase=ownership"):
        process.read_owned_tick_stream(
            "C:/MT5/Research-01/terminal64.exe", "EURUSD",
            datetime(2025, 1, 1, tzinfo=UTC), datetime(2025, 1, 2, tzinfo=UTC), -1,
        )


def test_independent_tick_probe_malformed_segment_is_attestation_error_in_parser_and_supervisor(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _request, request_id = process._canonical_tick_probe_request(
        "C:/MT5/Research-01/terminal64.exe", "EURUSD",
        datetime(2025, 1, 1, tzinfo=UTC), datetime(2025, 1, 2, tzinfo=UTC), -1, None, 1.0,
    )
    result = json.loads(_tick_probe_result(request_id))
    result["segment_evidence_json"] = "{}"
    output = json.dumps(result, sort_keys=True, separators=(",", ":"))
    with pytest.raises(TickAttestationError, match="segments are malformed"):
        process._parse_tick_probe_output(output, request_id=request_id, on_progress=None)

    class Owned:
        ownership_verified = True
        def resume(self): pass
        def request_termination(self): pass
        def communicate_tree(self, **_kwargs): return 0, output, ""
        def close(self): pass

    class Launcher:
        def start(self, *_args, **_kwargs): return Owned()

    monkeypatch.setattr("rtb.owned_process.OwnedProcessLauncher", Launcher)
    with pytest.raises(TickAttestationError, match="phase=output") as captured:
        process.read_owned_tick_stream(
            "C:/MT5/Research-01/terminal64.exe", "EURUSD",
            datetime(2025, 1, 1, tzinfo=UTC), datetime(2025, 1, 2, tzinfo=UTC), -1,
            timeout=1.0,
        )
    assert isinstance(captured.value.__cause__, TickAttestationError)
    assert "segments are malformed" in str(captured.value.__cause__)


def test_independent_tick_probe_rejects_bool_flags_in_parent_and_child() -> None:
    with pytest.raises(TickAttestationError, match="request is malformed"):
        process._canonical_tick_probe_request(
            "C:/MT5/Research-01/terminal64.exe", "EURUSD",
            datetime(2025, 1, 1, tzinfo=UTC), datetime(2025, 1, 2, tzinfo=UTC), True, None, 1.0,
        )
    from rtb.tester.independent_tick_probe import parse_request

    payload = base64.urlsafe_b64encode(json.dumps({
        "schema": "rtb.independent-tick-probe/v1", "terminal_path": "C:/MT5/terminal64.exe",
        "symbol": "EURUSD", "start_utc": "2025-01-01T00:00:00Z",
        "end_utc": "2025-01-02T00:00:00Z", "selection_flags": True,
        "timeframe": None, "timeout_seconds": 1.0,
    }, sort_keys=True, separators=(",", ":")).encode()).decode()
    with pytest.raises(ValueError, match="flags are malformed"):
        parse_request(payload)


def test_independent_tick_probe_timeout_terminates_only_its_owned_job(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[str] = []
    class Owned:
        ownership_verified = True
        def resume(self): calls.append("resume")
        def request_termination(self): calls.append("terminate-exact-job")
        def communicate_tree(self, **_kwargs):
            calls.append("communicate")
            raise TimeoutError("hung")
        def close(self): calls.append("close")
    class Launcher:
        def start(self, *_args, **_kwargs): return Owned()
    monkeypatch.setattr("rtb.owned_process.OwnedProcessLauncher", Launcher)
    with pytest.raises(TickAttestationError, match="phase=drain"):
        process.read_owned_tick_stream(
            "C:/MT5/Research-01/terminal64.exe", "EURUSD",
            datetime(2025, 1, 1, tzinfo=UTC), datetime(2025, 1, 2, tzinfo=UTC), -1, timeout=1.0,
        )
    assert calls == ["resume", "communicate", "terminate-exact-job", "close"]


def test_independent_tick_probe_drains_waiter_before_close_after_supervisor_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[str] = []
    terminated = threading.Event()

    class Owned:
        ownership_verified = True
        def resume(self): calls.append("resume")
        def request_termination(self):
            calls.append("terminate-exact-job")
            terminated.set()
        def stdout_snapshot(self):
            return '{"kind":"progress","observed_count":1}\n'
        def communicate_tree(self, **_kwargs):
            calls.append("communicate-enter")
            assert terminated.wait(0.5)
            calls.append("waiter-exited")
            raise TimeoutError("bounded drain timed out")
        def close(self): calls.append("close")

    class Launcher:
        def start(self, *_args, **_kwargs): return Owned()

    def reject_progress(_count: int) -> None:
        raise TickAttestationError("reject progress")

    monkeypatch.setattr("rtb.owned_process.OwnedProcessLauncher", Launcher)
    with pytest.raises(TickAttestationError, match="phase=drain"):
        process.read_owned_tick_stream(
            "C:/MT5/Research-01/terminal64.exe", "EURUSD",
            datetime(2025, 1, 1, tzinfo=UTC), datetime(2025, 1, 2, tzinfo=UTC), -1,
            timeout=1.0,
            on_progress=reject_progress,
        )
    assert calls.index("terminate-exact-job") < calls.index("waiter-exited") < calls.index("close")


@pytest.mark.parametrize("timeout", [0.0, -1.0, float("inf"), float("nan")])
def test_owned_market_data_refuses_invalid_timeout_before_spawn(
    monkeypatch: pytest.MonkeyPatch, timeout: float,
) -> None:
    started: list[bool] = []

    class Launcher:
        def start(self, *_args):
            started.append(True)
            raise AssertionError("spawn must not occur")

    monkeypatch.setattr("rtb.owned_process.OwnedProcessLauncher", Launcher)
    with pytest.raises(ProcessLaunchError, match="finite positive"):
        process.read_owned_tick_stream(
            "C:/MT5/Research-01/terminal64.exe", "EURUSD", object(), object(), -1,
            timeout=timeout,
        )
    assert started == []


def test_owned_market_data_refuses_exact_path_foreign_process_before_spawn(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    started: list[bool] = []

    class Launcher:
        def start(self, *_args):
            started.append(True)
            raise AssertionError("spawn must not occur")

    executable = "C:/MT5/Research-01/terminal64.exe"
    monkeypatch.setattr("rtb.owned_process.OwnedProcessLauncher", Launcher)
    monkeypatch.setattr(
        process, "list_terminal_processes",
        lambda: (SimpleNamespace(pid=901, parent_pid=1, executable_path=executable),),
    )
    with pytest.raises(ProcessLaunchError, match="foreign PID 901"):
        process._read_owned_tick_stream_in_process(executable, "EURUSD", object(), object(), -1)
    assert started == []


@pytest.mark.parametrize("symbol", ["EURUSD", "GBPUSD"])
def test_owned_tick_reader_proves_lease_readback_and_cleanup(
    monkeypatch: pytest.MonkeyPatch, symbol: str,
) -> None:
    executable = "C:/MT5/Research-01/terminal64.exe"
    calls: list[str] = []

    class Owned:
        metadata = SimpleNamespace(pid=10)
        ownership_verified = True

        def resume(self): calls.append("resume")
        def poll_tree(self): return None
        def authenticates_pid(self, pid): return pid in {10, 11}
        def wait_for_input_idle(self, pid, _timeout_ms): return pid == 11
        def request_termination(self): calls.append("terminate")
        def communicate_tree(self, **_kwargs):
            calls.append("communicate")
            return 0, "", ""
        def close(self): calls.append("close")

    monkeypatch.setenv("RTB_PROFESSIONAL_EVIDENCE_KEY", "authority-secret")
    monkeypatch.setenv("RTB_TESTER_ENV_SENTINEL", "preserved")

    class Launcher:
        def start(self, _owner, argv, *, environment=None):
            assert argv == (executable, "/portable")
            assert "RTB_PROFESSIONAL_EVIDENCE_KEY" not in environment
            assert environment["RTB_TESTER_ENV_SENTINEL"] == "preserved"
            calls.append("start")
            return Owned()

    leased = process.ProcessInfo(
        pid=11, parent_pid=10, executable_path=executable,
        command_line="terminal64.exe /portable",
        started_at_utc="2025-01-01T00:00:00Z",
    )
    inventories = iter(
        (
            (),
            (leased,), (leased,), (leased,), (leased,),
            (leased,), (leased,), (leased,), (leased,),
            (), (), (),
        )
    )
    monkeypatch.setattr("rtb.owned_process.OwnedProcessLauncher", Launcher)
    monkeypatch.setattr(process, "list_terminal_processes", lambda: tuple(next(inventories)))
    closed: list[int] = []
    monkeypatch.setattr(
        process, "_request_main_window_close",
        lambda pid: closed.append(pid) or pid == 11,
    )
    tick = {
        "time": 1_735_689_600, "time_msc": 1_735_689_600_000,
        "bid": 1.0, "ask": 1.1, "last": 1.05, "volume": 2,
        "volume_real": 2.0, "flags": 2,
    }
    from rtb.tester.mql_tick_reader import MQL_TICK_CHANGED_FIELDS

    changed = {**tick, "time_msc": tick["time_msc"] + 1, "bid": 9.0,
               "ask": 1.2, "flags": MQL_TICK_CHANGED_FIELDS["ask"]}
    copy_calls = 0

    def copy_ticks(*_args):
        nonlocal copy_calls
        copy_calls += 1
        return None if copy_calls == 1 else (tick, changed)

    mt5 = SimpleNamespace(
        initialize=lambda **_kwargs: calls.append("initialize") or True,
        shutdown=lambda: calls.append("shutdown"),
        symbol_select=lambda observed, selected: observed == symbol and selected,
        last_error=lambda: (-10004, "No IPC connection"),
        copy_ticks_range=copy_ticks,
    )
    real_import = importlib.import_module
    monkeypatch.setattr(
        importlib, "import_module",
        lambda name: mt5 if name == "MetaTrader5" else real_import(name),
    )
    evidence = process._read_owned_tick_stream_in_process(
        executable, symbol,
        datetime(2025, 1, 1, tzinfo=UTC), datetime(2025, 1, 2, tzinfo=UTC), -1,
        timeout=1.0,
    )
    assert evidence.count == 2
    expected = canonical_tick_stream((
        TickRecord(**tick), TickRecord(**{**changed, "bid": tick["bid"]})))
    assert evidence.digest == expected.digest
    assert calls == [
        "start", "resume", "initialize", "shutdown", "initialize", "shutdown",
        "terminate", "communicate", "close",
    ]
    assert closed == [11]


@pytest.mark.parametrize(
    "observed",
    [
        (),
        (process.ProcessInfo(
            12, "C:/MT5/Research-01/terminal64.exe", "terminal", "later", 10,
        ),),
        (process.ProcessInfo(
            11, "C:/MT5/Research-01/terminal64.exe", "terminal", "reused", 10,
        ),),
    ],
)
def test_owned_market_data_reconnect_refuses_dead_or_replaced_lease(
    monkeypatch: pytest.MonkeyPatch, observed: tuple[object, ...],
) -> None:
    leased = process.ProcessInfo(
        11, "C:/MT5/Research-01/terminal64.exe", "terminal", "original", 10,
    )
    polls: list[bool] = []
    monkeypatch.setattr(process, "list_terminal_processes", lambda: observed)
    with pytest.raises(ProcessLaunchError, match="lost authenticated identity"):
        process.require_owned_terminal_lease(
            leased.executable_path, leased,
            SimpleNamespace(
                poll_tree=lambda: polls.append(True),
                authenticates_pid=lambda pid: pid == leased.pid,
            ),
        )
    assert polls == [True]


@pytest.mark.parametrize(
    ("observed_pids", "started", "authenticated", "check"),
    [
        ((), "original", True, "inventory_empty"),
        ((11, 12), "original", True, "inventory_ambiguous"),
        ((11,), "original", False, "job_authentication"),
        ((11,), "reused", True, "fingerprint_changed"),
    ],
)
def test_owned_terminal_lease_failure_identifies_exact_failed_predicate(
    observed_pids: tuple[int, ...], started: str, authenticated: bool, check: str,
) -> None:
    leased = process.ProcessInfo(
        11, "C:/MT5/Research-01/terminal64.exe", "private-command", "original", 10,
    )
    observed = tuple(
        process.ProcessInfo(pid, leased.executable_path, "private-command", started, 10)
        for pid in observed_pids
    )
    with pytest.raises(ProcessLaunchError) as failure:
        process.require_owned_terminal_lease(
            leased.executable_path, leased,
            SimpleNamespace(poll_tree=lambda: None, authenticates_pid=lambda _pid: authenticated),
            inventory=lambda: observed,
        )
    diagnostic = str(failure.value)
    assert f"check={check}" in diagnostic
    assert "leased_pid=11" in diagnostic
    assert f"matches={len(observed_pids)}" in diagnostic
    assert "private-command" not in diagnostic
    assert "C:/MT5" not in diagnostic


def test_owned_market_data_reconnect_ignores_unrelated_terminal(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    leased = process.ProcessInfo(
        11, "C:/MT5/Research-01/terminal64.exe", "terminal", "original", 10,
    )
    unrelated = process.ProcessInfo(
        9656, "C:/Program Files/Darwinex MetaTrader 5/terminal64.exe",
        "unrelated", "other", 1,
    )
    monkeypatch.setattr(
        process, "list_terminal_processes", lambda: (leased, unrelated),
    )
    process.require_owned_terminal_lease(
        leased.executable_path,
        leased,
        SimpleNamespace(
            poll_tree=lambda: None, authenticates_pid=lambda pid: pid == leased.pid
        ),
    )


def test_owned_market_data_reconnect_refuses_unverifiable_lease() -> None:
    leased = process.ProcessInfo(
        11, "C:/MT5/Research-01/terminal64.exe", "terminal", "", 10,
    )
    with pytest.raises(ProcessLaunchError, match="lease is unverifiable"):
        process.require_owned_terminal_lease(
            leased.executable_path, leased,
            SimpleNamespace(poll_tree=lambda: pytest.fail("unverified lease was polled")),
        )


def test_owned_m1_and_tick_chunks_share_parameterized_session_recovery() -> None:
    start = datetime(2024, 1, 1, tzinfo=UTC)
    end = start + timedelta(days=1)
    recoveries: list[str] = []
    tick_calls = 0
    tick = {
        "time": int(start.timestamp()), "time_msc": int(start.timestamp() * 1000),
        "bid": 1.0, "ask": 1.1, "last": 1.05, "volume": 2,
        "volume_real": 2.0, "flags": 2,
    }

    def ticks(*_args):
        nonlocal tick_calls
        tick_calls += 1
        return None if tick_calls == 1 else (tick,)

    tick_evidence = process.copy_ticks_range_chunked(
        ticks, "XAUUSD", start, end, -1,
        symbol_select=lambda symbol, selected: symbol == "XAUUSD" and selected,
        last_error=lambda: (-10004, "No IPC connection"),
        retry_policy=process.MarketDataRetryPolicy(
            attempts=2, reconnect_attempts=1, delay_seconds=0,
        ),
        recover_session=lambda: recoveries.append("tick") or True,
        sleep=lambda _delay: None,
    )
    m1_calls = 0

    def rates(*_args):
        nonlocal m1_calls
        m1_calls += 1
        return None if m1_calls == 1 else (_m1_bar(start),)

    m1_evidence = process.copy_m1_identity_chunked(
        rates, lambda: (-10002, "IPC recv failed"), "EURUSD", 1, start, end,
        attempts=2, symbol_select=lambda *_args: True,
        recover_session=lambda: recoveries.append("m1") or True,
        sleep=lambda _delay: None,
    )
    assert tick_evidence.count == 1 and m1_evidence.bar_count == 1
    assert recoveries == ["tick", "m1"]


@pytest.mark.parametrize("symbol", ["EURUSD", "XAUUSD"])
def test_tick_transient_exhaustion_subdivides_without_boundary_drift(symbol: str) -> None:
    start = datetime(2024, 1, 1, tzinfo=UTC)
    end = start + timedelta(milliseconds=4)
    calls: list[tuple[datetime, datetime]] = []

    def complete_rows(left: datetime, right: datetime):
        return tuple({
            "time": value // 1000, "time_msc": value,
            "bid": 1.0, "ask": 1.1, "last": 1.05, "volume": 1,
            "volume_real": 1.0, "flags": 2,
        } for value in range(
            int(left.timestamp() * 1000), int(right.timestamp() * 1000) + 1,
        ))

    def rows_for(left: datetime, right: datetime):
        calls.append((left, right))
        if right - left > timedelta(milliseconds=2):
            return None
        return complete_rows(left, right)

    policy = process.MarketDataRetryPolicy(
        attempts=2, reconnect_attempts=1, delay_seconds=0,
        subdivision_max_depth=3, subdivision_min_seconds=0.001,
    )
    split = process.copy_ticks_range_chunked(
        lambda _symbol, left, right, _flags: rows_for(left, right),
        symbol, start, end, -1, symbol_select=lambda *_args: True,
        last_error=lambda: (-10002, "IPC recv failed"), retry_policy=policy,
        recover_session=lambda: True, sleep=lambda _delay: None,
    )
    unsplit = process.copy_ticks_range_chunked(
        lambda _symbol, left, right, _flags: complete_rows(left, right),
        symbol, start, end, -1,
    )
    successful = calls[2:]
    assert successful == [
        (start, start + timedelta(milliseconds=1)),
        (start + timedelta(milliseconds=2), end),
    ]
    assert split.count == 5
    assert (split.count, split.digest) == (unsplit.count, unsplit.digest)


@pytest.mark.parametrize("symbol", ["GBPJPY", "EURUSD"])
def test_subdivided_leaf_reconnects_transient_symbol_selection(symbol: str) -> None:
    start = datetime(2024, 1, 1, tzinfo=UTC)
    end = start + timedelta(milliseconds=4)
    selection_calls = 0
    recoveries = 0

    def select(_symbol: str, _selected: bool) -> bool:
        nonlocal selection_calls
        selection_calls += 1
        return selection_calls != 3

    def fetch(_symbol: str, left: datetime, right: datetime, _flags: int):
        if right - left > timedelta(milliseconds=2):
            return None
        value = int(left.timestamp() * 1000)
        return ({
            "time": value // 1000, "time_msc": value,
            "bid": 1.0, "ask": 1.1, "last": 1.05, "volume": 1,
            "volume_real": 1.0, "flags": 2,
        },)

    def recover() -> bool:
        nonlocal recoveries
        recoveries += 1
        return True

    evidence = process.copy_ticks_range_chunked(
        fetch, symbol, start, end, -1, symbol_select=select,
        last_error=lambda: (-10004, "No IPC connection"),
        retry_policy=process.MarketDataRetryPolicy(
            attempts=2, delay_seconds=0, subdivision_max_depth=3,
            subdivision_min_seconds=0.001,
        ), recover_session=recover, sleep=lambda _delay: None,
    )
    assert evidence.count == 2
    assert selection_calls == 5 and recoveries == 2


def test_nontransient_symbol_selection_is_unavailable_without_retry_or_split() -> None:
    start = datetime(2024, 1, 1, tzinfo=UTC)
    selections = 0

    def select(*_args) -> bool:
        nonlocal selections
        selections += 1
        return False

    with pytest.raises(TickAttestationError, match="symbol is unavailable"):
        process.copy_ticks_range_chunked(
            lambda *_args: pytest.fail("unavailable symbol was fetched"),
            "USDJPY", start, start + timedelta(days=1), -1,
            symbol_select=select, last_error=lambda: (4302, "not selected"),
            recover_session=lambda: pytest.fail("nontransient selection reconnected"),
            sleep=lambda _delay: pytest.fail("nontransient selection retried"),
        )
    assert selections == 1


def test_transient_symbol_selection_exhaustion_is_subdivision_eligible() -> None:
    start = datetime(2024, 1, 1, tzinfo=UTC)
    end = start + timedelta(milliseconds=4)
    selections = 0

    def select(*_args) -> bool:
        nonlocal selections
        selections += 1
        return selections > 2

    def fetch(_symbol: str, left: datetime, _right: datetime, _flags: int):
        value = int(left.timestamp() * 1000)
        return ({
            "time": value // 1000, "time_msc": value,
            "bid": 1.0, "ask": 1.1, "last": 1.05, "volume": 1,
            "volume_real": 1.0, "flags": 2,
        },)

    evidence = process.copy_ticks_range_chunked(
        fetch, "GBPJPY", start, end, -1, symbol_select=select,
        last_error=lambda: (-10004, "No IPC connection"),
        retry_policy=process.MarketDataRetryPolicy(
            attempts=2, delay_seconds=0, subdivision_max_depth=3,
            subdivision_min_seconds=0.001,
        ), recover_session=lambda: True, sleep=lambda _delay: None,
    )
    assert evidence.count == 2 and selections == 4


def test_m1_transient_exhaustion_subdivides_with_stable_identity() -> None:
    start = datetime(2024, 1, 1, tzinfo=UTC)
    end = start + timedelta(minutes=8)

    def bars(_symbol: str, _timeframe: int, left: datetime, provider_end: datetime):
        logical_end = provider_end + timedelta(seconds=1)
        if logical_end - left > timedelta(minutes=4):
            return None
        return tuple(_m1_bar(left + timedelta(minutes=index)) for index in range(
            int((logical_end - left).total_seconds() // 60)
        ))

    split = process.copy_m1_identity_chunked(
        bars, lambda: (-10002, "IPC recv failed"), "GBPJPY", 1, start, end,
        attempts=2, symbol_select=lambda *_args: True,
        recover_session=lambda: True, sleep=lambda _delay: None,
    )
    expected = canonical_m1_ohlc_identity(
        tuple(_m1_bar(start + timedelta(minutes=index)) for index in range(8)),
        symbol="GBPJPY", period="M1",
        window_from_utc="2024-01-01T00:00:00Z",
        window_to_utc="2024-01-01T00:08:00Z",
    )
    assert split == expected


def test_tick_subdivision_lower_bound_reports_original_and_leaf_context() -> None:
    start = datetime(2024, 1, 1, tzinfo=UTC)
    end = start + timedelta(milliseconds=1)
    with pytest.raises(TickAttestationError) as raised:
        process.copy_ticks_range_chunked(
            lambda *_args: None, "USDJPY", start, end, -1,
            symbol_select=lambda *_args: True,
            last_error=lambda: (-10002, "password=secret C:/private/account"),
            retry_policy=process.MarketDataRetryPolicy(
                attempts=1, subdivision_max_depth=3,
                subdivision_min_seconds=0.001,
            ), sleep=lambda _delay: None,
        )
    message = str(raised.value)
    assert "adaptive subdivision exhausted" in message
    assert "original_start=2024-01-01T00:00:00Z" in message
    assert "leaf_end=2024-01-01T00:00:00.001000Z" in message
    assert "password=[redacted]" in message
    assert "secret" not in message and "C:/private" not in message


def test_market_data_reconnect_exhaustion_is_sanitized_and_bounded() -> None:
    start = datetime(2024, 1, 1, tzinfo=UTC)
    end = start + timedelta(days=1)
    error = [(-10004, "No IPC connection")]

    def reconnect():
        error[0] = (-10002, "password=secret C:/Users/private 123456789")
        return False

    with pytest.raises(TickAttestationError) as raised:
        process.copy_ticks_range_chunked(
            lambda *_args: None, "GBPJPY", start, end, -1,
            symbol_select=lambda *_args: True, last_error=lambda: error[0],
            retry_policy=process.MarketDataRetryPolicy(
                attempts=3, reconnect_attempts=2, delay_seconds=0,
            ),
            recover_session=reconnect, sleep=lambda _delay: None,
        )
    message = str(raised.value)
    assert "start=2024-01-01T00:00:00Z" in message
    assert "end=2024-01-02T00:00:00Z" in message
    assert "provider_error=code=-10004" in message
    assert "reconnect_attempts=2" in message
    assert "[path]" in message and "password=[redacted]" in message
    assert "secret" not in message and "private" not in message


def test_owned_lease_reconnect_failure_preserves_sanitized_request_context() -> None:
    start = datetime(2024, 1, 1, tzinfo=UTC)
    end = start + timedelta(days=1)

    def lost_lease() -> bool:
        raise ProcessLaunchError(
            "owned lease lost C:/Users/private password=secret"
        )

    with pytest.raises(TickAttestationError) as raised:
        process.copy_ticks_range_chunked(
            lambda *_args: None, "EURUSD", start, end, -1,
            symbol_select=lambda *_args: True,
            last_error=lambda: (-10002, "IPC recv failed"),
            retry_policy=process.MarketDataRetryPolicy(attempts=2),
            recover_session=lost_lease, sleep=lambda _delay: None,
        )
    message = str(raised.value)
    assert "start=2024-01-01T00:00:00Z" in message
    assert "end=2024-01-02T00:00:00Z" in message
    assert "provider_error=code=-10002" in message
    assert "[path]" in message and "password=[redacted]" in message
    assert "secret" not in message and "private" not in message


def test_nontransient_market_data_failure_never_reconnects() -> None:
    start = datetime(2024, 1, 1, tzinfo=UTC)
    calls = 0

    def fail(*_args):
        nonlocal calls
        calls += 1
        return None

    with pytest.raises(TickAttestationError, match="provider failure"):
        process.copy_ticks_range_chunked(
            fail, "USDJPY", start, start + timedelta(days=1), -1,
            symbol_select=lambda *_args: True, last_error=lambda: (4401, "no history"),
            recover_session=lambda: pytest.fail("nontransient failure reconnected"),
            sleep=lambda _delay: pytest.fail("nontransient failure retried"),
        )
    assert calls == 1


@pytest.mark.parametrize("attempts", [0, 21, True, 1.5, "2"])
def test_market_data_policy_rejects_invalid_reconnect_limit(attempts: object) -> None:
    with pytest.raises(ValueError, match="reconnect attempts"):
        process.MarketDataRetryPolicy(reconnect_attempts=attempts)  # type: ignore[arg-type]


def test_owned_m1_reader_refuses_substituted_out_of_window_bar(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    requested_from = datetime(2020, 1, 2, tzinfo=UTC)
    requested_to = datetime(2020, 1, 3, tzinfo=UTC)
    substituted = ({
        "time": int(datetime(2026, 5, 14, tzinfo=UTC).timestamp()),
        "open": 1.1, "high": 1.2, "low": 1.0, "close": 1.15,
        "tick_volume": 1, "spread": 1, "real_volume": 0,
    },)
    mt5 = SimpleNamespace(
        TIMEFRAME_M1=1,
        symbol_select=lambda *_args: True,
        last_error=lambda: (1, "Success"),
        copy_rates_range=lambda *_args: substituted,
    )
    monkeypatch.setattr(
        process, "_read_owned_market_data",
        lambda _path, reader, **_kwargs: reader(mt5, lambda: True),
    )

    with pytest.raises(ProcessLaunchError, match="outside requested window"):
        process.read_owned_m1_bars(
            "C:/MT5/Research-01/terminal64.exe", "EURUSD",
            requested_from, requested_to,
        )


def _m1_bar(instant: datetime) -> dict[str, object]:
    return {
        "time": int(instant.timestamp()), "open": 1.1, "high": 1.2,
        "low": 1.0, "close": 1.15, "tick_volume": 1, "spread": 1,
        "real_volume": 0,
    }


def test_m1_identity_reader_chunks_exclusively_and_preserves_stream_digest() -> None:
    start = datetime(2024, 1, 1, tzinfo=UTC)
    end = datetime(2024, 2, 2, tzinfo=UTC)
    calls: list[tuple[datetime, datetime]] = []
    returned = [_m1_bar(start), _m1_bar(datetime(2024, 2, 1, tzinfo=UTC))]

    def copy(_symbol, _timeframe, chunk_start, provider_end):
        calls.append((chunk_start, provider_end))
        return (returned[len(calls) - 1],)

    identity = process.copy_m1_identity_chunked(
        copy, lambda: (1, "ok"), "EURUSD", 1, start, end,
    )
    expected = canonical_m1_ohlc_identity(
        returned, symbol="EURUSD", period="M1",
        window_from_utc="2024-01-01T00:00:00Z",
        window_to_utc="2024-02-02T00:00:00Z",
    )
    assert identity == expected
    assert calls == [
        (start, datetime(2024, 1, 31, 23, 59, 59, tzinfo=UTC)),
        (datetime(2024, 2, 1, tzinfo=UTC),
         datetime(2024, 2, 1, 23, 59, 59, tzinfo=UTC)),
    ]
    assert all(provider_end < end for _, provider_end in calls)


def test_m1_identity_reader_retries_and_reports_sanitized_chunk_context() -> None:
    start = datetime(2020, 1, 1, tzinfo=UTC)
    end = datetime(2020, 1, 2, tzinfo=UTC)
    attempts = 0

    def transient(*_args):
        nonlocal attempts
        attempts += 1
        return None if attempts == 1 else (_m1_bar(start),)

    identity = process.copy_m1_identity_chunked(
        transient, lambda: (-10002, "IPC recv failed"), "GBPJPY", 1, start, end,
        attempts=2, sleep=lambda _delay: None,
    )
    assert identity.bar_count == 1 and attempts == 2

    with pytest.raises(ProcessLaunchError) as raised:
        process.copy_m1_identity_chunked(
            lambda *_args: (_m1_bar(datetime(2026, 1, 1, tzinfo=UTC)),),
            lambda: (4401, "password=secret C:/Users/private 123456789"),
            "GBPJPY", 1, start, end, attempts=1, sleep=lambda _delay: None,
        )
    message = str(raised.value)
    assert "out-of-chunk" in message and "attempts=1" in message
    assert "2020-01-01T00:00:00Z" in message
    assert "2020-01-02T00:00:00Z" in message
    assert "secret" not in message and "C:/Users" not in message
    assert "2026" not in message and "123456789" not in message


def test_owned_runner_seals_a_host_local_rotated_journal_logical_append(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    from rtb.owned_process import (
        OwnedProcessMetadata,
        seal_post_run_artifacts,
        snapshot_spawn_origin,
    )

    first, second = (datetime(2026, 8, day).date() for day in (19, 20))
    current = [first]
    journals = {first: tmp_path / "20260819.log", second: tmp_path / "20260820.log"}
    journals[first].write_bytes(b"before\n")
    report = tmp_path / "report.htm"
    report.write_bytes(b"report")
    seen: list[bytes] = []

    class Owned:
        def resume(self): pass

        def communicate_tree(self, **_kwargs):
            return 0, "", ""

        def close(self):
            current[0] = second
            journals[second].write_bytes(b"seal\n")

        def seal_artifacts(self, origin, **kwargs):
            return seal_post_run_artifacts(origin, owner_name="owner", **kwargs)

    class Launcher:
        def start_attested(self, *_args, **kwargs):
            assert kwargs["journal_path"] == journals[first]
            origin = snapshot_spawn_origin(
                owner_name="owner",
                metadata=OwnedProcessMetadata(1, "2026-08-19T00:00:00Z", "terminal64.exe", ""),
                terminal_data_dir=tmp_path,
                lease_sha256="b" * 64,
                journal_path=journals[first],
                report_path=report,
            )
            return Owned(), origin

    monkeypatch.setattr(
        "rtb.owned_process.owned_artifact_composite_sha256", lambda *_args: "a" * 64
    )
    journal = RotatingJournal(journals.__getitem__, local_date=lambda: current[0])
    runner = process.OwnedProcessRunner(
        owner_name="owner", terminal_data_dir=tmp_path, lease_sha256="b" * 64,
        journal_path=journals[first], report_path=report, launcher=Launcher(),
        journal_reader=journal,
        journal_ready=lambda appended: seen.append(appended) or appended == b"seal\n",
        journal_wait_seconds=1.0,
    )
    runner.run(("terminal64.exe", "/portable"), cwd=tmp_path, timeout=1.0)

    assert seen == [b"seal\n"]
    assert runner.artifact_evidence.journal_append_sha256 == hashlib.sha256(b"seal\n").hexdigest()
    assert runner.artifact_evidence.journal_after_sha256 == hashlib.sha256(
        b"before\nseal\n"
    ).hexdigest()
    assert runner.artifact_evidence.journal_after_size == len(b"before\nseal\n")


def test_owned_runner_waits_for_required_journal_replacement_before_sealing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    journal = tmp_path / "agent.log"
    journal.write_bytes(b"baseline\n")
    report = tmp_path / "report.htm"
    report.write_bytes(b"report")
    origin = SimpleNamespace(journal_before_size=len(journal.read_bytes()))

    class Owned:
        def resume(self): pass

        def communicate_tree(self, **_kwargs):
            return 0, "", ""

        def seal_artifacts(self, *_args, **_kwargs):
            assert journal.read_bytes().endswith(b"RTB_ATTEST|END\n")
            return SimpleNamespace()

        def close(self):
            journal.write_bytes(b"RTB_ATTEST|START\nRTB_ATTEST|END\n")

    monkeypatch.setenv("RTB_PROFESSIONAL_EVIDENCE_KEY", "authority-secret")
    monkeypatch.setenv("RTB_TESTER_ENV_SENTINEL", "preserved")

    class Launcher:
        def start_attested(self, *_args, **kwargs):
            environment = kwargs["environment"]
            assert "RTB_PROFESSIONAL_EVIDENCE_KEY" not in environment
            assert environment["RTB_TESTER_ENV_SENTINEL"] == "preserved"
            return Owned(), origin

    monkeypatch.setattr(
        "rtb.owned_process.owned_artifact_composite_sha256",
        lambda *_args: "a" * 64,
    )
    runner = process.OwnedProcessRunner(
        owner_name="owner", terminal_data_dir=tmp_path,
        lease_sha256="b" * 64, journal_path=journal, report_path=report,
        launcher=Launcher(),
        journal_ready=lambda appended: appended.endswith(b"RTB_ATTEST|END\n"),
        journal_wait_seconds=1.0,
        journal_mode="replace",
    )

    result = runner.run(("terminal64.exe", "/portable"), cwd=tmp_path, timeout=1.0)
    assert result.exit_code == 0

# Captured at import time, BEFORE this file's own autouse
# `_no_real_process_enumeration` fixture (below) ever patches
# `process.PowerShellProcessLister` to a fake double — `TestPowerShellProcessLister`
# needs the REAL production class, not whatever the autouse safety net
# has swapped the module attribute to for a given test.
def test_owned_runner_journal_seal_timeout_is_typed_and_never_seals_artifacts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    from rtb.tester.errors import OwnedJournalSealError

    journal = tmp_path / "agent.log"
    journal.write_bytes(b"unsealed journal")
    report = tmp_path / "leftover.htm"
    report.write_bytes(b"leftover HTML is not admitted")
    origin = SimpleNamespace(journal_before_size=0)
    calls: list[str] = []

    class Owned:
        def resume(self): calls.append("resume")
        def communicate_tree(self, **_kwargs):
            calls.append("communicate")
            return 0, "", ""
        def close(self): calls.append("close")
        def seal_artifacts(self, *_args, **_kwargs):
            calls.append("seal")
            raise AssertionError("unsealed journal must not admit artifacts")

    class Launcher:
        def start_attested(self, *_args, **_kwargs):
            return Owned(), origin

    monkeypatch.setattr(process.time, "sleep", lambda _seconds: None)
    clock = iter((0.0, 0.0, 16.0, 16.0))
    monkeypatch.setattr(process.time, "monotonic", lambda: next(clock))
    runner = process.OwnedProcessRunner(
        owner_name="owner", terminal_data_dir=tmp_path, lease_sha256="b" * 64,
        journal_path=journal, report_path=report, launcher=Launcher(),
        journal_ready=lambda _appended: False,
        journal_diagnostics=lambda _appended: (
            "sha256_final_hex_len", "private path C:/Users/secret",
        ),
        journal_wait_seconds=15.0,
    )

    with pytest.raises(OwnedJournalSealError) as caught:
        runner.run(("terminal64.exe", "/portable"), cwd=tmp_path, timeout=1.0)

    assert runner.journal_wait_seconds == 15.0
    assert calls == ["resume", "communicate", "close", "close"]
    assert "reason=sha256_final_hex_len" in str(caught.value)
    assert "secret" not in str(caught.value)
    assert "seal" not in calls


@pytest.mark.parametrize("fault", ("truncated", "foreign_attempt", "wrong_reservation"))
def test_owned_runner_rejects_invalid_canary_at_startup_without_sealing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fault: str,
) -> None:
    from rtb.tester.attestation import attestation_capability_ready
    from rtb.tester.errors import OwnedJournalSealError

    journal = tmp_path / "agent.log"
    calls: list[str] = []
    payload = {"schema": "rtb.attest-diag/v1", "event": "CAPABILITY",
               "attempt_id": "attempt-1", "reservation_sha256": "a" * 64}
    if fault == "foreign_attempt":
        payload["attempt_id"] = "foreign"
    elif fault == "wrong_reservation":
        payload["reservation_sha256"] = "b" * 64
    frame = "RTB_ATTEST_DIAG|" + json.dumps(payload, separators=(",", ":"))
    frame += " " * (4000 - len(frame))
    if fault == "truncated":
        frame = frame[:-1]

    class Owned:
        def resume(self):
            calls.append("resume")
            journal.write_bytes((frame + "\n").encode())
        def request_termination(self): calls.append("terminate-owned")
        def communicate_tree(self, **_kwargs):
            calls.append("communicate-owned")
            return 0, "", ""
        def close(self): calls.append("close")
        def seal_artifacts(self, *_args, **_kwargs):
            calls.append("seal")
            raise AssertionError("invalid canary must not seal")

    class Launcher:
        def start_attested(self, *_args, **_kwargs):
            return Owned(), SimpleNamespace(journal_before_size=0)

    monkeypatch.setattr(process.time, "sleep", lambda _seconds: None)
    clock = iter((0.0, 0.0, 60.0, 60.0))
    monkeypatch.setattr(process.time, "monotonic", lambda: next(clock))
    runner = process.OwnedProcessRunner(
        owner_name="owner", terminal_data_dir=tmp_path, lease_sha256="b" * 64,
        journal_path=journal, report_path=tmp_path / "report.htm", launcher=Launcher(),
        journal_canary=lambda value: attestation_capability_ready(
            value, attempt_id="attempt-1", reservation_sha256="a" * 64,
        ),
        startup_wait_seconds=60.0, journal_wait_seconds=15.0,
    )
    with pytest.raises(OwnedJournalSealError, match="capability canary"):
        runner.run(("terminal64.exe", "/portable"), cwd=tmp_path, timeout=120.0)
    assert calls == ["resume", "terminate-owned", "communicate-owned", "close"]
    assert runner.startup_wait_seconds == 60.0 and runner.journal_wait_seconds == 15.0


def test_owned_runner_canary_timeout_terminates_only_owned_tree_and_never_seals(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    from rtb.tester.errors import OwnedJournalSealError

    journal = tmp_path / "agent.log"
    calls: list[str] = []

    class Owned:
        def resume(self): calls.append("resume")
        def request_termination(self): calls.append("terminate-owned")
        def communicate_tree(self, **_kwargs):
            calls.append("communicate-owned")
            return 0, "", ""
        def seal_artifacts(self, *_args, **_kwargs):
            calls.append("seal")
            raise AssertionError("canary miss must not seal")
        def close(self): calls.append("close")

    class Launcher:
        def start_attested(self, *_args, **_kwargs):
            return Owned(), SimpleNamespace(journal_before_size=0)

    monkeypatch.setattr(process.time, "sleep", lambda _seconds: None)
    clock = iter((0.0, 0.0, 60.0, 60.0))
    monkeypatch.setattr(process.time, "monotonic", lambda: next(clock))
    runner = process.OwnedProcessRunner(
        owner_name="owner", terminal_data_dir=tmp_path, lease_sha256="b" * 64,
        journal_path=journal, report_path=tmp_path / "report.htm", launcher=Launcher(),
        journal_canary=lambda _bytes: False,
        startup_wait_seconds=60.0,
        journal_wait_seconds=15.0,
    )
    with pytest.raises(OwnedJournalSealError, match="capability canary"):
        runner.run(("terminal64.exe", "/portable"), cwd=tmp_path, timeout=120.0)
    assert calls == ["resume", "terminate-owned", "communicate-owned", "close"]
    assert runner.startup_wait_seconds == 60.0 and runner.journal_wait_seconds == 15.0


_REAL_POWERSHELL_PROCESS_LISTER = process.PowerShellProcessLister


class _FakeClock:
    """Deterministic, test-only stand-in for both `time.monotonic` and
    `time.sleep` (phase-4c review backlog, CONFIRMED-SEVERE fix #2:
    `_wait_for_own_pid_to_free` now tracks genuine wall-clock elapsed
    time via `time.monotonic()`, so a test proving the bound terminates
    without waiting real wall-clock time must fake BOTH functions
    consistently — faking `sleep` alone, as before this fix, would
    leave `monotonic()` reading the REAL system clock, turning every
    "fast" test into a real ~30s wait). `sleep()` advances the fake
    clock by exactly the requested duration; `monotonic()` reads it
    back — together they let a test simulate an arbitrary amount of
    "wall-clock time", including time attributed to a slow
    `lister.list_processes()` call, without ever actually waiting."""

    def __init__(self) -> None:
        self.now = 0.0

    def monotonic(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.now += seconds


def _patch_fake_clock(monkeypatch: pytest.MonkeyPatch) -> _FakeClock:
    clock = _FakeClock()
    monkeypatch.setattr(process.time, "sleep", clock.sleep)
    monkeypatch.setattr(process.time, "monotonic", clock.monotonic)
    return clock


def _terminal(
    terminal_id: str = "research_01",
    *,
    path: str = "C:/MT5/Research-01/terminal64.exe",
    mode: Mode = Mode.RESEARCH,
) -> TerminalConfig:
    return TerminalConfig(id=terminal_id, path=path, mode=mode, installed=True)


def _approved(**kwargs: object) -> ApprovedTarget:
    return ApprovedTarget(_terminal(**kwargs), research_prefix=_RESEARCH_PREFIX)


def _approved_for_this_interpreter() -> ApprovedTarget:
    """An `ApprovedTarget` whose own boundary covers `sys.executable`.

    The two real-spawn tests below monkeypatch `process.os.path.realpath`
    to `sys.executable` so a genuine, spawnable process exists to launch
    (the fake `C:/MT5/Research-01` path is not one). They used to widen
    the launch by passing `research_prefix=<sys.executable's dir>` while
    the token itself stayed approved against `_RESEARCH_PREFIX` -- the
    exact two-source split change `tester-single-research-boundary`
    closes, so `launch()` now refuses that combination.

    The token is minted against the interpreter's own directory instead,
    which is what the widening was reaching for anyway. Nothing else
    about either test changes: `real_executable` is still
    `sys.executable` (via the same monkeypatch), so the image name, the
    per-target lock, and the PID registry key are all identical to
    before."""
    interpreter_dir = str(Path(sys.executable).parent)
    return ApprovedTarget(
        _terminal(path=sys.executable), research_prefix=interpreter_dir
    )


@dataclass
class RecordedCall:
    command: list[str]
    cwd: Path
    timeout: float


class FakeRunner:
    """Records every `run()` call and returns a caller-configured
    canned `ProcessResult` (spec requirement "Launch is
    dependency-injected"). No real subprocess is ever spawned by this
    class."""

    def __init__(self, result: process.ProcessResult) -> None:
        self.result = result
        self.calls: list[RecordedCall] = []

    def run(self, command, *, cwd: Path, timeout: float) -> process.ProcessResult:
        self.calls.append(RecordedCall(command=list(command), cwd=Path(cwd), timeout=timeout))
        return self.result


def _identity_realpath(monkeypatch: pytest.MonkeyPatch) -> None:
    """Make `os.path.realpath` inside `process.py` a no-op — the
    approved path is already lexically canonical and inside the
    prefix, so realpath resolution should not change the outcome for
    tests that are not specifically about the traversal/realpath
    check itself."""
    monkeypatch.setattr(process.os.path, "realpath", lambda path: path)


class _FakeProcessLister:
    """Real, standalone `ProcessLister` double (not a mock) — records
    every `list_processes()` call and returns a caller-configured
    canned list of `(pid, exe_path)` pairs. Deliberately has NO other
    method: `ProcessLister` exposes exactly one capability
    (`list_processes`), so a fake implementing nothing else structurally
    proves production code never reaches for anything beyond read-only
    enumeration on it (MANDATORY RED test: "Enumeration is read-only";
    calling anything else on this double would raise `AttributeError`)."""

    def __init__(self, processes: Sequence[tuple[int, str]] = ()) -> None:
        self._processes = list(processes)
        self.calls: list[str] = []

    def list_processes(self, image_name: str) -> list[tuple[int, str]]:
        self.calls.append(image_name)
        return list(self._processes)


@pytest.fixture(autouse=True)
def _no_real_process_enumeration(monkeypatch: pytest.MonkeyPatch) -> None:
    """Autouse safety net for EVERY test in this file: replaces the
    production `PowerShellProcessLister` `process.launch()` falls back
    to when no `process_lister` is injected with a harmless
    empty-result double.

    Without this, every pre-existing test below (calling
    `process.launch()` without injecting a `process_lister`) would shell
    out to a REAL PowerShell `Get-CimInstance` query against the real
    machine on every call — and `_approved()`'s literal test path
    (`C:/MT5/Research-01/terminal64.exe`) is the ACTUAL install path of
    the real research terminal documented in incident Engram
    `rtb-mt5/terminal-isolation-process-kill`, not a made-up
    placeholder. If that real terminal happens to be running on this
    machine while this suite executes, every one of those tests would
    non-deterministically raise `ForeignTerminalRunningError` instead of
    exercising what they actually test. Tests that specifically exercise
    the preflight below inject their OWN explicit `process_lister` (a
    `_FakeProcessLister`), which takes priority over this default."""
    monkeypatch.setattr(process, "PowerShellProcessLister", lambda: _FakeProcessLister())


@pytest.fixture(autouse=True)
def _reset_spawned_pids_registry():
    """Autouse: `_SPAWNED_PIDS` is process-wide, append-only module
    state (see its own docstring in `process.py`) — reset it before AND
    after every test in this file so a PID registered by one test can
    never leak into another test's own-vs-foreign preflight
    determination."""
    process._SPAWNED_PIDS.clear()
    yield
    process._SPAWNED_PIDS.clear()


class TestLaunchRequiresApprovedTarget:
    """Mandatory RED test: `launch()` cannot be called with a raw
    string/path — only an `ApprovedTarget` — type/contract enforced."""

    def test_raw_string_path_rejected(self) -> None:
        fake_runner = FakeRunner(
            process.ProcessResult(exit_code=0, stdout="", stderr="", timed_out=False)
        )

        with pytest.raises(TypeError, match="ApprovedTarget"):
            process.launch(
                "C:/MT5/Research-01/terminal64.exe",  # type: ignore[arg-type]
                runner=fake_runner,
                timeout=5,
            )

        assert fake_runner.calls == []

    def test_none_rejected(self) -> None:
        fake_runner = FakeRunner(
            process.ProcessResult(exit_code=0, stdout="", stderr="", timed_out=False)
        )

        with pytest.raises(TypeError, match="ApprovedTarget"):
            process.launch(None, runner=fake_runner, timeout=5)  # type: ignore[arg-type]

        assert fake_runner.calls == []


class TestSpawnTimeRealpathReVerification:
    """Mandatory RED test: independent of whatever `guard.approve()`
    already checked, `launch()` re-verifies
    `os.path.realpath(approved.path)` against the research prefix AT
    SPAWN TIME and fails closed if it no longer matches — the FORWARD
    CONSTRAINT from `rtb-mt5/phase2-guard-hardening`."""

    def test_realpath_outside_prefix_refuses_and_never_invokes_runner(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        approved = _approved()
        monkeypatch.setattr(
            process.os.path,
            "realpath",
            lambda path: "C:/MT5/Darwinex-Real/terminal64.exe",
        )
        fake_runner = FakeRunner(
            process.ProcessResult(exit_code=0, stdout="", stderr="", timed_out=False)
        )

        with pytest.raises(GuardRefusal, match="prefix"):
            process.launch(
                approved, runner=fake_runner, timeout=5, research_prefix=_RESEARCH_PREFIX
            )

        assert fake_runner.calls == []

    def test_realpath_traversal_out_of_prefix_refuses(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Same shape, but the mismatch simulates a resolved
        symlink/junction landing outside the prefix rather than a
        hand-picked constant — the check must not depend on WHY
        realpath differs from the approved path."""
        approved = _approved()
        monkeypatch.setattr(
            process.os.path,
            "realpath",
            lambda path: path.replace("Research-01", "..\\Darwinex-Real"),
        )
        fake_runner = FakeRunner(
            process.ProcessResult(exit_code=0, stdout="", stderr="", timed_out=False)
        )

        with pytest.raises(GuardRefusal, match="prefix"):
            process.launch(
                approved, runner=fake_runner, timeout=5, research_prefix=_RESEARCH_PREFIX
            )

        assert fake_runner.calls == []


class TestValidLaunchInvokesRunner:
    """Mandatory RED test: with the injected fake runner, a valid
    launch invokes the runner with the realpath'd executable and
    honors timeout — no real terminal needed."""

    def test_valid_launch_invokes_runner_with_realpath_executable_and_timeout(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _identity_realpath(monkeypatch)
        approved = _approved()
        fake_runner = FakeRunner(
            process.ProcessResult(exit_code=0, stdout="ok", stderr="", timed_out=False)
        )

        result = process.launch(
            approved,
            runner=fake_runner,
            args=["/config:job.ini"],
            cwd=tmp_path,
            timeout=42,
            research_prefix=_RESEARCH_PREFIX,
        )

        assert result.exit_code == 0
        assert len(fake_runner.calls) == 1
        call = fake_runner.calls[0]
        assert call.command[0] == approved.path
        # `/portable` is appended by default (PR2, Phase 4c
        # `phase-4c-real-terminal-compat`) — see
        # `TestPortableFlagOnLaunchCommand` below for the dedicated
        # RED test.
        assert call.command[1:] == ["/config:job.ini", "/portable"]
        assert call.timeout == 42
        assert call.cwd == tmp_path

    def test_default_runner_is_subprocess_runner_when_not_injected(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Proves the production wiring (`launch()` defaults to
        `SubprocessRunner` when no `runner` is injected) without ever
        touching a real subprocess: `SubprocessRunner` itself is
        replaced with a spy double for this one test."""
        _identity_realpath(monkeypatch)
        constructed: list[str] = []
        invoked: list[tuple[object, Path, float]] = []

        class _SpySubprocessRunner:
            def __init__(self) -> None:
                constructed.append("constructed")

            def run(
                self, command, *, cwd: Path, timeout: float, on_spawned=None
            ) -> process.ProcessResult:
                invoked.append((command, cwd, timeout))
                # GROUP 1 redesign (apply `phase-2-concurrency-hardening`):
                # `launch()`'s default (no `runner` injected) path passes
                # `on_spawned` so the per-target lock it holds is released
                # right after spawn+registration — a spy standing in for
                # the production `SubprocessRunner` must invoke it too, or
                # `launch()` would leak the lock held.
                if on_spawned is not None:
                    on_spawned()
                return process.ProcessResult(exit_code=0, stdout="", stderr="", timed_out=False)

        monkeypatch.setattr(process, "SubprocessRunner", _SpySubprocessRunner)
        approved = _approved()

        process.launch(approved, cwd=tmp_path, timeout=5, research_prefix=_RESEARCH_PREFIX)

        assert constructed == ["constructed"]
        assert len(invoked) == 1


class TestPortableFlagOnLaunchCommand:
    """MANDATORY RED test (PR2, Phase 4c `phase-4c-real-terminal-compat`,
    task 2.2/2.6): `/portable` is present on every launch command by
    default — required for a portable-install research terminal to
    actually run in portable mode (real-terminal-confirmed fix,
    incident Engram `rtb-mt5/terminal-isolation-process-kill`)."""

    def test_portable_flag_present_by_default(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _identity_realpath(monkeypatch)
        approved = _approved()
        fake_runner = FakeRunner(
            process.ProcessResult(exit_code=0, stdout="", stderr="", timed_out=False)
        )

        process.launch(
            approved,
            runner=fake_runner,
            args=["/config:job.ini"],
            cwd=tmp_path,
            timeout=5,
            research_prefix=_RESEARCH_PREFIX,
        )

        assert "/portable" in fake_runner.calls[0].command
        assert fake_runner.calls[0].command[-1] == "/portable"

    def test_portable_flag_can_be_disabled(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _identity_realpath(monkeypatch)
        approved = _approved()
        fake_runner = FakeRunner(
            process.ProcessResult(exit_code=0, stdout="", stderr="", timed_out=False)
        )

        process.launch(
            approved,
            runner=fake_runner,
            cwd=tmp_path,
            timeout=5,
            research_prefix=_RESEARCH_PREFIX,
            portable=False,
        )

        assert "/portable" not in fake_runner.calls[0].command


class TestJobDirectoryIsAlwaysAbsolute:
    """MANDATORY RED test (PR2, task 2.3/2.6): the per-job working
    directory handed to `runner.run()` is always absolute, even when
    built from the (relative-by-default) `DEFAULT_JOBS_ROOT` or an
    explicit relative `cwd` — a relative `cwd` resolves against
    whatever the SPAWNED process's own notion of "relative" is, not
    necessarily this codebase's (real-terminal bug class, incident
    Engram `rtb-mt5/terminal-isolation-process-kill`)."""

    def test_relative_explicit_cwd_is_made_absolute(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _identity_realpath(monkeypatch)
        monkeypatch.chdir(tmp_path)
        approved = _approved()
        fake_runner = FakeRunner(
            process.ProcessResult(exit_code=0, stdout="", stderr="", timed_out=False)
        )

        process.launch(
            approved,
            runner=fake_runner,
            timeout=5,
            cwd=Path("relative_job_dir"),
            research_prefix=_RESEARCH_PREFIX,
        )

        assert fake_runner.calls[0].cwd.is_absolute()

    def test_default_jobs_root_derived_dir_is_absolute(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _identity_realpath(monkeypatch)
        monkeypatch.chdir(tmp_path)
        approved = _approved()
        fake_runner = FakeRunner(
            process.ProcessResult(exit_code=0, stdout="", stderr="", timed_out=False)
        )

        process.launch(
            approved,
            runner=fake_runner,
            timeout=5,
            jobs_root=Path("relative_jobs_root"),
            research_prefix=_RESEARCH_PREFIX,
        )

        assert fake_runner.calls[0].cwd.is_absolute()


class TestIsolatedJobDirectories:
    """RED test (task 2.9): two jobs on the same terminal get distinct
    directories under `backend/var/tester_jobs/{uuid}/` when the
    caller does not supply an explicit `cwd`."""

    def test_two_jobs_get_distinct_dirs_under_jobs_root(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _identity_realpath(monkeypatch)
        approved = _approved()
        fake_runner = FakeRunner(
            process.ProcessResult(exit_code=0, stdout="", stderr="", timed_out=False)
        )
        jobs_root = tmp_path / "tester_jobs"

        process.launch(
            approved,
            runner=fake_runner,
            timeout=5,
            research_prefix=_RESEARCH_PREFIX,
            jobs_root=jobs_root,
        )
        process.launch(
            approved,
            runner=fake_runner,
            timeout=5,
            research_prefix=_RESEARCH_PREFIX,
            jobs_root=jobs_root,
        )

        assert len(fake_runner.calls) == 2
        first_dir, second_dir = (call.cwd for call in fake_runner.calls)
        assert first_dir != second_dir
        assert first_dir.parent == jobs_root
        assert second_dir.parent == jobs_root
        assert first_dir.is_dir()
        assert second_dir.is_dir()

    def test_explicit_cwd_is_honored_verbatim(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _identity_realpath(monkeypatch)
        approved = _approved()
        fake_runner = FakeRunner(
            process.ProcessResult(exit_code=0, stdout="", stderr="", timed_out=False)
        )
        explicit_dir = tmp_path / "caller_chosen_dir"

        process.launch(
            approved,
            runner=fake_runner,
            timeout=5,
            cwd=explicit_dir,
            research_prefix=_RESEARCH_PREFIX,
        )

        assert fake_runner.calls[0].cwd == explicit_dir
        assert explicit_dir.is_dir()


class TestTimeoutSurfacedAsError:
    """RED test (task 2.8 + this PR's mandatory timeout requirement):
    a `FakeRunner` reporting `timed_out=True` is surfaced as a clear
    `ProcessLaunchError`, never silently swallowed or returned as a
    normal result."""

    def test_timeout_raises_process_launch_error(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _identity_realpath(monkeypatch)
        approved = _approved()
        fake_runner = FakeRunner(
            process.ProcessResult(exit_code=None, stdout="", stderr="", timed_out=True)
        )

        with pytest.raises(ProcessLaunchError, match="timed out"):
            process.launch(
                approved,
                runner=fake_runner,
                timeout=1,
                cwd=tmp_path,
                research_prefix=_RESEARCH_PREFIX,
            )

    def test_timeout_raises_even_with_check_exit_code_false(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A timeout is unambiguous failure for every tool this
        launcher spawns — unlike a non-zero exit code (whose meaning
        is tool-specific, e.g. MetaEditor's compiled-file count),
        `check_exit_code=False` never suppresses a timeout."""
        _identity_realpath(monkeypatch)
        approved = _approved()
        fake_runner = FakeRunner(
            process.ProcessResult(exit_code=None, stdout="", stderr="", timed_out=True)
        )

        with pytest.raises(ProcessLaunchError, match="timed out"):
            process.launch(
                approved,
                runner=fake_runner,
                timeout=1,
                cwd=tmp_path,
                research_prefix=_RESEARCH_PREFIX,
                check_exit_code=False,
            )


class TestNonZeroExitSurfacedAsError:
    """RED test (task 2.10 + this PR's mandatory non-zero-exit
    requirement): a `FakeRunner` returning exit code 1 is surfaced as
    a clear `ProcessLaunchError` carrying the exit code and captured
    logs — never swallowed."""

    def test_non_zero_exit_raises_process_launch_error_with_logs(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _identity_realpath(monkeypatch)
        approved = _approved()
        fake_runner = FakeRunner(
            process.ProcessResult(
                exit_code=1, stdout="compiling...", stderr="boom", timed_out=False
            )
        )

        with pytest.raises(ProcessLaunchError, match="1") as exc_info:
            process.launch(
                approved,
                runner=fake_runner,
                timeout=5,
                cwd=tmp_path,
                research_prefix=_RESEARCH_PREFIX,
            )

        assert "boom" in str(exc_info.value)

    def test_check_exit_code_false_returns_result_without_raising(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Documented escape hatch for a later PR (EA compilation):
        MetaEditor's exit code is a compiled-file COUNT, not a
        success/failure flag (design's "Success detection" decision) —
        a caller that knows this may opt out of the default strict
        check and inspect `ProcessResult` itself."""
        _identity_realpath(monkeypatch)
        approved = _approved()
        fake_runner = FakeRunner(
            process.ProcessResult(exit_code=1, stdout="", stderr="", timed_out=False)
        )

        result = process.launch(
            approved,
            runner=fake_runner,
            timeout=5,
            cwd=tmp_path,
            research_prefix=_RESEARCH_PREFIX,
            check_exit_code=False,
        )

        assert result.exit_code == 1
        assert result.timed_out is False


class TestSubprocessRunner:
    """Direct unit tests of the production `ProcessRunner`, using a
    trivial Python subprocess — never `terminal64.exe`/
    `metaeditor64.exe` — to prove the real `subprocess.run` wiring
    itself works. This is the runtime harness boundary for this work
    unit; every other test in this file goes through `FakeRunner`."""

    def test_captures_exit_code_and_stdout(self, tmp_path: Path) -> None:
        runner = process.SubprocessRunner()
        command = [sys.executable, "-c", "print('hello'); raise SystemExit(3)"]

        result = runner.run(command, cwd=tmp_path, timeout=10)

        assert result.exit_code == 3
        assert "hello" in result.stdout
        assert result.timed_out is False

    def test_zero_exit_captured(self, tmp_path: Path) -> None:
        runner = process.SubprocessRunner()
        command = [sys.executable, "-c", "print('done')"]

        result = runner.run(command, cwd=tmp_path, timeout=10)

        assert result.exit_code == 0
        assert "done" in result.stdout
        assert result.timed_out is False

    def test_timeout_is_reported_not_raised(self, tmp_path: Path) -> None:
        runner = process.SubprocessRunner()
        command = [sys.executable, "-c", "import time; time.sleep(5)"]

        result = runner.run(command, cwd=tmp_path, timeout=0.2)

        assert result.timed_out is True
        assert result.exit_code is None


class TestMissingExecutableSurfacesAsProcessLaunchError:
    """MANDATORY RED test (fix `phase-2-tester-hardening`, F4): the
    `subprocess.Popen(...)` call previously sat OUTSIDE any `try:` in
    `SubprocessRunner.run()`, so a non-existent executable (or another
    OS-level spawn fault) raised a raw `FileNotFoundError`/`OSError`
    that escaped the `ProcessLaunchError`/`CompileLaunchError` typed-
    error contract `compile_ea()`/`run_backtest()` callers depend on.
    Uses the REAL `SubprocessRunner` against a genuinely non-existent
    path — no fake, no mock — to prove the actual `Popen` wiring is
    fixed, not just a mocked substitute."""

    def test_nonexistent_executable_raises_process_launch_error_not_raw_oserror(
        self, tmp_path: Path
    ) -> None:
        runner = process.SubprocessRunner()
        command = [
            str(tmp_path / "this_executable_definitely_does_not_exist_rtb.exe"),
            "/some:arg",
        ]

        with pytest.raises(ProcessLaunchError, match="this_executable_definitely_does_not_exist"):
            runner.run(command, cwd=tmp_path, timeout=5)

    def test_pid_is_never_registered_when_popen_itself_fails(self, tmp_path: Path) -> None:
        """Guards the `_register_spawned_pid` ordering: a failed spawn
        must never leave a phantom entry in `_SPAWNED_PIDS` — there is
        no PID to register at all."""
        process._SPAWNED_PIDS.clear()
        runner = process.SubprocessRunner()
        command = [str(tmp_path / "still_does_not_exist_rtb.exe")]

        with pytest.raises(ProcessLaunchError):
            runner.run(command, cwd=tmp_path, timeout=5)

        assert process._SPAWNED_PIDS == {} or all(
            not pids for pids in process._SPAWNED_PIDS.values()
        )


def _pid_is_running(pid: int) -> bool:
    """Test-only helper: is `pid` still a live process, per `tasklist`?

    Deliberately does NOT use `taskkill`/`psutil`/`ctypes` — a plain,
    read-only `tasklist /FI "PID eq <pid>"` query, parsed for the pid
    appearing in its output. Used only to assert outcomes in these
    tests; production code never enumerates or queries processes this
    way."""
    result = subprocess.run(
        ["tasklist", "/FI", f"PID eq {pid}"],
        capture_output=True,
        text=True,
        check=False,
    )
    return str(pid) in result.stdout


class TestProcessTreeKillOnTimeout:
    """MANDATORY RED test (task 4.1): a dummy process TREE — a parent
    Python process that itself spawns a child — is terminated in full
    on timeout via a PID-scoped `taskkill /T /F /PID <our own pid>`.
    No real MT5 terminal is spawned anywhere in this test. Uses the
    REAL (non-injected) production `kill_tree`, so this proves the
    actual Windows `taskkill /T /F` wiring, not just a fake double."""

    def test_parent_and_child_both_terminated_no_orphans(self, tmp_path: Path) -> None:
        parent_pid_file = tmp_path / "parent.pid"
        child_pid_file = tmp_path / "child.pid"
        script = tmp_path / "tree_spawner.py"
        script.write_text(
            "import os, subprocess, sys, time\n"
            f"open(r'{parent_pid_file}', 'w').write(str(os.getpid()))\n"
            "child = subprocess.Popen([sys.executable, '-c', "
            "'import time; time.sleep(120)'])\n"
            f"open(r'{child_pid_file}', 'w').write(str(child.pid))\n"
            "time.sleep(120)\n",
            encoding="utf-8",
        )

        runner = process.SubprocessRunner()
        started = time.monotonic()
        result = runner.run([sys.executable, str(script)], cwd=tmp_path, timeout=1.5)
        elapsed = time.monotonic() - started

        assert result.timed_out is True
        assert result.exit_code is None
        # Bounded: real timeout(1.5) + real drain(<=10.0) + generous margin —
        # never anywhere close to the dummy children's own 120s sleep.
        assert elapsed < 20.0

        parent_pid = int(parent_pid_file.read_text())
        child_pid = int(child_pid_file.read_text())
        assert not _pid_is_running(parent_pid), "parent (our own spawned PID) still alive"
        assert not _pid_is_running(child_pid), "child (orphaned descendant) still alive"


class TestBoundedDrainNeverHangs:
    """MANDATORY RED test (task 4.2): even when the injected `kill_tree`
    fails to actually terminate anything (simulating a `taskkill`
    failure or a descendant a real kill could not reach), the post-kill
    drain still returns within a bounded time — the timeout path itself
    can never hang. Uses a short injected `drain_timeout` so the test
    itself stays fast while still proving boundedness, not just
    production's 10.0s default."""

    def test_drain_returns_within_bound_even_when_kill_tree_is_a_noop(
        self, tmp_path: Path
    ) -> None:
        recorded_pids: list[int] = []

        def _noop_kill_tree(pid: int) -> None:
            # Simulates a `taskkill` that silently failed to reach the
            # process tree — production must still bound the drain.
            recorded_pids.append(pid)

        runner = process.SubprocessRunner(kill_tree=_noop_kill_tree, drain_timeout=0.3)
        long_sleep = [sys.executable, "-c", "import time; time.sleep(120)"]

        try:
            started = time.monotonic()
            result = runner.run(long_sleep, cwd=tmp_path, timeout=0.2)
            elapsed = time.monotonic() - started

            assert result.timed_out is True
            assert elapsed < 5.0, "drain must be bounded even when kill_tree is a no-op"
            assert len(recorded_pids) == 1
        finally:
            # Test-only cleanup: our injected kill_tree deliberately did
            # nothing, so the dummy process is still alive — kill it for
            # real here so the test does not leak a lingering process.
            for pid in recorded_pids:
                subprocess.run(
                    ["taskkill", "/T", "/F", "/PID", str(pid)],
                    capture_output=True,
                    text=True,
                    check=False,
                )


class TestForeignProcessNeverTargeted:
    """MANDATORY RED test: a process this system did NOT spawn (a
    stand-in for the user's OTHER, unrelated MT5 terminal from the
    incident) is never touched, even while a DIFFERENT, our-own-spawned
    process is independently timed out and its tree killed. Proves the
    isolation invariant empirically, not just by code inspection."""

    def test_foreign_process_survives_our_own_timeout_kill(self, tmp_path: Path) -> None:
        foreign = subprocess.Popen(
            [sys.executable, "-c", "import time; time.sleep(30)"],
            cwd=str(tmp_path),
        )
        try:
            runner = process.SubprocessRunner()
            ours = [sys.executable, "-c", "import time; time.sleep(120)"]

            result = runner.run(ours, cwd=tmp_path, timeout=1.0)

            assert result.timed_out is True
            assert foreign.poll() is None, (
                "a process this system did not spawn was touched by our "
                "own timeout/kill handling — this is exactly the "
                "terminal-isolation violation from the incident"
            )
            assert _pid_is_running(foreign.pid), "foreign process must remain alive"
        finally:
            foreign.kill()
            foreign.wait(timeout=10)


class TestRefuseForeignPidGuard:
    """MANDATORY RED test: the internal guard clause that gates every
    `kill_tree` call site refuses (raises `ProcessLaunchError`) rather
    than ever invoking `kill_tree` on a PID that does not match the
    exact PID this system itself spawned. This is a structural
    belt-and-braces check — in production the two values are always
    equal by construction — but it must fail loudly, not silently
    proceed, if a future refactor ever breaks that invariant."""

    def test_mismatched_pid_raises_and_never_calls_kill_tree(self) -> None:
        with pytest.raises(ProcessLaunchError, match="refus"):
            process._refuse_if_not_own_spawn(999999, spawned_pid=1)

    def test_matching_pid_does_not_raise(self) -> None:
        process._refuse_if_not_own_spawn(4242, spawned_pid=4242)


class TestForeignTerminalPreflightRefusesAndNeverKills:
    """MANDATORY RED test (task 4.1, PR4, Phase 4c
    `phase-4c-real-terminal-compat`): a FOREIGN, untracked terminal64.exe
    already running against our target executable causes an immediate
    refusal — `ForeignTerminalRunningError` — and a kill-spy proves the
    foreign process is NEVER touched: this is detect-and-refuse ONLY,
    never detect-and-kill (CRITICAL isolation invariant, incident Engram
    `rtb-mt5/terminal-isolation-process-kill`)."""

    def test_foreign_running_terminal_raises_and_kill_is_never_invoked(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _identity_realpath(monkeypatch)
        approved = _approved()
        foreign_lister = _FakeProcessLister(processes=[(9999, approved.path)])
        fake_runner = FakeRunner(
            process.ProcessResult(exit_code=0, stdout="", stderr="", timed_out=False)
        )
        kill_spy_calls: list[int] = []
        monkeypatch.setattr(process, "kill_tree", lambda pid: kill_spy_calls.append(pid))

        with pytest.raises(ForeignTerminalRunningError):
            process.launch(
                approved,
                runner=fake_runner,
                timeout=5,
                cwd=tmp_path,
                research_prefix=_RESEARCH_PREFIX,
                process_lister=foreign_lister,
            )

        assert kill_spy_calls == [], "the foreign process must NEVER be killed"
        assert fake_runner.calls == [], "nothing must be spawned once a foreign conflict is found"
        assert foreign_lister.calls == ["terminal64.exe"]

    def test_foreign_terminal_error_is_a_process_launch_error(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """`ForeignTerminalRunningError` is a `ProcessLaunchError`
        subtype — a caller that already handles the general launch
        failure family catches this too, without needing to know the
        specific subtype up front."""
        _identity_realpath(monkeypatch)
        approved = _approved()
        foreign_lister = _FakeProcessLister(processes=[(9999, approved.path)])
        fake_runner = FakeRunner(
            process.ProcessResult(exit_code=0, stdout="", stderr="", timed_out=False)
        )

        with pytest.raises(ProcessLaunchError):
            process.launch(
                approved,
                runner=fake_runner,
                timeout=5,
                cwd=tmp_path,
                research_prefix=_RESEARCH_PREFIX,
                process_lister=foreign_lister,
            )

    def test_running_process_for_a_different_install_is_ignored(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A running terminal64.exe that exists but whose executable
        path does NOT match our own target (a different install
        entirely — e.g. the user's separate `C:\\Program Files`
        live-strategy terminal from the incident) is not a conflict at
        all: it never matches, is never even considered foreign, and is
        simply ignored."""
        _identity_realpath(monkeypatch)
        approved = _approved()
        other_install_lister = _FakeProcessLister(
            processes=[(1234, "C:/Program Files/MetaTrader 5/terminal64.exe")]
        )
        fake_runner = FakeRunner(
            process.ProcessResult(exit_code=0, stdout="", stderr="", timed_out=False)
        )

        result = process.launch(
            approved,
            runner=fake_runner,
            timeout=5,
            cwd=tmp_path,
            research_prefix=_RESEARCH_PREFIX,
            process_lister=other_install_lister,
        )

        assert result.exit_code == 0
        assert len(fake_runner.calls) == 1


class TestOwnTrackedPidPreflightBoundedWaitThenRefuse:
    """MANDATORY RED test (task 4.2, PR4): when the already-running
    process IS a PID this system itself previously spawned and tracks
    (an in-flight prior job against the SAME executable), the preflight
    MAY wait for it rather than refusing outright — but the wait is
    BOUNDED: if the tracked PID is still busy once the bound expires,
    the launch is refused. `time.sleep`/`time.monotonic` are both
    monkeypatched to a deterministic `_FakeClock` so these tests prove
    the bound genuinely terminates (does not hang) without actually
    waiting real wall-clock time."""

    def test_bounded_wait_then_refuse_when_still_busy(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _identity_realpath(monkeypatch)
        _patch_fake_clock(monkeypatch)
        approved = _approved()
        process._register_spawned_pid(approved.path, 4242)
        still_busy_lister = _FakeProcessLister(processes=[(4242, approved.path)])
        fake_runner = FakeRunner(
            process.ProcessResult(exit_code=0, stdout="", stderr="", timed_out=False)
        )

        with pytest.raises(ProcessLaunchError, match="4242"):
            process.launch(
                approved,
                runner=fake_runner,
                timeout=5,
                cwd=tmp_path,
                research_prefix=_RESEARCH_PREFIX,
                process_lister=still_busy_lister,
            )

        assert fake_runner.calls == []
        # A genuine bounded WAIT (multiple re-polls), not a single
        # immediate check-and-refuse.
        assert still_busy_lister.calls.count("terminal64.exe") > 1

    def test_own_tracked_pid_is_not_the_foreign_error_subtype(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A busy-own-PID refusal is a plain `ProcessLaunchError` — NOT
        `ForeignTerminalRunningError` — the two situations are distinct
        and callers may want to tell them apart."""
        _identity_realpath(monkeypatch)
        _patch_fake_clock(monkeypatch)
        approved = _approved()
        process._register_spawned_pid(approved.path, 7777)
        still_busy_lister = _FakeProcessLister(processes=[(7777, approved.path)])
        fake_runner = FakeRunner(
            process.ProcessResult(exit_code=0, stdout="", stderr="", timed_out=False)
        )

        with pytest.raises(ProcessLaunchError) as exc_info:
            process.launch(
                approved,
                runner=fake_runner,
                timeout=5,
                cwd=tmp_path,
                research_prefix=_RESEARCH_PREFIX,
                process_lister=still_busy_lister,
            )

        assert not isinstance(exc_info.value, ForeignTerminalRunningError)

    def test_bounded_wait_proceeds_once_pid_frees_up(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Mirror-image happy path: our own tracked PID frees up
        partway through the bounded wait, and the launch proceeds
        normally instead of refusing."""
        _identity_realpath(monkeypatch)
        _patch_fake_clock(monkeypatch)
        approved = _approved()
        process._register_spawned_pid(approved.path, 5151)
        poll_count = {"n": 0}

        class _FreesUpAfterTwoPollsLister:
            def list_processes(self, image_name: str) -> list[tuple[int, str]]:
                poll_count["n"] += 1
                if poll_count["n"] <= 2:
                    return [(5151, approved.path)]
                return []

        fake_runner = FakeRunner(
            process.ProcessResult(exit_code=0, stdout="", stderr="", timed_out=False)
        )

        result = process.launch(
            approved,
            runner=fake_runner,
            timeout=5,
            cwd=tmp_path,
            research_prefix=_RESEARCH_PREFIX,
            process_lister=_FreesUpAfterTwoPollsLister(),
        )

        assert result.exit_code == 0
        assert len(fake_runner.calls) == 1
        assert poll_count["n"] > 2


class TestNoRunningTerminalPreflightProceeds:
    """MANDATORY RED test (PR4 happy path): when the injected
    `ProcessLister` reports no matching running process at all, the
    preflight is a no-op and `launch()` proceeds exactly as it did
    before this PR — proves the preflight doesn't accidentally block
    the normal, no-conflict case."""

    def test_empty_process_list_launch_proceeds_normally(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _identity_realpath(monkeypatch)
        approved = _approved()
        empty_lister = _FakeProcessLister(processes=[])
        fake_runner = FakeRunner(
            process.ProcessResult(exit_code=0, stdout="ok", stderr="", timed_out=False)
        )

        result = process.launch(
            approved,
            runner=fake_runner,
            timeout=5,
            cwd=tmp_path,
            research_prefix=_RESEARCH_PREFIX,
            process_lister=empty_lister,
        )

        assert result.exit_code == 0
        assert len(fake_runner.calls) == 1
        assert empty_lister.calls == ["terminal64.exe"]

    def test_default_process_lister_is_powershell_process_lister_when_not_injected(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Proves the production wiring (`launch()` defaults to
        `PowerShellProcessLister` when no `process_lister` is injected)
        without ever shelling out for real: `PowerShellProcessLister`
        itself is replaced with a spy double for this one test only,
        overriding this file's own autouse safety-net fixture."""
        _identity_realpath(monkeypatch)
        constructed: list[str] = []
        queried: list[str] = []

        class _SpyPowerShellProcessLister:
            def __init__(self) -> None:
                constructed.append("constructed")

            def list_processes(self, image_name: str) -> list[tuple[int, str]]:
                queried.append(image_name)
                return []

        monkeypatch.setattr(process, "PowerShellProcessLister", _SpyPowerShellProcessLister)
        approved = _approved()
        fake_runner = FakeRunner(
            process.ProcessResult(exit_code=0, stdout="", stderr="", timed_out=False)
        )

        process.launch(
            approved,
            runner=fake_runner,
            timeout=5,
            cwd=tmp_path,
            research_prefix=_RESEARCH_PREFIX,
        )

        assert constructed == ["constructed"]
        assert queried == ["terminal64.exe"]


class TestPreflightEnumerationIsReadOnly:
    """MANDATORY RED test: the `ProcessLister` protocol exposes ONLY
    `list_processes` — the preflight has no way to ask an injected
    lister to terminate anything, structurally, not just by
    convention."""

    def test_process_lister_protocol_has_no_termination_method(self) -> None:
        protocol_members = {name for name in dir(process.ProcessLister) if not name.startswith("_")}
        assert "list_processes" in protocol_members
        forbidden_substrings = ("kill", "terminate", "stop", "signal", "close")
        assert not any(
            substring in member.lower()
            for member in protocol_members
            for substring in forbidden_substrings
        ), protocol_members

    def test_only_list_processes_is_ever_called_on_the_injected_lister(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _identity_realpath(monkeypatch)
        approved = _approved()
        lister = _FakeProcessLister(processes=[(9999, approved.path)])
        fake_runner = FakeRunner(
            process.ProcessResult(exit_code=0, stdout="", stderr="", timed_out=False)
        )

        with pytest.raises(ForeignTerminalRunningError):
            process.launch(
                approved,
                runner=fake_runner,
                timeout=5,
                cwd=tmp_path,
                research_prefix=_RESEARCH_PREFIX,
                process_lister=lister,
            )

        # `_FakeProcessLister` defines no method other than
        # `list_processes` — calling anything else on it would have
        # raised `AttributeError` before this point; `.calls` records
        # exactly what WAS invoked.
        assert lister.calls == ["terminal64.exe"]


class TestPowerShellProcessLister:
    """Runtime-harness test (Work Unit Evidence): the production
    `PowerShellProcessLister` genuinely shells out to a REAL
    `Get-CimInstance Win32_Process` query — never a fake here — but only
    ever asked about either a distinctive, essentially guaranteed-absent
    image name, or the CURRENT Python interpreter's own image name (a
    real, known-running process this test itself IS), so this proves
    the real read-only wiring parses cleanly without depending on any
    actual MT5 process, real or otherwise, being installed or running."""

    def test_no_matching_process_returns_empty_list(self) -> None:
        # Deliberately `_REAL_POWERSHELL_PROCESS_LISTER`, NOT
        # `process.PowerShellProcessLister` — this file's own autouse
        # `_no_real_process_enumeration` fixture patches the latter to a
        # fake double for every test in this file; this class is the
        # one deliberate exception that needs the REAL production class.
        lister = _REAL_POWERSHELL_PROCESS_LISTER()

        result = lister.list_processes(
            "rtb_mt5_pr4_preflight_test_sentinel_does_not_exist.exe"
        )

        assert result == []

    def test_result_shape_is_pid_exe_path_pairs_for_a_real_running_process(self) -> None:
        """Queries for the CURRENT interpreter's own image name — a
        real, known-running process with a real, known PID — proving
        `PowerShellProcessLister` correctly turns `Get-CimInstance`'s
        real output into `(int pid, str exe_path)` pairs, with zero MT5
        dependency."""
        own_image_name = Path(sys.executable).name

        lister = _REAL_POWERSHELL_PROCESS_LISTER()
        result = lister.list_processes(own_image_name)

        assert all(isinstance(pid, int) and isinstance(exe_path, str) for pid, exe_path in result)
        assert any(pid == os.getpid() for pid, _exe_path in result), (
            f"expected our own PID {os.getpid()} among processes matching "
            f"{own_image_name!r}, got {result}"
        )


class TestPowerShellEnumerationTimeoutSurfacesTypedError:
    """MANDATORY RED test (phase-4c review backlog, CONFIRMED-SEVERE
    fix #2): the underlying `Get-CimInstance` subprocess call
    previously had NO timeout at all — a hung WMI/CIM query would hang
    the entire preflight (and therefore `launch()`) indefinitely before
    the runner ever ran. A `subprocess.TimeoutExpired` now surfaces as
    a typed `ProcessEnumerationError`, never a raw `TimeoutExpired`
    leaking past this module's boundary, and never a hang."""

    def test_timeout_expired_surfaces_as_process_enumeration_error(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        def _hangs(command, **kwargs):
            raise subprocess.TimeoutExpired(cmd=command, timeout=kwargs.get("timeout", 15))

        monkeypatch.setattr(process.subprocess, "run", _hangs)
        lister = _REAL_POWERSHELL_PROCESS_LISTER()

        with pytest.raises(ProcessEnumerationError, match="timed out"):
            lister.list_processes("terminal64.exe")

    def test_timeout_bound_is_passed_to_subprocess_run(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        captured: dict[str, object] = {}

        def _record(command, **kwargs):
            captured.update(kwargs)
            return subprocess.CompletedProcess(command, 0, stdout="", stderr="")

        monkeypatch.setattr(process.subprocess, "run", _record)
        lister = _REAL_POWERSHELL_PROCESS_LISTER()

        lister.list_processes("terminal64.exe")

        assert captured.get("timeout") == process.PROCESS_ENUMERATION_TIMEOUT_SECONDS


class TestPowerShellEnumerationFailsClosedOnFailure:
    """MANDATORY RED test (phase-4c review backlog, CONFIRMED-SEVERE
    fix #3): the preflight previously failed OPEN on an enumeration
    failure (`check=False`, return code/stderr ignored) — a non-zero
    PowerShell exit or a missing `powershell.exe` was silently treated
    as an empty (falsely "nothing running") process list. Enumeration
    failure must now raise `ProcessEnumerationError` instead — fail
    CLOSED, never silently proceed as if no conflicting process
    exists."""

    def test_non_zero_exit_raises_process_enumeration_error(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        def _failing(command, **_kwargs):
            return subprocess.CompletedProcess(command, 1, stdout="", stderr="access denied")

        monkeypatch.setattr(process.subprocess, "run", _failing)
        lister = _REAL_POWERSHELL_PROCESS_LISTER()

        with pytest.raises(ProcessEnumerationError, match="access denied"):
            lister.list_processes("terminal64.exe")

    def test_missing_powershell_executable_raises_process_enumeration_error(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        def _missing(*_args, **_kwargs):
            raise FileNotFoundError("powershell not found")

        monkeypatch.setattr(process.subprocess, "run", _missing)
        lister = _REAL_POWERSHELL_PROCESS_LISTER()

        with pytest.raises(ProcessEnumerationError, match="powershell"):
            lister.list_processes("terminal64.exe")

    def test_generic_oserror_raises_process_enumeration_error(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """T2 (apply `phase-2-concurrency-hardening`): only
        `subprocess.TimeoutExpired` and `FileNotFoundError` were mapped
        to `ProcessEnumerationError` — a generic `OSError` (e.g. a real
        `PermissionError` spawning `powershell.exe`) previously escaped
        untyped. An unverifiable enumeration must never be read as
        'nothing running'."""

        def _permission_denied(*_args, **_kwargs):
            raise PermissionError("access is denied")

        monkeypatch.setattr(process.subprocess, "run", _permission_denied)
        lister = _REAL_POWERSHELL_PROCESS_LISTER()

        with pytest.raises(ProcessEnumerationError):
            lister.list_processes("terminal64.exe")

    def test_generic_oserror_message_is_preserved(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        def _oserror(*_args, **_kwargs):
            raise OSError("some other OS-level spawn fault")

        monkeypatch.setattr(process.subprocess, "run", _oserror)
        lister = _REAL_POWERSHELL_PROCESS_LISTER()

        with pytest.raises(ProcessEnumerationError, match="some other OS-level spawn fault"):
            lister.list_processes("terminal64.exe")


class TestMalformedEnumerationRowFailsClosed:
    """MANDATORY RED test (fix `phase-2-tester-hardening`, F6; hardened
    R2-F6 after a confirmed availability regression). The prior
    row-parsing loop silently `continue`d past a row lacking `"|"`, an
    empty executable path, or a non-int PID. But the CIM query is
    already filtered by `Name='<image_name>'`, so ANY non-empty row it
    returns PROVES a matching image IS running — silently dropping a
    STRUCTURALLY unparseable row (no `"|"` at all, a non-integer PID)
    makes an unverifiable-but-non-empty result read as "nothing
    running", the exact fail-OPEN class `ProcessEnumerationError`
    exists elsewhere in this class to prevent. An EMPTY/whitespace
    `ExecutablePath`, however, is NORMAL documented WMI behavior (a
    process running as a different user, elevated, or exiting mid-scan)
    — R2-F6 SKIPS such a row instead of raising, since a path-less row
    can never be path-matched to our own target and the F6 fix's
    original blanket raise instead hard-blocked every `launch()`
    system-wide whenever an unrelated terminal64.exe install merely
    happened to be running. Only a genuinely EMPTY `stdout` is the
    OTHER legitimate "no processes" outcome."""

    def test_row_missing_pipe_separator_raises_process_enumeration_error(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        def _malformed(command, **_kwargs):
            return subprocess.CompletedProcess(
                command, 0, stdout="this is not a valid row at all\n", stderr=""
            )

        monkeypatch.setattr(process.subprocess, "run", _malformed)
        lister = _REAL_POWERSHELL_PROCESS_LISTER()

        with pytest.raises(ProcessEnumerationError):
            lister.list_processes("terminal64.exe")

    def test_row_with_empty_executable_path_is_surfaced_not_dropped(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """C1 fix (apply `phase-2-concurrency-hardening`, CONFIRMED
        HIGH): an empty `ExecutablePath` is normal WMI behavior for a
        path-less row (different user/elevated/exiting) — R2-F6 used to
        DROP it entirely at this layer, which also made it invisible
        when it was actually reporting OUR OWN tracked spawn (the C1
        double-spawn fail-open). It is now SURFACED as `(pid, "")` —
        classification happens one layer up, in
        `_preflight_refuse_if_already_running`, which alone knows the
        specific target being launched."""

        def _empty_path_row(command, **_kwargs):
            return subprocess.CompletedProcess(command, 0, stdout="4242|\n", stderr="")

        monkeypatch.setattr(process.subprocess, "run", _empty_path_row)
        lister = _REAL_POWERSHELL_PROCESS_LISTER()

        assert lister.list_processes("terminal64.exe") == [(4242, "")]

    def test_empty_executable_path_row_included_among_well_formed_rows(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A path-less row is now surfaced alongside a well-formed one,
        without poisoning the rest of the result (C1 fix)."""

        def _mixed(command, **_kwargs):
            return subprocess.CompletedProcess(
                command,
                0,
                stdout="4242|\n7777|C:/MT5/Research-02/terminal64.exe\n",
                stderr="",
            )

        monkeypatch.setattr(process.subprocess, "run", _mixed)
        lister = _REAL_POWERSHELL_PROCESS_LISTER()

        assert lister.list_processes("terminal64.exe") == [
            (4242, ""),
            (7777, "C:/MT5/Research-02/terminal64.exe"),
        ]

    def test_row_with_non_integer_pid_raises_process_enumeration_error(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        def _malformed(command, **_kwargs):
            return subprocess.CompletedProcess(
                command, 0, stdout="not-a-pid|C:/MT5/Research-01/terminal64.exe\n", stderr=""
            )

        monkeypatch.setattr(process.subprocess, "run", _malformed)
        lister = _REAL_POWERSHELL_PROCESS_LISTER()

        with pytest.raises(ProcessEnumerationError):
            lister.list_processes("terminal64.exe")

    def test_one_malformed_row_among_well_formed_ones_still_fails_closed(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A single unparseable row must poison the whole result — a
        partial parse that silently drops just the bad row would still
        under-report what is genuinely running."""

        def _mixed(command, **_kwargs):
            return subprocess.CompletedProcess(
                command,
                0,
                stdout="4242|C:/MT5/Research-01/terminal64.exe\nmalformed-row-no-pipe\n",
                stderr="",
            )

        monkeypatch.setattr(process.subprocess, "run", _mixed)
        lister = _REAL_POWERSHELL_PROCESS_LISTER()

        with pytest.raises(ProcessEnumerationError):
            lister.list_processes("terminal64.exe")

    def test_genuinely_empty_stdout_returns_empty_list_not_an_error(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The legitimate "nothing running" outcome — a truly empty
        query result — must still return `[]`, never raise."""

        def _empty(command, **_kwargs):
            return subprocess.CompletedProcess(command, 0, stdout="", stderr="")

        monkeypatch.setattr(process.subprocess, "run", _empty)
        lister = _REAL_POWERSHELL_PROCESS_LISTER()

        assert lister.list_processes("terminal64.exe") == []

    def test_blank_lines_alone_return_empty_list_not_an_error(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Whitespace-only output (e.g. the query's own trailing
        newline(s)) is not a row at all — still a legitimate empty
        result, not a parse failure."""

        def _blank(command, **_kwargs):
            return subprocess.CompletedProcess(command, 0, stdout="\n\n  \n", stderr="")

        monkeypatch.setattr(process.subprocess, "run", _blank)
        lister = _REAL_POWERSHELL_PROCESS_LISTER()

        assert lister.list_processes("terminal64.exe") == []

    def test_well_formed_rows_still_parse_unchanged(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        def _well_formed(command, **_kwargs):
            return subprocess.CompletedProcess(
                command,
                0,
                stdout=(
                    "4242|C:/MT5/Research-01/terminal64.exe\n"
                    "7777|C:/MT5/Research-02/terminal64.exe\n"
                ),
                stderr="",
            )

        monkeypatch.setattr(process.subprocess, "run", _well_formed)
        lister = _REAL_POWERSHELL_PROCESS_LISTER()

        result = lister.list_processes("terminal64.exe")

        assert result == [
            (4242, "C:/MT5/Research-01/terminal64.exe"),
            (7777, "C:/MT5/Research-02/terminal64.exe"),
        ]

    def test_unrelated_null_path_terminal64_row_does_not_block_launch(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Regression test (R2-F6): an UNRELATED `terminal64.exe`
        install sharing the same bare image name but reporting a NULL/
        empty `ExecutablePath` (different user, elevated, or exiting
        mid-scan) must never hard-block `launch()` against OUR OWN,
        genuinely clear target — this is the exact cross-install
        scenario the over-broad F6 `raise` regressed on: pre-F6 it was
        `continue`d with zero effect, and the preflight only ever
        matches conflicts by realpath-casefolded PATH (see
        `_preflight_refuse_if_already_running`), so a path-less row can
        never be attributed to our target in the first place."""
        _identity_realpath(monkeypatch)
        approved = _approved()

        def _null_path_row(command, **_kwargs):
            return subprocess.CompletedProcess(command, 0, stdout="9999|\n", stderr="")

        monkeypatch.setattr(process.subprocess, "run", _null_path_row)
        fake_runner = FakeRunner(
            process.ProcessResult(exit_code=0, stdout="ok", stderr="", timed_out=False)
        )

        result = process.launch(
            approved,
            runner=fake_runner,
            timeout=5,
            cwd=tmp_path,
            research_prefix=_RESEARCH_PREFIX,
            process_lister=_REAL_POWERSHELL_PROCESS_LISTER(),
        )

        assert result.exit_code == 0
        assert len(fake_runner.calls) == 1


class TestImageNameValidationRejectsInjectionAttempts:
    """MANDATORY RED test (phase-4c review backlog, CONFIRMED-SEVERE
    fix #4): `image_name` was interpolated directly into the
    PowerShell `-Command` string with NO validation — a hostile
    registry/executable-path filename containing a quote/`$`/backtick
    could inject PowerShell, the ONE runtime path that could have
    defeated the never-kill terminal-isolation invariant. Every such
    value must be rejected with a typed error BEFORE it is ever
    interpolated — `subprocess.run` must never even be called."""

    @pytest.mark.parametrize(
        "hostile_image_name",
        [
            "evil.exe'; Remove-Item C:\\ -Recurse -Force #",
            'evil"; Stop-Process -Name terminal64 #',
            "evil$($env:COMPUTERNAME).exe",
            "evil`whoami`.exe",
            "../terminal64.exe",
            "sub/dir/terminal64.exe",
            "sub\\dir\\terminal64.exe",
        ],
    )
    def test_hostile_image_name_rejected_before_subprocess_run(
        self, hostile_image_name: str, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        calls: list[object] = []
        monkeypatch.setattr(process.subprocess, "run", lambda *a, **k: calls.append((a, k)))
        lister = _REAL_POWERSHELL_PROCESS_LISTER()

        with pytest.raises(ProcessEnumerationError):
            lister.list_processes(hostile_image_name)

        assert calls == [], "a hostile image_name must never reach subprocess.run"

    def test_plain_image_names_are_accepted(self) -> None:
        # Validation alone — never actually enumerates — just proves
        # legitimate plain filenames still pass.
        process._validate_image_name("terminal64.exe")
        process._validate_image_name("metaeditor64.exe")
        process._validate_image_name("python.exe")

    def test_trailing_newline_is_rejected(self) -> None:
        """MANDATORY RED test (phase-4c softening-pass fix, item D): a
        trailing `$` anchor (used with `re.match`) still permits
        exactly one trailing `\\n` before the match position — so
        `"terminal64.exe\\n"` previously passed validation. Switched to
        `fullmatch()`, which requires the entire string to be
        consumed."""
        with pytest.raises(ProcessEnumerationError):
            process._validate_image_name("terminal64.exe\n")


class TestWaitForOwnPidAccountsForListerCallDuration:
    """MANDATORY RED test (phase-4c review backlog, CONFIRMED-SEVERE
    fix #2, second bullet): `_wait_for_own_pid_to_free` must be bounded
    in GENUINE wall-clock time — a slow `lister.list_processes()` call
    itself (e.g. a real enumeration taking several seconds) must count
    toward `OWN_TERMINAL_WAIT_BOUND_SECONDS`, not just an
    assumed-instant `OWN_TERMINAL_WAIT_POLL_SECONDS` constant per
    iteration regardless of how long the call actually took."""

    def test_slow_enumeration_calls_count_toward_the_wait_bound(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        clock = _patch_fake_clock(monkeypatch)

        class _SlowLister:
            def __init__(self) -> None:
                self.calls = 0

            def list_processes(self, image_name: str) -> list[tuple[int, str]]:
                self.calls += 1
                # Each enumeration call itself "takes" 20s of wall-clock
                # time — a genuinely slow real PowerShell call, well
                # under its own `PROCESS_ENUMERATION_TIMEOUT_SECONDS`
                # bound but still substantial.
                clock.now += 20.0
                return [(4242, "x")]

        slow_lister = _SlowLister()

        result = process._wait_for_own_pid_to_free(
            4242, lister=slow_lister, image_name="terminal64.exe"
        )

        assert result is False
        # With `OWN_TERMINAL_WAIT_BOUND_SECONDS` == 30 and each call
        # consuming 20s of real wall-clock time (plus the 1s poll
        # sleep), only 1-2 calls can ever fit inside the bound once the
        # call's own duration is genuinely accounted for — a bug that
        # ignored call duration would have allowed up to 30 calls
        # (bound / poll-interval), regardless of how slow each one was.
        assert slow_lister.calls <= 2


class TestSpawnedPidsRegistryIsPrunedOnExit:
    """MANDATORY RED test (phase-4c review backlog, WARNING fix #5):
    `_SPAWNED_PIDS` was append-only for the lifetime of the Python
    process — a PID that has since exited stayed recorded as "ours"
    forever, so if the OS later reused that exact PID for an unrelated
    FOREIGN process, the preflight would misclassify it as our own
    prior spawn. `SubprocessRunner.run()` must prune its own PID out of
    the registry once the process it spawned has genuinely exited."""

    def test_pid_is_unregistered_after_process_exits_normally(self, tmp_path: Path) -> None:
        runner = process.SubprocessRunner()
        command = [sys.executable, "-c", "print('done')"]

        runner.run(command, cwd=tmp_path, timeout=10)

        tracked = process._SPAWNED_PIDS.get(process._casefold_normalized_path(command[0]), set())
        assert tracked == set(), f"PID should have been pruned after exit, still tracked: {tracked}"

    def test_pid_is_unregistered_after_timeout_kill(self, tmp_path: Path) -> None:
        runner = process.SubprocessRunner()
        command = [sys.executable, "-c", "import time; time.sleep(120)"]

        result = runner.run(command, cwd=tmp_path, timeout=0.5)

        assert result.timed_out is True
        tracked = process._SPAWNED_PIDS.get(process._casefold_normalized_path(command[0]), set())
        assert tracked == set(), (
            f"PID should have been pruned after timeout-kill, still tracked: {tracked}"
        )

    def test_stale_unregistered_pid_is_treated_as_foreign_not_own(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Directly exercises the preflight-level consequence of
        pruning: a PID this system spawned and tracked, but that has
        SINCE exited (simulated here via the same
        `_unregister_spawned_pid` `SubprocessRunner.run()` itself
        calls), must be classified as FOREIGN — not our own — if the OS
        later reuses that PID for an unrelated process."""
        _identity_realpath(monkeypatch)
        approved = _approved()
        process._register_spawned_pid(approved.path, 4242)
        process._unregister_spawned_pid(approved.path, 4242)  # simulates the process exiting
        reused_pid_lister = _FakeProcessLister(processes=[(4242, approved.path)])
        fake_runner = FakeRunner(
            process.ProcessResult(exit_code=0, stdout="", stderr="", timed_out=False)
        )
        kill_spy_calls: list[int] = []
        monkeypatch.setattr(process, "kill_tree", lambda pid: kill_spy_calls.append(pid))

        with pytest.raises(ForeignTerminalRunningError):
            process.launch(
                approved,
                runner=fake_runner,
                timeout=5,
                cwd=tmp_path,
                research_prefix=_RESEARCH_PREFIX,
                process_lister=reused_pid_lister,
            )

        assert kill_spy_calls == [], "a reused/foreign PID must never be killed either"
        assert fake_runner.calls == []


class TestReadUtf16LeLog:
    """`read_utf16le_log()` is exported for later PRs (EA compilation,
    backtest) — MT5 always writes logs/`.ini`/`.set` files as
    UTF-16LE, never UTF-8 (design's "Encodings" decision). Exercised
    directly here against a fixture file since no real MetaEditor/
    tester log exists yet in this PR2 slice."""

    def test_decodes_utf16le_content(self, tmp_path: Path) -> None:
        log_path = tmp_path / "compile.log"
        log_path.write_text("0 errors, 0 warnings\n", encoding="utf-16-le")

        content = process.read_utf16le_log(log_path)

        assert content == "0 errors, 0 warnings\n"

    def test_utf8_content_does_not_round_trip_as_utf16le(self, tmp_path: Path) -> None:
        """Documents WHY the encoding matters: reading a UTF-16LE file
        as anything else (or vice versa) produces garbage/mojibake,
        not a clean error — this is exactly the MT5 hard requirement
        `read_utf16le_log` exists to honor consistently."""
        log_path = tmp_path / "compile.log"
        log_path.write_text("0 errors, 0 warnings\n", encoding="utf-8")

        content = process.read_utf16le_log(log_path)

        assert content != "0 errors, 0 warnings\n"


class TestPerTargetLockBasics:
    """GROUP 1 redesign (apply `phase-2-concurrency-hardening`, C2 fix):
    the single module-wide `_LAUNCH_LOCK` (fix `phase-2-tester-hardening`,
    F8/R2-F8) is replaced by a PER-TARGET lock registry
    (`process._lock_for_target()`), closing a CONFIRMED double-spawn
    TOCTOU (Judgment Day round 2, both judges corroborated, one HIGH)."""

    def test_lock_for_target_returns_a_real_reentrant_lock(self) -> None:
        """R2-2 (apply `phase-2-concurrency-hardening`, round 2): per-
        target locks are `RLock`s (reentrant), not a plain `Lock` — see
        `process._lock_for_target()`'s own docstring for the latent
        same-thread deadlock this closes."""
        lock = process._lock_for_target("C:/MT5/Research-01/terminal64.exe")
        assert isinstance(lock, type(threading.RLock()))
        # Genuinely reentrant: the SAME thread can acquire it twice
        # without blocking, unlike a plain `threading.Lock`.
        acquired_outer = lock.acquire(blocking=False)
        try:
            assert acquired_outer
            acquired_inner = lock.acquire(blocking=False)
            assert acquired_inner, "same-thread re-acquire must not block/fail on an RLock"
            lock.release()
        finally:
            if acquired_outer:
                lock.release()

    def test_lock_for_target_is_stable_per_target(self) -> None:
        lock_a = process._lock_for_target("C:/MT5/Research-01/terminal64.exe")
        # Same path, different case/slash style — same normalized
        # target, must be the SAME lock object (matches
        # `_casefold_normalized_path`'s own equality semantics used
        # everywhere else in this module).
        lock_a_again = process._lock_for_target("c:\\mt5\\research-01\\terminal64.exe")
        assert lock_a is lock_a_again

    def test_lock_for_target_is_distinct_across_targets(self) -> None:
        lock_a = process._lock_for_target("C:/MT5/Research-01/terminal64.exe")
        lock_b = process._lock_for_target("C:/MT5/Research-02/terminal64.exe")
        assert lock_a is not lock_b


class TestLaunchHoldsPerTargetLockAcrossPreflightAndWait:
    """C2 fix: `launch()` now holds ONE target's lock, unbroken, across
    preflight-classify AND the bounded own-pid wait (a deliberate
    REVERSAL of the old R2-F8 design, which released the lock before
    the wait specifically to avoid serializing OTHER targets — no
    longer a concern now that locking is per-target, not global)."""

    def test_launch_holds_the_target_lock_across_the_preflight_check(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """R2-2 (apply `phase-2-concurrency-hardening`, round 2):
        per-target locks are now `RLock`s (reentrant), so a SAME-thread
        `acquire(blocking=False)` probe (this test's original
        technique) no longer proves anything — the same thread that
        already holds an `RLock` can always re-acquire it immediately.
        Proven instead via a genuinely DIFFERENT thread attempting the
        non-blocking acquire while `launch()` (on its own worker
        thread) is blocked inside the preflight callback — cross-thread
        mutual exclusion is exactly what `RLock` still guarantees,
        unaffected by the same-thread reentrancy change (mirrors
        `test_target_lock_is_held_during_the_bounded_own_pid_wait`
        below)."""
        _identity_realpath(monkeypatch)
        approved = _approved()

        entered_preflight = threading.Event()
        release_preflight = threading.Event()

        class _BlockingDuringPreflightLister:
            def list_processes(self, image_name: str) -> list[tuple[int, str]]:
                entered_preflight.set()
                assert release_preflight.wait(timeout=5), "test deadlocked"
                return []

        fake_runner = FakeRunner(
            process.ProcessResult(exit_code=0, stdout="", stderr="", timed_out=False)
        )
        results: dict[str, process.ProcessResult] = {}

        def _worker() -> None:
            results["result"] = process.launch(
                approved,
                runner=fake_runner,
                cwd=tmp_path,
                timeout=5,
                research_prefix=_RESEARCH_PREFIX,
                process_lister=_BlockingDuringPreflightLister(),
            )

        thread = threading.Thread(target=_worker)
        thread.start()

        assert entered_preflight.wait(timeout=5), "worker never reached the preflight check"

        target_lock = process._lock_for_target(approved.path)
        acquired = target_lock.acquire(blocking=False)
        try:
            assert not acquired, (
                "the per-target lock was acquirable from another thread while "
                "launch() was blocked inside the preflight check -- it must be "
                "held, unbroken, across preflight-classify."
            )
        finally:
            if acquired:
                target_lock.release()

        release_preflight.set()
        thread.join(timeout=5)
        assert not thread.is_alive(), "worker thread never completed"
        assert results["result"].exit_code == 0

    def test_target_lock_is_held_during_the_bounded_own_pid_wait(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """MANDATORY regression test for the C2 redesign — the exact
        INVERSE of the old R2-F8 assertion: the per-target lock MUST
        now be held (NOT acquirable non-blocking from another thread)
        while `launch()` is blocked inside the bounded own-pid wait,
        proving preflight+wait+spawn really is one unbroken critical
        section. Uses real `threading.Event`s for deterministic
        synchronization — no sleep-polling — and a faked clock so the
        wait's own internal bookkeeping never actually waits real
        wall-clock time; only the lister callback itself blocks."""
        _identity_realpath(monkeypatch)
        _patch_fake_clock(monkeypatch)
        approved = _approved()
        process._register_spawned_pid(approved.path, 6161)

        entered_wait_poll = threading.Event()
        release_wait_poll = threading.Event()
        call_count = {"n": 0}

        class _BlockingDuringWaitLister:
            def list_processes(self, image_name: str) -> list[tuple[int, str]]:
                call_count["n"] += 1
                if call_count["n"] == 1:
                    # The FAST enumerate-and-classify preflight check —
                    # still under the per-target lock at this point.
                    return [(6161, approved.path)]
                # Every subsequent call comes from
                # `_wait_for_own_pid_to_free`'s bounded poll, which now
                # ALSO runs under the per-target lock (C2 redesign).
                entered_wait_poll.set()
                assert release_wait_poll.wait(timeout=5), "test deadlocked"
                return []

        fake_runner = FakeRunner(
            process.ProcessResult(exit_code=0, stdout="", stderr="", timed_out=False)
        )
        results: dict[str, process.ProcessResult] = {}

        def _worker() -> None:
            results["result"] = process.launch(
                approved,
                runner=fake_runner,
                timeout=5,
                cwd=tmp_path,
                research_prefix=_RESEARCH_PREFIX,
                process_lister=_BlockingDuringWaitLister(),
            )

        thread = threading.Thread(target=_worker)
        thread.start()

        assert entered_wait_poll.wait(timeout=5), "worker never reached the own-pid wait"

        target_lock = process._lock_for_target(approved.path)
        acquired = target_lock.acquire(blocking=False)
        try:
            assert not acquired, (
                "the per-target lock was acquirable from another thread "
                "while the worker was blocked inside the bounded own-pid "
                "wait -- the GROUP 1 redesign requires holding it across "
                "preflight+wait+spawn as ONE critical section (C2 fix)."
            )
        finally:
            if acquired:
                target_lock.release()

        release_wait_poll.set()
        thread.join(timeout=5)
        assert not thread.is_alive(), "worker thread never completed"
        assert results["result"].exit_code == 0


class TestConcurrentLaunchSameTargetIsSerializedAtMostOneSpawn:
    """C2 fix MANDATORY test — the property the old suite never
    actually asserted: two concurrent `launch()` calls against the SAME
    target can never both be mid-spawn at once. Proven deterministically
    (real `threading.Event`s, no sleep-polling) by having the FIRST
    call's injected runner block until released, and showing the SECOND
    call's own runner is never even invoked until the first completes
    and releases the target lock."""

    def test_second_launch_blocks_until_first_completes_same_target(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _identity_realpath(monkeypatch)
        approved = _approved()

        first_spawn_started = threading.Event()
        release_first_spawn = threading.Event()
        first_calls: list[int] = []

        class _BlockingRunner:
            def run(self, command, *, cwd: Path, timeout: float) -> process.ProcessResult:
                first_calls.append(1)
                first_spawn_started.set()
                assert release_first_spawn.wait(timeout=5), "test deadlocked"
                return process.ProcessResult(exit_code=0, stdout="", stderr="", timed_out=False)

        results: dict[str, process.ProcessResult] = {}

        def _worker_first() -> None:
            results["first"] = process.launch(
                approved,
                runner=_BlockingRunner(),
                timeout=5,
                cwd=tmp_path / "first",
                research_prefix=_RESEARCH_PREFIX,
            )

        thread_first = threading.Thread(target=_worker_first)
        thread_first.start()
        assert first_spawn_started.wait(timeout=5), "first launch never reached spawn"

        second_runner = FakeRunner(
            process.ProcessResult(exit_code=0, stdout="", stderr="", timed_out=False)
        )
        second_finished = threading.Event()

        def _worker_second() -> None:
            results["second"] = process.launch(
                approved,
                runner=second_runner,
                timeout=5,
                cwd=tmp_path / "second",
                research_prefix=_RESEARCH_PREFIX,
            )
            second_finished.set()

        thread_second = threading.Thread(target=_worker_second)
        thread_second.start()

        # The SAME-target second launch must NOT have reached its own
        # spawn while the first is still mid-critical-section — this is
        # the C2 property itself: at most one spawn in flight per target.
        assert not second_finished.wait(timeout=0.5), (
            "a second launch() against the SAME target reached its own "
            "runner.run() while a first launch() to that same target was "
            "still mid-spawn — the per-target lock did not serialize them "
            "(C2 double-spawn TOCTOU)."
        )
        assert second_runner.calls == []

        release_first_spawn.set()
        thread_first.join(timeout=5)
        thread_second.join(timeout=5)

        assert first_calls == [1]
        assert len(second_runner.calls) == 1
        assert results["first"].exit_code == 0
        assert results["second"].exit_code == 0


class TestConcurrentLaunchDifferentTargetsDoNotSerialize:
    """C2 fix MANDATORY test — proves the redesign is genuinely
    PER-TARGET, not a reintroduction of the old global lock under a new
    name: a launch() call against a DIFFERENT target completes normally
    WHILE a first launch() call (to an unrelated target) is still
    blocked mid-spawn."""

    def test_different_targets_proceed_independently(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _identity_realpath(monkeypatch)
        approved_a = _approved(
            terminal_id="research_01", path="C:/MT5/Research-01/terminal64.exe"
        )
        approved_b = _approved(
            terminal_id="research_02", path="C:/MT5/Research-02/terminal64.exe"
        )

        a_spawn_started = threading.Event()
        release_a_spawn = threading.Event()

        class _BlockingRunner:
            def run(self, command, *, cwd: Path, timeout: float) -> process.ProcessResult:
                a_spawn_started.set()
                assert release_a_spawn.wait(timeout=5), "test deadlocked"
                return process.ProcessResult(exit_code=0, stdout="", stderr="", timed_out=False)

        results: dict[str, process.ProcessResult] = {}

        def _worker_a() -> None:
            results["a"] = process.launch(
                approved_a,
                runner=_BlockingRunner(),
                timeout=5,
                cwd=tmp_path / "a",
                research_prefix=_RESEARCH_PREFIX,
            )

        thread_a = threading.Thread(target=_worker_a)
        thread_a.start()
        assert a_spawn_started.wait(timeout=5), "target A launch never reached spawn"

        # A DIFFERENT target must complete normally, on the MAIN
        # thread, WHILE target A's launch() is still blocked mid-spawn.
        fake_runner_b = FakeRunner(
            process.ProcessResult(exit_code=0, stdout="ok", stderr="", timed_out=False)
        )
        results["b"] = process.launch(
            approved_b,
            runner=fake_runner_b,
            timeout=5,
            cwd=tmp_path / "b",
            research_prefix=_RESEARCH_PREFIX,
        )

        assert results["b"].exit_code == 0
        assert len(fake_runner_b.calls) == 1

        release_a_spawn.set()
        thread_a.join(timeout=5)
        assert results["a"].exit_code == 0


class TestNullPathRowPidFallbackClassification:
    """C1 fix (apply `phase-2-concurrency-hardening`, CONFIRMED HIGH,
    Judgment Day round 2): a null/empty-`ExecutablePath` row is no
    longer unconditionally skipped by the preflight — its PID is first
    checked against `_SPAWNED_PIDS` for THIS specific target."""

    def test_null_path_row_matching_own_tracked_pid_is_classified_as_own(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _identity_realpath(monkeypatch)
        _patch_fake_clock(monkeypatch)
        approved = _approved()
        process._register_spawned_pid(approved.path, 8181)
        null_path_own_lister = _FakeProcessLister(processes=[(8181, "")])
        fake_runner = FakeRunner(
            process.ProcessResult(exit_code=0, stdout="", stderr="", timed_out=False)
        )

        with pytest.raises(ProcessLaunchError, match="8181") as exc_info:
            process.launch(
                approved,
                runner=fake_runner,
                timeout=5,
                cwd=tmp_path,
                research_prefix=_RESEARCH_PREFIX,
                process_lister=null_path_own_lister,
            )

        # Own-tracked, not foreign — a plain `ProcessLaunchError`
        # (bounded-wait-then-refuse), never `ForeignTerminalRunningError`.
        assert not isinstance(exc_info.value, ForeignTerminalRunningError)
        assert fake_runner.calls == []
        # A genuine bounded WAIT occurred (multiple polls), proving the
        # null-path row was classified as OWN (waited on), not skipped
        # outright.
        assert null_path_own_lister.calls.count("terminal64.exe") > 1

    def test_null_path_row_with_untracked_pid_does_not_block_launch(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """An untracked, path-less row still cannot be attributed to
        our target — preserves the R2-F6 availability fix."""
        _identity_realpath(monkeypatch)
        approved = _approved()
        untracked_null_path_lister = _FakeProcessLister(processes=[(9999, "")])
        fake_runner = FakeRunner(
            process.ProcessResult(exit_code=0, stdout="ok", stderr="", timed_out=False)
        )

        result = process.launch(
            approved,
            runner=fake_runner,
            timeout=5,
            cwd=tmp_path,
            research_prefix=_RESEARCH_PREFIX,
            process_lister=untracked_null_path_lister,
        )

        assert result.exit_code == 0
        assert len(fake_runner.calls) == 1


class TestUnregisterRunsUnderPerTargetLock:
    """C3 fix (apply `phase-2-concurrency-hardening`): `_unregister_spawned_pid`
    previously mutated `_SPAWNED_PIDS` completely unlocked. It now
    acquires `real_executable`'s per-target lock itself, briefly, around
    the mutation — proven here by having a SECOND thread call it while
    the SAME lock is externally held on the main thread, and showing it
    genuinely blocks until released (the same deterministic
    externally-held-lock pattern used elsewhere in this module)."""

    def test_unregister_blocks_while_target_lock_externally_held(self) -> None:
        exe_path = "C:/MT5/Research-01/terminal64.exe"
        process._register_spawned_pid(exe_path, 5252)
        target_lock = process._lock_for_target(exe_path)

        unregister_started = threading.Event()
        unregister_finished = threading.Event()

        def _worker() -> None:
            unregister_started.set()
            process._unregister_spawned_pid(exe_path, 5252)
            unregister_finished.set()

        target_lock.acquire()
        try:
            thread = threading.Thread(target=_worker)
            thread.start()
            assert unregister_started.wait(timeout=5), "worker thread never started"
            assert not unregister_finished.wait(timeout=0.5), (
                "_unregister_spawned_pid mutated _SPAWNED_PIDS while the "
                "target's per-target lock was externally held -- the C3 "
                "fix requires it to acquire that SAME lock first."
            )
        finally:
            target_lock.release()

        thread.join(timeout=5)
        assert unregister_finished.is_set()
        tracked = process._SPAWNED_PIDS.get(process._casefold_normalized_path(exe_path), set())
        assert 5252 not in tracked


class TestFullLaunchRunUnregisterCycleCompletesWithoutDeadlock:
    """No-deadlock guard for the GROUP 1 redesign: a full `launch()` ->
    (production `SubprocessRunner`, real spawn) -> unregister cycle
    completes cleanly, the target lock is genuinely released afterward
    (immediately re-acquirable — proving no leaked hold and no
    same-thread double-acquire), and the PID registry is pruned back to
    empty."""

    def test_default_runner_full_cycle_completes(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(process.os.path, "realpath", lambda path, **_kwargs: sys.executable)
        # `real_executable` is monkeypatched to `sys.executable` above (a
        # real, spawnable interpreter, unlike the fake `Research-01` test
        # path), so the token itself is approved against the boundary
        # that covers it -- see `_approved_for_this_interpreter()`.
        approved = _approved_for_this_interpreter()

        result = process.launch(
            approved,
            args=["-c", "print('ok')"],
            cwd=tmp_path,
            timeout=10,
            research_prefix=approved.research_prefix,
            portable=False,
        )

        assert result.exit_code == 0
        assert "ok" in result.stdout

        target_lock = process._lock_for_target(sys.executable)
        acquired = target_lock.acquire(blocking=False)
        assert acquired, "the per-target lock leaked held after launch() returned"
        target_lock.release()

        tracked_key = process._casefold_normalized_path(sys.executable)
        tracked = process._SPAWNED_PIDS.get(tracked_key, set())
        assert tracked == set()


class TestLaunchWithInjectedRealSubprocessRunnerNeverDeadlocks:
    """R2-2 (apply `phase-2-concurrency-hardening`, round 2 — A-2
    CONFIRMED latent deadlock fix): a caller that injects a REAL
    `SubprocessRunner()` directly into `launch()` (as opposed to a test
    double, or `launch()`'s own internal default which uses the
    `on_spawned`-callback release path) takes the `runner is not None`
    branch, which holds `target_lock` across `runner.run()`'s ENTIRE
    call — including `run()`'s own `finally`-block
    `_unregister_spawned_pid()` call, which re-acquires that SAME
    per-target lock on the SAME thread. Under round 1's plain
    `threading.Lock` this was an immediate same-thread deadlock (and a
    permanently leaked lock for that target); this test proves the
    full cycle now completes cleanly under the R2-2 `RLock` fix, the
    lock is genuinely released afterward, and the PID registry is
    pruned back to empty — exactly like the sibling
    `TestFullLaunchRunUnregisterCycleCompletesWithoutDeadlock` test
    above, but with a REAL `SubprocessRunner()` instance explicitly
    passed as `runner=`, the specific path that redesign's own tests
    never covered."""

    def test_injected_real_subprocess_runner_completes_without_deadlock(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(process.os.path, "realpath", lambda path, **_kwargs: sys.executable)
        approved = _approved_for_this_interpreter()

        # A bare, real `SubprocessRunner()` -- not a test double --
        # explicitly injected via `runner=`, exercising the
        # `if runner is not None:` branch in `launch()` (no
        # `on_spawned` hook wired in), the exact path the A-2 finding
        # traced the latent deadlock to.
        real_runner = process.SubprocessRunner()

        def _run_with_timeout() -> process.ProcessResult:
            return process.launch(
                approved,
                runner=real_runner,
                args=["-c", "print('ok')"],
                cwd=tmp_path,
                timeout=10,
                research_prefix=approved.research_prefix,
                portable=False,
            )

        results: dict[str, process.ProcessResult] = {}
        exceptions: list[BaseException] = []

        def _worker() -> None:
            try:
                results["result"] = _run_with_timeout()
            except BaseException as exc:  # noqa: BLE001 — surfaced on the main thread below
                exceptions.append(exc)

        # Run on a background thread with a bounded `join()` so a
        # genuine deadlock FAILS this test (timeout) rather than
        # hanging the whole suite forever.
        thread = threading.Thread(target=_worker)
        thread.start()
        thread.join(timeout=15)

        assert not thread.is_alive(), (
            "launch() with an injected real SubprocessRunner() never returned -- "
            "the per-target lock deadlocked (R2-2 A-2 regression)."
        )
        assert exceptions == [], f"launch() raised unexpectedly: {exceptions!r}"
        assert results["result"].exit_code == 0
        assert "ok" in results["result"].stdout

        # The lock is genuinely released afterward -- immediately
        # re-acquirable, proving no leaked hold.
        target_lock = process._lock_for_target(sys.executable)
        acquired = target_lock.acquire(blocking=False)
        assert acquired, "the per-target lock leaked held after launch() returned"
        target_lock.release()

        # And the PID registry is pruned back to empty -- proving
        # `_register_spawned_pid()`'s own new per-target locking (R2-2)
        # and `_unregister_spawned_pid()`'s pre-existing one (C3) both
        # ran successfully on this path, not just silently skipped.
        tracked_key = process._casefold_normalized_path(sys.executable)
        tracked = process._SPAWNED_PIDS.get(tracked_key, set())
        assert tracked == set()


class TestNonZeroExitIsItsOwnTypeNotAnEnvironmentFault:
    """A non-zero exit is one of TWO `ProcessLaunchError` conditions where
    the process actually RAN -- a timeout is the other -- so the fault may
    belong to whatever ran rather than to the environment. Both share the
    `ProcessRanError` base; everything else in this hierarchy means the
    process could not be run at all.

    (An earlier version of this docstring called the non-zero exit "the
    ONE" such condition. That was true only for the round that introduced
    it, before `ProcessTimeoutError` joined the same base.)

    `ProcessExitCodeError` gives the non-zero exit its own leaf so a
    caller can tell the two ran-anyway conditions apart when it wants to:
    they route identically at `rtb.tester.backtest.run_backtest()`, which
    maps both to the base `BacktestError` and keeps `BacktestLaunchError`
    for never-started faults only. What the tests below pin is the LEAF
    boundary: a non-zero exit gets `ProcessExitCodeError`, and a timeout
    does NOT."""

    def test_a_non_zero_exit_raises_the_exit_code_subtype(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _identity_realpath(monkeypatch)
        approved = _approved()
        fake_runner = FakeRunner(
            process.ProcessResult(exit_code=1, stdout="out", stderr="err", timed_out=False)
        )

        with pytest.raises(ProcessExitCodeError, match="exited with code 1"):
            process.launch(
                approved,
                runner=fake_runner,
                timeout=1,
                cwd=tmp_path,
                research_prefix=_RESEARCH_PREFIX,
            )

    def test_a_timeout_is_not_the_exit_code_subtype(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The discriminating half. A timeout means the process never
        completed, so it must stay an environment fault -- if it also
        raised the exit-code subtype, `run_backtest()` would stop
        narrowing genuine launch faults and the whole distinction would
        collapse."""
        _identity_realpath(monkeypatch)
        approved = _approved()
        fake_runner = FakeRunner(
            process.ProcessResult(exit_code=None, stdout="", stderr="", timed_out=True)
        )

        with pytest.raises(ProcessLaunchError) as caught:
            process.launch(
                approved,
                runner=fake_runner,
                timeout=1,
                cwd=tmp_path,
                research_prefix=_RESEARCH_PREFIX,
            )
        assert not isinstance(caught.value, ProcessExitCodeError)

    def test_the_subtype_stays_catchable_as_the_base_type(self) -> None:
        """What keeps this additive: every existing `except
        ProcessLaunchError` -- notably `compile_ea()`'s -- is unaffected."""
        assert issubclass(ProcessExitCodeError, ProcessLaunchError)


class TestOneResearchBoundaryPerToken:
    """Change `tester-single-research-boundary`, at the choke point.

    `launch()` re-verified the spawned executable's realpath against the
    caller's `research_prefix` PARAMETER while every write-containment
    check upstream read `approved.research_prefix`. Enforcing the match
    HERE is what makes it structural: a future caller that never goes
    through `run_backtest()`/`compile_ea()` cannot reintroduce the split,
    because this is the only function in the codebase permitted to spawn.
    """

    def test_a_mismatched_prefix_is_refused_before_the_spawn(self) -> None:
        approved = _approved()
        runner = FakeRunner(
            process.ProcessResult(exit_code=0, stdout="", stderr="", timed_out=False)
        )

        with pytest.raises(GuardRefusal, match="two disagreeing research boundaries"):
            process.launch(
                approved,
                runner=runner,
                cwd=Path("."),
                timeout=5,
                research_prefix="C:/",
            )

        assert runner.calls == []

    def test_a_separator_variant_of_the_same_boundary_still_launches(
        self, tmp_path: Path
    ) -> None:
        approved = _approved()
        runner = FakeRunner(
            process.ProcessResult(exit_code=0, stdout="", stderr="", timed_out=False)
        )

        result = process.launch(
            approved,
            runner=runner,
            cwd=tmp_path,
            timeout=5,
            research_prefix=_RESEARCH_PREFIX.replace("/", "\\"),
            process_lister=_FakeProcessLister(),
        )

        assert result.exit_code == 0
        assert len(runner.calls) == 1

class _FakeOwnedTerminal:
    def __init__(self, *, pid: int = 4242, verified: bool = True) -> None:
        self.metadata = SimpleNamespace(pid=pid)
        self.ownership_verified = verified
        self.calls: list[str] = []
        self.fail_communicate = False

    def resume(self) -> None:
        self.calls.append("resume")

    def poll_tree(self) -> None:
        self.calls.append("poll")

    def authenticates_pid(self, pid: int) -> bool:
        return pid in {self.metadata.pid, 4343}

    def wait_for_input_idle(self, pid: int, timeout_ms: int) -> bool:
        self.calls.append(f"input-idle:{pid}:{timeout_ms}")
        return True

    def request_termination(self) -> None:
        self.calls.append("terminate")

    def communicate_tree(self, **_kwargs):
        self.calls.append("communicate")
        if self.fail_communicate:
            raise RuntimeError("private provider detail")
        return 0, "", ""

    def close(self) -> None:
        self.calls.append("close")


def _owned_process_info(
    *, pid: int = 4242, parent_pid: int | None = None,
    executable: str | None = None, started: str = "2025-01-01T00:00:00Z",
    command: str = "terminal64.exe /portable",
) -> process.ProcessInfo:
    return process.ProcessInfo(
        pid=pid,
        parent_pid=parent_pid,
        executable_path=executable or _approved().path,
        command_line=command,
        started_at_utc=started,
    )


class TestOwnedTerminalProcess:
    def test_timeouts_are_structurally_distinct_and_cleanup_uses_named_constant(self) -> None:
        signature = inspect.signature(process.owned_terminal_process)
        assert signature.parameters["readiness_timeout"].default is inspect.Parameter.empty
        assert process.OWNED_TERMINAL_CLEANUP_TIMEOUT_SECONDS == 15.0
        assert (
            signature.parameters["cleanup_timeout"].default
            == process.OWNED_TERMINAL_CLEANUP_TIMEOUT_SECONDS
        )

        tree = ast.parse(inspect.getsource(process._read_owned_market_data))
        cleanup_timeouts = [
            keyword.value
            for call in ast.walk(tree)
            if isinstance(call, ast.Call)
            and isinstance(call.func, ast.Name)
            and call.func.id == "_close_owned_terminal_session"
            for keyword in call.keywords
            if keyword.arg == "timeout"
        ]
        assert len(cleanup_timeouts) == 2
        assert all(
            isinstance(timeout, ast.Name)
            and timeout.id == "OWNED_TERMINAL_CLEANUP_TIMEOUT_SECONDS"
            for timeout in cleanup_timeouts
        )

    def test_authenticated_no_hwnd_waits_for_process_input_idle(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        terminal = _owned_process_info()
        reparented = _owned_process_info(parent_pid=1)
        owned = _FakeOwnedTerminal()
        sleeps: list[float] = []
        inventories = iter(((terminal,), (reparented,), (reparented,)))

        leased = process.require_owned_terminal_ready(
            _approved().path,
            owned,
            timeout=1.0,
            inventory=lambda: next(inventories),
            sleep=sleeps.append,
        )

        assert leased == reparented
        assert sleeps == [0.1]
        assert any(call.startswith("input-idle:4242:") for call in owned.calls)

    def test_readiness_waits_for_delayed_input_idle(self) -> None:
        terminal = _owned_process_info()
        owned = _FakeOwnedTerminal()
        waits: list[tuple[int, int]] = []

        def delayed(pid: int, timeout_ms: int) -> bool:
            waits.append((pid, timeout_ms))
            return True

        owned.wait_for_input_idle = delayed  # type: ignore[method-assign]
        leased = process.require_owned_terminal_ready(
            _approved().path, owned, timeout=1.0,
            inventory=lambda: (terminal,), sleep=lambda _seconds: None,
        )
        assert leased == terminal
        assert len(waits) == 1 and waits[0][0] == terminal.pid

    def test_readiness_refuses_second_exact_path_identity(self) -> None:
        owned = _FakeOwnedTerminal()
        with pytest.raises(ProcessLaunchError, match="multiple identities"):
            process.require_owned_terminal_ready(
                _approved().path,
                owned,
                timeout=1.0,
                inventory=lambda: (
                    _owned_process_info(),
                    _owned_process_info(pid=4343),
                ),
            )

    def test_readiness_refuses_foreign_and_reused_identities(self) -> None:
        owned = _FakeOwnedTerminal()
        with pytest.raises(ProcessLaunchError, match="unauthenticated identity"):
            process.require_owned_terminal_ready(
                _approved().path,
                owned,
                timeout=1.0,
                inventory=lambda: (_owned_process_info(pid=9999),),
            )
        inventories = iter((
            (_owned_process_info(),),
            (_owned_process_info(started="2025-01-02T00:00:00Z"),),
        ))
        with pytest.raises(ProcessLaunchError, match="identity changed"):
            process.require_owned_terminal_ready(
                _approved().path,
                owned,
                timeout=1.0,
                inventory=lambda: next(inventories),
                sleep=lambda _seconds: None,
            )

    def test_readiness_requires_job_authority(self) -> None:
        with pytest.raises(ProcessLaunchError, match="authority is unavailable"):
            process.require_owned_terminal_ready(
                _approved().path,
                SimpleNamespace(metadata=SimpleNamespace(pid=4242)),
                timeout=1.0,
            )

    def test_readiness_timeout_still_cleans_only_owned_tree(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        owned = _FakeOwnedTerminal()

        class Launcher:
            def start(self, *_args, **_kwargs):
                return owned

        monkeypatch.setattr("rtb.owned_process.OwnedProcessLauncher", Launcher)
        monkeypatch.setattr(process, "list_terminal_processes", lambda: ())
        monkeypatch.setattr(process.time, "sleep", lambda _seconds: None)

        with pytest.raises(ProcessLaunchError, match="readiness timed out"):
            with process.owned_terminal_process(
                _approved(),
                process_lister=_FakeProcessLister(),
                readiness_timeout=0.001,
            ):
                pytest.fail("an unready terminal must never be yielded")

        assert owned.calls[-3:] == ["terminate", "communicate", "close"]

    def test_process_ready_timeout_still_cleans_only_owned_tree(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        owned = _FakeOwnedTerminal()
        owned.wait_for_input_idle = lambda _pid, _ms: False  # type: ignore[method-assign]

        class Launcher:
            def start(self, *_args, **_kwargs): return owned

        terminal = _owned_process_info()
        inventories = iter(((terminal,), (terminal,), (), (), ()))
        monkeypatch.setattr("rtb.owned_process.OwnedProcessLauncher", Launcher)
        monkeypatch.setattr(process, "list_terminal_processes", lambda: next(inventories))
        monkeypatch.setattr(process.time, "sleep", lambda _seconds: None)
        with pytest.raises(ProcessLaunchError, match="readiness timed out"):
            with process.owned_terminal_process(
                _approved(), process_lister=_FakeProcessLister(), readiness_timeout=1.0,
            ):
                pytest.fail("a process-ready timeout must never yield")
        assert owned.calls[-3:] == ["terminate", "communicate", "close"]

    def test_readiness_ignores_unrelated_terminal(self) -> None:
        exact = _owned_process_info()
        unrelated = _owned_process_info(
            pid=7777, executable="C:/MT5/Live/terminal64.exe"
        )
        owned = _FakeOwnedTerminal()
        leased = process.require_owned_terminal_ready(
            _approved().path,
            owned,
            timeout=1.0,
            inventory=lambda: (unrelated, exact),
            sleep=lambda _seconds: None,
        )
        assert leased.pid == 4242

    def test_cleanup_retries_until_owned_replacement_has_a_window(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        child = _owned_process_info(pid=4343, parent_pid=1)
        inventories = iter(((child,), (child,), (), ()))
        closes = iter((False, True))
        monkeypatch.setattr(process, "list_terminal_processes", lambda: next(inventories))
        monkeypatch.setattr(process.time, "sleep", lambda _seconds: None)
        monkeypatch.setattr(process, "_request_main_window_close", lambda _pid: next(closes))

        owned = _FakeOwnedTerminal()
        process._close_owned_terminal_session(
            _approved().path, root_pid=4242, timeout=1.0, owned=owned
        )

        assert owned.calls[-2:] == ["terminate", "communicate"]

    def test_cleanup_targets_only_the_spawned_pid(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        owned = _FakeOwnedTerminal()

        class Launcher:
            def start(self, *_args, **_kwargs):
                return owned

        terminal = _owned_process_info()
        inventories = iter(
            ((terminal,), (terminal,), (terminal,), (terminal,), (), (), ())
        )
        monkeypatch.setattr("rtb.owned_process.OwnedProcessLauncher", Launcher)
        monkeypatch.setattr(process, "list_terminal_processes", lambda: next(inventories))

        with process.owned_terminal_process(
            _approved(),
            process_lister=_FakeProcessLister(processes=[]),
            readiness_timeout=1.0,
        ) as lease:
            assert lease.pid == 4242
            lease.verify()

        assert owned.calls[:3] == ["resume", "poll", "poll"]
        assert owned.calls[-3:] == ["terminate", "communicate", "close"]

    def test_delayed_exit_uses_authenticated_tree_fallback(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        terminal = _owned_process_info()
        owned = _FakeOwnedTerminal()
        monkeypatch.setattr(
            process, "list_terminal_processes",
            lambda: () if "communicate" in owned.calls else (terminal,),
        )
        monkeypatch.setattr(process.time, "monotonic", iter((0.0, 0.0, 2.0)).__next__)
        monkeypatch.setattr(process.time, "sleep", lambda _seconds: None)
        monkeypatch.setattr(process, "_request_main_window_close", lambda _pid: True)

        process._close_owned_terminal_session(
            _approved().path, root_pid=4242, timeout=1.0, owned=owned
        )

        assert owned.calls[-2:] == ["terminate", "communicate"]

    def test_fallback_failure_is_sanitized_and_fail_closed(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        owned = _FakeOwnedTerminal()
        owned.fail_communicate = True
        monkeypatch.setattr(process, "list_terminal_processes", lambda: ())

        with pytest.raises(
            ProcessLaunchError, match="failed at authenticated tree fallback"
        ) as caught:
            process._close_owned_terminal_session(
                _approved().path, root_pid=4242, timeout=0.0, owned=owned
            )

        assert "private provider detail" not in str(caught.value)

    def test_foreign_same_path_is_ignored_without_pid_signal(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        owned = _FakeOwnedTerminal()
        foreign = _owned_process_info(pid=9999, parent_pid=4242)
        monkeypatch.setattr(process, "list_terminal_processes", lambda: (foreign,))

        monkeypatch.setattr(
            process, "_request_main_window_close",
            lambda _pid: pytest.fail("foreign terminal must never receive a close request"),
        )
        process._close_owned_terminal_session(
            _approved().path, root_pid=4242, timeout=1.0, owned=owned
        )
        assert owned.calls[-2:] == ["terminate", "communicate"]

    def test_reused_pid_identity_is_refused_without_fallback_signal(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        owned = _FakeOwnedTerminal()
        inventories = iter((
            (_owned_process_info(),),
            (_owned_process_info(started="2025-01-02T00:00:00Z"),),
        ))
        monkeypatch.setattr(process, "list_terminal_processes", lambda: next(inventories))
        monkeypatch.setattr(process.time, "sleep", lambda _seconds: None)
        monkeypatch.setattr(process, "_request_main_window_close", lambda _pid: False)

        with pytest.raises(ProcessLaunchError, match="reused process identity"):
            process._close_owned_terminal_session(
                _approved().path, root_pid=4242, timeout=1.0, owned=owned
            )

        assert "terminate" not in owned.calls

    def test_unrelated_executable_is_preserved(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        unrelated = _owned_process_info(
            pid=7777, executable="C:/MT5/Live/terminal64.exe"
        )
        owned = _FakeOwnedTerminal()
        monkeypatch.setattr(process, "list_terminal_processes", lambda: (unrelated,))

        process._close_owned_terminal_session(
            _approved().path, root_pid=4242, timeout=1.0, owned=owned
        )

        assert owned.calls[-2:] == ["terminate", "communicate"]

    def test_fails_if_exact_executable_absence_cannot_be_proven(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        terminal = _owned_process_info()
        owned = _FakeOwnedTerminal()
        inventories = iter(((), (terminal,)))
        monkeypatch.setattr(process, "list_terminal_processes", lambda: next(inventories))

        with pytest.raises(ProcessLaunchError, match="could not prove exact executable absence"):
            process._close_owned_terminal_session(
                _approved().path, root_pid=4242, timeout=1.0, owned=owned
            )

    def test_exact_path_incumbent_is_refused_without_signal(self) -> None:
        approved = _approved()
        with pytest.raises(ForeignTerminalRunningError):
            with process.owned_terminal_process(
                approved,
                process_lister=_FakeProcessLister(processes=[(9999, approved.path)]),
                readiness_timeout=1.0,
            ):
                pass


class TestProfessionalEvidenceKeyIsolation:
    """The evidence-signing authority must stop at the tester boundary."""

    def test_subprocess_runner_removes_only_the_authority_key(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        captured: dict[str, object] = {}

        class FakePopen:
            pid = 4343
            returncode = 0

            def __init__(self, *args, **kwargs):
                captured.update(kwargs)

            def communicate(self, *, timeout):
                return "", ""

        monkeypatch.setenv("RTB_PROFESSIONAL_EVIDENCE_KEY", "authority-secret")
        monkeypatch.setenv("RTB_TESTER_ENV_SENTINEL", "preserved")
        monkeypatch.setattr(process.subprocess, "Popen", FakePopen)

        result = process.SubprocessRunner().run(
            ["fake-terminal.exe"], cwd=tmp_path, timeout=1
        )

        assert result.exit_code == 0
        child_env = captured["env"]
        assert isinstance(child_env, dict)
        assert "RTB_PROFESSIONAL_EVIDENCE_KEY" not in child_env
        assert child_env["RTB_TESTER_ENV_SENTINEL"] == "preserved"

    def test_owned_terminal_removes_only_the_authority_key(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        captured: dict[str, object] = {}
        owned = _FakeOwnedTerminal(pid=4444)

        class Launcher:
            def start(self, _owner, _argv, *, environment=None):
                captured["env"] = environment
                return owned

        monkeypatch.setenv("RTB_PROFESSIONAL_EVIDENCE_KEY", "authority-secret")
        monkeypatch.setenv("RTB_TESTER_ENV_SENTINEL", "preserved")
        monkeypatch.setattr("rtb.owned_process.OwnedProcessLauncher", Launcher)
        terminal = _owned_process_info(pid=4444)
        inventories = iter(((terminal,), (terminal,), (terminal,), (), (), ()))
        monkeypatch.setattr(process, "list_terminal_processes", lambda: next(inventories))

        with process.owned_terminal_process(
            _approved(),
            process_lister=_FakeProcessLister(processes=[]),
            readiness_timeout=1.0,
        ):
            pass

        child_env = captured["env"]
        assert isinstance(child_env, dict)
        assert "RTB_PROFESSIONAL_EVIDENCE_KEY" not in child_env
        assert child_env["RTB_TESTER_ENV_SENTINEL"] == "preserved"


@pytest.mark.parametrize("phase", ["readiness", "lease"])
@pytest.mark.parametrize("foreign_first", [False, True])
def test_job_membership_selects_terminal_among_same_path_processes(phase, foreign_first):
    """Exercise native Job observation logic through the existing offline OS adapter."""
    from rtb.owned_process import JobMessage
    from tests.test_owned_process import Adapter, _owned

    adapter = Adapter(messages=[JobMessage("new", 1), JobMessage("new", 2)],
                      codes={"process": None})
    owned = _owned(adapter)
    terminal = _owned_process_info(pid=2)
    foreign = _owned_process_info(pid=3, parent_pid=1)
    inventory = (foreign, terminal) if foreign_first else (terminal, foreign)
    owned.resume()
    try:
        if phase == "readiness":
            assert process.require_owned_terminal_ready(
                terminal.executable_path, owned, timeout=1.0,
                inventory=lambda: inventory, sleep=lambda _seconds: None,
            ) == terminal
        else:
            process.require_owned_terminal_lease(
                terminal.executable_path, terminal, owned, inventory=lambda: inventory,
            )
        assert owned.authenticates_pid(2) and not owned.authenticates_pid(3)
        assert "open-3" not in adapter.events
    finally:
        owned.close()


@pytest.mark.parametrize("phase", ["readiness", "lease"])
@pytest.mark.parametrize("defect", ["foreign-only", "two-owned", "recycled-pid"])
def test_job_membership_selection_remains_fail_closed(phase, defect):
    from rtb.owned_process import JobMessage
    from tests.test_owned_process import Adapter, _owned

    messages = [JobMessage("new", 1), JobMessage("new", 2)]
    if defect == "two-owned":
        messages.append(JobMessage("new", 3))
    adapter = Adapter(messages=messages, codes={"process": None})
    owned = _owned(adapter)
    original = _owned_process_info(pid=2)
    foreign = _owned_process_info(pid=4)
    changed = _owned_process_info(pid=2, started="2025-01-02T00:00:00Z")
    observed = {
        "foreign-only": (foreign,),
        "two-owned": (original, _owned_process_info(pid=3), foreign),
        "recycled-pid": (changed, foreign),
    }[defect]
    snapshots = iter(((original, foreign), observed)) if defect == "recycled-pid" else None
    owned.resume()
    try:
        with pytest.raises(ProcessLaunchError):
            if phase == "readiness":
                process.require_owned_terminal_ready(
                    original.executable_path, owned, timeout=1.0,
                    inventory=lambda: next(snapshots) if snapshots is not None else observed,
                    sleep=lambda _seconds: None,
                )
            else:
                process.require_owned_terminal_lease(
                    original.executable_path, original, owned, inventory=lambda: observed,
                )
        assert "open-4" not in adapter.events
    finally:
        owned.close()


@pytest.mark.parametrize("foreign_first", [False, True])
def test_job_membership_cleanup_preserves_foreign_same_path(monkeypatch, foreign_first):
    owned = _FakeOwnedTerminal()
    terminal = _owned_process_info()
    foreign = _owned_process_info(pid=9999, parent_pid=4242)
    closed = []

    def inventory():
        if closed:
            return (foreign,)
        return (foreign, terminal) if foreign_first else (terminal, foreign)

    monkeypatch.setattr(process, "list_terminal_processes", inventory)
    monkeypatch.setattr(
        process, "_request_main_window_close", lambda pid: closed.append(pid) or True,
    )
    monkeypatch.setattr(process.time, "sleep", lambda _seconds: None)
    process._close_owned_terminal_session(
        terminal.executable_path, root_pid=4242, timeout=1.0, owned=owned,
    )
    assert closed == [terminal.pid]
    assert inventory() == (foreign,)
    assert owned.calls[-2:] == ["terminate", "communicate"]


@pytest.mark.parametrize("journal_mode", ("append", "replace"))
def test_owned_runner_after_same_name_agent_log_recreation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, journal_mode: str,
) -> None:
    """MetaTester can delete and recreate the same-name Agent log mid-run.

    Replace mode (hashed-only exploratory journals) seals the recreated file;
    append mode keeps refusing it as a truncation and seals nothing.
    """
    from rtb.owned_process import (
        OwnedProcessMetadata,
        seal_post_run_artifacts,
        snapshot_spawn_origin,
    )

    journal = tmp_path / "20261109.log"
    journal.write_bytes(b"earlier runs of the day\n" * 8)
    report = tmp_path / "report.htm"
    report.write_bytes(b"report")

    class Owned:
        def resume(self): pass

        def communicate_tree(self, **_kwargs):
            journal.unlink()
            journal.write_bytes(b"recreated\n")
            return 0, "", ""

        def close(self): pass

        def seal_artifacts(self, origin, **kwargs):
            return seal_post_run_artifacts(origin, owner_name="owner", **kwargs)

    class Launcher:
        def start_attested(self, *_args, **kwargs):
            return Owned(), snapshot_spawn_origin(
                owner_name="owner",
                metadata=OwnedProcessMetadata(1, "2026-11-09T00:00:00Z", "terminal64.exe", ""),
                terminal_data_dir=tmp_path, lease_sha256="b" * 64,
                journal_path=journal, report_path=report, journal_mode=kwargs["journal_mode"],
            )

    monkeypatch.setattr(
        "rtb.owned_process.owned_artifact_composite_sha256", lambda *_args: "a" * 64
    )
    runner = process.OwnedProcessRunner(
        owner_name="owner", terminal_data_dir=tmp_path, lease_sha256="b" * 64,
        journal_path=journal, report_path=report, launcher=Launcher(),
        journal_mode=journal_mode,
    )

    if journal_mode == "append":
        with pytest.raises(ValueError, match="owned journal was truncated"):
            runner.run(("terminal64.exe", "/portable"), cwd=tmp_path, timeout=1.0)
        assert runner.artifact_evidence is None and runner.origin is None
        return
    runner.run(("terminal64.exe", "/portable"), cwd=tmp_path, timeout=1.0)
    digest = hashlib.sha256(b"recreated\n").hexdigest()
    assert runner.artifact_evidence.journal_append_sha256 == digest
    assert runner.artifact_evidence.journal_after_sha256 == digest
    assert runner.artifact_evidence.report_sha256 == hashlib.sha256(b"report").hexdigest()


@pytest.mark.parametrize("after", [b"x", b"XXXXXXXX", b"XXXXXXXXXXXX"])
@pytest.mark.parametrize("mode", ["append", "replace"])
def test_journal_rewrite_preserves_default_append_integrity(
    tmp_path: Path, after: bytes, mode: str,
) -> None:
    from rtb.owned_process import (
        OwnedProcessMetadata,
        seal_post_run_artifacts,
        snapshot_spawn_origin,
    )

    journal = tmp_path / "agent.log"
    report = tmp_path / "report.htm"
    journal.write_bytes(b"original")
    report.write_bytes(b"report")
    kwargs = {} if mode == "append" else {"journal_mode": mode}
    origin = snapshot_spawn_origin(
        owner_name="owner",
        metadata=OwnedProcessMetadata(1, "2026-11-09T00:00:00Z", "terminal64.exe", ""),
        terminal_data_dir=tmp_path, lease_sha256="b" * 64,
        journal_path=journal, report_path=report, **kwargs,
    )
    assert ("journal_mode" in json.loads(origin.canonical_json())) == (mode == "replace")

    journal.unlink()
    journal.write_bytes(after)
    before = (journal.read_bytes(), report.read_bytes())

    if mode == "append":
        expected = ("owned journal was truncated" if len(after) < len(b"original")
                    else "owned journal prefix was rewritten")
        with pytest.raises(ValueError) as exc:
            seal_post_run_artifacts(origin, owner_name="owner",
                                    journal_path=journal, report_path=report)
        assert str(exc.value) == expected
    else:
        evidence = seal_post_run_artifacts(origin, owner_name="owner",
                                           journal_path=journal, report_path=report)
        digest = hashlib.sha256(after).hexdigest()
        assert evidence.journal_append_sha256 == digest
        assert evidence.journal_after_sha256 == digest
    assert (journal.read_bytes(), report.read_bytes()) == before
