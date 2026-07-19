"""Tests for the runtime read-only MT5 API allowlist proxy.

PR4.5 safety hardening slice — remediates a finding from an adversarial
risk review (`rtb-mt5/safety-readonly-runtime-enforcement`): the
`MT5API` Protocol only excludes trade/order-mutation symbols at
STATIC-typecheck time. `MT5Connection.api` used to return the RAW
injected object, so `conn.api.order_send(...)` would execute a live
trade at runtime even though the Protocol never declares `order_send`.

These tests prove the fix: `ReadOnlyMT5Proxy` makes every non-
allowlisted attribute — including every trade/order-mutation method —
genuinely UNREACHABLE (`AttributeError`), not merely untyped, while
every read method the real client uses keeps working through the
proxy. Dependency injection stays intact: the fake double below
deliberately DOES define trade methods (unlike the production `FakeMT5`
fixture, which mirrors the client's own structural absence), proving
the block happens at the proxy layer, not because the injected object
lacks the methods.
"""

from __future__ import annotations

from typing import Any

import pytest

from rtb.mt5client.connection import MT5Connection, ReadOnlyMT5Proxy, TerminalConnectionConfig
from tests.conftest import FakeMT5


class _PermissiveFakeMT5WithTradeMethods(FakeMT5):
    """A deliberately PERMISSIVE test double that HAS trade/order-
    mutation methods, unlike the production `FakeMT5` fixture.

    This is the genuine adversarial case for this test module: the
    injected object CAN place trades, so only the proxy — not the
    injected object's own limited surface — can be responsible for
    blocking them.
    """

    def __init__(self) -> None:
        super().__init__()
        self.order_send_calls: list[tuple[Any, ...]] = []
        self.order_check_calls: list[tuple[Any, ...]] = []
        self.buy_calls: list[tuple[Any, ...]] = []
        self.sell_calls: list[tuple[Any, ...]] = []
        self.positions_modify_calls: list[tuple[Any, ...]] = []

    def order_send(self, *args: Any, **kwargs: Any) -> dict[str, Any]:
        self.order_send_calls.append((args, kwargs))
        return {"retcode": 10009}  # TRADE_RETCODE_DONE-shaped fake result

    def order_check(self, *args: Any, **kwargs: Any) -> dict[str, Any]:
        self.order_check_calls.append((args, kwargs))
        return {"retcode": 0}

    def Buy(self, *args: Any, **kwargs: Any) -> dict[str, Any]:
        self.buy_calls.append((args, kwargs))
        return {"retcode": 10009}

    def Sell(self, *args: Any, **kwargs: Any) -> dict[str, Any]:
        self.sell_calls.append((args, kwargs))
        return {"retcode": 10009}

    def positions_modify(self, *args: Any, **kwargs: Any) -> bool:
        self.positions_modify_calls.append((args, kwargs))
        return True


def _connected_with_trade_capable_fake() -> (
    tuple[MT5Connection, _PermissiveFakeMT5WithTradeMethods]
):
    fake = _PermissiveFakeMT5WithTradeMethods()
    cfg = TerminalConnectionConfig(path="C:/fake/terminal64.exe", installed=True)
    conn = MT5Connection(api=fake, cfg=cfg)
    conn.connect()
    return conn, fake


class TestReadOnlyProxyBlocksTradeMethods:
    """A read-only connection proxy BLOCKS order_send/Buy/Sell/
    positions_modify at runtime with `AttributeError`, even though the
    injected fake genuinely defines them — proving the trade method is
    ABSENT from the reachable object graph, not merely untyped."""

    def test_order_send_is_unreachable_through_conn_api(self) -> None:
        conn, fake = _connected_with_trade_capable_fake()

        with pytest.raises(AttributeError):
            conn.api.order_send(symbol="EURUSD", volume=1.0)

        assert fake.order_send_calls == []  # never actually invoked

    def test_order_check_is_unreachable_through_conn_api(self) -> None:
        conn, fake = _connected_with_trade_capable_fake()

        with pytest.raises(AttributeError):
            conn.api.order_check(symbol="EURUSD", volume=1.0)

        assert fake.order_check_calls == []

    def test_buy_is_unreachable_through_conn_api(self) -> None:
        conn, fake = _connected_with_trade_capable_fake()

        with pytest.raises(AttributeError):
            conn.api.Buy(symbol="EURUSD", volume=1.0)

        assert fake.buy_calls == []

    def test_sell_is_unreachable_through_conn_api(self) -> None:
        conn, fake = _connected_with_trade_capable_fake()

        with pytest.raises(AttributeError):
            conn.api.Sell(symbol="EURUSD", volume=1.0)

        assert fake.sell_calls == []

    def test_positions_modify_is_unreachable_through_conn_api(self) -> None:
        conn, fake = _connected_with_trade_capable_fake()

        with pytest.raises(AttributeError):
            conn.api.positions_modify(ticket=1)

        assert fake.positions_modify_calls == []

    def test_generic_getattr_passthrough_style_access_is_also_blocked(self) -> None:
        """Even a `getattr(conn.api, name)`-style generic passthrough —
        the exact future MCP-layer risk the review flagged, where `name`
        is resolved dynamically rather than known statically — cannot
        reach a trade method through the proxy."""
        conn, _fake = _connected_with_trade_capable_fake()
        dynamically_resolved_tool_name = "order_send"

        with pytest.raises(AttributeError):
            getattr(conn.api, dynamically_resolved_tool_name)


