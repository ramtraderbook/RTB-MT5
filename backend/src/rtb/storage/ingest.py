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
Identity").

ACTUAL guarantee (corrected, Judgment Day forensic R1, change
`phase-3-jd-r1-integrity`; the run_hash covers ONLY the binding,
`report.metrics`, and the full ordered `report.deals` list): two runs
whose binding, metrics, AND deals are ALL identical are, by design,
treated as ONE run identity — this is true even if some other input the
hash does not cover (e.g. an un-captured tester run window or
parameter) differed between them. Any difference in binding, metrics,
or any deal (including deal count/order) always hashes differently and
always creates a new `backtests` row plus its own full set of `deals`
rows.

Strategy binding validation
-----------------------------
Before any write, `ingest_report()` also checks the caller-supplied
`binding` against the ALREADY-REGISTERED `strategies` row for
`(binding.strategy_id, binding.version)`, when one exists — see
`_validate_binding_against_registered_strategy()`. A binding whose
`magic_number`/`symbol`/`timeframe` contradicts that registered row
raises `StrategyBindingMismatchError` (Judgment Day forensic R1, change
`phase-3-jd-r1-integrity`); an UNREGISTERED binding still falls through
to the pre-existing `sqlite3.IntegrityError` FK-violation path,
unchanged.

Per-deal granularity
---------------------
Every `TesterDeal` field is mapped 1:1 onto a `deals` row: `time` ->
the domain `time_value` (ISO-8601 string, naive tester server time,
stored as-is with unknown-offset provenance; the legacy SQL column remains
named `time_utc` for schema compatibility),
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

from rtb.storage.backtest_snapshots import SnapshotWrite, record_snapshot
from rtb.storage.campaigns import CandidateBacktestRepository
from rtb.storage.db import on_commit, transaction
from rtb.storage.errors import CandidateBacktestConflictError, StrategyBindingMismatchError
from rtb.storage.repositories import (
    BacktestOpeningRepository,
    BacktestRepository,
    DealRepository,
    StrategyRepository,
)
from rtb.storage.trade_metrics import compute_and_store_trade_metrics
from rtb.tester.report import BacktestReport, TesterDeal

__all__ = [
    "CandidateStageBinding",
    "IngestResult",
    "StrategyBinding",
    "ingest_report",
    "run_hash",
]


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


@dataclass(frozen=True, slots=True)
class CandidateStageBinding:
    """Durable provenance and optional canonical execution context.

    Sensitivity stages require all three context fields at the schema
    boundary; other stages retain the context-free migration-025 shape.
    """

    candidate_id: int
    stage: str
    recorded_at_utc: str
    inputs_json: str | None = None
    evaluation_from_utc: str | None = None
    evaluation_to_utc: str | None = None


def _bind_candidate_stage(
    conn: sqlite3.Connection,
    *,
    backtest_id: int,
    binding: CandidateStageBinding,
) -> bool:
    repository = CandidateBacktestRepository(conn)
    existing_evidence = repository.get_evidence(binding.candidate_id, binding.stage)
    existing = existing_evidence.backtest_id if existing_evidence is not None else None
    if existing is None:
        repository.record(
            candidate_id=binding.candidate_id,
            stage=binding.stage,
            backtest_id=backtest_id,
            recorded_at_utc=binding.recorded_at_utc,
            inputs_json=binding.inputs_json,
            evaluation_from_utc=binding.evaluation_from_utc,
            evaluation_to_utc=binding.evaluation_to_utc,
        )
        return True
    context = (
        binding.inputs_json,
        binding.evaluation_from_utc,
        binding.evaluation_to_utc,
    )
    existing_context = (
        existing_evidence.inputs_json,
        existing_evidence.evaluation_from_utc,
        existing_evidence.evaluation_to_utc,
    )
    if existing != backtest_id or existing_context != context:
        raise CandidateBacktestConflictError(
            f"candidate row {binding.candidate_id!r} stage {binding.stage!r} "
            f"is already bound to backtest/context {existing!r}/{existing_context!r}, "
            f"not {backtest_id!r}/{context!r}"
        )
    return False


