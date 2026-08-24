"""Fail-closed owned-terminal capacity admission for staged M1 screening."""

from __future__ import annotations

import configparser
import math
import re
from dataclasses import dataclass
from datetime import date
from pathlib import Path

_PRE_SCREENING_STATES = frozenset(
    {"IDEA", "GENERATED", "COMPILED", "SMOKE_TEST_PASSED", "BACKTESTED"}
)
_UTC_DATE = re.compile(r"(?P<day>\d{4}-\d{2}-\d{2})")
_UTC_MIDNIGHT = re.compile(r"(?P<day>\d{4}-\d{2}-\d{2})T00:00:00Z")


class M1CapacityError(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class M1CapacityEvidence:
    declared_capacity: int
    required_capacity: int

    def as_dict(self) -> dict[str, int]:
        return {
            "declared_capacity": self.declared_capacity,
            "required_capacity": self.required_capacity,
        }


def _utc_day(value: object) -> date:
    if not isinstance(value, str):
        raise M1CapacityError("campaign M1 capacity bounds are invalid")
    match = _UTC_DATE.fullmatch(value) or _UTC_MIDNIGHT.fullmatch(value)
    if match is None:
        raise M1CapacityError("campaign M1 capacity bounds are invalid")
    try:
        result = date.fromisoformat(match.group("day"))
    except ValueError as exc:
        raise M1CapacityError("campaign M1 capacity bounds are invalid") from exc
    if result.isoformat() != match.group("day"):
        raise M1CapacityError("campaign M1 capacity bounds are invalid")
    return result


def _required_capacity(train_start_utc: str, oos_start_utc: str) -> int:
    start = _utc_day(train_start_utc)
    end = _utc_day(oos_start_utc)
    seconds = (end - start).total_seconds()
    if seconds <= 0:
        raise M1CapacityError("campaign M1 capacity bounds are invalid")
    return math.ceil(seconds / 60)


def _declared_capacity(common_ini: Path) -> int:
    try:
        raw = common_ini.read_bytes()
        text = (
            raw.decode("utf-16")
            if raw.startswith((b"\xff\xfe", b"\xfe\xff"))
            else raw.decode("utf-8-sig")
        )
        parser = configparser.ConfigParser(
            interpolation=None, strict=True, empty_lines_in_values=False
        )
        parser.optionxform = str
        parser.read_string(text)
    except (OSError, UnicodeError, configparser.Error) as exc:
        raise M1CapacityError(
            "owned terminal common.ini cannot prove Charts/MaxBars"
        ) from exc
    charts = [section for section in parser.sections() if section.casefold() == "charts"]
    if charts != ["Charts"]:
        raise M1CapacityError(
            "owned terminal common.ini must declare exactly one [Charts] MaxBars"
        )
    max_bars = [name for name in parser["Charts"] if name.casefold() == "maxbars"]
    if max_bars != ["MaxBars"]:
        raise M1CapacityError(
            "owned terminal common.ini must declare exactly one [Charts] MaxBars"
        )
    value = parser["Charts"]["MaxBars"]
    if not value.isascii() or not value.isdecimal():
        raise M1CapacityError("owned terminal Charts/MaxBars must be a positive integer")
    declared = int(value)
    if declared < 1:
        raise M1CapacityError("owned terminal Charts/MaxBars must be a positive integer")
    return declared


def validate_m1_capacity(
    *, profile_bound: bool, candidate_state: str, terminal_path: str | Path,
    train_start_utc: str, oos_start_utc: str,
) -> M1CapacityEvidence | None:
    """Return shared API evidence only while profile-bound M1 screening remains."""
    if not profile_bound or candidate_state not in _PRE_SCREENING_STATES:
        return None
    required = _required_capacity(train_start_utc, oos_start_utc)
    declared = _declared_capacity(Path(terminal_path).parent / "Config" / "common.ini")
    evidence = M1CapacityEvidence(declared, required)
    if declared < required:
        raise M1CapacityError(
            "owned terminal M1 capacity is insufficient: "
            f"declared={declared}, required={required}"
        )
    return evidence
