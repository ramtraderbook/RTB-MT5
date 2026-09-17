"""Tests for the `rtb.storage` migration runner (PR1, Phase 1).

Covers spec `strategy-persistence` scenarios: schema created on first
use with `schema_version` tracked, repeated init is a no-op, and a
downgrade attempt is rejected without mutating the database.

Mandatory RED tests (task 1.2-1.4): written before `rtb.storage.db`
and `rtb.storage.schema` existed and failed at collection time
(`ModuleNotFoundError`). They now pass against `db.py`/`schema.py`
(tasks 1.5-1.6).
"""

from __future__ import annotations

import inspect
import re
import sqlite3

import pytest

from rtb.storage import db, schema
from rtb.storage.errors import SchemaDowngradeError


def _table_names(conn: sqlite3.Connection) -> set[str]:
    rows = conn.execute(
        "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"
    ).fetchall()
    return {row[0] for row in rows}


class TestFreshInitCreatesSchema:
    """Spec scenario: first run creates schema + schema_version recorded."""

    def test_fresh_connect_creates_expected_tables(self) -> None:
        conn = db.connect(":memory:")

        assert _table_names(conn) >= {"strategies", "backtests", "deals", "baselines"}

    def test_fresh_connect_records_current_user_version(self) -> None:
        conn = db.connect(":memory:")

        version = conn.execute("PRAGMA user_version").fetchone()[0]
        assert version == schema.latest_version()
        assert version > 0

    def test_fresh_connect_enables_wal_and_foreign_keys(self, tmp_path) -> None:
        conn = db.connect(tmp_path / "wal_check.sqlite3")

        journal_mode = conn.execute("PRAGMA journal_mode").fetchone()[0]
        foreign_keys = conn.execute("PRAGMA foreign_keys").fetchone()[0]
        assert journal_mode.lower() == "wal"
        assert foreign_keys == 1


class TestProfessionalAttemptRetryLineage:
    def test_migration_062_adds_retry_lineage_columns(self) -> None:
        conn = db.connect(":memory:")

        columns = {
            row[1] for row in conn.execute("PRAGMA table_info(professional_stage_attempts)")
        }

        assert dict(schema.MIGRATIONS)[62] == schema._MIGRATION_062_PROFESSIONAL_RETRY_LINEAGE
        assert {"shortlist_position", "retry_ordinal"} <= columns
        with pytest.raises(sqlite3.IntegrityError, match="retry lineage"):
            conn.execute(
                "INSERT INTO professional_stage_attempts "
                "(attempt_id,candidate_id,stage,ordinal,state,identity_json,dispatched_at_utc) "
                "VALUES ('a',1,'winner-revalidation',1,'DISPATCHED','{}','now')"
            )


class TestMissionBudgetReservationLedger:
    def test_migration_079_installs_append_only_reservation_ledger(self) -> None:
        conn = db.connect(":memory:")
        objects = {
            row[0]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type IN ('table','trigger')"
            )
        }

        assert dict(schema.MIGRATIONS)[79] == (
            schema._MIGRATION_079_UNATTENDED_MISSION_EXECUTION_BUDGET_RESERVATIONS
        )
        assert dict(schema.MIGRATIONS)[80] == (
            schema._MIGRATION_080_UNATTENDED_MISSION_BUDGET_RESERVATION_MICROSECONDS
        )
        assert dict(schema.MIGRATIONS)[81] == (
            schema._MIGRATION_081_UNATTENDED_MISSION_BINDING_REINSERT_GUARDS
        )
        assert {
            "unattended_mission_budget_reservations",
            "unattended_mission_budget_reservations_no_update",
            "unattended_mission_budget_reservations_no_delete",
            "unattended_mission_budget_reservations_no_reinsert",
            "unattended_mission_budget_reservations_requires_write_authority",
            "unattended_mission_budget_reservations_domain",
            "unattended_mission_campaign_bindings_no_reinsert",
            "unattended_mission_drive_bindings_no_reinsert",
        } <= objects


class TestRepeatedInitIsNoOp:
    """Spec scenario: repeated init at current schema_version leaves data
    unchanged."""

    def test_reapplying_migrations_on_open_connection_is_noop(self) -> None:
        conn = db.connect(":memory:")
        conn.execute(
            "INSERT INTO strategies (strategy_id, version, magic_number, symbol, "
            "timeframe, created_at_utc) VALUES (?, ?, ?, ?, ?, ?)",
            ("ea_alpha", 1, 100001, "EURUSD", "H1", "2026-01-01T00:00:00Z"),
        )
        conn.commit()
        version_before = conn.execute("PRAGMA user_version").fetchone()[0]

        result = schema.apply_migrations(conn)

        version_after = conn.execute("PRAGMA user_version").fetchone()[0]
        rows = conn.execute("SELECT strategy_id FROM strategies").fetchall()
        assert result == version_before
        assert version_after == version_before
        assert rows == [("ea_alpha",)]

    def test_reconnecting_to_same_file_preserves_data(self, tmp_path) -> None:
        db_path = tmp_path / "repeat_init.sqlite3"
        conn1 = db.connect(db_path)
        conn1.execute(
            "INSERT INTO strategies (strategy_id, version, magic_number, symbol, "
            "timeframe, created_at_utc) VALUES (?, ?, ?, ?, ?, ?)",
            ("ea_beta", 1, 100002, "GBPUSD", "M15", "2026-01-01T00:00:00Z"),
        )
        conn1.commit()
        conn1.close()

        conn2 = db.connect(db_path)

        rows = conn2.execute("SELECT strategy_id FROM strategies").fetchall()
        assert rows == [("ea_beta",)]
        assert conn2.execute("PRAGMA user_version").fetchone()[0] == schema.latest_version()


