"""Truthful read projections for operator readiness and bounded authoring guidance."""

from __future__ import annotations

import hashlib
import json
import sqlite3
import sys
from datetime import UTC, datetime
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Query

from rtb.api.deps import get_conn, get_registry, get_settings, require_operator_principal
from rtb.api.models import (
    DivergenceDecisionRequest,
    DivergenceDecisionResponse,
    ScreeningDecisionRequest,
    ScreeningDecisionResponse,
)
from rtb.campaign_scope import required_evaluation_windows_for_configs
from rtb.m1_capacity import M1CapacityError, validate_m1_capacity
from rtb.mission import MissionCoordinator
from rtb.oos_outcome_explanation import LABEL_ES, explain_oos_decision
from rtb.operator_jobs.readiness import (
    complexity_preview,
    tick_coverage_preview,
    unattended_prerequisites_preview,
)
from rtb.orchestrator.errors import UnusableRobustnessConfigError
from rtb.orchestrator.preflight import (
    resolve_pipeline_jobs_root,
    verify_robustness_config_usable,
)
from rtb.pipeline_config import load_profile, profile_matches
from rtb.process_inventory import ProcessInventoryError, list_terminal_processes, same_executable
from rtb.real_tick_admission import require_real_tick_admission
from rtb.registry.loader import TerminalRegistry
from rtb.registry.models import Mode
from rtb.research_binding import ActiveBindingError, load_active_binding
from rtb.storage.campaigns import (
    CampaignRepository,
    CampaignRobustnessConfigRepository,
    CandidateRepository,
    ExecutionProfileRepository,
)
from rtb.storage.divergence_decisions import DivergenceDecisionRepository
from rtb.storage.funnel import ExecutionFidelityRepository
from rtb.walkforward.errors import FoldWindowError

router = APIRouter()


