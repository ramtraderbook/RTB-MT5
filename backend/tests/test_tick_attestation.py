from __future__ import annotations

import dataclasses
import hashlib
import inspect
import json
import re
import struct
from datetime import UTC, datetime, timedelta, timezone

import numpy as np
import pytest

from rtb.tester import attestation
from rtb.tester.attestation import (
    CanonicalNumpyTickAccumulator,
    DependencyObservation,
    IndependentRunObserver,
    IndependentTickEvidenceReader,
    MqlDependencyProbe,
    TickAttestationError,
    TickRecord,
    TickStreamEvidence,
    attestation_capability_ready,
    canonical_attestation_frame,
    canonical_tick_field_bytes,
    canonical_tick_record_bytes,
    canonical_tick_stream,
    copy_ticks_range_evidence,
    copy_ticks_server_window_evidence,
    extract_attestation_diagnostics,
    journal_attestation_ready,
    mql_tick_attestation_source,
    provider_inclusive_tick_bounds,
    reconstruct_owned_attestation,
    verify_attestation_frames,
)
from rtb.tester.journal import RotatingJournal
from rtb.tester.receipt import EffectiveRunInputs
from rtb.tester.tick_divergence import (
    CanonicalTickSegmentAccumulator,
    build_tick_segment_evidence,
)

_TICK = TickRecord(
    time=1,
    time_msc=1000,
    bid=0.0,
    ask=-0.0,
    last=1.0,
    volume=2,
    volume_real=-0.0,
    flags=2,
)

_NUMPY_TICK_DTYPE = [
    ("time", "i8"),
    ("time_msc", "i8"),
    ("bid", "f8"),
    ("ask", "f8"),
    ("last", "f8"),
    ("volume", "u8"),
    ("volume_real", "f8"),
    ("flags", "u4"),
]


def _numpy_tick_rows(count: int = 2) -> np.ndarray:
    rows = np.zeros(count, dtype=_NUMPY_TICK_DTYPE)
    rows["time"] = 1
    rows["time_msc"] = 1000
    rows["flags"] = 0x82
    return rows


def _tick_at(value: datetime, *, flags: int = 2) -> TickRecord:
    seconds = int(value.timestamp())
    return dataclasses.replace(_TICK, time=seconds, time_msc=seconds * 1000, flags=flags)


_GOLDEN_HEX = (
    "5254425449434b0000000002"
    "01"
    "0000000000000001"
    "00000000000003e8"
    "0000000000000000"
    "8000000000000000"
    "3ff0000000000000"
    "0000000000000002"
    "8000000000000000"
)

_LEGACY_V1_GOLDEN_HEX = (
    "5254425449434b0000000001"
    "01"
    "0000000000000001"
    "00000000000003e8"
    "0000000000000000"
    "8000000000000000"
    "3ff0000000000000"
    "0000000000000002"
    "8000000000000000"
    "00000002"
)


def _frame(event: str, **changes: object) -> str:
    payload = {
        "attempt_id": "attempt-1",
        "domain": "rtb.tester.attestation",
        "event": event,
        "reservation_sha256": "a" * 64,
        "schema_version": 2,
    }
    payload.update(changes)
    if event == "END":
        payload.setdefault("observations", [])
        payload.setdefault("daily_bid_extrema", [{
            "day": "1970-01-01", "bid_min": 0.0, "bid_max": 0.0,
            "ask_min": -0.0, "ask_max": -0.0,
        }])
    return "RTB_ATTEST|" + json.dumps(payload, sort_keys=True, separators=(",", ":"))


def test_tick_stream_matches_normative_golden_bytes_and_preserves_signed_zero() -> None:
    evidence = canonical_tick_stream((_TICK,))
    assert evidence.payload.hex() == _GOLDEN_HEX
    assert evidence.count == 1
    fields = canonical_tick_field_bytes(_TICK)
    assert tuple(fields) == attestation.CANONICAL_TICK_FIELDS
    assert "flags" not in fields
    assert canonical_tick_record_bytes(_TICK) == b"\x01" + b"".join(fields.values())
    assert canonical_tick_stream((_TICK,)).payload == (
        canonical_tick_stream(()).payload + canonical_tick_record_bytes(_TICK)
    )


def test_v2_digest_differs_from_v1_and_consumer_rejects_legacy_frames() -> None:
    """Schema v2 must never reinterpret the former flags-bearing v1 identity."""
    evidence = canonical_tick_stream((_TICK,))
    legacy_digest = hashlib.sha256(bytes.fromhex(_LEGACY_V1_GOLDEN_HEX)).hexdigest()
    assert evidence.digest != legacy_digest

    with pytest.raises(TickAttestationError, match="attestation identity was substituted"):
        verify_attestation_frames(
            (
                _frame("START", actual={"model": 4}, schema_version=1),
                _frame("END", count=1, digest=legacy_digest, schema_version=1),
            ),
            attempt_id="attempt-1",
            reservation_sha256="a" * 64,
            expected_ticks=(_TICK,),
            expected_actual={"model": 4},
            requested_model=4,
            expected_observations=(),
        )


def test_rotating_journal_reads_same_day_append_and_zero_based_midnight_files(tmp_path) -> None:
    first, second = (datetime(2026, 8, day).date() for day in (19, 20))
    days = iter((first, first, second, second))
    paths = {first: tmp_path / "20260819.log", second: tmp_path / "20260820.log"}
    paths[first].write_bytes(b"before\n")
    journal = RotatingJournal(paths.__getitem__, local_date=lambda: next(days))

    journal.begin()
    paths[first].write_bytes(b"before\nsame-day\n")
    assert journal.read_bytes() == b"same-day\n"
    paths[second].write_bytes(b"midnight\n")
    assert journal.read_bytes() == b"same-day\nmidnight\n"


def test_rotating_journal_replace_reads_full_same_day_replacement(tmp_path) -> None:
    first, second = (datetime(2026, 8, day).date() for day in (19, 20))
    current = [first]
    paths = {first: tmp_path / "20260819.log", second: tmp_path / "20260820.log"}
    paths[first].write_bytes(b"preexisting\n")
    journal = RotatingJournal(
        paths.__getitem__, local_date=lambda: current[0], journal_mode="replace"
    )

    journal.begin()
    paths[first].write_bytes(b"RTB_ATTEST|START\nRTB_ATTEST|END\n")

    assert journal.read_bytes() == b"RTB_ATTEST|START\nRTB_ATTEST|END\n"
    current[0] = second
    paths[second].write_bytes(b"midnight\n")
    assert journal.read_bytes() == b"RTB_ATTEST|START\nRTB_ATTEST|END\nmidnight\n"
    current[0] = first
    with pytest.raises(ValueError, match="date moved backwards"):
        journal.read_bytes()


def test_independent_observer_uses_rotating_journal_and_rejects_foreign_seals(tmp_path) -> None:
    first, second, third = (datetime(2026, 8, day).date() for day in (19, 20, 21))
    current = [first]
    paths = {day: tmp_path / f"{day:%Y%m%d}.log" for day in (first, second, third)}
    journal = RotatingJournal(paths.__getitem__, local_date=lambda: current[0])
    observer = IndependentRunObserver(
        journal, lambda *_args: (), "EURUSD", -1, "a" * 64, "attempt-1", 4, ()
    )
    observer.begin()
    paths[first].write_text(_frame("START") + "\n", encoding="utf-8")
    current[0] = second
    paths[second].write_text(
        _frame("END", observations=[]) + "\n"
        + _frame("START", attempt_id="foreign") + "\n"
        + _frame("END", attempt_id="foreign", observations=[]) + "\n",
        encoding="utf-8",
    )
    current[0] = third
    paths[third].write_text("later\n", encoding="utf-8")

    assert observer.frames() == (_frame("START"), _frame("END", observations=[]))
    assert not journal_attestation_ready(
        (_frame("START", attempt_id="foreign") + "\n"
         + _frame("END", attempt_id="foreign", observations=[]) + "\n").encode(),
        attempt_id="attempt-1",
        reservation_sha256="a" * 64,
    )


def test_independent_observer_uses_owned_journal_and_copy_ticks_range(tmp_path) -> None:
    scoped_tick = _tick_at(datetime(2025, 1, 1, tzinfo=UTC))
    stream = canonical_tick_stream((scoped_tick,))
    observation = DependencyObservation(
        "EMA",
        "H1",
        "2025-01-01T00:00:00",
        "2025-01-01T01:00:00",
        True,
        "2025-01-01T01:00:00",
        20,
    )
    start = _frame(
        "START",
        run_inputs={
            "parameters_json": '{"period":20}',
            "period": "H1",
            "window_from_utc": "2025-01-01T00:00:00+00:00",
            "window_to_utc": "2025-01-02T00:00:00+00:00",
        },
    )
    end = _frame(
        "END",
        count=stream.count,
        digest=stream.digest,
        observations=[observation.canonical_payload()],
    )
    journal = tmp_path / "tester.log"
    journal.write_text("before\n", encoding="utf-8")
    progress_calls: list[tuple[str, object]] = []

    class Progress:
        def begin(self, **kwargs: object) -> None:
            progress_calls.append(("begin", kwargs))

        def advance(self, completed: int, **kwargs: object) -> None:
            progress_calls.append(("advance", (completed, kwargs)))

    observer = IndependentRunObserver(
        journal,
        lambda *_args: (dataclasses.asdict(scoped_tick),),
        "EURUSD",
        -1,
        "a" * 64,
        "attempt-1",
        4,
        (("EMA", "H1", 14),),
        progress=Progress(),
        progress_activity_id="attempt-1:attestation",
    )
    observer.begin()
    with journal.open("a", encoding="utf-8") as handle:
        handle.write(start + "\n" + end + "\n")
    observed_stream, observations = observer.verify()
    assert observed_stream == stream
    assert observations == (observation,)
    assert progress_calls == [
        ("begin", {
            "activity_id": "attempt-1:attestation:1",
            "phase": "INDEPENDENT_TICK_EVIDENCE",
            "unit": "canonical_ticks",
            "total_units": None,
        }),
        ("advance", (1, {"total_units": 1})),
    ]


