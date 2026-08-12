"""Tests for `rtb.analytics.deals` (PR3, Phase 4).

Covers spec `deal-analytics` requirements "Analytics Are Deterministic
Given the Same Stored Deals" (task 4.4), "Analytics Cover Net Profit,
Risk, Trade, and Timing Metrics" (task 4.5, metric correctness against
a hand-computed golden fixture), and "Trade-Level Metrics Require
Entry/Exit Pairing With a Defined Fallback" (degraded fallback still
computes per-deal stats).

Mandatory RED tests: written before `rtb.analytics` exists and fail at
collection time (`ModuleNotFoundError`), same pattern as PR1/PR2's
storage tests and this PR's own `test_analytics_pairing.py`. They pass
once `models.py` (4.6) + `deals.py` (4.7) land.
"""

from __future__ import annotations

import json

import pytest

from rtb.analytics.deals import _deals_frame, compute_deal_analytics
from rtb.analytics.errors import AnalyticsError
from rtb.storage.repositories import Deal


def _deal(
    *,
    seq: int,
    time_value: str,
    symbol: str = "EURUSD",
    type: str,  # noqa: A002 - matches Deal's own field name
    direction: str | None,
    volume: float,
    price: float,
    commission: float = 0.0,
    swap: float = 0.0,
    profit: float = 0.0,
    balance: float | None,
) -> Deal:
    return Deal(
        id=seq + 1,
        backtest_id=1,
        seq=seq,
        time_value=time_value,
        deal_ticket=1000 + seq,
        symbol=symbol,
        type=type,
        direction=direction,
        volume=volume,
        price=price,
        order_ticket=2000 + seq,
        commission=commission,
        swap=swap,
        profit=profit,
        balance=balance,
        comment="",
    )


def _golden_fixture() -> tuple[Deal, ...]:
    """Hand-computed golden fixture (design testing section
    "hand-computed golden fixtures"): one deposit + a clean 2-trade
    sequence (one winning long, one losing short), all in January 2026.

    Expected values (hand-computed, see comments below each deal):
    - net_profit = 36.8, gross_profit = 100.0, gross_loss = -60.0
    - profit_factor = 100.0 / 60.0
    - trade_count = 2, win_rate = 0.5
    - total_commission = -3.0, total_swap = -0.2
    - long_count = 1, short_count = 1, long_profit = 100.0, short_profit = -60.0
    - max_drawdown = 61.2 (peak 10098.0 after deal2, trough 10036.8 after deal4)
    - avg/median trade duration = 216000.0 seconds ((259200 + 172800) / 2)
    - monthly_breakdown = [("2026-01", net_profit=36.8, trade_count=2)]
    """
    return (
        _deal(
            seq=0,
            time_value="2026-01-01T00:00:00",
            symbol="",
            type="balance",
            direction=None,
            volume=0.0,
            price=0.0,
            profit=10000.0,
            balance=10000.0,
        ),
        _deal(
            seq=1,
            time_value="2026-01-02T00:00:00",
            type="buy",
            direction="in",
            volume=1.0,
            price=1.1000,
            commission=-1.0,
            balance=9999.0,
        ),
        _deal(
            seq=2,
            time_value="2026-01-05T00:00:00",
            type="sell",
            direction="out",
            volume=1.0,
            price=1.1100,
            commission=-1.0,
            profit=100.0,
            balance=10098.0,
        ),
        _deal(
            seq=3,
            time_value="2026-01-10T00:00:00",
            symbol="GBPUSD",
            type="sell",
            direction="in",
            volume=0.5,
            price=1.3000,
            commission=-0.5,
            balance=10097.5,
        ),
        _deal(
            seq=4,
            time_value="2026-01-12T00:00:00",
            symbol="GBPUSD",
            type="buy",
            direction="out",
            volume=0.5,
            price=1.3100,
            commission=-0.5,
            swap=-0.2,
            profit=-60.0,
            balance=10036.8,
        ),
    )


