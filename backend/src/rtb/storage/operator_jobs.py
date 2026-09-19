"""Typed persistence for additive operator subprocess jobs."""

from __future__ import annotations

import hashlib
import json
import sqlite3
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path
from uuid import uuid4

from rtb.operator_jobs.mutex import database_identity
from rtb.operator_jobs.notifications import (
    NOTIFIABLE_TERMINAL_JOB_STATES,
    database_notification_emitter,
)
from rtb.storage.db import transaction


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


@dataclass(frozen=True, slots=True)
class OperatorJobProgress:
    job_id: str
    sequence: int
    activity_id: str
    phase: str
    completed_units: int
    total_units: int | None
    unit: str
    recorded_at_utc: str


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


class TreeEndAuthoritySource(StrEnum):
    RECONCILE = "reconcile"
    RESTART_RECONCILE = "restart_reconcile"


_OWNER_ABSENT_DIAGNOSTICS = {
    TreeEndAuthoritySource.RECONCILE: "persisted owner is absent; kill-on-close ended its tree",
    TreeEndAuthoritySource.RESTART_RECONCILE: (
        "persisted owner is absent after restart; kill-on-close ended its tree"
    ),
}
_CANONICAL_OWNER_ABSENT_DIAGNOSTICS = frozenset(_OWNER_ABSENT_DIAGNOSTICS.values())


def _owner_absent_diagnostic(source: TreeEndAuthoritySource) -> str:
    if not isinstance(source, TreeEndAuthoritySource):
        raise ValueError("unsupported tree-end authority source")
    return _OWNER_ABSENT_DIAGNOSTICS[source]


def _is_known_mission_authentication_refusal(
    conn: sqlite3.Connection, job_id: str,
) -> bool:
    """Identify the one pre-dispatch refusal that may safely be retried.

    It is a stable predecessor predicate: later work belongs to a successor,
    never retroactively changes this edge. Every other refused drive remains
    unrecoverable.
    """
    return conn.execute(
        "SELECT 1 FROM operator_jobs p "
        "JOIN unattended_mission_drive_continuations n "
        "ON n.continuation_operator_job_id=p.id "
        "JOIN unattended_mission_drive_bindings d ON d.mission_id=n.mission_id "
        "AND d.candidate_id=n.candidate_id AND d.operator_job_id=n.predecessor_operator_job_id "
        "JOIN unattended_mission_campaign_bindings b ON b.mission_id=n.mission_id "
        "WHERE p.id=? AND p.kind='drive' AND p.state='refused' AND p.exit_code=5 "
        "AND p.owner_kind='windows-job' AND p.owner_name IS NOT NULL "
        "AND n.campaign_id=b.campaign_id AND n.candidate_id=d.candidate_id "
        "AND p.candidate_public_id=(SELECT candidate_id FROM candidates WHERE id=n.candidate_id) "
        "AND p.campaign_public_id=(SELECT campaign_id FROM campaigns WHERE id=n.campaign_id) "
        "AND json_valid(p.stdout) AND json_extract(p.stdout,'$.kind')='REFUSED' "
        "AND json_extract(p.stdout,'$.exit_code')=5 "
        "AND json_extract(p.stdout,'$.failure')="
        "'mission/job/candidate/campaign binding is not authenticated' "
        "AND json_extract(p.stdout,'$.candidate_id')=(SELECT candidate_id FROM candidates "
        "WHERE id=n.candidate_id) "
        "AND json_extract(p.stdout,'$.campaign_id')=(SELECT campaign_id FROM campaigns "
        "WHERE id=n.campaign_id) "
        "AND json_type(p.stdout,'$.attempts')='null' "
        "AND json_type(p.stdout,'$.oos_backtest_id')='null' "
        "AND json_type(p.stdout,'$.final_state')='null' "
        "AND json_type(p.stdout,'$.stopped_at')='null' "
        "AND NOT EXISTS(SELECT 1 FROM professional_execution_claim_bindings e "
        "WHERE e.operator_job_id=p.id) "
        "AND NOT EXISTS(SELECT 1 FROM operator_job_oos_bindings o WHERE o.operator_job_id=p.id)",
        (job_id,),
    ).fetchone() is not None


