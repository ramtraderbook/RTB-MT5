from __future__ import annotations

import hashlib
import importlib
import json
import sqlite3
import sys
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from rtb.doctor.service import _has_complete_profile
from rtb.process_inventory import ProcessInfo, process_fingerprint
from rtb.registry import Mode, TerminalConfig
from rtb.storage import db
from rtb.storage.campaigns import (
    CampaignExecutionProfileInput,
    CandidateCausalAuthority,
    CandidateCausalAuthorityRepository,
    ExecutionProfileRepository,
    server_time_to_utc,
)
from rtb.storage.operator_jobs import OperatorJobRepository
from rtb.tester import profile_probe
from rtb.tester.professional_profile import symbol_contract_sha256
from rtb.tester.profile_probe import (
    CaptureBlocked,
    TickCopyRetryPolicy,
    _symbol_suffix,
    _tradable_m1_minutes,
    capture_budget_microseconds,
    capture_evaluation_manifest,
    capture_profile,
    copy_ticks_range_with_retry,
    profile_capture_status,
)
from rtb.tester.tickdata import (
    DatasetWindow,
    EvaluationDatasetManifestV2,
    canonical_evaluation_manifest_json,
    parse_evaluation_dataset_manifest,
    require_real_tick_coverage,
)


def _payload() -> tuple[dict[str, object], dict[str, object]]:
    snapshot = '{"entries":[],"version":1}'
    observed = {
        "currency": "USD", "leverage": 100, "terminal_build": 5370,
        "broker": "Broker", "data_server": "Demo", "account_mode": "hedging",
        "symbol": "EURUSD", "symbol_suffix": "", "symbol_digits": 5,
        "point": 0.00001, "contract_size": 100000.0, "volume_min": 0.01,
        "volume_max": 100.0, "volume_step": 0.01, "stops_level_points": 0,
        "freeze_level_points": 0, "spread_points": 12.0, "swap_long": -1.0,
        "swap_short": 0.5,
    }
    declared = {
        "symbol": "EURUSD", "base_symbol": "EURUSD", "model": 4, "deposit": 10000.0,
        "tester_agent": "local",
        "commission_per_lot": 2.5, "slippage_points": 3.0,
        "sessions": ["mon-fri:00:00-23:59"], "timezone": "UTC",
        "dataset_snapshot_json": snapshot,
        "dataset_sha256": hashlib.sha256(snapshot.encode()).hexdigest(),
    }
    return observed, declared


@pytest.mark.parametrize("symbol", ["GBPJPY", "EURUSD"])
def test_tick_copy_retries_transient_none_then_returns_rows(symbol: str) -> None:
    start = datetime(2018, 1, 1, tzinfo=UTC)
    expected = ("tick",)
    results = iter((None, expected))
    calls: list[tuple[object, ...]] = []
    sleeps: list[float] = []

    def copy(*args):
        calls.append(args)
        return next(results)

    actual = copy_ticks_range_with_retry(
        copy,
        lambda: (-10002, "IPC recv failed"),
        symbol,
        start,
        start + timedelta(days=31),
        -1,
        policy=TickCopyRetryPolicy(attempts=3, delay_seconds=0.01),
        sleep=sleeps.append,
    )

    assert actual is expected
    assert len(calls) == 2 and sleeps == [0.01]


@pytest.mark.parametrize("symbol", ["EURUSD", "GBPUSD"])
def test_m1_availability_capture_keeps_only_ordered_minute_identity(symbol: str) -> None:
    start = datetime(2024, 3, 10, tzinfo=UTC)
    end = start + timedelta(minutes=3)
    calls: list[tuple[object, ...]] = []

    def copy_rates(*args):
        calls.append(args)
        return [
            {"time": int(start.timestamp())},
            {"time": int((start + timedelta(minutes=2)).timestamp())},
        ]

    assert _tradable_m1_minutes(copy_rates, symbol, 1, start, end) == (
        start, start + timedelta(minutes=2),
    )
    assert calls[0][1:] == (1, start, end - timedelta(seconds=1))


def test_m1_availability_capture_refuses_malformed_rows_without_echoing_provider_data() -> None:
    with pytest.raises(CaptureBlocked, match="availability observation is incomplete") as error:
        _tradable_m1_minutes(
            lambda *_args: [{"time": 1.5}], "EURUSD", 1,
            datetime(2024, 1, 1, tzinfo=UTC), datetime(2024, 1, 1, 0, 1, tzinfo=UTC),
        )
    assert "EURUSD" not in str(error.value)


@pytest.mark.parametrize("symbol", ["EURUSD", "GBPUSD"])
def test_evaluation_capture_persists_v3_availability_only_evidence(
    monkeypatch: pytest.MonkeyPatch, symbol: str
) -> None:
    contract = SimpleNamespace(
        name=symbol, digits=5, point=0.00001, trade_contract_size=100000.0,
        volume_min=0.01, volume_max=100.0, volume_step=0.01,
        trade_stops_level=0, trade_freeze_level=0,
    )

    class MT5:
        TIMEFRAME_M1 = 1
        initialize = staticmethod(lambda **_kwargs: True)
        terminal_info = staticmethod(lambda: SimpleNamespace(build=5370))
        symbol_info = staticmethod(lambda _symbol: contract)
        symbol_select = staticmethod(lambda *_args: True)
        last_error = staticmethod(lambda: (1, "ok"))
        shutdown = staticmethod(lambda: None)

        @staticmethod
        def copy_ticks_range(_symbol, observed_start, _end, _flags):
            second = int(observed_start.timestamp())
            return [{"time": second, "time_msc": second * 1000, "bid": 1.0, "ask": 1.1,
                     "last": 1.05, "volume": 1, "volume_real": 1.0, "flags": 2}]

        @staticmethod
        def copy_rates_range(_symbol, _timeframe, observed_start, _end):
            return [{"time": int(observed_start.timestamp())}]

    monkeypatch.setattr("rtb.tester.profile_probe.importlib.import_module", lambda _name: MT5)
    snapshot = capture_evaluation_manifest(
        _terminal(), symbol=symbol, period="H1",
        windows=(("2024-01-01T00:00:00Z", "2024-01-01T00:01:00Z"),),
    )

    coverage = require_real_tick_coverage(parse_evaluation_dataset_manifest(snapshot))
    assert coverage.windows[0].tradable_minutes == coverage.windows[0].covered_minutes == 1
    assert '"bid"' not in snapshot and '"ask"' not in snapshot


