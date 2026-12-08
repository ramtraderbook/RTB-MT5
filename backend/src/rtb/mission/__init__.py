"""Provider-neutral automatic continuation for unattended-research missions.

A mission is a prospective, typed intent. Preview is pure and authorization
persists its exact digest. After one authorization, ``MissionAutomaticCoordinator``
persists each typed action before asking an injected external-agent adapter and
advances the supported action chain without further human confirmations. It never
constructs a model provider, executes MT5, or accepts source files: the adapter
returns only content-bound typed evidence digests. A crash after dispatch is
uncertain and is never blindly replayed; expiry, revocation, exhausted retries,
and unknown decisions stop durably for a human decision.
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from typing import TYPE_CHECKING, Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field, field_validator

if TYPE_CHECKING:
    from rtb.campaign_creation import CampaignCreationRequest
    from rtb.flow.models import StrategyDesign, StrategyRequest
    from rtb.requests.models import ResearchExecutionMode
from rtb.operator_jobs.native_outcome import (
    classify_native_in_sample_checkpoint,
    classify_native_inconclusive,
    classify_native_operator_decision_required,
)
from rtb.policy_admission import (
    RiskPolicyAdmissionError,
    require_cost_compatible_profile,
    require_declared_risk_policy,
    require_declared_sensitivity_criterion,
)
from rtb.storage.db import transaction
from rtb.storage.missions import MissionRepository
from rtb.storage.schema import mission_write_authority

__all__ = [
    "InterpretedMission", "MissionAction", "MissionActionResult", "MissionAuthorization",
    "MissionAutomaticCoordinator", "MissionBundle", "MissionConflict", "MissionCoordinator",
    "MissionExecutionBudgetKind", "MissionExecutionBudgetLimits",
    "MissionExecutionBudgetReservation",
    "MissionExternalAgentAdapter", "MissionInterpreter", "MissionPendingAction", "MissionPreview",
    "MissionRecord", "MissionResultKind", "MissionState",
]

_CONFIG = ConfigDict(extra="forbid", frozen=True)


def _canonical(value: object) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


def _digest(value: object) -> str:
    return hashlib.sha256(_canonical(value).encode("utf-8")).hexdigest()


class _NativeExecutionEvidence(StrEnum):
    TECHNICAL = "technical"
    ECONOMIC = "economic"
    AMBIGUOUS = "ambiguous"


class MissionState(StrEnum):
    PREVIEWED = "PREVIEWED"
    AUTHORIZED = "AUTHORIZED"
    ACTIVE = "ACTIVE"
    NEEDS_DECISION = "NEEDS_DECISION"
    REJECTED = "REJECTED"
    INSUFFICIENT_EVIDENCE = "INSUFFICIENT_EVIDENCE"
    APPROVED = "APPROVED"
    EXPIRED = "EXPIRED"
    REVOKED = "REVOKED"


class MissionAction(StrEnum):
    AUTHOR_VERIFIED = "AUTHOR_VERIFIED"
    PIPELINE_ADMITTED = "PIPELINE_ADMITTED"
    APPROVE = "APPROVE"
    REJECT = "REJECT"
    INSUFFICIENT_EVIDENCE = "INSUFFICIENT_EVIDENCE"
    FINAL_OOS = "FINAL_OOS"
    REVOKE = "REVOKE"


class MissionResultKind(StrEnum):
    ACCEPTED = "accepted"
    RETRYABLE_INFRASTRUCTURE_FAILURE = "retryable_infrastructure_failure"
    NEEDS_DECISION = "needs_decision"
    UNCERTAIN = "uncertain"


@dataclass(frozen=True, slots=True)
class MissionPendingAction:
    mission_id: str
    mission_digest: str
    action: MissionAction
    readiness: str
    effect_id: str
    intent_sha256: str


@dataclass(frozen=True, slots=True)
class MissionActionResult:
    mission_id: str
    mission_digest: str
    action: MissionAction
    effect_id: str
    intent_sha256: str
    result_sha256: str
    kind: MissionResultKind
    evidence_sha256: str = ""
    evidence_kind: str = ""

    @classmethod
    def accepted(
        cls, pending: MissionPendingAction, *, result_sha256: str,
        evidence_sha256: str = "", evidence_kind: str = "",
    ) -> MissionActionResult:
        return cls(
            pending.mission_id, pending.mission_digest, pending.action, pending.effect_id,
            pending.intent_sha256, result_sha256, MissionResultKind.ACCEPTED,
            evidence_sha256, evidence_kind,
        )


class MissionExternalAgentAdapter(Protocol):
    """External pull boundary. It receives no production-code write capability."""
    def execute(self, pending: MissionPendingAction) -> MissionActionResult: ...


def _automatic_research_mode() -> ResearchExecutionMode:
    from rtb.requests.models import ResearchExecutionMode

    return ResearchExecutionMode.AUTOMATIC


@dataclass(frozen=True, slots=True)
class MissionBundle:
    """Typed admission payload; filesystem registration is deliberately later."""
    campaign: CampaignCreationRequest
    strategy_request: StrategyRequest
    strategy_design: StrategyDesign
    instruction: str
    assumptions: tuple[str, ...]
    ambiguities: tuple[str, ...]
    idempotency_key: str
    mode: ResearchExecutionMode = field(default_factory=_automatic_research_mode)


class MissionInterpreter(Protocol):
    """Provider-neutral natural-language boundary; no model is trusted directly."""
    def interpret(self, instruction: str) -> MissionBundle: ...


@dataclass(frozen=True, slots=True)
class InterpretedMission:
    instruction: str
    bundle: MissionBundle


def _is_true_wfo_budget_pause(
    *, state: object, exit_code: object, stdout: object, candidate_id: object, campaign_id: object,
) -> bool:
    """Recognize only this subject's native pre-OOS budget pause."""
    if (state != "succeeded" or type(exit_code) is not int or exit_code != 0
            or not isinstance(stdout, str) or not isinstance(candidate_id, str)
            or not isinstance(campaign_id, str)):
        return False
    try:
        document = json.loads(stdout)
    except (TypeError, json.JSONDecodeError):
        return False
    return (
        isinstance(document, dict)
        and document.get("kind") == "OPERATOR_DECISION_REQUIRED"
        and type(document.get("exit_code")) is int and document["exit_code"] == 0
        and document.get("candidate_id") == candidate_id
        and document.get("campaign_id") == campaign_id
        and document.get("retry_hint") == "true-walk-forward-budget-unavailable"
        and "divergence_incident_id" in document and document["divergence_incident_id"] is None
        and document.get("final_state") == "OPTIMIZED"
        and document.get("stopped_at") == "OPTIMIZED"
    )


class MissionExecutionBudgetKind(StrEnum):
    MODEL1 = "MODEL1"
    MODEL4_REVALIDATION = "MODEL4_REVALIDATION"
    TRUE_WALK_FORWARD_MODEL4 = "TRUE_WALK_FORWARD_MODEL4"
    FINAL_OOS = "FINAL_OOS"
    DRIVE_ADMISSION = "DRIVE_ADMISSION"
    TRANSIENT_RETRY = "TRANSIENT_RETRY"


class MissionExecutionBudgetLimits(BaseModel):
    """Frozen, content-bound limits for pre-dispatch mission reservations."""

    model_config = _CONFIG
    model1_dispatches: int = Field(default=0, ge=0)
    model4_revalidation_dispatches: int = Field(default=0, ge=0)
    true_walk_forward_model4_dispatches: int | None = Field(
        default=None, ge=0, exclude_if=lambda value: value is None,
    )
    final_oos_dispatches: int = Field(default=0, ge=0)
    drive_admissions: int = Field(default=0, ge=0)
    global_transient_retries: int = Field(default=0, ge=0)
    wall_clock_seconds: float = Field(gt=0)

    @field_validator("wall_clock_seconds")
    @classmethod
    def _wall_clock_must_be_finite(cls, value: float) -> float:
        if value == float("inf") or value == float("-inf") or value != value:
            raise ValueError("wall_clock_seconds must be finite")
        return value