def _is_pre_dispatch_mission_authentication_refusal(
    conn: sqlite3.Connection, job_id: str,
) -> bool:
    """Require the stricter no-attempt evidence condition only before recovery."""
    return _is_known_mission_authentication_refusal(conn, job_id) and conn.execute(
        "SELECT 1 FROM unattended_mission_drive_continuations n WHERE "
        "n.continuation_operator_job_id=? AND NOT EXISTS("
        "SELECT 1 FROM professional_stage_attempts a WHERE a.candidate_id=n.candidate_id)",
        (job_id,),
    ).fetchone() is not None


def is_canonical_drive_recovery_lineage_member(
    conn: sqlite3.Connection, job_id: str,
) -> bool:
    """Whether ``job_id`` is a currently canonical drive-recovery lineage member.

    A member need not be the chain terminal: a staged claim remains bound to the
    exact failed job that owned it even if a later recovery was appended. Every
    traversed edge is nevertheless revalidated from current rows.
    """
    rows = conn.execute(
        "WITH RECURSIVE lineage(root_job_id,predecessor_job_id,successor_job_id,ordinal,"
        "replacement_idempotency_key) AS ("
        "SELECT root_job_id,predecessor_job_id,successor_job_id,ordinal,"
        "replacement_idempotency_key FROM drive_recoveries WHERE successor_job_id=? "
        "UNION ALL SELECT recovery.root_job_id,recovery.predecessor_job_id,"
        "recovery.successor_job_id,recovery.ordinal,recovery.replacement_idempotency_key "
        "FROM drive_recoveries AS recovery "
        "JOIN lineage ON recovery.successor_job_id=lineage.predecessor_job_id"
        ") SELECT root_job_id,predecessor_job_id,successor_job_id,ordinal,"
        "replacement_idempotency_key FROM lineage ORDER BY ordinal",
        (job_id,),
    ).fetchall()
    if not rows:
        return False
    root = str(rows[0][0])
    if (
        rows[0][1] != root or int(rows[0][3]) != 1 or rows[-1][2] != job_id
        or any(
            row[0] != root or int(row[3]) != index
            or (index > 1 and rows[index - 2][2] != row[1])
            for index, row in enumerate(rows, start=1)
        )
    ):
        return False
    if conn.execute(
        "SELECT kind,action FROM operator_jobs WHERE id=?", (root,)
    ).fetchone() != ("drive", "drive") or conn.execute(
        "SELECT 1 FROM drive_recoveries WHERE successor_job_id=?", (root,)
    ).fetchone() is not None:
        return False
    def edge_is_valid(row: tuple[object, ...]) -> bool:
        predecessor_id = str(row[1])
        refused = conn.execute(
            "SELECT state FROM operator_jobs WHERE id=?", (predecessor_id,)
        ).fetchone() == ("refused",)
        predecessor_authorized = (
            _is_known_mission_authentication_refusal(conn, predecessor_id)
            if refused else conn.execute(
                "SELECT 1 FROM operator_jobs predecessor WHERE predecessor.id=? "
                "AND predecessor.kind='drive' AND predecessor.owner_kind='windows-job' "
                "AND predecessor.owner_name IS NOT NULL AND (predecessor.state='failed' "
                "OR (predecessor.state='lost' AND EXISTS("
                "SELECT 1 FROM operator_job_termination_records t "
                "JOIN operator_job_tree_end_authorities a ON a.operator_job_id=t.job_id "
                "JOIN professional_claim_releases r ON r.operator_job_id=t.job_id "
                "AND t.activity_id=r.attempt_id || ':mt5' "
                "WHERE t.job_id=predecessor.id AND t.cause IN ('watchdog','absolute_deadline') "
                "AND t.termination_evidence='invoked_affected' AND t.uncertainty='none' "
                "AND t.active_processes=0)))",
                (predecessor_id,),
            ).fetchone() is not None
        )
        if not predecessor_authorized:
            return False
        return conn.execute(
            "SELECT 1 FROM operator_jobs predecessor JOIN operator_jobs successor "
            "ON successor.id=? WHERE predecessor.id=? AND successor.kind='drive' "
            "AND successor.action='drive_recovery' "
            "AND successor.candidate_public_id=predecessor.candidate_public_id "
            "AND successor.campaign_public_id IS predecessor.campaign_public_id "
            "AND successor.terminal_id IS predecessor.terminal_id "
            "AND successor.arguments_json=predecessor.arguments_json "
            "AND successor.intent_sha256 IS predecessor.intent_sha256 "
            "AND successor.deadline_at_utc IS predecessor.deadline_at_utc "
            "AND successor.idempotency_key=?",
            (row[2], predecessor_id, row[4]),
        ).fetchone() is not None

    return all(edge_is_valid(row) for row in rows)