def test_tick_copy_does_not_retry_nontransient_provider_failure() -> None:
    calls = 0

    def copy(*_args):
        nonlocal calls
        calls += 1
        return None

    with pytest.raises(CaptureBlocked, match="provider failure"):
        copy_ticks_range_with_retry(
            copy, lambda: (-2, "invalid params"), "XAUUSD",
            datetime(2018, 1, 1, tzinfo=UTC), datetime(2018, 2, 1, tzinfo=UTC), -1,
            sleep=lambda _seconds: pytest.fail("nontransient failure must not retry"),
        )
    assert calls == 1


def test_tick_copy_refuses_unselectable_symbol_before_provider_call() -> None:
    with pytest.raises(CaptureBlocked, match="symbol is unavailable"):
        copy_ticks_range_with_retry(
            lambda *_args: pytest.fail("unselectable symbol must not call provider"),
            lambda: (-4, "not found"), "US500.cash",
            datetime(2018, 1, 1, tzinfo=UTC), datetime(2018, 2, 1, tzinfo=UTC), -1,
            symbol_select=lambda _symbol, _selected: False,
        )


def test_tick_copy_exhaustion_preserves_bounded_sanitized_diagnostics() -> None:
    start = datetime(2018, 1, 1, tzinfo=UTC)
    calls = 0
    sleeps: list[float] = []

    def copy(*_args):
        nonlocal calls
        calls += 1
        return None

    provider_message = (
        "account=3000105144 password=hunter2 path=C:\\Users\\private\\terminal64.exe "
        "server=192.168.10.2 " + "x" * 500
    )
    with pytest.raises(CaptureBlocked) as raised:
        copy_ticks_range_with_retry(
            copy,
            lambda: (-10005, provider_message),
            "GBPJPY",
            start,
            start + timedelta(days=31),
            -1,
            policy=TickCopyRetryPolicy(attempts=3, delay_seconds=0.01),
            sleep=sleeps.append,
        )

    message = str(raised.value)
    assert calls == 3 and sleeps == [0.01, 0.01]
    assert "symbol='GBPJPY'" in message and "flags=-1" in message and "attempts=3" in message
    assert "start=2018-01-01T00:00:00Z" in message
    assert "end=2018-02-01T00:00:00Z" in message and "code=-10005" in message
    assert "3000105144" not in message and "hunter2" not in message
    assert "C:\\Users" not in message and "192.168.10.2" not in message
    assert "[redacted]" in message and "[path]" in message and "[ip]" in message
    assert len(message) < 400


def test_tick_copy_rejects_malformed_input_without_call_or_sleep() -> None:
    called = False

    def copy(*_args):
        nonlocal called
        called = True
        return ()

    with pytest.raises(ValueError, match="flags"):
        copy_ticks_range_with_retry(
            copy,
            lambda: (0, "unused"),
            "GBPJPY",
            datetime(2018, 1, 1, tzinfo=UTC),
            datetime(2018, 2, 1, tzinfo=UTC),
            0,
            sleep=lambda _seconds: pytest.fail("malformed input must not sleep"),
        )
    assert not called


def test_tick_copy_empty_window_fails_without_retry() -> None:
    calls = 0
    empty_rows: tuple[()] = ()

    def copy(*_args):
        nonlocal calls
        calls += 1
        return empty_rows

    with pytest.raises(CaptureBlocked, match="window contains no rows"):
        copy_ticks_range_with_retry(
            copy,
            lambda: (1, "Success"),
            "GBPJPY",
            datetime(2018, 1, 1, tzinfo=UTC),
            datetime(2018, 2, 1, tzinfo=UTC),
            -1,
            sleep=lambda _seconds: pytest.fail("no-data must not retry"),
        )
    assert calls == 1
class Owned:
    def __init__(self, *, exit_code: int = 0, gap: bool = False, timeout: bool = False):
        self.exit_code, self.ownership_verified, self.timeout = exit_code, not gap, timeout
        self.terminated = self.closed = self.termination_requested = False
        self.communicate_kwargs = None
    def resume(self): pass
    def poll_tree(self): pass
    def request_termination(self): self.terminated = self.termination_requested = True
    def close(self): self.closed = True
    def communicate_tree(self, **kwargs):
        self.communicate_kwargs = kwargs
        if self.timeout:
            raise TimeoutError("late")
        observed, _ = _payload()
        return self.exit_code, json.dumps(observed), "child failed" if self.exit_code else ""
class Launcher:
    def __init__(self, owned: Owned | None = None, error: Exception | None = None):
        self.owned, self.error, self.started = owned or Owned(), error, False
        self.environment = None
    def start(self, *_, environment=None):
        self.started = True
        self.environment = environment
        if self.error:
            raise self.error
        return self.owned
    def owner_exists(self, _): return False
def _observer(*_): return _payload()[0]


