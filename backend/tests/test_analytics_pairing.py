"""Tests for `rtb.analytics.pairing` (PR3, Phase 4).

Covers spec `deal-analytics` requirement "Trade-Level Metrics Require
Entry/Exit Pairing With a Defined Fallback": a clean alternating in/out
sequence pairs successfully into trades with duration/outcome (task
4.1), and an unpairable sequence (a closing deal with no open entry to
consume) sets `pairing_ok=False` -- a no-guess fallback, never a silent
guess at a match (task 4.2).

Mandatory RED tests: written before `rtb.analytics` exists and fail at
collection time (`ModuleNotFoundError`), same pattern as PR1/PR2's
storage tests. They pass once `pairing.py` (task 4.3) lands.
"""

from __future__ import annotations

import pytest

from rtb.analytics.pairing import pair_deals
from rtb.storage.repositories import Deal


def _deal(
    *,
    seq: int,
    time_utc: str,
    symbol: str = "EURUSD",
    type: str,  # noqa: A002 - matches Deal's own field name
    direction: str | None,
    volume: float,
    price: float,
    commission: float = 0.0,
    swap: float = 0.0,
    profit: float = 0.0,
    balance: float | None = None,
    deal_ticket: int | None = None,
    position_id: int | None = None,
) -> Deal:
    return Deal(
        id=seq + 1,
        backtest_id=1,
        seq=seq,
        time_utc=time_utc,
        deal_ticket=deal_ticket if deal_ticket is not None else 1000 + seq,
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
        position_id=position_id,
    )


class TestCleanFifoPairing:
    """Spec scenario: clean alternating in/out sequence pairs
    successfully into trades with duration/outcome (task 4.1)."""

    def test_alternating_in_out_pairs_into_two_trades(self) -> None:
        deals = [
            _deal(
                seq=0,
                time_utc="2026-01-02T00:00:00",
                symbol="EURUSD",
                type="buy",
                direction="in",
                volume=1.0,
                price=1.1000,
                commission=-1.0,
            ),
            _deal(
                seq=1,
                time_utc="2026-01-05T00:00:00",
                symbol="EURUSD",
                type="sell",
                direction="out",
                volume=1.0,
                price=1.1100,
                commission=-1.0,
                profit=100.0,
            ),
            _deal(
                seq=2,
                time_utc="2026-01-10T00:00:00",
                symbol="GBPUSD",
                type="sell",
                direction="in",
                volume=0.5,
                price=1.3000,
                commission=-0.5,
            ),
            _deal(
                seq=3,
                time_utc="2026-01-12T00:00:00",
                symbol="GBPUSD",
                type="buy",
                direction="out",
                volume=0.5,
                price=1.3100,
                commission=-0.5,
                swap=-0.2,
                profit=-60.0,
            ),
        ]

        result = pair_deals(deals)

        assert result.pairing_ok is True
        assert result.ambiguous_deal_count == 0
        assert len(result.trades) == 2

        eurusd_trade = result.trades[0]
        assert eurusd_trade.symbol == "EURUSD"
        assert eurusd_trade.side == "long"
        assert eurusd_trade.volume == pytest.approx(1.0)
        assert eurusd_trade.entry_price == pytest.approx(1.1000)
        assert eurusd_trade.exit_price == pytest.approx(1.1100)
        assert eurusd_trade.profit == pytest.approx(100.0)
        assert eurusd_trade.duration_seconds == pytest.approx(3 * 86400.0)

        gbpusd_trade = result.trades[1]
        assert gbpusd_trade.symbol == "GBPUSD"
        assert gbpusd_trade.side == "short"
        assert gbpusd_trade.volume == pytest.approx(0.5)
        assert gbpusd_trade.profit == pytest.approx(-60.0)
        assert gbpusd_trade.duration_seconds == pytest.approx(2 * 86400.0)

    def test_partial_close_splits_into_prorated_trade_slices(self) -> None:
        """A single 'in' deal closed by two smaller 'out' deals splits
        into two trade slices, each with prorated cost/profit share,
        and still reports `pairing_ok=True` (design decision "partial-
        close splitting, tol 1e-9")."""
        deals = [
            _deal(
                seq=0,
                time_utc="2026-02-01T00:00:00",
                type="buy",
                direction="in",
                volume=1.0,
                price=1.2000,
                commission=-2.0,
            ),
            _deal(
                seq=1,
                time_utc="2026-02-02T00:00:00",
                type="sell",
                direction="out",
                volume=0.4,
                price=1.2100,
                commission=-0.4,
                profit=40.0,
            ),
            _deal(
                seq=2,
                time_utc="2026-02-03T00:00:00",
                type="sell",
                direction="out",
                volume=0.6,
                price=1.2200,
                commission=-0.6,
                profit=120.0,
            ),
        ]

        result = pair_deals(deals)

        assert result.pairing_ok is True
        assert result.ambiguous_deal_count == 0
        assert len(result.trades) == 2

        first, second = result.trades
        assert first.volume == pytest.approx(0.4)
        assert first.profit == pytest.approx(40.0)
        assert first.commission == pytest.approx(-2.0 * 0.4 + -0.4)

        assert second.volume == pytest.approx(0.6)
        assert second.profit == pytest.approx(120.0)
        assert second.commission == pytest.approx(-2.0 * 0.6 + -0.6)


