"""Owned, reproducible and permanently non-decisive Model-1 screening evidence."""

from __future__ import annotations

import hashlib
import json
import math
import struct
from collections.abc import Callable, Iterable, Mapping
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path

_HEX = frozenset("0123456789abcdef")


class ExploratoryExecutionError(ValueError):
    pass


def _digest(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def _require_sha(value: str, label: str) -> None:
    if len(value) != 64 or set(value) - _HEX:
        raise ExploratoryExecutionError(f"{label} must be a SHA-256 identity")


def _price(value: object) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ExploratoryExecutionError("M1 bar prices are invalid")
    result = float(value)
    if not math.isfinite(result):
        raise ExploratoryExecutionError("M1 bar prices must be finite")
    return result


def _integer(value: object) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ExploratoryExecutionError("M1 bar integer fields are invalid")
    return value


@dataclass(frozen=True, slots=True)
class M1OhlcDatasetIdentity:
    schema_version: int
    symbol: str
    period: str
    window_from_utc: str
    window_to_utc: str
    bar_count: int
    bar_stream_sha256: str

    def canonical_json(self) -> str:
        return json.dumps(asdict(self), sort_keys=True, separators=(",", ":"))

    def canonical_sha256(self) -> str:
        return _digest(self.canonical_json().encode())


def canonical_m1_ohlc_identity(
    bars: Iterable[Mapping[str, object]], *, symbol: str, period: str,
    window_from_utc: str, window_to_utc: str,
) -> M1OhlcDatasetIdentity:
    accumulator = M1OhlcIdentityAccumulator(
        symbol=symbol, period=period, window_from_utc=window_from_utc,
        window_to_utc=window_to_utc,
    )
    accumulator.update(bars)
    return accumulator.evidence()


class M1OhlcIdentityAccumulator:
    """Incrementally build the unchanged schema-v1 M1 stream identity."""

    def __init__(self, *, symbol: str, period: str, window_from_utc: str,
                 window_to_utc: str) -> None:
        if not symbol or period != "M1" or not window_from_utc or not window_to_utc:
            raise ExploratoryExecutionError("M1-OHLC identity bounds are incomplete")
        try:
            window_from = datetime.fromisoformat(window_from_utc.replace("Z", "+00:00"))
            window_to = datetime.fromisoformat(window_to_utc.replace("Z", "+00:00"))
        except ValueError as exc:
            raise ExploratoryExecutionError("M1-OHLC identity bounds are invalid") from exc
        canonical_bounds = tuple(
            value.astimezone(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")
            for value in (window_from, window_to)
        )
        if (window_from.tzinfo is None or window_to.tzinfo is None
                or canonical_bounds != (window_from_utc, window_to_utc)
                or window_from >= window_to):
            raise ExploratoryExecutionError("M1-OHLC identity bounds are invalid")
        self.symbol, self.period = symbol, period
        self.window_from_utc, self.window_to_utc = window_from_utc, window_to_utc
        self._start = int(window_from.timestamp())
        self._end = int(window_to.timestamp())
        self._stream = hashlib.sha256(b"RTBM1OHLC\x00\x01")
        self._count = 0
        self._prior_time: int | None = None

    def update(self, bars: Iterable[Mapping[str, object]]) -> None:
        for bar in bars:
            try:
                timestamp = bar["time"]
                prices = tuple(bar[name] for name in ("open", "high", "low", "close"))
                tick_volume, spread, real_volume = (
                    bar["tick_volume"], bar["spread"], bar["real_volume"]
                )
            except (KeyError, TypeError) as exc:
                raise ExploratoryExecutionError("M1 bar is partial") from exc
            timestamp = _integer(timestamp)
            tick_volume = _integer(tick_volume)
            spread = _integer(spread)
            real_volume = _integer(real_volume)
            if self._prior_time is not None and timestamp <= self._prior_time:
                raise ExploratoryExecutionError("M1 bars must be strictly ordered")
            if timestamp < self._start or timestamp >= self._end:
                raise ExploratoryExecutionError("M1 bar is outside declared window")
            if tick_volume < 0 or spread < 0 or real_volume < 0:
                raise ExploratoryExecutionError("M1 bar volume/spread is invalid")
            floats = tuple(_price(value) for value in prices)
            opened, high, low, closed = floats
            if high < max(opened, closed, low) or low > min(opened, closed, high):
                raise ExploratoryExecutionError("M1 bar OHLC bounds are inconsistent")
            try:
                self._stream.update(
                    struct.pack(">qddddqiq", timestamp, *floats,
                                tick_volume, spread, real_volume)
                )
            except struct.error as exc:
                raise ExploratoryExecutionError("M1 bar exceeds canonical widths") from exc
            self._count += 1
            self._prior_time = timestamp

    def evidence(self) -> M1OhlcDatasetIdentity:
        if self._count < 1:
            raise ExploratoryExecutionError("M1 bar identity cannot be empty")
        return M1OhlcDatasetIdentity(
            1, self.symbol, self.period, self.window_from_utc, self.window_to_utc,
            self._count, self._stream.hexdigest(),
        )


@dataclass(frozen=True, slots=True)
class ExploratoryReservation:
    candidate_id: str
    dispatch_id: str
    plan_sha256: str
    generation_attempt_id: str
    code_sha256: str
    runtime_profile_sha256: str
    parameters_json: str
    symbol: str
    period: str
    window_from_utc: str
    window_to_utc: str
    dataset_sha256: str

    def require_complete(self) -> None:
        for name in (
            "dispatch_id", "plan_sha256", "generation_attempt_id", "code_sha256",
            "runtime_profile_sha256", "dataset_sha256",
        ):
            _require_sha(getattr(self, name), name)
        try:
            value = json.loads(self.parameters_json)
            canonical = json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)
        except (TypeError, ValueError, json.JSONDecodeError) as exc:
            raise ExploratoryExecutionError("parameters are invalid") from exc
        if (
            not self.candidate_id
            or not isinstance(value, dict)
            or canonical != self.parameters_json
        ):
            raise ExploratoryExecutionError("reservation parameters/identity are incomplete")


@dataclass(frozen=True, slots=True)
class ExploratoryExecutionReceipt:
    schema_version: int
    reservation: ExploratoryReservation
    model: int
    modelling: str
    pre_identity_sha256: str
    consumed_identity_sha256: str
    post_identity_sha256: str
    report_sha256: str
    spawn_origin_sha256: str
    owned_composite_sha256: str
    recorded_at_utc: str

    def canonical_json(self) -> str:
        payload = asdict(self)
        return json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False)

    def canonical_sha256(self) -> str:
        return _digest(self.canonical_json().encode())

    def require_non_decisive(self) -> None:
        self.reservation.require_complete()
        if self.schema_version != 1 or self.model != 1 or self.modelling != "M1_OHLC":
            raise ExploratoryExecutionError("exploratory fidelity is invalid")
        expected = self.reservation.dataset_sha256
        if (self.pre_identity_sha256, self.consumed_identity_sha256,
            self.post_identity_sha256) != (expected, expected, expected):
            raise ExploratoryExecutionError("exploratory bar identity drifted")
        for name in ("report_sha256", "spawn_origin_sha256", "owned_composite_sha256"):
            _require_sha(getattr(self, name), name)

    def require_decisive(self) -> None:
        raise ExploratoryExecutionError("Model1 exploratory evidence is never decisive")


