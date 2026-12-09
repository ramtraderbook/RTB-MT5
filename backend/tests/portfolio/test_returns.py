"""Tests for `rtb.portfolio.returns` (spec `portfolio-selection`,
requirements "Monthly return series construction" and "N-asset
return-matrix alignment"). Hand-built `Deal` tuples, same pattern as
`test_robustness_golden.py::_deal`/`test_analytics_deals.py`."""

from __future__ import annotations

from pathlib import Path

import pytest

from rtb.analytics.deals import compute_deal_analytics
from rtb.portfolio import AlignedReturns, PortfolioError, ReturnSeries
from rtb.portfolio.returns import align_return_matrix, build_return_series
from rtb.storage.repositories import Deal
from rtb.tester import report as tester_report

_REAL_REPORT = (
    Path(__file__).parent.parent / "fixtures" / "tester_reports" / "real_backtest_report.htm"
)


def _deal(
    seq: int,
    type_: str,
    direction: str | None,
    *,
    time_value: str,
    price: float = 1.1000,
    profit: float = 0.0,
    commission: float = 0.0,
    swap: float = 0.0,
    balance: float | None = None,
) -> Deal:
    return Deal(
        id=seq + 1,
        backtest_id=1,
        seq=seq,
        time_value=time_value,
        deal_ticket=1000 + seq,
        symbol="EURUSD",
        type=type_,
        direction=direction,
        volume=0.1,
        price=price,
        order_ticket=2000 + seq,
        commission=commission,
        swap=swap,
        profit=profit,
        balance=balance,
        comment="",
    )


def _deposit_deal(*, profit: float = 10_000.0, time_value: str = "2026-01-01T00:00:00") -> Deal:
    return _deal(0, "balance", None, time_value=time_value, profit=profit, balance=profit)


class TestBuildReturnSeriesKnownDeals:
    def test_known_deals_produce_known_monthly_fractional_returns(self) -> None:
        deals = (
            _deposit_deal(),
            _deal(1, "buy", "in", time_value="2026-01-02T09:00:00"),
            _deal(
                2,
                "sell",
                "out",
                time_value="2026-01-05T17:00:00",
                profit=100.0,
                commission=-1.0,
                swap=-0.1,
                balance=10098.9,
            ),
            _deal(3, "buy", "in", time_value="2026-02-02T09:00:00"),
            _deal(
                4,
                "sell",
                "out",
                time_value="2026-02-06T17:00:00",
                profit=50.0,
                commission=-1.0,
                swap=0.0,
                balance=10147.9,
            ),
        )

        series = build_return_series("AAA", deals)

        assert series.asset_id == "AAA"
        assert series.months == ("2026-01", "2026-02")
        assert series.returns == pytest.approx((98.9 / 10_000.0, 49.0 / 10_000.0))

    def test_deals_iteration_order_does_not_matter_internally_resorted_by_seq(self) -> None:
        deals = (
            _deal(
                2,
                "sell",
                "out",
                time_value="2026-01-05T17:00:00",
                profit=100.0,
                commission=-1.0,
                swap=-0.1,
                balance=10098.9,
            ),
            _deposit_deal(),
            _deal(1, "buy", "in", time_value="2026-01-02T09:00:00"),
        )

        series = build_return_series("AAA", deals)

        assert series.months == ("2026-01",)
        assert series.returns == pytest.approx((98.9 / 10_000.0,))


def _tester_deal_to_storage_deal(seq: int, deal: tester_report.TesterDeal) -> Deal:
    """Map one parser `TesterDeal` onto the `deals`-table `Deal` row the
    real pipeline would persist, exactly as
    `rtb.storage.ingest.ingest_report()` does: `seq` = 0-based position
    in `report.deals`, `time` -> `time_utc` (ISO-8601), `deal` ->
    `deal_ticket`, `order` -> `order_ticket`, everything else by name."""
    return Deal(
        id=seq + 1,
        backtest_id=1,
        seq=seq,
        time_value=deal.time.isoformat(),
        deal_ticket=deal.deal,
        symbol=deal.symbol,
        type=deal.type,
        direction=deal.direction,
        volume=deal.volume,
        price=deal.price,
        order_ticket=deal.order,
        commission=deal.commission,
        swap=deal.swap,
        profit=deal.profit,
        balance=deal.balance,
        comment=deal.comment,
    )