def test_stream_evidence_retains_only_bounded_utc_day_bid_ask_extrema() -> None:
    start = datetime(2025, 1, 1, 1, 59, 59, tzinfo=UTC)
    evidence = canonical_tick_stream((
        dataclasses.replace(_tick_at(start), bid=1.2, ask=1.3),
        dataclasses.replace(_tick_at(start + timedelta(days=1)), bid=1.1, ask=1.4),
    ))

    assert evidence.payload is not None
    assert evidence.daily_bid_extrema == (
        attestation.DailyBidExtrema("2025-01-01", 1.2, 1.2, 1.3, 1.3),
        attestation.DailyBidExtrema("2025-01-02", 1.1, 1.1, 1.4, 1.4),
    )



def test_complete_content_mismatch_has_payload_free_market_divergence(tmp_path) -> None:
    tick = dataclasses.replace(_tick_at(datetime(2025, 1, 1, tzinfo=UTC)), bid=1.2, ask=1.3)
    observation = DependencyObservation(
        "EMA", "H1", "2025-01-01T00:00:00", "2025-01-01T01:00:00",
        True, "2025-01-01T01:00:00", 20,
    )
    journal = tmp_path / "tester.log"
    journal.write_text(
        _frame("START", run_inputs={
            "window_from_utc": "2025-01-01T00:00:00+00:00",
            "window_to_utc": "2025-01-02T00:00:00+00:00",
        }) + "\n" + _frame(
            "END", count=1, digest="0" * 64,
            observations=[observation.canonical_payload()], daily_bid_extrema=[{
                "day": "2025-01-01", "bid_min": 1.0, "bid_max": 1.2,
                "ask_min": 1.1, "ask_max": 1.3,
            }],
        ) + "\n", encoding="utf-8",
    )
    observer = IndependentRunObserver(
        journal, lambda *_args: (dataclasses.asdict(tick),), "EURUSD", -1,
        "a" * 64, "attempt-1", 4, (("EMA", "H1", 14),), journal_mode="replace",
    )
    observer.begin()

    with pytest.raises(attestation.ValidMarketDivergence) as raised:
        observer.verify()

    evidence = raised.value.evidence
    assert raised.value.observations == (observation,)
    assert evidence.source.payload is None and evidence.independent.payload is None
    assert evidence.reachability[0].envelopes() == (
        (1.0, 1.2), (1.2, 1.2), (1.1, 1.3), (1.3, 1.3),
    )


def test_content_mismatch_with_incomplete_observations_is_hard_invalid(tmp_path) -> None:
    tick = dataclasses.replace(_tick_at(datetime(2025, 1, 1, tzinfo=UTC)), bid=1.2, ask=1.3)
    journal = tmp_path / "tester.log"
    journal.write_text(
        _frame("START", run_inputs={
            "window_from_utc": "2025-01-01T00:00:00+00:00",
            "window_to_utc": "2025-01-02T00:00:00+00:00",
        }) + "\n" + _frame(
            "END", count=1, digest="0" * 64, observations=[], daily_bid_extrema=[{
                "day": "2025-01-01", "bid_min": 1.0, "bid_max": 1.2,
                "ask_min": 1.1, "ask_max": 1.3,
            }],
        ) + "\n", encoding="utf-8",
    )
    observer = IndependentRunObserver(
        journal, lambda *_args: (dataclasses.asdict(tick),), "EURUSD", -1,
        "a" * 64, "attempt-1", 4, (("EMA", "H1", 14),), journal_mode="replace",
    )
    observer.begin()

    with pytest.raises(TickAttestationError, match="dependency plan differs or lacks warm-up"):
        observer.verify()


@pytest.mark.parametrize("extrema", (None, [], [{"day": "2025-01-01"}]))
def test_mismatch_without_complete_daily_extrema_remains_hard_invalid(tmp_path, extrema) -> None:
    tick = _tick_at(datetime(2025, 1, 1, tzinfo=UTC))
    end = {"count": 1, "digest": "0" * 64, "observations": []}
    end["daily_bid_extrema"] = extrema
    journal = tmp_path / "tester.log"
    journal.write_text(
        _frame("START", run_inputs={
            "window_from_utc": "2025-01-01T00:00:00+00:00",
            "window_to_utc": "2025-01-02T00:00:00+00:00",
        }) + "\n" + _frame("END", **end) + "\n", encoding="utf-8",
    )
    observer = IndependentRunObserver(
        journal, lambda *_args: (dataclasses.asdict(tick),), "EURUSD", -1,
        "a" * 64, "attempt-1", 4, (), journal_mode="replace",
    )
    observer.begin()

    with pytest.raises(TickAttestationError):
        observer.verify()


@pytest.mark.parametrize(
    ("symbol", "owned_count", "owned_digest", "expected_delta"),
    (
        ("EURUSD", 2, None, "+1"),
        ("EURUSD", 0, None, "-1"),
        ("GBPJPY", 1, "0" * 64, "+0"),
    ),
)
def test_attestation_mismatch_reports_safe_structured_evidence(
    tmp_path, symbol: str, owned_count: int, owned_digest: str | None, expected_delta: str
) -> None:
    tick = _tick_at(datetime(2025, 1, 1, tzinfo=UTC))
    independent = canonical_tick_stream((tick,))
    reported_digest = independent.digest if owned_digest is None else owned_digest
    start = _frame(
        "START",
        run_inputs={
            "window_from_utc": "2025-01-01T00:00:00+00:00",
            "window_to_utc": "2025-01-02T00:00:00+00:00",
        },
    )
    journal = tmp_path / f"{symbol}.log"
    journal.write_text(
        start
        + "\n"
        + _frame(
            "END", count=owned_count, digest=reported_digest, observations=[],
            daily_bid_extrema=[dataclasses.asdict(item) for item in independent.daily_bid_extrema],
        )
        + "\n",
        encoding="utf-8",
    )
    observer = IndependentRunObserver(
        journal,
        lambda *_args: (dataclasses.asdict(tick),),
        symbol,
        -1,
        "a" * 64,
        "attempt-1",
        4,
        (),
        journal_mode="replace",
    )
    observer.begin()

    with pytest.raises(TickAttestationError) as caught:
        observer.verify()

    if owned_count == 1:
        assert isinstance(caught.value, attestation.ValidMarketDivergence)
    else:
        assert str(caught.value) == (
            "owned MQL stream differs from CopyTicksRange "
            f"(owned_count={owned_count}, independent_count=1, "
            f"count_delta={expected_delta}, owned_digest={reported_digest}, "
            f"independent_digest={independent.digest})"
        )
    assert all(
        field not in str(caught.value)
        for field in ("bid=", "ask=", "last=", "volume=", "volume_real=", "price=")
    )


def test_25_aug_count_divergence_still_fails_when_digest_fields_match(tmp_path) -> None:
    """Excluding opaque flags must not admit the 25-Aug missing-tick incident."""
    owned_count = 363_507_535
    independent_count = 363_454_567
    digest = "a" * 64
    journal = tmp_path / "GBPJPY.log"
    journal.write_text(
        _frame(
            "START",
            run_inputs={
                "window_from_utc": "2025-01-01T00:00:00+00:00",
                "window_to_utc": "2025-01-02T00:00:00+00:00",
            },
        )
        + "\n"
        + _frame("END", count=owned_count, digest=digest, observations=[])
        + "\n",
        encoding="utf-8",
    )
    observer = IndependentRunObserver(
        journal,
        IndependentTickEvidenceReader(
            lambda *_args: TickStreamEvidence(None, independent_count, digest)
        ),
        "GBPJPY",
        -1,
        "a" * 64,
        "attempt-1",
        4,
        (),
        journal_mode="replace",
    )
    observer.begin()

    with pytest.raises(TickAttestationError) as caught:
        observer.verify()

    assert (
        f"owned_count={owned_count}, independent_count={independent_count}, "
        "count_delta=+52968"
    ) in str(caught.value)


def test_independent_observer_waits_for_delayed_end_frame() -> None:
    start = _frame("START")
    end = _frame("END", count=0, digest=canonical_tick_stream(()).digest, observations=[])

    class DelayedJournal:
        def __init__(self) -> None:
            self.reads = 0

        def read_bytes(self) -> bytes:
            self.reads += 1
            if self.reads == 1:
                return (start + "\n").encode()
            return (start + "\n" + end + "\n").encode()

    journal = DelayedJournal()
    observer = IndependentRunObserver(
        journal,
        lambda *_args: (),
        "EURUSD",
        -1,
        "a" * 64,
        "attempt-1",
        4,
        (),
    )
    observer.begin(b"")

    observed_start, observed_end = observer.observed_payloads()
    assert (observed_start["event"], observed_end["event"]) == ("START", "END")
    assert journal.reads == 2


def test_independent_observer_decodes_owned_mt5_utf16_journal(tmp_path) -> None:
    start = _frame("START")
    end = _frame("END", count=0, digest=canonical_tick_stream(()).digest, observations=[])
    journal = tmp_path / "tester.log"
    journal.write_bytes((start + "\n" + end + "\n").encode("utf-16-le"))
    observer = IndependentRunObserver(
        journal,
        lambda *_args: (),
        "EURUSD",
        -1,
        "a" * 64,
        "attempt-1",
        4,
        (),
        journal_mode="replace",
    )
    observer.begin()

    observed_start, observed_end = observer.observed_payloads()
    assert (observed_start["event"], observed_end["event"]) == ("START", "END")


