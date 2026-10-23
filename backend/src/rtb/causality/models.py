"""Typed, deterministic evidence that a strategy reads only available data."""

from __future__ import annotations

import dataclasses
import json
import re
from dataclasses import dataclass
from enum import StrEnum

from rtb.broker_clock import BrokerClock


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
    campaign_profile_sha256: str
    profile_sha256: str
    candidate_id: str
    design_sha256: str
    code_sha256: str
    causal_authority_sha256: str
    attempt_id: str
    reservation_sha256: str
    receipt_sha256: str
    attempt_outcome_sha256: str
    report_sha256: str
    diagnostic_run_sha256: str
    terminal_id: str
    terminal_build: int
    dataset_sha256: str
    model: int
    parameters_json: str
    period: str
    window_from_utc: str
    window_to_utc: str

    def canonical_json(self) -> str:
        text_fields = (self.campaign_id, self.candidate_id, self.terminal_id, self.period)
        digests = (
            self.campaign_profile_sha256,
            self.profile_sha256,
            self.design_sha256,
            self.code_sha256,
            self.causal_authority_sha256,
            self.attempt_id,
            self.reservation_sha256,
            self.receipt_sha256,
            self.attempt_outcome_sha256,
            self.report_sha256,
            self.diagnostic_run_sha256,
        )
        if any(not isinstance(value, str) or not value.strip() for value in text_fields):
            raise ValueError("causal run identity is incomplete")
        if any(not isinstance(value, str) or not _SHA256.fullmatch(value) for value in digests):
            raise ValueError("causal run identity digest is missing or malformed")
        if not self.window_from_utc or not self.window_to_utc:
            raise ValueError("causal run identity window is incomplete")
        try:
            parameters = json.loads(self.parameters_json)
            canonical = json.dumps(parameters, sort_keys=True, separators=(",", ":"),
                                   allow_nan=False)
        except (TypeError, ValueError, json.JSONDecodeError) as exc:
            raise ValueError("causal parameters are malformed") from exc
        if (not isinstance(parameters, dict) or canonical != self.parameters_json
                or type(self.terminal_build) is not int or self.terminal_build <= 0
                or self.model != 4):
            raise ValueError("causal runtime identity is malformed")
        return json.dumps(dataclasses.asdict(self), sort_keys=True, separators=(",", ":"))


@dataclass(frozen=True, slots=True)
class CausalDependency:
    """One exact indicator/timeframe dependency in canonical evaluation order."""

    indicator: str
    timeframe: str
    required_warmup_bars: int


@dataclass(frozen=True, slots=True)
class CausalObservation:
    rule_id: str
    timeframe: str
    source_open_utc: str
    source_close_utc: str
    available_at_utc: str
    decision_at_utc: str
    available_warmup_bars: int | None = None


@dataclass(frozen=True, slots=True)
class StrategyCausalityMetadata:
    required_warmup_bars: int | None
    available_warmup_bars: int | None
    observations: tuple[CausalObservation, ...]
    broker_clock: BrokerClock | None = None

    def __post_init__(self) -> None:
        if self.broker_clock is not None and not isinstance(self.broker_clock, BrokerClock):
            raise ValueError("causal broker clock must be a validated BrokerClock")

    def canonical_json(self) -> str:
        # Omitting an absent clock preserves every historical v2/v3 signed byte.
        document = dataclasses.asdict(self)
        document.pop("broker_clock")
        if self.broker_clock is not None:
            document["broker_clock"] = json.loads(self.broker_clock.canonical_json())
        return json.dumps(document, sort_keys=True, separators=(",", ":"), allow_nan=False)

    @classmethod
    def from_document(cls, value: object) -> StrategyCausalityMetadata:
        if not isinstance(value, dict):
            raise ValueError("causal metadata must be an object")
        required = {"required_warmup_bars", "available_warmup_bars", "observations"}
        if not required <= set(value) or set(value) - required - {"broker_clock"}:
            raise ValueError("causal metadata fields are invalid")
        return cls(
            value["required_warmup_bars"], value["available_warmup_bars"],
            tuple(CausalObservation(**item) for item in value["observations"]),
            BrokerClock.from_mapping(value["broker_clock"]) if "broker_clock" in value else None,
        )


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
    schema_version: int = 3

    def payload_json(self) -> str:
        if self.schema_version not in {2, 3, 4}:
            raise ValueError("unsupported causal evidence schema")
        if self.schema_version < 4 and self.metadata.broker_clock is not None:
            raise ValueError("legacy causal evidence cannot contain a broker clock")
        return json.dumps(
            {
                "schema": f"rtb.causality-evidence/v{self.schema_version}",
                "identity": dataclasses.asdict(self.identity),
                "manifest": [dataclasses.asdict(item) for item in self.manifest],
                "metadata": json.loads(self.metadata.canonical_json()),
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
        schema = payload.pop("schema")
        if schema not in {"rtb.causality-evidence/v2", "rtb.causality-evidence/v3",
                          "rtb.causality-evidence/v4"}:
            raise ValueError("unsupported causal evidence schema")
        schema_version = int(schema.rsplit("v", 1)[1])
        identity = CausalRunIdentity(**payload["identity"])
        manifest = tuple(CausalDependency(**item) for item in payload["manifest"])
        metadata = StrategyCausalityMetadata.from_document(payload["metadata"])
        result_payload = payload["result"]
        result = CausalityResult(
            CausalityVerdict(result_payload["verdict"]),
            tuple(CausalityIssue(**item) for item in result_payload["issues"]),
        )
        envelope = cls(identity, manifest, metadata, result, outer["signature"], schema_version)
        if envelope.canonical_json() != value:
            raise ValueError("causal evidence is not canonical JSON")
        return envelope
