import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from rtb.tester.backtest import make_owned_process_runner
from rtb.tester.diagnostic_runner import (
    authenticate_diagnostic_report,
    authenticate_diagnostic_runtime,
    diagnostic_expert_source,
    parse_diagnostic_frames,
)
from rtb.tester.tick_divergence import build_tick_segment_evidence


@pytest.mark.parametrize("quality", [None, "100%", "100% real ticks"])
@pytest.mark.parametrize("trades", [0, 1])
def test_owned_native_report_model_and_zero_trades(quality, trades):
    model_row = "" if quality is None else f"<tr><td>History Quality:</td><td>{quality}</td></tr>"
    metrics = "".join(f"<tr><td>{key}:</td><td>{value}</td></tr>" for key, value in (
        ("Total Net Profit", "0"), ("Gross Profit", "0"), ("Gross Loss", "0"),
        ("Profit Factor", "0"), ("Expected Payoff", "0"), ("Total Trades", str(trades)),
        ("Balance Drawdown Maximal", "0 (0%)")))
    header = "".join(f"<td>{name}</td>" for name in (
        "Time", "Deal", "Symbol", "Type", "Direction", "Volume", "Price", "Order",
        "Commission", "Swap", "Profit", "Balance", "Comment"))
    raw = ("<html><body><table><tr><td>Broker (Build 6182)</td></tr>"
           "<tr><td>Settings</td></tr>" + model_row
           + "<tr><td>Results</td></tr>" + metrics + "</table><table>"
           + "<tr><td>Orders</td></tr><tr>"
           + "".join(f"<td>{name}</td>" for name in (
               "Open Time", "Order", "Symbol", "Type", "Price", "S / L", "T / P", "State"))
           + "</tr><tr><td>Deals</td></tr><tr>" + header + "</tr></table></body></html>").encode()
    if quality == "100% real ticks" and trades == 0:
        authenticate_diagnostic_report(raw, terminal_build=6182)
    else:
        with pytest.raises(ValueError):
            authenticate_diagnostic_report(raw, terminal_build=6182)


def test_captured_native_report_without_model_fails_closed():
    report = Path(__file__).parent / "fixtures/tester_reports/real_backtest_report.htm"
    with pytest.raises(ValueError, match="cannot prove real-tick"):
        authenticate_diagnostic_report(report.read_bytes(), terminal_build=5833)


def test_owned_runner_accepts_frame_admission_at_journal_boundary(monkeypatch):
    captured = {}

    def construct(**kwargs):
        captured.update(kwargs)
        return object()

    monkeypatch.setattr("rtb.tester.backtest.process.OwnedProcessRunner", construct)
    admission = lambda raw: raw == b"complete"  # noqa: E731
    make_owned_process_runner(frame_admission=admission, owner_name="test")
    assert captured["journal_ready"] is admission
    assert captured["journal_ready"](b"complete")
    assert not captured["journal_ready"](b"incomplete")


@pytest.mark.parametrize("change", ["foreign", "unbound", "build", "not_tester", "duplicate"])
def test_runtime_frame_refuses_unbound_or_drifting_evidence(change):
    frame = {"schema": "rtb.diagnostic-runtime/v1", "attempt_id": "attempt-1",
             "reservation_sha256": "a" * 64, "terminal_build": 6000, "tester": 1}
    valid = ("RTB_DIAGNOSTIC_RUNTIME|" + json.dumps(frame) + "\n").encode()
    authenticate_diagnostic_runtime(valid, attempt_id="attempt-1",
                                    reservation_sha256="a" * 64, terminal_build=6000)
    if change == "duplicate":
        raw = valid + valid
    else:
        key, value = {"foreign": ("attempt_id", "foreign"),
                      "unbound": ("reservation_sha256", ""),
                      "build": ("terminal_build", 6001),
                      "not_tester": ("tester", 0)}[change]
        frame[key] = value
        raw = ("RTB_DIAGNOSTIC_RUNTIME|" + json.dumps(frame)).encode()
    with pytest.raises(ValueError):
        authenticate_diagnostic_runtime(raw, attempt_id="attempt-1",
                                        reservation_sha256="a" * 64, terminal_build=6000)


