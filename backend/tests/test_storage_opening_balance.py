"""The opening pair survives ingestion, and closes a 38x error.

`parse_report()` reads the tester's leading `type='balance'` deposit row
into `opening_balance` and `opening_balance_at`, and its own comment says
why it keeps BOTH: "the level is derivable from the first deal but the
TIME is not -- and the elapsed span is half of what a stagnation figure
means". `ingest_report()` then persisted neither, so every consumer
reading a balance series back out of `deals` had to re-derive the level
and could not derive the time at all.

The size of that, measured on this repository's own captured report
rather than reasoned about: the deposit lands at 2024-01-01 00:00 and the
first deal at 2024-01-02 00:04, and the approved-for-demo page reported
0.027 days of stagnation where the backtest page reported 1.030 --
1444 minutes of the opening stretch invisible, a factor of 38.

`TestTheTwoSurfacesNowAgree` is the test that would have caught it, and
it is deliberately an END-TO-END one: both halves were individually
correct and only the SEAM between them was wrong, which is the shape
`test_the_assembly_point` records as the one unit tests miss.
"""

from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

import pytest

from rtb.analytics.performance import max_stagnation_days
from rtb.reporting.approval import _balance_points
from rtb.storage import db
from rtb.storage.ingest import StrategyBinding, ingest_report
from rtb.storage.repositories import BacktestOpeningRepository, StrategyRepository
from rtb.tester.performance import summarize_backtest_report
from rtb.tester.report import parse_report

_REPORT = (
    Path(__file__).resolve().parent
    / "fixtures"
    / "tester_reports"
    / "real_backtest_report.htm"
)


@pytest.fixture()
def conn(tmp_path: Path):
    connection = db.connect(tmp_path / "rtb.db")
    yield connection
    connection.close()


def _ingest(connection: sqlite3.Connection, report) -> int:
    symbol = report.deals[0].symbol
    StrategyRepository(connection).register(
        strategy_id="s",
        version=1,
        magic_number=1,
        symbol=symbol,
        timeframe="D1",
        created_at_utc="2020-01-01T00:00:00Z",
    )
    return ingest_report(
        connection,
        report,
        StrategyBinding("s", 1, 1, symbol, "D1"),
        ingested_at_utc="2020-01-01T00:00:00Z",
    ).backtest_id


class TestIngestionRecordsThePair:
    def test_a_real_report_lands_with_its_opening(self, conn: sqlite3.Connection) -> None:
        report = parse_report(_REPORT)
        backtest_id = _ingest(conn, report)

        opening = BacktestOpeningRepository(conn).get(backtest_id)
        assert opening is not None
        assert opening.opening_balance == report.opening_balance
        assert opening.opening_balance_at_utc == report.opening_balance_at.isoformat()

    def test_the_recorded_time_is_the_deposit_not_the_first_deal(
        self, conn: sqlite3.Connection
    ) -> None:
        """THE HALF THAT IS NOT DERIVABLE, and the only reason this table
        exists. The level can be reconstructed from the first deal by
        arithmetic; the time cannot be reconstructed from anything."""
        report = parse_report(_REPORT)
        backtest_id = _ingest(conn, report)

        opening = BacktestOpeningRepository(conn).get(backtest_id)
        assert opening is not None
        recorded = datetime.fromisoformat(opening.opening_balance_at_utc)
        assert recorded == report.opening_balance_at
        assert recorded < report.deals[0].time  # the gap that was lost

    def test_a_report_with_no_leading_balance_row_records_nothing(
        self, conn: sqlite3.Connection
    ) -> None:
        """ABSENCE IS A REAL CASE, not a failure. `parse_report()` leaves
        both halves `None` for a deals table with no deposit row, and a
        fabricated opening would be worse than none."""
        report = parse_report(_REPORT)
        stripped = type(report)(
            metrics=report.metrics,
            deals=report.deals,
            opening_balance=None,
            opening_balance_at=None,
        )
        backtest_id = _ingest(conn, stripped)
        assert BacktestOpeningRepository(conn).get(backtest_id) is None

    def test_half_a_pair_records_nothing_rather_than_raising(
        self, conn: sqlite3.Connection
    ) -> None:
        """BOTH OR NEITHER, and the ordering matters.

        Migration 026 declares both columns NOT NULL, so writing one half
        raises `sqlite3.IntegrityError` inside the ingest transaction.
        MEASURED, not reasoned: it re-raises rather than being swallowed
        by that method's own `except sqlite3.IntegrityError` (the
        rollback leaves no row for the re-read to find), and the
        `backtests` row and every one of its deals roll back with it --
        0 rows in each, on a report whose deals are perfectly good.
        A run's whole evidence lost over half a presentational fact.

        So the pair is tested BEFORE the write. `parse_report()` never
        produces this shape; `BacktestReport` declares the two as
        independent optionals, so a hand-constructed report can.
        """
        report = parse_report(_REPORT)
        half = type(report)(
            metrics=report.metrics,
            deals=report.deals,
            opening_balance=10000.0,
            opening_balance_at=None,
        )
        result_id = _ingest(conn, half)
        assert BacktestOpeningRepository(conn).get(result_id) is None
        # AND THE RUN ITSELF LANDED. The point is that a half-populated
        # pair costs the opening and nothing else.
        assert (
            conn.execute(
                "SELECT count(*) FROM deals WHERE backtest_id = ?", (result_id,)
            ).fetchone()[0]
            == len(report.deals)
        )


