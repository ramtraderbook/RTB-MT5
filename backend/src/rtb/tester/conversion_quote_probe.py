"""Read-only isolated worker for exact-close FX conversion quotes (T2 / FX4b).

The supervising process (`rtb.tester.process.read_owned_conversion_quotes`)
writes one request file, launches this module inside its own Job, and passes the
file path and its sha256. Inside one owned terminal session (the shared
`_read_owned_market_data` choke point: foreign-PID refusal, owned launch, lease
checks, cleanup) this worker:

1. freshly observes the account currency, company, server and terminal build
   and refuses when they differ from the bound profile's (`identity_mismatch`);
2. rechecks every route instrument's native base/profit currency and
   calculation mode (`metadata_mismatch`);
3. for each leg and each close reads the inclusive window
   `[close - 60 s, close]` of historical ticks (MT5 reads bounds and stamps
   ticks in broker-server wall time, so both are converted with the bound
   profile's clock and every selection happens in true UTC) and keeps the latest valid
   bid/ask at or before the close; overlapping windows of one symbol are read
   once. A close with no valid tick in that window is a quote-pause close only
   when the quote stream resumes in `(close, close + 60 s]` (proof only, never a
   price); it then keeps the latest valid prior tick at most 96 h old, i.e. the
   price in effect across a market closure or quote pause. A tick after the
   close is never selected as a price; otherwise the strict refusal stands.

Only the selected quotes leave the worker, deduplicated per symbol. Provider
text, paths, account numbers and raw ticks never become IPC diagnostics: an
error is a phase and a reason code.
"""

from __future__ import annotations

import bisect
import hashlib
import json
import math
import re
import sys
from collections.abc import Callable, Mapping, Sequence
from datetime import UTC, datetime, timedelta
from pathlib import Path

from rtb.broker_clock import BrokerClock, broker_local_to_utc

SCHEMA = "rtb.conversion-quote-probe/v1"
MAX_REQUEST_BYTES = 4 * 1024 * 1024
MAX_OUTPUT_BYTES = 16 * 1024 * 1024
MAX_CLOSES = 50_000
QUOTE_WINDOW_SECONDS = 60
MAX_SESSION_GAP_QUOTE_AGE_SECONDS = 96 * 3600
MAX_GROUP_SECONDS = 6 * 3600
COPY_TICKS_INFO = 1
"""`COPY_TICKS_INFO`: ticks carrying bid/ask changes."""

REASON_CODES = frozenset({
    "request_invalid", "identity_mismatch", "metadata_mismatch", "terminal_unavailable",
    "quote_unavailable", "quote_missing", "reader_failed", "result_invalid",
})
"""Every reason a worker may report; nothing else crosses the IPC boundary."""

_UTC_TEXT = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d{1,6})?Z$")
_SYMBOL = re.compile(r"^[A-Za-z0-9._#&+-]{1,64}$")
_CURRENCY = re.compile(r"^[A-Z0-9]{3,8}$")
_SHA256 = re.compile(r"^[0-9a-f]{64}$")
_EPOCH = datetime(1970, 1, 1, tzinfo=UTC)
_INSTRUMENT_KEYS = frozenset({"symbol", "currency_base", "currency_profit", "trade_calc_mode"})
_EXPECTED_KEYS = frozenset({"account_currency", "broker", "data_server", "terminal_build"})
_REQUEST_KEYS = frozenset({
    "schema", "terminal_path", "timeout_seconds", "expected", "instruments", "closes_utc",
    "server_clock",
})


class ProbeRefusal(Exception):
    """A worker refusal carrying only a closed reason code."""

    def __init__(self, reason_code: str) -> None:
        if reason_code not in REASON_CODES:
            reason_code = "reader_failed"
        super().__init__(reason_code)
        self.reason_code = reason_code


def canonical(value: object) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
                      allow_nan=False)


def utc_text(instant: datetime) -> str:
    return instant.astimezone(UTC).replace(tzinfo=None).isoformat() + "Z"


def parse_utc(value: object) -> datetime:
    if not isinstance(value, str) or not _UTC_TEXT.match(value):
        raise ValueError("instant is not canonical UTC text")
    instant = datetime.fromisoformat(value[:-1]).replace(tzinfo=UTC)
    if utc_text(instant) != value:
        raise ValueError("instant is not canonical UTC text")
    return instant