class TestUnpairableSequenceFallback:
    """Spec scenario: unpairable sequence -> trade-level metrics
    flagged degraded, falls back to per-deal stats -- never a silent
    guess (task 4.2)."""

    def test_closing_deal_with_no_open_entry_sets_pairing_ok_false(self) -> None:
        deals = [
            _deal(
                seq=0,
                time_utc="2026-01-02T00:00:00",
                type="sell",
                direction="out",
                volume=1.0,
                price=1.1050,
                profit=15.0,
            ),
        ]

        result = pair_deals(deals)

        assert result.pairing_ok is False
        assert result.ambiguous_deal_count == 1
        # Never guess: this un-openable close produces zero trade slices.
        assert result.trades == ()

    def test_reversal_direction_value_never_guessed(self) -> None:
        """A deal whose `direction` is neither 'in' nor 'out' (e.g. an
        'in/out' reversal row) is flagged ambiguous, never silently paired."""
        deals = [
            _deal(
                seq=0,
                time_utc="2026-01-02T00:00:00",
                type="buy",
                direction="in",
                volume=1.0,
                price=1.1000,
            ),
            _deal(
                seq=1,
                time_utc="2026-01-03T00:00:00",
                type="sell",
                direction="in/out",
                volume=2.0,
                price=1.1050,
                profit=5.0,
            ),
        ]

        result = pair_deals(deals)

        assert result.pairing_ok is False
        assert result.ambiguous_deal_count == 1
        # The clean opening leg alone never got a matching close.
        assert result.trades == ()

    def test_zero_volume_entry_leg_does_not_jam_the_fifo(self) -> None:
        """Judgment Day forensic R1 fix (change `phase-3-jd-r1-integrity`):
        a dust/zero-volume 'in' deal sitting at the head of a queue must
        not block a later, normal in/out pair on the same symbol+side
        from pairing (task FIX-4)."""
        deals = [
            _deal(
                seq=0,
                time_utc="2026-01-01T00:00:00",
                type="buy",
                direction="in",
                volume=0.0,
                price=1.1000,
            ),
            _deal(
                seq=1,
                time_utc="2026-01-02T00:00:00",
                type="buy",
                direction="in",
                volume=1.0,
                price=1.1010,
            ),
            _deal(
                seq=2,
                time_utc="2026-01-03T00:00:00",
                type="sell",
                direction="out",
                volume=1.0,
                price=1.1050,
                profit=40.0,
            ),
        ]

        result = pair_deals(deals)

        assert result.pairing_ok is True
        assert result.ambiguous_deal_count == 0
        assert len(result.trades) == 1
        trade = result.trades[0]
        assert trade.entry_price == pytest.approx(1.1010)
        assert trade.volume == pytest.approx(1.0)
        assert trade.profit == pytest.approx(40.0)

    def test_excludes_balance_deals_from_pairing(self) -> None:
        deals = [
            _deal(
                seq=0,
                time_utc="2026-01-01T00:00:00",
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
                time_utc="2026-01-02T00:00:00",
                type="buy",
                direction="in",
                volume=1.0,
                price=1.1000,
            ),
            _deal(
                seq=2,
                time_utc="2026-01-03T00:00:00",
                type="sell",
                direction="out",
                volume=1.0,
                price=1.1050,
                profit=50.0,
            ),
        ]

        result = pair_deals(deals)

        assert result.pairing_ok is True
        assert len(result.trades) == 1


