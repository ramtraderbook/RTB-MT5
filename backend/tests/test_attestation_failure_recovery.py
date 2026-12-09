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
from backend.tests.test_professional_receipts import _database, _run_diagnostic
from backend.tests.test_staged_optimization_resume import _db, _receipt, _run
from backend.tests.test_staged_recovery_command import (
    _failed_drive_job,
    _recover,
    _stuck,
)
from backend.tests.test_staged_recovery_command import (
    test_failed_drive_attestation_recovery_preserves_untrusted_report as _recovery_case,
)
from backend.tests.test_tester_backtest import TestClosedBarEarlyMarketDivergence as BacktestFixture

from rtb.fidelity import ExecutionFidelityPolicy
from rtb.orchestrator.producers import _reservation
from rtb.orchestrator.staged_recovery import StagedRecoveryRefusal
from rtb.owned_process import (
    PostRunArtifactEvidence,
    SpawnOriginIdentity,
    owned_artifact_composite_sha256,
)
from rtb.storage.db import connect
from rtb.storage.evidence import ProfessionalAttemptRepository, StagedOptimizationRepository
from rtb.storage.funnel import ExecutionFidelityRepository
from rtb.storage.schema import current_version
from rtb.tester import backtest
from rtb.tester.attestation import TickAttestationError
from rtb.tester.tickdata import TickDatasetSnapshot


def test_attestation_report_without_failure_binding_is_refused(tmp_path: Path) -> None:
    _recovery_case(tmp_path, "TickAttestationError('ordered digest mismatch')", False)


def test_attestation_refusal_retains_owned_report_binding(tmp_path: Path, monkeypatch) -> None:
    report = tmp_path / "report.htm"
    report.write_bytes(b"diagnostic report")
    ex5 = tmp_path / "candidate.ex5"
    ex5.write_bytes(b"compiled")
    profile = BacktestFixture._profile()
    reservation = BacktestFixture._reservation(ex5)
    monkeypatch.setattr(backtest, "_prepare_attested_request", lambda *a, **k: ("a" * 64, "{}"))
    monkeypatch.setattr(backtest, "_run_locked_ex5", lambda *a, **k: report)

    origin = SpawnOriginIdentity(
        owner_name="owner", pid=1, process_created_at_utc="2026-01-01T00:00:00Z",
        executable_path="terminal64.exe", terminal_data_dir=str(tmp_path),
        lease_sha256=reservation.canonical_sha256(), journal_path=str(tmp_path / "journal"),
        journal_before_sha256="a" * 64, journal_before_size=0, report_path=str(report),
    )
    artifacts = PostRunArtifactEvidence(
        origin.canonical_sha256(), "b" * 64, "c" * 64, 0,
        hashlib.sha256(report.read_bytes()).hexdigest(),
    )
    composite = owned_artifact_composite_sha256(origin, artifacts)

    def refuse():
        raise TickAttestationError("tick evidence differs")

    with pytest.raises(TickAttestationError) as raised:
        backtest.execute_attested_backtest(
            object(), ex5, profile=profile, period="H1", from_date=date(2026, 1, 1),
            to_date=date(2026, 1, 2), reservation_identity=reservation,
            dataset_probe=lambda _: TickDatasetSnapshot(1, "eurusd", ()),
            effective_probe=lambda: object(), effective_inputs_probe=refuse,
            owned_evidence_probe=lambda: (origin, artifacts, composite),
        )
    assert raised.value.report_binding["report_sha256"] == hashlib.sha256(
        b"diagnostic report"
    ).hexdigest()
    assert raised.value.report_binding["spawn_origin_json"] == origin.canonical_json()
    assert raised.value.report_binding["artifact_evidence_json"] == artifacts.canonical_json()
    assert raised.value.report_binding["owned_composite_sha256"] == composite


