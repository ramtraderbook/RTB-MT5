"""Tests for pipeline-profile campaign-pin compatibility."""

from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, replace

import pytest

from rtb.api.models import RobustnessConfigRequest
from rtb.fidelity import ExecutionFidelityPolicy
from rtb.pipeline_config import load_profile, load_profile_document, profile_matches
from rtb.serialization import canonical_json_matches
from rtb.storage.campaigns import CampaignRobustnessConfigRecord


def test_profile_matches_api_pin_when_equivalent_float_values_use_integer_json(
    tmp_path,
) -> None:
    """The production API preserves integral float inputs as JSON integers."""
    payload = {
        "walk_forward": {"n_folds": 4, "min_fold_days": 30},
        "sensitivity": {
            "perturbations": [{"name": "fast_period", "step": 2}],
            "min_robust_point_fraction": 1,
        },
        "monte_carlo": {
            "n_simulations": 500,
            "per_trade_cost": 0,
            "slippage_max": 0,
            "ruin_threshold_pct": 50,
            "starting_balance": 10000,
        },
        "optimization": {
            "axes": [{"name": "fast_period", "step": 2}],
            "promotion_shortlist_k": 2,
        },
        "true_walk_forward": {
            "mode": "ROLLING",
            "n_windows": 2,
            "train_days": 120,
            "validation_days": 30,
            "step_days": 30,
        },
    }
    persisted = RobustnessConfigRequest(**payload).to_canonical_json()
    record = CampaignRobustnessConfigRecord(
        id=1,
        campaign_id=1,
        walk_forward_json=persisted.walk_forward_json,
        sensitivity_json=persisted.sensitivity_json,
        monte_carlo_json=persisted.monte_carlo_json,
        optimization_json=persisted.optimization_json,
        recorded_at_utc="2026-09-05T00:00:00Z",
        real_tick_admission_policy="legacy-unspecified",
    )
    profile_path = tmp_path / "profile.json"
    profile_path.write_text(
        json.dumps(
            {
                **payload,
                "sensitivity": {
                    **payload["sensitivity"],
                    "min_robust_point_fraction": 1.0,
                },
                "monte_carlo": {
                    **payload["monte_carlo"],
                    "per_trade_cost": 0.0,
                    "slippage_max": 0.0,
                    "ruin_threshold_pct": 50.0,
                    "starting_balance": 10000.0,
                },
                "smoke": {"window_days": 1},
            }
        ),
        encoding="utf-8",
    )

    profile = load_profile(profile_path)
    assert profile_matches(profile, record)

    changed_monte_carlo = json.loads(record.monte_carlo_json)
    changed_monte_carlo["starting_balance"] = 10001
    assert not profile_matches(
        profile,
        replace(
            record,
            monte_carlo_json=json.dumps(changed_monte_carlo, sort_keys=True, separators=(",", ":")),
        ),
    )
    assert not profile_matches(
        profile, replace(record, monte_carlo_json='{"starting_balance":NaN}')
    )


def test_omitted_execution_fidelity_resolves_to_the_canonical_funnel(tmp_path) -> None:
    profile_path = tmp_path / "profile.json"
    profile_path.write_text(
        json.dumps(
            {
                "walk_forward": {},
                "sensitivity": {"perturbations": [{"name": "period", "step": 1.0}]},
                "monte_carlo": {},
                "optimization": {
                    "axes": [{"name": "period", "step": 1.0}],
                    "promotion_shortlist_k": 2,
                },
                "smoke": {"window_days": 1},
            }
        ),
        encoding="utf-8",
    )

    assert load_profile(profile_path).execution_fidelity == ExecutionFidelityPolicy()


def test_profile_document_binds_the_validated_profile_to_the_same_bytes(tmp_path) -> None:
    profile_path = tmp_path / "profile.json"
    payload = {
        "walk_forward": {},
        "sensitivity": {"perturbations": [{"name": "period", "step": 1.0}]},
        "monte_carlo": {},
        "optimization": {
            "axes": [{"name": "period", "step": 1.0}],
            "promotion_shortlist_k": 2,
        },
        "smoke": {"window_days": 1},
    }
    profile_path.write_text(json.dumps(payload), encoding="utf-8")

    loaded = load_profile_document(profile_path)

    assert loaded.profile == load_profile(profile_path)
    assert loaded.sha256 == hashlib.sha256(profile_path.read_bytes()).hexdigest()


