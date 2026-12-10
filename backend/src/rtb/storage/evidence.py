"""Append-only repositories for professional execution and search evidence."""

from __future__ import annotations

import base64
import dataclasses
import hashlib
import hmac
import json
import os
import secrets
import sqlite3
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from enum import StrEnum
from pathlib import Path
from typing import Protocol

from rtb.audit.window import CANONICAL_UTC_FORMAT, parse_canonical_utc
from rtb.execution_receipt_snapshot import ExecutionReceiptSnapshot
from rtb.storage.db import transaction
from rtb.storage.operator_jobs import (
    _CANONICAL_OWNER_ABSENT_DIAGNOSTICS,
    OperatorJobRepository,
    is_canonical_drive_recovery_lineage_member,
)

__all__ = [
    "PROFESSIONAL_EVIDENCE_KEY_ENV",
    "ProfessionalEvidenceAuthorityConfigurationError", "ProfessionalEvidenceException",
        "ProfessionalEvidenceFailureCode", "ProfessionalEvidenceValidationCheck",
    "ProfessionalEvidenceValidationError", "ProfessionalEvidenceValidationResult",
    "FinalOosRepository",
    "OptimizationTrialRecord", "OptimizationTrialRepository", "OptimizationTrialWrite",
    "ProfessionalAttemptLedger", "ProfessionalAttemptRecord", "ProfessionalAttemptRepository",
    "ProfessionalAttemptSnapshotRepository",
    "ProfessionalApprovalEvidenceRecord", "ProfessionalApprovalEvidenceRepository",
    "StagedAttemptAdmission", "StagedAttemptAdmissionKind",
    "StagedDispatchRecord", "StagedOptimizationRepository", "StagedPlanRecord",
    "TesterReceiptRecord", "TesterReceiptRepository",
    "is_recoverable_attestation_failure", "load_professional_evidence_authority",
    "professional_attempt_snapshot_is_authenticated",
]

PROFESSIONAL_EVIDENCE_KEY_ENV = "RTB_PROFESSIONAL_EVIDENCE_KEY"
_VALID_MARKET_DIVERGENCE_FAILURE = (
    "ValidMarketDivergence('validated market tick divergence')"
)
_LOCAL_AUTHORITY_FILENAME = "professional-evidence-authority-v1.json"
_LOCAL_AUTHORITY_FORMAT = "rtb-professional-evidence-authority"
_LOCAL_AUTHORITY_VERSION = 1


class ProfessionalEvidenceAuthorityConfigurationError(ValueError):
    """The process cannot construct the persistent professional signer."""


def has_oos_overlapping_professional_attempt(
    conn: sqlite3.Connection, campaign_id: int,
) -> bool:
    """Fail closed if a retained professional reservation can touch OOS dates."""
    campaign = conn.execute(
        "SELECT oos_start_utc FROM campaigns WHERE id=?", (campaign_id,),
    ).fetchone()
    if campaign is None:
        return True
    try:
        oos_start = datetime.fromisoformat(campaign[0].replace("Z", "+00:00"))
        if oos_start.tzinfo is None or oos_start.utcoffset() != UTC.utcoffset(None):
            return True
        for (identity_json,) in conn.execute(
            "SELECT a.identity_json FROM professional_stage_attempts a "
            "JOIN candidates c ON c.id=a.candidate_id WHERE c.campaign_id=?", (campaign_id,),
        ):
            end_text = json.loads(identity_json)["requested_window_to_utc"]
            end = datetime.fromisoformat(end_text.replace("Z", "+00:00"))
            if end.tzinfo is None or end.utcoffset() != UTC.utcoffset(None):
                return True
            # Native tester ToDate is day-inclusive; same-day equality is unsafe.
            if end.date() >= oos_start.date():
                return True
        return False
    except (AttributeError, KeyError, TypeError, ValueError, json.JSONDecodeError):
        return True


def is_recoverable_attestation_failure(failure: object) -> bool:
    """Return whether a failed drive may preserve an untrusted report for recovery."""
    return isinstance(failure, str) and (
        failure.startswith("TickAttestationError(")
        or failure == _VALID_MARKET_DIVERGENCE_FAILURE
    )


class ProfessionalEvidenceFailureCode(StrEnum):
    IDENTITY = "identity"
    RECEIPT_PARSE = "receipt_parse"
    ATTEMPT_ID = "attempt_id"
    CANDIDATE_BINDING = "candidate_binding"
    DISPATCHED_SHAPE = "dispatched_shape"
    OUTCOME = "outcome"
    VERDICT = "verdict"
    CLAIM = "claim"
    LIFECYCLE = "lifecycle"
    RECEIPT = "receipt"
    DECISIVE = "decisive"
    AUTHORITY = "authority"


class ProfessionalEvidenceValidationCheck(StrEnum):
    IDENTITY_PARSE = "identity_parse"
    IDENTITY_OBJECT = "identity_object"
    IDENTITY_COMPLETE = "identity_complete"
    IDENTITY_CANONICAL = "identity_canonical"
    RECEIPT_PARSE = "receipt_parse"
    ATTEMPT_ID_BASIS = "attempt_id_basis"
    CANDIDATE_BINDING = "candidate_binding"
    DISPATCHED_SHAPE = "dispatched_shape"
    OUTCOME_PARSE = "outcome_parse"
    OUTCOME_OBJECT = "outcome_object"
    OUTCOME_CANONICAL = "outcome_canonical"
    OUTCOME_COMPLETED_STATUS = "outcome_completed_status"
    VERDICT = "verdict"
    CLAIM_SHAPE = "claim_shape"
    LIFECYCLE_CANONICAL = "lifecycle_canonical"
    LIFECYCLE_ORDER_THREE = "lifecycle_order_three"
    LIFECYCLE_ORDER_FOUR = "lifecycle_order_four"
    RECEIPT_MISSING = "receipt_missing"
    RECEIPT_UNEXPECTED = "receipt_unexpected"
    RECEIPT_DECISIVE = "receipt_decisive"
    AUTHORITY_PRESENT = "authority_present"
    SIGNATURE_SHAPE = "signature_shape"
    SIGNATURE_VERIFICATION = "signature_verification"
    RECEIPT_CANONICAL_JSON = "receipt_canonical_json"
    RECEIPT_DIGEST = "receipt_digest"
    RECEIPT_RESERVATION_BINDING = "receipt_reservation_binding"


class ProfessionalEvidenceException(StrEnum):
    ATTRIBUTE_ERROR = "attribute_error"
    KEY_ERROR = "key_error"
    TYPE_ERROR = "type_error"
    VALUE_ERROR = "value_error"


@dataclass(frozen=True, slots=True)
class ProfessionalEvidenceValidationResult:
    code: ProfessionalEvidenceFailureCode | None = None
    check: ProfessionalEvidenceValidationCheck | None = None
    exception: ProfessionalEvidenceException | None = None

    def __bool__(self) -> bool:
        return self.code is None


class ProfessionalEvidenceValidationError(ValueError):
    """A PASS row failed a bounded professional-evidence validation check."""

    def __init__(self, result: ProfessionalEvidenceValidationResult) -> None:
        assert result.code is not None and result.check is not None
        self.code = result.code
        self.check = result.check
        self.exception = result.exception
        super().__init__(
            "professional attempt evidence validation failed: "
            f"code={self.code.value}; check={self.check.value}; "
            f"exception={self.exception.value if self.exception is not None else 'none'}"
        )


class ReceiptLike(Protocol):
    @property
    def requested_profile_sha256(self) -> str: ...

    def canonical_json(self) -> str: ...
    def canonical_sha256(self) -> str: ...
    def reservation_identity_json(self) -> str: ...
    def reservation_identity_sha256(self) -> str: ...
    def require_decisive(self) -> None: ...


class ReservationLike(Protocol):
    @property
    def candidate_id(self) -> str: ...

    def canonical_json(self) -> str: ...
    def canonical_sha256(self) -> str: ...
    def require_complete(self) -> None: ...


class EvidenceAuthority(Protocol):
    def sign(self, payload: bytes) -> str: ...
    def verify(self, payload: bytes, signature: str) -> bool: ...


class HmacEvidenceAuthority:
    def __init__(self, key: bytes) -> None:
        if len(key) < 32:
            raise ValueError("evidence authority key must contain at least 256 bits")
        self._key = key

    def sign(self, payload: bytes) -> str:
        return hmac.digest(self._key, payload, "sha256").hex()
    def verify(self, payload: bytes, signature: str) -> bool:
        return hmac.compare_digest(self.sign(payload), signature)


class _CompositeEvidenceAuthority:
    """Sign with the primary authority while accepting preserved authorities."""

    def __init__(
        self, signer: HmacEvidenceAuthority, verifiers: tuple[HmacEvidenceAuthority, ...]
    ) -> None:
        self._signer = signer
        self._verifiers = verifiers

    def sign(self, payload: bytes) -> str:
        return self._signer.sign(payload)

    def verify(self, payload: bytes, signature: str) -> bool:
        return any(authority.verify(payload, signature) for authority in self._verifiers)


def _local_authority_path() -> Path | None:
    local_app_data = os.environ.get("LOCALAPPDATA")
    if not local_app_data:
        return None
    return Path(local_app_data) / "RTB-MT5" / _LOCAL_AUTHORITY_FILENAME


def _protect_local_authority(key: bytes) -> bytes:
    try:
        import win32crypt

        return win32crypt.CryptProtectData(
            key,
            "RTB-MT5 professional evidence authority",
            None,
            None,
            None,
            1,  # CRYPTPROTECT_UI_FORBIDDEN
        )
    except Exception as exc:
        raise ProfessionalEvidenceAuthorityConfigurationError(
            "Windows could not protect the local professional evidence authority"
        ) from exc


def _unprotect_local_authority(protected: bytes) -> bytes:
    try:
        import win32crypt

        key = win32crypt.CryptUnprotectData(protected, None, None, None, 1)[1]
    except Exception as exc:
        raise ProfessionalEvidenceAuthorityConfigurationError(
            "the local professional evidence authority cannot be decrypted by this Windows user"
        ) from exc
    if len(key) != 32:
        raise ProfessionalEvidenceAuthorityConfigurationError(
            "the local professional evidence authority contains an invalid key"
        )
    return key


def _load_local_authority(path: Path) -> bytes:
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(document, dict) or document != {
            "format": _LOCAL_AUTHORITY_FORMAT,
            "protected_key": document.get("protected_key"),
            "version": _LOCAL_AUTHORITY_VERSION,
        }:
            raise ValueError("unexpected authority document fields")
        protected_text = document["protected_key"]
        if not isinstance(protected_text, str) or not protected_text:
            raise ValueError("protected authority is absent")
        protected = base64.b64decode(protected_text, validate=True)
        return _unprotect_local_authority(protected)
    except (OSError, ValueError, TypeError, json.JSONDecodeError) as exc:
        raise ProfessionalEvidenceAuthorityConfigurationError(
            f"local professional evidence authority is corrupt or unreadable: {path}"
        ) from exc