class TestBuildReturnSeriesConsumesRealParsedReport:
    """`phase-8-round2` FIX A1 -- the regression lock for the whole
    finding, and the reason it was a blocker.

    `build_return_series` used to REQUIRE a `type='balance'` deal at
    seq position 0. But `rtb.tester.report.parse_report()`
    validates-and-then-SKIPS the Deals table's leading balance row, and
    the deposit is persisted in no other field (`BacktestMetrics` has no
    deposit column). So every real parsed report produced zero balance
    deals and `build_return_series` refused ALL of them with "expected
    exactly one type='balance' deposit deal ... found ... at positions
    []" -- `rtb.portfolio` was unwireable against the real pipeline.

    This test walks the REAL path end to end (parse the real fixture ->
    map to storage `Deal` rows -> build the series) and pins the derived
    base to the exact deposit the report was run with."""

    def test_real_report_deals_have_no_balance_row_but_still_build_a_series(self) -> None:
        report = tester_report.parse_report(_REAL_REPORT)
        deals = tuple(
            _tester_deal_to_storage_deal(seq, deal) for seq, deal in enumerate(report.deals)
        )

        # The precondition that made this a blocker, asserted rather than
        # assumed: the parser really does hand over zero balance deals.
        assert deals, "fixture must yield at least one deal"
        assert [deal.type for deal in deals if deal.type == "balance"] == []

        series = build_return_series("REAL", deals)

        assert series.asset_id == "REAL"
        assert series.months == ("2024-01",)
        # Recover the fixed base the implementation actually used:
        # `return = net_profit / base`, so `base = net_profit / return`.
        analytics = compute_deal_analytics(deals)
        net_profit = analytics.monthly_breakdown[0].net_profit
        assert net_profit != 0.0, "fixture month must have a non-zero net profit"
        recovered_base = net_profit / series.returns[0]

        assert recovered_base == pytest.approx(10_000.0, rel=1e-12)

    def test_derivation_is_exact_from_the_first_deals_running_balance(self) -> None:
        """The derivation `balance - (profit + commission + swap)` is
        exact, not an estimate: the running `balance` already includes
        that deal's own three components, so subtracting them recovers
        the pre-trade balance. On this fixture the first deal is
        `balance=9999.72, profit=0.0, commission=-0.28, swap=0.0` ->
        exactly `10000.0`."""
        report = tester_report.parse_report(_REAL_REPORT)
        first = report.deals[0]

        assert first.balance is not None
        assert first.balance - (first.profit + first.commission + first.swap) == 10_000.0