def _record_retained_snapshot(
    conn: sqlite3.Connection,
    *,
    backtest_id: int,
    candidate_stage: CandidateStageBinding,
    recorded_at_utc: str,
    snapshot: SnapshotWrite | None,
) -> None:
    """Append the retained extension, inside the caller's own transaction.

    A no-op without a snapshot, so every stage that has no extension behaves
    exactly as before. With one, the row commits together with the `backtests`
    row it describes: a refusal here rolls the whole ingestion back rather than
    leaving a run whose evidence is missing from the extension layer.
    """
    if snapshot is None:
        return
    record_snapshot(
        conn,
        backtest_id=backtest_id,
        candidate_db_id=candidate_stage.candidate_id,
        recorded_at_utc=recorded_at_utc,
        write=snapshot,
        expected_stage=candidate_stage.stage,
    )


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


def _validate_binding_against_registered_strategy(
    strategies: StrategyRepository, binding: StrategyBinding
) -> None:
    """Raise `StrategyBindingMismatchError` if the ALREADY-REGISTERED
    `strategies` row for `(binding.strategy_id, binding.version)`
    disagrees with `binding`'s own `magic_number`/`symbol`/`timeframe`
    (Judgment Day forensic R1 fix, change `phase-3-jd-r1-integrity`) —
    without this, a binding contradicting the registered strategy was
    silently stored, since the `backtests` table's own composite
    foreign key only checks that `(strategy_id, version)` EXISTS, never
    that the rest of the binding agrees with it.

    If NO `strategies` row is registered yet for `(binding.strategy_id,
    binding.version)` (`StrategyRepository.get()` raises `KeyError`),
    this is deliberately a no-op — that case is left to the existing
    `backtests` foreign key, which still rejects the unregistered
    binding with `sqlite3.IntegrityError` exactly as before this fix."""
    try:
        registered = strategies.get(binding.strategy_id, binding.version)
    except KeyError:
        return

    mismatched_fields = [
        field
        for field, registered_value, binding_value in (
            ("magic_number", registered.magic_number, binding.magic_number),
            ("symbol", registered.symbol, binding.symbol),
            ("timeframe", registered.timeframe, binding.timeframe),
        )
        if registered_value != binding_value
    ]
    if mismatched_fields:
        raise StrategyBindingMismatchError(
            f"binding for (strategy_id={binding.strategy_id!r}, version={binding.version!r}) "
            f"disagrees with the registered strategy on: {', '.join(mismatched_fields)}"
        )