def test_canonical_json_matches_requires_canonical_shape_except_numeric_type() -> None:
    assert canonical_json_matches(
        '{"enabled":true,"values":[0,1,1.0]}',
        '{"enabled":true,"values":[0.0,1.0,1]}',
    )
    assert not canonical_json_matches('{"enabled":true}', '{"enabled": true}')
    assert not canonical_json_matches(
        '{"enabled":true,"values":[1]}', '{"values":[1],"enabled":true}'
    )
    assert not canonical_json_matches('{"value":1}', '{"value":true}')
    assert not canonical_json_matches('{"values":[1,2]}', '{"values":[2,1]}')
    assert not canonical_json_matches('{"value":1}', '{"value":1.0000000000000001}')
    assert not canonical_json_matches('{"value":1}', '{"value":1e0}')
    assert not canonical_json_matches('{"value":1}', '{"value":NaN}')
    assert not canonical_json_matches('{"value":1}', '{"value":1,"value":1}')


@pytest.mark.parametrize("budget", [1, 500, 1000])
def test_automatic_profile_api_and_loader_bind_exact_raw_bytes(tmp_path, budget):
    from rtb.optimization.config import OptimizationAxis
    from rtb.optimization.grid import generate_optimization_grid
    from rtb.optimization.profile_config import AutomaticProfileConfig, EligibleParameter
    from rtb.serialization import canonical_config_json

    config = AutomaticProfileConfig(
        axes=tuple(OptimizationAxis(f"p{i}", 1.0, 2) for i in range(7)),
        eligible_parameters=tuple(EligibleParameter(f"p{i}", "int", 2, 0, 4)
                                  for i in range(7)),
        strategy_id="approved-strategy", strategy_revision="revision-1", max_grid_points=budget,
        promotion_shortlist_k=2,
    )
    payload = {"walk_forward": {}, "sensitivity": {"perturbations": [{"name": "p0", "step": 1}]},
               "monte_carlo": {}, "optimization": asdict(config),
               "true_walk_forward": {"mode": "ROLLING", "n_windows": 2, "train_days": 120,
                                     "validation_days": 30, "step_days": 30}}
    request = RobustnessConfigRequest(**payload)
    assert request.optimization.to_config() == config
    assert request.to_canonical_json().optimization_json == canonical_config_json(config)
    raw = json.dumps(payload | {"smoke": {"window_days": 1}}, indent=3).encode()
    target = tmp_path / "profile.json"
    target.write_bytes(raw)
    loaded = load_profile_document(target)
    assert loaded.profile.optimization == config
    assert loaded.sha256 == hashlib.sha256(raw).hexdigest()
    assert len(generate_optimization_grid(dict.fromkeys((f"p{i}" for i in range(7)), 2),
                                         loaded.profile.optimization)) == budget


@pytest.mark.parametrize("change", [
    {"mode": None}, {"mode": "unknown"}, {"mode": "percent-v1"},
    {"max_grid_points": None}, {"max_grid_points": True}, {"max_grid_points": 1001},
    {"eligible_parameters": []}, {"strategy_revision": ""},
])
def test_automatic_profile_api_and_loader_refuse_malformed_controls(tmp_path, change):
    from pydantic import ValidationError

    from rtb.optimization.errors import OptimizationError

    optimization = {
        "mode": "automatic-profile-v1", "axes": [{"name": "p", "step": 1}],
        "max_grid_points": 500, "strategy_id": "strategy", "strategy_revision": "r1",
        "promotion_shortlist_k": 2,
        "eligible_parameters": [{"name": "p", "numeric_type": "int", "baseline": 2,
                                 "min_value": 0, "max_value": 4}],
    } | change
    payload = {"walk_forward": {}, "sensitivity": {"perturbations": [{"name": "p0", "step": 1}]},
               "monte_carlo": {}, "optimization": optimization,
               "true_walk_forward": {"mode": "ROLLING", "n_windows": 2, "train_days": 120,
                                     "validation_days": 30, "step_days": 30}}
    with pytest.raises((ValidationError, OptimizationError)):
        RobustnessConfigRequest(**payload).to_canonical_json()
    target = tmp_path / "refused.json"
    target.write_text(json.dumps(payload | {"smoke": {"window_days": 1}}), encoding="utf-8")
    with pytest.raises((ValueError, OptimizationError)):
        load_profile(target)


