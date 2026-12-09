"""Strict segment frame admission for standalone diagnostics.

This module does not yet execute a terminal or establish process ownership.
"""

import hashlib
import json
import re
from datetime import date, datetime
from pathlib import Path

from rtb.native_report import _decode_report_bytes, _parse_html_rows, parse_report_bytes
from rtb.tester.attestation import (
    _parse_owned_tick_segments,
    _reject_nonfinite,
    _unique_object,
    decode_owned_journal,
    mql_tick_attestation_source,
)
from rtb.tester.process import OwnedProcessRunner
from rtb.tester.tick_divergence import (
    CanonicalTickSegmentAccumulator,
    TickSegmentStreamEvidence,
    compare_tick_segment_evidence,
)


class DiagnosticOwnedProcessRunner(OwnedProcessRunner):
    """Lock and bind the actual tester INI to this owned process tree."""

    def __init__(self, *, diagnostic_scope: dict, **kwargs):
        super().__init__(**kwargs)
        self.diagnostic_scope = dict(diagnostic_scope)
        self.diagnostic_config_evidence = None

    def run(self, command, *, cwd, timeout):
        from rtb.owned_process import (
            PostRunArtifactEvidence,
            SpawnOriginIdentity,
            owned_artifact_composite_sha256,
        )
        from rtb.tester.backtest import _locked_ex5

        self.diagnostic_config_evidence = None
        configs = [arg[8:] for arg in command if arg.startswith("/config:")]
        if len(configs) != 1:
            raise ValueError("diagnostic launch must name exactly one config")
        path = Path(configs[0])
        if path.resolve() != (Path(cwd) / "tester.ini").resolve():
            raise ValueError("diagnostic config is outside the generated job")
        with _locked_ex5(path) as locked_digest:
            digest = authenticate_diagnostic_config(path.read_bytes(), **self.diagnostic_scope)
            if digest != locked_digest:
                raise ValueError("diagnostic config differs from locked bytes")
            result = super().run(command, cwd=cwd, timeout=timeout)
            origin, artifacts = self.origin, self.artifact_evidence
            if (result.timed_out or result.exit_code != 0
                    or not isinstance(origin, SpawnOriginIdentity)
                    or not isinstance(artifacts, PostRunArtifactEvidence)
                    or origin.lease_sha256 != self.lease_sha256
                    or self.owned_composite_sha256 != owned_artifact_composite_sha256(
                        origin, artifacts)
                    or hashlib.sha256(path.read_bytes()).hexdigest() != digest):
                raise ValueError("diagnostic owned config evidence is unavailable or changed")
            self.diagnostic_config_evidence = {
                "config_sha256": digest, "origin_sha256": origin.canonical_sha256(),
                "owned_composite_sha256": self.owned_composite_sha256,
                "symbol": self.diagnostic_scope["symbol"],
                "timeframe": self.diagnostic_scope["timeframe"],
                "start": self.diagnostic_scope["start"].isoformat(),
                "end": self.diagnostic_scope["end"].isoformat(), "model": 4,
            }
            return result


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
    if not report.orders_evidence_complete:
        raise ValueError("diagnostic report cannot prove absence of order activity")
    if report.metrics.total_trades != 0 or report.deals or report.orders:
        raise ValueError("diagnostic report contains trade activity")


def authenticate_diagnostic_config(
    raw: bytes, *, symbol: str, timeframe: str, start: date, end: date,
) -> str:
    """Validate requested scope in generated INI bytes; this alone proves no launch."""
    from rtb.tester.config_gen import _ALLOWED_TESTER_INI_KEYS

    try:
        lines = raw.decode("utf-16-le").removeprefix("\ufeff").splitlines()
    except (AttributeError, UnicodeError) as exc:
        raise ValueError("diagnostic config encoding is invalid") from exc
    if not lines or lines[0] != "[Tester]":
        raise ValueError("diagnostic config section is invalid")
    fields: dict[str, str] = {}
    for line in lines[1:]:
        key, separator, value = line.partition("=")
        if not separator or key not in _ALLOWED_TESTER_INI_KEYS or key in fields:
            raise ValueError("diagnostic config fields are invalid")
        fields[key] = value
    expected = {"Model": "4", "Symbol": symbol, "Period": timeframe,
                "FromDate": start.strftime("%Y.%m.%d"), "ToDate": end.strftime("%Y.%m.%d")}
    if start >= end or any(fields.get(k) != v for k, v in expected.items()):
        raise ValueError("diagnostic config scope differs from authority")
    return hashlib.sha256(raw).hexdigest()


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
