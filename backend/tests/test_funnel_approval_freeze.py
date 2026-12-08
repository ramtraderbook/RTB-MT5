"""Native freezer with isolated synthetic receipts; no MT5 execution."""

import dataclasses
import hashlib
import json
from types import SimpleNamespace

import pytest

from rtb.campaign.approval_gate import freeze_approved_package
from rtb.campaign.limits import CampaignUsage
from rtb.campaign.professional_approval import require_profiled_final_oos_binding
from rtb.campaign.professional_gates import (
    EvidenceVerdict,
    OOSPromotionPolicy,
    OOSPromotionResult,
    OOSSignificanceEvidence,
    oos_decision_metrics_json,
)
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
def funnel(monkeypatch, request):
    retry_history = getattr(request, "param", False) is True
    second_choice = getattr(request, "param", False) == "second"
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
            "1" * 64,
            "a" * 64,
            "b" * 64,
            _json(point),
            "EURUSD",
            "M1",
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
    if retry_history:
        attempts = ProfessionalAttemptRepository(conn)
        previous = attempts.reserve_durable(
            candidate_id=1, stage="winner-revalidation", ordinal=1,
            identity=dataclasses.replace(reservation, attempt_nonce="4" * 32),
            shortlist_position=1, retry_ordinal=1,
            dispatched_at_utc="2026-08-14T00:00:00Z",
        )
        attempts.claim_execution_durable(
            previous.attempt_id, claim_token="5" * 64,
            claimed_at_utc="2026-08-14T00:00:01Z",
        )
        attempts.commit(
            previous.attempt_id,
            outcome_json=_json({"status": "execution_failed", "error": {
                "type": "RuntimeError", "message": "missing authenticated deadline",
            }}),
            verdict="INCONCLUSIVE", receipt=None,
            committed_at_utc="2026-08-14T00:00:02Z", execution_claim_token="5" * 64,
        )

    def execution_for(attempt_id, identity):
        execution = _execution(attempt_id, identity, schema_version=6)
        receipt = dataclasses.replace(
            execution.receipt,
            post_run_evidence=dataclasses.replace(
                execution.receipt.post_run_evidence,
                effective_parameters_json=identity.requested_parameters_json,
            ),
        )
        log = json.loads(execution.diagnostic_log)
        log["receipt_sha256"] = receipt.canonical_sha256()
        return dataclasses.replace(execution, receipt=receipt, diagnostic_log=_json(log).encode())

    if second_choice:
        failed = {}

        def rejected(attempt_id, identity):
            execution = execution_for(attempt_id, identity)
            failed.update(attempt_id=attempt_id, receipt=execution.receipt)
            return dataclasses.replace(execution, net_profit=-10.0, total_trades=30)

        run_attested_diagnostic(
            attempts=ProfessionalAttemptRepository(conn),
            coordinator=ProfessionalEvidenceCoordinator(
                CausalityEvidenceRepository(conn), HmacEvidenceAuthority(bytes.fromhex("ab" * 32))
            ),
            candidate_db_id=1, campaign_key="c-1", authority=authority,
            reservation=reservation, ordinal=1, shortlist_position=1, retry_ordinal=1,
            spawn=rejected, stage="winner-revalidation", accept_fn=lambda execution: False,
            dispatched_at_utc="2026-08-14T00:00:00Z",
            claimed_at_utc="2026-08-14T00:00:01Z",
            committed_at_utc="2026-08-14T00:00:03Z",
            recorded_at_utc="2026-08-14T00:00:04Z",
        )
        FunnelCalibrationRepository(conn).append_attempt(
            candidate_id=1, shortlist_position=1, model1_ordinal=selection.winner_ordinal,
            parameters_json=candidate.params_json, model1_objective=20.0,
            professional_attempt_id=failed["attempt_id"], model4_objective=-1.0,
            verdict="FAIL", receipt=failed["receipt"], recorded_at_utc="2026-08-14T00:00:04Z",
        )
        promoted = json.loads(conn.execute(
            "SELECT shortlist_json FROM staged_promotions WHERE candidate_id=1",
        ).fetchone()[0])["shortlist"][1]
        conn.execute(
            "UPDATE candidates SET params_json=? WHERE id=1", (promoted["parameters_json"],),
        )
        candidate = CandidateRepository(conn).get("cand-1")
        reservation = dataclasses.replace(
            reservation, attempt_nonce="7" * 32,
            requested_parameters_json=candidate.params_json,
        )

    captured = {}

    def decisive(attempt_id, identity):
        execution = dataclasses.replace(
            execution_for(attempt_id, identity),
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
        ordinal=2 if retry_history or second_choice else 1,
        shortlist_position=2 if second_choice else 1,
        retry_ordinal=2 if retry_history else 1,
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
        shortlist_position=2 if second_choice else 1,
        model1_ordinal=promoted["ordinal"] if second_choice else selection.winner_ordinal,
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
        outcome="SECOND_PASS" if second_choice else "FIRST_PASS",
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
    receipt = execution_for(attempt.attempt_id, oos_reservation).receipt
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
    if not retry_history and not second_choice:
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
        second_choice=second_choice,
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


def test_opt_in_funnel_freeze_refuses_missing_true_wfo(funnel):
    from rtb.campaign.errors import IncompleteApprovalEvidenceError
    from rtb.storage.campaigns import CampaignTrueWalkForwardConfigRepository
    from rtb.walkforward.config import ProfessionalWalkForwardConfig, WalkForwardMode

    config = ProfessionalWalkForwardConfig(
        WalkForwardMode.ANCHORED, 2, 365, 182, 182, funnel_stage=True,
    )
    CampaignTrueWalkForwardConfigRepository(funnel.conn).put_once(
        funnel.campaign.id, config_json=config.canonical_json(),
        recorded_at_utc="2026-08-14T00:00:00Z",
    )
    with pytest.raises(IncompleteApprovalEvidenceError):
        _freeze(funnel)
    assert CandidateRepository(funnel.conn).get("cand-1").state == "MONTE_CARLO_PASSED"


@pytest.mark.parametrize("verdict", ["PASS", "FAIL"])
@pytest.mark.parametrize("denied_reservation", [None, 1, 2, 3])
@pytest.mark.parametrize("extra_stage,ordinal", [("wfo-train-0", 3), ("wfo-validate-0", 2)])
def test_real_funnel_wfo_producer_crash_resume_and_search_cost(
    funnel, monkeypatch, verdict, denied_reservation, extra_stage, ordinal
):
    from rtb.orchestrator.producers import (
        ProfessionalBoundaryExecution,
        build_true_walk_forward_producer,
    )
    from rtb.storage.evidence import ProfessionalAttemptRepository, StagedOptimizationRepository
    from rtb.walkforward.config import ProfessionalWalkForwardConfig, WalkForwardMode
    from rtb.walkforward.professional import (
        TrueWalkForwardCheckpointRepository,
        require_authenticated_true_walk_forward_failure,
        require_authenticated_true_walk_forward_result,
    )
    row = funnel.conn.execute(
        "SELECT professional_attempt_id FROM decisive_revalidation_attempts "
        "WHERE candidate_id=1 AND verdict='PASS'"
    ).fetchone()
    winner = ProfessionalAttemptRepository(funnel.conn).require_passing_attempt(
        attempt_id=row[0], candidate_id=1, stage="winner-revalidation"
    )
    from rtb.tester.receipt import TesterExecutionReceipt
    original_identity = TesterExecutionReceipt.from_json(winner.receipt_json).reservation_identity
    def reservation(_conn, _campaign, _candidate, _artifacts, parameters, *, stage, ordinal,
                    from_date, to_date):
        return dataclasses.replace(
            original_identity, requested_parameters_json=_json(parameters),
            requested_window_from_utc=f"{from_date.isoformat()}T00:00:00Z", 
            requested_window_to_utc=f"{to_date.isoformat()}T00:00:00Z",
            attempt_nonce=hashlib.sha256(f"cand-1:{stage}:{ordinal}".encode()).hexdigest()[:32],
        )
    monkeypatch.setattr("rtb.orchestrator.producers._reservation", reservation)
    monkeypatch.setattr("rtb.orchestrator.producers._persisted_evaluation_mode", lambda *_: "tick")
    calls = []
    def boundary(**kwargs):
        calls.append(kwargs["stage"])
        if kwargs["before_dispatch"] is not None:
            kwargs["before_dispatch"]()
        identity = kwargs["reservation"]
        base = _execution(kwargs["attempt_id"], identity, schema_version=6).receipt
        receipt = dataclasses.replace(
            base, reservation_identity=identity, recorded_at_utc="2026-08-14T00:00:04Z",
            post_run_evidence=dataclasses.replace(
                base.post_run_evidence, reservation_sha256=identity.canonical_sha256(),
                causal_authority_sha256=identity.causal_authority_sha256,
                effective_parameters_json=identity.requested_parameters_json,
                actual_window_from_utc=identity.requested_window_from_utc,
                actual_window_to_utc=identity.requested_window_to_utc,
            ),
        )
        return ProfessionalBoundaryExecution(
            receipt, 10.0 if verdict == "PASS" else -10.0, 30, report=_make_profitable_report()
        )
    from rtb.orchestrator.models import OperatorDecisionRequiredError

    reservations = []
    denied = [False]
    def reserve(kind, subject):
        if (not denied[0] and denied_reservation is not None
                and subject not in {item[1] for item in reservations}
                and len({item[1] for item in reservations}) + 1 == denied_reservation):
            denied[0] = True
            raise OperatorDecisionRequiredError(reason="budget exhausted")
        assert subject not in {item[1] for item in reservations}, "duplicate reservation"
        reservations.append((kind, subject))

    producer = build_true_walk_forward_producer(boundary, reserve_execution_fn=reserve)
    config = ProfessionalWalkForwardConfig(
        WalkForwardMode.ANCHORED, 2, 20, 5, 5, max_fold_profit_share=1.0, funnel_stage=True,
    )
    arguments = dict(conn=funnel.conn, approved=None, campaign=funnel.campaign,
                     candidate=funnel.candidate, artifacts=None,
                     parameters=json.loads(funnel.candidate.params_json), config=config,
                     optimization_config=None, now_fn=lambda: "2026-08-14T00:00:04Z")
    append = TrueWalkForwardCheckpointRepository.append
    crashed = [False]
    def crash_after_validation(self, **kwargs):
        saved = append(self, **kwargs)
        if kwargs["kind"] == "VALIDATION" and kwargs["fold_index"] == 0 and not crashed[0]:
            crashed[0] = True
            raise SystemExit("after first validation")
        return saved
    monkeypatch.setattr(TrueWalkForwardCheckpointRepository, "append", crash_after_validation)
    if denied_reservation is not None:
        with pytest.raises(OperatorDecisionRequiredError, match="budget exhausted"):
            producer(**arguments)
    with pytest.raises(SystemExit, match="after first validation"):
        producer(**arguments)
    before = list(calls)
    assert before.count("wfo-validate-0") == 1
    producer(**arguments)
    assert calls.count("wfo-validate-0") == 1
    assert calls.count("wfo-validate-1") == 1
    assert {kind for kind, _ in reservations} == {"TRUE_WALK_FORWARD_MODEL4"}
    assert len({subject for _, subject in reservations}) == 6
    assert len(reservations) == 6
    cost = StagedOptimizationRepository(funnel.conn).funnel_search_cost(1)
    assert cost["status"] == "complete", cost
    def unavailable_search_cost(*args, **kwargs):
        raise ValueError("reporting projection unavailable")
    monkeypatch.setattr(StagedOptimizationRepository, "funnel_search_cost", unavailable_search_cost)
    if verdict == "PASS":
        from rtb.storage.campaigns import CampaignTrueWalkForwardConfigRepository

        result = require_authenticated_true_walk_forward_result(
            funnel.conn, campaign_id=1, candidate_id=1,
            attempt_repository=ProfessionalAttemptRepository(funnel.conn),
        )
        CampaignTrueWalkForwardConfigRepository(funnel.conn).put_once(
            1, config_json=config.canonical_json(), recorded_at_utc="2026-08-14T00:00:00Z"
        )
        from pathlib import Path

        from rtb.campaign.robustness_config_store import (
            canonical_config_json,
            canonical_monte_carlo_json,
        )
        from rtb.orchestrator.driver import _persist_professional_approval_evidence
        from rtb.orchestrator.models import CandidateArtifacts
        from rtb.storage.campaigns import (
            CampaignRobustnessConfigRepository,
            ExecutionProfileRepository,
        )
        from tests.test_orchestrator_driver import _configs

        configs = _configs()
        CampaignRobustnessConfigRepository(funnel.conn).put_once(
            1, walk_forward_json=canonical_config_json(configs.walk_forward),
            sensitivity_json=canonical_config_json(configs.sensitivity),
            monte_carlo_json=canonical_monte_carlo_json(configs.monte_carlo),
            optimization_json=canonical_config_json(configs.optimization),
            recorded_at_utc="2026-08-14T00:00:05Z",
        )
        _corrupt(funnel.conn, "professional_approval_evidence",
                 "DELETE FROM professional_approval_evidence")
        project = ExecutionProfileRepository.project_for_campaign
        with monkeypatch.context() as context:
            context.setattr(ExecutionProfileRepository, "project_for_campaign",
                            lambda self, campaign_id: dataclasses.replace(
                                project(self, campaign_id), decisive_status="PROFILE_ELIGIBLE"))
            _persist_professional_approval_evidence(
                funnel.conn, campaign=funnel.campaign, candidate=funnel.candidate,
                strategy=funnel.strategy,
                artifacts=CandidateArtifacts(Path("unused.ex5"), "EURUSD", "H1", "b" * 64),
                recorded_at_utc="2026-08-14T00:00:05Z",
            )
        summary = ProfessionalApprovalEvidenceRepository(funnel.conn).get(1)
        lineage = json.loads(summary.lineage_json)
        assert lineage["true_walk_forward_result_sha256"] == hashlib.sha256(
            result.canonical_json().encode()).hexdigest()
        assert lineage["true_walk_forward_pin_sha256"] == hashlib.sha256(
            config.canonical_json().encode()).hexdigest()
        assert sum(item["stage"].startswith("wfo-") for item in lineage["attempts"]) == 6
        assert json.loads(summary.policy_json)["true_walk_forward"] == json.loads(
            config.canonical_json())
        _freeze(funnel)
        assert CandidateRepository(funnel.conn).get("cand-1").state == "APPROVED_FOR_DEMO"
        # An unfinished OOS attempt must not invalidate already authenticated WFO on resume.
        ProfessionalAttemptRepository(funnel.conn).reserve_durable(
            candidate_id=1, stage="final-oos", ordinal=99,
            identity=dataclasses.replace(original_identity, attempt_nonce="9" * 32),
            dispatched_at_utc="2026-08-14T00:00:00Z",
        )
        require_authenticated_true_walk_forward_result(
            funnel.conn, campaign_id=1, candidate_id=1,
            attempt_repository=ProfessionalAttemptRepository(funnel.conn),
        )
        from rtb.storage.evidence import ProfessionalAttemptSnapshotRepository
        from rtb.walkforward.errors import FoldExecutionError

        require_snapshot = ProfessionalAttemptSnapshotRepository.require_passing_attempt_snapshot
        def mismatched_generation(self, **kwargs):
            snapshot = require_snapshot(self, **kwargs)
            if kwargs["stage"].startswith("wfo-"):
                identity = json.loads(snapshot.identity_json)
                identity["generation_attempt_id"] = "0" * 64
                return dataclasses.replace(snapshot, identity_json=_json(identity))
            return snapshot
        with monkeypatch.context() as context:
            context.setattr(ProfessionalAttemptSnapshotRepository,
                            "require_passing_attempt_snapshot", mismatched_generation)
            with pytest.raises(FoldExecutionError, match="authority is incomplete"):
                require_authenticated_true_walk_forward_result(
                    funnel.conn, campaign_id=1, candidate_id=1,
                    attempt_repository=ProfessionalAttemptRepository(funnel.conn),
                )
    else:
        result = require_authenticated_true_walk_forward_failure(
            funnel.conn, campaign_id=1, candidate_id=1, config=config,
            attempt_repository=ProfessionalAttemptRepository(funnel.conn),
        )
        from rtb.walkforward.errors import FoldExecutionError

        plan, original_digest = funnel.conn.execute(
            "SELECT payload_json,payload_sha256 FROM true_walk_forward_checkpoints "
            "WHERE kind='PLAN'"
        ).fetchone()
        payload = json.loads(plan)
        payload["staged_shortlist_binding"]["promotion_sha256"] = "0" * 64
        digest = hashlib.sha256(_json({
            "candidate_id": 1, "fold_index": -1, "kind": "PLAN", "ordinal": 0,
            "payload": payload,
        }).encode()).hexdigest()
        _corrupt(funnel.conn, "true_walk_forward_checkpoints", "SELECT 1")
        funnel.conn.execute(
            "UPDATE true_walk_forward_checkpoints SET payload_json=?,payload_sha256=? "
            "WHERE kind='PLAN'", (_json(payload), digest),
        )
        with pytest.raises(FoldExecutionError):
            require_authenticated_true_walk_forward_failure(
                funnel.conn, campaign_id=1, candidate_id=1, config=config,
                attempt_repository=ProfessionalAttemptRepository(funnel.conn),
            )
        funnel.conn.execute(
            "UPDATE true_walk_forward_checkpoints SET payload_json=?,payload_sha256=? "
            "WHERE kind='PLAN'", (plan, original_digest),
        )

    # Extra uncommitted training or validation work is not checkpoint-bound authority.
    ProfessionalAttemptRepository(funnel.conn).reserve_durable(
        candidate_id=1, stage=extra_stage, ordinal=ordinal,
        identity=dataclasses.replace(original_identity, attempt_nonce="a" * 32),
        dispatched_at_utc="2026-08-14T00:00:00Z",
    )
    from rtb.walkforward.errors import FoldExecutionError

    with pytest.raises(FoldExecutionError, match="authority is incomplete"):
        if verdict == "PASS":
            require_authenticated_true_walk_forward_result(
                funnel.conn, campaign_id=1, candidate_id=1,
                attempt_repository=ProfessionalAttemptRepository(funnel.conn),
            )
        else:
            require_authenticated_true_walk_forward_failure(
                funnel.conn, campaign_id=1, candidate_id=1, config=config,
                attempt_repository=ProfessionalAttemptRepository(funnel.conn),
            )
    assert len(result.folds) == 2
    assert cost["selection_counts"]["wfo_selection_model4"] == 4
    assert cost["validation_counts"]["wfo_validation_model4"] == 2


def test_unattended_true_wfo_refuses_before_any_dispatch(funnel):
    from rtb.orchestrator.models import OperatorDecisionRequiredError
    from rtb.orchestrator.producers import build_true_walk_forward_producer
    from rtb.walkforward.config import ProfessionalWalkForwardConfig, WalkForwardMode

    calls = []
    producer = build_true_walk_forward_producer(
        lambda **kwargs: calls.append(kwargs), unattended=True
    )
    config = ProfessionalWalkForwardConfig(
        WalkForwardMode.ANCHORED, 2, 20, 5, 5, funnel_stage=True,
    )
    with pytest.raises(OperatorDecisionRequiredError, match="budget"):
        producer(conn=funnel.conn, approved=None, campaign=funnel.campaign,
                 candidate=funnel.candidate, artifacts=None, parameters={}, config=config,
                 optimization_config=None, now_fn=lambda: "now")
    assert calls == []
    assert funnel.conn.execute(
        "SELECT COUNT(*) FROM true_walk_forward_checkpoints"
    ).fetchone() == (0,)


def _profiled_final_oos_binding(state) -> StrategyBinding:
    return StrategyBinding(
        state.strategy.strategy_id,
        state.strategy.version,
        state.strategy.magic_number,
        state.strategy.symbol,
        state.strategy.timeframe,
    )


def _enriched_oos_envelope(raw_metrics: str) -> str:
    return oos_decision_metrics_json(
        raw_metrics,
        result=OOSPromotionResult(
            EvidenceVerdict.PASS,
            (),
            OOSSignificanceEvidence(30, 20, 1.5, 66.0, 40.0, 50.0, 80.0, True, "above"),
        ),
        policy=OOSPromotionPolicy.calibrated_defaults(),
        search_cost=1,
    )


def _corrupt(conn, table, sql):
    # Deliberate isolated storage corruption, not a production recovery mechanism.
    for (name,) in conn.execute(
        "SELECT name FROM sqlite_master WHERE type='trigger' AND tbl_name=?", (table,)
    ).fetchall():
        conn.execute(f'DROP TRIGGER "{name}"')
    conn.execute(sql)


def test_profiled_final_oos_binding_accepts_enriched_v1_raw_metrics(funnel):
    from rtb.storage.campaigns import OOSResultRepository

    oos = OOSResultRepository(funnel.conn).get(funnel.campaign.id)
    assert oos is not None
    envelope = _enriched_oos_envelope(oos.metrics_json)
    _corrupt(
        funnel.conn,
        "oos_results",
        "UPDATE oos_results SET metrics_json=" + repr(envelope),
    )
    final = FinalOosRepository(funnel.conn)
    values = final.require_binding(
        campaign_id=funnel.campaign.id, candidate_id=funnel.candidate.id
    )
    values["metrics_sha256"] = hashlib.sha256(envelope.encode()).hexdigest()
    canonical = json.dumps(values, sort_keys=True, separators=(",", ":"))
    signature = final._authority.sign(canonical.encode())
    _corrupt(
        funnel.conn,
        "final_oos_bindings",
        "UPDATE final_oos_bindings SET metrics_sha256=" + repr(values["metrics_sha256"])
        + ", authority_sha256=" + repr(signature),
    )
    require_profiled_final_oos_binding(
        funnel.conn,
        campaign=funnel.campaign,
        candidate=funnel.candidate,
        binding=_profiled_final_oos_binding(funnel),
    )


def test_profiled_final_oos_binding_rejects_tampered_envelope_raw_metrics(funnel):
    from rtb.storage.campaigns import OOSResultRepository

    oos = OOSResultRepository(funnel.conn).get(funnel.campaign.id)
    assert oos is not None
    envelope = json.loads(_enriched_oos_envelope(oos.metrics_json))
    envelope["raw_backtest_metrics"]["total_net_profit"] = -999.0
    _corrupt(
        funnel.conn,
        "oos_results",
        "UPDATE oos_results SET metrics_json=" + repr(_json(envelope)),
    )
    with pytest.raises(ValueError, match="persisted evidence differs"):
        require_profiled_final_oos_binding(
            funnel.conn,
            campaign=funnel.campaign,
            candidate=funnel.candidate,
            binding=_profiled_final_oos_binding(funnel),
        )


def test_profiled_final_oos_binding_rejects_unknown_envelope_version(funnel):
    from rtb.storage.campaigns import OOSResultRepository

    oos = OOSResultRepository(funnel.conn).get(funnel.campaign.id)
    assert oos is not None
    envelope = json.loads(_enriched_oos_envelope(oos.metrics_json))
    envelope["envelope_version"] = 2
    _corrupt(
        funnel.conn,
        "oos_results",
        "UPDATE oos_results SET metrics_json=" + repr(_json(envelope)),
    )
    with pytest.raises(ValueError, match="envelope"):
        require_profiled_final_oos_binding(
            funnel.conn,
            campaign=funnel.campaign,
            candidate=funnel.candidate,
            binding=_profiled_final_oos_binding(funnel),
        )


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


@pytest.mark.parametrize("funnel", [True, "second"], indirect=True)
def test_approval_closes_after_inconclusive_then_pass_without_reexecution(funnel, monkeypatch):
    from pathlib import Path

    from rtb.campaign.robustness_config_store import (
        canonical_config_json,
        canonical_monte_carlo_json,
    )
    from rtb.orchestrator.driver import _persist_professional_approval_evidence
    from rtb.orchestrator.models import CandidateArtifacts

    # This legacy synthetic profile has no captured field provenance. Adapt only
    # its projection eligibility; receipt, retry, OOS and freeze guards stay real.
    from rtb.storage.campaigns import CampaignRobustnessConfigRepository, ExecutionProfileRepository
    from tests.test_orchestrator_driver import _configs

    project = ExecutionProfileRepository.project_for_campaign
    monkeypatch.setattr(
        ExecutionProfileRepository, "project_for_campaign",
        lambda self, campaign_id: dataclasses.replace(
            project(self, campaign_id), decisive_status="PROFILE_ELIGIBLE",
        ),
    )
    conn = funnel.conn
    configs = _configs()
    CampaignRobustnessConfigRepository(conn).put_once(
        1, walk_forward_json=canonical_config_json(configs.walk_forward),
        sensitivity_json=canonical_config_json(configs.sensitivity),
        monte_carlo_json=canonical_monte_carlo_json(configs.monte_carlo),
        optimization_json=canonical_config_json(configs.optimization),
        recorded_at_utc="2026-08-14T00:00:05Z",
    )
    before = {
        table: conn.execute(f"SELECT * FROM {table}").fetchall()
        for table in ("professional_stage_attempts", "oos_results", "final_oos_bindings")
    }
    _persist_professional_approval_evidence(
        conn, campaign=funnel.campaign, candidate=funnel.candidate,
        strategy=funnel.strategy,
        artifacts=CandidateArtifacts(Path("unused.ex5"), "EURUSD", "H1", "b" * 64),
        recorded_at_utc="2026-08-14T00:00:05Z",
    )
    _freeze(funnel)
    assert CandidateRepository(conn).get("cand-1").state == "APPROVED_FOR_DEMO"
    lineage = json.loads(ProfessionalApprovalEvidenceRepository(conn).get(1).lineage_json)
    expected = [("winner-revalidation", 2), ("final-oos", 1)]
    if funnel.second_choice:
        assert conn.execute(
            "SELECT outcome,selected_shortlist_position FROM funnel_calibration_results",
        ).fetchone() == ("SECOND_PASS", 2)
        expected.insert(0, ("winner-revalidation", 1))
        assert conn.execute(
            "SELECT shortlist_position,verdict FROM decisive_revalidation_attempts "
            "ORDER BY shortlist_position",
        ).fetchall() == [(1, "FAIL"), (2, "PASS")]
    assert [(a["stage"], a["ordinal"]) for a in lineage["attempts"]] == expected
    assert conn.execute("SELECT COUNT(*) FROM approved_packages").fetchone()[0] == 1
    for table, rows in before.items():
        assert conn.execute(f"SELECT * FROM {table}").fetchall() == rows


@pytest.mark.parametrize("ambiguous", [False, True], ids=["newer-pending", "duplicate-latest"])
def test_funnel_authority_refuses_stale_or_ambiguous_selected_retry(funnel, ambiguous):
    from rtb.campaign.professional_approval import require_funnel_approval_authority
    from rtb.tester.receipt import ReservationIdentity

    conn = funnel.conn
    identity_json = conn.execute(
        "SELECT identity_json FROM professional_stage_attempts "
        "WHERE candidate_id=1 AND stage='winner-revalidation'",
    ).fetchone()[0]
    identity = ReservationIdentity(**json.loads(identity_json))
    newer = ProfessionalAttemptRepository(conn).reserve_durable(
        candidate_id=1, stage="winner-revalidation", ordinal=2,
        shortlist_position=1, retry_ordinal=2,
        identity=dataclasses.replace(identity, attempt_nonce="6" * 32),
        dispatched_at_utc="2026-08-14T00:00:05Z",
    )
    if ambiguous:
        # Simulate an invalid imported store with the uniqueness index missing.
        conn.execute("DROP INDEX professional_stage_attempts_revalidation_retry")
        _corrupt(
            conn, "professional_stage_attempts",
            "UPDATE professional_stage_attempts SET retry_ordinal=1 "
            f"WHERE attempt_id='{newer.attempt_id}'",
        )
    before = conn.total_changes
    with pytest.raises(ValueError, match="selected retry is absent, stale or ambiguous"):
        require_funnel_approval_authority(
            conn, campaign=funnel.campaign, candidate=funnel.candidate,
        )
    assert conn.total_changes == before
    assert conn.execute("SELECT COUNT(*) FROM approved_packages").fetchone()[0] == 0


@pytest.mark.parametrize("funnel", ["second"], indirect=True)
@pytest.mark.parametrize("damage", ["missing", "verdict", "receipt", "pointer"])
def test_second_pass_requires_authenticated_first_fail(funnel, damage):
    from rtb.campaign.errors import IncompleteApprovalEvidenceError
    from rtb.campaign.professional_approval import require_funnel_approval_authority

    changes = {
        "missing": "DELETE FROM decisive_revalidation_attempts WHERE shortlist_position=1",
        "verdict": "UPDATE decisive_revalidation_attempts SET verdict='PASS' "
                   "WHERE shortlist_position=1",
        "receipt": "UPDATE decisive_revalidation_attempts SET receipt_sha256='" + "0" * 64
                   + "' WHERE shortlist_position=1",
        "pointer": "UPDATE decisive_revalidation_attempts SET professional_attempt_id="
                   "(SELECT attempt_id FROM professional_stage_attempts WHERE stage='final-oos') "
                   "WHERE shortlist_position=1",
    }
    _corrupt(funnel.conn, "decisive_revalidation_attempts", changes[damage])
    before = funnel.conn.total_changes
    with pytest.raises(ValueError):
        require_funnel_approval_authority(
            funnel.conn, campaign=funnel.campaign, candidate=funnel.candidate,
        )
    with pytest.raises(IncompleteApprovalEvidenceError):
        _freeze(funnel)
    assert funnel.conn.total_changes == before
    assert funnel.conn.execute("SELECT COUNT(*) FROM approved_packages").fetchone()[0] == 0
