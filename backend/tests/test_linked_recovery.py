import dataclasses
import json
from datetime import date
from pathlib import Path
from types import SimpleNamespace

import pytest
from backend.tests.test_flow_minting import _design
from backend.tests.test_production_path_integration import _bind_profile_to_campaign
from backend.tests.test_staged_optimization_resume import (
    _db,
    _receipt,
    _run,
    _wfo_identity,
    _wfo_plan,
)
from backend.tests.test_staged_recovery_command import _failed_drive_job, _recover

from rtb.campaign.limits import CampaignUsage
from rtb.campaign.machine import transition
from rtb.campaign.states import CandidateState
from rtb.orchestrator.producers import _reservation
from rtb.orchestrator.staged_recovery import StagedRecoveryRefusal
from rtb.storage.campaigns import (
    CampaignRepository,
    CandidateCausalAuthority,
    CandidateCausalAuthorityRepository,
    CandidateRepository,
    ExecutionProfileRepository,
)
from rtb.storage.db import connect
from rtb.storage.evidence import (
    ProfessionalAttemptRepository,
    StagedAttemptAdmissionKind,
    StagedOptimizationRepository,
)
from rtb.storage.generation_attempts import GenerationAttemptRepository
from rtb.storage.strategy_designs import StrategyDesignRepository


def _genuine_fixture(tmp_path: Path):
    import hashlib

    database = tmp_path / "isolated.db"
    conn = connect(database)
    campaign = CampaignRepository(conn).create(
        campaign_id="c-1", spec_json="{}",
        limits={"max_candidates": 10, "max_generations": 10, "max_optimization_passes": 1,
                "max_campaign_runtime_seconds": 1000, "max_parameter_count": 10,
                "max_strategy_complexity_score": 10},
        train_start_utc="2025-01-01T00:00:00Z", train_end_utc="2025-01-31T00:00:00Z",
        validation_start_utc="2025-02-01T00:00:00Z",
        validation_end_utc="2025-02-01T00:00:00Z", oos_start_utc="2025-02-02T00:00:00Z",
        oos_end_utc="2025-02-03T00:00:00Z", created_at_utc="2025-01-01T00:00:00Z",
    )
    candidate = CandidateRepository(conn).create(
        campaign_id=campaign.id, candidate_id="cand-1", params_json="{}", generation=1,
        parameter_count=1, complexity_score=1, created_at_utc="2025-01-01T00:00:00Z",
    )
    _bind_profile_to_campaign(database, campaign)
    profile_repo = ExecutionProfileRepository(conn)
    binding = profile_repo.project_for_campaign(campaign.id)
    projection = profile_repo.runtime_projection(binding.profile_id)
    candidate = transition(
        conn, campaign=campaign, candidate=candidate, target_state=CandidateState.GENERATED,
        now_utc="2026-08-19T00:00:00Z", usage=CampaignUsage(1, 1, 0, 0, 1, 1),
    )
    executable = tmp_path / "candidate.ex5"
    executable.write_bytes(b"synthetic executable")
    code_sha = hashlib.sha256(executable.read_bytes()).hexdigest()
    designs = StrategyDesignRepository(conn)
    designs.draft(campaign_id=campaign.id, design_id="design-test",
                  design_json=_design().model_dump_json(), created_at_utc="2026-08-19T00:00:00Z")
    designs.finalize_generated(design_id="design-test", candidate_id=candidate.id,
                               code_sha256=code_sha, finalized_at_utc="2026-08-19T00:00:01Z")
    generations = GenerationAttemptRepository(conn)
    generation = generations.allocate(
        design_id="design-test", candidate_key=candidate.candidate_id,
        generation_input_sha256="1" * 64, recorded_at_utc="2026-08-19T00:00:02Z",
    )
    seed = generations.append_seed(attempt_id=generation.attempt_id, source_text="// test",
                                   plan_json='{"dependencies":[]}',
                                   recorded_at_utc="2026-08-19T00:00:03Z")
    generations.append_code_authority(attempt_id=generation.attempt_id,
        seed_sha256=seed.seed_sha256, ex5_sha256=code_sha, recorded_at_utc="2026-08-19T00:00:04Z")
    generations.finish_success(attempt_id=generation.attempt_id, ex5_path=executable,
                               recorded_at_utc="2026-08-19T00:00:05Z")
    generations.select_success(
        candidate_key=candidate.candidate_id, attempt_id=generation.attempt_id,
        recorded_at_utc="2026-08-19T00:00:06Z",
    )
    CandidateCausalAuthorityRepository(conn).put_once(CandidateCausalAuthority(
        campaign.id, candidate.id, candidate.candidate_id, "c" * 64, code_sha,
        projection.campaign_profile_sha256, projection.runtime_profile_sha256,
        "UTC", (("EMA", "H1", 14),), "2026-08-19T00:00:07Z",
    ))
    memory = connect()
    conn.backup(memory)
    conn.close()
    return memory, campaign, candidate, SimpleNamespace(code_sha256=code_sha, period="H1")


