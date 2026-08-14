"""Typed, deterministic evidence that a strategy reads only available data."""

from __future__ import annotations

import dataclasses
import json
from dataclasses import dataclass
from enum import StrEnum


class CausalityVerdict(StrEnum):
    PASS = "PASS"
    REJECT = "REJECT"
    INCONCLUSIVE = "INCONCLUSIVE"


class CausalityPreconditionError(Exception):
    """A profile-bound candidate lacks conclusively passing causal evidence."""


@dataclass(frozen=True, slots=True)
class CausalObservation:
    rule_id: str
    timeframe: str
    source_open_utc: str
    source_close_utc: str
    available_at_utc: str
    decision_at_utc: str


@dataclass(frozen=True, slots=True)
class StrategyCausalityMetadata:
    required_warmup_bars: int | None
    available_warmup_bars: int | None
    observations: tuple[CausalObservation, ...]


@dataclass(frozen=True, slots=True)
class CausalityIssue:
    rule: str
    subject: str
    decision_at_utc: str | None
    detail: str
    conclusive_violation: bool


@dataclass(frozen=True, slots=True)
class CausalityResult:
    verdict: CausalityVerdict
    issues: tuple[CausalityIssue, ...]

    def canonical_json(self) -> str:
        return json.dumps(dataclasses.asdict(self), sort_keys=True, separators=(",", ":"))
