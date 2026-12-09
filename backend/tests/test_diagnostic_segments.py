from datetime import UTC, datetime, timedelta

import pytest

from rtb.tester.diagnostic_segments import read_independent_segments
from rtb.tester.tick_divergence import TickSegmentError


@pytest.mark.parametrize("symbol", ["EURUSD", "GBPJPY"])
def test_independent_reader_binds_exact_exclusive_scope_and_exposes_only_evidence(symbol):
    start = datetime(2024, 2, 28, 23, 59, 59, 123000, tzinfo=UTC)
    end = datetime(2024, 3, 1, 0, 0, 0, 456000, tzinfo=UTC)
    calls = []

    def provider(name, first, last, flags):
        calls.append((name, first, last, flags))
        return [{"time": int(start.timestamp()), "time_msc": int(start.timestamp() * 1000),
                 "bid": 12345.6789, "ask": 12345.7, "last": 0.0, "volume": 0,
                 "volume_real": 0.0, "flags": 2}]

    evidence = read_independent_segments(provider, symbol=symbol, timeframe="H1",
                                         start_utc=start, end_utc=end)
    assert calls == [(symbol, start, end - timedelta(milliseconds=1), -1)]
    assert [segment.count for segment in evidence.segments] == [1, 0, 0]
    assert evidence.symbol == symbol
    assert "12345.6789" not in evidence.canonical_json()


def test_invalid_scope_is_refused_before_provider_is_called():
    calls = []
    instant = datetime(2024, 1, 1, tzinfo=UTC)
    with pytest.raises(TickSegmentError):
        read_independent_segments(lambda *args: calls.append(args), symbol="EURUSD",
                                  timeframe="H1", start_utc=instant, end_utc=instant)
    assert calls == []
