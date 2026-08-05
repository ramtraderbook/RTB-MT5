"""Assembling the approved-for-demo expediente from persisted rows.

Two of these pin defects that shipped together and compounded, and the
compounding is the part worth carrying:

`_balance_points` used `if deal.profit:` as its closing-deal rule, with a
comment claiming that was what `rtb.analytics` does. It is not -- the
sanctioned rule is a substring match on `direction` containing `out`
(`rtb.tester.performance._is_closing`) -- and the proxy DROPS a trade
closed at exactly 0.00.

On its own that would have shifted a win rate. Combined with an `except
(ValueError, ZeroDivisionError)` that caught nothing `summarize_performance`
can raise -- it raises `AnalyticsError`, which is not a `ValueError` --
one scratch trade anywhere in the run propagated all the way to the
driver's log-and-continue handler, and a correctly approved candidate
silently got NO EXPEDIENTE AT ALL.

Neither half is visible in the other's absence, which is why both are
pinned here rather than one of them.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path
from unittest.mock import patch

import pytest

from rtb.analytics.errors import AnalyticsError
from rtb.reporting.approval import _balance_points, approval_view
from rtb.storage import db
from rtb.storage.campaigns import (
    CandidateBacktestRepository,
    CandidateRepository,
)
from tests.recall_fixtures import _seed_campaign, _seed_out_of_sample


def _backtest(conn: sqlite3.Connection, run_hash: str, *, trades: int) -> int:
    from rtb.storage.repositories import BacktestRepository

    return BacktestRepository(conn).create(
        run_hash=run_hash,
        strategy_id="s",
        strategy_version=1,
        magic_number=990500,
        symbol="EURUSD",
        timeframe="D1",
        ingested_at_utc="2020-01-01T00:00:00Z",
        total_net_profit=10.0,
        gross_profit=25.0,
        gross_loss=-15.0,
        profit_factor=1.67,
        expected_payoff=10.0 / max(trades, 1),
        total_trades=trades,
        max_drawdown=5.0,
        max_drawdown_percent=0.05,
    ).id


def _deals(conn: sqlite3.Connection, backtest_id: int, rows: list[tuple[str, str, float]]) -> None:
    """`rows` is `(type, direction, profit)` in order, after the opening
    balance row this helper writes first."""
    conn.execute(
        "INSERT INTO deals (backtest_id, seq, time_utc, deal_ticket, symbol, type, "
        "direction, volume, price, commission, swap, profit, balance) VALUES "
        "(?, 0, '2020-01-01T00:00:00Z', 0, 'EURUSD', 'balance', NULL, 0, 0, 0, 0, 0, 10000)",
        (backtest_id,),
    )
    balance = 10000.0
    for index, (kind, direction, profit) in enumerate(rows, start=1):
        balance += profit
        conn.execute(
            "INSERT INTO deals (backtest_id, seq, time_utc, deal_ticket, symbol, type, "
            "direction, volume, price, commission, swap, profit, balance) VALUES "
            "(?, ?, ?, ?, 'EURUSD', ?, ?, 0.1, 1.0, 0, 0, ?, ?)",
            (
                backtest_id,
                index,
                f"2020-01-{index + 1:02d}T00:00:00Z",
                index,
                kind,
                direction,
                profit,
                balance,
            ),
        )
    conn.commit()


@pytest.fixture()
def conn(tmp_path: Path):
    connection = db.connect(tmp_path / "rtb.db")
    from rtb.storage.repositories import StrategyRepository

    StrategyRepository(connection).register(
        strategy_id="s",
        version=1,
        magic_number=990500,
        symbol="EURUSD",
        timeframe="D1",
        created_at_utc="2020-01-01T00:00:00Z",
    )
    _seed_campaign(connection, lineage_strategy_id="s")
    yield connection
    connection.close()


class TestTheClosingDealRuleIsTheSanctionedOne:
    """`"out" in direction`, never "profit is non-zero"."""

    def test_a_trade_closed_at_exactly_zero_still_counts(self, conn):
        """THE ONE THE PROXY DROPPED. A scratch trade is a closed trade,
        and losing it understates the count the win rate and the average
        win/loss are computed over."""
        backtest_id = _backtest(conn, "h-zero", trades=3)
        _deals(
            conn,
            backtest_id,
            [
                ("buy", "in", 0.0),
                ("sell", "out", 5.0),
                ("buy", "in", 0.0),
                ("sell", "out", -3.0),
                ("buy", "in", 0.0),
                ("sell", "out", 0.0),
            ],
        )
        _, closing, _ = _balance_points(conn, backtest_id)
        assert closing == [5.0, -3.0, 0.0]

    def test_every_direction_mt5_spells_with_out_counts(self, conn):
        """`in/out` is a reversal and `out by` is a close-by; both
        realise a result, and an equality test would drop them."""
        backtest_id = _backtest(conn, "h-dirs", trades=3)
        _deals(
            conn,
            backtest_id,
            [
                ("buy", "in", 0.0),
                ("sell", "out", 1.0),
                ("sell", "in/out", 2.0),
                ("buy", "out by", 3.0),
            ],
        )
        _, closing, _ = _balance_points(conn, backtest_id)
        assert closing == [1.0, 2.0, 3.0]

    def test_a_balance_row_is_neither_a_trade_nor_a_close(self, conn):
        """The opening deposit seeds the balance series and is not a
        trade -- counting it would report the deposit date as the first
        trade."""
        backtest_id = _backtest(conn, "h-bal", trades=1)
        _deals(conn, backtest_id, [("buy", "in", 0.0), ("sell", "out", 4.0)])
        balance, closing, trades = _balance_points(conn, backtest_id)
        assert len(balance) == 3  # the deposit plus both trade rows
        assert len(trades) == 2  # the deposit is NOT among them
        assert closing == [4.0]


class TestADegenerateSummaryCostsTheTableAndNothingElse:
    def test_the_window_keeps_its_curve_when_the_summary_is_refused(self, conn):
        """`summarize_performance` raises `AnalyticsError`, which is NOT
        a `ValueError`. A first version caught `(ValueError,
        ZeroDivisionError)` and therefore caught nothing it can raise --
        so a refused summary propagated out of the whole assembly and the
        driver's log-and-continue handler swallowed the entire page."""
        backtest_id = _backtest(conn, "h-degen", trades=1)
        _deals(conn, backtest_id, [("buy", "in", 0.0), ("sell", "out", 4.0)])
        # The OOS row is written WITH its backtest from the start:
        # `oos_results` is write-once and refuses UPDATE, which is the
        # guarantee that makes the recorded look worth reading back.
        _seed_out_of_sample(conn, backtest_id=backtest_id)

        with patch(
            "rtb.reporting.approval.summarize_performance",
            side_effect=AnalyticsError("degenerate"),
        ):
            view = approval_view(conn, "cand-recall")

        window = view.out_of_sample
        assert window is not None
        assert window.summary is None
        assert len(window.points) == 3  # the curve survives


