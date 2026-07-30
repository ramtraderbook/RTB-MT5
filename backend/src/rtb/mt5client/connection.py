"""MT5 connection management with fail-closed behavior.

The MT5 API is dependency-injected (`MT5Connection(api=..., cfg=...)`):
the real `MetaTrader5` module in production, a `FakeMT5` double in tests
(see `backend/tests/conftest.py`) so the full client works without a
real, running MT5 terminal (design's "MT5 testability" decision).

`connect()` fails CLOSED: it raises `TerminalNotInstalledError` instead
of proceeding when the terminal is not installed on this machine, or
when `initialize()` returns `False`. It never silently continues (spec
`mt5-readonly-client`; design's "Fail closed" decision; threat matrix
row "Terminal process attach").

Cold-start fix (change `phase-4c-real-terminal-compat`, PR3 — traced
to incident Engram `rtb-mt5/terminal-isolation-process-kill`): a
real-terminal validation run's cold-start `initialize()` call (no
prior MT5 init in the process) returned MT5 error -10005 (IPC timeout)
using the underlying library's own defaults. `connect()` now always
passes `portable=cfg.portable` (default `True` — cold start always
runs in portable mode for a research terminal, the same convention
`process.launch()`'s own `/portable` flag establishes for the tester
runner, PR2; a standard/non-portable demo/real terminal may configure
`portable=False` — phase-4c review backlog, CONFIRMED-SEVERE fix:
`connect()` previously hardcoded `portable=True` unconditionally,
forcing every terminal, including a genuinely non-portable install,
into the wrong data directory) and a configurable, longer IPC `timeout`
(`cfg.timeout_ms`, `TerminalConnectionConfig`) to `initialize()`.

Runtime hardening (adversarial risk review
`rtb-mt5/safety-readonly-runtime-enforcement`): the `MT5API` Protocol
below only excludes trade/order-mutation symbols at STATIC-typecheck
time — the raw injected module still exposes them at runtime, so
reaching the excluded trade-mutation call through `api` would have
executed a live trade. `api` now returns a `ReadOnlyMT5Proxy` wrapping
whatever object is injected, so every non-allowlisted attribute is
genuinely ABSENT from the object graph this client can reach (raises
`AttributeError`), not merely untyped. Dependency injection stays
intact — the proxy wraps whatever `api` object is passed in.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Protocol

from rtb.mt5client.types import TerminalConnectionConfig

__all__ = [
    "MT5API",
    "MT5Connection",
    "ReadOnlyMT5Proxy",
    "TerminalConnectFailedError",
    "TerminalConnectionConfig",
    "TerminalNotInstalledError",
    "build_terminal_not_installed_message",
]


def build_terminal_not_installed_message(path: str | None) -> str:
    """The exact `TerminalNotInstalledError` message text for the
    `cfg.installed is False` case -- the ONE place that string is
    written. `MT5Connection.connect()` below calls this, and
    `rtb.mcp.__main__`'s research-mode lazy installed-check (which must
    reproduce this exact failure without calling `connect()`, since
    connecting is the cold-start the lazy fix exists to avoid) calls the
    SAME function, so the two message texts are structurally guaranteed
    to match rather than kept in sync by hand.

    The equality pin lives with the CALLER that needed the second call
    site, not with this module: `backend/tests/test_mcp_launcher.py::
    TestResearchModeDoesNotConnectAtBootstrap::
    test_uninstalled_research_message_equals_eager_connect_message`.
    Cited by test NAME as well as file deliberately -- an earlier
    version of this docstring pointed at
    `test_mt5client_connection.py`, which has never held such a test,
    and a file-only citation is exactly what let that go unnoticed."""
    return f"Terminal at path={path!r} is not installed on this machine; refusing to connect."

# The runtime allowlist: the ONLY attribute names `ReadOnlyMT5Proxy`
# forwards to the wrapped object. READ operations and connection
# lifecycle only (connect/login/disconnect/error-inspection) — never a
# trade/order-mutation method. This project never needs `order_send` on
# the live API surface in any mode: live trades are never placed by this
# system, and backtests run via a `terminal64.exe` subprocess in a later
# phase, not through this API object (risk-review decision
# `rtb-mt5/safety-readonly-runtime-enforcement`).
READ_ONLY_MT5_ALLOWLIST: frozenset[str] = frozenset(
    {
        # Connection lifecycle.
        "initialize",
        "login",
        "shutdown",
        "last_error",
        "terminal_info",
        # Reads.
        "account_info",
        "history_deals_get",
        "history_orders_get",
        "symbols_get",
        "symbol_info",
        "symbol_info_tick",
        "copy_rates_from_pos",
        "positions_get",
        "orders_get",
    }
)


class TerminalNotInstalledError(RuntimeError):
    """Raised when connecting to a terminal that is not installed on this
    machine, or whose `initialize()` call fails. Fail-closed: this is
    raised instead of allowing the connection to silently proceed."""


class TerminalConnectFailedError(TerminalNotInstalledError):
    """Raised specifically when `cfg.installed` is `True` but
    `initialize()` itself returns `False` — DISTINCT from the terminal
    genuinely not being installed on this machine (phase-4c review
    backlog, SUGGESTION fix: the prior single `TerminalNotInstalledError`
    was misleading here, since an `initialize()` failure may be an IPC
    timeout — e.g. code -10005, the exact failure this module's own
    cold-start fix targets — not the terminal being absent at all).

    A `TerminalNotInstalledError` subclass so existing callers catching
    the parent type are unaffected; a caller that wants to distinguish
    "never installed" from "`initialize()` failed" can catch this
    specific subtype instead."""


class MT5API(Protocol):
    """The subset of the `MetaTrader5` module's surface this client
    depends on. Intentionally excludes every order/trade-mutation symbol
    (`order_send`, `order_check`, `order_calc_margin`, `order_calc_profit`,
    `Buy`, `Sell`, ...) — those are never imported or called anywhere in
    `rtb.mt5client`.
    """

    def initialize(self, *args: object, **kwargs: object) -> bool: ...
    def shutdown(self) -> None: ...
    def last_error(self) -> tuple[int, str]: ...
    def account_info(self) -> object | None: ...
    def terminal_info(self) -> object | None: ...
    def history_deals_get(self, *args: object, **kwargs: object) -> object: ...
    def history_orders_get(self, *args: object, **kwargs: object) -> object: ...
    def symbols_get(self, *args: object, **kwargs: object) -> object: ...
    def symbol_info(self, symbol: str) -> object | None: ...
    def symbol_info_tick(self, symbol: str) -> object | None: ...
    def copy_rates_from_pos(self, *args: object, **kwargs: object) -> object: ...
    def positions_get(self, *args: object, **kwargs: object) -> object: ...
    def orders_get(self, *args: object, **kwargs: object) -> object: ...


class ReadOnlyMT5Proxy:
    """Runtime allowlist proxy wrapping an injected MT5 API object.

    Only attribute names in `READ_ONLY_MT5_ALLOWLIST` are forwarded to
    the wrapped object. Every other attribute — including every trade/
    order-mutation method the real `MetaTrader5` module exposes at
    runtime, or that a permissive test double might define — raises
    `AttributeError`. This makes the trade surface genuinely ABSENT from
    the object graph reachable through this proxy, not merely excluded
    from the static `MT5API` Protocol type (risk-review finding: the
    Protocol alone only excludes trade methods at typecheck time; a
    generic passthrough like `getattr(conn.api, name)(...)` would still
    reach them at runtime without this proxy).

    Dependency injection stays intact: this proxy wraps whatever object
    is passed to it — the real `MetaTrader5` module in production, a
    `FakeMT5` double in tests, or a deliberately permissive fake with
    trade methods used to prove the block (see
    `backend/tests/test_connection_proxy.py`).

    Safety hardening (Phase 1 final integration risk review, item 1 —
    `rtb-mt5/phase2-tester-safety-constraint`): the wrapped-object slot
    is name-mangled (`__wrapped`, mangled to `_ReadOnlyMT5Proxy__wrapped`
    inside this class) instead of a single-underscore `_wrapped`. Before
    this change, `conn.api._wrapped` returned the RAW injected object
    directly — `__slots__` access bypasses `__getattr__` entirely, so the
    allowlist was never consulted for that one name, a trivial
    ACCIDENTAL-access path straight to every trade method on the raw
    object. Mangling closes that specific accidental path: `_wrapped`
    (the un-mangled name) is no longer a slot, so `__getattr__` fires for
    it and raises `AttributeError` like any other non-allowlisted name.

    This raises the bar against ACCIDENTAL access only. It is NOT a hard
    security boundary: a determined in-process caller can still reach
    `conn.api._ReadOnlyMT5Proxy__wrapped` directly (Python name mangling
    is a textual transformation, not an access control), or use
    `object.__getattribute__` tricks to bypass `__getattr__` entirely.
    Trusted in-process code is explicitly OUT of this boundary's threat
    model. The real Phase 2 protection is terminal isolation (research
    vs. demo/real terminal processes/credentials never overlapping), per
    `rtb-mt5/phase2-tester-safety-constraint`.
    """

    __slots__ = ("__wrapped",)

    def __init__(self, wrapped: object) -> None:
        self.__wrapped = wrapped

    def __getattr__(self, name: str) -> object:
        if name not in READ_ONLY_MT5_ALLOWLIST:
            raise AttributeError(
                f"{name!r} is not on the read-only MT5 API allowlist; "
                "this proxy only forwards "
                f"{sorted(READ_ONLY_MT5_ALLOWLIST)} — a trade/order-"
                "mutation method is structurally unreachable through it, "
                "even if the wrapped object defines one."
            )
        return getattr(self.__wrapped, name)

    def __repr__(self) -> str:
        return f"ReadOnlyMT5Proxy(wrapped={self.__wrapped!r})"


class MT5Connection:
    """Dependency-injected wrapper around `mt5.initialize()` / `mt5.shutdown()`.

    Exposes only `connect()`, `ensure_connected()`, `disconnect()`,
    `is_connected`, and `api` (the injected read-only surface, wrapped in
    `ReadOnlyMT5Proxy`). No order/trade method is defined on this class,
    and `api` never returns the raw injected object — only the allowlist
    proxy.
    """

    def __init__(
        self,
        api: MT5API,
        cfg: TerminalConnectionConfig,
        *,
        on_lazy_connect: Callable[[], None] | None = None,
    ) -> None:
        self._api = ReadOnlyMT5Proxy(api)
        self._cfg = cfg
        self._connected = False
        # Keyword-only, defaulting to `None` (no-op) so no existing
        # caller's behavior changes. Invoked ONLY by `ensure_connected()`,
        # and only when that method is about to perform a connect this
        # object has not already made -- see its docstring. The hook
        # exists so the LAZY-connect caller (`rtb.mcp.__main__`, research
        # mode) can log the operational consequence of attaching an IPC
        # session at that exact moment, without this module having to
        # know anything about launch guards or terminal modes.
        self._on_lazy_connect = on_lazy_connect

    @property
    def api(self) -> MT5API:
        """The read-only MT5 API surface — always the allowlist proxy,
        never the raw injected object."""
        return self._api

    @property
    def is_connected(self) -> bool:
        return self._connected

    def connect(self) -> None:
        """Attach to the terminal declared in `cfg`.

        Fails closed:
        - `cfg.installed is False` -> raises immediately, `initialize()`
          is never even called.
        - `initialize()` returns `False` -> raises with the MT5 error
          code/message, never marks the connection as established.

        Cold-start fix (`rtb-mt5/terminal-isolation-process-kill`):
        always passes `portable=cfg.portable` (default `True` — a
        research terminal's cold start always runs in portable mode;
        `phase-4c review backlog, CONFIRMED-SEVERE fix — was
        previously hardcoded regardless of `cfg`) and
        `timeout=cfg.timeout_ms` to `initialize()`, on top of `path=`
        when `cfg.path` is set. A real-terminal cold start previously
        failed with MT5 error -10005 (IPC timeout) using the library's
        own short default timeout.
        """
        if not self._cfg.installed:
            raise TerminalNotInstalledError(
                build_terminal_not_installed_message(self._cfg.path)
            )

        init_kwargs: dict[str, object] = {
            "portable": self._cfg.portable,
            "timeout": self._cfg.timeout_ms,
        }
        if self._cfg.path:
            init_kwargs["path"] = self._cfg.path
        ok = self._api.initialize(**init_kwargs)
        if not ok:
            code, message = self._api.last_error()
            raise TerminalConnectFailedError(
                f"MT5 initialize() failed (code={code}, message={message!r}); "
                "refusing to proceed. This may be an IPC timeout (e.g. code "
                "-10005) rather than the terminal genuinely being absent — "
                "see TerminalConnectFailedError for callers that want to "
                "distinguish the two; it is still a TerminalNotInstalledError "
                "for backward compatibility."
            )

        self._connected = True

    def ensure_connected(self) -> None:
        """Idempotent `connect()`: attach if this object has not already
        attached, no-op otherwise.

        Added for the research-mode LAZY-connect fix (`rtb.mcp.__main__`,
        Decision 8): `python -m rtb.mcp` used to `connect()` at bootstrap
        for every mode, which COLD-STARTS `terminal64.exe` inside the
        `MetaTrader5` C extension. `disconnect()` does not stop that
        process, and the tester launch guard (`rtb.tester.process`)
        correctly classifies a terminal it did not spawn itself as
        FOREIGN and refuses to run against it. So the research server's
        own smoke/semantic/backtest tools could never succeed. Research
        mode therefore no longer connects at bootstrap, and the read
        handlers call THIS method so they still work in both modes.

        Delegates to `connect()` and adds NO error handling of its own:
        every failure mode and exception type of `connect()` is preserved
        exactly (`TerminalNotInstalledError`,
        `TerminalConnectFailedError`, and anything the injected API
        raises). It is not a RETRY policy either -- a `connect()` that
        raised leaves `_connected` False, so a later call simply attempts
        the connection again, exactly as a direct `connect()` call would.

        `on_lazy_connect` (if supplied at construction) fires immediately
        before each `connect()` attempt this method makes -- i.e. never
        when this method no-ops. After a SUCCESSFUL connect every later
        call is a no-op, so in the normal case it fires exactly once;
        stated that way deliberately, because repeated FAILING attempts
        would fire it once each.

        Scope of `is_connected`, stated so no caller reads more into it:
        it tracks whether THIS object performed a connect, not the
        process-global MT5 initialize state. Two `MT5Connection` objects
        in one process share the underlying library's single session;
        this method deduplicates its own connects, not theirs."""
        if self._connected:
            return
        if self._on_lazy_connect is not None:
            self._on_lazy_connect()
        self.connect()

    def disconnect(self) -> None:
        """Detach from the terminal. Safe to call when not connected --
        including the research-mode case where `connect()` was never
        called at all, which is what keeps `rtb.mcp.__main__`'s
        guaranteed-teardown path correct under lazy connect."""
        if self._connected:
            self._api.shutdown()
            self._connected = False
