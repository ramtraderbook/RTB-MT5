"""The ACTUAL initial full-window IS drive retains its own evidence.

These tests run the production `rtb.orchestrator.driver` step through the real
`run_candidate_pipeline`, with only the tester boundary faked -- and that fake now
supplies REAL native bytes for its scripted report, because the extension refuses
a run whose retained bytes do not parse to the report being ingested. The
reporting sink is deliberately unrelated: absent in one case, exploding in
another, and in both the evidence is unaffected.

The tick terminal is built in `tmp_path` from the shared
`_make_terminal_dir_for_pinning()` fixture rather than read from
`backend/tests/fixtures/tick_terminal`, so this module is self-contained; the
tests that read that checked-in tree are the ones the environment must supply.
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
import sqlite3
import tempfile
from datetime import date, datetime
from pathlib import Path
from types import SimpleNamespace

import pytest

from rtb.backtest_snapshot_contract import (
    Availability,
    BacktestSnapshot,
    RichAnalysis,
    RunRole,
    rich_content_sha256,
    snapshot_content_sha256,
)
from rtb.campaign.states import CandidateState
from rtb.native_report import parse_report_bytes
from rtb.orchestrator import driver
from rtb.orchestrator.driver import run_candidate_pipeline
from rtb.orchestrator.errors import UnsupportedEntryStateError
from rtb.reporting import ReportWriter
from rtb.storage import backtest_snapshots, db, final_results_report
from rtb.storage.backtest_snapshots import (
    SnapshotAssociation,
    SnapshotEvidenceError,
    record_snapshot,
    snapshot_identity_rows,
    snapshot_projection,
)
from rtb.storage.campaigns import CandidateRepository
from rtb.storage.errors import StorageError
from rtb.storage.final_results_report import role_snapshots
from rtb.storage.ingest import CandidateStageBinding, IngestResult, StrategyBinding
from tests.test_api_final_results import _candidate
from tests.test_backtest_snapshot import render_native_report
from tests.test_backtest_snapshot_storage import _write as _snapshot_write
from tests.test_orchestrator_driver import (
    _SAFE_USAGE,
    FakeTester,
    _approved_target,
    _artifacts,
    _configs,
    _make_profitable_report,
    _make_terminal_dir_for_pinning,
    _now_fn_factory,
    _setup,
)


@pytest.fixture
def conn() -> sqlite3.Connection:
    connection = db.connect(":memory:")
    try:
        yield connection
    finally:
        connection.close()


class _ExplodingSink:
    """A reporting sink that fails every way a renderer can, AFTER recording the call.

    Recording before raising is what lets a test tell "the emitter never reached the
    sink" from "the sink failed and the failure was absorbed": both leave the
    database and the candidate state untouched, and only the recorded call
    distinguishes them.
    """

    def __init__(self) -> None:
        self.calls: list[tuple[str, dict[str, object]]] = []

    def __getattr__(self, name: str):
        if not name.startswith("emit_"):
            raise AttributeError(name)

        def explode(*_args: object, **kwargs: object) -> object:
            self.calls.append((name, kwargs))
            raise RuntimeError(f"report sink refused {name}")

        return explode


class _RecordingSink:
    """Records every BACKTEST emission the driver attempts, delegating when given a sink.

    The driver wraps each emission in a bare `except Exception` that logs and
    continues, so an emitter that never reaches its sink looks exactly like a drive
    that produced nothing. Counting calls is what turns that back into a failure.
    `inner` is a REAL sink when a test needs to know whether a page landed on disk;
    without it the emission is recorded and nothing is written. Aggregate, robustness
    and approval emissions are not recorded here -- this class exists for the ONE
    stage whose payload changed.
    """

    def __init__(self, *, inner: object | None = None) -> None:
        self.inner = inner
        self.emissions: list[tuple[str, dict[str, object]]] = []

    def emit_backtest(self, report, identity, **kwargs):
        self.emissions.append((identity.stage, kwargs))
        if self.inner is None:
            return SimpleNamespace(page_path=Path("unwritten"))
        return self.inner.emit_backtest(report, identity, **kwargs)

    def emit_grid(self, summary):
        if self.inner is None:
            return SimpleNamespace(page_path=Path("unwritten"))
        return self.inner.emit_grid(summary)

    def backtest_emissions(self, stage: str) -> list[dict[str, object]]:
        """The recorded keyword payloads of ONE stage's backtest emissions."""
        return [kwargs for emitted, kwargs in self.emissions if emitted == stage]


def _smoke_ready(conn: sqlite3.Connection, name: str):
    return _setup(conn, name=name, entry_state=CandidateState.SMOKE_TEST_PASSED)


def _drive(conn: sqlite3.Connection, *, campaign, candidate, strategy, deps,
           terminal_dir: Path | None = None):
    """The production entry point, with a self-contained tick tree."""
    return run_candidate_pipeline(
        conn,
        approved=_approved_target(),
        campaign=campaign,
        candidate=candidate,
        strategy=strategy,
        artifacts=_artifacts(),
        configs=_configs(),
        usage=_SAFE_USAGE,
        now_fn=_now_fn_factory(),
        tick_pin_terminal_dir=terminal_dir or _tick_terminal(),
        oos_spend_confirmed=True,
        deps=deps,
    )


_TICK_SCRATCH: Path | None = None


def _tick_terminal() -> Path:
    """One synthetic tick tree, built in the test-owned temp area.

    The drive refuses to run without a real `bases/<Server>/ticks/<SYMBOL>` file,
    so the tree is built here rather than read from the checked-in fixture: this
    module must not depend on a directory outside its own source tree.
    """
    global _TICK_SCRATCH
    if _TICK_SCRATCH is None:
        _TICK_SCRATCH = Path(tempfile.mkdtemp(prefix="rtb-u2-tick-"))
    return _make_terminal_dir_for_pinning(_TICK_SCRATCH)


def _extension_rows(conn: sqlite3.Connection) -> list[tuple]:
    return conn.execute(
        "SELECT stage,role,attempt_identity,backtest_id,run_identity,report_sha256,"
        "raw_report FROM backtest_snapshots ORDER BY id"
    ).fetchall()


