"""Sanctioned drive and approved-export job mutations."""

from __future__ import annotations

import base64
import binascii
import hashlib
import json
import math
import re
import sqlite3
import sys
from argparse import Namespace
from datetime import UTC, datetime, timedelta
from pathlib import Path

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictStr

from rtb.api.deps import get_conn, get_registry, get_settings, require_operator_principal
from rtb.api.models import OperatorJobOutcomeItemResponse, OperatorJobOutcomeSummaryResponse
from rtb.audit.window import InvalidWindowBoundError, parse_canonical_utc
from rtb.mission import MissionCoordinator
from rtb.operator_jobs.admission import (
    AdmissionConflictError,
    AdmissionForbiddenError,
    AdmissionInternalError,
    AdmissionInvalidRequestError,
    AdmissionNotFoundError,
    AdmissionUnavailableError,
    CandidateDriveRequest,
    admit_candidate_drive,
)
from rtb.operator_jobs.outcome_read_model import OutcomeFilters, read_operator_job_outcomes
from rtb.operator_jobs.staged import StagedExecutionRefusal, enqueue_staged_execution
from rtb.operator_jobs.supervisor import launch_job
from rtb.owned_process import OwnedProcessLauncher
from rtb.pipeline_config import load_profile_document
from rtb.registry.loader import TerminalRegistry
from rtb.registry.models import Mode
from rtb.storage.campaigns import (
    Campaign,
    CampaignRepository,
    CandidateRepository,
)
from rtb.storage.operator_jobs import OperatorJob, OperatorJobRepository

router = APIRouter()


def _require_recoverable_profile(job: OperatorJob) -> None:
    """Refuse legacy or drifted drive authority before recovery mutates state."""
    arguments = job.arguments
    try:
        sha_index = arguments.index("--profile-sha256")
        config_index = arguments.index("--config")
        if arguments.count("--profile-sha256") != 1 or arguments.count("--config") != 1:
            raise ValueError
        admitted = arguments[sha_index + 1]
        config = Path(arguments[config_index + 1])
    except (IndexError, ValueError) as error:
        raise ValueError("historical pre-SHA failed drives cannot be recovered") from error
    if not re.fullmatch(r"[0-9a-f]{64}", admitted):
        raise ValueError("historical pre-SHA failed drives cannot be recovered")
    try:
        observed = load_profile_document(config).sha256
    except (OSError, ValueError, json.JSONDecodeError) as error:
        raise ValueError("failed drive pipeline profile is unavailable or invalid") from error
    if observed != admitted:
        raise ValueError("pipeline profile changed after failed drive admission")


_JOB_KINDS = {"drive", "export", "staged_execution"}
_JOB_STATES = {"queued", "running", "succeeded", "refused", "failed", "lost"}
_RESEARCH_OUTCOMES = {
    "unknown", "oos_passed", "oos_failed", "oos_positive_inconclusive", "insufficient_evidence"
}
_CANONICAL_UTC = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")
_ADMISSION_HTTP_STATUS = {
    AdmissionNotFoundError: 404,
    AdmissionInvalidRequestError: 422,
    AdmissionConflictError: 409,
    AdmissionUnavailableError: 503,
    AdmissionForbiddenError: 403,
    AdmissionInternalError: 500,
}


class DriveRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    terminal_id: StrictStr
    profile: StrictStr
    oos_spend_confirmed: StrictBool = False
    workspace_root: StrictStr | None = None
    idempotency_key: StrictStr | None = Field(default=None, min_length=1, max_length=200)
    mission_id: StrictStr | None = Field(default=None, min_length=1, max_length=200)


class RecoveryRequest(BaseModel):
    """Human-authorized recovery identity; the actor comes from bearer authentication."""

    model_config = ConfigDict(extra="forbid")
    idempotency_key: StrictStr = Field(min_length=1, max_length=200)
    authority_expires_at_utc: StrictStr = Field(min_length=20, max_length=40)


class StagedExecutionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    dispatch_id: StrictStr = Field(min_length=64, max_length=64)
    terminal_id: StrictStr
    profile: StrictStr
    wall_clock_seconds: float = Field(gt=0, le=604800)
    idempotency_key: StrictStr = Field(min_length=1, max_length=200)


def _intent_sha256(action: str, arguments: tuple[str, ...]) -> str:
    payload = json.dumps(
        {"action": action, "arguments": arguments},
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _campaign_drive_deadline(campaign: Campaign) -> str:
    try:
        created_at_utc = campaign.created_at_utc
        if not created_at_utc.endswith("Z"):
            raise ValueError("campaign creation time is not UTC")
        created_at = datetime.fromisoformat(created_at_utc[:-1] + "+00:00")
        seconds = float(campaign.limits["max_campaign_runtime_seconds"])
        if created_at.tzinfo != UTC or not math.isfinite(seconds) or seconds <= 0:
            raise ValueError("campaign runtime limit is invalid")
        deadline = created_at + timedelta(seconds=seconds)
    except (KeyError, TypeError, ValueError, OverflowError) as error:
        raise HTTPException(
            status_code=500, detail="campaign runtime deadline is invalid"
        ) from error
    if deadline <= datetime.now(UTC):
        raise HTTPException(status_code=422, detail="campaign runtime deadline has elapsed")
    return deadline.isoformat().replace("+00:00", "Z")


def _job(job: OperatorJob) -> dict[str, object]:
    if job.kind not in _JOB_KINDS or job.state not in _JOB_STATES:
        raise HTTPException(
            status_code=500, detail="operator job record has an invalid domain value"
        )
    return {
        "job_id": job.id,
        "kind": job.kind,
        "state": job.state,
        "candidate_id": job.candidate_public_id,
        "campaign_id": job.campaign_public_id,
        "terminal_id": job.terminal_id,
        "pid": job.pid,
        "exit_code": job.exit_code,
        "stdout": job.stdout,
        "stderr": job.stderr,
        "error": job.error,
        "result_path": job.result_path,
        "action": job.action or job.kind,
        "request_id": job.request_public_id,
        "idempotency_key": job.idempotency_key,
        "deadline_at_utc": job.deadline_at_utc,
        "heartbeat_at_utc": job.heartbeat_at_utc,
    }


def _job_readback(repository: OperatorJobRepository, job: OperatorJob) -> dict[str, object]:
    payload = _job(job)
    recovery = repository.recovery_for(job.id)
    if recovery is not None:
        payload["recovery"] = recovery
    return payload


def _encode_job_cursor(created_at_utc: str, job_id: str) -> str:
    raw = json.dumps([created_at_utc, job_id], separators=(",", ":")).encode()
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def _decode_job_cursor(cursor: str) -> tuple[str, str]:
    try:
        raw = base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4))
        value = json.loads(raw)
        if (
            not isinstance(value, list) or len(value) != 2
            or not all(isinstance(item, str) and item for item in value)
        ):
            raise ValueError
        return value[0], value[1]
    except (ValueError, TypeError, binascii.Error, json.JSONDecodeError) as error:
        raise HTTPException(status_code=422, detail="invalid operator-job cursor") from error


def _canonical_utc(value: str | None, *, name: str) -> str | None:
    if value is None:
        return None
    try:
        if _CANONICAL_UTC.fullmatch(value) is None:
            raise InvalidWindowBoundError("timestamp is not canonical UTC")
        parse_canonical_utc(value)
    except InvalidWindowBoundError as error:
        raise HTTPException(status_code=422, detail=f"invalid {name}") from error
    return value


