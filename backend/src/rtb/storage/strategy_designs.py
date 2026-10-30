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

`fingerprint` (migration 017, change `rtb-flow-generation-front`, Slice
5, design-slice5.md § 5) is a keyword-only, `None`-defaulting `draft()`
argument this repository merely PERSISTS — it never computes one itself
(this module stays free of any `rtb.flow` import, per its own module
contract). `prior_attempts_for()` is the read-only, NULL-safe,
parameterized advisory lookup `rtb.flow.authoring.
register_strategy_design()`/`check_prior_attempts()` both call BEFORE a
new design's own row is drafted (self-exclusion by ordering, not a
post-filter). It is purely ADVISORY: nothing here ever raises or blocks
on the basis of a fingerprint match — a match is only ever data.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass

from rtb.storage.db import transaction
from rtb.storage.errors import StrategyDesignStateError

__all__ = ["PriorAttemptRecord", "StrategyDesignRecord", "StrategyDesignRepository"]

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
    "fingerprint",
)


@dataclass(frozen=True, slots=True)
class StrategyDesignRecord:
    """One persisted row of `strategy_designs` (migration 015, `fingerprint`
    added by migration 017)."""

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
    fingerprint: str | None


@dataclass(frozen=True, slots=True)
class PriorAttemptRecord:
    """One prior design row sharing a queried fingerprint (migration 017,
    design-slice5.md § 5.3) — `generation_outcome` is the prior design's
    own `strategy_designs.status` (`DRAFTED`/`GENERATED`/
    `GENERATION_FAILED`); `failure_stage` accompanies a
    `GENERATION_FAILED` outcome; `candidate_id`/`candidate_state` surface
    the minted candidate's own PUBLIC `candidate_id` text and its
    CURRENT `candidates.state` (both `None` for a `DRAFTED`/
    `GENERATION_FAILED` prior attempt, via the `LEFT JOIN`)."""

    design_id: str
    generation_outcome: str
    failure_stage: str | None
    candidate_id: str | None
    candidate_state: str | None
    recorded_at: str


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
        fingerprint: str | None = None,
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
        shape/campaign-liveness independently, even against raw SQL.

        `fingerprint` (migration 017, design-slice5.md § 5.2) is
        keyword-only, defaulting to `None` — this repository never
        computes it (that stays `rtb.flow.fingerprint.
        strategy_fingerprint()`'s job, at the CALL SITE, mirroring
        `validate_strategy_design`'s own call-site placement); a caller
        that omits it stores `NULL`, byte-for-byte the same row a
        pre-017 `draft()` call produces — `NULL` never matches any
        `prior_attempts_for()` lookup, so every EXISTING call site stays
        behaviorally unchanged."""
        with transaction(self._conn):
            cursor = self._conn.execute(
                "INSERT INTO strategy_designs "
                "(design_id, campaign_id, design_json, status, candidate_id, code_sha256, "
                "failure_stage, created_at_utc, finalized_at_utc, fingerprint) "
                "VALUES (?, ?, ?, 'DRAFTED', NULL, NULL, NULL, ?, NULL, ?)",
                (design_id, campaign_id, design_json, created_at_utc, fingerprint),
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

    def list_for_campaign(self, campaign_id: int) -> tuple[StrategyDesignRecord, ...]:
        """Every design for a campaign in persisted creation order."""
        rows = self._conn.execute(
            f"SELECT {', '.join(_STRATEGY_DESIGN_COLUMNS)} FROM strategy_designs "
            "WHERE campaign_id = ? ORDER BY id ASC",
            (campaign_id,),
        ).fetchall()
        return tuple(StrategyDesignRecord(*row) for row in rows)

    def library_campaign_id(self, design_id: str) -> str | None:
        """The persisted public campaign identity for an authored source subject."""
        row = self._conn.execute(
            "SELECT c.campaign_id FROM strategy_designs d "
            "JOIN campaigns c ON c.id=d.campaign_id WHERE d.design_id=?", (design_id,),
        ).fetchone()
        return row[0] if row is not None else None

    def list_authored_for_library(self, *, limit: int) -> tuple[StrategyDesignRecord, ...]:
        """Bounded source subjects, excluding durable library-reuse reservations.

        Old schemas without the reuse ledger confer no authored-source projection
        authority. This read never provisions or migrates that ledger.
        """
        tables = {
            row[0] for row in self._conn.execute(
                "SELECT name FROM sqlite_schema WHERE type='table' "
                "AND name IN ('strategy_designs', 'strategy_library_pending_reuses')"
            )
        }
        if len(tables) != 2:
            return ()
        rows = self._conn.execute(
            f"SELECT {', '.join('d.' + column for column in _STRATEGY_DESIGN_COLUMNS)} "
            "FROM strategy_designs d WHERE NOT EXISTS "
            "(SELECT 1 FROM strategy_library_pending_reuses r WHERE r.design_id=d.design_id) "
            "ORDER BY d.id LIMIT ?", (limit,),
        ).fetchall()
        return tuple(StrategyDesignRecord(*row) for row in rows)

    def generation_ordinal(
        self, *, campaign_id: int, design_json: str, design_row_id: int | None = None
    ) -> int:
        """Return the immutable one-based ordinal of a persisted design.

        The exact JSON is write-once, so this lookup binds accounting to the
        same design later minted.  Earlier rows consume their ordinal even
        when generation subsequently fails.
        """
        if design_row_id is None:
            row = self._conn.execute(
                "SELECT id FROM strategy_designs WHERE campaign_id = ? AND design_json = ? "
                "ORDER BY id DESC LIMIT 1",
                (campaign_id, design_json),
            ).fetchone()
        else:
            row = self._conn.execute(
                "SELECT id FROM strategy_designs WHERE id = ? AND campaign_id = ? "
                "AND design_json = ?",
                (design_row_id, campaign_id, design_json),
            ).fetchone()
        if row is None:
            raise StrategyDesignStateError(
                "authoritative usage requires a persisted strategy_designs row"
            )
        return int(
            self._conn.execute(
                "SELECT 1 + COUNT(*) FROM strategy_designs "
                "WHERE campaign_id = ? AND id < ?",
                (campaign_id, row[0]),
            ).fetchone()[0]
        )

    def prior_attempts_for(self, fingerprint: str | None) -> list[PriorAttemptRecord]:
        """ADVISORY, read-only prior-attempt lookup (migration 017,
        design-slice5.md § 5.3) — every `strategy_designs` row (across
        EVERY campaign, not scoped to one) sharing `fingerprint`, oldest
        first (`ORDER BY sd.id`). Never raises or blocks on a match; a
        match is only ever data.

        `fingerprint is None` short-circuits to `[]` WITHOUT querying —
        belt-and-braces on top of plain SQL `NULL` semantics
        (`x = ?` is never true for a `NULL` column `x`, so even the
        query below could never match a stored `NULL` row on its own).
        Both guarantees together mean a pre-017 row, or any row drafted
        without a fingerprint, is invisible to this lookup by
        construction.

        `LEFT JOIN candidates`: a `DRAFTED`/`GENERATION_FAILED` prior
        attempt (`candidate_id IS NULL`) still returns, with
        `candidate_id`/`candidate_state` as `None`; a `GENERATED` prior
        attempt surfaces the candidate's own PUBLIC `candidate_id` text
        (portable across a database restore, mirroring
        `rtb.campaign.manifest`'s own public-identifier-over-integer-key
        discipline) and its CURRENT `candidates.state`."""
        if fingerprint is None:
            return []
        rows = self._conn.execute(
            "SELECT sd.design_id, sd.status, sd.failure_stage, c.candidate_id, c.state, "
            "       sd.created_at_utc "
            "FROM strategy_designs AS sd "
            "LEFT JOIN candidates AS c ON sd.candidate_id = c.id "
            "WHERE sd.fingerprint = ? "
            "ORDER BY sd.id",
            (fingerprint,),
        ).fetchall()
        return [PriorAttemptRecord(*row) for row in rows]

    def get_by_candidate(self, candidate_row_id: int) -> StrategyDesignRecord | None:
        """Read the `strategy_designs` row bound to `candidate_row_id`
        (the candidate's INTERNAL integer row id, i.e. `candidates.id`
        -- the SAME value `finalize_generated()` above persists into
        this table's own `candidate_id` column, verified against
        `rtb.flow.minting`'s sole call site, which threads
        `transitioned_candidate.id` there, never the public
        `candidate_id` text). Additive, SELECT-only (design D2, change
        `system-a-driver-cli`) -- the candidate -> design binding
        already exists in the DB (written by `finalize_generated()`
        above), so the launcher's own design lookup (`rtb.orchestrator.
        bootstrap`) reads it back here rather than accepting a redundant
        `--design-id` flag that could desync from the row.

        Returns `None` if no `strategy_designs` row references this
        candidate (mirrors `get()`'s own not-found contract). There is
        no `UNIQUE` constraint on `strategy_designs.candidate_id` in the
        schema, so -- fail closed rather than silently picking one --
        this raises `StrategyDesignStateError` if MORE than one row
        matches. `finalize_generated()`'s own CAS (`UPDATE ... WHERE
        status = 'DRAFTED'`) should never itself produce that shape, but
        this method does not trust that by construction."""
        rows = self._conn.execute(
            f"SELECT {', '.join(_STRATEGY_DESIGN_COLUMNS)} FROM strategy_designs "
            "WHERE candidate_id = ?",
            (candidate_row_id,),
        ).fetchall()
        if not rows:
            return None
        if len(rows) > 1:
            raise StrategyDesignStateError(
                f"strategy_designs has {len(rows)} rows bound to candidate row id "
                f"{candidate_row_id!r} -- expected at most one"
            )
        return StrategyDesignRecord(*rows[0])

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
