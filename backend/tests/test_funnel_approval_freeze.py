"""Native freezer with isolated synthetic receipts; no MT5 and no guard mocks."""

import dataclasses
import json
from types import SimpleNamespace

import pytest

from rtb.campaign.approval_gate import freeze_approved_package
from rtb.campaign.limits import CampaignUsage
from rtb.campaign.staged_optimization_gate import evaluate_funnel_selection_gate
from rtb.causality import CausalityEvidenceRepository
from rtb.fidelity import ExecutionFidelityPolicy
from rtb.orchestrator.driver import _persist_profiled_final_oos_projection
from rtb.orchestrator.producers import _report_payload
from rtb.orchestrator.professional import ProfessionalEvidenceCoordinator, run_attested_diagnostic
from rtb.orchestrator.staged_optimization import run_funnel_selection
from rtb.storage.campaigns import (
    CampaignRepository,
    CandidateCausalAuthorityRepository,
    CandidateRepository,
)
from rtb.storage.evidence import (
    FinalOosRepository,
    HmacEvidenceAuthority,
    ProfessionalApprovalEvidenceRepository,
    ProfessionalAttemptRepository,
    StagedOptimizationRepository,
)
from rtb.storage.funnel import ExecutionFidelityRepository, FunnelCalibrationRepository
from rtb.storage.ingest import StrategyBinding
from rtb.storage.repositories import StrategyRepository
from rtb.tester.exploratory import ExploratoryExecutionReceipt, ExploratoryReservation
from tests.test_approval_gate import _seed_monte_carlo, _seed_sensitivity, _seed_walk_forward
from tests.test_orchestrator_driver import _make_profitable_report
from tests.test_professional_evidence import _DEFAULT_RESERVATION, _profile
from tests.test_professional_receipts import _causal_authority, _database, _execution
from tests.test_staged_optimization_resume import _policy