def test_production_profile_initializes_only_in_job_owned_python_worker(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    terminal = ProcessInfo(42, _terminal().path, "terminal /portable", "original", 41)
    calls: list[str] = []

    class ProfileWorker(Owned):
        metadata = SimpleNamespace(pid=41)
        alive = False

        def resume(self):
            self.alive = True

        def authenticates_pid(self, pid):
            return pid in {41, 42}

        def stdout_snapshot(self):
            return json.dumps({"observed": _payload()[0], "terminal_pid": terminal.pid,
                               "terminal_fingerprint": process_fingerprint(terminal)}) + "\n"

    worker = ProfileWorker()

    class ProfileLauncher(Launcher):
        def start(self, owner, argv, **kwargs):
            assert argv == (sys.executable, "-m", "rtb.tester.profile_probe", "--child",
                            _terminal().path, "EURUSD", "EURUSD")
            calls.append("spawn-worker")
            return super().start(owner, argv, **kwargs)

    monkeypatch.setattr(profile_probe, "_observe_terminal", lambda *_args, **_kwargs: pytest.fail(
        "the parent must never call the SDK observer outside the owned Job"
    ))

    def close(pid):
        assert pid == terminal.pid
        worker.alive = False
        calls.append("close-terminal")
        return True

    def snapshot(operation, deadline):
        assert worker.alive
        assert len(operation) == 32 and deadline.endswith("Z")
        calls.append("dataset")
        return _observed_manifest()

    conn = db.connect(":memory:")
    profile_id = capture_profile(
        conn, _terminal(), _payload()[1], launcher=ProfileLauncher(worker),
        inventory=lambda: (terminal,) if worker.alive else (), close_main_window=close,
        post_observation_dataset_snapshot=snapshot,
    )
    assert profile_id > 0 and worker.closed and worker.terminated
    assert calls == ["spawn-worker", "dataset", "close-terminal"]


def test_profile_observer_reverifies_lease_immediately_after_initialize(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[str] = []
    mt5 = SimpleNamespace(
        initialize=lambda **_kwargs: calls.append("initialize") or True,
        shutdown=lambda: calls.append("shutdown"),
    )
    real_import = importlib.import_module
    monkeypatch.setattr(
        importlib, "import_module",
        lambda name: mt5 if name == "MetaTrader5" else real_import(name),
    )
    def verify() -> None:
        calls.append("verify")
        raise RuntimeError("stop after lease proof")
    with pytest.raises(RuntimeError, match="stop after lease proof"):
        profile_probe._observe_terminal(
            _terminal().path, "EURUSD", "EURUSD", after_initialize=verify
        )
    assert calls == ["initialize", "verify", "shutdown"]


@pytest.mark.parametrize("defect", ["second_owned", "unowned", "changed", "malformed", "error"])
def test_profile_worker_rejects_unbound_observation_before_dataset_or_persistence(
    defect: str,
) -> None:
    terminal = ProcessInfo(42, _terminal().path, "terminal /portable", "original", 41)
    second = ProcessInfo(43, _terminal().path, "terminal /portable", "later", 999)
    payload = {"observed": _payload()[0], "terminal_pid": terminal.pid,
               "terminal_fingerprint": process_fingerprint(terminal)}
    if defect == "changed":
        payload["terminal_fingerprint"] = "0" * 64
    output = json.dumps(payload) + "\n"
    if defect == "malformed":
        output = "not JSON\n"
    elif defect == "error":
        output = '{"error":"observation failed"}\n'

    class ProfileWorker(Owned):
        alive = False
        def resume(self): self.alive = True
        def authenticates_pid(self, pid):
            return (pid == 42 and defect != "unowned") or (pid == 43 and defect == "second_owned")
        def stdout_snapshot(self): return output

    worker = ProfileWorker()
    def inventory():
        if not worker.alive:
            return ()
        return (terminal, second) if defect == "second_owned" else (terminal,)

    conn = db.connect(":memory:")
    with pytest.raises(CaptureBlocked):
        capture_profile(
            conn, _terminal(), _payload()[1], launcher=Launcher(worker), inventory=inventory,
            close_main_window=lambda _pid: pytest.fail("unbound identity must not be signaled"),
            post_observation_dataset_snapshot=lambda *_args: pytest.fail("unbound callback"),
        )
    assert worker.closed
    assert conn.execute("SELECT COUNT(*) FROM tester_execution_profiles").fetchone() == (0,)
    assert conn.execute("SELECT state FROM terminal_profile_operations").fetchone() == ("blocked",)


def test_profile_worker_without_result_exhausts_original_deadline(monkeypatch) -> None:
    base = datetime(2026, 1, 1, tzinfo=UTC)
    expired = False
    callbacks = []

    class Timer:
        def __init__(self, interval, callback):
            assert interval == 0.02
            self.callback = callback
        def start(self): callbacks.append(self.callback)
        def cancel(self): pass

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            value = base + timedelta(seconds=1 if expired else 0)
            return value.astimezone(tz) if tz else value.replace(tzinfo=None)

    class ProfileWorker(Owned):
        def stdout_snapshot(self): return ""
        def poll_tree(self):
            nonlocal expired
            if callbacks and not expired:
                expired = True  # Fire the original deadline only after owned launch and timer arm.
                callbacks[0]()

    monkeypatch.setattr(profile_probe, "datetime", Clock)
    monkeypatch.setattr(profile_probe.threading, "Timer", Timer)
    worker = ProfileWorker()
    conn = db.connect(":memory:")
    with pytest.raises(CaptureBlocked, match="budget_seconds=0.02"):
        capture_profile(conn, _terminal(), _payload()[1], launcher=Launcher(worker),
                        inventory=lambda: (), timeout=0.02)
    assert worker.closed and worker.termination_requested
    assert conn.execute("SELECT COUNT(*) FROM tester_execution_profiles").fetchone() == (0,)


@pytest.mark.parametrize("changed", [False, True])
def test_profile_child_binds_observation_to_same_terminal_around_sdk_read(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], changed: bool,
) -> None:
    first = ProcessInfo(42, _terminal().path, "terminal /portable", "original", 41)
    later = ProcessInfo(42, _terminal().path, "terminal /portable", "reused", 41)
    inventories = iter(((first,), (later if changed else first,)))
    monkeypatch.setattr(profile_probe, "list_terminal_processes", lambda: next(inventories))

    def observe(_path, _symbol, _base_symbol, *, after_initialize):
        after_initialize()
        return _payload()[0]

    monkeypatch.setattr(profile_probe, "_observe_terminal", observe)
    code = profile_probe._child(_terminal().path, "EURUSD", "EURUSD")
    output = json.loads(capsys.readouterr().out)
    if changed:
        assert code == 2 and "identity changed" in output["error"]
    else:
        assert code == 0 and output["terminal_pid"] == first.pid
        assert output["terminal_fingerprint"] == process_fingerprint(first)
        assert output["observed"] == _payload()[0]


def test_profile_observer_initialize_failure_never_claims_a_lease(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    mt5 = SimpleNamespace(initialize=lambda **_kwargs: False)
    monkeypatch.setattr(importlib, "import_module", lambda _name: mt5)
    with pytest.raises(CaptureBlocked, match="could not initialize"):
        profile_probe._observe_terminal(
            _terminal().path, "GBPUSD", "GBPUSD",
            after_initialize=lambda: pytest.fail("failed IPC cannot verify a lease"),
        )
def _observed_manifest(*_args) -> str:
    observed, _ = _payload()
    return canonical_evaluation_manifest_json(EvaluationDatasetManifestV2(
        2, "research_01", 5370, 4, "eurusd",
        symbol_contract_sha256(
            name="EURUSD", digits=observed["symbol_digits"], point=observed["point"],
            trade_contract_size=observed["contract_size"], volume_min=observed["volume_min"],
            volume_max=observed["volume_max"], volume_step=observed["volume_step"],
            trade_stops_level=observed["stops_level_points"],
            trade_freeze_level=observed["freeze_level_points"],
        ),
        "H1",
        (DatasetWindow("2025-01-01T00:00:00Z", "2025-02-01T00:00:00Z", 1, "a" * 64),),
    ))


def _terminal() -> TerminalConfig:
    return TerminalConfig(id="research_01", path="C:/MT5/Research-01/terminal64.exe",
                          mode=Mode.RESEARCH, installed=True)
def _capture(conn: sqlite3.Connection, launcher: Launcher, **kwargs):
    _, declarations = _payload()
    kwargs.setdefault("post_observation_dataset_snapshot", _observed_manifest)
    return capture_profile(conn, _terminal(), declarations, launcher=launcher,
                           inventory=lambda: (), observer=_observer, **kwargs)


def test_v2_projection_preserves_envelope_and_distinct_runtime_hashes() -> None:
    conn = db.connect(":memory:")
    profile_id = _capture(conn, Launcher())
    projected = ExecutionProfileRepository(conn).runtime_projection(profile_id)
    envelope_hash = conn.execute(
        "SELECT profile_sha256 FROM tester_execution_profiles WHERE id=?", (profile_id,)
    ).fetchone()[0]
    assert projected.campaign_profile_sha256 == envelope_hash
    assert projected.runtime_profile.schema_version == 1
    assert projected.runtime_profile_sha256 == projected.runtime_profile.canonical_sha256()
    assert projected.runtime_profile_sha256 != projected.campaign_profile_sha256


def test_profile_can_pin_dataset_after_owned_observation_settles() -> None:
    conn = db.connect(":memory:")
    settled = '{"entries":[{"relative_path":"ticks/202001.tkc"}],"version":1}'
    profile_id = _capture(
        conn,
        Launcher(),
        post_observation_dataset_snapshot=lambda *_args: settled,
    )
    projected = ExecutionProfileRepository(conn).runtime_projection(profile_id)
    assert projected.runtime_profile.dataset_snapshot_json == settled
    assert projected.runtime_profile.dataset_sha256 == hashlib.sha256(
        settled.encode()
    ).hexdigest()



def test_manual_dataset_declaration_cannot_become_professional_ready() -> None:
    """Regression: operator-declared JSON is history, not observed tick evidence."""
    conn = db.connect(":memory:")
    _, declarations = _payload()
    capture_profile(conn, _terminal(), declarations, launcher=Launcher(),
                    inventory=lambda: (), observer=_observer)

    assert not _has_complete_profile(conn)
    assert ExecutionProfileRepository(conn).list_stored()[0].readiness == "INCONCLUSIVE"


def test_product_callback_dataset_is_observed_and_professional_ready() -> None:
    """Controlled product-owned MT5 seam; no live terminal is used."""
    conn = db.connect(":memory:")
    profile_id = _capture(conn, Launcher())
    rows = dict(conn.execute(
        "SELECT field_name,source_kind FROM execution_profile_fields WHERE profile_id=?",
        (profile_id,),
    ).fetchall())
    assert rows["dataset_snapshot_json"] == rows["dataset_sha256"] == "observed"
    assert _has_complete_profile(conn)


def test_product_capture_accepts_typed_broker_clock_without_legacy_timezone() -> None:
    conn = db.connect(":memory:")
    _, declarations = _payload()
    declarations.pop("timezone")
    declarations["broker_clock"] = {
        "kind": "dst_schedule",
        "standard_utc_offset_minutes": 120,
        "daylight_utc_offset_minutes": 180,
        "daylight_schedule_timezone": "America/New_York",
    }
    profile_id = capture_profile(
        conn,
        _terminal(),
        declarations,
        launcher=Launcher(),
        inventory=lambda: (),
        observer=_observer,
        post_observation_dataset_snapshot=_observed_manifest,
    )
    runtime = ExecutionProfileRepository(conn).runtime_projection(profile_id).runtime_profile
    assert runtime.schema_version == 1 and runtime.timezone is None
    assert runtime.clock.reference().startswith('{"daylight_schedule_timezone"')


def test_causal_authority_is_immutable_exact_and_timezone_safe() -> None:
    conn = db.connect(":memory:")
    limits = ('{"max_campaign_runtime_seconds":60,"max_candidates":2,"max_generations":2,'
              '"max_optimization_passes":2,"max_parameter_count":2,'
              '"max_strategy_complexity_score":2}')
    conn.execute(
        "INSERT INTO campaigns (id, campaign_id, spec_json, limits_json, train_start_utc, "
        "train_end_utc, validation_start_utc, validation_end_utc, oos_start_utc, oos_end_utc, "
        "state, created_at_utc) VALUES (1,'campaign','{}',?,'a','b','c','d','e','f','ACTIVE',"
        "'now')", (limits,)
    )
    conn.execute(
        "INSERT INTO candidates VALUES (2,1,'candidate','IDEA','{}',NULL,1,0,0,1.0,'now')"
    )
    authority = CandidateCausalAuthority(
        1, 2, "candidate", "a" * 64, "b" * 64, "c" * 64, "d" * 64,
        "America/New_York", (), "now")
    repository = CandidateCausalAuthorityRepository(conn)
    saved = repository.put_once(authority)
    assert repository.require(2) == saved
    assert json.loads(saved.canonical_json())["manifest"] == []
    assert saved.authority_sha256 == authority.authority_sha256
    with pytest.raises(sqlite3.IntegrityError, match="write-once"):
        conn.execute("UPDATE candidate_causal_authorities SET server_timezone='UTC'")
    with pytest.raises(ValueError, match="ambiguous"):
        server_time_to_utc("2026-11-01T01:30:00", "America/New_York")
    with pytest.raises(ValueError, match="invalid IANA"):
        server_time_to_utc("2026-01-01T00:00:00", "Mars/Olympus")
    with pytest.raises(ValueError, match="duplicate"):
        CandidateCausalAuthority(
            1, 2, "candidate", "a" * 64, "b" * 64, "c" * 64, "d" * 64,
            "UTC", (("trend", "H4", 50), ("trend", "H4", 50)), "now")


def test_causal_authority_canonical_payload_is_domain_versioned() -> None:
    value = CandidateCausalAuthority(
        1, 2, "candidate", "a" * 64, "b" * 64, "c" * 64, "d" * 64,
        "UTC", (("trend", "H4", 50),), "now")
    payload = json.loads(value.canonical_json())
    assert payload["domain"] == "rtb.candidate-causal-authority"
    assert payload["schema_version"] == 1


@pytest.mark.parametrize("dependency", [
    ("", "H4", 50), (" trend", "H4", 50), (7, "H4", 50),
    ("trend", "", 50), ("trend", "H4 ", 50), ("trend", 4, 50),
    ("trend", "M2", 50), ("trend", "H4", 0),
    ("trend", "H4", 1.5), ("trend", "H4", float("nan")), ("trend", "H4", True),
])
def test_causal_authority_refuses_noncanonical_manifest_values(dependency: tuple) -> None:
    with pytest.raises(ValueError, match="manifest"):
        CandidateCausalAuthority(
            1, 2, "candidate", "a" * 64, "b" * 64, "c" * 64, "d" * 64,
            "UTC", (dependency,), "now")
def test_foreign_pid_blocks_before_spawn_and_is_not_signalled() -> None:
    foreign = ProcessInfo(991, _terminal().path, "terminal64.exe /portable")
    launcher = Launcher()
    with pytest.raises(CaptureBlocked, match="foreign PID 991"):
        capture_profile(db.connect(":memory:"), _terminal(), _payload()[1], launcher=launcher,
                        inventory=lambda: (foreign,))
    assert not launcher.started and foreign.pid == 991
def test_concurrent_capture_lease_blocks() -> None:
    conn = db.connect(":memory:")
    conn.execute("INSERT INTO terminal_profile_operations VALUES (?,?,?,?,?,?,?)",
                 ("busy", "research_01", "active", "owner", "now", None, None))
    with pytest.raises(CaptureBlocked, match="already active"):
        _capture(conn, Launcher())
def test_spawn_failure_is_recorded() -> None:
    conn = db.connect(":memory:")
    with pytest.raises(CaptureBlocked, match="spawn failed"):
        _capture(conn, Launcher(error=OSError("no spawn")))
    assert conn.execute("SELECT state FROM terminal_profile_operations").fetchone() == ("failed",)
def test_timeout_terminates_only_owned_tree() -> None:
    conn = db.connect(":memory:")
    owned = Owned(timeout=True)
    with pytest.raises(CaptureBlocked, match="timed out"):
        _capture(conn, Launcher(owned), timeout=0.001)
    assert owned.terminated and owned.closed
    operation_id = conn.execute("SELECT id FROM terminal_profile_operations").fetchone()[0]
    status = profile_capture_status(conn, operation_id)
    assert status["budget_seconds"] == 0.001
    assert status["deadline_at_utc"] > status["started_at_utc"]
    assert status["progress_records"] == 0
    assert status["state"] == "blocked" and "budget_seconds=0.001" in status["error"]
    assert conn.execute("SELECT COUNT(*) FROM tester_execution_profiles").fetchone() == (0,)


@pytest.mark.parametrize("value", [True, 0, -1, float("nan"), float("inf"), 604801, 0.0000001])
def test_capture_budget_refuses_invalid_or_unrepresentable_seconds(value: object) -> None:
    with pytest.raises(ValueError, match="capture wall-clock seconds"):
        capture_budget_microseconds(value)


def test_capture_budget_preserves_exact_microseconds_and_maximum() -> None:
    assert capture_budget_microseconds(0.000001) == 1
    assert capture_budget_microseconds("604800") == 604_800_000_000
def test_probe_terminates_the_directly_owned_terminal_after_observation() -> None:
    owned = Owned()
    _capture(db.connect(":memory:"), Launcher(owned))
    assert owned.communicate_kwargs == {"tree_timeout": 10.0}


def test_profile_probe_strips_professional_authority_from_owned_terminal(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("RTB_PROFESSIONAL_EVIDENCE_KEY", "ab" * 32)
    monkeypatch.setenv("RTB_PROFILE_ENV_SENTINEL", "preserved")
    launcher = Launcher()

    _capture(db.connect(":memory:"), launcher)

    assert "RTB_PROFESSIONAL_EVIDENCE_KEY" not in launcher.environment
    assert launcher.environment["RTB_PROFILE_ENV_SENTINEL"] == "preserved"
def test_child_crash_blocks_capture() -> None:
    with pytest.raises(CaptureBlocked, match="child exited 1"):
        _capture(db.connect(":memory:"), Launcher(Owned(exit_code=1)))
def test_ownership_gap_blocks_capture() -> None:
    with pytest.raises(CaptureBlocked, match="ownership evidence"):
        _capture(db.connect(":memory:"), Launcher(Owned(gap=True)))
def test_missing_declaration_blocks_before_spawn() -> None:
    declarations = _payload()[1]
    del declarations["timezone"]
    launcher = Launcher()
    with pytest.raises(CaptureBlocked, match="timezone"):
        capture_profile(db.connect(":memory:"), _terminal(), declarations, launcher=launcher,
                        inventory=lambda: ())
    assert not launcher.started
def test_correction_creates_new_profile_and_supersession() -> None:
    conn = db.connect(":memory:")
    first = _capture(conn, Launcher())
    declarations = _payload()[1] | {"slippage_points": 4.0}
    second = capture_profile(conn, _terminal(), declarations, launcher=Launcher(),
                             inventory=lambda: (), observer=_observer, supersedes=first,
                             reason="operator correction", actor="operator")
    assert conn.execute("SELECT old_profile_id,new_profile_id FROM "
                        "execution_profile_supersessions").fetchone() == (first, second)
def test_provenance_is_structurally_immutable() -> None:
    conn = db.connect(":memory:")
    with pytest.raises(sqlite3.IntegrityError, match="write-once"):
        conn.execute("UPDATE execution_profile_fields SET value_json='null' WHERE profile_id=?",
                     (_capture(conn, Launcher()),))


def test_reuse_requires_exact_provenance() -> None:
    conn = db.connect(":memory:")
    profile_id = _capture(conn, Launcher())
    recaptured_id = _capture(conn, Launcher(), actor="different operator")
    rows = conn.execute(
        "SELECT schema_version,profile_json,profile_sha256 FROM "
        "tester_execution_profiles ORDER BY id"
    ).fetchall()
    assert recaptured_id != profile_id
    assert [row[0] for row in rows] == [2, 2]
    assert rows[0][1] != rows[1][1] and rows[0][2] != rows[1][2]
    assert json.loads(rows[0][1])["model"]["value"] == 4
    assert json.loads(rows[1][1])["model"]["source_identity"] == "different operator"


def test_campaign_binding_keeps_original_v2_identity_after_recapture() -> None:
    conn = db.connect(":memory:")
    first_id = _capture(conn, Launcher())
    first = conn.execute(
        "SELECT schema_version,model,profile_json,profile_sha256 "
        "FROM tester_execution_profiles WHERE id=?", (first_id,)
    ).fetchone()
    conn.execute(
        "INSERT INTO campaigns (campaign_id,spec_json,limits_json,train_start_utc,"
        "train_end_utc,validation_start_utc,validation_end_utc,oos_start_utc,oos_end_utc,"
        "state,created_at_utc) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
        ("profile-campaign", "{}",
         '{"max_candidates":1,"max_generations":1,"max_optimization_passes":1,'
         '"max_campaign_runtime_seconds":60.0,"max_parameter_count":4,'
         '"max_strategy_complexity_score":10.0}',
         "2025-01-01T00:00:00Z", "2025-02-01T00:00:00Z", "2025-02-01T00:00:00Z",
         "2025-03-01T00:00:00Z", "2025-03-01T00:00:00Z", "2025-04-01T00:00:00Z",
         "ACTIVE", "2026-08-15T00:00:00Z"),
    )
    campaign_id = conn.execute("SELECT id FROM campaigns").fetchone()[0]
    repo = ExecutionProfileRepository(conn)
    bound = repo.bind_once(
        campaign_id, profile=CampaignExecutionProfileInput(*first),
        recorded_at_utc="2026-08-15T00:00:00Z",
    )
    second_id = _capture(conn, Launcher(), actor="different operator")
    assert second_id != first_id
    assert repo.project_for_campaign(campaign_id) == bound
    assert bound.profile_id == first_id
    assert (bound.provenance_status, bound.decisive_status) == (
        "CURRENT", "PROFILE_ELIGIBLE",
    )


@pytest.mark.parametrize(
    ("field", "column", "bad_value"),
    [("broker", "source_identity", ""), ("broker", "verification", ""),
     ("broker", "captured_at_utc", "not-a-timestamp"),
     ("broker", "source_kind", "declared"), ("model", "source_kind", "observed")],
)
def test_doctor_rejects_forged_or_blank_provenance(
    field: str, column: str, bad_value: str
) -> None:
    source = db.connect(":memory:")
    profile_id = _capture(source, Launcher())
    assert _has_complete_profile(source)
    conn = db.connect(":memory:")
    profile_row = source.execute(
        "SELECT schema_version,model,profile_json,profile_sha256,recorded_at_utc "
        "FROM tester_execution_profiles WHERE id=?", (profile_id,)
    ).fetchone()
    conn.execute(
        "INSERT INTO tester_execution_profiles "
        "(schema_version,model,profile_json,profile_sha256,recorded_at_utc) "
        "VALUES (?,?,?,?,?)", profile_row,
    )
    rows = source.execute(
        "SELECT field_name,value_json,source_kind,source_identity,captured_at_utc,verification "
        "FROM execution_profile_fields WHERE profile_id=?", (profile_id,)
    ).fetchall()
    index = {"source_kind": 2, "source_identity": 3, "captured_at_utc": 4,
             "verification": 5}[column]
    forged = []
    for row in rows:
        changed = list(row)
        if row[0] == field:
            changed[index] = bad_value
        forged.append((1, *changed))
    conn.executemany("INSERT INTO execution_profile_fields VALUES (?,?,?,?,?,?,?)", forged)
    assert not _has_complete_profile(conn)


def test_doctor_never_treats_legacy_v1_identity_as_readiness_eligible() -> None:
    source = db.connect(":memory:")
    profile_id = _capture(source, Launcher())
    values = {
        field: json.loads(value_json)
        for field, value_json in source.execute(
            "SELECT field_name,value_json FROM execution_profile_fields WHERE profile_id=?",
            (profile_id,),
        )
    }
    legacy_json = json.dumps(values, sort_keys=True, separators=(",", ":"))
    conn = db.connect(":memory:")
    cursor = conn.execute(
        "INSERT INTO tester_execution_profiles "
        "(schema_version,model,profile_json,profile_sha256,recorded_at_utc) "
        "VALUES (1,4,?,?,?)",
        (
            legacy_json,
            hashlib.sha256(legacy_json.encode()).hexdigest(),
            "2026-08-15T00:00:00Z",
        ),
    )
    rows = source.execute(
        "SELECT field_name,value_json,source_kind,source_identity,captured_at_utc,verification "
        "FROM execution_profile_fields WHERE profile_id=?",
        (profile_id,),
    ).fetchall()
    conn.executemany(
        "INSERT INTO execution_profile_fields VALUES (?,?,?,?,?,?,?)",
        [(cursor.lastrowid, *row) for row in rows],
    )

    assert not _has_complete_profile(conn)


def test_doctor_requires_model_four_for_readiness() -> None:
    source = db.connect(":memory:")
    profile_id = _capture(source, Launcher())
    identity = json.loads(
        source.execute(
            "SELECT profile_json FROM tester_execution_profiles WHERE id=?", (profile_id,)
        ).fetchone()[0]
    )
    identity["model"]["value"] = 1
    profile_json = json.dumps(identity, sort_keys=True, separators=(",", ":"))
    conn = db.connect(":memory:")
    cursor = conn.execute(
        "INSERT INTO tester_execution_profiles "
        "(schema_version,model,profile_json,profile_sha256,recorded_at_utc) "
        "VALUES (2,1,?,?,?)",
        (
            profile_json,
            hashlib.sha256(profile_json.encode()).hexdigest(),
            "2026-08-15T00:00:00Z",
        ),
    )
    rows = source.execute(
        "SELECT field_name,value_json,source_kind,source_identity,captured_at_utc,verification "
        "FROM execution_profile_fields WHERE profile_id=?",
        (profile_id,),
    ).fetchall()
    conn.executemany(
        "INSERT INTO execution_profile_fields VALUES (?,?,?,?,?,?,?)",
        [
            (cursor.lastrowid, field, "1" if field == "model" else value, *provenance)
            for field, value, *provenance in rows
        ],
    )

    assert not _has_complete_profile(conn)


def test_observed_field_correction_is_explicitly_attributed() -> None:
    conn = db.connect(":memory:")
    first = _capture(conn, Launcher())
    declarations = _payload()[1] | {"observed_corrections": {"spread_points": 15.0}}
    second = capture_profile(conn, _terminal(), declarations, launcher=Launcher(),
                             inventory=lambda: (), observer=_observer, supersedes=first,
                             reason="measured correction", actor="operator")
    assert second != first
    assert conn.execute(
        "SELECT source_kind,source_identity,verification FROM execution_profile_fields "
        "WHERE profile_id=? AND field_name='spread_points'", (second,)
    ).fetchone() == ("declared", "operator", "operator-corrected")


def test_capture_and_drive_share_terminal_lease_and_stale_capture_recovers() -> None:
    conn = db.connect(":memory:")
    repo = OperatorJobRepository(conn)
    repo.create(kind="drive", candidate_public_id="candidate", campaign_public_id="campaign",
                terminal_id="research_01", arguments=("python",),
                deadline_at_utc="2099-01-01T00:00:00Z")
    with pytest.raises(CaptureBlocked, match="already active"):
        _capture(conn, Launcher())
    conn.execute("UPDATE operator_jobs SET state='lost'")
    conn.execute("INSERT INTO terminal_profile_operations VALUES (?,?,?,?,?,?,?)",
                 ("live", "research_01", "active", "present", "now", None, None))
    with pytest.raises(sqlite3.IntegrityError, match="active profile capture"):
        repo.create(kind="drive", candidate_public_id="other", campaign_public_id="other",
                    terminal_id="research_01", arguments=("python",),
                    deadline_at_utc="2099-01-01T00:00:00Z")
    conn.execute("UPDATE terminal_profile_operations SET state='failed' WHERE id='live'")
    conn.execute("INSERT INTO terminal_profile_operations VALUES (?,?,?,?,?,?,?)",
                 ("stale", "research_01", "active", "absent", "2000-01-01T00:00:00Z",
                  None, None))
    assert _capture(conn, Launcher())
    assert conn.execute(
        "SELECT state FROM terminal_profile_operations WHERE id='stale'"
    ).fetchone() == ("failed",)


def test_raw_replace_is_blocked_and_broker_suffix_uses_base_symbol() -> None:
    conn = db.connect(":memory:")
    profile_id = _capture(conn, Launcher())
    with pytest.raises(sqlite3.IntegrityError, match="write-once"):
        conn.execute("INSERT OR REPLACE INTO execution_profile_fields SELECT * FROM "
                     "execution_profile_fields WHERE profile_id=? AND field_name='broker'",
                     (profile_id,))
    declarations = _payload()[1] | {"slippage_points": 4.0}
    corrected = capture_profile(conn, _terminal(), declarations, launcher=Launcher(),
                                inventory=lambda: (), observer=_observer, supersedes=profile_id,
                                reason="corrected cost", actor="operator")
    with pytest.raises(sqlite3.IntegrityError, match="write-once"):
        conn.execute("INSERT OR REPLACE INTO execution_profile_supersessions SELECT * FROM "
                     "execution_profile_supersessions WHERE old_profile_id=? AND new_profile_id=?",
                     (profile_id, corrected))
    assert _symbol_suffix("EURUSD.a", "EURUSD") == ".a"


@pytest.mark.parametrize("foreign_first", [False, True])
@pytest.mark.parametrize("defect", [None, "foreign_only", "two_owned", "recycled_pid", "malformed"])
def test_profile_parent_selects_reported_job_identity(foreign_first, defect):
    terminal = ProcessInfo(42, _terminal().path, "terminal /portable", "original", 41)
    foreign = ProcessInfo(43, _terminal().path, "terminal /portable", "foreign", 41)
    payload = {"observed": _payload()[0], "terminal_pid": 42,
               "terminal_fingerprint": process_fingerprint(terminal)}
    if defect == "malformed":
        payload["terminal_pid"] = True
    if defect == "recycled_pid":
        terminal = ProcessInfo(42, _terminal().path, "terminal /portable", "reused", 41)
    candidates = (foreign, terminal) if foreign_first else (terminal, foreign)
    if defect == "foreign_only":
        candidates = (foreign,)

    class Worker(Owned):
        def stdout_snapshot(self): return json.dumps(payload) + "\n"
        def authenticates_pid(self, pid): return pid == 42 or defect == "two_owned"

    worker = Worker()
    def read():
        return profile_probe._read_profile_worker(
            None, "unused", "2099-01-01T00:00:00Z", _terminal().path,
            worker, lambda: candidates,
        )
    if defect is not None:
        with pytest.raises(CaptureBlocked):
            read()
    else:
        observed, leased = read()
        assert observed == payload["observed"] and leased == terminal


@pytest.mark.parametrize("foreign_first", [False, True])
def test_profile_child_refuses_unattributable_same_path_observations(
    monkeypatch, capsys, foreign_first,
):
    owned = ProcessInfo(42, _terminal().path, "terminal /portable", "original", 41)
    foreign = ProcessInfo(43, _terminal().path, "terminal /portable", "foreign", 99)
    candidates = (foreign, owned) if foreign_first else (owned, foreign)
    monkeypatch.setattr(profile_probe, "list_terminal_processes", lambda: candidates)
    def observe(_path, _symbol, _base_symbol, *, after_initialize):
        after_initialize()
        pytest.fail("ambiguous SDK observation must not be attributed by assumption")
    monkeypatch.setattr(profile_probe, "_observe_terminal", observe)
    assert profile_probe._child(_terminal().path, "EURUSD", "EURUSD") == 2
    assert "one observable terminal identity" in json.loads(capsys.readouterr().out)["error"]


# ---------------------------------------------------------------------------
# T3a: native cost facts observed from symbol_info, never declared or guessed
# ---------------------------------------------------------------------------

_NATIVE_FACTS = {
    "trade_calc_mode": 0, "currency_profit": "USD", "currency_margin": "USD",
    "swap_mode": 4, "swap_rollover3days": 3,
}


def _native_session(monkeypatch: pytest.MonkeyPatch, **contract_facts):
    observed = _payload()[0]
    account = SimpleNamespace(currency=observed["currency"], leverage=observed["leverage"],
                              company=observed["broker"], server=observed["data_server"],
                              margin_mode=2)
    contract = SimpleNamespace(
        name="EURUSD", digits=5, point=0.00001, trade_contract_size=100000.0,
        volume_min=0.01, volume_max=100.0, volume_step=0.01, trade_stops_level=0,
        trade_freeze_level=0, spread=12, swap_long=-1.0, swap_short=0.5, **contract_facts,
    )
    mt5 = SimpleNamespace(
        initialize=lambda **_kwargs: True, shutdown=lambda: None,
        account_info=lambda: account, terminal_info=lambda: SimpleNamespace(build=5370),
        symbol_info=lambda _symbol: contract,
    )
    real_import = importlib.import_module
    monkeypatch.setattr(importlib, "import_module",
                        lambda name: mt5 if name == "MetaTrader5" else real_import(name))
    return profile_probe._observe_terminal(_terminal().path, "EURUSD", "EURUSD")


class TestNativeCostFactObservation:
    def test_present_native_facts_are_observed_verbatim(self, monkeypatch) -> None:
        observed = _native_session(monkeypatch, **_NATIVE_FACTS)
        assert {key: observed[key] for key in _NATIVE_FACTS} == _NATIVE_FACTS

    def test_an_sdk_without_the_attributes_leaves_them_missing(self, monkeypatch) -> None:
        observed = _native_session(monkeypatch)
        assert not set(_NATIVE_FACTS) & set(observed)

    @pytest.mark.parametrize("facts", [
        {"trade_calc_mode": 99}, {"swap_mode": 42}, {"currency_profit": ""},
        {"currency_margin": ""}, {"currency_margin": None},
    ], ids=repr)
    def test_unsupported_or_empty_native_values_stay_missing(self, monkeypatch, facts) -> None:
        observed = _native_session(monkeypatch, **facts)
        assert not set(facts) & set(observed)

    @pytest.mark.parametrize("facts", [
        {"trade_calc_mode": True}, {"swap_mode": 4.0}, {"swap_rollover3days": "3"},
        {"currency_profit": " USD"}, {"currency_profit": 840},
        {"currency_margin": " USD"}, {"currency_margin": "USD "},
        {"currency_margin": "usd"}, {"currency_margin": 840},
    ], ids=repr)
    def test_malformed_native_values_block_the_capture(self, monkeypatch, facts) -> None:
        with pytest.raises(CaptureBlocked, match="native"):
            _native_session(monkeypatch, **facts)

    def test_captured_facts_persist_as_observed_terminal_evidence(self) -> None:
        conn = db.connect(":memory:")
        _, declarations = _payload()
        profile_id = capture_profile(
            conn, _terminal(), declarations, launcher=Launcher(), inventory=lambda: (),
            observer=lambda *_args: {**_payload()[0], **_NATIVE_FACTS},
            post_observation_dataset_snapshot=_observed_manifest,
        )
        rows = {name: (value, kind, identity, verification) for name, value, kind, identity,
                verification in conn.execute(
            "SELECT field_name,value_json,source_kind,source_identity,verification "
            "FROM execution_profile_fields WHERE profile_id=?", (profile_id,))}
        for name, value in _NATIVE_FACTS.items():
            assert rows[name] == (json.dumps(value), "observed", "research_01", "verified")
        runtime = ExecutionProfileRepository(conn).runtime_projection(profile_id).runtime_profile
        assert runtime.swap_rollover3days == 3 and runtime.currency_profit == "USD"
        assert runtime.currency_margin == "USD"

    def test_absent_facts_capture_exactly_as_before(self) -> None:
        conn = db.connect(":memory:")
        profile_id = _capture(conn, Launcher())
        names = {row[0] for row in conn.execute(
            "SELECT field_name FROM execution_profile_fields WHERE profile_id=?", (profile_id,))}
        assert not set(_NATIVE_FACTS) & names

    @pytest.mark.parametrize("route", ("declaration", "correction"))
    @pytest.mark.parametrize("name,value", _NATIVE_FACTS.items())
    def test_facts_can_never_be_declared_or_corrected(self, route, name, value) -> None:
        conn = db.connect(":memory:")
        _, declarations = _payload()
        if route == "declaration":
            declarations = {**declarations, name: value}
        else:
            declarations = {**declarations, "observed_corrections": {name: value}}
        with pytest.raises(CaptureBlocked):
            capture_profile(conn, _terminal(), declarations, launcher=Launcher(),
                            inventory=lambda: (), observer=_observer, supersedes=1,
                            reason="r", actor="operator")
        assert conn.execute("SELECT COUNT(*) FROM tester_execution_profiles").fetchone() == (0,)


def test_owned_worker_transport_carries_native_facts_as_observed_evidence(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Production observation path: the Job-owned child reports the facts and the
    parent persists them unchanged, attributed to the terminal it leased."""
    terminal = ProcessInfo(42, _terminal().path, "terminal /portable", "original", 41)

    class ProfileWorker(Owned):
        metadata = SimpleNamespace(pid=41)
        alive = False

        def resume(self):
            self.alive = True

        def authenticates_pid(self, pid):
            return pid in {41, 42}

        def stdout_snapshot(self):
            return json.dumps({"observed": {**_payload()[0], **_NATIVE_FACTS},
                               "terminal_pid": terminal.pid,
                               "terminal_fingerprint": process_fingerprint(terminal)}) + "\n"

    worker = ProfileWorker()

    def close(pid):
        worker.alive = False
        return True

    conn = db.connect(":memory:")
    profile_id = capture_profile(
        conn, _terminal(), _payload()[1], launcher=Launcher(worker),
        inventory=lambda: (terminal,) if worker.alive else (), close_main_window=close,
        post_observation_dataset_snapshot=lambda *_args: _observed_manifest(),
    )
    rows = dict(conn.execute(
        "SELECT field_name,source_kind FROM execution_profile_fields WHERE profile_id=?",
        (profile_id,),
    ).fetchall())
    assert {name: rows[name] for name in _NATIVE_FACTS} == dict.fromkeys(_NATIVE_FACTS, "observed")
    runtime = ExecutionProfileRepository(conn).runtime_projection(profile_id).runtime_profile
    assert runtime.trade_calc_mode == 0 and runtime.swap_mode == 4
    assert runtime.currency_margin == "USD"
