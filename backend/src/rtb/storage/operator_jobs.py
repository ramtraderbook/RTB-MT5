"""Typed persistence for additive operator subprocess jobs."""

from __future__ import annotations

import hashlib
import json
import sqlite3
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from rtb.operator_jobs.mutex import database_identity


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
    owner_kind: str | None
    owner_name: str | None
    action: str | None = None
    request_public_id: str | None = None
    intent_sha256: str | None = None
    idempotency_key: str | None = None
    deadline_at_utc: str | None = None
    heartbeat_at_utc: str | None = None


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
    "owner_kind",
    "owner_name",
    "action",
    "request_public_id",
    "intent_sha256",
    "idempotency_key",
    "deadline_at_utc",
    "heartbeat_at_utc",
)
_OPTIONAL_ATTRIBUTION_COLUMNS = (
    "action",
    "request_public_id",
    "intent_sha256",
    "idempotency_key",
    "deadline_at_utc",
    "heartbeat_at_utc",
)


def _now() -> str:
    return datetime.now(UTC).isoformat().replace("+00:00", "Z")


def _utc(value: str) -> datetime:
    if not isinstance(value, str) or not value.endswith("Z"):
        raise ValueError("operator job timestamp must be canonical UTC")
    try:
        parsed = datetime.fromisoformat(value[:-1] + "+00:00")
    except ValueError as error:
        raise ValueError("operator job timestamp must be canonical UTC") from error
    if parsed.tzinfo != UTC:
        raise ValueError("operator job timestamp must be canonical UTC")
    return parsed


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
        owner_kind: str = "windows-job",
        owner_name: str | None = None,
        action: str | None = None,
        request_public_id: str | None = None,
        intent_sha256: str | None = None,
        idempotency_key: str | None = None,
        deadline_at_utc: str | None = None,
    ) -> OperatorJob:
        job_id = uuid4().hex
        created_at = _now()
        if kind in {"drive", "staged_execution"}:
            if deadline_at_utc is None or _utc(deadline_at_utc) <= _utc(created_at):
                raise ValueError(f"{kind} requires a future durable deadline")
        elif deadline_at_utc is not None:
            _utc(deadline_at_utc)
        if owner_name is None:
            row = self.conn.execute("PRAGMA database_list").fetchone()
            database = Path(str(row[2])) if row and row[2] else Path(":memory:")
            digest = hashlib.sha256(database_identity(database).encode()).hexdigest()[:16]
            # Global namespace prevents two interactive Windows sessions from
            # creating independent owners for the same database/job identity.
            # The token's default DACL keeps access restricted; access denial
            # in another account fails closed rather than weakening ownership.
            owner_name = f"Global\\RTB-MT5-{digest}-{job_id}"
        self.conn.execute(
            "INSERT INTO operator_jobs "
            "(id, kind, state, candidate_public_id, campaign_public_id, terminal_id, "
            "arguments_json, created_at_utc, owner_kind, owner_name, action, "
            "request_public_id, intent_sha256, idempotency_key, deadline_at_utc) "
            "VALUES (?, ?, 'queued', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                job_id,
                kind,
                candidate_public_id,
                campaign_public_id,
                terminal_id,
                json.dumps(arguments),
                created_at,
                owner_kind,
                owner_name,
                action or kind,
                request_public_id,
                intent_sha256,
                idempotency_key,
                deadline_at_utc,
            ),
        )
        self.conn.commit()
        return self.get(job_id)

    def get(self, job_id: str) -> OperatorJob:
        available = {
            str(row[1]) for row in self.conn.execute("PRAGMA table_info(operator_jobs)")
        }
        columns = tuple(
            column
            if column not in _OPTIONAL_ATTRIBUTION_COLUMNS or column in available
            else f"NULL AS {column}"
            for column in _COLUMNS
        )
        row = self.conn.execute(
            f"SELECT {', '.join(columns)} FROM operator_jobs WHERE id = ?", (job_id,)
        ).fetchone()
        if row is None:
            raise KeyError(job_id)
        values = list(row)
        values[6] = tuple(json.loads(values[6]))
        return OperatorJob(*values)

    def by_idempotency_key(self, idempotency_key: str) -> OperatorJob | None:
        row = self.conn.execute(
            "SELECT id FROM operator_jobs WHERE idempotency_key=?", (idempotency_key,)
        ).fetchone()
        return self.get(str(row[0])) if row else None

    def active_drive(
        self, *, terminal_id: str, campaign_public_id: str, candidate_public_id: str
    ) -> OperatorJob | None:
        row = self.conn.execute(
            "SELECT id FROM operator_jobs WHERE kind IN ('drive','staged_execution') "
            "AND state IN ('queued', 'running') "
            "AND (terminal_id = ? OR campaign_public_id = ? OR candidate_public_id = ?) "
            "ORDER BY created_at_utc LIMIT 1",
            (terminal_id, campaign_public_id, candidate_public_id),
        ).fetchone()
        return self.get(str(row[0])) if row else None

    def active_export(self, candidate_public_id: str) -> OperatorJob | None:
        row = self.conn.execute(
            "SELECT id FROM operator_jobs WHERE candidate_public_id=? AND kind='export' "
            "AND state IN ('queued', 'running') ORDER BY created_at_utc LIMIT 1",
            (candidate_public_id,),
        ).fetchone()
        return self.get(str(row[0])) if row else None

    def active(self) -> tuple[OperatorJob, ...]:
        rows = self.conn.execute(
            "SELECT id FROM operator_jobs WHERE state IN ('queued','running') "
            "ORDER BY created_at_utc"
        ).fetchall()
        return tuple(self.get(str(row[0])) for row in rows)

    def running(self) -> tuple[OperatorJob, ...]:
        return tuple(job for job in self.active() if job.state == "running")

    def queued(self) -> tuple[OperatorJob, ...]:
        return tuple(job for job in self.active() if job.state == "queued")

    def mark_running(
        self,
        job_id: str,
        *,
        pid: int,
        process_started_at_utc: str,
        executable: str,
        fingerprint: str,
    ) -> None:
        now = _now()
        cursor = self.conn.execute(
            "UPDATE operator_jobs SET state='running', pid=?, process_started_at_utc=?, "
            "executable_path=?, command_fingerprint=?, started_at_utc=?, heartbeat_at_utc=? "
            "WHERE id=? AND state='queued' AND "
            "(deadline_at_utc IS NULL OR deadline_at_utc>?)",
            (pid, process_started_at_utc, executable, fingerprint, now, now, job_id, now),
        )
        if cursor.rowcount != 1:
            self.conn.rollback()
            raise RuntimeError(f"operator job {job_id!r} is no longer queued")
        self.conn.commit()

    def heartbeat(self, job_id: str, *, at_utc: str | None = None) -> bool:
        instant = at_utc or _now()
        _utc(instant)
        cursor = self.conn.execute(
            "UPDATE operator_jobs SET heartbeat_at_utc=? WHERE id=? AND state='running' "
            "AND heartbeat_at_utc<? AND (deadline_at_utc IS NULL OR deadline_at_utc>?)",
            (instant, job_id, instant, instant),
        )
        self.conn.commit()
        return cursor.rowcount == 1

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
        cursor = self.conn.execute(
            "UPDATE operator_jobs SET state=?, exit_code=?, stdout=?, stderr=?, error=?, "
            "finished_at_utc=?, result_path=? WHERE id=? AND state IN ('queued','running')",
            (state, exit_code, stdout, stderr, error, _now(), result_path, job_id),
        )
        if cursor.rowcount != 1:
            self.conn.rollback()
            raise RuntimeError(f"operator job {job_id!r} is no longer active")
        self.conn.commit()

    def mark_lost(self, job_id: str, *, error: str) -> None:
        self.finish(job_id, state="lost", exit_code=None, stdout="", stderr="", error=error)

    def record_active_error(self, job_id: str, *, error: str) -> None:
        self.conn.execute(
            "UPDATE operator_jobs SET error=CASE WHEN error IS NULL OR error='' THEN ? "
            "ELSE error || char(10) || ? END "
            "WHERE id=? AND state IN ('queued','running')",
            (error, error, job_id),
        )
        self.conn.commit()

    def recover_lost(self, job_id: str, *, error: str) -> None:
        """Mark proven-dead legacy work lost without rewriting persisted evidence."""
        cursor = self.conn.execute(
            "UPDATE operator_jobs SET state='lost', "
            "error=CASE WHEN error IS NULL OR error='' THEN ? ELSE error || char(10) || ? END, "
            "finished_at_utc=? "
            "WHERE id=? AND state IN ('queued','running') AND owner_kind='legacy-unowned'",
            (error, error, _now(), job_id),
        )
        if cursor.rowcount != 1:
            raise RuntimeError(f"legacy operator job {job_id!r} is no longer recoverable")


__all__ = ["OperatorJob", "OperatorJobRepository"]
