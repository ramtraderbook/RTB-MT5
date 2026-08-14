"""Tests for the audit-execution endpoint and `python -m rtb.api`
entrypoint (change `phase-8a-web-api`, PR2, spec `web-api`).

Uses `ApiSettings(mt5_api_factory=lambda: fake_mt5)` (design's "DI of
infra" decision) so every scenario runs without a real, running MT5
terminal, over a TMP-FILE SQLite database (never `:memory:`, matching
`test_api_read.py`'s per-request connection lifecycle)."""

from __future__ import annotations

import logging
import sqlite3
import threading
from pathlib import Path

import pytest
import yaml
from fastapi.testclient import TestClient

from rtb.api import __main__ as api_main
from rtb.api.app import create_app
from rtb.api.deps import ApiSettings
from rtb.api.models import AuditRunRequest as AuditRunRequestModel
from rtb.storage import db
from rtb.storage.audits import AuditResultRepository
from rtb.storage.repositories import BacktestRepository, BaselineRepository, DealRepository
from rtb.storage.schema import latest_version
from tests.conftest import FakeMT5, _RawDeal
from tests.test_audit_runner import _iso, _setup_approved_package, _sound_fake_mt5

_WINDOW_START = _iso(1_700_000_050.0)
_WINDOW_END = _iso(1_700_000_300.0)


def _write_registry(path: Path, *, audit_terminal_path: Path, research_terminal_path: Path) -> None:
    audit_terminal_path.touch()  # exists on disk -> loader derives installed=True
    payload = {
        "terminals": [
            {"id": "darwinex_demo", "path": str(audit_terminal_path), "mode": "audit_readonly"},
            {"id": "research_one", "path": str(research_terminal_path), "mode": "research"},
        ]
    }
    path.write_text(yaml.safe_dump(payload), encoding="utf-8")


@pytest.fixture
def registry_path(tmp_path: Path) -> Path:
    path = tmp_path / "terminals.yaml"
    _write_registry(
        path,
        audit_terminal_path=tmp_path / "terminal64.exe",
        research_terminal_path=tmp_path / "research_terminal64.exe",
    )
    return path


@pytest.fixture
def db_path(tmp_path: Path) -> Path:
    return tmp_path / "rtb.db"


def _seed_package(db_path: Path, *, suffix: str, with_baseline: bool = True):
    conn = db.connect(db_path)
    try:
        _, candidate, package = _setup_approved_package(
            conn, suffix=suffix, with_baseline=with_baseline
        )
    finally:
        conn.close()
    return candidate, package


def _client(db_path: Path, registry_path: Path, fake_mt5: FakeMT5) -> TestClient:
    settings = ApiSettings(
        db_path=db_path, registry_path=registry_path, mt5_api_factory=lambda: fake_mt5
    )
    return TestClient(create_app(settings), base_url="http://127.0.0.1")


class _RecordingLock:
    """Stand-in for `_MT5_EXECUTION_LOCK` that appends to a shared,
    ordered event log instead of blocking, so a SINGLE-threaded request
    can prove exactly where the lock is taken and released relative to
    the MT5 calls it guards.

    `phase-8-consolidated-audit` C4 changed the protocol the endpoint
    drives the lock through: `run_audit_endpoint()` no longer does `with
    _MT5_EXECUTION_LOCK:` itself, it goes through
    `rtb.api.routes.audits._mt5_execution_lock()`, which calls
    `acquire(timeout=...)` and `release()`. `acquire()` returns `True`
    here (this double never simulates contention -- see
    `TestLockAcquireTimeoutReturns503` for that case) and ignores the
    timeout, which is exactly the "lock was free" path."""

    def __init__(self, events: list[str]) -> None:
        self._events = events

    def acquire(self, timeout: float | None = None) -> bool:
        self._events.append("lock_acquired")
        return True

    def release(self) -> None:
        self._events.append("lock_released")


def _run_request(candidate_id: int, terminal_id: str = "darwinex_demo") -> dict[str, object]:
    return {
        "terminal_id": terminal_id,
        "candidate_id": candidate_id,
        "window_start_utc": _WINDOW_START,
        "window_end_utc": _WINDOW_END,
    }


class TestNonAuditReadonlyTerminalRejected:
    """Spec scenario: research terminal rejected before connecting."""

    def test_research_terminal_returns_4xx_and_never_connects(
        self, db_path: Path, registry_path: Path
    ) -> None:
        candidate, _ = _seed_package(db_path, suffix="research_reject")
        fake_mt5 = _sound_fake_mt5()
        client = _client(db_path, registry_path, fake_mt5)

        response = client.post(
            "/audits/run", json=_run_request(candidate.id, terminal_id="research_one")
        )

        assert 400 <= response.status_code < 500
        assert fake_mt5.initialize_calls == []


class TestUnknownTerminalRejected:
    """Spec scenario: unknown terminal id rejected before connecting."""

    def test_unknown_terminal_returns_4xx_and_never_connects(
        self, db_path: Path, registry_path: Path
    ) -> None:
        candidate, _ = _seed_package(db_path, suffix="unknown_terminal")
        fake_mt5 = _sound_fake_mt5()
        client = _client(db_path, registry_path, fake_mt5)

        response = client.post(
            "/audits/run", json=_run_request(candidate.id, terminal_id="does_not_exist")
        )

        assert 400 <= response.status_code < 500
        assert fake_mt5.initialize_calls == []


class TestMissingRequiredInput:
    """Spec scenario: Missing required input yields a 4xx response."""

    @pytest.mark.parametrize(
        "missing_field", ["terminal_id", "candidate_id", "window_start_utc", "window_end_utc"]
    )
    def test_missing_field_returns_422_before_connecting(
        self, db_path: Path, registry_path: Path, missing_field: str
    ) -> None:
        candidate, _ = _seed_package(db_path, suffix=f"missing_{missing_field}")
        fake_mt5 = _sound_fake_mt5()
        client = _client(db_path, registry_path, fake_mt5)
        body = _run_request(candidate.id)
        del body[missing_field]

        response = client.post("/audits/run", json=body)

        assert response.status_code == 422
        assert fake_mt5.initialize_calls == []
        conn = db.connect(db_path)
        try:
            assert AuditResultRepository(conn).list_audit_results() == ()
        finally:
            conn.close()


class TestInvertedWindowRejected:
    """`jd-fix-round-9`, G4: `window_start_utc > window_end_utc` is
    rejected with 422 by `AuditRunRequest`'s `model_validator` BEFORE
    the request handler ever runs -- no MT5 connect attempt, no
    persisted `audit_results` row -- matching the existing per-bound
    canonical-UTC validator's own "fails closed with NO partial state"
    contract."""

    def test_inverted_window_returns_422_before_connecting_no_row_inserted(
        self, db_path: Path, registry_path: Path
    ) -> None:
        candidate, _ = _seed_package(db_path, suffix="inverted_window")
        fake_mt5 = _sound_fake_mt5()
        client = _client(db_path, registry_path, fake_mt5)
        body = _run_request(candidate.id)
        body["window_start_utc"], body["window_end_utc"] = (
            body["window_end_utc"],
            body["window_start_utc"],
        )

        response = client.post("/audits/run", json=body)

        assert response.status_code == 422
        assert fake_mt5.initialize_calls == []
        conn = db.connect(db_path)
        try:
            assert AuditResultRepository(conn).list_audit_results() == ()
        finally:
            conn.close()