class TestBuildReturnSeriesDerivedFixedBase:
    """`phase-8-round2` FIX A1, on hand-built deals: the DERIVED path is
    taken only when no `type='balance'` deal is present, and the EXPLICIT
    leading-balance-deal path is unchanged."""

    def test_no_balance_deal_derives_the_base_from_the_first_running_balance(self) -> None:
        # First deal: balance 9_900.0 after profit -50.0, commission -30.0,
        # swap -20.0 => pre-trade balance 10_000.0.
        deals = (
            _deal(
                0,
                "buy",
                "in",
                time_value="2026-01-02T09:00:00",
                profit=-50.0,
                commission=-30.0,
                swap=-20.0,
                balance=9_900.0,
            ),
            _deal(
                1,
                "sell",
                "out",
                time_value="2026-01-05T17:00:00",
                profit=200.0,
                balance=10_100.0,
            ),
        )

        series = build_return_series("AAA", deals)

        assert series.months == ("2026-01",)
        # net_profit for the month = (-50 - 30 - 20) + 200 = 100.0,
        # over the derived base of 10_000.0.
        assert series.returns == pytest.approx((100.0 / 10_000.0,))

    def test_explicit_leading_balance_deal_still_wins_over_derivation(self) -> None:
        """Backward compatibility: when a deposit deal IS present its
        `profit` remains the base, even though the following deal carries
        a running `balance` that would derive a DIFFERENT one. The
        deposit row is authoritative; only its absence triggers
        derivation."""
        deals = (
            _deposit_deal(profit=10_000.0),
            _deal(
                1,
                "buy",
                "in",
                time_value="2026-01-02T09:00:00",
                profit=0.0,
                commission=-0.5,
                # A running balance implying a base of 5_000.0 -- ignored.
                balance=4_999.5,
            ),
            _deal(
                2,
                "sell",
                "out",
                time_value="2026-01-05T17:00:00",
                profit=100.5,
                balance=5_100.0,
            ),
        )

        series = build_return_series("AAA", deals)

        assert series.returns == pytest.approx((100.0 / 10_000.0,))

    def test_derived_base_of_zero_raises(self) -> None:
        deals = (
            _deal(
                0,
                "buy",
                "in",
                time_value="2026-01-02T09:00:00",
                profit=500.0,
                balance=500.0,
            ),
            _deal(1, "sell", "out", time_value="2026-01-05T17:00:00", profit=10.0, balance=510.0),
        )

        with pytest.raises(PortfolioError, match="positive"):
            build_return_series("AAA", deals)

    def test_derived_negative_base_raises(self) -> None:
        deals = (
            _deal(
                0,
                "buy",
                "in",
                time_value="2026-01-02T09:00:00",
                profit=500.0,
                balance=-100.0,
            ),
            _deal(1, "sell", "out", time_value="2026-01-05T17:00:00", profit=10.0, balance=-90.0),
        )

        with pytest.raises(PortfolioError, match="positive"):
            build_return_series("AAA", deals)

    def test_derived_non_finite_base_raises(self) -> None:
        deals = (
            _deal(
                0,
                "buy",
                "in",
                time_value="2026-01-02T09:00:00",
                profit=float("nan"),
                balance=9_900.0,
            ),
            _deal(1, "sell", "out", time_value="2026-01-05T17:00:00", profit=10.0, balance=9_910.0),
        )

        with pytest.raises(PortfolioError, match="finite"):
            build_return_series("AAA", deals)

    def test_empty_deals_raises(self) -> None:
        """Without the explicit empty guard the derivation path would
        index `sorted_deals[0]` and escape as a raw `IndexError`."""
        with pytest.raises(PortfolioError, match="no deals"):
            build_return_series("AAA", ())


