"""Thin repository layer for `rtb.storage`.

One repository per table — `StrategyRepository`, `BacktestRepository`,
`DealRepository`, `BaselineRepository` — each wrapping a
`sqlite3.Connection` with explicit SQL and returning frozen dataclasses.
No ORM: every query is hand-written (design decision "stdlib sqlite3 +
repositories").

`StrategyRepository.register()` enforces two uniqueness rules itself,
inside the same transaction as the insert, rather than relying solely
on the schema's own UNIQUE constraints surfacing an opaque
`sqlite3.IntegrityError` (design decision "repository enforces both
checks in-transaction ahead of the schema's own UNIQUE constraints"):

- `(strategy_id, version)` must be unique -> `DuplicateStrategyVersionError`.
- `magic_number` must be unique across the whole table -> `DuplicateMagicNumberError`.

`strategy_id` is the STABLE lineage key shared across every version of
one strategy; a new strategy *version* is registered as an entirely
new row sharing the SAME `strategy_id`, an incremented `version`, and a
NEW, globally unique `magic_number` — `lineage()` queries all versions
by `strategy_id` (spec `strategy-persistence`, requirement "A New
Strategy Version Is a New Row Sharing Strategy-ID Lineage").

`BaselineRepository`'s single-active-baseline invariant is enforced by
the schema's partial unique index
(`idx_baselines_one_active_per_strategy`, `WHERE approved = 1`) — a
second `approved=1` row for the same `strategy_id` raises
`sqlite3.IntegrityError` directly from SQLite. `approve()` (PR4, Phase
5, design decision "approve = demote-then-promote in one transaction")
is the real approval entry point; `create()` remains the low-level
primitive used directly by `approve()` and by tests exercising the raw
constraint. `get_active_for_version()` (PR4) additionally joins to
`backtests.strategy_version` so a comparison never picks up a prior
version's baseline by accident.

`rtb.storage.ingest` (PR2) is the sole writer of `backtests`/`deals`
rows from a parsed `BacktestReport` in normal operation; the `create*`
methods here are lower-level primitives used directly by ingestion and
by this PR1 slice's tests.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Iterable, Mapping
from dataclasses import dataclass

from rtb.clock import TimestampBasis
from rtb.storage.db import transaction
from rtb.storage.errors import (
    BaselineLineageMismatchError,
    DuplicateMagicNumberError,
    DuplicateStrategyVersionError,
)

__all__ = [
    "Backtest",
    "BacktestRepository",
    "Baseline",
    "BaselineRepository",
    "Deal",
    "DealRepository",
    "Strategy",
    "StrategyRepository",
]


@dataclass(frozen=True, slots=True)
class Strategy:
    id: int
    strategy_id: str
    version: int
    magic_number: int
    symbol: str
    timeframe: str
    created_at_utc: str


@dataclass(frozen=True, slots=True)
class Backtest:
    id: int
    run_hash: str
    strategy_id: str
    strategy_version: int
    magic_number: int
    symbol: str
    timeframe: str
    ingested_at_utc: str
    total_net_profit: float
    gross_profit: float
    gross_loss: float
    profit_factor: float | None
    expected_payoff: float | None
    total_trades: int
    max_drawdown: float | None
    max_drawdown_percent: float | None


@dataclass(frozen=True, slots=True)
class Deal:
    id: int
    backtest_id: int
    seq: int
    time_value: str
    deal_ticket: int
    symbol: str
    type: str
    direction: str | None
    volume: float
    price: float
    order_ticket: int | None
    commission: float
    swap: float
    profit: float
    balance: float | None
    comment: str | None
    position_id: int | None = None
    """MT5's own position identifier, when the source provides one.

    IN-MEMORY ONLY, and deliberately not persisted (change
    `audit-queue-hardening`): the `deals` table has no such column and
    this change adds no migration. Only the LIVE audit path populates it
    -- `rtb.audit.adapter.adapt_live_deals()` reads it straight from the
    same `history_deals_get()` payload every other field comes from --
    and those `Deal` objects are analytics inputs that are never written
    back. Rows loaded by `DealRepository` keep the default `None`.

    `rtb.analytics.pairing.pair_deals()` uses it to attribute a close to
    the position it actually closed. Without it, pairing is FIFO per
    `(symbol, side)`, which misattributes on a HEDGING account holding
    several legs on one side -- the exact limitation `pairing.py`
    deferred with the stated reversal condition "fixing this requires a
    position id in the source data, which the current tester report does
    not provide". True for a backtest report; NOT true here, which is
    why the deferral is closed for this path only."""
    timestamp_basis: TimestampBasis = TimestampBasis.BROKER_SERVER_NAIVE_UNKNOWN_OFFSET

@dataclass(frozen=True, slots=True)
class Baseline:
    id: int
    strategy_id: str
    backtest_id: int
    analytics_json: str
    approved: bool
    created_at_utc: str


_STRATEGY_COLUMNS = (
    "id",
    "strategy_id",
    "version",
    "magic_number",
    "symbol",
    "timeframe",
    "created_at_utc",
)

_BACKTEST_COLUMNS = (
    "id",
    "run_hash",
    "strategy_id",
    "strategy_version",
    "magic_number",
    "symbol",
    "timeframe",
    "ingested_at_utc",
    "total_net_profit",
    "gross_profit",
    "gross_loss",
    "profit_factor",
    "expected_payoff",
    "total_trades",
    "max_drawdown",
    "max_drawdown_percent",
)

_DEAL_COLUMNS = (
    "id",
    "backtest_id",
    "seq",
    "time_utc",
    "deal_ticket",
    "symbol",
    "type",
    "direction",
    "volume",
    "price",
    "order_ticket",
    "commission",
    "swap",
    "profit",
    "balance",
    "comment",
)

_BASELINE_COLUMNS = (
    "id",
    "strategy_id",
    "backtest_id",
    "analytics_json",
    "approved",
    "created_at_utc",
)


class StrategyRepository:
    """Repository for the `strategies` table."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def register(
        self,
        *,
        strategy_id: str,
        version: int,
        magic_number: int,
        symbol: str,
        timeframe: str,
        created_at_utc: str,
    ) -> Strategy:
        """Register a new strategy version row.

        `strategy_id` is the STABLE lineage key — registering a new
        version of an existing lineage (same `strategy_id`, a new
        `version`, a new `magic_number`) is expected and succeeds.

        Raises `DuplicateStrategyVersionError` if this exact
        `(strategy_id, version)` pair is already registered. Raises
        `DuplicateMagicNumberError` if `magic_number` is already used by
        any row (any strategy_id/version) — `magic_number` is unique
        per deployed version, globally, never a shared lineage key. Both
        checks run explicitly, in the same transaction as the insert.

        Check-then-insert is not atomic against a CONCURRENT writer: a
        second process/thread can win the race and insert a matching
        row in the window between these checks and the `INSERT` below.
        The `INSERT` is wrapped in `try/except sqlite3.IntegrityError`
        and re-reads (same discipline as `rtb.storage.ingest`'s
        `run_hash` race handling, change `phase-4b-resilience-hardening`
        WU-6) to translate that race into the SAME typed error a
        synchronous duplicate would raise — never a raw
        `sqlite3.IntegrityError` (spec `strategy-persistence`,
        requirement "register() concurrent-duplicate race ... raises the
        SAME typed domain error as the synchronous duplicate case").

        The check-then-insert sequence and the `INSERT` itself all run
        inside ONE `transaction()` (change `phase-4b-resilience-hardening`,
        WU-1) — `BEGIN IMMEDIATE` takes the write lock up front, ahead of
        the checks, serializing concurrent writers against each other: a
        SEPARATE connection attempting a colliding write while THIS call
        holds the lock blocks (via `busy_timeout`) until this transaction
        resolves, so the two-connection interleaving the `except
        sqlite3.IntegrityError` branch below was originally written for
        (WU-6) is now structurally much narrower — it remains as
        defense-in-depth for the one residual blind spot: an
        already-committed colliding row that this call's OWN pre-check
        (`_find_existing_version`/`_find_existing_magic`) somehow misses
        (see `test_storage_repositories_race.py` for how that's proven).
        Standalone (not called from inside a caller's own transaction),
        this OWNS its own `BEGIN IMMEDIATE`/`COMMIT`; nested inside a
        caller's `with transaction(conn):`, it JOINS that transaction
        instead — no double-commit either way."""
        with transaction(self._conn):
            if self._find_existing_version(strategy_id, version):
                raise DuplicateStrategyVersionError(
                    f"strategy_id {strategy_id!r} version {version!r} is already registered"
                )

            if self._find_existing_magic(magic_number):
                raise DuplicateMagicNumberError(
                    f"magic_number {magic_number!r} is already registered"
                )

            try:
                cursor = self._conn.execute(
                    "INSERT INTO strategies "
                    "(strategy_id, version, magic_number, symbol, timeframe, created_at_utc) "
                    "VALUES (?, ?, ?, ?, ?, ?)",
                    (strategy_id, version, magic_number, symbol, timeframe, created_at_utc),
                )
            except sqlite3.IntegrityError as exc:
                # A concurrent writer won the check-then-insert race above.
                # Re-read to find out WHICH constraint the race tripped and
                # translate it into the matching typed error — never leave
                # the raw sqlite3.IntegrityError to propagate.
                if self._find_existing_version(strategy_id, version):
                    raise DuplicateStrategyVersionError(
                        f"strategy_id {strategy_id!r} version {version!r} is already registered"
                    ) from exc

                if self._find_existing_magic(magic_number):
                    raise DuplicateMagicNumberError(
                        f"magic_number {magic_number!r} is already registered"
                    ) from exc

                # Neither uniqueness check finds a matching row — some
                # other integrity violation (e.g. a schema constraint
                # this method doesn't know about); propagate unchanged
                # rather than guess.
                raise
        return Strategy(
            id=cursor.lastrowid,
            strategy_id=strategy_id,
            version=version,
            magic_number=magic_number,
            symbol=symbol,
            timeframe=timeframe,
            created_at_utc=created_at_utc,
        )

    def _find_existing_version(self, strategy_id: str, version: int) -> bool:
        """Whether a `strategies` row already exists for this exact
        `(strategy_id, version)` pair. Extracted as its own method
        (change `phase-4b-resilience-hardening`, WU-1) so it can be
        monkeypatched independently in tests that need to simulate
        `register()`'s pre-check missing an already-committed row (its
        one residual race blind spot now that `register()` itself opens
        `BEGIN IMMEDIATE` up front — see `register()`'s docstring)."""
        return (
            self._conn.execute(
                "SELECT 1 FROM strategies WHERE strategy_id = ? AND version = ?",
                (strategy_id, version),
            ).fetchone()
            is not None
        )

    def _find_existing_magic(self, magic_number: int) -> bool:
        """Whether a `strategies` row already exists with this exact
        `magic_number`, across any `strategy_id`/`version`. Extracted for
        the same reason as `_find_existing_version()` above."""
        return (
            self._conn.execute(
                "SELECT 1 FROM strategies WHERE magic_number = ?", (magic_number,)
            ).fetchone()
            is not None
        )

    def get(self, strategy_id: str, version: int) -> Strategy:
        """Read one specific strategy version row by `(strategy_id,
        version)`. Raises `KeyError` if unknown."""
        row = self._conn.execute(
            f"SELECT {', '.join(_STRATEGY_COLUMNS)} FROM strategies "
            "WHERE strategy_id = ? AND version = ?",
            (strategy_id, version),
        ).fetchone()
        if row is None:
            raise KeyError((strategy_id, version))
        return Strategy(*row)

    def lineage(self, strategy_id: str) -> tuple[Strategy, ...]:
        """All versions of the `strategy_id` lineage, ordered by
        `version` ascending (spec `strategy-persistence`, "reading by
        strategy_id returns ALL versions of that lineage")."""
        rows = self._conn.execute(
            f"SELECT {', '.join(_STRATEGY_COLUMNS)} FROM strategies "
            "WHERE strategy_id = ? ORDER BY version ASC",
            (strategy_id,),
        ).fetchall()
        return tuple(Strategy(*row) for row in rows)

    def max_magic_number(self) -> int | None:
        """The current maximum `magic_number` across every registered
        `strategies` row (any `strategy_id`/`version`), or `None` if the
        table is empty. Additive, SELECT-only (design D3, change
        `system-a-driver-cli`) -- the launcher's own bounded magic-number
        allocation loop (`rtb.orchestrator.bootstrap`) reads this to
        derive a candidate value as `(max_magic_number() or 0) + 1`. This
        read is NOT itself a reservation and is not wrapped in a
        transaction: `register()`'s own in-transaction uniqueness check
        (above) is the sole authority that turns a concurrent-writer
        race into a typed `DuplicateMagicNumberError`, never a duplicate
        row -- this method exists only to produce a plausible candidate
        value, never to guarantee one."""
        (value,) = self._conn.execute("SELECT MAX(magic_number) FROM strategies").fetchone()
        return value