class TestDowngradeRejected:
    """Spec scenario: downgrade attempt raises explicit error, no
    mutation."""

    def test_downgrade_target_raises_without_mutating_version(self) -> None:
        conn = db.connect(":memory:")
        version_before = conn.execute("PRAGMA user_version").fetchone()[0]

        with pytest.raises(SchemaDowngradeError):
            schema.apply_migrations(conn, target_version=version_before - 1)

        version_after = conn.execute("PRAGMA user_version").fetchone()[0]
        assert version_after == version_before

    def test_downgrade_target_raises_without_dropping_tables(self) -> None:
        conn = db.connect(":memory:")
        tables_before = _table_names(conn)

        with pytest.raises(SchemaDowngradeError):
            schema.apply_migrations(conn, target_version=0)

        assert _table_names(conn) == tables_before


# Matches `RAISE(` case-INSENSITIVELY with optional whitespace before the
# paren (JD-A round-1: SQLite keywords are case-insensitive, so a future
# lowercase `raise(abort, 'a' || 'b')` is just as broken and must not evade
# the lint). `re.IGNORECASE`.
_RAISE_CALL_RE = re.compile(r"raise\s*\(", re.IGNORECASE)


def _find_raise_spans(source: str) -> list[str]:
    """Quote-aware paren-depth scanner (change
    `state-machine-structural-hardening`, spec `campaign-state-machine`
    delta, requirement "RAISE Messages Are Single String Literals"):
    finds every `RAISE(` occurrence in `source` (case-insensitive, with
    optional whitespace before the paren) and returns, for each, the
    STRUCTURAL text strictly BETWEEN its opening paren and its OWN
    matching closing paren -- with the contents of single-quoted SQL
    string literals REMOVED. Paren depth and single-quoted-string state
    (including a doubled `''` escaped-quote) are tracked so a literal's
    own `(`/`)`/`'` are never mistaken for the call's structural
    delimiters, AND so a `||` that appears INSIDE a message literal (as
    ordinary text) is not mistaken for genuine `||` message concatenation
    -- only a `||` OUTSIDE the quotes breaks SQLite < 3.47 (JD-B round-1).
    A `RAISE(` with no matching close (malformed source) raises
    `ValueError` rather than silently returning a truncated/empty span."""
    spans: list[str] = []
    for match in _RAISE_CALL_RE.finditer(source):
        i = match.end()
        depth = 1
        in_string = False
        structural: list[str] = []
        while i < len(source):
            ch = source[i]
            if in_string:
                if ch == "'":
                    if i + 1 < len(source) and source[i + 1] == "'":
                        i += 2
                        continue
                    in_string = False
                # characters inside a string literal are NOT structural
            else:
                if ch == "'":
                    in_string = True
                elif ch == "(":
                    depth += 1
                    structural.append(ch)
                elif ch == ")":
                    depth -= 1
                    if depth == 0:
                        spans.append("".join(structural))
                        break
                    structural.append(ch)
                else:
                    structural.append(ch)
            i += 1
        else:
            raise ValueError(
                f"unterminated RAISE( starting at offset {match.start()} -- malformed source"
            )
    return spans


class TestRaiseMessagesAreSingleStringLiterals:
    """Spec `campaign-state-machine` delta, requirement "RAISE Messages
    Are Single String Literals": no `RAISE(...)` call anywhere in
    `schema.py` (including migration 008's new triggers) concatenates
    its message with `||` -- SQLite versions below 3.47 do not accept a
    concatenation expression as `RAISE()`'s message argument."""

    # Actual count at the time this floor was set: 38 (spread across
    # every migration's trigger bodies plus a handful of docstring/
    # comment prose mentions of `RAISE(ABORT)`/`RAISE()`). Floored well
    # below that, and well above zero, so a scanner that regresses to
    # matching nothing (e.g. a broken `RAISE(` literal, or `source`
    # accidentally resolving to an empty/wrong module) fails loudly
    # instead of green-washing an empty pass.
    _MIN_RAISE_OCCURRENCES = 35

    def test_no_raise_call_concatenates_its_message_with_double_pipe(self) -> None:
        source = inspect.getsource(schema)

        spans = _find_raise_spans(source)

        assert len(spans) >= self._MIN_RAISE_OCCURRENCES, (
            f"expected at least {self._MIN_RAISE_OCCURRENCES} RAISE( occurrences in "
            f"schema.py, found {len(spans)} -- scanner may be broken (matching "
            "nothing) rather than the schema genuinely shrinking"
        )
        violations = [span for span in spans if "||" in span]
        assert violations == [], (
            f"found {len(violations)} RAISE(...) call(s) concatenating their message "
            f"with `||` (SQLite < 3.47 incompatible): {violations!r}"
        )