class TestHedgingSideAwareFifo:
    """Judgment Day forensic R1 fix (change `phase-3-jd-r1-integrity`,
    task FIX-2): under a HEDGING account, a long and a short can be
    open on the SAME symbol simultaneously. A per-symbol-only FIFO
    queue would pair an 'out' deal against whichever leg sits at the
    queue's head, regardless of side -- silently corrupting `Trade.side`
    and every prorated share derived from it. Pairing must be
    side-aware: an 'out' deal only ever consumes the queue for the
    side its OWN `type` closes (MT5 convention: `type == "buy"` closes
    a SHORT, `type == "sell"` closes a LONG)."""

    def test_hedged_long_and_short_close_against_the_correct_leg(self) -> None:
        deals = [
            _deal(
                seq=0,
                time_utc="2026-01-01T00:00:00",
                type="buy",
                direction="in",
                volume=1.0,
                price=1.1000,
                deal_ticket=9001,
            ),
            _deal(
                seq=1,
                time_utc="2026-01-01T01:00:00",
                type="sell",
                direction="in",
                volume=1.0,
                price=1.1010,
                deal_ticket=9002,
            ),
            _deal(
                seq=2,
                time_utc="2026-01-02T00:00:00",
                type="buy",
                direction="out",
                volume=1.0,
                price=1.1020,
                profit=10.0,
                deal_ticket=9003,
            ),
            _deal(
                seq=3,
                time_utc="2026-01-03T00:00:00",
                type="sell",
                direction="out",
                volume=1.0,
                price=1.1030,
                profit=30.0,
                deal_ticket=9004,
            ),
        ]

        result = pair_deals(deals)

        assert result.pairing_ok is True
        assert result.ambiguous_deal_count == 0
        assert len(result.trades) == 2

        buy_out_trade, sell_out_trade = result.trades

        # seq2 (out/buy) closes the SHORT leg (seq1, the sell/in) --
        # never the long leg, even though the long leg entered the
        # queue first (a side-blind FIFO would wrongly match here).
        assert buy_out_trade.exit_deal_ticket == 9003
        assert buy_out_trade.side == "short"
        assert buy_out_trade.entry_deal_ticket == 9002
        assert buy_out_trade.profit == pytest.approx(10.0)
        assert buy_out_trade.duration_seconds == pytest.approx(23 * 3600.0)

        # seq3 (out/sell) closes the LONG leg (seq0, the buy/in).
        assert sell_out_trade.exit_deal_ticket == 9004
        assert sell_out_trade.side == "long"
        assert sell_out_trade.entry_deal_ticket == 9001
        assert sell_out_trade.profit == pytest.approx(30.0)
        assert sell_out_trade.duration_seconds == pytest.approx(2 * 86400.0)

    def test_netting_mode_single_side_per_symbol_still_pairs_identically(self) -> None:
        """Regression guard: a report with never more than one side open
        per symbol (the netting-mode shape) must pair exactly as
        before this fix -- only one `(symbol, side)` queue is ever
        non-empty at a time."""
        deals = [
            _deal(
                seq=0,
                time_utc="2026-01-02T00:00:00",
                type="buy",
                direction="in",
                volume=1.0,
                price=1.1000,
            ),
            _deal(
                seq=1,
                time_utc="2026-01-05T00:00:00",
                type="sell",
                direction="out",
                volume=1.0,
                price=1.1100,
                profit=100.0,
            ),
        ]

        result = pair_deals(deals)

        assert result.pairing_ok is True
        assert len(result.trades) == 1
        assert result.trades[0].side == "long"
        assert result.trades[0].profit == pytest.approx(100.0)