class TestTheTwoSurfacesNowAgree:
    """The approval page and the backtest page, on one run.

    Both read the same measurement and only the SEAM between them was
    wrong: the backtest page seeds at `opening_balance_at` and the
    approval page had to guess. Measured on the captured report, they now
    return the identical float.
    """

    def test_the_stagnation_figures_match(self, conn: sqlite3.Connection) -> None:
        report = parse_report(_REPORT)
        backtest_id = _ingest(conn, report)

        balance, _, _ = _balance_points(conn, backtest_id)
        assert max_stagnation_days(balance) == pytest.approx(
            summarize_backtest_report(report).max_stagnation_days
        )

    def test_the_series_starts_at_the_deposit(self, conn: sqlite3.Connection) -> None:
        report = parse_report(_REPORT)
        backtest_id = _ingest(conn, report)

        balance, _, _ = _balance_points(conn, backtest_id)
        assert balance[0] == (report.opening_balance_at, report.opening_balance)

    def test_without_the_row_the_fallback_still_seeds_the_level(
        self, conn: sqlite3.Connection
    ) -> None:
        """THE PRE-026 PATH, kept rather than dropped.

        A backtest ingested before this migration has no row and never
        will -- `backtests` is write-once and re-ingesting the same report
        is an idempotent no-op. Dropping the derivation would take the
        seed away from every candidate approved before 026: an outage in
        exchange for removing a caveat. The LEVEL is still exact; only
        the TIME falls back to the first deal's, and this pins the size
        of what that costs on the captured report.
        """
        report = parse_report(_REPORT)
        backtest_id = _ingest(conn, report)
        with_row = max_stagnation_days(_balance_points(conn, backtest_id)[0])

        conn.execute("DROP TRIGGER backtest_openings_no_delete")
        conn.execute("DELETE FROM backtest_openings")
        conn.commit()

        balance, _, _ = _balance_points(conn, backtest_id)
        assert balance[0][1] == pytest.approx(report.opening_balance)  # level exact
        assert balance[0][0] == report.deals[0].time  # time falls back
        assert max_stagnation_days(balance) < with_row
        # 1.030 against 0.027 -- the factor of 38 in the module docstring.
        assert with_row / max_stagnation_days(balance) == pytest.approx(38.0, abs=0.5)


