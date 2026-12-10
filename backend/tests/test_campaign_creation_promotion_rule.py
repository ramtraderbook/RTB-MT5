"""The HTTP automatic-profile declaration preserves explicit promotion authority."""

import json
from dataclasses import asdict
from pathlib import Path

import pytest
from pydantic import ValidationError

from rtb.api.models import AutomaticProfileConfigRequest, RobustnessConfigRequest
from rtb.optimization.errors import OptimizationError
from rtb.pipeline_config import load_profile, profile_matches
from rtb.serialization import canonical_config_json, canonical_json_matches
from rtb.storage.campaigns import CampaignRobustnessConfigRecord
from tests.test_optimization_profile_plan import configuration


def test_terminal_preparation_snippets_match_and_preserve_legacy(tmp_path):
    root = Path(__file__).resolve().parents[2] / "config" / "templates"
    campaign = json.loads((root / "campaign-zone-median-v2.json").read_text(encoding="utf-8"))
    drive = json.loads((root / "pipeline-zone-median-v2.json").read_text(encoding="utf-8"))
    campaign_controls = campaign["campaign"]["robustness_config"]["optimization"]
    drive_controls = drive["optimization"]
    assert campaign_controls == drive_controls == {
        "promotion_rule": "zone-median-v2", "promotion_plateau_radius": "0.5"
    }
    _, config = configuration()
    base = asdict(config) | {"promotion_shortlist_k": 2}
    payload = {
        "walk_forward": {},
        "sensitivity": {"perturbations": [{"name": "p00", "step": 1}]},
        "monte_carlo": {},
        "optimization": base,
        "true_walk_forward": {"mode": "ROLLING", "n_windows": 2, "train_days": 120,
                              "validation_days": 30, "step_days": 30},
    }
    def matches(pin_controls, profile_controls):
        pin = RobustnessConfigRequest(
            **(payload | {"optimization": base | pin_controls})
        ).to_canonical_json()
        record = CampaignRobustnessConfigRecord(
            id=1, campaign_id=1, walk_forward_json=pin.walk_forward_json,
            sensitivity_json=pin.sensitivity_json, monte_carlo_json=pin.monte_carlo_json,
            optimization_json=pin.optimization_json, recorded_at_utc="2026-01-01T00:00:00Z",
            real_tick_admission_policy="legacy-unspecified",
        )
        path = tmp_path / "profile.json"
        path.write_text(json.dumps(payload | {"optimization": base | profile_controls,
                                             "smoke": {"window_days": 1}}), encoding="utf-8")
        return profile_matches(load_profile(path), record), pin.optimization_json

    assert matches(campaign_controls, drive_controls)[0]
    assert not matches(campaign_controls, {})[0]
    assert not matches({}, drive_controls)[0]
    matched, legacy = matches({}, {})
    assert matched
    assert legacy == canonical_config_json(
        AutomaticProfileConfigRequest.model_validate(base).to_config()
    )


def test_automatic_profile_v2_request_freezes_and_matches_drive():
    _, config = configuration()
    raw = asdict(config)
    raw.update(promotion_rule="zone-median-v2", promotion_plateau_radius="0.5")
    request = AutomaticProfileConfigRequest.model_validate(raw)
    persisted = canonical_config_json(request.to_config())
    assert json.loads(persisted)["promotion_rule"] == "zone-median-v2"
    assert canonical_json_matches(canonical_config_json(request.to_config()), persisted)
    assert not canonical_json_matches(canonical_config_json(config), persisted)


def test_campaign_pin_matches_only_explicit_v2_pipeline(tmp_path):
    _, config = configuration()
    optimization = asdict(config)
    optimization.update(promotion_rule="zone-median-v2", promotion_plateau_radius="0.5",
                        promotion_shortlist_k=2)
    payload = {
        "walk_forward": {"n_folds": 4, "min_fold_days": 30},
        "sensitivity": {"perturbations": [{"name": "p00", "step": 1}]},
        "monte_carlo": {"n_simulations": 500, "per_trade_cost": 0, "slippage_max": 0,
                        "ruin_threshold_pct": 50, "starting_balance": 10000},
        "optimization": optimization,
        "true_walk_forward": {"mode": "ROLLING", "n_windows": 2, "train_days": 120,
                              "validation_days": 30, "step_days": 30},
    }
    pin = RobustnessConfigRequest(**payload).to_canonical_json()
    record = CampaignRobustnessConfigRecord(
        id=1, campaign_id=1, walk_forward_json=pin.walk_forward_json,
        sensitivity_json=pin.sensitivity_json, monte_carlo_json=pin.monte_carlo_json,
        optimization_json=pin.optimization_json, recorded_at_utc="2026-01-01T00:00:00Z",
        real_tick_admission_policy="legacy-unspecified",
    )
    path = tmp_path / "profile.json"
    document = {**payload, "smoke": {"window_days": 1}}
    path.write_text(json.dumps(document), encoding="utf-8")
    assert profile_matches(load_profile(path), record)
    document["optimization"] = {key: value for key, value in optimization.items()
                                if key != "promotion_rule"}
    path.write_text(json.dumps(document), encoding="utf-8")
    assert not profile_matches(load_profile(path), record)


@pytest.mark.parametrize("field,value", [
    ("promotion_minimum_neighbours", 1),
    ("promotion_plateau_epsilon", "0.1"),
])
def test_v2_rejects_v1_only_controls_before_pinning(field, value):
    _, config = configuration()
    raw = asdict(config)
    raw.update(promotion_rule="zone-median-v2", promotion_plateau_radius="0.5")
    raw[field] = value
    request = AutomaticProfileConfigRequest.model_validate(raw)
    with pytest.raises(OptimizationError):
        request.to_config()
    from rtb.optimization.profile_config import parse_optimization_config
    with pytest.raises(OptimizationError):
        parse_optimization_config(raw)


def test_v2_requires_fixed_radius_and_accepts_zero_controls():
    _, config = configuration()
    raw = asdict(config)
    raw.update(promotion_rule="zone-median-v2", promotion_plateau_radius="0.5",
               promotion_plateau_epsilon="0.00", promotion_minimum_neighbours=0)
    accepted = AutomaticProfileConfigRequest.model_validate(raw).to_config()
    assert accepted.promotion_plateau_epsilon == "0"
    raw["promotion_plateau_radius"] = "0.6"
    with pytest.raises(OptimizationError):
        AutomaticProfileConfigRequest.model_validate(raw).to_config()


def test_omitted_rule_stays_v1_and_unknown_rule_is_rejected():
    _, config = configuration()
    raw = asdict(config)
    request = AutomaticProfileConfigRequest.model_validate(raw)
    assert canonical_config_json(request.to_config()) == canonical_config_json(config)
    raw.update(promotion_rule="unknown", promotion_plateau_radius="0.5")
    with pytest.raises((ValidationError, OptimizationError, ValueError)):
        AutomaticProfileConfigRequest.model_validate(raw).to_config()