def percentage_payload():
    from rtb.optimization.profile_config import (
        AutomaticProfileConfig,
        EligibleParameter,
        PercentAxis,
    )
    from rtb.sensitivity.profile_config import PercentageOatConfig

    eligible = (EligibleParameter("period", "int", 10, 0, 100, "bars"),)
    axes = (PercentAxis("period"),)
    return {
        "walk_forward": {}, "monte_carlo": {},
        "optimization": asdict(AutomaticProfileConfig(
            axes, eligible, "strategy", "r1", 500, promotion_shortlist_k=2,
        )),
        "sensitivity": asdict(PercentageOatConfig(axes, eligible, "strategy", "r1")),
        "true_walk_forward": {"mode": "ROLLING", "n_windows": 2, "train_days": 120,
                              "validation_days": 30, "step_days": 30},
    }


def test_percentage_joint_oat_api_and_both_loaders_preserve_pinned_bytes(tmp_path):
    from rtb.orchestrator.bootstrap import load_pipeline_configs
    from rtb.serialization import canonical_config_json

    payload = percentage_payload()
    api = RobustnessConfigRequest(**payload)
    pinned = api.to_canonical_json()
    raw = json.dumps(payload | {"smoke": {"window_days": 1}}, indent=3).encode()
    target = tmp_path / "percentage-profile.json"
    target.write_bytes(raw)
    loaded = load_profile_document(target)
    direct = load_pipeline_configs(json.loads(raw))
    for name in ("optimization", "sensitivity"):
        expected = getattr(pinned, name + "_json")
        assert canonical_config_json(getattr(loaded.profile, name)) == expected
        assert canonical_config_json(getattr(direct, name)) == expected
        assert canonical_config_json(getattr(api, name).to_config()) == expected
    assert loaded.sha256 == hashlib.sha256(raw).hexdigest()
    assert json.loads(pinned.sensitivity_json)["max_neighbor_profit_degradation"] == 0.5


@pytest.mark.parametrize("section", ["optimization", "sensitivity"])
@pytest.mark.parametrize("change", [
    {"mode": "percent-v2"}, {"percent": True}, {"percent": None},
    {"requested_levels": 4}, {"requested_levels": None},
])
def test_percentage_api_and_loaders_refuse_malformed_axis_controls(tmp_path, section, change):
    from pydantic import ValidationError

    from rtb.optimization.errors import OptimizationError
    from rtb.orchestrator.bootstrap import load_pipeline_configs
    from rtb.sensitivity.errors import SensitivityError

    payload = percentage_payload()
    key = "axes" if section == "optimization" else "perturbations"
    payload[section][key][0].update(change)
    with pytest.raises((ValidationError, OptimizationError, SensitivityError)):
        RobustnessConfigRequest(**payload).to_canonical_json()
    raw = payload | {"smoke": {"window_days": 1}}
    target = tmp_path / "invalid-percentage-profile.json"
    target.write_text(json.dumps(raw), encoding="utf-8")
    for load in (lambda: load_profile_document(target), lambda: load_pipeline_configs(raw)):
        with pytest.raises((ValueError, OptimizationError, SensitivityError)):
            load()


def test_legacy_sensitivity_canonical_bytes_and_hash_remain_unchanged():
    from rtb.sensitivity.config import ParameterPerturbation, SensitivityConfig
    from rtb.sensitivity.profile_config import parse_sensitivity_config
    from rtb.serialization import canonical_config_json

    legacy = SensitivityConfig((ParameterPerturbation("period", 1),))
    expected = ('{"max_grid_points":50,"max_neighbor_profit_degradation":0.5,'
                '"min_robust_point_fraction":0.7,"min_trades_per_point":10,'
                '"perturbations":[{"max_value":null,"min_value":null,"n_steps":2,'
                '"name":"period","step":1}]}')
    assert canonical_config_json(legacy) == expected
    percentage = percentage_payload()["sensitivity"]
    percentage_expected = json.dumps(percentage, sort_keys=True, separators=(",", ":"))
    for config, frozen in ((legacy, expected),
                           (parse_sensitivity_config(percentage), percentage_expected)):
        actual = canonical_config_json(config)
        assert actual == frozen
        assert hashlib.sha256(actual.encode()).digest() == hashlib.sha256(frozen.encode()).digest()


