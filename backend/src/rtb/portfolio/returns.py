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
from datetime import datetime, timedelta

import numpy as np
import pandas as pd

from rtb.analytics.deals import compute_deal_analytics
from rtb.clock import TimestampBasis
from rtb.portfolio.models import AlignedReturns, PortfolioError, ReturnSeries
from rtb.storage.repositories import Deal

__all__ = ["align_return_matrix", "build_return_series"]

_BALANCE_TYPE = "balance"


def _derive_fixed_base(asset_id: str, first_deal: Deal) -> float:
    """Recover the initial deposit from the FIRST trading deal's running
    `balance` (phase-8-round2 FIX A1), for the case where `deals` carries
    no explicit `type='balance'` deposit row at all.

    This is EXACT, not an estimate. MT5 writes each Deals-table row's
    `balance` column as the account balance AFTER that row has been
    applied, so the first trading deal's `balance` already includes its
    own `profit + commission + swap`. Subtracting those three back out
    therefore reconstructs the pre-trade balance, which -- for the first
    deal of a backtest -- is precisely the initial deposit.

    Fails closed with `PortfolioError` when the first deal carries no
    running `balance` at all (nothing to derive from); a `balance` that
    IS present but non-finite, or components that are, propagate a
    non-finite result to the shared finite/strictly-positive guard in
    `build_return_series()`."""
    running_balance = first_deal.balance
    if running_balance is None:
        raise PortfolioError(
            f"asset {asset_id!r}: no type={_BALANCE_TYPE!r} deposit deal is present and "
            f"the first deal by seq (seq={first_deal.seq!r}, "
            f"deal_ticket={first_deal.deal_ticket!r}) carries no running balance either, "
            "so the fixed base for fractional returns cannot be recovered"
        )
    return running_balance - (first_deal.profit + first_deal.commission + first_deal.swap)


