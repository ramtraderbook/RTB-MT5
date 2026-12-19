from datetime import date, timedelta
from types import SimpleNamespace

import pytest

from rtb.campaign.walk_forward_gate import walk_forward_criterion_from_config
from rtb.walkforward import policy
from rtb.walkforward.folds import generate_fold_windows
from rtb.walkforward.policy import CLASSIC_WF_POLICY_VERSION, resolve_classic_walk_forward
from rtb.walkforward.windows import build_forward_windows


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
    assert config.min_profitable_fold_fraction == 0.60
    assert config.max_fold_profit_share == {3: 0.60, 5: 0.50, 6: 0.50}[expected]
    assert len(generate_fold_windows("2022-01-01", "2025-10-31", config)) == expected


@pytest.mark.parametrize("days,folds,share", [
    (460, 2, 0.65), (689, 2, 0.65), (690, 3, 0.60),
    (920, 4, 0.50), (1150, 5, 0.50), (1380, 6, 0.50),
])
def test_range_boundaries(days, folds, share):
    end = (date(2020, 1, 1) + timedelta(days=days)).isoformat()
    config = resolve_classic_walk_forward("M15", "2020-01-01", end)
    assert (config.n_folds, config.max_fold_profit_share, config.min_profitable_fold_fraction) == (
        folds, share, 0.60
    )
    assert len(generate_fold_windows("2020-01-01", end, config)) == folds


_DAYS_FOR_FOLDS = {2: 460, 3: 690, 4: 920, 5: 1150, 6: 1380}
_PREVIOUS_MAX_SHARES = {2: 0.65, 3: 0.60, 4: 0.50, 5: 0.45, 6: 0.40}


@pytest.mark.parametrize("folds", [2, 3, 4, 5, 6])
def test_even_profitable_split_passes_recommended_share_cap(folds):
    end = (date(2020, 1, 1) + timedelta(days=_DAYS_FOR_FOLDS[folds])).isoformat()
    config = resolve_classic_walk_forward("M15", "2020-01-01", end)
    assert config.n_folds == folds
    even_share = 1 / folds
    assert even_share <= config.max_fold_profit_share
    result = SimpleNamespace(
        profitable_fold_fraction=1.0,
        total_net_profit=100.0,
        max_fold_profit_share=even_share,
    )
    assert walk_forward_criterion_from_config(config)(result) is True


@pytest.mark.parametrize("folds", [2, 3, 4, 5, 6])
def test_recommended_share_never_stricter_than_previous_table(folds):
    end = (date(2020, 1, 1) + timedelta(days=_DAYS_FOR_FOLDS[folds])).isoformat()
    config = resolve_classic_walk_forward("M15", "2020-01-01", end)
    assert config.n_folds == folds
    assert config.max_fold_profit_share >= _PREVIOUS_MAX_SHARES[folds]
    assert config.max_fold_profit_share <= 0.65


def test_refuses_short_range_and_unknown_timeframe():
    with pytest.raises(ValueError, match="too short"):
        resolve_classic_walk_forward("M15", "2020-01-01", "2021-04-04")
    with pytest.raises(ValueError, match="timeframe"):
        resolve_classic_walk_forward("H5", "2022-01-01", "2025-10-31")


@pytest.mark.parametrize("timeframe", ["M15", "M30", "H1"])
def test_true_policy_four_windows_confined(timeframe):
    config = policy.resolve_true_walk_forward_policy(timeframe, "2022-01-01", "2025-10-31")
    assert config is not None
    assert (config.mode, config.train_days, config.validation_days, config.step_days) == (
        "ANCHORED", 545, 182, 182
    )
    assert (config.n_windows, config.min_profitable_fold_fraction,
            config.max_fold_profit_share, config.min_trades_per_forward_window,
            config.funnel_stage) == (4, 0.75, 0.50, 10, True)
    windows = build_forward_windows("2022-01-01", "2025-10-31", config)
    assert len(windows) == 4
    assert windows[-1].validation_to == "2025-06-26"


@pytest.mark.parametrize("days,enabled", [(729, False), (1272, False), (1273, True)])
def test_true_policy_geometry(days, enabled):
    end = (date(2020, 1, 1) + timedelta(days=days)).isoformat()
    config = policy.resolve_true_walk_forward_policy("M15", "2020-01-01", end)
    assert (config is not None) is enabled
    if config is not None:
        assert (config.n_windows, config.train_days, config.min_profitable_fold_fraction,
                config.max_fold_profit_share) == (4, 545, 0.75, 0.50)


def test_true_policy_disabled():
    assert policy.resolve_true_walk_forward_policy("M15", "2020-01-01", "2021-12-28") is None
    for timeframe in ("M1", "M5", "H2", "H4", "D1"):
        assert (
            policy.resolve_true_walk_forward_policy(timeframe, "2022-01-01", "2025-10-31") is None
        )


@pytest.mark.parametrize("timeframe,end", [("M5", "2025-10-31"), ("M15", "2025-01-01")])
def test_campaign_creation_rejects_unsupported_funnel_pin(timeframe, end, monkeypatch):
    from rtb.campaign_creation import CampaignCreationError, create_profile_bound_campaign

    monkeypatch.setattr("rtb.campaign_creation.require_declared_risk_policy", lambda *a, **k: None)
    monkeypatch.setattr("rtb.campaign_creation.require_declared_sensitivity_criterion",
                        lambda *a, **k: None)
    config = policy.resolve_true_walk_forward_policy("M15", "2022-01-01", "2025-10-31")
    config_adapter = SimpleNamespace(to_config=lambda: config)
    robustness = SimpleNamespace(monte_carlo=config_adapter, sensitivity=config_adapter,
                                 true_walk_forward=config_adapter)
    request = SimpleNamespace(spec={}, symbol="EURUSD", timeframe=timeframe,
                              robustness_config=robustness, train_start_utc="2022-01-01",
                              oos_start_utc=end)
    with pytest.raises(CampaignCreationError, match="requires M15|exceeds in-sample"):
        create_profile_bound_campaign(None, request)


def test_refuses_invalid_dates():
    with pytest.raises(ValueError, match="date|UTC"):
        resolve_classic_walk_forward("M15", "bad", "2025-10-31")
