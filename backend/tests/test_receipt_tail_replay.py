"""Replay authenticated real receipt bytes, not a new independent tick capture."""

from __future__ import annotations

import gzip
import hashlib
import json
import sqlite3
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from rtb.storage.evidence import (
    HmacEvidenceAuthority,
    ProfessionalAttemptRecord,
    ProfessionalAttemptRepository,
)
from rtb.tester.attestation import (
    DailyBidExtrema,
    DependencyObservation,
    IndependentTickEvidenceReader,
    TickAttestationError,
    TickStreamEvidence,
    canonical_attestation_frame,
    reconstruct_owned_attestation,
    verify_attestation_frames,
)
from rtb.tester.errors import TickDataError
from rtb.tester.receipt import EffectiveRunInputs
from rtb.tester.receipt import TesterExecutionReceipt as ExecutionReceipt
from tests.test_production_path_integration import (
    _receipt_acceptance_owned_segments,
    _verify_receipt_acceptance_tick_tail,
)

FIXTURES = Path(__file__).parent / "fixtures/professional_receipt_tail"
MANIFEST = json.loads((FIXTURES / "manifest.json").read_text())


@dataclass(frozen=True)
class Replay:
    attempt: ProfessionalAttemptRecord
    receipt: ExecutionReceipt
    journal: bytes
    stream: TickStreamEvidence
    frames: tuple[str, str]


@pytest.fixture(params=MANIFEST["sources"], ids=lambda source: source["attempt_id"][:8])
def replay(request) -> Replay:
    source = request.param
    blobs = {}
    for name, metadata in source["files"].items():
        blob = gzip.decompress((FIXTURES / metadata["file"]).read_bytes())
        assert len(blob) == metadata["bytes"]
        assert hashlib.sha256(blob).hexdigest() == metadata["sha256"]
        blobs[name] = blob
    attempt = ProfessionalAttemptRecord(**json.loads(blobs["attempt.json"]))
    receipt = ExecutionReceipt.from_json(attempt.receipt_json)
    assert receipt.canonical_json() == attempt.receipt_json
    assert receipt.canonical_sha256() == source["receipt_sha256"] == attempt.receipt_sha256
    assert (
        hashlib.sha256(attempt.outcome_json.encode()).hexdigest() == source["outcome_json_sha256"]
    )
    assert attempt.attempt_id == source["attempt_id"]
    assert (attempt.state, attempt.verdict) == ("COMMITTED", "PASS")
    receipt.require_decisive()
    # The real validator only reads candidate binding here; no source database is copied.
    with sqlite3.connect(":memory:") as conn:
        conn.execute("CREATE TABLE candidates (id INTEGER, candidate_id TEXT)")
        conn.execute(
            "INSERT INTO candidates VALUES (?, ?)",
            (
                attempt.candidate_id,
                receipt.reservation_identity.candidate_id,
            ),
        )
        repository = ProfessionalAttemptRepository(
            conn,
            HmacEvidenceAuthority(bytes.fromhex(MANIFEST["test_authority_hex"])),
        )
        assert repository._evidence_is_valid(attempt)
    journal = blobs["journal.log"]
    reservation = receipt.reservation_identity
    frames = reconstruct_owned_attestation(
        journal,
        attempt_id=attempt.attempt_id,
        reservation_sha256=reservation.canonical_sha256(),
    )
    end = canonical_attestation_frame(frames[1]).payload
    profile = json.loads(receipt.requested_profile_json)
    manifest = json.loads(profile["dataset_snapshot_json"])
    (window,) = manifest["windows"]
    assert (window["start_utc"], window["end_utc"]) == (
        reservation.requested_window_from_utc,
        reservation.requested_window_to_utc,
    )
    segments = _receipt_acceptance_owned_segments(
        journal,
        receipt,
        attempt_id=attempt.attempt_id,
        reservation_sha256=reservation.canonical_sha256(),
        start_utc=window["start_utc"],
        end_utc=window["end_utc"],
    )
    # Count/digest originate in the independently captured signed profile manifest.
    # Extrema/segments are authenticated journal replay, NOT independent recapture.
    stream = TickStreamEvidence(
        None,
        window["count"],
        window["tick_sha256"],
        segments.canonical_json(),
        tuple(DailyBidExtrema(**item) for item in end["daily_bid_extrema"]),
    )
    return Replay(attempt, receipt, journal, stream, frames)


