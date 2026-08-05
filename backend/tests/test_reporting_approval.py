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
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from rtb.analytics.errors import AnalyticsError
from rtb.reporting.approval import (
    _balance_points,
    _is_closing,
    _is_trade,
    approval_view,
)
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


OPENING_BALANCE = 10000.0


def _deals(conn: sqlite3.Connection, backtest_id: int, rows: list[tuple[str, str, float]]) -> None:
    """`rows` is `(type, direction, profit)` in order.

    NO `type='balance'` ROW, and that is the fixture's whole point.
    `parse_report()` diverts the tester's leading deposit row into
    `opening_balance`, so the opening level never reaches `deals` --
    migration 026 records it in `backtest_openings` instead, which is a
    different table this fixture deliberately leaves empty so the
    DERIVATION below is what gets exercised. An earlier version of this
    helper wrote one anyway, which made every assertion below hold on a
    shape the production writer cannot produce -- including the one that
    was supposed to prove the opening balance is recovered.
    """
    balance = OPENING_BALANCE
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

    def test_a_balance_row_is_neither_a_trade_nor_a_close(self):
        """PINNED ON THE PREDICATES, not through the database.

        `ingest_report()` cannot persist a `type='balance'` row, so there
        is no fixture that reaches `_balance_points` with one -- an
        earlier version of this test hand-wrote one and therefore proved
        the rule against a shape production never produces. The rule is
        still worth pinning: `rtb.tester.performance` applies the same
        split to the PARSED series, and the two coming apart is exactly
        how a deposit date becomes the first trade date.
        """
        deposit = SimpleNamespace(type="balance", direction=None, profit=0.0)
        entry = SimpleNamespace(type="buy", direction="in", profit=0.0)
        close = SimpleNamespace(type="sell", direction="out", profit=4.0)

        assert _is_trade(deposit) is False
        assert _is_trade(entry) is True
        assert _is_closing(deposit) is False
        assert _is_closing(entry) is False
        assert _is_closing(close) is True


class TestTheOpeningBalanceIsDerived:
    """The account's opening level, recovered by arithmetic.

    It is in no `deals` row: `parse_report()` diverts the deposit into
    `opening_balance`. Migration 026 persists it in `backtest_openings`,
    so this class exercises the FALLBACK -- what every backtest ingested
    before that migration still gets, and the operator's whole database
    is such rows. On their out-of-sample run the first deal reads 9999.64
    after a -0.36 commission, and the derivation recovers 10000.00 to the
    cent.
    """

    def test_the_series_starts_at_the_level_before_the_first_deal(self, conn):
        backtest_id = _backtest(conn, "h-open", trades=1)
        _deals(conn, backtest_id, [("buy", "in", 0.0), ("sell", "out", 4.0)])
        balance, _, trades = _balance_points(conn, backtest_id)

        assert balance[0][1] == pytest.approx(OPENING_BALANCE)
        assert len(balance) == 3  # the derived opening plus both rows
        assert len(trades) == 2  # the opening is NOT a trade
        assert balance[0][0] == trades[0]  # it is stamped at the first deal

    def test_commission_and_swap_are_backed_out_too(self, conn):
        """`balance` is a RUNNING level, so the row's own cost is part of
        what it moved. Backing out `profit` alone leaves the opening
        short by the commission -- which is the exact 0.36 the real run
        was off by."""
        backtest_id = _backtest(conn, "h-cost", trades=1)
        conn.execute(
            "INSERT INTO deals (backtest_id, seq, time_utc, deal_ticket, symbol, "
            "type, direction, volume, price, commission, swap, profit, balance) "
            "VALUES (?, 1, '2020-01-02T00:00:00Z', 1, 'EURUSD', 'buy', 'in', "
            "0.03, 1.0, -0.36, -0.14, 0, 9999.50)",
            (backtest_id,),
        )
        conn.commit()
        balance, _, _ = _balance_points(conn, backtest_id)
        assert balance[0][1] == pytest.approx(OPENING_BALANCE)

    def test_the_shape_where_the_seed_changes_the_stagnation(self):
        """PINNED BECAUSE THE FIRST VERSION OF THE COMMENT NAMED THE WRONG
        ONE. It claimed an account whose only trade loses and never
        recovers reports 214 days seeded and 61 unseeded; that shape gives
        214.0 BOTH ways, because the seed is stamped at the first deal's
        own time and index 0 is the initial peak either way.

        The seed changes the number only when the first deal LOSES and the
        account later rises above the post-first-deal level WITHOUT
        regaining the opening level -- the unseeded series reads that as a
        new balance high and resets the clock.
        """
        from datetime import datetime, timedelta

        from rtb.analytics.performance import max_stagnation_days

        start = datetime(2021, 6, 1)
        day = lambda n: start + timedelta(days=n)  # noqa: E731
        seeded = [
            (day(0), 10000.0),  # the derived opening
            (day(1), 9800.0),  # the first deal loses
            (day(60), 9950.0),  # a high the OPENING level still beats
            (day(214), 9900.0),
        ]
        assert max_stagnation_days(seeded) == pytest.approx(214.0)
        assert max_stagnation_days(seeded[1:]) == pytest.approx(154.0)

    def test_a_first_row_with_no_balance_seeds_nothing(self, conn):
        """Derived from nothing is worse than a series that starts late.
        `| None` means NOT MEASURABLE here as everywhere else."""
        backtest_id = _backtest(conn, "h-noba", trades=1)
        conn.execute(
            "INSERT INTO deals (backtest_id, seq, time_utc, deal_ticket, symbol, "
            "type, direction, volume, price, commission, swap, profit, balance) "
            "VALUES (?, 1, '2020-01-02T00:00:00Z', 1, 'EURUSD', 'buy', 'in', "
            "0.1, 1.0, 0, 0, 0, NULL)",
            (backtest_id,),
        )
        conn.commit()
        balance, _, _ = _balance_points(conn, backtest_id)
        assert balance == []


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

        # AND THE PAGE IS TOLD. Without this the verdict panel read green
        # over four dashed KPIs: every gate available and passed, and the
        # one measurement the approval rests on silently missing.
        assert view.out_of_sample_measured is False

    def test_a_measured_window_says_so(self, conn):
        backtest_id = _backtest(conn, "h-ok", trades=1)
        _deals(conn, backtest_id, [("buy", "in", 0.0), ("sell", "out", 4.0)])
        _seed_out_of_sample(conn, backtest_id=backtest_id)
        view = approval_view(conn, "cand-recall")
        assert view.out_of_sample.summary is not None
        assert view.out_of_sample_measured is True

    def test_no_out_of_sample_window_at_all_is_not_measured(self, conn):
        """The DEFAULT is `True`, so a candidate whose out-of-sample half
        never made it into the view has to flip it explicitly -- otherwise
        the absence reads as a measurement."""
        _seed_out_of_sample(conn)
        view = approval_view(conn, "cand-recall")
        assert view.out_of_sample is None
        assert view.out_of_sample_measured is False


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