def execute_exploratory_backtest(
    reservation: ExploratoryReservation, *,
    bar_probe: Callable[[str], M1OhlcDatasetIdentity],
    tester_runner: Callable[..., Path],
    owned_evidence_probe: Callable[[], tuple[str, str, str]],
    recorded_at_utc: str,
    before_dispatch: Callable[[], None] | None = None,
) -> ExploratoryExecutionReceipt:
    reservation.require_complete()
    pre = bar_probe("pre")
    if (
        pre.symbol != reservation.symbol
        or pre.period != "M1"
        or pre.window_from_utc != reservation.window_from_utc
        or pre.window_to_utc != reservation.window_to_utc
    ):
        raise ExploratoryExecutionError("exploratory symbol/window identity differs")
    if before_dispatch is not None:
        before_dispatch()
    report = tester_runner(model=1, optimization=False)
    consumed, post = bar_probe("consumed"), bar_probe("post")
    identities = (pre.canonical_sha256(), consumed.canonical_sha256(), post.canonical_sha256())
    if identities != (reservation.dataset_sha256,) * 3:
        raise ExploratoryExecutionError("exploratory bar identity drifted")
    if not report.is_file():
        raise ExploratoryExecutionError("owned Model1 report is unavailable")
    report_sha256 = _digest(report.read_bytes())
    spawn_origin_sha256, owned_report_sha256, owned_composite_sha256 = (
        owned_evidence_probe()
    )
    if owned_report_sha256 != report_sha256:
        raise ExploratoryExecutionError("owned report identity differs")
    receipt = ExploratoryExecutionReceipt(
        1, reservation, 1, "M1_OHLC", *identities, report_sha256,
        spawn_origin_sha256, owned_composite_sha256, recorded_at_utc,
    )
    try:
        receipt.require_non_decisive()
    except ExploratoryExecutionError as exc:
        raise ExploratoryExecutionError("owned exploratory evidence is incomplete") from exc
    return receipt
