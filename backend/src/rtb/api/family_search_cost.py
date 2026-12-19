"""Attach the informational family search-cost projection to a final-results detail.

The API may not import ``rtb.reporting``. This module therefore composes the
shared ``rtb.analytics.family_search_cost`` reader with the already-projected
final-results detail, leaving every existing field untouched and adding only
``family_search_cost`` to the optimization stage row.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from rtb.analytics.family_search_cost import (
    campaign_family_key_from_path,
    campaign_trial_total_from_path,
    family_search_cost_payload,
    summarize_family_trials,
)
from rtb.final_results_sources import (
    FinalResultsSource,
    FinalResultsSourceError,
    unverified_discovery_roots,
)

__all__ = ["attach_family_search_cost"]


def _finite_number(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    number = float(value)
    return number if math.isfinite(number) else None


def _trade_nets(detail: dict[str, Any]) -> list[float]:
    """The measured per-trade NET results, preferring the selected IS revalidation.

    The funnel search selected the decisive Model4 IS winner, so that run is the
    closest analogue to the reports where search cost is stamped; the final OOS
    ledger is the fallback for a projection without a selected IS ledger.
    """
    for role in ("selected_model4_is", "final_oos"):
        run = detail.get(role)
        if not isinstance(run, dict):
            continue
        ledger = run.get("trade_ledger")
        if not isinstance(ledger, dict):
            continue
        trades = ledger.get("trades")
        if not isinstance(trades, list) or not trades:
            continue
        nets: list[float] = []
        for trade in trades:
            if not isinstance(trade, dict):
                return []
            value = _finite_number(trade.get("net"))
            if value is None:
                return []
            nets.append(value)
        return nets
    return []


def attach_family_search_cost(
    detail: dict[str, Any],
    *,
    sources: Sequence[FinalResultsSource],
    repo_root: Path,
    source_db_path: str | Path,
    registry_path: str | Path | None = None,
) -> dict[str, Any]:
    """Return the detail with an additive family projection on its optimization row."""
    journey = detail.get("journey")
    if not isinstance(journey, list):
        return detail
    optimization = next(
        (
            row for row in journey
            if isinstance(row, dict) and row.get("key") == "optimization"
        ),
        None,
    )
    if optimization is None:
        return detail
    current_campaign_id = detail.get("campaign_id")
    if not isinstance(current_campaign_id, str) or not current_campaign_id:
        current_campaign_id = None
    current_key = (
        campaign_family_key_from_path(source_db_path, current_campaign_id)
        if current_campaign_id is not None else None
    )
    campaign_trial_count: int | None = None
    campaign_trial_reason: str | None = None
    if current_campaign_id is not None:
        campaign_total = campaign_trial_total_from_path(source_db_path, current_campaign_id)
        campaign_trial_count = campaign_total.trial_count
        campaign_trial_reason = campaign_total.reason
    unverified: tuple[dict[str, str], ...] = ()
    if registry_path is not None:
        try:
            unverified = unverified_discovery_roots(registry_path, repo_root=repo_root)
        except (OSError, ValueError, TypeError, FinalResultsSourceError):
            unverified = ({"path": str(registry_path), "reason": "discovery roots are unreadable"},)
    summary = summarize_family_trials(
        sources,
        current_campaign_id=current_campaign_id,
        current_key=current_key,
        current_trial_count=campaign_trial_count,
        current_trial_reason=campaign_trial_reason,
        current_resolved=current_campaign_id is not None,
        unverified_sources=unverified,
    )
    optimization["family_search_cost"] = family_search_cost_payload(
        summary, _trade_nets(detail)
    )
    return detail