def _microseconds(instant: datetime) -> int:
    delta = instant - _EPOCH
    return (delta.days * 86_400 + delta.seconds) * 1_000_000 + delta.microseconds


def _text(value: object, pattern: re.Pattern[str]) -> str:
    if not isinstance(value, str) or not pattern.match(value):
        raise ValueError("request text is malformed")
    return value


def validate_request(request: object) -> dict[str, object]:
    """Strict request shape; returns the request unchanged when valid."""
    if not isinstance(request, dict) or set(request) != _REQUEST_KEYS:
        raise ValueError("request shape is malformed")
    if request["schema"] != SCHEMA:
        raise ValueError("request schema is malformed")
    path = request["terminal_path"]
    if not isinstance(path, str) or not 1 <= len(path) <= 1024 or path.strip() != path:
        raise ValueError("request terminal is malformed")
    timeout = request["timeout_seconds"]
    if type(timeout) not in (int, float) or not math.isfinite(timeout) or timeout <= 0:
        raise ValueError("request timeout is malformed")
    expected = request["expected"]
    if not isinstance(expected, dict) or set(expected) != _EXPECTED_KEYS:
        raise ValueError("request identity is malformed")
    _text(expected["account_currency"], _CURRENCY)
    for name in ("broker", "data_server"):
        value = expected[name]
        if not isinstance(value, str) or not value or value.strip() != value or len(value) > 256:
            raise ValueError("request identity is malformed")
    if type(expected["terminal_build"]) is not int or expected["terminal_build"] <= 0:
        raise ValueError("request identity is malformed")
    instruments = request["instruments"]
    if not isinstance(instruments, list) or not 1 <= len(instruments) <= 2:
        raise ValueError("request route is malformed")
    for item in instruments:
        if not isinstance(item, dict) or set(item) != _INSTRUMENT_KEYS:
            raise ValueError("request route is malformed")
        _text(item["symbol"], _SYMBOL)
        _text(item["currency_base"], _CURRENCY)
        _text(item["currency_profit"], _CURRENCY)
        if type(item["trade_calc_mode"]) is not int:
            raise ValueError("request route is malformed")
    if len({item["symbol"] for item in instruments}) != len(instruments):
        raise ValueError("request route is malformed")
    closes = request["closes_utc"]
    if not isinstance(closes, list) or not 1 <= len(closes) <= MAX_CLOSES:
        raise ValueError("request closes are malformed")
    instants = [parse_utc(value) for value in closes]
    if any(later <= earlier for earlier, later in zip(instants, instants[1:], strict=False)):
        raise ValueError("request closes must be strictly increasing")
    _server_clock(request["server_clock"])
    return request


def _server_clock(value: object) -> BrokerClock:
    """The bound profile's broker clock; MT5 tick history is in its wall time."""
    if not isinstance(value, str):
        raise ValueError("request server clock is malformed")
    clock = BrokerClock.from_reference(value)
    if clock.reference() != value:
        raise ValueError("request server clock is not canonical")
    return clock


def _to_server_wall(instant: datetime, clock: BrokerClock) -> datetime:
    """A true-UTC instant as the broker-server wall time MT5 tick history uses."""
    return instant + clock.utc_offset_at(instant)


def _round_trips(instant: datetime, clock: BrokerClock) -> bool:
    """Whether `instant`'s server wall time names that instant and no other."""
    wall = _to_server_wall(instant, clock).replace(tzinfo=None)
    try:
        return broker_local_to_utc(wall, clock) == instant
    except ValueError:
        return False