class TestBuildReturnSeriesLeadingBalanceRowClassification:
    """`phase-8-round2` R2: a `type='balance'` row at seq 0 is NOT
    automatically the opening deposit.

    `parse_report()` skips only the Deals table's LEADING balance row; a
    non-leading one is a legitimate mid-run TesterDeposit/TesterWithdrawal
    and IS parsed into `deals`. So after the leading deposit is skipped, a
    mid-run top-up can land at seq 0 -- and the old code read its `profit`
    as the account's initial deposit. Measured before the fix, with a
    500.00 top-up on a 10 000.00 account: `returns[0] == 0.2` (base 500.0)
    instead of `0.01` (base 10 000.0) -- 20x wrong, and silently
    plausible.

    The classification is made from evidence the row itself carries: the
    pre-operation balance `balance - (profit + commission + swap)` is 0
    for an opening deposit and strictly positive for an operation on an
    already-funded account."""

    def test_mid_run_top_up_at_seq_zero_uses_the_pre_operation_balance_as_base(self) -> None:
        # Leading deposit of 10 000.00 already skipped by parse_report();
        # a +500.00 top-up is what survives at seq 0, leaving a running
        # balance of 10 500.00 => pre-operation balance 10 000.00.
        deals = (
            _deal(
                0,
                "balance",
                None,
                time_value="2026-01-01T00:00:00",
                profit=500.0,
                balance=10_500.0,
            ),
            _deal(1, "buy", "in", time_value="2026-01-02T09:00:00"),
            _deal(
                2, "sell", "out", time_value="2026-01-05T17:00:00",
                profit=100.0, balance=10_600.0,
            ),
        )

        series = build_return_series("AAA", deals)

        assert series.months == ("2026-01",)
        # 100.0 / 10_000.0, NOT 100.0 / 500.0.
        assert series.returns == pytest.approx((0.01,))

    def test_mid_run_withdrawal_at_seq_zero_uses_the_pre_operation_balance_as_base(self) -> None:
        """A withdrawal is BASED, not refused: a negative `profit` only
        makes the running `balance` smaller than the pre-operation
        balance, so the same subtraction recovers the same 10 000.00."""
        deals = (
            _deal(
                0,
                "balance",
                None,
                time_value="2026-01-01T00:00:00",
                profit=-500.0,
                balance=9_500.0,
            ),
            _deal(1, "buy", "in", time_value="2026-01-02T09:00:00"),
            _deal(
                2, "sell", "out", time_value="2026-01-05T17:00:00",
                profit=100.0, balance=9_600.0,
            ),
        )

        series = build_return_series("AAA", deals)

        assert series.returns == pytest.approx((100.0 / 10_000.0,))

    def test_genuine_opening_deposit_at_seq_zero_still_uses_its_own_profit(self) -> None:
        """Backward compatibility: an opening deposit leaves a running
        balance equal to its own amount (pre-operation balance 0), so it
        keeps taking the original `profit`-is-the-base path."""
        deals = (
            _deposit_deal(profit=10_000.0),
            _deal(1, "buy", "in", time_value="2026-01-02T09:00:00"),
            _deal(
                2, "sell", "out", time_value="2026-01-05T17:00:00",
                profit=100.0, balance=10_100.0,
            ),
        )

        series = build_return_series("AAA", deals)

        assert series.returns == pytest.approx((100.0 / 10_000.0,))

    def test_no_balance_deal_at_all_still_derives_from_the_first_trading_deal(self) -> None:
        """The DERIVED path (the real parsed-report shape) is untouched by
        the classification above."""
        deals = (
            _deal(
                0,
                "buy",
                "in",
                time_value="2026-01-02T09:00:00",
                profit=0.0,
                commission=-0.28,
                balance=9_999.72,
            ),
            _deal(
                1,
                "sell",
                "out",
                time_value="2026-01-05T17:00:00",
                profit=100.28,
                balance=10_100.0,
            ),
        )

        series = build_return_series("AAA", deals)

        assert series.returns == pytest.approx((100.0 / 10_000.0,))

    def test_balance_row_at_seq_zero_without_a_running_balance_raises(self) -> None:
        """No running `balance` is no evidence either way -- refused
        rather than guessed."""
        deals = (
            _deal(
                0, "balance", None, time_value="2026-01-01T00:00:00",
                profit=500.0, balance=None,
            ),
            _deal(1, "buy", "in", time_value="2026-01-02T09:00:00"),
            _deal(
                2, "sell", "out", time_value="2026-01-05T17:00:00",
                profit=100.0, balance=10_600.0,
            ),
        )

        with pytest.raises(PortfolioError, match="cannot be classified"):
            build_return_series("AAA", deals)

    def test_balance_row_implying_a_negative_pre_operation_balance_raises(self) -> None:
        """`balance` below the row's own amount is neither shape -- the
        row is not what it claims to be, so no base is guessed from it."""
        deals = (
            _deal(
                0, "balance", None, time_value="2026-01-01T00:00:00",
                profit=500.0, balance=400.0,
            ),
            _deal(1, "buy", "in", time_value="2026-01-02T09:00:00"),
            _deal(2, "sell", "out", time_value="2026-01-05T17:00:00", profit=100.0, balance=500.0),
        )

        with pytest.raises(PortfolioError, match="NEGATIVE pre-operation balance"):
            build_return_series("AAA", deals)

    def test_opening_deposit_whose_components_do_not_cancel_exactly(self) -> None:
        """`phase-8-round2` R2: the zero test must be a RELATIVE tolerance,
        never `== 0.0`.

        Every component is an independently rounded binary64 parse of a
        decimal string, so a genuine opening deposit need not cancel to
        exactly zero. These values are measured, not invented:
        `10000.1 - (10000.4 + -0.2 + -0.1)` evaluates to
        `1.8189894035458565e-12`, not `0.0`.

        Under exact equality this row is misclassified as a mid-run
        operation and that RESIDUE becomes the fixed base -- it clears the
        `deposit > 0.0` guard and inflates every monthly return by ~1e15
        while still returning finite floats. A silently plausible wrong
        number is precisely what this module must never emit."""
        assert 10_000.1 - (10_000.4 + -0.2 + -0.1) != 0.0

        deals = (
            _deal(
                0,
                "balance",
                None,
                time_value="2026-01-01T00:00:00",
                profit=10_000.4,
                commission=-0.2,
                swap=-0.1,
                balance=10_000.1,
            ),
            _deal(1, "buy", "in", time_value="2026-01-05T10:00:00"),
            _deal(2, "sell", "out", time_value="2026-01-05T17:00:00", profit=100.0),
        )

        series = build_return_series("AAA", deals)

        # 100.0 / 10000.4 -- the deposit row's own profit, NOT the residue.
        assert series.returns[0] == pytest.approx(100.0 / 10_000.4)

    def test_a_mid_run_operation_is_still_distinguished_from_the_tolerance_band(
        self,
    ) -> None:
        """Over-correction guard: the tolerance must not be so wide that a
        REAL mid-run operation gets read as an opening deposit. Passes both
        before and after the tolerance change by design -- it exists to stop
        a future widening, not to demonstrate the defect."""
        deals = (
            _deal(
                0,
                "balance",
                None,
                time_value="2026-01-01T00:00:00",
                profit=500.0,
                balance=10_500.0,
            ),
            _deal(1, "buy", "in", time_value="2026-01-05T10:00:00"),
            _deal(2, "sell", "out", time_value="2026-01-05T17:00:00", profit=100.0),
        )

        series = build_return_series("AAA", deals)

        assert series.returns[0] == pytest.approx(100.0 / 10_000.0)