def test_independent_observer_derives_inputs_only_after_tick_stream_proof(tmp_path) -> None:
    start_utc = datetime(2025, 1, 1, tzinfo=UTC)
    end_utc = datetime(2025, 1, 2, tzinfo=UTC)
    tick = _tick_at(start_utc)
    stream = canonical_tick_stream((tick,))
    start = _frame(
        "START",
        actual={
            "account_margin_mode": 2,
            "inputs": {"FastPeriod": 9},
            "period": 15,
            "sessions": [[1, 0, 86400]],
            "symbol": "EURUSD",
            "terminal_build": 6090,
        },
    )
    end = _frame("END", count=1, digest=stream.digest, observations=[])
    journal = tmp_path / "tester.log"
    journal.write_text(start + "\n" + end + "\n", encoding="utf-8")
    expected = EffectiveRunInputs(
        "M15", '{"FastPeriod":9}', start_utc.isoformat(), end_utc.isoformat()
    )
    observer = IndependentRunObserver(
        journal,
        lambda *_args: (dataclasses.asdict(tick),),
        "EURUSD",
        -1,
        "a" * 64,
        "attempt-1",
        4,
        (),
        journal_mode="replace",
        expected_inputs=expected,
    )
    observer.begin()

    assert observer.effective_inputs() == expected


def test_replacement_journal_selects_only_exact_attempt_frames(tmp_path) -> None:
    exact = (_frame("START"), _frame("END", observations=[]))
    foreign = (
        _frame("START", attempt_id="foreign"),
        _frame("END", attempt_id="foreign", observations=[]),
    )
    journal = tmp_path / "tester.log"
    journal.write_text("\n".join((*foreign, *exact)) + "\n", encoding="utf-8")
    observer = IndependentRunObserver(
        journal,
        lambda *_args: (),
        "EURUSD",
        -1,
        "a" * 64,
        "attempt-1",
        4,
        (),
        journal_mode="replace",
    )
    observer.begin()

    assert observer.frames() == exact


def test_transport_v3_extrema_reconstructs_logical_v2_pair_at_utf16_budget() -> None:
    start = _frame("START")
    extrema = [
        ("2025-01-01", 0.0, -0.0, 1.25, 2.5),
        ("2025-01-02", -1.5, 3.0, 4.0, 5.0),
    ]
    chunks = []
    for index, (day, bid_min, bid_max, ask_min, ask_max) in enumerate(extrema):
        chunks.append("RTB_ATTEST|" + json.dumps({
            "attempt_id": "attempt-1", "reservation_sha256": "a" * 64,
            "event": "DAILY_EXTREMA", "schema_version": 3, "index": index, "day": day,
            "bid_min": struct.pack(">d", bid_min).hex(),
            "bid_max": struct.pack(">d", bid_max).hex(),
            "ask_min": struct.pack(">d", ask_min).hex(),
            "ask_max": struct.pack(">d", ask_max).hex(),
        }, sort_keys=True, separators=(",", ":")))
    compact_end = "RTB_ATTEST|" + json.dumps({
        "attempt_id": "attempt-1", "reservation_sha256": "a" * 64,
        "event": "END", "schema_version": 3, "count": 0,
        "digest": canonical_tick_stream(()).digest, "domain": "rtb.tester.attestation",
        "observations": [],
        "daily_extrema_count": len(chunks),
    }, sort_keys=True, separators=(",", ":"))
    raw = ("\n".join([start, *chunks, compact_end]) + "\n").encode("utf-16-le")

    logical_start, logical_end = reconstruct_owned_attestation(
        raw, attempt_id="attempt-1", reservation_sha256="a" * 64,
    )
    end = json.loads(logical_end.removeprefix("RTB_ATTEST|"))
    assert json.loads(logical_start.removeprefix("RTB_ATTEST|"))["schema_version"] == 2
    assert end["schema_version"] == 2
    assert end["daily_bid_extrema"] == [
        {"day": day, "bid_min": bid_min, "bid_max": bid_max,
         "ask_min": ask_min, "ask_max": ask_max}
        for day, bid_min, bid_max, ask_min, ask_max in extrema
    ]
    assert journal_attestation_ready(raw, attempt_id="attempt-1", reservation_sha256="a" * 64)
    assert all(
        len(frame) <= attestation._MQL_JOURNAL_PRINT_BUDGET
        for frame in chunks + [compact_end]
    )


def test_transport_v3_2048_days_reconstructs_for_all_consumers(tmp_path) -> None:
    start = _frame("START", actual={"model": 4})
    chunks = []
    for index in range(2048):
        day = (datetime(2020, 1, 1) + timedelta(days=index)).date().isoformat()
        chunks.append("RTB_ATTEST|" + json.dumps({
            "attempt_id": "attempt-1", "reservation_sha256": "a" * 64,
            "event": "DAILY_EXTREMA", "schema_version": 3, "index": index, "day": day,
            "bid_min": "0000000000000000", "bid_max": "3ff0000000000000",
            "ask_min": "0000000000000000", "ask_max": "3ff0000000000000",
        }, sort_keys=True, separators=(",", ":")))
    compact_end = "RTB_ATTEST|" + json.dumps({
        "attempt_id": "attempt-1", "reservation_sha256": "a" * 64,
        "domain": "rtb.tester.attestation", "event": "END", "schema_version": 3,
        "count": 0, "digest": canonical_tick_stream(()).digest, "observations": [],
        "daily_extrema_count": len(chunks),
    }, sort_keys=True, separators=(",", ":"))
    raw_frames = (start, *chunks, compact_end)
    raw = ("\n".join(raw_frames) + "\n").encode("utf-16-le")
    logical = reconstruct_owned_attestation(
        raw, attempt_id="attempt-1", reservation_sha256="a" * 64
    )
    assert all(len(frame.encode("utf-8")) <= 4000 for frame in raw_frames)
    assert len(logical[1].encode("utf-8")) > 4000
    assert journal_attestation_ready(raw, attempt_id="attempt-1", reservation_sha256="a" * 64)
    verify_attestation_frames(
        logical, attempt_id="attempt-1", reservation_sha256="a" * 64, expected_ticks=(),
        expected_actual={"model": 4}, requested_model=4, expected_observations=(),
    )
    journal = tmp_path / "agent.log"
    journal.write_bytes(raw)
    observer = attestation.IndependentRunObserver(
        journal, None, "EURUSD", -1, "a" * 64, "attempt-1", 4, (), before=b"",
    )
    assert observer.frames() == raw_frames
    assert tuple(observer.observed_payloads()) == tuple(
        canonical_attestation_frame(frame).payload for frame in logical
    )


def test_transport_corruptions_fail_closed_and_never_satisfy_readiness() -> None:
    start = _frame("START", actual={"model": 4})

    def frame(payload: dict[str, object]) -> str:
        return "RTB_ATTEST|" + json.dumps(payload, sort_keys=True, separators=(",", ":"))

    chunks = [
        frame({"attempt_id": "attempt-1", "reservation_sha256": "a" * 64,
               "event": "DAILY_EXTREMA", "schema_version": 3, "index": index,
               "day": f"2025-01-0{index + 1}", "bid_min": "0000000000000000",
               "bid_max": "3ff0000000000000", "ask_min": "0000000000000000",
               "ask_max": "3ff0000000000000"})
        for index in range(2)
    ]
    end = frame({"attempt_id": "attempt-1", "reservation_sha256": "a" * 64,
                 "domain": "rtb.tester.attestation", "event": "END", "schema_version": 3,
                 "count": 0, "digest": canonical_tick_stream(()).digest, "observations": [],
                 "daily_extrema_count": 2})

    def raw(values: list[str]) -> bytes:
        return ("\n".join(values) + "\n").encode("utf-16-le")

    def altered(chunk: int, **changes: object) -> str:
        payload = json.loads(chunks[chunk].removeprefix("RTB_ATTEST|"))
        payload.update(changes)
        return frame(payload)

    cases = [
        [start, *chunks, end[:-1]],  # truncated compact END
        [start, chunks[0], end],  # missing index
        [start, chunks[0], altered(1, index=0), end],  # duplicate index
        [start, chunks[0], altered(1, index=2), end],  # gapped index
        [start, chunks[1], chunks[0], end],  # out of order
        [start, start, *chunks, end],  # duplicate START
        [start, *chunks, end, end],  # duplicate END
        [start, altered(0, attempt_id="other"), chunks[1], end],  # mixed attempt
        [start, altered(0, reservation_sha256="b" * 64), chunks[1], end],  # mixed reservation
        [start, altered(0, schema_version=2), chunks[1], end],  # mixed schema
        [start, altered(0, day="2025-02-30"), chunks[1], end],  # invalid day
        [start, altered(0, bid_min="ABCDEF0123456789"), chunks[1], end],  # uppercase hex
        [start, altered(0, bid_min="000000000000000"), chunks[1], end],  # non-16 hex
        [start, altered(0, bid_min="7ff8000000000000"), chunks[1], end],  # NaN bits
        [start, altered(0, bid_min="7ff0000000000000"), chunks[1], end],  # Inf bits
        [start, *chunks, frame({
            **json.loads(end.removeprefix("RTB_ATTEST|")), "daily_extrema_count": 1,
        })],
        ["RTB_ATTEST_DIAG|{}"],  # DIAG-only
        ["RTB_TICK_SEGMENT|{\"event\":\"END\"}"],  # segment END-only
        ["<html>leftover</html>", start],  # leftover HTML with START-only
    ]
    for values in cases:
        assert not journal_attestation_ready(
            raw(values), attempt_id="attempt-1", reservation_sha256="a" * 64
        )


