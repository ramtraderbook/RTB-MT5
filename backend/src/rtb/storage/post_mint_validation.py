"""Independent one-use Model1 smoke permission, never native validation proof.

U2 must derive SubjectSnapshot from trusted native publication/session facts. This
module checks shape and stored subject chains; it cannot authenticate file bytes.
U3 must re-resolve those facts and reserve before claiming or running anything.
Only CREATED is new dispatch authority; REPLAYED is an observation of spent use.
There is deliberately no refund, reset, renewal, release or caller run identity.
Claim links correlate trusted program callbacks only; even CREATED is not new
execution authority. Full current-subject re-resolution remains the consumer's
responsibility both before reservation and before delegating the native claim.
"""
from __future__ import annotations

import hashlib
import json
import math
import re
import sqlite3
from dataclasses import asdict, dataclass
from datetime import UTC, date, datetime, timedelta
from enum import StrEnum
from uuid import uuid4

from rtb.storage.db import transaction
from rtb.storage.schema import mission_write_authority


def _text(value: str) -> None:
    if (type(value) is not str or not value or value != value.strip()
            or len(value) > 256 or any(ord(c) < 32 for c in value)
            or "/" in value or "\\" in value):
        raise ValueError("nonempty bounded text without paths is required")


def _sha(value: str) -> None:
    if type(value) is not str or re.fullmatch(r"[0-9a-f]{64}", value) is None:
        raise ValueError("lowercase SHA256 is required")


def _positive_int(value: int, maximum: int | None = None) -> None:
    if type(value) is not int or value <= 0 or (maximum is not None and value > maximum):
        raise ValueError("positive bounded integer is required")


def _seconds(value: float, maximum: float | None = None) -> None:
    try:
        valid = (type(value) in (int, float) and value > 0
                 and (maximum is None or value <= maximum) and math.isfinite(value))
    except OverflowError:
        valid = False
    if not valid:
        raise ValueError("finite positive bounded seconds are required")


def _utc(value: datetime) -> datetime:
    if (type(value) is not datetime or value.tzinfo is None
            or value.utcoffset() != timedelta(0) or value.fold):
        raise ValueError("explicit unambiguous UTC datetime is required")
    return value.astimezone(UTC)


def _stamp(value: datetime) -> str:
    return _utc(value).isoformat().replace("+00:00", "Z")


def _parse(value: str) -> datetime:
    return _utc(datetime.fromisoformat(value.replace("Z", "+00:00")))


def _canonical(value: dict) -> str:
    # Reject key coercion and non-JSON objects, not just NaN/Infinity.
    def check(item):
        if type(item) is dict:
            if any(type(key) is not str for key in item):
                raise ValueError("JSON object keys must be strings")
            for child in item.values():
                check(child)
        elif type(item) is list:
            for child in item:
                check(child)
        elif type(item) is str:
            if "/" in item or "\\" in item:
                raise ValueError("caller paths are not execution intent")
        elif item is not None and type(item) not in (int, float, bool):
            raise ValueError("strict JSON values are required")
    if type(value) is not dict:
        raise ValueError("JSON object is required")
    check(value)
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)


@dataclass(frozen=True)
class SubjectSnapshot:
    """Frozen native subject pins, not caller-provided evidence of validity."""

    version_id: str
    provenance_sha256: str
    mission_id: str
    campaign_row_id: int
    campaign_id: str
    design_id: str
    candidate_row_id: int
    candidate_id: str
    profile_id: int
    profile_sha256: str
    from_date: str
    to_date: str
    smoke_minimum: int
    authored_source_sha256: str
    instrumented_source_sha256: str
    ex5_sha256: str
    compile_receipt_sha256: str
    kernel_sha256: str
    generation_attempt_id: str | None = None

    def __post_init__(self) -> None:
        for name in ("version_id", "mission_id", "campaign_id", "design_id", "candidate_id"):
            _text(getattr(self, name))
        for name in ("provenance_sha256", "profile_sha256", "authored_source_sha256",
                     "instrumented_source_sha256", "ex5_sha256", "compile_receipt_sha256",
                     "kernel_sha256"):
            _sha(getattr(self, name))
        for name in ("campaign_row_id", "candidate_row_id", "profile_id", "smoke_minimum"):
            _positive_int(getattr(self, name))
        for value in (self.from_date, self.to_date):
            if (type(value) is not str or re.fullmatch(r"\d{4}-\d{2}-\d{2}", value) is None
                    or date.fromisoformat(value).isoformat() != value):
                raise ValueError("ISO date is required")
        if self.from_date > self.to_date:
            raise ValueError("evidence dates must be ordered")
        if self.generation_attempt_id is not None:
            _sha(self.generation_attempt_id)

    @property
    def canonical_json(self) -> str:
        return _canonical(asdict(self))

    @property
    def sha256(self) -> str:
        return hashlib.sha256(self.canonical_json.encode()).hexdigest()


