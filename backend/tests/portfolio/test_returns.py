"""Tests for `rtb.portfolio.returns` (spec `portfolio-selection`,
requirements "Monthly return series construction" and "N-asset
return-matrix alignment"). Hand-built `Deal` tuples, same pattern as
`test_robustness_golden.py::_deal`/`test_analytics_deals.py`."""

from __future__ import annotations

import pytest

from rtb.portfolio import AlignedReturns, PortfolioError, ReturnSeries
from rtb.portfolio.returns import align_return_matrix, build_return_series
from rtb.storage.repositories import Deal


def _deal(
    seq: int,
    type_: str,
    direction: str | None,
    *,
    time_utc: str,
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
        time_utc=time_utc,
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


def _deposit_deal(*, profit: float = 10_000.0, time_utc: str = "2026-01-01T00:00:00") -> Deal:
    return _deal(0, "balance", None, time_utc=time_utc, profit=profit, balance=profit)


class TestBuildReturnSeriesKnownDeals:
    def test_known_deals_produce_known_monthly_fractional_returns(self) -> None:
        deals = (
            _deposit_deal(),
            _deal(1, "buy", "in", time_utc="2026-01-02T09:00:00"),
            _deal(
                2,
                "sell",
                "out",
                time_utc="2026-01-05T17:00:00",
                profit=100.0,
                commission=-1.0,
                swap=-0.1,
                balance=10098.9,
            ),
            _deal(3, "buy", "in", time_utc="2026-02-02T09:00:00"),
            _deal(
                4,
                "sell",
                "out",
                time_utc="2026-02-06T17:00:00",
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
                time_utc="2026-01-05T17:00:00",
                profit=100.0,
                commission=-1.0,
                swap=-0.1,
                balance=10098.9,
            ),
            _deposit_deal(),
            _deal(1, "buy", "in", time_utc="2026-01-02T09:00:00"),
        )

        series = build_return_series("AAA", deals)

        assert series.months == ("2026-01",)
        assert series.returns == pytest.approx((98.9 / 10_000.0,))


class TestBuildReturnSeriesDepositRowFailClosed:
    def test_no_balance_row_raises(self) -> None:
        deals = (
            _deal(0, "buy", "in", time_utc="2026-01-02T09:00:00"),
            _deal(1, "sell", "out", time_utc="2026-01-05T17:00:00", profit=10.0),
        )

        with pytest.raises(PortfolioError, match="balance"):
            build_return_series("AAA", deals)

    def test_balance_row_present_but_not_first_by_seq_raises(self) -> None:
        deals = (
            _deal(0, "buy", "in", time_utc="2026-01-02T09:00:00"),
            _deposit_deal(time_utc="2026-01-01T00:00:00"),
            _deal(1, "sell", "out", time_utc="2026-01-05T17:00:00", profit=10.0),
        )

        with pytest.raises(PortfolioError, match="balance"):
            build_return_series("AAA", deals)

    def test_second_later_balance_row_raises(self) -> None:
        deals = (
            _deposit_deal(),
            _deal(1, "buy", "in", time_utc="2026-01-02T09:00:00"),
            _deal(2, "sell", "out", time_utc="2026-01-05T17:00:00", profit=10.0),
            _deal(3, "balance", None, time_utc="2026-02-01T00:00:00", profit=500.0, balance=500.0),
        )

        with pytest.raises(PortfolioError, match="balance"):
            build_return_series("AAA", deals)

    def test_deposit_row_with_non_positive_profit_raises(self) -> None:
        deals = (
            _deposit_deal(profit=0.0),
            _deal(1, "buy", "in", time_utc="2026-01-02T09:00:00"),
            _deal(2, "sell", "out", time_utc="2026-01-05T17:00:00", profit=10.0),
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
            _deal(1, "buy", "in", time_utc="2026-01-02T09:00:00"),
            _deal(2, "sell", "out", time_utc="2026-01-05T17:00:00", profit=10.0),
        )

        with pytest.raises(PortfolioError, match="finite"):
            build_return_series("AAA", deals)

    def test_deposit_row_with_inf_profit_raises(self) -> None:
        deals = (
            _deposit_deal(profit=float("inf")),
            _deal(1, "buy", "in", time_utc="2026-01-02T09:00:00"),
            _deal(2, "sell", "out", time_utc="2026-01-05T17:00:00", profit=10.0),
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
            _deal(1, "buy", "in", time_utc="2026-01-02T09:00:00"),
            _deal(2, "sell", "out", time_utc="2026-01-05T17:00:00", profit=1e300),
        )

        with pytest.raises(PortfolioError, match="non-finite"):
            build_return_series("AAA", deals)


class TestBuildReturnSeriesDensifiesGapMonths:
    def test_gap_month_inside_range_is_filled_zero(self) -> None:
        deals = (
            _deposit_deal(),
            _deal(1, "buy", "in", time_utc="2026-01-02T09:00:00"),
            _deal(
                2,
                "sell",
                "out",
                time_utc="2026-01-05T17:00:00",
                profit=100.0,
                balance=10100.0,
            ),
            # No trading deals at all in 2026-02.
            _deal(3, "buy", "in", time_utc="2026-03-02T09:00:00"),
            _deal(
                4,
                "sell",
                "out",
                time_utc="2026-03-06T17:00:00",
                profit=50.0,
                balance=10150.0,
            ),
        )

        series = build_return_series("AAA", deals)

        assert series.months == ("2026-01", "2026-02", "2026-03")
        assert series.returns == pytest.approx((100.0 / 10_000.0, 0.0, 50.0 / 10_000.0))


def _series(asset_id: str, months: tuple[str, ...], returns: tuple[float, ...]) -> ReturnSeries:
    return ReturnSeries(asset_id=asset_id, months=months, returns=returns)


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
