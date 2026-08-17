"""Typed, deterministic evidence that a strategy reads only available data."""

from __future__ import annotations

import dataclasses
import json
import re
from dataclasses import dataclass
from enum import StrEnum


class CausalityVerdict(StrEnum):
    PASS = "PASS"
    REJECT = "REJECT"
    INCONCLUSIVE = "INCONCLUSIVE"


class CausalityPreconditionError(Exception):
    """A profile-bound candidate lacks conclusively passing causal evidence."""


_SHA256 = re.compile(r"[0-9a-f]{64}")


@dataclass(frozen=True, slots=True)
class CausalRunIdentity:
    """Canonical identities of the exact professional run being evaluated."""

    campaign_id: str
    profile_sha256: str
    candidate_id: str
    code_sha256: str
    attempt_id: str
    reservation_sha256: str
    receipt_sha256: str
    diagnostic_run_sha256: str
    window_from_utc: str
    window_to_utc: str

    def canonical_json(self) -> str:
        text_fields = (self.campaign_id, self.candidate_id)
        digests = (
            self.profile_sha256,
            self.code_sha256,
            self.attempt_id,
            self.reservation_sha256,
            self.receipt_sha256,
            self.diagnostic_run_sha256,
        )
        if any(not isinstance(value, str) or not value.strip() for value in text_fields):
            raise ValueError("causal run identity is incomplete")
        if any(not isinstance(value, str) or not _SHA256.fullmatch(value) for value in digests):
            raise ValueError("causal run identity digest is missing or malformed")
        if not self.window_from_utc or not self.window_to_utc:
            raise ValueError("causal run identity window is incomplete")
        return json.dumps(dataclasses.asdict(self), sort_keys=True, separators=(",", ":"))


@dataclass(frozen=True, slots=True)
class CausalDependency:
    """One exact indicator/timeframe dependency in canonical evaluation order."""

    indicator: str
    timeframe: str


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
