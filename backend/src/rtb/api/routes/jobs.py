"""Sanctioned drive and approved-export job mutations."""

from __future__ import annotations

import base64
import binascii
import hashlib
import json
import math
import sqlite3
import sys
from argparse import Namespace
from datetime import UTC, datetime, timedelta
from pathlib import Path

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictStr

from rtb.api.deps import get_conn, get_registry, get_settings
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
from rtb.operator_jobs.staged import enqueue_staged_execution
from rtb.operator_jobs.supervisor import launch_job, reconcile_job
from rtb.owned_process import OwnedProcessLauncher
from rtb.registry.loader import TerminalRegistry
from rtb.registry.models import Mode
from rtb.storage.campaigns import (
    Campaign,
    CampaignRepository,
    CandidateRepository,
)
from rtb.storage.operator_jobs import OperatorJob, OperatorJobRepository

router = APIRouter()

_JOB_KINDS = {"drive", "export", "staged_execution"}
_JOB_STATES = {"queued", "running", "succeeded", "refused", "failed", "lost"}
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


@router.get("/operator-jobs")
def list_operator_jobs(
    state: str | None = Query(default=None),
    candidate: str | None = Query(default=None, min_length=1),
    limit: int = Query(default=50, ge=1, le=200),
    cursor: str | None = Query(default=None),
    conn: sqlite3.Connection = Depends(get_conn),
) -> dict[str, object]:
    """Pure keyset-paginated projection; deliberately performs no reconciliation."""
    if state is not None and state not in _JOB_STATES:
        raise HTTPException(status_code=422, detail="invalid operator-job state")
    clauses: list[str] = []
    parameters: list[object] = []
    if state is not None:
        clauses.append("j.state=?")
        parameters.append(state)
    if candidate is not None:
        clauses.append("j.candidate_public_id=?")
        parameters.append(candidate)
    if cursor is not None:
        created_at, job_id = _decode_job_cursor(cursor)
        clauses.append("(j.created_at_utc<? OR (j.created_at_utc=? AND j.id<?))")
        parameters.extend((created_at, created_at, job_id))
    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    rows = conn.execute(
        "SELECT j.id,j.kind,j.state,j.campaign_public_id,j.candidate_public_id,"
        "j.created_at_utc,j.finished_at_utc,j.exit_code,p.phase,p.completed_units,"
        "p.total_units,p.unit,p.recorded_at_utc "
        "FROM operator_jobs j LEFT JOIN operator_job_progress p ON p.job_id=j.id "
        "AND p.sequence=(SELECT MAX(latest.sequence) FROM operator_job_progress latest "
        "WHERE latest.job_id=j.id) "
        f"{where} ORDER BY j.created_at_utc DESC,j.id DESC LIMIT ?",
        (*parameters, limit + 1),
    ).fetchall()
    page = rows[:limit]
    items = [
        {
            "job_id": row[0], "kind": row[1], "state": row[2],
            "campaign_public_id": row[3], "candidate_public_id": row[4],
            "created_at_utc": row[5], "finished_at_utc": row[6], "exit_code": row[7],
            "phase": row[8], "completed_units": row[9], "total_units": row[10],
            "unit": row[11], "recorded_at_utc": row[12],
        }
        for row in page
    ]
    next_cursor = (
        _encode_job_cursor(str(page[-1][5]), str(page[-1][0]))
        if len(rows) > limit else None
    )
    return {"items": items, "next_cursor": next_cursor}


@router.get("/operator-jobs/{job_id}")
def get_operator_job(
    job_id: str, conn: sqlite3.Connection = Depends(get_conn)
) -> dict[str, object]:
    """Return a job after reconcile-on-read may persist lost/error evidence."""
    try:
        repository = OperatorJobRepository(conn)
        found = repository.get(job_id)
        reconcile_job(repository, found.id)
        found = repository.get(found.id)
        return _job_readback(repository, found)
    except KeyError as error:
        raise HTTPException(status_code=404, detail=f"job {job_id!r} not found") from error


@router.post("/operator-jobs/{job_id}/recover", status_code=202)
def recover_failed_drive(
    job_id: str,
    conn: sqlite3.Connection = Depends(get_conn),
    settings: object = Depends(get_settings),
) -> dict[str, object]:
    """Append the one authenticated replacement permitted for a failed drive."""
    repository = OperatorJobRepository(conn)
    try:
        predecessor = repository.get(job_id)
    except KeyError as error:
        raise HTTPException(status_code=404, detail=f"job {job_id!r} not found") from error
    owner_absent = False
    if predecessor.owner_kind == "windows-job" and predecessor.owner_name:
        try:
            owner_absent = not OwnedProcessLauncher().owner_exists(predecessor.owner_name)
        except Exception:
            owner_absent = False
    try:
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
    spec = json.loads(campaign.spec_json)
    symbol = str(spec.get("symbol") or "")
    period = str(spec.get("timeframe") or spec.get("period") or "")
    args = Namespace(
        candidate_id=candidate_id, dispatch_id=request.dispatch_id,
        db=str(Path(str(settings.db_path)).resolve()),
        registry=str(Path(str(settings.registry_path)).resolve()),  # type: ignore[attr-defined]
        terminal_id=terminal.id, config=str(profile), symbol=symbol, period=period,
        tick_pin_terminal_dir=str(Path(terminal.path).resolve().parent),
        strategy_version=1, wall_clock_seconds=request.wall_clock_seconds,
        workspace_root=None, idempotency_key=request.idempotency_key,
    )
    try:
        job = enqueue_staged_execution(
            conn, args, database=Path(args.db), workspace_root=root, launch=launch_job,
        )
    except (ValueError, sqlite3.IntegrityError) as error:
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
