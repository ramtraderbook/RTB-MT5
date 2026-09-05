"""Regression tests for orchestrator campaign-config preflight."""

from __future__ import annotations

import json
from dataclasses import replace
from types import SimpleNamespace

import pytest

from rtb.campaign.robustness_config_store import (
    canonical_config_json,
    canonical_monte_carlo_json,
)
from rtb.orchestrator import __main__ as orchestrator_main
from rtb.orchestrator.bootstrap import load_pipeline_configs
from rtb.storage.campaigns import CampaignRobustnessConfigRecord

_CONFIG = {
    "walk_forward": {},
    "sensitivity": {
        "perturbations": [{"name": "period", "step": 1}],
        "min_robust_point_fraction": 1.0,
    },
    "monte_carlo": {
        "per_trade_cost": 0.0,
        "slippage_max": 0.0,
        "ruin_threshold_pct": 50.0,
        "starting_balance": 10000.0,
    },
    "optimization": {"axes": [{"name": "period", "step": 1}]},
    "smoke": {"window_days": 5},
}


def _integer_spelled_json(value: str) -> str:
    def convert(item: object) -> object:
        if isinstance(item, float) and item.is_integer():
            return int(item)
        if isinstance(item, dict):
            return {key: convert(child) for key, child in item.items()}
        if isinstance(item, list):
            return [convert(child) for child in item]
        return item

    return json.dumps(convert(json.loads(value)), sort_keys=True, separators=(",", ":"))


def _api_integer_spelled_record() -> tuple[object, CampaignRobustnessConfigRecord]:
    configs = load_pipeline_configs(_CONFIG)
    record = CampaignRobustnessConfigRecord(
        id=1,
        campaign_id=1,
        walk_forward_json=canonical_config_json(configs.walk_forward),
        sensitivity_json=_integer_spelled_json(canonical_config_json(configs.sensitivity)),
        monte_carlo_json=_integer_spelled_json(canonical_monte_carlo_json(configs.monte_carlo)),
        optimization_json=canonical_config_json(configs.optimization),
        recorded_at_utc="2026-09-05T00:00:00Z",
        real_tick_admission_policy="legacy-unspecified",
    )
    return configs, record


def _preflight_with_record(
    monkeypatch: pytest.MonkeyPatch, configs: object, record: CampaignRobustnessConfigRecord
) -> None:
    monkeypatch.setattr(
        orchestrator_main,
        "CampaignRobustnessConfigRepository",
        lambda conn: SimpleNamespace(get=lambda campaign_id: record),
    )
    orchestrator_main._verify_campaign_config(
        object(), SimpleNamespace(id=1, campaign_id="camp_001"), configs
    )


def test_campaign_preflight_accepts_api_integer_spelled_pin_and_refuses_invalid_records(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    configs, record = _api_integer_spelled_record()

    assert record.sensitivity_json != canonical_config_json(configs.sensitivity)
    assert record.monte_carlo_json != canonical_monte_carlo_json(configs.monte_carlo)
    _preflight_with_record(monkeypatch, configs, record)

    changed = replace(
        record,
        sensitivity_json=record.sensitivity_json.replace('"step":1', '"step":2'),
    )
    with pytest.raises(orchestrator_main._Refusal, match=r"\['sensitivity'\]"):
        _preflight_with_record(monkeypatch, configs, changed)

    malformed = replace(record, monte_carlo_json='{"per_trade_cost":0,"per_trade_cost":0}')
    with pytest.raises(orchestrator_main._Refusal, match=r"\['monte_carlo'\]"):
        _preflight_with_record(monkeypatch, configs, malformed)
