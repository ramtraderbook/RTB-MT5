"""Declared Monte Carlo risk-policy admission for new work (T2b).

New production campaigns must pin an explicit `MonteCarloConfig.risk_policy`.
An existing campaign whose pin declares no policy may still be driven only
when persisted evidence shows its evaluation already started or its execution
was already authorized; otherwise it must be replaced by a new campaign with
explicit limits. Nothing here writes: every check is SELECT-only and runs
before the caller's first write, job insert or tester dispatch.

A saved pin alone is never execution evidence, and neither is a candidate row
or a creation date. Evidence of started or authorized execution is exactly:

- a `transition_log` row for one of the campaign's candidates whose
  `from_state` is not `IDEA` (minting is `IDEA -> GENERATED`; every evaluation
  step starts from `GENERATED` or later);
- an `operator_jobs` row for the campaign of kind `drive` or
  `staged_execution`, in any state (a queued job is already-authorized work);
- an `unattended_mission_campaign_bindings` row (a mission authorization froze
  that campaign's execution authority).

A pinned `risk_policy` key is not proof of a valid policy: the pin is rebuilt
through the engine's own `MonteCarloConfig` and must re-canonicalize to the
stored identity, so a null, malformed or unsupported policy is refused rather
than read as legacy.
"""

from __future__ import annotations

import json
import sqlite3
from typing import Any

from rtb.robustness.config import MonteCarloConfig
from rtb.serialization import canonical_json_matches, canonical_monte_carlo_json

__all__ = [
    "RiskPolicyAdmissionError",
    "campaign_execution_started",
    "pinned_monte_carlo_config",
    "require_declared_risk_policy",
    "require_drivable_campaign",
]


class RiskPolicyAdmissionError(ValueError):
    """New work was refused because no valid declared risk policy applies."""


def require_declared_risk_policy(config: MonteCarloConfig, *, surface: str) -> None:
    """Refuse a NEW campaign whose Monte Carlo config declares no policy."""
    if config.risk_policy is None:
        raise RiskPolicyAdmissionError(
            f"{surface}: a new campaign must declare monte_carlo.risk_policy with explicit "
            "risk limits; no default policy is applied"
        )


def pinned_monte_carlo_config(conn: sqlite3.Connection, campaign_row_id: int) -> object:
    """The campaign's pinned Monte Carlo identity, decoded strictly.

    Returns `None` when the campaign has no pin row, the decoded
    `MonteCarloConfig` when the pin declares a policy, and `False` when the
    pin exists and declares none (the legacy absent-policy shape).
    """
    from rtb.storage.campaigns import CampaignRobustnessConfigRepository

    record = CampaignRobustnessConfigRepository(conn).get(campaign_row_id)
    if record is None:
        return None
    try:
        pinned: Any = json.loads(record.monte_carlo_json)
    except ValueError as error:
        raise RiskPolicyAdmissionError("the pinned monte_carlo config is not JSON") from error
    if not isinstance(pinned, dict):
        raise RiskPolicyAdmissionError("the pinned monte_carlo config is not an object")
    if "risk_policy" not in pinned:
        return False
    fields = dict(pinned)
    if not isinstance(fields.get("methods"), list):
        raise RiskPolicyAdmissionError("the pinned monte_carlo config has malformed methods")
    fields["methods"] = tuple(fields["methods"])
    try:
        config = MonteCarloConfig(**fields)
    except Exception as error:  # engine refusals are typed, but any is a refusal here
        raise RiskPolicyAdmissionError(
            f"the pinned monte_carlo risk_policy is not a valid declared policy: {error}"
        ) from error
    stored = json.dumps(pinned, sort_keys=True, separators=(",", ":"))
    if config.risk_policy is None or not canonical_json_matches(
        canonical_monte_carlo_json(config), stored
    ):
        raise RiskPolicyAdmissionError(
            "the pinned monte_carlo risk_policy does not re-canonicalize to its own pin; "
            "it is never downgraded to the legacy criterion"
        )
    return config


def campaign_execution_started(
    conn: sqlite3.Connection, *, campaign_row_id: int, campaign_public_id: str
) -> bool:
    """Whether persisted evidence shows started or already-authorized execution."""
    queries = (
        (
            "SELECT 1 FROM transition_log AS t JOIN candidates AS c ON c.id = t.candidate_id "
            "WHERE c.campaign_id = ? AND t.from_state <> 'IDEA' LIMIT 1",
            (campaign_row_id,),
        ),
        (
            "SELECT 1 FROM operator_jobs WHERE campaign_public_id = ? "
            "AND kind IN ('drive', 'staged_execution') LIMIT 1",
            (campaign_public_id,),
        ),
        (
            "SELECT 1 FROM unattended_mission_campaign_bindings WHERE campaign_id = ? LIMIT 1",
            (campaign_row_id,),
        ),
    )
    return any(conn.execute(sql, params).fetchone() is not None for sql, params in queries)


def require_drivable_campaign(
    conn: sqlite3.Connection,
    *,
    campaign_row_id: int,
    campaign_public_id: str,
    unpinned_config: MonteCarloConfig | None = None,
) -> None:
    """Refuse driving a campaign without a valid declared policy that never started.

    `unpinned_config` is the config a caller is about to pin when the campaign
    has no pin yet; pass `None` to judge an unpinned campaign as policy-less.
    """
    pinned = pinned_monte_carlo_config(conn, campaign_row_id)
    if isinstance(pinned, MonteCarloConfig):
        return
    if pinned is None and unpinned_config is not None and unpinned_config.risk_policy is not None:
        return
    if campaign_execution_started(
        conn, campaign_row_id=campaign_row_id, campaign_public_id=campaign_public_id
    ):
        return
    raise RiskPolicyAdmissionError(
        f"campaign {campaign_public_id!r} declares no Monte Carlo risk policy and never "
        "started evaluation; create a new campaign with explicit risk limits (the existing "
        "campaign and its pin are left unchanged)"
    )
