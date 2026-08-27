"""Durable, best-effort terminal notices for operator jobs."""

from __future__ import annotations

import json
import os
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from rtb.storage.operator_jobs import OperatorJob


NOTIFIABLE_TERMINAL_JOB_STATES = frozenset({"succeeded", "failed", "lost"})


def notification_root(database: Path) -> Path:
    return database.resolve().with_name(f"{database.name}.operator-job-notifications")


def emit_terminal_notification(database: Path, job: OperatorJob) -> Path | None:
    """Atomically persist one terminal summary; non-notifiable states are silent."""
    if job.state not in NOTIFIABLE_TERMINAL_JOB_STATES:
        return None
    root = notification_root(database)
    root.mkdir(parents=True, exist_ok=True)
    target = root / f"{job.id}.json"
    temporary = root / f".{job.id}.{os.getpid()}.tmp"
    payload = {
        "job_id": job.id,
        "kind": job.kind,
        "state": job.state,
        "campaign_public_id": job.campaign_public_id,
        "candidate_public_id": job.candidate_public_id,
        "finished_at_utc": job.finished_at_utc,
        "exit_code": job.exit_code,
        "error": job.error,
        "result_path": job.result_path,
    }
    try:
        temporary.write_text(
            json.dumps(payload, sort_keys=True, indent=2) + "\n", encoding="utf-8"
        )
        temporary.replace(target)
    finally:
        temporary.unlink(missing_ok=True)
    return target


def database_notification_emitter(database: Path) -> Callable[[OperatorJob], None]:
    return lambda job: emit_terminal_notification(database, job)


def read_terminal_notification(database: Path, job_id: str) -> dict[str, object]:
    return json.loads(
        (notification_root(database) / f"{job_id}.json").read_text(encoding="utf-8")
    )


__all__ = [
    "NOTIFIABLE_TERMINAL_JOB_STATES",
    "database_notification_emitter",
    "emit_terminal_notification",
    "notification_root",
    "read_terminal_notification",
]
