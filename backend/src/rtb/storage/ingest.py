"""Idempotent `BacktestReport` ingestion (PR2, Phase 3).

`ingest_report()` is the SOLE bridge from Phase-2's
`rtb.tester.report.BacktestReport` into `rtb.storage`'s `backtests` /
`deals` tables (design decision "ingest_report() is the sole bridge
from Phase-2 BacktestReport"). It issues no SQL of its own — every
write goes through `rtb.storage.repositories`. Phase 1/2 code is never
imported for writing, only `rtb.tester.report`'s read-only dataclasses
are consumed as ingest input.

Strategy binding
-----------------
`TesterDeal` carries no `magic_number` field (spec `report-ingestion`,
requirement "A BacktestReport Is Persisted Linked to Strategy and
Magic Number" — TesterDeal carries no magic itself). The caller
supplies an explicit `StrategyBinding(strategy_id, version,
magic_number, symbol, timeframe)` naming a strategy row that MUST
already be registered via `StrategyRepository.register()` (design
decision "strategy row must pre-exist"). Ingestion never creates or
mutates the `strategies` table — the `backtests` row's own
`FOREIGN KEY (strategy_id, strategy_version) REFERENCES strategies
(strategy_id, version)` (enforced by `PRAGMA foreign_keys = ON`, set
by `rtb.storage.db.connect()`) rejects an unregistered binding with a
`sqlite3.IntegrityError` before any row is written.

The `deals` table itself has no `magic_number` column — a deal is
"bound to the magic" transitively, through its `backtest_id` foreign
key to the one `backtests` row that carries `binding.magic_number`
(spec requirement "deals bound to caller-supplied strategy_id +
magic_number linkage despite TesterDeal having no magic field").

Idempotency
-----------
Run identity = `sha256` of a canonical JSON document built from the
binding + `report.metrics` + the full ordered `report.deals` list
(design decision "run_hash = sha256 of canonical JSON (binding +
metrics + full deal list; sort_keys, compact separators, floats via
repr)"). Re-ingesting a `BacktestReport` whose content hashes to an
ALREADY-STORED `run_hash` is a zero-write no-op: `ingest_report()`
returns the EXISTING `backtest_id` with `created=False` and inserts no
new `deals` rows (spec requirement "Ingestion Is Idempotent Per Run
Identity"). A report with different content (different params, date
range, metrics, or deals) always hashes differently and always
creates a new `backtests` row plus its own full set of `deals` rows.

Per-deal granularity
---------------------
Every `TesterDeal` field is mapped 1:1 onto a `deals` row: `time` ->
`time_utc` (ISO-8601 string, naive tester server time, stored as-is —
design's "Deal time timezone provenance" open question, deferred),
`deal` -> `deal_ticket`, `order` -> `order_ticket`, all remaining
fields by name. `seq` is assigned by `enumerate()` over
`report.deals` — document order, never re-sorted (spec requirement
"Per-Deal Granularity Is Fully Preserved").
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
from dataclasses import dataclass

from rtb.storage.db import transaction
from rtb.storage.repositories import BacktestRepository, DealRepository
from rtb.tester.report import BacktestReport, TesterDeal

__all__ = ["IngestResult", "StrategyBinding", "ingest_report", "run_hash"]


@dataclass(frozen=True, slots=True)
class StrategyBinding:
    """Explicit strategy linkage supplied by the caller at ingest time.

    Names an ALREADY-REGISTERED `strategies` row via `(strategy_id,
    version)`. `magic_number` MUST match that row's own `magic_number`
    — ingestion never re-derives it from the report (the report has no
    magic field at all) and never creates or mutates `strategies`."""

    strategy_id: str
    version: int
    magic_number: int
    symbol: str
    timeframe: str


@dataclass(frozen=True, slots=True)
class IngestResult:
    """Outcome of one `ingest_report()` call.

    `created=False` means this exact run identity (`run_hash`) was
    already stored — `backtest_id` names the PRE-EXISTING row, and no
    write happened on this call (idempotent no-op)."""

    backtest_id: int
    created: bool
    run_hash: str


def _deal_to_jsonable(deal: TesterDeal) -> dict[str, object]:
    """Canonical, hash-stable JSON representation of one `TesterDeal`.
    Floats are serialized via `repr()` (design decision "floats via
    repr") rather than `json`'s own float formatting, so the hash is
    stable across float representations that would otherwise round-trip
    to the same value but format differently."""
    return {
        "time": deal.time.isoformat(),
        "deal": deal.deal,
        "symbol": deal.symbol,
        "type": deal.type,
        "direction": deal.direction,
        "volume": repr(deal.volume),
        "price": repr(deal.price),
        "order": deal.order,
        "commission": repr(deal.commission),
        "swap": repr(deal.swap),
        "profit": repr(deal.profit),
        "balance": repr(deal.balance),
        "comment": deal.comment,
    }


def run_hash(report: BacktestReport, binding: StrategyBinding) -> str:
    """Deterministic content hash identifying one backtest run: `sha256`
    over a canonical JSON document built from `binding` + `report.metrics`
    + `report.deals` (design decision "run_hash = sha256 of canonical
    JSON (binding + metrics + full deal list; sort_keys, compact
    separators, floats via repr)"). Two calls with equal `report` /
    `binding` content ALWAYS produce the same hash; any difference in
    binding, metrics, or any deal (including deal count/order) ALWAYS
    produces a different hash."""
    metrics = report.metrics
    payload = {
        "binding": {
            "strategy_id": binding.strategy_id,
            "version": binding.version,
            "magic_number": binding.magic_number,
            "symbol": binding.symbol,
            "timeframe": binding.timeframe,
        },
        "metrics": {
            "total_net_profit": repr(metrics.total_net_profit),
            "gross_profit": repr(metrics.gross_profit),
            "gross_loss": repr(metrics.gross_loss),
            "profit_factor": repr(metrics.profit_factor),
            "expected_payoff": repr(metrics.expected_payoff),
            "total_trades": metrics.total_trades,
            "max_drawdown": repr(metrics.max_drawdown),
            "max_drawdown_percent": repr(metrics.max_drawdown_percent),
        },
        "deals": [_deal_to_jsonable(deal) for deal in report.deals],
    }
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def ingest_report(
    conn: sqlite3.Connection,
    report: BacktestReport,
    binding: StrategyBinding,
    *,
    ingested_at_utc: str,
) -> IngestResult:
    """Persist `report` linked to `binding` into `backtests` + `deals`.

    Idempotent per run identity (see `run_hash()`): if a `backtests` row
    with the SAME `run_hash` already exists, this call is a zero-write
    no-op — it returns the EXISTING `backtest_id` with `created=False`
    and inserts no new `deals` rows. Otherwise it inserts exactly one
    new `backtests` row plus one `deals` row per `report.deals` entry,
    each with `seq` = its 0-based position in `report.deals` (document
    order, never re-sorted), and returns `created=True`.

    Raises `sqlite3.IntegrityError` if no `strategies` row matches
    `(binding.strategy_id, binding.version)` — the `backtests` table's
    own composite foreign key rejects an unregistered binding; ingestion
    never creates or mutates `strategies`.

    Atomic (change `phase-4b-resilience-hardening`, WU-1, spec
    `storage-transactions`, requirement "Ingestion is atomic"): the
    `backtests` row and ALL of its `deals` rows are written inside ONE
    `with transaction(conn):` block — a failure at any point (including
    mid-`deals`) rolls back EVERYTHING from this call, leaving no
    orphaned `backtests` row with zero or partial deals. The idempotency
    short-circuit above (`get_by_run_hash()`) therefore only ever matches
    a COMPLETE prior run — a partial run can never have been committed in
    the first place (spec requirement, "idempotency check ignores an
    incomplete prior run" — there is nothing incomplete left to ignore).

    The `run_hash` race re-read stays OUTSIDE the `with transaction(conn):`
    block deliberately: when a concurrent writer wins the race, this
    call's own transaction is rolled back FIRST (by `transaction()`'s own
    exception handling) before the re-read runs, so the re-read always
    sees a clean, fully-committed state — either the racer's complete row
    (found -> `created=False`) or nothing at all (not found -> some other
    integrity violation, re-raised unchanged).
    """
    backtests = BacktestRepository(conn)
    deals_repo = DealRepository(conn)

    hash_value = run_hash(report, binding)

    existing = backtests.get_by_run_hash(hash_value)
    if existing is not None:
        return IngestResult(backtest_id=existing.id, created=False, run_hash=hash_value)

    metrics = report.metrics
    deal_rows = [
        {
            "seq": seq,
            "time_utc": deal.time.isoformat(),
            "deal_ticket": deal.deal,
            "symbol": deal.symbol,
            "type": deal.type,
            "direction": deal.direction,
            "volume": deal.volume,
            "price": deal.price,
            "order_ticket": deal.order,
            "commission": deal.commission,
            "swap": deal.swap,
            "profit": deal.profit,
            "balance": deal.balance,
            "comment": deal.comment,
        }
        for seq, deal in enumerate(report.deals)
    ]

    try:
        with transaction(conn):
            backtest = backtests.create(
                run_hash=hash_value,
                strategy_id=binding.strategy_id,
                strategy_version=binding.version,
                magic_number=binding.magic_number,
                symbol=binding.symbol,
                timeframe=binding.timeframe,
                ingested_at_utc=ingested_at_utc,
                total_net_profit=metrics.total_net_profit,
                gross_profit=metrics.gross_profit,
                gross_loss=metrics.gross_loss,
                profit_factor=metrics.profit_factor,
                expected_payoff=metrics.expected_payoff,
                total_trades=metrics.total_trades,
                max_drawdown=metrics.max_drawdown,
                max_drawdown_percent=metrics.max_drawdown_percent,
            )
            if deal_rows:
                deals_repo.create_many(backtest.id, deal_rows)
    except sqlite3.IntegrityError:
        # The check above (`get_by_run_hash`) and the `create()` inside
        # the transaction are check-then-act, not atomic: a concurrent
        # ingest of the SAME run identity can win the race and insert its
        # `backtests` row in between, tripping the `run_hash UNIQUE`
        # constraint here. By the time we reach this `except`,
        # `transaction()` has already rolled back this call's own
        # (failed) attempt in full. Re-read: if a row with this exact
        # `run_hash` now exists, the promised idempotent contract still
        # holds — treat it as the `created=False` no-op it always was
        # meant to be, pointing at whichever row won the race, and insert
        # no `deals` of our own. Any OTHER integrity violation (e.g. an
        # unregistered strategy binding's foreign key) has no matching
        # row to find, so it still propagates unchanged.
        raced_existing = backtests.get_by_run_hash(hash_value)
        if raced_existing is None:
            raise
        return IngestResult(backtest_id=raced_existing.id, created=False, run_hash=hash_value)

    return IngestResult(backtest_id=backtest.id, created=True, run_hash=hash_value)