class TestTheTerminalBlockNamesTheSameThreeStatesAsThePage:
    """A finding counted on one surface must be rendered on both.

    `CLAUDE.md` states the rule for the integrity findings and it is the
    same rule here: the terminal block and the page describe ONE run, so
    a state the page distinguishes and the terminal collapses is the two
    contradicting each other about that run.

    Three states, not two. An earlier version printed `ap_curve_absent`
    -- "ninguna de las dos ventanas" -- whenever the out-of-sample half
    was gone, which is false for every candidate whose in-sample half is
    drawn right beside it.
    """

    @staticmethod
    def _view(*, in_sample, out_of_sample):
        from rtb.reporting.models import RunIdentity

        return SimpleNamespace(
            identity=RunIdentity(symbol="EURUSD", candidate_id="cand-001"),
            approved_at=None,
            code_sha256=None,
            in_sample=in_sample,
            out_of_sample=out_of_sample,
            gates=(),
            gates_passed=0,
            gates_available=0,
            optimization=SimpleNamespace(available=False),
        )

    @staticmethod
    def _window(points):
        return SimpleNamespace(points=points, summary=None)

    def test_a_drawable_window_with_no_metrics_says_unmeasured(self):
        from rtb.reporting.cli import format_approval_measurement

        text = format_approval_measurement(
            self._view(in_sample=None, out_of_sample=self._window((("t", 1.0),)))
        )
        assert "no se pudo calcular" in text

    def test_an_absent_window_beside_a_present_one_says_which_is_gone(self):
        from rtb.reporting.cli import format_approval_measurement

        text = format_approval_measurement(
            self._view(in_sample=self._window((("t", 1.0),)), out_of_sample=None)
        )
        assert "OUT-OF-SAMPLE" in text
        assert "ninguna de las dos" not in text

    def test_both_halves_gone_is_the_only_case_that_says_neither(self):
        from rtb.reporting.cli import format_approval_measurement

        text = format_approval_measurement(
            self._view(in_sample=None, out_of_sample=None)
        )
        assert "ninguna de las dos" in text
