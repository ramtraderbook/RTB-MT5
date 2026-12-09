from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest

from rtb.tester.attestation import TickRecord
from rtb.tester.tick_divergence import (
    TickSegmentError,
    build_tick_segment_evidence,
    compare_tick_segment_evidence,
    parse_tick_segment_evidence_json,
)


@pytest.mark.parametrize("symbol", ["EURUSD", "GBPJPY"])
def test_public_evidence_identifies_first_day_and_field_without_prices(symbol):
    start = datetime(2024, 2, 28, 23, 59, 59, 123000, tzinfo=UTC)
    end = datetime(2024, 3, 1, 0, 0, 0, 456000, tzinfo=UTC)

    def tick(instant, bid):
        millis = int(instant.timestamp() * 1000)
        return TickRecord(millis // 1000, millis, bid, 1.1, 0.0, 0, 0.0, 2)

    rows = (tick(start, 12345.6789), tick(start + timedelta(seconds=2), 1.0),
            tick(end - timedelta(milliseconds=1), 1.0))

    def build(ticks):
        return build_tick_segment_evidence(
            ticks, symbol=symbol, timeframe="H1", start_utc=start, end_utc=end,
            max_segments=3,
        )

    original = build(rows)
    assert parse_tick_segment_evidence_json(original.canonical_json()) == original
    assert compare_tick_segment_evidence(original, build(rows)).classification == "MATCH"
    altered = build((rows[0], replace(rows[1], bid=98765.4321), rows[2]))
    result = compare_tick_segment_evidence(original, altered)
    assert result.first_divergent_segment == 1
    assert result.divergent_segment_count == 1
    assert result.segments[1].classification == "FIELD_VALUE"
    assert result.segments[1].differing_fields == ("bid",)
    assert original.segments[1].count == altered.segments[1].count == 1
    assert "12345.6789" not in original.canonical_json()
    assert "98765.4321" not in altered.canonical_json()
    with pytest.raises(TickSegmentError, match="outside"):
        build((*rows, tick(end, 1.0)))
    with pytest.raises(TickSegmentError, match="bound would be exceeded"):
        build_tick_segment_evidence(
            rows, symbol=symbol, timeframe="H1", start_utc=start, end_utc=end,
            max_segments=2,
        )
