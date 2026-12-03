from datetime import UTC, datetime, timedelta

import pytest

from rtb.tester.process import ProcessLaunchError, copy_m1_identity_chunked
from rtb.tester.provider_diagnostics import MarketDataRetryPolicy, acquire_market_data_chunk

START = datetime(2022, 1, 1, tzinfo=UTC)
END = START + timedelta(minutes=1)
BAR = {"time": int(START.timestamp()), "open": 1.1, "high": 1.2, "low": 1.0,
       "close": 1.15, "tick_volume": 1, "spread": 1, "real_volume": 0}


def test_m1_terminal_call_failure_recovers_without_changing_identity():
    calls = []
    recoveries = []

    def fetch(*args):
        calls.append(args)
        return None if len(calls) == 1 else (BAR,)

    result = copy_m1_identity_chunked(
        fetch, lambda: (-1, "Terminal: Call failed"), "XAUUSD", 1, START, END,
        attempts=2, sleep=lambda _: None, recover_session=lambda: recoveries.append(1) or True,
    )
    expected = copy_m1_identity_chunked(
        lambda *_: (BAR,), lambda: (1, "Success"), "XAUUSD", 1, START, END,
    )
    assert result == expected
    assert len(calls) == 2 and calls[0] == calls[1] and recoveries == [1]


def test_m1_terminal_call_failure_exhaustion_reports_actual_attempts():
    calls = []
    recoveries = []
    with pytest.raises(ProcessLaunchError, match=r"attempts=3.*code=-1"):
        copy_m1_identity_chunked(
            lambda *_: calls.append(1), lambda: (-1, "Terminal: Call failed"),
            "XAUUSD", 1, START, END, attempts=3, sleep=lambda _: None,
            recover_session=lambda: recoveries.append(1) or True,
        )
    assert len(calls) == 3 and len(recoveries) == 2


@pytest.mark.parametrize(
    "error", [(-1, "other"), (-1, "terminal: Call failed"), (4401, "no history")],
)
def test_other_provider_failures_fail_fast(error):
    calls = []
    with pytest.raises(ProcessLaunchError, match=r"provider failure.*attempts=1"):
        copy_m1_identity_chunked(
            lambda *_: calls.append(1), lambda: error, "XAUUSD", 1, START, END,
            attempts=3, sleep=lambda _: pytest.fail("unexpected retry"),
            recover_session=lambda: pytest.fail("unexpected recovery"),
        )
    assert len(calls) == 1


def test_symbol_selection_terminal_call_failure_recovers():
    selections = []
    recoveries = []
    rows = acquire_market_data_chunk(
        symbol_select=lambda *_: selections.append(1) or len(selections) > 1,
        fetch=lambda: (BAR,), last_error=lambda: (-1, "Terminal: Call failed"),
        symbol="XAUUSD", start_utc=START, end_utc=END, selection_name="timeframe",
        selection_value=1, policy=MarketDataRetryPolicy(attempts=2, delay_seconds=0),
        sleep=lambda _: None, recover_session=lambda: recoveries.append(1) or True,
    )
    assert rows == (BAR,) and len(selections) == 2 and recoveries == [1]
