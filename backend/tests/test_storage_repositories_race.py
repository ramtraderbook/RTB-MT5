"""RED tests for WU-6 (`StrategyRepository.register()` check-then-insert
race) of `phase-4b-resilience-hardening` (Engram
`sdd/phase-4b-resilience-hardening/spec` #2879, capability
`strategy-persistence`, requirement "register() concurrent-duplicate
race ... raises the SAME typed domain error as the synchronous
duplicate case, never a raw `sqlite3.IntegrityError` — same treatment
as ingest's race handling").

`register()` is check-then-insert (two `SELECT`s, then an `INSERT`): a
concurrent writer that inserts a matching row in the window between
the checks and the `INSERT` currently surfaces as a raw
`sqlite3.IntegrityError` from the bare `UNIQUE` constraint, instead of
the documented `DuplicateStrategyVersionError`/`DuplicateMagicNumberError`.

REVISED for WU-1 (`phase-4b-resilience-hardening`, spec
`storage-transactions`): `register()` now opens its OWN `BEGIN
IMMEDIATE` (via `db.transaction()`) before either check runs, which
takes the write lock up front and SERIALIZES concurrent writers against
this call for the whole duration of `register()` — a genuinely separate
connection attempting a colliding write now BLOCKS until this call's
transaction resolves, instead of interleaving with its checks. The
original same-connection, call-count-based proxy technique this file
used to simulate "a concurrent writer wins the race mid-check" broke
under that new discipline: injecting the racing row via the SAME
connection landed INSIDE `register()`'s own now-open transaction, so
`register()`'s own `conn.rollback()` (on raising the typed error) undid
the "concurrent" write too — an artifact of using one shared connection
to fake two sessions, not a real regression.

These tests now target `register()`'s one REMAINING race blind spot
honestly: an already-committed colliding row (inserted and committed by
a genuinely separate, PRIOR write — fully resolved before `register()`
is even called, so it can never be touched by `register()`'s own
rollback) that `register()`'s own pre-check
(`_find_existing_version`/`_find_existing_magic`) fails to see on its
FIRST call — simulated here by monkeypatching that check's first call
to lie ("not found") once, then behave normally after (same technique
`test_storage_ingest_race.py` uses for `BacktestRepository.get_by_run_hash`).
This still exercises the exact code under test — the `except
sqlite3.IntegrityError` → re-read → typed-error translation — as
defense-in-depth, without relying on an interleaving that `transaction()`
now structurally prevents.
"""

from __future__ import annotations

import sqlite3

import pytest

from rtb.storage import db
from rtb.storage.errors import DuplicateMagicNumberError, DuplicateStrategyVersionError
from rtb.storage.repositories import StrategyRepository

_INSERT_STRATEGY_SQL = (
    "INSERT INTO strategies "
    "(strategy_id, version, magic_number, symbol, timeframe, created_at_utc) "
    "VALUES (?, ?, ?, ?, ?, ?)"
)


@pytest.fixture
def conn() -> sqlite3.Connection:
    return db.connect(":memory:")


class TestConcurrentStrategyVersionRaceRaisesTypedError:
    """A colliding `(strategy_id, version)` row already exists,
    genuinely committed BEFORE `register()` is even called — but
    `register()`'s own pre-check misses it on its first call (simulated
    blind spot). The resulting `sqlite3.IntegrityError` from the
    `INSERT` must be translated to `DuplicateStrategyVersionError`,
    never left raw — and the pre-existing row (committed independently
    of `register()`'s own transaction) must still be exactly one row
    afterward, untouched by `register()`'s rollback."""

    def test_race_on_strategy_id_version_raises_typed_error_not_raw_integrity_error(
        self, conn: sqlite3.Connection, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        conn.execute(
            _INSERT_STRATEGY_SQL,
            ("EURUSD_H1_0021", 1, 999999, "GBPUSD", "M15", "2026-01-02T00:00:00Z"),
        )
        conn.commit()

        original_find_existing_version = StrategyRepository._find_existing_version
        state = {"calls": 0}

        def blind_first_call(
            self: StrategyRepository, strategy_id: str, version: int
        ) -> bool:
            state["calls"] += 1
            if state["calls"] == 1:
                return False
            return original_find_existing_version(self, strategy_id, version)

        monkeypatch.setattr(StrategyRepository, "_find_existing_version", blind_first_call)

        repo = StrategyRepository(conn)

        with pytest.raises(DuplicateStrategyVersionError):
            repo.register(
                strategy_id="EURUSD_H1_0021",
                version=1,
                magic_number=100001,
                symbol="EURUSD",
                timeframe="H1",
                created_at_utc="2026-01-01T00:00:00Z",
            )

        count = conn.execute(
            "SELECT COUNT(*) FROM strategies WHERE strategy_id = ? AND version = ?",
            ("EURUSD_H1_0021", 1),
        ).fetchone()[0]
        assert count == 1


class TestConcurrentMagicNumberRaceRaisesTypedError:
    """A colliding `magic_number` row already exists, genuinely committed
    BEFORE `register()` is even called — but `register()`'s own
    pre-check misses it on its first call (simulated blind spot). The
    resulting `sqlite3.IntegrityError` from the `INSERT` must be
    translated to `DuplicateMagicNumberError`, never left raw."""

    def test_race_on_magic_number_raises_typed_error_not_raw_integrity_error(
        self, conn: sqlite3.Connection, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        conn.execute(
            _INSERT_STRATEGY_SQL,
            ("GBPUSD_M15_0099", 1, 100001, "GBPUSD", "M15", "2026-01-02T00:00:00Z"),
        )
        conn.commit()

        original_find_existing_magic = StrategyRepository._find_existing_magic
        state = {"calls": 0}

        def blind_first_call(self: StrategyRepository, magic_number: int) -> bool:
            state["calls"] += 1
            if state["calls"] == 1:
                return False
            return original_find_existing_magic(self, magic_number)

        monkeypatch.setattr(StrategyRepository, "_find_existing_magic", blind_first_call)

        repo = StrategyRepository(conn)

        with pytest.raises(DuplicateMagicNumberError):
            repo.register(
                strategy_id="EURUSD_H1_0021",
                version=1,
                magic_number=100001,
                symbol="EURUSD",
                timeframe="H1",
                created_at_utc="2026-01-01T00:00:00Z",
            )

        count = conn.execute(
            "SELECT COUNT(*) FROM strategies WHERE magic_number = ?", (100001,)
        ).fetchone()[0]
        assert count == 1