def run_hash(
    report: BacktestReport,
    binding: StrategyBinding,
    candidate_stage: CandidateStageBinding | None = None,
) -> str:
    """Deterministic content hash identifying one backtest run: `sha256`
    over a canonical JSON document built from `binding` + `report.metrics`
    + `report.deals` (design decision "run_hash = sha256 of canonical
    JSON (binding + metrics + full deal list; sort_keys, compact
    separators, floats via repr)"). Two calls with equal `report` /
    `binding` content ALWAYS produce the same hash; any difference in
    binding, metrics, or any deal (including deal count/order) ALWAYS
    produces a different hash.

    ACTUAL guarantee (corrected, Judgment Day forensic R1, change
    `phase-3-jd-r1-integrity`): run identity covers ONLY `binding` +
    `report.metrics` + the full ordered `report.deals` list. Two runs
    identical on all three of those are, BY DESIGN, the same run
    identity — even if some other un-captured input (e.g. the tester's
    date-range/parameter window) differed between them. This is not an
    "always different content always different hash" guarantee over the
    full `BacktestReport`/`StrategyBinding` input space; it is a
    guarantee over exactly the fields this function reads."""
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
    if candidate_stage is not None and candidate_stage.inputs_json is not None:
        payload["execution_context"] = {
            "inputs": json.loads(candidate_stage.inputs_json),
            "evaluation_from_utc": candidate_stage.evaluation_from_utc,
            "evaluation_to_utc": candidate_stage.evaluation_to_utc,
        }
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def ingest_report(
    conn: sqlite3.Connection,
    report: BacktestReport,
    binding: StrategyBinding,
    *,
    ingested_at_utc: str,
    candidate_stage: CandidateStageBinding | None = None,
    snapshot: SnapshotWrite | None = None,
) -> IngestResult:
    """Persist `report` linked to `binding` into `backtests` + `deals`.

    Idempotent per run identity (see `run_hash()`): if a `backtests` row
    with the SAME `run_hash` already exists, this call is a zero-write
    no-op — it returns the EXISTING `backtest_id` with `created=False`
    and inserts no new `deals` rows. Otherwise it inserts exactly one
    new `backtests` row plus one `deals` row per `report.deals` entry,
    each with `seq` = its 0-based position in `report.deals` (document
    order, never re-sorted), and returns `created=True`.

    When `candidate_stage` is supplied, the candidate/stage provenance
    row is committed in the SAME transaction as a newly created run. For
    an idempotent existing run, the association is added transactionally
    before returning. Repeating the same association is a no-op; binding
    that candidate stage to a different backtest raises
    `CandidateBacktestConflictError`.

    Raises `sqlite3.IntegrityError` if no `strategies` row matches
    `(binding.strategy_id, binding.version)` — the `backtests` table's
    own composite foreign key rejects an unregistered binding; ingestion
    never creates or mutates `strategies`.

    `snapshot` (change `model1-is-results`, unit U2) is the ADDITIVE
    retained-evidence extension for this run, and it is written INSIDE the
    same transaction as the run it describes — created runs, idempotent
    replays and the run-hash race path alike. It requires
    `candidate_stage`, because the extension is associated with the exact
    candidate row and stage the run was ingested for. A refusal from the
    extension (missing/conflicting evidence) rolls back this call's own
    writes and propagates, so the original run never reaches a committed
    state whose extension was silently dropped, and nothing here can
    approve a candidate.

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
    openings_repo = BacktestOpeningRepository(conn)
    strategies = StrategyRepository(conn)

    if snapshot is not None and candidate_stage is None:
        raise ValueError(
            "a retained snapshot requires the candidate stage association it describes"
        )

    hash_value = run_hash(report, binding, candidate_stage)

    existing = backtests.get_by_run_hash(hash_value)
    if existing is not None:
        if candidate_stage is not None:
            with transaction(conn):
                inserted = _bind_candidate_stage(
                    conn, backtest_id=existing.id, binding=candidate_stage
                )
                _record_retained_snapshot(
                    conn, backtest_id=existing.id, candidate_stage=candidate_stage,
                    recorded_at_utc=ingested_at_utc, snapshot=snapshot,
                )
                if inserted:
                    on_commit(conn, lambda: compute_and_store_trade_metrics(conn, existing.id))
        return IngestResult(backtest_id=existing.id, created=False, run_hash=hash_value)

    metrics = report.metrics
    deal_rows = [
        {
            "seq": seq,
            "time_value": deal.time.isoformat(),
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
            # Validate binding provenance INSIDE the `BEGIN IMMEDIATE`
            # write lock (Judgment Day forensic R2 fix, change
            # `phase-3-jd-r1-integrity`): reading the `strategies` row here
            # — not before the transaction — closes the TOCTOU window where
            # a concurrent `StrategyRepository.register()` of the same
            # (strategy_id, version) with a DIFFERENT magic/symbol/timeframe
            # could commit between an outside-the-lock check and this
            # call's FK-only INSERT, letting a mismatched binding through.
            # Under the held write lock the check and the INSERT see one
            # consistent snapshot: an already-registered row is validated;
            # a still-unregistered one falls through to the composite FK.
            _validate_binding_against_registered_strategy(strategies, binding)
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
            # THE OPENING PAIR, inside the same transaction as the row it
            # belongs to.
            #
            # THIS MAKES INGESTION REQUIRE SCHEMA >= 26, and that is
            # deliberate rather than overlooked -- a test written to
            # exercise a schema-25 database found it. `db.connect()`
            # always migrates to `latest_version()`, so a schema below 26
            # is not a state production can be in; the state production
            # DOES have is rows ingested before 026 existed, which is a
            # READ-side concern and is handled there. Guarding the write
            # against a schema nobody runs would only hide a genuine
            # migration failure. `parse_report()` reads the leading
            # `type='balance'` deposit row into `opening_balance` /
            # `opening_balance_at` and its own comment says why both are
            # kept: "the level is derivable from the first deal but the
            # TIME is not -- and the elapsed span is half of what a
            # stagnation figure means". Ingestion then dropped both, so
            # every consumer reading a balance series back out of `deals`
            # had to re-derive the level and could not derive the time at
            # all.
            #
            # BOTH OR NEITHER, checked rather than assumed.
            # `parse_report()` always writes the two together, but
            # `BacktestReport` declares them as independent optionals and
            # `summarize_backtest_report` REFUSES a half-populated pair
            # rather than dropping it.
            #
            # Migration 026 declares both columns NOT NULL, so writing one
            # half raises `sqlite3.IntegrityError` INSIDE this
            # transaction. MEASURED, because a first version of this
            # comment guessed and guessed wrong: it does NOT get swallowed
            # by the `except sqlite3.IntegrityError` below -- the rollback
            # leaves no row for the re-read to find, so it re-raises. What
            # it actually costs is worse and simpler. The whole ingest
            # fails with "NOT NULL constraint failed:
            # backtest_openings.opening_balance_at_utc", and the
            # `backtests` row and all of its deals roll back with it
            # (verified: 0 rows in each). A run's entire evidence lost
            # over half a presentational fact.
            #
            # So the pair is tested BEFORE the write, and a half-populated
            # report simply records no opening: absence is already the
            # honest reading for a report whose deals table had no leading
            # balance row.
            if (
                report.opening_balance is not None
                and report.opening_balance_at is not None
            ):
                openings_repo.record(
                    backtest_id=backtest.id,
                    opening_balance=report.opening_balance,
                    opening_balance_at_utc=report.opening_balance_at.isoformat(),
                )
            if candidate_stage is not None:
                _bind_candidate_stage(
                    conn, backtest_id=backtest.id, binding=candidate_stage
                )
                _record_retained_snapshot(
                    conn, backtest_id=backtest.id, candidate_stage=candidate_stage,
                    recorded_at_utc=ingested_at_utc, snapshot=snapshot,
                )
            on_commit(conn, lambda: compute_and_store_trade_metrics(conn, backtest.id))
    except sqlite3.IntegrityError:
        # A joined transaction still contains this call's partial writes. They
        # cannot be a concurrent winner; let the owning transaction roll back.
        if conn.in_transaction:
            raise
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
        if candidate_stage is not None:
            with transaction(conn):
                inserted = _bind_candidate_stage(
                    conn, backtest_id=raced_existing.id, binding=candidate_stage
                )
                _record_retained_snapshot(
                    conn, backtest_id=raced_existing.id, candidate_stage=candidate_stage,
                    recorded_at_utc=ingested_at_utc, snapshot=snapshot,
                )
                if inserted:
                    on_commit(
                        conn, lambda: compute_and_store_trade_metrics(conn, raced_existing.id)
                    )
        return IngestResult(backtest_id=raced_existing.id, created=False, run_hash=hash_value)

    return IngestResult(backtest_id=backtest.id, created=True, run_hash=hash_value)
