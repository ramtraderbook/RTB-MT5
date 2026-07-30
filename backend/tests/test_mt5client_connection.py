"""Tests for MT5 cold-start connection fixes (PR3, Phase 4c
`phase-4c-real-terminal-compat` — mt5-readonly-client).

A real-terminal validation run's cold-start `initialize()` call (no
prior MT5 init in the process) returned MT5 error -10005 (IPC timeout)
using the underlying library's own defaults — traced to incident
Engram `rtb-mt5/terminal-isolation-process-kill` (#2882). The fix:
`connect()` always passes `portable=True` and a configurable, longer
IPC `timeout` to `initialize()`.

These are the MANDATORY RED tests for this PR (tasks 3.1-3.2): written
before `TerminalConnectionConfig.timeout_ms` / `connection.py`'s
cold-start pass-through existed, they failed against the pre-PR3
implementation (missing `portable`/`timeout` kwargs, or a
`TypeError: unexpected keyword argument 'timeout_ms'` at
`TerminalConnectionConfig` construction).

Uses `FakeMT5` (see `conftest.py`) exclusively — no live terminal is
needed or used anywhere in this file.
"""

from __future__ import annotations

from typing import Any

import pytest

from rtb.mt5client.connection import (
    MT5Connection,
    TerminalConnectFailedError,
    TerminalConnectionConfig,
    TerminalNotInstalledError,
)
from tests.conftest import FakeMT5


class TestColdStartPassesPortableAndTimeout:
    """MANDATORY RED test (task 3.1): `connect()` passes `portable=True`
    and the configured IPC `timeout` to the injected `initialize()`
    call."""

    def test_connect_passes_portable_true_and_default_timeout(
        self, fake_mt5: FakeMT5
    ) -> None:
        cfg = TerminalConnectionConfig(path="C:/MT5/Research-01/terminal64.exe")
        conn = MT5Connection(api=fake_mt5, cfg=cfg)

        conn.connect()

        assert len(fake_mt5.initialize_calls) == 1
        _args, kwargs = fake_mt5.initialize_calls[0]
        assert kwargs["portable"] is True
        assert kwargs["timeout"] == 120_000

    def test_connect_honors_configured_timeout_ms(self, fake_mt5: FakeMT5) -> None:
        cfg = TerminalConnectionConfig(
            path="C:/MT5/Research-01/terminal64.exe", timeout_ms=180_000
        )
        conn = MT5Connection(api=fake_mt5, cfg=cfg)

        conn.connect()

        _args, kwargs = fake_mt5.initialize_calls[0]
        assert kwargs["timeout"] == 180_000
        assert kwargs["portable"] is True

    def test_connect_without_explicit_path_still_passes_portable_and_timeout(
        self, fake_mt5: FakeMT5
    ) -> None:
        cfg = TerminalConnectionConfig(path=None)
        conn = MT5Connection(api=fake_mt5, cfg=cfg)

        conn.connect()

        _args, kwargs = fake_mt5.initialize_calls[0]
        assert kwargs["portable"] is True
        assert kwargs["timeout"] == 120_000
        assert "path" not in kwargs


class TestDelayedButWithinExtendedTimeoutSucceeds:
    """MANDATORY RED test (task 3.2): a mocked `initialize()` that only
    "succeeds" because it actually received the extended timeout
    (simulating a slow real cold start the library's short default
    would have aborted with -10005) still results in a connected
    client — proving the extended timeout is genuinely passed through,
    not merely accepted and ignored."""

    def test_initialize_relying_on_extended_timeout_still_connects(
        self, fake_mt5: FakeMT5
    ) -> None:
        class _SlowColdStartMT5(FakeMT5):
            """Simulates a cold start that only succeeds when
            `timeout` exceeds the library's own short default
            (arbitrarily modeled here as 30_000ms) — never a live
            terminal, purely a double proving the kwarg is honored."""

            def initialize(self, *args: Any, **kwargs: Any) -> bool:
                self.initialize_calls.append((args, kwargs))
                self.initialize_result = kwargs.get("timeout", 0) > 30_000
                return self.initialize_result

        slow_mt5 = _SlowColdStartMT5()
        cfg = TerminalConnectionConfig(path="C:/MT5/Research-01/terminal64.exe")
        conn = MT5Connection(api=slow_mt5, cfg=cfg)

        conn.connect()

        assert conn.is_connected is True
        assert len(slow_mt5.initialize_calls) == 1

    def test_short_configured_timeout_still_fails_closed(self, fake_mt5: FakeMT5) -> None:
        """Documents the inverse: a caller who deliberately configures
        too short a timeout still gets the existing fail-closed
        `TerminalNotInstalledError` behavior — this PR changes WHAT is
        passed to `initialize()`, never the fail-closed contract
        around a `False` result."""

        class _SlowColdStartMT5(FakeMT5):
            def initialize(self, *args: Any, **kwargs: Any) -> bool:
                self.initialize_calls.append((args, kwargs))
                self.initialize_result = kwargs.get("timeout", 0) > 30_000
                return self.initialize_result

        slow_mt5 = _SlowColdStartMT5()
        cfg = TerminalConnectionConfig(
            path="C:/MT5/Research-01/terminal64.exe", timeout_ms=5_000
        )
        conn = MT5Connection(api=slow_mt5, cfg=cfg)

        with pytest.raises(TerminalNotInstalledError):
            conn.connect()

        assert conn.is_connected is False