def _create_or_load_local_authority(path: Path) -> bytes:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise ProfessionalEvidenceAuthorityConfigurationError(
            f"local professional evidence authority directory is unavailable: {path.parent}"
        ) from exc

    key = secrets.token_bytes(32)
    protected = _protect_local_authority(key)
    encoded = json.dumps(
        {
            "format": _LOCAL_AUTHORITY_FORMAT,
            "protected_key": base64.b64encode(protected).decode("ascii"),
            "version": _LOCAL_AUTHORITY_VERSION,
        },
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8") + b"\n"
    temporary_path = path.with_name(f".{path.name}.{secrets.token_hex(16)}.tmp")
    try:
        descriptor = os.open(
            temporary_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600
        )
    except OSError as exc:
        raise ProfessionalEvidenceAuthorityConfigurationError(
            f"local professional evidence authority cannot be created: {path}"
        ) from exc
    try:
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(encoded)
            stream.flush()
            os.fsync(stream.fileno())
    except OSError as exc:
        try:
            temporary_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise ProfessionalEvidenceAuthorityConfigurationError(
            f"local professional evidence authority could not be stored completely: {path}"
        ) from exc
    try:
        os.link(temporary_path, path)
    except FileExistsError:
        return _load_local_authority(path)
    except OSError as exc:
        raise ProfessionalEvidenceAuthorityConfigurationError(
            f"local professional evidence authority cannot be published: {path}"
        ) from exc
    finally:
        try:
            temporary_path.unlink()
        except FileNotFoundError:
            pass
        except OSError:
            pass
    return key


def _external_authority() -> HmacEvidenceAuthority | None:
    raw = os.environ.get(PROFESSIONAL_EVIDENCE_KEY_ENV)
    if raw is None:
        return None
    if not raw or any(character not in "0123456789abcdef" for character in raw):
        raise ProfessionalEvidenceAuthorityConfigurationError(
            f"{PROFESSIONAL_EVIDENCE_KEY_ENV} must be hexadecimal using lowercase 0-9a-f "
            "without whitespace or prefixes"
        )
    if len(raw) % 2:
        raise ProfessionalEvidenceAuthorityConfigurationError(
            f"{PROFESSIONAL_EVIDENCE_KEY_ENV} must contain an even number of hexadecimal characters"
        )
    if len(raw) < 64:
        raise ProfessionalEvidenceAuthorityConfigurationError(
            f"{PROFESSIONAL_EVIDENCE_KEY_ENV} must contain at least 256 bits "
            "(64 hexadecimal characters)"
        )
    return HmacEvidenceAuthority(bytes.fromhex(raw))


def load_professional_evidence_authority(
    *, required: bool = False,
) -> EvidenceAuthority | None:
    """Load the opt-in external signer or the protected per-user local signer.

    Optional probes never create local state. A required load creates the local
    authority only when neither an external authority nor a local authority exists.
    Existing local state is always loaded so evidence signed before external opt-in
    remains verifiable.
    """
    external = _external_authority()
    local_path = _local_authority_path()
    local_key: bytes | None = None
    if local_path is not None and local_path.exists():
        local_key = _load_local_authority(local_path)
    elif external is None and required:
        if local_path is None:
            raise ProfessionalEvidenceAuthorityConfigurationError(
                "LOCALAPPDATA is unavailable; local professional evidence authority "
                "cannot be stored"
            )
        local_key = _create_or_load_local_authority(local_path)

    local = HmacEvidenceAuthority(local_key) if local_key is not None else None
    if external is not None:
        verifiers = (external,) if local is None else (external, local)
        return _CompositeEvidenceAuthority(external, verifiers)
    return local


@dataclass(frozen=True, slots=True)
class ProfessionalAttemptRecord:
    attempt_id: str
    candidate_id: int
    stage: str
    ordinal: int
    shortlist_position: int
    retry_ordinal: int
    state: str
    identity_json: str
    outcome_json: str | None
    receipt_json: str | None
    receipt_sha256: str | None
    verdict: str | None
    dispatched_at_utc: str
    committed_at_utc: str | None
    execution_claim_token: str | None
    execution_claimed_at_utc: str | None
    evidence_valid: bool = True
@dataclass(frozen=True, slots=True)
class ProfessionalAttemptLedger:
    total_search_cost: int
    complete: bool
    attempts: tuple[ProfessionalAttemptRecord, ...]


def _professional_attempt_pass_basis(
    row: ProfessionalAttemptRecord, outcome: dict[str, object], receipt_recorded_at: str,
) -> bytes:
    """Build the HMAC basis shared by PASS commit and storage-only projections."""
    payload = {
        field.name: getattr(row, field.name)
        for field in dataclasses.fields(row)
        if field.name not in {"outcome_json", "evidence_valid"}
    }
    payload["outcome"] = outcome
    payload["receipt_recorded_at_utc"] = receipt_recorded_at
    return json.dumps(
        payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False,
    ).encode()


def professional_attempt_snapshot_is_authenticated(
    row: ProfessionalAttemptRecord, authority: EvidenceAuthority | None,
) -> bool:
    """Verify a committed PASS snapshot without importing tester execution code."""
    if (
        authority is None
        or row.state != "COMMITTED"
        or row.verdict != "PASS"
        or row.outcome_json is None
        or row.receipt_json is None
        or row.receipt_sha256 is None
    ):
        return False
    try:
        identity = json.loads(row.identity_json)
        if not isinstance(identity, dict) or json.dumps(
            identity, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False,
        ) != row.identity_json:
            return False
        attempt_basis = json.dumps(
            {
                "candidate_id": row.candidate_id,
                "identity": identity,
                "ordinal": row.ordinal,
                "stage": row.stage,
            },
            sort_keys=True,
            separators=(",", ":"),
        )
        if hashlib.sha256(attempt_basis.encode()).hexdigest() != row.attempt_id:
            return False
        outcome = json.loads(row.outcome_json)
        if not isinstance(outcome, dict) or json.dumps(
            outcome, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False,
        ) != row.outcome_json:
            return False
        signature = outcome.pop("_pass_authority", None)
        if not isinstance(signature, str) or outcome.get("status") != "completed":
            return False
        try:
            snapshot = ExecutionReceiptSnapshot.from_json(row.receipt_json)
        except ValueError:
            return False
        receipt = json.loads(row.receipt_json)
        if not isinstance(receipt, dict) or json.dumps(
            receipt, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False,
        ) != row.receipt_json:
            return False
        recorded_at_utc = (
            snapshot.recorded_at_utc
        )
        if not _is_storage_canonical_utc(recorded_at_utc):
            return False
        if (
            snapshot.canonical_sha256
        ) != row.receipt_sha256:
            return False
        return authority.verify(
            _professional_attempt_pass_basis(row, outcome, recorded_at_utc), signature
        )
    except (TypeError, ValueError, json.JSONDecodeError):
        return False


def _is_storage_canonical_utc(value: object) -> bool:
    """Validate the storage timestamp form without crossing into audit or tester code."""
    if not isinstance(value, str):
        return False
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return False
    return (
        parsed.tzinfo is not None
        and parsed.utcoffset() == UTC.utcoffset(None)
        and parsed.microsecond == 0
        and parsed.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ") == value
    )


def _attempt_material(
    *, candidate_id: int, stage: str, ordinal: int, identity: ReservationLike
) -> tuple[str, str]:
    identity.require_complete()
    identity_json = identity.canonical_json()
    if hashlib.sha256(identity_json.encode()).hexdigest() != identity.canonical_sha256():
        raise ValueError("reservation identity digest is inconsistent")
    basis = json.dumps(
        {
            "candidate_id": candidate_id,
            "identity": json.loads(identity_json),
            "ordinal": ordinal,
            "stage": stage,
        },
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(basis.encode()).hexdigest(), identity_json


class ProfessionalAttemptSnapshotRepository:
    """Storage-only authority for authenticated committed PASS attempt snapshots.

    This adapter deliberately validates only canonical persisted bytes and their HMAC.
    It must remain independent of the tester-owned receipt model so API projections can
    authenticate dossier evidence without importing execution code.
    """

    def __init__(
        self, conn: sqlite3.Connection, authority: EvidenceAuthority | None = None,
    ) -> None:
        self._conn = conn
        self._authority = (
            authority if authority is not None else load_professional_evidence_authority()
        )

    def get(self, attempt_id: str) -> ProfessionalAttemptRecord | None:
        row = self._conn.execute(
            "SELECT attempt_id,candidate_id,stage,ordinal,shortlist_position,retry_ordinal,state,"
            "identity_json,outcome_json,receipt_json,receipt_sha256,verdict,dispatched_at_utc,"
            "committed_at_utc,execution_claim_token,execution_claimed_at_utc "
            "FROM professional_stage_attempts WHERE attempt_id=?", (attempt_id,),
        ).fetchone()
        return ProfessionalAttemptRecord(*row) if row is not None else None

    def require_passing_attempt_snapshot(
        self, *, attempt_id: str, candidate_id: int, stage: str,
    ) -> ProfessionalAttemptRecord:
        row = self.get(attempt_id)
        if (
            row is None
            or row.attempt_id != attempt_id
            or row.candidate_id != candidate_id
            or row.stage != stage
            or row.state != "COMMITTED"
            or row.verdict != "PASS"
            or not professional_attempt_snapshot_is_authenticated(row, self._authority)
        ):
            raise ValueError("professional attempt is not an authenticated committed PASS snapshot")
        return row


class ProfessionalAttemptRepository:
    def __init__(
        self, conn: sqlite3.Connection, authority: EvidenceAuthority | None = None,
    ) -> None:
        self._conn = conn
        self._authority = (
            authority if authority is not None else load_professional_evidence_authority()
        )
    def has_authority(self) -> bool:
        return self._authority is not None

    def snapshot_authority(self) -> ProfessionalAttemptSnapshotRepository:
        """Return the explicitly storage-safe authority for read projections."""
        return ProfessionalAttemptSnapshotRepository(self._conn, self._authority)
    def reserve(
        self, *, candidate_id: int, stage: str, ordinal: int, identity: ReservationLike,
        dispatched_at_utc: str, shortlist_position: int | None = None,
        retry_ordinal: int | None = None,
    ) -> ProfessionalAttemptRecord:
        shortlist_position = ordinal if shortlist_position is None else shortlist_position
        retry_ordinal = 1 if retry_ordinal is None else retry_ordinal
        attempt_id, identity_json = _attempt_material(
            candidate_id=candidate_id, stage=stage, ordinal=ordinal, identity=identity
        )
        with transaction(self._conn):
            candidate = self._conn.execute(
                "SELECT candidate_id FROM candidates WHERE id=?", (candidate_id,),
            ).fetchone()
            if candidate is None:
                raise ValueError("candidate is absent")
            if candidate[0] != identity.candidate_id:
                raise ValueError("candidate identity does not match numeric candidate row")
            existing = self.get(attempt_id)
            if existing is not None:
                return existing
            self._conn.execute(
                "INSERT INTO professional_stage_attempts "
                "(attempt_id,candidate_id,stage,ordinal,shortlist_position,retry_ordinal,"
                "state,identity_json,dispatched_at_utc) VALUES (?,?,?,?,?,?,'DISPATCHED',?,?)",
                (attempt_id, candidate_id, stage, ordinal, shortlist_position, retry_ordinal,
                 identity_json, dispatched_at_utc),
            )
        return self.get(attempt_id)  # type: ignore[return-value]
    def reserve_durable(
        self, *, candidate_id: int, stage: str, ordinal: int, identity: ReservationLike,
        dispatched_at_utc: str, shortlist_position: int | None = None,
        retry_ordinal: int | None = None,
    ) -> ProfessionalAttemptRecord:
        """Reserve an attempt in an independently committed transaction.

        A professional tester process may only be launched after another connection can
        observe the exact ``DISPATCHED`` row. Joining a caller-owned transaction would
        make that guarantee impossible: the caller could roll the reservation back after
        the tester has already spent the attempt. Refuse such calls before executing any
        SQL, then let ``reserve`` own the shared ``BEGIN IMMEDIATE``/``COMMIT`` primitive.
        """
        if self._conn.in_transaction:
            raise RuntimeError(
                "durable professional attempt reservation requires no active transaction"
            )
        return self.reserve(
            candidate_id=candidate_id,
            stage=stage,
            ordinal=ordinal,
            identity=identity,
            dispatched_at_utc=dispatched_at_utc,
            shortlist_position=shortlist_position,
            retry_ordinal=retry_ordinal,
        )
    def claim_execution_durable(
        self, attempt_id: str, *, claim_token: str, claimed_at_utc: str,
        operator_job_id: str | None = None, owner_name: str | None = None,
    ) -> ProfessionalAttemptRecord:
        """Atomically claim the one allowed tester execution for an attempt.

        Claims never expire or transfer. If the owner dies after this durable write,
        the attempt remains incomplete for explicit operator recovery rather than
        allowing a second process to overlap an execution whose death is unproven.
        """
        if self._conn.in_transaction:
            raise RuntimeError(
                "durable professional execution claim requires no active transaction"
            )
        if len(claim_token) != 64 or any(char not in "0123456789abcdef" for char in claim_token):
            raise ValueError("professional execution claim token must be lowercase SHA-256 hex")
        if (operator_job_id is None) != (owner_name is None) or (
            operator_job_id is not None and (not operator_job_id or not owner_name)
        ):
            raise ValueError("operator job attribution requires both job id and owner name")
        if parse_canonical_utc(claimed_at_utc).strftime(CANONICAL_UTC_FORMAT) != claimed_at_utc:
            raise ValueError("professional execution claim timestamp must be canonical UTC")
        with transaction(self._conn):
            cursor = self._conn.execute(
                "UPDATE professional_stage_attempts SET execution_claim_token=?,"
                "execution_claimed_at_utc=? WHERE attempt_id=? AND state='DISPATCHED' "
                "AND execution_claim_token IS NULL",
                (claim_token, claimed_at_utc, attempt_id),
            )
            if cursor.rowcount != 1:
                raise ValueError("professional execution claim is already owned or absent")
            claim_sha256 = hashlib.sha256(claim_token.encode()).hexdigest()
            attribution_kind = "operator_job" if operator_job_id is not None else "direct_cli"
            epoch_id = hashlib.sha256(
                f"{attempt_id}\0{claim_sha256}\0{claimed_at_utc}\0{attribution_kind}".encode()
            ).hexdigest()
            self._conn.execute(
                "INSERT INTO professional_execution_claim_epochs "
                "(epoch_id,attempt_id,claim_sha256,claimed_at_utc,attribution_kind) "
                "VALUES (?,?,?,?,?)",
                (epoch_id, attempt_id, claim_sha256, claimed_at_utc, attribution_kind),
            )
            # Historical schemas predate dispatch-state tracking. Do not infer
            # an unentered boundary for those claims; the legacy replay path
            # retains its original non-transferable claim semantics.
            if self._conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' "
                "AND name='professional_claim_dispatch_state'"
            ).fetchone() is not None:
                self._conn.execute(
                    "INSERT INTO professional_claim_dispatch_state (epoch_id,entered) VALUES (?,0)",
                    (epoch_id,),
                )
            if operator_job_id is not None:
                binding_id = hashlib.sha256(
                    f"{attempt_id}\0{operator_job_id}\0{owner_name}\0{claim_token}\0{claimed_at_utc}".encode()
                ).hexdigest()
                self._conn.execute(
                    "INSERT INTO professional_execution_claim_bindings "
                    "(binding_id,attempt_id,operator_job_id,owner_name,claim_sha256,"
                    "claimed_at_utc) "
                    "VALUES (?,?,?,?,?,?)",
                    (binding_id, attempt_id, operator_job_id, owner_name,
                     claim_sha256, claimed_at_utc),
                )
        return self.get(attempt_id)  # type: ignore[return-value]
    def claim_not_entered(self, attempt_id: str, claim_token: str) -> bool:
        if self._conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' "
            "AND name='professional_claim_dispatch_state'"
        ).fetchone() is None:
            return False
        return self._conn.execute(
            "SELECT 1 FROM professional_stage_attempts a "
            "JOIN professional_execution_claim_epochs e ON e.attempt_id=a.attempt_id "
            "AND e.claim_sha256=rtb_sha256(a.execution_claim_token) "
            "JOIN professional_claim_dispatch_state s ON s.epoch_id=e.epoch_id "
            "WHERE a.attempt_id=? AND a.state='DISPATCHED' "
            "AND a.execution_claim_token=? AND s.entered=0 AND (e.attribution_kind='direct_cli' "
            "OR EXISTS (SELECT 1 FROM professional_execution_claim_bindings b "
            "JOIN operator_jobs j ON j.id=b.operator_job_id "
            "WHERE b.attempt_id=e.attempt_id AND b.claim_sha256=e.claim_sha256 "
            "AND j.state='running' AND j.owner_name=b.owner_name))",
            (attempt_id, claim_token),
        ).fetchone() is not None

    def mark_boundary_entered(self, attempt_id: str, claim_token: str) -> None:
        if self._conn.in_transaction:
            raise RuntimeError("durable boundary entry requires no active transaction")
        with transaction(self._conn):
            cursor = self._conn.execute(
                "UPDATE professional_claim_dispatch_state SET entered=1 WHERE entered=0 "
                "AND epoch_id IN (SELECT e.epoch_id FROM professional_execution_claim_epochs e "
                "JOIN professional_stage_attempts a ON a.attempt_id=e.attempt_id "
                "WHERE a.attempt_id=? AND a.state='DISPATCHED' "
                "AND a.execution_claim_token=? AND e.claim_sha256=rtb_sha256(?) "
                "AND (e.attribution_kind='direct_cli' OR EXISTS "
                "(SELECT 1 FROM professional_execution_claim_bindings b "
                "JOIN operator_jobs j ON j.id=b.operator_job_id "
                "WHERE b.attempt_id=e.attempt_id AND b.claim_sha256=e.claim_sha256 "
                "AND j.state='running' AND j.owner_name=b.owner_name)))",
                (attempt_id, claim_token, claim_token),
            )
            if cursor.rowcount != 1:
                raise ValueError("professional boundary claim is not owned or already entered")

    def commit(
        self, attempt_id: str, *, outcome_json: str, verdict: str, receipt: ReceiptLike | None,
        committed_at_utc: str, execution_claim_token: str,
    ) -> ProfessionalAttemptRecord:
        if verdict not in {"PASS", "FAIL", "INCONCLUSIVE"}:
            raise ValueError("unsupported professional attempt verdict")
        try:
            outcome = json.loads(outcome_json)
            canonical_outcome = json.dumps(
                outcome, sort_keys=True, separators=(",", ":"),
                ensure_ascii=False, allow_nan=False,
            )
        except (TypeError, ValueError, json.JSONDecodeError) as exc:
            raise ValueError("attempt outcome must be canonical JSON") from exc
        if not isinstance(outcome, dict):
            raise ValueError("attempt outcome must be a JSON object")
        if canonical_outcome != outcome_json:
            raise ValueError("attempt outcome must be canonical JSON")
        if verdict == "PASS" and receipt is None:
            raise ValueError("passing attempt requires a decisive receipt")
        if receipt is not None:
            receipt.require_decisive()
        receipt_json = receipt.canonical_json() if receipt is not None else None
        receipt_sha256 = receipt.canonical_sha256() if receipt is not None else None
        receipt_identity_json = (
            receipt.reservation_identity_json() if receipt is not None else None
        )
        receipt_identity_sha256 = (
            receipt.reservation_identity_sha256() if receipt is not None else None
        )
        with transaction(self._conn):
            existing = self.get(attempt_id)
            if existing is None:
                raise ValueError("attempt is absent or already committed")
            if existing.execution_claim_token != execution_claim_token:
                raise ValueError("professional execution claim does not own attempt")
            try:
                reserved_identity = json.loads(existing.identity_json)
                canonical_reserved_identity = json.dumps(
                    reserved_identity, sort_keys=True, separators=(",", ":"),
                    ensure_ascii=False, allow_nan=False,
                )
            except (TypeError, ValueError, json.JSONDecodeError) as exc:
                raise ValueError("reserved attempt identity is malformed") from exc
            if not isinstance(reserved_identity, dict) or (
                canonical_reserved_identity != existing.identity_json
            ):
                raise ValueError("reserved attempt identity is not canonical")
            if receipt_identity_json is not None and (
                receipt_identity_json != existing.identity_json
            ):
                raise ValueError("decisive receipt identity does not match reserved attempt")
            reserved_identity_sha256 = hashlib.sha256(
                existing.identity_json.encode("utf-8")
            ).hexdigest()
            if receipt_identity_sha256 is not None and (
                receipt_identity_sha256 != reserved_identity_sha256
            ):
                raise ValueError("decisive receipt digest does not match reserved attempt")
            claimed = (
                self._conn.execute(
                    "SELECT attempt_id FROM professional_stage_attempts "
                    "WHERE receipt_sha256=?",
                    (receipt_sha256,),
                ).fetchone()
                if receipt_sha256 is not None
                else None
            )
            if claimed is not None and claimed[0] != attempt_id:
                raise ValueError("decisive receipt is already claimed by another attempt")
            if existing.state == "COMMITTED":
                stored_outcome = json.loads(existing.outcome_json or "{}")
                stored_outcome.pop("_pass_authority", None)
                if (
                    json.dumps(stored_outcome, sort_keys=True, separators=(",", ":"))
                    == canonical_outcome
                    and existing.verdict == verdict
                    and existing.receipt_json == receipt_json
                    and existing.receipt_sha256 == receipt_sha256
                ):
                    if existing.verdict == "PASS":
                        validation = self._evidence_is_valid(existing)
                        if not validation:
                            raise ProfessionalEvidenceValidationError(validation)
                    return existing
                raise ValueError("attempt is already committed with different evidence")
            prospective = dataclasses.replace(
                existing, state="COMMITTED", outcome_json=canonical_outcome,
                receipt_json=receipt_json, receipt_sha256=receipt_sha256, verdict=verdict,
                committed_at_utc=committed_at_utc,
            )
            if verdict == "PASS":
                if self._authority is None or receipt is None:
                    raise ValueError("passing attempt requires an evidence authority")
                if "_pass_authority" in outcome:
                    raise ValueError("passing outcome contains reserved authority data")
                outcome["_pass_authority"] = self._authority.sign(
                    self._pass_basis(prospective, outcome, receipt.recorded_at_utc)
                )
                signed_outcome_json = json.dumps(
                    outcome, sort_keys=True, separators=(",", ":"),
                    ensure_ascii=False, allow_nan=False,
                )
                prospective = dataclasses.replace(
                    prospective, outcome_json=signed_outcome_json,
                )
            validation = self._evidence_is_valid(prospective)
            if not validation:
                raise ProfessionalEvidenceValidationError(validation)
            cursor = self._conn.execute(
                "UPDATE professional_stage_attempts SET state='COMMITTED',outcome_json=?,"
                "receipt_json=?,receipt_sha256=?,verdict=?,committed_at_utc=? "
                "WHERE attempt_id=? AND state='DISPATCHED'",
                (prospective.outcome_json, receipt_json, receipt_sha256, verdict,
                 committed_at_utc, attempt_id),
            )
            if cursor.rowcount != 1:
                raise ValueError("attempt is absent or already committed")
        return self.get(attempt_id)  # type: ignore[return-value]
    def get(self, attempt_id: str) -> ProfessionalAttemptRecord | None:
        row = self._conn.execute(
            "SELECT attempt_id,candidate_id,stage,ordinal,shortlist_position,retry_ordinal,state,"
            "identity_json,outcome_json,receipt_json,receipt_sha256,verdict,dispatched_at_utc,"
            "committed_at_utc,execution_claim_token,execution_claimed_at_utc "
            "FROM professional_stage_attempts WHERE attempt_id=?", (attempt_id,),
        ).fetchone()
        return ProfessionalAttemptRecord(*row) if row is not None else None
    def ledger(
        self, *, candidate_id: int, stage: str, snapshot_only: bool = False,
    ) -> ProfessionalAttemptLedger:
        rows = self._conn.execute(
            "SELECT attempt_id,candidate_id,stage,ordinal,shortlist_position,retry_ordinal,state,"
            "identity_json,outcome_json,receipt_json,receipt_sha256,verdict,dispatched_at_utc,"
            "committed_at_utc,execution_claim_token,execution_claimed_at_utc "
            "FROM professional_stage_attempts WHERE candidate_id=? AND stage=? ORDER BY ordinal",
            (candidate_id, stage),
        ).fetchall()
        raw_attempts = tuple(ProfessionalAttemptRecord(*row) for row in rows)
        attempts = tuple(
            row
            if self._evidence_is_valid(row, snapshot_only=snapshot_only)
            else dataclasses.replace(row, verdict="INCONCLUSIVE", evidence_valid=False)
            for row in raw_attempts
        )
        complete = bool(attempts) and all(
            row.state == "COMMITTED" and row.evidence_valid for row in attempts
        )
        return ProfessionalAttemptLedger(len(attempts), complete, attempts)

    def require_passing_attempt(
        self, *, attempt_id: str, candidate_id: int, stage: str,
    ) -> ProfessionalAttemptRecord:
        row = self.get(attempt_id)
        if (
            row is None
            or row.candidate_id != candidate_id
            or row.stage != stage
            or row.state != "COMMITTED"
            or row.verdict != "PASS"
            or not self._evidence_is_valid(row)
        ):
            raise ValueError("professional attempt is not an authenticated committed PASS")
        return row

    def _evidence_is_valid(
        self, row: ProfessionalAttemptRecord, *, snapshot_only: bool = False,
    ) -> ProfessionalEvidenceValidationResult:
        """Revalidate persisted evidence; projections use storage-safe receipt snapshots."""
        if snapshot_only:
            return (
                ProfessionalEvidenceValidationResult()
                if professional_attempt_snapshot_is_authenticated(row, self._authority)
                else ProfessionalEvidenceValidationResult(
                    ProfessionalEvidenceFailureCode.RECEIPT,
                    ProfessionalEvidenceValidationCheck.RECEIPT_CANONICAL_JSON,
                )
            )
        code = ProfessionalEvidenceFailureCode.IDENTITY
        check = ProfessionalEvidenceValidationCheck.IDENTITY_PARSE

        def invalid() -> ProfessionalEvidenceValidationResult:
            return ProfessionalEvidenceValidationResult(code, check)

        try:
            from rtb.tester.receipt import ReservationIdentity, TesterExecutionReceipt

            identity_payload = json.loads(row.identity_json)
            check = ProfessionalEvidenceValidationCheck.IDENTITY_OBJECT
            if not isinstance(identity_payload, dict):
                return invalid()
            code = ProfessionalEvidenceFailureCode.RECEIPT_PARSE
            check = ProfessionalEvidenceValidationCheck.RECEIPT_PARSE
            receipt = (
                TesterExecutionReceipt.from_json(row.receipt_json)
                if row.state == "COMMITTED" and row.receipt_json is not None else None
            )
            code = ProfessionalEvidenceFailureCode.IDENTITY
            check = ProfessionalEvidenceValidationCheck.IDENTITY_CANONICAL
            legacy = receipt is not None and receipt.schema_version == 3
            identity = ReservationIdentity(**identity_payload)
            check = ProfessionalEvidenceValidationCheck.IDENTITY_COMPLETE
            identity.require_complete(legacy=legacy)
            check = ProfessionalEvidenceValidationCheck.IDENTITY_CANONICAL
            if identity.canonical_json(legacy=legacy) != row.identity_json:
                return invalid()
            code = ProfessionalEvidenceFailureCode.ATTEMPT_ID
            check = ProfessionalEvidenceValidationCheck.ATTEMPT_ID_BASIS
            basis = json.dumps(
                {"candidate_id": row.candidate_id, "stage": row.stage,
                 "ordinal": row.ordinal, "identity": identity_payload},
                sort_keys=True, separators=(",", ":"),
            )
            if hashlib.sha256(basis.encode()).hexdigest() != row.attempt_id:
                return invalid()
            code = ProfessionalEvidenceFailureCode.CANDIDATE_BINDING
            check = ProfessionalEvidenceValidationCheck.CANDIDATE_BINDING
            candidate = self._conn.execute(
                "SELECT candidate_id FROM candidates WHERE id=?", (row.candidate_id,),
            ).fetchone()
            if candidate is None or candidate[0] != identity.candidate_id:
                return invalid()
            if row.state == "DISPATCHED":
                code = ProfessionalEvidenceFailureCode.DISPATCHED_SHAPE
                check = ProfessionalEvidenceValidationCheck.DISPATCHED_SHAPE
                return ProfessionalEvidenceValidationResult() if all(
                    value is None
                    for value in (
                        row.outcome_json, row.receipt_json, row.receipt_sha256,
                        row.verdict, row.committed_at_utc,
                    )
                ) else invalid()
            code = ProfessionalEvidenceFailureCode.OUTCOME
            check = ProfessionalEvidenceValidationCheck.OUTCOME_PARSE
            outcome = json.loads(row.outcome_json or "")
            canonical_outcome = json.dumps(
                outcome, sort_keys=True, separators=(",", ":"),
                ensure_ascii=False, allow_nan=False,
            )
            check = ProfessionalEvidenceValidationCheck.OUTCOME_OBJECT
            if not isinstance(outcome, dict):
                return invalid()
            check = ProfessionalEvidenceValidationCheck.OUTCOME_CANONICAL
            if canonical_outcome != row.outcome_json:
                return invalid()
            code = ProfessionalEvidenceFailureCode.VERDICT
            check = ProfessionalEvidenceValidationCheck.VERDICT
            if row.verdict not in {"PASS", "FAIL", "INCONCLUSIVE"}:
                return invalid()
            code = ProfessionalEvidenceFailureCode.CLAIM
            check = ProfessionalEvidenceValidationCheck.CLAIM_SHAPE
            if (
                row.execution_claim_token is None
                or len(row.execution_claim_token) != 64
                or any(char not in "0123456789abcdef" for char in row.execution_claim_token)
                or row.execution_claimed_at_utc is None
                or row.committed_at_utc is None
            ):
                return invalid()
            code = ProfessionalEvidenceFailureCode.LIFECYCLE
            check = ProfessionalEvidenceValidationCheck.LIFECYCLE_CANONICAL
            lifecycle_times = (
                row.dispatched_at_utc, row.execution_claimed_at_utc, row.committed_at_utc,
            )
            lifecycle = tuple(parse_canonical_utc(value) for value in lifecycle_times)
            if any(moment.strftime(CANONICAL_UTC_FORMAT) != value
                   for moment, value in zip(lifecycle, lifecycle_times, strict=True)):
                return invalid()
            check = ProfessionalEvidenceValidationCheck.LIFECYCLE_ORDER_THREE
            if list(lifecycle) != sorted(lifecycle):
                return invalid()
            code = ProfessionalEvidenceFailureCode.RECEIPT
            check = ProfessionalEvidenceValidationCheck.RECEIPT_MISSING
            if row.receipt_json is None:
                if row.verdict != "PASS" and row.receipt_sha256 is None:
                    return ProfessionalEvidenceValidationResult()
                return invalid()
            check = ProfessionalEvidenceValidationCheck.RECEIPT_UNEXPECTED
            if row.verdict != "PASS":
                return invalid()
            assert receipt is not None
            code = ProfessionalEvidenceFailureCode.LIFECYCLE
            check = ProfessionalEvidenceValidationCheck.LIFECYCLE_CANONICAL
            times = (row.dispatched_at_utc, row.execution_claimed_at_utc,
                     receipt.recorded_at_utc, row.committed_at_utc)
            parsed = tuple(parse_canonical_utc(value) for value in times)
            if outcome.get("status") != "completed":
                code = ProfessionalEvidenceFailureCode.OUTCOME
                check = ProfessionalEvidenceValidationCheck.OUTCOME_COMPLETED_STATUS
                return invalid()
            code = ProfessionalEvidenceFailureCode.LIFECYCLE
            check = ProfessionalEvidenceValidationCheck.LIFECYCLE_CANONICAL
            if any(moment.strftime(CANONICAL_UTC_FORMAT) != value
                   for moment, value in zip(parsed, times, strict=True)):
                return invalid()
            check = ProfessionalEvidenceValidationCheck.LIFECYCLE_ORDER_FOUR
            if list(parsed) != sorted(parsed):
                return invalid()
            code = ProfessionalEvidenceFailureCode.DECISIVE
            check = ProfessionalEvidenceValidationCheck.RECEIPT_DECISIVE
            receipt.require_decisive()
            signature = outcome.pop("_pass_authority", None)
            # PASS lifecycle was checked before receipt decisiveness so malformed
            # status or ordering receives its own bounded diagnostic.
            plain_outcome = json.dumps(
                outcome, sort_keys=True, separators=(",", ":"),
                ensure_ascii=False, allow_nan=False,
            )
            unsigned = dataclasses.replace(row, outcome_json=plain_outcome)
            code = ProfessionalEvidenceFailureCode.AUTHORITY
            check = ProfessionalEvidenceValidationCheck.AUTHORITY_PRESENT
            if self._authority is None:
                return invalid()
            check = ProfessionalEvidenceValidationCheck.SIGNATURE_SHAPE
            if not isinstance(signature, str):
                return invalid()
            check = ProfessionalEvidenceValidationCheck.SIGNATURE_VERIFICATION
            if not self._authority.verify(
                self._pass_basis(unsigned, outcome, receipt.recorded_at_utc), signature
            ):
                return invalid()
            code = ProfessionalEvidenceFailureCode.RECEIPT
            check = ProfessionalEvidenceValidationCheck.RECEIPT_CANONICAL_JSON
            if receipt.canonical_json() != row.receipt_json:
                return invalid()
            check = ProfessionalEvidenceValidationCheck.RECEIPT_DIGEST
            if receipt.canonical_sha256() != row.receipt_sha256:
                return invalid()
            check = ProfessionalEvidenceValidationCheck.RECEIPT_RESERVATION_BINDING
            if (
                    receipt.reservation_identity_json() != row.identity_json
                    or receipt.reservation_identity_sha256()
                    != hashlib.sha256(row.identity_json.encode()).hexdigest()
                ):
                return invalid()
            return ProfessionalEvidenceValidationResult()
        except (AttributeError, KeyError, TypeError, ValueError) as exc:
            if isinstance(exc, AttributeError):
                exception = ProfessionalEvidenceException.ATTRIBUTE_ERROR
            elif isinstance(exc, KeyError):
                exception = ProfessionalEvidenceException.KEY_ERROR
            elif isinstance(exc, TypeError):
                exception = ProfessionalEvidenceException.TYPE_ERROR
            else:
                exception = ProfessionalEvidenceException.VALUE_ERROR
            return ProfessionalEvidenceValidationResult(code, check, exception)

    @staticmethod
    def _pass_basis(
        row: ProfessionalAttemptRecord, outcome: dict[str, object], receipt_recorded_at: str,
    ) -> bytes:
        return _professional_attempt_pass_basis(row, outcome, receipt_recorded_at)