class TestBuildReturnSeriesDepositRowFailClosed:
    def test_no_balance_row_and_no_running_balance_raises(self) -> None:
        """`phase-8-round2` FIX A1: with no `type='balance'` deal the
        DERIVED path is taken, and these deals carry no running `balance`
        either -- so there is nothing to derive from and it still fails
        closed, exactly as it did before derivation existed."""
        deals = (
            _deal(0, "buy", "in", time_value="2026-01-02T09:00:00"),
            _deal(1, "sell", "out", time_value="2026-01-05T17:00:00", profit=10.0),
        )

        with pytest.raises(PortfolioError, match="balance"):
            build_return_series("AAA", deals)

    def test_balance_row_present_but_not_first_by_seq_raises(self) -> None:
        deals = (
            _deal(0, "buy", "in", time_value="2026-01-02T09:00:00"),
            _deposit_deal(time_value="2026-01-01T00:00:00"),
            _deal(1, "sell", "out", time_value="2026-01-05T17:00:00", profit=10.0),
        )

        with pytest.raises(PortfolioError, match="balance"):
            build_return_series("AAA", deals)

    def test_second_later_balance_row_raises(self) -> None:
        deals = (
            _deposit_deal(),
            _deal(1, "buy", "in", time_value="2026-01-02T09:00:00"),
            _deal(2, "sell", "out", time_value="2026-01-05T17:00:00", profit=10.0),
            _deal(
                3, "balance", None, time_value="2026-02-01T00:00:00",
                profit=500.0, balance=500.0,
            ),
        )

        with pytest.raises(PortfolioError, match="balance"):
            build_return_series("AAA", deals)

    def test_deposit_row_with_non_positive_profit_raises(self) -> None:
        deals = (
            _deposit_deal(profit=0.0),
            _deal(1, "buy", "in", time_value="2026-01-02T09:00:00"),
            _deal(2, "sell", "out", time_value="2026-01-05T17:00:00", profit=10.0),
        )

        with pytest.raises(PortfolioError, match="positive"):
            build_return_series("AAA", deals)

    def test_empty_monthly_breakdown_raises(self) -> None:
        deals = (_deposit_deal(),)

        with pytest.raises(PortfolioError, match="empty monthly breakdown"):
            build_return_series("AAA", deals)

    def test_deposit_row_with_nan_profit_raises(self) -> None:
        deals = (
            _deposit_deal(profit=float("nan")),
            _deal(1, "buy", "in", time_value="2026-01-02T09:00:00"),
            _deal(2, "sell", "out", time_value="2026-01-05T17:00:00", profit=10.0),
        )

        with pytest.raises(PortfolioError, match="finite"):
            build_return_series("AAA", deals)

    def test_deposit_row_with_inf_profit_raises(self) -> None:
        deals = (
            _deposit_deal(profit=float("inf")),
            _deal(1, "buy", "in", time_value="2026-01-02T09:00:00"),
            _deal(2, "sell", "out", time_value="2026-01-05T17:00:00", profit=10.0),
        )

        with pytest.raises(PortfolioError, match="finite"):
            build_return_series("AAA", deals)


