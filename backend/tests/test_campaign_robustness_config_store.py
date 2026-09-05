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