def _outcome_item(row: object) -> dict[str, object]:
    identity = row.evaluation_identity
    return OperatorJobOutcomeItemResponse(
        job_id=row.job_id, kind=row.kind, state=row.state,
        campaign_public_id=row.campaign_public_id, candidate_public_id=row.candidate_public_id,
        created_at_utc=row.created_at_utc, finished_at_utc=row.finished_at_utc,
        exit_code=row.exit_code,
        phase=row.progress_phase, completed_units=row.progress_completed_units,
        total_units=row.progress_total_units, unit=row.progress_unit,
        recorded_at_utc=row.progress_recorded_at_utc, execution_outcome=row.execution_outcome,
        research_outcome=row.research_outcome, research_stage=row.research_stage,
        research_reason=row.research_reason,
        evaluation_identity=(
            None if identity is None else {"kind": identity.kind, "id": identity.id}
        ),
        family_fingerprint=row.family_fingerprint, diagnostic_category=row.diagnostic_category,
    ).model_dump()


@router.get("/operator-jobs")
def list_operator_jobs(
    state: str | None = Query(default=None),
    candidate: str | None = Query(default=None, min_length=1),
    kind: str | None = Query(default=None),
    research: str | None = Query(default=None),
    created_from: str | None = Query(default=None),
    created_to: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    cursor: str | None = Query(default=None),
    conn: sqlite3.Connection = Depends(get_conn),
) -> dict[str, object]:
    """Pure paginated snapshot; never reconciles or reads a second summary query."""
    if state is not None and state not in _JOB_STATES:
        raise HTTPException(status_code=422, detail="invalid operator-job state")
    if kind is not None and kind not in _JOB_KINDS:
        raise HTTPException(status_code=422, detail="invalid operator-job kind")
    if research is not None and research not in _RESEARCH_OUTCOMES:
        raise HTTPException(status_code=422, detail="invalid operator-job research outcome")
    created_from = _canonical_utc(created_from, name="created_from")
    created_to = _canonical_utc(created_to, name="created_to")
    if created_from is not None and created_to is not None:
        if parse_canonical_utc(created_from) >= parse_canonical_utc(created_to):
            raise HTTPException(status_code=422, detail="created_from must be before created_to")
    cursor_created_at, cursor_job_id = (None, None)
    if cursor is not None:
        cursor_created_at, cursor_job_id = _decode_job_cursor(cursor)
    page = read_operator_job_outcomes(
        conn,
        filters=OutcomeFilters(
            state=state, candidate_public_id=candidate, kind=kind, research_outcome=research,
            created_from_utc=created_from, created_to_utc=created_to,
        ),
        cursor_created_at_utc=cursor_created_at, cursor_job_id=cursor_job_id, limit=limit,
    )
    next_cursor = None if page.next_cursor is None else _encode_job_cursor(
        page.next_cursor.created_at_utc, page.next_cursor.job_id
    )
    return {
        "items": [_outcome_item(row) for row in page.items],
        "next_cursor": next_cursor,
        "summary": OperatorJobOutcomeSummaryResponse.model_validate(
            page.summary.to_dict()
        ).model_dump(),
    }


@router.get("/operator-jobs/{job_id}")
def get_operator_job(
    job_id: str, conn: sqlite3.Connection = Depends(get_conn)
) -> dict[str, object]:
    """Return the persisted job projection without reconciling owner state."""
    try:
        repository = OperatorJobRepository(conn)
        return _job_readback(repository, repository.get(job_id))
    except KeyError as error:
        raise HTTPException(status_code=404, detail=f"job {job_id!r} not found") from error