@pytest.mark.parametrize("percentage", [False, True])
def test_distribution_policy_api_and_loaders_share_pinned_bytes(tmp_path, percentage):
    from rtb.orchestrator.bootstrap import load_pipeline_configs
    from rtb.serialization import canonical_config_json

    payload = percentage_payload()
    if not percentage:
        payload["sensitivity"] = {"mode": "distribution-oat-v1",
                                  "perturbations": [{"name": "period", "step": 1}]}
    else:
        payload["sensitivity"]["perturbations"][0]["percent"] = 10
    payload["sensitivity"]["criterion"] = {"version": "distribution-v1"}
    api = RobustnessConfigRequest(**payload)
    target = tmp_path / "profile.json"
    target.write_text(json.dumps(payload | {"smoke": {"window_days": 1}}), encoding="utf-8")
    pinned = api.to_canonical_json().sensitivity_json
    assert canonical_config_json(load_profile(target).sensitivity) == pinned
    direct = load_pipeline_configs(json.loads(target.read_text()))
    assert canonical_config_json(direct.sensitivity) == pinned
    assert json.loads(pinned)["criterion"]["min_profitable_neighbor_fraction"] == 0.8


@pytest.mark.parametrize("criterion", [None, {}, {"version": "unknown"},
    {"version": "distribution-v1", "extra": 1},
    {"version": "distribution-v1", "min_median_retention": 0},
    {"version": "distribution-v1", "min_profitable_neighbor_fraction": True}])
def test_distribution_declaration_is_fail_closed(criterion):
    from rtb.sensitivity.errors import SensitivityError
    from rtb.sensitivity.profile_config import parse_sensitivity_config

    payload = percentage_payload()
    payload["sensitivity"]["criterion"] = criterion
    with pytest.raises((ValueError, SensitivityError)):
        RobustnessConfigRequest(**payload)
    with pytest.raises((ValueError, SensitivityError)):
        parse_sensitivity_config(payload["sensitivity"])


# --- In-sample checkpoint knob (task `in-sample-checkpoint`, SC1) --------


def _in_sample_checkpoint_payload(**overrides):
    return {
        "walk_forward": {},
        "sensitivity": {"perturbations": [{"name": "period", "step": 1}]},
        "monte_carlo": {},
        "optimization": {
            "axes": [{"name": "period", "step": 1}],
            "promotion_shortlist_k": 2,
        },
        "smoke": {"window_days": 1},
    } | overrides


def _load_in_sample_checkpoint_profile(tmp_path, **overrides):
    target = tmp_path / "in-sample-checkpoint-profile.json"
    target.write_text(
        json.dumps(_in_sample_checkpoint_payload(**overrides)), encoding="utf-8"
    )
    return load_profile_document(target)


def test_in_sample_checkpoint_defaults_false_when_the_profile_omits_it(tmp_path) -> None:
    """Omission is the whole compatibility story: an existing profile keeps driving."""
    loaded = _load_in_sample_checkpoint_profile(tmp_path)

    assert loaded.profile.stop_after_in_sample is False
    assert loaded.profile.to_pipeline_configs().stop_after_in_sample is False


def test_in_sample_checkpoint_true_reaches_the_existing_composition_seam(tmp_path) -> None:
    """`PipelineProfile -> to_pipeline_configs()` is the ONLY seam the CLI, the
    staged service and the service composition share; the knob must cross it."""
    loaded = _load_in_sample_checkpoint_profile(tmp_path, stop_after_in_sample=True)

    configs = loaded.profile.to_pipeline_configs()
    assert loaded.profile.stop_after_in_sample is True
    assert configs.stop_after_in_sample is True
    # Nothing else in the adapted configs may move with it.
    assert configs.optimization == loaded.profile.optimization
    assert configs.smoke.window_days == 1


@pytest.mark.parametrize(
    "value", [None, 0, 1, "true", "false", 1.0, 0.0, {}, [], ["true"]]
)
def test_in_sample_checkpoint_refuses_any_non_bool_profile_value(tmp_path, value) -> None:
    target = tmp_path / "in-sample-checkpoint-invalid.json"
    target.write_text(
        json.dumps(_in_sample_checkpoint_payload(stop_after_in_sample=value)),
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match="stop_after_in_sample must be a bool"):
        load_profile_document(target)


@pytest.mark.parametrize("value", [None, 0, 1, "true", 1.0, {}, [], object()])
def test_in_sample_checkpoint_refuses_any_non_bool_programmatic_value(tmp_path, value) -> None:
    """A programmatic caller cannot bypass the closed loader's own validation."""
    from rtb.orchestrator.errors import OrchestratorError

    configs = _load_in_sample_checkpoint_profile(tmp_path).profile.to_pipeline_configs()

    with pytest.raises(OrchestratorError, match="stop_after_in_sample must be a bool"):
        replace(configs, stop_after_in_sample=value)
