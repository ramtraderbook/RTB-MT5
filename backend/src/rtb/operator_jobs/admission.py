"""Shared durable candidate-drive admission used by HTTP and research MCP."""

from __future__ import annotations

import hashlib
import json
import math
import sqlite3
import sys
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

from rtb.campaign_scope import required_evaluation_windows_for_configs
from rtb.m1_capacity import M1CapacityError, validate_m1_capacity
from rtb.operator_jobs.supervisor import _validate
from rtb.orchestrator.errors import UnusableRobustnessConfigError
from rtb.orchestrator.preflight import (
    resolve_pipeline_jobs_root,
    verify_robustness_config_usable,
)
from rtb.pipeline_config import load_profile_document, profile_matches
from rtb.policy_admission import RiskPolicyAdmissionError, require_drivable_campaign
from rtb.process_inventory import ProcessInventoryError, list_terminal_processes, same_executable
from rtb.real_tick_admission import RealTickAdmissionError, require_real_tick_admission
from rtb.registry.loader import TerminalRegistry
from rtb.registry.models import Mode
from rtb.storage.campaigns import (
    Campaign,
    CampaignRepository,
    CampaignRobustnessConfigRepository,
    CandidateRepository,
    ExecutionProfileRepository,
)
from rtb.storage.db import transaction
from rtb.storage.evidence import (
    ProfessionalEvidenceAuthorityConfigurationError,
    load_professional_evidence_authority,
)
from rtb.storage.funnel import ExecutionFidelityRepository
from rtb.storage.oos_promotion import OOSPromotionPolicyRepository
from rtb.storage.operator_jobs import OperatorJob, OperatorJobRepository
from rtb.storage.operator_watchdog import OperatorWatchdogRepository
from rtb.walkforward.errors import FoldWindowError


class OperatorJobAdmissionError(Exception):
    """Base class for candidate-drive admission failures."""


class AdmissionInternalError(OperatorJobAdmissionError):
    """The admission authority cannot satisfy its own invariant."""


class AdmissionNotFoundError(OperatorJobAdmissionError):
    """The requested admission subject does not exist."""


class AdmissionInvalidRequestError(OperatorJobAdmissionError):
    """The requested admission cannot be validated."""


class AdmissionConflictError(OperatorJobAdmissionError):
    """The requested admission conflicts with durable state."""


class AdmissionUnavailableError(OperatorJobAdmissionError):
    """A required admission dependency is unavailable."""


class AdmissionForbiddenError(OperatorJobAdmissionError):
    """The requested admission is not permitted."""


@dataclass(frozen=True, slots=True)
class CandidateDriveRequest:
    terminal_id: str
    profile: str
    oos_spend_confirmed: bool
    idempotency_key: str | None = None
    workspace_root: str | None = None
    mission_id: str | None = None


def _intent_sha256(arguments: tuple[str, ...], mission_id: str | None) -> str:
    payload = json.dumps({"action": "drive", "arguments": arguments, "mission_id": mission_id}, sort_keys=True, separators=(",", ":"))  # noqa: E501
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _deadline(campaign: Campaign) -> str:
    try:
        created = datetime.fromisoformat(campaign.created_at_utc[:-1] + "+00:00")
        seconds = float(campaign.limits["max_campaign_runtime_seconds"])
        if not campaign.created_at_utc.endswith("Z") or created.tzinfo != UTC or not math.isfinite(seconds) or seconds <= 0:  # noqa: E501
            raise ValueError
        deadline = created + timedelta(seconds=seconds)
    except (KeyError, TypeError, ValueError, OverflowError) as error:
        raise AdmissionInternalError("campaign runtime deadline is invalid") from error
    if deadline <= datetime.now(UTC):
        raise AdmissionInvalidRequestError("campaign runtime deadline has elapsed")
    return deadline.isoformat().replace("+00:00", "Z")


def _require_exact_mission_for_campaign_drive(
    conn: sqlite3.Connection, *, campaign_id: int, mission_id: str | None
) -> None:
    """Keep a mission-bound campaign out of every missionless admission path."""
    row = conn.execute(
        "SELECT mission_id FROM unattended_mission_campaign_bindings WHERE campaign_id=?",
        (campaign_id,),
    ).fetchone()
    if row is not None and mission_id != row[0]:
        raise AdmissionInvalidRequestError("mission-bound drive requires the exact mission_id")


