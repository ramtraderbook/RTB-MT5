"""Tests for `rtb.walkforward.config` (change `campaign-walk-forward`,
PR1, task 2.1).

Mandatory RED tests: written before `rtb/walkforward/config.py`
existed. One rejection test per `__post_init__` branch, mirroring
`test_robustness_engine.py`'s `MonteCarloConfig` validation coverage
style.
"""

from __future__ import annotations

import json

import pytest

from rtb.walkforward.config import (
    DEFAULT_MAX_FOLD_PROFIT_SHARE,
    DEFAULT_MIN_PROFITABLE_FOLD_FRACTION,
    MAX_N_FOLDS,
    ProfessionalWalkForwardConfig,
    WalkForwardConfig,
    WalkForwardMode,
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
    def test_complete_professional_config_json_requires_canonical_bytes(self) -> None:
        config = ProfessionalWalkForwardConfig(WalkForwardMode.ANCHORED, 2, 20, 5, 5)
        noncanonical = json.dumps(json.loads(config.canonical_json()))

        assert noncanonical != config.canonical_json()
        assert not config.matches_persisted_json(noncanonical)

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


class TestNonFiniteAndTypeHardening:
    """Change `walkforward-config-nan-hardening`, completing Judgment Day
    Phase-9 audit item CF4 -- which applied this exact discipline to
    `SensitivityConfig` and `OptimizationConfig` and left this sibling
    out.

    The mechanism decides which fields were already safe, so it is worth
    stating: EVERY comparison against NaN is False. The `not (a <= x <=
    b)` form used by the range checks therefore REJECTS a NaN, while a
    bare `x < k` ACCEPTS one. `n_folds` and the two fractions used the
    first form and were safe; `min_fold_days` and `min_trades_per_fold`
    used the second and were not. Not a difference in care -- a
    difference in comparison shape.
    """

    @pytest.mark.parametrize(
        "field", ["n_folds", "min_fold_days", "min_trades_per_fold"]
    )
    @pytest.mark.parametrize(
        "value",
        [
            float("nan"),
            float("inf"),
            float("-inf"),
            2.5,     # a float with a fractional part
            True,    # bool is an int subclass, and True == 1
            "5",
        ],
        ids=["nan", "inf", "-inf", "fractional", "bool", "str"],
    )
    def test_integer_fields_reject_non_whole_values(
        self, field: str, value: object
    ) -> None:
        with pytest.raises(WalkForwardError, match=f"WalkForwardConfig.{field}"):
            WalkForwardConfig(**{field: value})

    def test_n_folds_alone_refuses_a_whole_float(self) -> None:
        """`n_folds` is the one integer field that reaches
        `range(config.n_folds)`, so a float there was ALWAYS a
        `TypeError` downstream and no working campaign can have been
        pinned with one. Strict `int` strands nobody."""
        with pytest.raises(WalkForwardError, match="must be an int"):
            WalkForwardConfig(n_folds=5.0)

    @pytest.mark.parametrize("field", ["min_fold_days", "min_trades_per_fold"])
    def test_comparison_only_fields_still_accept_a_whole_float(self, field: str) -> None:
        """The compatibility half, raised by a blind judge and worth more
        than the tidiness it costs.

        These two fields are only ever COMPARED, so a config carrying
        `"min_fold_days": 30.0` drove campaigns correctly before this
        change -- and was pinned VERBATIM into the write-once
        `campaign_robustness_configs` row, which `docs/NON-GOALS.md`
        entry 6 makes non-amendable. Tightening to int-only would have
        left no constructible config able to reproduce that JSON, so the
        resume drive would be refused and the campaign stranded for
        good: the exact wedge class `orchestrator-walkforward-preflight`
        exists to prevent, reintroduced by the fix meant to harden this
        module.

        Accepting a whole float weakens nothing -- `.is_integer()` is
        False for NaN and both infinities, so the fail-open class stays
        closed."""
        WalkForwardConfig(**{field: 30.0})

    @pytest.mark.parametrize(
        "field", ["min_profitable_fold_fraction", "max_fold_profit_share"]
    )
    @pytest.mark.parametrize(
        "value", [float("nan"), True, "0.5"], ids=["nan", "bool", "str"]
    )
    def test_fraction_fields_reject_non_numeric_and_bool(
        self, field: str, value: object
    ) -> None:
        with pytest.raises(WalkForwardError, match=f"WalkForwardConfig.{field}"):
            WalkForwardConfig(**{field: value})

    def test_a_nan_min_fold_days_no_longer_reaches_fold_generation(self) -> None:
        """The consequence this closes, pinned rather than described.

        Before the type check, `min_fold_days=nan` constructed cleanly
        (`nan < 1` is False) and `generate_fold_windows()` then emitted
        INVERTED windows -- `from_date > to_date` -- instead of the
        documented `FoldWindowError`, dispatching them to real
        `run_backtest()` calls. The config can no longer be built, so
        the module docstring's promise (an invalid config "can never
        reach `generate_fold_windows()`") now holds.
        """
        with pytest.raises(WalkForwardError):
            WalkForwardConfig(n_folds=5, min_fold_days=float("nan"))

    def test_a_nan_min_trades_per_fold_can_no_longer_vacate_the_evidence_floor(
        self,
    ) -> None:
        """The other consequence: `0 < nan` is False, so a NaN threshold
        made the per-fold evidence floor accept every fold -- fail-open,
        and silent."""
        with pytest.raises(WalkForwardError):
            WalkForwardConfig(min_trades_per_fold=float("nan"))

    @pytest.mark.parametrize(
        "kwargs",
        [
            {},
            {"n_folds": 2},
            {"n_folds": MAX_N_FOLDS},
            {"min_fold_days": 1},
            {"min_trades_per_fold": 1},
            {"min_fold_days": 365},
            # An INT is legitimate for a fraction field: 1 means "every
            # fold must be profitable". Rejecting it would be an outage,
            # not caution.
            {"min_profitable_fold_fraction": 1},
            {"max_fold_profit_share": 1.0},
        ],
    )
    def test_healthy_configs_are_still_accepted(self, kwargs: dict) -> None:
        """The other half of a guard's contract. A refusal that fires on
        valid input is an outage; these are the boundary values a real
        caller uses."""
        WalkForwardConfig(**kwargs)
