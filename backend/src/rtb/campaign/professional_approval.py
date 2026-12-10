"""Read-only professional approval authority shared by producer and freezer."""

from __future__ import annotations

import dataclasses
import hashlib
import json
import sqlite3

from rtb.campaign.staged_optimization_gate import require_funnel_selection_authority
from rtb.causality import AuthenticatedCausalityEnvelope
from rtb.oos_metrics import raw_backtest_metrics_json
from rtb.optimization.models import FunnelSelectionResult
from rtb.storage.campaigns import (
    Campaign,
    Candidate,
    CandidateBacktestRepository,
    OOSResultRepository,
)
from rtb.storage.evidence import FinalOosRepository, ProfessionalAttemptRepository
from rtb.storage.funnel import ExecutionFidelityRepository, FunnelCalibrationRepository
from rtb.storage.ingest import CandidateStageBinding, StrategyBinding, run_hash
from rtb.storage.repositories import BacktestRepository
from rtb.tester.receipt import TesterExecutionReceipt


def _metrics_json(metrics: object) -> str:
    return json.dumps(dataclasses.asdict(metrics), sort_keys=True, separators=(",", ":"))


def require_funnel_approval_authority(
    conn: sqlite3.Connection, *, campaign: Campaign, candidate: Candidate
) -> FunnelSelectionResult:
    """Reconstruct policy, selection, and selected decisive receipt; never trust a PASS label."""
    from rtb.storage.campaigns import CampaignTrueWalkForwardConfigRepository
    from rtb.walkforward.config import ProfessionalWalkForwardConfig
    from rtb.walkforward.errors import WalkForwardError
    from rtb.walkforward.professional import (
        TrueWalkForwardEvidenceRepository,
        require_authenticated_true_walk_forward_result,
    )

    pin = CampaignTrueWalkForwardConfigRepository(conn).get(campaign.id)
    if pin is not None:
        try:
            config = ProfessionalWalkForwardConfig.from_persisted_json(pin.config_json)
            if not config.matches_persisted_json(pin.config_json):
                raise ValueError("true walk-forward pin is not canonical")
            if config.funnel_stage:
                saved = TrueWalkForwardEvidenceRepository(conn).get(candidate.id)
                if saved is None or not config.matches_persisted_json(saved.config_json):
                    raise ValueError("funnel true walk-forward pin or evidence differs")
                require_authenticated_true_walk_forward_result(
                    conn, campaign_id=campaign.id, candidate_id=candidate.id,
                    attempt_repository=ProfessionalAttemptRepository(conn),
                )
        except WalkForwardError as exc:
            raise ValueError("funnel true walk-forward authority is incomplete") from exc
    policy = ExecutionFidelityRepository(conn).require(campaign.id)
    selection = require_funnel_selection_authority(conn, candidate.id)
    calibration = FunnelCalibrationRepository(conn)
    result = calibration.outcome(candidate.id)
    if result is None or result.verdict != "PASS":
        raise ValueError("professional funnel calibration is not passing")
    row = conn.execute(
        "SELECT campaign_id,policy_sha256 FROM funnel_calibration_results WHERE candidate_id=?",
        (candidate.id,),
    ).fetchone()
    fresh = conn.execute(
        "SELECT campaign_id,params_json FROM candidates WHERE id=?", (candidate.id,)
    ).fetchone()
    if row != (campaign.id, policy.canonical_sha256()) or fresh is None or fresh[0] != campaign.id:
        raise ValueError("professional funnel calibration ownership or parameters differ")
    from rtb.strategy_library.materialization import (
        StrategyMagicBindingRefusedError,
        StrategyReuseMagicAuthority,
    )

    try:
        selected_parameters = json.loads(result.selected_parameters_json or "")
        if not isinstance(selected_parameters, dict):
            raise ValueError("selected parameters are not an object")
        projected_parameters = StrategyReuseMagicAuthority(conn).project_selected_parameters(
            candidate_id=candidate.id,
            campaign_row_id=campaign.id,
            selected_parameters=selected_parameters,
        )
    except (StrategyMagicBindingRefusedError, TypeError, ValueError) as exc:
        raise ValueError(
            "professional funnel selected parameters disagree with their authenticated authority"
        ) from exc
    projected_json = json.dumps(
        projected_parameters, sort_keys=True, separators=(",", ":"), allow_nan=False
    )
    if fresh[1] != projected_json:
        raise ValueError("professional funnel candidate parameters differ from selected projection")
    promotion = json.loads(
        conn.execute(
            "SELECT shortlist_json FROM staged_promotions WHERE candidate_id=?",
            (candidate.id,),
        ).fetchone()[0]
    )["shortlist"]
    position = result.selected_shortlist_position
    selected = calibration.get_attempt(candidate.id, position)
    promoted = promotion[position - 1]
    if (
        selected is None
        or selected.verdict != "PASS"
        or selected.parameters_json != result.selected_parameters_json
        or selected.parameters_json != promoted["parameters_json"]
        or selected.model1_ordinal != promoted["ordinal"]
    ):
        raise ValueError("professional funnel selected calibration differs from frozen shortlist")
    predecessors = tuple(calibration.get_attempt(candidate.id, index) for index in (1, 2))
    if (position == 1 and predecessors[1] is not None) or (
        position == 2 and (predecessors[0] is None or predecessors[0].verdict != "FAIL")
    ):
        raise ValueError("professional funnel calibration order differs")
    attempts = ProfessionalAttemptRepository(conn)
    for index, decisive in enumerate(predecessors[:position], start=1):
        assert decisive is not None  # Calibration order was checked above.
        # Every required decisive pointer, including the rejected first choice,
        # must name the unique latest retry rather than a convenient old PASS.
        latest = conn.execute(
            "SELECT attempt_id FROM professional_stage_attempts "
            "WHERE candidate_id=? AND stage='winner-revalidation' AND shortlist_position=? "
            "AND retry_ordinal=(SELECT MAX(retry_ordinal) FROM professional_stage_attempts "
            "WHERE candidate_id=? AND stage='winner-revalidation' AND shortlist_position=?)",
            (candidate.id, index, candidate.id, index),
        ).fetchall()
        if len(latest) != 1 or latest[0][0] != decisive.professional_attempt_id:
            raise ValueError("professional funnel selected retry is absent, stale or ambiguous")
        authenticated = attempts.require_passing_attempt(
            attempt_id=decisive.professional_attempt_id,
            candidate_id=candidate.id, stage="winner-revalidation",
        )
        receipt = TesterExecutionReceipt.from_json(authenticated.receipt_json or "")
        identity = receipt.reservation_identity
        if (
            authenticated.shortlist_position != index
            or authenticated.receipt_sha256 != decisive.receipt_sha256
            or identity.requested_parameters_json != decisive.parameters_json
            or identity.campaign_id != campaign.campaign_id
            or decisive.parameters_json != promotion[index - 1]["parameters_json"]
            or decisive.model1_ordinal != promotion[index - 1]["ordinal"]
        ):
            raise ValueError("professional funnel decisive predecessor binding differs")
    attempt = attempts.require_passing_attempt(
        attempt_id=selected.professional_attempt_id,
        candidate_id=candidate.id,
        stage="winner-revalidation",
    )
    receipt = TesterExecutionReceipt.from_json(attempt.receipt_json or "")
    reservation = receipt.reservation_identity
    causal = conn.execute(
        "SELECT evidence_json FROM causal_validation_results WHERE candidate_id=?", (candidate.id,)
    ).fetchone()
    if (
        attempt.shortlist_position != position
        or attempt.receipt_sha256 != selected.receipt_sha256
        or reservation.requested_parameters_json != selected.parameters_json
        or reservation.campaign_id != campaign.campaign_id
        or causal is None
        or AuthenticatedCausalityEnvelope.from_json(causal[0]).identity.attempt_id
        != attempt.attempt_id
    ):
        raise ValueError("professional funnel selected receipt or causal binding differs")
    final = FinalOosRepository(conn).active_attempt(
        campaign_id=campaign.id, candidate_id=candidate.id
    )
    final = attempts.require_passing_attempt(
        attempt_id=final.attempt_id, candidate_id=candidate.id, stage=FinalOosRepository.STAGE
    )
    final_identity = TesterExecutionReceipt.from_json(final.receipt_json or "").reservation_identity
    if (
        final_identity.requested_parameters_json != selected.parameters_json
        or final_identity.campaign_id != campaign.campaign_id
        or final_identity.code_sha256 != reservation.code_sha256
        or final_identity.requested_profile_sha256 != reservation.requested_profile_sha256
    ):
        raise ValueError("professional funnel final OOS differs from selected Model4 execution")
    return selection