def _require_detached_terminal(path: str) -> None:
    """Fail closed before persistence; inventory is read-only and never signals a process."""
    try:
        attached = any(same_executable(item.executable_path, path) for item in list_terminal_processes())  # noqa: E501
    except ProcessInventoryError as error:
        raise AdmissionUnavailableError(f"terminal inventory unavailable: {error}") from error
    if attached:
        raise AdmissionConflictError(
            "selected terminal is already attached; close it yourself before driving"
        )


def admit_candidate_drive(
    conn: sqlite3.Connection,
    candidate_id: str,
    request: CandidateDriveRequest,
    *,
    registry: TerminalRegistry,
    db_path: Path,
    registry_path: Path,
    pipeline_profile_root: Path,
    launch: Callable[[Path, str, tuple[str, ...]], None],
) -> OperatorJob:
    """Validate every guard, persist one job, then use only the injected supervisor."""
    try:
        candidate = CandidateRepository(conn).get(candidate_id)
    except KeyError as error:
        raise AdmissionNotFoundError("candidate not found") from error
    try:
        terminal = registry.get(request.terminal_id)
    except KeyError as error:
        raise AdmissionInvalidRequestError("unknown terminal") from error
    if terminal.mode is not Mode.RESEARCH:
        raise AdmissionForbiddenError("drive requires a research terminal")
    campaign = CampaignRepository(conn).get_by_row_id(candidate.campaign_id)
    _require_exact_mission_for_campaign_drive(
        conn, campaign_id=campaign.id, mission_id=request.mission_id
    )
    root = pipeline_profile_root.resolve()
    profile_path = (root / request.profile).resolve()
    if root not in profile_path.parents or not profile_path.is_file():
        raise AdmissionInvalidRequestError("profile is missing or outside repository")
    try:
        resolve_pipeline_jobs_root(profile_path)
        loaded_document = load_profile_document(profile_path)
    except Exception as error:
        raise AdmissionInvalidRequestError(f"invalid profile: {error}") from error
    loaded = loaded_document.profile
    try:
        persisted_fidelity = ExecutionFidelityRepository(conn).require(campaign.id)
    except ValueError as error:
        raise AdmissionInvalidRequestError(
            "campaign has no persisted execution fidelity policy; refusing unsafe legacy resume"
        ) from error
    try:
        require_drivable_campaign(
            conn, campaign_row_id=campaign.id, campaign_public_id=campaign.campaign_id,
            unpinned_config=loaded.monte_carlo,
        )
    except RiskPolicyAdmissionError as error:
        raise AdmissionInvalidRequestError(str(error)) from error
    if persisted_fidelity != loaded.execution_fidelity:
        raise AdmissionInvalidRequestError(
            "profile execution fidelity differs from immutable campaign policy"
        )
    record = CampaignRobustnessConfigRepository(conn).get(campaign.id)
    if record is None or not profile_matches(loaded, record):
        raise AdmissionInvalidRequestError("profile does not match immutable campaign pin")
    try:
        OOSPromotionPolicyRepository(conn).require_match(
            campaign.id, loaded.to_oos_promotion_policy()
        )
    except ValueError as error:
        raise AdmissionInvalidRequestError(str(error)) from error
    profile_bound = ExecutionProfileRepository(conn).project_for_campaign(campaign.id).profile_id is not None  # noqa: E501
    if profile_bound and loaded.true_walk_forward is None:
        raise AdmissionInvalidRequestError(
            "profile-bound campaign requires true_walk_forward configuration"
        )
    if loaded.true_walk_forward is not None:
        try:
            required_evaluation_windows_for_configs(
                campaign,
                walk_forward=loaded.walk_forward,
                true_walk_forward=loaded.true_walk_forward,
            )
        except (FoldWindowError, ValueError) as error:
            raise AdmissionInvalidRequestError(str(error)) from error
    try:
        verify_robustness_config_usable(conn, candidate=candidate, configs=loaded)
    except UnusableRobustnessConfigError as error:
        raise AdmissionInvalidRequestError(str(error)) from error
    try:
        validate_m1_capacity(profile_bound=profile_bound, candidate_state=candidate.state, terminal_path=terminal.path, train_start_utc=campaign.train_start_utc, oos_start_utc=campaign.oos_start_utc)  # noqa: E501
    except M1CapacityError as error:
        raise AdmissionInvalidRequestError(str(error)) from error
    if profile_bound:
        try:
            load_professional_evidence_authority(required=True)
        except ProfessionalEvidenceAuthorityConfigurationError as error:
            raise AdmissionUnavailableError(str(error)) from error
    spec = json.loads(campaign.spec_json)
    symbol, period = str(spec.get("symbol") or ""), str(spec.get("timeframe") or spec.get("period") or "")  # noqa: E501
    if not symbol or not period:
        raise AdmissionInvalidRequestError("campaign does not declare symbol/timeframe")
    arguments = (str(Path(sys.executable).resolve()), "-m", "rtb.orchestrator", "--candidate-id", candidate.candidate_id, "--db", str(db_path.resolve()), "--registry", str(registry_path.resolve()), "--terminal-id", terminal.id, "--config", str(profile_path), "--profile-sha256", loaded_document.sha256, "--symbol", symbol, "--period", period, "--tick-pin-terminal-dir", str(Path(terminal.path).resolve().parent), "--oos-spend-confirmed", "true" if request.oos_spend_confirmed else "false")  # noqa: E501
    if request.workspace_root is not None:
        arguments += ("--workspace-root", request.workspace_root)
    if request.mission_id is not None:
        arguments += ("--mission-id", request.mission_id)
    try:
        _validate(arguments)
    except ValueError as error:
        raise AdmissionInvalidRequestError(str(error)) from error
    repository = OperatorJobRepository(conn)
    intent = _intent_sha256(arguments, request.mission_id)
    def is_exact_mission_replay(job) -> bool:
        if request.mission_id is None:
            return True
        return conn.execute(
            "SELECT 1 FROM unattended_mission_campaign_bindings b WHERE b.mission_id=? "
            "AND b.campaign_id=? AND (EXISTS(SELECT 1 FROM unattended_mission_drive_bindings d "
            "WHERE d.mission_id=b.mission_id AND d.operator_job_id=? AND d.candidate_id=?) "
            "OR EXISTS(SELECT 1 FROM unattended_mission_drive_continuations d "
            "WHERE d.mission_id=b.mission_id AND d.continuation_operator_job_id=? "
            "AND d.candidate_id=?))",
            (request.mission_id, campaign.id, job.id, candidate.id, job.id, candidate.id),
        ).fetchone() is not None

    if request.idempotency_key is not None:
        admitted = repository.by_idempotency_key(request.idempotency_key)
        if admitted is not None:
            if admitted.intent_sha256 == intent and is_exact_mission_replay(admitted):
                return admitted
            raise AdmissionConflictError(
                "idempotency key is already bound to a different action or subject"
            )
    existing = repository.active_drive(terminal_id=terminal.id, campaign_public_id=campaign.campaign_id, candidate_public_id=candidate.candidate_id)  # noqa: E501
    if existing is not None:
        if (
            existing.arguments == arguments
            and existing.intent_sha256 == intent
            and is_exact_mission_replay(existing)
        ):
            return existing
        raise AdmissionConflictError(
            "an active drive already owns this terminal, campaign, or candidate; "
            "wait for it to finish before starting a different drive"
        )
    try:
        require_real_tick_admission(conn, campaign.id, terminal_id=terminal.id, symbol=symbol, period=period, windows=required_evaluation_windows_for_configs(campaign, walk_forward=loaded.walk_forward, true_walk_forward=loaded.true_walk_forward))  # noqa: E501
    except (RealTickAdmissionError, TypeError, ValueError) as error:
        raise AdmissionInvalidRequestError(str(error)) from error
    deadline = _deadline(campaign)
    _require_detached_terminal(terminal.path)
    try:
            with transaction(conn):
                if request.mission_id is not None:
                    from rtb.storage.missions import MissionRepository

                    try:
                        mission = MissionRepository(conn).get(request.mission_id)
                        binding = conn.execute(
                            "SELECT 1 FROM unattended_mission_campaign_bindings "
                            "WHERE mission_id=? AND campaign_id=?",
                            (request.mission_id, campaign.id),
                        ).fetchone()
                        expiry = datetime.fromisoformat(
                            mission.expires_at_utc.replace("Z", "+00:00")
                        )
                        if binding is None or expiry.tzinfo != UTC or expiry <= datetime.now(UTC):
                            raise ValueError("mission expiry or binding is invalid")
                    except (KeyError, TypeError, AttributeError, ValueError) as error:
                        raise ValueError("mission expiry or binding is invalid") from error
                    deadline = min(
                        datetime.fromisoformat(deadline.replace("Z", "+00:00")), expiry,
                    ).isoformat().replace("+00:00", "Z")
                job = repository.create(kind="drive", candidate_public_id=candidate.candidate_id, campaign_public_id=campaign.campaign_id, terminal_id=terminal.id, arguments=arguments, action="drive", intent_sha256=intent, idempotency_key=request.idempotency_key, deadline_at_utc=deadline, _commit=False)  # noqa: E501
                OperatorWatchdogRepository(conn).ensure_admission_policy(
                    job.id, deadline_at_utc=deadline
                )
                if request.mission_id is not None:
                    from rtb.mission import MissionExecutionBudgetKind
                    from rtb.storage.missions import MissionRepository

                    missions = MissionRepository(conn)
                    # The job identity exists only after create(). Reserve in this
                    # same transaction before its binding/effect can be launched.
                    missions.reserve_execution_budget(
                        request.mission_id,
                        reservation_id=f"mission-drive-admission-{job.id}",
                        kind=MissionExecutionBudgetKind.DRIVE_ADMISSION.value,
                        logical_subject=(
                            f"job={job.id};candidate={candidate.candidate_id};"
                            f"campaign={campaign.campaign_id};intent={intent}"
                        ),
                        intent_sha256=intent,
                        now=datetime.now(UTC),
                    )
                    prior = conn.execute(
                        "SELECT 1 FROM unattended_mission_drive_bindings WHERE mission_id=?",
                        (request.mission_id,),
                    ).fetchone()
                    if request.oos_spend_confirmed:
                        reserve = (
                            missions.reserve_final_oos_continuation_drive
                            if prior is not None else missions.reserve_final_oos_drive
                        )
                        reserve(
                            request.mission_id,
                            candidate_id=candidate.id,
                            campaign_id=campaign.id,
                            operator_job_id=job.id,
                            effect_id=f"mission-final-oos-{job.id}",
                            intent_sha256=intent,
                            now=datetime.now(UTC),
                        )
                    elif prior is None:
                        missions.bind_native_drive(
                            request.mission_id, candidate_id=candidate.id,
                            campaign_id=campaign.id, operator_job_id=job.id,
                        )
                    else:
                        missions.bind_native_continuation_drive(
                            request.mission_id, candidate_id=candidate.id,
                            campaign_id=campaign.id, operator_job_id=job.id,
                        )
    except ValueError as error:
        if request.mission_id is not None and request.oos_spend_confirmed:
            raise AdmissionInvalidRequestError(
                "mission-bound final-OOS intent is missing or invalid"
            ) from error
        raise AdmissionInvalidRequestError(str(error)) from error
    except sqlite3.IntegrityError:
        conn.rollback()
        duplicate = repository.by_idempotency_key(request.idempotency_key) if request.idempotency_key else repository.active_drive(terminal_id=terminal.id, campaign_public_id=campaign.campaign_id, candidate_public_id=candidate.candidate_id)  # noqa: E501
        if (
            duplicate is not None
            and duplicate.intent_sha256 == intent
            and is_exact_mission_replay(duplicate)
        ):
            return duplicate
        raise AdmissionConflictError(
            "an active drive already owns this terminal, campaign, or candidate; "
            "wait for it to finish before starting a different drive"
        ) from None
    launch(db_path.resolve(), job.id, arguments)
    return job


__all__ = [
    "AdmissionConflictError",
    "AdmissionForbiddenError",
    "AdmissionInternalError",
    "AdmissionInvalidRequestError",
    "AdmissionNotFoundError",
    "AdmissionUnavailableError",
    "CandidateDriveRequest",
    "OperatorJobAdmissionError",
    "admit_candidate_drive",
]
