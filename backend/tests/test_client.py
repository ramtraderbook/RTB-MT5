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


class TestReadErrorVsEmptyDistinction:
    """A2 regression: MT5 read functions return `None` on error but an
    empty tuple when there are genuinely no records. Conflating the two
    (`if not raw: return []`) would silently report an IPC/connection
    error as "zero records" — dangerous in an audit tool. `None` must
    raise the module's `*UnavailableError`; an empty tuple must return
    `[]`. Mirrors `account.AccountInfoUnavailableError`."""

    _DATE_FROM = datetime(2024, 1, 1, tzinfo=UTC)
    _DATE_TO = datetime(2024, 12, 31, tzinfo=UTC)

    def test_get_deals_raises_on_none(self, fake_mt5: FakeMT5) -> None:
        fake_mt5.history_deals_get = lambda *a, **k: None
        conn = _connected(fake_mt5)
        with pytest.raises(history.HistoryUnavailableError):
            history.get_deals(conn, self._DATE_FROM, self._DATE_TO)

    def test_get_deals_returns_empty_on_empty_tuple(self, fake_mt5: FakeMT5) -> None:
        fake_mt5.history_deals_get = lambda *a, **k: ()
        conn = _connected(fake_mt5)
        assert history.get_deals(conn, self._DATE_FROM, self._DATE_TO) == []

    def test_get_orders_history_raises_on_none(self, fake_mt5: FakeMT5) -> None:
        fake_mt5.history_orders_get = lambda *a, **k: None
        conn = _connected(fake_mt5)
        with pytest.raises(history.HistoryUnavailableError):
            history.get_orders_history(conn, self._DATE_FROM, self._DATE_TO)

    def test_get_orders_history_returns_empty_on_empty_tuple(self, fake_mt5: FakeMT5) -> None:
        fake_mt5.history_orders_get = lambda *a, **k: ()
        conn = _connected(fake_mt5)
        assert history.get_orders_history(conn, self._DATE_FROM, self._DATE_TO) == []

    def test_list_symbols_raises_on_none(self, fake_mt5: FakeMT5) -> None:
        fake_mt5.symbols_get = lambda *a, **k: None
        conn = _connected(fake_mt5)
        with pytest.raises(market.MarketDataUnavailableError):
            market.list_symbols(conn)

    def test_list_symbols_returns_empty_on_empty_tuple(self, fake_mt5: FakeMT5) -> None:
        fake_mt5.symbols_get = lambda *a, **k: ()
        conn = _connected(fake_mt5)
        assert market.list_symbols(conn) == []

    def test_list_open_positions_raises_on_none(self, fake_mt5: FakeMT5) -> None:
        fake_mt5.positions_get = lambda *a, **k: None
        conn = _connected(fake_mt5)
        with pytest.raises(market.MarketDataUnavailableError):
            market.list_open_positions(conn)

    def test_list_open_positions_returns_empty_on_empty_tuple(self, fake_mt5: FakeMT5) -> None:
        fake_mt5.positions_get = lambda *a, **k: ()
        conn = _connected(fake_mt5)
        assert market.list_open_positions(conn) == []

    def test_list_open_orders_raises_on_none(self, fake_mt5: FakeMT5) -> None:
        fake_mt5.orders_get = lambda *a, **k: None
        conn = _connected(fake_mt5)
        with pytest.raises(market.MarketDataUnavailableError):
            market.list_open_orders(conn)

    def test_list_open_orders_returns_empty_on_empty_tuple(self, fake_mt5: FakeMT5) -> None:
        fake_mt5.orders_get = lambda *a, **k: ()
        conn = _connected(fake_mt5)
        assert market.list_open_orders(conn) == []

    def test_get_rates_raises_on_none(self, fake_mt5: FakeMT5) -> None:
        fake_mt5.copy_rates_from_pos = lambda *a, **k: None
        conn = _connected(fake_mt5)
        with pytest.raises(market.MarketDataUnavailableError):
            market.get_rates(conn, "EURUSD", 1, 0, 10)

    def test_get_rates_returns_empty_on_empty_tuple(self, fake_mt5: FakeMT5) -> None:
        fake_mt5.copy_rates_from_pos = lambda *a, **k: ()
        conn = _connected(fake_mt5)
        assert market.get_rates(conn, "EURUSD", 1, 0, 10) == []

    def test_get_symbol_info_none_is_not_an_error(self, fake_mt5: FakeMT5) -> None:
        """`get_symbol_info` keeps `None` = "symbol not found" semantics —
        NOT an error — so it must NOT raise `MarketDataUnavailableError`."""
        conn = _connected(fake_mt5)
        assert market.get_symbol_info(conn, "NONEXISTENT") is None