def test_causality_dispatch_can_reach_oos_without_an_oos_owner() -> None:
    conn = _database()

    def spawn(attempt_id, reservation):
        assert reservation.requested_window_to_utc == "2024-03-01T00:00:00Z"
        attempt = conn.execute(
            "SELECT execution_claim_token FROM professional_stage_attempts WHERE attempt_id=?",
            (attempt_id,),
        ).fetchone()
        assert attempt is not None and attempt[0] is not None
        for table in ("oos_dispatch_owners", "final_oos_owners", "final_oos_bindings"):
            assert conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] == 0
        raise RuntimeError("stop before any actual data read")

    with pytest.raises(RuntimeError, match="stop before any actual data read"):
        _run_diagnostic(
            conn, spawn, reservation_changes={
                "requested_window_from_utc": "2024-01-01T00:00:00Z",
                "requested_window_to_utc": "2024-03-01T00:00:00Z",
            },
        )


def test_storage_refuses_unbound_report_proof(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("RTB_PROFESSIONAL_EVIDENCE_KEY", "ab" * 32)
    conn = _db()
    dispatch = _stuck(conn)
    failure = "TickAttestationError('ordered digest mismatch')"
    job = _failed_drive_job(conn, tmp_path / "isolated.db", attestation_failure=failure)
    proof = {
        "dispatch_id": dispatch.dispatch_id,
        "process_tree_dead": True,
        "untrusted_report_sha256": "a" * 64,
        "failure_authority": {
            "kind": "failed_drive_attestation_job", "job_id": job.id,
            "intent_sha256": job.intent_sha256, "request_public_id": dispatch.dispatch_id,
            "failure_sha256": hashlib.sha256(failure.encode()).hexdigest(),
        },
    }
    with pytest.raises(ValueError, match="authenticated report binding"):
        StagedOptimizationRepository(conn).abandon_and_replace(
            dispatch.dispatch_id, json.dumps(proof, sort_keys=True, separators=(",", ":")), "now"
        )
    assert StagedOptimizationRepository(conn).replacement_for(dispatch.dispatch_id) is None


@pytest.mark.parametrize(("symbol", "case"), [
    ("EURUSD", "eligible"), ("GBPUSD", "eligible"), ("EURUSD", "concurrent"),
    ("EURUSD", "tampered"), ("EURUSD", "foreign"), ("EURUSD", "live"),
    ("EURUSD", "live_professional"), ("EURUSD", "unverifiable"),
    ("EURUSD", "nonattestation"), ("EURUSD", "config"), ("EURUSD", "oos"),
    ("EURUSD", "outcome"), ("EURUSD", "receipt"), ("EURUSD", "causality_overlap"),
])
def test_bound_report_recovers_exact_owned_drive(
    tmp_path: Path, monkeypatch, symbol: str, case: str,
) -> None:
    monkeypatch.setenv("RTB_PROFESSIONAL_EVIDENCE_KEY", "ab" * 32)
    conn, campaign, candidate, artifacts = _genuine_fixture(tmp_path)
    with pytest.raises(RuntimeError, match="injected crash"):
        _run(conn, [], crash=("DECISIVE_MODEL4", 0))
    dispatch = next(row for row in StagedOptimizationRepository(conn).list_dispatches(1)
                    if row.stage == "DECISIVE_MODEL4" and row.point_ordinal == 0)
    reservation = _reservation(
        conn, campaign, candidate, artifacts, {"p": 0}, stage="optimization", ordinal=1,
        from_date=date(2025, 1, 1), to_date=date(2025, 2, 1),
    )
    attempts = ProfessionalAttemptRepository(conn)
    attempt = attempts.reserve_durable(
        candidate_id=1, stage="optimization", ordinal=1, identity=reservation,
        dispatched_at_utc="2026-08-19T00:00:00Z",
    )
    work = tmp_path / "backend/var/tester_jobs/professional" / attempt.attempt_id
    work.mkdir(parents=True)
    (work / "tester.ini").write_text("Report=untrusted", encoding="utf-16-le")
    report = work / "report.htm"
    report.write_bytes(b"diagnostic report")
    origin = SpawnOriginIdentity(
        f"Global\\rtb-professional-{attempt.attempt_id[:16]}", 1,
        "2026-08-19T00:00:00Z", str(tmp_path / "Research-01" / "terminal64.exe"),
        str(tmp_path / "Research-01"),
        reservation.canonical_sha256(), str(work / "journal"), "a" * 64, 0,
        str(tmp_path / "Research-01" / "untrusted.htm"),
    )
    artifacts = PostRunArtifactEvidence(
        origin.canonical_sha256(), "b" * 64, "c" * 64, 0,
        hashlib.sha256(report.read_bytes()).hexdigest(),
    )
    binding = {
        "report_path": str(report.resolve()), "report_sha256": artifacts.report_sha256,
        "reservation_sha256": reservation.canonical_sha256(),
        "spawn_origin_json": origin.canonical_json(),
        "artifact_evidence_json": artifacts.canonical_json(),
        "owned_composite_sha256": owned_artifact_composite_sha256(origin, artifacts),
    }
    if case == "foreign":
        binding["report_path"] = str((tmp_path / "foreign.htm").resolve())
    database = tmp_path / "isolated.db"

    def claim(job):
        attempts.claim_execution_durable(
            attempt.attempt_id, claim_token="e" * 64,
            claimed_at_utc="2026-08-19T00:00:01Z", operator_job_id=job.id,
            owner_name=job.owner_name,
        )
        attempts.mark_boundary_entered(attempt.attempt_id, "e" * 64)

    failure = ("RuntimeError('failure')" if case == "nonattestation"
               else "TickAttestationError('failure')")
    job = _failed_drive_job(conn, database, attestation_failure=failure,
                            report_binding=binding, symbol=symbol, on_running=claim)
    def owner_exists(self, name):
        if case == "unverifiable":
            raise OSError("owner access denied")
        return case == "live" or (
            case == "live_professional" and name.startswith("Global\\rtb-professional-")
        )

    monkeypatch.setattr("rtb.owned_process.OwnedProcessLauncher", lambda: type(
        "Owner", (), {"owner_exists": owner_exists}
    )())
    if case == "tampered":
        report.write_bytes(b"tampered")
    elif case == "config":
        (tmp_path / "config" / "pipeline.json").write_text("{}", encoding="utf-8")
    elif case == "oos":
        conn.execute("INSERT INTO oos_dispatch_owners "
                     "(campaign_id,candidate_id,recorded_at_utc) VALUES (1,1,'now')")
        conn.commit()
    elif case == "causality_overlap":
        attempts.reserve_durable(
            candidate_id=1, stage="causality", ordinal=1,
            identity=dataclasses.replace(
                reservation, requested_window_to_utc="2025-02-02T00:00:00Z",
            ),
            dispatched_at_utc="2026-08-19T00:00:00Z",
        )
    elif case in {"outcome", "receipt"}:
        receipt = None
        if case == "receipt":
            base = _receipt()
            receipt = dataclasses.replace(
                base, schema_version=6, reservation_identity=reservation,
                report_sha256=artifacts.report_sha256, recorded_at_utc="2026-08-19T00:00:02Z",
                post_run_evidence=dataclasses.replace(
                    base.post_run_evidence,
                    reservation_sha256=reservation.canonical_sha256(),
                    causal_authority_sha256=reservation.causal_authority_sha256,
                    effective_parameters_json=reservation.requested_parameters_json,
                    report_sha256=artifacts.report_sha256,
                    spawn_origin_json=origin.canonical_json(),
                    artifact_evidence_json=artifacts.canonical_json(),
                    owned_composite_sha256=owned_artifact_composite_sha256(origin, artifacts),
                ),
            )
        attempts.commit(
            attempt.attempt_id, outcome_json='{"status":"completed"}',
            verdict="PASS" if receipt else "FAIL", receipt=receipt,
            committed_at_utc="2026-08-19T00:00:03Z", execution_claim_token="e" * 64,
        )
    if case not in {"eligible", "concurrent"}:
        with pytest.raises(StagedRecoveryRefusal):
            _recover(conn, database, dispatch.dispatch_id, job.id)
        assert StagedOptimizationRepository(conn).replacement_for(dispatch.dispatch_id) is None
        assert attempts.get(attempt.attempt_id).execution_claim_token == "e" * 64
        return
    old_job = job
    old_attempt = attempts.get(attempt.attempt_id)
    old_version = current_version(conn)
    if case == "concurrent":
        ExecutionFidelityRepository(conn).pin(
            campaign_id=1, policy=ExecutionFidelityPolicy(),
            recorded_at_utc="2026-01-01T00:00:00Z",
        )
        with sqlite3.connect(database) as target:
            conn.backup(target)
        barrier = Barrier(2)
        connections = [connect(database, check_same_thread=False) for _ in range(2)]

        def recover_concurrently(separate):
            barrier.wait(timeout=30)
            try:
                return _recover(separate, database, dispatch.dispatch_id, job.id)
            except (StagedRecoveryRefusal, ValueError, sqlite3.Error):
                return None

        try:
            with ThreadPoolExecutor(max_workers=2) as pool:
                outcomes = list(pool.map(recover_concurrently, connections))
        finally:
            for separate in connections:
                separate.close()
        assert any(outcomes)
        with connect(database) as reopened:
            assert reopened.execute(
                "SELECT COUNT(*) FROM staged_attempt_recoveries WHERE dispatch_id=?",
                (dispatch.dispatch_id,),
            ).fetchone()[0] == 1
            assert reopened.execute(
                "SELECT COUNT(*) FROM staged_attempt_dispatches WHERE candidate_id=? "
                "AND stage=? AND point_ordinal=? AND attempt_ordinal=?",
                (dispatch.candidate_id, dispatch.stage, dispatch.point_ordinal,
                 dispatch.attempt_ordinal + 1),
            ).fetchone()[0] == 1
            assert _recover(reopened, database, dispatch.dispatch_id, job.id) in outcomes
        return
    result = _recover(conn, database, dispatch.dispatch_id, job.id)
    assert result["replacement_attempt_ordinal"] == dispatch.attempt_ordinal + 1
    kind, persisted = conn.execute(
        "SELECT kind,payload_json FROM staged_attempt_recoveries WHERE dispatch_id=?",
        (dispatch.dispatch_id,),
    ).fetchone()
    assert kind == "ABANDONED"
    assert json.loads(persisted)["proof"]["untrusted_report_sha256"] == artifacts.report_sha256
    assert report.read_bytes() == b"diagnostic report"
    assert attempts.get(attempt.attempt_id) == old_attempt
    assert StagedOptimizationRepository(conn).get_dispatch(dispatch.dispatch_id) == dispatch
    assert current_version(conn) == old_version
    from rtb.storage.operator_jobs import OperatorJobRepository

    assert OperatorJobRepository(conn).get(job.id) == old_job
    assert _recover(conn, database, dispatch.dispatch_id, job.id) == result
    with sqlite3.connect(database) as target:
        conn.backup(target)
    with connect(database) as reopened:
        assert _recover(reopened, database, dispatch.dispatch_id, job.id) == result
        assert OperatorJobRepository(reopened).get(job.id) == old_job
        assert ProfessionalAttemptRepository(reopened).get(attempt.attempt_id) == old_attempt


def test_failed_document_retains_report_binding() -> None:
    from rtb.orchestrator.bootstrap import LauncherOutcomeKind, build_result_document

    binding = {"report_sha256": "a" * 64}
    document, code = build_result_document(
        LauncherOutcomeKind.FAILED, candidate_id="cand-1", campaign_id="c-1",
        failure="TickAttestationError('failure')", report_binding=binding,
    )
    assert code == 1
    assert document["report_binding"] == binding