def test_diagnostic_expert_lifecycle_only_emits_segment_frames():
    source = diagnostic_expert_source()
    lifecycle = source[source.index("// BEGIN DIAGNOSTIC LIFECYCLE"):]
    assert "RTBSegmentInit()" in lifecycle
    assert "RTBSegmentTick(tick)" in lifecycle
    assert "RTBSegmentFinish()" in lifecycle
    assert "RTBAttestationEnd()" not in lifecycle
    assert "RTBDailyExtrema" not in lifecycle
    assert "OrderSend" not in lifecycle
    assert "tick.time_msc>=InpAttestationWindowEndMsc" in lifecycle
    assert 'RTB_DIAGNOSTIC_RUNTIME|' in lifecycle
    assert 'TerminalInfoInteger(TERMINAL_BUILD)' in lifecycle
    assert 'MQLInfoInteger(MQL_TESTER)' in lifecycle
    assert 'InpAttestationAttemptId' in lifecycle
    assert 'InpAttestationReservationSha256' in lifecycle


@pytest.mark.parametrize("symbol", ["EURUSD", "GBPJPY"])
def test_parse_complete_owned_frames_and_reject_foreign_frames(symbol):
    start = datetime(2024, 2, 28, 12, tzinfo=UTC)
    end = start + timedelta(days=2)
    evidence = build_tick_segment_evidence(
        (), symbol=symbol, timeframe="H1", start_utc=start, end_utc=end,
    )
    identity = {"schema": "rtb.tick-segment-frame/v2", "attempt_id": "attempt-1",
                "reservation_sha256": "a" * 64}
    def millis(text):
        return int(datetime.fromisoformat(text.replace("Z", "+00:00")).timestamp() * 1000)
    frames = [{**identity, "event": "START", "symbol": symbol, "period": 16385,
               "start_msc": millis(evidence.start_utc), "end_msc": millis(evidence.end_utc)}]
    for index, segment in enumerate(evidence.segments):
        frames.append({**identity, "event": "SEGMENT", "index": index,
                       "start_msc": millis(segment.start_utc), "end_msc": millis(segment.end_utc),
                       "count": segment.count, "ordered_digest": segment.ordered_digest,
                       "multiset_digest": segment.multiset_digest, "fields": segment.fields})
    frames.append({**identity, "event": "END", "segments": len(evidence.segments)})

    def encoded(items):
        return "\n".join("RTB_TICK_SEGMENT|" + json.dumps(item) for item in items).encode()

    def parse(items):
        return parse_diagnostic_frames(encoded(items), attempt_id="attempt-1",
                                       reservation_sha256="a" * 64, symbol=symbol,
                                       timeframe="H1", start_utc=start, end_utc=end)

    assert parse(frames) == evidence
    unbound = [{**frame, "reservation_sha256": "not-a-digest"} for frame in frames]
    with pytest.raises(ValueError):
        parse_diagnostic_frames(encoded(unbound), attempt_id="attempt-1",
                                reservation_sha256="not-a-digest", symbol=symbol,
                                timeframe="H1", start_utc=start, end_utc=end)
    duplicate_identity = encoded(frames).replace(
        b'"attempt_id": "attempt-1"',
        b'"attempt_id": "foreign", "attempt_id": "attempt-1"', 1,
    )
    with pytest.raises(ValueError):
        parse_diagnostic_frames(duplicate_identity, attempt_id="attempt-1",
                                reservation_sha256="a" * 64, symbol=symbol,
                                timeframe="H1", start_utc=start, end_utc=end)
    foreign = {**frames[1], "attempt_id": "foreign"}
    boolean_index = [*frames]
    boolean_index[2] = {**frames[2], "index": True}
    for invalid in (boolean_index, frames[:-1], frames + [frames[-1]], [*frames, foreign],
                    [frames[0], frames[1], frames[1], *frames[2:]]):
        with pytest.raises(ValueError):
            parse(invalid)