def _fixed_base_from_leading_balance_deal(asset_id: str, deal: Deal) -> tuple[float, str]:
    """Classify the sole `type='balance'` row that sits at seq position 0
    and return `(fixed base, description)` (phase-8-round2 R2).

    POSITION ALONE DOES NOT IDENTIFY AN OPENING DEPOSIT.
    `rtb.tester.report.parse_report()` skips only the Deals table's
    LEADING balance row; a NON-leading `type='balance'` row is a
    legitimate mid-run TesterDeposit/TesterWithdrawal and IS parsed into
    `deals` (`report.py::_parse_balance_deal_row`). So once the leading
    deposit has been skipped, the balance row that lands at seq 0 may be
    either of two entirely different things, and treating both as "the
    initial deposit is this row's `profit`" silently reported a mid-run
    500.00 top-up as a 500.00 account -- a 20x wrong, perfectly
    plausible-looking return series.

    They are told apart on evidence the row itself carries. MT5 writes
    `balance` as the running balance AFTER the row was applied, so
    `balance - (profit + commission + swap)` is the PRE-operation
    balance:

    * PRE-OPERATION BALANCE == 0 -- nothing existed before this row, so
      it IS the opening deposit and the base is its own `profit`. This is
      the original design decision "Deposit recovery", unchanged, and is
      what a hand-built deal sequence carrying its own deposit row hits.
    * PRE-OPERATION BALANCE > 0 -- the account already held funds, so
      this is a mid-run operation. Nothing else precedes it in `deals`,
      which means that pre-operation balance IS the initial deposit, and
      it becomes the base.

    A mid-run WITHDRAWAL is based, not refused: a negative `profit` only
    makes `balance` smaller than the pre-operation balance, so the very
    same subtraction recovers the very same initial deposit. Refusing it
    would throw away a base the row states unambiguously.

    Fails closed on everything that cannot be classified with confidence:
    a row with no running `balance` at all (no evidence either way), a
    row with non-finite components (nothing can be concluded from
    NaN/inf), and a pre-operation balance that is negative beyond
    rounding tolerance (impossible for either case, so the row is not
    what it claims to be).

    The zero test is a RELATIVE tolerance, not `== 0.0` -- see the
    comment at the comparison for the measured residue that makes exact
    equality unsafe here."""
    if deal.balance is None:
        raise PortfolioError(
            f"asset {asset_id!r}: the type={_BALANCE_TYPE!r} deal at seq "
            f"{deal.seq!r} (deal_ticket={deal.deal_ticket!r}) carries no running "
            "balance, so it cannot be classified as either the opening deposit or a "
            "mid-run deposit/withdrawal -- refusing to guess the fixed base"
        )
    components = (deal.balance, deal.profit, deal.commission, deal.swap)
    if not all(math.isfinite(component) for component in components):
        raise PortfolioError(
            f"asset {asset_id!r}: the type={_BALANCE_TYPE!r} deal at seq "
            f"{deal.seq!r} (deal_ticket={deal.deal_ticket!r}) carries a non-finite "
            f"(NaN/inf) balance/profit/commission/swap {components!r}, so it cannot be "
            "classified as either the opening deposit or a mid-run "
            "deposit/withdrawal -- refusing to guess the fixed base"
        )
    pre_operation_balance = deal.balance - (deal.profit + deal.commission + deal.swap)
    # `phase-8-round2 R2`: compare against zero with a RELATIVE tolerance, never
    # `== 0.0`. Every component here is an independently rounded binary64 parse of
    # a decimal string from the report, so an opening deposit whose true
    # pre-operation balance is exactly zero need not cancel exactly. Measured:
    # balance=10000.1, profit=10000.4, commission=-0.2, swap=-0.1 leaves a residue
    # of 1.8189894035458565e-12. Under `== 0.0` that row is misclassified as a
    # mid-run operation and the RESIDUE itself becomes the fixed base -- it clears
    # the `deposit > 0.0` guard downstream and inflates every monthly return by
    # ~1e15 while still returning finite floats. That is a silently plausible wrong
    # number, the exact failure class this module has now produced twice.
    # The tolerance scales with the magnitudes being subtracted, so it stays
    # meaningful for a $100 account and for a $10,000,000 one alike.
    zero_tolerance = 1e-9 * max(
        abs(deal.balance), abs(deal.profit), abs(deal.commission), abs(deal.swap), 1.0
    )
    if abs(pre_operation_balance) <= zero_tolerance:
        return deal.profit, f"opening deposit deal's profit ({deal.profit!r})"
    if pre_operation_balance > 0.0:
        return (
            pre_operation_balance,
            "balance held before the mid-run "
            f"type={_BALANCE_TYPE!r} operation at seq {deal.seq!r} "
            f"({pre_operation_balance!r})",
        )
    raise PortfolioError(
        f"asset {asset_id!r}: the type={_BALANCE_TYPE!r} deal at seq {deal.seq!r} "
        f"(deal_ticket={deal.deal_ticket!r}) implies a NEGATIVE pre-operation balance "
        f"({pre_operation_balance!r}) -- neither an opening deposit (which implies 0) "
        "nor a mid-run operation on a funded account (which implies a positive one), "
        "so the fixed base cannot be classified"
    )