class TestTheReadRefusesToGuess:
    """`_recorded_opening`'s two declines, each exercised.

    Both were flagged in review and for opposite reasons: the missing
    table branch had no test at all, and the catch around it was wide
    enough to swallow a locked database -- which would silently produce
    the seed-at-the-first-deal series this whole change exists to stop.
    """

    def test_a_missing_table_falls_back_instead_of_raising(
        self, conn: sqlite3.Connection
    ) -> None:
        """THE BRANCH THAT HAD NO TEST, and it is not the same as "the
        row is absent" -- that one early-returns on `opening is None`
        and never reaches the `except` at all.

        BUILT BY DROPPING THE TABLE, not by stopping the migration runner
        at 25, and the reason is a defect this test found on its first
        run: `ingest_report` now REQUIRES the table, so a genuine
        schema-25 database cannot ingest at all. That requirement is
        correct and deliberate -- `db.connect()` always migrates to
        `latest_version()`, so a schema below 26 is not a state
        production can be in. What production DOES have is rows ingested
        before 026 existed, and those are handled by the `opening is
        None` path above.

        So this pins the residual case: the read must not raise if it
        ever meets a database without the table, because this page is
        emitted at the moment of approval and must not be able to fail
        it.
        """
        report = parse_report(_REPORT)
        backtest_id = _ingest(conn, report)
        conn.execute("DROP TABLE backtest_openings")
        conn.commit()

        balance, _, _ = _balance_points(conn, backtest_id)
        # The level is still exact; only the time falls back.
        assert balance[0][1] == pytest.approx(report.opening_balance)
        assert balance[0][0] == report.deals[0].time

    def test_any_other_operational_error_propagates(
        self, conn: sqlite3.Connection
    ) -> None:
        """THE NARROWING, and why it is not tidiness. A bare
        `except sqlite3.OperationalError` turns "the database was locked"
        into "no opening was recorded" -- and the wrong answer looks
        exactly like the right one, because the fallback renders a
        perfectly plausible page with a stagnation figure understated by
        a factor of 38."""
        from rtb.reporting.approval import _recorded_opening

        with patch.object(
            BacktestOpeningRepository,
            "get",
            side_effect=sqlite3.OperationalError("database is locked"),
        ):
            with pytest.raises(sqlite3.OperationalError, match="locked"):
                _recorded_opening(conn, 1)


class TestARecordedOpeningIsCheckedAgainstTheSeriesItSeeds:
    """A recorded time LATER than the first deal is not trusted.

    `summarize_performance` REFUSES a decreasing series, so seeding one
    would take the metric table away from a window that had one before --
    a regression the derivation could never cause, because it stamps AT
    the first deal and at worst ties, which the ordering check tolerates.

    Reachable rather than theoretical: `parse_report` identifies the
    leading balance row POSITIONALLY (`deal_row_position == 0`) and
    nothing cross-checks its timestamp against the deals that follow.
    """

    def test_an_opening_after_the_first_deal_falls_back(
        self, conn: sqlite3.Connection
    ) -> None:
        report = parse_report(_REPORT)
        backtest_id = _ingest(conn, report)

        # THE TABLE IS WRITE-ONCE, so planting a contradictory opening
        # means dropping the no-delete trigger and replacing the row that
        # ingestion just wrote. There is no honest way to produce this
        # state through the sanctioned path -- which is the point: the
        # guard defends against a REPORT whose leading balance row
        # postdates its first deal, and `parse_report` identifies that
        # row positionally, so no writer here can be made to emit one.
        conn.execute("DROP TRIGGER backtest_openings_no_delete")
        conn.execute("DELETE FROM backtest_openings")
        conn.execute(
            "INSERT INTO backtest_openings (backtest_id, opening_balance, "
            "opening_balance_at_utc) VALUES (?, 10000.0, ?)",
            (backtest_id, (report.deals[0].time + timedelta(days=5)).isoformat()),
        )
        conn.commit()

        balance, _, _ = _balance_points(conn, backtest_id)
        # The out-of-order seed was declined; the derivation ran instead.
        assert balance[0][0] == report.deals[0].time
        # AND THE SERIES IS STILL MEASURABLE -- which is the whole point.
        assert max_stagnation_days(balance) is not None

    def test_an_opening_exactly_at_the_first_deal_is_still_used(
        self, conn: sqlite3.Connection
    ) -> None:
        """THE BOUNDARY, on the permissive side. `max_stagnation_days`
        refuses a STRICTLY decreasing step, so a tie is legal -- and
        refusing it would decline a seed that is perfectly usable."""
        report = parse_report(_REPORT)
        backtest_id = _ingest(conn, report)

        conn.execute("DROP TRIGGER backtest_openings_no_delete")
        conn.execute("DELETE FROM backtest_openings")
        conn.execute(
            "INSERT INTO backtest_openings (backtest_id, opening_balance, "
            "opening_balance_at_utc) VALUES (?, 12345.0, ?)",
            (backtest_id, report.deals[0].time.isoformat()),
        )
        conn.commit()

        balance, _, _ = _balance_points(conn, backtest_id)
        assert balance[0] == (report.deals[0].time, 12345.0)