class TestPortableFlagConfigurable:
    """MANDATORY RED test (phase-4c review backlog, CONFIRMED-SEVERE
    fix #1): `connect()` previously hardcoded `portable=True`
    unconditionally, regardless of `cfg` — forcing a standard/
    non-portable terminal into the wrong data directory. `connect()`
    must pass through `cfg.portable` verbatim."""

    def test_portable_false_config_passes_portable_false(self, fake_mt5: FakeMT5) -> None:
        cfg = TerminalConnectionConfig(
            path="C:/MT5/Darwinex-Demo/terminal64.exe", portable=False
        )
        conn = MT5Connection(api=fake_mt5, cfg=cfg)

        conn.connect()

        assert len(fake_mt5.initialize_calls) == 1
        _args, kwargs = fake_mt5.initialize_calls[0]
        assert kwargs["portable"] is False

    def test_default_portable_true_still_passed(self, fake_mt5: FakeMT5) -> None:
        """The research terminal's cold-start default (`portable=True`)
        must keep working exactly as before — this fix only makes the
        flag CONFIGURABLE, it never changes the default."""
        cfg = TerminalConnectionConfig(path="C:/MT5/Research-01/terminal64.exe")
        conn = MT5Connection(api=fake_mt5, cfg=cfg)

        conn.connect()

        _args, kwargs = fake_mt5.initialize_calls[0]
        assert kwargs["portable"] is True


class TestInitializeFailureRaisesClearerSubtype:
    """SUGGESTION fix (phase-4c review backlog): an `initialize()`
    failure (which may be an IPC timeout, e.g. code -10005 — not the
    terminal genuinely being absent) previously raised the SAME
    `TerminalNotInstalledError` as the `cfg.installed is False` case.
    `connect()` now raises the more specific `TerminalConnectFailedError`
    subtype for this case, while staying a `TerminalNotInstalledError`
    for backward compatibility."""

    def test_initialize_false_raises_terminal_connect_failed_error(
        self, fake_mt5: FakeMT5
    ) -> None:
        fake_mt5.initialize_result = False
        cfg = TerminalConnectionConfig(path="C:/MT5/Research-01/terminal64.exe")
        conn = MT5Connection(api=fake_mt5, cfg=cfg)

        with pytest.raises(TerminalConnectFailedError):
            conn.connect()

    def test_terminal_connect_failed_error_is_still_terminal_not_installed_error(
        self, fake_mt5: FakeMT5
    ) -> None:
        """Backward-compat: an existing caller that only ever caught
        the parent `TerminalNotInstalledError` still catches this
        subtype without any code change."""
        fake_mt5.initialize_result = False
        cfg = TerminalConnectionConfig(path="C:/MT5/Research-01/terminal64.exe")
        conn = MT5Connection(api=fake_mt5, cfg=cfg)

        with pytest.raises(TerminalNotInstalledError):
            conn.connect()

    def test_not_installed_case_stays_the_base_error_not_the_subtype(
        self, fake_mt5: FakeMT5
    ) -> None:
        """The `cfg.installed is False` case is a DIFFERENT failure
        (the terminal is never even attempted) — it stays the base
        `TerminalNotInstalledError`, never the `initialize()`-failure
        subtype."""
        cfg = TerminalConnectionConfig(path="C:/does/not/exist/terminal64.exe", installed=False)
        conn = MT5Connection(api=fake_mt5, cfg=cfg)

        with pytest.raises(TerminalNotInstalledError) as exc_info:
            conn.connect()

        assert not isinstance(exc_info.value, TerminalConnectFailedError)


