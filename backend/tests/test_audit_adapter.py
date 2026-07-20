"""Tests for `rtb.audit.adapter` (change `phase-7-audit-tooling`, PR1).

Covers spec `live-deal-adaptation` scenarios: full sequence adapts
without loss, deterministic double-run reconstruction, fail-closed on
every unmet precondition, and no new MT5 API surface.

`Deal` (the existing `rtb.storage.repositories.Deal` dataclass, per
design decision "Module layout") has no `fee` or `position_id` column
-- `fee` is folded into `commission` (design decision, module
docstring), and `position_id` is not surfaced as a separate field on
the adapted output; this test suite verifies exactly what the actual
`Deal` shape preserves, not the spec's implementation-agnostic prose
listing verbatim.
"""

from __future__ import annotations

import inspect
from pathlib import Path

import pytest

from rtb.audit import adapter
from rtb.audit.adapter import adapt_live_deals
from rtb.audit.errors import BalanceReconstructionError
from rtb.mt5client.types import DealRecord

_BALANCE = 2
_BUY = 0
_SELL = 1
_IN = 0
_OUT = 1


def _deal(
    *,
    ticket: int,
    time: float,
    type: int,  # noqa: A002 - mirrors MT5's own field name
    entry: int = 0,
    profit: float,
    commission: float = 0.0,
    swap: float = 0.0,
    fee: float = 0.0,
    symbol: str = "EURUSD",
    volume: float = 0.1,
    price: float = 1.1,
    order: int = 0,
    position_id: int = 0,
) -> DealRecord:
    return DealRecord(
        ticket=ticket,
        order=order,
        time=time,
        symbol=symbol,
        type=type,
        volume=volume,
        price=price,
        profit=profit,
        entry=entry,
        commission=commission,
        swap=swap,
        fee=fee,
        position_id=position_id,
    )


def _sound_history() -> list[DealRecord]:
    """Anchor deposit + one closed round-trip trade. Reconstructs to a
    final balance of 1048.9 (1000 + 0 - 0.5 + 50 - 0.5 - 0.1)."""
    return [
        _deal(ticket=1, time=1_000.0, type=_BALANCE, entry=_IN, profit=1_000.0, position_id=0),
        _deal(
            ticket=2,
            time=1_001.0,
            type=_BUY,
            entry=_IN,
            profit=0.0,
            commission=-0.5,
            position_id=10,
        ),
        _deal(
            ticket=3,
            time=1_002.0,
            type=_SELL,
            entry=_OUT,
            profit=50.0,
            commission=-0.5,
            swap=-0.1,
            position_id=10,
        ),
    ]


class TestFullSequenceAdapts:
    """Spec scenario: Full sequence adapts without loss."""

    def test_one_deal_shaped_record_per_input_deal(self) -> None:
        records = _sound_history()

        adapted = adapt_live_deals(records, terminal_balance=1_048.9)

        assert len(adapted) == len(records)
        assert [d.deal_ticket for d in adapted] == [1, 2, 3]
        assert [d.symbol for d in adapted] == ["EURUSD", "EURUSD", "EURUSD"]
        assert [d.volume for d in adapted] == [0.1, 0.1, 0.1]
        assert [d.price for d in adapted] == [1.1, 1.1, 1.1]
        assert [d.profit for d in adapted] == [1_000.0, 0.0, 50.0]
        # fee folded into commission (design decision) -- both deals here
        # have fee=0.0, so commission is unchanged.
        assert [d.commission for d in adapted] == [0.0, -0.5, -0.5]
        assert [d.swap for d in adapted] == [0.0, 0.0, -0.1]
        assert adapted[0].type == "balance"
        assert adapted[1].type == "buy"
        assert adapted[1].direction == "in"
        assert adapted[2].type == "sell"
        assert adapted[2].direction == "out"


class TestDeterministicReconstruction:
    """Spec scenarios: balance accumulates deterministically; balance-
    type deals are included in accumulation."""

    def test_double_run_byte_identical_balances(self) -> None:
        records = _sound_history()

        first = adapt_live_deals(records, terminal_balance=1_048.9)
        second = adapt_live_deals(records, terminal_balance=1_048.9)

        assert [d.balance for d in first] == [d.balance for d in second]
        assert [d.balance for d in first] == [1_000.0, 999.5, 1_048.9]

    def test_balance_deal_between_two_trade_deals_folds_before_next(self) -> None:
        records = [
            _deal(ticket=1, time=1_000.0, type=_BALANCE, entry=_IN, profit=1_000.0),
            _deal(
                ticket=2,
                time=1_001.0,
                type=_BUY,
                entry=_IN,
                profit=0.0,
                commission=-1.0,
                position_id=10,
            ),
            _deal(
                ticket=3,
                time=1_002.0,
                type=_SELL,
                entry=_OUT,
                profit=20.0,
                commission=-1.0,
                position_id=10,
            ),
            # a mid-history withdrawal -- must be folded in before the
            # next trade deal's own running balance is computed
            _deal(ticket=4, time=1_003.0, type=_BALANCE, entry=_IN, profit=-500.0),
            _deal(
                ticket=5,
                time=1_004.0,
                type=_BUY,
                entry=_IN,
                profit=0.0,
                commission=-1.0,
                position_id=20,
            ),
            _deal(
                ticket=6,
                time=1_005.0,
                type=_SELL,
                entry=_OUT,
                profit=10.0,
                commission=-1.0,
                position_id=20,
            ),
        ]
        # running: 1000 -> 999 -> 1018 -> 518 -> 517 -> 526
        adapted = adapt_live_deals(records, terminal_balance=526.0)

        assert [d.balance for d in adapted] == [1_000.0, 999.0, 1_018.0, 518.0, 517.0, 526.0]