class OperatorJobRepository:
    def __init__(
        self,
        conn: sqlite3.Connection,
        *,
        terminal_notification_emitter: Callable[[OperatorJob], None] | None = None,
    ) -> None:
        self.conn = conn
        if terminal_notification_emitter is None:
            row = conn.execute("PRAGMA database_list").fetchone()
            terminal_notification_emitter = (
                database_notification_emitter(Path(str(row[2])))
                if row and row[2] else (lambda _job: None)
            )
        self._terminal_notification_emitter = terminal_notification_emitter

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
        _commit: bool = True,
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
        if _commit:
            self.conn.commit()
        return self.get(job_id)

    def recover_failed_drive(
        self, job_id: str, *, owner_absent: bool
    ) -> tuple[OperatorJob, dict[str, str | int], bool]:
        """Append one deterministic replacement for a proven-dead failed drive."""
        with transaction(self.conn):
            return self._recover_failed_drive_in_transaction(job_id, owner_absent=owner_absent)

    def _recover_failed_drive_in_transaction(
        self, job_id: str, *, owner_absent: bool
    ) -> tuple[OperatorJob, dict[str, str | int], bool]:
        """Recovery primitive for a caller that already owns the write transaction.

        The generic public method retains its transaction boundary; coordinated
        mission recovery composes this variant with its authority receipts.
        """
        if not self.conn.in_transaction:
            raise RuntimeError("drive recovery transaction authority is required")
        predecessor = self.get(job_id)
        controlled_lost = self.conn.execute(
            "SELECT 1 FROM operator_job_termination_records t "
            "JOIN operator_job_tree_end_authorities a ON a.operator_job_id=t.job_id "
            "JOIN professional_claim_releases r ON r.operator_job_id=t.job_id "
            "AND t.activity_id=r.attempt_id || ':mt5' "
            "WHERE t.job_id=? AND t.cause IN ('watchdog','absolute_deadline') "
            "AND t.termination_evidence='invoked_affected' AND t.uncertainty='none' "
            "AND t.active_processes=0",
            (job_id,),
        ).fetchone() is not None
        recoverable_states = {"failed", "lost"} if controlled_lost else {"failed"}
        recoverable_refusal = _is_pre_dispatch_mission_authentication_refusal(
            self.conn, predecessor.id
        )
        if (
            predecessor.kind != "drive"
            or (predecessor.state not in recoverable_states and not recoverable_refusal)
            or predecessor.owner_kind != "windows-job" or not predecessor.owner_name
            or predecessor.deadline_at_utc is None
            or predecessor.campaign_public_id is None or predecessor.terminal_id is None
            or predecessor.intent_sha256 is None
        ):
            raise ValueError("drive has no recoverable durable authority")
        if not owner_absent:
            raise ValueError("failed drive owner is still active or cannot be authenticated")
        existing = self.conn.execute(
            "SELECT root_job_id,successor_job_id,ordinal FROM drive_recoveries "
            "WHERE predecessor_job_id=?", (predecessor.id,)
        ).fetchone()
        if existing is not None:
            successor = self.get(str(existing[1]))
            return successor, {
                "root_job_id": str(existing[0]), "predecessor_job_id": predecessor.id,
                "successor_job_id": successor.id, "ordinal": int(existing[2]),
            }, False
        if _utc(predecessor.deadline_at_utc) <= _utc(_now()):
            raise ValueError("failed drive campaign runtime deadline has elapsed")
        active = self.active_drive(
            terminal_id=str(predecessor.terminal_id),
            campaign_public_id=str(predecessor.campaign_public_id),
            candidate_public_id=predecessor.candidate_public_id,
        )
        if active is not None:
            raise ValueError("an active execution still owns the failed drive scope")
        parent = self.conn.execute(
            "SELECT root_job_id,ordinal FROM drive_recoveries WHERE successor_job_id=?",
            (predecessor.id,),
        ).fetchone()
        root_job_id = predecessor.id if parent is None else str(parent[0])
        ordinal = 1 if parent is None else int(parent[1]) + 1
        recovery_payload = json.dumps(
            {"ordinal": ordinal, "predecessor_job_id": predecessor.id,
             "root_job_id": root_job_id}, sort_keys=True, separators=(",", ":"),
        )
        replacement_key = "drive-recovery-" + hashlib.sha256(
            recovery_payload.encode("utf-8")
        ).hexdigest()
        successor = self.create(
            kind="drive", candidate_public_id=predecessor.candidate_public_id,
            campaign_public_id=predecessor.campaign_public_id,
            terminal_id=predecessor.terminal_id, arguments=predecessor.arguments,
            action="drive_recovery", intent_sha256=predecessor.intent_sha256,
            idempotency_key=replacement_key, deadline_at_utc=predecessor.deadline_at_utc,
            _commit=False,
        )
        self.conn.execute(
            "INSERT INTO drive_recoveries "
            "(root_job_id,predecessor_job_id,successor_job_id,ordinal,"
            "replacement_idempotency_key,created_at_utc) VALUES (?,?,?,?,?,?)",
            (root_job_id, predecessor.id, successor.id, ordinal, replacement_key, _now()),
        )
        return successor, {
            "root_job_id": root_job_id, "predecessor_job_id": predecessor.id,
            "successor_job_id": successor.id, "ordinal": ordinal,
        }, True

    def recovery_for(self, job_id: str) -> dict[str, str | int] | None:
        row = self.conn.execute(
            "SELECT root_job_id,predecessor_job_id,successor_job_id,ordinal "
            "FROM drive_recoveries WHERE predecessor_job_id=? OR successor_job_id=?",
            (job_id, job_id),
        ).fetchone()
        if row is None:
            return None
        return {
            "root_job_id": str(row[0]), "predecessor_job_id": str(row[1]),
            "successor_job_id": str(row[2]), "ordinal": int(row[3]),
        }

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

    def has_owner_handoff(self, job_id: str) -> bool:
        """Whether a detached owner durably accepted queued-job authority."""
        return self.conn.execute(
            "SELECT 1 FROM operator_job_owner_handoffs WHERE operator_job_id=?", (job_id,)
        ).fetchone() is not None

    def acknowledge_owner_handoff(self, job_id: str, token: str) -> bool:
        """Append owner authority only while the job remains queued.

        This short transaction ends before any Windows Job or child payload is created.
        """
        if not isinstance(token, str) or len(token) != 64 or any(
            character not in "0123456789abcdef" for character in token
        ):
            return False
        acknowledged_at = _now()
        digest = hashlib.sha256(token.encode()).hexdigest()
        with transaction(self.conn):
            cursor = self.conn.execute(
                "INSERT INTO operator_job_owner_handoffs "
                "(operator_job_id,token_sha256,acknowledged_at_utc) "
                "SELECT id,?,? FROM operator_jobs WHERE id=? AND state='queued'",
                (digest, acknowledged_at, job_id),
            )
            if cursor.rowcount != 1:
                return False
        return True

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
        self.emit_terminal_notification(job_id)

    def emit_terminal_notification(self, job_id: str) -> None:
        """Best-effort projection for an already-committed terminal transition."""
        try:
            job = self.get(job_id)
            if job.state not in NOTIFIABLE_TERMINAL_JOB_STATES:
                return
            self._terminal_notification_emitter(job)
        except Exception:
            # The committed job row is the authority. A notice is a secondary
            # durable projection and can never roll back or corrupt terminality.
            pass

    def mark_lost(self, job_id: str, *, error: str) -> None:
        self.finish(job_id, state="lost", exit_code=None, stdout="", stderr="", error=error)

    @staticmethod
    def _tree_end_proof(job: OperatorJob, diagnostic: str) -> tuple[str, str, str]:
        proof = json.dumps(
            {"diagnostic": diagnostic, "operator_job_id": job.id, "owner_name": job.owner_name},
            sort_keys=True, separators=(",", ":"),
        )
        digest = hashlib.sha256(proof.encode()).hexdigest()
        authority_id = hashlib.sha256(
            f"{job.id}\0{job.owner_name}\0{digest}".encode()
        ).hexdigest()
        return authority_id, proof, digest

    def _insert_tree_end_authority(
        self, job: OperatorJob, *, source: str, diagnostic: str, observed_at: str,
    ) -> None:
        authority_id, proof, digest = self._tree_end_proof(job, diagnostic)
        self.conn.execute(
            "INSERT INTO operator_job_tree_end_authorities "
            "(authority_id,operator_job_id,owner_name,proof_kind,source,proof_json,"
            "proof_sha256,observed_at_utc) VALUES "
            "(?,?,?,'windows_job_owner_absent_kill_on_close',?,?,?,?)",
            (authority_id, job.id, job.owner_name, source, proof, digest, observed_at),
        )

    def record_controlled_termination_tree_end_authority(self, job_id: str) -> None:
        """Append owner-absence authority for a sealed, conclusive controlled termination only."""
        with transaction(self.conn):
            job = self.get(job_id)
            record = self.conn.execute(
                "SELECT 1 FROM operator_job_termination_records WHERE job_id=? "
                "AND cause IN ('watchdog','absolute_deadline') "
                "AND termination_evidence='invoked_affected' AND uncertainty='none' "
                "AND active_processes=0 AND owner_name=?",
                (job_id, job.owner_name),
            ).fetchone()
            if (
                job.state != "lost" or job.kind != "drive" or job.owner_kind != "windows-job"
                or not job.owner_name or record is None
            ):
                raise RuntimeError(
                    "controlled tree-end authority requires conclusive lost drive evidence"
                )
            self._insert_tree_end_authority(
                job,
                source="legacy_release",
                diagnostic="controlled termination owner absent; kill-on-close ended its tree",
                observed_at=_now(),
            )

    def record_legacy_tree_end_authority(self, job_id: str) -> None:
        """Append legacy proof only for an already-persisted canonical diagnostic."""
        with transaction(self.conn):
            job = self.get(job_id)
            if (
                job.state != "lost" or job.kind != "drive" or job.owner_kind != "windows-job"
                or not job.owner_name or job.error not in _CANONICAL_OWNER_ABSENT_DIAGNOSTICS
            ):
                raise RuntimeError(
                    "legacy tree-end authority requires canonical lost drive evidence"
                )
            self._insert_tree_end_authority(
                job, source="legacy_release", diagnostic=job.error, observed_at=_now()
            )

    def mark_lost_with_tree_end_authority(
        self, job_id: str, *, source: TreeEndAuthoritySource,
    ) -> None:
        """Atomically record source-defined absence proof and terminal loss."""
        diagnostic = _owner_absent_diagnostic(source)
        with transaction(self.conn):
            job = self.get(job_id)
            if (
                job.state not in {"queued", "running"} or job.kind != "drive"
                or job.owner_kind != "windows-job" or not job.owner_name
            ):
                raise RuntimeError("tree-end authority requires an active owned drive job")
            observed_at = _now()
            self._insert_tree_end_authority(
                job, source=source.value, diagnostic=diagnostic, observed_at=observed_at
            )
            cursor = self.conn.execute(
                "UPDATE operator_jobs SET state='lost',exit_code=NULL,stdout='',stderr='',error=?,"
                "finished_at_utc=? WHERE id=? AND state IN ('queued','running')",
                (diagnostic, observed_at, job_id),
            )
            if cursor.rowcount != 1:
                raise RuntimeError(f"operator job {job_id!r} is no longer active")
        self.emit_terminal_notification(job_id)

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


