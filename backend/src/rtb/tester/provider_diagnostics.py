"""Bounded provider diagnostics shared by owned MT5 evidence readers."""

from __future__ import annotations

import math
import re
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime

_PRIVATE_PATH = re.compile(r"(?i)\b[a-z]:[\\/][^\s,;]+")
_SECRET_ASSIGNMENT = re.compile(
    r"(?i)\b(password|passwd|token|secret|login|account)\b\s*[:=]\s*[^\s,;]+"
)
_LONG_NUMBER = re.compile(r"\b\d{6,}\b")
_IP_ADDRESS = re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b")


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
    delay_seconds: float = 0.25

    def __post_init__(self) -> None:
        if isinstance(self.attempts, bool) or not 1 <= self.attempts <= 20:
            raise ValueError("market-data attempts must be between 1 and 20")
        if (
            isinstance(self.delay_seconds, bool)
            or not isinstance(self.delay_seconds, (int, float))
            or not math.isfinite(self.delay_seconds)
            or not 0 <= self.delay_seconds <= 5
        ):
            raise ValueError("market-data delay must be finite and between 0 and 5 seconds")


class MarketDataAcquisitionError(RuntimeError):
    """A sanitized fail-closed owned MT5 acquisition failure."""


_TRANSIENT_MT5_CODES = {-10001, -10002, -10004, -10005}
DEFAULT_MARKET_DATA_RETRY_POLICY = MarketDataRetryPolicy()


def _read_last_error(last_error: Callable[[], object]) -> object:
    try:
        return last_error()
    except Exception:  # noqa: BLE001 - classification must fail closed
        return None


def _last_error_code(value: object) -> int | None:
    return value[0] if isinstance(value, tuple) and type(value[0]) is int else None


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
) -> object:
    """Select a symbol and acquire one non-empty range, retrying transient IPC only."""
    if (
        not isinstance(symbol, str) or not symbol or symbol != symbol.strip()
        or not isinstance(start_utc, datetime) or not isinstance(end_utc, datetime)
        or start_utc.tzinfo is None or end_utc.tzinfo is None or start_utc >= end_utc
        or not isinstance(selection_name, str) or not selection_name
        or type(selection_value) is not int
        or not isinstance(policy, MarketDataRetryPolicy)
    ):
        raise ValueError("market-data acquisition arguments are invalid")
    start = start_utc.astimezone(UTC).isoformat().replace("+00:00", "Z")
    end = end_utc.astimezone(UTC).isoformat().replace("+00:00", "Z")
    context = (
        f"symbol={sanitized_provider_text(symbol, limit=64)!r}, start={start}, end={end}, "
        f"{selection_name}={selection_value}"
    )
    if symbol_select(symbol, True) is not True:
        error = _read_last_error(last_error)
        raise MarketDataAcquisitionError(
            f"owned market-data symbol is unavailable ({context}, "
            f"{_error_detail(error)})"
        )
    for attempt in range(1, policy.attempts + 1):
        rows = fetch()
        if rows is not None:
            try:
                if len(rows) > 0:  # type: ignore[arg-type]
                    return rows
            except TypeError as exc:
                raise MarketDataAcquisitionError(
                    f"owned market-data provider returned malformed rows ({context})"
                ) from exc
            raise MarketDataAcquisitionError(
                f"owned market-data window contains no rows ({context}, attempts={attempt}, "
                f"{_error_detail(_read_last_error(last_error))})"
            )
        error = _read_last_error(last_error)
        code = _last_error_code(error)
        if code not in _TRANSIENT_MT5_CODES or attempt == policy.attempts:
            category = (
                "transient provider failure exhausted"
                if code in _TRANSIENT_MT5_CODES else "provider failure"
            )
            raise MarketDataAcquisitionError(
                f"owned market-data {category} ({context}, attempts={attempt}, "
                f"{_error_detail(error)})"
            )
        sleep(policy.delay_seconds)
    raise AssertionError("market-data retry loop is exhaustive")
