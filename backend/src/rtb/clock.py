"""Explicit timestamp provenance for values crossing MT5 boundaries."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum


class TimestampBasis(StrEnum):
    UTC = "utc"
    BROKER_SERVER_NAIVE_UNKNOWN_OFFSET = "broker_server_naive_unknown_offset"


@dataclass(frozen=True, slots=True)
class TimestampValue:
    value: str
    basis: TimestampBasis