def test_real_receipt_entire_final_tail(replay: Replay) -> None:
    calls = []

    def read(*args):
        calls.append(args)
        return replay.stream

    verified = _verify_receipt_acceptance_tick_tail(
        replay.journal,
        replay.receipt,
        attempt_id=replay.attempt.attempt_id,
        independent_reader=IndependentTickEvidenceReader(read),
    )
    reservation = replay.receipt.reservation_identity
    start = datetime.fromisoformat(reservation.requested_window_from_utc.replace("Z", "+00:00"))
    end = datetime.fromisoformat(reservation.requested_window_to_utc.replace("Z", "+00:00"))
    assert calls == [
        (
            replay.receipt.effective.symbol,
            start,
            end - timedelta(milliseconds=1),
            -1,
            replay.receipt.post_run_evidence.actual_period,
        )
    ]
    assert verified == replay.stream


@pytest.mark.parametrize("field", ["count", "digest", "extrema", "segments", "period", "window"])
def test_final_tail_rejects_substituted_stream(replay: Replay, field: str) -> None:
    stream = replay.stream
    if field == "count":
        stream = replace(stream, count=stream.count + 1)
    elif field == "digest":
        stream = replace(stream, digest="0" * 64)
    elif field == "extrema":
        stream = replace(
            stream,
            daily_bid_extrema=(
                replace(stream.daily_bid_extrema[0], bid_min=0.0),
                *stream.daily_bid_extrema[1:],
            ),
        )
    else:
        segments = json.loads(stream.segment_evidence_json)
        if field == "period":
            segments["timeframe"] = "H1"
        elif field == "window":
            segments["end_utc"] = "2020-02-02T00:00:00Z"
        else:
            segments["segments"][0]["ordered_digest"] = "0" * 64
        stream = replace(stream, segment_evidence_json=json.dumps(segments))
    with pytest.raises((TickAttestationError, AssertionError, ValueError)):
        _verify_receipt_acceptance_tick_tail(
            replay.journal,
            replay.receipt,
            attempt_id=replay.attempt.attempt_id,
            independent_reader=IndependentTickEvidenceReader(lambda *_args: stream),
        )


@pytest.mark.parametrize(
    "field", ["count", "digest", "extrema", "actual", "observations", "identity"]
)
def test_final_tail_rejects_mutated_authenticated_journal(replay: Replay, field: str) -> None:
    # Mutate real bytes in memory; never reseal/re-sign a fabricated positive fixture.
    from rtb.tester.attestation import decode_owned_journal

    text = decode_owned_journal(replay.journal)
    old, new = {
        "count": ('"count":2308165', '"count":2308166'),
        "digest": (replay.stream.digest, "0" * 64),
        "extrema": ('"index":0', '"index":1'),
        "actual": ('"terminal_build":6140', '"terminal_build":6139'),
        "observations": ('"observations":[', '"observations":[{},'),
        "identity": (replay.attempt.attempt_id, "0" * 64),
    }[field]
    assert old in text
    mutated = text.replace(old, new, 1).encode("utf-16-le")
    calls = []
    with pytest.raises(AssertionError):
        _verify_receipt_acceptance_tick_tail(
            mutated,
            replay.receipt,
            attempt_id=replay.attempt.attempt_id,
            independent_reader=IndependentTickEvidenceReader(lambda *args: calls.append(args)),
        )
    assert calls == []


def _verify_frames(replay: Replay, *, frames=None, model=4, reader=None, **overrides):
    start, end = (canonical_attestation_frame(frame).payload for frame in replay.frames)
    post = replay.receipt.post_run_evidence
    kwargs = dict(
        attempt_id=replay.attempt.attempt_id,
        reservation_sha256=replay.receipt.reservation_identity.canonical_sha256(),
        expected_actual=start["actual"],
        requested_model=model,
        expected_observations=tuple(DependencyObservation(**item) for item in end["observations"]),
        expected_inputs=EffectiveRunInputs(
            post.actual_period,
            post.effective_parameters_json,
            post.actual_window_from_utc,
            post.actual_window_to_utc,
        ),
        expected_stream=reader or IndependentTickEvidenceReader(lambda *_args: replay.stream),
    )
    kwargs.update(overrides)
    return verify_attestation_frames(frames or replay.frames, **kwargs)