def _server_rows_to_utc(rows: object, clock: BrokerClock, start: datetime,
                        end: datetime) -> list[dict[str, object]]:
    """Re-stamp native rows from broker-server wall time to true UTC.

    One shift serves the whole window only when both requested bounds share their
    offset AND each bound's server wall time maps back to exactly that bound (it is
    neither inside a DST fold's repeated hour nor in a gap). Otherwise every row is
    converted on its own and an ambiguous or nonexistent server time refuses the
    window (`quote_missing`), never guessed.
    """
    converted: list[dict[str, object]] = []
    constant = clock.utc_offset_at(start) == clock.utc_offset_at(end) and all(
        _round_trips(bound, clock) for bound in (start, end))
    shift_ms = int(clock.utc_offset_at(start).total_seconds() * 1000)
    for row in rows:  # type: ignore[attr-defined]
        try:
            server_ms = int(row["time_msc"])
            bid, ask = row["bid"], row["ask"]
        except (KeyError, TypeError, ValueError, IndexError, OverflowError):
            continue
        if constant:
            utc_ms = server_ms - shift_ms
        else:
            wall = _EPOCH.replace(tzinfo=None) + timedelta(milliseconds=server_ms)
            try:
                utc_ms = _microseconds(broker_local_to_utc(wall, clock)) // 1000
            except ValueError:
                raise ProbeRefusal("quote_missing") from None
        converted.append({"time_msc": utc_ms, "bid": bid, "ask": ask})
    return converted


def request_sha256(request: Mapping[str, object]) -> str:
    return hashlib.sha256(canonical(dict(request)).encode("utf-8")).hexdigest()


def _windows(closes: Sequence[datetime]) -> list[tuple[datetime, datetime, list[datetime]]]:
    """Merged `[close - 60 s, close]` windows, each spanning at most six hours."""
    groups: list[tuple[datetime, datetime, list[datetime]]] = []
    width = timedelta(seconds=QUOTE_WINDOW_SECONDS)
    for close in closes:
        start = close - width
        if groups:
            first, last, members = groups[-1]
            if start <= last and close - first <= timedelta(seconds=MAX_GROUP_SECONDS):
                groups[-1] = (first, close, [*members, close])
                continue
        groups.append((start, close, [close]))
    return groups


def _valid_rows(rows: object) -> list[tuple[int, int, float, float]]:
    """`(time_us, order, bid, ask)` for every usable tick; unusable rows are skipped."""
    usable: list[tuple[int, int, float, float]] = []
    for order, row in enumerate(rows):  # type: ignore[arg-type]
        try:
            time_msc = int(row["time_msc"])
            bid, ask = float(row["bid"]), float(row["ask"])
        except (KeyError, TypeError, ValueError, IndexError, OverflowError):
            continue
        if (time_msc < 0 or not math.isfinite(bid) or not math.isfinite(ask)
                or bid <= 0.0 or ask < bid):
            continue
        usable.append((time_msc * 1000, order, bid, ask))
    usable.sort()
    return usable


def select_quotes(
    rows: object, closes: Sequence[datetime]
) -> dict[datetime, tuple[int, float, float]]:
    """For each close, the latest valid tick at or before it, at most 60 s old.

    Returns `{close: (time_us, bid, ask)}`. A tick after the close (a current
    or future one) or older than 60 seconds is never selected; a close with no
    such tick raises `ProbeRefusal("quote_missing")`.
    """
    usable = _valid_rows(rows)
    times = [item[0] for item in usable]
    selected: dict[datetime, tuple[int, float, float]] = {}
    for close in closes:
        quote = _fresh_quote(usable, times, close)
        if quote is None:
            raise ProbeRefusal("quote_missing")
        selected[close] = quote
    return selected


def _fresh_quote(
    usable: Sequence[tuple[int, int, float, float]], times: Sequence[int], close: datetime
) -> tuple[int, float, float] | None:
    """The latest valid tick at or before `close`, at most 60 s old, or None."""
    close_us = _microseconds(close)
    index = bisect.bisect_right(times, close_us) - 1
    if index < 0 or close_us - times[index] > QUOTE_WINDOW_SECONDS * 1_000_000:
        return None
    time_us, _order, bid, ask = usable[index]
    return time_us, bid, ask


