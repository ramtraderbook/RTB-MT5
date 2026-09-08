"""Independent reader semantics, using synthetic raw provider records only."""

import dataclasses
from datetime import UTC, datetime, timedelta

import numpy as np
import pytest

from rtb.tester.attestation import (
    TickAttestationError,
    TickRecord,
    canonical_tick_stream,
    copy_ticks_range_evidence,
)
from rtb.tester.mql_tick_reader import MQL_TICK_CHANGED_FIELDS
from rtb.tester.process import copy_ticks_range_chunked
from rtb.tester.tick_divergence import build_tick_segment_evidence, compare_tick_segment_evidence

_START = datetime(2023, 11, 6, tzinfo=UTC)
_END = _START + timedelta(days=2)
_DTYPE = [
    (
        f.name,
        "u8"
        if f.name == "volume"
        else "u4"
        if f.name == "flags"
        else "i8"
        if f.name in {"time", "time_msc"}
        else "f8",
    )
    for f in dataclasses.fields(TickRecord)
]


def _tick(offset, *, flags=0, value=1):
    msc = int(_START.timestamp() * 1000) + offset
    return TickRecord(
        msc // 1000, msc, value + 0.1, value + 0.2, value + 0.3, value, value + 0.4, flags
    )


def _rows(ticks, kind):
    if kind == "scalar":
        return [dataclasses.asdict(t) for t in ticks]
    return np.array([tuple(getattr(t, name) for name, _ in _DTYPE) for t in ticks], dtype=_DTYPE)


def _reference(ticks):
    expected = []
    for tick in ticks:
        changes = (
            {}
            if not expected
            else {
                field: getattr(expected[-1], field)
                for field, bit in MQL_TICK_CHANGED_FIELDS.items()
                if not tick.flags & bit
            }
        )
        expected.append(dataclasses.replace(tick, **changes))
    return tuple(expected)


@pytest.mark.parametrize("kind", ["scalar", "numpy"])
@pytest.mark.parametrize("field,bit", MQL_TICK_CHANGED_FIELDS.items())
@pytest.mark.parametrize("changed", [False, True])
def test_independent_readers_preserve_first_row_and_honor_each_change_flag(
    kind, field, bit, changed
):
    ticks = (
        _tick(0),
        _tick(1, value=8, flags=bit if changed else 32),
        _tick(2, value=99, flags=64),
    )
    rows = _rows(ticks, kind)
    original = rows.copy() if kind == "numpy" else [row.copy() for row in rows]
    expected_ticks = _reference(ticks)
    expected = canonical_tick_stream(expected_ticks)
    evidence = copy_ticks_range_chunked(lambda *_: rows, "GBPJPY", _START, _END, -1)
    direct = copy_ticks_range_evidence(
        lambda *_: rows, symbol="GBPJPY", start_utc=_START, end_utc=_END, selection_flags=-1
    )
    assert (evidence.count, evidence.digest) == (3, expected.digest)
    assert direct.digest == expected.digest
    assert getattr(expected_ticks[0], field) == getattr(ticks[0], field)
    assert getattr(expected_ticks[1], field) == getattr(ticks[1] if changed else ticks[0], field)
    if kind == "numpy":
        assert rows.tobytes() == original.tobytes()
    else:
        assert rows == original


@pytest.mark.parametrize("kind", ["scalar", "numpy"])
@pytest.mark.parametrize("chunk_days", [1, 31])
def test_carry_crosses_chunks_and_days_but_resets_for_a_new_stream(kind, chunk_days):
    ticks = (
        _tick(86_399_999, value=1),
        _tick(86_400_000, value=7),
        _tick(86_400_001, value=9, flags=MQL_TICK_CHANGED_FIELDS["bid"]),
    )

    def provider(_symbol, start, end, _flags):
        return _rows(
            [t for t in ticks if start.timestamp() * 1000 <= t.time_msc <= end.timestamp() * 1000],
            kind,
        )

    evidence = copy_ticks_range_chunked(
        provider,
        "GBPJPY",
        _START,
        _END - timedelta(milliseconds=1),
        -1,
        chunk_days=chunk_days,
        timeframe="H1",
    )
    expected_ticks = _reference(ticks)
    expected_segments = build_tick_segment_evidence(
        expected_ticks, symbol="GBPJPY", timeframe="H1", start_utc=_START, end_utc=_END
    )
    assert evidence.digest == canonical_tick_stream(expected_ticks).digest
    assert evidence.segment_evidence_json == expected_segments.canonical_json()
    second = copy_ticks_range_chunked(
        lambda *_: _rows(ticks[1:], kind),
        "GBPJPY",
        _START + timedelta(days=1),
        _END - timedelta(milliseconds=1),
        -1,
    )
    assert second.digest == canonical_tick_stream(_reference(ticks[1:])).digest
    assert second.digest != canonical_tick_stream(expected_ticks[1:]).digest