@dataclass(frozen=True, slots=True)
class MissionExecutionBudgetReservation:
    """Typed reservation outcome; legacy missions never get synthetic ledger rows."""

    reserved: bool = False
    replayed: bool = False
    legacy_unbounded: bool = False


class MissionAuthorization(BaseModel):
    model_config = _CONFIG
    mission_digest: str = Field(pattern=r"^[0-9a-f]{64}$")
    expires_at_utc: str
    allow_final_oos: bool = False
    prior_family_policy: Literal["stop", "allow"] = "stop"
    prior_family_unverified_policy: Literal["stop", "allow"] | None = Field(
        default=None, exclude_if=lambda value: value is None,
    )
    screening_policy: Literal["pause", "continue"] = "pause"
    divergence_policy: Literal["needs_decision", "reject"] = "needs_decision"
    retry_budget: int = Field(default=0, ge=0)
    execution_budget: MissionExecutionBudgetLimits | None = None


@dataclass(frozen=True, slots=True)
class MissionConflict:
    field: str
    message: str


@dataclass(frozen=True, slots=True)
class MissionPreview:
    state: MissionState
    digest: str
    readiness: Literal["ready_to_author", "authoring_verified", "ready_for_pipeline_admission"]
    measured_outcome: None
    conflicts: tuple[MissionConflict, ...]


@dataclass(frozen=True, slots=True)
class MissionRecord:
    mission_id: str
    state: MissionState
    digest: str
    readiness: str
    measured_outcome: str | None
    pending_action: str | None
    authorization_json: str = "{}"
    expires_at_utc: str = "9999-12-31T00:00:00+00:00"


_LEGAL_TRANSITIONS: dict[MissionState, frozenset[MissionState]] = {
    MissionState.AUTHORIZED: frozenset(
        {MissionState.ACTIVE, MissionState.EXPIRED, MissionState.REVOKED}
    ),
    MissionState.ACTIVE: frozenset(
        {
            MissionState.ACTIVE,
            MissionState.NEEDS_DECISION,
            MissionState.REJECTED,
            MissionState.INSUFFICIENT_EVIDENCE,
            MissionState.APPROVED,
            MissionState.EXPIRED,
            MissionState.REVOKED,
        }
    ),
    MissionState.NEEDS_DECISION: frozenset(
        {
            MissionState.NEEDS_DECISION,
            MissionState.ACTIVE,
            MissionState.EXPIRED,
            MissionState.REVOKED,
        }
    ),
    MissionState.PREVIEWED: frozenset(),
    MissionState.REJECTED: frozenset(),
    MissionState.INSUFFICIENT_EVIDENCE: frozenset(),
    MissionState.APPROVED: frozenset(),
    MissionState.EXPIRED: frozenset(),
    MissionState.REVOKED: frozenset(),
}


