"""Pure, non-authoritative readiness preview helpers.

The preview reports present evidence only. Dispatch remains owned by
``admit_candidate_drive()`` and re-evaluates every authoritative guard.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Literal

from rtb.real_tick_admission import CoverageAvailabilityTable, RealTickAdmissionError

CoverageStatus = Literal["covered", "missing", "unknown"]
ComplexityStatus = Literal["below", "equal", "above", "unknown"]
PrerequisiteStatus = Literal["ready", "missing", "unknown"]

_UNPERSISTED_OOS_REASON = (
    "campaign-scoped unattended OOS authorization is not persisted; "
    "oos_spend_confirmed is supplied to each drive"
)
_UNPERSISTED_DECISIONS_REASON = (
    "creation-time unattended operator decisions and their applicability "
    "are not persisted as campaign facts"
)


def complexity_preview(observed: float, limits: dict[str, object]) -> dict[str, object]:
    """Compare persisted candidate complexity with its immutable campaign limit."""
    limit = limits.get("max_strategy_complexity_score")
    if not isinstance(limit, (int, float)) or isinstance(limit, bool):
        return {"observed": observed, "limit": None, "status": "unknown"}
    numeric_limit = float(limit)
    status: ComplexityStatus = (
        "below" if observed < numeric_limit else "equal" if observed == numeric_limit else "above"
    )
    return {"observed": observed, "limit": numeric_limit, "status": status}


def unattended_prerequisites_preview(
    *,
    campaign_execution_fidelity: str | None,
    campaign_execution_fidelity_error: str | None = None,
    selected_profile_execution_fidelity: str | None = None,
    selected_profile_evaluated: bool = False,
) -> dict[str, object]:
    """Project persisted/configured unattended facts without inventing consent."""
    campaign_status: PrerequisiteStatus = (
        "unknown"
        if campaign_execution_fidelity_error
        else "ready"
        if campaign_execution_fidelity == "funnel-v1"
        else "missing"
    )
    profile_status: PrerequisiteStatus = (
        "ready"
        if selected_profile_execution_fidelity == "funnel-v1"
        else "missing"
        if selected_profile_evaluated
        else "unknown"
    )
    if campaign_execution_fidelity_error:
        fidelity_status: PrerequisiteStatus = "unknown"
        fidelity_reason = campaign_execution_fidelity_error
    elif campaign_status == "missing":
        fidelity_status = "missing"
        fidelity_reason = (
            "campaign has no persisted execution fidelity policy; create a new campaign"
        )
    elif not selected_profile_evaluated:
        fidelity_status = "unknown"
        fidelity_reason = "a valid selected pipeline profile is required"
    elif profile_status == "missing":
        fidelity_status = "missing"
        fidelity_reason = "selected pipeline profile does not declare the required funnel-v1 policy"
    else:
        fidelity_status = "ready"
        fidelity_reason = None
    return {
        "status": "unknown",
        "oos_spend_authorization": {
            "status": "unknown",
            "reason": _UNPERSISTED_OOS_REASON,
        },
        "required_operator_decisions": {
            "status": "unknown",
            "reason": _UNPERSISTED_DECISIONS_REASON,
        },
        "execution_fidelity": {
            "status": fidelity_status,
            "campaign_policy": {
                "status": campaign_status,
                "name": campaign_execution_fidelity,
            },
            "selected_profile": {
                "status": profile_status,
                "name": selected_profile_execution_fidelity,
            },
            "reason": fidelity_reason,
        },
    }


def tick_coverage_preview(
    check: Callable[[], CoverageAvailabilityTable],
) -> dict[str, object]:
    """Project the existing read-only coverage authority without enforcing it."""
    try:
        return {"status": "covered", "windows": check(), "reason": None}
    except (RealTickAdmissionError, TypeError, ValueError) as error:
        reason = str(error)
        return {
            "status": "missing" if "is incomplete" in reason else "unknown",
            "windows": (),
            "reason": reason,
        }