@pytest.mark.parametrize("kind", ["scalar", "numpy"])
@pytest.mark.parametrize("field,bit", MQL_TICK_CHANGED_FIELDS.items())
def test_real_flagged_field_change_still_diverges(kind, field, bit):
    ticks = (_tick(0), _tick(1, flags=bit))
    changed = (*ticks[:1], dataclasses.replace(ticks[1], **{field: getattr(ticks[1], field) + 1}))
    left = copy_ticks_range_chunked(
        lambda *_: _rows(ticks, kind),
        "GBPJPY",
        _START,
        _END - timedelta(milliseconds=1),
        -1,
        timeframe="H1",
    )
    right = copy_ticks_range_chunked(
        lambda *_: _rows(changed, kind),
        "GBPJPY",
        _START,
        _END - timedelta(milliseconds=1),
        -1,
        timeframe="H1",
    )
    assert left.digest != right.digest
    from rtb.tester.tick_divergence import parse_tick_segment_evidence_json

    comparison = compare_tick_segment_evidence(
        parse_tick_segment_evidence_json(left.segment_evidence_json),
        parse_tick_segment_evidence_json(right.segment_evidence_json),
    )
    assert comparison.classification == "FIELD_VALUE"
    assert comparison.segments[0].differing_fields == (field,)


@pytest.mark.parametrize("kind", ["scalar", "numpy"])
@pytest.mark.parametrize("field", [name for name in MQL_TICK_CHANGED_FIELDS if name != "volume"])
def test_carry_does_not_hide_unflagged_nonfinite_provider_values(kind, field):
    ticks = (_tick(0), dataclasses.replace(_tick(1), **{field: float("nan")}))
    with pytest.raises(TickAttestationError):
        copy_ticks_range_chunked(lambda *_: _rows(ticks, kind), "GBPJPY", _START, _END, -1)


@pytest.mark.parametrize("kind", ["scalar", "numpy"])
@pytest.mark.parametrize("field,bit", MQL_TICK_CHANGED_FIELDS.items())
def test_zero_flagged_updates_and_bit_exact_carry_preserve_time_and_flags(kind, field, bit):
    from rtb.tester.attestation import canonical_tick_field_bytes
    from rtb.tester.mql_tick_reader import MqlTickCarryForward

    first = dataclasses.replace(_tick(0), bid=-0.0, ask=5e-324, volume=(1 << 64) - 1)
    ticks = (
        first,
        dataclasses.replace(_tick(1, flags=bit), **{field: 0}),
        _tick(2, value=9, flags=32),
    )
    rows = _rows(ticks, kind)
    interpreted = MqlTickCarryForward().apply(rows)
    actual = tuple(
        TickRecord(**{name: row[name] for name in TickRecord.__dataclass_fields__})
        for row in interpreted
    )
    expected = _reference(ticks)
    assert [canonical_tick_field_bytes(t) for t in actual] == [
        canonical_tick_field_bytes(t) for t in expected
    ]
    untouched = set(TickRecord.__dataclass_fields__) - MQL_TICK_CHANGED_FIELDS.keys()
    assert all(
        getattr(left, name) == getattr(right, name)
        for left, right in zip(ticks, actual, strict=True)
        for name in untouched
    )


@pytest.mark.parametrize("kind", ["scalar", "numpy"])
def test_empty_chunks_do_not_reset_carry(kind):
    from rtb.tester.mql_tick_reader import MqlTickCarryForward

    reader = MqlTickCarryForward()
    first = _tick(0)
    reader.apply(_rows((first,), kind))
    assert len(reader.apply(_rows((), kind))) == 0
    last = reader.apply(_rows((_tick(1, value=9),), kind))[0]
    assert all(last[name] == getattr(first, name) for name in MQL_TICK_CHANGED_FIELDS)
