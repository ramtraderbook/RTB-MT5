from __future__ import annotations

import json

import pytest

from rtb.walkforward.config import ProfessionalWalkForwardConfig, WalkForwardMode
from rtb.walkforward.errors import FoldWindowError


def _config() -> ProfessionalWalkForwardConfig:
    return ProfessionalWalkForwardConfig(
        WalkForwardMode.ANCHORED,
        2,
        20,
        5,
        5,
        min_profitable_fold_fraction=1.0,
        max_fold_profit_share=1.0,
    )


def _numeric_spelling(config: ProfessionalWalkForwardConfig) -> str:
    return config.canonical_json().replace(
        '"min_profitable_fold_fraction":1.0', '"min_profitable_fold_fraction":1'
    )


@pytest.mark.parametrize("threshold", ["1.0", "1"])
def test_historical_full_pin_stays_byte_identical_and_matches(threshold: str) -> None:
    historical = (f'{{"max_fold_profit_share":{threshold},'
                  f'"min_profitable_fold_fraction":{threshold},'
                  '"min_trades_per_forward_window":10,"mode":"ANCHORED",'
                  '"n_windows":1,"step_days":365,"train_days":730,"validation_days":365}')
    config = ProfessionalWalkForwardConfig.from_persisted_json(historical)
    assert config.funnel_stage is False
    assert config.canonical_json() == historical
    assert config.matches_persisted_json(historical)


def test_campaign_request_and_schema_keep_opt_in_optional() -> None:
    from rtb.api.models import ProfessionalWalkForwardConfigRequest
    from rtb.campaign_schema import campaign_creation_schema

    raw = {"mode": "ANCHORED", "n_windows": 1, "train_days": 545,
           "validation_days": 182, "step_days": 182}
    assert ProfessionalWalkForwardConfigRequest(**raw).to_config().funnel_stage is False
    assert ProfessionalWalkForwardConfigRequest(**raw, funnel_stage=True).to_config().funnel_stage
    with pytest.raises(ValueError):
        ProfessionalWalkForwardConfigRequest(**raw, funnel_stage=1)
    field = next(field for field in campaign_creation_schema()["fields"]
                 if field["path"] == "robustness_config.true_walk_forward.funnel_stage")
    assert field["required"] is False
    assert field["default"] is False
    assert field["kind"] == "boolean"


def test_funnel_stage_requires_boolean() -> None:
    with pytest.raises(FoldWindowError, match="funnel_stage"):
        ProfessionalWalkForwardConfig(WalkForwardMode.ANCHORED, 2, 20, 5, 5, funnel_stage=1)


def test_current_full_config_accepts_equivalent_finite_numeric_spelling() -> None:
    config = _config()
    persisted = _numeric_spelling(config)

    assert persisted != config.canonical_json()
    assert config.matches_persisted_json(persisted)


@pytest.mark.parametrize(
    "persisted",
    [
        json.dumps(
            {**json.loads(_config().canonical_json()), "n_windows": 3},
            sort_keys=True,
            separators=(",", ":"),
        ),
        lambda: _config().canonical_json().replace(",", ", ", 1),
        lambda: json.dumps(
            dict(reversed(json.loads(_config().canonical_json()).items())),
            separators=(",", ":"),
        ),
        '{"mode":"ANCHORED"',
        '{"mode":"ANCHORED","mode":"ANCHORED","n_windows":2,"train_days":20,'
        '"validation_days":5,"step_days":5,"min_trades_per_forward_window":10,'
        '"min_profitable_fold_fraction":1,"max_fold_profit_share":1}',
    ],
    ids=("changed", "whitespace", "key-reorder", "malformed", "duplicate-key"),
)
def test_current_full_config_refuses_nonmatching_or_invalid_json(persisted: str | object) -> None:
    value = persisted() if callable(persisted) else persisted
    assert not _config().matches_persisted_json(value)