def read_conversion_quotes(
    mt5: object,
    request: Mapping[str, object],
    *,
    copy_ticks: Callable[..., object] | None = None,
    now: Callable[[], datetime] = lambda: datetime.now(UTC),
) -> dict[str, object]:
    """Observe identity, recheck the route and select one quote per close and leg."""
    expected = request["expected"]
    assert isinstance(expected, Mapping)
    account = mt5.account_info()  # type: ignore[attr-defined]
    terminal = mt5.terminal_info()  # type: ignore[attr-defined]
    if account is None or terminal is None:
        raise ProbeRefusal("terminal_unavailable")
    # Only these four facts are read; the account login is never read or kept.
    observed = {
        "account_currency": getattr(account, "currency", None),
        "broker": getattr(account, "company", None),
        "data_server": getattr(account, "server", None),
        "terminal_build": getattr(terminal, "build", None),
    }
    if observed != dict(expected):
        raise ProbeRefusal("identity_mismatch")
    instruments: list[dict[str, object]] = []
    for item in request["instruments"]:  # type: ignore[union-attr]
        info = mt5.symbol_info(item["symbol"])  # type: ignore[attr-defined]
        native = None if info is None else {
            "symbol": getattr(info, "name", None),
            "currency_base": getattr(info, "currency_base", None),
            "currency_profit": getattr(info, "currency_profit", None),
            "trade_calc_mode": getattr(info, "trade_calc_mode", None),
        }
        if native != item:
            raise ProbeRefusal("metadata_mismatch")
        instruments.append(native)
    if copy_ticks is None:
        from rtb.tester.profile_probe import CaptureBlocked, copy_ticks_range_with_retry

        clock = _server_clock(request["server_clock"])

        def copy_ticks(symbol: str, start: datetime, end: datetime) -> object:
            # MT5 reads its bounds and stamps its ticks in broker-server wall time.
            empty = False

            def fetch(*args):
                nonlocal empty
                rows = mt5.copy_ticks_range(*args)  # type: ignore[attr-defined]
                empty = rows is not None and len(rows) == 0
                return rows

            server_start, server_end = _to_server_wall(start, clock), _to_server_wall(end, clock)
            if server_start >= server_end:
                # A window folded by a DST change has no single server-time range.
                raise ProbeRefusal("quote_missing")
            try:
                rows = copy_ticks_range_with_retry(
                    fetch, mt5.last_error,  # type: ignore[attr-defined]
                    symbol, server_start, server_end,
                    COPY_TICKS_INFO,
                    symbol_select=mt5.symbol_select,  # type: ignore[attr-defined]
                )
            except CaptureBlocked as exc:
                if empty:
                    return _ProviderEmptyWindow()
                raise ProbeRefusal("quote_unavailable") from exc
            if rows is None:
                return None
            return _server_rows_to_utc(rows, clock, start, end)

    closes = [parse_utc(value) for value in request["closes_utc"]]  # type: ignore[union-attr]
    quotes: dict[str, list[dict[str, object]]] = {}
    gaps: dict[str, list[str]] = {}
    for item in instruments:
        symbol = str(item["symbol"])
        chosen: dict[int, tuple[float, float]] = {}
        for start, end, members in _windows(closes):
            # The provider end bound is exclusive-safe: one millisecond past the
            # last close, and `select_quotes` never selects anything after a close.
            requested_end = end + timedelta(milliseconds=1)
            rows = copy_ticks(symbol, start, requested_end)
            if rows is None:
                raise ProbeRefusal("quote_unavailable")
            # The refusal the strict rule alone gives: an empty window is unavailable,
            # a window holding no fresh valid tick is missing. A close that does not
            # qualify as a session gap keeps exactly that refusal.
            strict_reason = (
                "quote_unavailable" if isinstance(rows, _ProviderEmptyWindow) else "quote_missing")
            low_us, high_us = _microseconds(start), _microseconds(requested_end)
            # One normalization per merged window, exactly what `select_quotes` does.
            usable = _valid_rows(rows)
            times = [entry[0] for entry in usable]
            for close in members:
                selected = _fresh_quote(usable, times, close)
                if selected is None:
                    # A provider returning ticks outside the requested window is not
                    # trusted to prove anything about a quote pause.
                    if times and not (low_us <= times[0] and times[-1] <= high_us):
                        raise ProbeRefusal(strict_reason) from None
                    selected = _session_gap_quote(copy_ticks, symbol, close)
                    if selected is None:
                        raise ProbeRefusal(strict_reason) from None
                    gaps.setdefault(symbol, []).append(utc_text(close))
                time_us, bid, ask = selected
                chosen[time_us] = (bid, ask)
        quotes[symbol] = [
            {"time_utc": utc_text(_EPOCH + timedelta(microseconds=time_us)), "bid": bid,
             "ask": ask}
            for time_us, (bid, ask) in sorted(chosen.items())
        ]
    result = {"observed": observed, "observed_at_utc": utc_text(now()),
              "instruments": instruments, "quotes": quotes}
    if gaps:
        result["session_gap_closes"] = gaps
    return result


