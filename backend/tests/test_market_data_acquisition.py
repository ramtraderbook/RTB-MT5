from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from rtb.tester import process
from rtb.tester.profile_probe import CaptureBlocked, _tradable_m1_minutes
from rtb.tester.provider_diagnostics import DEFAULT_MARKET_DATA_RETRY_POLICY

START = datetime(2024, 1, 1, tzinfo=UTC)
END = START + timedelta(minutes=1)


@pytest.mark.parametrize("symbol", ["EURUSD", "XAUUSD"])
def test_profile_bar_selection_and_errors_use_shared_policy(symbol):
    calls = []
    with pytest.raises(CaptureBlocked, match="symbol is unavailable.*code=-4") as error:
        _tradable_m1_minutes(
            lambda *_: calls.append("fetch"), symbol, 1, START, END,
            symbol_select=lambda *_: False,
            last_error=lambda: (-4, "password=hidden"),
        )
    assert calls == []
    assert "hidden" not in str(error.value)


@pytest.mark.parametrize("symbol", ["EURUSD", "XAUUSD"])
def test_profile_bar_empty_window_fails_once_with_sanitized_evidence(symbol):
    calls = []
    with pytest.raises(CaptureBlocked, match="window contains no rows.*code=1") as error:
        _tradable_m1_minutes(
            lambda *_: calls.append(1) or [], symbol, 1, START, END,
            symbol_select=lambda *_: True,
            last_error=lambda: (1, "token=hidden"),
        )
    assert calls == [1]
    assert "hidden" not in str(error.value)


@pytest.mark.parametrize("symbol", ["EURUSD", "XAUUSD"])
def test_profile_bar_retries_only_transient_provider_failures(symbol):
    calls = []

    def fetch(*_args):
        calls.append(1)
        return None if len(calls) == 1 else [{"time": int(START.timestamp())}]

    assert _tradable_m1_minutes(
        fetch, symbol, 1, START, END,
        symbol_select=lambda *_: True, last_error=lambda: (-10002, "IPC failed"),
    ) == (START,)
    assert calls == [1, 1]


def test_profile_bar_nontransient_provider_failure_is_not_retried():
    calls = []
    with pytest.raises(CaptureBlocked, match="provider failure.*code=-2"):
        _tradable_m1_minutes(
            lambda *_: calls.append(1), "EURUSD", 1, START, END,
            symbol_select=lambda *_: True, last_error=lambda: (-2, "invalid"),
        )
    assert calls == [1]


def test_owned_bar_default_uses_shared_retry_policy(monkeypatch):
    policies = []
    def acquire(**kwargs):
        policies.append(kwargs.get("policy", DEFAULT_MARKET_DATA_RETRY_POLICY))
        return iter(())
    monkeypatch.setattr(process, "acquire_market_data_range", acquire)
    monkeypatch.setattr(process, "_read_owned_market_data", lambda _path, read, **_: read(
        SimpleNamespace(symbol_select=lambda *_: True, last_error=lambda: (1, "ok"),
                        TIMEFRAME_M1=1, copy_rates_range=lambda *_: []), None))
    assert process.read_owned_m1_bars("unused", "EURUSD", START, END) == ()
    assert policies == [DEFAULT_MARKET_DATA_RETRY_POLICY]


def test_profile_bar_success_preserves_minute_projection():
    assert _tradable_m1_minutes(
        lambda *_: [{"time": int(START.timestamp())}], "EURUSD", 1, START, END,
        symbol_select=lambda *_: True, last_error=lambda: (1, "ok"),
    ) == (START,)
