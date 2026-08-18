from __future__ import annotations

import dataclasses
import inspect
import json
from datetime import UTC, datetime

import numpy as np
import pytest

from rtb.tester.attestation import (
    TickAttestationError,
    TickRecord,
    canonical_tick_stream,
    copy_ticks_range_evidence,
    copy_ticks_server_window_evidence,
    mql_tick_attestation_source,
    verify_attestation_frames,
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
_GOLDEN_HEX = (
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
        "schema_version": 1,
    }
    payload.update(changes)
    return "RTB_ATTEST|" + json.dumps(payload, sort_keys=True, separators=(",", ":"))


def test_tick_stream_matches_normative_golden_bytes_and_preserves_signed_zero() -> None:
    evidence = canonical_tick_stream((_TICK,))
    assert evidence.payload.hex() == _GOLDEN_HEX
    assert evidence.count == 1


def test_generated_mql_uses_matching_explicit_grammar_and_runtime_authorities() -> None:
    source = mql_tick_attestation_source({"Risk": "double", "Enabled": "bool"})
    assert "const uchar header[12]={0x52,0x54,0x42,0x54,0x49,0x43,0x4b,0,0,0,0,1}" in source
    assert "union RTBDoubleBits { double value; ulong bits; };" in source
    assert "RTBPushByte(1); RTBPushI64((long)tick.time); RTBPushI64(tick.time_msc);" in source
    assert (
        "RTBPushU64(tick.volume); RTBPushDouble(tick.volume_real); RTBPushU32(tick.flags);"
    ) in source
    assert "CryptEncode(CRYPT_HASH_SHA256,g_rtb_bytes,key,digest)!=32" in source
    assert "AccountInfoInteger(ACCOUNT_MARGIN_MODE)" in source
    assert "TerminalInfoInteger(TERMINAL_BUILD)" in source
    assert "RTBJson(_Symbol)" in source and "(int)_Period" in source
    assert "(tick.flags&~0x7E)!=0" in source
    assert "ArrayCopy" not in source
    assert 'RTBInputJson()' in source
    assert 'DoubleToString(Risk,17)' in source
    assert '(Enabled?"true":"false")' in source
    assert 'SymbolInfoSessionTrade(_Symbol' in source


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
        {"flags": 1}, {"flags": 0x80}, {"flags": 0x82},
        {"flags": 1 << 32},
        {"time": True},
    ],
)
def test_tick_stream_refuses_nonfinite_range_and_time_coherence(changes: dict[str, object]) -> None:
    with pytest.raises(TickAttestationError):
        canonical_tick_stream((dataclasses.replace(_TICK, **changes),))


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
    )
    assert verified == evidence


def test_copy_ticks_range_builds_independent_pinned_stream_once() -> None:
    calls: list[tuple[object, ...]] = []
    rows = np.array(
        [(1, 1000, 0.0, -0.0, 1.0, 2, -0.0, 2)],
        dtype=[("time", "<i8"), ("time_msc", "<i8"), ("bid", "<f8"),
               ("ask", "<f8"), ("last", "<f8"), ("volume", "<u8"),
               ("volume_real", "<f8"), ("flags", "<u4")],
    )
    def copy(*args: object) -> np.ndarray:
        calls.append(args)
        return rows
    start, end = datetime(2024, 1, 1, tzinfo=UTC), datetime(2024, 1, 2, tzinfo=UTC)
    evidence = copy_ticks_range_evidence(
        copy, symbol="EURUSD", start_utc=start, end_utc=end, selection_flags=-1
    )
    assert evidence == canonical_tick_stream((_TICK,))
    assert calls == [("EURUSD", start, end, -1)]


@pytest.mark.parametrize("flags", [0, 3, 0xFFFF, True])
def test_copy_ticks_range_refuses_nonofficial_selection_flags(flags: object) -> None:
    calls: list[object] = []
    with pytest.raises(TickAttestationError, match="selection_flags"):
        copy_ticks_range_evidence(
            lambda *args: calls.append(args), symbol="EURUSD",
            start_utc=datetime(2024, 1, 1, tzinfo=UTC),
            end_utc=datetime(2024, 1, 2, tzinfo=UTC), selection_flags=flags,  # type: ignore[arg-type]
        )
    assert calls == []


def test_server_window_refuses_ambiguous_iana_time_before_copy() -> None:
    calls: list[object] = []
    with pytest.raises(TickAttestationError, match="IANA"):
        copy_ticks_server_window_evidence(
            lambda *args: calls.append(args), symbol="EURUSD",
            start_local="2024-11-03T01:30:00", end_local="2024-11-03T02:30:00",
            server_timezone="America/New_York",
            selection_flags=-1,
        )
    assert calls == []


@pytest.mark.parametrize("model,actual", [(0, {"model": 4}), (4, {"model": 0})])
def test_frames_refuse_non_model4_or_observed_runtime_drift(
    model: int, actual: dict[str, object]
) -> None:
    evidence = canonical_tick_stream((_TICK,))
    with pytest.raises(TickAttestationError):
        verify_attestation_frames(
            (_frame("START", actual=actual), _frame("END", count=1, digest=evidence.digest)),
            attempt_id="attempt-1", reservation_sha256="a" * 64,
            expected_ticks=(_TICK,), expected_actual={"model": 4}, requested_model=model,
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
            expected_actual={"model": 4}, requested_model=4,
        )


def test_frames_refuse_noncanonical_json() -> None:
    evidence = canonical_tick_stream((_TICK,))
    noncanonical = "RTB_ATTEST|" + json.dumps(
        {
            "domain": "rtb.tester.attestation",
            "schema_version": 1,
            "event": "START",
            "attempt_id": "attempt-1",
            "reservation_sha256": "a" * 64,
            "actual": {},
        }
    )
    with pytest.raises(TickAttestationError, match="canonical"):
        verify_attestation_frames(
            (noncanonical, _frame("END", count=1, digest=evidence.digest)),
            attempt_id="attempt-1",
            reservation_sha256="a" * 64,
            expected_ticks=(_TICK,),
            expected_actual={"model": 4}, requested_model=4,
        )
