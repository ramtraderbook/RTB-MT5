"""Strict segment frame admission for standalone diagnostics.

This module does not yet execute a terminal or establish process ownership.
"""

import json
import re
from datetime import datetime
from pathlib import Path

from rtb.native_report import _decode_report_bytes, _parse_html_rows, parse_report_bytes
from rtb.tester.attestation import (
    _parse_owned_tick_segments,
    _reject_nonfinite,
    _unique_object,
    decode_owned_journal,
    mql_tick_attestation_source,
)
from rtb.tester.tick_divergence import (
    CanonicalTickSegmentAccumulator,
    TickSegmentStreamEvidence,
    compare_tick_segment_evidence,
)


def diagnostic_expert_source() -> str:
    """Compose the canonical segment implementation and no-trade lifecycle."""
    template = Path(__file__).parents[3] / "mql5" / "diagnostics" / "TickSegments.mq5"
    lifecycle = template.read_text(encoding="utf-8")
    marker = "   if(!RTBSegmentInit()) return INIT_FAILED;"
    if lifecycle.count(marker) != 1:
        raise ValueError("diagnostic lifecycle initialization is unavailable")
    runtime = r'''   PrintFormat("RTB_DIAGNOSTIC_RUNTIME|{\"schema\":\"rtb.diagnostic-runtime/v1\","
               "\"attempt_id\":\"%s\",\"reservation_sha256\":\"%s\","
               "\"terminal_build\":%d,\"tester\":%d}",
               RTBJson(InpAttestationAttemptId),InpAttestationReservationSha256,
               TerminalInfoInteger(TERMINAL_BUILD),MQLInfoInteger(MQL_TESTER));
'''
    return mql_tick_attestation_source() + "\n" + lifecycle.replace(marker, marker + "\n" + runtime)


def authenticate_diagnostic_report(raw: bytes, *, terminal_build: int) -> None:
    """Authenticate report observations; a separately bound Model=4 config is required."""
    report = parse_report_bytes(raw)
    rows = _parse_html_rows(_decode_report_bytes(raw, path="diagnostic report"),
                            path="diagnostic report")
    sections = [i for i, row in enumerate(rows) if row == ["Settings"]]
    results = [i for i, row in enumerate(rows) if row == ["Results"]]
    if len(sections) != 1 or len(results) != 1 or sections[0] >= results[0]:
        raise ValueError("diagnostic report settings section is ambiguous")
    builds = [m.group(1) for row in rows[:sections[0]] for cell in row
              for m in re.finditer(r"\(Build ([0-9]+)\)", cell)]
    if type(terminal_build) is not int or builds != [str(terminal_build)]:
        raise ValueError("diagnostic report build differs from runtime build")
    qualities = [row[i + 1] for row in rows[sections[0] + 1:results[0]]
                 for i, cell in enumerate(row[:-1]) if cell == "History Quality:"]
    if (len(qualities) != 1
            or not re.fullmatch(r"(?:100|[0-9]{1,2})% real ticks", qualities[0])):
        raise ValueError("diagnostic report build cannot prove real-tick modelling")
    if report.metrics.total_trades != 0 or report.deals or report.orders:
        raise ValueError("diagnostic report contains trade activity")


def authenticate_diagnostic_runtime(
    raw: bytes, *, attempt_id: str, reservation_sha256: str, terminal_build: int,
) -> None:
    """Require one exact same-run tester/build observation from the owned journal."""
    if (not isinstance(attempt_id, str) or not attempt_id
            or not isinstance(reservation_sha256, str) or len(reservation_sha256) != 64
            or any(c not in "0123456789abcdef" for c in reservation_sha256)
            or type(terminal_build) is not int or terminal_build <= 0):
        raise ValueError("diagnostic runtime authority is malformed")
    prefix = "RTB_DIAGNOSTIC_RUNTIME|"
    frames = []
    for line in decode_owned_journal(raw).splitlines():
        if prefix not in line:
            continue
        if line.count(prefix) != 1:
            raise ValueError("diagnostic runtime frame is ambiguous")
        try:
            frames.append(json.loads(line.partition(prefix)[2], object_pairs_hook=_unique_object,
                                     parse_constant=_reject_nonfinite))
        except (TypeError, ValueError) as exc:
            raise ValueError("diagnostic runtime frame is malformed") from exc
    expected = {"schema": "rtb.diagnostic-runtime/v1", "attempt_id": attempt_id,
                "reservation_sha256": reservation_sha256, "terminal_build": terminal_build,
                "tester": 1}
    if (len(frames) != 1 or not isinstance(frames[0], dict)
            or type(frames[0].get("terminal_build")) is not int
            or type(frames[0].get("tester")) is not int or frames[0] != expected):
        raise ValueError("diagnostic runtime evidence differs from authority")


def parse_diagnostic_frames(
    raw: bytes, *, attempt_id: str, reservation_sha256: str, symbol: str,
    timeframe: str, start_utc: datetime, end_utc: datetime,
) -> TickSegmentStreamEvidence:
    """Admit exactly one complete, scoped sequence and no foreign segment frames."""
    if (not isinstance(reservation_sha256, str) or len(reservation_sha256) != 64
            or any(c not in "0123456789abcdef" for c in reservation_sha256)):
        raise ValueError("diagnostic reservation digest is malformed")
    expected = CanonicalTickSegmentAccumulator(
        symbol=symbol, timeframe=timeframe, start_utc=start_utc, end_utc=end_utc,
    ).finish()
    for line in decode_owned_journal(raw).splitlines():
        if "RTB_TICK_SEGMENT|" not in line:
            continue
        try:
            payload = json.loads(line.partition("RTB_TICK_SEGMENT|")[2])
            if not isinstance(payload, dict) or (
                payload.get("attempt_id"), payload.get("reservation_sha256")
            ) != (attempt_id, reservation_sha256):
                raise ValueError("foreign diagnostic segment frame")
            for key in ("period", "start_msc", "end_msc", "index", "count", "segments"):
                if key in payload and type(payload[key]) is not int:
                    raise ValueError("diagnostic frame integer is malformed")
        except (TypeError, json.JSONDecodeError) as exc:
            raise ValueError("malformed diagnostic segment frame") from exc
    result = _parse_owned_tick_segments(
        raw, attempt_id=attempt_id, reservation_sha256=reservation_sha256,
        symbol=symbol, timeframe=timeframe, start=start_utc, end=end_utc,
    )
    if not isinstance(result, TickSegmentStreamEvidence):
        raise ValueError("diagnostic segment evidence is unavailable")
    compare_tick_segment_evidence(expected, result)
    return result