def _ps(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


@router.post(
    "/candidates/{candidate_id}/tick-divergences/{incident_id}/decision",
    response_model=DivergenceDecisionResponse,
)
def decide_tick_divergence(
    candidate_id: str,
    incident_id: int,
    request: DivergenceDecisionRequest,
    conn: sqlite3.Connection = Depends(get_conn),
    actor: str = Depends(require_operator_principal),
) -> DivergenceDecisionResponse:
    """Persist a bounded operator decision; resumption remains driver-owned."""
    try:
        candidate = CandidateRepository(conn).get(candidate_id)
    except KeyError as error:
        raise HTTPException(status_code=404, detail="candidate not found") from error
    repository = DivergenceDecisionRepository(conn)
    incident = repository.get_incident_by_id(incident_id)
    if incident is None or incident.candidate_id != candidate.id:
        raise HTTPException(status_code=404, detail="tick divergence incident not found")
    try:
        decision = repository.record_decision(
            incident_id=incident.id,
            decision=request.decision,
            actor=actor,
            justification=request.justification,
            request_identity=hashlib.sha256(
                f"{actor}:{incident.id}".encode()
            ).hexdigest(),
            recorded_at_utc=datetime.now(UTC).isoformat().replace("+00:00", "Z"),
        )
    except ValueError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    return DivergenceDecisionResponse(
        incident_id=incident.id,
        decision=decision.decision,
        disposition="resumable" if decision.decision == "continue" else "rejected",
    )


@router.post(
    "/candidates/{candidate_id}/screening/decision",
    response_model=ScreeningDecisionResponse,
)
def decide_screening(
    candidate_id: str,
    request: ScreeningDecisionRequest,
    conn: sqlite3.Connection = Depends(get_conn),
    actor: str = Depends(require_operator_principal),
) -> ScreeningDecisionResponse:
    try:
        candidate = CandidateRepository(conn).get(candidate_id)
        campaign = CampaignRepository(conn).get_by_row_id(candidate.campaign_id)
    except KeyError as error:
        raise HTTPException(status_code=404, detail="candidate not found") from error
    if not campaign.screening_opt_in:
        raise HTTPException(status_code=409, detail="campaign did not opt into screening")
    try:
        decision = MissionCoordinator(conn).record_screening_decision(
            candidate_id=candidate.id, campaign_id=campaign.id, decision=request.decision,
            actor=actor, recorded_at_utc=datetime.now(UTC).isoformat().replace("+00:00", "Z"),
        )
    except (ValueError, sqlite3.IntegrityError) as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    return ScreeningDecisionResponse(
        candidate_id=candidate_id, decision=decision.decision,
        disposition="resumable" if decision.decision == "continue" else "rejected",
    )


_NEXT_STAGE = {
    "IDEA": "GENERATED",
    "GENERATED": "COMPILED",
    "COMPILED": "SMOKE_TEST_PASSED",
    "SMOKE_TEST_PASSED": "BACKTESTED",
    "BACKTESTED": "OPTIMIZED",
    "OPTIMIZED": "OUT_OF_SAMPLE_PASSED",
    "OUT_OF_SAMPLE_PASSED": "WALK_FORWARD_PASSED",
    "WALK_FORWARD_PASSED": "SENSITIVITY_PASSED",
    "SENSITIVITY_PASSED": "MONTE_CARLO_PASSED",
    "MONTE_CARLO_PASSED": "APPROVED_FOR_DEMO",
}


@router.get("/candidates/{candidate_id}/readiness")
def candidate_readiness(
    candidate_id: str,
    terminal_id: str | None = Query(default=None),
    profile: str | None = Query(default=None),
    conn: sqlite3.Connection = Depends(get_conn),
    registry: TerminalRegistry = Depends(get_registry),
    settings: object = Depends(get_settings),
) -> dict[str, object]:
    try:
        candidate = CandidateRepository(conn).get(candidate_id)
    except KeyError as error:
        raise HTTPException(
            status_code=404, detail=f"candidate {candidate_id!r} not found"
        ) from error
    campaign_row = conn.execute(
        "SELECT campaign_id FROM campaigns WHERE id = ?", (candidate.campaign_id,)
    ).fetchone()
    assert campaign_row is not None
    campaign = CampaignRepository(conn).get(str(campaign_row[0]))
    spec = json.loads(campaign.spec_json)
    blockers: list[str] = []
    pin = CampaignRobustnessConfigRepository(conn).get(campaign.id)
    symbol = str(spec.get("symbol") or "")
    period = str(spec.get("timeframe") or spec.get("period") or "")
    fidelity_row = conn.execute(
        "SELECT 1 FROM campaign_execution_fidelity_policies WHERE campaign_id=?",
        (campaign.id,),
    ).fetchone()
    campaign_fidelity = None
    campaign_fidelity_error = None
    if fidelity_row is not None:
        try:
            campaign_fidelity = ExecutionFidelityRepository(conn).require(campaign.id).name
        except ValueError as error:
            campaign_fidelity_error = f"persisted execution-fidelity authority is invalid: {error}"
    preview: dict[str, object] = {
        "complexity": complexity_preview(candidate.complexity_score, campaign.limits),
        "tick_coverage": {
            "status": "unknown",
            "windows": (),
            "reason": "a compatible selected terminal and pipeline profile are required",
        },
        "requested": {
            "status": "unknown",
            "terminal_id": terminal_id,
            "profile": profile,
            "symbol": symbol or None,
            "period": period or None,
            "windows": (),
        },
        "predeclared": {
            "immutable_robustness_config_pin": pin is not None,
            "real_tick_admission_policy": pin.real_tick_admission_policy if pin else None,
            "screening_opt_in": campaign.screening_opt_in,
            "unattended": unattended_prerequisites_preview(
                campaign_execution_fidelity=campaign_fidelity,
                campaign_execution_fidelity_error=campaign_fidelity_error,
            ),
        },
    }

    try:
        binding = load_active_binding(Path(str(settings.research_binding_path)))  # type: ignore[attr-defined]
        bound_campaign = binding.values.get("campaign_id")
    except ActiveBindingError as error:
        bound_campaign = None
        blockers.append(f"binding is invalid: {error}")
    if bound_campaign != campaign.campaign_id:
        blockers.append("this campaign is not the next-start research binding")

    terminals = [item for item in registry if item.mode is Mode.RESEARCH]
    selected = next((item for item in terminals if item.id == terminal_id), None)
    if terminal_id and selected is None:
        blockers.append(f"research terminal {terminal_id!r} is not registered")
    try:
        processes = list_terminal_processes()
    except ProcessInventoryError as error:
        processes = ()
        blockers.append(f"terminal process inventory could not be verified: {error}")
    process_rows: list[dict[str, object]] = []
    for process in processes:
        registered = next(
            (item for item in terminals if same_executable(process.executable_path, item.path)),
            None,
        )
        blocks = selected is not None and same_executable(process.executable_path, selected.path)
        process_rows.append(
            {
                "pid": process.pid,
                "executable_path": process.executable_path,
                "command_line": process.command_line,
                "blocks_selected_terminal": blocks,
                "registered_terminal_id": registered.id if registered else None,
                "guard_classification": (
                    "FOREIGN" if blocks else "REGISTERED_OTHER" if registered else "UNREGISTERED"
                ),
            }
        )
        if blocks:
            blockers.append(
                f"PID {process.pid} would block a drive on {selected.id}; close it yourself"
            )

    root = Path(str(settings.pipeline_profile_root)).resolve()  # type: ignore[attr-defined]
    profile_bound = (
        ExecutionProfileRepository(conn).project_for_campaign(campaign.id).profile_id is not None
    )
    compatible_profiles: list[str] = []
    m1_capacity: dict[str, int] | None = None
    for profile_candidate in sorted((root / "config").glob("*.json")):
        try:
            loaded_candidate = load_profile(profile_candidate)
        except Exception:
            continue
        if pin is not None and profile_matches(loaded_candidate, pin):
            if not profile_bound or loaded_candidate.true_walk_forward is not None:
                compatible_profiles.append(str(profile_candidate.relative_to(root)))

    args: list[str] | None = None
    if selected is not None and profile:
        profile_path = (root / profile).resolve()
        if root not in profile_path.parents or not profile_path.is_file():
            blockers.append("pipeline profile is missing or outside the repository")
        else:
            try:
                resolve_pipeline_jobs_root(profile_path)
                loaded = load_profile(profile_path)
            except Exception as error:
                blockers.append(f"pipeline profile is invalid: {error}")
            else:
                predeclared = preview["predeclared"]
                assert isinstance(predeclared, dict)
                predeclared["unattended"] = unattended_prerequisites_preview(
                    campaign_execution_fidelity=campaign_fidelity,
                    campaign_execution_fidelity_error=campaign_fidelity_error,
                    selected_profile_execution_fidelity=(
                        loaded.execution_fidelity.name
                        if loaded.execution_fidelity is not None
                        else None
                    ),
                    selected_profile_evaluated=True,
                )
                if pin is None or not profile_matches(loaded, pin):
                    blockers.append("pipeline profile does not match the campaign's immutable pin")
                if profile_bound and loaded.true_walk_forward is None:
                    blockers.append(
                        "profile-bound campaign requires true_walk_forward configuration"
                    )
                evaluation_windows = None
                if loaded.true_walk_forward is not None:
                    try:
                        evaluation_windows = required_evaluation_windows_for_configs(
                            campaign,
                            walk_forward=loaded.walk_forward,
                            true_walk_forward=loaded.true_walk_forward,
                        )
                    except (FoldWindowError, ValueError) as error:
                        blockers.append(str(error))
                try:
                    verify_robustness_config_usable(conn, candidate=candidate, configs=loaded)
                except UnusableRobustnessConfigError as error:
                    blockers.append(str(error))
                try:
                    capacity = validate_m1_capacity(
                        profile_bound=profile_bound, candidate_state=candidate.state,
                        terminal_path=selected.path,
                        train_start_utc=campaign.train_start_utc,
                        oos_start_utc=campaign.oos_start_utc,
                    )
                    m1_capacity = capacity.as_dict() if capacity else None
                except M1CapacityError as error:
                    blockers.append(str(error))
                if not symbol or not period:
                    blockers.append("campaign spec does not declare symbol and timeframe")
                elif evaluation_windows is not None:
                    windows = evaluation_windows
                    preview["requested"] = {
                        "status": "known",
                        "terminal_id": selected.id,
                        "profile": profile,
                        "symbol": symbol,
                        "period": period,
                        "windows": tuple(
                            {"start_utc": start, "end_exclusive_utc": end}
                            for start, end in windows
                        ),
                    }
                    tick_coverage = tick_coverage_preview(
                        lambda: require_real_tick_admission(
                            conn, campaign.id, terminal_id=selected.id, symbol=symbol,
                            period=period, windows=windows,
                        )
                    )
                    preview["tick_coverage"] = tick_coverage
                    if tick_coverage["status"] != "covered":
                        blockers.append(str(tick_coverage["reason"]))
                args = [
                    sys.executable,
                    "-m",
                    "rtb.orchestrator",
                    "--candidate-id",
                    candidate.candidate_id,
                    "--db",
                    str(Path(str(settings.db_path)).resolve()),  # type: ignore[attr-defined]
                    "--registry",
                    str(Path(str(settings.registry_path)).resolve()),  # type: ignore[attr-defined]
                    "--terminal-id",
                    selected.id,
                    "--config",
                    str(profile_path),
                    "--symbol",
                    symbol,
                    "--period",
                    period,
                    "--tick-pin-terminal-dir",
                    str(Path(selected.path).resolve().parent),
                    "--oos-spend-confirmed",
                    "false",
                ]
    outcome_fields: dict[str, object] = {}
    if candidate.state == "CANDIDATE_POSITIVE_INCONCLUSIVE":
        row = conn.execute(
            "SELECT metrics_json FROM oos_results WHERE campaign_id=? AND candidate_id=?",
            (candidate.campaign_id, candidate.id),
        ).fetchone()
        explanation = explain_oos_decision(row[0]) if row else None
        reason = explanation.reason_es if explanation else None
        outcome_fields = {"outcome_label": LABEL_ES, "outcome_reason": reason}
        blockers.append(reason or LABEL_ES)
        args = None
    return {
        **outcome_fields,
        "candidate_state": candidate.state,
        "next_stage": _NEXT_STAGE.get(candidate.state),
        "campaign_id": campaign.campaign_id,
        "binding_campaign_id": bound_campaign,
        "binding_matches": bound_campaign == campaign.campaign_id,
        "terminals": [item.model_dump() for item in terminals],
        "compatible_profiles": compatible_profiles,
        "m1_capacity": m1_capacity,
        "preview": preview,
        "processes": process_rows,
        "blockers": blockers,
        "ready": bool(args) and not blockers,
        "arguments": args,
        "powershell_command": " ".join(_ps(item) for item in args) if args else None,
    }


_RECIPES = {
    "rsi2": "RSI(2) mean-reversion entry with an explicit trend filter and exit rule",
    "moving-average-cross": "fast/slow moving-average crossover with fixed risk-free exits",
    "donchian": "Donchian breakout with a declared lookback and deterministic exit",
}


@router.get("/campaigns/{campaign_id}/authoring-guidance")
def authoring_guidance(
    campaign_id: str,
    recipe: str | None = Query(default=None),
    request_id: str | None = Query(default=None),
    conn: sqlite3.Connection = Depends(get_conn),
    settings: object = Depends(get_settings),
) -> dict[str, object]:
    from rtb.requests import ResearchRequestRepository, ResearchRequestStage

    try:
        campaign = CampaignRepository(conn).get(campaign_id)
    except KeyError as error:
        raise HTTPException(
            status_code=404, detail=f"campaign {campaign_id!r} not found"
        ) from error
    binding_error = None
    try:
        binding = load_active_binding(Path(str(settings.research_binding_path)))  # type: ignore[attr-defined]
        bound = binding.values.get("campaign_id") == campaign.campaign_id
    except ActiveBindingError as error:
        bound = False
        binding_error = str(error)
    if recipe is not None and recipe not in _RECIPES:
        raise HTTPException(status_code=422, detail="unsupported bounded recipe")
    spec = json.loads(campaign.spec_json)
    research_request = None
    if request_id is not None:
        try:
            research_request = ResearchRequestRepository(conn).get(request_id)
        except KeyError as error:
            raise HTTPException(status_code=404, detail="research request not found") from error
        if research_request.campaign_id != campaign.id:
            raise HTTPException(
                status_code=409,
                detail="research request is attributed to a different campaign",
            )
    brief = (
        "Use an external terminal/TUI agent connected to the campaign's research MCP. "
        "Complete the binding and readiness checklist before supplying typed request and "
        "design artifacts to submit_research_request; this API creates nothing."
    )
    if recipe:
        symbol = spec.get("symbol")
        timeframe = spec.get("timeframe", spec.get("period"))
        if not symbol or not timeframe:
            raise HTTPException(
                status_code=422,
                detail="campaign spec must declare symbol and timeframe before preparing a brief",
            )
        brief = (
            f"Campaign {campaign.campaign_id}; symbol {symbol}; timeframe {timeframe}. "
            f"Explore {_RECIPES[recipe]}. In the external terminal/TUI agent, supply "
            "the exact instruction plus typed request/design artifacts to "
            "submit_research_request, then follow its MCP next_action. Call "
            "check_prior_attempts before register_attempt; keep authorship, semantic "
            "verification, compile, smoke, and mint in research MCP."
        )
    elif research_request is not None:
        brief = (
            f"Campaign {campaign.campaign_id}; request {research_request.request_id}; "
            f"stage {research_request.stage.value}. The external terminal/TUI agent owns "
            "continuation: review persisted assumptions and ambiguities, call "
            "advance_research_request with the exact validated design when admitted, then "
            "follow its MCP next_action toward check_prior_attempts and "
            "register_strategy_design. The server never starts the next stage itself."
        )
    request_ready = (
        research_request is not None
        and research_request.stage is ResearchRequestStage.READY_FOR_AUTHORING
        and not research_request.ambiguities
    )
    return {
        "campaign_id": campaign.campaign_id,
        "binding_matches": bound,
        "checklist": [
            {"label": "Next-start binding matches this campaign", "complete": bound},
            {
                "label": "Agent MCP session confirmed this campaign with bind_campaign",
                "complete": False,
            },
            {"label": "Candidate readiness confirms a clear research terminal", "complete": False},
            {"label": "Call check_prior_attempts before registering", "complete": False},
            {
                "label": "Typed request has no unresolved material ambiguities",
                "complete": request_ready,
            },
            {
                "label": "Deterministic request/design validation is committed",
                "complete": request_ready,
            },
        ],
        "recipes": [{"id": key, "summary": value} for key, value in _RECIPES.items()],
        "brief": brief,
        "creates_candidate": False,
        "authors_mql5": False,
        "authoring_surface": "research MCP",
        "server_continues_automatically": False,
        "binding_error": binding_error,
        "request_id": research_request.request_id if research_request else None,
        "request_stage": research_request.stage.value if research_request else None,
        "request_assumptions": list(research_request.assumptions) if research_request else [],
        "request_ambiguities": list(research_request.ambiguities) if research_request else [],
    }
