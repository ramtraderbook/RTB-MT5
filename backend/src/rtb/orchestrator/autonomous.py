"""Provider-neutral one-design orchestration from registration to evaluation."""

from __future__ import annotations

import sqlite3
from collections.abc import Callable
from dataclasses import dataclass, replace

from rtb.campaign.states import CandidateState
from rtb.flow.authoring import AuthoringWorkspace, register_strategy_design
from rtb.flow.generation import GenerationOutcomeKind, run_generation_loop
from rtb.flow.minting import record_generation_failure
from rtb.flow.models import StrategyDesign
from rtb.flow.verification import (
    VerificationWorkspace,
    freeze_and_mint,
    verify_compile,
)
from rtb.orchestrator.errors import HandoffConflictError, InputBindingError
from rtb.orchestrator.handoff import claim_handoff
from rtb.orchestrator.models import (
    AutonomousDeps,
    AutonomousOutcome,
    AutonomousOutcomeKind,
    AutonomousRequest,
    CandidateDriveInput,
    OutcomeKind,
)
from rtb.orchestrator.service import drive_candidate
from rtb.requests import (
    InterpretationResult,
    ResearchExecutionMode,
    ResearchRequestInterpreter,
    ResearchRequestRecord,
    ResearchRequestRepository,
    ResearchRequestStage,
    ResearchTargetRejectedError,
    create_research_request,
)
from rtb.storage.campaigns import Candidate, CandidateRepository
from rtb.storage.strategy_designs import StrategyDesignRecord, StrategyDesignRepository

__all__ = [
    "AutonomousResearchRequestOutcome",
    "run_autonomous_design_pipeline",
    "run_autonomous_request_pipeline",
]


@dataclass(frozen=True, slots=True)
class AutonomousResearchRequestOutcome:
    """Persisted request checkpoint plus an optional design-pipeline outcome."""

    request: ResearchRequestRecord
    pipeline: AutonomousOutcome | None


def run_autonomous_request_pipeline(
    conn: sqlite3.Connection,
    *,
    campaign_id: int,
    instruction: str,
    mode: ResearchExecutionMode,
    interpreter: ResearchRequestInterpreter,
    autonomous_request_factory: Callable[[InterpretationResult], AutonomousRequest],
    deps: AutonomousDeps,
    idempotency_key: str,
    now_utc: str,
    target_mode: str = "research",
    run_design_pipeline_fn: Callable[
        [sqlite3.Connection, AutonomousRequest, AutonomousDeps], AutonomousOutcome
    ] | None = None,
) -> AutonomousResearchRequestOutcome:
    """Interpret once, persist checkpoints, and optionally run the existing pipeline.

    Provider/model selection remains entirely behind ``interpreter``.  Staged mode
    returns after its committed request checkpoint; automatic mode can continue only
    when the persisted interpretation contains a deterministically validated design.
    """

    if target_mode != "research":
        raise ResearchTargetRejectedError(
            "autonomous natural-language execution requires a research target"
        )
    repository = ResearchRequestRepository(conn)
    admitted = repository.find_action(idempotency_key)
    if admitted is None:
        interpretation = interpreter.interpret(instruction)
        record = create_research_request(
            repository,
            campaign_id=campaign_id,
            instruction=instruction,
            mode=mode,
            interpretation=interpretation,
            idempotency_key=idempotency_key,
            now_utc=now_utc,
            target_mode=target_mode,
        )
    else:
        record = repository.get(admitted.request_id)
        if (
            admitted.action != "CREATE"
            or record.campaign_id != campaign_id
            or record.original_instruction != instruction
            or record.mode is not mode
        ):
            from rtb.requests import ResearchRequestConflictError

            raise ResearchRequestConflictError(
                "idempotency key is already bound to a different intent or subject"
            )
        design = (
            StrategyDesign.model_validate_json(record.design_json)
            if record.design_json is not None
            else None
        )
        interpretation = InterpretationResult(
            request=record.normalized_request,
            design=design,
            assumptions=record.assumptions,
            ambiguities=record.ambiguities,
            provider_metadata=record.provider_metadata,
        )
    if (
        record.mode is ResearchExecutionMode.STAGED
        or record.stage is ResearchRequestStage.CLARIFICATION_REQUIRED
        or record.stage is not ResearchRequestStage.READY_FOR_AUTHORING
    ):
        return AutonomousResearchRequestOutcome(request=record, pipeline=None)
    if interpretation.design is None:
        return AutonomousResearchRequestOutcome(request=record, pipeline=None)
    runner = run_design_pipeline_fn or run_autonomous_design_pipeline
    outcome = runner(conn, autonomous_request_factory(interpretation), deps)
    return AutonomousResearchRequestOutcome(request=record, pipeline=outcome)


