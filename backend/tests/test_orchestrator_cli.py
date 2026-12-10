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


def test_persisted_campaign_geometry_refused_before_migration_or_pruning(tmp_path, monkeypatch):
    import sqlite3

    from rtb.fidelity import ExecutionFidelityPolicy
    from rtb.storage import db
    from rtb.storage.campaigns import CampaignRepository, CandidateRepository

    path = tmp_path / "campaign.sqlite"
    conn = db.connect(path)
    campaign = CampaignRepository(conn).create(
        campaign_id="20260101-test-campaign", spec_json="{}",
        limits={"max_candidates": 10, "max_generations": 10, "max_optimization_passes": 10,
                "max_campaign_runtime_seconds": 1000, "max_parameter_count": 10,
                "max_strategy_complexity_score": 10.0},
        train_start_utc="2020-01-01T00:00:00Z", train_end_utc="2021-01-01T00:00:00Z",
        validation_start_utc="2021-01-01T00:00:00Z",
        validation_end_utc="2024-11-26T00:00:00Z",
        oos_start_utc="2024-11-26T00:00:00Z", oos_end_utc="2025-01-01T00:00:00Z",
        created_at_utc="2020-01-01T00:00:00Z", execution_fidelity=ExecutionFidelityPolicy(),
    )
    CandidateRepository(conn).create(
        campaign_id=campaign.id, candidate_id="candidate", params_json="{}", generation=1,
        parameter_count=0, complexity_score=0.0, created_at_utc="2020-01-01T00:00:00Z",
    )
    conn.close()
    with sqlite3.connect(path) as check:
        check.execute("PRAGMA journal_mode=DELETE")
        version = check.execute("PRAGMA user_version").fetchone()
        journal = check.execute("PRAGMA journal_mode").fetchone()
        counts = (check.execute("SELECT count(*) FROM campaigns").fetchone(),
                  check.execute("SELECT count(*) FROM candidates").fetchone())
    before = path.read_bytes()
    effects = []
    monkeypatch.setattr(orchestrator_main, "_load_registry", lambda _: object())
    monkeypatch.setattr(orchestrator_main, "_approve", lambda *a: object())
    monkeypatch.setattr(
        orchestrator_main, "_prune_tester_journals", lambda _: effects.append("prune")
    )
    monkeypatch.setattr(orchestrator_main, "db_connect", lambda *a: effects.append("migrate"))
    monkeypatch.setattr(db, "connect", lambda *a: effects.append("db.connect"))
    config_path = tmp_path / "config" / "pipeline.json"
    config_path.parent.mkdir()
    config_path.write_text(json.dumps({**_CONFIG, "walk_forward": {
        "n_folds": 5, "min_fold_days": 365}}), encoding="utf-8")
    document, status = orchestrator_main._drive([
        "--candidate-id", "candidate", "--db", str(path), "--registry", "registry.yaml",
        "--terminal-id", "test", "--config", str(config_path), "--symbol", "EURUSD",
        "--period", "H1", "--tick-pin-terminal-dir", "ticks", "--oos-spend-confirmed", "false",
    ])
    assert status == 5
    assert document["kind"] == "REFUSED"
    assert "358 day(s)" in document["failure"]
    assert effects == []
    assert path.read_bytes() == before
    with sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True) as check:
        assert check.execute("PRAGMA user_version").fetchone() == version
        assert check.execute("PRAGMA journal_mode").fetchone() == journal
        assert (check.execute("SELECT count(*) FROM campaigns").fetchone(),
                check.execute("SELECT count(*) FROM candidates").fetchone()) == counts
    assert not Path(str(path) + "-wal").exists()
    assert not Path(str(path) + "-journal").exists()


def test_drive_refuses_fold_geometry_without_database_changes(tmp_path, monkeypatch):
    import sqlite3

    from rtb.storage import db

    path = tmp_path / "campaign.sqlite"
    conn = db.connect(path)
    conn.execute("CREATE TABLE fixture (value TEXT)")
    conn.execute("INSERT INTO fixture VALUES ('unchanged')")
    version = conn.execute("PRAGMA user_version").fetchone()
    count = conn.execute("SELECT count(*) FROM fixture").fetchone()
    conn.close()
    before = path.read_bytes()
    candidate = SimpleNamespace(candidate_id="candidate", campaign_id=1, state="GENERATED")
    campaign = SimpleNamespace(id=1, campaign_id="campaign", state="ACTIVE",
                               train_start_utc="2020-01-01", oos_start_utc="2024-11-26")
    config = load_pipeline_configs({**_CONFIG, "walk_forward": {"n_folds": 5,
                                                                 "min_fold_days": 365}})
    monkeypatch.setattr(orchestrator_main, "_preflight_db_path", lambda _: None)
    monkeypatch.setattr(orchestrator_main, "_load_registry", lambda _: object())
    monkeypatch.setattr(orchestrator_main, "_approve", lambda *a: object())
    monkeypatch.setattr(orchestrator_main, "_prune_tester_journals", lambda _: None)
    monkeypatch.setattr(
        orchestrator_main, "_preflight_professional_evidence_authority", lambda *a: None
    )
    monkeypatch.setattr(orchestrator_main, "_resolve_candidate", lambda *a: candidate)
    monkeypatch.setattr(orchestrator_main, "_resolve_campaign", lambda *a: campaign)
    monkeypatch.setattr(orchestrator_main, "_load_configs", lambda _: SimpleNamespace(
        sha256="a" * 64, profile=SimpleNamespace(to_pipeline_configs=lambda: config)))
    dispatch = []
    monkeypatch.setattr(orchestrator_main, "_resolve_design", lambda *a: dispatch.append("design"))
    document, status = orchestrator_main._drive([
        "--candidate-id", "candidate", "--db", str(path), "--registry", "registry.yaml",
        "--terminal-id", "test", "--config", "config.json", "--symbol", "EURUSD",
        "--period", "H1", "--tick-pin-terminal-dir", "ticks", "--oos-spend-confirmed", "false",
    ])
    assert status == 5
    assert document["kind"] == "REFUSED"
    assert "358 day(s)" in document["failure"]
    assert dispatch == []
    assert path.read_bytes() == before
    with sqlite3.connect(path) as check:
        assert check.execute("PRAGMA user_version").fetchone() == version
        assert check.execute("SELECT count(*) FROM fixture").fetchone() == count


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