def test_capability_canary_requires_exact_length_and_identity() -> None:
    body = json.dumps({
        "schema": "rtb.attest-diag/v1", "event": "CAPABILITY",
        "attempt_id": "attempt-1", "reservation_sha256": "a" * 64,
    }, separators=(",", ":"))
    frame = "RTB_ATTEST_DIAG|" + body
    frame += " " * (attestation._MQL_JOURNAL_PRINT_BUDGET - len(frame))
    assert len(frame) == 4000
    assert attestation_capability_ready(
        (frame + "\n").encode("utf-16-le"), attempt_id="attempt-1", reservation_sha256="a" * 64
    )
    assert not attestation_capability_ready(
        (frame[:-1] + "\n").encode(), attempt_id="attempt-1", reservation_sha256="a" * 64
    )
    assert not attestation_capability_ready(
        (frame.replace("attempt-1", "foreign") + "\n").encode("utf-16-le"),
        attempt_id="attempt-1", reservation_sha256="a" * 64,
    )
    assert not attestation_capability_ready(
        (frame.replace("a" * 64, "b" * 64) + "\n").encode("utf-16-le"),
        attempt_id="attempt-1", reservation_sha256="a" * 64,
    )


def test_readiness_rejects_identity_matching_v2_end_stump_missing_required_fields() -> None:
    stump = "RTB_ATTEST|" + json.dumps({
        "attempt_id": "attempt-1", "reservation_sha256": "a" * 64,
        "event": "END", "schema_version": 2,
    }, sort_keys=True, separators=(",", ":"))
    raw = (_frame("START") + "\n" + stump + "\n").encode("utf-16-le")

    with pytest.raises(TickAttestationError, match="structural schema"):
        reconstruct_owned_attestation(raw, attempt_id="attempt-1", reservation_sha256="a" * 64)
    assert not journal_attestation_ready(
        raw, attempt_id="attempt-1", reservation_sha256="a" * 64,
    )


def test_diagnostics_are_utf16_scoped_and_never_admit_a_start_only_journal() -> None:
    start = _frame("START")
    diagnostic = (
        'RTB_ATTEST_DIAG|{"attempt_id":"attempt-1","reservation_sha256":"'
        + "a" * 64
        + '","schema":"rtb.attest-diag/v1","event":"END_FAILED","reason":"end_print_failed"}'
    )
    foreign = diagnostic.replace("attempt-1", "attempt-2")
    raw = (start + "\n" + diagnostic + "\n" + foreign + "\n").encode("utf-16-le")

    assert extract_attestation_diagnostics(
        raw, attempt_id="attempt-1", reservation_sha256="a" * 64
    ) == ("end_print_failed",)
    assert not journal_attestation_ready(
        raw, attempt_id="attempt-1", reservation_sha256="a" * 64
    )
    assert not journal_attestation_ready(
        (start + "\n").encode("utf-16-le"),
        attempt_id="attempt-1",
        reservation_sha256="a" * 64,
    )
    assert not journal_attestation_ready(
        (diagnostic + "\n").encode("utf-16-le"),
        attempt_id="attempt-1",
        reservation_sha256="a" * 64,
    )


def test_diagnostics_ignore_truncated_stumps_and_bound_reason_forwarding() -> None:
    long_reason = "x" * 200
    diagnostic = (
        'RTB_ATTEST_DIAG|{"attempt_id":"attempt-1","reservation_sha256":"'
        + "a" * 64
        + '","schema":"rtb.attest-diag/v1","event":"END_FAILED","reason":"' + long_reason + '"}'
    )
    truncated = 'RTB_ATTEST_DIAG|{"attempt_id":"attempt-1"'

    assert extract_attestation_diagnostics(
        (diagnostic + "\n" + truncated).encode(),
        attempt_id="attempt-1",
        reservation_sha256="a" * 64,
    ) == (long_reason[:64],)


def test_generated_mql_sha256_self_test_vectors_are_complete_and_match_expected_digests() -> None:
    source = mql_tick_attestation_source()
    initializer = re.search(
        r"string vectors\[5\]=\{(?P<body>.*?)\};", source, flags=re.DOTALL
    )
    assert initializer is not None
    body = initializer["body"]
    literals = re.findall(r'"([^"\\]*)"', body)
    assert re.fullmatch(r'\s*(?:"[^"\\]*"\s*,\s*){4}"[^"\\]*"\s*', body)
    assert not re.search(r',"\s*$', body, flags=re.MULTILINE)
    assert [len(value) for value in literals] == [3, 55, 56, 63, 64]
    assert [hashlib.sha256(value.encode("ascii")).hexdigest() for value in literals] == [
        "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad",
        "9f4390f8d30c2dd92ec9f095b65e2b9ae9b0a925a5258e241c9f1e910f734318",
        "b35439a4ac6f0948b6d6f9e3c6af0f5f590ce20f1bde7090ef7970686ec6738a",
        "7d3e74a05d7db15bce4ad9ec0658ea98e3f06eeecf16b4c6fff2da457ddc2f34",
        "ffe054fe7ae0cb6dc65c3af9b61d5209f439851db43d0ba5997337df154668eb",
    ]


def test_generated_mql_caps_the_exact_number_of_emitted_utc_day_segments() -> None:
    source = mql_tick_attestation_source()

    assert "return (g_wto-1)/86400000-g_wfrom/86400000+1;" in source
    assert "RTBSegmentCount()>2048" in source
    assert "(g_wto-g_wfrom)/86400000+2>2048" not in source

    day = 86_400_000

    def segment_count(start: int, end: int) -> int:
        return (end - 1) // day - start // day + 1
    assert segment_count(0, 2048 * day) == 2048
    assert segment_count(1, 2048 * day) == 2048
    assert segment_count(0, 2048 * day + 1) == 2049
    assert segment_count(1, 2048 * day + 1) == 2049


def test_generated_mql_uses_matching_explicit_grammar_and_runtime_authorities() -> None:
    source = mql_tick_attestation_source(
        {"Risk": "double", "Enabled": "bool"},
        dependencies=(MqlDependencyProbe("ema", "PERIOD_MN1", "ema_handle", 0, 1),),
    )
    assert "const uchar header[12]={0x52,0x54,0x42,0x54,0x49,0x43,0x4b,0,0,0,0,2}" in source
    assert "union RTBDoubleBits { double value; ulong bits; };" in source
    assert "RTBPushCanonicalTick" in source and source.count("RTBPushByte(1);") == 1
    assert "RTBPushU64(t.volume)" in source
    assert "RTBPushU32(t.flags)" not in source
    assert "bool RTBSHA256Final(string &hex)" in source
    assert "RTB_ATTEST_DIAG|" in source
    assert "g_rtb_end_attempted" in source
    assert "sha256_final_hex_len" in source
    assert "end_print_failed" in source
    end_source = source[source.index("bool RTBAttestationEnd()") :]
    assert "RTBDailyExtremaJson()" not in source
    assert "RTBDailyExtremaFrames()" in end_source
    assert "RTBHexDouble" in source and "daily_extrema_count" in end_source
    assert "RTBSHA256SelfTest" in source and "RTBCapabilityCanary" in source
    assert '"abc"' in source and "0x80000000" in source and "0xffffffff" in source
    assert all(f'"{"a" * size}"' in source for size in (55, 56, 63, 64))
    assert "RTBSave(saved)" in source and "RTBRestore(saved)" in source
    assert "RTBRestore(saved);return ok;" in source
    assert "SELFTEST_FAILED" in source and "RTBSelfTestFailedDiagnostic();return false;" in source
    assert source.index("RTBSelfTestFailedDiagnostic();return false;") < source.index(
        '"event\\\":\\\"START'
    )
    assert "(void)" not in source
    assert attestation._MQL_JOURNAL_PRINT_BUDGET == 4000
    assert "AccountInfoInteger(ACCOUNT_MARGIN_MODE)" in source
    assert "TerminalInfoInteger(TERMINAL_BUILD)" in source
    assert "RTBJson(_Symbol)" in source and "(int)_Period" in source
    assert "#define RTB_ALLOWED_TICK_FLAG_MASK 0x4FE" in source
    assert "(tick.flags&~RTB_ALLOWED_TICK_FLAG_MASK)!=0" in source
    assert "/*RTB_ALLOWED_TICK_FLAG_MASK*/" not in source
    assert "ArrayCopy(s.h,g_rtb_sha)" in source
    assert "RTB_TICK_SEGMENT|" in source and "rtb.tick-segment.multiset/v2" in source
    assert source.count('\\"schema_version\\":2}') == 1
    assert '\\"schema\\":\\"rtb.tick-segment-frame/v2\\"' in source
    assert all(f'"{name}"' in source for name in attestation.CANONICAL_TICK_FIELDS)
    assert '"rtb.tick-segment.field/"+g_snames[i]+"/v2"' in source
    assert "InpAttestationWindowStartMsc" in source and "2048" in source
    assert "RTBAttestationEnd()" in source and "observations_json" not in source
    assert "bool RTBReadDependency0(double &value)" in source
    assert "bool RTBObserveDependencies()" in source
    assert "RTBObserveDependencies();" in source
    assert "CopyBuffer(ema_handle,0,1,1,observed)!=1" in source
    assert "iTime(_Symbol,PERIOD_MN1,1)" in source and "TimeCurrent()" in source
    assert "iTime(_Symbol,PERIOD_MN1,1-1)" in source and "closed>decision" in source
    assert "TimeToStruct(value,parts)" in source and "TimeToString" not in source
    assert '\\"timeframe\\":\\"MN1\\"' in source and "PeriodSeconds" not in source
    m15_source = mql_tick_attestation_source(
        dependencies=(MqlDependencyProbe("ema", "PERIOD_M15", "ema_handle", 0, 1),)
    )
    assert "closed-opened!=900" in m15_source
    assert "!RTBObservationsReady()" in source and "g_rtb_seen0=true" in source
    assert (
        source.index("CopyBuffer(")
        < source.index("value=observed[0]")
        < source.index("g_rtb_seen0=true")
    )
    assert "Bars(_Symbol" not in source
    assert "RTBInputJson()" in source
    assert 'StringFormat("%.17g",Risk)' in source
    assert '(Enabled?"true":"false")' in source
    assert "SymbolInfoSessionTrade(_Symbol" in source
    assert "void RTBSHA256Transform()" in source
    assert "g_rtb_sha_total==ULONG_MAX" in source
    assert "ArrayResize(g_rtb_bytes,size+1)" not in source
    assert "uchar g_rtb_bytes[]" not in source

    with pytest.raises(TickAttestationError, match="dependency declaration"):
        mql_tick_attestation_source(
            dependencies=(MqlDependencyProbe("ema", "PERIOD_FAKE", "ema_handle", 0, 1),)
        )