class TestPreconditionsFailClosed:
    """Spec scenario: Non-anchored window rejected / Malformed deal
    rejected -- one case per precondition."""

    def test_empty_history_rejected(self) -> None:
        with pytest.raises(BalanceReconstructionError):
            adapt_live_deals([], terminal_balance=0.0)

    def test_missing_anchor_rejected(self) -> None:
        records = [
            _deal(ticket=1, time=1_000.0, type=_BUY, entry=_IN, profit=0.0, position_id=10),
            _deal(ticket=2, time=1_001.0, type=_SELL, entry=_OUT, profit=5.0, position_id=10),
        ]
        with pytest.raises(BalanceReconstructionError):
            adapt_live_deals(records, terminal_balance=5.0)

    def test_anchor_with_non_positive_profit_rejected(self) -> None:
        """First ordered deal is balance-typed but not a deposit
        (profit <= 0) -- still refused as an unverified anchor."""
        records = [
            _deal(ticket=1, time=1_000.0, type=_BALANCE, entry=_IN, profit=-10.0),
        ]
        with pytest.raises(BalanceReconstructionError):
            adapt_live_deals(records, terminal_balance=-10.0)

    def test_duplicate_ticket_rejected(self) -> None:
        records = [
            _deal(ticket=1, time=1_000.0, type=_BALANCE, entry=_IN, profit=1_000.0),
            _deal(ticket=1, time=1_001.0, type=_BUY, entry=_IN, profit=0.0, position_id=10),
        ]
        with pytest.raises(BalanceReconstructionError):
            adapt_live_deals(records, terminal_balance=1_000.0)

    @pytest.mark.parametrize("unmapped_type", [3, 4, 5])  # credit, charge, correction
    def test_unmapped_type_code_rejected(self, unmapped_type: int) -> None:
        records = [
            _deal(ticket=1, time=1_000.0, type=_BALANCE, entry=_IN, profit=1_000.0),
            _deal(ticket=2, time=1_001.0, type=unmapped_type, entry=_IN, profit=0.0),
        ]
        with pytest.raises(BalanceReconstructionError):
            adapt_live_deals(records, terminal_balance=1_000.0)

    @pytest.mark.parametrize("unmapped_entry", [2, 3])  # INOUT, OUT_BY
    def test_unmapped_entry_code_rejected(self, unmapped_entry: int) -> None:
        records = [
            _deal(ticket=1, time=1_000.0, type=_BALANCE, entry=_IN, profit=1_000.0),
            _deal(
                ticket=2,
                time=1_001.0,
                type=_BUY,
                entry=unmapped_entry,
                profit=0.0,
                position_id=10,
            ),
        ]
        with pytest.raises(BalanceReconstructionError):
            adapt_live_deals(records, terminal_balance=1_000.0)

    def test_terminal_cross_check_outside_tolerance_rejected(self) -> None:
        records = _sound_history()
        with pytest.raises(BalanceReconstructionError):
            adapt_live_deals(records, terminal_balance=1_048.9 + 10.0)

    def test_no_partial_output_on_failure(self) -> None:
        """A failure partway through the ordered history raises before
        any adapted list is returned -- the caller never sees a
        partial result."""
        records = [
            _deal(ticket=1, time=1_000.0, type=_BALANCE, entry=_IN, profit=1_000.0),
            _deal(
                ticket=2,
                time=1_001.0,
                type=_BUY,
                entry=_IN,
                profit=0.0,
                commission=-0.5,
                position_id=10,
            ),
            # an unmapped code deep in the sequence
            _deal(ticket=3, time=1_002.0, type=99, entry=_IN, profit=0.0),
        ]
        try:
            adapt_live_deals(records, terminal_balance=999.5)
        except BalanceReconstructionError as exc:
            assert exc is not None
        else:
            pytest.fail("expected BalanceReconstructionError, got a return value instead")


class TestNoNewApiSurface:
    """Spec scenario: No live API access from the adapter -- the
    adapter module contains zero MT5 API calls; only `mt5client` touches
    the API."""

    def test_adapter_module_defines_no_mt5_connection_symbol(self) -> None:
        names = [name for name, _ in inspect.getmembers(adapter) if not name.startswith("_")]
        assert "MT5Connection" not in names
        assert "connection" not in [n.lower() for n in names]

    def test_adapter_source_contains_no_mt5_api_call(self) -> None:
        source_path = Path(inspect.getfile(adapter))
        text = source_path.read_text(encoding="utf-8")
        for forbidden in ("history_deals_get", "account_info(", ".api."):
            assert forbidden not in text, f"{forbidden!r} found in adapter.py source"
