"""FIFO entry/exit deal pairing (task 4.3).

Pairs each `symbol`'s "in" (opening) deals against its later "out"
(closing) deals, in `seq` order, using a per-`(symbol, side)` FIFO queue
with partial-close splitting (tolerance `1e-9`). Any ambiguity -- a
negative-volume deal (invalid data, on either 'in' or 'out'), a
closing deal with no matching-side open entry to consume, a closing
deal whose volume cannot be fully matched against that side's open
entries (residual volume), an unrecognized `direction` value (e.g. an
"in/out" reversal row), or a matched slice whose exit time precedes its
entry time (corrupt/out-of-order timestamps) -- sets
`PairingResult.pairing_ok = False` and increments
`ambiguous_deal_count`. Pairing NEVER guesses at a match (spec
`deal-analytics`, requirement "Trade-Level Metrics Require Entry/Exit
Pairing With a Defined Fallback").

Negative-volume guard (Judgment Day forensic R2 fix, change
`phase-3-jd-r2-followups`): the round-1 dust-drop fix
(`_drop_dust_legs()`) accidentally introduced a regression -- its
`remaining_volume <= _VOLUME_TOLERANCE` pop check also matched a
NEGATIVE `remaining_volume`, so a negative-volume 'in' entry deal
(invalid data) was silently dropped from its queue instead of being
flagged, leaving `pairing_ok=True` for data that pre-R1 correctly
degraded to `pairing_ok=False`. Both directions are now guarded: any
deal with `volume < 0.0` is rejected up front, before direction
handling, in `pair_deals()`'s main loop; `_drop_dust_legs()` itself
now only pops a remainder in `[0.0, _VOLUME_TOLERANCE]`, defense in
depth against a negative remainder ever reaching it by some other path.

Side-aware queues (Judgment Day forensic R1 fix, change
`phase-3-jd-r1-integrity`): under a HEDGING account, a long and a short
position on the SAME symbol can be open simultaneously -- a single
per-symbol queue (keyed by `symbol` alone) would let an "out" deal
consume whichever leg happens to sit at the head of the queue,
regardless of which side it actually closes, silently corrupting
`Trade.side` and every prorated cost/profit share derived from it.
Queues are therefore keyed by `(symbol, side)`, and each "out" deal's
REQUIRED side is derived from its OWN `type` using the same MT5
convention `deals.py` already documents for "in" deals: `type == "buy"`
closes a SHORT, `type == "sell"` closes a LONG. This is the DEFINED MT5
pairing rule, not a guess, and it degrades identically to today's
fallback (`pairing_ok=False`, `ambiguous_deal_count` incremented) when
the required side has no open leg to consume. Netting-mode reports
(never more than one side open per symbol) pair identically to before
this fix -- there is only ever one non-empty `(symbol, side)` queue per
symbol at a time.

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
    time_value: str
    price: float
    total_volume: float
    remaining_volume: float
    commission: float
    swap: float


def _duration_seconds(entry_time_value: str, exit_time_value: str) -> float:
    entry = datetime.fromisoformat(entry_time_value)
    exit_ = datetime.fromisoformat(exit_time_value)
    return (exit_ - entry).total_seconds()


def _closing_side(deal_type: str) -> str | None:
    """The side an "out" deal's OWN `type` closes, per the MT5 pairing
    convention `deals.py` documents: `type == "buy"` closes a SHORT
    (it is the buy-back that flattens a short position); `type ==
    "sell"` closes a LONG. Returns `None` for an unrecognized type --
    never guessed."""
    if deal_type == "buy":
        return "short"
    if deal_type == "sell":
        return "long"
    return None


def pair_deals(
    deals: Sequence[Deal], *, fifo_assumed_tickets: set[int] | None = None
) -> PairingResult:
    """FIFO-pair `deals` into `Trade` slices, per `(symbol, side)`, in
    `seq` order (never the timestamp value alone -- design decision "ordered by
    seq").

    Side-aware (Judgment Day forensic R1 fix, change
    `phase-3-jd-r1-integrity`): under HEDGING, a long and a short on the
    same symbol can be open at once -- each "out" deal consumes ONLY
    the queue for the side its own `type` closes (see `_closing_side()`
    and the module docstring), never whichever leg happens to sit at a
    shared queue's head.

    KNOWN LIMITATION -- FIFO same-side attribution under hedging
    (Judgment Day forensic R2, change `phase-3-jd-r2-followups`, NOT
    fixable in this change): MT5 hedging allows a close to target a
    SPECIFIC same-side position by its position id -- not necessarily
    the OLDEST one. `rtb.storage.repositories.Deal` (built from
    `rtb.tester.report.TesterDeal`, which carries only `deal_ticket`/
    `order_ticket`, no position id) has no way to know which SPECIFIC
    same-side leg a closing deal actually targeted, so when two or more
    same-side legs are open at once on the same symbol, a
    position-targeted close of a NEWER leg is still FIFO-attributed to
    the OLDER leg -- producing a `Trade` with the wrong entry
    price/time/ticket/duration, with `pairing_ok` remaining `True`
    (this is a distinct failure mode from every OTHER ambiguity this
    function flags: there is no signal to detect it from the data
    available today). Fixing this requires a position id in the source
    data, which the current tester report does not provide -- deferred
    to the scheduled data-model rebuild; no schema/parser change is
    attempted here.

    Returns `PairingResult(trades, pairing_ok, ambiguous_deal_count)`.
    `pairing_ok=False` means at least one deal could not be paired
    unambiguously -- `trades` still contains every slice that WAS
    paired successfully before the ambiguity, but callers MUST treat
    trade-level metrics as degraded when `pairing_ok` is `False`,
    never trust a partial `trades` tuple as the complete picture.
    """
    ordered = sorted(deals, key=lambda deal: deal.seq)

    # Keyed by POSITION as well as (symbol, side) -- change
    # `audit-queue-hardening`. When the source supplies MT5's own
    # `position_id`, a close pops from the queue of the position it
    # actually closed instead of the oldest leg on that side. When it
    # does not (a backtest report provides none), every key carries
    # `None` and the behaviour is byte-identical to the FIFO it always
    # was -- so this narrows the KNOWN LIMITATION documented below
    # exactly where the data allows and nowhere else.
    open_queues: dict[tuple[str, str, int | None], list[_OpenLeg]] = {}
    ambiguous_keys: set[tuple[str, str, int | None]] = set()
    trades: list[Trade] = []
    ambiguous_deal_count = 0
    pairing_ok = True

    for deal in ordered:
        if deal.type == "balance":
            continue

        if deal.volume < 0.0:
            # Invalid data: a negative-volume deal, on EITHER side
            # ('in' or 'out') (Judgment Day forensic R2 fix -- the
            # round-1 dust-drop fix in `_drop_dust_legs()` below
            # accidentally let a negative-volume 'in' leg satisfy its
            # `remaining_volume <= _VOLUME_TOLERANCE` pop check and be
            # silently dropped instead of flagged). Never queued, never
            # paired -- flagged ambiguous like every other anomaly this
            # module refuses to guess through.
            pairing_ok = False
            ambiguous_deal_count += 1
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
            key = (deal.symbol, side, deal.position_id)
            queue = open_queues.setdefault(key, [])
            if deal.position_id is None and any(
                leg.remaining_volume > _VOLUME_TOLERANCE for leg in queue
            ):
                # With no position identity a later close may target either
                # leg. Mark this queue until every potentially misattributed
                # leg is consumed; no Trade from that interval may escape.
                if fifo_assumed_tickets is None:
                    pairing_ok = False
                    ambiguous_deal_count += 1
                ambiguous_keys.add(key)
            queue.append(
                _OpenLeg(
                    deal_ticket=deal.deal_ticket,
                    side=side,
                    time_value=deal.time_value,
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

        required_side = _closing_side(deal.type)
        if required_side is None:
            # Unrecognized closing type -- never guess which side it closes.
            pairing_ok = False
            ambiguous_deal_count += 1
            continue

        key = (deal.symbol, required_side, deal.position_id)
        queue = open_queues.get(key)
        _drop_dust_legs(queue)
        if not queue:
            # A closing deal with no matching-side open entry to consume.
            pairing_ok = False
            ambiguous_deal_count += 1
            continue

        remaining_out = deal.volume
        # Ambiguity is counted ONCE per closing deal (Judgment Day
        # forensic R2 fix, change `phase-3-jd-r1-integrity`): a single
        # "out" deal that hits a negative-duration leg AND/OR leaves
        # residual volume is ONE ambiguous deal, not one per matched leg --
        # `ambiguous_deal_count` counts ambiguous DEALS, matching every
        # other ambiguity path in this function (unrecognized type/
        # direction, no-open-entry) which each `continue` after a single
        # increment.
        deal_ambiguous = False
        while remaining_out > _VOLUME_TOLERANCE and queue:
            _drop_dust_legs(queue)
            if not queue:
                break
            leg = queue[0]
            matched = min(leg.remaining_volume, remaining_out)
            if matched <= _VOLUME_TOLERANCE:
                break

            duration = _duration_seconds(leg.time_value, deal.time_value)
            if duration < 0:
                # Corrupt/out-of-order timestamps: exit before entry --
                # never emit a nonsensical negative-duration Trade.
                # Still consume the matched volume so the loop makes
                # progress (never an infinite loop over the same leg).
                deal_ambiguous = True
            elif key not in ambiguous_keys or fifo_assumed_tickets is not None:
                if key in ambiguous_keys and fifo_assumed_tickets is not None:
                    fifo_assumed_tickets.add(deal.deal_ticket)
                entry_fraction = matched / leg.total_volume
                exit_fraction = matched / deal.volume
                trades.append(
                    Trade(
                        symbol=deal.symbol,
                        side=leg.side,
                        entry_deal_ticket=leg.deal_ticket,
                        exit_deal_ticket=deal.deal_ticket,
                        entry_time=leg.time_value,
                        exit_time=deal.time_value,
                        volume=matched,
                        entry_price=leg.price,
                        exit_price=deal.price,
                        profit=deal.profit * exit_fraction,
                        commission=(
                            leg.commission * entry_fraction + deal.commission * exit_fraction
                        ),
                        swap=leg.swap * entry_fraction + deal.swap * exit_fraction,
                        duration_seconds=duration,
                    )
                )
            leg.remaining_volume -= matched
            remaining_out -= matched
            if leg.remaining_volume <= _VOLUME_TOLERANCE:
                queue.pop(0)

        if remaining_out > _VOLUME_TOLERANCE:
            # Residual volume: this closing deal could not be fully
            # matched against the required side's open entries.
            deal_ambiguous = True

        if deal_ambiguous:
            pairing_ok = False
            ambiguous_deal_count += 1
        if not queue:
            ambiguous_keys.discard(key)

    return PairingResult(
        trades=tuple(trades), pairing_ok=pairing_ok, ambiguous_deal_count=ambiguous_deal_count
    )


def _drop_dust_legs(queue: list[_OpenLeg] | None) -> None:
    """Pop any head legs whose `remaining_volume` is already at/under
    `_VOLUME_TOLERANCE` (a zero/dust-volume entry) so they never sit at
    the queue's head blocking every later close on this `(symbol,
    side)` (Judgment Day forensic R1 fix, change
    `phase-3-jd-r1-integrity`). A no-op if `queue` is `None` or empty.

    Only pops a NON-NEGATIVE dust remainder (`0.0 <=
    remaining_volume <= _VOLUME_TOLERANCE`) -- never a negative one
    (Judgment Day forensic R2 fix: defense in depth alongside the
    negative-volume guard in `pair_deals()`'s main loop, which already
    refuses to queue a negative-volume 'in' leg in the first place; this
    guard only protects against remaining_volume ever going negative by
    some other path, so a negative remainder is never mistaken for
    accepted dust)."""
    if not queue:
        return
    while queue and 0.0 <= queue[0].remaining_volume <= _VOLUME_TOLERANCE:
        queue.pop(0)