class TestReadOnlyProxyPassesThroughReadMethods:
    """The allowlisted read methods the real client uses keep working
    through the proxy — dependency injection stays intact for the
    legitimate read surface."""

    def test_account_info_passes_through(self) -> None:
        conn, _fake = _connected_with_trade_capable_fake()
        assert conn.api.account_info() is not None

    def test_history_deals_get_passes_through(self) -> None:
        conn, _fake = _connected_with_trade_capable_fake()
        assert conn.api.history_deals_get(None, None) is not None

    def test_symbol_info_passes_through(self) -> None:
        conn, _fake = _connected_with_trade_capable_fake()
        assert conn.api.symbol_info("EURUSD") is not None

    def test_positions_get_passes_through(self) -> None:
        conn, _fake = _connected_with_trade_capable_fake()
        assert conn.api.positions_get() is not None

    def test_symbols_get_and_orders_get_pass_through(self) -> None:
        conn, _fake = _connected_with_trade_capable_fake()
        assert conn.api.symbols_get() != []
        assert conn.api.orders_get() != []


class TestReadOnlyProxyWrappedSlotIsNotAccidentallyReachable:
    """Phase 1 final integration risk review, item 1
    (`rtb-mt5/phase2-tester-safety-constraint`): before this hardening,
    `ReadOnlyMT5Proxy` stored the injected object in a public-ish
    `_wrapped` slot. `__slots__` attribute access bypasses
    `__getattr__` entirely, so `conn.api._wrapped` returned the RAW
    injected object directly — a trivial ACCIDENTAL-access path straight
    to every trade method, with no allowlist check in the loop at all.

    The slot is now name-mangled (`__wrapped` -> `_ReadOnlyMT5Proxy__wrapped`
    inside the class), so the un-mangled `_wrapped` name is no longer a
    slot: `__getattr__` fires for it like any other unknown name and
    raises `AttributeError`, exactly like a genuine trade method name
    would.

    This is a discipline barrier against ACCIDENTAL access, not a hard
    security boundary — a determined in-process caller can still reach
    the mangled attribute directly (`conn.api._ReadOnlyMT5Proxy__wrapped`);
    trusted in-process code is explicitly out of this boundary's threat
    model (see the class docstring)."""

    def test_wrapped_attribute_name_raises_attribute_error(self) -> None:
        conn, fake = _connected_with_trade_capable_fake()

        with pytest.raises(AttributeError):
            conn.api._wrapped  # noqa: B018 - accessed for its side effect (raise)

        # And it genuinely never returned the raw fake either.
        assert fake.order_send_calls == []

    def test_wrapped_attribute_is_not_the_raw_injected_object(self) -> None:
        """Even if some future refactor made `_wrapped` resolve to
        something, it must never be the raw injected object itself —
        that would silently reopen the trade-method access path this
        test module exists to close."""
        conn, fake = _connected_with_trade_capable_fake()

        try:
            raw = conn.api._wrapped
        except AttributeError:
            raw = None

        assert raw is not fake


class TestReadOnlyProxyWrapsWhateverIsInjected:
    """Dependency injection stays intact: the proxy wraps whatever `api`
    object is passed to it — it does not hardcode a production-only
    object, and it forwards allowlisted calls to that exact instance."""

    def test_proxy_forwards_allowlisted_calls_to_the_injected_instance(self) -> None:
        fake = _PermissiveFakeMT5WithTradeMethods()
        proxy = ReadOnlyMT5Proxy(fake)

        # Sanity: the fake genuinely HAS the trade method...
        assert hasattr(fake, "order_send")
        # ...but the proxy still blocks it structurally...
        with pytest.raises(AttributeError):
            proxy.order_send()
        # ...while forwarding an allowlisted read call to the SAME
        # underlying injected instance.
        assert proxy.account_info() is fake.account_info()

    def test_proxy_blocks_a_trade_method_even_on_the_production_fake_mt5_fixture(
        self, fake_mt5: FakeMT5
    ) -> None:
        """Even against the production `FakeMT5` fixture — which already
        has no trade methods, mirroring the real client's structural
        absence — accessing a trade-shaped name through the proxy still
        raises `AttributeError` (it is simply not on the allowlist, the
        proxy's block does not depend on the wrapped object's shape)."""
        proxy = ReadOnlyMT5Proxy(fake_mt5)

        with pytest.raises(AttributeError):
            proxy.order_send()