class TestDeterministicOutput:
    """Spec scenario: repeated computation stable, two runs identical
    output (task 4.4)."""

    def test_repeated_computation_is_byte_identical(self) -> None:
        deals = _golden_fixture()

        first = compute_deal_analytics(deals)
        second = compute_deal_analytics(deals)

        first_json = first.to_json()
        second_json = second.to_json()

        assert first_json == second_json
        # Independently re-serializing the dict form must also match --
        # guards against any hidden non-determinism in dict ordering.
        assert json.dumps(first.to_dict(), separators=(",", ":")) == json.dumps(
            second.to_dict(), separators=(",", ":")
        )

    def test_reordering_input_deals_does_not_change_output(self) -> None:
        """Analytics must sort by `seq` internally -- passing the same
        deals in a different iteration order must not change the
        result (design decision "ordered by seq, never re-sorted by
        time alone")."""
        deals = _golden_fixture()
        reversed_deals = tuple(reversed(deals))

        assert compute_deal_analytics(deals).to_json() == compute_deal_analytics(
            reversed_deals
        ).to_json()

    def test_unknown_offset_timestamps_are_not_exposed_as_utc(self) -> None:
        deals = _golden_fixture()

        frame = _deals_frame(deals)

        assert "time_utc" not in frame.columns
        assert frame.loc[0, "time_value"] == "2026-01-01T00:00:00"
        assert frame.loc[0, "time_basis"] == "broker_server_naive_unknown_offset"


class TestMetricCorrectnessGoldenFixture:
    """Spec scenario: full metric set produced across multi-month,
    long+short deal data (task 4.5 + explicit metric-correctness RED
    test against the hand-computed golden fixture above)."""

    def test_headline_and_full_metric_set_match_hand_computed_values(self) -> None:
        deals = _golden_fixture()

        analytics = compute_deal_analytics(deals)

        assert analytics.net_profit == pytest.approx(36.8)
        assert analytics.gross_profit == pytest.approx(100.0)
        assert analytics.gross_loss == pytest.approx(-60.0)
        assert analytics.profit_factor == pytest.approx(100.0 / 60.0)

        assert analytics.trade_count == 2
        assert analytics.win_rate == pytest.approx(0.5)

        assert analytics.total_commission == pytest.approx(-3.0)
        assert analytics.total_swap == pytest.approx(-0.2)

        assert analytics.long_count == 1
        assert analytics.short_count == 1
        assert analytics.long_profit == pytest.approx(100.0)
        assert analytics.short_profit == pytest.approx(-60.0)

        assert analytics.max_drawdown == pytest.approx(61.2)
        expected_max_dd_pct = 61.2 / 10098.0 * 100.0
        assert analytics.max_drawdown_percent == pytest.approx(expected_max_dd_pct)

        assert analytics.pairing_ok is True
        assert analytics.ambiguous_deal_count == 0
        assert analytics.avg_trade_duration_seconds == pytest.approx(216000.0)
        assert analytics.median_trade_duration_seconds == pytest.approx(216000.0)

        assert len(analytics.monthly_breakdown) == 1
        month = analytics.monthly_breakdown[0]
        assert month.month == "2026-01"
        assert month.net_profit == pytest.approx(36.8)
        assert month.trade_count == 2

        # JSON-serializable (spec requirement "Output ... JSON-serializable").
        serialized = analytics.to_dict()
        json.dumps(serialized)  # must not raise


class TestDegradedFallbackStillComputesPerDealStats:
    """Spec scenario: unpairable sequence -> trade-level metrics
    flagged degraded, falls back to per-deal stats; non-trade-level
    metrics (net profit, drawdown, trade count) still computed
    normally -- never a silent guess."""

    def test_unpairable_sequence_degrades_only_trade_level_metrics(self) -> None:
        deals = (
            _deal(
                seq=0,
                time_value="2026-03-01T00:00:00",
                type="sell",
                direction="out",
                volume=1.0,
                price=1.1000,
                commission=-1.0,
                profit=42.0,
                balance=10042.0,
            ),
        )

        analytics = compute_deal_analytics(deals)

        assert analytics.pairing_ok is False
        assert analytics.ambiguous_deal_count == 1
        # Trade-level (pairing-dependent) metrics are explicitly absent,
        # never a guessed value.
        assert analytics.avg_trade_duration_seconds is None
        assert analytics.median_trade_duration_seconds is None
        assert analytics.trades == ()

        # Non-trade-level (per-deal) metrics are still computed normally.
        assert analytics.net_profit == pytest.approx(41.0)
        assert analytics.trade_count == 1
        assert analytics.win_rate == pytest.approx(1.0)