class FinalOosRepository:
    """Campaign-global final-OOS ownership and append-only recovery evidence."""

    STAGE = "final-oos"

    def __init__(
        self, conn: sqlite3.Connection, authority: EvidenceAuthority | None = None
    ) -> None:
        self._conn = conn
        self._authority = (
            authority if authority is not None else load_professional_evidence_authority()
        )

    def _candidate_key(self, candidate_id: int, campaign_id: int) -> str:
        row = self._conn.execute(
            "SELECT candidate_id FROM candidates WHERE id=? AND campaign_id=?",
            (candidate_id, campaign_id),
        ).fetchone()
        if row is None:
            raise ValueError("final OOS candidate is not owned by campaign")
        return str(row[0])

    def reserve_campaign_attempt(
        self,
        *,
        campaign_id: int,
        candidate_id: int,
        ordinal: int,
        identity: ReservationLike,
        dispatched_at_utc: str,
    ) -> ProfessionalAttemptRecord:
        if self._conn.in_transaction:
            raise RuntimeError("durable final OOS reservation requires no active transaction")
        attempt_id, identity_json = _attempt_material(
            candidate_id=candidate_id,
            stage=FinalOosRepository.STAGE,
            ordinal=ordinal,
            identity=identity,
        )
        with transaction(self._conn):
            if self._candidate_key(candidate_id, campaign_id) != identity.candidate_id:
                raise ValueError("final OOS reservation candidate identity differs")
            owner = self._conn.execute(
                "SELECT candidate_id,root_attempt_id FROM final_oos_owners WHERE campaign_id=?",
                (campaign_id,),
            ).fetchone()
            if owner is not None:
                if owner != (candidate_id, attempt_id):
                    raise ValueError("campaign final OOS is owned by another attempt")
                existing = ProfessionalAttemptRepository(self._conn).get(attempt_id)
                if existing is None:
                    raise ValueError("campaign final OOS owner attempt is absent")
                return existing
            self._conn.execute(
                "INSERT INTO professional_stage_attempts "
                "(attempt_id,candidate_id,stage,ordinal,shortlist_position,retry_ordinal,"
                "state,identity_json,dispatched_at_utc) "
                "VALUES (?,?,?,?,?,1,'DISPATCHED',?,?)",
                (
                    attempt_id, candidate_id, FinalOosRepository.STAGE, ordinal, ordinal,
                    identity_json, dispatched_at_utc,
                ),
            )
            self._conn.execute(
                "INSERT INTO final_oos_owners "
                "(campaign_id,candidate_id,root_attempt_id,recorded_at_utc) VALUES (?,?,?,?)",
                (campaign_id, candidate_id, attempt_id, dispatched_at_utc),
            )
        return ProfessionalAttemptRepository(self._conn).get(attempt_id)  # type: ignore[return-value]

    def _verified_recovery(self, attempt_id: str):
        row = self._conn.execute(
            "SELECT kind,payload_json,payload_sha256,authority_sha256,replacement_attempt_id "
            "FROM final_oos_recoveries WHERE attempt_id=?",
            (attempt_id,),
        ).fetchone()
        if row is None:
            return None
        kind, payload_json, payload_sha, signature, replacement = row
        if self._authority is None:
            raise ValueError("final OOS recovery authority is unavailable")
        basis = f"{attempt_id}\0{kind}\0{payload_json}\0{replacement or ''}".encode()
        if (
            hashlib.sha256(payload_json.encode()).hexdigest() != payload_sha
            or not self._authority.verify(basis, signature)
        ):
            raise ValueError("final OOS recovery evidence is not authentic")
        return kind, payload_json, replacement

    def active_attempt(
        self, *, campaign_id: int, candidate_id: int
    ) -> ProfessionalAttemptRecord:
        owner = self._conn.execute(
            "SELECT candidate_id,root_attempt_id FROM final_oos_owners WHERE campaign_id=?",
            (campaign_id,),
        ).fetchone()
        if owner is None or owner[0] != candidate_id:
            raise ValueError("campaign final OOS owner differs")
        attempt_id = str(owner[1])
        visited: set[str] = set()
        while True:
            if attempt_id in visited:
                raise ValueError("final OOS recovery chain is cyclic")
            visited.add(attempt_id)
            recovery = self._verified_recovery(attempt_id)
            if recovery is None or recovery[0] == "SEALED":
                break
            attempt_id = str(recovery[2])
        attempt = ProfessionalAttemptRepository(self._conn).get(attempt_id)
        if (
            attempt is None or attempt.candidate_id != candidate_id
            or attempt.stage != FinalOosRepository.STAGE
        ):
            raise ValueError("active final OOS attempt is absent or foreign")
        return attempt

    def append_sealed(self, *, attempt_id: str, payload_json: str, recorded_at_utc: str) -> None:
        existing = self._verified_recovery(attempt_id)
        if existing is not None:
            if existing[0] == "SEALED" and existing[1] == payload_json:
                return
            raise ValueError("final OOS attempt was already recovered")
        self._append_recovery(attempt_id, "SEALED", payload_json, None, recorded_at_utc)

    def sealed_payload(self, attempt_id: str) -> str | None:
        recovery = self._verified_recovery(attempt_id)
        return recovery[1] if recovery is not None and recovery[0] == "SEALED" else None

    def abandon_and_replace(
        self,
        *,
        campaign_id: int,
        candidate_id: int,
        attempt_id: str,
        proof_json: str,
        replacement_identity: ReservationLike,
        recorded_at_utc: str,
    ) -> ProfessionalAttemptRecord:
        if self._conn.in_transaction:
            raise RuntimeError("durable final OOS recovery requires no active transaction")
        try:
            proof = json.loads(proof_json)
        except json.JSONDecodeError as exc:
            raise ValueError("final OOS abandonment proof is malformed") from exc
        canonical = json.dumps(proof, sort_keys=True, separators=(",", ":"))
        if (
            canonical != proof_json
            or proof.get("attempt_id") != attempt_id
            or proof.get("process_tree_dead") is not True
            or proof.get("no_report") is not True
        ):
            raise ValueError("final OOS abandonment requires death and no-report proof")
        replacement_id, identity_json = _attempt_material(
            candidate_id=candidate_id,
            stage=FinalOosRepository.STAGE,
            ordinal=ProfessionalAttemptRepository(self._conn).get(attempt_id).ordinal + 1,  # type: ignore[union-attr]
            identity=replacement_identity,
        )
        with transaction(self._conn):
            active = self.active_attempt(
                campaign_id=campaign_id, candidate_id=candidate_id
            )
            if active.attempt_id != attempt_id:
                raise ValueError("final OOS attempt was already recovered")
            current = ProfessionalAttemptRepository(self._conn).get(attempt_id)
            if (
                current is None
                or current.state != "DISPATCHED"
                or current.execution_claim_token is None
            ):
                raise ValueError("final OOS abandonment requires a claimed-uncommitted attempt")
            self._append_recovery(
                attempt_id, "ABANDONED", proof_json, replacement_id, recorded_at_utc
            )
            self._conn.execute(
                "INSERT INTO professional_stage_attempts "
                "(attempt_id,candidate_id,stage,ordinal,shortlist_position,retry_ordinal,"
                "state,identity_json,dispatched_at_utc) "
                "VALUES (?,?,?,?,?,1,'DISPATCHED',?,?)",
                (
                    replacement_id,
                    candidate_id,
                    FinalOosRepository.STAGE,
                    current.ordinal + 1,
                    current.ordinal + 1,
                    identity_json,
                    recorded_at_utc,
                ),
            )
        return ProfessionalAttemptRepository(self._conn).get(replacement_id)  # type: ignore[return-value]

    def _append_recovery(
        self,
        attempt_id: str,
        kind: str,
        payload_json: str,
        replacement_attempt_id: str | None,
        recorded_at_utc: str,
    ) -> None:
        if self._authority is None:
            raise ValueError("final OOS recovery authority is unavailable")
        payload = json.loads(payload_json)
        canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"))
        if canonical != payload_json:
            raise ValueError("final OOS recovery payload must be canonical JSON")
        basis = f"{attempt_id}\0{kind}\0{payload_json}\0{replacement_attempt_id or ''}".encode()
        try:
            self._conn.execute(
                "INSERT INTO final_oos_recoveries "
                "(attempt_id,kind,payload_json,payload_sha256,authority_sha256,"
                "replacement_attempt_id,recorded_at_utc) VALUES (?,?,?,?,?,?,?)",
                (
                    attempt_id,
                    kind,
                    payload_json,
                    hashlib.sha256(payload_json.encode()).hexdigest(),
                    self._authority.sign(basis),
                    replacement_attempt_id,
                    recorded_at_utc,
                ),
            )
        except sqlite3.IntegrityError as exc:
            raise ValueError("final OOS attempt was already recovered") from exc

    def append_binding(
        self,
        *,
        campaign_id: int,
        candidate_id: int,
        attempt_id: str,
        receipt_sha256: str,
        report_sha256: str,
        outcome_sha256: str,
        backtest_id: int,
        run_hash: str,
        oos_result_id: int,
        metrics_sha256: str,
        recorded_at_utc: str,
    ) -> None:
        if self._authority is None:
            raise ValueError("final OOS binding authority is unavailable")
        values = {
            "attempt_id": attempt_id,
            "backtest_id": backtest_id,
            "campaign_id": campaign_id,
            "candidate_id": candidate_id,
            "metrics_sha256": metrics_sha256,
            "oos_result_id": oos_result_id,
            "outcome_sha256": outcome_sha256,
            "receipt_sha256": receipt_sha256,
            "report_sha256": report_sha256,
            "run_hash": run_hash,
        }
        canonical = json.dumps(values, sort_keys=True, separators=(",", ":"))
        signature = self._authority.sign(canonical.encode())
        with transaction(self._conn):
            existing = self._conn.execute(
                "SELECT campaign_id,candidate_id,attempt_id,receipt_sha256,report_sha256,"
                "outcome_sha256,backtest_id,run_hash,oos_result_id,metrics_sha256,authority_sha256 "
                "FROM final_oos_bindings WHERE campaign_id=?",
                (campaign_id,),
            ).fetchone()
            expected = tuple(values[name] for name in (
                "campaign_id", "candidate_id", "attempt_id", "receipt_sha256",
                "report_sha256", "outcome_sha256", "backtest_id", "run_hash",
                "oos_result_id", "metrics_sha256",
            )) + (signature,)
            if existing is not None:
                if tuple(existing) == expected:
                    return
                raise ValueError("final OOS result binding is immutable")
            self._conn.execute(
                "INSERT INTO final_oos_bindings "
                "(campaign_id,candidate_id,attempt_id,receipt_sha256,report_sha256,"
                "outcome_sha256,backtest_id,run_hash,oos_result_id,metrics_sha256,"
                "authority_sha256,recorded_at_utc) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                expected + (recorded_at_utc,),
            )

    def require_binding(self, *, campaign_id: int, candidate_id: int) -> dict[str, object]:
        row = self._conn.execute(
            "SELECT campaign_id,candidate_id,attempt_id,receipt_sha256,report_sha256,"
            "outcome_sha256,backtest_id,run_hash,oos_result_id,metrics_sha256,authority_sha256 "
            "FROM final_oos_bindings WHERE campaign_id=?",
            (campaign_id,),
        ).fetchone()
        if row is None or row[1] != candidate_id or self._authority is None:
            raise ValueError("profile-bound OOS result lacks an authenticated binding")
        names = (
            "campaign_id", "candidate_id", "attempt_id", "receipt_sha256", "report_sha256",
            "outcome_sha256", "backtest_id", "run_hash", "oos_result_id", "metrics_sha256",
        )
        values = dict(zip(names, row[:-1], strict=True))
        canonical = json.dumps(values, sort_keys=True, separators=(",", ":"))
        if not self._authority.verify(canonical.encode(), row[-1]):
            raise ValueError("profile-bound OOS result binding is not authentic")
        return values


@dataclass(frozen=True, slots=True)
class ProfessionalApprovalEvidenceRecord:
    id: int
    candidate_id: int
    policy_json: str
    lineage_json: str
    lineage_sha256: str
    tester_profile_status: str
    statistical_status: str
    causality_status: str
    walk_forward_status: str
    recorded_at_utc: str


class ProfessionalApprovalEvidenceRepository:
    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def append(
        self, *, candidate_id: int, policy_json: str, lineage_json: str,
        tester_profile_status: str, statistical_status: str, causality_status: str,
        walk_forward_status: str, recorded_at_utc: str,
    ) -> ProfessionalApprovalEvidenceRecord:
        statuses = (tester_profile_status, statistical_status, causality_status,
                    walk_forward_status)
        if any(status not in {"PASS", "FAIL", "INCONCLUSIVE", "LEGACY"} for status in statuses):
            raise ValueError("unsupported professional evidence status")
        json.loads(policy_json)
        json.loads(lineage_json)
        digest = hashlib.sha256(lineage_json.encode("utf-8")).hexdigest()
        with transaction(self._conn):
            cursor = self._conn.execute(
                "INSERT INTO professional_approval_evidence "
                "(candidate_id,policy_json,lineage_json,lineage_sha256,tester_profile_status,"
                "statistical_status,causality_status,walk_forward_status,recorded_at_utc) "
                "VALUES (?,?,?,?,?,?,?,?,?)",
                (candidate_id, policy_json, lineage_json, digest, *statuses, recorded_at_utc),
            )
        return self._get(cursor.lastrowid)

    def get(self, candidate_id: int) -> ProfessionalApprovalEvidenceRecord | None:
        row = self._conn.execute(
            "SELECT id,candidate_id,policy_json,lineage_json,lineage_sha256,tester_profile_status,"
            "statistical_status,causality_status,walk_forward_status,recorded_at_utc "
            "FROM professional_approval_evidence WHERE candidate_id=?", (candidate_id,),
        ).fetchone()
        return ProfessionalApprovalEvidenceRecord(*row) if row is not None else None

    def _get(self, row_id: int) -> ProfessionalApprovalEvidenceRecord:
        row = self._conn.execute(
            "SELECT id,candidate_id,policy_json,lineage_json,lineage_sha256,tester_profile_status,"
            "statistical_status,causality_status,walk_forward_status,recorded_at_utc "
            "FROM professional_approval_evidence WHERE id=?", (row_id,),
        ).fetchone()
        if row is None:
            raise KeyError(row_id)
        return ProfessionalApprovalEvidenceRecord(*row)


@dataclass(frozen=True, slots=True)
class TesterReceiptRecord:
    id: int
    candidate_id: int
    stage: str
    attempt: int
    profile_sha256: str
    receipt_json: str
    receipt_sha256: str
    verdict: str
    recorded_at_utc: str


class TesterReceiptRepository:
    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def append(
        self, *, candidate_id: int, stage: str, attempt: int,
        receipt: ReceiptLike, verdict: str, recorded_at_utc: str,
    ) -> TesterReceiptRecord:
        if verdict not in {"PASS", "FAIL", "INCONCLUSIVE"}:
            raise ValueError("unsupported tester receipt verdict")
        receipt_json = receipt.canonical_json()
        receipt_sha256 = receipt.canonical_sha256()
        with transaction(self._conn):
            cursor = self._conn.execute(
                "INSERT INTO tester_execution_receipts "
                "(candidate_id,stage,attempt,profile_sha256,receipt_json,receipt_sha256,"
                "verdict,recorded_at_utc) "
                "VALUES (?,?,?,?,?,?,?,?)",
                (candidate_id, stage, attempt, receipt.requested_profile_sha256, receipt_json,
                 receipt_sha256, verdict, recorded_at_utc),
            )
        return self._get(cursor.lastrowid)

    def list_for_candidate(self, candidate_id: int) -> tuple[TesterReceiptRecord, ...]:
        rows = self._conn.execute(
            "SELECT id,candidate_id,stage,attempt,profile_sha256,receipt_json,"
            "receipt_sha256,verdict,recorded_at_utc "
            "FROM tester_execution_receipts WHERE candidate_id=? ORDER BY id", (candidate_id,),
        ).fetchall()
        return tuple(TesterReceiptRecord(*row) for row in rows)

    def _get(self, row_id: int) -> TesterReceiptRecord:
        row = self._conn.execute(
            "SELECT id,candidate_id,stage,attempt,profile_sha256,receipt_json,"
            "receipt_sha256,verdict,recorded_at_utc "
            "FROM tester_execution_receipts WHERE id=?", (row_id,),
        ).fetchone()
        if row is None:
            raise KeyError(row_id)
        return TesterReceiptRecord(*row)


@dataclass(frozen=True, slots=True)
class OptimizationTrialWrite:
    candidate_id: int
    pass_number: int
    ordinal: int
    parameters_json: str
    window_from_utc: str
    window_to_utc: str
    metrics_json: str
    tester_receipt_json: str
    tester_receipt_sha256: str
    verdict: str
    recorded_at_utc: str


@dataclass(frozen=True, slots=True)
class OptimizationTrialRecord(OptimizationTrialWrite):
    id: int


class OptimizationTrialRepository:
    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def append(self, trial: OptimizationTrialWrite) -> OptimizationTrialRecord:
        if trial.verdict not in {"PASS", "FAIL", "INCONCLUSIVE", "SELECTED"}:
            raise ValueError("unsupported optimization trial verdict")
        for label, raw in (("parameters", trial.parameters_json), ("metrics", trial.metrics_json)):
            if not isinstance(json.loads(raw), dict):
                raise ValueError(f"trial {label} must be a JSON object")
        try:
            json.loads(trial.tester_receipt_json)
        except json.JSONDecodeError as exc:
            raise ValueError("tester receipt must be valid JSON") from exc
        actual_receipt_hash = hashlib.sha256(
            trial.tester_receipt_json.encode("utf-8")
        ).hexdigest()
        if actual_receipt_hash != trial.tester_receipt_sha256:
            raise ValueError("tester receipt digest mismatch")
        with transaction(self._conn):
            cursor = self._conn.execute(
                "INSERT INTO optimization_trials "
                "(candidate_id,pass_number,ordinal,parameters_json,window_from_utc,window_to_utc,"
                "metrics_json,tester_receipt_json,tester_receipt_sha256,verdict,recorded_at_utc) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?)", dataclasses.astuple(trial),
            )
        return self._get(cursor.lastrowid)

    def list_for_pass(
        self, candidate_id: int, pass_number: int
    ) -> tuple[OptimizationTrialRecord, ...]:
        rows = self._conn.execute(
            "SELECT id,candidate_id,pass_number,ordinal,parameters_json,window_from_utc,"
            "window_to_utc,"
            "metrics_json,tester_receipt_json,tester_receipt_sha256,verdict,recorded_at_utc "
            "FROM optimization_trials WHERE candidate_id=? AND pass_number=? ORDER BY ordinal",
            (candidate_id, pass_number),
        ).fetchall()
        return tuple(self._row(row) for row in rows)

    def list_for_candidate(self, candidate_id: int) -> tuple[OptimizationTrialRecord, ...]:
        rows = self._conn.execute(
            "SELECT id,candidate_id,pass_number,ordinal,parameters_json,window_from_utc,"
            "window_to_utc,"
            "metrics_json,tester_receipt_json,tester_receipt_sha256,verdict,recorded_at_utc "
            "FROM optimization_trials WHERE candidate_id=? ORDER BY pass_number,ordinal",
            (candidate_id,),
        ).fetchall()
        return tuple(self._row(row) for row in rows)

    def _get(self, row_id: int) -> OptimizationTrialRecord:
        row = self._conn.execute(
            "SELECT id,candidate_id,pass_number,ordinal,parameters_json,window_from_utc,"
            "window_to_utc,"
            "metrics_json,tester_receipt_json,tester_receipt_sha256,verdict,recorded_at_utc "
            "FROM optimization_trials WHERE id=?", (row_id,),
        ).fetchone()
        if row is None:
            raise KeyError(row_id)
        return self._row(row)

    @staticmethod
    def _row(row: tuple[object, ...]) -> OptimizationTrialRecord:
        row_id, *values = row
        return OptimizationTrialRecord(*values, id=row_id)


def _canonical_document(raw: str, label: str) -> str:
    try:
        value = json.loads(raw)
        canonical = json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)
    except (TypeError, ValueError, json.JSONDecodeError) as exc:
        raise ValueError(f"{label} must be finite canonical JSON") from exc
    if raw != canonical:
        raise ValueError(f"{label} must use canonical JSON bytes")
    return hashlib.sha256(raw.encode()).hexdigest()


def _json_bytes(value: object) -> bytes:
    return json.dumps(
        value, sort_keys=True, separators=(",", ":"), allow_nan=False,
    ).encode()


@dataclass(frozen=True, slots=True)
class StagedPlanRecord:
    candidate_id: int
    plan_json: str
    plan_sha256: str
    recorded_at_utc: str


@dataclass(frozen=True, slots=True)
class StagedDispatchRecord:
    dispatch_id: str
    candidate_id: int
    plan_sha256: str
    stage: str
    point_ordinal: int
    attempt_ordinal: int
    identity_json: str
    identity_sha256: str
    search_cost_charge: int
    dispatched_at_utc: str