class TestBuildReturnSeriesNonFiniteMonthlyReturnFailClosed:
    """`jd-fix-round-8` (NaN/idempotency hardening): a monthly `net_profit /
    deposit` division that overflows to +/-inf must be rejected rather
    than silently poisoning the returned series (and, downstream,
    `select_portfolio`'s covariance)."""

    def test_overflowing_division_produces_non_finite_return_and_raises(self) -> None:
        deals = (
            _deposit_deal(profit=1e-300),
            _deal(1, "buy", "in", time_value="2026-01-02T09:00:00"),
            _deal(2, "sell", "out", time_value="2026-01-05T17:00:00", profit=1e300),
        )

        with pytest.raises(PortfolioError, match="non-finite"):
            build_return_series("AAA", deals)


class TestBuildReturnSeriesDensifiesGapMonths:
    def test_gap_month_inside_range_is_filled_zero(self) -> None:
        deals = (
            _deposit_deal(),
            _deal(1, "buy", "in", time_value="2026-01-02T09:00:00"),
            _deal(
                2,
                "sell",
                "out",
                time_value="2026-01-05T17:00:00",
                profit=100.0,
                balance=10100.0,
            ),
            # No trading deals at all in 2026-02.
            _deal(3, "buy", "in", time_value="2026-03-02T09:00:00"),
            _deal(
                4,
                "sell",
                "out",
                time_value="2026-03-06T17:00:00",
                profit=50.0,
                balance=10150.0,
            ),
        )

        series = build_return_series("AAA", deals)

        assert series.months == ("2026-01", "2026-02", "2026-03")
        assert series.returns == pytest.approx((100.0 / 10_000.0, 0.0, 50.0 / 10_000.0))


def _series(asset_id: str, months: tuple[str, ...], returns: tuple[float, ...]) -> ReturnSeries:
    return ReturnSeries(asset_id=asset_id, months=months, returns=returns, clock='utc')


_TWELVE_MONTHS = tuple(f"2025-{month:02d}" for month in range(1, 13))