class TestMaxDrawdownPercentNeverNegative:
    """Judgment Day forensic R2 fix (change `phase-3-jd-r2-followups`,
    FIX-2): `_max_drawdown()`'s percent guard previously excluded only
    an EXACT-zero running peak (`peak_at_max_dd != 0.0`); with a
    NEGATIVE running peak the percent came out negative, which is
    nonsensical. The guard now requires a strictly POSITIVE peak
    (`peak_at_max_dd > 0.0`), else `max_drawdown_percent` is `None`."""

    def test_negative_running_peak_yields_none_percent_not_negative(self) -> None:
        """A balance series that has gone net negative ([-100, -150])
        has a running peak of -100.0 at the point of maximum drawdown --
        `max_drawdown` (50.0) is still computed, but
        `max_drawdown_percent` must be `None`, never a negative percent."""
        deals = (
            _deal(
                seq=0,
                time_value="2026-04-01T00:00:00",
                symbol="",
                type="balance",
                direction=None,
                volume=0.0,
                price=0.0,
                profit=-100.0,
                balance=-100.0,
            ),
            _deal(
                seq=1,
                time_value="2026-04-02T00:00:00",
                symbol="",
                type="balance",
                direction=None,
                volume=0.0,
                price=0.0,
                profit=-50.0,
                balance=-150.0,
            ),
        )

        analytics = compute_deal_analytics(deals)

        assert analytics.max_drawdown == pytest.approx(50.0)
        assert analytics.max_drawdown_percent is None