class TestGetRatesRowMapping:
    """R2-4 regression: `copy_rates_from_pos()` returns a numpy structured
    ndarray whose rows are `numpy.void` — string-indexable but NOT
    attribute-accessible (`bar.time` raises `AttributeError`). The old
    `bar["x"] if isinstance(bar, dict) else bar.x` mapping failed on this
    real shape. `get_rates` must map numpy.void rows, dict rows, AND plain
    attribute objects."""

    def test_maps_numpy_structured_array_rows(self, fake_mt5: FakeMT5) -> None:
        import numpy as np

        dtype = [
            ("time", "<i8"),
            ("open", "<f8"),
            ("high", "<f8"),
            ("low", "<f8"),
            ("close", "<f8"),
            ("tick_volume", "<i8"),
        ]
        arr = np.array(
            [
                (1_700_000_000, 1.1000, 1.1050, 1.0980, 1.1020, 100),
                (1_700_000_060, 1.1020, 1.1075, 1.1010, 1.1060, 150),
            ],
            dtype=dtype,
        )
        # sanity: a row really is a numpy.void with no attribute access
        assert isinstance(arr[0], np.void)
        with pytest.raises(AttributeError):
            _ = arr[0].time

        fake_mt5.copy_rates_from_pos = lambda *a, **k: arr
        conn = _connected(fake_mt5)

        rates = market.get_rates(conn, "EURUSD", 1, 0, 2)

        assert len(rates) == 2
        assert int(rates[0].time) == 1_700_000_000
        assert float(rates[0].open) == 1.1000
        assert float(rates[0].high) == 1.1050
        assert float(rates[0].low) == 1.0980
        assert float(rates[0].close) == 1.1020
        assert int(rates[0].tick_volume) == 100
        assert int(rates[1].time) == 1_700_000_060

        # Bugfix (`jd-fix-round-5`, FIX-5, trivial nit): `RateBar` is a
        # frozen dataclass -- it does NOT coerce -- so mapping a REAL
        # numpy structured array's rows without an explicit cast leaves
        # numpy scalar types (`np.int64`/`np.float64`) riding inside a
        # dataclass declared `float`/`int`. `np.float64` happens to
        # subclass the builtin `float` (so a bare `isinstance(x, float)`
        # would NOT catch this), so `type(x) is float`/`type(x) is int`
        # (exact type identity, not subclass-tolerant `isinstance`) is
        # the assertion that actually proves native coercion happened.
        for rate in rates:
            assert type(rate.time) is float, type(rate.time)
            assert type(rate.open) is float, type(rate.open)
            assert type(rate.high) is float, type(rate.high)
            assert type(rate.low) is float, type(rate.low)
            assert type(rate.close) is float, type(rate.close)
            assert type(rate.tick_volume) is int, type(rate.tick_volume)

    def test_maps_plain_attribute_object_rows(self, fake_mt5: FakeMT5) -> None:
        """The attribute-access fallback still works for a namedtuple-ish
        row object (no index access)."""
        from types import SimpleNamespace

        row = SimpleNamespace(
            time=1_700_000_000, open=1.1, high=1.2, low=1.0, close=1.15, tick_volume=100
        )
        fake_mt5.copy_rates_from_pos = lambda *a, **k: [row]
        conn = _connected(fake_mt5)

        rates = market.get_rates(conn, "EURUSD", 1, 0, 1)

        assert len(rates) == 1
        assert rates[0].time == 1_700_000_000
        assert rates[0].close == 1.15


class TestBarFieldSurfacesOriginalExceptionOnDoubleFailure:
    """Bugfix (`jd-fix-round-5`, FIX-4, trivial nit; simplified
    `jd-fix-round-6`, R2-4): when a rate row matches NEITHER the
    index-access shape (dict/`numpy.void`) NOR the attribute-access
    shape (namedtuple-ish/plain object) -- e.g. `bar` is `None`, or a
    `numpy.void` row missing the requested structured field -- the
    original, more-diagnostic index-access exception used to be
    silently replaced by the fallback's bare `AttributeError`.
    `_bar_field()` now re-raises the ORIGINAL exception OBJECT itself
    (not a reconstructed one), chained with the attribute failure as
    its cause -- bulletproof regardless of the caught exception type's
    constructor shape (R2-4: the prior `type(index_exc)(msg)`
    reconstruction could itself raise `TypeError` for a non-single-
    message exception constructor), and the real original message
    survives verbatim."""

    def test_broken_row_object_raises_the_original_index_error_chained(self) -> None:
        from rtb.mt5client.market import _bar_field

        with pytest.raises(TypeError) as exc_info:
            _bar_field(None, "time")

        # The re-raised exception IS the original `None[name]` index-
        # access `TypeError` object -- its own message is whatever that
        # access itself produced, unmodified.
        assert "subscriptable" in str(exc_info.value)
        assert exc_info.value.__cause__ is not None
        assert isinstance(exc_info.value.__cause__, AttributeError)
        # The field name is still visible via the CHAINED attribute-
        # access cause's own message, even though the re-raised
        # index-access exception's own text does not itself mention it.
        assert "time" in str(exc_info.value.__cause__)

    def test_numpy_void_missing_field_raises_the_original_value_error_chained(self) -> None:
        """A `numpy.void` row genuinely missing the requested structured
        field raises `ValueError` on index access (`no field of name
        ...`) -- `_bar_field()` must re-raise THAT ORIGINAL `ValueError`
        object, verbatim, chained with the `numpy.void` attribute-access
        `AttributeError` as its cause. Proves `ValueError` staying in
        the caught set is not just dead code."""
        import numpy as np

        from rtb.mt5client.market import _bar_field

        dtype = [("time", "<i8"), ("open", "<f8")]
        row = np.array([(1, 1.0)], dtype=dtype)[0]

        with pytest.raises(ValueError) as exc_info:
            _bar_field(row, "close")

        assert "close" in str(exc_info.value)
        assert exc_info.value.__cause__ is not None
        assert isinstance(exc_info.value.__cause__, AttributeError)

    def test_get_rates_propagates_the_diagnostic_error_for_a_broken_row(
        self, fake_mt5: FakeMT5
    ) -> None:
        fake_mt5.copy_rates_from_pos = lambda *a, **k: [None]
        conn = _connected(fake_mt5)

        with pytest.raises(TypeError, match="subscriptable"):
            market.get_rates(conn, "EURUSD", 1, 0, 1)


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