class TestNegativeVolumeNeverSilentlySwallowed:
    """Judgment Day forensic R2 fix (change `phase-3-jd-r2-followups`,
    FIX-1): the round-1 dust-drop fix (`_drop_dust_legs()`) accidentally
    introduced a regression -- its `remaining_volume <=
    _VOLUME_TOLERANCE` pop check also matched a NEGATIVE
    `remaining_volume`, so a negative-volume 'in' deal (invalid data)
    was silently dropped from its queue instead of being flagged,
    leaving `pairing_ok=True` where pre-R1 the same sequence correctly
    degraded to `pairing_ok=False`."""

    def test_negative_volume_in_deal_sets_pairing_ok_false_not_true(self) -> None:
        """The exact regression sequence: a negative-volume 'in' deal,
        followed by a clean buy/in + sell/out pair on the same
        symbol+side. Pre-R1 this correctly produced `pairing_ok=False`;
        the R1 regression silently dropped the negative-volume leg as
        "dust" and left `pairing_ok=True`."""
        deals = [
            _deal(
                seq=0,
                time_utc="2026-01-01T00:00:00",
                type="buy",
                direction="in",
                volume=-0.25,
                price=1.1000,
            ),
            _deal(
                seq=1,
                time_utc="2026-01-02T00:00:00",
                type="buy",
                direction="in",
                volume=1.0,
                price=1.1010,
            ),
            _deal(
                seq=2,
                time_utc="2026-01-03T00:00:00",
                type="sell",
                direction="out",
                volume=1.0,
                price=1.1050,
                profit=40.0,
            ),
        ]

        result = pair_deals(deals)

        assert result.pairing_ok is False
        assert result.ambiguous_deal_count == 1  # exactly the one invalid seq0 leg
        # The clean seq1/seq2 pair still pairs correctly despite the
        # invalid seq0 leg being flagged rather than silently dropped.
        assert len(result.trades) == 1
        assert result.trades[0].entry_price == pytest.approx(1.1010)
        assert result.trades[0].volume == pytest.approx(1.0)

    def test_negative_volume_out_deal_also_flagged_ambiguous(self) -> None:
        """A negative-volume 'out' deal is equally invalid data and must
        never slip through silently either."""
        deals = [
            _deal(
                seq=0,
                time_utc="2026-01-01T00:00:00",
                type="buy",
                direction="in",
                volume=1.0,
                price=1.1000,
            ),
            _deal(
                seq=1,
                time_utc="2026-01-02T00:00:00",
                type="sell",
                direction="out",
                volume=-1.0,
                price=1.1050,
                profit=10.0,
            ),
        ]

        result = pair_deals(deals)

        assert result.pairing_ok is False
        assert result.ambiguous_deal_count == 1
        # The negative-volume 'out' deal never consumes the open 'in' leg.
        assert result.trades == ()

    def test_zero_and_dust_volume_entry_is_still_dropped_as_before(self) -> None:
        """Regression guard: the ACCEPTED zero/dust-volume entry case
        (0 <= remaining_volume <= tolerance) must still be silently
        dropped exactly as before this fix -- only NEGATIVE remainders
        are now excluded from the dust-drop."""
        deals = [
            _deal(
                seq=0,
                time_utc="2026-01-01T00:00:00",
                type="buy",
                direction="in",
                volume=0.0,
                price=1.1000,
            ),
            _deal(
                seq=1,
                time_utc="2026-01-02T00:00:00",
                type="buy",
                direction="in",
                volume=1.0,
                price=1.1010,
            ),
            _deal(
                seq=2,
                time_utc="2026-01-03T00:00:00",
                type="sell",
                direction="out",
                volume=1.0,
                price=1.1050,
                profit=40.0,
            ),
        ]

        result = pair_deals(deals)

        assert result.pairing_ok is True
        assert result.ambiguous_deal_count == 0
        assert len(result.trades) == 1


