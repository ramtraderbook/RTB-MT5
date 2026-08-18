"""Authenticated append-only persistence and shared causal precondition."""

from __future__ import annotations

import hashlib
import os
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
from rtb.storage.db import transaction
from rtb.storage.evidence import EvidenceAuthority, HmacEvidenceAuthority


@dataclass(frozen=True, slots=True)
class CausalityEvidenceRecord:
    id: int
    candidate_id: int
    verdict: str
    evidence_json: str
    evidence_sha256: str
    recorded_at_utc: str


class CausalityEvidenceRepository:
    def __init__(
        self, conn: sqlite3.Connection, authority: EvidenceAuthority | None = None,
    ) -> None:
        self._conn = conn
        key = os.environ.get("RTB_PROFESSIONAL_EVIDENCE_KEY")
        self._authority = authority or (
            HmacEvidenceAuthority(bytes.fromhex(key)) if key else None
        )

    def append(
        self, *, candidate_id: int, envelope: AuthenticatedCausalityEnvelope,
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
            "FROM causal_validation_results WHERE candidate_id=?", (candidate_id,),
        ).fetchone()
        return CausalityEvidenceRecord(*row) if row is not None else None

    def require_pass(
        self, *, candidate_id: int, candidate_key: str,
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
        )
        if recalculated != envelope.result:
            raise ValueError("causal result does not match deterministic validation")

    def _require_persisted_identity(
        self, candidate_id: int, identity: CausalRunIdentity,
    ) -> None:
        persisted = self._conn.execute(
            "SELECT campaign.campaign_id, candidate.candidate_id, profile.profile_sha256 "
            "FROM candidates AS candidate "
            "JOIN campaigns AS campaign ON campaign.id = candidate.campaign_id "
            "LEFT JOIN campaign_execution_profiles AS binding "
            "ON binding.campaign_id = candidate.campaign_id "
            "LEFT JOIN tester_execution_profiles AS profile ON profile.id = binding.profile_id "
            "WHERE candidate.id = ?",
            (candidate_id,),
        ).fetchone()
        expected = (identity.campaign_id, identity.candidate_id, identity.profile_sha256)
        if persisted != expected:
            raise ValueError("causal persisted identity mismatch")

    def _get_by_id(self, row_id: int) -> CausalityEvidenceRecord:
        row = self._conn.execute(
            "SELECT id,candidate_id,verdict,evidence_json,evidence_sha256,recorded_at_utc "
            "FROM causal_validation_results WHERE id=?", (row_id,),
        ).fetchone()
        if row is None:
            raise KeyError(row_id)
        return CausalityEvidenceRecord(*row)


def require_oos_causality_precondition(
    conn: sqlite3.Connection, *, campaign_id: int, candidate_id: int,
    candidate_key: str, expected_identity: CausalRunIdentity | None = None,
    expected_manifest: tuple[CausalDependency, ...] | None = None,
    authority: EvidenceAuthority | None = None,
) -> None:
    """Legacy campaigns pass through; profile-bound work requires exact authority."""
    persisted = conn.execute(
        "SELECT candidate.campaign_id, campaign.campaign_id, candidate.candidate_id, "
        "profile.profile_sha256 "
        "FROM candidates AS candidate "
        "JOIN campaigns AS campaign ON campaign.id = candidate.campaign_id "
        "LEFT JOIN campaign_execution_profiles AS binding "
        "ON binding.campaign_id = candidate.campaign_id "
        "LEFT JOIN tester_execution_profiles AS profile ON profile.id = binding.profile_id "
        "WHERE candidate.id = ?",
        (candidate_id,),
    ).fetchone()
    if persisted is None:
        raise CausalityPreconditionError("causal candidate authority is unavailable")
    authoritative_campaign_id, campaign_key, authoritative_candidate_key, profile_digest = persisted
    if campaign_id != authoritative_campaign_id or candidate_key != authoritative_candidate_key:
        raise CausalityPreconditionError("causal candidate ownership mismatch")
    if profile_digest is None:
        return
    if expected_identity is None or expected_manifest is None:
        raise CausalityPreconditionError("causal coordinator authority is unavailable")
    if (
        expected_identity.campaign_id != campaign_key
        or expected_identity.candidate_id != authoritative_candidate_key
        or expected_identity.profile_sha256 != profile_digest
    ):
        raise CausalityPreconditionError("causal persisted identity mismatch")
    CausalityEvidenceRepository(conn, authority).require_pass(
        candidate_id=candidate_id,
        candidate_key=candidate_key,
        expected_identity=expected_identity,
        expected_manifest=expected_manifest,
    )
