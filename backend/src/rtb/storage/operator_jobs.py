"""Typed persistence for additive operator subprocess jobs."""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import uuid4


@dataclass(frozen=True, slots=True)
class OperatorJob:
    id: str
    kind: str
    state: str
    candidate_public_id: str
    campaign_public_id: str | None
    terminal_id: str | None
    arguments: tuple[str, ...]
    pid: int | None
    process_started_at_utc: str | None
    executable_path: str | None
    command_fingerprint: str | None
    created_at_utc: str
    started_at_utc: str | None
    finished_at_utc: str | None
    exit_code: int | None
    stdout: str | None
    stderr: str | None
    error: str | None
    result_path: str | None


_COLUMNS = (
    "id",
    "kind",
    "state",
    "candidate_public_id",
    "campaign_public_id",
    "terminal_id",
    "arguments_json",
    "pid",
    "process_started_at_utc",
    "executable_path",
    "command_fingerprint",
    "created_at_utc",
    "started_at_utc",
    "finished_at_utc",
    "exit_code",
    "stdout",
    "stderr",
    "error",
    "result_path",
)


def _now() -> str:
    return datetime.now(UTC).isoformat().replace("+00:00", "Z")


class OperatorJobRepository:
    def __init__(self, conn: sqlite3.Connection) -> None:
        self.conn = conn

    def create(
        self,
        *,
        kind: str,
        candidate_public_id: str,
        campaign_public_id: str | None,
        terminal_id: str | None,
        arguments: tuple[str, ...],
    ) -> OperatorJob:
        job_id = uuid4().hex
        self.conn.execute(
            "INSERT INTO operator_jobs "
            "(id, kind, state, candidate_public_id, campaign_public_id, terminal_id, "
            "arguments_json, created_at_utc) VALUES (?, ?, 'queued', ?, ?, ?, ?, ?)",
            (
                job_id,
                kind,
                candidate_public_id,
                campaign_public_id,
                terminal_id,
                json.dumps(arguments),
                _now(),
            ),
        )
        self.conn.commit()
        return self.get(job_id)

    def get(self, job_id: str) -> OperatorJob:
        row = self.conn.execute(
            f"SELECT {', '.join(_COLUMNS)} FROM operator_jobs WHERE id = ?", (job_id,)
        ).fetchone()
        if row is None:
            raise KeyError(job_id)
        values = list(row)
        values[6] = tuple(json.loads(values[6]))
        return OperatorJob(*values)

    def active_drive(self, terminal_id: str) -> OperatorJob | None:
        row = self.conn.execute(
            "SELECT id FROM operator_jobs WHERE terminal_id = ? AND kind = 'drive' "
            "AND state IN ('queued', 'running') ORDER BY created_at_utc LIMIT 1",
            (terminal_id,),
        ).fetchone()
        return self.get(str(row[0])) if row else None

    def active_export(self, candidate_public_id: str) -> OperatorJob | None:
        row = self.conn.execute(
            "SELECT id FROM operator_jobs WHERE candidate_public_id=? AND kind='export' "
            "AND state IN ('queued', 'running') ORDER BY created_at_utc LIMIT 1",
            (candidate_public_id,),
        ).fetchone()
        return self.get(str(row[0])) if row else None

    def running(self) -> tuple[OperatorJob, ...]:
        rows = self.conn.execute(
            "SELECT id FROM operator_jobs WHERE state='running' ORDER BY created_at_utc"
        ).fetchall()
        return tuple(self.get(str(row[0])) for row in rows)

    def queued(self) -> tuple[OperatorJob, ...]:
        rows = self.conn.execute(
            "SELECT id FROM operator_jobs WHERE state='queued' ORDER BY created_at_utc"
        ).fetchall()
        return tuple(self.get(str(row[0])) for row in rows)

    def mark_running(
        self,
        job_id: str,
        *,
        pid: int,
        process_started_at_utc: str,
        executable: str,
        fingerprint: str,
    ) -> None:
        cursor = self.conn.execute(
            "UPDATE operator_jobs SET state='running', pid=?, process_started_at_utc=?, "
            "executable_path=?, command_fingerprint=?, started_at_utc=? "
            "WHERE id=? AND state='queued'",
            (pid, process_started_at_utc, executable, fingerprint, _now(), job_id),
        )
        if cursor.rowcount != 1:
            self.conn.rollback()
            raise RuntimeError(f"operator job {job_id!r} is no longer queued")
        self.conn.commit()

    def finish(
        self,
        job_id: str,
        *,
        state: str,
        exit_code: int | None,
        stdout: str,
        stderr: str,
        error: str | None = None,
        result_path: str | None = None,
    ) -> None:
        self.conn.execute(
            "UPDATE operator_jobs SET state=?, exit_code=?, stdout=?, stderr=?, error=?, "
            "finished_at_utc=?, result_path=? WHERE id=? AND state IN ('queued','running')",
            (state, exit_code, stdout, stderr, error, _now(), result_path, job_id),
        )
        self.conn.commit()

    def mark_lost(self, job_id: str, *, error: str) -> None:
        self.finish(job_id, state="lost", exit_code=None, stdout="", stderr="", error=error)


__all__ = ["OperatorJob", "OperatorJobRepository"]