@pytest.mark.parametrize(("symbol", "case"), [
    ("EURUSD", "eligible"), ("GBPUSD", "eligible"), ("EURUSD", "rollback"),
    ("EURUSD", "live"), ("EURUSD", "live_professional"),
    ("EURUSD", "report"), ("EURUSD", "oos"),
])
def test_linked_decisive_recovery_atomically_mints_professional_replacement(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, symbol: str, case: str,
) -> None:
    monkeypatch.setenv("RTB_PROFESSIONAL_EVIDENCE_KEY", "ab" * 32)
    conn, campaign, candidate, artifacts = _genuine_fixture(tmp_path)
    with pytest.raises(RuntimeError, match="injected crash"):
        _run(conn, [], crash=("DECISIVE_MODEL4", 0))
    staged = StagedOptimizationRepository(conn)
    dispatch = next(row for row in staged.list_dispatches(1)
                    if row.stage == "DECISIVE_MODEL4" and row.point_ordinal == 0)
    attempts = ProfessionalAttemptRepository(conn)
    reservation = _reservation(
        conn, campaign, candidate, artifacts, {"p": 0}, stage="optimization", ordinal=1,
        from_date=date(2025, 1, 1), to_date=date(2025, 2, 1),
    )
    attempt = attempts.reserve_durable(
        candidate_id=1, stage="optimization", ordinal=1, identity=reservation,
        dispatched_at_utc="2026-08-19T00:00:00Z",
    )
    def claim(job):
        attempts.claim_execution_durable(
            attempt.attempt_id, claim_token="e" * 64, claimed_at_utc="2026-08-19T00:00:01Z",
            operator_job_id=job.id, owner_name=job.owner_name,
        )

    monkeypatch.setattr("rtb.owned_process.OwnedProcessLauncher", lambda: type(
        "Owner", (), {"owner_exists": lambda self, name: case == "live" or (
            case == "live_professional" and name.startswith("Global\\rtb-professional-")
        )}
    )())
    outcomes = conn.execute("SELECT * FROM staged_attempt_outcomes ORDER BY dispatch_id").fetchall()
    promotion = conn.execute("SELECT * FROM staged_promotions").fetchall()
    database = tmp_path / "isolated.db"
    job = _failed_drive_job(conn, database, symbol=symbol, on_running=claim)
    before = attempts.get(attempt.attempt_id)
    if case == "report":
        work = tmp_path / "backend/var/tester_jobs/professional" / attempt.attempt_id
        work.mkdir(parents=True)
        (work / "tester.ini").write_text("Report=unexpected", encoding="utf-16-le")
        (work / "report.htm").write_bytes(b"unexpected report")
    elif case == "oos":
        conn.execute("INSERT INTO oos_dispatch_owners "
                     "(campaign_id,candidate_id,recorded_at_utc) VALUES (1,1,'now')")
        conn.commit()
    if case in {"live", "live_professional", "report", "oos"}:
        with pytest.raises((StagedRecoveryRefusal, ValueError)):
            _recover(conn, database, dispatch.dispatch_id, job.id)
        assert staged.replacement_for(dispatch.dispatch_id) is None
        assert attempts.get(attempt.attempt_id) == before
        return
    if case == "rollback":
        def fail_reservation(*_args, **_kwargs):
            raise RuntimeError("injected reservation failure")

        monkeypatch.setattr(ProfessionalAttemptRepository, "reserve", fail_reservation)
        with pytest.raises(RuntimeError, match="injected reservation failure"):
            _recover(conn, database, dispatch.dispatch_id, job.id)
        assert staged.replacement_for(dispatch.dispatch_id) is None
        assert attempts.get(attempt.attempt_id) == before
        assert conn.execute("SELECT * FROM staged_promotions").fetchall() == promotion
        return
    result = _recover(
        conn, database, dispatch.dispatch_id, job.id, now="2026-12-09T15:15:15.123456Z",
    )
    replacement = staged.get_dispatch(result["replacement_dispatch_id"])
    identity = json.loads(replacement.identity_json)
    matches = [row for row in attempts.ledger(candidate_id=1, stage="optimization").attempts
               if row.ordinal == identity["professional_ordinal"]]
    assert len(matches) == 1
    assert matches[0].state == "DISPATCHED" and matches[0].execution_claim_token is None
    assert matches[0].dispatched_at_utc == "2026-12-09T15:15:15Z"
    assert staged.classify_attempt_admission(replacement.dispatch_id).kind is (
        StagedAttemptAdmissionKind.CURRENT_LIVE
    )
    assert attempts.get(attempt.attempt_id) == before
    assert staged.get_dispatch(dispatch.dispatch_id) == dispatch
    assert conn.execute(
        "SELECT * FROM staged_attempt_outcomes ORDER BY dispatch_id"
    ).fetchall() == outcomes
    assert conn.execute("SELECT * FROM staged_promotions").fetchall() == promotion


