"""Narrow, audited release of a claim whose Windows Job owner is proven dead."""
from __future__ import annotations

import hashlib
import json
import sqlite3
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime

from rtb.storage.db import transaction
from rtb.storage.operator_jobs import (
    _CANONICAL_OWNER_ABSENT_DIAGNOSTICS,
    OperatorJobRepository,
)

_AUTHORITY_PROOF_KIND = "windows_job_owner_absent_kill_on_close"
_BOUND_PROOF_KIND = "bound_windows_job_owner_absent_kill_on_close"
_LEGACY_PROOF_KIND = "legacy_windows_job_owner_absent_kill_on_close"


@dataclass(frozen=True, slots=True)
class ProfessionalClaimRelease:
    release_id: str
    attempt_id: str
    operator_job_id: str
    actor: str
    released_at_utc: str
    proof_kind: str
    claim_sha256: str


def _canonical_timestamp(value: str | None, name: str) -> tuple[str, datetime, int]:
    if not isinstance(value, str) or not value.endswith("Z"):
        raise ValueError(f"{name} must be canonical UTC")
    try:
        parsed = datetime.fromisoformat(value[:-1] + "+00:00")
    except ValueError as exc:
        raise ValueError(f"{name} must be canonical UTC") from exc
    if parsed.tzinfo != UTC or parsed.isoformat().replace("+00:00", "Z") != value:
        raise ValueError(f"{name} must be canonical UTC")
    return value, parsed, len(value[:-1].partition(".")[2])


