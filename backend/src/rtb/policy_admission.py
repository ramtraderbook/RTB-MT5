"""Declared Monte Carlo risk-policy and cost-stress admission for new work.

New production campaigns must pin an explicit `MonteCarloConfig.risk_policy`
(T2b) AND a sourced `MonteCarloConfig.cost_stress` (T3c), and the selected or
bound execution profile must carry the facts that stress needs, in the same
account currency, over a validity period covering the Monte Carlo window.
A missing declaration or fact pauses PREPARATION: it is refused before any
write and is never a candidate's statistical verdict. Obtain and validate the
evidence, then create the campaign.

An existing campaign whose pin lacks either declaration may still be driven only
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
from rtb.robustness.costs import (
    CostCoverageError,
    cost_facts_from_profile,
    monte_carlo_window_utc,
    require_cost_preparation,
)
from rtb.serialization import canonical_json_matches, canonical_monte_carlo_json

__all__ = [
    "RiskPolicyAdmissionError",
    "campaign_execution_started",
    "pinned_monte_carlo_config",
    "require_cost_compatible_campaign",
    "require_cost_compatible_profile",
    "require_declared_risk_policy",
    "require_declared_sensitivity_criterion",
    "require_drivable_campaign",
]


class RiskPolicyAdmissionError(ValueError):
    """New work was refused: a declared risk policy or cost stress does not apply."""


_DECLARATIONS = (("risk policy", "risk_policy"), ("cost_stress", "cost_stress"))


def _declares_both(config: object) -> bool:
    return (
        isinstance(config, MonteCarloConfig)
        and config.risk_policy is not None
        and config.cost_stress is not None
    )


def require_declared_risk_policy(config: MonteCarloConfig, *, surface: str) -> None:
    """Refuse a NEW campaign whose Monte Carlo config lacks a declaration.

    Declaration completeness only (it needs no profile): the risk policy (T2b)
    and the sourced cost stress (T3c). Profile compatibility is checked
    separately, once a profile is selected (`require_cost_compatible_profile`).
    """
    if config.risk_policy is None:
        raise RiskPolicyAdmissionError(
            f"{surface}: a new campaign must declare monte_carlo.risk_policy with explicit "
            "risk limits; no default policy is applied"
        )
    if config.cost_stress is None:
        raise RiskPolicyAdmissionError(
            f"{surface}: a new campaign must declare a sourced monte_carlo.cost_stress; "
            "preparation is paused until the cost evidence is obtained and validated, and "
            "no default cost is applied"
        )


SENSITIVITY_CRITERION_DECLARATION = '"criterion": {"version": "distribution-v1"}'
"""The sensitivity declaration every NEW campaign carries (axis percent 10 recommended)."""


def require_declared_sensitivity_criterion(config: object, *, surface: str) -> None:
    """Refuse a NEW campaign whose sensitivity config lacks the distribution criterion.

    The neighbour-distribution gate (profitable fraction, median retention and a
    positive 25th percentile; the worst neighbour is disclosed, never a veto) is
    the default for new work. It is enforced here, at creation, because every
    pinned campaign keeps its exact canonical bytes: existing pins, including
    legacy all-neighbour pins, are never rewritten and drive as before.
    Duck-typed so this leaf never imports rtb.sensitivity.
    """
    if getattr(config, "criterion", None) is None:
        raise RiskPolicyAdmissionError(
            f"{surface}: a new campaign must declare the sensitivity distribution criterion; "
            f"add {SENSITIVITY_CRITERION_DECLARATION} to the percentage-OAT sensitivity "
            "declaration (axis percent 10 recommended); existing campaigns are unchanged"
        )


def require_cost_compatible_profile(
    conn: sqlite3.Connection,
    *,
    profile_id: int,
    config: MonteCarloConfig,
    train_start_utc: str,
    train_end_utc: str,
    oos_start_utc: str,
    surface: str,
) -> None:
    """SELECT-only: the selected profile supports the declared cost stress.

    Reads the immutable stored profile (never captures or replaces it), then
    requires its supported native facts and account currency and a validity
    period covering the Monte Carlo window's broker-server dates.

    A profit currency other than the account currency is admitted only when the
    profile is a provenance-authenticated (schema-v2) capture carrying an
    observed FX4a conversion route (T2 / FX4c): the run then captures the
    exact-close quotes itself before Monte Carlo. The route is metadata, not
    price evidence; a profile without it keeps the prior refusal unchanged.
    """
    from rtb.storage.campaigns import ExecutionProfileRepository

    if config.cost_stress is None:
        raise RiskPolicyAdmissionError(f"{surface}: monte_carlo.cost_stress is not declared")
    try:
        projection = ExecutionProfileRepository(conn).runtime_projection(profile_id)
        facts = cost_facts_from_profile(
            projection.runtime_profile, profile_sha256=projection.campaign_profile_sha256,
            allow_currency_conversion=_has_observed_conversion_route(
                conn, profile_id, projection.runtime_profile
            ),
        )
        require_cost_preparation(
            config.cost_stress,
            facts,
            monte_carlo_window_utc(train_start_utc, train_end_utc, oos_start_utc),
        )
    except (CostCoverageError, KeyError, ValueError) as error:
        raise RiskPolicyAdmissionError(
            f"{surface}: the declared monte_carlo.cost_stress cannot be prepared for "
            f"execution profile {profile_id!r}: {error}; preparation is paused until the "
            "evidence is obtained and validated"
        ) from error


def _has_observed_conversion_route(
    conn: sqlite3.Connection, profile_id: int, profile: object
) -> bool:
    """Whether the stored profile carries a terminal-observed resolving route.

    The runtime projection already validated the route as the resolver's route
    of its own legs; this adds the provenance: only a schema-v2 record, whose
    stored route field is observed by the capturing terminal and verified.
    """
    from rtb.storage.profile_authority import CONVERSION_ROUTE_FIELD

    if getattr(profile, CONVERSION_ROUTE_FIELD, None) is None:
        return False
    row = conn.execute(
        "SELECT p.schema_version, f.source_kind, f.source_identity, f.verification "
        "FROM tester_execution_profiles AS p JOIN execution_profile_fields AS f "
        "ON f.profile_id = p.id AND f.field_name = ? WHERE p.id = ?",
        (CONVERSION_ROUTE_FIELD, profile_id),
    ).fetchone()
    return row is not None and tuple(row) == (
        2, "observed", getattr(profile, "terminal_id", None), "verified"
    )


def require_cost_compatible_campaign(
    conn: sqlite3.Connection, *, campaign_row_id: int, config: MonteCarloConfig, surface: str
) -> None:
    """SELECT-only: the campaign's BOUND profile supports the declared stress."""
    from rtb.storage.campaigns import CampaignRepository, ExecutionProfileRepository

    binding = ExecutionProfileRepository(conn).project_for_campaign(campaign_row_id)
    if binding.profile_id is None:
        raise RiskPolicyAdmissionError(
            f"{surface}: the campaign has no bound execution profile, so its declared "
            "monte_carlo.cost_stress has no captured instrument facts"
        )
    campaign = CampaignRepository(conn).get_by_row_id(campaign_row_id)
    require_cost_compatible_profile(
        conn,
        profile_id=binding.profile_id,
        config=config,
        train_start_utc=campaign.train_start_utc,
        train_end_utc=campaign.train_end_utc,
        oos_start_utc=campaign.oos_start_utc,
        surface=surface,
    )


