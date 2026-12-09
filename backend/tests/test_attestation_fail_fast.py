"""Fail-fast attestation using synthetic provider records only."""

import base64
import dataclasses
import hashlib
import io
import json
import sys
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from rtb.tester.attestation import (
    IndependentRunObserver,
    IndependentTickEvidenceReader,
    TickAttestationError,
    TickRecord,
    canonical_tick_stream,
)
from rtb.tester.process import copy_ticks_range_chunked
from rtb.tester.tick_divergence import build_tick_segment_evidence


@pytest.mark.parametrize("symbol", ["EURUSD", "GBPJPY"])
@pytest.mark.parametrize("mode", ["first", "last", "match", "count", "order"])
def test_first_divergent_segment_stops_independent_reader(tmp_path, symbol, mode):
    start = datetime(2025, 1, 1, 12, 34, tzinfo=UTC)
    end = datetime(2025, 1, 4, 8, 15, tzinfo=UTC)
    times = (start + timedelta(hours=1), start + timedelta(days=1),
             start + timedelta(days=2), end - timedelta(hours=1))
    ticks = [TickRecord(int(t.timestamp()), int(t.timestamp() * 1000), 1.0, 1.1,
                        1.2, 1, 1.0, 0xFE) for t in times]
    ticks.insert(1, dataclasses.replace(ticks[0], bid=1.5))
    segments = build_tick_segment_evidence(
        ticks, symbol=symbol, timeframe="H1", start_utc=start, end_utc=end)
    common = {"schema": "rtb.tick-segment-frame/v2", "attempt_id": "attempt-1",
              "reservation_sha256": "a" * 64}
    frames = [{**common, "event": "START", "symbol": symbol, "period": 16385,
               "start_msc": int(start.timestamp() * 1000),
               "end_msc": int(end.timestamp() * 1000)}]
    for index, segment in enumerate(segments.segments):
        frames.append({**common, "event": "SEGMENT", "index": index,
                       "start_msc": int(datetime.fromisoformat(
                           segment.start_utc.replace("Z", "+00:00")).timestamp() * 1000),
                       "end_msc": int(datetime.fromisoformat(
                           segment.end_utc.replace("Z", "+00:00")).timestamp() * 1000),
                       "count": segment.count, "ordered_digest": segment.ordered_digest,
                       "multiset_digest": segment.multiset_digest, "fields": segment.fields})
    frames.append({**common, "event": "END", "segments": len(segments.segments)})
    journal = tmp_path / "journal.log"
    journal.write_text("\n".join("RTB_TICK_SEGMENT|" + json.dumps(f) for f in frames))
    calls = []
    changed = list(ticks)
    if mode == "first":
        changed[0] = dataclasses.replace(changed[0], bid=9.0)
    elif mode == "last":
        changed[-1] = dataclasses.replace(changed[-1], ask=9.0)
    elif mode == "count":
        changed.pop(0)
    elif mode == "order":
        changed[0], changed[1] = changed[1], changed[0]

    def provider(_symbol, lower, upper, _flags):
        calls.append((lower, upper))
        return [dataclasses.asdict(t) for t in changed
                if lower.timestamp() * 1000 <= t.time_msc <= upper.timestamp() * 1000]

    def reader(symbol, lower, upper, flags, timeframe=None, *, owned_segments=None):
        options = {} if owned_segments is None else {"owned_segments": owned_segments}
        return copy_ticks_range_chunked(provider, symbol, lower, upper, flags,
                                        timeframe=timeframe, **options)

    owned = canonical_tick_stream(ticks)

    class Observer(IndependentRunObserver):
        def observed_payloads(self):
            return ({"run_inputs": {"window_from_utc": start.isoformat(),
                                    "window_to_utc": end.isoformat()}},
                    {"count": owned.count, "digest": owned.digest, "observations": []})

        def _verify_actual(self, start_payload):
            pass

    observer = Observer(journal, IndependentTickEvidenceReader(reader, True), symbol,
                        -1, "a" * 64, "attempt-1", 4, (),
                        expected_inputs=SimpleNamespace(period="H1"))
    if mode == "match":
        actual, observations = observer.verify()
        baseline = copy_ticks_range_chunked(provider, symbol, start,
                                            end - timedelta(milliseconds=1), -1, timeframe="H1")
        assert actual == baseline
        assert observations == ()
        assert len(calls) == len(segments.segments) + 1
    else:
        expected_index = len(segments.segments) - 1 if mode == "last" else 0
        with pytest.raises(
            TickAttestationError, match=f"first_divergent_segment={expected_index}"
        ) as exc:
            observer.verify()
        assert "9.0" not in str(exc.value)
        if mode == "first":
            assert "'bid'" in str(exc.value)
        if mode == "last":
            assert "'ask'" in str(exc.value)
        if mode == "order":
            assert "classification=ORDER" in str(exc.value)
        assert len(calls) == expected_index + 1
        if mode != "last":
            assert calls[0][1] < datetime(2025, 1, 2, tzinfo=UTC)


@pytest.mark.parametrize("corrupt", [False, True])
def test_probe_authenticates_stdin_evidence_before_reader(monkeypatch, capsys, corrupt):
    from rtb.tester import independent_tick_probe, process

    start = datetime(2025, 1, 1, tzinfo=UTC)
    end = start + timedelta(days=1)
    segments = build_tick_segment_evidence(
        (), symbol="EURUSD", timeframe="H1", start_utc=start, end_utc=end)
    payload = segments.canonical_json().encode()
    request, _ = process._canonical_tick_probe_request(
        "terminal.exe", "EURUSD", start, end - timedelta(milliseconds=1), -1, "H1", 30)
    request.update(owned_sha256=hashlib.sha256(payload).hexdigest(), owned_bytes=len(payload))
    encoded = base64.urlsafe_b64encode(json.dumps(request).encode()).decode()
    monkeypatch.setattr(sys, "stdin", SimpleNamespace(buffer=io.BytesIO(
        payload[:-1] + b"!" if corrupt else payload)))
    calls = []

    def read(*args, **kwargs):
        calls.append(kwargs["owned_segments"])
        return canonical_tick_stream(())

    monkeypatch.setattr(process, "_read_owned_tick_stream_in_process", read)
    code = independent_tick_probe.main([encoded])
    result = json.loads(capsys.readouterr().out)
    if corrupt:
        assert code == 2 and result["reason_code"] == "reader_failed" and not calls
    else:
        assert code == 0 and result["kind"] == "result" and calls == [segments]