class MissionCoordinator:
    def __init__(
        self, conn: sqlite3.Connection, *, now_fn: Callable[[], datetime] | None = None
    ) -> None:
        self._conn = conn
        self._repo = MissionRepository(conn)
        self._now_fn = now_fn or (lambda: datetime.now(UTC))

    def preview_bundle(self, bundle: MissionBundle) -> MissionPreview:
        """Pure typed preview using the stored profile, never caller capital."""
        from rtb.campaign_scope import required_evaluation_windows_for_configs
        from rtb.flow.errors import DesignValidationError
        from rtb.flow.validator import validate_strategy_design_for_registration
        from rtb.storage.campaigns import ExecutionProfileRepository

        conflicts: list[MissionConflict] = []
        # T4b: the admission gate's refusals are `FlowError`s, NOT `ValueError`s
        # (`DirectionDeclarationError` -> `DesignValidationError` -> `FlowError`
        # -> `Exception`). Catching `ValueError` alone let the newest admission
        # rule escape as an untyped exception instead of the conflict this
        # preview exists to report, so preview and authorization stay a
        # zero-write refusal instead of a crash.
        try:
            validate_strategy_design_for_registration(bundle.strategy_design)
        except (DesignValidationError, ValueError) as exc:
            conflicts.append(MissionConflict("strategy_design", str(exc)))
        if bundle.strategy_design.market.symbol != bundle.strategy_request.symbol:
            conflicts.append(
                MissionConflict(
                    "strategy_design.market.symbol",
                    "must equal strategy_request.symbol",
                )
            )
        if bundle.strategy_design.market.timeframe != bundle.strategy_request.timeframe:
            conflicts.append(
                MissionConflict(
                    "strategy_design.market.timeframe",
                    "must equal strategy_request.timeframe",
                )
            )
        if bundle.strategy_design.risk != bundle.strategy_request.position_sizing:
            conflicts.append(
                MissionConflict(
                    "strategy_design.risk",
                    "must equal strategy_request.position_sizing",
                )
            )
        try:
            campaign_scope = _campaign_scope(bundle.campaign)
            windows = required_evaluation_windows_for_configs(
                campaign_scope,
                walk_forward=bundle.campaign.robustness_config.walk_forward.to_config(),
                true_walk_forward=bundle.campaign.robustness_config.true_walk_forward.to_config(),
            )
            profile = ExecutionProfileRepository(self._conn).get_selectable(
                bundle.campaign.execution_profile_id,
                symbol=bundle.campaign.symbol or bundle.strategy_request.symbol,
                period=bundle.campaign.timeframe or bundle.strategy_request.timeframe,
                windows=windows,
            )
            deposit = ExecutionProfileRepository(self._conn).runtime_projection(
                profile.id
            ).runtime_profile.deposit
            if bundle.strategy_request.reference_capital != deposit:
                conflicts.append(
                    MissionConflict(
                        "strategy_request.reference_capital",
                        "must equal selected stored profile deposit",
                    )
                )
        except (json.JSONDecodeError, KeyError, TypeError, ValueError) as exc:
            conflicts.append(MissionConflict("execution_profile_id", str(exc)))
            profile = None
        payload = {
            "campaign": _campaign_payload(bundle.campaign),
            "strategy_request": bundle.strategy_request.model_dump(mode="json"),
            "strategy_design": bundle.strategy_design.model_dump(mode="json"),
            "instruction": bundle.instruction,
            "assumptions": bundle.assumptions,
            "ambiguities": bundle.ambiguities,
            "idempotency_key": bundle.idempotency_key,
            "mode": bundle.mode.value,
            "profile_sha256": profile.profile_sha256 if profile is not None else None,
        }
        # Local normalization only: all other payload bytes retain their meaning.
        directions = sorted(payload["strategy_request"]["directions"])
        payload["strategy_request"]["directions"] = directions
        canonical_digest = _digest(payload)
        variants = {canonical_digest}
        if len(directions) == 2:
            payload["strategy_request"]["directions"] = list(reversed(directions))
            variants.add(_digest(payload))
        existing = [digest for digest in variants if self._repo.get_by_digest(digest) is not None]
        if len(existing) > 1:
            raise ValueError("ambiguous mission direction digests; refusing identity selection")
        # T2b: only a digest never authorized is new work. An already-authorized
        # immutable bundle keeps its idempotent replay, policy or not.
        if not existing:
            policy_conflict = _risk_policy_conflict(
                bundle, self._conn if profile is not None else None
            )
            if policy_conflict is not None:
                conflicts.append(policy_conflict)
        return MissionPreview(
            MissionState.PREVIEWED if not conflicts else MissionState.NEEDS_DECISION,
            existing[0] if existing else canonical_digest,
            "ready_to_author",
            None,
            tuple(conflicts),
        )

    def admit_bundle(
        self, bundle: MissionBundle, preview: MissionPreview, authorization: MissionAuthorization
    ) -> tuple[MissionRecord, object, object]:
        """Atomically persist campaign, immutable interpreted request, and authority.

        Workspace/design registration is intentionally not part of this DB transaction.
        """
        from rtb.campaign_creation import create_profile_bound_campaign
        from rtb.requests.repository import ResearchRequestRepository
        from rtb.requests.service import submit_research_request
        from rtb.storage.campaigns import CampaignRepository

        fresh = self.preview_bundle(bundle)
        if fresh.digest != preview.digest:
            raise ValueError("stale preview digest; preview again before authorizing")
        if fresh.conflicts:
            raise ValueError("cannot admit a preview with unresolved conflicts")
        if authorization.mission_digest != fresh.digest:
            raise ValueError("stale preview digest; preview again before authorizing")
        expires = _parse_utc(authorization.expires_at_utc)
        if expires <= self._now_fn():
            raise ValueError("authorization is already expired")
        try:
            with transaction(self._conn):
                # This replay check is deliberately inside BEGIN IMMEDIATE: two
                # connections with the same idempotency key must serialize onto
                # one committed campaign/request/mission identity.
                existing = self._repo.get_by_digest(fresh.digest)
                if existing is not None:
                    if existing.authorization_json != _canonical(
                        authorization.model_dump(mode="json")
                    ):
                        raise ValueError(
                            "operation digest was already authorized with different authority"
                        )
                    request = ResearchRequestRepository(self._conn).record_for_action(
                        bundle.idempotency_key
                    )
                    campaign = CampaignRepository(self._conn).get_by_row_id(request.campaign_id)
                    return existing, campaign, request
                prior_action = ResearchRequestRepository(self._conn).find_action(
                    bundle.idempotency_key
                )
                if prior_action is not None:
                    raise ValueError(
                        "operation idempotency key is already bound to different intent"
                    )
                campaign = create_profile_bound_campaign(self._conn, bundle.campaign)
                request = submit_research_request(
                    ResearchRequestRepository(self._conn), campaign_id=campaign.id,
                    instruction=bundle.instruction, mode=bundle.mode,
                    request=bundle.strategy_request, design=bundle.strategy_design,
                    assumptions=bundle.assumptions, ambiguities=bundle.ambiguities,
                    idempotency_key=bundle.idempotency_key,
                    now_utc=_utc_timestamp(self._now_fn()),
                )
                mission = self._repo.authorize(fresh.digest,
                    _canonical(authorization.model_dump(mode="json")), expires.isoformat())
                self._repo.bind_authorization(mission.mission_id, campaign.id, request.id)
        except sqlite3.IntegrityError as exc:
            raise ValueError("operation identity is already bound to different intent") from exc
        return mission, campaign, request

    def interpret_and_preview(
        self, instruction: str, interpreter: MissionInterpreter
    ) -> tuple[MissionBundle, MissionPreview]:
        bundle = interpreter.interpret(instruction)
        if bundle.instruction != instruction:
            raise ValueError("interpreter must preserve the exact natural-language instruction")
        return bundle, self.preview_bundle(bundle)

    def _create(self, mission_id: str) -> MissionRecord:
        record = self._repo.get(mission_id)
        self._assert_live(record)
        if record.state is MissionState.AUTHORIZED:
            return self._transition(record, MissionState.ACTIVE, "ready_to_author", None, None)
        if record.state is MissionState.ACTIVE:
            return record
        raise ValueError(f"mission is not creatable from {record.state}")

    def advance(
        self, mission_id: str, action: MissionAction, *, effect_id: str | None = None
    ) -> MissionRecord:
        record = self._repo.get(mission_id)
        self._assert_live(record)
        if action is MissionAction.REVOKE:
            if record.state not in {
                MissionState.AUTHORIZED,
                MissionState.ACTIVE,
                MissionState.NEEDS_DECISION,
            }:
                raise ValueError(f"mission cannot be revoked from {record.state}")
            return self._transition(record, MissionState.REVOKED, record.readiness, None, effect_id)
        if record.state is not MissionState.ACTIVE:
            raise ValueError(f"mission is not active: {record.state}")
        self._repo.require_acknowledged_effect(mission_id, effect_id, action.value)
        if action is MissionAction.AUTHOR_VERIFIED:
            return self._transition(
                record, MissionState.ACTIVE, "authoring_verified", None, effect_id
            )
        if action is MissionAction.PIPELINE_ADMITTED:
            if record.readiness != "authoring_verified":
                raise ValueError("pipeline admission requires authoring verification")
            return self._transition(
                record,
                MissionState.ACTIVE,
                "ready_for_pipeline_admission",
                None,
                effect_id,
            )
        if action is MissionAction.FINAL_OOS:
            if not self._repo.has_final_oos_authority_for_effect(mission_id, effect_id):
                return self._transition(
                    record,
                    MissionState.NEEDS_DECISION,
                    record.readiness,
                    None,
                    effect_id,
                )
            self._repo.consume_oos(mission_id, effect_id)
            return record
        outcome = {
            MissionAction.APPROVE: MissionState.APPROVED,
            MissionAction.REJECT: MissionState.REJECTED,
            MissionAction.INSUFFICIENT_EVIDENCE: MissionState.INSUFFICIENT_EVIDENCE,
        }.get(action)
        if outcome is None:
            raise ValueError(f"unsupported action {action}")
        if action is MissionAction.APPROVE:
            has_oos = self._conn.execute(
                "SELECT 1 FROM unattended_mission_effects WHERE mission_id=? AND kind='FINAL_OOS' "
                "AND state='ACKNOWLEDGED' AND result_kind='accepted'", (mission_id,)
            ).fetchone()
            if has_oos is None:
                raise ValueError("approval requires acknowledged final OOS evidence")
        return self._transition(record, outcome, record.readiness, outcome.value, effect_id)

    def dispatch_effect(
        self, mission_id: str, kind: str, effect_id: str, intent_sha256: str
    ) -> str:
        record = self._repo.get(mission_id)
        self._assert_live(record)
        if record.state is not MissionState.ACTIVE:
            raise ValueError("mission is not active")
        _require_sha256(intent_sha256, "effect intent")
        if not kind or not effect_id:
            raise ValueError("effect kind and identity are required")
        return self._repo.dispatch_effect(mission_id, kind, effect_id, intent_sha256)

    def recover(self, mission_id: str, effect_id: str, frozen_input_sha256: str) -> MissionRecord:
        """Consume one immutable recovery budget unit; exact identity replays do not spend twice."""
        record = self._repo.get(mission_id)
        self._assert_live(record)
        if record.state is not MissionState.ACTIVE:
            raise ValueError("mission is not active for recovery")
        _require_sha256(frozen_input_sha256, "frozen input")
        retry_budget = int(json.loads(record.authorization_json)["retry_budget"])
        if self._repo.consume_recovery(
            mission_id, effect_id, frozen_input_sha256, retry_budget
        ):
            return self._repo.get(mission_id)
        return self._transition(
            record, MissionState.NEEDS_DECISION, record.readiness, None, effect_id
        )

    def mark_effect_uncertain(self, mission_id: str, effect_id: str) -> None:
        record = self._repo.get(mission_id)
        self._assert_live(record)
        self._repo.mark_effect_uncertain(mission_id, effect_id)
        record = self._repo.get(mission_id)
        self._transition(record, MissionState.NEEDS_DECISION, record.readiness, None, effect_id)

    def acknowledge_effect(
        self, mission_id: str, effect_id: str, result_sha256: str, *, result_kind: str = "accepted"
    ) -> None:
        record = self._repo.get(mission_id)
        self._assert_live(record)
        _require_sha256(result_sha256, "effect result")
        if result_kind not in {item.value for item in MissionResultKind}:
            raise ValueError("effect result kind is unsupported")
        self._repo.acknowledge_effect(mission_id, effect_id, result_sha256, result_kind=result_kind)

    def require_decision(self, mission_id: str, effect_id: str | None = None) -> MissionRecord:
        record = self._repo.get(mission_id)
        self._assert_live(record)
        if record.state is not MissionState.ACTIVE:
            raise ValueError("mission is not active")
        return self._transition(
            record, MissionState.NEEDS_DECISION, record.readiness, None, effect_id
        )

    def reconcile(self, mission_id: str) -> MissionRecord:
        record = self._repo.get(mission_id)
        effect = self._repo.open_effect(mission_id)
        if effect is None:
            return record
        effect_id, kind, _intent_sha256, state = effect
        if (
            kind == MissionAction.PIPELINE_ADMITTED.value
            and state == "DISPATCHED"
            and self._repo.has_native_drive_binding(mission_id)
        ):
            # Native execution remains observable only until explicit evidence
            # submission advances this coordinator action.
            return record
        return self._transition(
            record,
            MissionState.NEEDS_DECISION,
            record.readiness,
            None,
            effect_id,
        )

    def progress(self, mission_id: str) -> MissionRecord:
        return self._repo.get(mission_id)

    def record_screening_decision(
        self, *, candidate_id: int, campaign_id: int, decision: str, actor: str,
        recorded_at_utc: str,
    ):
        """Atomically record a mission-bound decision only after native-pause proof."""
        from rtb.storage.screening import ScreeningRepository

        with transaction(self._conn):
            repository = ScreeningRepository(self._conn)
            existing = repository.get(candidate_id)
            mission_row = self._conn.execute(
                "SELECT mission_id FROM unattended_mission_campaign_bindings WHERE campaign_id=?",
                (campaign_id,),
            ).fetchone()
            if mission_row is not None and existing is None:
                self.derive_native_outcome(mission_row[0])
                self._repo.require_screening_pause(
                    mission_row[0], candidate_id=candidate_id, campaign_id=campaign_id
                )
            recorded = repository.record(
                candidate_id=candidate_id, campaign_id=campaign_id, decision=decision,
                actor=actor, recorded_at_utc=recorded_at_utc,
            )
            if mission_row is not None and existing is None:
                if recorded.decision == "continue":
                    self._repo.resume_screening_continuation(
                        mission_row[0], candidate_id=candidate_id, campaign_id=campaign_id
                    )
                else:
                    self._repo.reject_screening_continuation(
                        mission_row[0], candidate_id=candidate_id, campaign_id=campaign_id
                    )
            return recorded

    def resume_screening_continuation(
        self, mission_id: str, *, candidate_id: int, campaign_id: int,
    ) -> MissionRecord:
        self._repo.resume_screening_continuation(
            mission_id, candidate_id=candidate_id, campaign_id=campaign_id
        )
        return self._repo.get(mission_id)

    def reject_screening_continuation(
        self, mission_id: str, *, candidate_id: int, campaign_id: int,
    ) -> MissionRecord:
        self._repo.reject_screening_continuation(
            mission_id, candidate_id=candidate_id, campaign_id=campaign_id
        )
        return self._repo.get(mission_id)

    def grant_post_screening_final_oos(
        self, mission_id: str, *, campaign_id: int, candidate_id: int,
        grant_id: str, actor: str,
    ) -> str:
        """Persist one exact post-screening grant without changing initial authority."""
        return self._repo.grant_post_screening_final_oos(
            mission_id, campaign_id=campaign_id, candidate_id=candidate_id,
            grant_id=grant_id, actor=actor, now=self._now_fn(),
        )

    def recover_technical_execution_failure(
        self,
        *,
        predecessor_job_id: str,
        actor: str,
        idempotency_key: str,
        authority_expires_at_utc: str,
        owner_absent: bool,
    ) -> tuple[object, dict[str, str | int], bool]:
        """Atomically authorize and append one mission-bound technical drive retry."""
        from rtb.storage.operator_jobs import OperatorJobRepository

        if not actor.strip() or not idempotency_key:
            raise ValueError("technical recovery actor and idempotency key are required")
        requested_expiry = _parse_utc(authority_expires_at_utc)
        now = self._now_fn()
        with mission_write_authority(self._conn), transaction(self._conn):
            existing = self._conn.execute(
                "SELECT mission_id,campaign_id,candidate_id,predecessor_operator_job_id,"
                "successor_operator_job_id,actor,idempotency_key,expires_at_utc FROM "
                "unattended_mission_technical_recovery_authorities "
                "WHERE predecessor_operator_job_id=? OR idempotency_key=?",
                (predecessor_job_id, idempotency_key),
            ).fetchone()
            if existing is not None:
                if (
                    existing[3] != predecessor_job_id
                    or existing[5] != actor
                    or existing[6] != idempotency_key
                    or existing[7] != authority_expires_at_utc
                ):
                    raise ValueError(
                        "technical recovery identity is already bound to different authority"
                    )
                successor = OperatorJobRepository(self._conn).get(str(existing[4]))
                recovery = OperatorJobRepository(self._conn).recovery_for(successor.id)
                lineage = self._conn.execute(
                    "SELECT n.mission_id,n.campaign_id,n.candidate_id "
                    "FROM unattended_mission_drive_continuations n "
                    "JOIN drive_recoveries r ON r.root_job_id=n.continuation_operator_job_id "
                    "WHERE r.predecessor_job_id=? AND r.successor_job_id=?",
                    (predecessor_job_id, successor.id),
                ).fetchone()
                if (
                    recovery is None
                    or recovery["predecessor_job_id"] != predecessor_job_id
                    or recovery["successor_job_id"] != successor.id
                    or lineage != (existing[0], existing[1], existing[2])
                ):
                    raise ValueError("technical recovery authority successor is invalid")
                return successor, recovery, False

            predecessor = OperatorJobRepository(self._conn).get(predecessor_job_id)
            root = self._conn.execute(
                "SELECT root_job_id FROM drive_recoveries WHERE successor_job_id=?",
                (predecessor_job_id,),
            ).fetchone()
            root_job_id = predecessor_job_id if root is None else str(root[0])
            lineage = self._conn.execute(
                "SELECT n.mission_id,n.campaign_id,n.candidate_id,n.continuation_operator_job_id "
                "FROM unattended_mission_drive_continuations n "
                "JOIN unattended_mission_campaign_bindings b ON b.mission_id=n.mission_id "
                "JOIN candidates c ON c.id=n.candidate_id AND c.campaign_id=n.campaign_id "
                "JOIN campaigns campaign ON campaign.id=n.campaign_id "
                "WHERE n.continuation_operator_job_id=? AND b.campaign_id=n.campaign_id",
                (root_job_id,),
            ).fetchone()
            # The explicit job predicates below are deliberately separate from
            # lineage lookup: a mutable job row must not borrow mission identity.
            if lineage is None or (
                predecessor.kind != "drive"
                or predecessor.campaign_public_id != self._conn.execute(
                    "SELECT campaign_id FROM campaigns WHERE id=?", (lineage[1],)
                ).fetchone()[0]
                or predecessor.candidate_public_id != self._conn.execute(
                    "SELECT candidate_id FROM candidates WHERE id=?", (lineage[2],)
                ).fetchone()[0]
            ):
                raise ValueError("technical recovery lineage is invalid")
            latest = self._conn.execute(
                "SELECT successor_job_id FROM drive_recoveries WHERE root_job_id=? "
                "ORDER BY ordinal DESC LIMIT 1", (root_job_id,),
            ).fetchone()
            if (str(latest[0]) if latest is not None else root_job_id) != predecessor_job_id:
                raise ValueError("technical recovery predecessor is not canonical latest")
            lineage_jobs = (
                "(SELECT ? AS operator_job_id UNION SELECT successor_job_id "
                "FROM drive_recoveries WHERE root_job_id=?)"
            )
            if self._conn.execute(
                "SELECT 1 FROM operator_job_oos_bindings WHERE operator_job_id IN " + lineage_jobs,
                (root_job_id, root_job_id),
            ).fetchone() is not None:
                raise ValueError("technical recovery has uncertain professional or OOS consumption")
            claims = self._conn.execute(
                "SELECT b.operator_job_id,b.attempt_id,a.candidate_id,a.state,a.verdict,"
                "a.receipt_json,a.receipt_sha256,a.outcome_json "
                "FROM professional_execution_claim_bindings b "
                "JOIN professional_stage_attempts a ON a.attempt_id=b.attempt_id "
                "WHERE b.operator_job_id IN " + lineage_jobs,
                (root_job_id, root_job_id),
            ).fetchall()

            mission_id, campaign_id, candidate_id, _continuation = lineage
            # A durable claim normally means an external tester effect may have begun.
            # The sole exception is the measured pre-dispatch failure: the same failed
            # owner committed exactly the authority refusal before receipt/tick/OOS work.
            if claims:
                if len(claims) != 1 or not owner_absent:
                    raise ValueError("technical recovery has uncertain professional consumption")
                claim = claims[0]
                try:
                    outcome = json.loads(claim[7])
                except (TypeError, ValueError, json.JSONDecodeError):
                    outcome = None
                exact_pre_dispatch_failure = (
                    claim[0] == predecessor_job_id
                    and claim[2] == candidate_id
                    and claim[3] == "COMMITTED"
                    and claim[4] == "INCONCLUSIVE"
                    and claim[5] is None
                    and claim[6] is None
                    and outcome == {
                        "error": {
                            "message": "mission execution authority is not active",
                            "type": "ValueError",
                        },
                        "status": "execution_failed",
                    }
                )
                if not exact_pre_dispatch_failure:
                    raise ValueError("technical recovery has uncertain professional consumption")
            if self._conn.execute(
                "SELECT 1 FROM unattended_mission_budget_reservations "
                "WHERE mission_id=? AND kind IN ('MODEL4_REVALIDATION','FINAL_OOS') "
                "UNION ALL SELECT 1 FROM unattended_mission_true_wfo_budget_reservations "
                "WHERE mission_id=?", 
                (mission_id, mission_id),
            ).fetchone() is not None:
                raise ValueError("technical recovery has uncertain professional or OOS consumption")
            record = self._repo.get(str(mission_id))
            mission_expiry = _parse_utc(record.expires_at_utc)
            if (
                record.state is not MissionState.NEEDS_DECISION
                or record.measured_outcome != "technical_execution_failure"
                or mission_expiry <= now
                or requested_expiry <= now
                or requested_expiry > mission_expiry
            ):
                raise ValueError("technical recovery authority is not live")
            failure = self._conn.execute(
                "SELECT effect_id FROM unattended_mission_transitions WHERE mission_id=? "
                "AND to_state='NEEDS_DECISION' AND measured_outcome='technical_execution_failure' "
                "ORDER BY ordinal DESC LIMIT 1", (mission_id,),
            ).fetchone()
            if failure is None or self._conn.execute(
                "SELECT 1 FROM unattended_mission_effects WHERE mission_id=? AND effect_id=?",
                (mission_id, failure[0]),
            ).fetchone() is None:
                raise ValueError("technical recovery failure transition is invalid")

            jobs = OperatorJobRepository(self._conn)
            successor, recovery, created = jobs._recover_failed_drive_in_transaction(
                predecessor_job_id, owner_absent=owner_absent
            )
            recovery_effect_id = "technical-recovery-" + _digest({
                "mission_id": mission_id, "predecessor_job_id": predecessor_job_id,
                "idempotency_key": idempotency_key,
            })
            recovery_intent = _digest({
                "mission_id": mission_id, "predecessor_job_id": predecessor_job_id,
                "successor_job_id": successor.id, "recovery": recovery,
            })
            self._conn.execute(
                "INSERT INTO unattended_mission_effects("
                "mission_id,effect_id,kind,intent_sha256,state) "
                "VALUES(?,?,?,?, 'DISPATCHED')",
                (mission_id, recovery_effect_id, "recovery", recovery_intent),
            )
            self._repo.transition(
                str(mission_id), MissionState.ACTIVE, record.readiness, None, recovery_effect_id,
                expected_state="NEEDS_DECISION", expected_readiness=record.readiness,
                expected_pending_action=record.pending_action,
            )
            for kind in ("DRIVE_ADMISSION", "TRANSIENT_RETRY"):
                reservation_id = "technical-recovery-reservation-" + _digest({
                    "mission_id": mission_id, "successor_job_id": successor.id, "kind": kind,
                })
                self._conn.execute(
                    "INSERT INTO unattended_mission_budget_reservations("
                    "mission_id,reservation_id,kind,logical_subject,intent_sha256,reserved_at_utc) "
                    "VALUES(?,?,?,?,?,?)",
                    (mission_id, reservation_id, kind, successor.id, successor.intent_sha256,
                     _utc_timestamp(now)),
                )
            self._conn.execute(
                "INSERT INTO unattended_mission_technical_recovery_authorities("
                "mission_id,campaign_id,candidate_id,technical_failure_effect_id,recovery_effect_id,"
                "predecessor_operator_job_id,successor_operator_job_id,actor,idempotency_key,"
                "drive_admission_extension,transient_retry_extension,"
                "expires_at_utc,created_at_utc) "
                "VALUES(?,?,?,?,?,?,?,?,?,1,1,?,?)",
                (mission_id, campaign_id, candidate_id, failure[0], recovery_effect_id,
                 predecessor_job_id, successor.id, actor, idempotency_key,
                 authority_expires_at_utc, _utc_timestamp(now)),
            )
        return successor, recovery, created

    def reserve_execution_budget(
        self,
        mission_id: str,
        *,
        reservation_id: str,
        kind: MissionExecutionBudgetKind,
        logical_subject: str,
        intent_sha256: str,
        now: datetime | None = None,
        minimum_remaining_seconds: float | None = None,
    ) -> MissionExecutionBudgetReservation:
        """Reserve durable execution capacity before an external effect is started."""
        _require_sha256(intent_sha256, "reservation intent")
        if not reservation_id or not logical_subject:
            raise ValueError("reservation identity and logical subject are required")
        duration_kwargs = {}
        if minimum_remaining_seconds is not None:
            duration_kwargs["minimum_remaining_seconds"] = minimum_remaining_seconds
        outcome = self._repo.reserve_execution_budget(
            mission_id,
            reservation_id=reservation_id,
            kind=kind.value,
            logical_subject=logical_subject,
            intent_sha256=intent_sha256,
            now=now or self._now_fn(),
            **duration_kwargs,
        )
        return MissionExecutionBudgetReservation(**{outcome: True})

    def _native_pipeline_fact(self, mission_id: str):
        """Project the latest bound drive, preferring its latest canonical recovery."""
        from rtb.storage.operator_jobs import is_canonical_drive_recovery_lineage_member

        bound = self._conn.execute(
            "WITH bound AS ("
            "SELECT mission_id,candidate_id,operator_job_id,final_oos_effect_id,0 AS ordinal "
            "FROM unattended_mission_drive_bindings WHERE mission_id=? UNION ALL "
            "SELECT mission_id,candidate_id,continuation_operator_job_id,final_oos_effect_id,1 "
            "FROM unattended_mission_drive_continuations WHERE mission_id=?) "
            "SELECT mission_id,candidate_id,operator_job_id,final_oos_effect_id FROM bound "
            "ORDER BY ordinal DESC LIMIT 1",
            (mission_id, mission_id),
        ).fetchone()
        if bound is None:
            return None
        execution_job_id = str(bound[2])
        successors = self._conn.execute(
            "SELECT successor_job_id FROM drive_recoveries WHERE root_job_id=? "
            "ORDER BY ordinal DESC", (execution_job_id,)
        ).fetchall()
        for successor in successors:
            if is_canonical_drive_recovery_lineage_member(self._conn, str(successor[0])):
                execution_job_id = str(successor[0])
                break
        return self._conn.execute(
            "SELECT c.state,j.state,j.exit_code,j.stdout,d.final_oos_effect_id,"
            "d.candidate_id,?1,j.kind,j.campaign_public_id,j.candidate_public_id,"
            "b.campaign_id,c.id,c.candidate_id,c.campaign_id,p.campaign_id,"
            "j.state='succeeded' AND EXISTS(SELECT 1 FROM operator_job_oos_bindings ojb "
            "JOIN oos_results o ON o.id=ojb.oos_result_id "
            "WHERE ojb.operator_job_id=?1 AND ojb.campaign_id=c.campaign_id "
            "AND ojb.candidate_id=c.id AND o.campaign_id=c.campaign_id "
            "AND o.candidate_id=c.id AND o.passed=1) "
            "FROM unattended_mission_campaign_bindings b "
            "JOIN candidates c ON c.id=?3 JOIN campaigns p ON p.id=b.campaign_id "
            "JOIN operator_jobs j ON j.id=?1 "
            "JOIN (SELECT ?2 AS mission_id,?3 AS candidate_id,?4 AS final_oos_effect_id) d "
            "ON d.mission_id=b.mission_id WHERE b.mission_id=?2",
            (execution_job_id, mission_id, bound[1], bound[3]),
        ).fetchone()

    @staticmethod
    def _native_subjects_match(binding: tuple[object, ...]) -> bool:
        return (
            binding[7] == "drive"
            and type(binding[5]) is int and binding[5] > 0
            and binding[6] is not None
            and binding[11] == binding[5] and binding[13] == binding[10]
            and binding[8] == binding[14] and binding[9] == binding[12]
        )

    def native_pipeline_evidence_sha256(self, mission_id: str) -> str:
        """Digest terminal persisted evidence for the exact mission-bound native job."""
        binding = self._native_pipeline_fact(mission_id)
        if binding is None:
            raise ValueError("native pipeline evidence is absent")
        if binding[1] not in {"succeeded", "failed", "refused", "lost"}:
            raise ValueError(
                "native pipeline evidence is unavailable until the bound job is terminal"
            )
        return _digest({
            "mission_id": mission_id, "candidate_state": binding[0],
            "operator_job_state": binding[1], "exit_code": binding[2], "stdout": binding[3],
            "final_oos_effect_id": binding[4], "drive_candidate_id": binding[5],
            "drive_operator_job_id": binding[6], "job_kind": binding[7],
            "job_campaign_public_id": binding[8], "job_candidate_public_id": binding[9],
            "mission_campaign_id": binding[10], "candidate_id": binding[11],
            "candidate_public_id": binding[12], "candidate_campaign_id": binding[13],
            "campaign_public_id": binding[14], "has_final_oos": bool(binding[15]),
        })

    def require_native_pipeline_evidence(self, mission_id: str, evidence_sha256: str) -> None:
        if evidence_sha256 != self.native_pipeline_evidence_sha256(mission_id):
            raise ValueError("native pipeline evidence does not match persisted facts")

    def derive_native_outcome(self, mission_id: str) -> MissionRecord:
        """Project only durable candidate/job/OOS facts; caller text chooses no verdict."""
        record = self._repo.get(mission_id)
        binding = self._native_pipeline_fact(mission_id)
        if binding is None:
            return record
        candidate_state, job_state, exit_code, stdout, effect_id, *_subjects, has_oos = binding
        subjects_match = self._native_subjects_match(binding)
        if not subjects_match:
            if (
                job_state in {"succeeded", "failed", "refused", "lost"}
                and record.state is MissionState.ACTIVE
            ):
                return self._transition(
                    record, MissionState.NEEDS_DECISION, record.readiness,
                    "native_execution_binding_mismatch", effect_id,
                )
            return record
        if candidate_state == "CANDIDATE_REJECTED" and record.state is MissionState.ACTIVE:
            execution_evidence = self._native_execution_evidence(binding)
            if execution_evidence is _NativeExecutionEvidence.TECHNICAL:
                return self._transition_technical_execution_failure(record, binding)
            if execution_evidence is _NativeExecutionEvidence.AMBIGUOUS:
                return self._transition(
                    record, MissionState.NEEDS_DECISION, record.readiness,
                    "native_execution_evidence_ambiguous", effect_id,
                )
            return self._transition(record, MissionState.REJECTED, record.readiness,
                                    "native_economic_rejection", effect_id)
        if (
            candidate_state == "CANDIDATE_POSITIVE_INCONCLUSIVE"
            and record.state is MissionState.ACTIVE
        ):
            # The final OOS made money and met every promotion condition except
            # significance: neither approval nor rejection. The OOS look is spent.
            execution_evidence = self._native_execution_evidence(binding)
            if execution_evidence is _NativeExecutionEvidence.TECHNICAL:
                return self._transition_technical_execution_failure(record, binding)
            if execution_evidence is _NativeExecutionEvidence.AMBIGUOUS:
                return self._transition(
                    record, MissionState.NEEDS_DECISION, record.readiness,
                    "native_execution_evidence_ambiguous", effect_id,
                )
            return self._transition(record, MissionState.INSUFFICIENT_EVIDENCE,
                                    record.readiness, "native_positive_inconclusive",
                                    effect_id)
        if (
            subjects_match
            and candidate_state == "BACKTESTED"
            and record.state is MissionState.ACTIVE
            and classify_native_in_sample_checkpoint(
                state=job_state, exit_code=exit_code, stdout=stdout,
                candidate_id=binding[12], campaign_id=binding[14],
            ) is not None
        ):
            # An OPERATOR DECISION, never an economic rejection and never
            # insufficient evidence. BACKTESTED is required on BOTH sides
            # (the persisted candidate state and the document's own
            # final_state/stopped_at), so a stale document grants nothing and
            # resume stays an explicit operator invocation, never automatic.
            return self._transition(
                record, MissionState.NEEDS_DECISION, record.readiness,
                "native_in_sample_operator_decision_required", effect_id,
            )
        if (
            subjects_match and candidate_state == "OPTIMIZED"
            and record.state is MissionState.ACTIVE and _is_true_wfo_budget_pause(
                state=job_state, exit_code=exit_code, stdout=stdout,
                candidate_id=binding[12], campaign_id=binding[14],
            )
        ):
            return self._transition(
                record, MissionState.NEEDS_DECISION, record.readiness,
                "native_true_walk_forward_budget_required", effect_id,
            )
        if subjects_match and classify_native_operator_decision_required(
            state=job_state, exit_code=exit_code, stdout=stdout,
            candidate_id=binding[12], campaign_id=binding[14],
        ) is not None and record.state is MissionState.ACTIVE:
            return self._transition(
                record, MissionState.NEEDS_DECISION, record.readiness,
                "native_screening_operator_decision_required", effect_id,
            )
        if subjects_match:
            native = classify_native_inconclusive(
                state=job_state, exit_code=exit_code, stdout=stdout,
                candidate_id=binding[12], campaign_id=binding[14],
            )
            if native is not None and record.state is MissionState.ACTIVE:
                return self._transition(
                    record, MissionState.INSUFFICIENT_EVIDENCE, record.readiness,
                    native.detail, effect_id,
                )
        if job_state in {"failed", "refused", "lost"}:
            if record.state is MissionState.ACTIVE:
                return self._transition_technical_execution_failure(record, binding)
            return record
        if (
            candidate_state == "APPROVED_FOR_DEMO"
            and has_oos
            and self._native_subjects_match(binding)
        ):
            evidence = _digest({"candidate_state": candidate_state, "operator_job_state": job_state,
                                "final_oos_effect_id": effect_id})
            self._repo.acknowledge_effect(mission_id, effect_id, evidence)
            record = self._repo.get(mission_id)
            if record.state is MissionState.ACTIVE:
                return self._transition(record, MissionState.APPROVED, record.readiness,
                                        "native_final_oos_approved", effect_id)
            return record
        if job_state == "succeeded" and subjects_match and record.state is MissionState.ACTIVE:
            return self._transition(record, MissionState.INSUFFICIENT_EVIDENCE, record.readiness,
                                    "native_pipeline_inconclusive", effect_id)
        return record

    def _native_execution_evidence(self, binding: tuple[object, ...]) -> _NativeExecutionEvidence:
        """Classify the exact bound latest attempt without treating ambiguity as economics."""
        rows = self._conn.execute(
            "SELECT a.state,a.verdict,a.receipt_json,a.receipt_sha256,a.outcome_json,"
            "a.committed_at_utc FROM professional_stage_attempts a "
            "JOIN professional_execution_claim_bindings b ON b.attempt_id=a.attempt_id "
            "WHERE a.candidate_id=? AND b.operator_job_id=? "
            "ORDER BY a.committed_at_utc DESC,a.attempt_id DESC LIMIT 2",
            (binding[11], binding[6]),
        ).fetchall()
        if not rows:
            return _NativeExecutionEvidence.ECONOMIC
        if len(rows) == 2 and rows[0][5] == rows[1][5]:
            return _NativeExecutionEvidence.AMBIGUOUS
        state, verdict, receipt_json, receipt_sha256, outcome_json, _committed_at = rows[0]
        if not isinstance(outcome_json, str):
            return _NativeExecutionEvidence.AMBIGUOUS
        try:
            outcome = json.loads(outcome_json)
            canonical = json.dumps(
                outcome, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False,
            )
        except (TypeError, ValueError, json.JSONDecodeError):
            return _NativeExecutionEvidence.AMBIGUOUS
        if canonical != outcome_json or not isinstance(outcome, dict):
            return _NativeExecutionEvidence.AMBIGUOUS
        if receipt_json is None and receipt_sha256 is None:
            if (
                state == "COMMITTED" and verdict == "INCONCLUSIVE"
                and outcome.get("status") == "execution_failed"
            ):
                return _NativeExecutionEvidence.TECHNICAL
            return _NativeExecutionEvidence.AMBIGUOUS
        if receipt_json is None or receipt_sha256 is None or state != "COMMITTED":
            return _NativeExecutionEvidence.AMBIGUOUS
        return _NativeExecutionEvidence.ECONOMIC

    def _transition_technical_execution_failure(
        self, record: MissionRecord, binding: tuple[object, ...],
    ) -> MissionRecord:
        technical_effect_id = "technical-execution-failure-" + _digest({
            "mission_id": record.mission_id, "operator_job_id": binding[6],
        })
        technical_intent = _digest({
            "mission_id": record.mission_id, "operator_job_id": binding[6],
            "state": binding[1], "exit_code": binding[2],
        })
        self._repo.dispatch_effect(
            record.mission_id, "technical_execution_failure", technical_effect_id, technical_intent
        )
        return self._transition(
            record, MissionState.NEEDS_DECISION, record.readiness,
            "technical_execution_failure", technical_effect_id,
        )

    def _transition(
        self, record: MissionRecord, state: MissionState, readiness: str,
        measured_outcome: str | None, effect_id: str | None,
    ) -> MissionRecord:
        if state not in _LEGAL_TRANSITIONS[record.state]:
            raise ValueError(f"illegal mission transition {record.state.value}->{state.value}")
        return self._repo.transition(
            record.mission_id,
            state,
            readiness,
            measured_outcome,
            effect_id,
            expected_state=record.state.value,
            expected_readiness=record.readiness,
            expected_pending_action=record.pending_action,
        )

    def _assert_live(self, record: MissionRecord) -> None:
        if record.state is MissionState.REVOKED:
            raise ValueError("mission authorization is revoked")
        if _parse_utc(record.expires_at_utc) <= self._now_fn():
            self._transition(record, MissionState.EXPIRED, record.readiness, None, None)
            raise ValueError("mission authorization has expired")


