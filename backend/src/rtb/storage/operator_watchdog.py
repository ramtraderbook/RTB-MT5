"""Immutable watchdog policy and pre-termination evidence storage."""

from __future__ import annotations

import hashlib
import json
import math
import sqlite3
from dataclasses import dataclass
from datetime import UTC, datetime

from rtb.storage.db import transaction


def _now() -> str:
    return datetime.now(UTC).isoformat().replace("+00:00", "Z")


@dataclass(frozen=True, slots=True)
class OperatorWatchdogPolicy:
    job_id: str
    mt5_stall_seconds: float
    tick_stall_seconds: float
    sample_seconds: float
    source: str
    configured_at_utc: str


@dataclass(frozen=True, slots=True)
class OperatorWatchdogEvent:
    job_id: str
    sequence: int
    decision: str
    progress_sequence: int
    evidence_json: str
    evidence_sha256: str
    recorded_at_utc: str


class OperatorWatchdogRepository:
    def __init__(self, conn: sqlite3.Connection) -> None:
        self.conn = conn

    def ensure_policy(
        self, job_id: str, *, mt5_stall_seconds: float,
        tick_stall_seconds: float, sample_seconds: float,
    ) -> OperatorWatchdogPolicy:
        if any(
            isinstance(value, bool) or not isinstance(value, (int, float))
            or not math.isfinite(value) or value <= 0
            for value in (mt5_stall_seconds, tick_stall_seconds, sample_seconds)
        ):
            raise ValueError("watchdog policy seconds must be finite and positive")
        with transaction(self.conn):
            row = self.conn.execute(
                "SELECT state FROM operator_jobs WHERE id=?", (job_id,)
            ).fetchone()
            if row is None or row[0] not in {"queued", "running"}:
                raise ValueError("watchdog policy requires an active operator job")
            self.conn.execute(
                "INSERT OR IGNORE INTO operator_job_watchdog_policies VALUES (?,?,?,?,?,?)",
                (job_id, float(mt5_stall_seconds), float(tick_stall_seconds),
                 float(sample_seconds), "environment", _now()),
            )
        policy = self.policy(job_id)
        assert policy is not None
        if (policy.mt5_stall_seconds, policy.tick_stall_seconds, policy.sample_seconds) != (
            float(mt5_stall_seconds), float(tick_stall_seconds), float(sample_seconds)
        ):
            raise ValueError("operator job already has a different watchdog policy")
        return policy

    def policy(self, job_id: str) -> OperatorWatchdogPolicy | None:
        row = self.conn.execute(
            "SELECT job_id,mt5_stall_seconds,tick_stall_seconds,sample_seconds,"
            "source,configured_at_utc "
            "FROM operator_job_watchdog_policies WHERE job_id=?", (job_id,)
        ).fetchone()
        return OperatorWatchdogPolicy(*row) if row is not None else None

    def append_event(
        self, job_id: str, *, decision: str, progress_sequence: int,
        evidence: dict[str, object],
    ) -> OperatorWatchdogEvent:
        if decision not in {"TERMINATE_REQUESTED", "DISARMED_PROGRESS_RESUMED"}:
            raise ValueError("watchdog decision is unsupported")
        payload = json.dumps(evidence, sort_keys=True, separators=(",", ":"), allow_nan=False)
        digest = hashlib.sha256(payload.encode()).hexdigest()
        with transaction(self.conn):
            row = self.conn.execute(
                "SELECT COALESCE(MAX(sequence),0)+1 FROM operator_job_watchdog_events "
                "WHERE job_id=?", (job_id,)
            ).fetchone()
            sequence = int(row[0])
            self.conn.execute(
                "INSERT INTO operator_job_watchdog_events VALUES (?,?,?,?,?,?,?)",
                (job_id, sequence, decision, progress_sequence, payload, digest, _now()),
            )
        event = self.latest_event(job_id)
        assert event is not None and event.evidence_sha256 == digest
        return event

    def latest_event(self, job_id: str) -> OperatorWatchdogEvent | None:
        row = self.conn.execute(
            "SELECT job_id,sequence,decision,progress_sequence,evidence_json,"
            "evidence_sha256,recorded_at_utc FROM operator_job_watchdog_events "
            "WHERE job_id=? ORDER BY sequence DESC LIMIT 1", (job_id,)
        ).fetchone()
        return OperatorWatchdogEvent(*row) if row is not None else None


__all__ = ["OperatorWatchdogEvent", "OperatorWatchdogPolicy", "OperatorWatchdogRepository"]
