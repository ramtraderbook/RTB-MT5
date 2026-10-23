"""Regression tests for campaign robustness-config write-once verification."""

from __future__ import annotations

import sqlite3

import pytest

from rtb.campaign.errors import RobustnessConfigMismatchError
from rtb.storage import db
from rtb.storage.campaigns import CampaignRepository, CampaignRobustnessConfigRepository

_LIMITS = {
    "max_candidates": 10,
    "max_generations": 5,
    "max_optimization_passes": 3,
    "max_campaign_runtime_seconds": 3600,
    "max_parameter_count": 20,
    "max_strategy_complexity_score": 100.0,
}


@pytest.fixture
def conn() -> sqlite3.Connection:
    connection = db.connect(":memory:")
    try:
        yield connection
    finally:
        connection.close()


def _campaign_id(conn: sqlite3.Connection) -> int:
    return CampaignRepository(conn).create(
        campaign_id="campaign_20",
        spec_json="{}",
        limits=_LIMITS,
        train_start_utc="2020-01-01T00:00:00Z",
        train_end_utc="2021-01-01T00:00:00Z",
        validation_start_utc="2021-01-01T00:00:00Z",
        validation_end_utc="2021-06-01T00:00:00Z",
        oos_start_utc="2021-06-01T00:00:00Z",
        oos_end_utc="2022-01-01T00:00:00Z",
        created_at_utc="2020-01-01T00:00:00Z",
    ).id


def test_put_once_accepts_equivalent_numeric_spellings_and_refuses_changed_or_malformed_config(
    conn: sqlite3.Connection,
) -> None:
    repo = CampaignRobustnessConfigRepository(conn)
    campaign_id = _campaign_id(conn)
    existing = repo.put_once(
        campaign_id,
        walk_forward_json='{"n_folds":5}',
        sensitivity_json='{"min_robust_point_fraction":1}',
        monte_carlo_json='{"starting_balance":10000}',
        optimization_json='{"axes":[{"step":1}]}',
        recorded_at_utc="2020-01-01T00:00:00Z",
    )

    assert repo.put_once(
        campaign_id,
        walk_forward_json='{"n_folds":5.0}',
        sensitivity_json='{"min_robust_point_fraction":1.0}',
        monte_carlo_json='{"starting_balance":10000.0}',
        optimization_json='{"axes":[{"step":1.0}]}',
        recorded_at_utc="2020-06-01T00:00:00Z",
    ) == existing

    with pytest.raises(RobustnessConfigMismatchError, match="sensitivity_json"):
        repo.put_once(
            campaign_id,
            walk_forward_json='{"n_folds":5.0}',
            sensitivity_json='{"min_robust_point_fraction":2.0}',
            monte_carlo_json='{"starting_balance":10000.0}',
            optimization_json='{"axes":[{"step":1.0}]}',
            recorded_at_utc="2020-06-01T00:00:00Z",
        )

    with pytest.raises(RobustnessConfigMismatchError, match="monte_carlo_json"):
        repo.put_once(
            campaign_id,
            walk_forward_json='{"n_folds":5.0}',
            sensitivity_json='{"min_robust_point_fraction":1.0}',
            monte_carlo_json='{"starting_balance":10000.0,"starting_balance":10000.0}',
            optimization_json='{"axes":[{"step":1.0}]}',
            recorded_at_utc="2020-06-01T00:00:00Z",
        )


def test_a_legacy_pin_and_its_absent_policy_config_still_verify_compare(
    conn: sqlite3.Connection,
) -> None:
    """A pin written before the risk-policy field existed keeps matching the
    same absent-policy config, and a policy-bearing config is a different pin."""
    from rtb.robustness.config import MonteCarloConfig
    from rtb.serialization import canonical_monte_carlo_json

    repo = CampaignRobustnessConfigRepository(conn)
    campaign_id = _campaign_id(conn)
    legacy_bytes = (
        '{"dropout_rate":0.1,"methods":["cost","reorder","bootstrap","dropout"],'
        '"min_trades":30,"n_simulations":1000,"per_trade_cost":0.0,'
        '"risk_of_ruin_ceiling":null,"ruin_threshold_pct":50.0,"seed":null,'
        '"slippage_max":0.0,"starting_balance":10000.0}'
    )
    arguments = {
        "walk_forward_json": '{"n_folds":5}',
        "sensitivity_json": '{"min_robust_point_fraction":1}',
        "optimization_json": '{"axes":[{"step":1}]}',
        "recorded_at_utc": "2020-01-01T00:00:00Z",
    }
    existing = repo.put_once(campaign_id, monte_carlo_json=legacy_bytes, **arguments)
    assert repo.put_once(
        campaign_id, monte_carlo_json=canonical_monte_carlo_json(MonteCarloConfig()), **arguments
    ) == existing
    declared = MonteCarloConfig(ruin_threshold_pct=50.0, risk_policy={
        "version": 1, "max_drawdown_pct": 7.5, "drawdown_percentile": 95,
        "min_profit_p10_pct": 0.5, "ruin_enabled": True, "ruin_critical_loss_pct": 50.0,
        "ruin_max_frequency_pct": 2.0,
    })
    with pytest.raises(RobustnessConfigMismatchError, match="monte_carlo_json"):
        repo.put_once(campaign_id, monte_carlo_json=canonical_monte_carlo_json(declared),
                      **arguments)
    assert repo.get(campaign_id) == existing
