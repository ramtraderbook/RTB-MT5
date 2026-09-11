"""Canonical, fail-closed evidence for effective MT5 tester execution."""

from __future__ import annotations

import dataclasses
import hashlib
import json
import re
import secrets
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Self, cast

from rtb.execution_receipt import parse_canonical_utc
from rtb.execution_receipt_snapshot import ExecutionReceiptSnapshot
from rtb.tester.errors import TickDataError
from rtb.tester.profile import TesterExecutionProfile

__all__ = [
    "DatasetAttestation",
    "EffectiveRunInputs",
    "EffectiveTesterConfiguration",
    "InconclusiveTesterReceiptError",
    "PostRunEvidence",
    "ReservationIdentity",
    "TesterExecutionReceipt",
    "hash_report",
]

_SHA256 = re.compile(r"^[0-9a-f]{64}$")
_ATTEMPT_NONCE = re.compile(r"^[0-9a-f]{32}$")


def _parse_canonical_utc(text: str) -> datetime:
    """Compatibility wrapper for the root canonical receipt primitive."""
    return parse_canonical_utc(text)


class InconclusiveTesterReceiptError(ValueError):
    """A receipt cannot authorize decisive evidence."""


@dataclass(frozen=True, slots=True)
class ReservationIdentity:
    """Canonical facts known and charged before the tester process is spawned."""

    candidate_id: str
    code_sha256: str
    requested_profile_sha256: str
    terminal_id: str
    terminal_build: int
    dataset_sha256: str
    model: int
    requested_period: str
    requested_parameters_json: str
    requested_window_from_utc: str
    requested_window_to_utc: str
    attempt_nonce: str = dataclasses.field(default_factory=lambda: secrets.token_hex(16))
    campaign_id: str = ""
    design_sha256: str = ""
    campaign_profile_sha256: str = ""
    causal_authority_sha256: str = ""
    generation_attempt_id: str = ""
    generation_seed_sha256: str = ""
    attestation_plan_sha256: str = ""

    def require_complete(self, *, legacy: bool = False, generation_required: bool = False) -> None:
        if not isinstance(self.attempt_nonce, str) or not _ATTEMPT_NONCE.fullmatch(
            self.attempt_nonce
        ):
            raise InconclusiveTesterReceiptError("attempt nonce is missing or malformed")
        if not self.candidate_id.strip() or (not legacy and not self.campaign_id.strip()):
            raise InconclusiveTesterReceiptError("campaign or candidate identity is incomplete")
        digests = [self.code_sha256, self.requested_profile_sha256]
        if not legacy:
            digests.extend((self.design_sha256, self.campaign_profile_sha256,
                            self.causal_authority_sha256))
        if not all(_valid_digest(value) for value in digests):
            raise InconclusiveTesterReceiptError("profile identity is incomplete")
        if generation_required and not all(_valid_digest(value) for value in (
            self.generation_attempt_id, self.generation_seed_sha256,
            self.attestation_plan_sha256,
        )):
            raise InconclusiveTesterReceiptError("generation authority is incomplete")
        if (
            not self.terminal_id
            or not isinstance(self.terminal_build, int)
            or self.terminal_build <= 0
        ):
            raise InconclusiveTesterReceiptError("terminal identity is incomplete")
        if not _valid_digest(self.dataset_sha256) or self.model != 4:
            raise InconclusiveTesterReceiptError("dataset or tester model identity is incomplete")
        if not isinstance(self.requested_period, str) or not self.requested_period.strip():
            raise InconclusiveTesterReceiptError("tester period identity is incomplete")
        try:
            parameters = json.loads(self.requested_parameters_json)
            canonical = json.dumps(
                parameters, sort_keys=True, separators=(",", ":"), allow_nan=False
            )
            start = _parse_canonical_utc(self.requested_window_from_utc)
            end = _parse_canonical_utc(self.requested_window_to_utc)
        except (TypeError, ValueError, json.JSONDecodeError) as exc:
            raise InconclusiveTesterReceiptError("effective parameters are malformed") from exc
        if not isinstance(parameters, dict) or canonical != self.requested_parameters_json:
            raise InconclusiveTesterReceiptError("requested parameters are not canonical")
        if start >= end:
            raise InconclusiveTesterReceiptError("tester window is missing or reversed")

    def canonical_json(self, *, legacy: bool = False) -> str:
        payload = dataclasses.asdict(self)
        if legacy:
            for field in ("campaign_id", "design_sha256", "campaign_profile_sha256",
                          "causal_authority_sha256"):
                payload.pop(field)
        if not any((self.generation_attempt_id, self.generation_seed_sha256,
                    self.attestation_plan_sha256)):
            for field in ("generation_attempt_id", "generation_seed_sha256",
                          "attestation_plan_sha256"):
                payload.pop(field)
        return json.dumps(
            payload, sort_keys=True, separators=(",", ":"),
            ensure_ascii=False, allow_nan=False,
        )

    def canonical_sha256(self, *, legacy: bool = False) -> str:
        return hashlib.sha256(self.canonical_json(legacy=legacy).encode("utf-8")).hexdigest()