def test_tick_stream_preserves_duplicate_order_and_volume_real_bits() -> None:
    other = dataclasses.replace(_TICK, time=2, time_msc=2000, bid=2.0)
    assert (
        canonical_tick_stream((_TICK, other, _TICK)).digest
        != canonical_tick_stream((_TICK, _TICK, other)).digest
    )
    assert canonical_tick_stream((_TICK, _TICK)).count == 2
    assert (
        canonical_tick_stream((_TICK,)).digest
        != canonical_tick_stream((dataclasses.replace(_TICK, volume_real=0.0),)).digest
    )


@pytest.mark.parametrize(
    "changes",
    [
        {"bid": float("nan")},
        {"ask": float("inf")},
        {"time_msc": -1},
        {"time": 2},
        {"volume": -1},
        {"volume": 1 << 64},
        {"flags": -1},
        {"flags": 1},
        {"flags": 0x100},
        {"flags": 0x200},
        {"flags": 0x800},
        {"flags": 1 << 32},
        {"time": True},
    ],
)
def test_tick_stream_refuses_nonfinite_range_and_time_coherence(changes: dict[str, object]) -> None:
    with pytest.raises(TickAttestationError):
        canonical_tick_stream((dataclasses.replace(_TICK, **changes),))


def test_tick_stream_accepts_official_volume_real_flag() -> None:
    assert canonical_tick_stream((dataclasses.replace(_TICK, flags=0x82),)).count == 1


@pytest.mark.parametrize("flags", [0x400, 0x486])
def test_opaque_mt5_service_flag_is_validated_but_not_attested(flags: int) -> None:
    """Model4 and CopyTicksRange may disagree on undocumented 0x400 metadata."""
    tick = TickRecord(1, 1000, 0.0, 0.0, 0.0, 0, 0.0, flags)
    expected = canonical_tick_stream((tick,))
    rows = _numpy_tick_rows(1)
    rows["flags"] = flags

    fast = attestation._canonical_numpy_tick_stream(rows)
    accumulator = CanonicalNumpyTickAccumulator()
    accumulator.update(rows, start_msc=0, end_msc=2000)

    assert (fast.count, fast.digest) == (expected.count, expected.digest)
    assert (accumulator.evidence().count, accumulator.evidence().digest) == (
        expected.count,
        expected.digest,
    )


def test_tick_flags_are_outside_declared_attestation_scope() -> None:
    """Opaque flags are validated, but price-bearing evidence must define identity."""
    base = canonical_tick_stream((dataclasses.replace(_TICK, flags=0x86),))
    service = canonical_tick_stream((dataclasses.replace(_TICK, flags=0x486),))
    assert base.digest == service.digest


@pytest.mark.parametrize("flags", [0x100, 0x200, 0x800])
def test_unapproved_tick_flag_bits_remain_fail_closed_across_numpy_paths(
    flags: int,
) -> None:
    rows = _numpy_tick_rows(1)
    rows["flags"] = flags
    with pytest.raises(TickAttestationError, match="flags:undefined_bits"):
        attestation._canonical_numpy_tick_stream(rows)
    accumulator = CanonicalNumpyTickAccumulator()
    with pytest.raises(TickAttestationError, match="flags:undefined_bits"):
        accumulator.update(rows, start_msc=0, end_msc=2000)


@pytest.mark.parametrize(
    ("field", "value"),
    [("volume", -1), ("flags", 1 << 32)],
)
def test_numpy_tick_integer_domains_fail_closed_across_all_paths(
    field: str, value: int,
) -> None:
    from rtb.tester.mql_tick_reader import MqlTickCarryForward

    dtype = [
        (name, "i8" if name == field else kind)
        for name, kind in _NUMPY_TICK_DTYPE
    ]
    rows = np.zeros(1, dtype=dtype)
    rows["time"] = 1
    rows["time_msc"] = 1000
    rows["flags"] = 0x82
    rows[field] = value

    for consume in (
        lambda: attestation._canonical_numpy_tick_stream(rows),
        lambda: CanonicalNumpyTickAccumulator().update(rows, start_msc=0, end_msc=2000),
        lambda: MqlTickCarryForward().apply(rows),
    ):
        with pytest.raises(TickAttestationError, match=rf"{field}:integer_domain"):
            consume()


def test_copy_ticks_numpy_fast_path_is_byte_identical() -> None:
    np = pytest.importorskip("numpy")
    scoped_tick = _tick_at(datetime(2020, 1, 1, tzinfo=UTC), flags=0x82)
    rows = np.array(
        [(scoped_tick.time, 0.0, -0.0, 1.0, 2, scoped_tick.time_msc, 0x82, -0.0)],
        dtype=[
            ("time", "<i8"),
            ("bid", "<f8"),
            ("ask", "<f8"),
            ("last", "<f8"),
            ("volume", "<u8"),
            ("time_msc", "<i8"),
            ("flags", "<u4"),
            ("volume_real", "<f8"),
        ],
    )
    evidence = copy_ticks_range_evidence(
        lambda *_args: rows,
        symbol="EURUSD",
        start_utc=datetime(2020, 1, 1, tzinfo=UTC),
        end_utc=datetime(2020, 1, 2, tzinfo=UTC),
        selection_flags=-1,
    )
    assert evidence == canonical_tick_stream((scoped_tick,))
    accumulator = CanonicalNumpyTickAccumulator()
    accumulator.update(rows, start_msc=scoped_tick.time_msc, end_msc=scoped_tick.time_msc)
    assert accumulator.evidence().digest == evidence.digest


@pytest.mark.parametrize(
    ("field", "value", "category"),
    [
        ("time_msc", -1, "time_msc:negative"),
        ("time", 2, "time:incoherent"),
        ("flags", 1, "flags:undefined_bits"),
        ("bid", float("nan"), "bid:nonfinite"),
        ("ask", float("inf"), "ask:nonfinite"),
        ("last", float("-inf"), "last:nonfinite"),
        ("volume_real", float("nan"), "volume_real:nonfinite"),
    ],
)
def test_numpy_tick_paths_report_first_invalid_row_without_value(
    field: str,
    value: object,
    category: str,
) -> None:
    rows = _numpy_tick_rows()
    rows[field][1] = value
    expected = rf"row_index=1, field={category}\)"

    with pytest.raises(TickAttestationError, match=expected) as fast_error:
        attestation._canonical_numpy_tick_stream(rows)
    accumulator = CanonicalNumpyTickAccumulator()
    with pytest.raises(TickAttestationError, match=expected) as chunk_error:
        accumulator.update(rows, start_msc=-1, end_msc=2000)

    for error in (fast_error.value, chunk_error.value):
        assert "value=" not in str(error)
        assert "row is incomplete" not in str(error)


def test_numpy_tick_diagnostic_prefers_first_source_row_and_includes_block_offset() -> None:
    rows = _numpy_tick_rows(500_002)
    rows["ask"][500_001] = float("inf")

    with pytest.raises(
        TickAttestationError,
        match=r"row_index=500001, field=ask:nonfinite\)",
    ):
        attestation._canonical_numpy_tick_stream(rows)
    accumulator = CanonicalNumpyTickAccumulator()
    with pytest.raises(
        TickAttestationError,
        match=r"row_index=500001, field=ask:nonfinite\)",
    ):
        accumulator.update(rows, start_msc=0, end_msc=2000)

    earlier = _numpy_tick_rows()
    earlier["bid"][0] = float("nan")
    earlier["time_msc"][1] = -1
    with pytest.raises(TickAttestationError, match=r"row_index=0, field=bid:nonfinite\)"):
        attestation._canonical_numpy_tick_stream(earlier)


def test_numpy_tick_paths_preserve_valid_zero_rows_flags_duplicates_and_digest() -> None:
    rows = _numpy_tick_rows()
    zero_tick = TickRecord(1, 1000, 0.0, 0.0, 0.0, 0, 0.0, 0x82)
    expected = canonical_tick_stream((zero_tick, zero_tick))

    fast = attestation._canonical_numpy_tick_stream(rows)
    accumulator = CanonicalNumpyTickAccumulator()
    accumulator.update(rows, start_msc=0, end_msc=2000)

    assert (fast.count, fast.digest) == (expected.count, expected.digest)
    assert (accumulator.evidence().count, accumulator.evidence().digest) == (
        expected.count,
        expected.digest,
    )