class TestNegativeDurationFlaggedAmbiguous:
    """Judgment Day forensic R1 fix (change `phase-3-jd-r1-integrity`,
    task FIX-9): a matched slice whose exit time precedes its entry
    time (corrupt/out-of-order timestamps) must never emit a
    nonsensical negative-duration `Trade` -- it is flagged ambiguous
    instead, honoring the module's "never guess / flag degraded"
    contract."""

    def test_exit_before_entry_sets_pairing_ok_false_and_emits_no_trade(self) -> None:
        deals = [
            _deal(
                seq=0,
                time_utc="2026-01-05T00:00:00",
                type="buy",
                direction="in",
                volume=1.0,
                price=1.1000,
            ),
            _deal(
                seq=1,
                time_utc="2026-01-02T00:00:00",  # earlier than the entry above
                type="sell",
                direction="out",
                volume=1.0,
                price=1.1050,
                profit=50.0,
            ),
        ]

        result = pair_deals(deals)

        assert result.pairing_ok is False
        assert result.ambiguous_deal_count == 1
        assert result.trades == ()

    def test_one_out_deal_spanning_two_negative_legs_counts_one_ambiguous_deal(self) -> None:
        """Judgment Day forensic R2 fix: `ambiguous_deal_count` counts
        ambiguous DEALS, not matched legs. One closing deal FIFO-matched
        across TWO out-of-order entry legs is ONE ambiguous deal (was
        over-counted once per leg before the fix)."""
        deals = [
            _deal(
                seq=0,
                time_utc="2026-01-05T00:00:00",
                type="buy",
                direction="in",
                volume=1.0,
                price=1.1000,
            ),
            _deal(
                seq=1,
                time_utc="2026-01-06T00:00:00",
                type="buy",
                direction="in",
                volume=1.0,
                price=1.1005,
            ),
            _deal(
                seq=2,
                time_utc="2026-01-02T00:00:00",  # earlier than BOTH entries above
                type="sell",
                direction="out",
                volume=2.0,  # spans both 1.0 long legs
                price=1.1060,
                profit=120.0,
            ),
        ]

        result = pair_deals(deals)

        assert result.pairing_ok is False
        assert result.ambiguous_deal_count == 1  # one deal, not two legs
        assert result.trades == ()

    def test_negative_duration_leg_still_consumes_volume_no_infinite_loop(self) -> None:
        """The ambiguous negative-duration slice still consumes its
        matched volume so the loop makes progress -- a LATER, correctly
        -ordered close on the same symbol+side is unaffected."""
        deals = [
            _deal(
                seq=0,
                time_utc="2026-01-05T00:00:00",
                type="buy",
                direction="in",
                volume=1.0,
                price=1.1000,
            ),
            _deal(
                seq=1,
                time_utc="2026-01-02T00:00:00",  # earlier than seq0 -- ambiguous
                type="sell",
                direction="out",
                volume=0.4,
                price=1.1050,
                profit=20.0,
            ),
            _deal(
                seq=2,
                time_utc="2026-01-06T00:00:00",
                type="buy",
                direction="in",
                volume=1.0,
                price=1.1005,
            ),
            _deal(
                seq=3,
                time_utc="2026-01-07T00:00:00",
                type="sell",
                direction="out",
                volume=0.6,
                price=1.1060,
                profit=36.0,
            ),
        ]

        result = pair_deals(deals)

        assert result.pairing_ok is False
        assert result.ambiguous_deal_count == 1
        # seq3 (0.6) is fully satisfied: 0.6 remaining from seq0's leg
        # (after the ambiguous 0.4 slice consumed the rest) -- no trade
        # from the negative-duration slice, one clean trade from seq3.
        assert len(result.trades) == 1
        assert result.trades[0].volume == pytest.approx(0.6)
        assert result.trades[0].profit == pytest.approx(36.0)


