"""Bounded provider diagnostics shared by owned MT5 evidence readers."""

from __future__ import annotations

import math
import re
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

_PRIVATE_PATH = re.compile(r"(?i)\b[a-z]:[\\/][^\s,;]+")
_SECRET_ASSIGNMENT = re.compile(
    r"(?i)\b(password|passwd|token|secret|login|account)\b\s*[:=]\s*[^\s,;]+"
)
_LONG_NUMBER = re.compile(r"\b\d{6,}\b")
_IP_ADDRESS = re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b")


def balanced_tick_windows(
    start_utc: datetime, end_utc: datetime, *, chunk_days: int,
) -> Iterator[tuple[datetime, datetime]]:
    """Balance inclusive provider windows without changing input precision.

    Day-sized bounds retain day/minute alignment for coverage. Fractional
    day bounds balance millisecond units, never exceeding the original
    maximum span. Submillisecond provider-step behavior is retained.
    Empty results remain acquisition errors.
    """
    if chunk_days <= 0:
        raise ValueError("chunk_days must be positive")
    maximum = timedelta(days=chunk_days)
    step = timedelta(milliseconds=1)
    if start_utc > end_utc:
        return
    duration = end_utc - start_utc + step
    if maximum < step:
        cursor = start_utc
        while cursor <= end_utc:
            right = min(cursor + maximum, end_utc)
            yield cursor, right
            cursor = right + step
        return
    quotient, residual = divmod(duration, maximum)
    count = quotient + bool(residual)
    quantum = timedelta(days=1) if maximum == timedelta(days=maximum.days) else step
    units, remainder = divmod(duration, quantum)
    units_per_chunk, extra_units = divmod(units, count)
    cursor = start_utc
    for index in range(count):
        span = quantum * (units_per_chunk + (index < extra_units))
        if index == count - 1:
            span += remainder
        right = cursor + span - step
        yield cursor, right
        cursor = right + step


def sanitized_provider_text(value: object, *, limit: int = 160) -> str:
    text = re.sub(r"[\x00-\x1f\x7f]+", " ", str(value))
    text = _PRIVATE_PATH.sub("[path]", text)
    text = _SECRET_ASSIGNMENT.sub(lambda match: f"{match.group(1)}=[redacted]", text)
    text = _IP_ADDRESS.sub("[ip]", text)
    text = _LONG_NUMBER.sub("[number]", text)
    text = " ".join(text.split())
    return text if len(text) <= limit else text[: limit - 3] + "..."


def sanitized_mt5_last_error(last_error: Callable[[], object]) -> str:
    try:
        error = last_error()
    except Exception:  # noqa: BLE001 - diagnostics must not hide the primary failure
        return "code=unknown, message='unavailable'"
    if not isinstance(error, tuple) or len(error) < 2:
        return "code=unknown, message='unavailable'"
    code = sanitized_provider_text(error[0], limit=24)
    message = sanitized_provider_text(error[1])
    return f"code={code}, message={message!r}"


@dataclass(frozen=True, slots=True)
class MarketDataRetryPolicy:
    attempts: int = 3
    reconnect_attempts: int = 1
    delay_seconds: float = 0.25
    subdivision_max_depth: int = 6
    subdivision_min_seconds: float = 60.0

    def __post_init__(self) -> None:
        if isinstance(self.attempts, bool) or not 1 <= self.attempts <= 20:
            raise ValueError("market-data attempts must be between 1 and 20")
        if (
            type(self.reconnect_attempts) is not int
            or not 1 <= self.reconnect_attempts <= 20
        ):
            raise ValueError("market-data reconnect attempts must be between 1 and 20")
        if (
            isinstance(self.delay_seconds, bool)
            or not isinstance(self.delay_seconds, (int, float))
            or not math.isfinite(self.delay_seconds)
            or not 0 <= self.delay_seconds <= 5
        ):
            raise ValueError("market-data delay must be finite and between 0 and 5 seconds")
        if (
            type(self.subdivision_max_depth) is not int
            or not 0 <= self.subdivision_max_depth <= 20
        ):
            raise ValueError("market-data subdivision depth must be between 0 and 20")
        if (
            isinstance(self.subdivision_min_seconds, bool)
            or not isinstance(self.subdivision_min_seconds, (int, float))
            or not math.isfinite(self.subdivision_min_seconds)
            or self.subdivision_min_seconds <= 0
        ):
            raise ValueError("market-data minimum subdivision span must be finite and positive")