@dataclass(frozen=True)
class ValidationGrant:
    grant_id: str
    actor: str
    idempotency_key: str
    subject: SubjectSnapshot
    issued_at_utc: datetime
    expires_at_utc: datetime
    deadline_utc: datetime
    total_wall_seconds: float
    runtime_seconds: float
    capture_bytes: int


class ReservationState(StrEnum):
    CREATED = "created"
    REPLAYED = "replayed_spent"


@dataclass(frozen=True)
class ValidationReservation:
    reservation_id: str
    grant_id: str
    state: ReservationState
    reserved_at_utc: datetime
    runtime_seconds: float
    capture_bytes: int


class ClaimLinkState(StrEnum):
    CREATED = "created_non_dispatch"
    REPLAYED = "replayed_non_dispatch"


@dataclass(frozen=True)
class ValidationClaimLink:
    """Immutable audit correlation, never permission to execute or re-execute."""

    reservation_id: str
    smoke_receipt_id: str
    run_identity: str
    state: ClaimLinkState

    @property
    def dispatch_authorized(self) -> bool:
        return False


class PostMintValidationRepository:
    """Every write owns BEGIN IMMEDIATE and commits before returning authority."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def _own_transaction(self) -> None:
        # Recheck on each write: callers can change mode after construction.
        # The shared transaction helper relies on Connection.commit(), which
        # is a no-op with autocommit=True, even after explicit BEGIN IMMEDIATE.
        if self._conn.autocommit != sqlite3.LEGACY_TRANSACTION_CONTROL:
            raise ValueError("post-mint writes require LEGACY_TRANSACTION_CONTROL")
        if self._conn.in_transaction:
            raise ValueError("post-mint admission requires its own durable transaction")

    def get(self, grant_id: str) -> ValidationGrant | None:
        _text(grant_id)
        row = self._conn.execute(
            "SELECT grant_id,actor,idempotency_key,subject_json,subject_sha256,"
            "issued_at_utc,expires_at_utc,deadline_utc,total_wall_seconds,runtime_seconds,"
            "capture_bytes FROM post_mint_validation_grants WHERE grant_id=?", (grant_id,),
        ).fetchone()
        if row is None:
            return None
        subject = SubjectSnapshot(**json.loads(row[3]))
        if subject.canonical_json != row[3] or subject.sha256 != row[4]:
            raise ValueError("stored post-mint subject is corrupt")
        return ValidationGrant(row[0], row[1], row[2], subject, _parse(row[5]),
                               _parse(row[6]), _parse(row[7]), row[8], row[9], row[10])

    def issue(
        self, *, subject: SubjectSnapshot, actor: str, idempotency_key: str,
        now_utc: datetime, expires_at_utc: datetime, total_wall_seconds: float,
        runtime_seconds: float, capture_bytes: int,
    ) -> ValidationGrant:
        if type(subject) is not SubjectSnapshot:
            raise ValueError("verified subject snapshot required")
        _text(actor)
        _text(idempotency_key)
        now, expiry = _utc(now_utc), _utc(expires_at_utc)
        _seconds(total_wall_seconds)
        _seconds(runtime_seconds, 3600)
        _positive_int(capture_bytes, 134217728)
        if runtime_seconds > total_wall_seconds:
            raise ValueError("wall budget must cover runtime")
        self._own_transaction()
        with mission_write_authority(self._conn), transaction(self._conn):
            prior = self._conn.execute(
                "SELECT grant_id FROM post_mint_validation_grants WHERE idempotency_key=?",
                (idempotency_key,),
            ).fetchone()
            if prior:
                grant = self.get(prior[0])
                if (grant.actor, grant.subject, grant.expires_at_utc, grant.total_wall_seconds,
                    grant.runtime_seconds, grant.capture_bytes) != (
                    actor, subject, expiry, total_wall_seconds, runtime_seconds, capture_bytes
                ):
                    raise ValueError("idempotency key already pins different authority")
                if now < grant.issued_at_utc:
                    raise ValueError("clock precedes issuance")
                return grant  # Historical readback, including expired/spent authority.
            try:
                deadline = min(expiry, now + timedelta(seconds=total_wall_seconds))
            except OverflowError as error:
                raise ValueError("wall deadline is unrepresentable") from error
            if (deadline - now).total_seconds() < runtime_seconds:
                raise ValueError("expiry leaves insufficient runtime")
            grant_id = "pmv-" + uuid4().hex
            self._conn.execute(
                "INSERT INTO post_mint_validation_grants(grant_id,actor,idempotency_key,"
                "subject_json,subject_sha256,issued_at_utc,expires_at_utc,deadline_utc,"
                "total_wall_seconds,runtime_seconds,capture_bytes) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                (grant_id, actor, idempotency_key, subject.canonical_json, subject.sha256,
                 _stamp(now), _stamp(expiry), _stamp(deadline), float(total_wall_seconds),
                 float(runtime_seconds), capture_bytes),
            )
            return self.get(grant_id)

    def get_claim_link(self, reservation_id: str) -> ValidationClaimLink | None:
        """Read an already committed correlation without granting dispatch."""
        _text(reservation_id)
        row = self._conn.execute(
            "SELECT reservation_id,smoke_receipt_id,run_identity FROM "
            "post_mint_validation_claim_links WHERE reservation_id=?", (reservation_id,),
        ).fetchone()
        if row is None:
            return None
        return ValidationClaimLink(*row, ClaimLinkState.REPLAYED)

    def link_claim(
        self, reservation_id: str, *, smoke_receipt_id: str, actual_run_identity: str,
    ) -> ValidationClaimLink:
        """Commit the actual native callback's claim correlation before SDK work.

        These are trusted PROGRAM callback identities, never MCP input. The
        consumer must hold its newly CREATED reservation, re-resolve all grant
        pins, and require the canonical native sink's created=True result. This
        API cannot infer freshness from clocks or distinguish a replayed native
        callback: its exact replay is audit readback, NOT execution permission.
        On failure capacity remains spent; neither reservation nor claim is reset.
        SQL validates the persisted claimed phase, native body and subject chain.
        """
        _text(reservation_id)
        _text(smoke_receipt_id)
        if (type(actual_run_identity) is not str
                or re.fullmatch(r"[0-9a-f]{32}", actual_run_identity) is None):
            raise ValueError("actual native run identity must be a lowercase UUID token")
        self._own_transaction()
        try:
            with mission_write_authority(self._conn), transaction(self._conn):
                prior = self.get_claim_link(reservation_id)
                if prior is not None:
                    if (prior.smoke_receipt_id, prior.run_identity) != (
                        smoke_receipt_id, actual_run_identity
                    ):
                        raise ValueError("reservation already links a different native claim")
                    return prior
                self._conn.execute(
                    "INSERT INTO post_mint_validation_claim_links "
                    "(reservation_id,smoke_receipt_id,run_identity) VALUES(?,?,?)",
                    (reservation_id, smoke_receipt_id, actual_run_identity),
                )
                return ValidationClaimLink(reservation_id, smoke_receipt_id,
                                           actual_run_identity, ClaimLinkState.CREATED)
        except sqlite3.IntegrityError as error:
            raise ValueError("native claim correlation refused") from error

    def reserve(
        self, grant_id: str, *, current_verified_subject: SubjectSnapshot,
        execution_intent: dict, now_utc: datetime, runtime_seconds: float, capture_bytes: int,
    ) -> ValidationReservation:
        """Consume before any claim; a replay never permits external execution.

        The intent is opaque strict finite JSON, not a verdict or native identity.
        U3 chooses its closed intent schema. Run limits must equal the grant, not
        merely fall below it, preventing ambiguous replay or dependency widening.
        """
        now = _utc(now_utc)
        _seconds(runtime_seconds, 3600)
        _positive_int(capture_bytes, 134217728)
        if type(current_verified_subject) is not SubjectSnapshot:
            raise ValueError("verified subject snapshot required")
        intent = _canonical(execution_intent)
        self._own_transaction()
        with mission_write_authority(self._conn), transaction(self._conn):
            grant = self.get(grant_id)
            if grant is None or grant.subject != current_verified_subject:
                raise ValueError("unknown or drifted post-mint subject")
            if (runtime_seconds, capture_bytes) != (grant.runtime_seconds, grant.capture_bytes):
                raise ValueError("effective run limits differ from grant")
            if now < grant.issued_at_utc:
                raise ValueError("clock precedes issuance")
            prior = self._conn.execute(
                "SELECT reservation_id,execution_intent_json,reserved_at_utc FROM "
                "post_mint_validation_reservations WHERE grant_id=?", (grant_id,),
            ).fetchone()
            if prior:
                if prior[1] != intent:
                    raise ValueError("grant already spent with a different intent")
                return ValidationReservation(prior[0], grant_id, ReservationState.REPLAYED,
                                             _parse(prior[2]), runtime_seconds, capture_bytes)
            if (grant.deadline_utc - now).total_seconds() < runtime_seconds:
                raise ValueError("expired or insufficient remaining runtime")
            reservation_id = "pmvr-" + uuid4().hex
            self._conn.execute(
                "INSERT INTO post_mint_validation_reservations VALUES(?,?,?,?,?,?)",
                (reservation_id, grant_id, intent, _stamp(now), runtime_seconds, capture_bytes),
            )
            return ValidationReservation(reservation_id, grant_id, ReservationState.CREATED,
                                         now, runtime_seconds, capture_bytes)
