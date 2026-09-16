"""Immutable persisted watchdog policy and termination causality evidence."""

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


def _canonical_utc(value: str, name: str) -> datetime:
    if not isinstance(value, str) or not value.endswith("Z"):
        raise ValueError(f"{name} must be canonical UTC")
    try:
        parsed = datetime.fromisoformat(value[:-1] + "+00:00")
    except ValueError as error:
        raise ValueError(f"{name} must be canonical UTC") from error
    if parsed.tzinfo != UTC or parsed.isoformat().replace("+00:00", "Z") != value:
        raise ValueError(f"{name} must be canonical UTC")
    return parsed


@dataclass(frozen=True, slots=True)
class OperatorWatchdogPolicy:
    job_id: str
    mt5_stall_seconds: float
    tick_stall_seconds: float
    sample_seconds: float
    source: str
    configured_at_utc: str
    capability: str = "segmented_independent_ticks"
    deadline_at_utc: str | None = None


@dataclass(frozen=True, slots=True)
class OperatorWatchdogEvent:
    job_id: str
    sequence: int
    decision: str
    progress_sequence: int
    evidence_json: str
    evidence_sha256: str
    recorded_at_utc: str


@dataclass(frozen=True, slots=True)
class OperatorJobTerminationRecord:
    job_id: str
    cause: str
    watchdog_event_sequence: int | None
    watchdog_event_sha256: str | None
    owner_name: str
    root_pid: int
    progress_sequence: int | None
    activity_id: str | None
    phase: str | None
    termination_evidence: str
    total_processes: int
    active_processes: int
    observation_diagnostic: str | None
    initiated_at_utc: str
    completed_at_utc: str
    uncertainty: str


