"""Shared preparation and dispatch for an already-minted candidate."""

from __future__ import annotations

import logging
import sqlite3
from collections.abc import Callable
from contextlib import ExitStack
from typing import cast

from rtb.campaign.states import CandidateState
from rtb.orchestrator.bootstrap import (
    compose_campaign_usage,
    compose_candidate_artifacts,
    resolve_strategy_identity,
    stage_candidate_artifacts,
)
from rtb.orchestrator.driver import run_candidate_pipeline
from rtb.orchestrator.errors import InputBindingError
from rtb.orchestrator.models import (
    CandidateArtifacts,
    CandidateDriveInput,
    PipelineOutcome,
    TesterDeps,
)
from rtb.storage.campaigns import Campaign, Candidate
from rtb.storage.strategy_designs import StrategyDesignRepository
from rtb.telemetry import (
    DEFAULT_TELEMETRY_SINK,
    EventOutcome,
    MonotonicTimer,
    PipelineEvent,
    TelemetryReason,
    TelemetrySink,
    emit_safely,
)
from rtb.tester.guard import ApprovedTarget

__all__ = ["drive_candidate"]

logger = logging.getLogger("rtb.orchestrator")


def drive_candidate(
    conn: sqlite3.Connection,
    drive: CandidateDriveInput,
    *,
    compose_artifacts_fn: Callable[[CandidateDriveInput], CandidateArtifacts] | None = None,
    compose_usage_fn: Callable[[CandidateDriveInput], object] | None = None,
    stage_fn: Callable[[ExitStack, CandidateDriveInput, CandidateArtifacts], CandidateArtifacts]
    | None = None,
    resolve_identity_fn: Callable[[CandidateDriveInput], object] | None = None,
    tester_deps_fn: Callable[[], TesterDeps] | None = None,
    run_pipeline_fn: Callable[..., PipelineOutcome] = run_candidate_pipeline,
    telemetry_sink: TelemetrySink = DEFAULT_TELEMETRY_SINK,
    monotonic_ns: Callable[[], int] | None = None,
) -> tuple[PipelineOutcome, object]:
    """Prepare, stage, identity-bind, and dispatch one persisted candidate.

    Artifact and campaign-usage refusals happen before staging and the strategy
    identity write.  Staging remains alive for the whole driver call, and
    teardown failure cannot replace an already durable pipeline outcome.
    """

    candidate = cast(Candidate, drive.candidate)
    if candidate is None:
        raise ValueError("CandidateDriveInput.candidate must be bound before dispatch")
    campaign = cast(Campaign, drive.campaign)
    approved = cast(ApprovedTarget, drive.approved)
    timer = MonotonicTimer(monotonic_ns) if monotonic_ns is not None else MonotonicTimer()

    if compose_artifacts_fn is not None:
        artifacts = compose_artifacts_fn(drive)
    else:
        design = StrategyDesignRepository(conn).get(drive.design_id)
        if (
            design is None
            or design.status != "GENERATED"
            or design.candidate_id != candidate.id
            or not design.code_sha256
        ):
            raise InputBindingError(
                "CandidateDriveInput design has no generated, candidate-bound code hash"
            )
        artifacts = compose_candidate_artifacts(
            workspace_root=drive.workspace_root,
            design_id=drive.design_id,
            strategy_id=drive.strategy_id,
            code_sha256=design.code_sha256,
            entry_state=CandidateState(candidate.state),
            symbol=drive.symbol,
            period=drive.period,
        )
    usage = (
        compose_usage_fn(drive)
        if compose_usage_fn is not None
        else compose_campaign_usage(
            conn, campaign=campaign, candidate=candidate, now_fn=drive.now_fn
        )
    )

    with ExitStack() as stage_stack:
        staged = (
            stage_fn(stage_stack, drive, artifacts)
            if stage_fn is not None
            else stage_stack.enter_context(
                stage_candidate_artifacts(approved=approved, artifacts=artifacts)
            )
        )
        if tester_deps_fn is not None:
            # The CLI dependency factory can write the causal binding before
            # entering the driver, so verify this staged LIMIT build first.
            from rtb.orchestrator.limit_dispatch import verify_limit_dispatch_admission

            verify_limit_dispatch_admission(conn, approved, candidate, staged)
        strategy = (
            resolve_identity_fn(drive)
            if resolve_identity_fn is not None
            else resolve_strategy_identity(
                conn,
                strategy_id=drive.strategy_id,
                version=drive.strategy_version,
                symbol=drive.symbol,
                period=drive.period,
                now_fn=drive.now_fn,
                magic_number=drive.magic_number,
                max_attempts=drive.identity_max_attempts,
            )
        )
        try:
            outcome = run_pipeline_fn(
                conn,
                deps=tester_deps_fn() if tester_deps_fn is not None else drive.deps,
                approved=approved,
                workspace_root=drive.workspace_root,
                campaign=campaign,
                candidate=candidate,
                strategy=strategy,
                artifacts=staged,
                configs=drive.configs,
                usage=usage,
                now_fn=drive.now_fn,
                retry_policy=drive.retry_policy,
                tracking=drive.tracking,
                tick_pin_terminal_dir=drive.tick_pin_terminal_dir,
                oos_spend_confirmed=drive.oos_spend_confirmed,
            )
        except Exception:
            emit_safely(
                telemetry_sink,
                PipelineEvent(
                    campaign_id=campaign.campaign_id,
                    candidate_id=candidate.candidate_id,
                    design_id=drive.design_id,
                    stage="candidate_pipeline",
                    attempt=1,
                    duration_ms=timer.elapsed_ms(),
                    cost=_known_cost(usage),
                    outcome=EventOutcome.FAILED,
                    reason=TelemetryReason.PIPELINE_FAILURE,
                ),
            )
            raise
        try:
            stage_stack.close()
        except Exception:  # noqa: BLE001 - cleanup must not replace durable outcome
            logger.error(
                "staging teardown failed after candidate %r reached outcome kind=%r",
                candidate.candidate_id,
                outcome.kind.value,
                exc_info=True,
            )
    event_outcome, reason = _telemetry_outcome(outcome)
    emit_safely(
        telemetry_sink,
        PipelineEvent(
            campaign_id=campaign.campaign_id,
            candidate_id=candidate.candidate_id,
            design_id=drive.design_id,
            stage=outcome.stopped_at or "candidate_pipeline",
            attempt=outcome.attempts,
            duration_ms=timer.elapsed_ms(),
            cost=_known_cost(usage),
            outcome=event_outcome,
            reason=reason,
        ),
    )
    return outcome, strategy


def _known_cost(usage: object) -> int | None:
    cost = getattr(usage, "optimization_passes", None)
    return cost if isinstance(cost, int) and not isinstance(cost, bool) and cost >= 0 else None


def _telemetry_outcome(
    outcome: PipelineOutcome,
) -> tuple[EventOutcome, TelemetryReason | None]:
    if outcome.kind.value == "REJECTED_BY_GATE":
        return EventOutcome.REFUSED, TelemetryReason.GATE_REFUSED
    if outcome.kind.value == "INCONCLUSIVE":
        return EventOutcome.INCONCLUSIVE, TelemetryReason.INSUFFICIENT_EVIDENCE
    return EventOutcome.COMPLETED, None