def _at_precision(value: datetime, precision: int) -> datetime:
    unit = 10 ** (6 - precision)
    return value.replace(microsecond=value.microsecond // unit * unit)


def _is_strict_lifecycle(*timestamps: tuple[datetime, int]) -> bool:
    precision = min(precision for _, precision in timestamps)
    normalized = tuple(_at_precision(value, precision) for value, _ in timestamps)
    return all(
        earlier <= later
        for earlier, later in zip(normalized[:-1], normalized[1:], strict=True)
    )


def _drive_arguments(arguments_json: str, candidate: str) -> None:
    try:
        arguments = tuple(json.loads(arguments_json))
    except (TypeError, ValueError) as exc:
        raise ValueError("operator job arguments are malformed") from exc
    if len(arguments) < 5 or arguments[1:3] != ("-m", "rtb.orchestrator"):
        raise ValueError("operator job has no canonical drive arguments")
    if arguments.count("--candidate-id") != 1:
        raise ValueError("operator job has ambiguous candidate arguments")
    index = arguments.index("--candidate-id")
    if index + 1 >= len(arguments) or arguments[index + 1] != candidate:
        raise ValueError("operator job candidate arguments do not match")


def _authority(conn: sqlite3.Connection, job_id: str) -> sqlite3.Row | None:
    return conn.execute(
        "SELECT authority_id,operator_job_id,owner_name,proof_kind,source,proof_json,"
        "proof_sha256,observed_at_utc FROM operator_job_tree_end_authorities "
        "WHERE operator_job_id=?",
        (job_id,),
    ).fetchone()


def release_execution_claim_for_proven_dead_operator_job(
    conn: sqlite3.Connection, *, attempt_id: str, operator_job_id: str, actor: str,
    idempotency_key: str, owner_exists: Callable[[str], bool], now_fn: Callable[[], str],
) -> ProfessionalClaimRelease:
    """Release one claim only after an immutable tree-end authority matches it."""
    if not all(isinstance(value, str) and value.strip() for value in (
        attempt_id, operator_job_id, actor, idempotency_key,
    )):
        raise ValueError("attempt, operator job, actor, and idempotency key are required")
    with transaction(conn):
        replay = conn.execute(
            "SELECT release_id,attempt_id,operator_job_id,actor,released_at_utc,proof_kind,"
            "claim_sha256,authority_id FROM professional_claim_releases WHERE idempotency_key=?",
            (idempotency_key,),
        ).fetchone()
        if replay is not None:
            if tuple(replay[1:4]) != (attempt_id, operator_job_id, actor):
                raise ValueError("idempotency key conflicts with existing release material")
            authority = _authority(conn, operator_job_id)
            if authority is None or authority[0] != replay[7]:
                raise ValueError(
                    "idempotency replay authority differs from stored release material"
                )
            return ProfessionalClaimRelease(*replay[:7])

        attempt = conn.execute(
            "SELECT candidate_id,state,execution_claim_token,execution_claimed_at_utc,"
            "dispatched_at_utc,outcome_json,receipt_json,verdict,committed_at_utc "
            "FROM professional_stage_attempts "
            "WHERE attempt_id=?", (attempt_id,),
        ).fetchone()
        if attempt is None:
            raise ValueError("attempt is absent")
        (
            candidate_id, state, claim, claimed_at, dispatched_at, outcome, receipt,
            verdict, committed,
        ) = attempt
        if state != "DISPATCHED" or claim is None or claimed_at is None:
            raise ValueError("attempt is unclaimed or committed")
        if any(value is not None for value in (outcome, receipt, verdict, committed)):
            raise ValueError("attempt carries committed evidence")
        claimed_at, claim_time, claim_precision = _canonical_timestamp(
            claimed_at, "claim timestamp"
        )
        _dispatched_at, dispatched_time, dispatched_precision = _canonical_timestamp(
            dispatched_at, "attempt dispatch timestamp"
        )
        claim_sha256 = hashlib.sha256(claim.encode()).hexdigest()
        candidate_row = conn.execute(
            "SELECT c.candidate_id,ca.campaign_id FROM candidates c JOIN campaigns ca "
            "ON ca.id=c.campaign_id WHERE c.id=?",
            (candidate_id,),
        ).fetchone()
        if candidate_row is None:
            raise ValueError("attempt candidate is absent")
        candidate, campaign = map(str, candidate_row)
        job = conn.execute(
            "SELECT kind,action,state,candidate_public_id,campaign_public_id,owner_kind,"
            "owner_name,arguments_json,process_started_at_utc,finished_at_utc,error "
            "FROM operator_jobs WHERE id=?",
            (operator_job_id,),
        ).fetchone()
        if job is None:
            raise ValueError("operator job is absent")
        (
            kind, action, job_state, job_candidate, job_campaign, owner_kind, owner_name,
            arguments_json, started, finished, error,
        ) = job
        if (kind != "drive" or action not in {"drive", "drive_recovery"} or job_state != "lost"
                or owner_kind != "windows-job" or not owner_name):
            raise ValueError("operator job must be a terminal lost owned drive")
        if job_candidate != candidate or job_campaign != campaign:
            raise ValueError("attempt campaign/candidate does not match operator job")
        _drive_arguments(arguments_json, candidate)
        _started, start_time, start_precision = _canonical_timestamp(
            started, "job start timestamp"
        )
        _finished, finish_time, finish_precision = _canonical_timestamp(
            finished, "job finish timestamp"
        )
        released_at, release_time, release_precision = _canonical_timestamp(
            now_fn(), "release timestamp"
        )
        if not _is_strict_lifecycle(
            (start_time, start_precision),
            (dispatched_time, dispatched_precision),
            (claim_time, claim_precision),
            (finish_time, finish_precision),
            (release_time, release_precision),
        ):
            raise ValueError(
                "attempt/job/release timestamps are outside the strict lifecycle interval"
            )

        binding = conn.execute(
            "SELECT operator_job_id,owner_name,claim_sha256,claimed_at_utc FROM "
            "professional_execution_claim_bindings WHERE attempt_id=? AND claim_sha256=?",
            (attempt_id, claim_sha256),
        ).fetchone()
        epoch = conn.execute(
            "SELECT attribution_kind,claimed_at_utc FROM professional_execution_claim_epochs "
            "WHERE attempt_id=? AND claim_sha256=?",
            (attempt_id, claim_sha256),
        ).fetchone()
        if epoch is not None:
            attribution_kind, epoch_claimed_at = epoch
            if epoch_claimed_at != claimed_at:
                raise ValueError("immutable claim epoch differs from release material")
            if attribution_kind == "direct_cli":
                raise ValueError(
                    "post-061 direct CLI claim is reboot-offline-only; "
                    "MCP/job-based release is refused"
                )
            if attribution_kind != "operator_job":
                raise ValueError("immutable claim epoch has unsupported attribution")
            if binding is None or tuple(binding) != (
                operator_job_id, owner_name, claim_sha256, claimed_at,
            ):
                raise ValueError("operator-job claim epoch lacks its exact immutable binding")
            proof_kind = _BOUND_PROOF_KIND
        else:
            if binding is not None:
                raise ValueError("legacy claim has an unexpected immutable binding")
            proof_kind = _LEGACY_PROOF_KIND

        controlled_record = conn.execute(
            "SELECT 1 FROM operator_job_termination_records WHERE job_id=? "
            "AND cause IN ('watchdog','absolute_deadline') "
            "AND termination_evidence='invoked_affected' AND uncertainty='none' "
            "AND active_processes=0 AND owner_name=?",
            (operator_job_id, owner_name),
        ).fetchone() is not None
        controlled = conn.execute(
            "SELECT 1 FROM operator_job_termination_records WHERE job_id=? "
            "AND cause IN ('watchdog','absolute_deadline') "
            "AND termination_evidence='invoked_affected' AND uncertainty='none' "
            "AND active_processes=0 AND owner_name=? AND activity_id=?",
            (operator_job_id, owner_name, f"{attempt_id}:mt5"),
        ).fetchone() is not None
        if controlled_record and not controlled:
            raise ValueError("controlled release requires the exact termination activity")
        if controlled and (
            epoch is None
            or binding is None
            or tuple(binding) != (operator_job_id, owner_name, claim_sha256, claimed_at)
        ):
            raise ValueError("controlled release requires exact immutable claim/job/owner binding")
        authority = _authority(conn, operator_job_id)
        if authority is None:
            if owner_exists(owner_name):
                raise ValueError("operator Job owner is still active")
            if controlled:
                if epoch is None:
                    raise ValueError("controlled release requires exact immutable claim binding")
                OperatorJobRepository(conn).record_controlled_termination_tree_end_authority(
                    operator_job_id
                )
            elif error in _CANONICAL_OWNER_ABSENT_DIAGNOSTICS:
                OperatorJobRepository(conn).record_legacy_tree_end_authority(operator_job_id)
            else:
                raise ValueError("lost job lacks fresh canonical owner-absence tree-end proof")
            authority = _authority(conn, operator_job_id)
        if authority is None:
            raise ValueError("tree-end authority was not recorded")
        (
            authority_id, authority_job, authority_owner, authority_kind, _source, proof,
            proof_sha256, _observed,
        ) = authority
        if (authority_job, authority_owner, authority_kind) != (
            operator_job_id, owner_name, _AUTHORITY_PROOF_KIND,
        ):
            raise ValueError("immutable tree-end authority differs from job ownership")
        if hashlib.sha256(proof.encode()).hexdigest() != proof_sha256:
            raise ValueError("immutable tree-end authority hash differs")
        # Authority is historical evidence; fresh owner absence remains required for release.
        if owner_exists(owner_name):
            raise ValueError("operator Job owner is still active")
        release_id = hashlib.sha256(
            (attempt_id + operator_job_id + idempotency_key + claim).encode()
        ).hexdigest()
        conn.execute(
            "INSERT INTO professional_claim_releases "
            "(release_id,attempt_id,operator_job_id,authority_id,actor,idempotency_key,claim_token,"
            "claim_sha256,proof_kind,proof_json,proof_sha256,owner_name,claimed_at_utc,"
            "released_at_utc) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (release_id, attempt_id, operator_job_id, authority_id, actor, idempotency_key, claim,
             claim_sha256, proof_kind, proof, proof_sha256, owner_name, claimed_at, released_at),
        )
        cursor = conn.execute(
            "UPDATE professional_stage_attempts SET execution_claim_token=NULL,"
            "execution_claimed_at_utc=NULL "
            "WHERE attempt_id=? AND execution_claim_token=? AND state='DISPATCHED'",
            (attempt_id, claim),
        )
        if cursor.rowcount != 1:
            raise ValueError("claim changed before audited release")
        return ProfessionalClaimRelease(
            release_id, attempt_id, operator_job_id, actor, released_at, proof_kind, claim_sha256,
        )


__all__ = ["ProfessionalClaimRelease", "release_execution_claim_for_proven_dead_operator_job"]