class StagedAttemptAdmissionKind(StrEnum):
    """Authenticated admission state for one staged/professional execution pair."""

    ABSENT_OR_AMBIGUOUS = "ABSENT_OR_AMBIGUOUS"
    INCOMPLETE_CLAIMED = "INCOMPLETE_CLAIMED"
    CURRENT_LIVE = "CURRENT_LIVE"
    COMMITTED_PASS = "COMMITTED_PASS"
    FOREIGN_IDENTITY = "FOREIGN_IDENTITY"


@dataclass(frozen=True, slots=True)
class StagedAttemptAdmission:
    kind: StagedAttemptAdmissionKind
    attempt_id: str | None = None


class StagedOptimizationRepository:
    """Typed append-only authority for one staged professional search."""

    _STAGES = {
        "SCREENING_MODEL1_M1_OHLC", "DECISIVE_MODEL4", "WFO_SELECTION_MODEL4"
    }

    def __init__(
        self, conn: sqlite3.Connection, authority: EvidenceAuthority | None = None,
    ) -> None:
        self._conn = conn
        self._authority = (
            authority if authority is not None else load_professional_evidence_authority()
        )

    def _professional_ordinal_for_attempt(
        self, *, candidate_id: int, stage: str, point_ordinal: int,
        attempt_ordinal: int, current_ordinal: int,
    ) -> int:
        """Derive collision-free retry identity from the stage's frozen search width."""
        if stage == "DECISIVE_MODEL4":
            plan = self.get_plan(candidate_id)
            assert plan is not None
            width = len(json.loads(plan.plan_json)["points"])
            base = point_ordinal + 1
        elif stage == "WFO_SELECTION_MODEL4":
            row = self._conn.execute(
                "SELECT shortlist_json FROM staged_promotions WHERE candidate_id=?",
                (candidate_id,),
            ).fetchone()
            if row is None:
                raise ValueError("WFO frozen promotion authority is unavailable")
            width = len(json.loads(row[0])["shortlist"])
            base = (current_ordinal - 1) % width + 1
        else:
            raise ValueError("staged dispatch has no professional attempt binding")
        return base + (attempt_ordinal - 1) * width

    def append_plan(
        self, candidate_id: int, plan_json: str, recorded_at_utc: str
    ) -> StagedPlanRecord:
        digest = _canonical_document(plan_json, "staged plan")
        existing = self.get_plan(candidate_id)
        if existing is not None:
            if (existing.plan_json, existing.plan_sha256) != (plan_json, digest):
                raise ValueError("staged plan authority is immutable")
            return existing
        with transaction(self._conn):
            self._conn.execute(
                "INSERT INTO staged_optimization_plans "
                "(candidate_id,plan_json,plan_sha256,recorded_at_utc) VALUES (?,?,?,?)",
                (candidate_id, plan_json, digest, recorded_at_utc),
            )
        return StagedPlanRecord(candidate_id, plan_json, digest, recorded_at_utc)

    def get_plan(self, candidate_id: int) -> StagedPlanRecord | None:
        row = self._conn.execute(
            "SELECT candidate_id,plan_json,plan_sha256,recorded_at_utc "
            "FROM staged_optimization_plans WHERE candidate_id=?", (candidate_id,),
        ).fetchone()
        if row is None:
            return None
        record = StagedPlanRecord(*row)
        if _canonical_document(record.plan_json, "staged plan") != record.plan_sha256:
            raise ValueError("staged plan digest is inconsistent")
        return record

    def _dispatch_identity(
        self, *, candidate_id: int, plan_sha256: str, stage: str,
        point_ordinal: int, attempt_ordinal: int, identity_json: str,
    ) -> str:
        plan = self.get_plan(candidate_id)
        if plan is None or plan.plan_sha256 != plan_sha256:
            raise ValueError("staged dispatch plan binding is unavailable")
        try:
            identity = json.loads(identity_json)
            document = json.loads(plan.plan_json)
            campaign_row = self._conn.execute(
                "SELECT campaign_id FROM candidates WHERE id=?", (candidate_id,),
            ).fetchone()
            policy_sha = hashlib.sha256(_json_bytes(document["promotion_policy"])).hexdigest()
        except (KeyError, TypeError, json.JSONDecodeError) as exc:
            raise ValueError("staged dispatch identity is malformed") from exc
        if not isinstance(identity, dict) or campaign_row is None:
            raise ValueError("staged dispatch identity is malformed")
        authority = {
            "attempt_ordinal": attempt_ordinal,
            "campaign_id": campaign_row[0],
            "candidate_id": candidate_id,
            "plan_sha256": plan_sha256,
            "point_ordinal": point_ordinal,
            "policy_sha256": policy_sha,
            "stage": stage,
        }
        for name, value in authority.items():
            if name in identity and identity[name] != value:
                raise ValueError("staged dispatch identity authority differs")
            identity[name] = value
        if stage == "DECISIVE_MODEL4":
            expected_ordinal = self._professional_ordinal_for_attempt(
                candidate_id=candidate_id, stage=stage, point_ordinal=point_ordinal,
                attempt_ordinal=attempt_ordinal,
                current_ordinal=int(identity.get("professional_ordinal", point_ordinal + 1)),
            )
            if identity.get("professional_ordinal", expected_ordinal) != expected_ordinal:
                raise ValueError("staged professional ordinal differs")
            identity["professional_ordinal"] = expected_ordinal
        elif stage == "WFO_SELECTION_MODEL4":
            fold_index = identity.get("fold_index")
            professional_ordinal = identity.get("professional_ordinal")
            if (
                isinstance(fold_index, bool) or not isinstance(fold_index, int)
                or isinstance(professional_ordinal, bool)
                or not isinstance(professional_ordinal, int)
            ):
                raise ValueError("WFO fold and professional ordinals are absent")
            expected_point, expected_json = self.expected_wfo_dispatch_identity(
                candidate_id=candidate_id, plan_sha256=plan_sha256,
                fold_index=fold_index, professional_ordinal=professional_ordinal,
                attempt_ordinal=attempt_ordinal,
            )
            canonical = json.dumps(
                identity, sort_keys=True, separators=(",", ":"), allow_nan=False,
            )
            if point_ordinal != expected_point or canonical != expected_json:
                raise ValueError("WFO dispatch authority differs from frozen promotion")
            return expected_json
        return json.dumps(identity, sort_keys=True, separators=(",", ":"), allow_nan=False)

    def expected_wfo_dispatch_identity(
        self, *, candidate_id: int, plan_sha256: str, fold_index: int,
        professional_ordinal: int, attempt_ordinal: int = 1,
    ) -> tuple[int, str]:
        """Derive one WFO dispatch solely from persisted plan/promotion authority."""
        if fold_index < 0 or professional_ordinal < 1 or attempt_ordinal < 1:
            raise ValueError("WFO dispatch ordinals are invalid")
        plan = self.get_plan(candidate_id)
        promotion_row = self._conn.execute(
            "SELECT plan_sha256,shortlist_json,promotion_sha256 FROM staged_promotions "
            "WHERE candidate_id=?", (candidate_id,),
        ).fetchone()
        checkpoint = self._conn.execute(
            "SELECT fold_index,ordinal,payload_json,payload_sha256 "
            "FROM true_walk_forward_checkpoints WHERE candidate_id=? AND kind='PLAN'",
            (candidate_id,),
        ).fetchone()
        candidate = self._conn.execute(
            "SELECT campaign_id FROM candidates WHERE id=?", (candidate_id,),
        ).fetchone()
        if plan is None or plan.plan_sha256 != plan_sha256 or promotion_row is None:
            raise ValueError("WFO frozen promotion authority is unavailable")
        if checkpoint is None or candidate is None:
            raise ValueError("WFO persisted evaluation plan is unavailable")
        try:
            document = json.loads(plan.plan_json)
            promotion = json.loads(promotion_row[1])
            payload = json.loads(checkpoint[2])
            payload_canonical = json.dumps(
                payload, sort_keys=True, separators=(",", ":"), allow_nan=False,
            )
            checkpoint_basis = json.dumps(
                {"candidate_id": candidate_id, "fold_index": checkpoint[0],
                 "kind": "PLAN", "ordinal": checkpoint[1], "payload": payload},
                sort_keys=True, separators=(",", ":"),
            )
            shortlist = promotion["shortlist"]
            base_ordinal = (professional_ordinal - 1) % len(shortlist) + 1
            if professional_ordinal != base_ordinal + (attempt_ordinal - 1) * len(shortlist):
                raise ValueError("WFO professional recovery ordinal differs")
            promoted = shortlist[base_ordinal - 1]
            frozen_ordinal = promoted["ordinal"]
            parameters_json = promoted["parameters_json"]
            parameters = json.loads(parameters_json)
            folds = payload["folds"]
            fold = folds[fold_index]
            window = fold["window"]
            profile_sha256 = document["decisive_context"].get("profile_sha256")
            if profile_sha256 is None and document.get("selection_only") is True:
                selected = self._conn.execute(
                    "SELECT d.professional_attempt_id FROM funnel_calibration_results f "
                    "JOIN decisive_revalidation_attempts d ON d.candidate_id=f.candidate_id "
                    "AND d.shortlist_position=f.selected_shortlist_position "
                    "WHERE f.candidate_id=? AND f.campaign_id=? "
                    "AND f.outcome IN ('FIRST_PASS','SECOND_PASS') AND d.verdict='PASS'",
                    (candidate_id, candidate[0]),
                ).fetchone()
                if selected is None:
                    raise ValueError("accepted funnel revalidation is unavailable")
                attempt = ProfessionalAttemptSnapshotRepository(
                    self._conn, self._authority
                ).require_passing_attempt_snapshot(
                    attempt_id=selected[0], candidate_id=candidate_id,
                    stage="winner-revalidation",
                )
                profile_sha256 = json.loads(attempt.identity_json)["requested_profile_sha256"]
            if not isinstance(profile_sha256, str) or len(profile_sha256) != 64:
                raise ValueError("WFO profile authority is invalid")
            policy_sha256 = hashlib.sha256(
                _json_bytes(document["promotion_policy"])
            ).hexdigest()
        except (IndexError, KeyError, TypeError, ValueError, json.JSONDecodeError) as exc:
            raise ValueError("WFO frozen promotion authority is malformed") from exc
        promotion_sha256 = hashlib.sha256(promotion_row[1].encode()).hexdigest()
        expected_shortlist = [json.loads(point["parameters_json"]) for point in shortlist]
        binding = payload.get("staged_shortlist_binding")
        if (
            promotion_row[0] != plan_sha256
            or promotion_sha256 != promotion_row[2]
            or promotion.get("policy_sha256") != policy_sha256
            or checkpoint[0:2] != (-1, 0)
            or payload_canonical != checkpoint[2]
            or hashlib.sha256(checkpoint_basis.encode()).hexdigest() != checkpoint[3]
            or payload.get("campaign_id") != candidate[0]
            or binding != {"promotion_sha256": promotion_row[2],
                           "shortlist": expected_shortlist,
                           "staged_plan_sha256": plan_sha256}
            or fold.get("trials") != expected_shortlist
            or window.get("index") != fold_index
            or document["points"][frozen_ordinal] != parameters_json
        ):
            raise ValueError("WFO promotion plan or digest differs")
        search_ordinal = fold_index * len(shortlist) + base_ordinal - 1
        identity = {
            "attempt_ordinal": attempt_ordinal, "campaign_id": candidate[0],
            "candidate_id": candidate_id, "fold_index": fold_index,
            "frozen_point_ordinal": frozen_ordinal, "minimum_trades": 0,
            "objective_name": "net_profit", "parameters": parameters,
            "plan_sha256": plan_sha256, "point_ordinal": search_ordinal,
            "policy_sha256": policy_sha256, "professional_ordinal": professional_ordinal,
            "professional_stage": f"wfo-train-{fold_index}",
            "profile_sha256": profile_sha256, "promotion_sha256": promotion_row[2],
            "stage": "WFO_SELECTION_MODEL4", "window_from": window["train_from"],
            "window_from_utc": f"{window['train_from']}T00:00:00Z",
            "window_to": window["train_to"],
            "window_to_utc": f"{window['train_to']}T00:00:00Z",
        }
        return search_ordinal, json.dumps(
            identity, sort_keys=True, separators=(",", ":"), allow_nan=False,
        )

    def _validated_dispatch(self, record: StagedDispatchRecord) -> StagedDispatchRecord:
        identity_sha = _canonical_document(record.identity_json, "dispatch identity")
        basis = json.dumps(
            {"attempt_ordinal": record.attempt_ordinal,
             "candidate_id": record.candidate_id, "identity_sha256": identity_sha,
             "plan_sha256": record.plan_sha256, "point_ordinal": record.point_ordinal,
             "stage": record.stage}, sort_keys=True, separators=(",", ":"),
        )
        if (
            identity_sha != record.identity_sha256
            or hashlib.sha256(basis.encode()).hexdigest() != record.dispatch_id
            or record.search_cost_charge != 1
        ):
            raise ValueError("staged dispatch cryptographic identity differs")
        canonical = self._dispatch_identity(
            candidate_id=record.candidate_id, plan_sha256=record.plan_sha256,
            stage=record.stage, point_ordinal=record.point_ordinal,
            attempt_ordinal=record.attempt_ordinal, identity_json=record.identity_json,
        )
        if canonical != record.identity_json:
            raise ValueError("staged dispatch authority binding differs")
        identity = json.loads(canonical)
        plan = json.loads(self.get_plan(record.candidate_id).plan_json)  # type: ignore[union-attr]
        if record.stage in {"SCREENING_MODEL1_M1_OHLC", "DECISIVE_MODEL4"}:
            try:
                expected_parameters = json.loads(plan["points"][record.point_ordinal])
            except (IndexError, KeyError, TypeError, json.JSONDecodeError) as exc:
                raise ValueError("staged dispatch point is outside the frozen plan") from exc
            if identity.get("parameters") != expected_parameters:
                raise ValueError("staged dispatch parameters differ from frozen plan")
        if record.stage == "DECISIVE_MODEL4" and any(
            identity.get(name) != value
            for name, value in plan.get("decisive_context", {}).items()
        ):
            raise ValueError("staged decisive context differs from frozen plan")
        if record.stage in {"SCREENING_MODEL1_M1_OHLC", "DECISIVE_MODEL4"}:
            expected_names = {
                "attempt_ordinal", "campaign_id", "candidate_id", "parameters",
                "plan_sha256", "point_ordinal", "policy_sha256", "stage",
            }
            if record.stage == "DECISIVE_MODEL4":
                expected_names.add("professional_ordinal")
                expected_names.update(plan.get("decisive_context", {}))
            if set(identity) != expected_names:
                raise ValueError("staged decisive context is not exact")
        return record

    def dispatch(
        self, candidate_id: int, plan_sha256: str, stage: str, point_ordinal: int,
        attempt_ordinal: int, identity_json: str, dispatched_at_utc: str,
    ) -> StagedDispatchRecord:
        record = self._dispatch_record(
            candidate_id, plan_sha256, stage, point_ordinal, attempt_ordinal,
            identity_json, dispatched_at_utc,
        )
        with transaction(self._conn):
            self._conn.execute(
                "INSERT INTO staged_attempt_dispatches VALUES (?,?,?,?,?,?,?,?,?,?)",
                dataclasses.astuple(record),
            )
        return self._validated_dispatch(record)

    def _dispatch_record(
        self, candidate_id: int, plan_sha256: str, stage: str, point_ordinal: int,
        attempt_ordinal: int, identity_json: str, dispatched_at_utc: str,
    ) -> StagedDispatchRecord:
        if stage not in self._STAGES or point_ordinal < 0 or attempt_ordinal < 1:
            raise ValueError("invalid staged dispatch coordinates")
        identity_json = self._dispatch_identity(
            candidate_id=candidate_id, plan_sha256=plan_sha256, stage=stage,
            point_ordinal=point_ordinal, attempt_ordinal=attempt_ordinal,
            identity_json=identity_json,
        )
        identity_sha256 = _canonical_document(identity_json, "dispatch identity")
        basis = json.dumps(
            {"attempt_ordinal": attempt_ordinal, "candidate_id": candidate_id,
             "identity_sha256": identity_sha256, "plan_sha256": plan_sha256,
             "point_ordinal": point_ordinal, "stage": stage},
            sort_keys=True, separators=(",", ":"),
        )
        dispatch_id = hashlib.sha256(basis.encode()).hexdigest()
        record = StagedDispatchRecord(
            dispatch_id, candidate_id, plan_sha256, stage, point_ordinal,
            attempt_ordinal, identity_json, identity_sha256, 1, dispatched_at_utc,
        )
        return self._validated_dispatch(record)

    def list_dispatches(self, candidate_id: int) -> tuple[StagedDispatchRecord, ...]:
        rows = self._conn.execute(
            "SELECT dispatch_id,candidate_id,plan_sha256,stage,point_ordinal,attempt_ordinal,"
            "identity_json,identity_sha256,search_cost_charge,dispatched_at_utc "
            "FROM staged_attempt_dispatches WHERE candidate_id=? "
            "ORDER BY stage,point_ordinal,attempt_ordinal", (candidate_id,),
        ).fetchall()
        return tuple(self._validated_dispatch(StagedDispatchRecord(*row)) for row in rows)

    def get_dispatch(self, dispatch_id: str) -> StagedDispatchRecord | None:
        row = self._conn.execute(
            "SELECT dispatch_id,candidate_id,plan_sha256,stage,point_ordinal,"
            "attempt_ordinal,identity_json,identity_sha256,search_cost_charge,"
            "dispatched_at_utc FROM staged_attempt_dispatches WHERE dispatch_id=?",
            (dispatch_id,),
        ).fetchone()
        return self._validated_dispatch(StagedDispatchRecord(*row)) if row is not None else None

    def claim(
        self, dispatch_id: str, claim_token: str, owner_json: str, claimed_at_utc: str
    ) -> None:
        if self.get_dispatch(dispatch_id) is None:
            raise ValueError("staged dispatch is absent")
        if len(claim_token) != 64:
            raise ValueError("claim token must be a SHA-256 identity")
        _canonical_document(owner_json, "claim owner")
        with transaction(self._conn):
            self._conn.execute(
                "INSERT INTO staged_attempt_claims VALUES (?,?,?,?)",
                (dispatch_id, claim_token, owner_json, claimed_at_utc),
            )

    def claimed_uncommitted(self, dispatch_id: str) -> bool:
        if self.get_dispatch(dispatch_id) is None:
            raise ValueError("staged dispatch is absent")
        return self._conn.execute(
            "SELECT EXISTS(SELECT 1 FROM staged_attempt_claims c "
            "LEFT JOIN staged_attempt_outcomes o ON o.dispatch_id=c.dispatch_id "
            "WHERE c.dispatch_id=? AND o.dispatch_id IS NULL)", (dispatch_id,),
        ).fetchone()[0] == 1

    def classify_attempt_admission(self, dispatch_id: str) -> StagedAttemptAdmission:
        """Classify one staged/professional pair without inventing completion evidence."""
        from rtb.tester.receipt import ReservationIdentity, TesterExecutionReceipt

        dispatch = self.get_dispatch(dispatch_id)
        if dispatch is None:
            return StagedAttemptAdmission(StagedAttemptAdmissionKind.ABSENT_OR_AMBIGUOUS)
        if self.outcome(dispatch_id) is not None:
            return StagedAttemptAdmission(StagedAttemptAdmissionKind.COMMITTED_PASS)
        staged_claimed = self.claimed_uncommitted(dispatch_id)
        if dispatch.stage == "SCREENING_MODEL1_M1_OHLC":
            return StagedAttemptAdmission(
                StagedAttemptAdmissionKind.INCOMPLETE_CLAIMED
                if staged_claimed else StagedAttemptAdmissionKind.CURRENT_LIVE
            )
        try:
            identity = json.loads(dispatch.identity_json)
            stage = identity["professional_stage"]
            ordinal = identity["professional_ordinal"]
        except (KeyError, TypeError, ValueError, json.JSONDecodeError):
            return StagedAttemptAdmission(StagedAttemptAdmissionKind.ABSENT_OR_AMBIGUOUS)
        attempts = ProfessionalAttemptRepository(self._conn)
        candidates = tuple(
            row for row in attempts.ledger(
                candidate_id=dispatch.candidate_id, stage=stage,
            ).attempts if row.ordinal == ordinal
        )
        if not candidates:
            return StagedAttemptAdmission(
                StagedAttemptAdmissionKind.ABSENT_OR_AMBIGUOUS
                if staged_claimed else StagedAttemptAdmissionKind.CURRENT_LIVE
            )
        if len(candidates) != 1:
            return StagedAttemptAdmission(StagedAttemptAdmissionKind.ABSENT_OR_AMBIGUOUS)
        attempt = candidates[0]
        if not staged_claimed:
            recovery = self._conn.execute(
                "SELECT dispatch_id FROM staged_attempt_recoveries "
                "WHERE replacement_dispatch_id=? AND kind='ABANDONED'", (dispatch_id,),
            ).fetchone()
            if (
                recovery is None or self.replacement_for(recovery[0]) != dispatch_id
                or attempt.state != "DISPATCHED" or attempt.execution_claim_token is not None
            ):
                return StagedAttemptAdmission(StagedAttemptAdmissionKind.ABSENT_OR_AMBIGUOUS)
        try:
            reservation = ReservationIdentity(**json.loads(attempt.identity_json))
            candidate = self._conn.execute(
                "SELECT k.candidate_id,c.campaign_id FROM candidates k JOIN campaigns c "
                "ON c.id=k.campaign_id WHERE k.id=?", (dispatch.candidate_id,),
            ).fetchone()
            expected_nonce = hashlib.sha256(
                f"{candidate[0]}:{stage}:{ordinal}".encode()
            ).hexdigest()[:32]
            expected_parameters = json.dumps(
                identity["parameters"], sort_keys=True, separators=(",", ":"),
                allow_nan=False,
            )
        except (IndexError, KeyError, TypeError, ValueError, json.JSONDecodeError):
            return StagedAttemptAdmission(StagedAttemptAdmissionKind.ABSENT_OR_AMBIGUOUS)
        if (
            candidate is None
            or reservation.candidate_id != candidate[0]
            or reservation.campaign_id != candidate[1]
            or reservation.requested_parameters_json != expected_parameters
            or reservation.requested_window_from_utc != identity.get("window_from_utc")
            or reservation.requested_window_to_utc != identity.get("window_to_utc")
            or reservation.requested_profile_sha256 != identity.get("profile_sha256")
            or reservation.attempt_nonce != expected_nonce
        ):
            return StagedAttemptAdmission(
                StagedAttemptAdmissionKind.FOREIGN_IDENTITY, attempt.attempt_id,
            )
        if not attempt.evidence_valid:
            return StagedAttemptAdmission(
                StagedAttemptAdmissionKind.ABSENT_OR_AMBIGUOUS, attempt.attempt_id,
            )
        if attempt.state == "DISPATCHED":
            from rtb.operator_jobs.claim_context import owned_claim

            token = owned_claim(self._conn, attempt.attempt_id)
            resumable = token is not None and attempts.claim_not_entered(attempt.attempt_id, token)
            return StagedAttemptAdmission(
                StagedAttemptAdmissionKind.INCOMPLETE_CLAIMED
                if attempt.execution_claim_token is not None and not resumable
                else StagedAttemptAdmissionKind.CURRENT_LIVE,
                attempt.attempt_id,
            )
        try:
            passed = attempts.require_passing_attempt(
                attempt_id=attempt.attempt_id, candidate_id=dispatch.candidate_id,
                stage=stage,
            )
            receipt = TesterExecutionReceipt.from_json(passed.receipt_json or "")
        except (TypeError, ValueError):
            return StagedAttemptAdmission(
                StagedAttemptAdmissionKind.ABSENT_OR_AMBIGUOUS, attempt.attempt_id,
            )
        if receipt.reservation_identity != reservation:
            return StagedAttemptAdmission(
                StagedAttemptAdmissionKind.FOREIGN_IDENTITY, attempt.attempt_id,
            )
        return StagedAttemptAdmission(
            StagedAttemptAdmissionKind.COMMITTED_PASS, attempt.attempt_id,
        )

    def append_sealed(
        self, dispatch_id: str, outcome_json: str, receipt_json: str,
        recorded_at_utc: str,
    ) -> None:
        """Persist an authenticated response before the staged outcome projection."""
        if self._authority is None:
            raise ValueError("staged recovery authority is unavailable")
        outcome_sha = _canonical_document(outcome_json, "sealed staged outcome")
        receipt_sha = _canonical_document(receipt_json, "sealed staged receipt")
        row = self._conn.execute(
            "SELECT d.identity_json,c.claim_token,c.owner_json FROM staged_attempt_dispatches d "
            "JOIN staged_attempt_claims c ON c.dispatch_id=d.dispatch_id "
            "WHERE d.dispatch_id=?", (dispatch_id,),
        ).fetchone()
        if row is None or not self.claimed_uncommitted(dispatch_id):
            raise ValueError("only a claimed-uncommitted dispatch can be sealed")
        material = {
            "claim_token": row[1], "dispatch_id": dispatch_id,
            "dispatch_identity_json": row[0], "outcome_json": outcome_json,
            "outcome_sha256": outcome_sha, "owner_json": row[2],
            "receipt_json": receipt_json, "receipt_sha256": receipt_sha,
        }
        signature = self._authority.sign(_json_bytes(material))
        payload_json = json.dumps(
            {**material, "authority_sha256": signature},
            sort_keys=True, separators=(",", ":"), allow_nan=False,
        )
        existing = self.sealed_outcome(dispatch_id)
        if existing is not None:
            if existing != (outcome_json, receipt_json):
                raise ValueError("staged sealed recovery is immutable")
            return
        with transaction(self._conn):
            self._conn.execute(
                "INSERT INTO staged_attempt_recoveries VALUES (?,?,?,?,?,?,?)",
                (dispatch_id, 1, "SEALED", payload_json,
                 hashlib.sha256(payload_json.encode()).hexdigest(), None, recorded_at_utc),
            )

    def sealed_outcome(self, dispatch_id: str) -> tuple[str, str] | None:
        if self.get_dispatch(dispatch_id) is None:
            raise ValueError("staged dispatch is absent")
        row = self._conn.execute(
            "SELECT r.payload_json,r.payload_sha256,d.identity_json,c.claim_token,c.owner_json "
            "FROM staged_attempt_recoveries r JOIN staged_attempt_dispatches d "
            "ON d.dispatch_id=r.dispatch_id JOIN staged_attempt_claims c "
            "ON c.dispatch_id=r.dispatch_id WHERE r.dispatch_id=? AND r.kind='SEALED'",
            (dispatch_id,),
        ).fetchone()
        if row is None:
            return None
        if self._authority is None or hashlib.sha256(row[0].encode()).hexdigest() != row[1]:
            raise ValueError("staged sealed recovery is not authentic")
        try:
            payload = json.loads(row[0])
            signature = payload.pop("authority_sha256")
            outcome_json, receipt_json = payload["outcome_json"], payload["receipt_json"]
        except (KeyError, TypeError, json.JSONDecodeError) as exc:
            raise ValueError("staged sealed recovery is malformed") from exc
        if (
            payload.get("dispatch_id") != dispatch_id
            or payload.get("dispatch_identity_json") != row[2]
            or payload.get("claim_token") != row[3]
            or payload.get("owner_json") != row[4]
            or payload.get("outcome_sha256")
            != _canonical_document(outcome_json, "sealed staged outcome")
            or payload.get("receipt_sha256")
            != _canonical_document(receipt_json, "sealed staged receipt")
            or not isinstance(signature, str)
            or not self._authority.verify(_json_bytes(payload), signature)
        ):
            raise ValueError("staged sealed recovery is not authentic")
        return outcome_json, receipt_json

    def recover_committed_ranking(
        self, dispatch_id: str, recorded_at_utc: str,
    ) -> tuple[str, str] | None:
        """Seal the exact already-committed professional attempt without redispatch."""
        from rtb.tester.receipt import ReservationIdentity, TesterExecutionReceipt

        dispatch = self.get_dispatch(dispatch_id)
        if dispatch is None or dispatch.stage == "SCREENING_MODEL1_M1_OHLC":
            return None
        admission = self.classify_attempt_admission(dispatch_id)
        if admission.kind == StagedAttemptAdmissionKind.FOREIGN_IDENTITY:
            raise ValueError("committed staged recovery attempt has foreign identity")
        if admission.kind == StagedAttemptAdmissionKind.INCOMPLETE_CLAIMED:
            raise ValueError("claimed professional attempt requires audited recovery")
        if admission.kind == StagedAttemptAdmissionKind.CURRENT_LIVE:
            raise ValueError("current professional attempt is not committed")
        if admission.kind != StagedAttemptAdmissionKind.COMMITTED_PASS:
            raise ValueError("committed staged recovery attempt is missing or ambiguous")
        identity = json.loads(dispatch.identity_json)
        stage = identity["professional_stage"]
        attempts = ProfessionalAttemptRepository(self._conn)
        assert admission.attempt_id is not None
        attempt = attempts.require_passing_attempt(
            attempt_id=admission.attempt_id, candidate_id=dispatch.candidate_id,
            stage=stage,
        )
        receipt = TesterExecutionReceipt.from_json(attempt.receipt_json or "")
        reservation = ReservationIdentity(**json.loads(attempt.identity_json))
        outcome = json.loads(attempt.outcome_json or "")
        outcome.pop("_pass_authority", None)
        metrics = {
            "max_drawdown": outcome["max_drawdown"],
            "net_profit": outcome["net_profit"],
            "total_trades": outcome["total_trades"],
        }
        objective_name = identity["objective_name"]
        minimum_trades = identity["minimum_trades"]
        net, drawdown, trades = (
            float(metrics["net_profit"]), float(metrics["max_drawdown"]),
            int(metrics["total_trades"]),
        )
        if objective_name == "net_profit_over_max_drawdown":
            objective = (
                net / drawdown
                if trades >= minimum_trades and net > 0 and drawdown > 0
                else None
            )
        elif objective_name == "net_profit":
            objective = net
        else:
            raise ValueError("committed staged recovery objective is unsupported")
        payload_json = json.dumps(
            {"attempt_id": attempt.attempt_id,
             "attempt_outcome_sha256": hashlib.sha256(
                 (attempt.outcome_json or "").encode()
             ).hexdigest(),
             "dispatch_id": dispatch.dispatch_id, "metrics": metrics,
             "objective": objective, "receipt_sha256": attempt.receipt_sha256,
             "reservation_sha256": reservation.canonical_sha256(),
             "selectable": objective is not None},
            sort_keys=True, separators=(",", ":"), allow_nan=False,
        )
        receipt_json = receipt.canonical_json()
        self.append_sealed(dispatch_id, payload_json, receipt_json, recorded_at_utc)
        return payload_json, receipt_json

    def commit_outcome(
        self, dispatch_id: str, status: str, outcome_json: str, recorded_at_utc: str,
        *, receipt_json: str | None = None,
    ) -> None:
        if status not in {"PASS", "FAIL", "INCONCLUSIVE"}:
            raise ValueError("invalid staged outcome status")
        outcome_sha = _canonical_document(outcome_json, "staged outcome")
        receipt_sha = (
            _canonical_document(receipt_json, "staged receipt")
            if receipt_json is not None else None
        )
        if (status == "PASS") != (receipt_json is not None):
            raise ValueError("PASS staged outcomes require a receipt")
        with transaction(self._conn):
            self._conn.execute(
                "INSERT INTO staged_attempt_outcomes VALUES (?,?,?,?,?,?,?)",
                (dispatch_id, status, outcome_json, outcome_sha, receipt_json,
                 receipt_sha, recorded_at_utc),
            )
            dispatch = self.get_dispatch(dispatch_id)
            if dispatch is None:
                raise ValueError("staged dispatch is absent")
            if status == "PASS" and dispatch.stage != "SCREENING_MODEL1_M1_OHLC":
                identity = json.loads(dispatch.identity_json)
                objective_name = identity.get("objective_name")
                minimum_trades = identity.get("minimum_trades")
                if not isinstance(objective_name, str) or not isinstance(
                    minimum_trades, int
                ):
                    raise ValueError("staged ranking policy binding is malformed")
                self.require_authenticated_ranking(
                    dispatch,
                    objective_name=objective_name,
                    minimum_trades=minimum_trades,
                )

    def outcome(self, dispatch_id: str) -> tuple[str, str, str | None] | None:
        if self.get_dispatch(dispatch_id) is None:
            raise ValueError("staged dispatch is absent")
        row = self._conn.execute(
            "SELECT status,outcome_json,outcome_sha256,receipt_json,receipt_sha256 "
            "FROM staged_attempt_outcomes WHERE dispatch_id=?", (dispatch_id,),
        ).fetchone()
        if row is None:
            return None
        status, outcome_json, outcome_sha, receipt_json, receipt_sha = row
        if _canonical_document(outcome_json, "staged outcome") != outcome_sha:
            raise ValueError("staged outcome digest is inconsistent")
        if receipt_json is not None and (
            _canonical_document(receipt_json, "staged receipt") != receipt_sha
        ):
            raise ValueError("staged receipt digest is inconsistent")
        return status, outcome_json, receipt_json

    def require_authenticated_ranking(
        self, dispatch: StagedDispatchRecord, *, objective_name: str,
        minimum_trades: int,
    ) -> dict[str, object]:
        """Bind a ranked staged value to its exact signed professional attempt."""
        from rtb.tester.receipt import TesterExecutionReceipt

        saved = self.outcome(dispatch.dispatch_id)
        if saved is None or saved[0] != "PASS" or saved[2] is None:
            raise ValueError("authenticated staged ranking evidence is unavailable")
        try:
            payload = json.loads(saved[1])
            identity = json.loads(dispatch.identity_json)
            attempt_id = payload["attempt_id"]
            professional_stage = identity["professional_stage"]
            receipt = TesterExecutionReceipt.from_json(saved[2])
            attempt = ProfessionalAttemptRepository(self._conn).require_passing_attempt(
                attempt_id=attempt_id, candidate_id=dispatch.candidate_id,
                stage=professional_stage,
            )
            attempt_outcome = json.loads(attempt.outcome_json or "")
            attempt_outcome.pop("_pass_authority", None)
            metrics = {
                "max_drawdown": attempt_outcome["max_drawdown"],
                "net_profit": attempt_outcome["net_profit"],
                "total_trades": attempt_outcome["total_trades"],
            }
            reservation = receipt.reservation_identity
            if reservation is None:
                raise ValueError("staged ranking reservation is absent")
            expected_parameters = json.dumps(
                identity["parameters"], sort_keys=True, separators=(",", ":"),
                allow_nan=False,
            )
        except (KeyError, TypeError, ValueError, json.JSONDecodeError) as exc:
            raise ValueError("authenticated staged ranking binding is malformed") from exc
        expected = {
            "attempt_id": attempt_id,
            "attempt_outcome_sha256": hashlib.sha256(
                (attempt.outcome_json or "").encode()
            ).hexdigest(),
            "metrics": metrics,
            "receipt_sha256": attempt.receipt_sha256,
            "reservation_sha256": reservation.canonical_sha256(),
        }
        if any(payload.get(key) != value for key, value in expected.items()):
            raise ValueError("staged ranking differs from authenticated attempt evidence")
        if (
            attempt.receipt_json != saved[2]
            or receipt.canonical_sha256() != attempt.receipt_sha256
            or reservation.requested_parameters_json != expected_parameters
            or reservation.requested_window_from_utc != identity.get("window_from_utc")
            or reservation.requested_window_to_utc != identity.get("window_to_utc")
            or reservation.requested_profile_sha256 != identity.get("profile_sha256")
        ):
            raise ValueError("staged ranking reservation binding differs")
        try:
            net = float(metrics["net_profit"])
            drawdown = float(metrics["max_drawdown"])
            trades = int(metrics["total_trades"])
            if objective_name == "net_profit_over_max_drawdown":
                recomputed = (
                    net / drawdown
                    if trades >= minimum_trades and net > 0 and drawdown > 0
                    else None
                )
            elif objective_name == "net_profit":
                recomputed = net
            else:
                raise ValueError("unsupported staged ranking objective")
            stored = payload.get("objective")
            if recomputed is None:
                valid = stored is None and payload.get("selectable") is False
            else:
                valid = (
                    Decimal(str(stored)) == Decimal(str(recomputed))
                    and payload.get("selectable") is True
                )
        except (InvalidOperation, TypeError, ValueError, ZeroDivisionError) as exc:
            raise ValueError("staged ranking objective is invalid") from exc
        if not valid:
            raise ValueError("staged ranking objective differs from authenticated metrics")
        return payload

    def _abandonment_proof(self, dispatch_id: str, proof_json: str) -> dict[str, object]:
        try:
            proof = json.loads(proof_json)
            canonical = json.dumps(proof, sort_keys=True, separators=(",", ":"))
        except (TypeError, ValueError, json.JSONDecodeError) as exc:
            raise ValueError("staged abandonment proof is malformed") from exc
        base = {"dispatch_id", "no_report", "process_tree_dead"}
        report_base = {
            "dispatch_id", "failure_authority", "process_tree_dead",
            "untrusted_report_sha256",
        }
        report_digest = proof.get("untrusted_report_sha256") if isinstance(proof, dict) else None
        if (
            canonical != proof_json
            or not isinstance(proof, dict)
            or set(proof) not in (
                base, base | {"failure_authority"}, report_base,
                report_base | {"report_identity", "untrusted_report_manifest"},
            )
            or proof.get("dispatch_id") != dispatch_id
            or proof.get("process_tree_dead") is not True
            or (
                proof.get("no_report") is not True
                and not (
                    isinstance(report_digest, str) and len(report_digest) == 64
                    and all(character in "0123456789abcdef" for character in report_digest)
                )
            )
        ):
            raise ValueError("staged abandonment requires exact death and no-report proof")
        authority = proof.get("failure_authority")
        if authority is not None:
            if not isinstance(authority, dict):
                raise ValueError("staged abandonment failure authority is malformed")
            if authority.get("kind") == "staged_execution_job":
                digest = authority.get("intent_sha256")
                valid = (
                    set(authority) == {
                        "intent_sha256", "job_id", "kind", "request_public_id",
                    }
                    and authority.get("request_public_id") == dispatch_id
                    and isinstance(authority.get("job_id"), str)
                    and bool(authority["job_id"])
                    and isinstance(digest, str)
                    and len(digest) == 64
                    and all(character in "0123456789abcdef" for character in digest)
                )
            elif authority.get("kind") == "owner_lost_untrusted_report":
                # #199: this means only a lost owner and an observed, untrusted
                # report. It asserts neither cause nor report/termination ordering.
                try:
                    job = OperatorJobRepository(self._conn).get(authority["job_id"])
                    tree = self._conn.execute(
                        "SELECT authority_id,owner_name,proof_kind,proof_json,proof_sha256,source "
                        "FROM operator_job_tree_end_authorities WHERE operator_job_id=?",
                        (job.id,),
                    ).fetchone()
                    subject = self._conn.execute(
                        "SELECT c.candidate_id,k.campaign_id FROM candidates c JOIN campaigns k "
                        "ON k.id=c.campaign_id WHERE c.id=?",
                        (self.get_dispatch(dispatch_id).candidate_id,),
                    ).fetchone()
                    expected_id, expected_json, expected_sha = (
                        OperatorJobRepository._tree_end_proof(job, job.error)
                    )
                    valid = (
                        set(authority) == {"kind", "job_id", "intent_sha256", "request_public_id",
                                           "tree_authority_id"}
                        and authority["request_public_id"] == dispatch_id
                        and job.kind == "drive" and job.action in {"drive", "drive_recovery"}
                        and (job.action != "drive_recovery" or
                             is_canonical_drive_recovery_lineage_member(self._conn, job.id))
                        and job.state == "lost" and job.owner_kind == "windows-job"
                        and job.error in _CANONICAL_OWNER_ABSENT_DIAGNOSTICS
                        and job.owner_name and job.result_path is None
                        and (job.candidate_public_id, job.campaign_public_id) == subject
                        and job.intent_sha256 == authority["intent_sha256"]
                        and tree is not None
                        and tree[:5] == (expected_id, job.owner_name,
                                         "windows_job_owner_absent_kill_on_close",
                                         expected_json, expected_sha)
                        and tree[5] in {"reconcile", "restart_reconcile"}
                        and authority["tree_authority_id"] == expected_id
                        and isinstance(proof.get("report_identity"), list)
                        and bool(proof["report_identity"])
                        and isinstance(proof.get("untrusted_report_manifest"), list)
                        and hashlib.sha256(json.dumps(
                            proof["untrusted_report_manifest"], sort_keys=True,
                            separators=(",", ":"),
                        ).encode()).hexdigest() == report_digest
                        and isinstance(report_digest, str)
                    )
                except (AttributeError, KeyError, TypeError, ValueError):
                    valid = False
            elif authority.get("kind") in {
                "failed_drive_job", "failed_drive_attestation_job",
            }:
                digest = authority.get("intent_sha256")
                job = self._conn.execute(
                    "SELECT kind,state,candidate_public_id,campaign_public_id,action,"
                    "intent_sha256,process_started_at_utc,finished_at_utc,exit_code,result_path "
                    "FROM operator_jobs WHERE id=?",
                    (authority.get("job_id"),),
                ).fetchone()
                subject = self._conn.execute(
                    "SELECT c.candidate_id,k.campaign_id FROM candidates c "
                    "JOIN campaigns k ON k.id=c.campaign_id WHERE c.id=?",
                    (self.get_dispatch(dispatch_id).candidate_id,),
                ).fetchone()
                staged_claim = self._conn.execute(
                    "SELECT claimed_at_utc FROM staged_attempt_claims WHERE dispatch_id=?",
                    (dispatch_id,),
                ).fetchone()
                original = self.get_dispatch(dispatch_id)
                identity = json.loads(original.identity_json) if original else {}
                professional_claim = None
                if identity.get("professional_stage") is not None:
                    professional_claim = self._conn.execute(
                        "SELECT execution_claimed_at_utc FROM professional_stage_attempts "
                        "WHERE candidate_id=? AND stage=? AND ordinal=?",
                        (original.candidate_id, identity["professional_stage"],
                         identity["professional_ordinal"]),
                    ).fetchone()
                try:
                    def job_time(value: str) -> datetime:
                        if not isinstance(value, str) or not value.endswith("Z"):
                            raise ValueError("job timestamp is not UTC")
                        parsed = datetime.fromisoformat(value[:-1] + "+00:00")
                        if parsed.tzinfo != UTC:
                            raise ValueError("job timestamp is not UTC")
                        return parsed

                    started = job_time(job[6]) if job else None
                    finished = job_time(job[7]) if job else None
                    claims = [job_time(staged_claim[0])] if staged_claim else []
                    if professional_claim is not None:
                        claims.append(job_time(professional_claim[0]))
                    timestamps_valid = bool(
                        started and finished and claims
                        and all(started <= claim <= finished for claim in claims)
                    )
                except (TypeError, ValueError):
                    timestamps_valid = False
                failure_sha256 = authority.get("failure_sha256")
                failure_payload: object = None
                try:
                    failure_payload = json.loads(self._conn.execute(
                        "SELECT stdout FROM operator_jobs WHERE id=?",
                        (authority.get("job_id"),),
                    ).fetchone()[0])
                    failure = failure_payload.get("failure")
                    persisted_failure_sha256 = hashlib.sha256(
                        failure.encode("utf-8")
                    ).hexdigest() if isinstance(failure, str) else None
                except (AttributeError, TypeError, json.JSONDecodeError):
                    persisted_failure_sha256 = None
                attestation_report = authority.get("kind") == "failed_drive_attestation_job"
                canonical_recovery = bool(
                    job is not None
                    and job[4] == "drive_recovery"
                    and is_canonical_drive_recovery_lineage_member(
                        self._conn, str(authority.get("job_id"))
                    )
                )
                expected_action = "drive_recovery" if canonical_recovery else "drive"
                expected_fields = {
                    "intent_sha256", "job_id", "kind", "request_public_id",
                } | ({"failure_sha256"} if attestation_report else set())
                valid = (
                    set(authority) == expected_fields
                    and authority.get("request_public_id") == dispatch_id
                    and isinstance(authority.get("job_id"), str)
                    and isinstance(digest, str) and len(digest) == 64
                    and job is not None and subject is not None
                    and job[0:6] == (
                        "drive", "failed", subject[0], subject[1], expected_action, digest,
                    )
                    and job[8] not in (None, 0) and job[9] is None
                    and timestamps_valid
                    and ((report_digest is not None) == attestation_report)
                    and (
                        not attestation_report
                        or (
                            isinstance(report_digest, str)
                            and isinstance(failure_sha256, str)
                            and failure_sha256 == persisted_failure_sha256
                            and failure_payload.get("kind") == "FAILED"
                            and failure_payload.get("candidate_id") == subject[0]
                            and failure_payload.get("campaign_id") == subject[1]
                            and is_recoverable_attestation_failure(failure)
                        )
                    )
                )
            elif authority.get("kind") == "pre_schema_48_offline":
                claim = self._conn.execute(
                    "SELECT claimed_at_utc FROM staged_attempt_claims WHERE dispatch_id=?",
                    (dispatch_id,),
                ).fetchone()
                migration = self._conn.execute(
                    "SELECT applied_at_utc,source FROM schema_migrations WHERE version=48"
                ).fetchone()
                original = self.get_dispatch(dispatch_id)
                professional_claim = None
                if original is not None:
                    identity = json.loads(original.identity_json)
                    if identity.get("professional_stage") is not None:
                        professional_claim = self._conn.execute(
                            "SELECT execution_claimed_at_utc FROM professional_stage_attempts "
                            "WHERE candidate_id=? AND stage=? AND ordinal=?",
                            (original.candidate_id, identity["professional_stage"],
                             identity["professional_ordinal"]),
                        ).fetchone()
                expected_authority = {
                    "kind": "pre_schema_48_offline",
                    "migration_applied_at_utc": migration[0] if migration else None,
                    "reboot_at_utc": authority.get("reboot_at_utc"),
                    "staged_claimed_at_utc": claim[0] if claim else None,
                }
                if professional_claim is not None:
                    expected_authority["professional_claimed_at_utc"] = professional_claim[0]
                try:
                    instants = [
                        parse_canonical_utc(str(value))
                        for name, value in expected_authority.items()
                        if name not in {"kind", "reboot_at_utc"}
                    ]
                    reboot = parse_canonical_utc(str(authority.get("reboot_at_utc")))
                    timestamps_valid = True
                except (TypeError, ValueError):
                    timestamps_valid = False
                valid = (
                    migration is not None and migration[1] == "executed"
                    and authority == expected_authority
                    and timestamps_valid and len(instants) > 1
                    and all(claim < instants[0] for claim in instants[1:])
                    and reboot > max(instants)
                )
            else:
                valid = False
            if not valid:
                raise ValueError("staged abandonment failure authority is malformed")
        return proof

    def _abandonment_material(
        self, original: StagedDispatchRecord, replacement: StagedDispatchRecord,
        proof: dict[str, object],
    ) -> dict[str, object]:
        claim = self._conn.execute(
            "SELECT claim_token,owner_json FROM staged_attempt_claims WHERE dispatch_id=?",
            (original.dispatch_id,),
        ).fetchone()
        if claim is None:
            raise ValueError("staged abandonment requires a durable claim")
        material = {
            "claim_token": claim[0], "dispatch_id": original.dispatch_id,
            "dispatch_identity_json": original.identity_json, "owner_json": claim[1],
            "proof": proof, "replacement_dispatch_id": replacement.dispatch_id,
            "replacement_identity_json": replacement.identity_json,
        }
        identity = json.loads(original.identity_json)
        stage, ordinal = identity.get("professional_stage"), identity.get(
            "professional_ordinal"
        )
        if stage is not None:
            attempt = ProfessionalAttemptRepository(self._conn, self._authority).ledger(
                candidate_id=original.candidate_id, stage=stage
            ).attempts
            linked = [row for row in attempt if row.ordinal == ordinal]
            if len(linked) != 1 or not linked[0].evidence_valid:
                raise ValueError("linked professional attempt is missing or invalid")
            row = linked[0]
            if (
                row.state != "DISPATCHED"
                or row.execution_claim_token is None
                or any(value is not None for value in (
                    row.outcome_json, row.receipt_json, row.receipt_sha256,
                    row.verdict, row.committed_at_utc,
                ))
            ):
                raise ValueError("linked professional attempt has authenticated evidence")
            replacement_identity = json.loads(replacement.identity_json)
            material["professional_attempt"] = {
                "attempt_id": row.attempt_id,
                "execution_claim_token": row.execution_claim_token,
                "identity_json": row.identity_json,
                "ordinal": row.ordinal,
                "replacement_ordinal": replacement_identity["professional_ordinal"],
                "stage": row.stage,
            }
        return material

    def _linked_claim_has_owner(self, dispatch_id: str) -> bool:
        """Keep direct or historical claims distinct from owned claim epochs."""
        dispatch = self.get_dispatch(dispatch_id)
        identity = json.loads(dispatch.identity_json)
        attempt = self._conn.execute(
            "SELECT attempt_id,execution_claim_token FROM professional_stage_attempts "
            "WHERE candidate_id=? AND stage=? AND ordinal=?",
            (dispatch.candidate_id, identity["professional_stage"],
             identity["professional_ordinal"]),
        ).fetchone()
        if attempt is None or attempt[1] is None:
            raise ValueError("linked professional claim is absent")
        digest = hashlib.sha256(attempt[1].encode()).hexdigest()
        epoch = self._conn.execute(
            "SELECT attribution_kind FROM professional_execution_claim_epochs "
            "WHERE attempt_id=? AND claim_sha256=?", (attempt[0], digest),
        ).fetchone()
        bound = self._conn.execute(
            "SELECT 1 FROM professional_execution_claim_bindings WHERE attempt_id=? "
            "AND claim_sha256=?", (attempt[0], digest),
        ).fetchone() is not None
        if epoch is None:
            if bound:
                raise ValueError("legacy claim has inconsistent owner binding")
            return False
        if epoch[0] == "direct_cli" and not bound:
            return False
        if epoch[0] != "operator_job" or not bound:
            raise ValueError("owned claim attribution is inconsistent")
        return True

    def _require_linked_no_report_tree(
        self, dispatch_id: str, proof: dict[str, object],
    ) -> None:
        """Require the exact owned claim and absent Job Objects for no-report recovery."""
        from rtb.orchestrator.bootstrap import resolve_pipeline_jobs_root
        from rtb.orchestrator.staged_recovery import (
            _argument,
            _job_terminal_dir,
            _oos_counts,
            _report_evidence,
            _require_zero_target_oos,
            _validate_failed_job,
        )
        from rtb.owned_process import OwnedProcessLauncher

        try:
            authority = proof["failure_authority"]
            job = OperatorJobRepository(self._conn).get(authority["job_id"])
            if authority["kind"] != "failed_drive_job" or job.kind != "drive":
                raise ValueError("unsupported job authority")
            dispatch = self.get_dispatch(dispatch_id)
            identity = json.loads(dispatch.identity_json)
            campaign = self._conn.execute(
                "SELECT campaign_id FROM candidates WHERE id=?", (dispatch.candidate_id,),
            ).fetchone()
            if campaign is None or has_oos_overlapping_professional_attempt(
                self._conn, campaign[0]
            ):
                raise ValueError("campaign has OOS-overlapping professional authority")
            _require_zero_target_oos(_oos_counts(self._conn, campaign[0], dispatch.candidate_id))
            if self._conn.execute(
                "SELECT 1 FROM operator_job_oos_bindings WHERE operator_job_id=?", (job.id,),
            ).fetchone():
                raise ValueError("job owns OOS")
            attempt = self._conn.execute(
                "SELECT attempt_id,execution_claim_token,execution_claimed_at_utc "
                "FROM professional_stage_attempts WHERE candidate_id=? AND stage=? AND ordinal=?",
                (dispatch.candidate_id, identity["professional_stage"],
                 identity["professional_ordinal"]),
            ).fetchone()
            claim_sha = hashlib.sha256(attempt[1].encode()).hexdigest()
            staged_claim = self._conn.execute(
                "SELECT claimed_at_utc FROM staged_attempt_claims WHERE dispatch_id=?",
                (dispatch_id,),
            ).fetchone()
            database_row = self._conn.execute("PRAGMA database_list").fetchone()
            database = (Path(database_row[2]) if database_row and database_row[2]
                        else Path(_argument(job.arguments, "--db")))
            kind, _ = _validate_failed_job(
                job, candidate_id=job.candidate_public_id, campaign_id=job.campaign_public_id,
                dispatch_id=dispatch_id, database=database,
                staged_claimed_at=staged_claim[0], professional_claimed_at=attempt[2],
                conn=self._conn,
            )
            config = Path(_argument(job.arguments, "--config"))
            if hashlib.sha256(config.read_bytes()).hexdigest() != _argument(
                job.arguments, "--profile-sha256"
            ):
                raise ValueError("profile changed")
            blocker, report_digest = _report_evidence(
                attempt[0], _job_terminal_dir(job), resolve_pipeline_jobs_root(config),
                allow_untrusted_report=False,
            )
            if kind != "failed_drive_job" or blocker is not None or report_digest is not None:
                raise ValueError("job or no-report proof differs")
            bound = self._conn.execute(
                "SELECT 1 FROM professional_execution_claim_bindings b "
                "JOIN professional_execution_claim_epochs e ON e.attempt_id=b.attempt_id "
                "AND e.claim_sha256=b.claim_sha256 AND e.attribution_kind='operator_job' "
                "WHERE b.attempt_id=? AND b.operator_job_id=? AND b.owner_name=? "
                "AND b.claim_sha256=? AND b.claimed_at_utc=? AND e.claimed_at_utc=b.claimed_at_utc",
                (attempt[0], job.id, job.owner_name, claim_sha, attempt[2]),
            ).fetchone()
            launcher = OwnedProcessLauncher()
            if (
                bound is None or launcher.owner_exists(job.owner_name)
                or launcher.owner_exists(f"Global\\rtb-professional-{attempt[0][:16]}")
            ):
                raise ValueError("owner is live or claim is foreign")
        except Exception as error:
            raise ValueError(
                "linked recovery requires an owned claim and dead process tree"
            ) from error

    def _require_lost_untrusted_report(
        self, dispatch_id: str, proof: dict[str, object],
    ) -> None:
        """Represent #199 as owner loss with a report observed at recovery.

        The report is untrusted and never an outcome. Neither its creation time
        nor the cause or timing of owner loss is asserted by this category.
        """
        from rtb.orchestrator.bootstrap import resolve_pipeline_jobs_root
        from rtb.orchestrator.staged_recovery import (
            _argument,
            _report_evidence,
            _report_manifest,
            _validate_failed_job,
        )
        from rtb.owned_process import OwnedProcessLauncher

        try:
            job = OperatorJobRepository(self._conn).get(proof["failure_authority"]["job_id"])
            dispatch = self.get_dispatch(dispatch_id)
            identity = json.loads(dispatch.identity_json)
            attempt = self._conn.execute(
                "SELECT attempt_id,execution_claim_token,execution_claimed_at_utc "
                "FROM professional_stage_attempts WHERE candidate_id=? AND stage=? AND ordinal=?",
                (dispatch.candidate_id, identity["professional_stage"],
                 identity["professional_ordinal"]),
            ).fetchone()
            claim_sha = hashlib.sha256(attempt[1].encode()).hexdigest()
            staged_claim = self._conn.execute(
                "SELECT claimed_at_utc FROM staged_attempt_claims WHERE dispatch_id=?",
                (dispatch_id,),
            ).fetchone()
            database_row = self._conn.execute("PRAGMA database_list").fetchone()
            database = (Path(database_row[2]) if database_row and database_row[2]
                        else Path(_argument(job.arguments, "--db")))
            kind, _ = _validate_failed_job(
                job, candidate_id=job.candidate_public_id, campaign_id=job.campaign_public_id,
                dispatch_id=dispatch_id, database=database,
                staged_claimed_at=staged_claim[0], professional_claimed_at=attempt[2],
                conn=self._conn,
            )
            if kind != "owner_lost_untrusted_report":
                raise ValueError("job lacks lost-owner authority")
            bound = self._conn.execute(
                "SELECT 1 FROM professional_execution_claim_bindings b "
                "JOIN professional_execution_claim_epochs e ON e.attempt_id=b.attempt_id "
                "AND e.claim_sha256=b.claim_sha256 AND e.attribution_kind='operator_job' "
                "JOIN professional_claim_dispatch_state s ON s.epoch_id=e.epoch_id AND s.entered=1 "
                "WHERE b.attempt_id=? AND b.operator_job_id=? AND b.owner_name=? "
                "AND b.claim_sha256=? AND b.claimed_at_utc=? AND e.claimed_at_utc=b.claimed_at_utc",
                (attempt[0], job.id, job.owner_name, claim_sha, attempt[2]),
            ).fetchone()
            arguments = job.arguments
            for flag in ("--config", "--profile-sha256", "--tick-pin-terminal-dir"):
                if arguments.count(flag) != 1:
                    raise ValueError("job arguments are ambiguous")
            config = Path(arguments[arguments.index("--config") + 1])
            if hashlib.sha256(config.read_bytes()).hexdigest() != arguments[
                arguments.index("--profile-sha256") + 1
            ]:
                raise ValueError("profile changed")
            terminal = Path(arguments[arguments.index("--tick-pin-terminal-dir") + 1]).resolve()
            jobs_root = resolve_pipeline_jobs_root(config)
            work = jobs_root / "professional" / attempt[0]
            names = [line.split("=", 1)[1] for line in
                     (work / "tester.ini").read_text(encoding="utf-16-le").splitlines()
                     if line.startswith("Report=")]
            if len(names) != 1 or not names[0] or Path(names[0]).name != names[0]:
                raise ValueError("ambiguous report")
            paths = (("work/report.htm", work / "report.htm"),
                     (f"terminal/{names[0]}.htm", terminal / f"{names[0]}.htm"))
            observed = [name for name, path in paths if path.is_file()]
            if not observed or any(path.is_symlink() for _, path in paths if path.is_file()):
                raise ValueError("report is absent or symlinked")
            blocker, digest = _report_evidence(attempt[0], terminal, jobs_root,
                                               allow_untrusted_report=True)
            report_files = tuple(
                path for path in work.rglob("*")
                if path.is_file() and path.suffix.lower() in {".htm", ".html", ".xml", ".png"}
            )
            terminal_report = terminal / f"{names[0]}.htm"
            if terminal_report.is_file():
                report_files += (terminal_report,)
            manifest = _report_manifest(report_files, work)
            launcher = OwnedProcessLauncher()
            if (
                bound is None or blocker is not None or digest != proof["untrusted_report_sha256"]
                or observed != proof["report_identity"]
                or manifest != proof["untrusted_report_manifest"]
                or launcher.owner_exists(job.owner_name)
                or launcher.owner_exists(f"Global\\rtb-professional-{attempt[0][:16]}")
                or self._conn.execute(
                    "SELECT 1 FROM operator_job_oos_bindings WHERE operator_job_id=?", (job.id,),
                ).fetchone() is not None
            ):
                raise ValueError("report or owner proof differs")
        except Exception as error:
            raise ValueError(
                "lost owner requires an observed untrusted report and dead tree"
            ) from error

    def _require_bound_attestation_report(
        self, dispatch_id: str, proof: dict[str, object],
    ) -> None:
        """Reject report proofs not bound to the exact persisted owned claim."""
        from rtb.owned_process import (
            OwnedProcessLauncher,
            PostRunArtifactEvidence,
            SpawnOriginIdentity,
            owned_artifact_composite_sha256,
        )

        try:
            authority = proof["failure_authority"]
            job_id = authority["job_id"]
            job = self._conn.execute(
                "SELECT stdout,owner_name,arguments_json FROM operator_jobs WHERE id=?", (job_id,),
            ).fetchone()
            payload = json.loads(job[0])
            binding = payload["report_binding"]
            dispatch = self.get_dispatch(dispatch_id)
            identity = json.loads(dispatch.identity_json)
            attempt = self._conn.execute(
                "SELECT attempt_id,identity_json,execution_claim_token,execution_claimed_at_utc "
                "FROM professional_stage_attempts WHERE candidate_id=? AND stage=? AND ordinal=?",
                (dispatch.candidate_id, identity["professional_stage"],
                 identity["professional_ordinal"]),
            ).fetchone()
            claim_sha = hashlib.sha256(attempt[2].encode()).hexdigest()
            claim = self._conn.execute(
                "SELECT 1 FROM professional_execution_claim_bindings b "
                "JOIN professional_execution_claim_epochs e ON e.attempt_id=b.attempt_id "
                "AND e.claim_sha256=b.claim_sha256 AND e.attribution_kind='operator_job' "
                "JOIN professional_claim_dispatch_state s ON s.epoch_id=e.epoch_id AND s.entered=1 "
                "WHERE b.attempt_id=? AND b.operator_job_id=? AND b.owner_name=? "
                "AND b.claim_sha256=? AND b.claimed_at_utc=? AND e.claimed_at_utc=b.claimed_at_utc",
                (attempt[0], job_id, job[1], claim_sha, attempt[3]),
            ).fetchone()
            origin = SpawnOriginIdentity(**json.loads(binding["spawn_origin_json"]))
            artifacts = PostRunArtifactEvidence(**json.loads(binding["artifact_evidence_json"]))
            reservation_sha = hashlib.sha256(attempt[1].encode()).hexdigest()
            arguments = json.loads(job[2])
            if arguments.count("--config") != 1 or arguments.count("--profile-sha256") != 1:
                raise ValueError("profile authority is ambiguous")
            config = Path(arguments[arguments.index("--config") + 1])
            profile_sha = arguments[arguments.index("--profile-sha256") + 1]
            if hashlib.sha256(config.read_bytes()).hexdigest() != profile_sha:
                raise ValueError("profile authority differs")
            from rtb.orchestrator.bootstrap import resolve_pipeline_jobs_root

            report = resolve_pipeline_jobs_root(config) / "professional" / attempt[0] / "report.htm"
            if (
                report.is_symlink() or not report.is_file()
                or Path(binding["report_path"]).resolve() != report.resolve()
                or hashlib.sha256(report.read_bytes()).hexdigest() != artifacts.report_sha256
            ):
                raise ValueError("report bytes or identity differ")
            launcher = OwnedProcessLauncher()
            if not (
                claim is not None
                and not launcher.owner_exists(job[1])
                and not launcher.owner_exists(origin.owner_name)
                and origin.canonical_json() == binding["spawn_origin_json"]
                and artifacts.canonical_json() == binding["artifact_evidence_json"]
                and origin.owner_name == f"Global\\rtb-professional-{attempt[0][:16]}"
                and origin.lease_sha256 == reservation_sha == binding["reservation_sha256"]
                and artifacts.report_sha256 == binding["report_sha256"]
                and artifacts.report_sha256 == proof["untrusted_report_sha256"]
                and owned_artifact_composite_sha256(origin, artifacts)
                == binding["owned_composite_sha256"]
            ):
                raise ValueError("binding mismatch")
        except Exception as error:
            raise ValueError("staged recovery requires an authenticated report binding") from error

    def abandon_and_replace(
        self, dispatch_id: str, proof_json: str, recorded_at_utc: str,
    ) -> StagedDispatchRecord:
        """Sign a proven no-effect abandonment and atomically mint its successor.

        SEALED is intentionally unavailable here: without an authenticated
        outcome and receipt there is no external response that can be sealed.
        """
        if self._conn.in_transaction:
            raise RuntimeError("durable staged recovery requires no active transaction")
        if self._authority is None:
            raise ValueError("staged recovery authority is unavailable")
        proof = self._abandonment_proof(dispatch_id, proof_json)
        original = self.get_dispatch(dispatch_id)
        if original is None:
            raise ValueError("staged dispatch is absent")
        existing = self.replacement_for(dispatch_id)
        if existing is not None:
            row = self._conn.execute(
                "SELECT payload_json FROM staged_attempt_recoveries "
                "WHERE dispatch_id=? AND kind='ABANDONED'", (dispatch_id,),
            ).fetchone()
            if row is None or json.loads(row[0]).get("proof") != proof:
                raise ValueError("staged dispatch was already recovered with different proof")
            replacement = self.get_dispatch(existing)
            assert replacement is not None
            return replacement

        with transaction(self._conn):
            original = self.get_dispatch(dispatch_id)
            assert original is not None
            original_identity = json.loads(original.identity_json)
            if "untrusted_report_sha256" in proof:
                if proof["failure_authority"]["kind"] == "owner_lost_untrusted_report":
                    self._require_lost_untrusted_report(dispatch_id, proof)
                else:
                    self._require_bound_attestation_report(dispatch_id, proof)
                candidate = self._conn.execute(
                    "SELECT campaign_id FROM candidates WHERE id=?", (original.candidate_id,),
                ).fetchone()
                if candidate is None or has_oos_overlapping_professional_attempt(
                    self._conn, candidate[0]
                ) or any(
                    self._conn.execute(query, params).fetchone() for query, params in (
                    ("SELECT 1 FROM oos_results WHERE campaign_id=? OR candidate_id=?",
                     (candidate[0], original.candidate_id)),
                    ("SELECT 1 FROM oos_dispatch_owners WHERE campaign_id=? OR candidate_id=?",
                     (candidate[0], original.candidate_id)),
                    ("SELECT 1 FROM final_oos_owners WHERE campaign_id=? OR candidate_id=?",
                     (candidate[0], original.candidate_id)),
                    ("SELECT 1 FROM final_oos_bindings WHERE campaign_id=? OR candidate_id=?",
                     (candidate[0], original.candidate_id)),
                    ("SELECT 1 FROM operator_job_oos_bindings WHERE operator_job_id=?",
                     (proof["failure_authority"]["job_id"],)),
                    )
                ):
                    raise ValueError("staged recovery cannot abandon OOS authority")
            recovery = self._conn.execute(
                "SELECT 1 FROM staged_attempt_recoveries WHERE dispatch_id=?",
                (dispatch_id,),
            ).fetchone()
            if recovery is not None:
                raise ValueError("staged dispatch was already recovered")
            latest = self._conn.execute(
                "SELECT dispatch_id FROM staged_attempt_dispatches "
                "WHERE candidate_id=? AND stage=? AND point_ordinal=? "
                "ORDER BY attempt_ordinal DESC LIMIT 1",
                (original.candidate_id, original.stage, original.point_ordinal),
            ).fetchone()
            if latest != (dispatch_id,):
                raise ValueError("staged abandonment requires the latest attempt")
            if not self.claimed_uncommitted(dispatch_id):
                raise ValueError("staged abandonment requires a claimed-uncommitted dispatch")
            if self.sealed_outcome(dispatch_id) is not None:
                raise ValueError("authenticated staged outcome must be sealed, not abandoned")
            if (
                proof.get("no_report") is True and original_identity.get("professional_stage")
                and self._linked_claim_has_owner(dispatch_id)
            ):
                self._require_linked_no_report_tree(dispatch_id, proof)
            identity = original_identity
            professional_stage = identity.get("professional_stage")
            professional_ordinal = identity.get("professional_ordinal")
            if (professional_stage is None) != (professional_ordinal is None):
                raise ValueError("staged professional attempt binding is malformed")
            if professional_stage is not None:
                rows = ProfessionalAttemptRepository(
                    self._conn, self._authority
                ).ledger(candidate_id=original.candidate_id, stage=professional_stage).attempts
                linked = [row for row in rows if row.ordinal == professional_ordinal]
                if len(linked) != 1 or not linked[0].evidence_valid:
                    raise ValueError("linked professional attempt is missing or invalid")
                row = linked[0]
                if (
                    row.state != "DISPATCHED"
                    or row.execution_claim_token is None
                    or any(value is not None for value in (
                        row.outcome_json, row.receipt_json, row.receipt_sha256,
                        row.verdict, row.committed_at_utc,
                    ))
                ):
                    raise ValueError("linked professional attempt has authenticated evidence")

            next_ordinal = original.attempt_ordinal + 1
            identity["attempt_ordinal"] = next_ordinal
            if professional_stage is not None:
                identity["professional_ordinal"] = self._professional_ordinal_for_attempt(
                    candidate_id=original.candidate_id, stage=original.stage,
                    point_ordinal=original.point_ordinal, attempt_ordinal=next_ordinal,
                    current_ordinal=professional_ordinal,
                )
            replacement = self._dispatch_record(
                original.candidate_id, original.plan_sha256, original.stage,
                original.point_ordinal, next_ordinal,
                json.dumps(identity, sort_keys=True, separators=(",", ":"), allow_nan=False),
                recorded_at_utc,
            )
            if professional_stage is not None:
                from types import SimpleNamespace

                from rtb.orchestrator.producers import _reservation, _retry_reservation_identity
                from rtb.storage.campaigns import CampaignRepository, CandidateRepository
                from rtb.tester.receipt import ReservationIdentity

                previous = ReservationIdentity(**json.loads(row.identity_json))
                candidate_key = self._conn.execute(
                    "SELECT candidate_id FROM candidates WHERE id=?", (original.candidate_id,),
                ).fetchone()
                if candidate_key is None:
                    raise ValueError("replacement candidate is absent")
                candidate = CandidateRepository(self._conn).get(candidate_key[0])
                campaign = CampaignRepository(self._conn).get_by_row_id(candidate.campaign_id)
                if self._linked_claim_has_owner(dispatch_id):
                    admission = self.classify_attempt_admission(dispatch_id)
                    if (
                        admission.kind is not StagedAttemptAdmissionKind.INCOMPLETE_CLAIMED
                        or admission.attempt_id != row.attempt_id
                    ):
                        raise ValueError("linked professional attempt identity differs")
                    replacement_reservation = _reservation(
                        self._conn, campaign, candidate,
                        SimpleNamespace(
                            code_sha256=previous.code_sha256, period=previous.requested_period,
                        ),
                        json.loads(previous.requested_parameters_json),
                        stage=professional_stage, ordinal=identity["professional_ordinal"],
                        from_date=datetime.fromisoformat(
                            previous.requested_window_from_utc[:10]
                        ).date(),
                        to_date=datetime.fromisoformat(
                            previous.requested_window_to_utc[:10]
                        ).date(),
                    )
                else:
                    replacement_reservation = _retry_reservation_identity(
                        previous, stage=professional_stage,
                        ordinal=identity["professional_ordinal"],
                    )
                if dataclasses.replace(
                    replacement_reservation, attempt_nonce=previous.attempt_nonce,
                ) != previous:
                    raise ValueError("replacement professional authority differs from original")
                existing_attempt = self._conn.execute(
                    "SELECT 1 FROM professional_stage_attempts "
                    "WHERE candidate_id=? AND stage=? AND ordinal=?",
                    (original.candidate_id, professional_stage, identity["professional_ordinal"]),
                ).fetchone()
                if existing_attempt is not None:
                    raise ValueError("replacement professional ordinal already exists")
                try:
                    instant = datetime.fromisoformat(recorded_at_utc.replace("Z", "+00:00"))
                    if instant.tzinfo is None or instant.utcoffset() != UTC.utcoffset(None):
                        raise ValueError("replacement timestamp must be UTC")
                    dispatched_at = instant.strftime(CANONICAL_UTC_FORMAT)
                except (TypeError, ValueError):
                    if self._linked_claim_has_owner(dispatch_id):
                        raise ValueError("replacement timestamp must be canonical UTC") from None
                    # Preserve historical direct-CLI recovery's existing proof path.
                    dispatched_at = recorded_at_utc
                ProfessionalAttemptRepository(self._conn, self._authority).reserve(
                    candidate_id=original.candidate_id, stage=professional_stage,
                    ordinal=identity["professional_ordinal"], identity=replacement_reservation,
                    dispatched_at_utc=dispatched_at,
                )
            material = self._abandonment_material(original, replacement, proof)
            payload_json = json.dumps(
                {**material, "authority_sha256": self._authority.sign(_json_bytes(material))},
                sort_keys=True, separators=(",", ":"), allow_nan=False,
            )
            self._conn.execute(
                "INSERT INTO staged_attempt_dispatches VALUES (?,?,?,?,?,?,?,?,?,?)",
                dataclasses.astuple(replacement),
            )
            self._conn.execute(
                "INSERT INTO staged_attempt_recoveries VALUES (?,?,?,?,?,?,?)",
                (dispatch_id, 1, "ABANDONED", payload_json,
                 hashlib.sha256(payload_json.encode()).hexdigest(),
                 replacement.dispatch_id, recorded_at_utc),
            )
        return self._validated_dispatch(replacement)

    def abandon(
        self, dispatch_id: str, proof_json: str, recorded_at_utc: str
    ) -> StagedDispatchRecord:
        del dispatch_id, proof_json, recorded_at_utc
        raise ValueError("bare staged abandonment is unsupported; use abandon_and_replace")

    def replacement_for(self, dispatch_id: str) -> str | None:
        original = self.get_dispatch(dispatch_id)
        if original is None:
            raise ValueError("staged dispatch is absent")
        rows = self._conn.execute(
            "SELECT ordinal,kind,payload_json,payload_sha256,replacement_dispatch_id "
            "FROM staged_attempt_recoveries WHERE dispatch_id=? ORDER BY ordinal",
            (dispatch_id,),
        ).fetchall()
        if not rows or rows[0][1] != "ABANDONED":
            return None
        if len(rows) != 1 or rows[0][0] != 1 or self._authority is None:
            raise ValueError("staged abandonment recovery is not authentic")
        _ordinal, _kind, payload_json, payload_sha, replacement_id = rows[0]
        replacement = self.get_dispatch(replacement_id)
        if replacement is None:
            raise ValueError("staged abandonment recovery is not authentic")
        try:
            payload = json.loads(payload_json)
            signature = payload.pop("authority_sha256")
            proof = payload["proof"]
            self._abandonment_proof(dispatch_id, json.dumps(
                proof, sort_keys=True, separators=(",", ":"), allow_nan=False,
            ))
            expected = self._abandonment_material(original, replacement, proof)
        except (KeyError, TypeError, ValueError, json.JSONDecodeError) as exc:
            raise ValueError("staged abandonment recovery is malformed") from exc
        if (
            replacement.attempt_ordinal != original.attempt_ordinal + 1
            or replacement.candidate_id != original.candidate_id
            or replacement.stage != original.stage
            or replacement.point_ordinal != original.point_ordinal
            or hashlib.sha256(payload_json.encode()).hexdigest() != payload_sha
            or payload != expected
            or not isinstance(signature, str)
            or not self._authority.verify(_json_bytes(payload), signature)
        ):
            raise ValueError("staged abandonment recovery is not authentic")
        return replacement.dispatch_id

    def append_promotion(
        self, candidate_id: int, plan_sha256: str, screening_root_sha256: str,
        policy_json: str, shortlist_json: str, promotion_sha256: str,
        recorded_at_utc: str,
    ) -> None:
        _canonical_document(policy_json, "promotion policy")
        _canonical_document(shortlist_json, "promotion shortlist")
        existing = self._conn.execute(
            "SELECT plan_sha256,screening_root_sha256,policy_json,shortlist_json,"
            "promotion_sha256 FROM staged_promotions WHERE candidate_id=?",
            (candidate_id,),
        ).fetchone()
        values = (plan_sha256, screening_root_sha256, policy_json, shortlist_json,
                  promotion_sha256)
        if existing is not None:
            if tuple(existing) != values:
                raise ValueError("staged promotion authority is immutable")
            return
        try:
            with transaction(self._conn):
                self._conn.execute(
                    "INSERT INTO staged_promotions VALUES (?,?,?,?,?,?,?)",
                    (candidate_id, *values, recorded_at_utc),
                )
        except sqlite3.IntegrityError as exc:
            existing = self._conn.execute(
                "SELECT plan_sha256,screening_root_sha256,policy_json,shortlist_json,"
                "promotion_sha256 FROM staged_promotions WHERE candidate_id=?",
                (candidate_id,),
            ).fetchone()
            if existing is not None and tuple(existing) == values:
                return
            raise ValueError("staged promotion authority conflicts with its lineage") from exc

    def _storage_safe_authenticated_ranking(
        self, dispatch: StagedDispatchRecord, *, objective_name: str, minimum_trades: int,
    ) -> dict[str, object]:
        """Validate a decisive ranking without crossing into the tester package."""
        saved = self.outcome(dispatch.dispatch_id)
        if saved is None or saved[0] != "PASS" or saved[2] is None:
            raise ValueError("authenticated staged ranking evidence is unavailable")
        try:
            payload = json.loads(saved[1])
            identity = json.loads(dispatch.identity_json)
            attempt_id = payload["attempt_id"]
            stage = identity["professional_stage"]
            if not isinstance(attempt_id, str) or not isinstance(stage, str):
                raise ValueError("staged ranking attempt binding is malformed")
            attempt = ProfessionalAttemptRepository(self._conn, self._authority).get(attempt_id)
            if (
                attempt is None or attempt.candidate_id != dispatch.candidate_id
                or attempt.stage != stage
                or not professional_attempt_snapshot_is_authenticated(attempt, self._authority)
            ):
                raise ValueError("staged ranking attempt is not authenticated")
            snapshot = ExecutionReceiptSnapshot.from_json(saved[2])
            reservation = json.loads(snapshot.reservation_identity_json or "")
            attempt_outcome = json.loads(attempt.outcome_json or "")
            metrics = {
                "max_drawdown": attempt_outcome["max_drawdown"],
                "net_profit": attempt_outcome["net_profit"],
                "total_trades": attempt_outcome["total_trades"],
            }
            expected_parameters = json.dumps(
                identity["parameters"], sort_keys=True, separators=(",", ":"), allow_nan=False,
            )
            expected = {
                "attempt_id": attempt_id,
                "attempt_outcome_sha256": hashlib.sha256(
                    (attempt.outcome_json or "").encode()
                ).hexdigest(),
                "metrics": metrics,
                "receipt_sha256": attempt.receipt_sha256,
                "reservation_sha256": snapshot.reservation_identity_sha256,
            }
            if any(payload.get(key) != value for key, value in expected.items()) or (
                attempt.receipt_json != saved[2]
                or reservation.get("requested_parameters_json") != expected_parameters
                or reservation.get("requested_window_from_utc") != identity.get("window_from_utc")
                or reservation.get("requested_window_to_utc") != identity.get("window_to_utc")
                or reservation.get("requested_profile_sha256") != identity.get("profile_sha256")
            ):
                raise ValueError("staged ranking reservation binding differs")
            net = float(metrics["net_profit"])
            drawdown = float(metrics["max_drawdown"])
            trades = int(metrics["total_trades"])
            if objective_name == "net_profit_over_max_drawdown":
                computed = (
                    net / drawdown
                    if trades >= minimum_trades and net > 0 and drawdown > 0
                    else None
                )
            elif objective_name == "net_profit":
                computed = net
            else:
                raise ValueError("unsupported staged ranking objective")
            if computed is None:
                valid = payload.get("objective") is None and payload.get("selectable") is False
            else:
                valid = (
                    Decimal(str(payload.get("objective"))) == Decimal(str(computed))
                    and payload.get("selectable") is True
                )
            if not valid:
                raise ValueError("staged ranking objective differs from authenticated metrics")
            return payload
        except (
            InvalidOperation, KeyError, TypeError, ValueError, json.JSONDecodeError,
            ZeroDivisionError,
        ) as exc:
            raise ValueError("authenticated staged ranking binding is malformed") from exc

    def _raw_dispatches(self, candidate_id: int) -> tuple[StagedDispatchRecord, ...]:
        """Read persisted dispatch rows without authority validation for forensic projection."""
        rows = self._conn.execute(
            "SELECT dispatch_id,candidate_id,plan_sha256,stage,point_ordinal,attempt_ordinal,"
            "identity_json,identity_sha256,search_cost_charge,dispatched_at_utc "
            "FROM staged_attempt_dispatches WHERE candidate_id=? "
            "ORDER BY stage,point_ordinal,attempt_ordinal", (candidate_id,),
        ).fetchall()
        return tuple(StagedDispatchRecord(*row) for row in rows)

    def _stored_outcome(self, dispatch_id: str) -> tuple[str, str, str | None] | None:
        return self._conn.execute(
            "SELECT status,outcome_json,receipt_json FROM staged_attempt_outcomes "
            "WHERE dispatch_id=?", (dispatch_id,),
        ).fetchone()

    def _stored_replacement(self, dispatch_id: str) -> str | None:
        row = self._conn.execute(
            "SELECT replacement_dispatch_id FROM staged_attempt_recoveries "
            "WHERE dispatch_id=?", (dispatch_id,),
        ).fetchone()
        return row[0] if row is not None else None

    def funnel_search_cost(
        self, candidate_id: int, *, include_final_oos: bool = True
    ) -> dict[str, object]:
        """Project authenticated funnel search breadth without changing decision evidence."""
        from rtb.exploratory_receipt_snapshot import ExploratoryReceiptSnapshot
        from rtb.optimization.models import FunnelSelectionResult
        from rtb.optimization.staged_reconstruction import reconstruct_funnel_promotion

        unavailable: dict[str, object] = {
            "source": "funnel-grid", "status": "unavailable", "reason": None,
            "trial_count": None, "selection_counts": {}, "validation_counts": {},
        }
        try:
            plan = self.get_plan(candidate_id)
            if plan is None:
                raise ValueError("funnel plan is unavailable")
            document = json.loads(plan.plan_json)
            if document.get("selection_only") is not True or document.get("schema_version") != 3:
                raise ValueError("funnel selection plan is invalid")
            promotion = self._conn.execute(
                "SELECT plan_sha256,screening_root_sha256,policy_json,shortlist_json,"
                "promotion_sha256 FROM staged_promotions WHERE candidate_id=?", (candidate_id,),
            ).fetchone()
            selection = self._conn.execute(
                "SELECT promotion_sha256,selection_root_sha256,result_json,result_sha256 "
                "FROM staged_selection_results WHERE candidate_id=?", (candidate_id,),
            ).fetchone()
            if promotion is None or selection is None:
                raise ValueError("funnel selection evidence is unavailable")
            if _canonical_document(selection[2], "funnel selection") != selection[3]:
                raise ValueError("funnel selection digest differs")
            supplied = FunnelSelectionResult(**json.loads(selection[2]))
            dispatches = self.list_dispatches(candidate_id)
            if any(row.stage not in {"SCREENING_MODEL1_M1_OHLC", "WFO_SELECTION_MODEL4"}
                   for row in dispatches):
                raise ValueError("unsupported staged selection category")

            def resolve(stage: str, expected: tuple[int, ...]) -> dict[int, dict[str, object]]:
                rows = [row for row in dispatches if row.stage == stage]
                if {row.point_ordinal for row in rows} != set(expected):
                    raise ValueError("screening dispatch set differs from plan")
                resolved = {}
                for ordinal in expected:
                    history = [row for row in rows if row.point_ordinal == ordinal]
                    for index, row in enumerate(history):
                        claim = self._conn.execute(
                            "SELECT 1 FROM staged_attempt_claims WHERE dispatch_id=?",
                            (row.dispatch_id,),
                        ).fetchone()
                        if claim is None or row.search_cost_charge != 1:
                            raise ValueError("screening dispatch charge is incomplete")
                        outcome = self._stored_outcome(row.dispatch_id)
                        if outcome is None:
                            if index + 1 == len(history) or self.replacement_for(
                                row.dispatch_id
                            ) != history[index + 1].dispatch_id:
                                raise ValueError("screening retry lineage is incomplete")
                            continue
                        payload = json.loads(outcome[1])
                        if payload.get("dispatch_id") != row.dispatch_id or outcome[2] is None:
                            raise ValueError("screening outcome binding is incomplete")
                        receipt = ExploratoryReceiptSnapshot.from_json(outcome[2])
                        identity = json.loads(row.identity_json)
                        reservation = json.loads(receipt.reservation_json)
                        if (receipt.dispatch_id != row.dispatch_id
                                or receipt.plan_sha256 != plan.plan_sha256
                                or reservation.get("parameters_json") != json.dumps(
                                    identity.get("parameters"), sort_keys=True,
                                    separators=(",", ":"),
                                )):
                            raise ValueError("screening receipt binding differs")
                        if index + 1 == len(history):
                            if outcome[0] != "PASS":
                                raise ValueError("screening terminal outcome is incomplete")
                            resolved[ordinal] = payload
                return resolved

            _, promoted = reconstruct_funnel_promotion(
                plan_json=plan.plan_json, plan_sha256=plan.plan_sha256,
                promotion_row=tuple(promotion), resolve=resolve,
            )
            winner = promoted.shortlist[0]
            expected = FunnelSelectionResult(
                plan.plan_sha256, promoted.canonical_sha256(), winner.ordinal,
                winner.parameters_json,
                hashlib.sha256(promoted.canonical_json().encode()).hexdigest(),
            )
            if (supplied != expected or selection[0] != expected.promotion_sha256
                    or selection[1] != expected.selection_root_sha256):
                raise ValueError("funnel selection root differs")
            calibration = self._conn.execute(
                "SELECT outcome,selected_shortlist_position FROM funnel_calibration_results "
                "WHERE candidate_id=?", (candidate_id,),
            ).fetchone()
            if calibration is None:
                raise ValueError("funnel revalidation evidence is unavailable")
            ledger = ProfessionalAttemptRepository(self._conn, self._authority).ledger(
                candidate_id=candidate_id, stage="winner-revalidation", snapshot_only=True,
            )
            if not ledger.complete:
                raise ValueError("funnel revalidation attempts are incomplete")
            rows = self._conn.execute(
                "SELECT shortlist_position,model1_ordinal,parameters_json,professional_attempt_id,"
                "verdict,receipt_sha256 FROM decisive_revalidation_attempts "
                "WHERE candidate_id=? ORDER BY shortlist_position", (candidate_id,),
            ).fetchall()
            if not rows or len(rows) > len(promoted.shortlist):
                raise ValueError("funnel revalidation shortlist is incomplete")
            by_id = {attempt.attempt_id: attempt for attempt in ledger.attempts}
            for position in range(1, len(rows) + 1):
                history = [attempt for attempt in ledger.attempts
                           if attempt.shortlist_position == position]
                if ([attempt.retry_ordinal for attempt in history]
                        != list(range(1, len(history) + 1))
                        or not history or history[-1].attempt_id != rows[position - 1][3]
                        or any(json.loads(attempt.identity_json).get("requested_parameters_json")
                               != rows[position - 1][2] for attempt in history)):
                    raise ValueError("funnel revalidation retry binding differs")
            for index, row in enumerate(rows):
                position, ordinal, parameters, attempt_id, verdict, receipt = row
                point = promoted.shortlist[index]
                attempt = by_id.get(attempt_id)
                if (position != index + 1 or ordinal != point.ordinal
                        or parameters != point.parameters_json or attempt is None
                        or attempt.shortlist_position != position
                        or attempt.receipt_sha256 != receipt
                        or verdict not in {"PASS", "FAIL"}):
                    raise ValueError("funnel revalidation shortlist binding differs")
            expected_verdicts = {
                "FIRST_PASS": ["PASS"], "SECOND_PASS": ["FAIL", "PASS"],
                "NONE_PASS": ["FAIL"] * len(promoted.shortlist),
            }
            if ([row[4] for row in rows] != expected_verdicts.get(calibration[0])
                    or calibration[1] != (len(rows) if calibration[0] != "NONE_PASS" else None)
                    or any(attempt.shortlist_position not in range(1, len(rows) + 1)
                           for attempt in ledger.attempts)):
                raise ValueError("funnel revalidation outcome differs")
            wfo_rows = [row for row in dispatches if row.stage == "WFO_SELECTION_MODEL4"]
            if not wfo_rows and (
                self._conn.execute(
                    "SELECT 1 FROM professional_stage_attempts "
                    "WHERE candidate_id=? AND stage LIKE 'wfo-train-%' LIMIT 1", (candidate_id,),
                ).fetchone()
                or self._conn.execute(
                    "SELECT 1 FROM true_walk_forward_checkpoints "
                    "WHERE candidate_id=? AND kind='PLAN' LIMIT 1", (candidate_id,),
                ).fetchone()
            ):
                raise ValueError("WFO selection plan or professional attempts cannot be bound")
            if wfo_rows:
                checkpoint = self._conn.execute(
                    "SELECT payload_json FROM true_walk_forward_checkpoints "
                    "WHERE candidate_id=? AND kind='PLAN'", (candidate_id,),
                ).fetchone()
                if checkpoint is None:
                    raise ValueError("WFO selection plan is unavailable")
                folds = json.loads(checkpoint[0])["folds"]
                expected_wfo = {(fold_index, fold_index * len(fold["trials"]) + ordinal)
                                for fold_index, fold in enumerate(folds)
                                for ordinal in range(len(fold["trials"]))}
                actual_wfo = {(json.loads(row.identity_json)["fold_index"], row.point_ordinal)
                              for row in wfo_rows}
                if not expected_wfo or actual_wfo != expected_wfo:
                    raise ValueError("WFO selection dispatch set is incomplete")
                linked_wfo_attempts: set[str] = set()
                for fold_index, ordinal in expected_wfo:
                    history = [row for row in wfo_rows if row.point_ordinal == ordinal
                               and json.loads(row.identity_json)["fold_index"] == fold_index]
                    for index, row in enumerate(history):
                        claim = self._conn.execute(
                            "SELECT 1 FROM staged_attempt_claims WHERE dispatch_id=?",
                            (row.dispatch_id,),
                        ).fetchone()
                        if claim is None or row.search_cost_charge != 1:
                            raise ValueError("WFO selection dispatch charge is incomplete")
                        outcome = self._stored_outcome(row.dispatch_id)
                        if outcome is None:
                            if (index + 1 == len(history)
                                    or self.replacement_for(row.dispatch_id)
                                    != history[index + 1].dispatch_id):
                                raise ValueError("WFO selection retry lineage is incomplete")
                            continue
                        identity = json.loads(row.identity_json)
                        payload = self._storage_safe_authenticated_ranking(
                            row, objective_name=identity["objective_name"],
                            minimum_trades=identity["minimum_trades"],
                        )
                        linked_wfo_attempts.add(payload["attempt_id"])
                persisted_wfo = {
                    row[0] for row in self._conn.execute(
                        "SELECT attempt_id FROM professional_stage_attempts "
                        "WHERE candidate_id=? AND stage LIKE 'wfo-train-%'", (candidate_id,),
                    ).fetchall()
                }
                if linked_wfo_attempts != persisted_wfo:
                    raise ValueError("WFO selection professional attempts cannot be bound")
            validation_filter = (
                "(stage LIKE 'wfo-validate-%' OR stage='final-oos')"
                if include_final_oos else "stage LIKE 'wfo-validate-%'"
            )
            stages = self._conn.execute(
                "SELECT stage,COUNT(*) FROM professional_stage_attempts WHERE candidate_id=? "
                f"AND {validation_filter} GROUP BY stage", (candidate_id,),
            ).fetchall()
            validation = {"wfo_validation_model4": 0, "final_oos_model4": 0}
            for stage, count in stages:
                validated = ProfessionalAttemptRepository(self._conn, self._authority).ledger(
                    candidate_id=candidate_id, stage=stage, snapshot_only=True,
                )
                if not validated.complete or len(validated.attempts) != count:
                    raise ValueError(f"{stage} validation attempts cannot be authenticated")
                validation["final_oos_model4" if stage == "final-oos"
                           else "wfo_validation_model4"] += count
            counts = {"screening_model1_m1_ohlc": len(dispatches) - len(wfo_rows),
                      "winner_revalidation_model4": len(ledger.attempts)}
            if wfo_rows:
                counts["wfo_selection_model4"] = len(wfo_rows)
            return {"source": "funnel-grid", "status": "complete", "reason": None,
                    "trial_count": sum(counts.values()), "selection_counts": counts,
                    "validation_counts": validation}
        except (
            AttributeError, IndexError, KeyError, TypeError, ValueError, json.JSONDecodeError
        ) as exc:
            return {**unavailable, "reason": str(exc) or "funnel evidence is invalid"}

    def lineage_snapshot_storage_safe(self, candidate_id: int) -> dict[str, object] | None:
        """Project staged evidence using only persisted canonical and signed material.

        This is intentionally independent of the typed orchestrator path: it validates
        receipt bindings and HMAC-authenticated professional attempts without importing
        ``rtb.tester`` or ``rtb.campaign``.
        """
        from rtb.exploratory_receipt_snapshot import ExploratoryReceiptSnapshot
        from rtb.optimization.models import StagedOptimizationResult
        from rtb.optimization.staged_reconstruction import reconstruct_staged_result

        plan = self.get_plan(candidate_id)
        if plan is None:
            return None
        categories = {
            "SCREENING_MODEL1_M1_OHLC": "screening_model1_m1_ohlc",
            "DECISIVE_MODEL4": "decisive_model4",
            "WFO_SELECTION_MODEL4": "wfo_selection_model4",
        }
        counts = {category: 0 for category in categories.values()}
        attempts: list[dict[str, object]] = []
        root_material: dict[str, list[dict[str, object]]] = {
            category: [] for category in categories.values()
        }
        promotion = self._conn.execute(
            "SELECT plan_sha256,screening_root_sha256,policy_json,shortlist_json,"
            "promotion_sha256 FROM staged_promotions WHERE candidate_id=?", (candidate_id,),
        ).fetchone()
        decisive = self._conn.execute(
            "SELECT promotion_sha256,decisive_root_sha256,result_json,result_sha256 "
            "FROM staged_decisive_results WHERE candidate_id=?", (candidate_id,),
        ).fetchone()
        roots: dict[str, str | None] = {
            "staged_plan_sha256": plan.plan_sha256,
            "screening_root_sha256": promotion[1] if promotion else None,
            "promotion_sha256": promotion[4] if promotion else None,
            "decisive_root_sha256": decisive[1] if decisive else None,
        }
        # Every recognized persisted dispatch is projected before integrity checks.
        # A corrupt predecessor must not erase later spent-search evidence.
        dispatches = self._raw_dispatches(candidate_id)
        for dispatch in dispatches:
            category = categories.get(dispatch.stage)
            if category is None:
                continue
            outcome = self._stored_outcome(dispatch.dispatch_id)
            replacement = self._stored_replacement(dispatch.dispatch_id)
            status = outcome[0] if outcome else "ABANDONED" if replacement else "CLAIMED"
            evidence = {
                "attempt_ordinal": dispatch.attempt_ordinal,
                "category": category,
                "dispatch_id": dispatch.dispatch_id,
                "identity_sha256": dispatch.identity_sha256,
                "point_ordinal": dispatch.point_ordinal,
                "outcome_sha256": hashlib.sha256(outcome[1].encode()).hexdigest()
                if outcome else None,
                "receipt_sha256": hashlib.sha256(outcome[2].encode()).hexdigest()
                if outcome is not None and outcome[2] is not None else None,
                "search_cost_charge": dispatch.search_cost_charge,
                "status": status,
            }
            attempts.append(evidence)
            counts[category] += dispatch.search_cost_charge
            root_material[category].append(evidence)
        complete = True
        try:
            if promotion is None or decisive is None:
                raise ValueError("staged terminal roots are absent")
            if promotion[0] != plan.plan_sha256:
                raise ValueError("staged promotion plan binding differs")
            _canonical_document(promotion[2], "promotion policy")
            _canonical_document(promotion[3], "promotion shortlist")
            if _canonical_document(decisive[2], "decisive result") != decisive[3]:
                raise ValueError("decisive result digest differs")
            supplied = StagedOptimizationResult(**json.loads(decisive[2]))
            # The reconstruction below checks promotion/root binding after all
            # dispatch evidence has been projected, preserving useful tamper
            # diagnostics instead of erasing the authenticated attempt list.

            for dispatch in dispatches:
                category = categories.get(dispatch.stage)
                outcome = self._stored_outcome(dispatch.dispatch_id)
                claim = self._conn.execute(
                    "SELECT claim_token FROM staged_attempt_claims WHERE dispatch_id=?",
                    (dispatch.dispatch_id,),
                ).fetchone()
                replacement = self._stored_replacement(dispatch.dispatch_id)
                status = outcome[0] if outcome else "ABANDONED" if replacement else "CLAIMED"
                if category is None or claim is None or (outcome is None and replacement is None):
                    raise ValueError("staged dispatch is incomplete")
                if category is None:
                    continue
                evidence = {
                    "attempt_ordinal": dispatch.attempt_ordinal,
                    "category": category,
                    "dispatch_id": dispatch.dispatch_id,
                    "identity_sha256": dispatch.identity_sha256,
                    "point_ordinal": dispatch.point_ordinal,
                    "outcome_sha256": None,
                    "receipt_sha256": None,
                    "search_cost_charge": dispatch.search_cost_charge,
                    "status": status,
                }
                if outcome is not None:
                    payload = json.loads(outcome[1])
                    if payload.get("dispatch_id") != dispatch.dispatch_id or outcome[2] is None:
                        raise ValueError("staged outcome dispatch binding differs")
                    receipt_sha256 = hashlib.sha256(outcome[2].encode()).hexdigest()
                    if dispatch.stage == "SCREENING_MODEL1_M1_OHLC":
                        receipt = ExploratoryReceiptSnapshot.from_json(outcome[2])
                        identity = json.loads(dispatch.identity_json)
                        reservation = json.loads(receipt.reservation_json)
                        if (
                            receipt.dispatch_id != dispatch.dispatch_id
                            or receipt.plan_sha256 != plan.plan_sha256
                            or reservation.get("parameters_json") != json.dumps(
                                identity.get("parameters"), sort_keys=True, separators=(",", ":"),
                            )
                        ):
                            raise ValueError("screening receipt reservation binding differs")
                    else:
                        snapshot = ExecutionReceiptSnapshot.from_json(outcome[2])
                        if snapshot.canonical_sha256 != receipt_sha256:
                            raise ValueError("decisive receipt digest differs")
                        linked = self._conn.execute(
                            "SELECT attempt_id FROM professional_stage_attempts "
                            "WHERE candidate_id=? "
                            "AND receipt_sha256=?", (candidate_id, receipt_sha256),
                        ).fetchone()
                        if linked is None:
                            raise ValueError("staged receipt has no authenticated attempt")
                        attempt = ProfessionalAttemptRepository(
                            self._conn, self._authority
                        ).get(linked[0])
                        if attempt is None or not professional_attempt_snapshot_is_authenticated(
                            attempt, self._authority
                        ):
                            raise ValueError("staged receipt attempt is not authenticated")
                        if (
                            snapshot.reservation_identity_json != attempt.identity_json
                            or snapshot.reservation_identity_sha256
                            != hashlib.sha256(attempt.identity_json.encode()).hexdigest()
                        ):
                            raise ValueError("decisive receipt reservation binding differs")
                        if (
                            dispatch.stage == "WFO_SELECTION_MODEL4"
                            and payload.get("attempt_id") != attempt.attempt_id
                        ):
                            raise ValueError("WFO search outcome attempt binding differs")
                    evidence["outcome_sha256"] = hashlib.sha256(outcome[1].encode()).hexdigest()
                    evidence["receipt_sha256"] = receipt_sha256
                # Projection rows were built before validation; this temporary
                # validation shape intentionally has no projection authority.
                del evidence

            def resolve(stage: str, expected: tuple[int, ...]) -> dict[int, dict[str, object]]:
                rows = [row for row in self.list_dispatches(candidate_id) if row.stage == stage]
                if {row.point_ordinal for row in rows} != set(expected):
                    raise ValueError("staged dispatch set differs from frozen plan")
                resolved_rows: dict[int, dict[str, object]] = {}
                for ordinal in expected:
                    history = [row for row in rows if row.point_ordinal == ordinal]
                    for index, older in enumerate(history[:-1]):
                        if self.outcome(older.dispatch_id) is None and (
                            self.replacement_for(older.dispatch_id)
                            != history[index + 1].dispatch_id
                        ):
                            raise ValueError("staged retry lineage is incomplete")
                    final = history[-1]
                    outcome = self.outcome(final.dispatch_id)
                    if outcome is None or outcome[0] != "PASS" or outcome[2] is None:
                        raise ValueError("staged terminal evidence is incomplete")
                    payload = json.loads(outcome[1])
                    if stage != "SCREENING_MODEL1_M1_OHLC":
                        identity = json.loads(final.identity_json)
                        objective_name = identity.get("objective_name")
                        minimum_trades = identity.get("minimum_trades")
                        if (
                            not isinstance(objective_name, str)
                            or not isinstance(minimum_trades, int)
                        ):
                            raise ValueError("staged ranking policy binding is malformed")
                        payload = self._storage_safe_authenticated_ranking(
                            final, objective_name=objective_name, minimum_trades=minimum_trades,
                        )
                    resolved_rows[ordinal] = payload
                return resolved_rows

            reconstruct_staged_result(
                plan_json=plan.plan_json, plan_sha256=plan.plan_sha256,
                promotion_row=tuple(promotion), supplied=supplied, resolve=resolve,
            )
            if (
                decisive[0] != promotion[4]
                or supplied.promotion_sha256 != promotion[4]
                or supplied.decisive_root_sha256 != decisive[1]
            ):
                raise ValueError("staged terminal roots contradict")
        except (AttributeError, KeyError, TypeError, ValueError, json.JSONDecodeError):
            complete = False

        roots["wfo_selection_root_sha256"] = _canonical_document(
            json.dumps(
                root_material["wfo_selection_model4"], sort_keys=True, separators=(",", ":")
            ),
            "WFO selection root",
        )
        validation: list[dict[str, object]] = []
        validation_counts = {"wfo_validation_model4": 0, "final_oos_model4": 0}
        for attempt_id, stage, state, outcome_json, receipt_sha256 in self._conn.execute(
            "SELECT attempt_id,stage,state,outcome_json,receipt_sha256 FROM "
            "professional_stage_attempts WHERE candidate_id=? AND "
            "(stage LIKE 'wfo-validate-%' OR stage=?) ORDER BY stage,ordinal",
            (candidate_id, FinalOosRepository.STAGE),
        ).fetchall():
            category = (
                "final_oos_model4"
                if stage == FinalOosRepository.STAGE
                else "wfo_validation_model4"
            )
            validation_counts[category] += 1
            attempt = ProfessionalAttemptRepository(self._conn, self._authority).get(attempt_id)
            if (
                state != "COMMITTED"
                or outcome_json is None
                or receipt_sha256 is None
                or attempt is None
                or not professional_attempt_snapshot_is_authenticated(attempt, self._authority)
            ):
                complete = False
            validation.append({
                "attempt_id": attempt_id, "category": category,
                "receipt_sha256": receipt_sha256, "state": state,
            })
        roots["validation_root_sha256"] = hashlib.sha256(
            json.dumps(validation, sort_keys=True, separators=(",", ":")).encode()
        ).hexdigest()
        return {
            "attempts": attempts, "categories": counts,
            "integrity": "PASS" if complete else "INCONCLUSIVE",
            "policy": json.loads(promotion[2]) if complete and promotion else None,
            "roots": roots, "selection_total": sum(counts.values()),
            "shortlist": json.loads(promotion[3]) if complete and promotion else None,
            "validation_counts": validation_counts,
        }

    # Retain the explicit adjective form for storage callers that do not know
    # the historical method ordering.
    storage_safe_lineage_snapshot = lineage_snapshot_storage_safe

    def lineage_snapshot(self, candidate_id: int) -> dict[str, object] | None:
        """Revalidate and project complete categorized v2 search evidence."""
        from rtb.campaign.staged_optimization_gate import reconstruct_staged_optimization
        from rtb.optimization.models import StagedOptimizationResult
        from rtb.tester.exploratory import (
            ExploratoryExecutionReceipt,
            ExploratoryReservation,
        )
        from rtb.tester.receipt import TesterExecutionReceipt

        storage_snapshot = self.lineage_snapshot_storage_safe(candidate_id)
        if storage_snapshot is None:
            return None
        # The storage-safe pass owns the complete forensic projection.  A typed
        # tester failure may only lower integrity; it must never recalculate or
        # erase persisted attempt/category/search-cost evidence.
        if storage_snapshot["integrity"] != "PASS":
            return storage_snapshot
        plan = self.get_plan(candidate_id)
        assert plan is not None
        complete = _canonical_document(plan.plan_json, "staged plan") == plan.plan_sha256
        promotion = self._conn.execute(
            "SELECT screening_root_sha256,policy_json,shortlist_json,promotion_sha256 "
            "FROM staged_promotions WHERE candidate_id=?", (candidate_id,),
        ).fetchone()
        decisive = self._conn.execute(
            "SELECT promotion_sha256,decisive_root_sha256,result_json,result_sha256 "
            "FROM staged_decisive_results WHERE candidate_id=?", (candidate_id,),
        ).fetchone()
        roots: dict[str, str | None] = {
            "staged_plan_sha256": plan.plan_sha256,
            "screening_root_sha256": promotion[0] if promotion else None,
            "promotion_sha256": promotion[3] if promotion else None,
            "decisive_root_sha256": decisive[1] if decisive else None,
        }
        try:
            if promotion is None or decisive is None:
                raise ValueError("staged terminal roots are absent")
            _canonical_document(promotion[1], "promotion policy")
            _canonical_document(promotion[2], "promotion shortlist")
            if _canonical_document(decisive[2], "decisive result") != decisive[3]:
                raise ValueError("decisive result digest differs")
            decisive_payload = json.loads(decisive[2])
            if (
                decisive[0] != promotion[3]
                or decisive_payload.get("promotion_sha256") != promotion[3]
                or decisive_payload.get("decisive_root_sha256") != decisive[1]
            ):
                raise ValueError("staged terminal roots contradict")
            supplied = StagedOptimizationResult(**decisive_payload)
            reconstruct_staged_optimization(self._conn, candidate_id, supplied)
            # The storage-safe snapshot remains the sole projection authority.
        except (AttributeError, TypeError, ValueError, json.JSONDecodeError):
            complete = False

        categories = {
            "SCREENING_MODEL1_M1_OHLC": "screening_model1_m1_ohlc",
            "DECISIVE_MODEL4": "decisive_model4",
            "WFO_SELECTION_MODEL4": "wfo_selection_model4",
        }
        attempts: list[dict[str, object]] = []
        counts = {category: 0 for category in categories.values()}
        root_material: dict[str, list[dict[str, object]]] = {
            category: [] for category in categories.values()
        }
        for dispatch in self.list_dispatches(candidate_id):
            claim = self._conn.execute(
                "SELECT claim_token FROM staged_attempt_claims WHERE dispatch_id=?",
                (dispatch.dispatch_id,),
            ).fetchone()
            outcome = self.outcome(dispatch.dispatch_id)
            replacement = self.replacement_for(dispatch.dispatch_id)
            category = categories.get(dispatch.stage)
            status = outcome[0] if outcome else "ABANDONED" if replacement else "CLAIMED"
            if category is None or claim is None or (
                outcome is None and replacement is None
            ):
                complete = False
            if category is None:
                continue
            outcome_sha256: str | None = None
            receipt_sha256: str | None = None
            if outcome is not None:
                try:
                    payload = json.loads(outcome[1])
                    if payload.get("dispatch_id") != dispatch.dispatch_id:
                        raise ValueError("staged outcome dispatch binding differs")
                    outcome_sha256 = hashlib.sha256(outcome[1].encode()).hexdigest()
                    if outcome[2] is None:
                        raise ValueError("staged PASS receipt is absent")
                    receipt_sha256 = hashlib.sha256(outcome[2].encode()).hexdigest()
                    if dispatch.stage == "SCREENING_MODEL1_M1_OHLC":
                        raw_receipt = json.loads(outcome[2])
                        receipt = ExploratoryExecutionReceipt(
                            **{
                                **raw_receipt,
                                "reservation": ExploratoryReservation(
                                    **raw_receipt["reservation"]
                                ),
                            }
                        )
                        receipt.require_non_decisive()
                        if receipt.reservation.dispatch_id != dispatch.dispatch_id:
                            raise ValueError("screening receipt dispatch binding differs")
                    else:
                        receipt = TesterExecutionReceipt.from_json(outcome[2])
                        receipt.require_decisive()
                        attempt_row = self._conn.execute(
                            "SELECT attempt_id,stage FROM professional_stage_attempts "
                            "WHERE candidate_id=? AND receipt_sha256=?",
                            (candidate_id, receipt.canonical_sha256()),
                        ).fetchone()
                        if attempt_row is None:
                            raise ValueError("staged receipt has no authenticated attempt")
                        ProfessionalAttemptRepository(self._conn).require_passing_attempt(
                            attempt_id=attempt_row[0], candidate_id=candidate_id,
                            stage=attempt_row[1],
                        )
                        if dispatch.stage == "WFO_SELECTION_MODEL4" and (
                            payload.get("attempt_id") != attempt_row[0]
                        ):
                            raise ValueError("WFO search outcome attempt binding differs")
                except (KeyError, TypeError, ValueError, json.JSONDecodeError):
                    complete = False
            counts[category] += dispatch.search_cost_charge
            evidence = {
                "attempt_ordinal": dispatch.attempt_ordinal,
                "category": category,
                "dispatch_id": dispatch.dispatch_id,
                "identity_sha256": dispatch.identity_sha256,
                "point_ordinal": dispatch.point_ordinal,
                "outcome_sha256": outcome_sha256,
                "receipt_sha256": receipt_sha256,
                "search_cost_charge": dispatch.search_cost_charge,
                "status": status,
            }
            attempts.append(evidence)
            root_material[category].append(evidence)
        wfo_material = _canonical_document(
            json.dumps(root_material["wfo_selection_model4"], sort_keys=True,
                       separators=(",", ":")), "WFO selection root",
        )
        roots["wfo_selection_root_sha256"] = wfo_material

        validation: list[dict[str, object]] = []
        validation_counts = {"wfo_validation_model4": 0, "final_oos_model4": 0}
        rows = self._conn.execute(
            "SELECT attempt_id,stage,state,outcome_json,receipt_sha256 FROM "
            "professional_stage_attempts WHERE candidate_id=? AND "
            "(stage LIKE 'wfo-validate-%' OR stage=?) ORDER BY stage,ordinal",
            (candidate_id, FinalOosRepository.STAGE),
        ).fetchall()
        attempt_repository = ProfessionalAttemptRepository(self._conn)
        for attempt_id, stage, state, outcome_json, receipt_sha256 in rows:
            category = (
                "final_oos_model4" if stage == FinalOosRepository.STAGE
                else "wfo_validation_model4"
            )
            validation_counts[category] += 1
            if state != "COMMITTED" or outcome_json is None or receipt_sha256 is None:
                complete = False
            else:
                try:
                    attempt_repository.require_passing_attempt(
                        attempt_id=attempt_id, candidate_id=candidate_id, stage=stage,
                    )
                except ValueError:
                    complete = False
            validation.append({"attempt_id": attempt_id, "category": category,
                               "receipt_sha256": receipt_sha256, "state": state})
        roots["validation_root_sha256"] = hashlib.sha256(
            json.dumps(validation, sort_keys=True, separators=(",", ":")).encode()
        ).hexdigest()
        return {
            **storage_snapshot,
            "integrity": "PASS" if complete else "INCONCLUSIVE",
        }
