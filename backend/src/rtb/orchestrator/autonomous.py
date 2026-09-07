"""Provider-neutral one-design orchestration from registration to evaluation."""

from __future__ import annotations

import hashlib
import json
import sqlite3
from dataclasses import replace
from pathlib import Path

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
from rtb.storage.campaigns import (
    Candidate,
    CandidateCausalAuthority,
    CandidateCausalAuthorityRepository,
    CandidateRepository,
    ExecutionProfileRepository,
)
from rtb.storage.generation_attempts import GenerationAttemptRepository
from rtb.storage.strategy_designs import StrategyDesignRecord, StrategyDesignRepository
from rtb.tester.errors import CompileError

__all__ = [
    "bind_generated_authority",
    "run_autonomous_design_pipeline",
]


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


def _fresh_candidate(conn: sqlite3.Connection, design: StrategyDesignRecord) -> Candidate | None:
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
        request.design if record is None else StrategyDesign.model_validate_json(record.design_json)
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
            "autonomous drive input disagrees with authoritative lineage: " + ", ".join(bad)
        )
    return replace(drive, candidate=candidate)


def bind_generated_authority(
    conn: sqlite3.Connection,
    *,
    record: StrategyDesignRecord,
    candidate: Candidate,
    now_utc: str,
) -> None:
    if (
        conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='campaign_execution_profiles'"
        ).fetchone()
        is None
    ):
        return
    profiles = ExecutionProfileRepository(conn)
    projection = profiles.project_for_campaign(record.campaign_id)
    if projection.profile_id is None:
        return
    runtime = profiles.runtime_projection(projection.profile_id)
    selected = GenerationAttemptRepository(conn).selected(candidate.candidate_id)
    if selected.seed is None or record.code_sha256 is None:
        raise ValueError("selected generation is missing seed or executable authority")
    code_sha256 = GenerationAttemptRepository(conn).code_sha256(selected.attempt_id)
    if code_sha256 != record.code_sha256:
        raise ValueError("selected generation executable differs from minted design")
    plan = json.loads(selected.seed.plan_json)
    manifest = tuple(tuple(item) for item in plan.get("dependencies", ()))
    profile = runtime.runtime_profile
    authorities = CandidateCausalAuthorityRepository(conn)
    existing = authorities.get(candidate.id)
    authorities.put_once(
        CandidateCausalAuthority(
            campaign_id=record.campaign_id,
            candidate_id=candidate.id,
            candidate_key=candidate.candidate_id,
            design_sha256=hashlib.sha256(record.design_json.encode()).hexdigest(),
            code_sha256=code_sha256,
            campaign_profile_sha256=projection.profile_sha256 or "",
            runtime_profile_sha256=runtime.runtime_profile_sha256,
            server_timezone=profile.clock.reference(),
            manifest=manifest,
            recorded_at_utc=existing.recorded_at_utc if existing is not None else now_utc,
        )
    )


def run_autonomous_design_pipeline(
    conn: sqlite3.Connection, request: AutonomousRequest, deps: AutonomousDeps
) -> AutonomousOutcome:
    """Register/generate/mint one design and hand its candidate to the driver."""

    attempts = 0
    try:
        with claim_handoff(conn, design_id=request.design_id, owner=deps.claim_owner):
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
            terminal = _terminal_outcome(request, record, candidate, attempts=attempts)
            if terminal is not None:
                return terminal

            if record.status == "DRAFTED":
                design = StrategyDesign.model_validate_json(record.design_json)
                profile_bound = (
                    conn.execute(
                        "SELECT 1 FROM sqlite_master WHERE type='table' "
                        "AND name='campaign_execution_profiles'"
                    ).fetchone()
                    is not None
                    and conn.execute(
                        "SELECT 1 FROM campaign_execution_profiles WHERE campaign_id=?",
                        (record.campaign_id,),
                    ).fetchone()
                    is not None
                )
                generation_deps = (
                    replace(
                        deps.generation,
                        authority_repository=GenerationAttemptRepository(conn),
                        authority_design_id=request.design_id,
                        authority_now_fn=deps.now_fn,
                    )
                    if profile_bound
                    else deps.generation
                )
                verification_workspace = VerificationWorkspace(
                    conn=conn,
                    workspace_root=request.workspace_root,
                    kernel_root=request.kernel_root,
                )
                if profile_bound:
                    compile_deps = replace(deps.verification, compile_fn=generation_deps.compile_fn)

                    def compile_with_receipt(_mq5_path: Path) -> Path:
                        compiled = verify_compile(
                            verification_workspace, compile_deps, design_id=request.design_id
                        )
                        if compiled.get("ok") is not True:
                            raise CompileError("; ".join(compiled["diagnostics"]))
                        return Path(compiled["ex5_path"])

                    # Receipt the actual generation compile, before its executable
                    # authority is sealed. Recompiling after success can change EX5
                    # bytes even when MQ5 is identical and must never replace it.
                    generation_deps = replace(generation_deps, compile_fn=compile_with_receipt)
                generation = run_generation_loop(
                    design,
                    request.candidate_id,
                    generation_deps,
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

                if not profile_bound:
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

            bind_generated_authority(
                conn, record=record, candidate=candidate, now_utc=deps.now_fn()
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
