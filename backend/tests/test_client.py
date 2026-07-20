"""Tests for the read-only MT5 client (PR2, Phase 2).

Uses `FakeMT5` (see `conftest.py`) so every test here runs without a
real, running MT5 terminal. Covers spec `mt5-readonly-client` scenarios:
read account/history, read market symbols/positions, and structural
absence of trade methods.

`TestFailClosedConnection` is the mandatory RED test (task 2.9): it was
written before `connection.py`'s fail-closed check existed and failed
(ImportError / AttributeError) at that point; it now passes against the
implementation in `connection.py` (task 2.10).
"""

from __future__ import annotations

import inspect
from datetime import UTC, datetime

import pytest

from rtb.mt5client import account, history, market, types
from rtb.mt5client.connection import (
    MT5Connection,
    TerminalConnectionConfig,
    TerminalNotInstalledError,
)
from tests.conftest import FakeMT5


def _connected(fake_mt5: FakeMT5, *, installed: bool = True) -> MT5Connection:
    cfg = TerminalConnectionConfig(path="C:/fake/terminal64.exe", installed=installed)
    conn = MT5Connection(api=fake_mt5, cfg=cfg)
    conn.connect()
    return conn


class TestFailClosedConnection:
    """Mandatory RED test: connecting MUST fail closed, never proceed,
    when the terminal is not installed or `initialize()` fails."""

    def test_connect_raises_when_terminal_not_installed(self, fake_mt5: FakeMT5) -> None:
        cfg = TerminalConnectionConfig(path="C:/does/not/exist/terminal64.exe", installed=False)
        conn = MT5Connection(api=fake_mt5, cfg=cfg)

        with pytest.raises(TerminalNotInstalledError):
            conn.connect()

        assert conn.is_connected is False
        assert fake_mt5.initialize_calls == []  # never even attempted initialize()

    def test_connect_raises_when_initialize_returns_false(self, fake_mt5: FakeMT5) -> None:
        fake_mt5.initialize_result = False
        cfg = TerminalConnectionConfig(path="C:/installed/terminal64.exe", installed=True)
        conn = MT5Connection(api=fake_mt5, cfg=cfg)

        with pytest.raises(TerminalNotInstalledError):
            conn.connect()

        assert conn.is_connected is False

    def test_connect_succeeds_when_installed_and_initialize_ok(self, fake_mt5: FakeMT5) -> None:
        conn = _connected(fake_mt5)
        assert conn.is_connected is True


class TestReadAccountAndHistory:
    """Spec scenario: Read account and history."""

    def test_get_account_info_returns_data_without_write_side_effect(
        self, fake_mt5: FakeMT5
    ) -> None:
        conn = _connected(fake_mt5)
        info = account.get_account_info(conn)
        assert info.login == 12345
        assert info.balance == 10_000.0
        assert info.trade_mode == 0
        assert fake_mt5.shutdown_called is False

    def test_get_deals_returns_history_for_date_range(self, fake_mt5: FakeMT5) -> None:
        conn = _connected(fake_mt5)
        date_from = datetime(2024, 1, 1, tzinfo=UTC)
        date_to = datetime(2024, 12, 31, tzinfo=UTC)
        deals = history.get_deals(conn, date_from, date_to)
        assert len(deals) == 1
        assert deals[0].symbol == "EURUSD"

    def test_get_deals_returns_widened_provenance_fields(self, fake_mt5: FakeMT5) -> None:
        """Spec `mt5-readonly-client`, scenario "get_deals() returns the
        widened fields": `entry`, `commission`, `swap`, `fee`, and
        `position_id` are present alongside the existing fields, sourced
        from the SAME `history_deals_get()` call."""
        conn = _connected(fake_mt5)
        date_from = datetime(2024, 1, 1, tzinfo=UTC)
        date_to = datetime(2024, 12, 31, tzinfo=UTC)

        deals = history.get_deals(conn, date_from, date_to)

        assert len(deals) == 1
        deal = deals[0]
        assert deal.entry == 0
        assert deal.commission == -0.5
        assert deal.swap == -0.1
        assert deal.fee == 0.0
        assert deal.position_id == 1
        # existing fields continue to work unchanged
        assert deal.ticket == 1
        assert deal.symbol == "EURUSD"
        # exactly one history_deals_get() call for this invocation
        assert len(fake_mt5.history_deals_get_calls) == 1

    def test_get_orders_history_returns_history_for_date_range(self, fake_mt5: FakeMT5) -> None:
        conn = _connected(fake_mt5)
        date_from = datetime(2024, 1, 1, tzinfo=UTC)
        date_to = datetime(2024, 12, 31, tzinfo=UTC)
        orders = history.get_orders_history(conn, date_from, date_to)
        assert len(orders) == 1
        assert orders[0].ticket == 2


class TestReadMarketAndPositions:
    """Spec scenario: Read market symbols and open positions."""

    def test_list_symbols_returns_current_snapshot(self, fake_mt5: FakeMT5) -> None:
        conn = _connected(fake_mt5)
        symbols = market.list_symbols(conn)
        assert "EURUSD" in symbols
        assert "GBPUSD" in symbols

    def test_get_symbol_tick_returns_current_snapshot(self, fake_mt5: FakeMT5) -> None:
        conn = _connected(fake_mt5)
        tick = market.get_symbol_tick(conn, "EURUSD")
        assert tick is not None
        assert tick.symbol == "EURUSD"

    def test_list_open_positions_returns_current_snapshot(self, fake_mt5: FakeMT5) -> None:
        conn = _connected(fake_mt5)
        positions = market.list_open_positions(conn)
        assert len(positions) == 1
        assert positions[0].symbol == "EURUSD"

    def test_list_open_orders_returns_current_snapshot(self, fake_mt5: FakeMT5) -> None:
        conn = _connected(fake_mt5)
        orders = market.list_open_orders(conn)
        assert len(orders) == 1


class TestNoWriteTradeMethodsExist:
    """Spec scenario: Trade method absent — not merely disabled."""

    def test_mt5client_modules_define_no_trade_symbols(self) -> None:
        forbidden_substrings = ("order_send", "order_check", "order_calc", "trade_send")
        forbidden_exact = {"Buy", "Sell"}

        modules = [
            account,
            history,
            market,
            types,
        ]
        import rtb.mt5client.connection as connection_module

        modules.append(connection_module)

        for module in modules:
            names = [name for name, _ in inspect.getmembers(module) if not name.startswith("_")]
            for name in names:
                msg = f"{module.__name__}.{name} looks like a trade method"
                assert name not in forbidden_exact, msg
                for bad in forbidden_substrings:
                    assert bad not in name.lower(), msg

    def test_mt5connection_has_no_trade_method(self, fake_mt5: FakeMT5) -> None:
        conn = _connected(fake_mt5)
        forbidden = {
            "order_send",
            "order_check",
            "order_calc_margin",
            "order_calc_profit",
            "buy",
            "sell",
            "close_position",
            "modify_position",
            "cancel_order",
            "place_order",
        }
        public_methods = {name.lower() for name in dir(conn) if not name.startswith("_")}
        assert forbidden.isdisjoint(public_methods)