class TestWindowedOpeningBalanceEntersTheDrawdownSeries:
    """`opening_balance` (change `audit-window-opening-balance`).

    A WINDOWED caller knows the balance its window opened at but has no
    deal row carrying it: the first deal's own `balance` is already that
    level PLUS that deal's result. Without passing it, the running peak
    starts one deal in, and a decline from the window's own opening
    level is reported as no drawdown at all.
    """

    def _window_opening_mid_position(self) -> tuple[Deal, ...]:
        """The shape that exposes it, and the shape a real audit meets
        constantly: the window's FIRST in-window trading deal is the
        closing `out` of a position opened BEFORE the window, carrying
        that whole trade's loss. Opening level 10_000.0, that close
        takes -500.0, then a round trip makes +300.0."""
        return (
            _deal(
                seq=0, time_value="2026-04-01T00:00:00", type="sell", direction="out",
                volume=1.0, price=1.1000, profit=-500.0, balance=9500.0,
            ),
            _deal(
                seq=1, time_value="2026-04-02T00:00:00", type="buy", direction="in",
                volume=1.0, price=1.1000, profit=0.0, balance=9500.0,
            ),
            _deal(
                seq=2, time_value="2026-04-03T00:00:00", type="sell", direction="out",
                volume=1.0, price=1.1030, profit=300.0, balance=9800.0,
            ),
        )

    def test_without_the_opening_level_a_real_decline_reads_as_zero(self) -> None:
        """The defect, pinned so the fix cannot silently regress. This is
        the DIFFERENTIAL half: the same deals, the only difference being
        whether the window's opening level is supplied."""
        analytics = compute_deal_analytics(self._window_opening_mid_position())

        assert analytics.max_drawdown == pytest.approx(0.0)
        assert analytics.max_drawdown_percent == pytest.approx(0.0)

    def test_with_the_opening_level_the_decline_is_measured(self) -> None:
        analytics = compute_deal_analytics(
            self._window_opening_mid_position(), opening_balance=10_000.0
        )

        # 10_000 -> 9_500 is a 500.0 decline from a peak of 10_000.
        assert analytics.max_drawdown == pytest.approx(500.0)
        assert analytics.max_drawdown_percent == pytest.approx(5.0)

    def test_it_touches_the_drawdown_pair_and_nothing_else(self) -> None:
        """Containment. `opening_balance` is not a deal, so it must not
        reach any count, any profit sum, or any rate -- otherwise fixing
        the drawdown would corrupt every other audited metric."""
        deals = self._window_opening_mid_position()
        without = compute_deal_analytics(deals)
        with_opening = compute_deal_analytics(deals, opening_balance=10_000.0)

        assert with_opening.max_drawdown != without.max_drawdown
        for field in (
            "net_profit", "gross_profit", "gross_loss", "profit_factor",
            "trade_count", "win_rate", "long_count", "short_count", "pairing_ok",
        ):
            assert getattr(with_opening, field) == getattr(without, field), field

    def test_a_full_history_caller_is_byte_identical_to_before(self) -> None:
        """`None` is the default and must leave the computation exactly
        as it was: a full-history series' first deal IS its beginning, so
        there is no separate opening level to add, and the backtest
        baseline this is compared against must not shift."""
        deals = self._window_opening_mid_position()

        assert (
            compute_deal_analytics(deals).to_json()
            == compute_deal_analytics(deals, opening_balance=None).to_json()
        )

    def test_an_opening_level_below_the_first_deal_changes_nothing(self) -> None:
        """The guard against over-correction: prepending a level LOWER
        than everything that follows adds no peak, so a window that
        opened at a trough still reports the drawdown its own deals
        produce -- the fix raises the peak only when the opening level
        genuinely was the peak."""
        deals = self._window_opening_mid_position()
        baseline = compute_deal_analytics(deals)
        lower = compute_deal_analytics(deals, opening_balance=1_000.0)

        assert lower.max_drawdown == pytest.approx(baseline.max_drawdown)

    def test_a_prior_peak_above_the_window_opening_seeds_drawdown_only(self) -> None:
        deals = self._window_opening_mid_position()
        opening_only = compute_deal_analytics(deals, opening_balance=10_000.0)
        with_prior_peak = compute_deal_analytics(
            deals,
            opening_balance=10_000.0,
            prior_peak_balance=11_000.0,
        )

        assert with_prior_peak.max_drawdown == pytest.approx(1_500.0)
        assert with_prior_peak.max_drawdown_percent == pytest.approx(1_500.0 / 11_000.0 * 100.0)
        for field in (
            "net_profit", "gross_profit", "gross_loss", "profit_factor",
            "trade_count", "win_rate", "long_count", "short_count", "pairing_ok",
        ):
            assert getattr(with_prior_peak, field) == getattr(opening_only, field), field

    def test_a_prior_peak_below_relevant_window_levels_changes_nothing(self) -> None:
        deals = self._window_opening_mid_position()
        opening_only = compute_deal_analytics(deals, opening_balance=10_000.0)
        lower_prior_peak = compute_deal_analytics(
            deals,
            opening_balance=10_000.0,
            prior_peak_balance=9_000.0,
        )

        assert lower_prior_peak.to_json() == opening_only.to_json()

    @pytest.mark.parametrize("bad", [float("nan"), float("inf"), float("-inf")])
    def test_a_non_finite_opening_level_is_refused(self, bad: float) -> None:
        """The parameter is public and exported, so its finiteness cannot
        rest on what today's single production caller happens to supply.
        A NaN would propagate through `np.maximum.accumulate` and corrupt
        BOTH returned values with no other symptom -- exactly the silent
        failure this codebase guards against elsewhere."""
        with pytest.raises(AnalyticsError, match="opening_balance must be finite"):
            compute_deal_analytics(
                self._window_opening_mid_position(), opening_balance=bad
            )

    @pytest.mark.parametrize("bad", [float("nan"), float("inf"), float("-inf")])
    def test_a_non_finite_prior_peak_is_refused(self, bad: float) -> None:
        with pytest.raises(AnalyticsError, match="prior_peak_balance must be finite"):
            compute_deal_analytics(
                self._window_opening_mid_position(), prior_peak_balance=bad
            )
