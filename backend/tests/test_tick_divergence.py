from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest

from rtb.tester.attestation import TickRecord
from rtb.tester.tick_divergence import (
    DailyReachability,
    ExposureOperation,
    TickSegmentError,
    _CommutativeDigest,
    analyze_exposure,
    build_tick_segment_evidence,
    calculate_divergence_weights,
    compare_tick_segment_evidence,
    parse_tick_segment_evidence_json,
)

_START = datetime(2024, 2, 28, 23, 59, 59, 123000, tzinfo=UTC)
_END = datetime(2024, 3, 1, 0, 0, 0, 456000, tzinfo=UTC)


def _tick(value: datetime, *, bid=1.0, ask=1.1) -> TickRecord:
    msc = int(value.timestamp() * 1000)
    return TickRecord(msc // 1000, msc, bid, ask, 0.0, 0, 0.0, 2)


def _build(rows, *, symbol="EURUSD", start=_START, end=_END, maximum=8):
    return build_tick_segment_evidence(rows, symbol=symbol, timeframe="H1", start_utc=start, end_utc=end, max_segments=maximum)  # noqa: E501


@pytest.mark.parametrize("symbol", ["EURUSD", "GBPJPY"])
def test_calendar_segments_preserve_partial_millisecond_bounds_and_privacy(symbol):
    start = datetime(2024, 1, 1, 12, 0, 0, 123000, tzinfo=UTC)
    end = datetime(2024, 1, 3, 6, 0, 0, 456000, tzinfo=UTC)
    evidence = _build(  # noqa: E501
        (_tick(start, bid=12345.6789), _tick(end - timedelta(milliseconds=1))), symbol=symbol, start=start, end=end)  # noqa: E501
    bounds = [(item.start_utc, item.end_utc) for item in evidence.segments]
    assert len(bounds) == 3 and bounds[0][0] == "2024-01-01T12:00:00.123000Z"
    assert bounds[-1][1] == "2024-01-03T06:00:00.456000Z"
    assert evidence.symbol == symbol and "12345.6789" not in evidence.canonical_json()


def test_comparison_distinguishes_order_field_multiplicity_and_substitution():
    first, second = _tick(_START), _tick(_START + timedelta(milliseconds=1), ask=1.2)
    baseline = _build((first, second))
    assert compare_tick_segment_evidence(baseline, baseline).classification == "MATCH"
    assert compare_tick_segment_evidence(baseline, _build((second, first))).classification == "REORDER"  # noqa: E501
    changed = compare_tick_segment_evidence(baseline, _build((first, replace(second, bid=9.0))))
    assert changed.classification == "FIELD_VALUE" and changed.segments[0].differing_fields == ("bid",)  # noqa: E501
    correlated = _build((replace(first, ask=second.ask), replace(second, ask=first.ask)))
    assert compare_tick_segment_evidence(baseline, correlated).classification == "SUBSTITUTION"
    assert compare_tick_segment_evidence(baseline, _build((first,))).classification == "SUBSTITUTION"  # noqa: E501
    assert baseline.segments[0].multiset_digest != _build((first, first)).segments[0].multiset_digest  # noqa: E501


def test_scope_and_external_evidence_fail_closed_before_match():
    with pytest.raises(TickSegmentError, match="outside"):
        _build((_tick(_END),))
    with pytest.raises(TickSegmentError, match="segment bound"):
        _build((), maximum=1)
    value = _build((_tick(_START),))
    segment = value.segments[0]
    malformed = [
        replace(value, schema="arbitrary"),
        replace(value, start_utc="2024-02-28T23:59:59.123+00:00"),
        replace(value, segments=(replace(segment, ordered_digest="A" * 64), *value.segments[1:])),
        replace(value, segments=(replace(segment, count=1 << 64), *value.segments[1:])),
        replace(value, segments=tuple(reversed(value.segments))),
    ]
    fields = {**segment.fields, "time": (segment.count + 1, segment.fields["time"][1])}
    malformed.append(replace(value, segments=(replace(segment, fields=fields), *value.segments[1:])))  # noqa: E501
    for item in malformed:
        with pytest.raises(TickSegmentError):
            compare_tick_segment_evidence(item, item)
    segment = replace(value.segments[0], multiset_digest="0" * 64)
    with pytest.raises(TickSegmentError, match="contradictory"):
        compare_tick_segment_evidence(value, replace(value, segments=(segment, *value.segments[1:])))  # noqa: E501
    accumulator = _CommutativeDigest(b"test")
    accumulator.count = (1 << 64) - 1
    with pytest.raises(TickSegmentError, match="uint64"):
        accumulator.update(b"bounded")


def test_segment_consumer_rejects_legacy_v1_schema():
    evidence = _build((_tick(_START),))
    legacy = replace(evidence, schema="rtb.tick-segment-evidence/v1")
    with pytest.raises(TickSegmentError):
        parse_tick_segment_evidence_json(legacy.canonical_json())


def test_exposure_is_an_upper_bound_and_weights_use_absolute_gross_loss():
    day = "2023-11-06"
    reachable = DailyReachability(
        day, 184.643, 185.961, 184.65, 185.97, 184.65, 185.97, 184.66, 185.98,
    )
    safe = ExposureOperation("safe", _START, _END, (181.331, 186.055))
    unknown = ExposureOperation("unknown", _START, _END, (), evidence_complete=False)
    exposed = ExposureOperation("exposed", _START, _END, (185.0,))
    analysis = analyze_exposure(day, reachable, (safe, unknown, exposed))
    assert analysis.no_exposure is False
    assert analysis.potentially_exposed_ids == ("unknown", "exposed")
    weights = calculate_divergence_weights(
        total_net_profit=10.0, total_gross_profit=8.0, total_gross_loss=-4.0,
        overlapping_profits=(3.0, -2.0),
    )
    assert weights.net_profit_fraction == 0.1
    assert weights.gross_profit_fraction == 3 / 8
    assert weights.gross_loss_fraction == 0.5
    assert calculate_divergence_weights(0.0, 0.0, 0.0, ()).net_profit_fraction is None


@pytest.mark.parametrize(("width", "values", "expected_calls"), (
    (8, [0, 0, 1, 1, 1, (1 << 64) - 1], 3),
    (8, [0, 1, 2, 3], 4),
    (8, [], 0),
    (57, [1, 1, 1, 1], 4),
))
def test_fixed_width_hashes_each_unique_field_once_but_preserves_record_work(
    monkeypatch, width, values, expected_calls,
):
    import hashlib

    raw = b"".join(value.to_bytes(width, "big") for value in values)
    expected = _CommutativeDigest(b"exact-field-domain")
    for offset in range(0, len(raw), width):
        expected.update(raw[offset:offset + width])
    calls = []
    original = hashlib.sha256
    def counted(value):
        calls.append(value)
        return original(value)
    monkeypatch.setattr(hashlib, "sha256", counted)
    actual = _CommutativeDigest(b"exact-field-domain")
    actual.update_fixed_width(raw, width)
    assert len(calls) == expected_calls
    assert (actual.count, actual.total) == (expected.count, expected.total)
    assert actual.finish() == expected.finish()


@pytest.mark.parametrize("partition", (1, 3, 99))
@pytest.mark.parametrize("reverse", (False, True))
def test_fixed_width_grouping_preserves_all_bits_multiplicity_and_partitions(partition, reverse):
    # +0, -0, subnormal, uint64 max, and distinct patterns with trailing zero bytes.
    patterns = [0, 1 << 63, 1, (1 << 64) - 1, 0x0100, 0x010000, 0, 1 << 63, 1]
    rows = [bits.to_bytes(8, "big") for bits in patterns]
    if reverse:
        rows.reverse()
    expected = _CommutativeDigest(b"bits")
    actual = _CommutativeDigest(b"bits")
    for row in rows:
        expected.update(row)
    for index in range(0, len(rows), partition):
        actual.update_fixed_width(b"".join(rows[index:index + partition]), 8)
    assert actual.count == len(rows)
    assert actual.finish() == expected.finish()


@pytest.mark.parametrize(("width", "raw", "count"), (
    (0, b"", 0), (True, b"x", 0), (-1, b"x", 0), (8, b"short", 0),
    (8, bytes(8), (1 << 64) - 1),
))
def test_fixed_width_rejects_invalid_input_before_state_mutation(width, raw, count):
    accumulator = _CommutativeDigest(b"invalid")
    accumulator.count, accumulator.total = count, 17
    with pytest.raises(TickSegmentError):
        accumulator.update_fixed_width(raw, width)
    assert (accumulator.count, accumulator.total) == (count, 17)


def test_fixed_width_without_numpy_keeps_scalar_identity(monkeypatch):
    import builtins

    original = builtins.__import__
    def without_numpy(name, *args, **kwargs):
        if name == "numpy":
            raise ImportError("optional NumPy unavailable")
        return original(name, *args, **kwargs)
    expected = _CommutativeDigest(b"fallback")
    for _index in range(3):
        expected.update(bytes(8))
    monkeypatch.setattr(builtins, "__import__", without_numpy)
    actual = _CommutativeDigest(b"fallback")
    actual.update_fixed_width(bytes(24), 8)
    assert actual.finish() == expected.finish()



def test_fixed_width_grouping_has_bounded_batch_local_work(monkeypatch):
    import hashlib

    original = hashlib.sha256
    calls = []
    def counted(value):
        calls.append(value)
        return original(value)
    monkeypatch.setattr(hashlib, "sha256", counted)
    accumulator = _CommutativeDigest(b"bounded")
    accumulator.update_fixed_width(bytes(500_001 * 8), 8)
    assert len(calls) == 2  # One distinct bit pattern in each bounded block.
    assert accumulator.count == 500_001
    single = int.from_bytes(original(b"bounded\0" + bytes(8)).digest())
    assert accumulator.total == single * 500_001 % (1 << 256)
