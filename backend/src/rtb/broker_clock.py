"""Canonical broker-server clock rules and local-to-UTC conversion."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from datetime import UTC, datetime, timedelta
from typing import Literal, Self
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError


@dataclass(frozen=True, slots=True)
class BrokerClock:
    """A real IANA clock or fixed offsets selected by another IANA DST schedule."""

    kind: Literal["iana", "dst_schedule"]
    timezone: str | None = None
    standard_utc_offset_minutes: int | None = None
    daylight_utc_offset_minutes: int | None = None
    daylight_schedule_timezone: str | None = None

    def __post_init__(self) -> None:
        if self.kind == "iana":
            if self.timezone is None or any(
                value is not None
                for value in (
                    self.standard_utc_offset_minutes,
                    self.daylight_utc_offset_minutes,
                    self.daylight_schedule_timezone,
                )
            ):
                raise ValueError("IANA broker clock requires only timezone")
            _zone(self.timezone)
            return
        if self.kind != "dst_schedule" or self.timezone is not None:
            raise ValueError("broker clock kind must be 'iana' or 'dst_schedule'")
        offsets = (self.standard_utc_offset_minutes, self.daylight_utc_offset_minutes)
        if any(type(value) is not int or not -1440 < value < 1440 for value in offsets):
            raise ValueError("broker clock offsets must be integer minutes within (-1440, 1440)")
        if offsets[0] == offsets[1]:
            raise ValueError("broker clock standard and daylight offsets must differ")
        if self.daylight_schedule_timezone is None:
            raise ValueError("DST-schedule broker clock requires daylight_schedule_timezone")
        _zone(self.daylight_schedule_timezone)

    def canonical_json(self) -> str:
        return json.dumps(
            {name: value for name, value in asdict(self).items() if value is not None},
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
        )

    def reference(self) -> str:
        """Keep legacy IANA authority bytes unchanged; type new rules as canonical JSON."""
        return self.timezone if self.kind == "iana" else self.canonical_json()  # type: ignore[return-value]

    def utc_offset_at(self, instant: datetime) -> timedelta:
        if not isinstance(instant, datetime) or instant.tzinfo is None:
            raise ValueError("offset lookup requires an aware instant")
        utc = instant.astimezone(UTC)
        if self.kind == "iana":
            return utc.astimezone(_zone(self.timezone)).utcoffset()  # type: ignore[arg-type,return-value]
        schedule = _zone(self.daylight_schedule_timezone)  # type: ignore[arg-type]
        minutes = (
            self.daylight_utc_offset_minutes
            if utc.astimezone(schedule).dst() != timedelta(0)
            else self.standard_utc_offset_minutes
        )
        return timedelta(minutes=minutes)  # type: ignore[arg-type]

    @classmethod
    def from_mapping(cls, value: object) -> Self:
        if not isinstance(value, dict):
            raise ValueError("broker_clock must be an object")
        try:
            return cls(**value)
        except TypeError as exc:
            raise ValueError("broker_clock has unknown or missing fields") from exc

    @classmethod
    def from_reference(cls, value: str) -> Self:
        if not isinstance(value, str) or not value or value != value.strip():
            raise ValueError("broker clock reference must be non-empty canonical text")
        if not value.startswith("{"):
            return cls("iana", timezone=value)
        try:
            payload = json.loads(value)
        except json.JSONDecodeError as exc:
            raise ValueError("broker clock reference is malformed") from exc
        clock = cls.from_mapping(payload)
        if clock.canonical_json() != value:
            raise ValueError("broker clock reference is not canonical")
        return clock


def _zone(name: str) -> ZoneInfo:
    if not isinstance(name, str) or not name or name != name.strip():
        raise ValueError("IANA timezone must be non-empty canonical text")
    try:
        return ZoneInfo(name)
    except ZoneInfoNotFoundError as exc:
        raise ValueError(f"unknown IANA timezone {name!r}") from exc


def broker_local_to_utc(value: str | datetime, clock: BrokerClock) -> datetime:
    """Convert one naive broker-local instant, rejecting gaps and folds."""
    try:
        local = datetime.fromisoformat(value) if isinstance(value, str) else value
    except (TypeError, ValueError) as exc:
        raise ValueError("broker time must be a parseable naive local instant") from exc
    if not isinstance(local, datetime) or local.tzinfo is not None:
        raise ValueError("broker time must be a naive local instant")
    if clock.kind == "iana":
        zone = _zone(clock.timezone)  # type: ignore[arg-type]
        candidates = {local.replace(tzinfo=zone, fold=fold).astimezone(UTC) for fold in (0, 1)}
        valid = {item for item in candidates if item.astimezone(zone).replace(tzinfo=None) == local}
    else:
        valid = set()
        for minutes in {
            clock.standard_utc_offset_minutes,
            clock.daylight_utc_offset_minutes,
        }:
            candidate = (local - timedelta(minutes=minutes)).replace(tzinfo=UTC)  # type: ignore[arg-type]
            if timedelta(minutes=minutes) == clock.utc_offset_at(candidate):  # type: ignore[arg-type]
                valid.add(candidate)
    if len(valid) != 1:
        label = "ambiguous" if len(valid) > 1 else "nonexistent"
        raise ValueError(f"broker time is {label} under the declared clock rule")
    return valid.pop()


__all__ = ["BrokerClock", "broker_local_to_utc"]