class MissionAutomaticCoordinator:
    """Drive the supported chain through an injected provider-neutral adapter.

    This pull adapter neither interprets natural language nor launches a terminal.
    Its typed output is metadata-only and content-bound, never a production-code
    recovery channel.
    """
    _NEXT_ACTION = {
        "ready_to_author": MissionAction.AUTHOR_VERIFIED,
        "authoring_verified": MissionAction.PIPELINE_ADMITTED,
    }

    def __init__(
        self, coordinator: MissionCoordinator, adapter: MissionExternalAgentAdapter
    ) -> None:
        self._coordinator = coordinator
        self._adapter = adapter

    def continue_mission(self, mission_id: str) -> MissionRecord:
        record = self._coordinator.progress(mission_id)
        if record.state is MissionState.AUTHORIZED:
            record = self._coordinator._create(mission_id)
        while record.state is MissionState.ACTIVE:
            open_effect = self._coordinator._repo.open_effect(mission_id)
            if open_effect is not None:
                effect_id, _kind, _intent, state = open_effect
                if state == "DISPATCHED":
                    self._coordinator.mark_effect_uncertain(mission_id, effect_id)
                return self._coordinator.progress(mission_id)
            action = self._next_action(record)
            if action is None:
                return self._coordinator.require_decision(mission_id)
            pending = self._persist_next(record, action)
            try:
                result = self._adapter.execute(pending)
                self._validate_result(pending, result)
            except Exception:
                self._coordinator.mark_effect_uncertain(mission_id, pending.effect_id)
                return self._coordinator.progress(mission_id)
            if result.kind is MissionResultKind.UNCERTAIN:
                self._coordinator.mark_effect_uncertain(mission_id, pending.effect_id)
                return self._coordinator.progress(mission_id)
            self._coordinator.acknowledge_effect(
                mission_id, pending.effect_id, result.result_sha256, result_kind=result.kind.value
            )
            if result.kind is MissionResultKind.NEEDS_DECISION:
                return self._coordinator.require_decision(mission_id, pending.effect_id)
            if result.kind is MissionResultKind.RETRYABLE_INFRASTRUCTURE_FAILURE:
                retry_budget = int(json.loads(record.authorization_json)["retry_budget"])
                if self._coordinator._repo.action_attempts(mission_id, action.value) > retry_budget:
                    return self._coordinator.require_decision(mission_id, pending.effect_id)
                record = self._coordinator.progress(mission_id)
                continue
            record = self._coordinator.advance(
                mission_id, action, effect_id=pending.effect_id
            )
        return record

    def _next_action(self, record: MissionRecord) -> MissionAction | None:
        action = self._NEXT_ACTION.get(record.readiness)
        if action is not None:
            return action
        if record.readiness != "ready_for_pipeline_admission":
            return None
        # Pipeline completion is projected from the mission-bound native driver;
        # it is never an external-agent-selected FINAL_OOS/approval action.
        return None

    def _persist_next(self, record: MissionRecord, action: MissionAction) -> MissionPendingAction:
        uncertain = self._coordinator._conn.execute(
            "SELECT 1 FROM unattended_mission_effects WHERE mission_id=? "
            "AND kind=? AND state='UNCERTAIN'",
            (record.mission_id, action.value),
        ).fetchone()
        if uncertain is not None:
            raise ValueError("mission action has uncertain prior execution")
        existing = self._coordinator._conn.execute(
            "SELECT effect_id,intent_sha256 FROM unattended_mission_effects "
            "WHERE mission_id=? AND kind=? AND state='DISPATCHED' ORDER BY rowid DESC LIMIT 1",
            (record.mission_id, action.value),
        ).fetchone()
        if existing is not None:
            return MissionPendingAction(
                record.mission_id, record.digest, action, record.readiness, *existing
            )
        attempt = self._coordinator._repo.action_attempts(record.mission_id, action.value)
        intent_sha256 = _digest({
            "mission_id": record.mission_id, "mission_digest": record.digest,
            "action": action.value, "readiness": record.readiness, "attempt": attempt,
        })
        effect_id = "mission-effect-" + _digest(
            {"mission_id": record.mission_id, "intent": intent_sha256}
        )
        self._coordinator.dispatch_effect(
            record.mission_id, action.value, effect_id, intent_sha256
        )
        return MissionPendingAction(
            record.mission_id,
            record.digest,
            action,
            record.readiness,
            effect_id,
            intent_sha256,
        )

    @staticmethod
    def _validate_result(pending: MissionPendingAction, result: MissionActionResult) -> None:
        if not isinstance(result, MissionActionResult):
            raise ValueError("adapter must return a typed mission action result")
        result_binding = (
            result.mission_id,
            result.mission_digest,
            result.action,
            result.effect_id,
            result.intent_sha256,
        )
        pending_binding = (
            pending.mission_id,
            pending.mission_digest,
            pending.action,
            pending.effect_id,
            pending.intent_sha256,
        )
        if result_binding != pending_binding:
            raise ValueError("adapter result is not bound to the pending mission action")
        _require_sha256(result.result_sha256, "effect result")
        if result.kind is MissionResultKind.ACCEPTED:
            _require_sha256(result.evidence_sha256, "effect evidence")
            expected_kind = {
                MissionAction.AUTHOR_VERIFIED: "authoring",
                MissionAction.PIPELINE_ADMITTED: "pipeline_admission",
                MissionAction.FINAL_OOS: "final_oos",
                MissionAction.APPROVE: "approval",
                MissionAction.REJECT: "economic_rejection",
                MissionAction.INSUFFICIENT_EVIDENCE: "insufficient_evidence",
            }[pending.action]
            if result.evidence_kind != expected_kind:
                raise ValueError("effect evidence kind does not match the pending action")