class TestZeroWidthWindowRejected:
    """`phase-8-consolidated-audit` C3: `window_start_utc ==
    window_end_utc` is rejected with 422 by `AuditRunRequest`'s
    `model_validator`, exactly like the inverted case above. Before this,
    a zero-width window passed the strict `>` check, acquired the
    process-global MT5 execution lock, ran a full connect/history/
    disconnect cycle against the terminal, and persisted a write-once
    BLOCKED `zero_window_deals` row for a request that is not a valid
    audit interval at all."""

    def test_equal_bounds_return_422_with_no_row_written(
        self, db_path: Path, registry_path: Path
    ) -> None:
        candidate, _ = _seed_package(db_path, suffix="zero_width_window")
        fake_mt5 = _sound_fake_mt5()
        client = _client(db_path, registry_path, fake_mt5)
        body = _run_request(candidate.id)
        body["window_end_utc"] = body["window_start_utc"]

        response = client.post("/audits/run", json=body)

        assert response.status_code == 422
        assert fake_mt5.initialize_calls == []
        conn = db.connect(db_path)
        try:
            # The row COUNT is the real assertion: a 422 alone would also
            # be satisfied by a validator that rejected the request only
            # after `run_audit()` had already persisted its BLOCKED row.
            assert AuditResultRepository(conn).list_audit_results() == ()
        finally:
            conn.close()

    def test_one_second_window_is_still_accepted(
        self, db_path: Path, registry_path: Path
    ) -> None:
        """Non-vacuity guard for the check above: only the DEGENERATE
        case is rejected. The narrowest genuinely non-empty window (one
        second) must still reach `run_audit()` and produce a real
        response -- a validator that rejected `start >= end` too
        aggressively, or compared raw strings, would fail here."""
        candidate, _ = _seed_package(db_path, suffix="one_second_window", with_baseline=False)
        fake_mt5 = _sound_fake_mt5()
        client = _client(db_path, registry_path, fake_mt5)
        body = _run_request(candidate.id)
        body["window_end_utc"] = _iso(1_700_000_051.0)
        body["window_start_utc"] = _iso(1_700_000_050.0)

        response = client.post("/audits/run", json=body)

        assert response.status_code == 200
        assert fake_mt5.initialize_calls != []


class TestConnectionFailureYieldsHttpError:
    """Spec scenario: Connection failure yields an HTTP error and no
    persisted row."""

    def test_terminal_connect_failed_returns_503_no_row_inserted(
        self, db_path: Path, registry_path: Path
    ) -> None:
        candidate, _ = _seed_package(db_path, suffix="connect_failed")
        fake_mt5 = FakeMT5(initialize_result=False)
        client = _client(db_path, registry_path, fake_mt5)

        response = client.post("/audits/run", json=_run_request(candidate.id))

        assert response.status_code == 503
        conn = db.connect(db_path)
        try:
            assert AuditResultRepository(conn).list_audit_results() == ()
        finally:
            conn.close()


class TestBlockedVerdictIsSuccessful:
    """Spec scenarios: "A persisted BLOCKED verdict is a successful
    response" and "Successful PASS/FAIL/BLOCKED audit always returns
    200" -- BLOCKED is data, not an HTTP error."""

    def test_no_active_baseline_yields_200_with_blocked_verdict(
        self, db_path: Path, registry_path: Path
    ) -> None:
        candidate, package = _seed_package(db_path, suffix="blocked", with_baseline=False)
        fake_mt5 = _sound_fake_mt5()
        client = _client(db_path, registry_path, fake_mt5)

        response = client.post("/audits/run", json=_run_request(candidate.id))

        assert response.status_code == 200
        body = response.json()
        assert body["verdict"] == "BLOCKED"
        assert body["approved_package_id"] == package.id
        assert fake_mt5.shutdown_called is True


class TestConnectionAlwaysReleased:
    """Spec scenario: Connection is released even when run_audit raises
    -- `disconnect()` runs in `finally` on both success and error paths
    (once `connect()` itself has succeeded)."""

    def test_shutdown_called_after_a_successful_run(
        self, db_path: Path, registry_path: Path
    ) -> None:
        candidate, _ = _seed_package(db_path, suffix="shutdown_success", with_baseline=False)
        fake_mt5 = _sound_fake_mt5()
        client = _client(db_path, registry_path, fake_mt5)

        response = client.post("/audits/run", json=_run_request(candidate.id))

        assert response.status_code == 200
        assert fake_mt5.shutdown_called is True

    def test_unknown_candidate_returns_404_without_ever_connecting(
        self, db_path: Path, registry_path: Path
    ) -> None:
        """`jd-fix-round-9`, G5 (behaviour CHANGED this round -- this
        test previously asserted the OLD behaviour, that connect()/
        shutdown() ran for a nonexistent candidate before the 404; see
        `TestUnknownCandidateFastPathNeverAcquiresLock` below for the
        lock-specific proof): an unknown `candidate_id` is now resolved
        via a cheap SQLite read BEFORE any MT5 connection attempt --
        `run_audit_endpoint()` never even constructs an `MT5Connection`,
        let alone calls `connect()`/`disconnect()`, for a request that
        can never succeed."""
        # No approved_packages row for this candidate_id at all.
        fake_mt5 = _sound_fake_mt5()
        client = _client(db_path, registry_path, fake_mt5)

        response = client.post("/audits/run", json=_run_request(999_999))

        assert response.status_code == 404
        assert fake_mt5.initialize_calls == []
        assert fake_mt5.shutdown_called is False
        conn = db.connect(db_path)
        try:
            assert AuditResultRepository(conn).list_audit_results() == ()
        finally:
            conn.close()

    def test_shutdown_called_after_run_audit_raises(
        self, db_path: Path, registry_path: Path
    ) -> None:
        """`jd-fix-round-9`, C2: this class's own docstring above
        documents "disconnect() runs in finally even when run_audit
        raises", but the G5 fast-path change silently renamed the ONLY
        test that used to prove it (`test_shutdown_called_after_run_audit
        _raises_before_the_fast_path`) into
        `test_unknown_candidate_returns_404_without_ever_connecting`,
        whose whole point is the OPPOSITE case -- never connecting at
        all -- leaving the documented "raises AFTER connect()" contract
        with no assertion anywhere in the suite. Reuses the same
        `_NoAccountInfoFakeMT5`/`AccountInfoUnavailableError` -> 502 path
        `test_502_body_is_generic_for_unreadable_account_info` already
        exercises: `connect()` succeeds first, THEN `run_audit()` raises
        (on the FIRST, pre-provenance `get_account_info()` read, which is
        documented to raise rather than persist a BLOCKED row -- see
        `rtb.audit.runner`'s own module docstring), so `disconnect()`
        must still run in the endpoint's `finally`."""
        candidate, _ = _seed_package(db_path, suffix="shutdown_after_raise")

        class _NoAccountInfoFakeMT5(FakeMT5):
            def account_info(self) -> None:
                return None

        fake_mt5 = _NoAccountInfoFakeMT5()
        client = _client(db_path, registry_path, fake_mt5)

        response = client.post("/audits/run", json=_run_request(candidate.id))

        assert response.status_code == 502
        assert fake_mt5.initialize_calls != []
        assert fake_mt5.shutdown_called is True


class _FailingShutdownFakeMT5(FakeMT5):
    """A `FakeMT5` whose `shutdown()` records the call (so
    `shutdown_called` still proves `disconnect()` genuinely ran) and THEN
    raises -- the teardown-failure half of `phase-8-consolidated-audit`
    C2. `MT5Connection.disconnect()` calls `shutdown()` straight through,
    so this raises out of `disconnect()` itself."""

    def shutdown(self) -> None:
        super().shutdown()
        raise RuntimeError("synthetic MT5 shutdown failure (phase-8-consolidated-audit C2)")


class TestDisconnectFailureNeverDestroysOrMasksTheOutcome:
    """`phase-8-consolidated-audit` C2: `disconnect()` runs in the
    endpoint's `finally`, i.e. AFTER `run_audit()` has already persisted
    its write-once `audit_results` row. A raising `disconnect()` must
    therefore change NOTHING the client observes -- neither by turning a
    stored result into a 5xx, nor by replacing an in-flight `run_audit()`
    exception with the teardown error."""

    def test_disconnect_failure_after_a_successful_run_still_returns_the_result(
        self, db_path: Path, registry_path: Path, caplog: pytest.LogCaptureFixture
    ) -> None:
        candidate, package = _seed_package(
            db_path, suffix="disconnect_after_success", with_baseline=False
        )
        fake_mt5 = _FailingShutdownFakeMT5()
        client = _client(db_path, registry_path, fake_mt5)

        with caplog.at_level(logging.ERROR, logger="rtb.api"):
            response = client.post("/audits/run", json=_run_request(candidate.id))

        assert response.status_code == 200
        body = response.json()
        # The REAL verdict, not a placeholder: the audit ran to completion
        # before the teardown blew up.
        assert body["verdict"] == "BLOCKED"
        assert body["approved_package_id"] == package.id
        assert fake_mt5.shutdown_called is True

        # The persisted row and the response describe the same audit --
        # the client is never left unable to tell "it ran and is stored"
        # from "it never happened".
        conn = db.connect(db_path)
        try:
            rows = AuditResultRepository(conn).list_audit_results()
        finally:
            conn.close()
        assert len(rows) == 1
        assert rows[0].id == body["id"]

        # Suppressed for the client, never silent for the operator.
        error_records = [r for r in caplog.records if r.levelname == "ERROR"]
        assert error_records, "expected an ERROR log record for the swallowed disconnect failure"
        logged = error_records[0].getMessage()
        assert "disconnect" in logged
        assert error_records[0].exc_info is not None, (
            "the disconnect failure must be logged WITH its traceback (logger.exception)"
        )

    def test_disconnect_failure_does_not_mask_an_in_flight_run_audit_error(
        self, db_path: Path, registry_path: Path
    ) -> None:
        """The same `_NoAccountInfoFakeMT5` path
        `test_502_body_is_generic_for_unreadable_account_info` uses --
        `connect()` succeeds, then `run_audit()` raises
        `AccountInfoUnavailableError` -- but with a `disconnect()` that
        also fails. The client must still get that error's own 502
        mapping, never the `RuntimeError` from the `finally`."""
        candidate, _ = _seed_package(db_path, suffix="disconnect_masks_error")

        class _NoAccountInfoFailingShutdownFakeMT5(_FailingShutdownFakeMT5):
            def account_info(self) -> None:
                return None

        fake_mt5 = _NoAccountInfoFailingShutdownFakeMT5()
        client = _client(db_path, registry_path, fake_mt5)

        response = client.post("/audits/run", json=_run_request(candidate.id))

        assert response.status_code == 502
        body = response.json()
        assert body["error"] == "AccountInfoUnavailableError"
        assert body["detail"] == "audit account information unavailable"
        assert fake_mt5.shutdown_called is True


