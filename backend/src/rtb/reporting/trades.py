"""Round-trip trades and the balance curve, derived from a parsed tester
report.

## Why this module does not pair deals itself

`rtb.analytics.pairing.pair_deals()` ALREADY solves this, correctly and
defensively: FIFO per `(symbol, side, position_id)`, partial-close
splitting with prorated costs, and -- the part that matters most here --
it refuses to guess. Every ambiguity it meets (a close with no matching
open leg, an unrecognised direction, residual volume, an exit before its
entry) sets `pairing_ok = False` and increments `ambiguous_deal_count`
instead of inventing a match.

That is exactly the contract the reporting commission asks for: with
`max_positions = 1` deals alternate strictly, but this package must not
ASSUME that, and where it cannot pair honestly it must say so rather
than produce a plausible trade list. Re-implementing a naive
alternating pairer here would have silently produced wrong trades on
every hedged or partially-closed run, with no signal at all.

The only thing this module adds is the ADAPTATION `pair_deals()` needs.
It consumes `rtb.storage.repositories.Deal` (the persisted shape), while
a freshly parsed report carries `rtb.tester.report.TesterDeal`. The two
are field-for-field equivalent for pairing purposes -- `rtb.storage.
ingest` already maps one onto the other 1:1 for persistence -- so
`_as_analytics_deal()` below performs the same mapping in memory,
without touching the database.

## position_id is genuinely absent, and that is a known limitation

A tester report carries no MT5 position identifier, so every adapted
`Deal` gets `position_id = None` and pairing degrades to FIFO per
`(symbol, side)`. `pairing.py`'s own docstring records what that costs:
under a HEDGING account holding two or more same-side legs at once, a
close targeting the NEWER leg is attributed to the OLDER one, producing
a trade with the wrong entry price and duration while `pairing_ok`
stays `True`. That limitation is inherited here unchanged; it is not
introduced by this module and cannot be closed without a position id in
the source data.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from datetime import datetime

from rtb.analytics.models import PairingResult, Trade
from rtb.analytics.pairing import pair_deals
from rtb.reporting.models import PairedTrade
from rtb.storage.repositories import Deal
from rtb.tester.report import BacktestReport, TesterDeal

__all__ = ["build_balance_curve", "build_paired_trades", "pair_report_deals"]

_BALANCE_DEAL_TYPE = "balance"
_CLOSING_DIRECTION_MARKER = "out"


def _is_balance_row(deal: TesterDeal) -> bool:
    return deal.type.strip().casefold() == _BALANCE_DEAL_TYPE


def _is_closing(deal: TesterDeal) -> bool:
    """A deal that CLOSED a position.

    Substring-matched on `out`, identical to
    `rtb.tester.performance._is_closing()`, so that `out`, `in/out` and
    `out by` all count. Duplicated as a two-line predicate rather than
    imported, because importing it would make this module depend on a
    PRIVATE name in another package; the rule itself is stated in
    `performance.py`'s docstring and the two must not drift.
    """
    return _CLOSING_DIRECTION_MARKER in deal.direction.strip().casefold()


def _as_analytics_deal(deal: TesterDeal, sequence: int) -> Deal:
    """One `TesterDeal` in the shape `pair_deals()` consumes.

    `sequence` is the deal's position in the report's own row order, and
    it is what `pair_deals()` sorts on. Row order is used rather than
    timestamp because several deals routinely share one timestamp (an
    exit and the immediately following entry of a reversal), and sorting
    those by time alone would let a close be processed before the open it
    is supposed to follow.

    `position_id` is `None` -- see this module's docstring.
    """
    return Deal(
        id=sequence,
        backtest_id=0,
        seq=sequence,
        time_utc=deal.time.isoformat(),
        deal_ticket=deal.deal,
        symbol=deal.symbol,
        type=deal.type.strip().casefold(),
        direction=deal.direction.strip().casefold(),
        volume=deal.volume,
        price=deal.price,
        order_ticket=deal.order,
        commission=deal.commission,
        swap=deal.swap,
        profit=deal.profit,
        balance=deal.balance,
        comment=deal.comment,
        position_id=None,
    )


def pair_report_deals(report: BacktestReport) -> PairingResult:
    """Pair a parsed report's deals into trade slices via
    `rtb.analytics.pairing.pair_deals()`.

    Balance-type rows are dropped before pairing. `pair_deals()` skips
    them itself, but dropping them here keeps `seq` contiguous over the
    rows that actually participate, so a `seq` in a pairing diagnostic
    indexes the trading deals an operator is looking at.
    """
    trading_deals = [deal for deal in report.deals if not _is_balance_row(deal)]
    return pair_deals(
        [_as_analytics_deal(deal, sequence) for sequence, deal in enumerate(trading_deals)]
    )


def _balance_after_by_ticket(report: BacktestReport) -> dict[int, float]:
    return {deal.deal: deal.balance for deal in report.deals}


def build_paired_trades(
    report: BacktestReport, pairing: PairingResult
) -> tuple[PairedTrade, ...]:
    """Enrich `pairing.trades` into the operator-facing trade list.

    Two things are added that `rtb.analytics.models.Trade` does not
    carry:

    - `net`, the round trip's TRUE result: realised profit plus BOTH
      legs' commission and swap. `Trade` already prorates all three
      across partial-close slices, so this is a plain sum and never a
      re-derivation.
    - `balance_after`, looked up from the CLOSING deal's own `balance`
      cell. Several slices of one partially-closed position share a
      closing deal and therefore report the same balance -- correct,
      since that single deal moved the account exactly once.

    Numbering is 1-based over the slice order `pair_deals()` produced,
    which is the order closes were processed, i.e. chronological by exit.
    """
    balance_by_ticket = _balance_after_by_ticket(report)
    paired: list[PairedTrade] = []
    for number, trade in enumerate(pairing.trades, start=1):
        paired.append(
            PairedTrade(
                number=number,
                side=trade.side,
                entry_time=datetime.fromisoformat(trade.entry_time),
                exit_time=datetime.fromisoformat(trade.exit_time),
                hold_days=trade.duration_seconds / 86400.0,
                volume=trade.volume,
                entry_price=trade.entry_price,
                exit_price=trade.exit_price,
                gross=trade.profit,
                commission=trade.commission,
                swap=trade.swap,
                net=_net_of(trade),
                balance_after=balance_by_ticket.get(trade.exit_deal_ticket),
            )
        )
    return tuple(paired)


def _net_of(trade: Trade) -> float:
    return trade.profit + trade.commission + trade.swap


def build_balance_curve(
    report: BacktestReport,
) -> tuple[tuple[datetime, float, float], ...]:
    """The account's realised balance curve as
    `(timestamp, balance, drawdown)`, one point per CLOSING deal, seeded
    with the opening deposit.

    THE SEED IS LOAD-BEARING, for the same reason
    `rtb.tester.performance.summarize_backtest_report()` documents: the
    opening balance row is validated by `parse_report()` and then kept
    OUT of `deals`, so without re-adding it the running peak starts at
    the first closed trade's POST-COST balance -- already below where the
    account began -- and the whole first decline is invisible. On this
    repo's captured real report that omission understated the stagnation
    span by roughly 38x.

    `drawdown` is `balance - running_peak`, so it is always <= 0 and is
    plotted directly as an under-water area. It is a MAGNITUDE BELOW
    PEAK, not `BacktestMetrics.max_drawdown`, which MT5 computes over the
    intra-test equity curve; the two describe different curves and the
    report labels them separately rather than presenting either as the
    other.

    One point per CLOSING deal, not per paired trade slice: a partial
    close moves the account once, so one slice per matched leg would draw
    several points at one instant. Building it from deals also means the
    curve survives a run whose pairing degraded.
    """
    points: list[tuple[datetime, float, float]] = []
    levels: list[tuple[datetime, float]] = []

    if report.opening_balance is not None and report.opening_balance_at is not None:
        levels.append((report.opening_balance_at, report.opening_balance))
    levels.extend((deal.time, deal.balance) for deal in report.deals if _is_closing(deal))

    peak: float | None = None
    for when, balance in levels:
        if not math.isfinite(balance):
            # Refused rather than plotted. A non-finite level freezes the
            # running peak permanently (every comparison against NaN is
            # false), so every later point would report a drawdown
            # measured from a peak that stopped updating -- a plausible
            # curve with no visible symptom. Same discipline as
            # `rtb.analytics.performance.max_stagnation_days()`.
            raise ValueError(
                f"balance at {when.isoformat()} is {balance!r}, which cannot seed or "
                "advance a running peak -- refusing to draw a curve whose drawdown "
                "would be measured against a frozen reference"
            )
        peak = balance if peak is None else max(peak, balance)
        points.append((when, balance, balance - peak))

    return tuple(points)


def order_by_exit(trades: Sequence[PairedTrade]) -> tuple[PairedTrade, ...]:
    """Trades in exit order.

    `pair_deals()` already emits them that way, so this is normally the
    identity. It exists because streaks and the balance curve are only
    meaningful in realisation order, and a future pairing change that
    reorders slices would otherwise corrupt both silently.
    """
    return tuple(sorted(trades, key=lambda trade: (trade.exit_time, trade.number)))
