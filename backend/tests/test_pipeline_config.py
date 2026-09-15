"""Tests for pipeline-profile campaign-pin compatibility."""

from __future__ import annotations

import hashlib
import json
from dataclasses import replace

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
