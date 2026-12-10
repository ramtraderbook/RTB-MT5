"""Shared profile-bound campaign creation authority for HTTP and research MCP."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime

from rtb.campaign_scope import required_evaluation_windows_for_configs
from rtb.fidelity import (
    ExecutionFidelityPolicy,
    canonical_execution_fidelity_document,
    parse_execution_fidelity,
)
from rtb.oos_metrics import OOSPromotionPolicy
from rtb.policy_admission import (
    RiskPolicyAdmissionError,
    require_cost_compatible_profile,
    require_declared_risk_policy,
    require_declared_sensitivity_criterion,
)
from rtb.storage.campaigns import (
    Campaign,
    CampaignRepository,
    ExecutionProfileRepository,
    ExecutionProfileSelectionError,
    StoredExecutionProfileProjection,
    validate_campaign_declaration,
)


class CampaignCreationError(ValueError):
    """A caller-supplied campaign declaration cannot be accepted."""


@dataclass(frozen=True, slots=True)
class CampaignProfileSelectionRequest:
    symbol: str
    timeframe: str
    limits: dict[str, object]
    train_start_utc: str
    train_end_utc: str
    validation_start_utc: str
    validation_end_utc: str
    oos_start_utc: str
    oos_end_utc: str
    robustness_config: object


@dataclass(frozen=True, slots=True)
class CampaignCreationRequest:
    campaign_id: str
    spec: dict[str, object]
    limits: dict[str, object]
    train_start_utc: str
    train_end_utc: str
    validation_start_utc: str
    validation_end_utc: str
    oos_start_utc: str
    oos_end_utc: str
    robustness_config: object
    execution_profile_id: int
    screening_opt_in: bool
    real_tick_admission_policy: str
    oos_promotion_policy: str
    execution_fidelity: dict[str, object] | None = field(
        default_factory=canonical_execution_fidelity_document
    )
    symbol: str | None = None
    timeframe: str | None = None

    def to_execution_fidelity_policy(self) -> ExecutionFidelityPolicy:
        if self.execution_fidelity is None:
            raise CampaignCreationError(
                "execution_fidelity must not be null; omit it to use funnel-v1"
            )
        return parse_execution_fidelity(self.execution_fidelity)

    def to_oos_promotion_policy(self) -> OOSPromotionPolicy | None:
        if self.oos_promotion_policy == "none":
            return None
        if self.oos_promotion_policy == "professional":
            return OOSPromotionPolicy.current_professional()
        raise CampaignCreationError("oos_promotion_policy must be 'professional' or 'none'")


def _as_utc_instant(value: str | datetime) -> datetime:
    if isinstance(value, datetime):
        parsed = value
    else:
        normalized = value[:-1] + "+00:00" if value.endswith("Z") else value
        try:
            parsed = datetime.fromisoformat(normalized)
        except ValueError as exc:
            raise CampaignCreationError(f"OOS end {value!r} is not an ISO-8601 instant") from exc
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=UTC)
    if parsed.utcoffset() != UTC.utcoffset(parsed):
        raise CampaignCreationError("OOS end must use a UTC offset")
    return parsed.astimezone(UTC)


def require_past_only_oos(
    oos_end_utc: str, *, now_fn: Callable[[], str | datetime]
) -> None:
    """Refuse only an OOS end instant later than the injected UTC clock."""
    if _as_utc_instant(oos_end_utc) > _as_utc_instant(now_fn()):
        raise CampaignCreationError("OOS windows are past-only; oos_end_utc is later than now")


def spec_with_instrument(request: CampaignCreationRequest) -> dict[str, object]:
    """Merge the typed instrument fields into the write-once campaign spec."""
    spec = dict(request.spec)
    for name, value in (("symbol", request.symbol), ("timeframe", request.timeframe)):
        if not value:
            continue
        declared = spec.get(name)
        if declared is not None and declared != value:
            raise CampaignCreationError(
                f"{name} is declared twice and the two disagree: {name}={value!r} and "
                f"spec[{name!r}]={declared!r}. spec_json is write-once, so name it once."
            )
        spec[name] = value
    return spec


def _scope_campaign(request: CampaignCreationRequest, spec: dict[str, object]) -> Campaign:
    return Campaign(
        0,
        request.campaign_id,
        json.dumps(spec, sort_keys=True),
        json.dumps(request.limits, sort_keys=True),
        request.train_start_utc,
        request.train_end_utc,
        request.validation_start_utc,
        request.validation_end_utc,
        request.oos_start_utc,
        request.oos_end_utc,
        "ACTIVE",
        "",
    )


def selectable_execution_profiles(
    conn: sqlite3.Connection, request: CampaignProfileSelectionRequest
) -> tuple[StoredExecutionProfileProjection, ...]:
    """Return only profiles the repository accepts for this exact campaign scope."""
    declaration = {
        "limits": request.limits,
        "train_start_utc": request.train_start_utc,
        "train_end_utc": request.train_end_utc,
        "validation_start_utc": request.validation_start_utc,
        "validation_end_utc": request.validation_end_utc,
        "oos_start_utc": request.oos_start_utc,
        "oos_end_utc": request.oos_end_utc,
    }
    validate_campaign_declaration(**declaration)
    scope = Campaign(
        0, "draft", "{}", "{}", request.train_start_utc, request.train_end_utc,
        request.validation_start_utc, request.validation_end_utc, request.oos_start_utc,
        request.oos_end_utc, "ACTIVE", "",
    )
    windows = required_evaluation_windows_for_configs(
        scope,
        walk_forward=request.robustness_config.walk_forward.to_config(),
        true_walk_forward=request.robustness_config.true_walk_forward.to_config(),
    )
    profiles = ExecutionProfileRepository(conn)
    return tuple(
        projection
        for projection in profiles.list_stored()
        if _is_selectable(
            profiles, projection.record.id, request.symbol, request.timeframe, windows
        )
    )


def _require_cost_compatible_selection(
    conn: sqlite3.Connection,
    request: CampaignCreationRequest,
    spec: dict[str, object],
    windows: tuple[tuple[str, str], ...],
) -> None:
    """T3c, SELECT-only: the selected profile supports the declared cost stress.

    An unselectable profile is left to the repository's own selection refusal
    inside `create()`, so the existing refusal and its precedence are unchanged.
    """
    profiles = ExecutionProfileRepository(conn)
    symbol = spec.get("symbol")
    period = spec.get("timeframe")
    try:
        profiles.get_selectable(
            request.execution_profile_id,
            symbol=None if symbol is None else str(symbol),
            period=None if period is None else str(period),
            windows=windows,
        )
    except ExecutionProfileSelectionError:
        return
    try:
        require_cost_compatible_profile(
            conn,
            profile_id=request.execution_profile_id,
            config=request.robustness_config.monte_carlo.to_config(),
            train_start_utc=request.train_start_utc,
            train_end_utc=request.train_end_utc,
            oos_start_utc=request.oos_start_utc,
            surface="campaign creation",
        )
    except RiskPolicyAdmissionError as exc:
        raise CampaignCreationError(str(exc)) from exc


def _is_selectable(
    profiles: ExecutionProfileRepository, profile_id: int, symbol: str, period: str,
    windows: tuple[tuple[str, str], ...],
) -> bool:
    try:
        profiles.get_selectable(profile_id, symbol=symbol, period=period, windows=windows)
    except ExecutionProfileSelectionError:
        return False
    return True


def create_profile_bound_campaign(
    conn: sqlite3.Connection,
    request: CampaignCreationRequest,
    *,
    now_fn: Callable[[], str | datetime] | None = None,
) -> Campaign:
    """Create campaign, robustness, selected profile, and fidelity in one repository transaction."""
    # T2b/T3c: a NEW campaign declares its Monte Carlo risk policy and cost stress;
    # refused before any write.
    try:
        require_declared_risk_policy(
            request.robustness_config.monte_carlo.to_config(), surface="campaign creation"
        )
        require_declared_sensitivity_criterion(
            request.robustness_config.sensitivity.to_config(), surface="campaign creation"
        )
    except RiskPolicyAdmissionError as exc:
        raise CampaignCreationError(str(exc)) from exc
    spec = spec_with_instrument(request)
    true_wfo = request.robustness_config.true_walk_forward.to_config()
    if true_wfo.funnel_stage:
        from rtb.walkforward.errors import FoldWindowError
        from rtb.walkforward.windows import build_forward_windows

        if spec.get("timeframe") not in {"M15", "M30", "H1"}:
            raise CampaignCreationError("true walk-forward funnel stage requires M15, M30 or H1")
        try:
            build_forward_windows(
                request.train_start_utc[:10], request.oos_start_utc[:10], true_wfo,
            )
        except FoldWindowError as exc:
            raise CampaignCreationError(
                "true walk-forward geometry exceeds in-sample range"
            ) from exc
    validate_campaign_declaration(
        limits=request.limits,
        train_start_utc=request.train_start_utc,
        train_end_utc=request.train_end_utc,
        validation_start_utc=request.validation_start_utc,
        validation_end_utc=request.validation_end_utc,
        oos_start_utc=request.oos_start_utc,
        oos_end_utc=request.oos_end_utc,
    )
    if now_fn is not None:
        require_past_only_oos(request.oos_end_utc, now_fn=now_fn)
    scope = _scope_campaign(request, spec)
    windows = required_evaluation_windows_for_configs(
        scope,
        walk_forward=request.robustness_config.walk_forward.to_config(),
        true_walk_forward=request.robustness_config.true_walk_forward.to_config(),
    )
    _require_cost_compatible_selection(conn, request, spec, windows)
    return CampaignRepository(conn).create(
        campaign_id=request.campaign_id,
        spec_json=json.dumps(spec, sort_keys=True),
        limits=request.limits,
        train_start_utc=request.train_start_utc,
        train_end_utc=request.train_end_utc,
        validation_start_utc=request.validation_start_utc,
        validation_end_utc=request.validation_end_utc,
        oos_start_utc=request.oos_start_utc,
        oos_end_utc=request.oos_end_utc,
        created_at_utc=datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        robustness_config=request.robustness_config.to_canonical_json(
            real_tick_admission_policy=request.real_tick_admission_policy
        ),
        selectable_execution_profile_id=request.execution_profile_id,
        execution_profile_symbol=(
            str(spec["symbol"]) if spec.get("symbol") is not None else None
        ),
        execution_profile_period=(
            str(spec["timeframe"]) if spec.get("timeframe") is not None else None
        ),
        execution_profile_windows=windows,
        screening_opt_in=request.screening_opt_in,
        execution_fidelity=request.to_execution_fidelity_policy(),
            oos_promotion_policy=request.to_oos_promotion_policy(),
    )


__all__ = [
    "CampaignCreationError", "CampaignCreationRequest",
    "CampaignProfileSelectionRequest", "create_profile_bound_campaign",
    "require_past_only_oos", "selectable_execution_profiles", "spec_with_instrument",
]
