"""FIFO entry/exit deal pairing (task 4.3).

Pairs each `symbol`'s "in" (opening) deals against its later "out"
(closing) deals, in `seq` order, using a per-symbol FIFO queue with
partial-close splitting (tolerance `1e-9`). Any ambiguity -- a closing
deal with no open entry to consume, a closing deal whose volume cannot
be fully matched against a symbol's open entries (residual volume), or
an unrecognized `direction` value (e.g. an "in/out" reversal row) --
sets `PairingResult.pairing_ok = False` and increments
`ambiguous_deal_count`. Pairing NEVER guesses at a match (spec
`deal-analytics`, requirement "Trade-Level Metrics Require Entry/Exit
Pairing With a Defined Fallback").

`type='balance'` deals (deposits/withdrawals, not trading activity)
are excluded entirely (design decision "Pairing: exclude
type='balance'").
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime

from rtb.analytics.models import PairingResult, Trade
from rtb.storage.repositories import Deal

__all__ = ["pair_deals"]

_VOLUME_TOLERANCE = 1e-9


@dataclass(slots=True)
class _OpenLeg:
    """One still-open (fully or partially unclosed) entry deal,
    tracked while it sits in a symbol's FIFO queue. Mutable on
    purpose -- `remaining_volume` shrinks as later closing deals
    consume it; never exposed outside this module."""

    deal_ticket: int
    side: str
    time_utc: str
    price: float
    total_volume: float
    remaining_volume: float
    commission: float
    swap: float


def _duration_seconds(entry_time_utc: str, exit_time_utc: str) -> float:
    entry = datetime.fromisoformat(entry_time_utc)
    exit_ = datetime.fromisoformat(exit_time_utc)
    return (exit_ - entry).total_seconds()


def pair_deals(deals: Sequence[Deal]) -> PairingResult:
    """FIFO-pair `deals` into `Trade` slices, per symbol, in `seq`
    order (never `time_utc` alone -- design decision "ordered by seq").

    Returns `PairingResult(trades, pairing_ok, ambiguous_deal_count)`.
    `pairing_ok=False` means at least one deal could not be paired
    unambiguously -- `trades` still contains every slice that WAS
    paired successfully before the ambiguity, but callers MUST treat
    trade-level metrics as degraded when `pairing_ok` is `False`,
    never trust a partial `trades` tuple as the complete picture.
    """
    ordered = sorted(deals, key=lambda deal: deal.seq)

    open_queues: dict[str, list[_OpenLeg]] = {}
    trades: list[Trade] = []
    ambiguous_deal_count = 0
    pairing_ok = True

    for deal in ordered:
        if deal.type == "balance":
            continue

        if deal.direction == "in":
            if deal.type == "buy":
                side = "long"
            elif deal.type == "sell":
                side = "short"
            else:
                # Unrecognized entry type -- never guess a side.
                pairing_ok = False
                ambiguous_deal_count += 1
                continue
            open_queues.setdefault(deal.symbol, []).append(
                _OpenLeg(
                    deal_ticket=deal.deal_ticket,
                    side=side,
                    time_utc=deal.time_utc,
                    price=deal.price,
                    total_volume=deal.volume,
                    remaining_volume=deal.volume,
                    commission=deal.commission,
                    swap=deal.swap,
                )
            )
            continue

        if deal.direction != "out":
            # Unrecognized direction (e.g. an "in/out" reversal row) --
            # never guess which leg(s) it closes.
            pairing_ok = False
            ambiguous_deal_count += 1
            continue

        queue = open_queues.get(deal.symbol)
        if not queue:
            # A closing deal with no open entry to consume.
            pairing_ok = False
            ambiguous_deal_count += 1
            continue

        remaining_out = deal.volume
        while remaining_out > _VOLUME_TOLERANCE and queue:
            leg = queue[0]
            matched = min(leg.remaining_volume, remaining_out)
            if matched <= _VOLUME_TOLERANCE:
                break

            entry_fraction = matched / leg.total_volume
            exit_fraction = matched / deal.volume
            trades.append(
                Trade(
                    symbol=deal.symbol,
                    side=leg.side,
                    entry_deal_ticket=leg.deal_ticket,
                    exit_deal_ticket=deal.deal_ticket,
                    entry_time=leg.time_utc,
                    exit_time=deal.time_utc,
                    volume=matched,
                    entry_price=leg.price,
                    exit_price=deal.price,
                    profit=deal.profit * exit_fraction,
                    commission=leg.commission * entry_fraction + deal.commission * exit_fraction,
                    swap=leg.swap * entry_fraction + deal.swap * exit_fraction,
                    duration_seconds=_duration_seconds(leg.time_utc, deal.time_utc),
                )
            )
            leg.remaining_volume -= matched
            remaining_out -= matched
            if leg.remaining_volume <= _VOLUME_TOLERANCE:
                queue.pop(0)

        if remaining_out > _VOLUME_TOLERANCE:
            # Residual volume: this closing deal could not be fully
            # matched against the symbol's open entries.
            pairing_ok = False
            ambiguous_deal_count += 1

    return PairingResult(
        trades=tuple(trades), pairing_ok=pairing_ok, ambiguous_deal_count=ambiguous_deal_count
    )