class TestAlignReturnMatrix:
    def test_overlapping_series_intersection_with_trade_free_month_filled_zero(self) -> None:
        series_a = _series("A", _TWELVE_MONTHS, tuple(0.01 for _ in _TWELVE_MONTHS))
        # B's own range is a strict subset of A's -- its own 2025-06 was
        # trade-free and already densified to 0.0 by build_return_series().
        months_b = _TWELVE_MONTHS[1:]  # 2025-02..2025-12 (11 months)
        returns_b = tuple(0.02 if month != "2025-06" else 0.0 for month in months_b)
        series_b = _series("B", months_b, returns_b)

        aligned = align_return_matrix([series_a, series_b], min_overlap=11)

        assert aligned.asset_ids == ("A", "B")
        assert aligned.months == months_b
        assert aligned.matrix.shape == (11, 2)
        june_index = months_b.index("2025-06")
        assert aligned.matrix[june_index, 1] == 0.0
        assert aligned.matrix[june_index, 0] == pytest.approx(0.01)

    def test_intersection_shorter_than_min_overlap_raises(self) -> None:
        series_a = _series("A", _TWELVE_MONTHS, tuple(0.01 for _ in _TWELVE_MONTHS))
        series_b = _series("B", _TWELVE_MONTHS[:6], tuple(0.02 for _ in range(6)))

        with pytest.raises(PortfolioError, match="min_overlap"):
            align_return_matrix([series_a, series_b], min_overlap=12)

    def test_duplicate_asset_id_raises(self) -> None:
        series_a = _series("A", _TWELVE_MONTHS, tuple(0.01 for _ in _TWELVE_MONTHS))
        series_a_dup = _series("A", _TWELVE_MONTHS, tuple(0.03 for _ in _TWELVE_MONTHS))

        with pytest.raises(PortfolioError, match="duplicate"):
            align_return_matrix([series_a, series_a_dup], min_overlap=12)

    def test_column_order_matches_input_order(self) -> None:
        series_a = _series("A", _TWELVE_MONTHS, tuple(0.01 for _ in _TWELVE_MONTHS))
        series_b = _series("B", _TWELVE_MONTHS, tuple(0.02 for _ in _TWELVE_MONTHS))
        series_c = _series("C", _TWELVE_MONTHS, tuple(0.03 for _ in _TWELVE_MONTHS))

        aligned = align_return_matrix([series_c, series_a, series_b], min_overlap=12)

        assert aligned.asset_ids == ("C", "A", "B")
        assert isinstance(aligned, AlignedReturns)

    def test_disjoint_non_overlapping_month_ranges_raises(self) -> None:
        # A covers 2025-01..2025-12; B starts strictly after A ends -- no
        # overlap at all (distinct from the "overlapping but short" case
        # already covered by test_intersection_shorter_than_min_overlap_raises).
        series_a = _series("A", _TWELVE_MONTHS, tuple(0.01 for _ in _TWELVE_MONTHS))
        months_b = tuple(f"2026-{month:02d}" for month in range(1, 13))
        series_b = _series("B", months_b, tuple(0.02 for _ in months_b))

        with pytest.raises(PortfolioError, match="no overlapping month range"):
            align_return_matrix([series_a, series_b], min_overlap=1)


class TestReturnSeriesFailClosedBoundary:
    """FIX-1: a hand-constructed `ReturnSeries` (bypassing
    `build_return_series`) must never let a raw builtin exception escape
    `align_return_matrix` -- every malformed-input path raises the
    documented `PortfolioError` instead. Guarded directly on `ReturnSeries`
    construction (models.py `__post_init__`), so even a standalone
    hand-built instance fails closed."""

    def test_empty_months_raises(self) -> None:
        with pytest.raises(PortfolioError, match="empty months"):
            ReturnSeries(asset_id="A", months=(), returns=())

    def test_months_returns_length_mismatch_raises(self) -> None:
        with pytest.raises(PortfolioError, match="length"):
            ReturnSeries(asset_id="A", months=("2025-01", "2025-02"), returns=(0.01,))

    def test_internal_month_gap_raises(self) -> None:
        with pytest.raises(PortfolioError, match="contiguous"):
            ReturnSeries(
                asset_id="A",
                months=("2025-01", "2025-03"),  # 2025-02 missing
                returns=(0.01, 0.02),
            )


class TestReturnSeriesUnparseableMonthsFailClosed:
    """FIX B2: `ReturnSeries.__post_init__` promises "never a raw
    `IndexError`, `ValueError`, or `KeyError`", but its `pd.PeriodIndex`
    call was unguarded, so an unparseable month escaped as a raw pandas
    `DateParseError` -- a `ValueError` subclass, but not the documented
    `PortfolioError` any caller is written against."""

    def test_non_month_string_raises_portfolio_error(self) -> None:
        with pytest.raises(PortfolioError, match="parseable"):
            ReturnSeries(asset_id="A", months=("not-a-month", "2025-02"), returns=(0.01, 0.02))

    def test_out_of_range_month_number_raises_portfolio_error(self) -> None:
        with pytest.raises(PortfolioError, match="parseable"):
            ReturnSeries(asset_id="A", months=("2026-13", "2026-14"), returns=(0.01, 0.02))


