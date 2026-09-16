"""Authenticated append-only persistence and shared causal precondition."""

from __future__ import annotations

import hashlib
import json
import sqlite3
from dataclasses import dataclass

from rtb.causality.models import (
    AuthenticatedCausalityEnvelope,
    CausalDependency,
    CausalityPreconditionError,
    CausalityVerdict,
    CausalRunIdentity,
)
from rtb.causality.validator import validate_professional_causality
from rtb.execution_receipt_snapshot import ExecutionReceiptSnapshot
from rtb.storage.db import transaction
from rtb.storage.evidence import (
    EvidenceAuthority,
    load_professional_evidence_authority,
    professional_attempt_snapshot_is_authenticated,
)


@dataclass(frozen=True, slots=True)
class CausalityEvidenceRecord:
    id: int
    candidate_id: int
    verdict: str
    evidence_json: str
    evidence_sha256: str
    recorded_at_utc: str


@dataclass(frozen=True, slots=True)
class AttemptCausalityEvidenceRecord:
    id: int
    attempt_id: str
    candidate_id: int
    verdict: str
    evidence_json: str
    receipt_json: str
    outcome_json: str
    evidence_sha256: str
    recorded_at_utc: str


def _attempt_outcome_digest(outcome_json: str) -> str:
    """Hash signed outcome facts while excluding authority and self-contained envelope data."""
    try:
        outcome = json.loads(outcome_json)
    except (TypeError, ValueError, json.JSONDecodeError) as exc:
        raise ValueError("diagnostic attempt outcome is malformed") from exc
    if not isinstance(outcome, dict):
        raise ValueError("diagnostic attempt outcome is malformed")
    outcome.pop("causal_envelope", None)
    outcome.pop("_pass_authority", None)
    return hashlib.sha256(
        json.dumps(outcome, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    ).hexdigest()


class AttemptCausalityEvidenceRepository:
    """Append-only signed causal envelopes, keyed by their decisive attempt.

    Rows introduced by migration 065 are required for new Model4 causality and
    revalidation attempts. Their absence on earlier attempts is legacy/unknown,
    never evidence that a run was divergence-free or causally passing.
    """

    def __init__(self, conn: sqlite3.Connection, authority: EvidenceAuthority) -> None:
        self._conn = conn
        self._authority = authority

    def append(
        self, *, attempt_id: str, candidate_id: int, envelope: AuthenticatedCausalityEnvelope,
        receipt_json: str, outcome_json: str, recorded_at_utc: str,
    ) -> AttemptCausalityEvidenceRecord:
        CausalityEvidenceRepository(self._conn, self._authority)._validate(envelope)
        payload = envelope.canonical_json()
        digest = hashlib.sha256(payload.encode()).hexdigest()
        existing = self.get(attempt_id)
        if existing is not None:
            if (
                existing.candidate_id == candidate_id and existing.evidence_json == payload
                and existing.receipt_json == receipt_json and existing.outcome_json == outcome_json
            ):
                return existing
            raise ValueError("professional attempt already has different causal evidence")
        with transaction(self._conn):
            cursor = self._conn.execute(
                "INSERT INTO professional_attempt_causal_evidence "
                "(attempt_id,candidate_id,verdict,evidence_json,receipt_json,outcome_json,"
                "evidence_sha256,recorded_at_utc) VALUES (?,?,?,?,?,?,?,?)",
                (attempt_id, candidate_id, envelope.result.verdict.value, payload, receipt_json,
                 outcome_json, digest, recorded_at_utc),
            )
            if cursor.lastrowid is None:
                raise RuntimeError("attempt causal evidence insert returned no row identity")
            return self._get_by_id(cursor.lastrowid)

    def list_for_candidate(self, candidate_id: int) -> tuple[AttemptCausalityEvidenceRecord, ...]:
        rows = self._conn.execute(
            "SELECT id,attempt_id,candidate_id,verdict,evidence_json,receipt_json,outcome_json,"
            "evidence_sha256,recorded_at_utc FROM professional_attempt_causal_evidence "
            "WHERE candidate_id=? ORDER BY id",
            (candidate_id,),
        ).fetchall()
        return tuple(AttemptCausalityEvidenceRecord(*row) for row in rows)

    def get(self, attempt_id: str) -> AttemptCausalityEvidenceRecord | None:
        row = self._conn.execute(
            "SELECT id,attempt_id,candidate_id,verdict,evidence_json,receipt_json,outcome_json,"
            "evidence_sha256,recorded_at_utc FROM professional_attempt_causal_evidence "
            "WHERE attempt_id=?", (attempt_id,),
        ).fetchone()
        return AttemptCausalityEvidenceRecord(*row) if row is not None else None

    def _get_by_id(self, row_id: int) -> AttemptCausalityEvidenceRecord:
        row = self._conn.execute(
            "SELECT id,attempt_id,candidate_id,verdict,evidence_json,receipt_json,outcome_json,"
            "evidence_sha256,recorded_at_utc FROM professional_attempt_causal_evidence WHERE id=?",
            (row_id,),
        ).fetchone()
        if row is None:
            raise KeyError(row_id)
        return AttemptCausalityEvidenceRecord(*row)

    def require_projectable(
        self,
        *,
        record: AttemptCausalityEvidenceRecord,
        attempt: object,
        campaign_key: str,
        candidate_key: str,
    ) -> None:
        """Validate an attempt envelope against its exact projected attempt snapshot."""
        try:
            if (
                not professional_attempt_snapshot_is_authenticated(attempt, self._authority)
                or record.attempt_id != attempt.attempt_id
                or record.candidate_id != attempt.candidate_id
                or record.receipt_json != attempt.receipt_json
                or record.outcome_json != attempt.outcome_json
                or hashlib.sha256(record.evidence_json.encode()).hexdigest()
                != record.evidence_sha256
            ):
                raise ValueError("attempt causal evidence binding is invalid")
            envelope = AuthenticatedCausalityEnvelope.from_json(record.evidence_json)
            CausalityEvidenceRepository(self._conn, self._authority)._validate(envelope)
            receipt = ExecutionReceiptSnapshot.from_json(record.receipt_json)
            outcome = json.loads(record.outcome_json)
            if not isinstance(outcome, dict):
                raise ValueError("attempt causal outcome is malformed")
            identity = envelope.identity
            expected = (
                (identity.attempt_id, attempt.attempt_id),
                (identity.campaign_id, campaign_key),
                (identity.candidate_id, candidate_key),
                (identity.receipt_sha256, receipt.canonical_sha256),
                (identity.attempt_outcome_sha256, _attempt_outcome_digest(record.outcome_json)),
                (envelope.result.verdict.value, record.verdict),
                (outcome.get("causal_verdict"), record.verdict),
            )
            if any(actual != expected_value for actual, expected_value in expected):
                raise ValueError("attempt causal evidence identity is invalid")
        except (AttributeError, KeyError, TypeError, ValueError, json.JSONDecodeError) as exc:
            raise ValueError("attempt causal evidence cannot be safely projected") from exc


class CausalityEvidenceRepository:
    def __init__(
        self,
        conn: sqlite3.Connection,
        authority: EvidenceAuthority | None = None,
    ) -> None:
        self._conn = conn
        self._authority = (
            authority if authority is not None else load_professional_evidence_authority()
        )

    def append(
        self,
        *,
        candidate_id: int,
        envelope: AuthenticatedCausalityEnvelope,
        recorded_at_utc: str,
    ) -> CausalityEvidenceRecord:
        if self._authority is None:
            raise ValueError("causal evidence authority is unavailable")
        self._validate(envelope)
        payload = envelope.canonical_json()
        digest = hashlib.sha256(payload.encode()).hexdigest()
        with transaction(self._conn):
            self._require_persisted_identity(candidate_id, envelope.identity)
            existing = self.get(candidate_id)
            if existing is not None:
                if (
                    existing.evidence_json == payload
                    and existing.recorded_at_utc == recorded_at_utc
                ):
                    return existing
                raise ValueError("candidate already has different causal evidence")
            cursor = self._conn.execute(
                "INSERT INTO causal_validation_results "
                "(candidate_id,verdict,evidence_json,evidence_sha256,recorded_at_utc) "
                "VALUES (?,?,?,?,?)",
                (candidate_id, envelope.result.verdict.value, payload, digest, recorded_at_utc),
            )
            if cursor.lastrowid is None:
                raise RuntimeError("causal evidence insert returned no row identity")
            return self._get_by_id(cursor.lastrowid)

    def get(self, candidate_id: int) -> CausalityEvidenceRecord | None:
        row = self._conn.execute(
            "SELECT id,candidate_id,verdict,evidence_json,evidence_sha256,recorded_at_utc "
            "FROM causal_validation_results WHERE candidate_id=?",
            (candidate_id,),
        ).fetchone()
        return CausalityEvidenceRecord(*row) if row is not None else None

    def require_legacy_attempt_envelope(
        self, *, attempt: object,
    ) -> AuthenticatedCausalityEnvelope:
        """Authenticate pre-065 candidate-scoped causality against one exact PASS attempt."""
        try:
            if not professional_attempt_snapshot_is_authenticated(attempt, self._authority):
                raise ValueError("legacy attempt PASS HMAC is invalid")
            record = self.get(attempt.candidate_id)
            if record is None or record.candidate_id != attempt.candidate_id:
                raise ValueError("legacy candidate causal evidence is absent")
            if hashlib.sha256(record.evidence_json.encode()).hexdigest() != record.evidence_sha256:
                raise ValueError("legacy candidate causal evidence digest differs")
            envelope = AuthenticatedCausalityEnvelope.from_json(record.evidence_json)
            self._validate(envelope)
            receipt = ExecutionReceiptSnapshot.from_json(attempt.receipt_json)
            outcome = json.loads(attempt.outcome_json)
            persisted = self._conn.execute(
                "SELECT campaign.campaign_id,candidate.candidate_id FROM candidates candidate "
                "JOIN campaigns campaign ON campaign.id=candidate.campaign_id "
                "WHERE candidate.id=?", (attempt.candidate_id,),
            ).fetchone()
            if persisted is None:
                raise ValueError("legacy candidate identity is absent")
            expected = (
                (envelope.identity.attempt_id, attempt.attempt_id),
                (envelope.identity.campaign_id, persisted[0]),
                (envelope.identity.candidate_id, persisted[1]),
                (envelope.identity.receipt_sha256, receipt.canonical_sha256),
                (envelope.identity.attempt_outcome_sha256,
                 _attempt_outcome_digest(attempt.outcome_json)),
                (envelope.result.verdict.value, outcome.get("causal_verdict")),
            )
            if any(actual != wanted for actual, wanted in expected):
                raise ValueError("legacy causal evidence identity differs from attempt")
            return envelope
        except (AttributeError, TypeError, ValueError, json.JSONDecodeError) as exc:
            raise ValueError(
                "legacy diagnostic lacks authenticated attempt-bound causal evidence"
            ) from exc

    def require_pass(
        self,
        *,
        candidate_id: int,
        candidate_key: str,
        expected_identity: CausalRunIdentity,
        expected_manifest: tuple[CausalDependency, ...],
    ) -> None:
        if self._authority is None:
            raise CausalityPreconditionError("causal evidence authority is unavailable")
        record = self.get(candidate_id)
        try:
            if record is None:
                raise ValueError("missing evidence")
            envelope = AuthenticatedCausalityEnvelope.from_json(record.evidence_json)
            self._validate(envelope)
            if hashlib.sha256(record.evidence_json.encode()).hexdigest() != record.evidence_sha256:
                raise ValueError("stored causal digest mismatch")
            if envelope.identity != expected_identity or envelope.manifest != expected_manifest:
                raise ValueError("causal identity or manifest mismatch")
            if envelope.identity.candidate_id != candidate_key:
                raise ValueError("causal candidate identity mismatch")
            if envelope.result.verdict is not CausalityVerdict.PASS or record.verdict != "PASS":
                raise ValueError("causal verdict is not PASS")
        except (KeyError, TypeError, ValueError) as exc:
            raise CausalityPreconditionError(
                f"candidate {candidate_key!r} lacks authenticated exact causal PASS; "
                "the locked OOS look was not launched or spent"
            ) from exc

    def _validate(self, envelope: AuthenticatedCausalityEnvelope) -> None:
        if self._authority is None or not self._authority.verify(
            envelope.payload_json().encode(), envelope.signature
        ):
            raise ValueError("causal evidence signature is invalid")
        recalculated = validate_professional_causality(
            envelope.metadata,
            identity=envelope.identity,
            manifest=envelope.manifest,
            expected_identity=envelope.identity,
                semantics_version=envelope.schema_version,
        )
        if recalculated != envelope.result:
            raise ValueError("causal result does not match deterministic validation")

    def _require_persisted_identity(
        self,
        candidate_id: int,
        identity: CausalRunIdentity,
    ) -> None:
        persisted = self._conn.execute(
            "SELECT campaign.campaign_id, candidate.candidate_id, "
            "COALESCE(authority.runtime_profile_sha256,profile.profile_sha256) "
            "FROM candidates AS candidate "
            "JOIN campaigns AS campaign ON campaign.id = candidate.campaign_id "
            "LEFT JOIN campaign_execution_profiles AS binding "
            "ON binding.campaign_id = candidate.campaign_id "
            "LEFT JOIN tester_execution_profiles AS profile ON profile.id = binding.profile_id "
            "LEFT JOIN candidate_causal_authorities AS authority "
            "ON authority.candidate_id=candidate.id "
            "WHERE candidate.id = ?",
            (candidate_id,),
        ).fetchone()
        expected = (identity.campaign_id, identity.candidate_id, identity.profile_sha256)
        if persisted != expected:
            raise ValueError("causal persisted identity mismatch")

    def _get_by_id(self, row_id: int) -> CausalityEvidenceRecord:
        row = self._conn.execute(
            "SELECT id,candidate_id,verdict,evidence_json,evidence_sha256,recorded_at_utc "
            "FROM causal_validation_results WHERE id=?",
            (row_id,),
        ).fetchone()
        if row is None:
            raise KeyError(row_id)
        return CausalityEvidenceRecord(*row)