class TestEnsureConnectedIsIdempotent:
    """`ensure_connected()` (end-to-end audit finding: "the research-mode
    MCP server cold-starts the terminal it then refuses to use").

    `rtb.mcp.__main__` stopped connecting at bootstrap for `research`
    mode, so `rtb.mcp.server`'s read handlers attach on first use
    instead. That needs a connect that is safe to call on every handler
    invocation, and it must not become a second, divergent connect path:
    every failure mode and exception type of `connect()` is preserved
    below, because `ensure_connected()` simply delegates to it."""

    def test_first_call_connects(self, fake_mt5: FakeMT5) -> None:
        conn = MT5Connection(api=fake_mt5, cfg=TerminalConnectionConfig(path=None))

        conn.ensure_connected()

        assert len(fake_mt5.initialize_calls) == 1
        assert conn.is_connected is True

    def test_repeated_calls_initialize_only_once(self, fake_mt5: FakeMT5) -> None:
        conn = MT5Connection(api=fake_mt5, cfg=TerminalConnectionConfig(path=None))

        conn.ensure_connected()
        conn.ensure_connected()
        conn.ensure_connected()

        assert len(fake_mt5.initialize_calls) == 1

    def test_no_op_after_an_explicit_connect(self, fake_mt5: FakeMT5) -> None:
        """The `audit_readonly` shape: bootstrap connected eagerly, so
        every later handler call must be a genuine no-op."""
        conn = MT5Connection(api=fake_mt5, cfg=TerminalConnectionConfig(path=None))
        conn.connect()

        conn.ensure_connected()

        assert len(fake_mt5.initialize_calls) == 1

    def test_reconnects_after_disconnect(self, fake_mt5: FakeMT5) -> None:
        conn = MT5Connection(api=fake_mt5, cfg=TerminalConnectionConfig(path=None))
        conn.ensure_connected()
        conn.disconnect()

        conn.ensure_connected()

        assert len(fake_mt5.initialize_calls) == 2

    def test_not_installed_still_raises_the_base_error(self, fake_mt5: FakeMT5) -> None:
        conn = MT5Connection(
            api=fake_mt5,
            cfg=TerminalConnectionConfig(path="C:/nope/terminal64.exe", installed=False),
        )

        with pytest.raises(TerminalNotInstalledError) as exc_info:
            conn.ensure_connected()

        assert not isinstance(exc_info.value, TerminalConnectFailedError)
        assert fake_mt5.initialize_calls == []

    def test_initialize_failure_still_raises_the_subtype_and_stays_unconnected(
        self, fake_mt5: FakeMT5
    ) -> None:
        fake_mt5.initialize_result = False
        conn = MT5Connection(api=fake_mt5, cfg=TerminalConnectionConfig(path=None))

        with pytest.raises(TerminalConnectFailedError):
            conn.ensure_connected()

        # Not a retry policy: a failed attempt leaves the object
        # unconnected, so the next call attempts again -- exactly what a
        # direct `connect()` caller would get.
        assert conn.is_connected is False
        with pytest.raises(TerminalConnectFailedError):
            conn.ensure_connected()
        assert len(fake_mt5.initialize_calls) == 2


class TestOnLazyConnectHook:
    """The `on_lazy_connect` seam exists so the LAZY caller
    (`rtb.mcp.__main__`, research mode) can log the operational
    consequence of attaching an IPC session at the moment it happens,
    without `rtb.mt5client` having to know anything about launch guards
    or terminal modes."""

    def test_hook_fires_once_for_a_successful_lazy_connect(self, fake_mt5: FakeMT5) -> None:
        calls: list[int] = []
        conn = MT5Connection(
            api=fake_mt5,
            cfg=TerminalConnectionConfig(path=None),
            on_lazy_connect=lambda: calls.append(1),
        )

        conn.ensure_connected()
        conn.ensure_connected()

        assert calls == [1]

    def test_hook_never_fires_when_connect_was_eager(self, fake_mt5: FakeMT5) -> None:
        calls: list[int] = []
        conn = MT5Connection(
            api=fake_mt5,
            cfg=TerminalConnectionConfig(path=None),
            on_lazy_connect=lambda: calls.append(1),
        )
        conn.connect()

        conn.ensure_connected()

        assert calls == []

    def test_hook_never_fires_from_connect_itself(self, fake_mt5: FakeMT5) -> None:
        """Scope pin: the hook belongs to `ensure_connected()`, not to
        `connect()`. A regression moving it into `connect()` would make
        `audit_readonly`'s eager startup emit a research-only warning."""
        calls: list[int] = []
        conn = MT5Connection(
            api=fake_mt5,
            cfg=TerminalConnectionConfig(path=None),
            on_lazy_connect=lambda: calls.append(1),
        )

        conn.connect()

        assert calls == []
