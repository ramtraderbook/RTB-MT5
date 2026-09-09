"""Tests for the planted-rowid audit (`rtb.storage.rowid_audit`).

The audit only earns its keep if it (a) actually fires on the condition
it exists for, (b) stays quiet on a healthy database, and (c) never
reports `'clean'` when it could not look. All three are asserted, and
the SQLite behaviour the whole thing rests on is PROBED rather than
assumed -- two independent reviewers each gave a different wrong answer
about it.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from rtb.storage import db, schema
from rtb.storage.rowid_audit import audit_non_positive_rowids

_INSERT_STRATEGY = (
    "INSERT INTO strategies (strategy_id, version, magic_number, symbol, "
    "timeframe, created_at_utc) VALUES "
    "(?, 1, ?, 'EURUSD', 'H1', '2024-05-01T00:00:00Z')"
)

_INSERT_BACKTEST = (
    "INSERT INTO backtests (run_hash, strategy_id, strategy_version, "
    "magic_number, symbol, timeframe, ingested_at_utc, total_net_profit, "
    "gross_profit, gross_loss, total_trades) VALUES "
    "(?, 'strat-a', 1, ?, 'EURUSD', 'H1', '2024-05-01T00:00:00Z', 10.0, "
    "20.0, -10.0, 2)"
)

_INSERT_DEAL = (
    "INSERT INTO deals (backtest_id, seq, time_utc, deal_ticket, symbol, "
    "type, volume, price, commission, swap, profit) VALUES "
    "(1, ?, ?, ?, 'EURUSD', 'buy', 0.1, 1.1, 0.0, 0.0, 1.0)"
)


def _raw_connect(
    path: Path, *, target_version: int | None = None
) -> sqlite3.Connection:
    """`recursive_triggers` left at SQLite's DEFAULT (OFF) -- the
    configuration of every connection this codebase did not open, and
    the one a planting attacker would have."""
    conn = sqlite3.connect(path)
    schema.apply_migrations(conn, target_version=target_version)
    return conn


def _seed(conn: sqlite3.Connection) -> None:
    conn.execute(_INSERT_STRATEGY, ("strat-a", 4242))
    conn.execute(_INSERT_BACKTEST, ("run-a", 1))
    conn.execute(_INSERT_DEAL, (0, "2024-01-02T00:00:00Z", 555))
    conn.commit()


class TestTheBehaviourThisRestsOn:
    def test_new_rowid_is_a_non_positive_placeholder(self, tmp_path: Path) -> None:
        """Probed, not assumed.

        If SQLite ever changes this, the audit stays CORRECT -- a
        positive placeholder would be an unused rowid, matching no
        existing row -- but the reason it is needed would have changed,
        and this test says so instead of letting the module's prose
        quietly go stale.
        """
        conn = sqlite3.connect(tmp_path / "probe.db")
        try:
            conn.execute("CREATE TABLE t (id INTEGER PRIMARY KEY, v TEXT)")
            conn.execute("CREATE TABLE seen (raw)")
            conn.execute(
                "CREATE TRIGGER tr BEFORE INSERT ON t "
                "BEGIN INSERT INTO seen (raw) VALUES (NEW.id); END"
            )
            conn.execute("INSERT INTO t (v) VALUES ('x')")
            observed = conn.execute("SELECT raw FROM seen").fetchone()[0]
            assert observed is not None and observed <= 0, (
                f"NEW.id was {observed!r}. The planted-rowid block this "
                "audit detects depends on that value being non-positive "
                "for an omitted rowid; re-read rowid_audit's docstring."
            )
        finally:
            conn.close()

    def test_a_planted_rowid_really_does_block_ingestion(
        self, tmp_path: Path
    ) -> None:
        """The condition the audit reports is real, not theoretical."""
        conn = _raw_connect(tmp_path / "blocked.db", target_version=27)
        try:
            _seed(conn)
            conn.execute(
                "INSERT INTO deals (id, backtest_id, seq, time_utc, "
                "deal_ticket, symbol, type, volume, price, commission, "
                "swap, profit) VALUES (-1, 1, 900, '1999-01-01T00:00:00Z', "
                "1, 'X', 'buy', 0.1, 1.1, 0.0, 0.0, 0.0)"
            )
            conn.commit()

            with pytest.raises(sqlite3.IntegrityError, match="already exists"):
                conn.execute(_INSERT_DEAL, (1, "2024-01-03T00:00:00Z", 556))
        finally:
            conn.close()


class TestTheAudit:
    def test_a_healthy_database_is_clean(self, tmp_path: Path) -> None:
        conn = _raw_connect(tmp_path / "healthy.db", target_version=27)
        try:
            _seed(conn)
            report = audit_non_positive_rowids(conn)
            assert report.verdict == "clean"
            assert report.blocked == ()
            assert report.uncheckable == ()
            # The check is worthless if it examined nothing.
            assert "deals" in report.checked
            assert len(report.checked) >= 5
        finally:
            conn.close()

    def test_a_planted_rowid_is_reported_with_its_table_and_value(
        self, tmp_path: Path
    ) -> None:
        conn = _raw_connect(tmp_path / "planted.db", target_version=27)
        try:
            _seed(conn)
            conn.execute(
                "INSERT INTO deals (id, backtest_id, seq, time_utc, "
                "deal_ticket, symbol, type, volume, price, commission, "
                "swap, profit) VALUES (-1, 1, 900, '1999-01-01T00:00:00Z', "
                "1, 'X', 'buy', 0.1, 1.1, 0.0, 0.0, 0.0)"
            )
            conn.commit()

            report = audit_non_positive_rowids(conn)
            assert report.verdict == "blocked"
            assert len(report.blocked) == 1
            found = report.blocked[0]
            assert found.table == "deals"
            assert found.trigger == "deals_no_reinsert_existing"
            assert found.rowid_column == "id"
            assert found.rowids == (-1,)
        finally:
            conn.close()

    def test_zero_is_reported_too(self, tmp_path: Path) -> None:
        """`<= 0`, not `< 0`. Rowid 0 is equally legal and equally
        outside what SQLite's own assignment produces."""
        conn = _raw_connect(tmp_path / "zero.db", target_version=27)
        try:
            _seed(conn)
            conn.execute(
                "INSERT INTO deals (id, backtest_id, seq, time_utc, "
                "deal_ticket, symbol, type, volume, price, commission, "
                "swap, profit) VALUES (0, 1, 901, '1999-01-01T00:00:00Z', "
                "2, 'X', 'buy', 0.1, 1.1, 0.0, 0.0, 0.0)"
            )
            conn.commit()
            report = audit_non_positive_rowids(conn)
            assert report.verdict == "blocked"
            assert report.blocked[0].rowids == (0,)
        finally:
            conn.close()

    def test_migration_024s_corrected_guard_is_reported_immune(
        self, tmp_path: Path
    ) -> None:
        """`baselines_no_reinsert_existing` writes its arm as
        `NEW.id > 0 AND id = NEW.id`, so it cannot be blocked. The audit
        must recognise the fix rather than keep reporting the table --
        that recognition is what makes the affected set shrink on its own
        as guards are corrected."""
        conn = db.connect(tmp_path / "immune.db")
        try:
            assert "baselines" in audit_non_positive_rowids(conn).immune
            assert "baselines" not in audit_non_positive_rowids(conn).checked
        finally:
            conn.close()

    def test_a_planted_rowid_in_an_immune_table_does_not_block(
        self, tmp_path: Path
    ) -> None:
        """The other half of the claim above: `immune` is not a label,
        it is a measured property."""
        conn = _raw_connect(tmp_path / "immune_real.db")
        try:
            _seed(conn)
            conn.execute(
                "INSERT INTO baselines (id, strategy_id, backtest_id, "
                "analytics_json, approved, created_at_utc) VALUES "
                "(-1, 'strat-a', 1, '{}', 0, '1999-01-01T00:00:00Z')"
            )
            conn.execute(
                "INSERT INTO baselines (strategy_id, backtest_id, "
                "analytics_json, approved, created_at_utc) VALUES "
                "('strat-a', 1, '{}', 0, '2024-05-01T00:00:00Z')"
            )
            conn.commit()
            report = audit_non_positive_rowids(conn)
            assert all(b.table != "baselines" for b in report.blocked)
        finally:
            conn.close()

    def test_the_known_affected_set_is_covered(self, tmp_path: Path) -> None:
        """The seven tables whose block was reproduced. Not a
        hand-maintained list of what to check -- the audit derives that
        from the schema -- but a floor, so a regex that silently stopped
        matching would fail here instead of reporting a quiet `clean`."""
        conn = _raw_connect(tmp_path / "coverage.db", target_version=27)
        try:
            checked = set(audit_non_positive_rowids(conn).checked)
            assert {
                "backtests",
                "campaign_robustness_configs",
                "campaign_tick_datasets",
                "campaigns",
                "deals",
                "strategies",
                "transition_log",
            } <= checked
        finally:
            conn.close()

    def test_an_unreadable_table_yields_incomplete_never_clean(
        self, tmp_path: Path
    ) -> None:
        """An audit that could not look must not say everything is fine.

        A guard trigger is created over a table that is then dropped, so
        the trigger's DDL survives in `sqlite_master` with no table
        behind it -- the shape a partially-restored database can take.
        """
        conn = sqlite3.connect(tmp_path / "incomplete.db")
        try:
            conn.execute("CREATE TABLE ghost (id INTEGER PRIMARY KEY, v TEXT)")
            conn.execute(
                "CREATE TRIGGER ghost_no_reinsert_existing BEFORE INSERT ON ghost "
                "WHEN EXISTS (SELECT 1 FROM ghost WHERE id = NEW.id) "
                "BEGIN SELECT RAISE(ABORT, 'ghost is write-once'); END"
            )
            conn.execute("PRAGMA writable_schema = ON")
            conn.execute("DELETE FROM sqlite_master WHERE type='table' AND name='ghost'")
            conn.execute("PRAGMA writable_schema = OFF")
            conn.commit()

            report = audit_non_positive_rowids(conn)
            assert report.verdict == "incomplete"
            assert report.uncheckable
            assert report.uncheckable[0].table == "ghost"
        finally:
            conn.close()

    def test_the_audit_mutates_nothing(self, tmp_path: Path) -> None:
        """It is safe against a live database, so it must be provably
        read-only -- asserted against a genuinely read-only connection
        rather than by inspecting the source."""
        path = tmp_path / "readonly.db"
        conn = db.connect(path)
        _seed(conn)
        conn.close()

        ro = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)
        try:
            report = audit_non_positive_rowids(ro)
            assert report.verdict == "clean"
            assert report.checked == ("final_oos_owners", "oos_dispatch_owners")
        finally:
            ro.close()


def test_migration_064_policy_guard_is_reported_immune(tmp_path: Path) -> None:
    conn = db.connect(tmp_path / "policy-immune.db")
    try:
        report = audit_non_positive_rowids(conn)
        assert "campaign_oos_promotion_policies" in report.immune
        assert "campaign_oos_promotion_policies" not in report.checked
    finally:
        conn.close()
