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
        outcome = run_pipeline_fn(
            conn,
            deps=tester_deps_fn() if tester_deps_fn is not None else drive.deps,
            approved=approved,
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
        )
        try:
            stage_stack.close()
        except Exception:  # noqa: BLE001 - cleanup must not replace durable outcome
            logger.error(
                "staging teardown failed after candidate %r reached outcome kind=%r",
                candidate.candidate_id,
                outcome.kind.value,
                exc_info=True,
            )
    return outcome, strategy