_PROGRESS_PHASES = frozenset({"MT5_EXECUTION", "INDEPENDENT_TICK_EVIDENCE", "COMPLETE"})


class OperatorJobProgressRepository:
    """Append authenticated units of completed work for one owned job."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self.conn = conn

    def append(
        self,
        job_id: str,
        *,
        activity_id: str,
        phase: str,
        completed_units: int,
        total_units: int | None,
        unit: str,
        at_utc: str | None = None,
    ) -> OperatorJobProgress:
        if phase not in _PROGRESS_PHASES:
            raise ValueError(f"unsupported operator job progress phase: {phase}")
        if not activity_id:
            raise ValueError("operator job progress activity is required")
        if completed_units < 0 or (
            total_units is not None
            and (total_units < 0 or completed_units > total_units)
        ):
            raise ValueError("operator job progress units are invalid")
        if not unit:
            raise ValueError("operator job progress unit is required")
        instant = at_utc or _now()
        _utc(instant)
        with transaction(self.conn):
            row = self.conn.execute(
                "SELECT COALESCE(MAX(sequence),0)+1 FROM operator_job_progress "
                "WHERE job_id=?",
                (job_id,),
            ).fetchone()
            sequence = int(row[0])
            self.conn.execute(
                "INSERT INTO operator_job_progress "
                "(job_id,sequence,activity_id,phase,completed_units,total_units,unit,"
                "recorded_at_utc) VALUES (?,?,?,?,?,?,?,?)",
                (
                    job_id,
                    sequence,
                    activity_id,
                    phase,
                    completed_units,
                    total_units,
                    unit,
                    instant,
                ),
            )
        return self.latest(job_id)  # type: ignore[return-value]

    def latest(self, job_id: str) -> OperatorJobProgress | None:
        row = self.conn.execute(
            "SELECT job_id,sequence,activity_id,phase,completed_units,total_units,unit,"
            "recorded_at_utc FROM operator_job_progress WHERE job_id=? "
            "ORDER BY sequence DESC LIMIT 1",
            (job_id,),
        ).fetchone()
        return OperatorJobProgress(*row) if row is not None else None

    def history(self, job_id: str) -> tuple[OperatorJobProgress, ...]:
        rows = self.conn.execute(
            "SELECT job_id,sequence,activity_id,phase,completed_units,total_units,unit,"
            "recorded_at_utc FROM operator_job_progress WHERE job_id=? ORDER BY sequence",
            (job_id,),
        ).fetchall()
        return tuple(OperatorJobProgress(*row) for row in rows)


__all__ = [
    "OperatorJob",
    "OperatorJobProgress",
    "OperatorJobProgressRepository",
    "OperatorJobRepository",
    "TreeEndAuthoritySource",
    "is_canonical_drive_recovery_lineage_member",
]