@pytest.mark.parametrize(
    "field",
    [
        "count",
        "digest",
        "extrema",
        "actual",
        "observations",
        "identity",
        "period",
        "model",
    ],
)
def test_stream_verifier_rejects_real_frame_mutations(replay: Replay, field: str) -> None:
    # Expectations come from immutable original bytes, never the mutated frame.
    start, end = (dict(canonical_attestation_frame(frame).payload) for frame in replay.frames)
    if field == "count":
        end["count"] += 1
    elif field == "digest":
        end["digest"] = "0" * 64
    elif field == "extrema":
        end["daily_bid_extrema"][0]["bid_min"] = 0.0
    elif field == "actual":
        start["actual"]["terminal_build"] -= 1
    elif field == "observations":
        end["observations"] = [{}]
    elif field == "identity":
        end["attempt_id"] = "0" * 64
    elif field == "period":
        start["actual"]["period"] = 16385
    frames = tuple(
        "RTB_ATTEST|" + json.dumps(item, sort_keys=True, separators=(",", ":"))
        for item in (start, end)
    )
    with pytest.raises(TickAttestationError):
        _verify_frames(replay, frames=frames, model=1 if field == "model" else 4)


@pytest.mark.parametrize("source", ["aggregate", "callback", "both", "unscoped"])
def test_stream_verifier_requires_exclusive_scoped_capability(replay: Replay, source: str) -> None:
    overrides = {
        "aggregate": {"expected_stream": replay.stream},
        "callback": {"expected_stream": lambda *_args: replay.stream},
        "both": {"expected_ticks": ()},
        "unscoped": {"expected_inputs": None},
    }[source]
    with pytest.raises(TickAttestationError):
        _verify_frames(replay, **overrides)


@pytest.mark.parametrize("field", ["model", "period", "window", "attempt_id"])
def test_final_tail_rejects_receipt_scope_drift(replay: Replay, field: str) -> None:
    receipt = replay.receipt
    attempt_id = replay.attempt.attempt_id
    if field == "attempt_id":
        attempt_id = "0" * 64
    else:
        change = {
            "model": {"model": 1},
            "period": {"requested_period": "H1"},
            "window": {"requested_window_to_utc": "2020-02-02T00:00:00Z"},
        }[field]
        receipt = replace(
            receipt, reservation_identity=replace(receipt.reservation_identity, **change)
        )
    calls = []
    with pytest.raises((ValueError, AssertionError, TickDataError)):
        _verify_receipt_acceptance_tick_tail(
            replay.journal,
            receipt,
            attempt_id=attempt_id,
            independent_reader=IndependentTickEvidenceReader(lambda *args: calls.append(args)),
        )
    assert calls == []


@pytest.mark.parametrize(
    "day_offset", [-1, 0, 1], ids=["previous-day", "exact-boundary", "following-day"]
)
def test_exclusive_adapter_selects_real_segment_timestamp_probes(
    replay: Replay, day_offset: int
) -> None:
    """Transport selection only: captured segment records, never fabricated tick rows.

    The replay aggregate is just the native return type for this spy; this test
    makes no new market-stream claim about the selected subwindow.
    """
    from rtb.tester.attestation import copy_ticks_range_evidence
    from rtb.tester.tick_divergence import parse_tick_segment_evidence_json

    captured = parse_tick_segment_evidence_json(replay.stream.segment_evidence_json)
    boundary_record = captured.segments[len(captured.segments) // 2]
    boundary = datetime.fromisoformat(boundary_record.start_utc.replace("Z", "+00:00"))
    # Controlled timestamp mutation of an authentic native record, preserving shape.
    probe = replace(
        boundary_record,
        start_utc=(boundary + timedelta(days=day_offset)).isoformat().replace("+00:00", "Z"),
        end_utc=(boundary + timedelta(days=day_offset + 1)).isoformat().replace("+00:00", "Z"),
    )
    selected = []

    def inclusive_provider(_symbol, start, end, _flags, _period):
        instant = datetime.fromisoformat(probe.start_utc.replace("Z", "+00:00"))
        selected.append((probe,) if start <= instant <= end else ())
        return replay.stream

    reader = IndependentTickEvidenceReader(inclusive_provider)
    start = boundary - timedelta(days=2)
    copy_ticks_range_evidence(
        reader,
        symbol=replay.receipt.effective.symbol,
        start_utc=start,
        end_utc=boundary,
        selection_flags=-1,
        timeframe="M15",
    )
    assert selected.pop() == ((probe,) if day_offset < 0 else ())
    # Omission of the adapter incorrectly admits the exact boundary record.
    reader(replay.receipt.effective.symbol, start, boundary, -1, "M15")
    wrong_selection = selected.pop()
    assert wrong_selection == ((probe,) if day_offset <= 0 else ())
    if day_offset == 0:
        assert wrong_selection != ()