class TestReturnSeriesReturnsFailClosedBoundary:
    """`phase-8-round2` FIX B1: `__post_init__` promised "never a raw
    `IndexError`, `ValueError`, or `KeyError`" for a malformed hand-built
    series, but only ever implemented it for `months` -- the `returns`
    tuple was not validated at all.

    Measured before the fix: a `str` entry escaped as a RAW `ValueError:
    could not convert string to float: 'bad'` from
    `align_return_matrix()`'s matrix assignment, while `None`, NaN and
    inf were all CONSTRUCTED and ALIGNED with no error whatsoever. NaN
    and inf were still caught three modules downstream by
    `select_portfolio()`'s `np.isfinite` guard, so no wrong number
    escaped -- but a boundary contract enforced by a distant guard is not
    a boundary contract."""

    _MONTHS = ("2025-01", "2025-02")

    def test_string_return_raises_portfolio_error(self) -> None:
        with pytest.raises(PortfolioError, match="real numbers"):
            ReturnSeries(
                asset_id="A",
                months=self._MONTHS,
                returns=("bad", 0.02),  # type: ignore[arg-type]
            )

    def test_none_return_raises_portfolio_error(self) -> None:
        with pytest.raises(PortfolioError, match="real numbers"):
            ReturnSeries(
                asset_id="A",
                months=self._MONTHS,
                returns=(None, 0.02),  # type: ignore[arg-type]
            )

    def test_nan_return_raises_portfolio_error(self) -> None:
        with pytest.raises(PortfolioError, match="finite"):
            ReturnSeries(asset_id="A", months=self._MONTHS, returns=(float("nan"), 0.02))

    def test_inf_return_raises_portfolio_error(self) -> None:
        with pytest.raises(PortfolioError, match="finite"):
            ReturnSeries(asset_id="A", months=self._MONTHS, returns=(float("inf"), 0.02))

    def test_bool_return_is_not_numeric(self) -> None:
        """`bool` is an `int` subclass, so a naive numeric check accepts
        it and aligns `True` as a 100% monthly return. Refused."""
        with pytest.raises(PortfolioError, match="real numbers"):
            ReturnSeries(
                asset_id="A",
                months=self._MONTHS,
                returns=(True, 0.02),  # type: ignore[arg-type]
            )

    def test_integer_returns_are_still_accepted(self) -> None:
        """The guard rejects non-numbers, not non-floats -- a legitimate
        `0` return must keep working."""
        series = ReturnSeries(asset_id="A", months=self._MONTHS, returns=(0, 0.02))

        assert series.returns == (0, 0.02)


class TestReturnSeriesMonthCanonicalization:
    """FIX B1: `__post_init__` validates by comparing parsed `Period`s but
    used to STORE `months` verbatim, so a Period-EQUIVALENT spelling was
    accepted at the boundary and then failed downstream --
    `align_return_matrix()` looks months up by its own canonical
    `'YYYY-MM'` key and died with a bare `KeyError: '2025-01'`.
    Canonicalizing on construction removes the mismatch class outright
    rather than patching the lookup."""

    _DAY_SPELLED_MONTHS = tuple(f"2025-{month:02d}-01" for month in range(1, 13)) + (
        "2026-01-01",
    )
    _CANONICAL_MONTHS = _TWELVE_MONTHS + ("2026-01",)

    def test_period_equivalent_months_are_stored_canonically(self) -> None:
        series = _series(
            "A", self._DAY_SPELLED_MONTHS, tuple(0.01 for _ in self._DAY_SPELLED_MONTHS)
        )

        assert series.months == self._CANONICAL_MONTHS
        assert series.to_dict()["months"] == list(self._CANONICAL_MONTHS)

    def test_period_equivalent_months_align_without_a_raw_key_error(self) -> None:
        series_a = _series(
            "A", self._DAY_SPELLED_MONTHS, tuple(0.01 for _ in self._DAY_SPELLED_MONTHS)
        )
        series_b = _series(
            "B", self._CANONICAL_MONTHS, tuple(0.02 for _ in self._CANONICAL_MONTHS)
        )

        aligned = align_return_matrix([series_a, series_b], min_overlap=13)

        assert aligned.months == self._CANONICAL_MONTHS
        assert aligned.matrix.shape == (13, 2)
        assert aligned.matrix[0, 0] == pytest.approx(0.01)
        assert aligned.matrix[0, 1] == pytest.approx(0.02)

    def test_already_canonical_months_are_unchanged(self) -> None:
        series = _series("A", _TWELVE_MONTHS, tuple(0.01 for _ in _TWELVE_MONTHS))

        assert series.months == _TWELVE_MONTHS