def _committed_in_sample_run(conn: sqlite3.Connection, candidate) -> tuple[int, str]:
    """The in-sample run and canonical identity the drive COMMITTED, read back.

    Read from the persisted rows rather than assumed: `candidate_backtests` names
    which backtest was this candidate's in-sample run, and that row's immutable
    `run_hash` is the identity any entry must restate to be this run's own.
    """
    evidence = conn.execute(
        "SELECT backtest_id FROM candidate_backtests WHERE candidate_id=? AND stage='in-sample'",
        (candidate.id,),
    ).fetchone()
    assert evidence is not None, "the in-sample run was never bound to its candidate"
    backtest_id = int(evidence[0])
    stored = conn.execute(
        "SELECT run_hash FROM backtests WHERE id=?", (backtest_id,)
    ).fetchone()
    assert stored is not None, "the bound in-sample backtest row is absent"
    return backtest_id, str(stored[0])


# --------------------------------------------------------------------------- #
# The happy path, with and without reporting
# --------------------------------------------------------------------------- #


def test_reopens_committed_initial_is_without_redispatching_the_tester(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    path = tmp_path / "resume.db"
    conn = db.connect(path)
    campaign, candidate, strategy, _ = _smoke_ready(conn, "u2_is_resume")
    binding = StrategyBinding(strategy.strategy_id, strategy.version, strategy.magic_number,
                              "EURUSD", "M15")
    fake = FakeTester([_make_profitable_report(), _make_profitable_report()])
    kwargs = dict(
        approved=_approved_target(), campaign=campaign, candidate=candidate, binding=binding,
        params={}, artifacts=_artifacts(), configs=_configs(), usage=_SAFE_USAGE,
        now_fn=_now_fn_factory(), deps=fake.deps(),
    )
    original = driver.record_backtest_result

    def fail_after_ingest(*_args: object, **_kwargs: object) -> object:
        assert conn.execute("SELECT COUNT(*) FROM backtest_snapshots").fetchone() == (1,)
        raise RuntimeError("synthetic fault after ingest commit")

    monkeypatch.setattr(driver, "record_backtest_result", fail_after_ingest)
    with pytest.raises(RuntimeError, match="after ingest commit"):
        driver._step_smoke_test_passed(conn, **kwargs)
    assert len(fake.calls) == 1
    assert CandidateRepository(conn).get(candidate.candidate_id).state == (
        CandidateState.SMOKE_TEST_PASSED.value
    )
    first_rows = conn.execute("SELECT id, run_hash FROM backtests").fetchall()
    first_snapshots = conn.execute(
        "SELECT backtest_id, snapshot_content_sha256, raw_report FROM backtest_snapshots"
    ).fetchall()
    conn.close()

    monkeypatch.setattr(driver, "record_backtest_result", original)
    reopened = db.connect(path)
    try:
        resumed_candidate = CandidateRepository(reopened).get(candidate.candidate_id)
        driver._step_smoke_test_passed(reopened, **{**kwargs, "candidate": resumed_candidate})
        assert len(fake.calls) == 1
        assert CandidateRepository(reopened).get(candidate.candidate_id).state == (
            CandidateState.BACKTESTED.value
        )
        assert reopened.execute("SELECT id, run_hash FROM backtests").fetchall() == first_rows
        assert reopened.execute(
            "SELECT backtest_id, snapshot_content_sha256, raw_report FROM backtest_snapshots"
        ).fetchall() == first_snapshots
    finally:
        reopened.close()


@pytest.mark.parametrize("tamper", ["foreign", "tampered", "incomplete"])
def test_retained_initial_is_evidence_fails_closed_before_tester(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, tamper: str,
) -> None:
    path = tmp_path / f"negative-{tamper}.db"
    conn = db.connect(path)
    campaign, candidate, strategy, _ = _smoke_ready(conn, f"u2_is_{tamper}")
    binding = StrategyBinding(strategy.strategy_id, strategy.version, strategy.magic_number,
                              "EURUSD", "M15")
    first_fake = FakeTester([_make_profitable_report()])
    kwargs = dict(
        approved=_approved_target(), campaign=campaign, candidate=candidate, binding=binding,
        params={}, artifacts=_artifacts(), configs=_configs(), usage=_SAFE_USAGE,
        now_fn=_now_fn_factory(), deps=first_fake.deps(),
    )
    monkeypatch.setattr(
        driver, "record_backtest_result",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(RuntimeError("stop after ingest")),
    )
    with pytest.raises(RuntimeError, match="stop after ingest"):
        driver._step_smoke_test_passed(conn, **kwargs)
    conn.close()

    reopened = db.connect(path)
    try:
        reopened.execute("DROP TRIGGER backtest_snapshots_no_update")
        if tamper == "foreign":
            reopened.execute(
                "UPDATE backtest_snapshots SET candidate_id='foreign-candidate'"
            )
        elif tamper == "tampered":
            reopened.execute("UPDATE backtest_snapshots SET raw_report=x'00'")
        else:
            reopened.execute("DROP TRIGGER backtest_snapshots_no_delete")
            reopened.execute("DELETE FROM backtest_snapshots")
        reopened.commit()
        resumed = CandidateRepository(reopened).get(candidate.candidate_id)
        second_fake = FakeTester([_make_profitable_report()])
        with pytest.raises(SnapshotEvidenceError):
            driver._step_smoke_test_passed(
                reopened, **{**kwargs, "candidate": resumed, "deps": second_fake.deps()}
            )
        assert len(second_fake.calls) == 0
        assert resumed.state == CandidateState.SMOKE_TEST_PASSED.value
    finally:
        reopened.close()


def test_resume_scopes_initial_projection_when_same_run_has_foreign_extension(
    conn: sqlite3.Connection, monkeypatch: pytest.MonkeyPatch,
) -> None:
    campaign, candidate, strategy, _ = _smoke_ready(conn, "u2_is_scoped_resume")
    binding = StrategyBinding(strategy.strategy_id, strategy.version, strategy.magic_number,
                              "EURUSD", "M15")
    fake = FakeTester([_make_profitable_report()])
    kwargs = dict(
        approved=_approved_target(), campaign=campaign, candidate=candidate, binding=binding,
        params={}, artifacts=_artifacts(), configs=_configs(), usage=_SAFE_USAGE,
        now_fn=_now_fn_factory(), deps=fake.deps(),
    )
    monkeypatch.setattr(
        driver, "record_backtest_result",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(RuntimeError("stop after ingest")),
    )
    with pytest.raises(RuntimeError, match="stop after ingest"):
        driver._step_smoke_test_passed(conn, **kwargs)
    monkeypatch.undo()
    backtest_id, run_identity = _committed_in_sample_run(conn, candidate)
    foreign = _candidate(conn, campaign.id, "u2_is_scoped_foreign",
                         lineage_strategy_id=strategy.strategy_id)
    # A second role under another candidate is a valid extension of this canonical run.
    first_record = snapshot_identity_rows(conn, backtest_id)[0]
    run_view = SimpleNamespace(
        conn=conn, binding=binding,
        stage=CandidateStageBinding(
            candidate_id=candidate.id, stage="in-sample",
            recorded_at_utc=first_record.recorded_at_utc, inputs_json="{}",
            evaluation_from_utc=campaign.train_start_utc,
            evaluation_to_utc=driver._in_sample_upper_bound(campaign).isoformat(),
        ),
        candidate_id=candidate.candidate_id, candidate_db_id=candidate.id,
    )
    foreign_snapshot = _snapshot_write(
        run_view, first_record.raw_report, role=RunRole.SELECTED_IS,
        attempt="foreign-attempt", candidate_id=foreign.candidate_id,
    )
    record_snapshot(conn, backtest_id=backtest_id, candidate_db_id=foreign.id,
                    recorded_at_utc="2020-03-01T00:00:00Z", write=foreign_snapshot,
                    expected_stage="in-sample")
    report, reused = driver._retained_initial_is_report(
        conn, campaign=campaign, candidate=candidate, binding=binding, params={},
    )
    assert report.metrics.total_trades > 0
    assert reused.backtest_id == backtest_id
    exact = snapshot_projection(
        conn, backtest_id,
        association=SnapshotAssociation(
            role=RunRole.INITIAL_IS, stage="in-sample", attempt_identity=None,
            candidate_id=candidate.candidate_id, run_identity=run_identity,
        ),
    )
    assert exact["available"] is True
    with pytest.raises(SnapshotEvidenceError, match="parameters do not match"):
        driver._retained_initial_is_report(
            conn, campaign=campaign, candidate=candidate, binding=binding,
            params={"period": 99},
        )
    contradictory_campaign = dataclasses.replace(
        campaign, train_end_utc="2021-02-01T00:00:00Z",
    )
    with pytest.raises(SnapshotEvidenceError, match="window end does not match"):
        driver._retained_initial_is_report(
            conn, campaign=contradictory_campaign, candidate=candidate,
            binding=binding, params={},
        )


def test_resume_refuses_rehashed_contradictory_initial_context(
    conn: sqlite3.Connection, monkeypatch: pytest.MonkeyPatch,
) -> None:
    campaign, candidate, strategy, _ = _smoke_ready(conn, "u2_is_context_resume")
    binding = StrategyBinding(strategy.strategy_id, strategy.version, strategy.magic_number,
                              "EURUSD", "M15")
    fake = FakeTester([_make_profitable_report()])
    kwargs = dict(
        approved=_approved_target(), campaign=campaign, candidate=candidate, binding=binding,
        params={}, artifacts=_artifacts(), configs=_configs(), usage=_SAFE_USAGE,
        now_fn=_now_fn_factory(), deps=fake.deps(),
    )
    monkeypatch.setattr(
        driver, "record_backtest_result",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(RuntimeError("stop after ingest")),
    )
    with pytest.raises(RuntimeError, match="stop after ingest"):
        driver._step_smoke_test_passed(conn, **kwargs)
    monkeypatch.undo()
    backtest_id, run_identity = _committed_in_sample_run(conn, candidate)
    row = snapshot_identity_rows(conn, backtest_id)[0]
    raw_snapshot, raw_rich = conn.execute(
        "SELECT snapshot_json, rich_json FROM backtest_snapshots WHERE id=?", (row.id,)
    ).fetchone()
    snapshot = BacktestSnapshot.model_validate_json(raw_snapshot)
    rich = RichAnalysis.model_validate_json(raw_rich)
    contradiction = snapshot.context.configured_start.model_copy(
        update={
            "value": "1999-01-01T00:00:00Z",
            "status": Availability.AVAILABLE,
            "source_ref": "test:contradictory-context",
        }
    )
    mutated_snapshot = snapshot.model_copy(
        update={
            "context": snapshot.context.model_copy(update={"configured_start": contradiction})
        }
    )
    mutated_rich = rich.model_copy(
        update={"snapshot_content_sha256": snapshot_content_sha256(mutated_snapshot)}
    )
    conn.execute("DROP TRIGGER backtest_snapshots_no_update")
    conn.execute(
        "UPDATE backtest_snapshots SET snapshot_json=?, rich_json=?, "
        "snapshot_content_sha256=?, rich_content_sha256=? WHERE id=?",
        (
            mutated_snapshot.model_dump_json(), mutated_rich.model_dump_json(),
            snapshot_content_sha256(mutated_snapshot), rich_content_sha256(mutated_rich), row.id,
        ),
    )
    conn.commit()
    projection = snapshot_projection(
        conn, backtest_id,
        association=SnapshotAssociation(
            role=RunRole.INITIAL_IS, stage="in-sample", attempt_identity=None,
            candidate_id=candidate.candidate_id, run_identity=run_identity,
        ),
    )
    assert projection["available"] is True
    with pytest.raises(SnapshotEvidenceError, match="window start does not match"):
        driver._retained_initial_is_report(
            conn, campaign=campaign, candidate=candidate, binding=binding, params={},
        )
    assert len(fake.calls) == 1
    assert CandidateRepository(conn).get(candidate.candidate_id).state == (
        CandidateState.SMOKE_TEST_PASSED.value
    )


def test_initial_run_persists_its_extension_without_a_report_sink(conn: sqlite3.Connection) -> None:
    campaign, candidate, strategy, _ = _smoke_ready(conn, "u2_is_nosink")
    _drive(conn, campaign=campaign, candidate=candidate, strategy=strategy,
           deps=FakeTester([_make_profitable_report()]).deps())

    rows = _extension_rows(conn)
    assert len(rows) == 1
    stage, role, _attempt, backtest_id, run_identity, digest, raw = rows[0]
    assert (stage, role) == ("in-sample", "initial_is")
    # The repository maps the stored '' sentinel back to an absent attempt.
    assert snapshot_identity_rows(conn, backtest_id)[0].attempt_identity is None
    stored = conn.execute("SELECT run_hash FROM backtests WHERE id=?", (backtest_id,)).fetchone()
    assert stored == (run_identity,)
    assert digest == hashlib.sha256(raw).hexdigest()
    projection = snapshot_projection(conn, backtest_id)
    assert projection["available"] is True
    assert projection["identity"]["role"] == "initial_is"
    assert projection["identity"]["attempt_identity"] is None
    assert projection["evidence"]["raw_report_byte_length"] == len(raw)
    assert {group["key"] for group in projection["groups"]} >= {"economy", "trades", "risk"}


def test_a_raising_report_sink_cannot_change_the_retained_evidence(
    conn: sqlite3.Connection,
) -> None:
    campaign, candidate, strategy, _ = _smoke_ready(conn, "u2_is_sink")
    sink = _ExplodingSink()
    deps = dataclasses.replace(
        FakeTester([_make_profitable_report()]).deps(), report_sink=sink
    )
    _drive(conn, campaign=campaign, candidate=candidate, strategy=strategy, deps=deps)

    rows = _extension_rows(conn)
    assert len(rows) == 1
    assert rows[0][0] == "in-sample" and rows[0][1] == "initial_is"
    assert snapshot_projection(conn, rows[0][3])["available"] is True
    # The run itself still advanced, so a rendering failure cost nothing but the page.
    assert CandidateRepository(conn).get(candidate.candidate_id).state != (
        CandidateState.SMOKE_TEST_PASSED.value
    )
    # AND THE FAILURE WAS A REAL ONE OVER THE REAL PAYLOAD: the in-sample emission
    # reached the failing sink carrying THIS run's own committed `initial_is` entry.
    # Without this, an emitter that quietly stopped reading the extension and a sink
    # that was never reached at all would look identical from here.
    backtest_id, run_identity = _committed_in_sample_run(conn, candidate)
    carried = [
        kwargs["role_snapshot"]
        for name, kwargs in sink.calls
        if name == "emit_backtest" and "role_snapshot" in kwargs
    ]
    assert len(carried) == 1, sink.calls
    assert isinstance(carried[0], dict)
    assert carried[0]["role"] == "initial_is"
    assert carried[0]["backtest_id"] == backtest_id
    assert carried[0]["run_identity"] == run_identity


def test_only_the_initial_full_window_stage_produces_the_extension(
    conn: sqlite3.Connection,
) -> None:
    campaign, candidate, strategy, _ = _smoke_ready(conn, "u2_is_roles")
    _drive(conn, campaign=campaign, candidate=candidate, strategy=strategy,
           deps=FakeTester([_make_profitable_report()]).deps())

    assert {row[0] for row in _extension_rows(conn)} == {"in-sample"}
    assert {row[1] for row in _extension_rows(conn)} == {"initial_is"}
    assert snapshot_projection(conn, _extension_rows(conn)[0][3])["identity"][
        "attempt_identity"
    ] is None
    # The initial run IS bound to its candidate stage, and no other stage gained an
    # extension: the selected-IS and final-OOS producers are a separate, later
    # integration.
    bound = {row[0] for row in conn.execute("SELECT DISTINCT stage FROM candidate_backtests")}
    assert "in-sample" in bound
    assert len(_extension_rows(conn)) == 1


def test_the_extension_survives_a_close_and_reopen(tmp_path: Path) -> None:
    path = tmp_path / "drive.db"
    connection = db.connect(path)
    try:
        campaign, candidate, strategy, _ = _smoke_ready(connection, "u2_is_reopen")
        _drive(connection, campaign=campaign, candidate=candidate, strategy=strategy,
               deps=FakeTester([_make_profitable_report()]).deps(),
               terminal_dir=_make_terminal_dir_for_pinning(tmp_path))
        rows = _extension_rows(connection)
        assert len(rows) == 1
        backtest_id, digest = rows[0][3], rows[0][5]
    finally:
        connection.close()

    reopened = db.connect(path)
    try:
        stored = snapshot_identity_rows(reopened, backtest_id)
        assert len(stored) == 1
        assert stored[0].report_sha256 == digest
        assert hashlib.sha256(stored[0].raw_report).hexdigest() == digest
        assert stored[0].snapshot_created_at_utc.endswith("Z")
        assert stored[0].recorded_at_utc.endswith("Z")
        projection = snapshot_projection(reopened, backtest_id)
        assert projection["available"] is True
        assert projection["evidence"]["persisted_generations"] == 1
        assert projection["panels"]
        assert projection["notes"]
        # The drive records ONLY what it evidences. The execution model and the
        # authentication are NOT inferred from the run role, the path or the pinned
        # profile, and the clock provenance is named rather than assumed.
        context = projection["context"]
        assert context["model"]["status"] == "unavailable"
        assert context["model"]["value"] is None
        assert context["model"]["reason"] == "execution_model_is_not_evidenced_by_this_run"
        assert context["authentication"]["value"] is None
        assert context["authentication"]["status"] == "unavailable"
        assert context["risk_sizing"]["value"] is None
        assert context["timeframe"]["value"] == "M15"
        assert context["configured_clock"]["value"] == "declared_campaign_window_utc"
        assert context["configured_start"]["value"].endswith("Z")
        assert context["observed_clock"]["value"] == "broker_server_naive_unknown_offset"

        # The existing 19-field summary travelled WITH the durable association, and
        # its time fields carry the dispatch's own declared window and the naive
        # broker clock of this fake dispatch's report -- never a UTC guess and never
        # the deposit reported as the first trade.
        summary = projection["summary"]
        assert summary["available"] is True
        assert len(summary["values"]) == 15 and len(summary["timestamps"]) == 4
        values = {item["field"]: item for item in summary["values"]}
        stamps = {item["field"]: item for item in summary["timestamps"]}
        assert values["trade_count"]["population"] == "closing_deal_rows"
        assert all(item["clock"] == "broker_server_naive_unknown_offset"
                   for item in summary["timestamps"])
        assert not stamps["first_trade_at"]["value"].endswith("Z")
        assert summary["time_context"]["clock"] == "broker_server_naive_unknown_offset"
        # The MEASURED window is the one this dispatch was given, at the calendar
        # granularity the identity carries -- the same window `measured_window_days`
        # divides by, and deliberately not the campaign's UTC-declared pair.
        assert summary["time_context"]["window_from"] == "2020-01-01"
        assert summary["time_context"]["window_to"] == "2021-01-01"
        assert summary["time_context"]["window_status"] == "available"
        assert summary["time_context"]["window_reason"] == "dispatch_supplied_measured_window"
        # The declared campaign window is a DIFFERENT fact and keeps its own UTC text.
        assert context["configured_start"]["value"] != summary["time_context"]["window_from"]
    finally:
        reopened.close()


# --------------------------------------------------------------------------- #
# Refusals keep the run's own state honest
# --------------------------------------------------------------------------- #


def test_a_refused_extension_stops_the_drive_without_writing_anything(
    conn: sqlite3.Connection, monkeypatch: pytest.MonkeyPatch,
) -> None:
    campaign, candidate, strategy, _ = _smoke_ready(conn, "u2_is_refused")

    def refuse(**_kwargs: object) -> object:
        raise SnapshotEvidenceError(
            "the retained native bytes do not parse to the report being ingested"
        )

    monkeypatch.setattr(driver, "_initial_is_snapshot_write", refuse)
    with pytest.raises(SnapshotEvidenceError):
        _drive(conn, campaign=campaign, candidate=candidate, strategy=strategy,
               deps=FakeTester([_make_profitable_report()]).deps())

    for table in ("backtests", "deals", "backtest_snapshots", "candidate_backtests"):
        assert conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone() == (0,), table
    assert CandidateRepository(conn).get(candidate.candidate_id).state == (
        CandidateState.SMOKE_TEST_PASSED.value
    )


def test_missing_native_bytes_are_never_silently_skipped(
    conn: sqlite3.Connection, tmp_path: Path,
) -> None:
    """The refusal that a path-only fake used to slip past, now enforced twice."""
    with pytest.raises(FileNotFoundError):
        driver._retained_report_bytes(tmp_path / "absent.htm")

    campaign, candidate, strategy, _ = _smoke_ready(conn, "u2_is_missing")

    def vanished_report(*_args: object, **_kwargs: object) -> Path:
        return tmp_path / "never-written.htm"

    deps = dataclasses.replace(
        FakeTester([_make_profitable_report()]).deps(),
        run_backtest_fn=vanished_report,
    )
    with pytest.raises(FileNotFoundError):
        _drive(conn, campaign=campaign, candidate=candidate, strategy=strategy, deps=deps)

    for table in ("backtests", "backtest_snapshots"):
        assert conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone() == (0,), table
    assert CandidateRepository(conn).get(candidate.candidate_id).state == (
        CandidateState.SMOKE_TEST_PASSED.value
    )


def test_bytes_that_describe_another_measurement_are_refused(
    conn: sqlite3.Connection, tmp_path: Path,
) -> None:
    """A stale or foreign file beside a fresh dispatch is the failure this catches."""
    campaign, candidate, strategy, _ = _smoke_ready(conn, "u2_is_stale")
    scripted = _make_profitable_report()
    foreign = _make_profitable_report(n_trades=7)
    path = tmp_path / "stale-report.htm"
    path.write_bytes(render_native_report(foreign))

    deps = dataclasses.replace(
        FakeTester([scripted]).deps(),
        run_backtest_fn=lambda *_a, **_k: path,
        parse_report_fn=lambda _path: parse_report_bytes(render_native_report(scripted)),
    )
    with pytest.raises(SnapshotEvidenceError):
        _drive(conn, campaign=campaign, candidate=candidate, strategy=strategy, deps=deps)
    assert conn.execute("SELECT COUNT(*) FROM backtest_snapshots").fetchone() == (0,)
    # The truthful alternative succeeds, proving the refusal was about the mismatch
    # and not about the dispatch being unrunnable.
    _drive(conn, campaign=campaign, candidate=candidate, strategy=strategy,
           deps=FakeTester([scripted]).deps())
    assert len(_extension_rows(conn)) == 1


def test_a_repeated_drive_converges_on_one_extension(conn: sqlite3.Connection) -> None:
    campaign, candidate, strategy, _ = _smoke_ready(conn, "u2_is_replay")
    deps = FakeTester([_make_profitable_report()]).deps()
    _drive(conn, campaign=campaign, candidate=candidate, strategy=strategy, deps=deps)
    first = _extension_rows(conn)
    assert len(first) == 1
    # A SECOND drive either re-enters the persisted state or refuses a terminal one;
    # in neither case is this run's evidence duplicated or rewritten.
    try:
        _drive(conn, campaign=campaign, candidate=candidate, strategy=strategy, deps=deps)
    except UnsupportedEntryStateError:
        pass
    assert _extension_rows(conn) == first


def test_professional_role_identity_is_expressible_at_the_same_seam() -> None:
    """The contract and repository accommodate all three roles (U2 produces one)."""
    from rtb.backtest_snapshot_contract import RunRole, SnapshotIdentity

    assert {role.value for role in RunRole} == {"initial_is", "selected_is", "final_oos"}
    for role in RunRole:
        identity = SnapshotIdentity(
            candidate_id="candidate-x", run_identity="run-x", stage="in-sample", role=role,
        )
        assert identity.role is role


# --------------------------------------------------------------------------- #
# A failure INSIDE ingestion rolls back the run, not just the extension
# --------------------------------------------------------------------------- #


def _report_with_opening(n_trades: int = 40):
    """The shared profitable fake PLUS the leading deposit row a real report has.

    `_make_profitable_report` carries no opening pair, so ingestion writes no
    `backtest_openings` row at all; this variant renders one, which is what makes
    the opening association part of the transaction whose rollback is asserted
    below.
    """
    return dataclasses.replace(
        _make_profitable_report(n_trades=n_trades),
        opening_balance=10000.0,
        opening_balance_at=datetime(2020, 1, 1),
    )


def test_a_failure_inside_the_ingestion_transaction_rolls_back_everything(
    conn: sqlite3.Connection, monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
) -> None:
    """The failure lands AFTER the run/deals/opening rows, INSIDE the transaction.

    The refusal covered by `test_a_refused_extension_stops_the_drive_without_writing
    _anything` happens BEFORE ingestion opens its transaction. This one is the
    harder case the atomicity claim is really about: by the time the retained
    extension is recorded, the `backtests` row, its `deals` and its opening pair
    are already written, and the failure must still leave the database exactly as
    it was -- including the candidate and drive state, which the drive records
    AFTER ingestion returns. Nothing here swallows the error: the injected failure
    propagates unchanged, so the drive's own honest outcome is preserved.
    """
    campaign, candidate, strategy, _ = _smoke_ready(conn, "u2_is_insidetx")
    before = {
        table: conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
        for table in ("backtests", "deals", "backtest_openings", "backtest_snapshots",
                      "candidate_backtests", "transition_log", "oos_results")
    }
    state_before = CandidateRepository(conn).get(candidate.candidate_id).state
    observed: dict[str, int] = {}

    def explode(connection: sqlite3.Connection, **_kwargs: object) -> object:
        # The premise, asserted from INSIDE the transaction rather than assumed: the
        # run and its rows are already written on THIS connection and are not yet
        # committed.
        observed["backtests"] = connection.execute(
            "SELECT COUNT(*) FROM backtests"
        ).fetchone()[0]
        observed["deals"] = connection.execute("SELECT COUNT(*) FROM deals").fetchone()[0]
        observed["openings"] = connection.execute(
            "SELECT COUNT(*) FROM backtest_openings"
        ).fetchone()[0]
        observed["in_transaction"] = int(connection.in_transaction)
        raise StorageError("injected failure inside the ingestion transaction")

    monkeypatch.setattr("rtb.storage.ingest.record_snapshot", explode)
    # A REAL SINK rooted in `tmp_path`, so "no page was written" is an assertion about
    # the filesystem rather than an inference: the only thing that can write a report
    # page is the sink, and it is never called.
    fake = FakeTester([_report_with_opening()])
    reports_root = tmp_path / "reports"
    sink = _RecordingSink(inner=ReportWriter(root=reports_root))
    deps = dataclasses.replace(fake.deps(), report_sink=sink)
    with pytest.raises(StorageError):
        _drive(conn, campaign=campaign, candidate=candidate, strategy=strategy, deps=deps)

    assert observed == {
        "backtests": 1, "deals": 80, "openings": 1, "in_transaction": 1,
    }, observed
    for table, expected in before.items():
        assert conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] == expected, table
    assert CandidateRepository(conn).get(candidate.candidate_id).state == state_before
    assert state_before == CandidateState.SMOKE_TEST_PASSED.value
    # THE REPORT IS EMITTED LAST, so a rolled-back ingest presents NOTHING: the sink
    # was never reached, the reports root was never created -- no page and no PARTIAL
    # page -- and this one in-sample dispatch was attempted exactly once, with no
    # retry and no extra dispatch.
    assert sink.emissions == []
    assert not reports_root.exists()
    assert len(fake.calls) == 1

    # The truthful retry then succeeds: the rollback left no half-written run, no
    # stale association and no poisoned identity behind. The injected failure is
    # lifted here on purpose -- a retry still under it would prove nothing.
    monkeypatch.undo()
    _drive(conn, campaign=campaign, candidate=candidate, strategy=strategy,
           deps=FakeTester([_report_with_opening()]).deps())
    assert conn.execute("SELECT COUNT(*) FROM backtest_snapshots").fetchone() == (1,)
    assert CandidateRepository(conn).get(candidate.candidate_id).state != (
        CandidateState.SMOKE_TEST_PASSED.value
    )