class OperatorWatchdogRepository:
    def __init__(self, conn: sqlite3.Connection) -> None:
        self.conn = conn

    @staticmethod
    def _validate_seconds(*values: float) -> None:
        if any(
            isinstance(value, bool) or not isinstance(value, (int, float))
            or not math.isfinite(value) or value <= 0
            for value in values
        ):
            raise ValueError("watchdog policy seconds must be finite and positive")

    def ensure_policy(
        self, job_id: str, *, mt5_stall_seconds: float,
        tick_stall_seconds: float, sample_seconds: float,
        source: str = "legacy_environment", capability: str = "segmented_independent_ticks",
        deadline_at_utc: str | None = None,
    ) -> OperatorWatchdogPolicy:
        self._validate_seconds(mt5_stall_seconds, tick_stall_seconds, sample_seconds)
        if source not in {"admission", "legacy_environment"}:
            raise ValueError("watchdog policy source is unsupported")
        if capability not in {"coarse_only", "segmented_independent_ticks"}:
            raise ValueError("watchdog capability is unsupported")
        if deadline_at_utc is not None and not deadline_at_utc.endswith("Z"):
            raise ValueError("watchdog deadline must be canonical UTC")
        with transaction(self.conn):
            row = self.conn.execute(
                "SELECT state FROM operator_jobs WHERE id=?", (job_id,)
            ).fetchone()
            if row is None or row[0] not in {"queued", "running"}:
                raise ValueError("watchdog policy requires an active operator job")
            existing = self.policy(job_id)
            expected = (
                float(mt5_stall_seconds), float(tick_stall_seconds), float(sample_seconds),
                source, capability, deadline_at_utc,
            )
            if existing is not None:
                actual = (
                    existing.mt5_stall_seconds, existing.tick_stall_seconds,
                    existing.sample_seconds, existing.source, existing.capability,
                    existing.deadline_at_utc,
                )
                if actual != expected:
                    raise ValueError("operator job already has a different watchdog policy")
                return existing
            self.conn.execute(
                "INSERT OR IGNORE INTO operator_job_watchdog_policies VALUES (?,?,?,?,?,?,?,?)",
                (job_id, float(mt5_stall_seconds), float(tick_stall_seconds), float(sample_seconds),
                 source, capability, deadline_at_utc, _now()),
            )
        policy = self.policy(job_id)
        assert policy is not None
        return policy

    def ensure_admission_policy(
        self, job_id: str, *, deadline_at_utc: str, now: datetime | None = None,
        tick_stall_seconds: float | None = None, sample_seconds: float | None = None,
    ) -> OperatorWatchdogPolicy:
        """Pin all admission policy durations to the declared remaining job budget."""
        if not deadline_at_utc.endswith("Z"):
            raise ValueError("admission watchdog deadline must be canonical UTC")
        try:
            deadline = datetime.fromisoformat(deadline_at_utc[:-1] + "+00:00")
        except ValueError as error:
            raise ValueError("admission watchdog deadline is invalid") from error
        current = now or datetime.now(UTC)
        remaining = (deadline - current).total_seconds()
        tick_budget = remaining if tick_stall_seconds is None else tick_stall_seconds
        sample_budget = remaining if sample_seconds is None else sample_seconds
        self._validate_seconds(remaining, tick_budget, sample_budget)
        return self.ensure_policy(
            job_id, mt5_stall_seconds=remaining, tick_stall_seconds=tick_budget,
            sample_seconds=sample_budget, source="admission", capability="coarse_only",
            deadline_at_utc=deadline_at_utc,
        )

    def policy(self, job_id: str) -> OperatorWatchdogPolicy | None:
        row = self.conn.execute(
            "SELECT job_id,mt5_stall_seconds,tick_stall_seconds,sample_seconds,source,"
            "configured_at_utc,capability,applicable_deadline_at_utc "
            "FROM operator_job_watchdog_policies WHERE job_id=?", (job_id,)
        ).fetchone()
        return OperatorWatchdogPolicy(*row) if row is not None else None

    def append_event(self, job_id: str, *, decision: str, progress_sequence: int,
                     evidence: dict[str, object]) -> OperatorWatchdogEvent:
        if decision not in {"TERMINATE_REQUESTED", "DISARMED_PROGRESS_RESUMED"}:
            raise ValueError("watchdog decision is unsupported")
        payload = json.dumps(evidence, sort_keys=True, separators=(",", ":"), allow_nan=False)
        digest = hashlib.sha256(payload.encode()).hexdigest()
        with transaction(self.conn):
            row = self.conn.execute(
                "SELECT COALESCE(MAX(sequence),0)+1 FROM operator_job_watchdog_events "
                "WHERE job_id=?",
                (job_id,),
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
            "SELECT job_id,sequence,decision,progress_sequence,evidence_json,evidence_sha256,"
            "recorded_at_utc FROM operator_job_watchdog_events WHERE job_id=? "
            "ORDER BY sequence DESC LIMIT 1", (job_id,),
        ).fetchone()
        return OperatorWatchdogEvent(*row) if row is not None else None

    def append_termination(
        self, *, job_id: str, cause: str, owner_name: str, root_pid: int,
        termination_evidence: str, total_processes: int, active_processes: int,
        observation_diagnostic: str | None, initiated_at_utc: str,
        progress_sequence: int | None = None, activity_id: str | None = None,
        phase: str | None = None, watchdog_event: OperatorWatchdogEvent | None = None,
    ) -> OperatorJobTerminationRecord:
        if cause not in {"watchdog", "absolute_deadline", "owner_failure"}:
            raise ValueError("termination cause is unsupported")
        if termination_evidence not in {"invoked_affected", "invoked_no_effect", "indeterminate"}:
            raise ValueError("termination evidence is unsupported")
        initiated = _canonical_utc(initiated_at_utc, "termination initiation timestamp")
        job = self.conn.execute(
            "SELECT owner_name,pid,deadline_at_utc FROM operator_jobs WHERE id=?", (job_id,)
        ).fetchone()
        if job is None or job[0] != owner_name or job[1] != root_pid:
            raise ValueError("termination record job identity does not match its active owner")
        if cause == "absolute_deadline":
            if job[2] is None:
                raise ValueError("absolute deadline termination requires a persisted job deadline")
            if initiated < _canonical_utc(job[2], "persisted job deadline"):
                raise ValueError(
                    "absolute deadline termination precedes the persisted job deadline"
                )
        if cause == "watchdog":
            if watchdog_event is None:
                raise ValueError("watchdog termination requires its initiating event")
            recorded = _canonical_utc(watchdog_event.recorded_at_utc, "watchdog event timestamp")
            if (
                watchdog_event.job_id != job_id
                or watchdog_event.decision != "TERMINATE_REQUESTED"
                or progress_sequence != watchdog_event.progress_sequence
                or recorded > initiated
            ):
                raise ValueError("watchdog event does not exactly precede termination initiation")
        completed = _now()
        completed_at = _canonical_utc(completed, "termination completion timestamp")
        if cause == "absolute_deadline" and initiated > completed_at:
            raise ValueError("absolute deadline termination completion precedes initiation")
        uncertainty = "none" if (
            termination_evidence == "invoked_affected" and active_processes == 0
            and not observation_diagnostic
        ) else "incomplete_or_indeterminate_ownership_evidence"
        with transaction(self.conn):
            self.conn.execute(
                "INSERT INTO operator_job_termination_records "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (job_id, cause,
                 watchdog_event.sequence if watchdog_event else None,
                 watchdog_event.evidence_sha256 if watchdog_event else None,
                 owner_name, root_pid, progress_sequence, activity_id, phase,
                 termination_evidence, total_processes, active_processes, observation_diagnostic,
                 initiated_at_utc, completed, uncertainty),
            )
        record = self.termination(job_id)
        assert record is not None
        return record

    def termination(self, job_id: str) -> OperatorJobTerminationRecord | None:
        row = self.conn.execute(
            "SELECT job_id,cause,watchdog_event_sequence,watchdog_event_sha256,owner_name,root_pid,"
            "progress_sequence,activity_id,phase,termination_evidence,total_processes,active_processes,"
            "observation_diagnostic,initiated_at_utc,completed_at_utc,uncertainty "
            "FROM operator_job_termination_records WHERE job_id=?", (job_id,),
        ).fetchone()
        return OperatorJobTerminationRecord(*row) if row is not None else None


__all__ = [
    "OperatorJobTerminationRecord", "OperatorWatchdogEvent", "OperatorWatchdogPolicy",
    "OperatorWatchdogRepository",
]