@router.post("/operator-jobs/{job_id}/recover", status_code=202)
def recover_failed_drive(
    job_id: str,
    request: RecoveryRequest,
    conn: sqlite3.Connection = Depends(get_conn),
    settings: object = Depends(get_settings),
    actor: str = Depends(require_operator_principal),
) -> dict[str, object]:
    """Append the one authenticated replacement permitted for a failed drive."""
    # Authentication is intentionally resolved before reading mutable job state;
    # recovery authority is always attributed to the configured principal.
    repository = OperatorJobRepository(conn)
    try:
        predecessor = repository.get(job_id)
    except KeyError as error:
        raise HTTPException(status_code=404, detail=f"job {job_id!r} not found") from error
    try:
        _require_recoverable_profile(predecessor)
    except ValueError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    owner_absent = False
    if predecessor.owner_kind == "windows-job" and predecessor.owner_name:
        try:
            owner_absent = not OwnedProcessLauncher().owner_exists(predecessor.owner_name)
        except Exception:
            owner_absent = False
    mission_bound = conn.execute(
        "SELECT 1 FROM unattended_mission_drive_continuations n WHERE "
        "n.continuation_operator_job_id=COALESCE((SELECT root_job_id FROM drive_recoveries "
        "WHERE successor_job_id=?),?)",
        (predecessor.id, predecessor.id),
    ).fetchone() is not None
    try:
        if mission_bound:
            coordinator = MissionCoordinator(conn)
            successor, recovery, created = coordinator.recover_technical_execution_failure(
                predecessor_job_id=predecessor.id,
                actor=actor,
                idempotency_key=request.idempotency_key,
                authority_expires_at_utc=request.authority_expires_at_utc,
                owner_absent=owner_absent,
            )
        else:
            successor, recovery, created = repository.recover_failed_drive(
                predecessor.id, owner_absent=owner_absent
            )
    except (ValueError, sqlite3.IntegrityError) as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    if created:
        launch_job(  # type: ignore[attr-defined]
            Path(str(settings.db_path)).resolve(), successor.id, successor.arguments
        )
    payload = _job_readback(repository, successor)
    payload["recovery"] = recovery
    return payload


@router.post("/candidates/{candidate_id}/staged-executions", status_code=202)
def submit_staged_execution(
    candidate_id: str, request: StagedExecutionRequest,
    conn: sqlite3.Connection = Depends(get_conn),
    registry: TerminalRegistry = Depends(get_registry),
    settings: object = Depends(get_settings),
) -> dict[str, object]:
    try:
        candidate = CandidateRepository(conn).get(candidate_id)
        campaign = CampaignRepository(conn).get_by_row_id(candidate.campaign_id)
        terminal = registry.get(request.terminal_id)
    except KeyError as error:
        raise HTTPException(status_code=404, detail="candidate or terminal not found") from error
    if terminal.mode is not Mode.RESEARCH:
        raise HTTPException(status_code=403, detail="staged execution requires research mode")
    root = Path(str(settings.pipeline_profile_root)).resolve()  # type: ignore[attr-defined]
    profile = (root / request.profile).resolve()
    if root not in profile.parents or not profile.is_file():
        raise HTTPException(status_code=422, detail="profile is missing or outside repository")
    try:
        loaded_profile = load_profile_document(profile)
    except (OSError, ValueError, json.JSONDecodeError) as error:
        raise HTTPException(status_code=422, detail="profile is unavailable or invalid") from error
    spec = json.loads(campaign.spec_json)
    symbol = str(spec.get("symbol") or "")
    period = str(spec.get("timeframe") or spec.get("period") or "")
    args = Namespace(
        candidate_id=candidate_id, dispatch_id=request.dispatch_id,
        db=str(Path(str(settings.db_path)).resolve()),
        registry=str(Path(str(settings.registry_path)).resolve()),  # type: ignore[attr-defined]
        terminal_id=terminal.id, config=str(profile),
        profile_sha256=loaded_profile.sha256, symbol=symbol, period=period,
        tick_pin_terminal_dir=str(Path(terminal.path).resolve().parent),
        strategy_version=1, wall_clock_seconds=request.wall_clock_seconds,
        workspace_root=None, idempotency_key=request.idempotency_key,
    )
    try:
        job = enqueue_staged_execution(
            conn, args, database=Path(args.db), workspace_root=root,
            execution_fidelity=loaded_profile.profile.execution_fidelity, launch=launch_job,
        )
    except (StagedExecutionRefusal, ValueError, sqlite3.IntegrityError) as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    return _job(OperatorJobRepository(conn).get(job.id))