# --------------------------------------------------------------------------- #
# The report is emitted FROM the run this step committed
# --------------------------------------------------------------------------- #


def test_the_in_sample_report_receives_the_run_this_step_just_committed(
    conn: sqlite3.Connection,
) -> None:
    """The page is emitted AFTER ingestion, carrying THAT run's own extension.

    The ordering is the substance of the change and it is asserted rather than
    assumed: the entry the sink receives names the `backtest_id` and the
    `run_identity` this same drive COMMITTED, values that only exist once
    `ingest_report()` has returned. A page emitted before ingestion could not
    have named them at all.
    """
    campaign, candidate, strategy, _ = _smoke_ready(conn, "u2_is_commit")
    sink = _RecordingSink()
    fake = FakeTester([_make_profitable_report()])
    deps = dataclasses.replace(fake.deps(), report_sink=sink)
    _drive(conn, campaign=campaign, candidate=candidate, strategy=strategy, deps=deps)

    # THE OPERATION ITSELF IS UNCHANGED, asserted beside the payload so this unit
    # cannot be read as having altered what is measured: the FIRST dispatch of a
    # drive entering at `SMOKE_TEST_PASSED` IS the initial in-sample run, and it
    # covers the full declared train window, clamped to the day strictly before the
    # out-of-sample period exactly as before. The dispatch count is deliberately not
    # pinned here -- the legacy route continues into its optimization grid, which
    # reuses the same window -- while the rollback test below pins the count where
    # "no extra dispatch" is the property under test.
    assert fake.calls, "no backtest was dispatched at all"
    assert fake.calls[0].from_date == date(2020, 1, 1)
    assert fake.calls[0].to_date == date(2021, 1, 1)

    backtest_id, run_identity = _committed_in_sample_run(conn, candidate)
    carried = sink.backtest_emissions("in-sample")
    assert len(carried) == 1, carried
    entry = carried[0]["role_snapshot"]
    assert isinstance(entry, dict)
    assert entry["role"] == "initial_is"
    assert entry["stage"] == "in-sample"
    assert entry["availability"] == "available"
    assert entry["scoped_candidate_id"] == candidate.candidate_id
    assert entry["scoped_candidate_db_id"] == candidate.id
    assert entry["backtest_id"] == backtest_id
    assert entry["run_identity"] == run_identity
    assert entry["attempt_identity"] is None
    assert entry["scoped_attempt_identity"] is None
    assert entry["snapshot"]["available"] is True
    assert entry["snapshot"]["identity"]["role"] == "initial_is"
    assert entry["snapshot"]["identity"]["attempt_identity"] is None
    # NO OTHER STAGE WAS HANDED A PAYLOAD. The keyword is forwarded only when a
    # caller supplied one, so every stage that has no role entry -- and every
    # pre-existing sink -- keeps the exact call shape it always had.
    for stage, kwargs in sink.emissions:
        if stage != "in-sample":
            assert "role_snapshot" not in kwargs, (stage, kwargs)