def _campaign_scope(request: CampaignCreationRequest):
    from rtb.storage.campaigns import Campaign

    return Campaign(
        0, request.campaign_id, "{}", "{}", request.train_start_utc,
        request.train_end_utc, request.validation_start_utc, request.validation_end_utc,
        request.oos_start_utc, request.oos_end_utc, "ACTIVE", "",
    )


def _utc_timestamp(value: datetime) -> str:
    return value.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _campaign_payload(request: CampaignCreationRequest) -> dict[str, object]:
    robustness = request.robustness_config
    return {
        "campaign_id": request.campaign_id,
        "spec": request.spec,
        "limits": request.limits,
        "train_start_utc": request.train_start_utc,
        "train_end_utc": request.train_end_utc,
        "validation_start_utc": request.validation_start_utc,
        "validation_end_utc": request.validation_end_utc,
        "oos_start_utc": request.oos_start_utc,
        "oos_end_utc": request.oos_end_utc,
        "execution_profile_id": request.execution_profile_id,
        "screening_opt_in": request.screening_opt_in,
        "real_tick_admission_policy": request.real_tick_admission_policy,
        "oos_promotion_policy": request.oos_promotion_policy,
        "execution_fidelity": request.execution_fidelity,
        "symbol": request.symbol,
        "timeframe": request.timeframe,
        "robustness_config": (
            _robustness_payload(robustness.model_dump(mode="json"))
            if hasattr(robustness, "model_dump")
            else repr(robustness)
        ),
    }