@dataclass(frozen=True, slots=True)
class PostRunEvidence:
    """Typed facts observed only after MT5 has produced the run report."""

    reservation_sha256: str
    terminal_id: str
    terminal_build: int
    dataset_sha256: str
    model: int
    actual_period: str
    effective_parameters_json: str
    actual_window_from_utc: str
    actual_window_to_utc: str
    report_sha256: str
    causal_authority_sha256: str = ""
    delivered_stream_count: int = -1
    delivered_stream_sha256: str = ""
    frame_sha256: str = ""
    spawn_origin_json: str = ""
    artifact_evidence_json: str = ""
    owned_composite_sha256: str = ""

    def require_complete(self, *, legacy: bool = False, owned_required: bool = False) -> None:
        if not _valid_digest(self.reservation_sha256) or (
            not legacy and not _valid_digest(self.causal_authority_sha256)
        ):
            raise InconclusiveTesterReceiptError("reservation digest is missing or malformed")
        if (
            not self.terminal_id
            or not isinstance(self.terminal_build, int)
            or self.terminal_build <= 0
        ):
            raise InconclusiveTesterReceiptError("observed terminal identity is incomplete")
        if not _valid_digest(self.dataset_sha256) or self.model != 4:
            raise InconclusiveTesterReceiptError("observed dataset or model is incomplete")
        if not legacy and (
            type(self.delivered_stream_count) is not int
            or self.delivered_stream_count < 0
            or not _valid_digest(self.delivered_stream_sha256)
            or not _valid_digest(self.frame_sha256)
        ):
            raise InconclusiveTesterReceiptError("delivered stream or frame evidence is incomplete")
        owned_claimed = any(
            (self.spawn_origin_json, self.artifact_evidence_json, self.owned_composite_sha256)
        )
        if owned_required or owned_claimed:
            try:
                from rtb.owned_process import (
                    PostRunArtifactEvidence,
                    SpawnOriginIdentity,
                    owned_artifact_composite_sha256,
                )
                origin = SpawnOriginIdentity(**json.loads(self.spawn_origin_json))
                artifacts = PostRunArtifactEvidence(**json.loads(self.artifact_evidence_json))
            except (TypeError, ValueError, json.JSONDecodeError) as exc:
                raise InconclusiveTesterReceiptError(
                    "owned process evidence is malformed"
                ) from exc
            if owned_artifact_composite_sha256(origin, artifacts) != self.owned_composite_sha256:
                raise InconclusiveTesterReceiptError("owned process composite digest mismatch")
            if artifacts.report_sha256 != self.report_sha256:
                raise InconclusiveTesterReceiptError("owned report digest mismatch")
        if (
            not isinstance(self.actual_period, str)
            or not self.actual_period.strip()
            or not _valid_digest(self.report_sha256)
        ):
            raise InconclusiveTesterReceiptError("observed period or report digest is incomplete")
        EffectiveRunInputs(
            self.actual_period,
            self.effective_parameters_json,
            self.actual_window_from_utc,
            self.actual_window_to_utc,
        ).require_canonical()


@dataclass(frozen=True, slots=True)
class EffectiveRunInputs:
    """Post-run observation of the tester inputs MT5 actually used."""

    period: str
    parameters_json: str
    window_from_utc: str
    window_to_utc: str

    def require_canonical(self) -> None:
        if not isinstance(self.period, str) or not self.period.strip():
            raise InconclusiveTesterReceiptError("observed tester period is missing")
        try:
            parameters = json.loads(self.parameters_json)
            canonical = json.dumps(
                parameters, sort_keys=True, separators=(",", ":"), allow_nan=False,
            )
            start = _parse_canonical_utc(self.window_from_utc)
            end = _parse_canonical_utc(self.window_to_utc)
        except (TypeError, ValueError, json.JSONDecodeError) as exc:
            raise InconclusiveTesterReceiptError(
                "observed effective parameters are malformed"
            ) from exc
        if not isinstance(parameters, dict) or canonical != self.parameters_json:
            raise InconclusiveTesterReceiptError(
                "observed effective parameters are not canonical"
            )
        if start >= end:
            raise InconclusiveTesterReceiptError("observed tester window is missing or reversed")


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
        values["timezone"] = profile.clock.reference()
        values.update(overrides)
        return cls(**cast(dict[str, Any], values))