def test_legacy_unbound_professional_claim_retains_audited_recovery(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("RTB_PROFESSIONAL_EVIDENCE_KEY", "ab" * 32)
    conn = _db()
    with pytest.raises(RuntimeError, match="injected crash"):
        _run(conn, [], crash=("DECISIVE_MODEL4", 0))
    staged = StagedOptimizationRepository(conn)
    dispatch = next(row for row in staged.list_dispatches(1)
                    if row.stage == "DECISIVE_MODEL4" and row.point_ordinal == 0)
    reservation = dataclasses.replace(
        _receipt().reservation_identity, candidate_id="cand-1", campaign_id="c-1",
        requested_parameters_json='{"p":0}',
        requested_window_from_utc="2025-01-01T00:00:00Z",
        requested_window_to_utc="2025-02-01T00:00:00Z",
    )
    attempts = ProfessionalAttemptRepository(conn)
    attempt = attempts.reserve_durable(
        candidate_id=1, stage="optimization", ordinal=1, identity=reservation,
        dispatched_at_utc="2026-08-19T00:00:00Z",
    )
    attempts.claim_execution_durable(
        attempt.attempt_id, claim_token="e" * 64, claimed_at_utc="2026-08-19T00:00:01Z",
    )
    job = _failed_drive_job(conn, tmp_path / "isolated.db")
    result = _recover(conn, tmp_path / "isolated.db", dispatch.dispatch_id, job.id)
    assert staged.replacement_for(dispatch.dispatch_id) == result["replacement_dispatch_id"]


def test_bound_claim_cannot_downgrade_to_legacy_proof(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("RTB_PROFESSIONAL_EVIDENCE_KEY", "ab" * 32)
    conn, campaign, candidate, artifacts = _genuine_fixture(tmp_path)
    with pytest.raises(RuntimeError, match="injected crash"):
        _run(conn, [], crash=("DECISIVE_MODEL4", 0))
    staged = StagedOptimizationRepository(conn)
    dispatch = next(row for row in staged.list_dispatches(1)
                    if row.stage == "DECISIVE_MODEL4" and row.point_ordinal == 0)
    attempts = ProfessionalAttemptRepository(conn)
    reservation = _reservation(
        conn, campaign, candidate, artifacts, {"p": 0}, stage="optimization", ordinal=1,
        from_date=date(2025, 1, 1), to_date=date(2025, 2, 1),
    )
    attempt = attempts.reserve_durable(
        candidate_id=1, stage="optimization", ordinal=1, identity=reservation,
        dispatched_at_utc="2026-08-19T00:00:00Z",
    )
    def claim(job):
        attempts.claim_execution_durable(
            attempt.attempt_id, claim_token="e" * 64, claimed_at_utc="2026-08-19T00:00:01Z",
            operator_job_id=job.id, owner_name=job.owner_name,
        )
    _failed_drive_job(conn, tmp_path / "isolated.db", on_running=claim)
    proof = json.dumps({"dispatch_id": dispatch.dispatch_id, "no_report": True,
                        "process_tree_dead": True}, sort_keys=True, separators=(",", ":"))
    with pytest.raises(ValueError, match="owned claim"):
        staged.abandon_and_replace(dispatch.dispatch_id, proof, "later")
    assert staged.replacement_for(dispatch.dispatch_id) is None


def test_wfo_linked_recovery_keeps_earlier_sealed_outcomes_and_promotion(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("RTB_PROFESSIONAL_EVIDENCE_KEY", "ab" * 32)
    conn, campaign, candidate, artifacts = _genuine_fixture(tmp_path)
    result = _run(conn, [])
    _wfo_plan(conn, result)
    staged = StagedOptimizationRepository(conn)
    dispatch = staged.dispatch(
        1, result.plan_sha256, "WFO_SELECTION_MODEL4", 0, 1, _wfo_identity(result),
        "2026-08-19T00:00:00Z",
    )
    staged.claim(dispatch.dispatch_id, "c" * 64, '{"owner":"test"}', "2026-08-19T00:00:00Z")
    reservation = _reservation(
        conn, campaign, candidate, artifacts, {"p": 0}, stage="wfo-train-0", ordinal=1,
        from_date=date(2025, 1, 1), to_date=date(2025, 2, 1),
    )
    attempts = ProfessionalAttemptRepository(conn)
    attempt = attempts.reserve_durable(
        candidate_id=1, stage="wfo-train-0", ordinal=1, identity=reservation,
        dispatched_at_utc="2026-08-19T00:00:00Z",
    )
    def claim(job):
        attempts.claim_execution_durable(
            attempt.attempt_id, claim_token="e" * 64, claimed_at_utc="2026-08-19T00:00:01Z",
            operator_job_id=job.id, owner_name=job.owner_name,
        )

    monkeypatch.setattr("rtb.owned_process.OwnedProcessLauncher", lambda: type(
        "Owner", (), {"owner_exists": lambda self, name: False}
    )())
    old_outcomes = conn.execute(
        "SELECT * FROM staged_attempt_outcomes ORDER BY dispatch_id"
    ).fetchall()
    old_promotion = conn.execute("SELECT * FROM staged_promotions").fetchall()
    database = tmp_path / "isolated.db"
    job = _failed_drive_job(conn, database, on_running=claim)
    recovered = _recover(conn, database, dispatch.dispatch_id, job.id)
    replacement = staged.get_dispatch(recovered["replacement_dispatch_id"])
    ordinal = json.loads(replacement.identity_json)["professional_ordinal"]
    assert any(row.ordinal == ordinal and row.execution_claim_token is None
               for row in attempts.ledger(candidate_id=1, stage="wfo-train-0").attempts)
    assert staged.classify_attempt_admission(replacement.dispatch_id).kind is (
        StagedAttemptAdmissionKind.CURRENT_LIVE
    )
    assert conn.execute(
        "SELECT * FROM staged_attempt_outcomes ORDER BY dispatch_id"
    ).fetchall() == old_outcomes
    assert conn.execute("SELECT * FROM staged_promotions").fetchall() == old_promotion