class MarketDataAcquisitionError(RuntimeError):
    """A sanitized fail-closed owned MT5 acquisition failure."""

    def __init__(self, message: str, *, transient_exhausted: bool = False) -> None:
        super().__init__(message)
        self.transient_exhausted = transient_exhausted


_TRANSIENT_MT5_CODES = {-10001, -10002, -10004, -10005}
DEFAULT_MARKET_DATA_RETRY_POLICY = MarketDataRetryPolicy()


def _read_last_error(last_error: Callable[[], object]) -> object:
    try:
        return last_error()
    except Exception:  # noqa: BLE001 - classification must fail closed
        return None


def _last_error_code(value: object) -> int | None:
    return value[0] if isinstance(value, tuple) and type(value[0]) is int else None


def _is_transient_mt5_error(value: object) -> bool:
    return _last_error_code(value) in _TRANSIENT_MT5_CODES or (
        isinstance(value, tuple) and len(value) >= 2
        and type(value[0]) is int and value[0] == -1
        and value[1] == "Terminal: Call failed"
    )


def _error_detail(value: object) -> str:
    return sanitized_mt5_last_error(lambda: value)


def acquire_market_data_chunk(
    *,
    symbol_select: Callable[[str, bool], object],
    fetch: Callable[[], object],
    last_error: Callable[[], object],
    symbol: str,
    start_utc: datetime,
    end_utc: datetime,
    selection_name: str,
    selection_value: int,
    policy: MarketDataRetryPolicy = DEFAULT_MARKET_DATA_RETRY_POLICY,
    sleep: Callable[[float], None] = time.sleep,
    recover_session: Callable[[], object] | None = None,
    allow_empty: bool = False,
) -> object:
    """Select a symbol and acquire a range, requiring non-empty rows unless allowed."""
    if (
        not isinstance(symbol, str) or not symbol or symbol != symbol.strip()
        or not isinstance(start_utc, datetime) or not isinstance(end_utc, datetime)
        or start_utc.tzinfo is None or end_utc.tzinfo is None or start_utc >= end_utc
        or not isinstance(selection_name, str) or not selection_name
        or type(selection_value) is not int
        or type(allow_empty) is not bool
        or not isinstance(policy, MarketDataRetryPolicy)
    ):
        raise ValueError("market-data acquisition arguments are invalid")
    start = start_utc.astimezone(UTC).isoformat().replace("+00:00", "Z")
    end = end_utc.astimezone(UTC).isoformat().replace("+00:00", "Z")
    context = (
        f"symbol={sanitized_provider_text(symbol, limit=64)!r}, start={start}, end={end}, "
        f"{selection_name}={selection_value}"
    )
    reconnect_evidence = "not_requested"
    for attempt in range(1, policy.attempts + 1):
        if symbol_select(symbol, True) is not True:
            error = _read_last_error(last_error)
            if not _is_transient_mt5_error(error):
                raise MarketDataAcquisitionError(
                    f"owned market-data symbol is unavailable ({context}, attempts={attempt}, "
                    f"{_error_detail(error)})"
                )
            operation = "symbol selection"
        else:
            rows = fetch()
            if rows is not None:
                try:
                    row_count = len(rows)  # type: ignore[arg-type]
                except TypeError as exc:
                    raise MarketDataAcquisitionError(
                        f"owned market-data provider returned malformed rows ({context})"
                    ) from exc
                if row_count > 0:
                    return rows
                error = _read_last_error(last_error)
                if allow_empty and _last_error_code(error) == 1:
                    return rows
                if not allow_empty or not _is_transient_mt5_error(error):
                    raise MarketDataAcquisitionError(
                        f"owned market-data window contains no rows ({context}, attempts={attempt}, "
                        f"{_error_detail(error)})"
                    )
                operation = "provider"
            else:
                error = _read_last_error(last_error)
                if not _is_transient_mt5_error(error):
                    raise MarketDataAcquisitionError(
                        f"owned market-data provider failure ({context}, attempts={attempt}, "
                        f"{_error_detail(error)})"
                    )
                operation = "provider"
        if attempt == policy.attempts:
            raise MarketDataAcquisitionError(
                f"owned market-data transient {operation} failure exhausted "
                f"({context}, attempts={attempt}, "
                f"{_error_detail(error)}, reconnect={reconnect_evidence})",
                transient_exhausted=True,
            )
        if recover_session is not None:
            reconnect_error: object = None
            for reconnect_attempt in range(1, policy.reconnect_attempts + 1):
                try:
                    recovered = recover_session()
                except Exception as exc:  # noqa: BLE001 - sanitize provider boundary
                    recovered = False
                    reconnect_error = exc
                else:
                    reconnect_error = _read_last_error(last_error)
                if recovered is True:
                    reconnect_evidence = (
                        f"attempts={reconnect_attempt}, "
                        f"{_error_detail(_read_last_error(last_error))}"
                    )
                    break
                if reconnect_attempt < policy.reconnect_attempts:
                    sleep(policy.delay_seconds)
            else:
                detail = (
                    sanitized_provider_text(reconnect_error)
                    if isinstance(reconnect_error, Exception)
                    else _error_detail(reconnect_error)
                )
                raise MarketDataAcquisitionError(
                    f"owned market-data transient session recovery exhausted ({context}, "
                    f"attempts={attempt}, provider_error={_error_detail(error)}, "
                    f"reconnect_attempts={policy.reconnect_attempts}, "
                    f"reconnect_error={detail!r})"
                )
        sleep(policy.delay_seconds)
    raise AssertionError("market-data retry loop is exhaustive")


