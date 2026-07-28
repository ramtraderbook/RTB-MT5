"""Tests for `rtb.orchestrator.bootstrap` (PR1a of change
`system-a-driver-cli`) -- the config loader half only (design D5/D6):
`load_pipeline_configs()` and the closed `OOS_CRITERION_REGISTRY`.

Identity resolution, artifacts/usage composition, and outcome mapping
land in `bootstrap.py` in PR1b/PR2 of this same change and are covered
by their own future test additions to this file -- nothing here yet.
"""

from __future__ import annotations

import copy
from typing import Any

import pytest

from rtb.orchestrator.bootstrap import (
    OOS_CRITERION_REGISTRY,
    ConfigLoadError,
    load_pipeline_configs,
)
from rtb.orchestrator.models import (
    MonteCarloConfig,
    OptimizationConfig,
    PipelineConfigs,
    SensitivityConfig,
    SmokeConfig,
    WalkForwardConfig,
    default_oos_criterion,
)
from rtb.walkforward.errors import WalkForwardError

_VALID_CONFIG: dict[str, Any] = {
    "walk_forward": {},
    "sensitivity": {"perturbations": [{"name": "period", "step": 1.0}]},
    "monte_carlo": {},
    "optimization": {"axes": [{"name": "period", "step": 1.0}]},
    "smoke": {"window_days": 5},
}


def _valid_config() -> dict[str, Any]:
    """A fresh deep copy per test -- callers mutate freely without
    leaking state across tests."""
    return copy.deepcopy(_VALID_CONFIG)


class TestLoadPipelineConfigsHappyPath:
    def test_minimal_valid_config_builds_every_section(self) -> None:
        result = load_pipeline_configs(_valid_config())

        assert isinstance(result, PipelineConfigs)
        assert isinstance(result.walk_forward, WalkForwardConfig)
        assert isinstance(result.sensitivity, SensitivityConfig)
        assert isinstance(result.monte_carlo, MonteCarloConfig)
        assert isinstance(result.optimization, OptimizationConfig)
        assert isinstance(result.smoke, SmokeConfig)
        assert result.smoke.window_days == 5
        assert result.sensitivity.perturbations[0].name == "period"
        assert result.optimization.axes[0].name == "period"

    def test_list_fields_become_tuples(self) -> None:
        data = _valid_config()
        data["monte_carlo"]["methods"] = ["cost", "dropout"]

        result = load_pipeline_configs(data)

        assert result.monte_carlo.methods == ("cost", "dropout")
        assert isinstance(result.sensitivity.perturbations, tuple)
        assert isinstance(result.optimization.axes, tuple)


class TestLoadPipelineConfigsMissingRequiredSection:
    def test_missing_required_section_raises_config_load_error(self) -> None:
        data = _valid_config()
        del data["smoke"]

        with pytest.raises(ConfigLoadError, match="smoke"):
            load_pipeline_configs(data)


class TestLoadPipelineConfigsUnknownTopLevelKey:
    def test_unknown_top_level_key_raises_config_load_error(self) -> None:
        data = _valid_config()
        data["bogus_top_level_key"] = {}

        with pytest.raises(ConfigLoadError, match="bogus_top_level_key"):
            load_pipeline_configs(data)

    def test_config_not_a_json_object_raises_config_load_error(self) -> None:
        with pytest.raises(ConfigLoadError):
            load_pipeline_configs([])  # type: ignore[arg-type]


class TestLoadPipelineConfigsUnknownNestedKey:
    def test_unknown_key_inside_a_section_raises_config_load_error(self) -> None:
        data = _valid_config()
        data["walk_forward"]["bogus_field"] = 1

        with pytest.raises(ConfigLoadError, match="bogus_field"):
            load_pipeline_configs(data)

    def test_unknown_key_inside_a_nested_perturbation_item_raises_config_load_error(
        self,
    ) -> None:
        data = _valid_config()
        data["sensitivity"]["perturbations"][0]["bogus_item_key"] = 1

        with pytest.raises(ConfigLoadError, match="bogus_item_key"):
            load_pipeline_configs(data)

    def test_unknown_key_inside_a_nested_axis_item_raises_config_load_error(self) -> None:
        data = _valid_config()
        data["optimization"]["axes"][0]["bogus_axis_key"] = 1

        with pytest.raises(ConfigLoadError, match="bogus_axis_key"):
            load_pipeline_configs(data)


class TestLoadPipelineConfigsBadValueRejectedByPostInit:
    def test_bad_value_propagates_the_engines_own_typed_error_unchanged(self) -> None:
        data = _valid_config()
        data["walk_forward"]["n_folds"] = 0

        with pytest.raises(WalkForwardError):
            load_pipeline_configs(data)


class TestOosCriterionResolution:
    def test_default_oos_criterion_resolves_when_key_is_absent(self) -> None:
        result = load_pipeline_configs(_valid_config())

        assert result.oos_criterion is default_oos_criterion

    def test_explicit_default_name_resolves_the_same_callable(self) -> None:
        data = _valid_config()
        data["oos_criterion"] = "default"

        result = load_pipeline_configs(data)

        assert result.oos_criterion is default_oos_criterion

    def test_unknown_oos_criterion_name_raises_config_load_error(self) -> None:
        data = _valid_config()
        data["oos_criterion"] = "does_not_exist"

        with pytest.raises(ConfigLoadError, match="does_not_exist"):
            load_pipeline_configs(data)

    def test_non_string_oos_criterion_raises_config_load_error(self) -> None:
        data = _valid_config()
        data["oos_criterion"] = 123

        with pytest.raises(ConfigLoadError):
            load_pipeline_configs(data)


class TestOosCriterionRegistryIsClosed:
    def test_registry_contains_exactly_the_default_entry(self) -> None:
        assert dict(OOS_CRITERION_REGISTRY) == {"default": default_oos_criterion}