class TestUnknownCandidateFastPathNeverAcquiresLock:
    """`jd-fix-round-9`, G5: the unknown-`candidate_id` fast path must
    also never acquire `_MT5_EXECUTION_LOCK` -- reusing the same
    lock-recording technique `TestConcurrentAuditExecutionsAreSerialized`
    (below) uses, proving the lock is genuinely never taken rather than
    merely taken-and-released quickly."""

    def test_lock_never_acquired_for_unknown_candidate(
        self,
        db_path: Path,
        registry_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        from rtb.api.routes import audits as audits_module

        events: list[str] = []
        # `phase-8-consolidated-audit` C4: the double now implements the
        # BOUNDED-acquire protocol (`acquire(timeout=...)`/`release()`)
        # that `_mt5_execution_lock()` drives, instead of the bare
        # `__enter__`/`__exit__` the endpoint used to call directly. The
        # recorded event names -- and therefore this test's assertion --
        # are deliberately unchanged.
        monkeypatch.setattr(
            audits_module, "_MT5_EXECUTION_LOCK", _RecordingLock(events)
        )

        fake_mt5 = _sound_fake_mt5()
        client = _client(db_path, registry_path, fake_mt5)

        response = client.post("/audits/run", json=_run_request(999_999))

        assert response.status_code == 404
        assert events == []


class TestConcurrentAuditExecutionsAreSerialized:
    """Bugfix, `jd-fix-round-1` FIX-1: the whole connect()->run_audit()->
    disconnect() critical section in `routes/audits.py` must be guarded
    by `_MT5_EXECUTION_LOCK` so two concurrent `POST /audits/run`
    executions never interleave their MT5 calls.

    Deterministic, no threads/sleeps: `_MT5_EXECUTION_LOCK` is swapped
    for a recording context manager, and `FakeMT5.initialize()`/
    `shutdown()` append to the SAME ordered event log. A single request
    then proves the lock is acquired strictly BEFORE `connect()` calls
    `initialize()` and released strictly AFTER `disconnect()` calls
    `shutdown()` -- i.e. the lock spans the ENTIRE critical section, not
    merely part of it. (Before this fix, `routes.audits` had no
    `_MT5_EXECUTION_LOCK` attribute at all, so `monkeypatch.setattr`
    below itself fails closed with an `AttributeError`.)"""

    def test_lock_wraps_the_whole_connect_run_disconnect_section(
        self,
        db_path: Path,
        registry_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        from rtb.api.routes import audits as audits_module

        events: list[str] = []
        monkeypatch.setattr(
            audits_module, "_MT5_EXECUTION_LOCK", _RecordingLock(events)
        )

        candidate, _ = _seed_package(db_path, suffix="lock_order", with_baseline=False)

        class _EventRecordingFakeMT5(FakeMT5):
            def initialize(self, *args: object, **kwargs: object) -> bool:
                events.append("initialize")
                return super().initialize(*args, **kwargs)

            def shutdown(self) -> None:
                events.append("shutdown")
                super().shutdown()

        fake_mt5 = _EventRecordingFakeMT5()
        client = _client(db_path, registry_path, fake_mt5)

        response = client.post("/audits/run", json=_run_request(candidate.id))

        assert response.status_code == 200
        assert events == ["lock_acquired", "initialize", "shutdown", "lock_released"], events


class TestConcurrentAuditExecutionsAreSerializedAcrossRealThreads:
    """C2 (jd-fix-round-2): `TestConcurrentAuditExecutionsAreSerialized`
    above only proves the lock spans ONE request's own critical section
    (via a `monkeypatch`-installed recording double, single thread) -- it
    never proves the lock actually SERIALIZES two independently, truly
    concurrent executions running on separate OS threads. This test
    drives `run_audit_endpoint` directly on two real `threading.Thread`s
    against the REAL, un-monkeypatched `_MT5_EXECUTION_LOCK`.

    Synchronization is a 2-party `threading.Barrier` with a short bounded
    timeout, rendezvoused inside the fake MT5's `initialize()` -- not an
    arbitrary sleep. A `threading.Barrier(2)` only releases once BOTH
    parties have called `wait()`; if the two executions' critical
    sections ever truly overlap, both threads' `initialize()` calls
    reach the barrier concurrently and it releases normally. If
    `_MT5_EXECUTION_LOCK` correctly serializes them, the second thread
    can only start its OWN `connect()`->`initialize()` call after the
    first thread's ENTIRE connect()->run_audit()->disconnect() section
    has already returned and released the lock -- so the barrier's
    single, solo arrival always times out (`BrokenBarrierError`) for
    both calls, every run. A shared, lock-protected concurrency counter
    additionally proves at most 1 execution was ever inside
    `initialize()` at once -- this is the actual pass/fail oracle; the
    barrier only exists to force the interleaving ATTEMPT deterministically
    rather than hoping the OS scheduler happens to overlap two unlocked
    threads within an arbitrary sleep window. This test would FAIL (peak
    concurrency > 1) if `_MT5_EXECUTION_LOCK` were ever replaced with a
    no-op/`contextlib.nullcontext`."""

    def test_two_real_threads_never_overlap_inside_the_lock(
        self, db_path: Path, registry_path: Path
    ) -> None:
        from rtb.api.routes.audits import run_audit_endpoint
        from rtb.registry.loader import load_registry

        candidate_a, _ = _seed_package(db_path, suffix="thread_lock_a", with_baseline=False)
        candidate_b, _ = _seed_package(db_path, suffix="thread_lock_b", with_baseline=False)

        class _ConcurrencyProbe:
            def __init__(self) -> None:
                self._guard = threading.Lock()
                self.active = 0
                self.max_active = 0

            def enter(self) -> None:
                with self._guard:
                    self.active += 1
                    self.max_active = max(self.max_active, self.active)

            def exit(self) -> None:
                with self._guard:
                    self.active -= 1

        probe = _ConcurrencyProbe()
        barrier = threading.Barrier(2)
        rendezvoused_together = threading.Event()

        class _RendezvousFakeMT5(FakeMT5):
            def initialize(self, *args: object, **kwargs: object) -> bool:
                probe.enter()
                try:
                    barrier.wait(timeout=1.0)
                except threading.BrokenBarrierError:
                    pass
                else:
                    # Both threads reached the barrier together -> their
                    # critical sections DID overlap -- the lock failed.
                    rendezvoused_together.set()
                finally:
                    probe.exit()
                return super().initialize(*args, **kwargs)

        fake_mt5 = _RendezvousFakeMT5()
        settings = ApiSettings(
            db_path=db_path, registry_path=registry_path, mt5_api_factory=lambda: fake_mt5
        )
        errors: list[BaseException] = []

        def _run(candidate_id: int) -> None:
            conn = db.connect(db_path)
            try:
                registry = load_registry(registry_path)
                request_body = AuditRunRequestModel(
                    terminal_id="darwinex_demo",
                    candidate_id=candidate_id,
                    window_start_utc=_WINDOW_START,
                    window_end_utc=_WINDOW_END,
                )
                run_audit_endpoint(request_body, conn, registry, settings)
            except BaseException as exc:  # noqa: BLE001 -- captured for the assertion below
                errors.append(exc)
            finally:
                conn.close()

        thread_a = threading.Thread(target=_run, args=(candidate_a.id,))
        thread_b = threading.Thread(target=_run, args=(candidate_b.id,))
        thread_a.start()
        thread_b.start()
        thread_a.join(timeout=30)
        thread_b.join(timeout=30)

        assert not thread_a.is_alive() and not thread_b.is_alive(), "threads did not finish"
        assert not errors, f"unexpected exception(s) from run_audit_endpoint: {errors!r}"
        assert probe.max_active <= 1, (
            f"peak concurrent holders inside initialize() was {probe.max_active}, expected "
            "<= 1 -- _MT5_EXECUTION_LOCK failed to serialize the two executions"
        )
        assert not rendezvoused_together.is_set(), (
            "both executions' initialize() calls rendezvoused inside the barrier "
            "together -- their critical sections overlapped, meaning "
            "_MT5_EXECUTION_LOCK failed to serialize concurrent executions"
        )


class TestLockAcquireTimeoutReturns503:
    """`phase-8-consolidated-audit` C4: `_MT5_EXECUTION_LOCK` is acquired
    with a BOUNDED wait. A request that cannot get in within
    `_MT5_LOCK_ACQUIRE_TIMEOUT_SECONDS` is answered 503 with a generic
    body instead of blocking indefinitely (the holder's `connect()` alone
    can run ~120s) while pinning a threadpool worker and an open SQLite
    connection with no HTTP-level feedback of any kind.

    Drives the REAL, un-monkeypatched lock -- a separate holder thread
    takes it and keeps it until the assertion is done, so the request
    genuinely loses the race rather than being told it did by a double.
    Only the timeout constant is shortened, so the test costs a fraction
    of a second instead of the production bound."""

    def test_request_that_cannot_acquire_the_lock_gets_a_generic_503(
        self,
        db_path: Path,
        registry_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        from rtb.api.routes import audits as audits_module

        candidate, _ = _seed_package(db_path, suffix="lock_timeout", with_baseline=False)
        fake_mt5 = _sound_fake_mt5()
        client = _client(db_path, registry_path, fake_mt5)
        monkeypatch.setattr(audits_module, "_MT5_LOCK_ACQUIRE_TIMEOUT_SECONDS", 0.25)

        holder_acquired = threading.Event()
        release_holder = threading.Event()

        def _hold_the_lock() -> None:
            with audits_module._MT5_EXECUTION_LOCK:
                holder_acquired.set()
                release_holder.wait(timeout=30)

        holder = threading.Thread(target=_hold_the_lock)
        holder.start()
        try:
            assert holder_acquired.wait(timeout=5), "holder thread never took the lock"
            with caplog.at_level(logging.ERROR, logger="rtb.api"):
                response = client.post("/audits/run", json=_run_request(candidate.id))
        finally:
            release_holder.set()
            holder.join(timeout=5)

        assert response.status_code == 503
        body = response.json()
        assert body["detail"] == "audit execution busy"
        # Error hygiene: the 5xx body leaks no filesystem path, no MT5
        # detail, and nothing about the internal lock (spec `web-api`,
        # "5xx Responses Return Generic Error Detail").
        detail = body["detail"]
        assert str(db_path) not in detail
        assert str(registry_path) not in detail
        assert "terminal64.exe" not in detail
        assert "lock" not in detail.lower()
        assert "MT5" not in detail

        # The request never reached MT5 or the database's write path.
        assert fake_mt5.initialize_calls == []
        assert fake_mt5.shutdown_called is False
        conn = db.connect(db_path)
        try:
            assert AuditResultRepository(conn).list_audit_results() == ()
        finally:
            conn.close()

        # ...but the operator gets the full story server-side.
        error_records = [r for r in caplog.records if r.levelname == "ERROR"]
        assert error_records, "expected an ERROR log record for the lock-acquire timeout"
        logged = error_records[0].getMessage()
        assert "lock" in logged
        assert "0.2" in logged  # the actual timeout that elapsed

    def test_lock_is_released_for_the_next_request_after_a_timeout(
        self, db_path: Path, registry_path: Path
    ) -> None:
        """Non-vacuity guard: the bounded acquire must not leave the lock
        held (or permanently poisoned) when it times out or when it
        succeeds. A normal request immediately after the contended one
        above still runs its full audit against the real lock."""
        candidate, package = _seed_package(
            db_path, suffix="lock_after_timeout", with_baseline=False
        )
        fake_mt5 = _sound_fake_mt5()
        client = _client(db_path, registry_path, fake_mt5)

        first = client.post("/audits/run", json=_run_request(candidate.id))
        second = client.post("/audits/run", json=_run_request(candidate.id))

        assert first.status_code == 200
        assert second.status_code == 200
        assert second.json()["approved_package_id"] == package.id


class TestConcurrentReadRequestsSucceed:
    """FIX-2 (VERIFY-THEN-FIX): concurrent requests to a read endpoint
    must all succeed -- per-request SQLite connections opened/closed on
    different anyio threadpool workers must never intermittently raise
    `sqlite3.ProgrammingError`. This test is the regression guard
    regardless of whether `db.connect()` needed a `check_same_thread`
    change to pass it (see the fix report for the verify result)."""

    def test_many_concurrent_get_campaigns_all_return_200(
        self, db_path: Path, registry_path: Path
    ) -> None:
        # Pre-migrate the schema ONCE before any concurrent request --
        # matching a real server, which already has a fully-migrated
        # database before its first request ever arrives. Without this,
        # 20 threads would each independently trigger `db.connect()`'s
        # own `apply_migrations()` on a brand-new, not-yet-created
        # database file, racing each other over schema CREATE
        # statements -- a genuinely different failure mode than the
        # per-request-connection threading question FIX-2 itself is
        # about.
        conn = db.connect(db_path)
        conn.close()

        fake_mt5 = _sound_fake_mt5()
        client = _client(db_path, registry_path, fake_mt5)
        results: list[int] = []
        errors: list[BaseException] = []

        def _call() -> None:
            try:
                response = client.get("/campaigns")
                results.append(response.status_code)
            except BaseException as exc:  # noqa: BLE001 -- capture for the assertion below
                errors.append(exc)

        threads = [threading.Thread(target=_call) for _ in range(20)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=30)

        assert not errors, f"concurrent GET /campaigns raised: {errors!r}"
        assert len(results) == 20
        assert all(status == 200 for status in results), results


class TestMalformedAuditWindowRejected:
    """Bugfix, `jd-fix-round-1` FIX-4: a malformed/non-canonical UTC
    window bound must be rejected with 422 BEFORE any MT5 connect or
    `audit_results` persistence -- never a persisted BLOCKED row full of
    the raw garbage."""

    @pytest.mark.parametrize(
        "malformed_bound",
        [
            "not-a-timestamp",
            "2020-01-01 00:00:00",  # missing 'T'/'Z', space-separated
            "2020-01-01T00:00:00+02:00",  # non-UTC offset
            "2020-01-01T00:00:00.123456Z",  # sub-second precision
            "2020-01-01T00:00:00",  # no timezone at all
        ],
    )
    def test_malformed_window_start_returns_422_and_writes_no_row(
        self, db_path: Path, registry_path: Path, malformed_bound: str
    ) -> None:
        candidate, _ = _seed_package(db_path, suffix="malformed_window", with_baseline=False)
        fake_mt5 = _sound_fake_mt5()
        client = _client(db_path, registry_path, fake_mt5)
        conn = db.connect(db_path)
        try:
            rows_before = len(AuditResultRepository(conn).list_audit_results())
        finally:
            conn.close()

        body = _run_request(candidate.id)
        body["window_start_utc"] = malformed_bound

        response = client.post("/audits/run", json=body)

        assert response.status_code == 422
        assert fake_mt5.initialize_calls == []
        conn = db.connect(db_path)
        try:
            rows_after = len(AuditResultRepository(conn).list_audit_results())
        finally:
            conn.close()
        assert rows_after == rows_before

    def test_valid_canonical_window_still_runs(
        self, db_path: Path, registry_path: Path
    ) -> None:
        candidate, package = _seed_package(db_path, suffix="valid_window", with_baseline=False)
        fake_mt5 = _sound_fake_mt5()
        client = _client(db_path, registry_path, fake_mt5)

        response = client.post("/audits/run", json=_run_request(candidate.id))

        assert response.status_code == 200
        assert response.json()["approved_package_id"] == package.id


def _pass_verdict_fake_mt5() -> FakeMT5:
    """A `FakeMT5` double whose live deal history is a verified anchor
    followed by 30 in-window round-trip trades (25 wins @ +6.0, 5
    losses @ -10.0, evenly interleaved to keep drawdown shallow) --
    net_profit=100.0, gross_profit=150.0, gross_loss=-50.0,
    profit_factor=3.0, trade_count=30 (clears the DEFAULT
    `AuditThresholdConfig.min_trades=30` floor the API endpoint always
    uses, unlike most of `test_audit_runner.py`'s scenarios, which
    override `config` with a lenient `min_trades=1` custom config that
    `POST /audits/run` has no way to inject)."""
    fake = FakeMT5()
    fake._account.trade_mode = 0
    fake._account.balance = 1_100.0  # 1000.0 anchor + 100.0 net profit

    deals: list[_RawDeal] = []
    anchor_time = 1_700_000_000.0
    deals.append(
        _RawDeal(
            ticket=1,
            order=1,
            time=anchor_time,
            symbol="EURUSD",
            type=2,  # DEAL_TYPE_BALANCE
            volume=0.0,
            price=0.0,
            profit=1_000.0,
        )
    )
    ticket = 10
    for i in range(30):
        open_time = anchor_time + 100 + i * 200
        close_time = open_time + 100
        is_loss = (i + 1) % 6 == 0
        profit = -10.0 if is_loss else 6.0
        deals.append(
            _RawDeal(
                ticket=ticket,
                order=ticket,
                time=open_time,
                symbol="EURUSD",
                type=0,
                volume=0.1,
                price=1.1,
                profit=0.0,
                entry=0,
                position_id=100 + i,
            )
        )
        deals.append(
            _RawDeal(
                ticket=ticket + 1,
                order=ticket + 1,
                time=close_time,
                symbol="EURUSD",
                type=1,
                volume=0.1,
                price=1.1,
                profit=profit,
                entry=1,
                position_id=100 + i,
            )
        )
        ticket += 2

    fake._deals = deals
    return fake


def _seed_matching_baseline(db_path: Path, *, strategy_id: str, strategy_version: int) -> None:
    """Insert a 2-round-trip baseline (1 win +150.0, 1 loss -50.0, WITH
    real `balance` values so `max_drawdown_percent` is defined) -- net
    profit 100.0, profit_factor 3.0, matching `_pass_verdict_fake_mt5()`'s
    live window closely enough to stay within every DEFAULT
    `AuditThresholdConfig` tolerance. Unlike `_setup_approved_package()`'s
    own shared baseline helper (which stores `balance=None` for every
    deal, making `max_drawdown_percent` always `None` -- fine for the
    `_NET_PROFIT_ONLY_CONFIG` every other test in this suite uses, but
    unusable for a genuine DEFAULT-config PASS)."""
    conn = db.connect(db_path)
    try:
        backtest = BacktestRepository(conn).create(
            run_hash=f"run_{strategy_id}_pass_verdict",
            strategy_id=strategy_id,
            strategy_version=strategy_version,
            magic_number=900_001,
            symbol="EURUSD",
            timeframe="M15",
            ingested_at_utc="2020-01-01T00:00:00Z",
            total_net_profit=100.0,
            gross_profit=150.0,
            gross_loss=-50.0,
            total_trades=2,
        )
        DealRepository(conn).create_many(
            backtest.id,
            [
                {
                    "seq": 0,
                    "time_utc": "2019-01-01T00:00:00Z",
                    "deal_ticket": 101,
                    "symbol": "EURUSD",
                    "type": "buy",
                    "direction": "in",
                    "volume": 0.1,
                    "price": 1.1,
                    "order_ticket": 201,
                    "commission": 0.0,
                    "swap": 0.0,
                    "profit": 0.0,
                    "balance": 1_000.0,
                    "comment": None,
                },
                {
                    "seq": 1,
                    "time_utc": "2019-01-02T00:00:00Z",
                    "deal_ticket": 102,
                    "symbol": "EURUSD",
                    "type": "sell",
                    "direction": "out",
                    "volume": 0.1,
                    "price": 1.2,
                    "order_ticket": 202,
                    "commission": 0.0,
                    "swap": 0.0,
                    "profit": 150.0,
                    "balance": 1_150.0,
                    "comment": None,
                },
                {
                    "seq": 2,
                    "time_utc": "2019-01-03T00:00:00Z",
                    "deal_ticket": 103,
                    "symbol": "EURUSD",
                    "type": "sell",
                    "direction": "in",
                    "volume": 0.1,
                    "price": 1.2,
                    "order_ticket": 203,
                    "commission": 0.0,
                    "swap": 0.0,
                    "profit": 0.0,
                    "balance": 1_150.0,
                    "comment": None,
                },
                {
                    "seq": 3,
                    "time_utc": "2019-01-04T00:00:00Z",
                    "deal_ticket": 104,
                    "symbol": "EURUSD",
                    "type": "buy",
                    "direction": "out",
                    "volume": 0.1,
                    "price": 1.1,
                    "order_ticket": 204,
                    "commission": 0.0,
                    "swap": 0.0,
                    "profit": -50.0,
                    "balance": 1_100.0,
                    "comment": None,
                },
            ],
        )
        BaselineRepository(conn).approve(
            strategy_id=strategy_id,
            backtest_id=backtest.id,
            analytics_json="{}",
            created_at_utc="2020-01-01T00:00:00Z",
        )
        conn.commit()
    finally:
        conn.close()


class TestSuccessfulPassVerdictThroughEndpoint:
    """FIX-8: a genuinely EVALUATED (non-BLOCKED) verdict through
    `POST /audits/run`, using the DEFAULT `AuditThresholdConfig` the
    endpoint always applies (`min_trades=30`, all four default
    tolerances gated) -- `TestBlockedVerdictIsSuccessful` already covers
    the BLOCKED case; this covers the PASS/FAIL "real evaluation"
    response shape, which had no HTTP-level test before."""

    def test_pass_verdict_returns_200_with_expected_body(
        self, db_path: Path, registry_path: Path
    ) -> None:
        candidate, package = _seed_package(db_path, suffix="pass_verdict", with_baseline=False)
        _seed_matching_baseline(
            db_path, strategy_id=candidate.lineage_strategy_id, strategy_version=1
        )

        fake_mt5 = _pass_verdict_fake_mt5()
        client = _client(db_path, registry_path, fake_mt5)
        window_start = _iso(1_700_000_050.0)
        window_end = _iso(1_700_006_100.0)

        response = client.post(
            "/audits/run",
            json={
                "terminal_id": "darwinex_demo",
                "candidate_id": candidate.id,
                "window_start_utc": window_start,
                "window_end_utc": window_end,
            },
        )

        assert response.status_code == 200
        body = response.json()
        assert body["verdict"] == "PASS"
        assert body["blocked_reason"] is None
        assert body["approved_package_id"] == package.id
        assert body["terminal_id"] == "darwinex_demo"
        assert body["account_kind"] == "demo"
        # `deal_count` is the full audited window's deal ROW count (both
        # open and close legs of all 30 round trips), NOT the gated
        # `trade_count` (30 closes) `config.min_trades` checks internally.
        assert body["deal_count"] == 60
        assert isinstance(body["comparison"], dict)


class TestGenericErrorDetailAndServerSideLogging:
    """Spec `web-api`, requirements "5xx Responses Return Generic Error
    Detail" and "Server-Side Logging of Full Exception Detail": every
    5xx body is a generic string with no filesystem path or MT5
    diagnostic code, 4xx bodies stay descriptive, and every exception is
    logged server-side with its full detail regardless of the HTTP body
    shown."""

    def test_503_body_is_generic_with_no_registry_path(
        self, db_path: Path, registry_path: Path
    ) -> None:
        candidate, _ = _seed_package(db_path, suffix="generic_503")
        fake_mt5 = FakeMT5(initialize_result=False)
        client = _client(db_path, registry_path, fake_mt5)

        response = client.post("/audits/run", json=_run_request(candidate.id))

        assert response.status_code == 503
        body = response.json()
        assert body["detail"] == "audit terminal unavailable"
        assert "terminal64.exe" not in body["detail"]
        assert str(registry_path) not in body["detail"]
        assert body["error"] == "TerminalConnectFailedError"

    def test_502_body_is_generic_for_unreadable_account_info(
        self, db_path: Path, registry_path: Path
    ) -> None:
        candidate, _ = _seed_package(db_path, suffix="generic_502")

        class _NoAccountInfoFakeMT5(FakeMT5):
            def account_info(self) -> None:
                return None

        fake_mt5 = _NoAccountInfoFakeMT5()
        client = _client(db_path, registry_path, fake_mt5)

        response = client.post("/audits/run", json=_run_request(candidate.id))

        assert response.status_code == 502
        body = response.json()
        assert body["detail"] == "audit account information unavailable"
        assert body["error"] == "AccountInfoUnavailableError"

    def test_history_unavailable_error_maps_to_generic_502(
        self, db_path: Path, registry_path: Path
    ) -> None:
        """Bugfix, `jd-fix-round-5` FIX-1(b): `HistoryUnavailableError`
        (and its `MarketDataUnavailableError` counterpart) now has a
        registered `app.py` handler mapping it to a generic 502, mirroring
        `AccountInfoUnavailableError` above -- defense-in-depth for any
        consumer path that still lets it propagate uncaught.

        NOT triggerable through the real `POST /audits/run` route any
        more: `rtb.audit.runner.run_audit()` itself now catches
        `HistoryUnavailableError` around its `get_deals()` call and folds
        it into a persisted BLOCKED `AuditResult` (200 response, verdict
        BLOCKED) -- see `TestHistoryUnavailableBlocks` in
        `test_audit_runner.py` for that path's own coverage. Proven here
        instead via a throwaway probe route mounted on the SAME real
        `FastAPI` app instance this test's `TestClient` serves, which
        exercises the actual registered exception handler through a
        genuine HTTP request/response cycle rather than reaching into
        `app.exception_handlers` as a bare dict."""
        from rtb.mt5client.history import HistoryUnavailableError

        fake_mt5 = _sound_fake_mt5()
        client = _client(db_path, registry_path, fake_mt5)
        app = client.app

        @app.get("/_test_only/raise_history_unavailable")
        def _raise_history_unavailable() -> None:
            raise HistoryUnavailableError("synthetic IPC failure (jd-fix-round-5 test only)")

        response = client.get("/_test_only/raise_history_unavailable")

        assert response.status_code == 502
        body = response.json()
        assert body["detail"] == "audit history data unavailable"
        assert body["error"] == "HistoryUnavailableError"

    def test_market_data_unavailable_error_maps_to_generic_502(
        self, db_path: Path, registry_path: Path
    ) -> None:
        """`jd-fix-round-6`, R2-5: the sibling `MarketDataUnavailableError`
        handler registered alongside `HistoryUnavailableError` above was
        left untested -- mirrors the same throwaway-probe-route technique
        for `MarketDataUnavailableError` specifically."""
        from rtb.mt5client.market import MarketDataUnavailableError

        fake_mt5 = _sound_fake_mt5()
        client = _client(db_path, registry_path, fake_mt5)
        app = client.app

        @app.get("/_test_only/raise_market_data_unavailable")
        def _raise_market_data_unavailable() -> None:
            raise MarketDataUnavailableError("synthetic IPC failure (jd-fix-round-6 test only)")

        response = client.get("/_test_only/raise_market_data_unavailable")

        assert response.status_code == 502
        body = response.json()
        assert body["detail"] == "audit market data unavailable"
        assert body["error"] == "MarketDataUnavailableError"

    def test_403_detail_stays_descriptive(
        self, db_path: Path, registry_path: Path
    ) -> None:
        candidate, _ = _seed_package(db_path, suffix="descriptive_403")
        fake_mt5 = _sound_fake_mt5()
        client = _client(db_path, registry_path, fake_mt5)

        response = client.post(
            "/audits/run", json=_run_request(candidate.id, terminal_id="research_one")
        )

        assert response.status_code == 403
        assert "research_one" in response.json()["detail"]

    def test_5xx_exception_is_logged_as_error_with_full_detail(
        self, db_path: Path, registry_path: Path, caplog: pytest.LogCaptureFixture
    ) -> None:
        candidate, _ = _seed_package(db_path, suffix="logged_503")
        fake_mt5 = FakeMT5(initialize_result=False)
        client = _client(db_path, registry_path, fake_mt5)

        with caplog.at_level(logging.ERROR, logger="rtb.api"):
            response = client.post("/audits/run", json=_run_request(candidate.id))

        assert response.status_code == 503
        error_records = [r for r in caplog.records if r.levelname == "ERROR"]
        assert error_records, "expected an ERROR log record for the 5xx response"
        full_message = error_records[0].getMessage()
        assert "TerminalConnectFailedError" in full_message
        assert "code=" in full_message  # full diagnostic detail, not the generic body

    def test_4xx_exception_is_logged_as_warning(
        self, db_path: Path, registry_path: Path, caplog: pytest.LogCaptureFixture
    ) -> None:
        candidate, _ = _seed_package(db_path, suffix="logged_403")
        fake_mt5 = _sound_fake_mt5()
        client = _client(db_path, registry_path, fake_mt5)

        with caplog.at_level(logging.WARNING, logger="rtb.api"):
            response = client.post(
                "/audits/run", json=_run_request(candidate.id, terminal_id="research_one")
            )

        assert response.status_code == 403
        warning_records = [r for r in caplog.records if r.levelname == "WARNING"]
        assert warning_records, "expected a WARNING log record for the 4xx response"
        assert "TerminalModeRejectedError" in warning_records[0].getMessage()

    def test_422_validation_error_is_logged_as_warning_with_unchanged_body(
        self, db_path: Path, registry_path: Path, caplog: pytest.LogCaptureFixture
    ) -> None:
        """Bugfix, `jd-fix-round-1` FIX-A: spec `web-api`, scenario "4xx
        exception is also logged" -- a 422 `RequestValidationError`
        (malformed window bound) must ALSO emit an `rtb.api` WARNING log
        record, not just the domain exceptions wired through
        `_json_error_handler`. The 422 response body/status are the
        stock FastAPI validation shape, completely unchanged (this is
        also `TestMalformedAuditWindowRejected`'s regression target for
        status code -- this test additionally proves the log
        side-effect)."""
        candidate, _ = _seed_package(db_path, suffix="logged_422")
        fake_mt5 = _sound_fake_mt5()
        client = _client(db_path, registry_path, fake_mt5)
        body = _run_request(candidate.id)
        body["window_start_utc"] = "not-a-timestamp"

        with caplog.at_level(logging.WARNING, logger="rtb.api"):
            response = client.post("/audits/run", json=body)

        assert response.status_code == 422
        assert fake_mt5.initialize_calls == []
        response_body = response.json()
        assert "detail" in response_body
        assert isinstance(response_body["detail"], list)  # stock FastAPI validation shape
        warning_records = [r for r in caplog.records if r.levelname == "WARNING"]
        assert warning_records, "expected a WARNING log record for the 422 response"
        assert "RequestValidationError" in warning_records[0].getMessage()


class TestEntrypointLoopbackOnly:
    """Task 6.2: `python -m rtb.api` binds loopback only, with no
    `--host` flag -- host is a hardcoded module constant."""

    def test_loopback_host_constant(self) -> None:
        assert api_main._LOOPBACK_HOST == "127.0.0.1"

    def test_no_host_flag_exists(self) -> None:
        with pytest.raises(SystemExit):
            api_main._parse_args(["--db", "x", "--registry", "y", "--host", "0.0.0.0"])


class TestEntrypointRefusesMissingPaths:
    """`phase-8-consolidated-audit` C1: `python -m rtb.api` fails CLOSED
    on a `--db`/`--registry` path that does not exist, instead of serving.

    The hazard is specifically fail-OPEN, not a crash: `sqlite3.connect()`
    CREATES a missing file, and `rtb.api.deps.get_conn` calls
    `rtb.storage.db.connect()` per request -- so a mistyped `--db` used
    to bring up a perfectly "healthy" server backed by a brand-new empty
    database, answering every list endpoint 200 `[]` and every detail
    endpoint 404 (exactly like a real, empty install), while littering
    the typo location with `.db`/`.db-wal`/`.db-shm` files. Each test
    below therefore asserts BOTH that the process refused to serve AND
    that nothing was created on disk."""

    @pytest.fixture
    def never_serve(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """`uvicorn.run` must never be reached by the refusal tests --
        and if the guard ever regressed, this turns a hung test suite
        (a real server bound to a real port) into a clean failure."""

        def _must_not_serve(*args: object, **kwargs: object) -> None:
            raise AssertionError("uvicorn.run() was reached despite an invalid path")

        monkeypatch.setattr(api_main.uvicorn, "run", _must_not_serve)

    def test_missing_db_path_refuses_to_serve_and_creates_no_database(
        self, tmp_path: Path, registry_path: Path, never_serve: None
    ) -> None:
        missing_db = tmp_path / "mistyped.db"

        with pytest.raises(SystemExit) as excinfo:
            api_main.main(["--db", str(missing_db), "--registry", str(registry_path)])

        message = str(excinfo.value)
        assert "--db" in message
        assert str(missing_db) in message
        assert not missing_db.exists()
        # No `.db`, `.db-wal` or `.db-shm` left behind at the typo path.
        assert list(tmp_path.glob("mistyped.db*")) == []

    def test_missing_registry_path_refuses_to_serve(
        self, tmp_path: Path, never_serve: None
    ) -> None:
        db_path = tmp_path / "rtb.db"
        conn = db.connect(db_path)
        conn.close()
        missing_registry = tmp_path / "mistyped.yaml"

        with pytest.raises(SystemExit) as excinfo:
            api_main.main(["--db", str(db_path), "--registry", str(missing_registry)])

        message = str(excinfo.value)
        assert "--registry" in message
        assert str(missing_registry) in message
        assert not missing_registry.exists()

    def test_existing_paths_still_start_the_loopback_server(
        self, tmp_path: Path, registry_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Non-vacuity guard: the startup check must reject ONLY absent
        paths. A real (even completely empty, freshly-migrated) database
        plus a real registry still starts the server exactly as before --
        emptiness is legitimate data, never a configuration error."""
        db_path = tmp_path / "rtb.db"
        conn = db.connect(db_path)
        conn.close()
        served: list[tuple[object, object]] = []

        def _record_run(app: object, **kwargs: object) -> None:
            served.append((app, kwargs))

        monkeypatch.setattr(api_main.uvicorn, "run", _record_run)

        api_main.main(
            [
                "--db",
                str(db_path),
                "--registry",
                str(registry_path),
                "--port",
                "8123",
                "--read-only",
            ]
        )

        assert len(served) == 1
        _, kwargs = served[0]
        assert kwargs["host"] == "127.0.0.1"
        assert kwargs["port"] == 8123

    def test_zero_byte_database_refuses_to_serve_and_is_not_migrated(
        self, tmp_path: Path, registry_path: Path, never_serve: None
    ) -> None:
        """`phase-8-round2` C1 at the ENTRYPOINT level. The previous
        round closed the missing-file door; a 0-byte file walked straight
        through the adjacent one and reproduced the identical symptom --
        an executed probe confirmed `rtb.storage.db.connect()` migrated
        such a file into a 15-table database, which the server would then
        have served as if it were the operator's real one."""
        empty_db = tmp_path / "rtb.db"
        empty_db.touch()

        with pytest.raises(SystemExit) as excinfo:
            api_main.main(["--db", str(empty_db), "--registry", str(registry_path)])

        message = str(excinfo.value)
        assert "--db" in message
        assert str(empty_db) in message
        assert "--init-db" in message  # C3: the refusal names its remedy
        assert empty_db.stat().st_size == 0  # never migrated in place

    def test_corrupt_registry_refuses_to_serve(
        self, tmp_path: Path, never_serve: None
    ) -> None:
        """`phase-8-round2` C2 at the ENTRYPOINT level. A malformed
        `terminals.yaml` used to start the server and then explode ONCE
        PER REQUEST inside `get_registry`'s per-request
        `load_registry()`, so the operator met the corrupt file one
        failed audit at a time."""
        db_path = tmp_path / "rtb.db"
        db.connect(db_path).close()
        corrupt_registry = tmp_path / "terminals.yaml"
        corrupt_registry.write_text("terminals: [\n  - id: darwinex_demo\n", encoding="utf-8")

        with pytest.raises(SystemExit) as excinfo:
            api_main.main(["--db", str(db_path), "--registry", str(corrupt_registry)])

        message = str(excinfo.value)
        assert "--registry" in message
        assert str(corrupt_registry) in message
        assert "could not be loaded" in message


class TestEntrypointRefusesAnOccupiedPort:
    """`python -m rtb.api` says the port is taken BEFORE building the app.

    Uvicorn already refuses, correctly. What it does not do is say so
    legibly: it builds the app first, so the operator reads

        INFO:     Application startup complete.
        ERROR:    [Errno 10048] error while attempting to bind ...

    top to bottom -- a successful start followed by an errno. The
    observed reaction is to run the command again, which prints the same
    two lines. That is what prompted this guard.

    Almost always the cause is an instance of this very command already
    serving, in which case nothing is wrong and the answer is to open the
    URL. The message leads with that.
    """

    @pytest.fixture
    def occupied(self):
        """A real listening socket on an OS-assigned free port.

        Port 0 rather than a hard-coded one: a fixed port would make this
        test fail for whoever happens to be running something there, and
        this suite must not depend on the machine's port map.
        """
        import socket

        holder = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        holder.bind((api_main._LOOPBACK_HOST, 0))
        holder.listen(1)
        try:
            yield holder.getsockname()[1]
        finally:
            holder.close()

    def test_it_refuses_before_the_app_is_ever_built(
        self, occupied: int, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """BEFORE `create_app()`, which opens the database and resolves
        the presentation assets. None of that is worth doing for a
        process that cannot listen -- and a `create_app` reached here
        would mean the check moved below it."""

        def _must_not_build(*args: object, **kwargs: object) -> None:
            raise AssertionError("create_app() was reached despite an occupied port")

        monkeypatch.setattr(api_main, "create_app", _must_not_build)
        monkeypatch.setattr(
            api_main.uvicorn,
            "run",
            lambda *a, **k: (_ for _ in ()).throw(
                AssertionError("uvicorn.run() was reached despite an occupied port")
            ),
        )
        db_path = tmp_path / "research.db"
        db.connect(db_path).close()
        registry_path = tmp_path / "terminals.yaml"
        registry_path.write_text(
            yaml.safe_dump({"terminals": []}, sort_keys=False), encoding="utf-8"
        )

        with pytest.raises(SystemExit) as excinfo:
            api_main.main(
                [
                    "--db", str(db_path),
                    "--registry", str(registry_path),
                    "--port", str(occupied),
                    "--read-only",
                ]
            )
        message = str(excinfo.value)
        assert f"{api_main._LOOPBACK_HOST}:{occupied} is already in use" in message
        # The sentence an operator acts on, not merely the errno.
        assert "ALREADY RUNNING" in message
        assert f"http://{api_main._LOOPBACK_HOST}:{occupied}/reports/index.html" in message

    def test_a_free_port_is_not_refused(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The other side, so the guard is a discrimination rather than a
        refusal to start at all.

        `SO_REUSEADDR` is deliberately unset in the probe: on Windows it
        lets a bind SUCCEED against an actively listening socket, which
        would make the check above pass silently in exactly the case it
        exists for. This test would not notice that; the one above is
        what pins it, by holding a real listener.
        """
        import socket

        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as finder:
            finder.bind((api_main._LOOPBACK_HOST, 0))
            free_port = finder.getsockname()[1]

        served: dict[str, object] = {}
        monkeypatch.setattr(
            api_main.uvicorn, "run", lambda app, **kwargs: served.update(kwargs)
        )
        db_path = tmp_path / "research.db"
        db.connect(db_path).close()
        registry_path = tmp_path / "terminals.yaml"
        registry_path.write_text(
            yaml.safe_dump({"terminals": []}, sort_keys=False), encoding="utf-8"
        )

        api_main.main(
            [
                "--db", str(db_path),
                "--registry", str(registry_path),
                "--port", str(free_port),
                "--read-only",
            ]
        )
        assert served["port"] == free_port


class TestEntrypointInitDb:
    """`phase-8-round2` C3: `--init-db` is the shipped, explicit way to
    create the initial database.

    It exists because C1 tightened `validate_paths()` (a 0-byte or
    non-RTB `--db` is now refused rather than migrated in place) while
    `rtb/api/__main__.py` remained the ONLY CLI entrypoint under
    `backend/src/rtb` -- leaving a first-time operator with a refusal and
    no sanctioned command to satisfy it. The flag never weakens the
    default: it is opt-in, and it is TERMINAL (create, then exit), so no
    single invocation can both create a database and serve it."""

    @pytest.fixture
    def never_serve(self, monkeypatch: pytest.MonkeyPatch) -> None:
        def _must_not_serve(*args: object, **kwargs: object) -> None:
            raise AssertionError("uvicorn.run() was reached during --init-db")

        monkeypatch.setattr(api_main.uvicorn, "run", _must_not_serve)

    def test_creates_a_migrated_database_and_never_serves(
        self, tmp_path: Path, never_serve: None
    ) -> None:
        new_db = tmp_path / "rtb.db"

        api_main.main(["--db", str(new_db), "--init-db"])

        assert new_db.exists()
        conn = sqlite3.connect(str(new_db))
        try:
            version = conn.execute("PRAGMA user_version").fetchone()[0]
            tables = {
                row[0]
                for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
            }
        finally:
            conn.close()
        assert version == latest_version()
        assert "strategies" in tables

    def test_the_created_database_is_then_accepted_by_the_startup_gate(
        self, tmp_path: Path, registry_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The point of the whole flag: what `--init-db` produces is
        exactly what `validate_paths()` demands. Without this, C1's
        refusal would point at a command whose output it also refused.

        `--port` IS SUPPLIED, and must be by any test that drives the
        serve path. `main()` now probes the port before building the app,
        so a test relying on the 8010 default would pass or fail
        depending on what happens to be listening on the machine -- this
        one did, the moment that probe landed. A test that calls `main()`
        owns its port exactly as it owns its `--db`.
        """
        import socket

        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as finder:
            finder.bind((api_main._LOOPBACK_HOST, 0))
            free_port = finder.getsockname()[1]

        new_db = tmp_path / "rtb.db"
        served: list[object] = []
        monkeypatch.setattr(
            api_main.uvicorn, "run", lambda app, **kwargs: served.append(kwargs)
        )

        api_main.main(["--db", str(new_db), "--init-db"])
        api_main.main(
            [
                "--db", str(new_db),
                "--registry", str(registry_path),
                "--port", str(free_port),
                "--read-only",
            ]
        )

        assert len(served) == 1

    def test_migrates_the_zero_byte_file_c1_refuses_to_serve(
        self, tmp_path: Path, never_serve: None
    ) -> None:
        """The operator's way OUT of the C1 refusal. `--init-db` is
        deliberately willing to adopt a 0-byte file (SQLite treats it as
        a new database) -- refusing it here too would leave the C1
        message pointing at a command that also refuses."""
        empty_db = tmp_path / "rtb.db"
        empty_db.touch()

        api_main.main(["--db", str(empty_db), "--init-db"])

        conn = sqlite3.connect(str(empty_db))
        try:
            assert conn.execute("PRAGMA user_version").fetchone()[0] == latest_version()
        finally:
            conn.close()

    def test_refuses_a_file_that_is_not_a_database(
        self, tmp_path: Path, never_serve: None
    ) -> None:
        """Adopting a 0-byte file is one thing; overwriting somebody
        else's data is another. `sqlite3` raising here is the right
        outcome, surfaced as a clean operator message."""
        occupied = tmp_path / "rtb.db"
        occupied.write_bytes(b"somebody else's file")

        with pytest.raises(SystemExit) as excinfo:
            api_main.main(["--db", str(occupied), "--init-db"])

        assert str(occupied) in str(excinfo.value)
        assert occupied.read_bytes() == b"somebody else's file"

    def test_refuses_a_foreign_database_whose_tables_carry_rtb_names(
        self, tmp_path: Path, never_serve: None
    ) -> None:
        """`phase-8-round2` R2: comparing table NAMES alone is not enough.

        A foreign database whose tables happen to be named like RTB's
        leaves the name difference empty and would sail through. Because
        `apply_migrations()` commits each migration in its own
        transaction, the early ones would COMMIT into that file before a
        later one collided -- leaving RTB tables permanently injected
        while the refusal message claimed nothing was created.
        `user_version` closes it: RTB stamps a non-zero version with its
        first migration, so tables + version 0 means the file was never
        written by this project."""
        impostor = tmp_path / "impostor.db"
        conn = sqlite3.connect(str(impostor))
        try:
            conn.execute("CREATE TABLE campaigns (unrelated TEXT)")
            conn.commit()
        finally:
            conn.close()
        before = impostor.read_bytes()

        with pytest.raises(SystemExit) as excinfo:
            api_main.main(["--db", str(impostor), "--init-db"])

        message = str(excinfo.value)
        assert "schema version 0" in message
        assert "refusing to initialize" in message
        assert impostor.read_bytes() == before  # byte-identical, nothing injected

    def test_refuses_a_foreign_sqlite_database_and_leaves_it_untouched(
        self, tmp_path: Path, never_serve: None
    ) -> None:
        """`phase-8-round2` R2: a SQLite database belonging to a
        DIFFERENT application has `user_version = 0`, which is exactly the
        state `--init-db` adopted -- so it migrated RTB's 15 tables into
        somebody else's file IN PLACE and exited 0 reporting "initialized
        at schema version 14". Measured before the fix: the file came back
        with 16 tables, `invoices` still among them. The refusal must
        leave the file byte-identical."""
        foreign = tmp_path / "accounting.db"
        conn = sqlite3.connect(str(foreign))
        try:
            conn.execute("CREATE TABLE invoices (id INTEGER PRIMARY KEY, total REAL)")
            conn.execute("INSERT INTO invoices (id, total) VALUES (1, 42.0)")
            conn.commit()
        finally:
            conn.close()
        before = foreign.read_bytes()

        with pytest.raises(SystemExit) as excinfo:
            api_main.main(["--db", str(foreign), "--init-db"])

        message = str(excinfo.value)
        assert "invoices" in message
        assert "refusing to initialize" in message
        assert foreign.read_bytes() == before  # byte-identical, nothing injected
        conn = sqlite3.connect(str(foreign))
        try:
            tables = {
                row[0]
                for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
            }
        finally:
            conn.close()
        assert tables == {"invoices"}

    def test_re_initializing_a_real_rtb_database_stays_idempotent(
        self, tmp_path: Path, never_serve: None
    ) -> None:
        """Non-vacuity boundary for the foreign-database refusal: it must
        turn away another application's tables WITHOUT turning away this
        project's own already-initialized database."""
        db_path = tmp_path / "rtb.db"

        api_main.main(["--db", str(db_path), "--init-db"])
        api_main.main(["--db", str(db_path), "--init-db"])

        conn = sqlite3.connect(str(db_path))
        try:
            assert conn.execute("PRAGMA user_version").fetchone()[0] == latest_version()
        finally:
            conn.close()

    def test_refuses_a_database_newer_than_this_build_with_a_clean_message(
        self, tmp_path: Path, never_serve: None
    ) -> None:
        """`phase-8-round2` R2: `db_connect()` -> `apply_migrations()`
        raises `SchemaDowngradeError` (a `StorageError`, which is neither
        `sqlite3.Error` nor `OSError`) for a database written by a newer
        build, so it escaped `_init_db`'s handler as a RAW TRACEBACK --
        the only refusal in this flag that was not an operator-facing
        `SystemExit`."""
        future_db = tmp_path / "rtb.db"
        conn = sqlite3.connect(str(future_db))
        try:
            conn.execute(f"PRAGMA user_version = {latest_version() + 85}")
            conn.commit()
        finally:
            conn.close()

        with pytest.raises(SystemExit) as excinfo:
            api_main.main(["--db", str(future_db), "--init-db"])

        message = str(excinfo.value)
        assert "refusing to initialize" in message
        assert "forward-only" in message
        assert str(future_db) in message

    def test_refuses_a_directory(self, tmp_path: Path, never_serve: None) -> None:
        directory = tmp_path / "rtb.db"
        directory.mkdir()

        with pytest.raises(SystemExit) as excinfo:
            api_main.main(["--db", str(directory), "--init-db"])

        assert "is a directory" in str(excinfo.value)

    def test_registry_is_not_required_with_init_db(self, tmp_path: Path) -> None:
        """`--init-db` only touches the database, so demanding a registry
        for it would be theatre."""
        args = api_main._parse_args(["--db", str(tmp_path / "rtb.db"), "--init-db"])

        assert args.init_db is True
        assert args.registry is None

    def test_registry_is_still_required_for_serving(self, tmp_path: Path) -> None:
        """Non-vacuity guard for the argparse change: dropping
        `required=True` from `--registry` must NOT let a registry-less
        server start."""
        with pytest.raises(SystemExit) as excinfo:
            api_main._parse_args(["--db", str(tmp_path / "rtb.db")])

        assert excinfo.value.code == 2  # argparse's own usage-error exit code