class TestTheInSampleAbsenceIsNamed:
    def test_a_candidate_with_no_recorded_in_sample_says_so(self, conn):
        _seed_out_of_sample(conn)
        view = approval_view(conn, "cand-recall")
        assert view.in_sample is None
        assert view.in_sample_absent_reason == "not_recorded"

    def test_a_recorded_in_sample_is_drawn(self, conn):
        backtest_id = _backtest(conn, "h-is", trades=1)
        _deals(conn, backtest_id, [("buy", "in", 0.0), ("sell", "out", 4.0)])
        _seed_out_of_sample(conn)
        CandidateBacktestRepository(conn).record(
            candidate_id=CandidateRepository(conn).get("cand-recall").id,
            stage="in-sample",
            backtest_id=backtest_id,
            recorded_at_utc="2020-01-01T00:00:00Z",
        )
        conn.commit()
        view = approval_view(conn, "cand-recall")
        assert view.in_sample is not None
        assert view.in_sample_absent_reason is None

    def test_a_row_pointing_at_a_backtest_with_no_deals_says_which(self, conn):
        """`no_deals` rather than `not_recorded`: the row EXISTS, and
        collapsing the two would turn "the deals are gone" into "nobody
        recorded it"."""
        backtest_id = _backtest(conn, "h-empty", trades=0)
        _seed_out_of_sample(conn)
        CandidateBacktestRepository(conn).record(
            candidate_id=CandidateRepository(conn).get("cand-recall").id,
            stage="in-sample",
            backtest_id=backtest_id,
            recorded_at_utc="2020-01-01T00:00:00Z",
        )
        conn.commit()
        view = approval_view(conn, "cand-recall")
        assert view.in_sample is None
        assert view.in_sample_absent_reason == "no_deals"


class TestTheIdentityNamesTheTerminalStage:
    def test_the_stage_is_the_reserved_terminal_one(self, conn):
        """`approved-for-demo`, which `rtb.reports_root.PIPELINE_STAGES`
        carries -- so the index lists this in the gated block beside the
        seven runs it summarises."""
        from rtb.reports_root import PIPELINE_STAGES

        _seed_out_of_sample(conn)
        view = approval_view(conn, "cand-recall")
        assert view.identity.stage == "approved-for-demo"
        assert view.identity.stage in PIPELINE_STAGES
        assert view.identity.driven is True
