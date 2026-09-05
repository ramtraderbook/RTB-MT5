from __future__ import annotations

import json
import sqlite3

import pytest

from rtb.storage import db
from rtb.storage.campaigns import (
    CampaignRepository,
    CampaignTrueWalkForwardConfigRepository,
)
from rtb.walkforward.config import ProfessionalWalkForwardConfig, WalkForwardMode

_LIMITS = {
    "max_candidates": 1,
    "max_generations": 1,
    "max_optimization_passes": 1,
    "max_campaign_runtime_seconds": 1.0,
    "max_parameter_count": 1,
    "max_strategy_complexity_score": 1.0,
}


def _campaign(conn: sqlite3.Connection) -> int:
    return CampaignRepository(conn).create(
        campaign_id="campaign",
        spec_json="{}",
        limits=_LIMITS,
        train_start_utc="2020-01-01T00:00:00Z",
        train_end_utc="2020-01-02T00:00:00Z",
        validation_start_utc="2020-01-01T00:00:00Z",
        validation_end_utc="2020-01-02T00:00:00Z",
        oos_start_utc="2020-01-02T00:00:00Z",
        oos_end_utc="2020-01-03T00:00:00Z",
        created_at_utc="2020-01-01T00:00:00Z",
    ).id


def _config_json() -> str:
    return ProfessionalWalkForwardConfig(
        WalkForwardMode.ANCHORED,
        2,
        20,
        5,
        5,
        min_profitable_fold_fraction=1.0,
        max_fold_profit_share=1.0,
    ).canonical_json()


def _numeric_spelling(config_json: str) -> str:
    return config_json.replace(
        '"min_profitable_fold_fraction":1.0', '"min_profitable_fold_fraction":1'
    )


def test_put_once_accepts_equivalent_finite_numeric_spelling() -> None:
    conn = db.connect(":memory:")
    repo = CampaignTrueWalkForwardConfigRepository(conn)
    campaign_id = _campaign(conn)
    canonical = _config_json()

    first = repo.put_once(campaign_id, config_json=canonical, recorded_at_utc="first")
    repeated = repo.put_once(
        campaign_id, config_json=_numeric_spelling(canonical), recorded_at_utc="second"
    )

    assert repeated == first


@pytest.mark.parametrize(
    "supplied",
    [
        lambda canonical: json.dumps(
            {**json.loads(canonical), "n_windows": 3}, sort_keys=True, separators=(",", ":")
        ),
        lambda canonical: canonical.replace(",", ", ", 1),
        lambda canonical: json.dumps(
            dict(reversed(json.loads(canonical).items())), separators=(",", ":")
        ),
        lambda _canonical: '{"mode":"ANCHORED"',
        lambda _canonical: (
            '{"mode":"ANCHORED","mode":"ANCHORED","n_windows":2,"train_days":20,'
            '"validation_days":5,"step_days":5,"min_trades_per_forward_window":10,'
            '"min_profitable_fold_fraction":1,"max_fold_profit_share":1}'
        ),
    ],
    ids=("changed", "whitespace", "key-reorder", "malformed", "duplicate-key"),
)
def test_put_once_refuses_nonmatching_or_invalid_json(supplied) -> None:
    conn = db.connect(":memory:")
    repo = CampaignTrueWalkForwardConfigRepository(conn)
    campaign_id = _campaign(conn)
    canonical = _config_json()
    repo.put_once(campaign_id, config_json=canonical, recorded_at_utc="first")

    with pytest.raises(ValueError, match="differs"):
        repo.put_once(campaign_id, config_json=supplied(canonical), recorded_at_utc="second")
