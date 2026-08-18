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


@dataclass(frozen=True, slots=True)
class AuthenticatedCausalityEnvelope:
    """Versioned causal evidence whose payload is signed by the shared authority."""

    identity: CausalRunIdentity
    manifest: tuple[CausalDependency, ...]
    metadata: StrategyCausalityMetadata
    result: CausalityResult
    signature: str = ""

    def payload_json(self) -> str:
        return json.dumps(
            {
                "schema": "rtb.causality-evidence/v1",
                "identity": dataclasses.asdict(self.identity),
                "manifest": [dataclasses.asdict(item) for item in self.manifest],
                "metadata": dataclasses.asdict(self.metadata),
                "result": dataclasses.asdict(self.result),
            },
            sort_keys=True,
            separators=(",", ":"),
        )

    def canonical_json(self) -> str:
        return json.dumps(
            {"payload": json.loads(self.payload_json()), "signature": self.signature},
            sort_keys=True,
            separators=(",", ":"),
        )

    @classmethod
    def from_json(cls, value: str) -> AuthenticatedCausalityEnvelope:
        outer = json.loads(value)
        payload = outer["payload"]
        if payload.pop("schema") != "rtb.causality-evidence/v1":
            raise ValueError("unsupported causal evidence schema")
        identity = CausalRunIdentity(**payload["identity"])
        manifest = tuple(CausalDependency(**item) for item in payload["manifest"])
        metadata_payload = payload["metadata"]
        metadata = StrategyCausalityMetadata(
            required_warmup_bars=metadata_payload["required_warmup_bars"],
            available_warmup_bars=metadata_payload["available_warmup_bars"],
            observations=tuple(
                CausalObservation(**item) for item in metadata_payload["observations"]
            ),
        )
        result_payload = payload["result"]
        result = CausalityResult(
            CausalityVerdict(result_payload["verdict"]),
            tuple(CausalityIssue(**item) for item in result_payload["issues"]),
        )
        envelope = cls(identity, manifest, metadata, result, outer["signature"])
        if envelope.canonical_json() != value:
            raise ValueError("causal evidence is not canonical JSON")
        return envelope