def _terminal_outcome(
    request: AutonomousRequest,
    design: StrategyDesignRecord,
    candidate: Candidate | None,
    *,
    attempts: int,
) -> AutonomousOutcome | None:
    if design.status == "GENERATION_FAILED":
        return AutonomousOutcome(
            kind=AutonomousOutcomeKind.GENERATION_FAILED,
            design_id=request.design_id,
            candidate_id=None,
            generation_attempts=attempts,
            final_state=design.status,
        )
    if candidate is None:
        return None
    if candidate.state == CandidateState.APPROVED_FOR_DEMO.value:
        kind = AutonomousOutcomeKind.APPROVED
    elif candidate.state == CandidateState.CANDIDATE_REJECTED.value:
        kind = AutonomousOutcomeKind.REJECTED_BY_GATE
    else:
        return None
    return AutonomousOutcome(
        kind=kind,
        design_id=request.design_id,
        candidate_id=candidate.candidate_id,
        generation_attempts=attempts,
        final_state=candidate.state,
    )


def _fresh_candidate(
    conn: sqlite3.Connection, design: StrategyDesignRecord
) -> Candidate | None:
    if design.candidate_id is None:
        return None
    row = conn.execute(
        "SELECT candidate_id FROM candidates WHERE id = ?", (design.candidate_id,)
    ).fetchone()
    if row is None:
        raise RuntimeError("strategy design points to a missing candidate row")
    return CandidateRepository(conn).get(str(row[0]))


def _validated_drive_input(
    request: AutonomousRequest,
    record: StrategyDesignRecord | None,
    candidate: Candidate | None,
) -> CandidateDriveInput:
    """Bind dispatch to the request and persisted design lineage, fail closed."""

    drive = request.drive_input
    design = (
        request.design
        if record is None
        else StrategyDesign.model_validate_json(record.design_json)
    )
    campaign = drive.campaign
    mismatches = {
        "design": record is not None and request.design != design,
        "design_id": drive.design_id != request.design_id,
        "campaign": (
            getattr(campaign, "id", None) != request.campaign_id
            or getattr(campaign, "campaign_id", None) != request.campaign_public_id
            or (record is not None and record.campaign_id != request.campaign_id)
            or (candidate is not None and candidate.campaign_id != request.campaign_id)
        ),
        "workspace_root": drive.workspace_root != request.workspace_root,
        "strategy_id": drive.strategy_id != design.strategy_id,
        "symbol": drive.symbol != design.market.symbol,
        "period": drive.period != design.market.timeframe,
    }
    bad = [name for name, mismatched in mismatches.items() if mismatched]
    if bad:
        raise InputBindingError(
            "autonomous drive input disagrees with authoritative lineage: "
            + ", ".join(bad)
        )
    return replace(drive, candidate=candidate)