def pinned_monte_carlo_config(conn: sqlite3.Connection, campaign_row_id: int) -> object:
    """The campaign's pinned Monte Carlo identity, decoded strictly.

    Returns `None` when the campaign has no pin row, the decoded
    `MonteCarloConfig` when the pin declares both a policy and a cost stress,
    and `False` when the pin exists and omits either key (a legacy shape).
    Every declaration that IS present is validated first: a null, malformed
    or non-canonical one is refused, never read as legacy.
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
    # A declaration that is PRESENT is validated strictly even when the other is
    # absent: only an omitted key can make the pin a legacy shape, never a
    # malformed or null one (T3c must not downgrade T2b's corruption refusal).
    present = [key for _, key in _DECLARATIONS if key in pinned]
    if not present:
        return False
    fields = dict(pinned)
    if not isinstance(fields.get("methods"), list):
        raise RiskPolicyAdmissionError("the pinned monte_carlo config has malformed methods")
    fields["methods"] = tuple(fields["methods"])
    try:
        config = MonteCarloConfig(**fields)
    except Exception as error:  # engine refusals are typed, but any is a refusal here
        raise RiskPolicyAdmissionError(
            "the pinned monte_carlo risk_policy or cost_stress is not a valid declaration: "
            f"{error}"
        ) from error
    stored = json.dumps(pinned, sort_keys=True, separators=(",", ":"))
    if any(getattr(config, key) is None for key in present) or not canonical_json_matches(
        canonical_monte_carlo_json(config), stored
    ):
        raise RiskPolicyAdmissionError(
            "the pinned monte_carlo risk_policy or cost_stress does not re-canonicalize to "
            "its own pin; it is never downgraded to the legacy criterion"
        )
    return config if len(present) == len(_DECLARATIONS) else False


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
    """Refuse driving a never-started campaign without usable declarations.

    `unpinned_config` is the config a caller is about to pin when the campaign
    has no pin yet; pass `None` to judge an unpinned campaign as undeclared.
    A never-started campaign needs a declared risk policy and cost stress, and
    its bound profile must support that stress. Started or already-authorized
    execution (`campaign_execution_started`) keeps its prior behavior.
    """
    pinned = pinned_monte_carlo_config(conn, campaign_row_id)
    if campaign_execution_started(
        conn, campaign_row_id=campaign_row_id, campaign_public_id=campaign_public_id
    ):
        return
    config = pinned if isinstance(pinned, MonteCarloConfig) else None
    if pinned is None and _declares_both(unpinned_config):
        config = unpinned_config
    if config is not None:
        require_cost_compatible_campaign(
            conn, campaign_row_id=campaign_row_id, config=config,
            surface=f"campaign {campaign_public_id!r}",
        )
        return
    if pinned is False:
        missing = _missing_pinned_keys(conn, campaign_row_id)
    else:
        missing = [label for label, key in _DECLARATIONS
                   if getattr(unpinned_config, key, None) is None]
    raise RiskPolicyAdmissionError(
        f"campaign {campaign_public_id!r} declares no Monte Carlo "
        f"{' and no '.join(missing)} and never started evaluation; create a new campaign "
        "with explicit risk limits and sourced cost stress (the existing campaign and its "
        "pin are left unchanged)"
    )


def _missing_pinned_keys(conn: sqlite3.Connection, campaign_row_id: int) -> list[str]:
    from rtb.storage.campaigns import CampaignRobustnessConfigRepository

    record = CampaignRobustnessConfigRepository(conn).get(campaign_row_id)
    pinned = json.loads(record.monte_carlo_json) if record is not None else {}
    return [label for label, key in _DECLARATIONS if key not in pinned]