def test_the_carried_entry_agrees_with_the_public_projection_after_reopen(
    tmp_path: Path,
) -> None:
    """Close/reopen: the same committed record read back through the PUBLIC projection.

    No handmade DTO stands in for the service. The drive commits a real database
    file, and the entry the sink carried is compared against a fresh
    `role_snapshots()` read over a NEWLY opened connection -- the same pure,
    SELECT-only reader the API dossier and the standalone page consume.
    """
    path = tmp_path / "u2-is-carried.db"
    connection = db.connect(path)
    try:
        campaign, candidate, strategy, _ = _smoke_ready(connection, "u2_is_carried")
        sink = _RecordingSink()
        deps = dataclasses.replace(
            FakeTester([_make_profitable_report()]).deps(), report_sink=sink
        )
        _drive(connection, campaign=campaign, candidate=candidate, strategy=strategy,
               deps=deps, terminal_dir=_make_terminal_dir_for_pinning(tmp_path))
        carried = sink.backtest_emissions("in-sample")[0]["role_snapshot"]
        candidate_db_id, candidate_public_id = candidate.id, candidate.candidate_id
    finally:
        connection.close()

    assert isinstance(carried, dict)
    reopened = db.connect(path)
    try:
        published = role_snapshots(
            reopened,
            candidate_db_id=candidate_db_id,
            candidate_public_id=candidate_public_id,
        )
    finally:
        reopened.close()

    assert {entry["role"] for entry in published["roles"]} == {
        "initial_is", "selected_is", "final_oos",
    }
    # EXACTLY ONE ROLE IS AVAILABLE, and it is the initial one: the selected-IS and
    # final-OOS roles are present in the block and are NOT what this run is served.
    assert [
        entry["role"] for entry in published["roles"] if entry["availability"] == "available"
    ] == ["initial_is"]
    served = next(entry for entry in published["roles"] if entry["role"] == "initial_is")
    assert served["backtest_id"] == carried["backtest_id"]
    assert served["run_identity"] == carried["run_identity"]
    assert served["scoped_candidate_id"] == carried["scoped_candidate_id"]
    assert served["scoped_candidate_db_id"] == carried["scoped_candidate_db_id"]
    assert served["snapshot"]["identity"] == carried["snapshot"]["identity"]
    assert served["snapshot"]["evidence"] == carried["snapshot"]["evidence"]