@router.post("/candidates/{candidate_id}/drive", status_code=202)
def drive_candidate(
    candidate_id: str,
    request: DriveRequest,
    conn: sqlite3.Connection = Depends(get_conn),
    registry: TerminalRegistry = Depends(get_registry),
    settings: object = Depends(get_settings),
) -> dict[str, object]:
    try:
        job = admit_candidate_drive(
            conn,
            candidate_id,
            CandidateDriveRequest(
                terminal_id=request.terminal_id,
                profile=request.profile,
                oos_spend_confirmed=request.oos_spend_confirmed,
                workspace_root=request.workspace_root,
                idempotency_key=request.idempotency_key,
                mission_id=request.mission_id,
            ),
            registry=registry,
            db_path=Path(str(settings.db_path)),
            registry_path=Path(str(settings.registry_path)),  # type: ignore[attr-defined]
            pipeline_profile_root=Path(str(settings.pipeline_profile_root)),  # type: ignore[attr-defined]
            launch=launch_job,
        )
    except tuple(_ADMISSION_HTTP_STATUS) as error:
        raise HTTPException(
            status_code=_ADMISSION_HTTP_STATUS[type(error)], detail=str(error)
        ) from error
    return _job(job)


@router.post("/approved-packages/{approved_package_id}/export", status_code=202)
def export_approved_package(
    approved_package_id: int,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    conn: sqlite3.Connection = Depends(get_conn),
    settings: object = Depends(get_settings),
) -> dict[str, object]:
    row = conn.execute(
        "SELECT c.candidate_id FROM approved_packages p JOIN candidates c "
        "ON c.id=p.candidate_id WHERE p.id=? AND c.state='APPROVED_FOR_DEMO'",
        (approved_package_id,),
    ).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="approved package not found")
    approved_root = Path(str(settings.approved_root)).resolve()  # type: ignore[attr-defined]
    generation_root = Path(str(settings.generation_root)).resolve()  # type: ignore[attr-defined]
    arguments = (
        sys.executable,
        "-m",
        "rtb.approved",
        "--candidate-id",
        str(row[0]),
        "--db",
        str(Path(str(settings.db_path)).resolve()),
        "--dest",
        str(approved_root),  # type: ignore[attr-defined]
        "--generation-root",
        str(generation_root),
    )
    repository = OperatorJobRepository(conn)
    if idempotency_key is not None and not 1 <= len(idempotency_key) <= 200:
        raise HTTPException(status_code=422, detail="Idempotency-Key must contain 1-200 characters")
    intent_sha256 = _intent_sha256("export", arguments)
    if idempotency_key is not None:
        admitted = repository.by_idempotency_key(idempotency_key)
        if admitted is not None:
            if admitted.intent_sha256 == intent_sha256:
                return {
                    **_job(admitted),
                    "bundle_root": str(approved_root),
                    "installs_to_terminal": False,
                }
            raise HTTPException(
                status_code=409,
                detail="idempotency key is already bound to a different action or subject",
            )
    active = repository.active_export(str(row[0]))
    if active is not None:
        return {**_job(active), "bundle_root": str(approved_root), "installs_to_terminal": False}
    try:
        job = repository.create(
            kind="export",
            candidate_public_id=str(row[0]),
            campaign_public_id=None,
            terminal_id=None,
            arguments=arguments,
            action="export",
            intent_sha256=intent_sha256,
            idempotency_key=idempotency_key,
        )
    except sqlite3.IntegrityError:
        conn.rollback()
        if idempotency_key is not None:
            admitted = repository.by_idempotency_key(idempotency_key)
            if admitted is not None:
                if admitted.intent_sha256 == intent_sha256:
                    return {
                        **_job(admitted),
                        "bundle_root": str(approved_root),
                        "installs_to_terminal": False,
                    }
                raise HTTPException(
                    status_code=409,
                    detail="idempotency key is already bound to a different action or subject",
                ) from None
        active = repository.active_export(str(row[0]))
        if active is None:
            raise
        return {**_job(active), "bundle_root": str(approved_root), "installs_to_terminal": False}
    launch_job(Path(str(settings.db_path)).resolve(), job.id, arguments)  # type: ignore[attr-defined]
    return {**_job(job), "bundle_root": str(approved_root), "installs_to_terminal": False}


__all__ = ["router"]