class TestPositionIdAttributionUnderHedging:
    """Change `audit-queue-hardening`.

    `pairing.py` deferred same-side FIFO misattribution with a stated
    reversal condition: "fixing this requires a position id in the
    source data, which the current tester report does not provide". That
    is true of a BACKTEST report and was never true of the live audit
    path -- the history record carries `position_id`, and the adapter
    simply dropped it.

    The damage was silent: a wrong entry ticket, entry price and
    duration on every trade whose legs do not close in the order they
    opened, with `pairing_ok` still True -- the one ambiguity class this
    module does not flag. `avg_trade_duration_seconds` and
    `median_trade_duration_seconds` are legal gated metrics, so an
    operator gating on them got a wrong verdict with no BLOCKED signal.
    """

    def _two_longs_closed_out_of_order(self, *, with_position_id: bool):
        """Two longs opened on one symbol, the NEWER closed first --
        impossible to attribute correctly by FIFO alone, and the normal
        shape on a hedging account."""

        def _pid(value: int) -> int | None:
            return value if with_position_id else None

        return (
            _deal(
                seq=0, time_utc="2026-04-01T00:00:00", type="buy", direction="in",
                volume=1.0, price=1.1000, balance=10_000.0, position_id=_pid(101),
            ),
            _deal(
                seq=1, time_utc="2026-04-01T01:00:00", type="buy", direction="in",
                volume=1.0, price=1.1010, balance=10_000.0, position_id=_pid(102),
            ),
            # Closes the SECOND position (102), an hour after it opened.
            _deal(
                seq=2, time_utc="2026-04-01T02:00:00", type="sell", direction="out",
                volume=1.0, price=1.1020, profit=100.0, balance=10_100.0,
                position_id=_pid(102),
            ),
            # Closes the FIRST position (101), ten hours after it opened.
            _deal(
                seq=3, time_utc="2026-04-01T10:00:00", type="sell", direction="out",
                volume=1.0, price=1.1030, profit=300.0, balance=10_400.0,
                position_id=_pid(101),
            ),
        )

    def test_without_a_position_id_fifo_misattributes_silently(self) -> None:
        """The defect, pinned. FIFO pairs the first close with the OLDEST
        open leg, so both trades get the wrong entry price and duration
        -- and nothing flags it."""
        result = pair_deals(self._two_longs_closed_out_of_order(with_position_id=False))

        assert result.pairing_ok is True
        assert result.ambiguous_deal_count == 0
        by_exit = {trade.exit_deal_ticket: trade for trade in result.trades}
        first_close = by_exit[1002]
        # Attributed to the leg opened at 1.1000, which it did not close.
        assert first_close.entry_price == pytest.approx(1.1000)
        assert first_close.duration_seconds == pytest.approx(2 * 3600)

    def test_with_a_position_id_each_close_finds_its_own_leg(self) -> None:
        result = pair_deals(self._two_longs_closed_out_of_order(with_position_id=True))

        assert result.pairing_ok is True
        assert result.ambiguous_deal_count == 0
        by_exit = {trade.exit_deal_ticket: trade for trade in result.trades}

        # The 02:00 close belongs to the leg opened at 01:00 -- one hour,
        # entry 1.1010.
        first_close = by_exit[1002]
        assert first_close.entry_price == pytest.approx(1.1010)
        assert first_close.duration_seconds == pytest.approx(3600)

        # The 10:00 close belongs to the leg opened at 00:00 -- ten hours,
        # entry 1.1000.
        second_close = by_exit[1003]
        assert second_close.entry_price == pytest.approx(1.1000)
        assert second_close.duration_seconds == pytest.approx(10 * 3600)

    def test_conservation_still_holds_either_way(self) -> None:
        """Attribution changed; the totals must not. Profit, commission
        and swap are per-deal sums, so no pairing choice may move them."""
        without = pair_deals(self._two_longs_closed_out_of_order(with_position_id=False))
        with_ids = pair_deals(self._two_longs_closed_out_of_order(with_position_id=True))

        assert len(without.trades) == len(with_ids.trades) == 2
        assert sum(t.profit for t in without.trades) == pytest.approx(
            sum(t.profit for t in with_ids.trades)
        )