def test_the_committed_read_refuses_every_entry_that_is_not_this_run(
    conn: sqlite3.Connection, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Candidate, run and row mismatches all REFUSE, never substituting another role.

    Exercised directly because the refusal has to be observable WITHOUT a page: an
    entry that merely sorted first, that belonged to another run, or that named
    another candidate is exactly what must never reach `emit_backtest()`. Every
    `None` below is a refusal over a real committed run the read DOES answer for,
    which is what keeps a broken read from passing as a refusal.
    """
    campaign, candidate, strategy, _ = _smoke_ready(conn, "u2_is_read")
    _drive(conn, campaign=campaign, candidate=candidate, strategy=strategy,
           deps=FakeTester([_make_profitable_report()]).deps())
    backtest_id, run_identity = _committed_in_sample_run(conn, candidate)
    exact = IngestResult(backtest_id=backtest_id, created=True, run_hash=run_identity)

    carried = driver._committed_initial_is_role_snapshot(
        conn, candidate=candidate, ingested=exact
    )
    assert carried is not None
    assert carried["role"] == "initial_is"
    assert carried["role"] not in {"selected_is", "final_oos"}
    assert carried["snapshot"]["identity"]["role"] == "initial_is"
    assert carried["backtest_id"] == backtest_id

    # A DIFFERENT run identity over the SAME row is not this run's evidence.
    assert driver._committed_initial_is_role_snapshot(
        conn,
        candidate=candidate,
        ingested=IngestResult(backtest_id=backtest_id, created=True, run_hash="0" * 64),
    ) is None
    # A DIFFERENT backtest row is not this run's evidence.
    assert driver._committed_initial_is_role_snapshot(
        conn,
        candidate=candidate,
        ingested=IngestResult(
            backtest_id=backtest_id + 1, created=True, run_hash=run_identity
        ),
    ) is None
    # A SLUG THAT NAMES NO ROW OF THIS CANDIDATE: the scope refusal carries NO role
    # values at all -- not this candidate's, and not any other's.
    assert driver._committed_initial_is_role_snapshot(
        conn,
        candidate=dataclasses.replace(candidate, candidate_id="not-this-candidate"),
        ingested=exact,
    ) is None
    # The read is not merely broken: the real pair still answers.
    assert driver._committed_initial_is_role_snapshot(
        conn, candidate=candidate, ingested=exact
    ) is not None

    # AN UNAVAILABLE ENTRY FOR THIS SAME RUN IS ACCEPTED, and this is the half the read
    # used to drop: a legacy run's entry states the ONE honest reason the extension is
    # missing, and refusing it made the page claim nobody had supplied one. The absence
    # comes from the SOURCE's own constructor through the public projection -- the
    # extension table is write-once, so the READ is redirected rather than a row, a
    # trigger or a schema being touched.
    _redirect_initial_is_to_the_legacy_absence(monkeypatch)
    unavailable = driver._committed_initial_is_role_snapshot(
        conn, candidate=candidate, ingested=exact
    )
    assert unavailable is not None
    assert unavailable["role"] == "initial_is"
    assert unavailable["stage"] == "in-sample"
    assert unavailable["availability"] == "unavailable"
    assert unavailable["unavailable_reason"] == _LEGACY_ABSENCE_REASON
    assert unavailable["unavailable_detail"] == _LEGACY_ABSENCE_DETAIL
    assert unavailable["backtest_id"] == backtest_id
    assert unavailable["scoped_candidate_id"] == candidate.candidate_id
    assert unavailable["scoped_candidate_db_id"] == candidate.id
    assert unavailable["run_identity"] is None
    assert unavailable["attempt_identity"] is None
    assert unavailable["scoped_attempt_identity"] is None
    assert unavailable["snapshot"]["identity"] is None
    assert unavailable["snapshot"]["summary"]["values"] == []
    # The entry states no identity of its own, so a hash that is not the committed
    # row's is STILL refused -- "the extension said nothing" is never "any run will do".
    assert driver._committed_initial_is_role_snapshot(
        conn,
        candidate=candidate,
        ingested=IngestResult(backtest_id=backtest_id, created=True, run_hash="0" * 64),
    ) is None


_LEGACY_ABSENCE_REASON = "no_retained_extension_for_this_run"
_LEGACY_ABSENCE_DETAIL = "legacy_run_without_the_additive_extension"


def _redirect_initial_is_to_the_legacy_absence(monkeypatch: pytest.MonkeyPatch) -> None:
    """Make the PUBLIC projection answer for the initial-IS run as a legacy one.

    A controlled synthetic redirect, and the only stand-in in this module: the absence
    it returns is built by the SOURCE's own absence constructor, with the reason and
    the detail a run persisted before the extension really gets, so the entry the
    driver reads is the entry such a database produces. Nothing is deleted, no trigger
    is dropped and no row is written -- the write-once table cannot be tampered with,
    which is exactly why the read is redirected instead.
    """
    real = final_results_report.snapshot_projection

    def projection(conn, backtest_id, *, association=None):
        if association is not None and (
            getattr(association, "role", None) == RunRole.INITIAL_IS.value
        ):
            return backtest_snapshots._absent_projection(
                _LEGACY_ABSENCE_REASON, _LEGACY_ABSENCE_DETAIL
            )
        return real(conn, backtest_id, association=association)

    monkeypatch.setattr(final_results_report, "snapshot_projection", projection)


def test_an_unavailable_entry_reaches_the_page_with_its_own_reason(
    conn: sqlite3.Connection, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """The reason and its detail survive into the page's `#report-data` envelope.

    The page used to carry `role_snapshot_not_supplied` for a run whose extension was
    asked for and could not be given: a false statement about what happened. The real
    entry is now attached -- with its own `availability`, reason and detail, the scope
    it was matched against, and NO values. An unavailable extension has no advanced
    metrics to show, and a zero or an empty metric presented as data is the failure
    this whole block exists to prevent.
    """
    campaign, candidate, strategy, _ = _smoke_ready(conn, "u2_is_unavailable_page")
    reports_root = tmp_path / "reports"
    sink = _RecordingSink(inner=ReportWriter(root=reports_root))
    deps = dataclasses.replace(
        FakeTester([_make_profitable_report()]).deps(), report_sink=sink
    )
    _redirect_initial_is_to_the_legacy_absence(monkeypatch)
    _drive(conn, campaign=campaign, candidate=candidate, strategy=strategy, deps=deps)
    backtest_id, run_identity = _committed_in_sample_run(conn, candidate)

    carried = sink.backtest_emissions("in-sample")
    assert len(carried) == 1, carried
    entry = carried[0]["role_snapshot"]
    assert isinstance(entry, dict)
    assert entry["backtest_id"] == backtest_id
    assert entry["availability"] == "unavailable"
    assert entry["run_identity"] is None

    pages = sorted((reports_root / candidate.candidate_id).glob("in-sample-*.html"))
    assert len(pages) == 1, pages
    text = pages[0].read_text(encoding="utf-8")
    block = _report_data(text)["role_snapshot"]
    assert block["available"] is True
    assert block["unavailable_reason"] is None
    served = block["entry"]
    assert served["role"] == "initial_is"
    assert served["stage"] == "in-sample"
    assert served["availability"] == "unavailable"
    assert served["unavailable_reason"] == _LEGACY_ABSENCE_REASON
    assert served["unavailable_detail"] == _LEGACY_ABSENCE_DETAIL
    assert served["scoped_candidate_id"] == candidate.candidate_id
    assert served["scoped_candidate_db_id"] == candidate.id
    assert served["backtest_id"] == backtest_id
    assert served["run_identity"] is None
    assert served["snapshot"]["identity"] is None
    assert served["snapshot"]["groups"] == []
    assert served["snapshot"]["panels"] == []
    assert served["snapshot"]["summary"]["values"] == []
    # THE FALSE STATEMENT IS GONE, and no identity was fabricated in its place: the
    # entry has no run hash of its own, so the page cannot be read as carrying one.
    assert "role_snapshot_not_supplied" not in text
    assert run_identity not in text


def _report_data(text: str) -> dict:
    """The page's own JSON payload, read out of its `#report-data` script element."""
    start = text.index('<script id="report-data"')
    start = text.index(">", start) + 1
    return json.loads(text[start : text.index("</script>", start)])
