"""Integration coverage for the professional operator workflow API."""

from __future__ import annotations

import dataclasses
import hashlib
import json
import os
import sqlite3
import subprocess
import sys
import textwrap
from datetime import UTC, datetime, timedelta
from pathlib import Path
from threading import Event, Thread
from unittest.mock import Mock

import pytest
import yaml
from fastapi.testclient import TestClient

from rtb.api import __main__ as api_main
from rtb.api import app as api_app
from rtb.api.app import create_app
from rtb.api.deps import ApiSettings
from rtb.fidelity import ExecutionFidelityPolicy
from rtb.mission import MissionAction, MissionCoordinator, MissionState
from rtb.operator_jobs.admission import (
    AdmissionInvalidRequestError,
    CandidateDriveRequest,
    admit_candidate_drive,
)
from rtb.operator_jobs.supervisor import reconcile_running_jobs
from rtb.process_inventory import ProcessInfo
from rtb.registry.loader import load_registry
from rtb.storage import db
from rtb.storage.campaigns import (
    CampaignExecutionProfileInput,
    CampaignRepository,
    CandidateRepository,
    ExecutionProfileRepository,
    MonteCarloResultRepository,
)
from rtb.storage.evidence import ProfessionalAttemptRepository
from rtb.storage.missions import MissionRepository
from rtb.storage.operator_jobs import OperatorJobRepository
from rtb.tester.professional_profile import symbol_contract_sha256
from rtb.tester.tickdata import (
    CoverageChunk,
    CoverageWindow,
    EvaluationDatasetManifestV3,
    MinuteRange,
    RealTickCoverage,
    canonical_evaluation_manifest_json,
    parse_evaluation_dataset_manifest,
)
from tests.cost_stress_fixtures import TEST_COST_STRESS, TEST_NATIVE_COST_FACTS
from tests.test_api_campaign_create import _professional_profile_values
from tests.test_orchestrator_driver import _setup_persisted_m1_robustness_for_screening
from tests.test_professional_evidence import (
    _DEFAULT_POST_RUN_EVIDENCE,
    _DEFAULT_RESERVATION,
    _receipt,
)
from tests.test_storage_lists import _setup_approved_package

_LIMITS = {
    "max_candidates": 10,
    "max_generations": 5,
    "max_optimization_passes": 3,
    "max_campaign_runtime_seconds": 3600,
    "max_parameter_count": 20,
    "max_strategy_complexity_score": 100.0,
}
_PROFILE = {
    "walk_forward": {"n_folds": 4, "min_fold_days": 30},
    # New campaigns must declare the distribution sensitivity criterion.
    "sensitivity": {
        "perturbations": [{"name": "period", "step": 1, "n_steps": 2}],
        "mode": "distribution-oat-v1", "criterion": {"version": "distribution-v1"},
    },
    "monte_carlo": {
        "n_simulations": 500, "per_trade_cost": 0, "dropout_rate": 0.1,
        # TEST-ONLY declared risk policy (T2b): fixture values, never program defaults.
        "risk_policy": {
            "version": 1, "max_drawdown_pct": 35.0, "drawdown_percentile": 90,
            "min_profit_p10_pct": -30.0, "ruin_enabled": False,
            "ruin_critical_loss_pct": None, "ruin_max_frequency_pct": None,
        },
        # TEST-ONLY declared cost stress (T3c), shared fixture data.
        "cost_stress": TEST_COST_STRESS,
    },
    "optimization": {
            "axes": [{"name": "period", "step": 1, "n_steps": 3}],
            "promotion_shortlist_k": 2,
        },
    "smoke": {"window_days": 30, "min_smoke_trades": 1},
    "true_walk_forward": {
        "mode": "ROLLING",
        "n_windows": 2,
        "train_days": 120,
        "validation_days": 30,
        "step_days": 30,
    },
}

_EXECUTION_PROFILE = {
    "schema_version": 1,
    "model": 4,
    "deposit": 10000.0,
    "currency": "USD",
    "leverage": 100,
    "terminal_id": "research_01",
    "terminal_build": 5370,
    "tester_agent": "local",
    "broker": "Darwinex",
    "data_server": "Darwinex-Demo",
    "account_mode": "hedging",
    "symbol": "EURUSD",
    "symbol_suffix": "",
    "symbol_digits": 5,
    "point": 0.00001,
    "contract_size": 100000.0,
    "volume_min": 0.01,
    "volume_max": 100.0,
    "volume_step": 0.01,
    "stops_level_points": 0,
    "freeze_level_points": 0,
    "spread_points": 12.0,
    "commission_per_lot": 2.5,
    "swap_long": -6.3,
    "swap_short": 2.1,
    "slippage_points": 3.0,
    "sessions": ["mon-fri:00:00-23:59"],
    "timezone": "UTC",
    "dataset_snapshot_json": (
        '{"entries":[{"path":"bases/eurusd.hcc","sha256":"abc"}],"version":1}'
    ),
    "dataset_sha256": "956e31819918aa8cd479d80eb36716b641feb4e975bed6b2e10b347667515744",
}


