"""Append-only persistence for causal preflight evidence."""

from __future__ import annotations

import hashlib
import sqlite3
from dataclasses import dataclass

from rtb.causality.models import CausalityPreconditionError, CausalityResult
from rtb.storage.db import transaction


@dataclass(frozen=True, slots=True)
class CausalityEvidenceRecord:
    id: int
    candidate_id: int
    verdict: str
    evidence_json: str
    evidence_sha256: str
    recorded_at_utc: str


class CausalityEvidenceRepository:
    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def append(
        self, *, candidate_id: int, result: CausalityResult, recorded_at_utc: str
    ) -> CausalityEvidenceRecord:
        payload = result.canonical_json()
        digest = hashlib.sha256(payload.encode("utf-8")).hexdigest()
        with transaction(self._conn):
            cursor = self._conn.execute(
                "INSERT INTO causal_validation_results "
                "(candidate_id,verdict,evidence_json,evidence_sha256,recorded_at_utc) "
                "VALUES (?,?,?,?,?)",
                (candidate_id, result.verdict.value, payload, digest, recorded_at_utc),
            )
        return self._get_by_id(cursor.lastrowid)

    def get(self, candidate_id: int) -> CausalityEvidenceRecord | None:
        row = self._conn.execute(
            "SELECT id,candidate_id,verdict,evidence_json,evidence_sha256,recorded_at_utc "
            "FROM causal_validation_results WHERE candidate_id=?", (candidate_id,),
        ).fetchone()
        return CausalityEvidenceRecord(*row) if row is not None else None

    def _get_by_id(self, row_id: int) -> CausalityEvidenceRecord:
        row = self._conn.execute(
            "SELECT id,candidate_id,verdict,evidence_json,evidence_sha256,recorded_at_utc "
            "FROM causal_validation_results WHERE id=?", (row_id,),
        ).fetchone()
        if row is None:
            raise KeyError(row_id)
        return CausalityEvidenceRecord(*row)


def require_oos_causality_precondition(
    conn: sqlite3.Connection, *, campaign_id: int, candidate_id: int, candidate_key: str
) -> None:
    """Fail before OOS dispatch for profile-bound campaigns without a causal PASS."""
    profile_bound = conn.execute(
        "SELECT 1 FROM campaign_execution_profiles WHERE campaign_id=?", (campaign_id,)
    ).fetchone()
    if profile_bound is None:
        return
    causal = conn.execute(
        "SELECT verdict FROM causal_validation_results WHERE candidate_id=?", (candidate_id,)
    ).fetchone()
    if causal is None or causal[0] != "PASS":
        status = "MISSING" if causal is None else causal[0]
        raise CausalityPreconditionError(
            f"candidate {candidate_key!r} causal preflight is {status}; "
            "the locked OOS look was not launched or spent"
        )
