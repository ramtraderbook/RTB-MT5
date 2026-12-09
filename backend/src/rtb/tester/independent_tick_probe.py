"""Read-only isolated worker for independently canonicalized MT5 tick evidence."""

from __future__ import annotations

import base64
import hashlib
import json
import math
import sys
from datetime import UTC, datetime
from typing import Any

MAX_REQUEST_BYTES = 8192
MAX_RESULT_BYTES = 2 * 1024 * 1024
MAX_OUTPUT_BYTES = 3 * 1024 * 1024
MAX_ERROR_DIAGNOSTIC_BYTES = 9_999_999_999
TICK_PROBE_SELECTION_FLAGS = frozenset((-1, 1, 2))


def _valid_timeframe(value: object) -> bool:
    from rtb.tester.attestation import _MT5_PERIOD_CODES

    return isinstance(value, str) and value in _MT5_PERIOD_CODES


def _canonical(value: object) -> str:
    return json.dumps(
        value,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    )


def _utc(value: object) -> datetime:
    if not isinstance(value, str) or len(value) > 40:
        raise ValueError("request bounds are malformed")
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None or parsed.astimezone(UTC).isoformat().replace("+00:00", "Z") != value:
        raise ValueError("request bounds are not canonical UTC")
    return parsed.astimezone(UTC)


def parse_request(encoded: str) -> dict[str, object]:
    try:
        raw = base64.urlsafe_b64decode(encoded.encode("ascii"))
        if len(raw) > MAX_REQUEST_BYTES:
            raise ValueError
        request = json.loads(raw, parse_constant=lambda _value: (_ for _ in ()).throw(ValueError()))
    except (UnicodeError, ValueError, json.JSONDecodeError) as exc:
        raise ValueError("request is malformed") from exc
    expected = {
        "schema", "terminal_path", "symbol", "start_utc", "end_utc", "selection_flags",
        "timeframe", "timeout_seconds",
    }
    if not isinstance(request, dict) or set(request) not in (
        expected, expected | {"owned_sha256", "owned_bytes"}
    ):
        raise ValueError("request shape is malformed")
    if "owned_sha256" in request and (
        not isinstance(request["owned_sha256"], str)
        or len(request["owned_sha256"]) != 64
        or any(c not in "0123456789abcdef" for c in request["owned_sha256"])
        or type(request["owned_bytes"]) is not int
        or not 1 <= request["owned_bytes"] <= MAX_RESULT_BYTES
    ):
        raise ValueError("request evidence identity is malformed")
    if request["schema"] != "rtb.independent-tick-probe/v1":
        raise ValueError("request schema is malformed")
    if (
        not isinstance(request["terminal_path"], str)
        or not 1 <= len(request["terminal_path"]) <= 1024
    ):
        raise ValueError("request terminal is malformed")
    if (
        not isinstance(request["symbol"], str)
        or not request["symbol"]
        or len(request["symbol"]) > 64
    ):
        raise ValueError("request symbol is malformed")
    if (
        type(request["selection_flags"]) is not int
        or request["selection_flags"] not in TICK_PROBE_SELECTION_FLAGS
    ):
        raise ValueError("request flags are malformed")
    if request["timeframe"] is not None and not _valid_timeframe(request["timeframe"]):
        raise ValueError("request timeframe is malformed")
    if (
        type(request["timeout_seconds"]) not in (int, float)
        or not math.isfinite(request["timeout_seconds"])
        or request["timeout_seconds"] <= 0
    ):
        raise ValueError("request timeout is malformed")
    start, end = _utc(request["start_utc"]), _utc(request["end_utc"])
    if start > end:
        raise ValueError("request bounds are unordered")
    return request


def _float_hex(value: float) -> str:
    return float(value).hex()


class _ResultOversizedError(ValueError):
    def __init__(self, observed_bytes: int) -> None:
        self.observed_bytes = observed_bytes


def _error(phase: str, reason_code: str, *, observed_bytes: int | None = None) -> str:
    error: dict[str, object] = {"kind": "error", "phase": phase, "reason_code": reason_code}
    if observed_bytes is not None:
        error["observed_bytes"] = observed_bytes
        error["limit_bytes"] = MAX_RESULT_BYTES
    return _canonical(error)


def _result(request: dict[str, object], evidence: Any) -> str:
    extrema = [
        {
            "day": item.day,
            "bid_min": _float_hex(item.bid_min),
            "bid_max": _float_hex(item.bid_max),
            "ask_min": _float_hex(item.ask_min),
            "ask_max": _float_hex(item.ask_max),
        }
        for item in evidence.daily_bid_extrema
    ]
    result = {
        "kind": "result",
        "request_sha256": hashlib.sha256(_canonical(request).encode()).hexdigest(),
        "count": evidence.count,
        "digest": evidence.digest,
        "segment_evidence_json": evidence.segment_evidence_json,
        "daily_bid_extrema": extrema,
    }
    line = _canonical(result)
    observed_bytes = len(line.encode())
    if observed_bytes > MAX_RESULT_BYTES:
        raise _ResultOversizedError(observed_bytes)
    return line


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if len(args) != 1:
        print(_error("request", "request_invalid"), flush=True)
        return 2
    try:
        request = parse_request(args[0])
    except Exception:
        print(_error("request", "request_invalid"), flush=True)
        return 2
    try:
        from rtb.tester.attestation import TickSegmentDivergence
        from rtb.tester.process import _read_owned_tick_stream_in_process
        from rtb.tester.tick_divergence import parse_tick_segment_evidence_json

        owned_segments = None
        if "owned_sha256" in request:
            raw = sys.stdin.buffer.read(request["owned_bytes"] + 1)
            if (len(raw) != request["owned_bytes"]
                    or hashlib.sha256(raw).hexdigest() != request["owned_sha256"]):
                raise ValueError("request evidence differs")
            owned_segments = parse_tick_segment_evidence_json(raw.decode("utf-8"))

        def progress(count: int) -> None:
            if type(count) is not int or count < 0:
                raise ValueError
            print(_canonical({"kind": "progress", "observed_count": count}), flush=True)

        evidence = _read_owned_tick_stream_in_process(
            request["terminal_path"], request["symbol"], _utc(request["start_utc"]),
            _utc(request["end_utc"]), request["selection_flags"],
            timeout=float(request["timeout_seconds"]), timeframe=request["timeframe"],
            on_progress=progress,
            **({"owned_segments": owned_segments} if owned_segments is not None else {}),
        )
    except TickSegmentDivergence as exc:
        print(_canonical({"kind": "error", "phase": "reader", "reason_code": "segment_diverged",
                          "index": exc.index, "classification": exc.classification,
                          "fields": list(exc.fields)}), flush=True)
        return 2
    except Exception:
        # Provider text, paths, and raw ticks are deliberately never IPC diagnostics.
        print(_error("reader", "reader_failed"), flush=True)
        return 2
    try:
        print(_result(request, evidence), flush=True)
        return 0
    except _ResultOversizedError as exc:
        if 0 <= exc.observed_bytes <= MAX_ERROR_DIAGNOSTIC_BYTES:
            print(
                _error("result", "result_oversized", observed_bytes=exc.observed_bytes), flush=True,
            )
        else:
            print(_error("result", "result_invalid"), flush=True)
        return 2
    except Exception:
        print(_error("result", "result_invalid"), flush=True)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
