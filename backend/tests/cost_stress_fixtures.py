"""TEST-ONLY Monte Carlo cost-stress evidence shared by new-campaign fixtures (T3c).

Every value here is deterministic test data for synthetic campaigns. None of it
is an operational spread, swap, calendar or instrument fact, and no program code
imports this module: new campaigns must declare their own sourced values.
"""

from __future__ import annotations

TEST_COST_STRESS: dict[str, object] = {
    "version": 1,
    "account_currency": "USD",
    "spread_extra_points_min": 1.0,
    "spread_extra_points_max": 3.0,
    "swap_extra_per_lot_night_min": 0.1,
    "swap_extra_per_lot_night_max": 0.4,
    "clock_basis": "broker_server",
    "rollover_cutoff": "00:00",
    # Monday..Sunday, by the server weekday the cutoff falls on.
    "cutoff_weekday_multipliers": [1, 1, 1, 3, 1, 0, 0],
    # Covers every synthetic campaign window these fixtures declare.
    "valid_from": "2015-01-01",
    "valid_to": "2030-12-31",
    "source": "test fixture: synthetic broker cost sheet",
    "observed_at_utc": "2015-01-01T00:00:00Z",
}

TEST_NATIVE_COST_FACTS: dict[str, object] = {
    # Observed-only native symbol facts (T3a) for synthetic test profiles.
    "trade_calc_mode": 0,
    "currency_profit": "USD",
}


def cost_stress(**changes: object) -> dict[str, object]:
    """A fresh copy of `TEST_COST_STRESS` with `changes` applied."""
    return {**TEST_COST_STRESS, **changes}