class _ProviderEmptyWindow(list):
    """The native provider answered an empty window (the strict rule's `quote_unavailable`)."""


def _session_gap_quote(
    copy_ticks: Callable[..., object], symbol: str, close: datetime
) -> tuple[int, float, float] | None:
    """The price in effect for a quote-pause close, or None.

    Qualifies only when a valid tick exists in `(close, close + 60 s]` (the quote
    stream resumed right after the close; proof only, never a price) and the latest
    valid tick at or before the close is older than 60 s and at most 96 h old. That
    covers a market closure (weekend, session break) and a quiet-market pause alike.
    A tick-history hole that still holds the close + 60 s is refused; a close inside
    the last 60 s of such a hole cannot be told apart from a pause and is filled with
    the hole-start price, listed and with its real age retained.
    """
    close_us = _microseconds(close)
    window_us = QUOTE_WINDOW_SECONDS * 1_000_000
    try:
        proof = copy_ticks(symbol, close, close + timedelta(seconds=QUOTE_WINDOW_SECONDS,
                                                            milliseconds=1))
        if proof is None or not any(close_us < row[0] <= close_us + window_us
                                    for row in _valid_rows(proof)):
            return None
        oldest_us = close_us - MAX_SESSION_GAP_QUOTE_AGE_SECONDS * 1_000_000
        prior = copy_ticks(symbol, close - timedelta(seconds=MAX_SESSION_GAP_QUOTE_AGE_SECONDS),
                           close + timedelta(milliseconds=1))
    except ProbeRefusal:
        return None
    if prior is None:
        return None
    eligible = [row for row in _valid_rows(prior) if oldest_us <= row[0] <= close_us]
    if not eligible:
        return None
    time_us, _order, bid, ask = eligible[-1]
    if close_us - time_us <= window_us:
        return None
    return time_us, bid, ask


def error_line(phase: str, reason_code: str) -> str:
    if reason_code not in REASON_CODES:
        reason_code = "reader_failed"
    return canonical({"kind": "error", "phase": phase, "reason_code": reason_code})


def load_request(path_text: str, digest: str) -> dict[str, object]:
    if not _SHA256.match(digest):
        raise ValueError("request digest is malformed")
    raw = Path(path_text).read_bytes()
    if len(raw) > MAX_REQUEST_BYTES or hashlib.sha256(raw).hexdigest() != digest:
        raise ValueError("request file does not match its digest")
    request = json.loads(raw, parse_constant=lambda _value: (_ for _ in ()).throw(ValueError()))
    if canonical(request).encode("utf-8") != raw:
        raise ValueError("request file is not canonical")
    return validate_request(request)


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    try:
        if len(args) != 2:
            raise ValueError("arguments")
        request = load_request(args[0], args[1])
    except Exception:
        print(error_line("request", "request_invalid"), flush=True)
        return 2
    try:
        from rtb.tester.conversion_quote_probe import ProbeRefusal as CanonicalProbeRefusal
        from rtb.tester.process import _read_conversion_quotes_in_process

        result = _read_conversion_quotes_in_process(request)
    except (ProbeRefusal, CanonicalProbeRefusal) as exc:
        print(error_line("reader", exc.reason_code), flush=True)
        return 2
    except Exception:
        # Provider text, paths and raw ticks are deliberately never IPC diagnostics.
        print(error_line("reader", "reader_failed"), flush=True)
        return 2
    try:
        line = canonical({"kind": "result", "request_sha256": args[1], **result})
        if len(line.encode("utf-8")) > MAX_OUTPUT_BYTES:
            raise ValueError("oversized")
    except Exception:
        print(error_line("result", "result_invalid"), flush=True)
        return 2
    print(line, flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
