"""Recorded field evidence in explicitly synthetic one-day transport wrappers."""

import copy
import json
from datetime import UTC, datetime
from pathlib import Path

import pytest

from rtb.tester import attestation
from rtb.tester.tick_divergence import (
    TICK_SEGMENT_EVIDENCE_SCHEMA,
    compare_tick_segment_evidence,
    parse_tick_segment_evidence_json,
)

_RECORD = json.loads(
    (Path(__file__).parent / "fixtures/tick_segment_mixed_attempts.json").read_text(
        encoding="utf-8"
    )
)


def _frames(segment):
    # SEGMENT measurements are historical; only the one-day framing/index is synthetic.
    common = {name: segment[name] for name in ("schema", "attempt_id", "reservation_sha256")}
    return [
        dict(
            common,
            event="START",
            symbol="GBPJPY",
            period=16385,
            start_msc=segment["start_msc"],
            end_msc=segment["end_msc"],
        ),
        {**segment, "index": 0},
        dict(common, event="END", segments=1),
    ]


def _encode(frames):
    return "\n".join("RTB_TICK_SEGMENT|" + json.dumps(frame) for frame in frames).encode()


def _parse(frames):
    frame = _RECORD["source_segment"]
    return attestation._parse_owned_tick_segments(
        _encode(frames),
        attempt_id=frame["attempt_id"],
        reservation_sha256=frame["reservation_sha256"],
        symbol="GBPJPY",
        timeframe="H1",
        start=datetime.fromtimestamp(frame["start_msc"] / 1000, UTC),
        end=datetime.fromtimestamp(frame["end_msc"] / 1000, UTC),
    )


@pytest.mark.parametrize("placement", ["before", "after", "interleaved"])
def test_recorded_mixed_attempt_segments_localize_only_bid_ask(placement):
    target = _frames(_RECORD["source_segment"])
    foreign = _frames(_RECORD["foreign_segment"])
    mixed = foreign + target if placement == "before" else target + foreign
    if placement == "interleaved":
        mixed = [frame for pair in zip(target, foreign, strict=True) for frame in pair]
    actual = _parse(mixed)
    expected = parse_tick_segment_evidence_json(
        json.dumps(
            dict(
                schema=TICK_SEGMENT_EVIDENCE_SCHEMA,
                symbol="GBPJPY",
                timeframe="H1",
                start_utc=actual.start_utc,
                end_utc=actual.end_utc,
                segments=[_RECORD["independent_segment"]],
            )
        )
    )
    compared = compare_tick_segment_evidence(actual, expected)
    assert compared.classification == "FIELD_VALUE"
    assert compared.segments[0].differing_fields == ("bid", "ask")
    assert actual.segments[0].count == expected.segments[0].count == 156388
    assert actual.start_utc == "2023-11-06T00:00:00Z"
    assert actual.end_utc == "2023-11-07T00:00:00Z"


@pytest.mark.parametrize("frame_index", range(len(_frames(_RECORD["source_segment"]))))
@pytest.mark.parametrize("change", ["duplicate", "missing"])
def test_target_sequence_never_borrows_foreign_frames(frame_index, change):
    frames = _frames(_RECORD["source_segment"])
    if change == "duplicate":
        frames.insert(frame_index, frames[frame_index])
    else:
        frames.pop(frame_index)
    with pytest.raises(attestation.TickAttestationError):
        _parse(_frames(_RECORD["foreign_segment"]) + frames)


@pytest.mark.parametrize("identity_field", ("attempt_id", "reservation_sha256"))
@pytest.mark.parametrize("replacement", [None, "", 123])
def test_malformed_target_identity_is_not_discarded_as_foreign(identity_field, replacement):
    frames = _frames(_RECORD["source_segment"])
    frames[1] = {**frames[1], identity_field: replacement}
    with pytest.raises(attestation.TickAttestationError):
        _parse(frames)


@pytest.mark.parametrize("field", attestation.CANONICAL_TICK_FIELDS)
def test_target_field_coverage_remains_complete(field):
    frames = copy.deepcopy(_frames(_RECORD["source_segment"]))
    del frames[1]["fields"][field]
    with pytest.raises(attestation.TickAttestationError, match="identity or fields differ"):
        _parse(frames)


@pytest.mark.parametrize(
    "field,replacement",
    [
        ("start_msc", 0),
        ("end_msc", 0),
        ("index", 1),
        ("ordered_digest", "broken"),
        ("multiset_digest", "broken"),
        ("count", -1),
    ],
)
def test_target_scope_components_still_refuse(field, replacement):
    frames = copy.deepcopy(_frames(_RECORD["source_segment"]))
    frames[1][field] = replacement
    with pytest.raises(ValueError):
        evidence = _parse(frames)
        compare_tick_segment_evidence(evidence, evidence)


def test_malformed_json_is_never_skipped_by_identity_filter():
    with pytest.raises(attestation.TickAttestationError, match="malformed"):
        frame = _RECORD["source_segment"]
        attestation._parse_owned_tick_segments(
            b'RTB_TICK_SEGMENT|{"attempt_id":',
            attempt_id=frame["attempt_id"],
            reservation_sha256=frame["reservation_sha256"],
            symbol="GBPJPY",
            timeframe="H1",
            start=datetime(2023, 11, 6, tzinfo=UTC),
            end=datetime(2023, 11, 7, tzinfo=UTC),
        )


def test_foreign_frames_do_not_consume_target_sequence_bound():
    target = _frames(_RECORD["source_segment"])
    foreign = _frames(_RECORD["foreign_segment"])
    assert _parse(foreign * 700 + target) == _parse(target)
    with pytest.raises(attestation.TickAttestationError, match="ambiguous"):
        _parse(target * 684)
