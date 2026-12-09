"""Exact staged execution against isolated persisted authenticated evidence.

Trace application SQL, not SQLite's implicit trigger/foreign-key integrity reads.
"""

import json
import re

import pytest
from backend.tests.test_orchestrator_bootstrap import _valid_config
from backend.tests.test_staged_optimization_resume import _db, _run

from rtb.campaign.limits import CampaignUsage
from rtb.campaign.machine import transition
from rtb.campaign.states import CandidateState
from rtb.orchestrator import staged_execution, staged_optimization
from rtb.orchestrator.models import CandidateArtifacts
from rtb.orchestrator.staged_recovery import _oos_counts
from rtb.pipeline_config import load_profile_document
from rtb.storage.campaigns import (
    CampaignRepository,
    CandidateCausalAuthorityRepository,
    CandidateRepository,
)
from rtb.storage.db import connect
from rtb.storage.evidence import StagedOptimizationRepository


def test_exact_staged_claim_and_authenticated_pass_in_isolated_db(tmp_path, monkeypatch):
    monkeypatch.setenv("RTB_PROFESSIONAL_EVIDENCE_KEY", "ab" * 32)
    source = _db()
    conn = connect(tmp_path / "isolated.db")
    source.backup(conn)
    source.close()
    conn.execute("PRAGMA foreign_keys=ON")
    captured = {}
    real_execute_point = staged_optimization._execute_point
    real_claim = StagedOptimizationRepository.claim

    def capture(*args, **kwargs):
        if kwargs["stage"] == "DECISIVE_MODEL4":
            captured["execute"] = kwargs["execute"]
        return real_execute_point(*args, **kwargs)

    def stop_before_claim(repo, dispatch_id, *args, **kwargs):
        dispatch = repo.get_dispatch(dispatch_id)
        if dispatch.stage == "DECISIVE_MODEL4":
            raise RuntimeError("stop before decisive claim")
        return real_claim(repo, dispatch_id, *args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(staged_optimization, "_execute_point", capture)
        patch.setattr(StagedOptimizationRepository, "claim", stop_before_claim)
        with pytest.raises(RuntimeError, match="stop before decisive claim"):
            _run(conn, [])

    repo = StagedOptimizationRepository(conn)
    dispatch = next(row for row in repo.list_dispatches(1) if row.stage == "DECISIVE_MODEL4")
    before = _oos_counts(conn, 1, 1)
    before_changes = conn.total_changes
    assert _oos_counts(conn, 1, 1) == before
    assert conn.total_changes == before_changes
    counts_before = len(repo.list_dispatches(1))
    charges_before = sum(row.search_cost_charge for row in repo.list_dispatches(1))
    calls = []

    def execute(stage, point, selected):
        calls.append((stage, point, selected.dispatch_id))
        return captured["execute"](stage, point, selected)

    statements = []
    conn.set_trace_callback(statements.append)
    try:
        result = staged_optimization.execute_existing_staged_dispatch(
            repo, candidate_id=1, dispatch_id=dispatch.dispatch_id,
            execute=execute, now_fn=lambda: "2026-08-19T00:00:00.000000Z",
        )
    finally:
        conn.set_trace_callback(None)
    for statement in statements:
        normalized = " ".join(statement.lower().split())
        assert not re.search(r"\bselect\b.*\bfrom\s+(oos_results|final_oos_bindings)\b", normalized)
        assert not re.search(
            r"\binsert\s+into\s+(oos_results|oos_dispatch_owners|final_oos_owners|"
            r"final_oos_bindings|candidate_causal_authorities|causal_validation_results)\b",
            normalized,
        )
    assert calls == [("DECISIVE_MODEL4", json.loads(dispatch.identity_json)["parameters"],
                      dispatch.dispatch_id)]
    assert result["dispatch_id"] == dispatch.dispatch_id
    assert repo.outcome(dispatch.dispatch_id)[0] == "PASS"
    identity = json.loads(dispatch.identity_json)
    repo.require_authenticated_ranking(
        dispatch, objective_name=identity["objective_name"],
        minimum_trades=identity["minimum_trades"],
    )
    attempt = conn.execute(
        "SELECT ordinal,state,verdict FROM professional_stage_attempts WHERE attempt_id=?",
        (result["attempt_id"],),
    ).fetchone()
    assert attempt == (identity["professional_ordinal"], "COMMITTED", "PASS")
    assert conn.execute(
        "SELECT COUNT(*) FROM staged_attempt_claims WHERE dispatch_id=?", (dispatch.dispatch_id,),
    ).fetchone() == (1,)
    assert len(repo.list_dispatches(1)) == counts_before
    assert sum(row.search_cost_charge for row in repo.list_dispatches(1)) == charges_before
    assert _oos_counts(conn, 1, 1) == before
    with pytest.raises(staged_optimization.StagedOptimizationBlocked, match="unclaimed"):
        staged_optimization.execute_existing_staged_dispatch(
            repo, candidate_id=1, dispatch_id=dispatch.dispatch_id,
            execute=execute, now_fn=lambda: "later",
        )
    assert len(calls) == 1
    conn.close()


@pytest.mark.parametrize("tester_failure", [False, True])
def test_exact_command_runs_real_producer_against_owned_test_boundary(
    tmp_path, monkeypatch, tester_failure,
):
    import dataclasses
    import hashlib
    from types import SimpleNamespace

    from backend.tests.test_flow_minting import _design
    from backend.tests.test_orchestrator_driver import _make_profitable_report
    from backend.tests.test_production_path_integration import _bind_profile_to_campaign
    from backend.tests.test_professional_evidence import _DEFAULT_POST_RUN_EVIDENCE, _receipt

    from rtb.orchestrator.producers import ProfessionalBoundaryExecution
    from rtb.owned_process import (
        OwnedProcessMetadata,
        owned_artifact_composite_sha256,
        seal_post_run_artifacts,
        snapshot_spawn_origin,
    )
    from rtb.storage.campaigns import CandidateCausalAuthority, ExecutionProfileRepository
    from rtb.storage.generation_attempts import GenerationAttemptRepository
    from rtb.storage.strategy_designs import StrategyDesignRepository

    monkeypatch.setenv("RTB_PROFESSIONAL_EVIDENCE_KEY", "ab" * 32)
    config = tmp_path / "config" / "pipeline.json"
    config.parent.mkdir()
    document = _valid_config()
    document["optimization"]["axes"] = [{"name": "p", "step": 1, "n_steps": 1}]
    config.write_text(json.dumps(document), encoding="utf-8")
    loaded = load_profile_document(config)
    database = tmp_path / "isolated.db"
    conn = connect(database)
    limits = {"max_candidates": 10, "max_generations": 10, "max_optimization_passes": 1,
              "max_campaign_runtime_seconds": 1000, "max_parameter_count": 10,
              "max_strategy_complexity_score": 10}
    campaign = CampaignRepository(conn).create(
        campaign_id="c-1", spec_json="{}", limits=limits,
        train_start_utc="2025-01-01T00:00:00Z", train_end_utc="2025-01-31T00:00:00Z",
        validation_start_utc="2025-02-01T00:00:00Z", validation_end_utc="2025-02-01T00:00:00Z",
        oos_start_utc="2025-02-02T00:00:00Z", oos_end_utc="2025-02-03T00:00:00Z",
        created_at_utc="2025-01-01T00:00:00Z",
        execution_fidelity=loaded.profile.execution_fidelity,
    )
    candidate = CandidateRepository(conn).create(
        campaign_id=campaign.id, candidate_id="cand-1", params_json='{"p":1}', generation=1,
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
    designs.draft(
        campaign_id=campaign.id, design_id="design-test",
        design_json=_design().model_dump_json(), created_at_utc="2026-08-19T00:00:00Z",
    )
    designs.finalize_generated(
        design_id="design-test", candidate_id=candidate.id, code_sha256=code_sha,
        finalized_at_utc="2026-08-19T00:00:01Z",
    )
    for state in (CandidateState.COMPILED, CandidateState.SMOKE_TEST_PASSED,
                  CandidateState.BACKTESTED):
        candidate = transition(
            conn, campaign=campaign, candidate=candidate, target_state=state,
            now_utc="2026-08-19T00:00:01Z", usage=CampaignUsage(1, 1, 0, 0, 1, 1),
        )
    generations = GenerationAttemptRepository(conn)
    attempt = generations.allocate(
        design_id="design-test", candidate_key=candidate.candidate_id,
        generation_input_sha256="1" * 64, recorded_at_utc="2026-08-19T00:00:02Z",
    )
    seed = generations.append_seed(
        attempt_id=attempt.attempt_id, source_text="// test", plan_json='{"dependencies":[]}',
        recorded_at_utc="2026-08-19T00:00:03Z",
    )
    generations.append_code_authority(
        attempt_id=attempt.attempt_id, seed_sha256=seed.seed_sha256, ex5_sha256=code_sha,
        recorded_at_utc="2026-08-19T00:00:04Z",
    )
    generations.finish_success(
        attempt_id=attempt.attempt_id, ex5_path=executable, recorded_at_utc="2026-08-19T00:00:05Z",
    )
    generations.select_success(
        candidate_key=candidate.candidate_id, attempt_id=attempt.attempt_id,
        recorded_at_utc="2026-08-19T00:00:06Z",
    )
    CandidateCausalAuthorityRepository(conn).put_once(CandidateCausalAuthority(
        campaign.id, candidate.id, candidate.candidate_id, "c" * 64, code_sha,
        projection.campaign_profile_sha256, projection.runtime_profile_sha256,
        "UTC", (("EMA", "H1", 14),), "2026-08-19T00:00:07Z",
    ))
    original_claim = StagedOptimizationRepository.claim

    def stop_before_claim(repo, dispatch_id, *args, **kwargs):
        if repo.get_dispatch(dispatch_id).stage == "DECISIVE_MODEL4":
            raise RuntimeError("stop before decisive claim")
        return original_claim(repo, dispatch_id, *args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(StagedOptimizationRepository, "claim", stop_before_claim)
        with pytest.raises(RuntimeError, match="stop before decisive claim"):
            _run(conn, [])
    repo = StagedOptimizationRepository(conn)
    dispatch = next(row for row in repo.list_dispatches(1) if row.stage == "DECISIVE_MODEL4")
    calls = []

    class TesterBoundary:
        def execute_exploratory(self, **kwargs):
            pytest.fail("sealed screening must not rerun")

        def __call__(self, **kwargs):
            reservation = kwargs["reservation"]
            calls.append((
                kwargs["stage"], kwargs["ordinal"], reservation.requested_parameters_json,
            ))
            if tester_failure:
                raise RuntimeError("synthetic tester failure")
            journal = tmp_path / "journal.log"
            report = tmp_path / "report.htm"
            journal.write_bytes(b"before")
            report.write_bytes(b"test report")
            origin = snapshot_spawn_origin(
                owner_name="Global\\\\test-owned", metadata=OwnedProcessMetadata(
                    7, kwargs["recorded_at_utc"], "terminal64.exe", "terminal64.exe /portable",
                ), terminal_data_dir=tmp_path, lease_sha256="7" * 64,
                journal_path=journal, report_path=report,
            )
            journal.write_bytes(b"before\\nowned")
            sealed = seal_post_run_artifacts(
                origin, owner_name="Global\\\\test-owned", journal_path=journal, report_path=report,
            )
            post = dataclasses.replace(
                _DEFAULT_POST_RUN_EVIDENCE,
                reservation_sha256=reservation.canonical_sha256(),
                causal_authority_sha256=reservation.causal_authority_sha256,
                actual_period=reservation.requested_period,
                effective_parameters_json=reservation.requested_parameters_json,
                actual_window_from_utc=reservation.requested_window_from_utc,
                actual_window_to_utc=reservation.requested_window_to_utc,
                report_sha256=sealed.report_sha256, spawn_origin_json=origin.canonical_json(),
                artifact_evidence_json=sealed.canonical_json(),
                owned_composite_sha256=owned_artifact_composite_sha256(origin, sealed),
            )
            receipt = dataclasses.replace(
                _receipt(reservation_identity=reservation, post_run_evidence=post),
                report_sha256=sealed.report_sha256, recorded_at_utc=kwargs["recorded_at_utc"],
            )
            return ProfessionalBoundaryExecution(receipt, 100.0, 30, b"", _make_profitable_report())

    args = SimpleNamespace(
        candidate_id=candidate.candidate_id, dispatch_id=dispatch.dispatch_id,
        terminal_id="research_01", profile_sha256=loaded.sha256, loaded_profile=loaded,
        config=str(config), workspace_root=tmp_path,
    )
    artifacts = CandidateArtifacts(executable, "EURUSD", "H1", code_sha)
    before = _oos_counts(conn, campaign.id, candidate.id)
    dispatches_before = repo.list_dispatches(candidate.id)
    charges_before = sum(row.search_cost_charge for row in dispatches_before)
    statements = []
    conn.set_trace_callback(statements.append)
    if tester_failure:
        try:
            with pytest.raises(RuntimeError, match="synthetic tester failure"):
                staged_execution.execute_exact_dispatch(
                    conn, args=args, approved=None, campaign=campaign, candidate=candidate,
                    artifacts=artifacts, configs=loaded.profile.to_pipeline_configs(),
                    boundary=TesterBoundary(),
                )
        finally:
            conn.set_trace_callback(None)
        assert repo.claimed_uncommitted(dispatch.dispatch_id)
        assert repo.outcome(dispatch.dispatch_id) is None
        with pytest.raises(staged_execution.StagedExecutionRefusal, match="latest eligible"):
            staged_execution.execute_exact_dispatch(
                conn, args=args, approved=None, campaign=campaign, candidate=candidate,
                artifacts=artifacts, configs=loaded.profile.to_pipeline_configs(),
                boundary=TesterBoundary(),
            )
        assert len(calls) == 1
        assert repo.list_dispatches(candidate.id) == dispatches_before
        assert _oos_counts(conn, campaign.id, candidate.id) == before
        conn.close()
        return
    try:
        result = staged_execution.execute_exact_dispatch(
            conn, args=args, approved=None, campaign=campaign, candidate=candidate,
            artifacts=artifacts, configs=loaded.profile.to_pipeline_configs(),
            boundary=TesterBoundary(),
        )
    finally:
        conn.set_trace_callback(None)
    for statement in statements:
        normalized = " ".join(statement.lower().split())
        assert not re.search(
            r"\binsert\s+into\s+(oos_results|oos_dispatch_owners|final_oos_owners|"
            r"final_oos_bindings|candidate_causal_authorities|causal_validation_results)\b",
            normalized,
        )
        assert not ("select" in normalized and "metrics_json" in normalized
                    and "from oos_results" in normalized)
    assert result["status"] == "executed"
    assert result["oos_before"] == result["oos_after"] == before
    assert calls == [("optimization", result["professional_ordinal"],
                      json.dumps(json.loads(dispatch.identity_json)["parameters"],
                                 sort_keys=True, separators=(",", ":")))]
    assert repo.outcome(dispatch.dispatch_id)[0] == "PASS"
    identity = json.loads(dispatch.identity_json)
    ranking = repo.require_authenticated_ranking(
        dispatch, objective_name=identity["objective_name"],
        minimum_trades=identity["minimum_trades"],
    )
    assert conn.execute(
        "SELECT ordinal,state,verdict FROM professional_stage_attempts WHERE attempt_id=?",
        (ranking["attempt_id"],),
    ).fetchone() == (identity["professional_ordinal"], "COMMITTED", "PASS")
    assert conn.execute(
        "SELECT COUNT(*) FROM staged_attempt_claims WHERE dispatch_id=?", (dispatch.dispatch_id,),
    ).fetchone() == (1,)
    assert repo.list_dispatches(candidate.id) == dispatches_before
    assert sum(row.search_cost_charge for row in repo.list_dispatches(candidate.id)) == (
        charges_before
    )
    with pytest.raises(staged_execution.StagedExecutionRefusal, match="latest eligible"):
        staged_execution.execute_exact_dispatch(
            conn, args=args, approved=None, campaign=campaign, candidate=candidate,
            artifacts=artifacts, configs=loaded.profile.to_pipeline_configs(),
            boundary=TesterBoundary(),
        )
    assert len(calls) == 1
    assert _oos_counts(conn, campaign.id, candidate.id) == before
    conn.close()