def _risk_policy_conflict(
    bundle: MissionBundle, conn: sqlite3.Connection | None = None
) -> MissionConflict | None:
    """The new-campaign declaration rules as a preview conflict (zero writes).

    T2b risk policy, then T3c cost stress: its declaration and, SELECT-only,
    the selected profile's support for it before any mission or campaign write.
    """
    try:
        config = bundle.campaign.robustness_config.monte_carlo.to_config()
        require_declared_risk_policy(config, surface="mission authorization")
    except RiskPolicyAdmissionError as exc:
        field = (
            "robustness_config.monte_carlo.risk_policy"
            if "risk_policy" in str(exc)
            else "robustness_config.monte_carlo.cost_stress"
        )
        return MissionConflict(field, str(exc))
    except (TypeError, ValueError) as exc:
        return MissionConflict("robustness_config.monte_carlo", str(exc))
    try:
        require_declared_sensitivity_criterion(
            bundle.campaign.robustness_config.sensitivity.to_config(),
            surface="mission authorization",
        )
    except RiskPolicyAdmissionError as exc:
        return MissionConflict("robustness_config.sensitivity.criterion", str(exc))
    except (TypeError, ValueError) as exc:
        return MissionConflict("robustness_config.sensitivity", str(exc))
    if conn is None:
        return None
    campaign = bundle.campaign
    try:
        require_cost_compatible_profile(
            conn,
            profile_id=campaign.execution_profile_id,
            config=config,
            train_start_utc=campaign.train_start_utc,
            train_end_utc=campaign.train_end_utc,
            oos_start_utc=campaign.oos_start_utc,
            surface="mission authorization",
        )
    except RiskPolicyAdmissionError as exc:
        return MissionConflict("robustness_config.monte_carlo.cost_stress", str(exc))
    return None


def _robustness_payload(document: dict[str, object]) -> dict[str, object]:
    """Preserve historical mission digests for subsequently added optional fields."""
    monte_carlo = document.get("monte_carlo")
    if isinstance(monte_carlo, dict):
        absent = {key for key in ("risk_policy", "cost_stress")
                  if monte_carlo.get(key, ...) is None}
        if absent:
            document = {
                **document,
                "monte_carlo": {key: value for key, value in monte_carlo.items()
                                if key not in absent},
            }
    true_walk_forward = document.get("true_walk_forward")
    if isinstance(true_walk_forward, dict) and true_walk_forward.get("funnel_stage") is False:
        document = {
            **document,
            "true_walk_forward": {key: value for key, value in true_walk_forward.items()
                                  if key != "funnel_stage"},
        }
    return document


def _require_sha256(value: str, label: str) -> None:
    if len(value) != 64 or any(character not in "0123456789abcdef" for character in value):
        raise ValueError(f"{label} digest must be lowercase SHA-256")


def _parse_utc(value: str) -> datetime:
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        raise ValueError("expires_at_utc must include a timezone")
    return parsed.astimezone(UTC)