@pytest.fixture(autouse=True)
def _professional_evidence_authority(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("RTB_PROFESSIONAL_EVIDENCE_KEY", "ab" * 32)


def _campaign_body(campaign_id: str, *, execution_profile_id: int = 1,
                   policy: str = "real-ticks-only", symbol: str = "EURUSD",
                   screening_opt_in: bool = False,
                   oos_promotion_policy: str = "none") -> dict[str, object]:
    body: dict[str, object] = {
        "campaign_id": campaign_id,
        "spec": {"symbol": symbol, "timeframe": "H1"},
        "limits": _LIMITS,
        "train_start_utc": "2020-01-01T00:00:00Z",
        "train_end_utc": "2021-01-01T00:00:00Z",
        "validation_start_utc": "2021-01-01T00:00:00Z",
        "validation_end_utc": "2021-06-01T00:00:00Z",
        "oos_start_utc": "2021-06-01T00:00:00Z",
        "oos_end_utc": "2022-01-01T00:00:00Z",
        "robustness_config": {
            key: _PROFILE[key]
            for key in (
                "walk_forward",
                "sensitivity",
                "monte_carlo",
                "optimization",
                "true_walk_forward",
            )
        },
        "execution_profile_id": execution_profile_id,
        "real_tick_admission_policy": policy,
        "oos_promotion_policy": oos_promotion_policy,
        "screening_opt_in": screening_opt_in,
    }
    if screening_opt_in:
        body["execution_fidelity"] = json.loads(ExecutionFidelityPolicy().canonical_json())
    return body


def _seed_ready_execution_profile(database: Path, *, coverage: str = "complete",
                                  symbol: str = "EURUSD",
                                  native_cost_facts: dict[str, object] | None = (
                                      TEST_NATIVE_COST_FACTS
                                  )) -> int:
    declared = {
        "model",
        "deposit",
        "tester_agent",
        "commission_per_lot",
        "slippage_points",
        "sessions",
        "timezone",
    }
    captured_at = "2026-08-16T00:00:00Z"
    body = _campaign_body("20260813-flow-one", symbol=symbol)
    values = _professional_profile_values(body=body, robustness_config=_PROFILE)
    # Observed TEST-ONLY native facts (T3c); `None` seeds a facts-less profile.
    values.update(native_cost_facts or {})
    values["symbol"] = symbol
    if coverage != "legacy":
        manifest = parse_evaluation_dataset_manifest(str(values["dataset_snapshot_json"]))
        items = []
        for window in manifest.windows:
            minute_end = (
                datetime.fromisoformat(window.start_utc.replace("Z", "+00:00"))
                + timedelta(minutes=1)
            ).isoformat(timespec="seconds").replace("+00:00", "Z")
            covered = 1 if coverage == "complete" else 0
            items.append(CoverageWindow(
                window.start_utc, window.end_utc, 1, covered,
                () if covered else (MinuteRange(window.start_utc, minute_end),),
                (CoverageChunk(window.start_utc, window.end_utc, 1, covered, 1, "b" * 64),),
            ))
        snapshot = canonical_evaluation_manifest_json(EvaluationDatasetManifestV3(
            3, manifest.terminal_id, manifest.terminal_build, manifest.model,
            symbol.casefold(), symbol_contract_sha256(
                name=symbol, digits=int(values["symbol_digits"]), point=float(values["point"]),
                trade_contract_size=float(values["contract_size"]),
                volume_min=float(values["volume_min"]), volume_max=float(values["volume_max"]),
                volume_step=float(values["volume_step"]),
                trade_stops_level=int(values["stops_level_points"]),
                trade_freeze_level=int(values["freeze_level_points"]),
            ), manifest.period, manifest.windows, RealTickCoverage(1, tuple(items)),
        ))
        values["dataset_snapshot_json"] = snapshot
        values["dataset_sha256"] = hashlib.sha256(snapshot.encode()).hexdigest()
    payload = {
        name: {
            "value": value,
            "source_kind": "declared" if name in declared else "observed",
            "source_identity": "operator" if name in declared else "research_01",
            "captured_at": captured_at,
            "verification": "verified",
        }
        for name, value in values.items()
    }
    profile_json = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    with db.connect(database) as conn:
        record = ExecutionProfileRepository(conn).put_once(
            profile=CampaignExecutionProfileInput(
                schema_version=2,
                model=4,
                profile_json=profile_json,
                profile_sha256=hashlib.sha256(profile_json.encode()).hexdigest(),
            ),
            recorded_at_utc=captured_at,
        )
        conn.executemany(
            "INSERT INTO execution_profile_fields VALUES (?,?,?,?,?,?,?)",
            [
                (
                    record.id,
                    name,
                    json.dumps(field["value"], separators=(",", ":")),
                    field["source_kind"],
                    field["source_identity"],
                    field["captured_at"],
                    field["verification"],
                )
                for name, field in payload.items()
            ],
        )
    return record.id


def _setup(
    tmp_path: Path, *, relative_settings: bool = False,
    policy: str = "real-ticks-only", coverage: str = "complete", symbol: str = "EURUSD",
    screening_opt_in: bool = False,
) -> tuple[TestClient, Path, ApiSettings]:
    database = tmp_path / "rtb.db"
    db.connect(database).close()
    execution_profile_id = _seed_ready_execution_profile(database, coverage=coverage, symbol=symbol)
    config = tmp_path / "config"
    config.mkdir()
    terminal = tmp_path / "MT5" / "Research-01" / "terminal64.exe"
    terminal.parent.mkdir(parents=True)
    terminal.write_bytes(b"test executable")
    (terminal.parent / "Config").mkdir()
    (terminal.parent / "Config" / "common.ini").write_text(
        "[Charts]\nMaxBars=5000000\n", encoding="utf-16"
    )
    terminal_two = tmp_path / "MT5" / "Research-02" / "terminal64.exe"
    terminal_two.parent.mkdir(parents=True)
    terminal_two.write_bytes(b"test executable")
    (terminal_two.parent / "Config").mkdir()
    (terminal_two.parent / "Config" / "common.ini").write_text(
        "[Charts]\nMaxBars=5000000\n", encoding="utf-16"
    )
    registry = config / "terminals.yaml"
    registry.write_text(
        yaml.safe_dump(
            {
                "terminals": [
                    {
                        "id": "research_01",
                        "path": str(terminal),
                        "mode": "research",
                    },
                    {
                        "id": "research_02",
                        "path": str(terminal_two),
                        "mode": "research",
                    },
                ]
            }
        ),
        encoding="utf-8",
    )
    (config / "pipeline.json").write_text(json.dumps(_PROFILE), encoding="utf-8")
    settings = ApiSettings(
        db_path="rtb.db" if relative_settings else database,
        registry_path="config/terminals.yaml" if relative_settings else registry,
        research_binding_path=(
            "config/active-research.json" if relative_settings else config / "active-research.json"
        ),
        approved_root="approved" if relative_settings else tmp_path / "approved",
        generation_root="generation" if relative_settings else tmp_path / "generation",
        pipeline_profile_root="." if relative_settings else tmp_path,
        operator_decision_actor="authenticated-operator",
        operator_decision_token="test-operator-token",
    )
    client = TestClient(create_app(settings), base_url="http://127.0.0.1")
    response = client.post(
        "/campaigns",
        json=_campaign_body("20260813-flow-one", execution_profile_id=execution_profile_id,
                            policy=policy, symbol=symbol, screening_opt_in=screening_opt_in),
    )
    assert response.status_code == 201, response.text
    conn = db.connect(database)
    try:
        campaign = CampaignRepository(conn).get("20260813-flow-one")
        CandidateRepository(conn).create(
            campaign_id=campaign.id,
            candidate_id="cand-one",
            params_json=json.dumps({"period": 14}),
            generation=1,
            parameter_count=1,
            complexity_score=1.0,
            created_at_utc="2026-08-13T00:00:00Z",
        )
        conn.commit()
    finally:
        conn.close()
    return client, database, settings


def test_storage_safe_profile_projection_and_dossier_do_not_import_tester_in_fresh_process(
    tmp_path: Path,
) -> None:
    """The API read path projects a bound READY v2 authority without tester code."""
    _client, database, _settings = _setup(tmp_path)
    source_root = Path(__file__).resolve().parents[2]
    environment = {
        **os.environ,
        "PYTHONPATH": os.pathsep.join((
            str(source_root / "backend" / "src"),
            str(source_root / "backend"),
            os.environ.get("PYTHONPATH", ""),
        )),
    }
    probe = textwrap.dedent("""
        import builtins
        import sys

        original_import = builtins.__import__
        def deny_tester(name, *args, **kwargs):
            if name == "rtb.tester" or name.startswith("rtb.tester."):
                raise AssertionError(f"tester import escaped storage-safe API path: {name}")
            return original_import(name, *args, **kwargs)
        builtins.__import__ = deny_tester

        from rtb.api.routes.campaigns import _candidate_dossier
        from rtb.storage import db
        from rtb.storage.campaigns import (
            CampaignRepository, CandidateRepository, ExecutionProfileRepository,
        )

        conn = db.connect(sys.argv[1])
        campaign = CampaignRepository(conn).get("20260813-flow-one")
        candidate = CandidateRepository(conn).get("cand-one")
        profiles = ExecutionProfileRepository(conn)
        stored = profiles.list_stored()
        projection = profiles.project_for_campaign(campaign.id)
        assert len(stored) == 1
        assert stored[0].readiness == "READY"
        assert projection.decisive_status == "PROFILE_ELIGIBLE"
        dossier = _candidate_dossier(conn, candidate, campaign)
        assert dossier.professional_evidence.profile is not None
        assert dossier.professional_evidence.profile.status == "PASS"
        assert not any(
            name == "rtb.tester" or name.startswith("rtb.tester.")
            for name in sys.modules
        )
    """)
    result = subprocess.run(
        [sys.executable, "-c", probe, str(database)],
        capture_output=True,
        check=False,
        encoding="utf-8",
        env=environment,
    )
    assert result.returncode == 0, result.stderr


_LEGACY_MC_RULE = ("Enforced: observed maximum drawdown ≤ simulated dd_p90", 25.0,
                   "account currency")
_RUIN_POLICY = {
    "version": 1, "max_drawdown_pct": 20.0, "drawdown_percentile": 95,
    "min_profit_p10_pct": -10.0, "ruin_enabled": True,
    "ruin_critical_loss_pct": 40.0, "ruin_max_frequency_pct": 1.0,
}


def _monte_carlo_thresholds(conn, campaign_id: str):
    """Stage a candidate at SENSITIVITY_PASSED, store one MC result and read the
    route's dossier Monte Carlo stage."""
    from rtb.api.routes.campaigns import _candidate_dossier
    from tests.test_montecarlo_gate import _make_candidate_at_sensitivity_passed

    campaign = CampaignRepository(conn).get(campaign_id)
    candidate, _backtest_id = _make_candidate_at_sensitivity_passed(
        conn, campaign.id, candidate_id="cand-mc-rule", real_max_drawdown=18.0
    )
    MonteCarloResultRepository(conn).insert(
        candidate_id=candidate.id, passed=True, real_max_drawdown=18.0,
        result_json='{"dd_p90":25.0,"dd_p95":30.0,"risk_of_ruin":0.01}',
        recorded_at_utc="2026-08-13T00:00:00Z",
    )
    stages = {stage.key: stage for stage in _candidate_dossier(conn, candidate, campaign).timeline}
    stage = stages["monte_carlo"]
    metrics = {metric.provenance: metric.value for metric in stage.metrics}
    assert metrics["monte_carlo_results.result_json.dd_p90"] == 25.0
    others = {key: [(t.label, t.value) for t in stages[key].thresholds]
              for key in ("optimization", "walk_forward", "sensitivity")}
    return [(t.label, t.value, t.unit) for t in stage.thresholds], others


def test_dossier_describes_the_declared_policy_the_campaign_pinned(tmp_path: Path) -> None:
    """T8: a declared policy decides, so the dossier shows its limits and never the
    legacy observed-DD/P90 claim; the other stages keep their thresholds."""
    client, database, _settings = _setup(tmp_path)
    conn = db.connect(database)
    try:
        thresholds, others = _monte_carlo_thresholds(conn, "20260813-flow-one")
    finally:
        conn.close()
    assert thresholds == [
        ("Enforced: simulated dd_p90 ≤ declared drawdown budget", 35.0,
         "% of initial capital"),
        ("Enforced: simulated P10 net profit ≥ declared minimum", -30.0,
         "% of initial capital"),
    ]
    assert others["walk_forward"] and others["sensitivity"]
    response = client.get("/candidates/cand-mc-rule/dossier")
    assert response.status_code == 200
    stage = {item["key"]: item for item in response.json()["timeline"]}["monte_carlo"]
    assert [(t["label"], t["value"], t["unit"]) for t in stage["thresholds"]] == thresholds


@pytest.mark.parametrize(("monte_carlo_json", "expected"), [
    ('{"n_simulations":1000,"seed":null}', [_LEGACY_MC_RULE]),
    (json.dumps({"n_simulations": 1000, "risk_policy": _RUIN_POLICY}), [
        ("Enforced: simulated dd_p95 ≤ declared drawdown budget", 20.0, "% of initial capital"),
        ("Enforced: simulated P10 net profit ≥ declared minimum", -10.0,
         "% of initial capital"),
        ("Enforced: simulated ruin frequency (loss of 40% of initial capital) ≤ declared "
         "maximum", 1.0, "% of simulations"),
    ]),
    ('{"n_simulations":1000,"risk_policy":"corrupt"}', []),
    ('{"n_simulations":1000,"risk_policy":{"version":1,"max_drawdown_pct":"35"}}', []),
    (None, []),
])
def test_dossier_states_only_the_monte_carlo_rule_its_pin_evidences(
    monte_carlo_json: str | None, expected: list[tuple[str, float, str]],
) -> None:
    """T8: the legacy claim survives only for a genuine legacy pin; an absent or
    unreadable policy fabricates no enforced rule. The stored metric stays visible."""
    from rtb.storage.campaigns import CampaignRobustnessConfigInput

    conn = db.connect(":memory:")
    try:
        config = None if monte_carlo_json is None else CampaignRobustnessConfigInput(
            walk_forward_json='{"n_folds":5}', sensitivity_json='{"perturbations":[]}',
            monte_carlo_json=monte_carlo_json, optimization_json='{"axes":[]}',
        )
        campaign = CampaignRepository(conn).create(
            campaign_id="camp-mc-rule", spec_json="{}", limits=_LIMITS,
            train_start_utc="2020-01-01T00:00:00Z", train_end_utc="2021-01-01T00:00:00Z",
            validation_start_utc="2021-01-01T00:00:00Z",
            validation_end_utc="2021-06-01T00:00:00Z",
            oos_start_utc="2021-06-01T00:00:00Z", oos_end_utc="2022-01-01T00:00:00Z",
            created_at_utc="2026-08-13T00:00:00Z", robustness_config=config,
        )
        thresholds, _others = _monte_carlo_thresholds(conn, campaign.campaign_id)
    finally:
        conn.close()
    assert thresholds == expected


def test_readiness_reports_foreign_process_and_server_composes_command(
    tmp_path: Path, monkeypatch
) -> None:
    client, _database, settings = _setup(tmp_path)
    terminal_path = yaml.safe_load(Path(settings.registry_path).read_text())["terminals"][0]["path"]
    monkeypatch.setattr(
        "rtb.api.routes.workflow.list_terminal_processes",
        lambda: (ProcessInfo(71, terminal_path, "terminal64.exe /portable", "created"),),
    )

    response = client.get(
        "/candidates/cand-one/readiness",
        params={"terminal_id": "research_01", "profile": "config/pipeline.json"},
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["candidate_state"] == "IDEA"
    assert payload["next_stage"] == "GENERATED"
    assert payload["m1_capacity"] == {
        "declared_capacity": 5_000_000, "required_capacity": 744_480
    }
    assert payload["processes"][0]["blocks_selected_terminal"] is True
    assert payload["processes"][0]["guard_classification"] == "FOREIGN"
    assert "close it yourself" in " ".join(payload["blockers"])
    assert "--tick-pin-terminal-dir" in payload["arguments"]
    assert payload["powershell_command"]


def test_readiness_and_drive_refuse_insufficient_m1_capacity_before_job(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, database, settings = _setup(tmp_path)
    terminal_path = Path(
        yaml.safe_load(Path(settings.registry_path).read_text())["terminals"][0]["path"]
    )
    (terminal_path.parent / "Config" / "common.ini").write_text(
        "[Charts]\nMaxBars=100000\n", encoding="utf-16"
    )
    monkeypatch.setattr("rtb.api.routes.workflow.list_terminal_processes", lambda: ())
    launch = Mock()
    monkeypatch.setattr("rtb.api.routes.jobs.launch_job", launch)

    readiness = client.get(
        "/candidates/cand-one/readiness",
        params={"terminal_id": "research_01", "profile": "config/pipeline.json"},
    )
    drive = client.post(
        "/candidates/cand-one/drive",
        json={
            "terminal_id": "research_01", "profile": "config/pipeline.json",
            "oos_spend_confirmed": True,
        },
    )

    assert readiness.status_code == 200
    assert readiness.json()["m1_capacity"] is None
    expected = "owned terminal M1 capacity is insufficient: declared=100000, required=744480"
    assert expected in readiness.json()["blockers"]
    assert drive.status_code == 422 and drive.json()["detail"] == expected
    launch.assert_not_called()
    with db.connect(database) as conn:
        assert conn.execute("SELECT COUNT(*) FROM operator_jobs").fetchone()[0] == 0


def test_real_tick_policy_round_trips_and_is_write_once(tmp_path: Path) -> None:
    client, database, _settings = _setup(tmp_path)
    assert client.get("/campaigns/20260813-flow-one").json()[
        "real_tick_admission_policy"
    ] == "real-ticks-only"
    with db.connect(database) as conn, pytest.raises(sqlite3.IntegrityError, match="write-once"):
        conn.execute("UPDATE campaign_robustness_configs SET "
                     "real_tick_admission_policy='legacy-unspecified'")


@pytest.mark.parametrize(("policy", "coverage", "terminal", "expected"), [
    ("legacy-unspecified", "complete", "research_01", "campaign policy is legacy"),
    ("real-ticks-only", "legacy", "research_01", "bound v3 authority"),
    ("real-ticks-only", "incomplete", "research_01", "bound v3 authority is incomplete"),
    ("real-ticks-only", "complete", "research_02", "does not match campaign scope"),
])
def test_readiness_and_drive_share_real_tick_refusals(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, policy: str,
    coverage: str, terminal: str, expected: str,
) -> None:
    client, database, _settings = _setup(tmp_path, policy=policy, coverage=coverage)
    monkeypatch.setattr("rtb.api.routes.workflow.list_terminal_processes", lambda: ())
    launch = Mock()
    monkeypatch.setattr("rtb.api.routes.jobs.launch_job", launch)
    readiness = client.get("/candidates/cand-one/readiness",
        params={"terminal_id": terminal, "profile": "config/pipeline.json"})
    drive = client.post("/candidates/cand-one/drive", json={
        "terminal_id": terminal, "profile": "config/pipeline.json", "oos_spend_confirmed": True})
    blocker = next(item for item in readiness.json()["blockers"] if "real-tick" in item)
    assert expected in blocker
    assert drive.status_code == 422 and drive.json()["detail"] == blocker
    launch.assert_not_called()
    with db.connect(database) as conn:
        assert conn.execute("SELECT COUNT(*) FROM operator_jobs").fetchone()[0] == 0


def test_superseded_coverage_authority_is_stale_for_both_admissions(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    client, database, _settings = _setup(tmp_path)
    with db.connect(database) as conn:
        profile_json = '{"model":4,"schema_version":1}'
        replacement = conn.execute(
            "INSERT INTO tester_execution_profiles VALUES(NULL,1,4,?,?,?) RETURNING id",
            (profile_json, hashlib.sha256(profile_json.encode()).hexdigest(), "now"),
        ).fetchone()[0]
        conn.execute("INSERT INTO execution_profile_supersessions VALUES(1,?,?,?,?)",
            (replacement, "fresh capture", "operator", "now"))
    monkeypatch.setattr("rtb.api.routes.workflow.list_terminal_processes", lambda: ())
    launch = Mock()
    monkeypatch.setattr("rtb.api.routes.jobs.launch_job", launch)
    readiness = client.get("/candidates/cand-one/readiness",
        params={"terminal_id": "research_01", "profile": "config/pipeline.json"})
    drive = client.post("/candidates/cand-one/drive", json={
        "terminal_id": "research_01", "profile": "config/pipeline.json",
        "oos_spend_confirmed": True})
    blocker = next(item for item in readiness.json()["blockers"] if "real-tick" in item)
    assert "absent or stale" in blocker
    assert drive.json()["detail"] == blocker
    launch.assert_not_called()


def test_rebind_is_truthful_and_changes_only_the_next_start_file(tmp_path: Path) -> None:
    client, _database, settings = _setup(tmp_path)
    assert client.post("/campaigns", json=_campaign_body("20260813-flow-two")).status_code == 201

    response = client.post("/campaigns/20260813-flow-one/bind")

    assert response.status_code == 200
    assert response.json()["file_campaign_id"] == "20260813-flow-one"
    assert response.json()["open_session_cannot_be_updated"] is True
    assert json.loads(Path(settings.research_binding_path).read_text())["campaign_id"] == (
        "20260813-flow-one"
    )


@pytest.mark.parametrize("confirmation", [None, False, True])
def test_drive_preserves_oos_confirmation_and_deduplicates_active_terminal(
    tmp_path: Path, monkeypatch, confirmation
) -> None:
    client, database, _settings = _setup(tmp_path)
    launch = Mock()
    monkeypatch.setattr("rtb.api.routes.jobs.launch_job", launch)
    request = {"terminal_id": "research_01", "profile": "config/pipeline.json"}

    if confirmation is not None:
        request["oos_spend_confirmed"] = confirmation
    first = client.post("/candidates/cand-one/drive", json=request)
    duplicate = client.post("/candidates/cand-one/drive", json=request)

    assert first.status_code == 202
    assert duplicate.status_code == 202
    assert duplicate.json()["job_id"] == first.json()["job_id"]
    assert first.json()["deadline_at_utc"] is not None
    assert duplicate.json()["deadline_at_utc"] == first.json()["deadline_at_utc"]
    assert launch.call_count == 1
    arguments = launch.call_args.args[2]
    assert arguments[arguments.index("--oos-spend-confirmed") + 1] == (
        "true" if confirmation else "false"
    )
    conn = db.connect(database)
    try:
        campaign = CampaignRepository(conn).get("20260813-flow-one")
        expected = datetime.fromisoformat(
            campaign.created_at_utc.replace("Z", "+00:00")
        ) + timedelta(seconds=_LIMITS["max_campaign_runtime_seconds"])
        actual = datetime.fromisoformat(
            first.json()["deadline_at_utc"].replace("Z", "+00:00")
        )
        assert actual == expected.astimezone(UTC)
        assert conn.execute("SELECT COUNT(*) FROM operator_jobs").fetchone()[0] == 1
    finally:
        conn.close()


def _authorize_existing_campaign_mission(
    conn, campaign_id: int, *, drive_admissions: int | None = None,
    expires_at_utc: str = "2099-01-01T00:00:00+00:00",
) -> str:
    request_id = "mission-drive-request"
    conn.execute(
        "INSERT INTO research_requests("
        "request_id,campaign_id,original_instruction,instruction_sha256,normalized_request_json,"
        "design_json,assumptions_json,ambiguities_json,provider_metadata_json,execution_mode,"
        "stage,design_id,created_at_utc,updated_at_utc) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (
            request_id, campaign_id, "mission drive", "a" * 64, "{}", None, "[]", "[]", "{}",
            "AUTOMATIC", "READY_FOR_AUTHORING", None,
            "2026-01-01T00:00:00Z", "2026-01-01T00:00:00Z",
        ),
    )
    request_row_id = conn.execute(
        "SELECT id FROM research_requests WHERE request_id=?", (request_id,)
    ).fetchone()[0]
    repository = MissionRepository(conn)
    mission = repository.authorize(
        "b" * 64,
        json.dumps({
            "allow_final_oos": True, "retry_budget": 0,
            **({"execution_budget": {
                "drive_admissions": drive_admissions, "wall_clock_seconds": 3600,
            }} if drive_admissions is not None else {}),
        }),
        expires_at_utc,
    )
    repository.bind_authorization(mission.mission_id, campaign_id, request_row_id)
    coordinator = MissionCoordinator(conn, now_fn=lambda: datetime(2026, 1, 1, tzinfo=UTC))
    coordinator._create(mission.mission_id)
    coordinator.dispatch_effect(
        mission.mission_id, MissionAction.AUTHOR_VERIFIED.value, "mission-author", "c" * 64
    )
    coordinator.acknowledge_effect(mission.mission_id, "mission-author", "d" * 64)
    coordinator.advance(
        mission.mission_id, MissionAction.AUTHOR_VERIFIED, effect_id="mission-author"
    )
    coordinator.dispatch_effect(
        mission.mission_id, MissionAction.PIPELINE_ADMITTED.value, "mission-pipeline", "c" * 64
    )
    return mission.mission_id


@pytest.mark.parametrize("remaining_seconds", (1800, 172800, -1))
def test_mission_drive_deadline_caps_new_job_and_watchdog(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, remaining_seconds: int,
) -> None:
    client, database, _settings = _setup(tmp_path)
    expiry = datetime.now(UTC) + timedelta(seconds=remaining_seconds)
    with db.connect(database) as conn:
        candidate = CandidateRepository(conn).get("cand-one")
        campaign = CampaignRepository(conn).get_by_row_id(candidate.campaign_id)
        campaign_deadline = datetime.fromisoformat(
            campaign.created_at_utc.replace("Z", "+00:00")
        ) + timedelta(seconds=_LIMITS["max_campaign_runtime_seconds"])
        mission_id = _authorize_existing_campaign_mission(
            conn, candidate.campaign_id, expires_at_utc=expiry.isoformat(),
        )
    launch = Mock()
    monkeypatch.setattr("rtb.api.routes.jobs.launch_job", launch)
    body = {
        "terminal_id": "research_01", "profile": "config/pipeline.json",
        "mission_id": mission_id, "idempotency_key": "expiry-drive",
    }
    response = client.post("/candidates/cand-one/drive", json=body)
    if remaining_seconds < 0:
        assert response.status_code == 422
        launch.assert_not_called()
        with db.connect(database) as conn:
            assert conn.execute("SELECT count(*) FROM operator_jobs").fetchone() == (0,)
            assert _mission_reservation_count(conn, mission_id) == 0
        return
    assert response.status_code == 202
    expected = min(expiry, campaign_deadline).isoformat().replace("+00:00", "Z")
    assert response.json()["deadline_at_utc"] == expected
    with db.connect(database) as conn:
        assert conn.execute(
            "SELECT applicable_deadline_at_utc FROM operator_job_watchdog_policies WHERE job_id=?",
            (response.json()["job_id"],),
        ).fetchone() == (expected,)
    replay = client.post("/candidates/cand-one/drive", json=body)
    assert replay.json()["job_id"] == response.json()["job_id"]
    assert replay.json()["deadline_at_utc"] == expected
    launch.assert_called_once()


def _transition_mission_to_rejected_after_drive(conn, mission_id: str) -> None:
    """Move only the mission projection; the committed drive remains untouched."""
    coordinator = MissionCoordinator(conn, now_fn=lambda: datetime(2026, 1, 1, tzinfo=UTC))
    coordinator.acknowledge_effect(mission_id, "mission-pipeline", "e" * 64)
    coordinator.advance(mission_id, MissionAction.PIPELINE_ADMITTED, effect_id="mission-pipeline")
    coordinator.dispatch_effect(mission_id, MissionAction.REJECT.value, "mission-reject", "f" * 64)
    coordinator.acknowledge_effect(mission_id, "mission-reject", "a" * 64)
    assert coordinator.advance(
        mission_id, MissionAction.REJECT, effect_id="mission-reject"
    ).state.value == "REJECTED"


def _mission_reservation_count(conn, mission_id: str) -> int:
    return conn.execute(
        "SELECT count(*) FROM unattended_mission_budget_reservations WHERE mission_id=?",
        (mission_id,),
    ).fetchone()[0]


def test_mission_bound_drive_reserves_before_launch_and_is_idempotent(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, database, _settings = _setup(tmp_path)
    with db.connect(database) as conn:
        candidate = CandidateRepository(conn).get("cand-one")
        mission_id = _authorize_existing_campaign_mission(conn, candidate.campaign_id)
    observed: list[tuple[int, int, int]] = []

    def launch(database_path: Path, job_id: str, _arguments: tuple[str, ...]) -> None:
        with db.connect(database_path) as conn:
            observed.append((
                conn.execute(
                    "SELECT count(*) FROM operator_jobs WHERE id=?", (job_id,)
                ).fetchone()[0],
                conn.execute(
                    "SELECT count(*) FROM unattended_mission_effects "
                    "WHERE mission_id=? AND kind='FINAL_OOS'", (mission_id,)
                ).fetchone()[0],
                conn.execute(
                    "SELECT count(*) FROM unattended_mission_drive_bindings "
                    "WHERE mission_id=? AND operator_job_id=?", (mission_id, job_id)
                ).fetchone()[0],
            ))

    monkeypatch.setattr("rtb.api.routes.jobs.launch_job", launch)
    body = {
        "terminal_id": "research_01", "profile": "config/pipeline.json",
        "oos_spend_confirmed": True, "mission_id": mission_id, "idempotency_key": "mission-drive",
    }
    first = client.post("/candidates/cand-one/drive", json=body)
    duplicate = client.post("/candidates/cand-one/drive", json=body)

    assert first.status_code == duplicate.status_code == 202
    assert first.json()["job_id"] == duplicate.json()["job_id"]
    assert observed == [(1, 1, 1)]
    with db.connect(database) as conn:
        assert conn.execute("SELECT count(*) FROM operator_jobs").fetchone() == (1,)
        assert conn.execute(
            "SELECT count(*) FROM unattended_mission_effects WHERE mission_id=?", (mission_id,)
        ).fetchone() == (3,)
        assert conn.execute(
            "SELECT count(*) FROM unattended_mission_drive_bindings "
            "WHERE mission_id=?", (mission_id,)
        ).fetchone() == (1,)


def test_mission_drive_idempotency_replay_is_read_only_after_terminal_transition(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, database, _settings = _setup(tmp_path)
    with db.connect(database) as conn:
        candidate = CandidateRepository(conn).get("cand-one")
        mission_id = _authorize_existing_campaign_mission(conn, candidate.campaign_id)
    launch = Mock()
    monkeypatch.setattr("rtb.api.routes.jobs.launch_job", launch)
    body = {
        "terminal_id": "research_01", "profile": "config/pipeline.json",
        "oos_spend_confirmed": True, "mission_id": mission_id, "idempotency_key": "late-replay",
    }
    first = client.post("/candidates/cand-one/drive", json=body)
    with db.connect(database) as conn:
        _transition_mission_to_rejected_after_drive(conn, mission_id)
        before = _mission_reservation_count(conn, mission_id)

    replay = client.post("/candidates/cand-one/drive", json=body)

    assert replay.status_code == 202
    assert replay.json()["job_id"] == first.json()["job_id"]
    launch.assert_called_once()
    with db.connect(database) as conn:
        assert _mission_reservation_count(conn, mission_id) == before


def test_mission_drive_active_replay_is_read_only_after_terminal_transition(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, database, _settings = _setup(tmp_path)
    with db.connect(database) as conn:
        candidate = CandidateRepository(conn).get("cand-one")
        mission_id = _authorize_existing_campaign_mission(conn, candidate.campaign_id)
    launch = Mock()
    monkeypatch.setattr("rtb.api.routes.jobs.launch_job", launch)
    body = {
        "terminal_id": "research_01", "profile": "config/pipeline.json",
        "oos_spend_confirmed": True, "mission_id": mission_id,
    }
    first = client.post("/candidates/cand-one/drive", json=body)
    with db.connect(database) as conn:
        _transition_mission_to_rejected_after_drive(conn, mission_id)
        before = _mission_reservation_count(conn, mission_id)

    replay = client.post("/candidates/cand-one/drive", json=body)

    assert replay.status_code == 202
    assert replay.json()["job_id"] == first.json()["job_id"]
    launch.assert_called_once()
    with db.connect(database) as conn:
        assert _mission_reservation_count(conn, mission_id) == before


def test_mission_drive_mismatched_idempotency_identity_is_refused_after_terminal_transition(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, database, _settings = _setup(tmp_path)
    with db.connect(database) as conn:
        candidate = CandidateRepository(conn).get("cand-one")
        mission_id = _authorize_existing_campaign_mission(conn, candidate.campaign_id)
    launch = Mock()
    monkeypatch.setattr("rtb.api.routes.jobs.launch_job", launch)
    body = {
        "terminal_id": "research_01", "profile": "config/pipeline.json",
        "oos_spend_confirmed": True,
        "mission_id": mission_id,
        "idempotency_key": "identity-conflict",
    }
    assert client.post("/candidates/cand-one/drive", json=body).status_code == 202
    with db.connect(database) as conn:
        _transition_mission_to_rejected_after_drive(conn, mission_id)
        before = _mission_reservation_count(conn, mission_id)

    conflict = client.post(
        "/candidates/cand-one/drive", json={**body, "oos_spend_confirmed": False}
    )

    assert conflict.status_code == 409
    assert conflict.json()["detail"] == (
        "idempotency key is already bound to a different action or subject"
    )
    launch.assert_called_once()
    with db.connect(database) as conn:
        assert _mission_reservation_count(conn, mission_id) == before


def test_mission_drive_integrity_replay_is_read_only_after_terminal_transition(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, database, _settings = _setup(tmp_path)
    with db.connect(database) as conn:
        candidate = CandidateRepository(conn).get("cand-one")
        mission_id = _authorize_existing_campaign_mission(conn, candidate.campaign_id)
    launch = Mock()
    monkeypatch.setattr("rtb.api.routes.jobs.launch_job", launch)
    body = {
        "terminal_id": "research_01", "profile": "config/pipeline.json",
        "oos_spend_confirmed": True,
        "mission_id": mission_id,
        "idempotency_key": "integrity-replay",
    }
    first = client.post("/candidates/cand-one/drive", json=body)
    with db.connect(database) as conn:
        _transition_mission_to_rejected_after_drive(conn, mission_id)
        before = _mission_reservation_count(conn, mission_id)

    original_by_key = OperatorJobRepository.by_idempotency_key
    original_active = OperatorJobRepository.active_drive
    calls = {"by_key": 0, "active": 0}

    def hide_first_idempotency_lookup(repository, key):
        calls["by_key"] += 1
        return None if calls["by_key"] == 1 else original_by_key(repository, key)

    def hide_first_active_lookup(repository, **kwargs):
        calls["active"] += 1
        return None if calls["active"] == 1 else original_active(repository, **kwargs)

    monkeypatch.setattr(OperatorJobRepository, "by_idempotency_key", hide_first_idempotency_lookup)
    monkeypatch.setattr(OperatorJobRepository, "active_drive", hide_first_active_lookup)
    replay = client.post("/candidates/cand-one/drive", json=body)

    assert replay.status_code == 202
    assert replay.json()["job_id"] == first.json()["job_id"]
    assert calls == {"by_key": 2, "active": 1}
    launch.assert_called_once()
    with db.connect(database) as conn:
        assert _mission_reservation_count(conn, mission_id) == before


@pytest.mark.parametrize(
    "mission_id",
    ("missing", "expired", "revoked", "candidate-mismatch"),
)
def test_mission_bound_oos_intent_is_required_before_candidate_job_launch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, mission_id: str
) -> None:
    """Regression: mission authority must be checked and durably reserved pre-launch."""
    client, database, _settings = _setup(tmp_path)
    launch = Mock()
    monkeypatch.setattr("rtb.api.routes.jobs.launch_job", launch)

    response = client.post(
        "/candidates/cand-one/drive",
        json={
            "terminal_id": "research_01",
            "profile": "config/pipeline.json",
            "oos_spend_confirmed": True,
            # An exact public mission id is validated under the durable binding
            # authority before the provisional job transaction can commit.
            "mission_id": mission_id,
        },
    )

    assert response.status_code == 422
    launch.assert_not_called()
    with db.connect(database) as conn:
        assert conn.execute(
            "SELECT COUNT(*) FROM unattended_mission_effects "
            "WHERE kind='FINAL_OOS'"
        ).fetchone()[0] == 0
    assert response.json()["detail"] == "mission-bound final-OOS intent is missing or invalid"


@pytest.mark.parametrize("mission_id", (None, "wrong-mission"))
def test_bound_campaign_drive_requires_exact_mission_before_job_or_reservation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, mission_id: str | None,
) -> None:
    client, database, _settings = _setup(tmp_path)
    with db.connect(database) as conn:
        candidate = CandidateRepository(conn).get("cand-one")
        _authorize_existing_campaign_mission(conn, candidate.campaign_id)
    launch = Mock()
    monkeypatch.setattr("rtb.api.routes.jobs.launch_job", launch)

    body = {
        "terminal_id": "research_01",
        "profile": "config/pipeline.json",
        "oos_spend_confirmed": True,
    }
    if mission_id is not None:
        body["mission_id"] = mission_id
    response = client.post("/candidates/cand-one/drive", json=body)

    assert response.status_code == 422
    assert response.json()["detail"] == "mission-bound drive requires the exact mission_id"
    launch.assert_not_called()
    with db.connect(database) as conn:
        assert conn.execute("SELECT count(*) FROM operator_jobs").fetchone() == (0,)
        assert conn.execute(
            "SELECT count(*) FROM unattended_mission_budget_reservations"
        ).fetchone() == (0,)


def test_drive_refuses_exhausted_campaign_budget_without_launch(
    tmp_path: Path, monkeypatch
) -> None:
    client, database, _settings = _setup(tmp_path)
    launch = Mock()
    monkeypatch.setattr("rtb.api.routes.jobs.launch_job", launch)
    conn = db.connect(database)
    try:
        conn.execute(
            "UPDATE campaigns SET created_at_utc='2000-01-01T00:00:00Z' "
            "WHERE campaign_id='20260813-flow-one'"
        )
        conn.commit()
    finally:
        conn.close()

    response = client.post(
        "/candidates/cand-one/drive",
        json={
            "terminal_id": "research_01",
            "profile": "config/pipeline.json",
            "oos_spend_confirmed": True,
        },
    )

    assert response.status_code == 422
    assert response.json()["detail"] == "campaign runtime deadline has elapsed"
    launch.assert_not_called()


def test_drive_rejects_client_selected_timeout(tmp_path: Path, monkeypatch) -> None:
    client, _database, _settings = _setup(tmp_path)
    launch = Mock()
    monkeypatch.setattr("rtb.api.routes.jobs.launch_job", launch)

    response = client.post(
        "/candidates/cand-one/drive",
        json={
            "terminal_id": "research_01",
            "profile": "config/pipeline.json",
            "oos_spend_confirmed": True,
            "wall_clock_seconds": 1,
        },
    )

    assert response.status_code == 422
    launch.assert_not_called()


def test_drive_refuses_unusable_windows_and_non_config_profile_before_job(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, database, settings = _setup(tmp_path)
    launch = Mock()
    monkeypatch.setattr("rtb.api.routes.jobs.launch_job", launch)
    with db.connect(database) as conn:
        conn.execute(
            "UPDATE campaigns SET train_start_utc='2021-01-01T00:00:00Z', "
            "oos_start_utc='2021-03-01T00:00:00Z'"
        )
        conn.commit()
    outside = Path(settings.pipeline_profile_root) / "profiles" / "pipeline.json"
    outside.parent.mkdir()
    outside.write_text(
        (Path(settings.pipeline_profile_root) / "config" / "pipeline.json").read_text(),
        encoding="utf-8",
    )

    readiness = client.get(
        "/candidates/cand-one/readiness",
        params={"terminal_id": "research_01", "profile": "config/pipeline.json"},
    )
    incompatible = client.post(
        "/candidates/cand-one/drive",
        json={
            "terminal_id": "research_01", "profile": "config/pipeline.json",
            "oos_spend_confirmed": True,
        },
    )
    misplaced = client.post(
        "/candidates/cand-one/drive",
        json={
            "terminal_id": "research_01", "profile": "profiles/pipeline.json",
            "oos_spend_confirmed": True,
        },
    )

    assert readiness.status_code == 200
    assert readiness.json()["ready"] is False
    assert any("computed fold length" in item for item in readiness.json()["blockers"])
    assert incompatible.status_code == 422
    assert "computed fold length" in incompatible.json()["detail"]
    assert misplaced.status_code == 422
    assert misplaced.json()["detail"] == (
        "invalid profile: pipeline config location is missing or ambiguous"
    )
    launch.assert_not_called()
    with db.connect(database) as conn:
        assert conn.execute("SELECT COUNT(*) FROM operator_jobs").fetchone()[0] == 0


def test_profile_bound_drive_refuses_missing_true_walk_forward_before_launch(
    tmp_path: Path, monkeypatch
) -> None:
    client, _database, settings = _setup(tmp_path)
    profile = dict(_PROFILE)
    profile.pop("true_walk_forward")
    (Path(settings.pipeline_profile_root) / "config" / "pipeline.json").write_text(
        json.dumps(profile), encoding="utf-8"
    )
    launch = Mock()
    monkeypatch.setattr("rtb.api.routes.jobs.launch_job", launch)

    response = client.post(
        "/candidates/cand-one/drive",
        json={
            "terminal_id": "research_01",
            "profile": "config/pipeline.json",
            "oos_spend_confirmed": True,
        },
    )

    assert response.status_code == 422
    assert response.json()["detail"] == (
        "profile-bound campaign requires true_walk_forward configuration"
    )
    launch.assert_not_called()


@pytest.mark.parametrize("symbol", ["EURUSD", "GBPJPY"])
def test_profile_bound_drive_creates_local_authority_and_launches(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, symbol: str
) -> None:
    client, database, _settings = _setup(tmp_path, symbol=symbol)
    monkeypatch.delenv("RTB_PROFESSIONAL_EVIDENCE_KEY", raising=False)
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    launch = Mock()
    monkeypatch.setattr("rtb.api.routes.jobs.launch_job", launch)

    response = client.post(
        "/candidates/cand-one/drive",
        json={
            "terminal_id": "research_01",
            "profile": "config/pipeline.json",
            "oos_spend_confirmed": True,
        },
    )

    assert response.status_code == 202
    launch.assert_called_once()
    assert (
        tmp_path / "RTB-MT5" / "professional-evidence-authority-v1.json"
    ).is_file()
    with db.connect(database) as conn:
        assert conn.execute("SELECT COUNT(*) FROM operator_jobs").fetchone()[0] == 1


def test_readiness_and_drive_accept_profile_json_integer_policy_radius(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The API-created string pin and file JSON integer share one model
    boundary before readiness and drive make their immutable comparison."""
    client, _database, settings = _setup(tmp_path)
    profile_path = Path(settings.pipeline_profile_root) / "config" / "pipeline.json"
    profile = json.loads(profile_path.read_text(encoding="utf-8"))
    profile["optimization"]["promotion_plateau_radius"] = 1
    profile_path.write_text(json.dumps(profile), encoding="utf-8")
    monkeypatch.setattr("rtb.api.routes.workflow.list_terminal_processes", lambda: ())
    monkeypatch.delenv("RTB_PROFESSIONAL_EVIDENCE_KEY", raising=False)
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    launch = Mock()
    monkeypatch.setattr("rtb.api.routes.jobs.launch_job", launch)

    readiness = client.get(
        "/candidates/cand-one/readiness",
        params={"terminal_id": "research_01", "profile": "config/pipeline.json"},
    )
    drive = client.post(
        "/candidates/cand-one/drive",
        json={
            "terminal_id": "research_01",
            "profile": "config/pipeline.json",
            "oos_spend_confirmed": True,
        },
    )

    assert readiness.status_code == 200
    assert "pipeline profile does not match the campaign's immutable pin" not in readiness.json()[
        "blockers"
    ]
    assert drive.status_code == 202
    launch.assert_called_once()


@pytest.mark.parametrize("contents", ("{", "[]"))
def test_staged_execution_refuses_invalid_profile_before_job_or_worker(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, contents: str,
) -> None:
    client, database, settings = _setup(tmp_path)
    launch = Mock()
    monkeypatch.setattr("rtb.api.routes.jobs.launch_job", launch)
    profile = Path(settings.pipeline_profile_root) / "config" / "pipeline.json"
    profile.write_text(contents, encoding="utf-8")

    response = client.post("/candidates/cand-one/staged-executions", json={
        "dispatch_id": "d" * 64, "terminal_id": "research_01",
        "profile": "config/pipeline.json", "wall_clock_seconds": 600,
        "idempotency_key": "invalid-staged-profile",
    })

    assert response.status_code == 422
    launch.assert_not_called()
    with db.connect(database) as conn:
        assert conn.execute("SELECT COUNT(*) FROM operator_jobs").fetchone()[0] == 0


@pytest.mark.parametrize("reason", ["missing", "mismatched"])
def test_staged_execution_refuses_campaign_policy_before_job_creation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, reason: str,
) -> None:
    client, database, _settings = _setup(tmp_path)
    launch = Mock()
    monkeypatch.setattr("rtb.api.routes.jobs.launch_job", launch)
    monkeypatch.setattr(
        "rtb.operator_jobs.staged.require_campaign_execution_fidelity",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(ValueError(f"campaign policy is {reason}")),
        raising=False,
    )

    response = client.post("/candidates/cand-one/staged-executions", json={
        "dispatch_id": "d" * 64, "terminal_id": "research_01",
        "profile": "config/pipeline.json", "wall_clock_seconds": 600,
        "idempotency_key": f"staged-policy-{reason}",
    })

    assert response.status_code == 409
    launch.assert_not_called()
    with db.connect(database) as conn:
        assert conn.execute("SELECT COUNT(*) FROM operator_jobs").fetchone()[0] == 0


def test_staged_execution_submission_is_durable_idempotent_and_queryable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, database, _settings = _setup(tmp_path)
    launch = Mock()
    monkeypatch.setattr("rtb.api.routes.jobs.launch_job", launch)
    body = {
        "dispatch_id": "d" * 64, "terminal_id": "research_01",
        "profile": "config/pipeline.json", "wall_clock_seconds": 600,
        "idempotency_key": "exact-staged-once",
    }
    first = client.post("/candidates/cand-one/staged-executions", json=body)
    replay = client.post("/candidates/cand-one/staged-executions", json=body)
    assert first.status_code == replay.status_code == 202
    assert replay.json()["job_id"] == first.json()["job_id"]
    assert first.json()["kind"] == "staged_execution"
    assert first.json()["deadline_at_utc"] is not None
    assert first.json()["heartbeat_at_utc"] is None
    launch.assert_called_once()
    observed = client.get(f"/operator-jobs/{first.json()['job_id']}")
    assert (observed.status_code, observed.json()["idempotency_key"]) == (200, "exact-staged-once")
    conn = db.connect(database)
    try:
        job = OperatorJobRepository(conn).get(first.json()["job_id"])
        assert (job.request_public_id, job.action) == ("d" * 64, "staged_execution")
        assert "--owned-worker" in job.arguments
    finally:
        conn.close()


def test_repeated_job_get_is_passive_for_a_live_owned_job(tmp_path: Path, monkeypatch) -> None:
    client, database, _settings = _setup(tmp_path)
    monkeypatch.setattr("rtb.api.routes.jobs.launch_job", Mock())
    monkeypatch.setattr(
        "rtb.operator_jobs.supervisor.OwnedProcessLauncher.owner_exists", lambda *_: True,
    )
    created = client.post(
        "/candidates/cand-one/drive",
        json={
            "terminal_id": "research_01", "profile": "config/pipeline.json",
            "oos_spend_confirmed": True,
        },
    )

    first = client.get(f"/operator-jobs/{created.json()['job_id']}")
    second = client.get(f"/operator-jobs/{created.json()['job_id']}")

    assert first.status_code == second.status_code == 200
    assert first.json()["state"] == second.json()["state"] == "queued"
    assert first.json()["error"] is None
    assert second.json()["error"] is None
    with db.connect(database) as conn:
        assert OperatorJobRepository(conn).get(created.json()["job_id"]).error is None


def test_detail_get_is_passive_for_finished_and_startup_reconciled_lost_jobs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, database, _settings = _setup(tmp_path)
    monkeypatch.setattr("rtb.api.routes.jobs.launch_job", Mock())
    first = client.post(
        "/candidates/cand-one/drive",
        json={
            "terminal_id": "research_01",
            "profile": "config/pipeline.json",
            "oos_spend_confirmed": True,
        },
    )
    with db.connect(database) as conn:
        OperatorJobRepository(conn).finish(
            first.json()["job_id"], state="succeeded", exit_code=0, stdout="complete", stderr=""
        )
    finished = client.get(f"/operator-jobs/{first.json()['job_id']}")

    with db.connect(database) as conn:
        repository = OperatorJobRepository(conn)
        lost_job = repository.create(
            kind="drive",
            candidate_public_id="cand-lost",
            campaign_public_id="20260813-flow-one",
            terminal_id="research_01",
            arguments=("python",),
            deadline_at_utc="2099-01-01T00:00:00Z",
        )
    monkeypatch.setattr(
        "rtb.operator_jobs.supervisor.OwnedProcessLauncher.owner_exists", lambda *_: False,
    )
    reconcile_running_jobs(database)
    lost_readback = client.get(f"/operator-jobs/{lost_job.id}")

    assert finished.json()["state"] == "succeeded"
    assert lost_readback.json()["state"] == "lost"
    with db.connect(database) as conn:
        assert OperatorJobRepository(conn).get(lost_job.id).state == "lost"


def test_get_does_not_reconcile_a_locally_launching_job_as_lost(
    tmp_path: Path, monkeypatch
) -> None:
    client, database, _settings = _setup(tmp_path)
    launch_entered = Event()
    allow_handoff = Event()
    launch_finished = Event()

    def paused_handoff(_self, db_path: Path, job_id: str, token: str) -> None:
        launch_entered.set()
        assert allow_handoff.wait(5)
        conn = db.connect(db_path)
        try:
            repository = OperatorJobRepository(conn)
            assert repository.acknowledge_owner_handoff(job_id, token)
            repository.finish(job_id, state="succeeded", exit_code=0, stdout="complete", stderr="")
        finally:
            conn.close()
            launch_finished.set()

    monkeypatch.setattr(
        "rtb.operator_jobs.supervisor.DetachedOwnerLauncher.handoff", paused_handoff
    )
    request = {
        "terminal_id": "research_01",
        "profile": "config/pipeline.json",
        "oos_spend_confirmed": True,
    }

    response: dict[str, object] = {}

    def post_drive() -> None:
        response["first"] = client.post("/candidates/cand-one/drive", json=request)

    requester = Thread(target=post_drive)
    requester.start()
    assert launch_entered.wait(5)
    conn = db.connect(database)
    try:
        job_id = OperatorJobRepository(conn).active()[0].id
    finally:
        conn.close()
    try:
        observed = client.get(f"/operator-jobs/{job_id}")
        duplicate = client.post("/candidates/cand-one/drive", json=request)

        assert observed.status_code == 200
        assert observed.json()["state"] == "queued"
        assert duplicate.status_code == 202
        assert duplicate.json()["job_id"] == job_id
    finally:
        allow_handoff.set()
    requester.join(5)
    assert not requester.is_alive()
    first = response["first"]
    assert first.status_code == 202
    assert launch_finished.wait(5)
    conn = db.connect(database)
    try:
        assert OperatorJobRepository(conn).get(job_id).state == "succeeded"
    finally:
        conn.close()


@pytest.mark.parametrize(("field", "value"), [("symbol", " EURUSD"), ("timeframe", "H1 ")])
def test_campaign_rejects_instrument_whitespace_before_insert(
    tmp_path: Path,
    field: str,
    value: str,
) -> None:
    client, database, _settings = _setup(tmp_path)
    body = _campaign_body("20260814-whitespace")
    body[field] = value

    assert client.post("/campaigns", json=body).status_code == 422
    conn = db.connect(database)
    try:
        assert conn.execute("SELECT COUNT(*) FROM campaigns").fetchone()[0] == 1
        assert (
            conn.execute(
                "SELECT COUNT(*) FROM campaigns WHERE campaign_id='20260814-whitespace'"
            ).fetchone()[0]
            == 0
        )
    finally:
        conn.close()


def test_lifespan_releases_database_mutex_when_owned_shutdown_fails(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _client, _database, settings = _setup(tmp_path)
    closed: list[bool] = []

    class Mutex:
        def __init__(self, _path: Path) -> None:
            pass

        def acquire(self) -> None:
            pass

        def close(self) -> None:
            closed.append(True)

    monkeypatch.setattr(api_app, "ApiDatabaseMutex", Mutex)
    monkeypatch.setattr(api_app, "start_accepting_jobs", lambda _path: None)
    monkeypatch.setattr(api_app, "reconcile_running_jobs", lambda _path: None)
    monkeypatch.setattr(
        api_app,
        "shutdown_owned_jobs",
        lambda _path: (_ for _ in ()).throw(RuntimeError("shutdown failed")),
    )

    with pytest.raises(RuntimeError, match="shutdown failed"):
        with TestClient(create_app(settings)):
            pass
    assert closed == [True]


def test_drive_validates_request_before_idempotency_and_reports_conflicts(
    tmp_path: Path, monkeypatch
) -> None:
    client, database, _settings = _setup(tmp_path)
    launch = Mock()
    monkeypatch.setattr("rtb.api.routes.jobs.launch_job", launch)
    request = {
        "terminal_id": "research_01",
        "profile": "config/pipeline.json",
        "oos_spend_confirmed": True,
    }
    first = client.post("/candidates/cand-one/drive", json=request)
    invalid = client.post(
        "/candidates/cand-one/drive", json={**request, "profile": "config/missing.json"}
    )

    conn = db.connect(database)
    try:
        campaign = CampaignRepository(conn).get("20260813-flow-one")
        CandidateRepository(conn).create(
            campaign_id=campaign.id,
            candidate_id="cand-two",
            params_json="{}",
            generation=1,
            parameter_count=1,
            complexity_score=1.0,
            created_at_utc="2026-08-13T00:00:00Z",
        )
        conn.commit()
    finally:
        conn.close()
    terminal_conflict = client.post(
        "/candidates/cand-two/drive", json={**request, "terminal_id": "research_01"}
    )
    campaign_conflict = client.post(
        "/candidates/cand-two/drive", json={**request, "terminal_id": "research_02"}
    )

    assert first.status_code == 202
    assert invalid.status_code == 422
    assert terminal_conflict.status_code == 409
    assert campaign_conflict.status_code == 409
    assert "active drive" in terminal_conflict.json()["detail"]
    assert launch.call_count == 1


def test_authoring_brief_is_bounded_and_writes_no_candidate_or_mql5(tmp_path: Path) -> None:
    client, database, _settings = _setup(tmp_path)
    conn = db.connect(database)
    before = conn.execute("SELECT COUNT(*) FROM candidates").fetchone()[0]
    conn.close()

    response = client.get(
        "/campaigns/20260813-flow-one/authoring-guidance", params={"recipe": "rsi2"}
    )

    assert response.status_code == 200
    assert "check_prior_attempts" in response.json()["brief"]
    missing = [item["label"] for item in response.json()["checklist"] if not item["complete"]]
    assert "Agent MCP session confirmed this campaign with bind_campaign" in missing
    assert response.json()["creates_candidate"] is False
    assert response.json()["authors_mql5"] is False
    conn = db.connect(database)
    try:
        assert conn.execute("SELECT COUNT(*) FROM candidates").fetchone()[0] == before
    finally:
        conn.close()
    assert list(tmp_path.rglob("*.mq5")) == []


def test_export_refuses_unapproved_candidate_without_launch(tmp_path: Path, monkeypatch) -> None:
    client, _database, _settings = _setup(tmp_path)
    launch = Mock()
    monkeypatch.setattr("rtb.api.routes.jobs.launch_job", launch)

    response = client.post("/approved-packages/999/export")

    assert response.status_code == 404
    launch.assert_not_called()


def test_export_queues_only_the_closed_approved_root(tmp_path: Path, monkeypatch) -> None:
    client, database, settings = _setup(tmp_path)
    conn = db.connect(database)
    try:
        package = _setup_approved_package(conn, suffix="workflow_export")
    finally:
        conn.close()
    launch = Mock()
    monkeypatch.setattr("rtb.api.routes.jobs.launch_job", launch)

    response = client.post(f"/approved-packages/{package.id}/export")

    assert response.status_code == 202
    assert response.json()["bundle_root"] == str(Path(settings.approved_root).resolve())
    arguments = launch.call_args.args[2]
    assert arguments[1:3] == ("-m", "rtb.approved")
    assert "--overwrite" not in arguments
    assert arguments[arguments.index("--dest") + 1] == str(Path(settings.approved_root).resolve())


def test_job_api_rejects_unknown_persisted_state_fail_closed(tmp_path: Path) -> None:
    client, database, _settings = _setup(tmp_path)
    conn = db.connect(database)
    try:
        repository = OperatorJobRepository(conn)
        job = repository.create(
            kind="drive",
            candidate_public_id="cand-one",
            campaign_public_id="20260813-flow-one",
            terminal_id="research_01",
            arguments=("python",),
            deadline_at_utc="2099-01-01T00:00:00Z",
        )
        conn.execute("PRAGMA ignore_check_constraints = ON")
        conn.execute("UPDATE operator_jobs SET state='unknown-from-future' WHERE id=?", (job.id,))
        conn.commit()
    finally:
        conn.close()

    response = client.get(f"/operator-jobs/{job.id}")

    assert response.status_code == 500
    assert response.json() == {"detail": "operator job record has an invalid domain value"}


def test_drive_normalizes_server_owned_relative_paths_before_launch(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.chdir(tmp_path)
    client, _database, _settings = _setup(tmp_path, relative_settings=True)
    launch = Mock()
    monkeypatch.setattr("rtb.api.routes.jobs.launch_job", launch)

    response = client.post(
        "/candidates/cand-one/drive",
        json={
            "terminal_id": "research_01",
            "profile": "config/pipeline.json",
            "oos_spend_confirmed": True,
        },
    )

    assert response.status_code == 202, response.text
    launch_db, _job_id, arguments = launch.call_args.args
    assert launch_db.is_absolute()
    assert "--workspace-root" not in arguments
    for flag in ("--db", "--registry", "--config", "--tick-pin-terminal-dir"):
        assert Path(arguments[arguments.index(flag) + 1]).is_absolute()


def test_drive_idempotency_survives_completion_and_refuses_subject_change(
    tmp_path: Path, monkeypatch
) -> None:
    client, database, _settings = _setup(tmp_path)
    monkeypatch.setattr("rtb.api.routes.jobs.launch_job", Mock())
    body = {
        "terminal_id": "research_01",
        "profile": "config/pipeline.json",
        "oos_spend_confirmed": True,
        "idempotency_key": "durable-drive-intent",
    }
    first = client.post("/candidates/cand-one/drive", json=body)
    conn = db.connect(database)
    try:
        OperatorJobRepository(conn).finish(
            first.json()["job_id"],
            state="succeeded",
            exit_code=0,
            stdout="complete",
            stderr="",
        )
        campaign = CampaignRepository(conn).get("20260813-flow-one")
        CandidateRepository(conn).create(
            campaign_id=campaign.id,
            candidate_id="cand-idempotency-conflict",
            params_json="{}",
            generation=1,
            parameter_count=1,
            complexity_score=1.0,
            created_at_utc="2026-08-14T00:00:00Z",
        )
        conn.execute(
            "UPDATE campaigns SET created_at_utc='2000-01-01T00:00:00Z' "
            "WHERE campaign_id='20260813-flow-one'"
        )
        conn.commit()
    finally:
        conn.close()

    retry = client.post("/candidates/cand-one/drive", json=body)
    conflict = client.post(
        "/candidates/cand-idempotency-conflict/drive",
        json={**body, "terminal_id": "research_02"},
    )

    assert retry.status_code == 202
    assert retry.json()["job_id"] == first.json()["job_id"]
    assert retry.json()["deadline_at_utc"] == first.json()["deadline_at_utc"]
    assert retry.json()["action"] == "drive"
    assert retry.json()["idempotency_key"] == "durable-drive-intent"
    assert conflict.status_code == 409
    assert "different action or subject" in conflict.json()["detail"]


@pytest.mark.parametrize("symbol", ["EURUSD", "USDJPY"])
def test_failed_drive_recovery_replaces_once_without_rewriting_evidence(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, symbol: str,
) -> None:
    client, database, _settings = _setup(tmp_path, symbol=symbol)
    launch = Mock()
    monkeypatch.setattr("rtb.api.routes.jobs.launch_job", launch)
    monkeypatch.setattr(
        "rtb.owned_process.OwnedProcessLauncher.owner_exists", lambda *_: False,
    )
    first = client.post(
        "/candidates/cand-one/drive",
        json={
            "terminal_id": "research_01", "profile": "config/pipeline.json",
            "oos_spend_confirmed": True, "idempotency_key": f"failed-{symbol}",
        },
    )
    assert first.status_code == 202
    with db.connect(database) as conn:
        OperatorJobRepository(conn).finish(
            first.json()["job_id"], state="failed", exit_code=1,
            stdout="original stdout", stderr="original stderr", error="failure",
        )
        before = conn.execute("SELECT COUNT(*) FROM oos_results").fetchone()[0]
    recovery_request = {
        "idempotency_key": f"recovery-{symbol}",
        "authority_expires_at_utc": "2099-01-01T00:00:00Z",
    }
    recovery_headers = {"Authorization": "Bearer test-operator-token"}
    recovery_path = f"/operator-jobs/{first.json()['job_id']}/recover"
    recovered = client.post(recovery_path, json=recovery_request, headers=recovery_headers)
    replay = client.post(recovery_path, json=recovery_request, headers=recovery_headers)
    assert recovered.status_code == replay.status_code == 202
    assert recovered.json()["job_id"] == replay.json()["job_id"] != first.json()["job_id"]
    assert recovered.json()["deadline_at_utc"] == first.json()["deadline_at_utc"]
    assert recovered.json()["recovery"]["predecessor_job_id"] == first.json()["job_id"]
    readback = client.get(f"/operator-jobs/{recovered.json()['job_id']}")
    assert readback.json()["recovery"] == recovered.json()["recovery"]
    with db.connect(database) as conn:
        original = OperatorJobRepository(conn).get(first.json()["job_id"])
        successor = OperatorJobRepository(conn).get(recovered.json()["job_id"])
        assert (original.stdout, original.stderr, original.error) == (
            "original stdout", "original stderr", "failure"
        )
        assert (successor.arguments, successor.deadline_at_utc) == (
            original.arguments, original.deadline_at_utc
        )
        assert conn.execute("SELECT COUNT(*) FROM drive_recoveries").fetchone() == (1,)
        assert conn.execute("SELECT COUNT(*) FROM oos_results").fetchone()[0] == before
    assert launch.call_count == 2


def test_public_mission_technical_recovery_replays_after_fresh_app_without_relaunch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The public route keeps a mission technical retry atomically idempotent."""
    client, database, settings = _setup(tmp_path)
    launch = Mock()
    monkeypatch.setattr("rtb.api.routes.jobs.launch_job", launch)
    monkeypatch.setattr("rtb.owned_process.OwnedProcessLauncher.owner_exists", lambda *_: False)
    with db.connect(database) as conn:
        candidate = CandidateRepository(conn).get("cand-one")
        mission_id = _authorize_existing_campaign_mission(conn, candidate.campaign_id)
    admitted = client.post(
        "/candidates/cand-one/drive",
        json={
            "terminal_id": "research_01", "profile": "config/pipeline.json",
            "oos_spend_confirmed": True, "mission_id": mission_id,
            "idempotency_key": "mission-technical-initial",
        },
    )
    assert admitted.status_code == 202, admitted.text
    predecessor_id = admitted.json()["job_id"]
    with db.connect(database) as conn:
        candidate = CandidateRepository(conn).get("cand-one")
        # This fixture needs the persisted continuation shape, not the screening
        # engine; the route under test only receives that already-authorized job.
        conn.execute("DROP TRIGGER screening_decisions_owned_candidate")
        conn.execute(
            "INSERT INTO screening_decisions("
            "candidate_id,campaign_id,decision,actor,recorded_at_utc) "
            "VALUES(?,?, 'continue','fixture','2026-08-14T00:00:00Z')",
            (candidate.id, candidate.campaign_id),
        )
        MissionRepository(conn).bind_native_continuation_drive(
            mission_id, candidate_id=candidate.id, campaign_id=candidate.campaign_id,
            operator_job_id=predecessor_id,
        )
        OperatorJobRepository(conn).finish(
            predecessor_id, state="failed", exit_code=1, stdout="", stderr="",
        )
        coordinator = MissionCoordinator(conn)
        assert coordinator.derive_native_outcome(mission_id).state is MissionState.NEEDS_DECISION
        authorization_before = MissionRepository(conn).get(mission_id).authorization_json

    request = {
        "idempotency_key": "mission-technical-recovery",
        "authority_expires_at_utc": "2099-01-01T00:00:00Z",
    }
    headers = {"Authorization": "Bearer test-operator-token"}
    path = f"/operator-jobs/{predecessor_id}/recover"
    first = client.post(path, json=request, headers=headers)
    assert first.status_code == 202, first.text
    successor_id = first.json()["job_id"]
    with db.connect(database) as conn:
        assert MissionRepository(conn).get(mission_id).state is MissionState.ACTIVE
        assert MissionRepository(conn).get(mission_id).authorization_json == authorization_before
        assert conn.execute(
            "SELECT actor FROM unattended_mission_technical_recovery_authorities"
        ).fetchone() == ("authenticated-operator",)
        assert conn.execute(
            "SELECT kind FROM unattended_mission_budget_reservations WHERE mission_id=? "
            "AND logical_subject=? ORDER BY kind", (mission_id, successor_id),
        ).fetchall() == [("DRIVE_ADMISSION",), ("TRANSIENT_RETRY",)]
        before = {
            table: conn.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
            for table in (
                "operator_jobs", "drive_recoveries", "unattended_mission_effects",
                "unattended_mission_transitions",
                "unattended_mission_technical_recovery_authorities",
                "unattended_mission_budget_reservations",
            )
        }

    fresh_client = TestClient(create_app(settings), base_url="http://127.0.0.1")
    replay = fresh_client.post(path, json=request, headers=headers)
    assert replay.status_code == 202, replay.text
    assert replay.json()["job_id"] == successor_id
    assert launch.call_count == 2  # initial admission plus exactly one recovery launch
    with db.connect(database) as conn:
        after = {
            table: conn.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
            for table in before
        }
        assert after == before

    conflict = fresh_client.post(
        path,
        json={**request, "authority_expires_at_utc": "2098-01-01T00:00:00Z"},
        headers=headers,
    )
    assert conflict.status_code == 409
    with db.connect(database) as conn:
        assert {
            table: conn.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
            for table in before
        } == before


def test_public_drive_recovery_requires_authenticated_operator_principal(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Recovery authority is attributed by the API principal, never request JSON."""
    client, database, _settings = _setup(tmp_path)
    monkeypatch.setattr("rtb.api.routes.jobs.launch_job", Mock())
    monkeypatch.setattr("rtb.owned_process.OwnedProcessLauncher.owner_exists", lambda *_: False)
    admitted = client.post(
        "/candidates/cand-one/drive",
        json={
            "terminal_id": "research_01", "profile": "config/pipeline.json",
            "oos_spend_confirmed": True,
        },
    )
    assert admitted.status_code == 202
    with db.connect(database) as conn:
        OperatorJobRepository(conn).finish(
            admitted.json()["job_id"], state="failed", exit_code=1, stdout="", stderr=""
        )

    response = client.post(
        f"/operator-jobs/{admitted.json()['job_id']}/recover",
        json={
            "idempotency_key": "recovery-auth",
            "authority_expires_at_utc": "2099-01-01T00:00:00Z",
        },
    )

    assert response.status_code == 401


def test_failed_drive_recovery_refuses_pre_sha_or_drifted_profile_before_mutation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, database, settings = _setup(tmp_path)
    launch = Mock()
    monkeypatch.setattr("rtb.api.routes.jobs.launch_job", launch)
    monkeypatch.setattr("rtb.owned_process.OwnedProcessLauncher.owner_exists", lambda *_: False)
    admitted = client.post(
        "/candidates/cand-one/drive",
        json={
            "terminal_id": "research_01",
            "profile": "config/pipeline.json",
            "oos_spend_confirmed": True,
        },
    )
    assert admitted.status_code == 202
    with db.connect(database) as conn:
        repository = OperatorJobRepository(conn)
        repository.finish(
            admitted.json()["job_id"], state="failed", exit_code=1, stdout="", stderr=""
        )
        before_jobs = conn.execute("SELECT COUNT(*) FROM operator_jobs").fetchone()[0]
        before_recoveries = conn.execute("SELECT COUNT(*) FROM drive_recoveries").fetchone()[0]
    profile_path = Path(settings.pipeline_profile_root) / "config" / "pipeline.json"
    profile_path.write_text("{}", encoding="utf-8")

    response = client.post(
        f"/operator-jobs/{admitted.json()['job_id']}/recover",
        json={
            "idempotency_key": "drifted-profile",
            "authority_expires_at_utc": "2099-01-01T00:00:00Z",
        },
        headers={"Authorization": "Bearer test-operator-token"},
    )

    assert response.status_code == 409
    assert "profile is unavailable or invalid" in response.json()["detail"]
    assert launch.call_count == 1
    with db.connect(database) as conn:
        assert conn.execute("SELECT COUNT(*) FROM operator_jobs").fetchone()[0] == before_jobs
        assert (
            conn.execute("SELECT COUNT(*) FROM drive_recoveries").fetchone()[0]
            == before_recoveries
        )


def test_failed_drive_recovery_refuses_pre_sha_evidence_without_mutation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, database, _settings = _setup(tmp_path)
    launch = Mock()
    monkeypatch.setattr("rtb.api.routes.jobs.launch_job", launch)
    admitted = client.post(
        "/candidates/cand-one/drive",
        json={
            "terminal_id": "research_01",
            "profile": "config/pipeline.json",
            "oos_spend_confirmed": True,
        },
    )
    assert admitted.status_code == 202
    with db.connect(database) as conn:
        repository = OperatorJobRepository(conn)
        original = repository.get(admitted.json()["job_id"])
        repository.finish(original.id, state="failed", exit_code=1, stdout="", stderr="")
        arguments = list(original.arguments)
        sha_index = arguments.index("--profile-sha256")
        del arguments[sha_index:sha_index + 2]
        legacy = repository.create(
            kind="drive",
            candidate_public_id=original.candidate_public_id,
            campaign_public_id=original.campaign_public_id,
            terminal_id=original.terminal_id,
            arguments=tuple(arguments),
            intent_sha256="b" * 64,
            deadline_at_utc=original.deadline_at_utc,
        )
        repository.finish(legacy.id, state="failed", exit_code=1, stdout="", stderr="")
        before_jobs = conn.execute("SELECT COUNT(*) FROM operator_jobs").fetchone()[0]

    response = client.post(
        f"/operator-jobs/{legacy.id}/recover",
        json={
            "idempotency_key": "legacy-profile",
            "authority_expires_at_utc": "2099-01-01T00:00:00Z",
        },
        headers={"Authorization": "Bearer test-operator-token"},
    )

    assert response.status_code == 409
    assert "pre-SHA" in response.json()["detail"]
    assert launch.call_count == 1
    with db.connect(database) as conn:
        assert conn.execute("SELECT COUNT(*) FROM operator_jobs").fetchone()[0] == before_jobs
        assert conn.execute("SELECT COUNT(*) FROM drive_recoveries").fetchone()[0] == 0


def test_failed_drive_recovery_refuses_a_persisted_owned_tree(tmp_path: Path, monkeypatch) -> None:
    client, database, _settings = _setup(tmp_path)
    launch = Mock()
    monkeypatch.setattr("rtb.api.routes.jobs.launch_job", launch)
    first = client.post(
        "/candidates/cand-one/drive",
        json={"terminal_id": "research_01", "profile": "config/pipeline.json",
              "oos_spend_confirmed": True},
    )
    with db.connect(database) as conn:
        OperatorJobRepository(conn).finish(
            first.json()["job_id"], state="failed", exit_code=1, stdout="", stderr="",
        )
    monkeypatch.setattr("rtb.owned_process.OwnedProcessLauncher.owner_exists", lambda *_: True)
    response = client.post(
        f"/operator-jobs/{first.json()['job_id']}/recover",
        json={
            "idempotency_key": "owned-tree",
            "authority_expires_at_utc": "2099-01-01T00:00:00Z",
        },
        headers={"Authorization": "Bearer test-operator-token"},
    )
    assert response.status_code == 409
    assert "still active" in response.json()["detail"]
    assert launch.call_count == 1


def test_api_entrypoint_loads_operator_decision_principal_only_from_environment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("RTB_OPERATOR_DECISION_ACTOR", "production-operator")
    monkeypatch.setenv("RTB_OPERATOR_DECISION_TOKEN", "production-secret")

    assert api_main._operator_decision_settings_from_environment() == {
        "operator_decision_actor": "production-operator",
        "operator_decision_token": "production-secret",
    }
    monkeypatch.delenv("RTB_OPERATOR_DECISION_TOKEN")
    with pytest.raises(SystemExit, match="configure both"):
        api_main._operator_decision_settings_from_environment()


def test_tick_divergence_decision_is_candidate_scoped_and_exactly_idempotent(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("RTB_PROFESSIONAL_EVIDENCE_KEY", "ab" * 32)
    client, database, _settings = _setup(tmp_path)
    material = {
        "source_evidence": {},
        "divergence": {
            "net_profit_fraction": None,
            "gross_profit_fraction": None,
            "gross_loss_fraction": None,
        },
        "exposure": [{"divergent_day": "2021-06-01", "no_exposure": False}],
    }
    with db.connect(database) as conn:
        candidate = CandidateRepository(conn).get("cand-one")
        reservation = dataclasses.replace(_DEFAULT_RESERVATION, candidate_id="cand-one")
        receipt = _receipt(
            reservation_identity=reservation,
            post_run_evidence=dataclasses.replace(
                _DEFAULT_POST_RUN_EVIDENCE,
                reservation_sha256=reservation.canonical_sha256(),
            ),
        )
        attempts = ProfessionalAttemptRepository(conn)
        attempt = attempts.reserve(
            candidate_id=candidate.id,
            stage="causality",
            ordinal=1,
            identity=reservation,
            dispatched_at_utc="2026-08-14T00:00:00Z",
        )
        attempts.claim_execution_durable(
            attempt.attempt_id,
            claim_token="d" * 64,
            claimed_at_utc="2026-08-14T00:00:01Z",
        )
        outcome = json.dumps(
            {"market_divergence": material, "status": "completed"},
            sort_keys=True,
            separators=(",", ":"),
        )
        attempts.commit(
            attempt.attempt_id,
            outcome_json=outcome,
            verdict="PASS",
            receipt=receipt,
            committed_at_utc="2026-08-14T00:00:03Z",
            execution_claim_token="d" * 64,
        )
        payload = {
            "attempt_id": attempt.attempt_id,
            "candidate_id": candidate.id,
            "divergence": material["divergence"],
            "exposure": material["exposure"],
            "source_evidence": material["source_evidence"],
            "stage": "causality",
            "ordinal": 1,
        }
        canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"))
        incident_id = conn.execute(
            "INSERT INTO divergence_incidents "
            "(candidate_id,professional_attempt_id,stage,ordinal,source_evidence_json,"
            "receipt_sha256,divergence_json,exposure_json,is_oos,status,"
            "payload_sha256,recorded_at_utc) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?) RETURNING id",
            (
                candidate.id,
                attempt.attempt_id,
                "causality",
                1,
                "{}",
                receipt.canonical_sha256(),
                json.dumps(material["divergence"], separators=(",", ":")),
                json.dumps(material["exposure"], separators=(",", ":")),
                0,
                "pending",
                hashlib.sha256(canonical.encode()).hexdigest(),
                "2026-08-20T00:00:00Z",
            ),
        ).fetchone()[0]
        conn.commit()
    body = {
        "decision": "continue",
        "justification": "reviewed conservative upper bound",
    }
    headers = {"Authorization": "Bearer test-operator-token"}
    path = f"/candidates/cand-one/tick-divergences/{incident_id}/decision"

    first = client.post(path, json=body, headers=headers)
    replay = client.post(path, json=body, headers=headers)
    conflict = client.post(path, json={**body, "decision": "reject"}, headers=headers)

    assert first.status_code == replay.status_code == 200
    assert first.json() == {
        "incident_id": incident_id,
        "decision": "continue",
        "disposition": "resumable",
        "actionable": False,
    }
    assert conflict.status_code == 409
    with db.connect(database) as conn:
        actor, request_identity = conn.execute(
            "SELECT actor, request_identity FROM divergence_decisions WHERE incident_id=?",
            (incident_id,),
        ).fetchone()
    assert actor == "authenticated-operator"
    assert request_identity == hashlib.sha256(
        f"authenticated-operator:{incident_id}".encode()
    ).hexdigest()
    assert client.post(path, json={**body, "actor": " "}, headers=headers).status_code == 422
    assert client.post(path, json=body).status_code == 401
    assert client.post(
        f"/candidates/cand-one/tick-divergences/{incident_id + 1}/decision",
        json=body, headers=headers
    ).status_code == 404


def test_screening_decision_persists_only_server_owned_idempotent_checkpoint_action(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, database, _settings = _setup(tmp_path)
    with db.connect(database) as conn:
        candidate, _campaign, _strategy, _configs = _setup_persisted_m1_robustness_for_screening(
            conn, monkeypatch, name="api_screening", screening_opt_in=True
        )
    path = f"/candidates/{candidate.candidate_id}/screening/decision"
    headers = {"Authorization": "Bearer test-operator-token"}
    body = {"decision": "continue"}

    assert client.post(path, json=body).status_code == 401
    assert client.post(
        path, json={**body, "actor": "client"}, headers=headers
    ).status_code == 422
    assert client.post(
        path, json={**body, "candidate_id": "wrong-candidate"}, headers=headers
    ).status_code == 422

    first = client.post(path, json=body, headers=headers)
    replay = client.post(path, json=body, headers=headers)
    conflict = client.post(path, json={"decision": "reject"}, headers=headers)

    assert first.status_code == replay.status_code == 200
    assert first.json() == replay.json() == {
        "candidate_id": candidate.candidate_id,
        "decision": "continue",
        "disposition": "resumable",
    }
    assert conflict.status_code == 409
    with db.connect(database) as conn:
        stored_candidate = CandidateRepository(conn).get(candidate.candidate_id)
        decision = conn.execute(
            "SELECT candidate_id,campaign_id,decision,actor FROM screening_decisions"
        ).fetchone()
        assert decision == (
            stored_candidate.id,
            stored_candidate.campaign_id,
            "continue",
            "authenticated-operator",
        )
        assert CandidateRepository(conn).get(candidate.candidate_id).state == "OPTIMIZED"
    checkpoint_tmp = tmp_path / "before-checkpoint"
    checkpoint_tmp.mkdir()
    client, database, _settings = _setup(checkpoint_tmp, screening_opt_in=True)
    path = "/candidates/cand-one/screening/decision"
    headers = {"Authorization": "Bearer test-operator-token"}

    assert client.post(path, json={"decision": "continue"}).status_code == 401
    response = client.post(path, json={"decision": "continue"}, headers=headers)
    missing = client.post(
        "/candidates/missing/screening/decision", json={"decision": "continue"}, headers=headers
    )

    assert response.status_code == 409
    assert missing.status_code == 404
    with db.connect(database) as conn:
        assert conn.execute("SELECT COUNT(*) FROM screening_decisions").fetchone()[0] == 0
        assert CandidateRepository(conn).get("cand-one").state == "IDEA"


def test_mission_screening_pause_continues_through_a_distinct_public_drive(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A screened mission pauses cleanly, then continues from its committed M1 evidence."""
    client, database, _settings = _setup(tmp_path, screening_opt_in=True)
    launch = Mock()
    monkeypatch.setattr("rtb.api.routes.jobs.launch_job", launch)
    with db.connect(database) as conn:
        candidate = CandidateRepository(conn).get("cand-one")
        mission_id = _authorize_existing_campaign_mission(
            conn, candidate.campaign_id, drive_admissions=2
        )
    initial = {        "terminal_id": "research_01", "profile": "config/pipeline.json",
        "oos_spend_confirmed": False, "mission_id": mission_id,
        "idempotency_key": "screening-initial-drive",
    }
    first = client.post("/candidates/cand-one/drive", json=initial)
    assert first.status_code == 202
    first_job_id = first.json()["job_id"]
    with db.connect(database) as conn:
        coordinator = MissionCoordinator(conn)
        coordinator.acknowledge_effect(mission_id, "mission-pipeline", "e" * 64)
        coordinator.advance(
            mission_id, MissionAction.PIPELINE_ADMITTED, effect_id="mission-pipeline"
        )
        assert coordinator.progress(mission_id).readiness == "ready_for_pipeline_admission"
    native_pause = json.dumps({
        "kind": "OPERATOR_DECISION_REQUIRED", "exit_code": 0,
        "candidate_id": "cand-one", "campaign_id": "20260813-flow-one",
        "retry_hint": "screening-continue", "divergence_incident_id": None,
        "final_state": "OPTIMIZED", "stopped_at": "OPTIMIZED",
    })
    with db.connect(database) as conn:
        OperatorJobRepository(conn).finish(
            first_job_id, state="succeeded", exit_code=0, stdout=native_pause, stderr=""
        )
        assert (
            MissionCoordinator(conn).derive_native_outcome(mission_id).state
            is MissionState.NEEDS_DECISION
        )
        assert conn.execute("SELECT count(*) FROM professional_stage_attempts").fetchone() == (0,)
        assert conn.execute("SELECT count(*) FROM oos_results").fetchone() == (0,)

    # This public-route fixture simulates only the already-completed human
    # checkpoint; production keeps the robustness-evidence trigger intact.
    with db.connect(database) as conn:
        conn.execute("DROP TRIGGER screening_decisions_owned_candidate")
    decision = client.post(
        "/candidates/cand-one/screening/decision",
        json={"decision": "continue"}, headers={"Authorization": "Bearer test-operator-token"},
    )
    assert decision.status_code == 200
    with db.connect(database) as conn:
        assert MissionCoordinator(conn).progress(mission_id).state is MissionState.ACTIVE

    with db.connect(database) as conn:
        m1_evidence_before = conn.execute(
            "SELECT count(*) FROM backtests"
        ).fetchone()[0]
        model4_evidence_before = conn.execute(
            "SELECT count(*) FROM professional_stage_attempts"
        ).fetchone()[0]
    continuation = {
        **initial, "oos_spend_confirmed": True,
        "idempotency_key": "screening-continuation-drive",
    }
    second = client.post("/candidates/cand-one/drive", json=continuation)
    replay = client.post("/candidates/cand-one/drive", json=continuation)
    assert second.status_code == replay.status_code == 202
    assert second.json()["job_id"] == replay.json()["job_id"] != first_job_id
    with db.connect(database) as conn:
        assert conn.execute(
            "SELECT count(*) FROM unattended_mission_drive_bindings WHERE mission_id=?",
            (mission_id,),
        ).fetchone() == (1,)
        continuation_binding = conn.execute(
            "SELECT predecessor_operator_job_id,continuation_operator_job_id,final_oos_effect_id "
            "FROM unattended_mission_drive_continuations WHERE mission_id=?", (mission_id,)
        ).fetchone()
        assert continuation_binding == (
            first_job_id, second.json()["job_id"], f"mission-final-oos-{second.json()['job_id']}"
        )
        assert conn.execute(
            "SELECT count(*) FROM unattended_mission_budget_reservations "
            "WHERE mission_id=? AND kind='DRIVE_ADMISSION'", (mission_id,)
        ).fetchone() == (2,)
        assert conn.execute(
            "SELECT count(*) FROM unattended_mission_effects "
            "WHERE mission_id=? AND kind='FINAL_OOS'", (mission_id,)
        ).fetchone() == (1,)
        # A continuation starts from the committed screening checkpoint; it
        # creates no additional persisted Model1 or Model4 evidence itself.
        assert conn.execute("SELECT count(*) FROM backtests").fetchone()[0] == m1_evidence_before
        assert conn.execute(
            "SELECT count(*) FROM professional_stage_attempts"
        ).fetchone()[0] == model4_evidence_before
        assert conn.execute("SELECT count(*) FROM oos_results").fetchone() == (0,)
        predecessor = OperatorJobRepository(conn).get(first_job_id)
        successor = OperatorJobRepository(conn).get(second.json()["job_id"])
        assert predecessor.stdout == native_pause
        assert predecessor.id == first_job_id and successor.id == second.json()["job_id"]
    with db.connect(database) as conn:
        # Completion must project the continuation, not re-read predecessor pause stdout.
        OperatorJobRepository(conn).finish(
            second.json()["job_id"], state="succeeded", exit_code=0,
            stdout="continuation-complete", stderr="",
        )
        assert MissionCoordinator(conn).derive_native_outcome(mission_id).state is (
            MissionState.INSUFFICIENT_EVIDENCE
        )
    assert launch.call_count == 2


def test_mission_screening_pause_public_reject_is_terminal_without_continuation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, database, _settings = _setup(tmp_path, screening_opt_in=True)
    launch = Mock()
    monkeypatch.setattr("rtb.api.routes.jobs.launch_job", launch)
    with db.connect(database) as conn:
        candidate = CandidateRepository(conn).get("cand-one")
        mission_id = _authorize_existing_campaign_mission(conn, candidate.campaign_id)
    request = {
        "terminal_id": "research_01", "profile": "config/pipeline.json",
        "oos_spend_confirmed": False, "mission_id": mission_id,
        "idempotency_key": "screening-reject-drive",
    }
    initial = client.post("/candidates/cand-one/drive", json=request)
    assert initial.status_code == 202
    with db.connect(database) as conn:
        OperatorJobRepository(conn).finish(
            initial.json()["job_id"], state="succeeded", exit_code=0,
            stdout=json.dumps({
                "kind": "OPERATOR_DECISION_REQUIRED", "exit_code": 0,
                "candidate_id": "cand-one", "campaign_id": "20260813-flow-one",
                "retry_hint": "screening-continue", "divergence_incident_id": None,
                "final_state": "OPTIMIZED", "stopped_at": "OPTIMIZED",
            }), stderr="",
        )
        assert (
            MissionCoordinator(conn).derive_native_outcome(mission_id).state
            is MissionState.NEEDS_DECISION
        )
        # Test-only simulation of the completed human checkpoint shape.
        conn.execute("DROP TRIGGER screening_decisions_owned_candidate")
    response = client.post(
        "/candidates/cand-one/screening/decision",
        json={"decision": "reject"}, headers={"Authorization": "Bearer test-operator-token"},
    )
    assert response.status_code == 200
    with db.connect(database) as conn:
        assert MissionCoordinator(conn).progress(mission_id).state is MissionState.REJECTED
        assert conn.execute(
            "SELECT count(*) FROM unattended_mission_drive_continuations WHERE mission_id=?",
            (mission_id,),
        ).fetchone() == (0,)
        assert conn.execute("SELECT count(*) FROM professional_stage_attempts").fetchone() == (0,)
        assert conn.execute(
            "SELECT count(*) FROM unattended_mission_effects WHERE kind='FINAL_OOS'"
        ).fetchone() == (0,)
        assert conn.execute("SELECT count(*) FROM funnel_calibration_results").fetchone() == (0,)
    launch.assert_called_once()


def test_admit_candidate_drive_refuses_mismatched_oos_promotion_policy_before_job(
    tmp_path: Path,
) -> None:
    _client, database, settings = _setup(tmp_path)
    profile = tmp_path / "config" / "professional-oos-policy.json"
    profile_data = dict(_PROFILE)
    profile_data["oos_promotion_policy"] = "professional"
    profile.write_text(json.dumps(profile_data), encoding="utf-8")

    with db.connect(database) as conn:
        with pytest.raises(AdmissionInvalidRequestError) as captured:
            admit_candidate_drive(
                conn,
                "cand-one",
                CandidateDriveRequest(
                    terminal_id="research_01",
                    profile="config/professional-oos-policy.json",
                    oos_spend_confirmed=True,
                ),
                registry=load_registry(Path(settings.registry_path)),
                db_path=Path(settings.db_path),
                registry_path=Path(settings.registry_path),
                pipeline_profile_root=tmp_path,
                launch=Mock(),
            )

        assert "persisted none/v1" in str(captured.value)
        assert "supplied professional/v4" in str(captured.value)
        assert conn.execute("SELECT COUNT(*) FROM operator_jobs").fetchone()[0] == 0


def test_drive_attached_or_inventory_failure_refuses_before_persist_or_launch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The durable admission inventory is read-only and precedes job creation."""
    from rtb.operator_jobs import admission
    from rtb.process_inventory import ProcessInfo, ProcessInventoryError

    for index, inventory in enumerate((
        lambda terminal: (ProcessInfo(71, str(terminal), "terminal64.exe", "now"),),
        lambda _terminal: (_ for _ in ()).throw(ProcessInventoryError("unavailable")),
    )):
        root = tmp_path / str(index)
        root.mkdir()
        client, database, settings = _setup(root)
        terminal_path = yaml.safe_load(
            Path(settings.registry_path).read_text()
        )["terminals"][0]["path"]
        calls: list[object] = []

        def read_inventory(
            calls: list[object] = calls, inventory: object = inventory,
            terminal_path: str = terminal_path,
        ) -> object:
            calls.append("read")
            return inventory(terminal_path)  # type: ignore[operator]

        monkeypatch.setattr(admission, "list_terminal_processes", read_inventory)
        launch = Mock()
        monkeypatch.setattr("rtb.api.routes.jobs.launch_job", launch)

        response = client.post("/candidates/cand-one/drive", json={
            "terminal_id": "research_01", "profile": "config/pipeline.json",
            "oos_spend_confirmed": True,
        })

        assert response.status_code in {409, 503}
        assert calls == ["read"]
        launch.assert_not_called()
        with db.connect(database) as conn:
            assert conn.execute("SELECT COUNT(*) FROM operator_jobs").fetchone()[0] == 0