def _json(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"))


@pytest.fixture
def funnel(monkeypatch):
    monkeypatch.setenv("RTB_PROFESSIONAL_EVIDENCE_KEY", "ab" * 32)
    conn = _database()
    campaign = CampaignRepository(conn).get("c-1")
    strategy = StrategyRepository(conn).register(
        strategy_id="funnel-freeze",
        version=1,
        magic_number=7654321,
        symbol="EURUSD",
        timeframe="H1",
        created_at_utc="2026-08-14T00:00:00Z",
    )
    conn.execute(
        "UPDATE candidates SET lineage_strategy_id=?,state='BACKTESTED' WHERE id=1",
        (strategy.strategy_id,),
    )
    profile = _profile()
    profile_id = conn.execute(
        "INSERT INTO tester_execution_profiles "
        "(schema_version,model,profile_json,profile_sha256,recorded_at_utc) "
        "VALUES (1,4,?,?,?) RETURNING id",
        (profile.canonical_json(), profile.canonical_sha256(), "2026-08-14T00:00:00Z"),
    ).fetchone()[0]
    conn.execute(
        "INSERT INTO campaign_execution_profiles "
        "(campaign_id,profile_id,recorded_at_utc) VALUES (1,?,?)",
        (profile_id, "2026-08-14T00:00:00Z"),
    )
    policy = ExecutionFidelityPolicy()
    ExecutionFidelityRepository(conn).pin(
        campaign_id=1, policy=policy, recorded_at_utc="2026-08-14T00:00:00Z"
    )

    def screening(stage, point, dispatch):
        reservation = ExploratoryReservation(
            "cand-1",
            dispatch.dispatch_id,
            dispatch.plan_sha256,
            "generation-1",
            "a" * 64,
            "b" * 64,
            _json(point),
            "EURUSD",
            "H1",
            "2025-01-01T00:00:00Z",
            "2025-02-01T00:00:00Z",
            "c" * 64,
        )
        receipt = ExploratoryExecutionReceipt(
            1,
            reservation,
            1,
            "M1_OHLC",
            *("c" * 64,) * 3,
            "d" * 64,
            "e" * 64,
            "f" * 64,
            "2026-08-14T00:00:00Z",
        )
        return {"objective": 40 - point["period"], "selectable": True}, json.loads(
            receipt.canonical_json()
        )

    selection = run_funnel_selection(
        StagedOptimizationRepository(conn),
        candidate_id=1,
        points=tuple({"period": p} for p in (20, 21, 22)),
        policy=dataclasses.replace(_policy(), normalization_bounds={"period": ("20", "22")}),
        execute=screening,
        now_fn=lambda: "2026-08-14T00:00:00Z",
    )
    usage = CampaignUsage(1, 1, 1, 1.0, 1, 1.0)
    candidate = evaluate_funnel_selection_gate(
        conn,
        campaign=campaign,
        candidate=CandidateRepository(conn).get("cand-1"),
        result=selection,
        usage=usage,
        now_utc="2026-08-14T00:00:00Z",
    )
    authority = dataclasses.replace(
        _causal_authority(), campaign_profile_sha256=profile.canonical_sha256()
    )
    CandidateCausalAuthorityRepository(conn).put_once(authority)
    reservation = dataclasses.replace(
        _DEFAULT_RESERVATION,
        campaign_profile_sha256=profile.canonical_sha256(),
        causal_authority_sha256=authority.authority_sha256,
        attempt_nonce="1" * 32,
        generation_attempt_id="8" * 64,
        generation_seed_sha256="9" * 64,
        attestation_plan_sha256="a" * 64,
    )
    captured = {}

    def decisive(attempt_id, identity):
        execution = dataclasses.replace(
            _execution(attempt_id, identity, schema_version=6),
            net_profit=100.0,
            total_trades=30,
            max_drawdown=10.0,
        )
        captured.update(attempt_id=attempt_id, receipt=execution.receipt)
        return execution

    run_attested_diagnostic(
        attempts=ProfessionalAttemptRepository(conn),
        coordinator=ProfessionalEvidenceCoordinator(
            CausalityEvidenceRepository(conn), HmacEvidenceAuthority(bytes.fromhex("ab" * 32))
        ),
        candidate_db_id=1,
        campaign_key="c-1",
        authority=authority,
        reservation=reservation,
        ordinal=1,
        shortlist_position=1,
        retry_ordinal=1,
        spawn=decisive,
        dispatched_at_utc="2026-08-14T00:00:00Z",
        claimed_at_utc="2026-08-14T00:00:01Z",
        committed_at_utc="2026-08-14T00:00:03Z",
        recorded_at_utc="2026-08-14T00:00:04Z",
        stage="winner-revalidation",
        accept_fn=lambda execution: execution.net_profit > 0,
    )
    calibration = FunnelCalibrationRepository(conn)
    calibration.append_attempt(
        candidate_id=1,
        shortlist_position=1,
        model1_ordinal=selection.winner_ordinal,
        parameters_json=candidate.params_json,
        model1_objective=20.0,
        professional_attempt_id=captured["attempt_id"],
        model4_objective=10.0,
        verdict="PASS",
        receipt=captured["receipt"],
        recorded_at_utc="2026-08-14T00:00:04Z",
    )
    calibration.finalize(
        campaign_id=1,
        candidate_id=1,
        outcome="FIRST_PASS",
        policy=policy,
        recorded_at_utc="2026-08-14T00:00:04Z",
    )
    final = FinalOosRepository(conn)
    oos_reservation = dataclasses.replace(reservation, attempt_nonce="2" * 32)
    attempt = final.reserve_campaign_attempt(
        campaign_id=1,
        candidate_id=1,
        ordinal=1,
        identity=oos_reservation,
        dispatched_at_utc="2026-08-14T00:00:00Z",
    )
    receipt = _execution(attempt.attempt_id, oos_reservation, schema_version=6).receipt
    report = _make_profitable_report()
    attempts = ProfessionalAttemptRepository(conn)
    attempts.claim_execution_durable(
        attempt.attempt_id, claim_token="3" * 64, claimed_at_utc="2026-08-14T00:00:01Z"
    )
    attempts.commit(
        attempt.attempt_id,
        outcome_json=_json({"status": "completed", "report": _report_payload(report)}),
        verdict="PASS",
        receipt=receipt,
        committed_at_utc="2026-08-14T00:00:03Z",
        execution_claim_token="3" * 64,
    )
    _persist_profiled_final_oos_projection(
        conn,
        report=report,
        binding=StrategyBinding(
            strategy.strategy_id,
            strategy.version,
            strategy.magic_number,
            strategy.symbol,
            strategy.timeframe,
        ),
        campaign=campaign,
        candidate=candidate,
        usage=usage,
        oos_criterion=lambda metrics: True,
        promotion_policy=None,
        promotion_preflight=None,
        now_fn=lambda: "2026-08-14T00:00:04Z",
    )
    for seed, state in (
        (_seed_walk_forward, "WALK_FORWARD_PASSED"),
        (_seed_sensitivity, "SENSITIVITY_PASSED"),
        (_seed_monte_carlo, "MONTE_CARLO_PASSED"),
    ):
        seed(conn, 1)
        conn.execute("UPDATE candidates SET state=? WHERE id=1", (state,))
    ProfessionalApprovalEvidenceRepository(conn).append(
        candidate_id=1,
        policy_json=policy.canonical_json(),
        lineage_json=_json({"schema_version": 3, "funnel_calibration": "PASS"}),
        tester_profile_status="PASS",
        statistical_status="PASS",
        causality_status="PASS",
        walk_forward_status="PASS",
        recorded_at_utc="2026-08-14T00:00:05Z",
    )
    state = SimpleNamespace(
        conn=conn,
        campaign=campaign,
        candidate=CandidateRepository(conn).get("cand-1"),
        strategy=strategy,
        usage=usage,
    )
    yield state
    conn.close()


def _freeze(state):
    return freeze_approved_package(
        state.conn,
        campaign=state.campaign,
        candidate=state.candidate,
        strategy=state.strategy,
        code_sha256="b" * 64,
        usage=state.usage,
        now_utc="2026-08-14T00:00:06Z",
    )


def test_native_funnel_freeze_uses_authenticated_model4_without_true_wfo(funnel):
    assert funnel.conn.execute("SELECT COUNT(*) FROM true_walk_forward_results").fetchone()[0] == 0
    _freeze(funnel)
    assert CandidateRepository(funnel.conn).get("cand-1").state == "APPROVED_FOR_DEMO"


def _corrupt(conn, table, sql):
    # Deliberate isolated storage corruption, not a production recovery mechanism.
    for (name,) in conn.execute(
        "SELECT name FROM sqlite_master WHERE type='trigger' AND tbl_name=?", (table,)
    ).fetchall():
        conn.execute(f'DROP TRIGGER "{name}"')
    conn.execute(sql)


@pytest.mark.parametrize(
    "table,sql",
    [
        ("staged_selection_results", "DELETE FROM staged_selection_results"),
        (
            "staged_selection_results",
            "UPDATE staged_selection_results SET result_sha256='" + "0" * 64 + "'",
        ),
        ("staged_promotions", "UPDATE staged_promotions SET shortlist_json='{}'"),
        ("funnel_calibration_results", "DELETE FROM funnel_calibration_results"),
        (
            "funnel_calibration_results",
            "UPDATE funnel_calibration_results SET selected_parameters_json='{}'",
        ),
        (
            "funnel_calibration_results",
            "UPDATE funnel_calibration_results SET policy_sha256='" + "0" * 64 + "'",
        ),
        ("decisive_revalidation_attempts", "DELETE FROM decisive_revalidation_attempts"),
        (
            "decisive_revalidation_attempts",
            "UPDATE decisive_revalidation_attempts SET receipt_sha256='" + "0" * 64 + "'",
        ),
        (
            "decisive_revalidation_attempts",
            "UPDATE decisive_revalidation_attempts SET professional_attempt_id="
            "(SELECT attempt_id FROM professional_stage_attempts WHERE stage='final-oos')",
        ),
        (
            "professional_stage_attempts",
            "UPDATE professional_stage_attempts SET outcome_json='{}' "
            "WHERE stage='winner-revalidation'",
        ),
        (
            "professional_stage_attempts",
            "UPDATE professional_stage_attempts SET receipt_sha256='"
            + "0" * 64
            + "' WHERE stage='final-oos'",
        ),
        ("final_oos_bindings", "DELETE FROM final_oos_bindings"),
        ("final_oos_bindings", "UPDATE final_oos_bindings SET authority_sha256='" + "0" * 64 + "'"),
        ("staged_attempt_outcomes", "UPDATE staged_attempt_outcomes SET receipt_json='{}'"),
        (
            "campaign_execution_fidelity_policies",
            "UPDATE campaign_execution_fidelity_policies SET policy_json='{}'",
        ),
    ],
)
def test_funnel_freeze_refuses_missing_or_corrupt_authority_even_with_json_pass(funnel, table, sql):
    from rtb.campaign.errors import IncompleteApprovalEvidenceError

    _corrupt(funnel.conn, table, sql)
    before = funnel.conn.total_changes
    with pytest.raises(IncompleteApprovalEvidenceError):
        _freeze(funnel)
    assert funnel.conn.total_changes == before
    assert CandidateRepository(funnel.conn).get("cand-1").state == "MONTE_CARLO_PASSED"
    assert funnel.conn.execute("SELECT COUNT(*) FROM approved_packages").fetchone()[0] == 0


def test_non_funnel_professional_freeze_still_requires_true_wfo(funnel):
    from rtb.campaign.errors import IncompleteApprovalEvidenceError

    _corrupt(
        funnel.conn,
        "campaign_execution_fidelity_policies",
        "DELETE FROM campaign_execution_fidelity_policies",
    )
    with pytest.raises(IncompleteApprovalEvidenceError, match="passing true walk-forward"):
        _freeze(funnel)


def test_caller_json_funnel_pass_does_not_replace_native_selection(funnel):
    from rtb.campaign.errors import IncompleteApprovalEvidenceError

    # The PASS JSON remains present; removing its native selection authority refuses freeze.
    _corrupt(funnel.conn, "staged_selection_results", "DELETE FROM staged_selection_results")
    assert (
        json.loads(ProfessionalApprovalEvidenceRepository(funnel.conn).get(1).lineage_json)[
            "funnel_calibration"
        ]
        == "PASS"
    )
    with pytest.raises(IncompleteApprovalEvidenceError, match="funnel authority"):
        _freeze(funnel)
