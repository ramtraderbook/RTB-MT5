"""Tests for `rtb.walkforward.config` (change `campaign-walk-forward`,
PR1, task 2.1).

Mandatory RED tests: written before `rtb/walkforward/config.py`
existed. One rejection test per `__post_init__` branch, mirroring
`test_robustness_engine.py`'s `MonteCarloConfig` validation coverage
style.
"""

from __future__ import annotations

import pytest

from rtb.walkforward.config import (
    DEFAULT_MAX_FOLD_PROFIT_SHARE,
    DEFAULT_MIN_PROFITABLE_FOLD_FRACTION,
    MAX_N_FOLDS,
    WalkForwardConfig,
)
from rtb.walkforward.errors import WalkForwardError


class TestNFoldsBounds:
    def test_n_folds_below_two_rejected(self) -> None:
        with pytest.raises(WalkForwardError, match="n_folds"):
            WalkForwardConfig(n_folds=1)

    def test_n_folds_zero_rejected(self) -> None:
        with pytest.raises(WalkForwardError, match="n_folds"):
            WalkForwardConfig(n_folds=0)

    def test_n_folds_negative_rejected(self) -> None:
        with pytest.raises(WalkForwardError, match="n_folds"):
            WalkForwardConfig(n_folds=-1)

    def test_n_folds_above_ceiling_rejected(self) -> None:
        with pytest.raises(WalkForwardError, match="n_folds"):
            WalkForwardConfig(n_folds=MAX_N_FOLDS + 1)

    def test_n_folds_at_lower_bound_accepted(self) -> None:
        assert WalkForwardConfig(n_folds=2).n_folds == 2

    def test_n_folds_at_ceiling_accepted(self) -> None:
        assert WalkForwardConfig(n_folds=MAX_N_FOLDS).n_folds == MAX_N_FOLDS


class TestMinFoldDays:
    def test_min_fold_days_below_one_rejected(self) -> None:
        with pytest.raises(WalkForwardError, match="min_fold_days"):
            WalkForwardConfig(min_fold_days=0)

    def test_min_fold_days_negative_rejected(self) -> None:
        with pytest.raises(WalkForwardError, match="min_fold_days"):
            WalkForwardConfig(min_fold_days=-5)

    def test_min_fold_days_at_lower_bound_accepted(self) -> None:
        assert WalkForwardConfig(min_fold_days=1).min_fold_days == 1


class TestMinTradesPerFold:
    def test_min_trades_per_fold_below_one_rejected(self) -> None:
        with pytest.raises(WalkForwardError, match="min_trades_per_fold"):
            WalkForwardConfig(min_trades_per_fold=0)

    def test_min_trades_per_fold_negative_rejected(self) -> None:
        with pytest.raises(WalkForwardError, match="min_trades_per_fold"):
            WalkForwardConfig(min_trades_per_fold=-1)

    def test_min_trades_per_fold_at_lower_bound_accepted(self) -> None:
        assert WalkForwardConfig(min_trades_per_fold=1).min_trades_per_fold == 1


class TestMinProfitableFoldFraction:
    def test_zero_rejected(self) -> None:
        with pytest.raises(WalkForwardError, match="min_profitable_fold_fraction"):
            WalkForwardConfig(min_profitable_fold_fraction=0.0)

    def test_negative_rejected(self) -> None:
        with pytest.raises(WalkForwardError, match="min_profitable_fold_fraction"):
            WalkForwardConfig(min_profitable_fold_fraction=-0.1)

    def test_above_one_rejected(self) -> None:
        with pytest.raises(WalkForwardError, match="min_profitable_fold_fraction"):
            WalkForwardConfig(min_profitable_fold_fraction=1.1)

    def test_at_upper_bound_accepted(self) -> None:
        config = WalkForwardConfig(min_profitable_fold_fraction=1.0)
        assert config.min_profitable_fold_fraction == 1.0

    def test_just_above_zero_accepted(self) -> None:
        config = WalkForwardConfig(min_profitable_fold_fraction=0.01)
        assert config.min_profitable_fold_fraction == 0.01


class TestMaxFoldProfitShare:
    def test_zero_rejected(self) -> None:
        with pytest.raises(WalkForwardError, match="max_fold_profit_share"):
            WalkForwardConfig(max_fold_profit_share=0.0)

    def test_negative_rejected(self) -> None:
        with pytest.raises(WalkForwardError, match="max_fold_profit_share"):
            WalkForwardConfig(max_fold_profit_share=-0.5)

    def test_above_one_rejected(self) -> None:
        with pytest.raises(WalkForwardError, match="max_fold_profit_share"):
            WalkForwardConfig(max_fold_profit_share=1.5)

    def test_at_upper_bound_accepted(self) -> None:
        assert WalkForwardConfig(max_fold_profit_share=1.0).max_fold_profit_share == 1.0


class TestDefaults:
    def test_default_construction_matches_design_defaults(self) -> None:
        config = WalkForwardConfig()
        assert config.n_folds == 5
        assert config.min_fold_days == 30
        assert config.min_trades_per_fold == 10
        assert config.min_profitable_fold_fraction == 0.6
        assert config.max_fold_profit_share == 0.65

    def test_field_defaults_come_from_the_single_source_of_truth_constants(self) -> None:
        """Fix 2 (single source of truth): the field defaults are the
        SAME named module constants the gate's
        `default_walk_forward_criterion()` consumes -- never independently
        duplicated bare literals."""
        assert DEFAULT_MIN_PROFITABLE_FOLD_FRACTION == 0.6
        assert DEFAULT_MAX_FOLD_PROFIT_SHARE == 0.65
        config = WalkForwardConfig()
        assert config.min_profitable_fold_fraction == DEFAULT_MIN_PROFITABLE_FOLD_FRACTION
        assert config.max_fold_profit_share == DEFAULT_MAX_FOLD_PROFIT_SHARE

    def test_no_seed_field_exists(self) -> None:
        """Design decision "Determinism" -- no randomness anywhere in
        walk-forward, so there is deliberately no `seed` field."""
        assert not hasattr(WalkForwardConfig(), "seed")

    def test_config_is_frozen(self) -> None:
        config = WalkForwardConfig()
        with pytest.raises(Exception):  # noqa: B017 -- FrozenInstanceError, dataclass-generic
            config.n_folds = 10  # type: ignore[misc]
