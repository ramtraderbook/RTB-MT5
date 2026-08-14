"""Typed, secret-safe pipeline event contracts."""

from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass
from enum import StrEnum

_SHA256 = re.compile(r"[0-9a-f]{64}")


class EventOutcome(StrEnum):
    STARTED = "started"
    COMPLETED = "completed"
    REFUSED = "refused"
    FAILED = "failed"
    INCONCLUSIVE = "inconclusive"
    LOST = "lost"


class TelemetryReason(StrEnum):
    GATE_REFUSED = "gate_refused"
    INSUFFICIENT_EVIDENCE = "insufficient_evidence"
    INPUT_BINDING_REFUSED = "input_binding_refused"
    PIPELINE_FAILURE = "pipeline_failure"
    JOB_REFUSED = "job_refused"
    JOB_FAILED = "job_failed"
    JOB_LOST = "job_lost"


@dataclass(frozen=True, slots=True)
class PipelineEvent:
    """A deliberately closed event schema; arbitrary context is not accepted."""

    stage: str
    attempt: int
    duration_ms: int
    outcome: EventOutcome
    campaign_id: str | None = None
    candidate_id: str | None = None
    design_id: str | None = None
    job_id: str | None = None
    cost: int | None = None
    reason: TelemetryReason | None = None
    profile_sha256: str | None = None
    evidence_sha256: str | None = None
    event_version: int = 1

    def __post_init__(self) -> None:
        if not isinstance(self.stage, str) or not self.stage.strip():
            raise ValueError("stage must be a non-empty string")
        if isinstance(self.attempt, bool) or not isinstance(self.attempt, int) or self.attempt < 1:
            raise ValueError("attempt must be an int >= 1")
        if (
            isinstance(self.duration_ms, bool)
            or not isinstance(self.duration_ms, int)
            or self.duration_ms < 0
        ):
            raise ValueError("duration_ms must be a non-negative int")
        if self.cost is not None and (
            isinstance(self.cost, bool) or not isinstance(self.cost, int) or self.cost < 0
        ):
            raise ValueError("cost must be a non-negative int when present")
        for name in ("campaign_id", "candidate_id", "design_id", "job_id"):
            value = getattr(self, name)
            if value is not None and (not isinstance(value, str) or not value.strip()):
                raise ValueError(f"{name} must be a non-empty string when present")
        for name in ("profile_sha256", "evidence_sha256"):
            value = getattr(self, name)
            if value is not None and _SHA256.fullmatch(value) is None:
                raise ValueError(f"{name} must be a lowercase SHA-256 digest when present")
        if self.event_version != 1:
            raise ValueError("unsupported telemetry event version")

    def to_json(self) -> str:
        payload = asdict(self)
        payload["outcome"] = self.outcome.value
        payload["reason"] = self.reason.value if self.reason is not None else None
        return json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False)


__all__ = ["EventOutcome", "PipelineEvent", "TelemetryReason"]
