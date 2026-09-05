from __future__ import annotations

import json

import pytest

from rtb.walkforward.config import ProfessionalWalkForwardConfig, WalkForwardMode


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