def require_profiled_final_oos_binding(
    conn: sqlite3.Connection,
    *,
    campaign: Campaign,
    candidate: Candidate,
    binding: StrategyBinding,
) -> None:
    from rtb.orchestrator.producers import _report_from_payload

    final_oos = FinalOosRepository(conn)
    bound = final_oos.require_binding(campaign_id=campaign.id, candidate_id=candidate.id)
    active = final_oos.active_attempt(campaign_id=campaign.id, candidate_id=candidate.id)
    passes = conn.execute(
        "SELECT attempt_id FROM professional_stage_attempts WHERE candidate_id=? "
        "AND stage=? AND state='COMMITTED' AND verdict='PASS'",
        (candidate.id, FinalOosRepository.STAGE),
    ).fetchall()
    if len(passes) != 1 or passes[0][0] != active.attempt_id:
        raise ValueError("profile-bound OOS requires exactly one active passing attempt")
    attempt = ProfessionalAttemptRepository(conn).require_passing_attempt(
        attempt_id=active.attempt_id,
        candidate_id=candidate.id,
        stage=FinalOosRepository.STAGE,
    )
    receipt = TesterExecutionReceipt.from_json(attempt.receipt_json or "")
    outcome = json.loads(attempt.outcome_json or "{}")
    report = _report_from_payload(outcome.get("report"))
    stage_id = CandidateBacktestRepository(conn).get(candidate.id, "out-of-sample")
    oos = OOSResultRepository(conn).get(campaign.id)
    if stage_id is None or oos is None:
        raise ValueError("profile-bound OOS binding has no persisted result")
    stored = BacktestRepository(conn).get(stage_id)
    expected_run_hash = run_hash(
        report,
        binding,
        CandidateStageBinding(candidate.id, "out-of-sample", "binding-check"),
    )
    raw_metrics = raw_backtest_metrics_json(oos.metrics_json)
    expected = {
        "attempt_id": active.attempt_id,
        "backtest_id": stage_id,
        "campaign_id": campaign.id,
        "candidate_id": candidate.id,
        "metrics_sha256": hashlib.sha256(oos.metrics_json.encode()).hexdigest(),
        "oos_result_id": oos.id,
        "outcome_sha256": hashlib.sha256((attempt.outcome_json or "").encode()).hexdigest(),
        "receipt_sha256": attempt.receipt_sha256,
        "report_sha256": receipt.report_sha256,
        "run_hash": expected_run_hash,
    }
    if (
        bound != expected
        or stored.run_hash != expected_run_hash
        or (
            oos.candidate_id != candidate.id
            or oos.backtest_id != stage_id
            or raw_metrics != _metrics_json(report.metrics)
        )
    ):
        raise ValueError("profile-bound OOS persisted evidence differs from attempt binding")
