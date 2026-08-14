"""Sanctioned drive and approved-export job mutations."""

from __future__ import annotations

import json
import sqlite3
import sys
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, StrictBool, StrictStr

from rtb.api.deps import get_conn, get_registry, get_settings
from rtb.operator_jobs.supervisor import launch_job, reconcile_job
from rtb.pipeline_config import load_profile, profile_matches
from rtb.registry.loader import TerminalRegistry
from rtb.registry.models import Mode
from rtb.storage.campaigns import (
    CampaignRepository,
    CampaignRobustnessConfigRepository,
    CandidateRepository,
)
from rtb.storage.operator_jobs import OperatorJob, OperatorJobRepository

router = APIRouter()

_JOB_KINDS = {"drive", "export"}
_JOB_STATES = {"queued", "running", "succeeded", "refused", "failed", "lost"}


class DriveRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    terminal_id: StrictStr
    profile: StrictStr
    oos_spend_confirmed: StrictBool = False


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
    }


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
        return _job(found)
    except KeyError as error:
        raise HTTPException(status_code=404, detail=f"job {job_id!r} not found") from error


@router.post("/candidates/{candidate_id}/drive", status_code=202)
def drive_candidate(
    candidate_id: str,
    request: DriveRequest,
    conn: sqlite3.Connection = Depends(get_conn),
    registry: TerminalRegistry = Depends(get_registry),
    settings: object = Depends(get_settings),
) -> dict[str, object]:
    try:
        candidate = CandidateRepository(conn).get(candidate_id)
    except KeyError as error:
        raise HTTPException(status_code=404, detail="candidate not found") from error
    pre_oos = {"IDEA", "GENERATED", "COMPILED", "SMOKE_TEST_PASSED", "BACKTESTED", "OPTIMIZED"}
    if candidate.state in pre_oos and not request.oos_spend_confirmed:
        raise HTTPException(
            status_code=422,
            detail="oos_spend_confirmed=true is required before this drive can spend OOS",
        )
    try:
        terminal = registry.get(request.terminal_id)
    except KeyError as error:
        raise HTTPException(status_code=422, detail="unknown terminal") from error
    if terminal.mode is not Mode.RESEARCH:
        raise HTTPException(status_code=403, detail="drive requires a research terminal")
    campaign_public = conn.execute(
        "SELECT campaign_id FROM campaigns WHERE id=?", (candidate.campaign_id,)
    ).fetchone()
    assert campaign_public is not None
    campaign = CampaignRepository(conn).get(str(campaign_public[0]))
    root = Path(str(settings.pipeline_profile_root)).resolve()  # type: ignore[attr-defined]
    profile_path = (root / request.profile).resolve()
    if root not in profile_path.parents or not profile_path.is_file():
        raise HTTPException(status_code=422, detail="profile is missing or outside repository")
    record = CampaignRobustnessConfigRepository(conn).get(campaign.id)
    try:
        loaded = load_profile(profile_path)
    except Exception as error:
        raise HTTPException(status_code=422, detail=f"invalid profile: {error}") from error
    if record is None or not profile_matches(loaded, record):
        raise HTTPException(status_code=422, detail="profile does not match immutable campaign pin")
    spec = json.loads(campaign.spec_json)
    symbol = str(spec.get("symbol") or "")
    period = str(spec.get("timeframe") or spec.get("period") or "")
    if not symbol or not period:
        raise HTTPException(status_code=422, detail="campaign does not declare symbol/timeframe")
    arguments = (
        sys.executable,
        "-m",
        "rtb.orchestrator",
        "--candidate-id",
        candidate.candidate_id,
        "--db",
        str(Path(str(settings.db_path)).resolve()),
        "--registry",
        str(Path(str(settings.registry_path)).resolve()),  # type: ignore[attr-defined]
        "--terminal-id",
        terminal.id,
        "--config",
        str(profile_path),
        "--symbol",
        symbol,
        "--period",
        period,
        "--tick-pin-terminal-dir",
        str(Path(terminal.path).resolve().parent),
    )
    repository = OperatorJobRepository(conn)
    existing = repository.active_drive(
        terminal_id=terminal.id,
        campaign_public_id=campaign.campaign_id,
        candidate_public_id=candidate.candidate_id,
    )
    if existing is not None:
        if (
            existing.terminal_id == terminal.id
            and existing.campaign_public_id == campaign.campaign_id
            and existing.candidate_public_id == candidate.candidate_id
            and existing.arguments == arguments
        ):
            return _job(existing)
        raise HTTPException(
            status_code=409,
            detail=(
                "an active drive already owns this terminal, campaign, or candidate; "
                "wait for it to finish before starting a different drive"
            ),
        ) from None
    try:
        job = repository.create(
            kind="drive",
            candidate_public_id=candidate.candidate_id,
            campaign_public_id=campaign.campaign_id,
            terminal_id=terminal.id,
            arguments=arguments,
        )
    except sqlite3.IntegrityError:
        conn.rollback()
        duplicate = repository.active_drive(
            terminal_id=terminal.id,
            campaign_public_id=campaign.campaign_id,
            candidate_public_id=candidate.candidate_id,
        )
        if duplicate is None:
            raise
        if (
            duplicate.terminal_id == terminal.id
            and duplicate.campaign_public_id == campaign.campaign_id
            and duplicate.candidate_public_id == candidate.candidate_id
            and duplicate.arguments == arguments
        ):
            return _job(duplicate)
        raise HTTPException(
            status_code=409,
            detail=(
                "an active drive already owns this terminal, campaign, or candidate; "
                "wait for it to finish before starting a different drive"
            ),
        ) from None
    launch_job(Path(str(settings.db_path)).resolve(), job.id, arguments)  # type: ignore[attr-defined]
    return _job(job)


@router.post("/approved-packages/{approved_package_id}/export", status_code=202)
def export_approved_package(
    approved_package_id: int,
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
        )
    except sqlite3.IntegrityError:
        active = repository.active_export(str(row[0]))
        if active is None:
            raise
        return {**_job(active), "bundle_root": str(approved_root), "installs_to_terminal": False}
    launch_job(Path(str(settings.db_path)).resolve(), job.id, arguments)  # type: ignore[attr-defined]
    return {**_job(job), "bundle_root": str(approved_root), "installs_to_terminal": False}


__all__ = ["router"]
