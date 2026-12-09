import dataclasses
import hashlib
import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path
from threading import Barrier

import pytest
from backend.tests.test_linked_recovery import _genuine_fixture
from backend.tests.test_staged_optimization_resume import _run
from backend.tests.test_staged_recovery_command import _failed_drive_job, _recover

from rtb.fidelity import ExecutionFidelityPolicy
from rtb.orchestrator.producers import _reservation
from rtb.orchestrator.staged_recovery import StagedRecoveryRefusal
from rtb.storage.db import connect
from rtb.storage.evidence import ProfessionalAttemptRepository, StagedOptimizationRepository
from rtb.storage.funnel import ExecutionFidelityRepository
from rtb.storage.operator_jobs import OperatorJobRepository, TreeEndAuthoritySource


@pytest.mark.parametrize(("symbol", "case"), [
    ("EURUSD", "eligible"), ("GBPUSD", "eligible"), ("EURUSD", "concurrent"),
    ("EURUSD", "live"), ("EURUSD", "live_professional"), ("EURUSD", "unverifiable"),
    ("EURUSD", "oos"), ("EURUSD", "overlap"), ("EURUSD", "missing"),
    ("EURUSD", "tampered"), ("EURUSD", "config"), ("EURUSD", "outcome"),
    ("EURUSD", "foreign"), ("EURUSD", "no_tree_authority"), ("EURUSD", "unbound_claim"),
])
def test_reconciled_lost_owned_drive_with_report_can_be_recovered(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, symbol: str, case: str,
) -> None:
    monkeypatch.setenv("RTB_PROFESSIONAL_EVIDENCE_KEY", "ab" * 32)
    conn, campaign, candidate, artifacts = _genuine_fixture(tmp_path)
    with pytest.raises(RuntimeError, match="injected crash"):
        _run(conn, [], crash=("DECISIVE_MODEL4", 0))
    dispatch = next(
        item for item in StagedOptimizationRepository(conn).list_dispatches(1)
        if item.stage == "DECISIVE_MODEL4" and item.point_ordinal == 0
    )
    attempts = ProfessionalAttemptRepository(conn)
    reservation = _reservation(
        conn, campaign, candidate, artifacts, {"p": 0}, stage="optimization", ordinal=1,
        from_date=date(2025, 1, 1), to_date=date(2025, 2, 1),
    )
    attempt = attempts.reserve_durable(
        candidate_id=1, stage="optimization", ordinal=1, identity=reservation,
        dispatched_at_utc="2026-08-19T00:00:00Z",
    )
    work = tmp_path / "backend/var/tester_jobs/professional" / attempt.attempt_id
    work.mkdir(parents=True)
    (work / "tester.ini").write_text("Report=report_external", encoding="utf-16-le")
    terminal = tmp_path / "Research-01"
    terminal.mkdir()
    report = terminal / "report_external.htm"
    database = tmp_path / "isolated.db"
    ids = []

    def lose(job):
        ids.append(job.id)
        attempts.claim_execution_durable(
            attempt.attempt_id, claim_token="e" * 64,
            claimed_at_utc="2026-08-19T00:00:01Z",
            operator_job_id=None if case == "unbound_claim" else job.id,
            owner_name=None if case == "unbound_claim" else job.owner_name,
        )
        attempts.mark_boundary_entered(attempt.attempt_id, "e" * 64)
        if case != "missing":
            report.write_bytes(b"untrusted report")
        if case == "no_tree_authority":
            OperatorJobRepository(conn).mark_lost(job.id, error="owner status unknown")
        else:
            OperatorJobRepository(conn).mark_lost_with_tree_end_authority(
                job.id, source=TreeEndAuthoritySource.RESTART_RECONCILE,
            )
        raise RuntimeError("simulate owner loss")

    with pytest.raises(RuntimeError, match="simulate owner loss"):
        _failed_drive_job(conn, database, on_running=lose, symbol=symbol)

    def owner_exists(self, name):
        if case == "unverifiable":
            raise OSError("owner access denied")
        return case == "live" or (
            case == "live_professional" and name.startswith("Global\\rtb-professional-")
        )

    monkeypatch.setattr("rtb.owned_process.OwnedProcessLauncher", lambda: type(
        "Owner", (), {"owner_exists": owner_exists}
    )())
    job = OperatorJobRepository(conn).get(ids[0])
    original_attempt = attempts.get(attempt.attempt_id)
    if case == "oos":
        conn.execute("INSERT INTO oos_dispatch_owners "
                     "(campaign_id,candidate_id,recorded_at_utc) VALUES (1,1,'now')")
        conn.commit()
    elif case == "overlap":
        attempts.reserve_durable(
            candidate_id=1, stage="causality", ordinal=1,
            identity=dataclasses.replace(
                reservation, requested_window_to_utc="2025-02-02T00:00:00Z",
            ),
            dispatched_at_utc="2026-08-19T00:00:00Z",
        )
    elif case == "config":
        (tmp_path / "config" / "pipeline.json").write_text("{}", encoding="utf-8")
    elif case == "foreign":
        (work / "tester.ini").write_text("Report=../foreign", encoding="utf-16-le")
    elif case == "outcome":
        attempts.commit(
            attempt.attempt_id, outcome_json='{"status":"completed"}', verdict="FAIL",
            receipt=None, committed_at_utc="2026-08-19T00:00:02Z",
            execution_claim_token="e" * 64,
        )
    if case in {"live", "live_professional", "unverifiable", "oos", "overlap", "missing",
                "config", "outcome", "foreign", "no_tree_authority", "unbound_claim"}:
        with pytest.raises((StagedRecoveryRefusal, ValueError)):
            _recover(conn, database, dispatch.dispatch_id, ids[0])
        assert StagedOptimizationRepository(conn).replacement_for(dispatch.dispatch_id) is None
        assert OperatorJobRepository(conn).get(ids[0]) == job
        return
    if case == "concurrent":
        ExecutionFidelityRepository(conn).pin(
            campaign_id=1, policy=ExecutionFidelityPolicy(),
            recorded_at_utc="2026-01-01T00:00:00Z",
        )
        with sqlite3.connect(database) as target:
            conn.backup(target)
        barrier = Barrier(2)
        connections = [connect(database, check_same_thread=False) for _ in range(2)]

        def recover(separate):
            barrier.wait(timeout=30)
            try:
                return _recover(separate, database, dispatch.dispatch_id, ids[0])
            except (ValueError, StagedRecoveryRefusal, sqlite3.Error):
                return None

        try:
            with ThreadPoolExecutor(max_workers=2) as pool:
                outcomes = list(pool.map(recover, connections))
        finally:
            for separate in connections:
                separate.close()
        assert any(outcomes)
        with connect(database) as reopened:
            assert reopened.execute(
                "SELECT COUNT(*) FROM staged_attempt_recoveries WHERE dispatch_id=?",
                (dispatch.dispatch_id,),
            ).fetchone()[0] == 1
        return
    result = _recover(conn, database, dispatch.dispatch_id, ids[0])
    assert result["replacement_attempt_ordinal"] == dispatch.attempt_ordinal + 1
    kind, payload = conn.execute(
        "SELECT kind,payload_json FROM staged_attempt_recoveries WHERE dispatch_id=?",
        (dispatch.dispatch_id,),
    ).fetchone()
    proof = json.loads(payload)["proof"]
    assert kind == "ABANDONED"
    assert proof["failure_authority"]["kind"] == "owner_lost_untrusted_report"
    assert "no_report" not in proof
    assert proof["report_identity"] == ["terminal/report_external.htm"]
    assert proof["untrusted_report_manifest"] == [{
        "name": "terminal/report_external.htm",
        "sha256": hashlib.sha256(b"untrusted report").hexdigest(),
    }]
    assert report.read_bytes() == b"untrusted report"
    assert attempts.get(attempt.attempt_id) == original_attempt
    assert OperatorJobRepository(conn).get(ids[0]) == job
    assert StagedOptimizationRepository(conn).get_dispatch(dispatch.dispatch_id) == dispatch
    assert result["oos_before"] == result["oos_after"]
    if case == "tampered":
        report.write_bytes(b"tampered")
        with pytest.raises(StagedRecoveryRefusal, match="evidence changed"):
            _recover(conn, database, dispatch.dispatch_id, ids[0])
        return
    with sqlite3.connect(database) as target:
        conn.backup(target)
    with connect(database) as reopened:
        assert _recover(reopened, database, dispatch.dispatch_id, ids[0]) == result
        assert OperatorJobRepository(reopened).get(ids[0]) == job
        assert ProfessionalAttemptRepository(reopened).get(attempt.attempt_id) == original_attempt
