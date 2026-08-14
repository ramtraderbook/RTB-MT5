"""Canonical, fail-closed evidence for effective MT5 tester execution."""

from __future__ import annotations

import dataclasses
import hashlib
import json
import re
from dataclasses import dataclass
from typing import Self

from rtb.tester.profile import TesterExecutionProfile

__all__ = [
    "DatasetAttestation",
    "EffectiveTesterConfiguration",
    "InconclusiveTesterReceiptError",
    "TesterExecutionReceipt",
    "hash_report",
]

_SHA256 = re.compile(r"^[0-9a-f]{64}$")


class InconclusiveTesterReceiptError(ValueError):
    """A receipt cannot authorize decisive evidence."""


def _valid_digest(value: str | None) -> bool:
    return isinstance(value, str) and _SHA256.fullmatch(value) is not None


@dataclass(frozen=True, slots=True)
class EffectiveTesterConfiguration:
    model: int
    deposit: float
    currency: str
    leverage: int
    terminal_id: str
    terminal_build: int
    tester_agent: str
    broker: str
    data_server: str
    account_mode: str
    symbol: str
    symbol_suffix: str
    symbol_digits: int
    point: float
    contract_size: float
    volume_min: float
    volume_max: float
    volume_step: float
    stops_level_points: int
    freeze_level_points: int
    spread_points: float
    commission_per_lot: float
    swap_long: float
    swap_short: float
    slippage_points: float
    sessions: tuple[str, ...]
    timezone: str

    @classmethod
    def from_profile(cls, profile: TesterExecutionProfile, **overrides: object) -> Self:
        values: dict[str, object] = {
            field.name: getattr(profile, field.name) for field in dataclasses.fields(cls)
        }
        values.update(overrides)
        return cls(**values)


@dataclass(frozen=True, slots=True)
class DatasetAttestation:
    pinned_sha256: str
    pre_run_sha256: str
    consumed_sha256: str | None
    post_run_sha256: str

    @property
    def conclusive(self) -> bool:
        values = (
            self.pinned_sha256,
            self.pre_run_sha256,
            self.consumed_sha256,
            self.post_run_sha256,
        )
        return all(_valid_digest(item) for item in values) and len(set(values)) == 1


@dataclass(frozen=True, slots=True)
class TesterExecutionReceipt:
    schema_version: int
    requested_profile_json: str
    requested_profile_sha256: str
    effective: EffectiveTesterConfiguration
    dataset: DatasetAttestation
    report_sha256: str | None
    recorded_at_utc: str

    @classmethod
    def create(
        cls,
        *,
        requested_profile: TesterExecutionProfile,
        effective: EffectiveTesterConfiguration,
        dataset: DatasetAttestation,
        report_sha256: str | None,
        recorded_at_utc: str,
    ) -> Self:
        return cls(
            schema_version=1,
            requested_profile_json=requested_profile.canonical_json(),
            requested_profile_sha256=requested_profile.canonical_sha256(),
            effective=effective,
            dataset=dataset,
            report_sha256=report_sha256,
            recorded_at_utc=recorded_at_utc,
        )

    def canonical_json(self) -> str:
        return json.dumps(
            dataclasses.asdict(self), sort_keys=True, separators=(",", ":"),
            ensure_ascii=False, allow_nan=False,
        )

    def canonical_sha256(self) -> str:
        return hashlib.sha256(self.canonical_json().encode("utf-8")).hexdigest()

    def require_decisive(self) -> None:
        try:
            profile = TesterExecutionProfile.from_json(self.requested_profile_json)
        except (TypeError, ValueError, json.JSONDecodeError) as exc:
            raise InconclusiveTesterReceiptError("requested tester profile is malformed") from exc
        if profile.canonical_sha256() != self.requested_profile_sha256:
            raise InconclusiveTesterReceiptError("requested tester profile digest mismatch")
        profile.require_decisive()
        for field in dataclasses.fields(EffectiveTesterConfiguration):
            expected = getattr(profile, field.name)
            actual = getattr(self.effective, field.name)
            if actual != expected:
                raise InconclusiveTesterReceiptError(
                    f"effective tester {field.name} mismatch: expected {expected!r}, got {actual!r}"
                )
        if not self.dataset.conclusive:
            raise InconclusiveTesterReceiptError(
                "dataset pre-run, consumed, post-run, and pinned digests must all match"
            )
        if self.dataset.pinned_sha256 != profile.dataset_sha256:
            raise InconclusiveTesterReceiptError(
                "dataset attestation does not match the requested profile dataset"
            )
        if not _valid_digest(self.report_sha256):
            raise InconclusiveTesterReceiptError("report attestation is missing or malformed")

    @classmethod
    def from_json(cls, value: str) -> Self:
        payload = json.loads(value)
        if isinstance(payload["effective"].get("sessions"), list):
            payload["effective"]["sessions"] = tuple(payload["effective"]["sessions"])
        payload["effective"] = EffectiveTesterConfiguration(**payload["effective"])
        payload["dataset"] = DatasetAttestation(**payload["dataset"])
        return cls(**payload)


def hash_report(path: str) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(64 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()
