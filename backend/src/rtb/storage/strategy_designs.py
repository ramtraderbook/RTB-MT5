"""Repository layer for the `strategy_designs` table (migration 015,
change `rtb-flow-generation-front`, Slice 4a).

`StrategyDesignRepository` is the sole SQL surface for `strategy_designs`
— `rtb.flow.minting`'s sanctioned writer (`mint_generated_candidate()`/
`record_generation_failure()`) orchestrates via this repository plus
`rtb.storage.campaigns.CandidateRepository`/`rtb.campaign.machine.
transition()`, never issuing its own `strategy_designs` SQL (design §
"Minting writer" / "SQL confined to the storage layer"). Same no-ORM,
hand-written-SQL, frozen-dataclass, typed-error pattern as
`campaigns.py`.

`draft()` inserts the `DRAFTED` row; the migration-015 insert-origin
triggers/CHECKs (`strategy_designs_insert_must_be_drafted`,
`strategy_designs_insert_requires_active_campaign`) enforce shape/
campaign-liveness independently, even against raw SQL that bypasses this
repository entirely — this method does not duplicate that validation.
`finalize_generated()`/`finalize_failed()` are the CAS finalize half:
`UPDATE ... WHERE design_id = ? AND status = 'DRAFTED'`, `rowcount != 1`
→ `StrategyDesignStateError` (stale/concurrent/already-finalized/unknown
row) — mirrors `rtb.campaign.machine.transition()`'s own CAS discipline.
`get()` returns `None` on no row, mirroring `CandidateRepository.get`'s
sibling `OOSResultRepository.get()` not-found contract (NOT
`CandidateRepository.get()`'s own `KeyError` contract — `draft()`'s
caller never needs a `get()`-or-404 shape here, only an existence check).
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass

from rtb.storage.db import transaction
from rtb.storage.errors import StrategyDesignStateError

__all__ = ["StrategyDesignRecord", "StrategyDesignRepository"]

_STRATEGY_DESIGN_COLUMNS = (
    "id",
    "design_id",
    "campaign_id",
    "design_json",
    "status",
    "candidate_id",
    "code_sha256",
    "failure_stage",
    "created_at_utc",
    "finalized_at_utc",
)


@dataclass(frozen=True, slots=True)
class StrategyDesignRecord:
    """One persisted row of `strategy_designs` (migration 015)."""

    id: int
    design_id: str
    campaign_id: int
    design_json: str
    status: str
    candidate_id: int | None
    code_sha256: str | None
    failure_stage: str | None
    created_at_utc: str
    finalized_at_utc: str | None


class StrategyDesignRepository:
    """Repository for the `strategy_designs` table."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def draft(
        self,
        *,
        campaign_id: int,
        design_id: str,
        design_json: str,
        created_at_utc: str,
    ) -> StrategyDesignRecord:
        """Insert one `DRAFTED` row for `campaign_id` (the campaign's
        INTEGER row id, not its public `campaign_id` text).
        `candidate_id`/`code_sha256`/`failure_stage` all start `NULL`.
        `validate_strategy_design(design)` is expected to run at the
        CALL SITE, before this method is invoked (design § "Draft
        registration") — this repository never imports `rtb.flow` and
        performs no semantic-policy validation itself; the insert-origin
        triggers (`strategy_designs_insert_must_be_drafted`,
        `strategy_designs_insert_requires_active_campaign`) enforce
        shape/campaign-liveness independently, even against raw SQL."""
        with transaction(self._conn):
            cursor = self._conn.execute(
                "INSERT INTO strategy_designs "
                "(design_id, campaign_id, design_json, status, candidate_id, code_sha256, "
                "failure_stage, created_at_utc, finalized_at_utc) "
                "VALUES (?, ?, ?, 'DRAFTED', NULL, NULL, NULL, ?, NULL)",
                (design_id, campaign_id, design_json, created_at_utc),
            )
        return self._get_by_row_id(cursor.lastrowid)

    def finalize_generated(
        self,
        *,
        design_id: str,
        candidate_id: int,
        code_sha256: str,
        finalized_at_utc: str,
    ) -> StrategyDesignRecord:
        """CAS-finalize a `DRAFTED` row to `GENERATED`, binding
        `candidate_id`/`code_sha256`. Raises `StrategyDesignStateError`
        — no mutation observable — when the `WHERE design_id = ? AND
        status = 'DRAFTED'` predicate matches zero rows (unknown
        `design_id`, or a row that is no longer `DRAFTED`)."""
        with transaction(self._conn):
            cursor = self._conn.execute(
                "UPDATE strategy_designs SET status = 'GENERATED', candidate_id = ?, "
                "code_sha256 = ?, finalized_at_utc = ? WHERE design_id = ? AND status = 'DRAFTED'",
                (candidate_id, code_sha256, finalized_at_utc, design_id),
            )
            if cursor.rowcount != 1:
                raise StrategyDesignStateError(
                    f"strategy_designs row for design_id {design_id!r} was not DRAFTED (or "
                    "does not exist) at finalize-generated time: refusing to finalize"
                )
        record = self.get(design_id)
        if record is None:
            raise StrategyDesignStateError(
                f"strategy_designs row for design_id {design_id!r} vanished during post-commit "
                "reload after finalize-generated"
            )
        return record

    def finalize_failed(
        self,
        *,
        design_id: str,
        failure_stage: str,
        finalized_at_utc: str,
    ) -> StrategyDesignRecord:
        """CAS-finalize a `DRAFTED` row to `GENERATION_FAILED`, setting
        `failure_stage`. `candidate_id`/`code_sha256` stay `NULL` — no
        `candidates` write of any kind happens here or anywhere else in
        this module. Raises `StrategyDesignStateError` — no mutation
        observable — under the identical CAS-miss conditions as
        `finalize_generated()`."""
        with transaction(self._conn):
            cursor = self._conn.execute(
                "UPDATE strategy_designs SET status = 'GENERATION_FAILED', failure_stage = ?, "
                "finalized_at_utc = ? WHERE design_id = ? AND status = 'DRAFTED'",
                (failure_stage, finalized_at_utc, design_id),
            )
            if cursor.rowcount != 1:
                raise StrategyDesignStateError(
                    f"strategy_designs row for design_id {design_id!r} was not DRAFTED (or "
                    "does not exist) at finalize-failed time: refusing to finalize"
                )
        record = self.get(design_id)
        if record is None:
            raise StrategyDesignStateError(
                f"strategy_designs row for design_id {design_id!r} vanished during post-commit "
                "reload after finalize-failed"
            )
        return record

    def get(self, design_id: str) -> StrategyDesignRecord | None:
        """Read one row by its public `design_id`. `None` on no row —
        NOT `KeyError` (mirrors `OOSResultRepository.get()`'s own
        not-found contract, not `CandidateRepository.get()`'s)."""
        row = self._conn.execute(
            f"SELECT {', '.join(_STRATEGY_DESIGN_COLUMNS)} FROM strategy_designs "
            "WHERE design_id = ?",
            (design_id,),
        ).fetchone()
        return StrategyDesignRecord(*row) if row is not None else None

    def _get_by_row_id(self, row_id: int) -> StrategyDesignRecord:
        row = self._conn.execute(
            f"SELECT {', '.join(_STRATEGY_DESIGN_COLUMNS)} FROM strategy_designs WHERE id = ?",
            (row_id,),
        ).fetchone()
        if row is None:
            raise StrategyDesignStateError(
                f"strategy_designs row id {row_id} vanished during post-commit reload after draft"
            )
        return StrategyDesignRecord(*row)
