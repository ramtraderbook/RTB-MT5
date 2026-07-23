"""Deals -> monthly return series, and N-series alignment into a T×N
return matrix (design `Design: Phase 8d`, spec `portfolio-selection`,
requirements "Monthly return series construction" and "N-asset
return-matrix alignment").

Pure, read-only over `rtb.analytics`/`rtb.storage` -- issues no SQL of
its own and never mutates either module (spec `portfolio-selection`,
requirement "Non-invasive dependency on analytics and storage")."""

from __future__ import annotations

import math
from collections.abc import Sequence

import numpy as np
import pandas as pd

from rtb.analytics.deals import compute_deal_analytics
from rtb.portfolio.models import AlignedReturns, PortfolioError, ReturnSeries
from rtb.storage.repositories import Deal

__all__ = ["align_return_matrix", "build_return_series"]

_BALANCE_TYPE = "balance"


def build_return_series(asset_id: str, deals: Sequence[Deal]) -> ReturnSeries:
    """Derive `asset_id`'s monthly fractional-return series from `deals`.

    Each month's return is `net_profit` (from
    `compute_deal_analytics().monthly_breakdown`) divided by the initial
    deposit -- non-compounded, a fixed base throughout (design decision
    "Returns base"). Densifies every calendar month in `[first traded
    month, last traded month]`, filling an in-window trade-free month
    with `0.0` (design decision "Month gaps").

    Fails closed with `PortfolioError` if:
    - no `type='balance'` deal exists in `deals`, or one exists but is
      not the single, first-by-`seq` deal (design decision "Deposit
      recovery" -- ANY other `type='balance'` row, anywhere, breaks the
      fixed-base assumption);
    - that deposit deal's `profit` is not strictly positive;
    - the resulting `monthly_breakdown` is empty (no trading deals at
      all to build a series from).
    """
    sorted_deals = sorted(deals, key=lambda deal: deal.seq)
    balance_positions = [
        position for position, deal in enumerate(sorted_deals) if deal.type == _BALANCE_TYPE
    ]
    if balance_positions != [0]:
        raise PortfolioError(
            f"asset {asset_id!r}: expected exactly one type={_BALANCE_TYPE!r} deposit "
            "deal, as the first deal by seq (fixed-base return convention); found "
            f"type={_BALANCE_TYPE!r} deals at 0-indexed, seq-sorted positions "
            f"{balance_positions!r}"
        )

    deposit = sorted_deals[0].profit
    if not math.isfinite(deposit) or deposit <= 0.0:
        raise PortfolioError(
            f"asset {asset_id!r}: deposit deal's profit ({deposit!r}) must be a finite, "
            "strictly positive value to serve as the fixed base for fractional returns"
        )

    analytics = compute_deal_analytics(sorted_deals)
    monthly = analytics.monthly_breakdown
    if not monthly:
        raise PortfolioError(
            f"asset {asset_id!r}: empty monthly breakdown -- no trading deals to build a "
            "return series from"
        )

    net_profit_by_month = {entry.month: entry.net_profit for entry in monthly}
    period_index = pd.PeriodIndex([entry.month for entry in monthly], freq="M")
    full_range = pd.period_range(period_index.min(), period_index.max(), freq="M")

    months = tuple(str(period) for period in full_range)
    returns = tuple(net_profit_by_month.get(month, 0.0) / deposit for month in months)
    if any(not math.isfinite(value) for value in returns):
        raise PortfolioError(
            f"asset {asset_id!r}: computed a non-finite (NaN/inf) monthly return -- "
            "refusing to build a return series that would poison downstream covariance"
        )

    return ReturnSeries(asset_id=asset_id, months=months, returns=returns)


def align_return_matrix(series: Sequence[ReturnSeries], min_overlap: int = 12) -> AlignedReturns:
    """Align N assets' `ReturnSeries` onto the intersection of their
    covered month ranges into one T×N matrix. Column order matches
    `series`'s own input order (design decision "Alignment").

    Fails closed with `PortfolioError` if:
    - `series` is empty;
    - any `asset_id` repeats across `series`;
    - the series share no overlapping month range;
    - the overlapping window is shorter than `min_overlap` (default 12).

    Never raises a raw `KeyError` from the per-month lookup below (FIX
    B1) -- see the comment at that lookup for the two invariants that
    make it unreachable.
    """
    if not series:
        raise PortfolioError("align_return_matrix requires at least one ReturnSeries")

    asset_ids = [one_series.asset_id for one_series in series]
    if len(set(asset_ids)) != len(asset_ids):
        raise PortfolioError(f"duplicate asset_id in input series: {asset_ids!r}")

    window_start = max(pd.Period(one_series.months[0], freq="M") for one_series in series)
    window_end = min(pd.Period(one_series.months[-1], freq="M") for one_series in series)
    if window_end < window_start:
        raise PortfolioError(
            "input series share no overlapping month range: "
            f"latest start {window_start}, earliest end {window_end}"
        )

    window = pd.period_range(window_start, window_end, freq="M")
    if len(window) < min_overlap:
        raise PortfolioError(
            f"month-range overlap of {len(window)} is below min_overlap={min_overlap}"
        )

    months = tuple(str(period) for period in window)
    matrix = np.empty((len(months), len(series)), dtype=np.float64)
    # FIX B1: `lookup[month]` is total, and therefore cannot raise a raw
    # `KeyError`, because of two invariants that BOTH now hold:
    # (1) spelling -- `ReturnSeries.__post_init__` canonicalizes its
    #     `months` to `str(pd.Period(..., freq='M'))`, which is the exact
    #     form `months` above is built with. Before that canonicalization
    #     a Period-equivalent input such as `'2025-01-01'` was accepted
    #     by the series guard (it compares parsed Periods) but stored
    #     verbatim, and this line died with `KeyError: '2025-01'`;
    # (2) coverage -- `window` is the INTERSECTION `[max(starts),
    #     min(ends)]` and every series' own `months` is contiguous over
    #     `[start_i, end_i]`, so `window` is a subrange of every series.
    for column, one_series in enumerate(series):
        lookup = dict(zip(one_series.months, one_series.returns, strict=True))
        for row, month in enumerate(months):
            matrix[row, column] = lookup[month]

    return AlignedReturns(asset_ids=tuple(asset_ids), months=months, matrix=matrix)