def run_autonomous_design_pipeline(
    conn: sqlite3.Connection, request: AutonomousRequest, deps: AutonomousDeps
) -> AutonomousOutcome:
    """Register/generate/mint one design and hand its candidate to the driver."""

    attempts = 0
    try:
        with claim_handoff(
            conn, design_id=request.design_id, owner=deps.claim_owner
        ):
            repository = StrategyDesignRepository(conn)
            record = repository.get(request.design_id)
            _validated_drive_input(request, record, None)
            if record is None:
                register_strategy_design(
                    AuthoringWorkspace(
                        conn=conn,
                        workspace_root=request.workspace_root,
                        kernel_root=request.kernel_root,
                    ),
                    design=request.design,
                    design_id=request.design_id,
                    campaign_id=request.campaign_id,
                    created_at_utc=deps.now_fn(),
                )
                record = repository.get(request.design_id)
                if record is None:
                    raise RuntimeError("registered strategy design could not be reloaded")

            candidate = _fresh_candidate(conn, record)
            terminal = _terminal_outcome(
                request, record, candidate, attempts=attempts
            )
            if terminal is not None:
                return terminal

            if record.status == "DRAFTED":
                design = StrategyDesign.model_validate_json(record.design_json)
                generation = run_generation_loop(
                    design,
                    request.candidate_id,
                    deps.generation,
                    request.generation_limits,
                    workspace_root=request.workspace_root,
                    kernel_root=request.kernel_root,
                    workspace_id=request.design_id,
                )
                attempts = generation.attempts
                if generation.kind is GenerationOutcomeKind.GENERATION_FAILED:
                    failed = record_generation_failure(
                        conn,
                        design_id=request.design_id,
                        failure_stage=(
                            generation.failed_stage.value
                            if generation.failed_stage is not None
                            else "unknown"
                        ),
                        now_utc=deps.now_fn(),
                        reason="autonomous:generation-exhausted",
                    )
                    return AutonomousOutcome(
                        kind=AutonomousOutcomeKind.GENERATION_FAILED,
                        design_id=request.design_id,
                        candidate_id=None,
                        generation_attempts=attempts,
                        final_state=failed.status,
                    )

                verification_workspace = VerificationWorkspace(
                    conn=conn,
                    workspace_root=request.workspace_root,
                    kernel_root=request.kernel_root,
                )
                compiled = verify_compile(
                    verification_workspace,
                    deps.verification,
                    design_id=request.design_id,
                )
                if compiled.get("status") != "ok" or compiled.get("ok") is not True:
                    return AutonomousOutcome(
                        kind=AutonomousOutcomeKind.INCONCLUSIVE,
                        design_id=request.design_id,
                        candidate_id=None,
                        generation_attempts=attempts,
                        final_state="DRAFTED",
                    )
                minted = freeze_and_mint(
                    verification_workspace,
                    deps.verification,
                    design_id=request.design_id,
                    campaign_id=request.campaign_public_id,
                    candidate_id=request.candidate_id,
                    now_utc=deps.now_fn(),
                    usage_fn=request.usage_fn,
                    generation=request.generation,
                    complexity_score=request.complexity_score,
                )
                if minted.get("status") != "minted":
                    return AutonomousOutcome(
                        kind=AutonomousOutcomeKind.INCONCLUSIVE,
                        design_id=request.design_id,
                        candidate_id=None,
                        generation_attempts=attempts,
                        final_state="DRAFTED",
                    )
                record = repository.get(request.design_id)
                if record is None:
                    raise RuntimeError("minted strategy design could not be reloaded")
                candidate = _fresh_candidate(conn, record)

            if record.status != "GENERATED" or candidate is None:
                raise RuntimeError(
                    f"unsupported persisted design state for autonomous resume: {record.status!r}"
                )

            outcome, _strategy = drive_candidate(
                conn,
                _validated_drive_input(request, record, candidate),
            )
            kind = {
                OutcomeKind.APPROVED: AutonomousOutcomeKind.APPROVED,
                OutcomeKind.REJECTED_BY_GATE: AutonomousOutcomeKind.REJECTED_BY_GATE,
                OutcomeKind.INCONCLUSIVE: AutonomousOutcomeKind.INCONCLUSIVE,
            }[outcome.kind]
            return AutonomousOutcome(
                kind=kind,
                design_id=request.design_id,
                candidate_id=candidate.candidate_id,
                generation_attempts=attempts,
                final_state=outcome.final_state,
                pipeline=outcome,
            )
    except HandoffConflictError:
        record = StrategyDesignRepository(conn).get(request.design_id)
        candidate = _fresh_candidate(conn, record) if record is not None else None
        if record is not None:
            terminal = _terminal_outcome(request, record, candidate, attempts=0)
            if terminal is not None:
                return terminal
        return AutonomousOutcome(
            kind=AutonomousOutcomeKind.CONFLICT,
            design_id=request.design_id,
            candidate_id=candidate.candidate_id if candidate is not None else None,
            generation_attempts=0,
            final_state=(
                candidate.state
                if candidate is not None
                else record.status
                if record is not None
                else "ABSENT"
            ),
        )