def acquire_market_data_range(
    *,
    symbol_select: Callable[[str, bool], object],
    fetch: Callable[[datetime, datetime], object],
    last_error: Callable[[], object],
    symbol: str,
    start_utc: datetime,
    end_utc: datetime,
    selection_name: str,
    selection_value: int,
    boundary_step: timedelta,
    end_inclusive: bool,
    policy: MarketDataRetryPolicy = DEFAULT_MARKET_DATA_RETRY_POLICY,
    sleep: Callable[[float], None] = time.sleep,
    recover_session: Callable[[], object] | None = None,
    allow_empty: bool = False,
) -> Iterator[tuple[datetime, datetime, object]]:
    """Acquire an interval, subdividing only exhausted transient provider failures."""
    if (
        not isinstance(start_utc, datetime) or not isinstance(end_utc, datetime)
        or start_utc.tzinfo is None or end_utc.tzinfo is None or start_utc >= end_utc
        or not isinstance(boundary_step, timedelta)
        or boundary_step <= timedelta(0)
        or (end_utc - start_utc) % boundary_step != timedelta(0)
        or type(end_inclusive) is not bool
        or type(allow_empty) is not bool
        or not isinstance(policy, MarketDataRetryPolicy)
    ):
        raise ValueError("market-data subdivision arguments are invalid")
    original_start, original_end = start_utc, end_utc

    def read(
        start: datetime, end: datetime, depth: int,
    ) -> Iterator[tuple[datetime, datetime, object]]:
        try:
            rows = acquire_market_data_chunk(
                symbol_select=symbol_select, fetch=lambda: fetch(start, end),
                last_error=last_error, symbol=symbol, start_utc=start, end_utc=end,
                selection_name=selection_name, selection_value=selection_value,
                policy=policy, sleep=sleep, recover_session=recover_session,
                allow_empty=allow_empty,
            )
        except MarketDataAcquisitionError as exc:
            if not exc.transient_exhausted:
                raise
            units = int((end - start) / boundary_step) + int(end_inclusive)
            span_seconds = units * boundary_step.total_seconds()
            if (
                depth >= policy.subdivision_max_depth
                or units < (4 if end_inclusive else 2)
                or span_seconds <= policy.subdivision_min_seconds
            ):
                def utc(value: datetime) -> str:
                    return value.astimezone(UTC).isoformat().replace("+00:00", "Z")

                detail = sanitized_provider_text(exc, limit=320)
                raise MarketDataAcquisitionError(
                    "owned market-data adaptive subdivision exhausted "
                    f"(original_start={utc(original_start)}, original_end={utc(original_end)}, "
                    f"leaf_start={utc(start)}, leaf_end={utc(end)}, depth={depth}, "
                    f"provider_error={detail!r})",
                    transient_exhausted=True,
                ) from exc
            left_units = units // 2
            if end_inclusive:
                left_end = start + boundary_step * (left_units - 1)
                right_start = left_end + boundary_step
            else:
                left_end = start + boundary_step * left_units
                right_start = left_end
            yield from read(start, left_end, depth + 1)
            yield from read(right_start, end, depth + 1)
        else:
            yield start, end, rows

    return read(start_utc, end_utc, 0)
