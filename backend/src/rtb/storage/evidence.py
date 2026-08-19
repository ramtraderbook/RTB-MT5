"""Append-only repositories for professional execution and search evidence."""

from __future__ import annotations

import dataclasses
import hashlib
import hmac
import json
import os
import sqlite3
from dataclasses import dataclass
from typing import Protocol

from rtb.audit.window import CANONICAL_UTC_FORMAT, parse_canonical_utc
from rtb.storage.db import transaction

__all__ = [
    "FinalOosRepository",
    "OptimizationTrialRecord", "OptimizationTrialRepository", "OptimizationTrialWrite",
    "ProfessionalAttemptLedger", "ProfessionalAttemptRecord", "ProfessionalAttemptRepository",
    "ProfessionalApprovalEvidenceRecord", "ProfessionalApprovalEvidenceRepository",
    "TesterReceiptRecord", "TesterReceiptRepository",
]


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
@dataclass(frozen=True, slots=True)
class ProfessionalAttemptRecord:
    attempt_id: str
    candidate_id: int
    stage: str
    ordinal: int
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


class ProfessionalAttemptRepository:
    def __init__(
        self, conn: sqlite3.Connection, authority: EvidenceAuthority | None = None,
    ) -> None:
        self._conn = conn
        key = os.environ.get("RTB_PROFESSIONAL_EVIDENCE_KEY")
        self._authority = authority or (HmacEvidenceAuthority(bytes.fromhex(key)) if key else None)
    def has_authority(self) -> bool:
        return self._authority is not None
    def reserve(
        self, *, candidate_id: int, stage: str, ordinal: int, identity: ReservationLike,
        dispatched_at_utc: str,
    ) -> ProfessionalAttemptRecord:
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
                "(attempt_id,candidate_id,stage,ordinal,state,identity_json,dispatched_at_utc) "
                "VALUES (?,?,?,?, 'DISPATCHED',?,?)",
                (attempt_id, candidate_id, stage, ordinal, identity_json, dispatched_at_utc),
            )
        return self.get(attempt_id)  # type: ignore[return-value]
    def reserve_durable(
        self, *, candidate_id: int, stage: str, ordinal: int, identity: ReservationLike,
        dispatched_at_utc: str,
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
        )
    def claim_execution_durable(
        self, attempt_id: str, *, claim_token: str, claimed_at_utc: str,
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
        with transaction(self._conn):
            cursor = self._conn.execute(
                "UPDATE professional_stage_attempts SET execution_claim_token=?,"
                "execution_claimed_at_utc=? WHERE attempt_id=? AND state='DISPATCHED' "
                "AND execution_claim_token IS NULL",
                (claim_token, claimed_at_utc, attempt_id),
            )
            if cursor.rowcount != 1:
                raise ValueError("professional execution claim is already owned or absent")
        return self.get(attempt_id)  # type: ignore[return-value]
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
                    if existing.verdict == "PASS" and not self._evidence_is_valid(existing):
                        raise ValueError(
                            "committed PASS evidence failed authority validation"
                        )
                    return existing
                raise ValueError("attempt is already committed with different evidence")
            prospective = dataclasses.replace(
                existing, state="COMMITTED", outcome_json=canonical_outcome,
                receipt_json=receipt_json, receipt_sha256=receipt_sha256, verdict=verdict,
                committed_at_utc=committed_at_utc,
            )
            if verdict == "PASS":
                if self._authority is None or receipt is None:
                    raise ValueError("passing attempt requires an external evidence authority")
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
            if not self._evidence_is_valid(prospective):
                raise ValueError("professional attempt evidence validation failed")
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
            "SELECT * FROM professional_stage_attempts WHERE attempt_id=?", (attempt_id,),
        ).fetchone()
        return ProfessionalAttemptRecord(*row) if row is not None else None
    def ledger(self, *, candidate_id: int, stage: str) -> ProfessionalAttemptLedger:
        rows = self._conn.execute(
            "SELECT * FROM professional_stage_attempts WHERE candidate_id=? AND stage=? "
            "ORDER BY ordinal",
            (candidate_id, stage),
        ).fetchall()
        raw_attempts = tuple(ProfessionalAttemptRecord(*row) for row in rows)
        attempts = tuple(
            row if self._evidence_is_valid(row) else dataclasses.replace(
                row, verdict="INCONCLUSIVE", evidence_valid=False,
            )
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

    def _evidence_is_valid(self, row: ProfessionalAttemptRecord) -> bool:
        """Revalidate persisted evidence before projecting it as trusted.
        SQLite guards the write-once state machine, but it cannot validate the
        receipt's domain model or its cryptographic bindings.  The typed read
        boundary therefore treats any malformed or non-canonical row as
        inconclusive, including rows written through raw SQL.
        """
        try:
            from rtb.tester.receipt import ReservationIdentity, TesterExecutionReceipt

            identity_payload = json.loads(row.identity_json)
            if not isinstance(identity_payload, dict):
                return False
            receipt = (
                TesterExecutionReceipt.from_json(row.receipt_json)
                if row.state == "COMMITTED" and row.receipt_json is not None else None
            )
            legacy = receipt is not None and receipt.schema_version == 3
            identity = ReservationIdentity(**identity_payload)
            identity.require_complete(legacy=legacy)
            if identity.canonical_json(legacy=legacy) != row.identity_json:
                return False
            basis = json.dumps(
                {"candidate_id": row.candidate_id, "stage": row.stage,
                 "ordinal": row.ordinal, "identity": identity_payload},
                sort_keys=True, separators=(",", ":"),
            )
            if hashlib.sha256(basis.encode()).hexdigest() != row.attempt_id:
                return False
            candidate = self._conn.execute(
                "SELECT candidate_id FROM candidates WHERE id=?", (row.candidate_id,),
            ).fetchone()
            if candidate is None or candidate[0] != identity.candidate_id:
                return False
            if row.state == "DISPATCHED":
                return all(
                    value is None
                    for value in (
                        row.outcome_json, row.receipt_json, row.receipt_sha256,
                        row.verdict, row.committed_at_utc,
                    )
                )
            outcome = json.loads(row.outcome_json or "")
            canonical_outcome = json.dumps(
                outcome, sort_keys=True, separators=(",", ":"),
                ensure_ascii=False, allow_nan=False,
            )
            if not isinstance(outcome, dict) or canonical_outcome != row.outcome_json:
                return False
            if row.verdict not in {"PASS", "FAIL", "INCONCLUSIVE"}:
                return False
            if (
                row.execution_claim_token is None
                or len(row.execution_claim_token) != 64
                or any(char not in "0123456789abcdef" for char in row.execution_claim_token)
                or row.execution_claimed_at_utc is None
                or row.committed_at_utc is None
            ):
                return False
            lifecycle_times = (
                row.dispatched_at_utc, row.execution_claimed_at_utc, row.committed_at_utc,
            )
            lifecycle = tuple(parse_canonical_utc(value) for value in lifecycle_times)
            if (
                list(lifecycle) != sorted(lifecycle)
                or any(moment.strftime(CANONICAL_UTC_FORMAT) != value
                       for moment, value in zip(lifecycle, lifecycle_times, strict=True))
            ):
                return False
            if row.receipt_json is None:
                return row.verdict != "PASS" and row.receipt_sha256 is None
            if row.verdict != "PASS":
                return False
            assert receipt is not None
            receipt.require_decisive()
            signature = outcome.pop("_pass_authority", None)
            times = (row.dispatched_at_utc, row.execution_claimed_at_utc,
                     receipt.recorded_at_utc, row.committed_at_utc)
            parsed = tuple(parse_canonical_utc(value) for value in times if value is not None)
            if (outcome.get("status") != "completed" or len(parsed) != 4
                    or list(parsed) != sorted(parsed)
                    or any(moment.strftime(CANONICAL_UTC_FORMAT) != value
                           for moment, value in zip(parsed, times, strict=True))):
                return False
            plain_outcome = json.dumps(
                outcome, sort_keys=True, separators=(",", ":"),
                ensure_ascii=False, allow_nan=False,
            )
            unsigned = dataclasses.replace(row, outcome_json=plain_outcome)
            return (
                self._authority is not None
                and isinstance(signature, str)
                and self._authority.verify(
                    self._pass_basis(unsigned, outcome, receipt.recorded_at_utc), signature
                ) and receipt.canonical_json() == row.receipt_json
                and receipt.canonical_sha256() == row.receipt_sha256
                and receipt.reservation_identity_json() == row.identity_json
            )
        except (AttributeError, KeyError, TypeError, ValueError):
            return False

    @staticmethod
    def _pass_basis(
        row: ProfessionalAttemptRecord, outcome: dict[str, object], receipt_recorded_at: str,
    ) -> bytes:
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


class FinalOosRepository:
    """Campaign-global final-OOS ownership and append-only recovery evidence."""

    def __init__(
        self, conn: sqlite3.Connection, authority: EvidenceAuthority | None = None
    ) -> None:
        self._conn = conn
        key = os.environ.get("RTB_PROFESSIONAL_EVIDENCE_KEY")
        self._authority = authority or (HmacEvidenceAuthority(bytes.fromhex(key)) if key else None)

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
            stage="final-oos",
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
                "(attempt_id,candidate_id,stage,ordinal,state,identity_json,dispatched_at_utc) "
                "VALUES (?,?,'final-oos',?,'DISPATCHED',?,?)",
                (attempt_id, candidate_id, ordinal, identity_json, dispatched_at_utc),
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
        if attempt is None or attempt.candidate_id != candidate_id or attempt.stage != "final-oos":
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
            stage="final-oos",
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
                "(attempt_id,candidate_id,stage,ordinal,state,identity_json,dispatched_at_utc) "
                "VALUES (?,?,'final-oos',?,'DISPATCHED',?,?)",
                (
                    replacement_id,
                    candidate_id,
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