@dataclass(frozen=True, slots=True)
class DatasetAttestation:
    pinned_sha256: str
    pre_run_sha256: str
    consumed_sha256: str | None
    post_run_sha256: str
    window_from_utc: str = ""
    window_to_utc: str = ""
    pinned_window_sha256: str = ""
    pinned_count: int = -1
    pre_run_count: int = -1
    consumed_count: int = -1
    post_run_count: int = -1

    @property
    def conclusive(self) -> bool:
        if self.pinned_window_sha256:
            digests = (
                self.pinned_window_sha256,
                self.pre_run_sha256,
                self.consumed_sha256,
                self.post_run_sha256,
            )
            counts = (
                self.pinned_count,
                self.pre_run_count,
                self.consumed_count,
                self.post_run_count,
            )
            return (
                all(_valid_digest(item) for item in digests)
                and len(set(digests)) == 1
                and all(type(item) is int and item >= 0 for item in counts)
                and len(set(counts)) == 1
                and bool(self.window_from_utc and self.window_to_utc)
            )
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
    reservation_identity: ReservationIdentity | None = None
    post_run_evidence: PostRunEvidence | None = None

    @classmethod
    def create(
        cls,
        *,
        requested_profile: TesterExecutionProfile,
        effective: EffectiveTesterConfiguration,
        dataset: DatasetAttestation,
        report_sha256: str | None,
        recorded_at_utc: str,
        reservation_identity: ReservationIdentity | None = None,
        post_run_evidence: PostRunEvidence | None = None,
    ) -> Self:
        return cls(
            schema_version=(
                6 if post_run_evidence is not None and post_run_evidence.owned_composite_sha256
                else 5 if post_run_evidence is not None and post_run_evidence.frame_sha256
                else 4 if reservation_identity is not None and post_run_evidence is not None
                else 1
            ),
            requested_profile_json=requested_profile.canonical_json(),
            requested_profile_sha256=requested_profile.canonical_sha256(),
            effective=effective,
            dataset=dataset,
            report_sha256=report_sha256,
            recorded_at_utc=recorded_at_utc,
            reservation_identity=reservation_identity,
            post_run_evidence=post_run_evidence,
        )

    def canonical_json(self) -> str:
        payload = dataclasses.asdict(self)
        if self.schema_version < 6 and payload["reservation_identity"] is not None:
            for field in ("generation_attempt_id", "generation_seed_sha256",
                          "attestation_plan_sha256"):
                payload["reservation_identity"].pop(field)
            if payload["post_run_evidence"] is not None:
                for field in ("spawn_origin_json", "artifact_evidence_json",
                              "owned_composite_sha256"):
                    payload["post_run_evidence"].pop(field)
        if self.schema_version == 3:
            for field in ("campaign_id", "design_sha256", "campaign_profile_sha256",
                          "causal_authority_sha256"):
                payload["reservation_identity"].pop(field)
            payload["post_run_evidence"].pop("causal_authority_sha256")
            for field in ("delivered_stream_count", "delivered_stream_sha256", "frame_sha256"):
                payload["post_run_evidence"].pop(field)
        elif self.schema_version == 4:
            for field in ("delivered_stream_count", "delivered_stream_sha256", "frame_sha256"):
                payload["post_run_evidence"].pop(field)
        return json.dumps(
            payload, sort_keys=True, separators=(",", ":"),
            ensure_ascii=False, allow_nan=False,
        )

    def canonical_sha256(self) -> str:
        return hashlib.sha256(self.canonical_json().encode("utf-8")).hexdigest()

    def reservation_identity_json(self) -> str:
        self.require_decisive()
        assert self.reservation_identity is not None
        return self.reservation_identity.canonical_json(legacy=self.schema_version == 3)

    def reservation_identity_sha256(self) -> str:
        self.require_decisive()
        assert self.reservation_identity is not None
        return self.reservation_identity.canonical_sha256(legacy=self.schema_version == 3)

    def require_decisive(self) -> None:
        # Keep JSON-visible cross-field authority in the stdlib-only snapshot so
        # storage projections and typed execution cannot drift.  The checks below
        # intentionally retain tester-only manifest-window and owned-artifact
        # semantics.
        try:
            ExecutionReceiptSnapshot.from_json(self.canonical_json())
        except ValueError as exc:
            raise InconclusiveTesterReceiptError(str(exc)) from exc
        try:
            profile = TesterExecutionProfile.from_json(self.requested_profile_json)
        except (TypeError, ValueError, json.JSONDecodeError) as exc:
            raise InconclusiveTesterReceiptError("requested tester profile is malformed") from exc
        if profile.canonical_sha256() != self.requested_profile_sha256:
            raise InconclusiveTesterReceiptError("requested tester profile digest mismatch")
        profile.require_decisive()
        for field in dataclasses.fields(EffectiveTesterConfiguration):
            expected = (
                profile.clock.reference()
                if field.name == "timezone"
                else getattr(profile, field.name)
            )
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
        if (
            self.schema_version not in {3, 4, 5, 6}
            or self.reservation_identity is None
            or self.post_run_evidence is None
        ):
            raise InconclusiveTesterReceiptError(
                "decisive evidence requires reservation and post-run evidence"
            )
        reservation = self.reservation_identity
        observed = self.post_run_evidence
        legacy = self.schema_version == 3
        reservation.require_complete(
            legacy=legacy, generation_required=self.schema_version >= 6
        )
        observed.require_complete(
            legacy=self.schema_version < 5, owned_required=self.schema_version >= 6
        )
        try:
            from rtb.tester.tickdata import (
                parse_evaluation_dataset_manifest,
                require_evaluation_window,
            )

            manifest = parse_evaluation_dataset_manifest(profile.dataset_snapshot_json)
        except (TypeError, ValueError, TickDataError):
            manifest = None
        if manifest is not None:
            window = require_evaluation_window(
                manifest,
                reservation.requested_window_from_utc,
                reservation.requested_window_to_utc,
            )
            if (
                self.dataset.window_from_utc,
                self.dataset.window_to_utc,
                self.dataset.pinned_window_sha256,
                self.dataset.pinned_count,
            ) != (window.start_utc, window.end_utc, window.tick_sha256, window.count):
                raise InconclusiveTesterReceiptError(
                    "dataset attestation is not bound to the requested manifest window"
                )
            if (
                observed.delivered_stream_sha256 != window.tick_sha256
                or observed.delivered_stream_count != window.count
            ):
                raise InconclusiveTesterReceiptError(
                    "same-spawn delivered stream differs from the pinned window"
                )
        if observed.reservation_sha256 != reservation.canonical_sha256(legacy=legacy):
            raise InconclusiveTesterReceiptError("post-run reservation digest mismatch")
        expected_pairs = {
            "profile": (reservation.requested_profile_sha256, self.requested_profile_sha256),
            "terminal": (
                (reservation.terminal_id, reservation.terminal_build),
                (observed.terminal_id, observed.terminal_build),
            ),
            "effective terminal": (
                (observed.terminal_id, observed.terminal_build),
                (self.effective.terminal_id, self.effective.terminal_build),
            ),
            "dataset": (reservation.dataset_sha256, observed.dataset_sha256),
            "consumed dataset": (
                observed.dataset_sha256,
                profile.dataset_sha256 if manifest is not None else self.dataset.consumed_sha256,
            ),
            "model": (reservation.model, observed.model),
            "effective model": (observed.model, self.effective.model),
            "period": (reservation.requested_period, observed.actual_period),
            "parameters": (
                reservation.requested_parameters_json,
                observed.effective_parameters_json,
            ),
            "window": (
                (reservation.requested_window_from_utc, reservation.requested_window_to_utc),
                (observed.actual_window_from_utc, observed.actual_window_to_utc),
            ),
            "report digest": (observed.report_sha256, self.report_sha256),
        }
        if not legacy:
            expected_pairs["causal authority"] = (
                reservation.causal_authority_sha256, observed.causal_authority_sha256,
            )
        for label, (expected, actual) in expected_pairs.items():
            if actual != expected:
                raise InconclusiveTesterReceiptError(
                    f"{label} mismatch: expected {expected!r}, got {actual!r}"
                )

    @classmethod
    def from_json(cls, value: str) -> Self:
        snapshot = ExecutionReceiptSnapshot.from_json(value)
        payload = json.loads(snapshot.canonical_json)
        if isinstance(payload["effective"].get("sessions"), list):
            payload["effective"]["sessions"] = tuple(payload["effective"]["sessions"])
        payload["effective"] = EffectiveTesterConfiguration(**payload["effective"])
        payload["dataset"] = DatasetAttestation(**payload["dataset"])
        if payload.get("reservation_identity") is not None:
            payload["reservation_identity"] = ReservationIdentity(
                **payload["reservation_identity"]
            )
        if payload.get("post_run_evidence") is not None:
            payload["post_run_evidence"] = PostRunEvidence(**payload["post_run_evidence"])
        return cls(**payload)


def hash_report(path: str) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(64 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()