def build_return_series(asset_id: str, deals: Sequence[Deal]) -> ReturnSeries:
    """Derive `asset_id`'s monthly fractional-return series from `deals`.

    Each month's return is `net_profit` (from
    `compute_deal_analytics().monthly_breakdown`) divided by the initial
    deposit -- non-compounded, a fixed base throughout (design decision
    "Returns base"). Densifies every calendar month in `[first traded
    month, last traded month]`, filling an in-window trade-free month
    with `0.0` (design decision "Month gaps").

    The fixed base is recovered by one of exactly TWO paths, decided by
    whether `deals` contains a `type='balance'` row (phase-8-round2 FIX
    A1; the first path re-stated correctly by phase-8-round2 R2):

    1. LEADING BALANCE ROW -- `deals` contains exactly one
       `type='balance'` deal and it is the first by `seq`. Being first is
       NOT by itself evidence that the row is the opening deposit:
       `parse_report()` skips only the report's LEADING balance row, so a
       mid-run TesterDeposit/TesterWithdrawal can perfectly well end up
       at seq 0. `_fixed_base_from_leading_balance_deal()` therefore
       classifies the row from its own pre-operation balance
       (`balance - (profit + commission + swap)`) and takes the base
       either from the row's `profit` (pre-operation balance 0 -- a
       genuine opening deposit, the original design decision "Deposit
       recovery", unchanged) or from that pre-operation balance itself
       (positive -- a mid-run operation on an account that was already
       funded, and since nothing precedes it in `deals` the funds it
       already held ARE the initial deposit).
    2. DERIVED -- `deals` contains NO `type='balance'` row. This is the
       REAL pipeline shape: `rtb.tester.report.parse_report()`
       validates-and-then-SKIPS the report's leading balance row, so the
       deposit never reaches `deals` as a row of its own and is stored
       in no other field. The base is then reconstructed exactly from the
       first trading deal's running `balance` -- see `_derive_fixed_base`
       for why subtracting that deal's own `profit + commission + swap`
       recovers the pre-trade balance exactly rather than approximately.
       Without this path `rtb.portfolio` could not consume a single real
       parsed backtest.

    Fails closed with `PortfolioError` if:
    - `deals` is empty;
    - a `type='balance'` deal exists at any position OTHER than the sole
      first-by-`seq` one (ANY such row breaks the fixed-base assumption:
      it is a mid-run deposit/withdrawal applied on top of realized
      trading P&L, so no initial deposit can be read off it);
    - path 1 applies but the row cannot be classified with confidence --
      no running `balance`, non-finite components, or a negative implied
      pre-operation balance;
    - path 2 applies but the first deal carries no running `balance`;
    - the resulting base (either path) is not finite and strictly
      positive;
    - the resulting `monthly_breakdown` is empty (no trading deals at
      all to build a series from).
    """
    sorted_deals = sorted(deals, key=lambda deal: deal.seq)
    if not sorted_deals:
        raise PortfolioError(
            f"asset {asset_id!r}: no deals at all -- cannot recover a fixed base or build "
            "a return series"
        )
    balance_positions = [
        position for position, deal in enumerate(sorted_deals) if deal.type == _BALANCE_TYPE
    ]
    if balance_positions == [0]:
        deposit, base_description = _fixed_base_from_leading_balance_deal(
            asset_id, sorted_deals[0]
        )
    elif balance_positions:
        raise PortfolioError(
            f"asset {asset_id!r}: expected either exactly one type={_BALANCE_TYPE!r} "
            "deposit deal as the first deal by seq, or none at all (fixed-base return "
            f"convention); found type={_BALANCE_TYPE!r} deals at 0-indexed, seq-sorted "
            f"positions {balance_positions!r}"
        )
    else:
        deposit = _derive_fixed_base(asset_id, sorted_deals[0])
        base_description = f"fixed base derived from the first deal's running balance ({deposit!r})"

    if not math.isfinite(deposit) or deposit <= 0.0:
        raise PortfolioError(
            f"asset {asset_id!r}: {base_description} must be a finite, strictly positive "
            "value to serve as the fixed base for fractional returns"
        )

    bases = {deal.timestamp_basis for deal in sorted_deals}
    if len(bases) != 1 or not bases <= {
        TimestampBasis.UTC, TimestampBasis.BROKER_SERVER_NAIVE_UNKNOWN_OFFSET,
    }:
        raise PortfolioError(f'asset {asset_id!r}: incompatible deal clock provenance')
    clock = next(iter(bases)).value
    try:
        timestamps = [datetime.fromisoformat(deal.time_value.replace('Z', '+00:00'))
                      for deal in sorted_deals]
        if clock == 'utc' and any(stamp.utcoffset() != timedelta(0) for stamp in timestamps):
            raise ValueError('UTC requires an explicit zero offset')
        if clock != 'utc' and any(stamp.tzinfo is not None for stamp in timestamps):
            raise ValueError('server clock requires naive timestamps')
    except (TypeError, ValueError, AttributeError) as exc:
        raise PortfolioError(f'asset {asset_id!r}: inconsistent deal clock: {exc}') from exc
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

    return ReturnSeries(asset_id=asset_id, months=months, returns=returns, clock=clock)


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

    clocks = {item.clock for item in series}
    if len(clocks - {None}) > 1:
        raise PortfolioError('return series clock is incompatible or unverified')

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

    return AlignedReturns(asset_ids=tuple(asset_ids), months=months, matrix=matrix,
                          clock=series[0].clock if len(clocks) == 1 else None)
