from datetime import date, timedelta

import pytest

from rtb.walkforward.folds import generate_fold_windows
from rtb.walkforward.policy import CLASSIC_WF_POLICY_VERSION, resolve_classic_walk_forward


@pytest.mark.parametrize("timeframe,expected", [
    ("M1", 6), ("M5", 6), ("M15", 6), ("M30", 5), ("H1", 5),
    ("H2", 3), ("H3", 3), ("H4", 3), ("H6", 3), ("H8", 3),
    ("H12", 3), ("D1", 3), ("W1", 3), ("MN1", 3),
])
def test_timeframes_and_buildable_windows(timeframe, expected):
    config = resolve_classic_walk_forward(timeframe, "2022-01-01", "2025-10-31")
    assert CLASSIC_WF_POLICY_VERSION == "classic-wf-policy-v1"
    assert config.n_folds == expected
    assert config.min_fold_days == 230
    assert config.min_trades_per_fold == 10
    assert config.min_profitable_fold_fraction == 0.66
    assert config.max_fold_profit_share == {3: 0.60, 5: 0.45, 6: 0.40}[expected]
    assert len(generate_fold_windows("2022-01-01", "2025-10-31", config)) == expected


@pytest.mark.parametrize("days,folds,share", [
    (460, 2, 0.65), (689, 2, 0.65), (690, 3, 0.60),
    (920, 4, 0.50), (1150, 5, 0.45), (1380, 6, 0.40),
])
def test_range_boundaries(days, folds, share):
    end = (date(2020, 1, 1) + timedelta(days=days)).isoformat()
    config = resolve_classic_walk_forward("M15", "2020-01-01", end)
    assert (config.n_folds, config.max_fold_profit_share) == (folds, share)
    assert len(generate_fold_windows("2020-01-01", end, config)) == folds


def test_refuses_short_range_and_unknown_timeframe():
    with pytest.raises(ValueError, match="too short"):
        resolve_classic_walk_forward("M15", "2020-01-01", "2021-04-04")
    with pytest.raises(ValueError, match="timeframe"):
        resolve_classic_walk_forward("H5", "2022-01-01", "2025-10-31")


def test_refuses_invalid_dates():
    with pytest.raises(ValueError, match="date|UTC"):
        resolve_classic_walk_forward("M15", "bad", "2025-10-31")