class BacktestRepository:
    """Repository for the `backtests` table."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def create(
        self,
        *,
        run_hash: str,
        strategy_id: str,
        strategy_version: int,
        magic_number: int,
        symbol: str,
        timeframe: str,
        ingested_at_utc: str,
        total_net_profit: float,
        gross_profit: float,
        gross_loss: float,
        total_trades: int,
        profit_factor: float | None = None,
        expected_payoff: float | None = None,
        max_drawdown: float | None = None,
        max_drawdown_percent: float | None = None,
    ) -> Backtest:
        """Insert one backtest run summary row. Wrapped in `transaction()`
        (change `phase-4b-resilience-hardening`, WU-1) — standalone, this
        OWNS its own `BEGIN IMMEDIATE`/`COMMIT`; called from
        `rtb.storage.ingest.ingest_report()`'s own `with
        transaction(conn):`, it JOINS that outer transaction instead, so
        the `backtests` row and its `deals` rows commit (or roll back)
        together, never separately."""
        with transaction(self._conn):
            cursor = self._conn.execute(
                "INSERT INTO backtests "
                "(run_hash, strategy_id, strategy_version, magic_number, symbol, timeframe, "
                "ingested_at_utc, total_net_profit, gross_profit, gross_loss, profit_factor, "
                "expected_payoff, total_trades, max_drawdown, max_drawdown_percent) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    run_hash,
                    strategy_id,
                    strategy_version,
                    magic_number,
                    symbol,
                    timeframe,
                    ingested_at_utc,
                    total_net_profit,
                    gross_profit,
                    gross_loss,
                    profit_factor,
                    expected_payoff,
                    total_trades,
                    max_drawdown,
                    max_drawdown_percent,
                ),
            )
        return self.get(cursor.lastrowid)

    def get(self, backtest_id: int) -> Backtest:
        """Read one backtest row by id. Raises `KeyError` if unknown."""
        row = self._conn.execute(
            f"SELECT {', '.join(_BACKTEST_COLUMNS)} FROM backtests WHERE id = ?",
            (backtest_id,),
        ).fetchone()
        if row is None:
            raise KeyError(backtest_id)
        return Backtest(*row)

    def get_by_run_hash(self, run_hash: str) -> Backtest | None:
        """Read one backtest row by its content-hash run identity.
        Returns `None` if no run with that hash has been ingested yet —
        used by `rtb.storage.ingest` (PR2) to detect a re-ingest."""
        row = self._conn.execute(
            f"SELECT {', '.join(_BACKTEST_COLUMNS)} FROM backtests WHERE run_hash = ?",
            (run_hash,),
        ).fetchone()
        return Backtest(*row) if row is not None else None


class DealRepository:
    """Repository for the `deals` table."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def create_many(
        self, backtest_id: int, deals: Iterable[Mapping[str, object]]
    ) -> tuple[Deal, ...]:
        """Insert every deal in `deals` linked to `backtest_id`, in a
        single transaction. Each mapping must supply `seq`, `time_value`,
        `deal_ticket`, `symbol`, `type`, `direction`, `volume`, `price`,
        `order_ticket`, `commission`, `swap`, `profit`, `balance`,
        `comment` — matching `TesterDeal` field-for-field (spec
        `report-ingestion`, requirement "Per-Deal Granularity Is Fully
        Preserved").

        Wrapped in `transaction()` (change `phase-4b-resilience-hardening`,
        WU-1) — standalone, this OWNS its own `BEGIN IMMEDIATE`/`COMMIT`
        around every deal insert; called from
        `rtb.storage.ingest.ingest_report()`'s own `with
        transaction(conn):`, it JOINS that outer transaction instead, so
        a failure partway through this loop rolls back every deal
        already inserted in THIS call, AND the `backtests` row created
        earlier in the same outer transaction."""
        rows = list(deals)
        with transaction(self._conn):
            for deal in rows:
                self._conn.execute(
                    "INSERT INTO deals "
                    "(backtest_id, seq, time_utc, deal_ticket, symbol, type, direction, "
                    "volume, price, order_ticket, commission, swap, profit, balance, "
                    "comment) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        backtest_id,
                        deal["seq"],
                        deal.get("time_value", deal.get("time_utc")),
                        deal["deal_ticket"],
                        deal["symbol"],
                        deal["type"],
                        deal.get("direction"),
                        deal["volume"],
                        deal["price"],
                        deal.get("order_ticket"),
                        deal["commission"],
                        deal["swap"],
                        deal["profit"],
                        deal.get("balance"),
                        deal.get("comment"),
                    ),
                )
        return self.list_for_backtest(backtest_id)

    def list_for_backtest(self, backtest_id: int) -> tuple[Deal, ...]:
        """All deals for one backtest run, ordered by `seq` ascending
        (document order, never `time_utc` alone — ties)."""
        rows = self._conn.execute(
            f"SELECT {', '.join(_DEAL_COLUMNS)} FROM deals "
            "WHERE backtest_id = ? ORDER BY seq ASC",
            (backtest_id,),
        ).fetchall()
        return tuple(Deal(*row) for row in rows)


@dataclass(frozen=True, slots=True)
class BacktestOpening:
    """The account level a backtest started at, and when.

    BOTH, ALWAYS. `summarize_backtest_report` refuses a `BacktestReport`
    carrying one half of the pair rather than dropping it, because a
    level with no time cannot seed a balance series and a time with no
    level cannot either. Migration 026 makes both columns `NOT NULL`, so
    here the pair is a row that exists or does not -- there is no shape
    in which one half is present.
    """
    id: int
    backtest_id: int
    opening_balance: float
    opening_balance_at_utc: str


class BacktestOpeningRepository:
    """Repository for the `backtest_openings` table (migration 026).

    WHY IT IS NOT A COLUMN ON `backtests`, restated here because a reader
    holding this class will wonder: `backtests` is write-once, so an
    `ALTER TABLE ... ADD COLUMN` would leave every already-ingested row
    NULL forever with no backfill path. Migration 027 later established
    live-copy schema hashing for superseding DDL, but it does not change
    that data-model reason to keep this pair in its own write-once table.
    """

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def record(
        self,
        *,
        backtest_id: int,
        opening_balance: float,
        opening_balance_at_utc: str,
    ) -> BacktestOpening:
        """Write the opening pair for `backtest_id`. Write-once.

        Joins an outer `transaction()` when there is one -- `ingest_report`
        writes this inside the same transaction as the `backtests` row and
        its deals, so a report never lands with an opening that its own
        deals were rolled back from.
        """
        with transaction(self._conn):
            self._conn.execute(
                "INSERT INTO backtest_openings "
                "(backtest_id, opening_balance, opening_balance_at_utc) "
                "VALUES (?, ?, ?)",
                (backtest_id, opening_balance, opening_balance_at_utc),
            )
        # After the COMMIT when this call OWNS the transaction, inside
        # the caller's when it joined one -- `transaction()` commits on
        # block exit only for the owner. The assert holds either way:
        # the table is write-once with no sanctioned delete, so a row
        # just inserted cannot be gone by the time it is read back.
        recorded = self.get(backtest_id)
        assert recorded is not None
        return recorded

    def get(self, backtest_id: int) -> BacktestOpening | None:
        """The recorded opening, or `None`.

        `None` means NOT RECORDED, and that is genuinely two situations
        this table cannot tell apart: a report whose deals table carried
        no leading `type='balance'` row, and a backtest ingested before
        migration 026 existed. Both are handled the same way downstream --
        derive what is derivable and say the rest is not -- so collapsing
        them here costs nothing. A caller that needs to distinguish them
        has `schema_migrations` to ask.
        """
        row = self._conn.execute(
            "SELECT id, backtest_id, opening_balance, opening_balance_at_utc "
            "FROM backtest_openings WHERE backtest_id = ?",
            (backtest_id,),
        ).fetchone()
        return BacktestOpening(*row) if row is not None else None


class BaselineRepository:
    """Repository for the `baselines` table.

    `create()` is the low-level primitive: it performs no
    application-level demote/promote logic, relying entirely on the
    schema's partial unique index (`idx_baselines_one_active_per_strategy`)
    to reject a second `approved = 1` row for the same `strategy_id`
    lineage. `approve()` (PR4, Phase 5) is the real approval entry
    point — demote-then-promote in one transaction, manual approval
    only, never auto-promotion (spec `baseline-comparison`, requirement
    "Exactly One Active Baseline Per Strategy, Set by Manual Approval
    Only"). `get_active_for_version()` (PR4) is version-aware: it
    returns the lineage's active baseline ONLY if it was approved
    against the exact strategy version asked for, so a newly
    registered version starts with no active baseline even though the
    lineage's `approved = 1` row (still keyed by `strategy_id` alone)
    has not moved (spec requirement "Baseline Does Not Carry Over
    Across Strategy Versions Automatically").

    Both `create()` and `approve()` (Judgment Day forensic R1, change
    `phase-3-jd-r1-integrity`) check, inside the same transaction as the
    insert, that `backtest_id` belongs to the SAME `strategy_id` lineage
    the baseline is being written for — neither the `backtests (id)`
    foreign key nor the partial unique index otherwise catches a
    baseline pointing at another lineage's backtest. Both also return
    their new `Baseline` constructed directly from the values just
    written rather than a post-commit `SELECT`, closing a race where a
    concurrent same-lineage `approve()` between commit and a re-read
    could flip the row this call just wrote.
    """

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def create(
        self,
        *,
        strategy_id: str,
        backtest_id: int,
        analytics_json: str,
        created_at_utc: str,
        approved: bool | int = False,
    ) -> Baseline:
        """Insert one baseline row. Raises `sqlite3.IntegrityError` if
        `approved` is truthy and `strategy_id` already has another
        `approved = 1` row (partial unique index
        `idx_baselines_one_active_per_strategy`). Raises
        `BaselineLineageMismatchError` if `backtest_id` names a row that
        EXISTS but belongs to a DIFFERENT `strategy_id` lineage — checked
        explicitly, before the insert, inside the same transaction (a
        truly MISSING `backtest_id` is left to the existing
        `backtests (id)` foreign key, which still raises
        `sqlite3.IntegrityError` as before — see
        `_check_backtest_lineage()`). Wrapped in `transaction()` (change
        `phase-4b-resilience-hardening`, WU-1).

        Returns a `Baseline` constructed directly from the values just
        written (change `phase-3-jd-r1-integrity`, Judgment Day forensic
        R1) rather than a post-commit `SELECT` — a concurrent same
        -lineage `approve()` landing between commit and a re-read could
        otherwise flip `approved` out from under this return value."""
        approved_int = int(bool(approved))
        with transaction(self._conn):
            self._check_backtest_lineage(strategy_id, backtest_id)
            cursor = self._conn.execute(
                "INSERT INTO baselines "
                "(strategy_id, backtest_id, analytics_json, approved, created_at_utc) "
                "VALUES (?, ?, ?, ?, ?)",
                (strategy_id, backtest_id, analytics_json, approved_int, created_at_utc),
            )
        return Baseline(
            id=cursor.lastrowid,
            strategy_id=strategy_id,
            backtest_id=backtest_id,
            analytics_json=analytics_json,
            approved=bool(approved_int),
            created_at_utc=created_at_utc,
        )

    def _check_backtest_lineage(self, strategy_id: str, backtest_id: int) -> None:
        """Raise `BaselineLineageMismatchError` if `backtest_id` names a
        `backtests` row that EXISTS but belongs to a DIFFERENT
        `strategy_id` than the one this baseline is being written for.
        A MISSING `backtest_id` is deliberately NOT raised here — that
        case is left to fall through to the existing
        `baselines.backtest_id REFERENCES backtests (id)` foreign key,
        which raises `sqlite3.IntegrityError` exactly as before this fix
        (Judgment Day forensic R1, change `phase-3-jd-r1-integrity`)."""
        row = self._conn.execute(
            "SELECT strategy_id FROM backtests WHERE id = ?", (backtest_id,)
        ).fetchone()
        if row is not None and row[0] != strategy_id:
            raise BaselineLineageMismatchError(
                f"backtest_id {backtest_id!r} belongs to strategy_id {row[0]!r}, "
                f"not the baseline's strategy_id {strategy_id!r}"
            )

    def get(self, baseline_id: int) -> Baseline:
        """Read one baseline row by id. Raises `KeyError` if unknown."""
        row = self._conn.execute(
            f"SELECT {', '.join(_BASELINE_COLUMNS)} FROM baselines WHERE id = ?",
            (baseline_id,),
        ).fetchone()
        if row is None:
            raise KeyError(baseline_id)
        return self._row_to_baseline(row)

    def get_active(self, strategy_id: str) -> Baseline | None:
        """The currently active (`approved = 1`) baseline for
        `strategy_id`, or `None` if it has no active baseline."""
        row = self._conn.execute(
            f"SELECT {', '.join(_BASELINE_COLUMNS)} FROM baselines "
            "WHERE strategy_id = ? AND approved = 1",
            (strategy_id,),
        ).fetchone()
        return self._row_to_baseline(row) if row is not None else None

    def get_active_for_version(self, strategy_id: str, version: int) -> Baseline | None:
        """The active (`approved = 1`) baseline for `strategy_id`'s
        lineage, but ONLY if its approved run was ingested against
        this exact `version` — joins to `backtests.strategy_version`
        through `backtest_id`. A newly registered strategy version
        starts with no active baseline, even while a PRIOR version's
        baseline is still the lineage's one `approved = 1` row (spec
        `baseline-comparison`, requirement "Baseline Does Not Carry
        Over Across Strategy Versions Automatically") — callers that
        need a version-specific answer MUST use this method, never
        `get_active()` alone. The `AND t.strategy_id = b.strategy_id`
        predicate (Judgment Day forensic R1, change
        `phase-3-jd-r1-integrity`) is defense in depth: `create()`/
        `approve()` already refuse to write a cross-lineage baseline
        via `_check_backtest_lineage()`, but this JOIN never silently
        trusts that invariant holds for a row written before that
        check existed, or written by raw SQL bypassing the repository
        entirely."""
        row = self._conn.execute(
            "SELECT b.id, b.strategy_id, b.backtest_id, b.analytics_json, b.approved, "
            "b.created_at_utc FROM baselines b "
            "JOIN backtests t ON t.id = b.backtest_id "
            "WHERE b.strategy_id = ? AND b.approved = 1 AND t.strategy_version = ? "
            "AND t.strategy_id = b.strategy_id",
            (strategy_id, version),
        ).fetchone()
        return self._row_to_baseline(row) if row is not None else None

    def approve(
        self,
        *,
        strategy_id: str,
        backtest_id: int,
        analytics_json: str,
        created_at_utc: str,
    ) -> Baseline:
        """Approve one run's analytics as the active baseline for
        `strategy_id`'s lineage — demote-then-promote in ONE
        `transaction()` (change `phase-4b-resilience-hardening`, WU-1;
        design decision "approve = demote-then-promote in one
        transaction"): any existing `approved = 1` row for this
        `strategy_id` is demoted (`approved = 0`) BEFORE the new row is
        inserted as `approved = 1`, both inside the SAME `with
        transaction(self._conn):` block — a failure on the promote
        `INSERT` (after the demote `UPDATE` already ran) rolls back the
        demote too, so the prior active baseline is never left demoted
        with no replacement; the partial unique index
        (`idx_baselines_one_active_per_strategy`) never sees two
        `approved = 1` rows for the same lineage either way.

        Manual approval ONLY — this is the sole path that ever sets
        `approved = 1`; nothing in `rtb.storage`/`rtb.analytics`
        auto-promotes a "best" run (spec `baseline-comparison`,
        requirement "Exactly One Active Baseline Per Strategy, Set by
        Manual Approval Only").

        Raises `BaselineLineageMismatchError` if `backtest_id` names a
        row that EXISTS but belongs to a DIFFERENT `strategy_id` lineage
        — checked BEFORE the demote `UPDATE` runs, so a mismatched call
        never demotes the prior active baseline at all (same
        `_check_backtest_lineage()` used by `create()`, Judgment Day
        forensic R1, change `phase-3-jd-r1-integrity`).

        Returns a `Baseline` constructed directly from the values just
        written (change `phase-3-jd-r1-integrity`) rather than a
        post-commit `SELECT` — a concurrent same-lineage `approve()`
        landing between commit and a re-read could otherwise return a
        value that no longer matches what THIS call wrote."""
        with transaction(self._conn):
            self._check_backtest_lineage(strategy_id, backtest_id)
            self._conn.execute(
                "UPDATE baselines SET approved = 0 WHERE strategy_id = ? AND approved = 1",
                (strategy_id,),
            )
            cursor = self._conn.execute(
                "INSERT INTO baselines "
                "(strategy_id, backtest_id, analytics_json, approved, created_at_utc) "
                "VALUES (?, ?, ?, 1, ?)",
                (strategy_id, backtest_id, analytics_json, created_at_utc),
            )
        return Baseline(
            id=cursor.lastrowid,
            strategy_id=strategy_id,
            backtest_id=backtest_id,
            analytics_json=analytics_json,
            approved=True,
            created_at_utc=created_at_utc,
        )

    @staticmethod
    def _row_to_baseline(row: tuple[object, ...]) -> Baseline:
        (id_, strategy_id, backtest_id, analytics_json, approved, created_at_utc) = row
        return Baseline(
            id=id_,
            strategy_id=strategy_id,
            backtest_id=backtest_id,
            analytics_json=analytics_json,
            approved=bool(approved),
            created_at_utc=created_at_utc,
        )