def test_numpy_daily_extrema_matches_scalar_without_scalar_fallback(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    start = datetime(2024, 1, 1, tzinfo=UTC)
    ticks = (
        dataclasses.replace(_tick_at(start), bid=0.0, ask=-0.0),
        dataclasses.replace(_tick_at(start + timedelta(hours=1)), bid=-0.0, ask=0.0),
        dataclasses.replace(_tick_at(start + timedelta(days=1)), bid=4.0, ask=8.0),
        dataclasses.replace(_tick_at(start + timedelta(hours=2)), bid=0.0, ask=-0.0),
    )
    rows = np.array(
        [tuple(getattr(tick, name) for name, _dtype in _NUMPY_TICK_DTYPE) for tick in ticks],
        dtype=_NUMPY_TICK_DTYPE,
    )
    expected = canonical_tick_stream(ticks)
    ordered_ticks = (ticks[0], ticks[1], ticks[3], ticks[2])
    ordered_expected = canonical_tick_stream(ordered_ticks)
    monkeypatch.setattr(
        attestation._DailyBidExtremaAccumulator,
        "update",
        lambda *_args: pytest.fail("NumPy extrema fell back to per-tick Python"),
    )

    fast = attestation._canonical_numpy_tick_stream(rows)
    ordered_rows = np.array(
        [
            tuple(getattr(tick, name) for name, _dtype in _NUMPY_TICK_DTYPE)
            for tick in ordered_ticks
        ],
        dtype=_NUMPY_TICK_DTYPE,
    )
    accumulator = CanonicalNumpyTickAccumulator(progress_block_size=2)
    accumulator.update(
        ordered_rows[:1], start_msc=ordered_ticks[0].time_msc, end_msc=ordered_ticks[0].time_msc
    )
    accumulator.update(
        ordered_rows[1:], start_msc=ordered_ticks[1].time_msc, end_msc=ordered_ticks[-1].time_msc
    )
    chunked = accumulator.evidence()

    assert (fast.count, fast.digest, fast.daily_bid_extrema) == (
        expected.count,
        expected.digest,
        expected.daily_bid_extrema,
    )
    assert (chunked.count, chunked.digest, chunked.daily_bid_extrema) == (
        ordered_expected.count,
        ordered_expected.digest,
        ordered_expected.daily_bid_extrema,
    )
    zero_extrema = fast.daily_bid_extrema[0]
    assert struct.pack(">d", zero_extrema.bid_min) == struct.pack(">d", 0.0)
    assert struct.pack(">d", zero_extrema.bid_max) == struct.pack(">d", 0.0)
    assert struct.pack(">d", zero_extrema.ask_min) == struct.pack(">d", -0.0)
    assert struct.pack(">d", zero_extrema.ask_max) == struct.pack(">d", -0.0)


def test_numpy_daily_extrema_preserves_maximum_days_bound() -> None:
    start = datetime(2020, 1, 1, tzinfo=UTC)
    ticks = tuple(_tick_at(start + timedelta(days=index)) for index in range(2049))
    rows = np.array(
        [tuple(getattr(tick, name) for name, _dtype in _NUMPY_TICK_DTYPE) for tick in ticks],
        dtype=_NUMPY_TICK_DTYPE,
    )

    assert len(attestation._canonical_numpy_tick_stream(rows[:2048]).daily_bid_extrema) == 2048
    accumulator = CanonicalNumpyTickAccumulator()
    accumulator.update(rows[:2048], start_msc=ticks[0].time_msc, end_msc=ticks[2047].time_msc)
    assert len(accumulator.evidence().daily_bid_extrema) == 2048
    with pytest.raises(TickAttestationError, match="daily tick extrema bound would be exceeded"):
        attestation._canonical_numpy_tick_stream(rows)
    overflow = CanonicalNumpyTickAccumulator()
    with pytest.raises(TickAttestationError, match="daily tick extrema bound would be exceeded"):
        overflow.update(rows, start_msc=ticks[0].time_msc, end_msc=ticks[-1].time_msc)


def test_canonical_progress_follows_segments_and_counts_final_partial_block() -> None:
    rows = _numpy_tick_rows(5)
    rows["time_msc"] = [1000, 1001, 1002, 1003, 1004]
    rows["time"] = rows["time_msc"] // 1000

    class Segments:
        count = 0

        def update(self, _tick: TickRecord) -> None:
            self.count += 1

        def update_numpy(self, records: object, _times_msc: object) -> None:
            self.count += len(records)  # type: ignore[arg-type]

        def finish(self):
            return self

        def canonical_json(self) -> str:
            return "{}"

    segments = Segments()
    observed: list[tuple[int, int]] = []
    accumulator = CanonicalNumpyTickAccumulator(
        on_progress=lambda completed: observed.append((completed, segments.count)),
        progress_block_size=2,
    )
    accumulator._segments = segments

    accumulator.update(rows[:3], start_msc=1000, end_msc=1002)
    accumulator.update(rows[3:], start_msc=1003, end_msc=1004)
    assert observed == [(2, 2), (4, 4)]

    assert accumulator.evidence().count == 5
    assert observed == [(2, 2), (4, 4), (5, 5)]
    accumulator.evidence()
    assert observed == [(2, 2), (4, 4), (5, 5)]


def test_numpy_segment_evidence_is_bit_identical_to_tick_by_tick_reference(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    start = datetime(2024, 1, 1, tzinfo=UTC)
    end = datetime(2024, 1, 3, tzinfo=UTC)
    instants = (
        start,
        start + timedelta(hours=23, minutes=59),
        start + timedelta(days=1),
        start + timedelta(days=1, hours=12),
    )
    ticks = tuple(
        dataclasses.replace(
            _tick_at(instant, flags=0x82),
            bid=index + 0.25,
            ask=-(index + 0.5) if index % 2 else index + 0.5,
            last=index + 0.75,
            volume=index + 1,
            volume_real=-(index + 0.125) if index % 2 else index + 0.125,
        )
        for index, instant in enumerate(instants)
    )
    rows = np.array(
        [tuple(getattr(tick, name) for name, _dtype in _NUMPY_TICK_DTYPE) for tick in ticks],
        dtype=_NUMPY_TICK_DTYPE,
    )
    expected = build_tick_segment_evidence(
        ticks, symbol="GBPJPY", timeframe="H1", start_utc=start, end_utc=end
    )
    monkeypatch.setattr(
        CanonicalTickSegmentAccumulator,
        "update",
        lambda *_args: pytest.fail("NumPy segment evidence fell back to per-tick Python"),
    )
    accumulator = CanonicalNumpyTickAccumulator(progress_block_size=2)
    accumulator.configure_segments(
        symbol="GBPJPY", timeframe="H1", start_utc=start, end_utc=end
    )

    accumulator.update(
        rows[:3], start_msc=ticks[0].time_msc, end_msc=ticks[2].time_msc
    )
    accumulator.update(
        rows[3:], start_msc=ticks[3].time_msc, end_msc=ticks[3].time_msc
    )
    actual = accumulator.evidence()

    assert actual.segment_evidence_json == expected.canonical_json()
    assert (actual.count, actual.digest) == (
        canonical_tick_stream(ticks).count,
        canonical_tick_stream(ticks).digest,
    )


def test_frames_bind_canonical_identity_count_and_digest() -> None:
    signature = inspect.signature(verify_attestation_frames)
    assert signature.parameters["expected_actual"].default is inspect.Parameter.empty
    assert signature.parameters["requested_model"].default is inspect.Parameter.empty
    evidence = canonical_tick_stream((_TICK,))
    start = _frame("START", actual={"model": 4, "period": "H1"})
    end = _frame("END", count=evidence.count, digest=evidence.digest)
    verified = verify_attestation_frames(
        (start, end),
        attempt_id="attempt-1",
        reservation_sha256="a" * 64,
        expected_ticks=(_TICK,),
        expected_actual={"model": 4, "period": "H1"},
        requested_model=4,
        expected_observations=(),
    )
    assert verified == evidence


def test_copy_ticks_range_builds_independent_pinned_stream_once() -> None:
    calls: list[tuple[object, ...]] = []
    scoped_tick = _tick_at(datetime(2024, 1, 1, tzinfo=UTC))
    rows = np.array(
        [(scoped_tick.time, scoped_tick.time_msc, 0.0, -0.0, 1.0, 2, -0.0, 2)],
        dtype=[
            ("time", "<i8"),
            ("time_msc", "<i8"),
            ("bid", "<f8"),
            ("ask", "<f8"),
            ("last", "<f8"),
            ("volume", "<u8"),
            ("volume_real", "<f8"),
            ("flags", "<u4"),
        ],
    )

    def copy(*args: object) -> np.ndarray:
        calls.append(args)
        return rows

    start, end = datetime(2024, 1, 1, tzinfo=UTC), datetime(2024, 1, 2, tzinfo=UTC)
    evidence = copy_ticks_range_evidence(
        copy, symbol="EURUSD", start_utc=start, end_utc=end, selection_flags=-1
    )
    assert evidence == canonical_tick_stream((scoped_tick,))
    assert calls == [("EURUSD", start, end - timedelta(milliseconds=1), -1)]


@pytest.mark.parametrize("symbol", ["EURUSD", "GBPJPY"])
def test_end_exclusive_bounds_never_request_reserved_instant(symbol: str) -> None:
    declared_start = datetime(2024, 3, 10, 1, 59, 59, 999000, tzinfo=timezone(timedelta(hours=-5)))
    declared_end = datetime(2024, 3, 10, 3, 0, 0, tzinfo=timezone(timedelta(hours=-4)))
    calls: list[tuple[object, ...]] = []

    copy_ticks_range_evidence(
        lambda *args: calls.append(args) or [],
        symbol=symbol,
        start_utc=declared_start,
        end_utc=declared_end,
        selection_flags=-1,
    )

    provider_start, provider_end = calls[0][1:3]
    assert provider_start == datetime(2024, 3, 10, 6, 59, 59, 999000, tzinfo=UTC)
    assert provider_end == provider_start
    assert provider_end < declared_end.astimezone(UTC)


@pytest.mark.parametrize(
    ("start", "end"),
    [
        (datetime(2024, 1, 1, tzinfo=UTC), datetime(2024, 1, 1, tzinfo=UTC)),
        (datetime(2024, 1, 2, tzinfo=UTC), datetime(2024, 1, 1, tzinfo=UTC)),
        (
            datetime(2024, 1, 1, 0, 0, 0, 1, tzinfo=UTC),
            datetime(2024, 1, 1, 0, 0, 0, 1001, tzinfo=UTC),
        ),
    ],
)
def test_provider_bounds_reject_empty_invalid_or_submillisecond_windows(
    start: datetime, end: datetime
) -> None:
    with pytest.raises(TickAttestationError, match="bounds"):
        provider_inclusive_tick_bounds(start, end)


@pytest.mark.parametrize("flags", [0, 3, 0xFFFF, True])
def test_copy_ticks_range_refuses_nonofficial_selection_flags(flags: object) -> None:
    calls: list[object] = []
    with pytest.raises(TickAttestationError, match="selection_flags"):
        copy_ticks_range_evidence(
            lambda *args: calls.append(args),
            symbol="EURUSD",
            start_utc=datetime(2024, 1, 1, tzinfo=UTC),
            end_utc=datetime(2024, 1, 2, tzinfo=UTC),
            selection_flags=flags,  # type: ignore[arg-type]
        )
    assert calls == []


def test_server_window_refuses_ambiguous_iana_time_before_copy() -> None:
    calls: list[object] = []
    with pytest.raises(TickAttestationError, match="IANA"):
        copy_ticks_server_window_evidence(
            lambda *args: calls.append(args),
            symbol="EURUSD",
            start_local="2024-11-03T01:30:00",
            end_local="2024-11-03T02:30:00",
            server_timezone="America/New_York",
            selection_flags=-1,
        )
    assert calls == []


def test_server_window_reads_mt5_in_broker_server_wall_time() -> None:
    # MT5's Python API reads its bounds as broker-server wall time (measured
    # 2026-11-05: live tick = system UTC + 2 h), the same domain as the tester's
    # server dates, so the pinned local window is passed unshifted.
    calls: list[tuple[object, ...]] = []

    def reader(*args):
        calls.append(args)
        return []

    copy_ticks_server_window_evidence(
        reader,
        symbol="EURUSD",
        start_local="2025-01-01T00:00:00",
        end_local="2025-01-02T00:00:00",
        server_timezone="Etc/GMT-2",
        selection_flags=-1,
    )
    assert calls == [("EURUSD", datetime(2025, 1, 1, tzinfo=UTC),
                      datetime(2025, 1, 1, 23, 59, 59, 999000, tzinfo=UTC), -1)]


@pytest.mark.parametrize("seconds", [1_735_689_599, 1_735_776_001])
def test_copy_ticks_range_refuses_rows_outside_requested_scope(seconds: int) -> None:
    with pytest.raises(TickAttestationError, match="outside requested range"):
        copy_ticks_range_evidence(
            lambda *_args: [
                dataclasses.asdict(
                    dataclasses.replace(
                        _TICK,
                        time=seconds,
                        time_msc=seconds * 1000,
                    )
                )
            ],
            symbol="EURUSD",
            start_utc=datetime(2025, 1, 1, tzinfo=UTC),
            end_utc=datetime(2025, 1, 2, tzinfo=UTC),
            selection_flags=-1,
        )


def test_copy_ticks_range_refuses_opaque_prehashed_evidence() -> None:
    with pytest.raises(TickAttestationError, match="raw tick rows"):
        copy_ticks_range_evidence(
            lambda *_args: TickStreamEvidence(b"opaque", 1, "a" * 64),
            symbol="EURUSD",
            start_utc=datetime(2025, 1, 1, tzinfo=UTC),
            end_utc=datetime(2025, 1, 2, tzinfo=UTC),
            selection_flags=-1,
        )


@pytest.mark.parametrize("model,actual", [(0, {"model": 4}), (4, {"model": 0})])
def test_frames_refuse_non_model4_or_observed_runtime_drift(
    model: int, actual: dict[str, object]
) -> None:
    evidence = canonical_tick_stream((_TICK,))
    with pytest.raises(TickAttestationError):
        verify_attestation_frames(
            (_frame("START", actual=actual), _frame("END", count=1, digest=evidence.digest)),
            attempt_id="attempt-1",
            reservation_sha256="a" * 64,
            expected_ticks=(_TICK,),
            expected_actual={"model": 4},
            requested_model=model,
            expected_observations=(),
        )


@pytest.mark.parametrize(
    "frames",
    [
        (),
        (_frame("START", actual={}),),
        (_frame("START", actual={}), _frame("START", actual={})),
        (_frame("END", count=1, digest="0" * 64), _frame("START", actual={})),
        (_frame("START", actual={}), _frame("END", count=2, digest="0" * 64)),
        (_frame("START", actual={}, attempt_id="foreign"), _frame("END", count=1, digest="0" * 64)),
    ],
)
def test_frames_refuse_missing_duplicate_reordered_or_substituted(frames: tuple[str, ...]) -> None:
    with pytest.raises(TickAttestationError):
        verify_attestation_frames(
            frames,
            attempt_id="attempt-1",
            reservation_sha256="a" * 64,
            expected_ticks=(_TICK,),
            expected_actual={"model": 4},
            requested_model=4,
            expected_observations=(),
        )


def test_frames_normalize_noncanonical_json() -> None:
    evidence = canonical_tick_stream((_TICK,))
    noncanonical = "RTB_ATTEST|" + json.dumps(
        {
            "domain": "rtb.tester.attestation",
            "schema_version": 2,
            "event": "START",
            "attempt_id": "attempt-1",
            "reservation_sha256": "a" * 64,
            "actual": {"model": 4},
        }
    )
    assert (
        verify_attestation_frames(
            (noncanonical, _frame("END", count=1, digest=evidence.digest)),
            attempt_id="attempt-1",
            reservation_sha256="a" * 64,
            expected_ticks=(_TICK,),
            expected_actual={"model": 4},
            requested_model=4,
            expected_observations=(),
        )
        == evidence
    )


@pytest.mark.parametrize("symbol", ("EURUSD", "XAUUSD"))
def test_finite_mql_decimal_frames_share_canonical_admission_and_digest(
    tmp_path, symbol: str
) -> None:
    evidence = canonical_tick_stream((_TICK,))
    actual = {"model": 4, "symbol": symbol, "slippage": 5.0}
    canonical_start = _frame("START", actual=actual)
    mql_start = canonical_start.replace("5.0", "5.0000000000000000")
    end = _frame("END", count=1, digest=evidence.digest)

    parsed = canonical_attestation_frame(mql_start)
    assert parsed.line == canonical_start
    assert journal_attestation_ready(
        f"{mql_start}\n{end}\n".encode(),
        attempt_id="attempt-1",
        reservation_sha256="a" * 64,
    )
    journal = tmp_path / f"{symbol}.log"
    journal.write_text(f"{mql_start}\n{end}\n", encoding="utf-8")
    observer = IndependentRunObserver(
        journal,
        lambda *_args: (),
        symbol,
        -1,
        "a" * 64,
        "attempt-1",
        4,
        (),
        journal_mode="replace",
    )
    observer.begin()
    assert observer.observed_payloads()[0] == parsed.payload
    assert (
        verify_attestation_frames(
            (mql_start, end),
            attempt_id="attempt-1",
            reservation_sha256="a" * 64,
            expected_ticks=(_TICK,),
            expected_actual=actual,
            requested_model=4,
            expected_observations=(),
        )
        == evidence
    )


@pytest.mark.parametrize("invalid", ("NaN", "Infinity", "-Infinity"))
def test_nonfinite_transport_frames_fail_closed_across_consumers(invalid: str, tmp_path) -> None:
    start = _frame("START", actual={"model": 4}).replace("4", invalid, 1)
    end = _frame("END", count=1, digest=canonical_tick_stream((_TICK,)).digest)
    with pytest.raises(TickAttestationError):
        canonical_attestation_frame(start)
    assert not journal_attestation_ready(
        f"{start}\n{end}\n".encode(), attempt_id="attempt-1", reservation_sha256="a" * 64
    )
    journal = tmp_path / "invalid.log"
    journal.write_text(f"{start}\n{end}\n", encoding="utf-8")
    observer = IndependentRunObserver(
        journal,
        lambda *_args: (),
        "EURUSD",
        -1,
        "a" * 64,
        "attempt-1",
        4,
        (),
        journal_mode="replace",
    )
    observer.begin()
    with pytest.raises(TickAttestationError):
        observer.observed_payloads()
    with pytest.raises(TickAttestationError):
        verify_attestation_frames(
            (start, end),
            attempt_id="attempt-1",
            reservation_sha256="a" * 64,
            expected_ticks=(_TICK,),
            expected_actual={"model": 4},
            requested_model=4,
            expected_observations=(),
        )


def test_duplicate_transport_keys_fail_closed_across_consumers(tmp_path) -> None:
    start = _frame("START", actual={"model": 4}).removesuffix("}") + ',"event":"START"}'
    end = _frame("END", count=1, digest=canonical_tick_stream((_TICK,)).digest)
    with pytest.raises(TickAttestationError, match="duplicate"):
        canonical_attestation_frame(start)
    assert not journal_attestation_ready(
        f"{start}\n{end}\n".encode(), attempt_id="attempt-1", reservation_sha256="a" * 64
    )
    journal = tmp_path / "duplicate.log"
    journal.write_text(f"{start}\n{end}\n", encoding="utf-8")
    observer = IndependentRunObserver(
        journal,
        lambda *_args: (),
        "XAUUSD",
        -1,
        "a" * 64,
        "attempt-1",
        4,
        (),
        journal_mode="replace",
    )
    observer.begin()
    with pytest.raises(TickAttestationError, match="duplicate"):
        observer.observed_payloads()
    with pytest.raises(TickAttestationError, match="duplicate"):
        verify_attestation_frames(
            (start, end),
            attempt_id="attempt-1",
            reservation_sha256="a" * 64,
            expected_ticks=(_TICK,),
            expected_actual={"model": 4},
            requested_model=4,
            expected_observations=(),
        )


def test_finite_transport_normalization_does_not_hide_semantic_runtime_input_drift() -> None:
    evidence = canonical_tick_stream((_TICK,))
    start = _frame("START", actual={"model": 4, "slippage": 6.0000000000000000})
    end = _frame("END", count=1, digest=evidence.digest)
    with pytest.raises(TickAttestationError, match="runtime facts differ"):
        verify_attestation_frames(
            (start, end),
            attempt_id="attempt-1",
            reservation_sha256="a" * 64,
            expected_ticks=(_TICK,),
            expected_actual={"model": 4, "slippage": 5.0},
            requested_model=4,
            expected_observations=(),
        )


def test_end_binds_ordered_dependency_time_availability_and_warmup() -> None:
    observations = (
        DependencyObservation(
            "ema",
            "MN1",
            "2024-01-31T00:00:00",
            "2024-02-29T00:00:00",
            True,
            "2024-03-01T00:00:00",
            200,
        ),
        DependencyObservation(
            "atr",
            "M15",
            "2024-03-10T01:30:00",
            "2024-03-10T03:00:00",
            True,
            "2024-03-10T03:30:00",
            300,
        ),
    )
    evidence = canonical_tick_stream((_TICK,))
    end = _frame(
        "END",
        count=1,
        digest=evidence.digest,
        observations=[item.canonical_payload() for item in observations],
    )
    decoded = DependencyObservation(**json.loads(end.partition("|")[2])["observations"][0])
    assert decoded.canonical_payload() == observations[0].canonical_payload()
    assert (
        verify_attestation_frames(
            (_frame("START", actual={"model": 4}), end),
            attempt_id="attempt-1",
            reservation_sha256="a" * 64,
            expected_ticks=(_TICK,),
            expected_actual={"model": 4},
            requested_model=4,
            expected_observations=observations,
        )
        == evidence
    )
    with pytest.raises(TickAttestationError):
        verify_attestation_frames(
            (
                _frame("START", actual={"model": 4}),
                _frame(
                    "END",
                    count=1,
                    digest=evidence.digest,
                    observations=[
                        observations[1].canonical_payload(),
                        observations[0].canonical_payload(),
                    ],
                ),
            ),
            attempt_id="attempt-1",
            reservation_sha256="a" * 64,
            expected_ticks=(_TICK,),
            expected_actual={"model": 4},
            requested_model=4,
            expected_observations=observations,
        )


@pytest.mark.parametrize(
    "change",
    [
        {"indicator": "rsi"},
        {"timeframe": "M30"},
        {"source_open": "2023-12-31T23:00:00"},
        {"source_close": "2024-01-03T00:00:00"},
        {"available": False},
        {"source_close": ""},
        {"source_close": "2023-12-31T00:00:00"},
        {"decision_server_time": "2024-01-02T02:00:00"},
        {"available_warmup_bars": 199},
    ],
)
def test_end_refuses_each_substituted_dependency_axis(change: dict[str, object]) -> None:
    expected = DependencyObservation(
        "ema",
        "H1",
        "2024-01-01T00:00:00",
        "2024-01-02T00:00:00",
        True,
        "2024-01-02T01:00:00",
        200,
    )
    substituted = dataclasses.replace(expected, **change)
    evidence = canonical_tick_stream((_TICK,))
    with pytest.raises(TickAttestationError):
        verify_attestation_frames(
            (
                _frame("START", actual={"model": 4}),
                _frame(
                    "END",
                    count=1,
                    digest=evidence.digest,
                    observations=[substituted.canonical_payload()],
                ),
            ),
            attempt_id="attempt-1",
            reservation_sha256="a" * 64,
            expected_ticks=(_TICK,),
            expected_actual={"model": 4},
            requested_model=4,
            expected_observations=(expected,),
        )


@pytest.mark.parametrize("changed", [
    pytest.param((field, mixed), id=f"{field}-mixed={mixed}")
    for field in (*attestation.CANONICAL_TICK_FIELDS, "order", "missing", "independent_missing")
    for mixed in (False, True)
])
def test_market_divergence_preserves_field_localization(tmp_path, changed) -> None:
    changed, foreign_frames = changed
    start = datetime(2025, 1, 1, tzinfo=UTC)
    end = start + timedelta(days=2)
    ticks = tuple(dataclasses.replace(_tick_at(start), bid=price, ask=price + 0.1)
                  for price in (1.0, 1.5, 2.0))
    source = canonical_tick_stream(ticks)
    altered = list(ticks)
    if changed == "order":
        altered.reverse()
    elif changed not in {"missing", "independent_missing"}:
        value = getattr(altered[1], changed)
        updates = {changed: value + (1 if changed in {"time", "time_msc", "volume"} else 0.01)}
        if changed == "time":
            updates["time_msc"] = altered[1].time_msc + 1000
        altered[1] = dataclasses.replace(altered[1], **updates)
    else:
        altered[1] = dataclasses.replace(altered[1], last=3.0)
    independent = canonical_tick_stream(altered)
    segments = build_tick_segment_evidence(
        ticks, symbol="EURUSD", timeframe="H1", start_utc=start, end_utc=end)
    independent_segments = build_tick_segment_evidence(
        altered, symbol="EURUSD", timeframe="H1", start_utc=start, end_utc=end)
    independent = dataclasses.replace(
        independent, segment_evidence_json=(
            None if changed == "independent_missing" else independent_segments.canonical_json()))
    common = {"schema": "rtb.tick-segment-frame/v2", "attempt_id": "attempt-1",
              "reservation_sha256": "a" * 64}
    frames = [{**common, "event": "START", "symbol": "EURUSD", "period": 16385,
               "start_msc": int(start.timestamp() * 1000),
               "end_msc": int(end.timestamp() * 1000)}]
    for index, item in enumerate(segments.segments):
        frames.append({**common, "event": "SEGMENT", "index": index,
                       "start_msc": int(datetime.fromisoformat(item.start_utc).timestamp() * 1000),
                       "end_msc": int(datetime.fromisoformat(item.end_utc).timestamp() * 1000),
                       "count": item.count, "ordered_digest": item.ordered_digest,
                       "multiset_digest": item.multiset_digest, "fields": item.fields})
    frames.append({**common, "event": "END", "segments": len(segments.segments)})
    if foreign_frames:
        foreign = [{**frame, "attempt_id": "earlier-attempt", "reservation_sha256": "b" * 64}
                   for frame in frames]
        frames = [foreign[0], frames[0], *foreign[1:], *frames[1:]]
    journal = tmp_path / "localized.log"
    journal.write_text(
        _frame("START", actual={"inputs": {}, "period": 16385}) + "\n"
        + _frame("END", count=source.count, digest=source.digest, observations=[],
                 daily_bid_extrema=[dataclasses.asdict(x) for x in source.daily_bid_extrema])
        + "\n" + ("\n".join("RTB_TICK_SEGMENT|" + json.dumps(x) for x in frames)
                    if changed != "missing" else ""), encoding="utf-8")
    def read_independent(symbol, provider_start, provider_end, flags, timeframe):
        assert timeframe == "H1"  # The production observer must bind the observed period.
        return independent

    observer = IndependentRunObserver(
        journal, IndependentTickEvidenceReader(read_independent), "EURUSD", -1,
        "a" * 64, "attempt-1", 4, (), journal_mode="replace",
        expected_inputs=EffectiveRunInputs("H1", "{}", start.isoformat(), end.isoformat()))
    with pytest.raises(attestation.ValidMarketDivergence) as raised:
        observer.verify()
    evidence = raised.value.evidence
    assert evidence.source.digest == source.digest
    assert evidence.independent.digest == independent.digest
    assert evidence.source.digest != evidence.independent.digest
    assert evidence.source.daily_bid_extrema == evidence.independent.daily_bid_extrema
    assert evidence.source.payload is None and evidence.independent.payload is None
    assert evidence.independent.segment_evidence_json == independent.segment_evidence_json
    if changed in {"missing", "independent_missing"}:
        assert evidence.localization["status"] == "unavailable"
        assert evidence.localization["reason"] == "segment_evidence_unavailable"
        assert evidence.localization["segments"] == []
    else:
        assert evidence.source.segment_evidence_json == segments.canonical_json()
        assert evidence.localization["status"] == "localized"
        localized = evidence.localization["segments"]
        assert len(localized) == 1  # The empty, matching second day is not divergent.
        assert localized[0]["start_utc"] == "2025-01-01T00:00:00Z"
        assert localized[0]["end_utc"] == "2025-01-02T00:00:00Z"
        assert localized[0]["classification"] == (
            "REORDER" if changed == "order" else "FIELD_VALUE")
        expected = [] if changed == "order" else (["time", "time_msc"] if changed == "time"
                                                 else [changed])
        assert localized[0]["differing_fields"] == expected
