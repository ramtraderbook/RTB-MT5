"""Regression tests for orchestrator campaign-config preflight."""

from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path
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
    "optimization": {
        "axes": [{"name": "period", "step": 1}],
        "promotion_shortlist_k": 2,
    },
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


def test_cli_profile_document_is_read_once_and_second_bytes_cannot_change_execution_config(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    path = tmp_path / "config" / "pipeline.json"
    path.parent.mkdir()
    path.write_text(json.dumps(_CONFIG), encoding="utf-8")
    original = orchestrator_main.load_profile_document
    reads: list[Path] = []
    monkeypatch.setattr(
        orchestrator_main,
        "load_profile_document",
        lambda supplied: reads.append(supplied) or original(supplied),
    )

    loaded = orchestrator_main._load_configs(str(path))
    path.write_text("{}", encoding="utf-8")
    configs = loaded.profile.to_pipeline_configs()

    assert reads == [path]
    assert configs.optimization.axes[0].name == "period"


def test_durable_profile_sha_refuses_drift_before_pipeline_dispatch(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    candidate = SimpleNamespace(candidate_id="candidate", state="GENERATED")
    campaign = SimpleNamespace(id=1, campaign_id="campaign", state="ACTIVE")
    monkeypatch.setattr(orchestrator_main, "_preflight_db_path", lambda _path: None)
    monkeypatch.setattr(orchestrator_main, "_load_registry", lambda _path: object())
    monkeypatch.setattr(orchestrator_main, "_approve", lambda *_args: object())
    monkeypatch.setattr(
        orchestrator_main, "_preflight_professional_evidence_authority", lambda *_args: None
    )
    monkeypatch.setattr(orchestrator_main, "_connect_db", lambda _path: object())
    monkeypatch.setattr(orchestrator_main, "_close_quietly", lambda _conn: None)
    monkeypatch.setattr(orchestrator_main, "_resolve_candidate", lambda *_args: candidate)
    monkeypatch.setattr(orchestrator_main, "_resolve_campaign", lambda *_args: campaign)
    monkeypatch.setattr(orchestrator_main, "_resolve_design", lambda *_args: object())
    monkeypatch.setattr(
        orchestrator_main,
        "_require_exact_mission_for_campaign_drive",
        lambda *_args, **_kwargs: None,
    )
    monkeypatch.setattr(orchestrator_main, "_check_campaign_is_active", lambda _campaign: None)
    monkeypatch.setattr(orchestrator_main, "_check_entry_state", lambda _candidate: None)
    loads: list[str] = []
    monkeypatch.setattr(
        orchestrator_main,
        "_load_configs",
        lambda path: loads.append(path) or SimpleNamespace(sha256="b" * 64),
    )

    document, status = orchestrator_main._drive([
        "--candidate-id", "candidate", "--db", "test.db", "--registry", "terminals.yaml",
        "--terminal-id", "research_01", "--config", "pipeline.json", "--profile-sha256",
        "a" * 64, "--symbol", "EURUSD", "--period", "H1", "--tick-pin-terminal-dir", "ticks",
        "--oos-spend-confirmed", "true",
    ])

    assert status == 5
    assert document["kind"] == "REFUSED"
    assert document["failure"] == "pipeline profile changed after durable admission"
    assert loads == ["pipeline.json"]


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
