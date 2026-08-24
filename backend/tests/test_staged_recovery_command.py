import dataclasses
import json
import sys
from pathlib import Path

import pytest
from backend.tests.test_staged_optimization_resume import _db, _receipt, _run

from rtb.orchestrator.staged_recovery import (
    StagedRecoveryRefusal,
    _parser,
    recover_staged_dispatch,
)
from rtb.process_inventory import ProcessInfo
from rtb.storage.evidence import (
    ProfessionalAttemptRepository,
    StagedOptimizationRepository,
)
from rtb.storage.operator_jobs import OperatorJobRepository


@pytest.fixture(autouse=True)
def _authority(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("RTB_PROFESSIONAL_EVIDENCE_KEY", "ab" * 32)


def _stuck(conn):
    with pytest.raises(RuntimeError, match="injected crash"):
        _run(conn, [], crash=("SCREENING_MODEL1_M1_OHLC", 0))
    return StagedOptimizationRepository(conn).list_dispatches(1)[0]


def _failed_job(conn, database: Path, *, result_path=None):
    arguments = (
        sys.executable, "-m", "rtb.orchestrator", "--candidate-id", "cand-1",
        "--db", str(database.resolve()), "--terminal-id", "research_01",
        "--tick-pin-terminal-dir", str((database.parent / "Research-01").resolve()),
    )
    repository = OperatorJobRepository(conn)
    job = repository.create(
        kind="drive", candidate_public_id="cand-1", campaign_public_id="c-1",
        terminal_id="research_01", arguments=arguments, action="drive",
    )
    repository.mark_running(
        job.id, pid=424242, process_started_at_utc="2026-08-24T00:00:00Z",
        executable=sys.executable, fingerprint="f" * 64,
    )
    repository.finish(
        job.id, state="failed", exit_code=1, stdout="", stderr="",
        result_path=result_path,
    )
    return repository.get(job.id)


def _recover(conn, database: Path, dispatch_id: str, job_id: str, processes=(), now="now"):
    return recover_staged_dispatch(
        conn, database=database, candidate_public_id="cand-1",
        dispatch_id=dispatch_id, failed_job_id=job_id, inventory=lambda: processes,
        now_fn=lambda: now,
    )


def test_exact_offline_recovery_is_idempotent_and_does_not_touch_oos(tmp_path: Path) -> None:
    conn = _db()
    dispatch = _stuck(conn)
    database = tmp_path / "research.db"
    job = _failed_job(conn, database)

    first = _recover(conn, database, dispatch.dispatch_id, job.id)
    second = _recover(conn, database, dispatch.dispatch_id, job.id, now="much-later")

    assert second == first
    assert first["original_dispatch_id"] == dispatch.dispatch_id
    assert first["original_attempt_ordinal"] == 1
    assert first["replacement_attempt_ordinal"] == 2
    assert first["oos_before"] == first["oos_after"] == {
        "global_results": 0, "target_results": 0, "target_dispatch_owners": 0,
        "target_final_owners": 0, "target_final_bindings": 0,
    }
    assert conn.execute("SELECT COUNT(*) FROM staged_attempt_recoveries").fetchone()[0] == 1


def test_offline_recovery_atomically_replaces_linked_professional_attempt(
    tmp_path: Path,
) -> None:
    conn = _db()
    with pytest.raises(RuntimeError, match="injected crash"):
        _run(conn, [], crash=("DECISIVE_MODEL4", 0))
    dispatch = next(
        row for row in StagedOptimizationRepository(conn).list_dispatches(1)
        if row.stage == "DECISIVE_MODEL4" and row.point_ordinal == 0
    )
    reservation = dataclasses.replace(
        _receipt().reservation_identity,
        candidate_id="cand-1", campaign_id="c-1",
        requested_parameters_json='{"p":0}',
        requested_window_from_utc="2025-01-01T00:00:00Z",
        requested_window_to_utc="2025-02-01T00:00:00Z",
    )
    attempts = ProfessionalAttemptRepository(conn)
    attempt = attempts.reserve_durable(
        candidate_id=1, stage="optimization", ordinal=1,
        identity=reservation, dispatched_at_utc="now",
    )
    attempts.claim_execution_durable(
        attempt.attempt_id, claim_token="e" * 64, claimed_at_utc="now",
    )
    database = tmp_path / "research.db"
    job = _failed_job(conn, database)

    result = _recover(conn, database, dispatch.dispatch_id, job.id, now="later")

    replacement = StagedOptimizationRepository(conn).get_dispatch(
        result["replacement_dispatch_id"]
    )
    assert result["original_professional_attempt_id"] == attempt.attempt_id
    assert result["replacement_professional_ordinal"] == 4
    assert json.loads(replacement.identity_json)["professional_ordinal"] == 4
    assert attempts.get(attempt.attempt_id).state == "DISPATCHED"


@pytest.mark.parametrize("blocker", ["process", "report", "job", "candidate", "dispatch"])
def test_recovery_refusal_matrix_mutates_nothing(tmp_path: Path, blocker: str) -> None:
    conn = _db()
    dispatch = _stuck(conn)
    database = tmp_path / "research.db"
    job = _failed_job(conn, database, result_path="report.htm" if blocker == "report" else None)
    processes = (
        (ProcessInfo(job.pid or 0, sys.executable, "owned"),)
        if blocker == "process" else ()
    )
    job_id = "missing" if blocker == "job" else job.id
    candidate_id = "wrong" if blocker == "candidate" else "cand-1"
    dispatch_id = "0" * 64 if blocker == "dispatch" else dispatch.dispatch_id

    with pytest.raises((StagedRecoveryRefusal, KeyError)):
        recover_staged_dispatch(
            conn, database=database, candidate_public_id=candidate_id,
            dispatch_id=dispatch_id, failed_job_id=job_id,
            inventory=lambda: processes, now_fn=lambda: "later",
        )
    assert StagedOptimizationRepository(conn).replacement_for(dispatch.dispatch_id) is None
    assert conn.execute("SELECT COUNT(*) FROM oos_results").fetchone()[0] == 0


def test_active_drive_and_target_oos_refuse_before_recovery(tmp_path: Path) -> None:
    conn = _db()
    dispatch = _stuck(conn)
    database = tmp_path / "research.db"
    failed = _failed_job(conn, database)
    active = OperatorJobRepository(conn).create(
        kind="drive", candidate_public_id="other", campaign_public_id="other",
        terminal_id="research_01", arguments=("python",), action="drive",
    )
    with pytest.raises(StagedRecoveryRefusal, match="active drive"):
        _recover(conn, database, dispatch.dispatch_id, failed.id)
    OperatorJobRepository(conn).finish(
        active.id, state="failed", exit_code=1, stdout="", stderr="",
    )
    conn.execute(
        "INSERT INTO oos_dispatch_owners (campaign_id,candidate_id,recorded_at_utc) "
        "VALUES (1,1,'now')"
    )
    with pytest.raises(StagedRecoveryRefusal, match="OOS evidence"):
        _recover(conn, database, dispatch.dispatch_id, failed.id)
    assert StagedOptimizationRepository(conn).replacement_for(dispatch.dispatch_id) is None


def test_command_requires_explicit_authorization_and_json() -> None:
    with pytest.raises(SystemExit):
        _parser().parse_args([
            "--db", "x", "--candidate-id", "c", "--dispatch-id", "d",
            "--failed-job-id", "j", "--json",
        ])
    parsed = _parser().parse_args([
        "--db", "x", "--candidate-id", "c", "--dispatch-id", "d",
        "--failed-job-id", "j", "--authorize-abandon", "--json",
    ])
    assert parsed.authorize_abandon is parsed.json is True


def test_recovery_module_has_no_launch_or_performance_capability() -> None:
    source = Path("backend/src/rtb/orchestrator/staged_recovery.py").read_text(encoding="utf-8")
    assert "launch_job" not in source and "run_backtest" not in source
    assert "metrics_json" not in source and "SELECT metrics" not in source
