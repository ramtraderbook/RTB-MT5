"""Disposable professional rehearsal using native services, never synthetic receipts."""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import sqlite3
import sys
import tempfile
import threading
import uuid
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace

from rtb.api.models import RobustnessConfigRequest
from rtb.campaign_scope import required_evaluation_windows
from rtb.orchestrator.bootstrap import load_pipeline_config_file
from rtb.orchestrator.models import PipelineConfigs


@dataclass(frozen=True)
class CampaignPlan:
    scope: SimpleNamespace
    configs: PipelineConfigs
    robustness: RobustnessConfigRequest
    config_path: Path
    candidate_key: str
    windows: tuple[tuple[str, str], ...]


def campaign_plan(root: Path) -> CampaignPlan:
    root = root.resolve()
    key = "isolated-operational-" + uuid.uuid4().hex
    scope = SimpleNamespace(
        campaign_id=key,
        train_start_utc="2020-01-02T00:00:00Z", train_end_utc="2020-02-01T00:00:00Z",
        validation_start_utc="2020-02-01T00:00:00Z", validation_end_utc="2020-03-02T00:00:00Z",
        oos_start_utc="2020-03-02T00:00:00Z", oos_end_utc="2020-04-01T00:00:00Z",
    )
    axis = {"name": "FastPeriod", "step": 1, "n_steps": 1, "min_value": 9, "max_value": 11}
    body = {
        "walk_forward": {"n_folds": 2, "min_fold_days": 30},
        "true_walk_forward": {"mode": "ROLLING", "n_windows": 2,
                              "train_days": 20, "validation_days": 20, "step_days": 20},
        "sensitivity": {"perturbations": [axis], "max_grid_points": 3},
        "optimization": {"axes": [axis], "max_grid_points": 3},
        "monte_carlo": {},
    }
    robustness = RobustnessConfigRequest.model_validate(body)
    body["smoke"] = {"window_days": 7, "min_smoke_trades": 1}
    body["oos_criterion"] = "default"
    path = root / "config" / "pipeline.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(body, indent=2), encoding="utf-8")
    configs = load_pipeline_config_file(path)
    return CampaignPlan(scope, configs, robustness, path, key + "-candidate",
                        required_evaluation_windows(scope, configs))


def run_once(root: Path) -> None:
    """Called only by the explicit real-terminal opt-in test under an owned watchdog."""
    from rtb.campaign_creation import CampaignCreationRequest, create_profile_bound_campaign
    from rtb.mcp import __main__ as mcp
    from rtb.orchestrator import __main__ as cli
    from rtb.orchestrator.autonomous import bind_generated_authority
    from rtb.owned_process import OwnedProcessLauncher
    from rtb.registry.loader import load_registry
    from rtb.storage import db
    from rtb.storage.campaigns import (
        CandidateRepository,
    )
    from rtb.storage.strategy_designs import StrategyDesignRepository
    from rtb.tester.profile_probe import capture_evaluation_manifest_owned, capture_profile
    from tests import test_production_path_integration as fixtures

    assert os.environ.get("RTB_PROFESSIONAL_OPERATIONAL_OPT_IN") == "1"
    root = root.resolve()
    plan = campaign_plan(root)
    evidence = Path(os.environ["RTB_PROFESSIONAL_OPERATIONAL_EVIDENCE_ROOT"])
    assert evidence.is_absolute(), "Evidence root must be explicitly absolute"
    evidence = evidence.resolve()
    assert evidence.is_absolute() and not evidence.is_relative_to(root)
    assert not evidence.is_relative_to(Path(tempfile.gettempdir()).resolve())
    evidence.mkdir(parents=True, exist_ok=False)
    print(f"professional operational evidence root: {evidence}", flush=True)
    database = root / "operational.db"
    workspace = root / "generation"
    events = evidence / "stages.jsonl"
    def record(stage, **details):
        with events.open("a", encoding="utf-8") as stream:
            stream.write(json.dumps({"stage": stage, "utc": cli._now_utc_iso(), **details}) + "\n")
    def preserve_database():
        if database.exists():
            with sqlite3.connect(database.as_uri() + "?mode=ro", uri=True) as source:
                with sqlite3.connect(evidence / "operational.db") as destination:
                    source.backup(destination)
    source_registry = Path(__file__).resolve().parents[2] / "config/terminals.yaml"
    source = Path(load_registry(source_registry).get("research_01").path).parent
    assert source == Path("C:/MT5/Research-01")
    # Fixed disposable authority; preserve its identity for independent verification.
    os.environ["RTB_PROFESSIONAL_EVIDENCE_KEY"] = "ab" * 32
    try:
        with fixtures._isolated_live_terminal(source, root, preservation_destination=evidence) as (
            terminal_root, registry_path,
        ):
            terminal = load_registry(registry_path).get("research_01")
            with db.connect(database) as conn:
                launcher = OwnedProcessLauncher()
                def manifest(operation, deadline):
                    return capture_evaluation_manifest_owned(
                        conn, operation, deadline, terminal, symbol="EURUSD", period="M15",
                        windows=plan.windows, launcher=launcher,
                    )
                record("profile_capture", windows=plan.windows)
                profile_id = capture_profile(
                    conn, terminal,
                    {"symbol": "EURUSD", "base_symbol": "EURUSD", "model": 4,
                     "deposit": 10000.0, "tester_agent": "local", "commission_per_lot": 0.0,
                     "slippage_points": 0.0, "sessions": ["mon-fri:00:00-23:59"],
                     "timezone": "UTC", "dataset_snapshot_json": "{}",
                     "dataset_sha256": hashlib.sha256(b"{}").hexdigest()},
                    launcher=launcher, post_observation_dataset_snapshot=manifest,
                    timeout=1800.0, actor="isolated-professional-operational",
                )
                campaign = create_profile_bound_campaign(conn, CampaignCreationRequest(
                    **vars(plan.scope), spec={"symbol": "EURUSD", "timeframe": "M15"},
                    limits={**fixtures._LIMITS, "max_candidates": 1,
                            "max_optimization_passes": 40, "max_campaign_runtime_seconds": 10800},
                    robustness_config=plan.robustness, execution_profile_id=profile_id,
                    screening_opt_in=False, real_tick_admission_policy="real-ticks-only",
                    execution_fidelity=None,
                ), now_fn=cli._now_utc_iso)
                record("campaign_created", campaign_id=campaign.campaign_id, profile_id=profile_id)
            design = fixtures._technical_control_design(strategy_id=plan.scope.campaign_id)
            design_id = plan.scope.campaign_id + "-design"
            args = fixtures._mcp_argv(db_path=database, workspace_root=workspace,
                                      campaign_id=campaign.campaign_id)
            for flag, value in {"--registry": registry_path,
                                "--staging-root": terminal_root / "staging",
                                "--from-date": "2020-01-02", "--to-date": "2020-01-09"}.items():
                args[args.index(flag) + 1] = str(value)
            server, connection = mcp._bootstrap(args, mt5_api_factory=mcp._default_mt5_api_factory)
            class TraceDispatch:
                def dispatch(self, name, arguments):
                    record("authoring_begin", tool=name)
                    result = server.dispatch(name, arguments)
                    (evidence / ("authoring-" + name + ".json")).write_text(
                        json.dumps(fixtures._payload(result), indent=2), encoding="utf-8",
                    )
                    record("authoring_end", tool=name)
                    return result
            try:
                mint = fixtures._walk_authoring_to_mint(
                    TraceDispatch(), design=design, design_id=design_id, campaign=campaign,
                    candidate_id=plan.candidate_key,
                    source=fixtures._TECHNICAL_CONTROL_SOURCE_PATH.read_text(encoding="utf-8"),
                )
            finally:
                connection.disconnect()
            (evidence / "authoring.json").write_text(json.dumps(mint, indent=2), encoding="utf-8")
            assert mint["freeze_and_mint"]["status"] == "minted", mint
            with db.connect(database) as conn:
                candidate = CandidateRepository(conn).get(plan.candidate_key)
                design_record = StrategyDesignRepository(conn).get_by_candidate(candidate.id)
                bind_generated_authority(conn, record=design_record, candidate=candidate,
                                         now_utc=cli._now_utc_iso())
            argv = [sys.executable, "-m", "rtb.orchestrator", "--candidate-id", plan.candidate_key,
                    "--db", str(database), "--registry", str(registry_path),
                    "--terminal-id", "research_01", "--config", str(plan.config_path),
                    "--symbol", "EURUSD", "--period", "M15", "--workspace-root", str(workspace),
                    "--tick-pin-terminal-dir", str(terminal_root), "--oos-spend-confirmed", "true"]
            record("dry_compose_not_applicable", reason="requires recovered staged predecessor")
            code = run_cli_owned(argv, evidence, record, timeout=10800)
            with db.connect(database) as conn:
                candidate = CandidateRepository(conn).get(plan.candidate_key)
                document = validate_native_result(
                    (evidence / "drive.stdout.log").read_text(encoding="utf-8"), code,
                    candidate_id=plan.candidate_key, campaign_id=campaign.campaign_id,
                    persisted_state=candidate.state,
                )
                record("terminal", candidate_state=candidate.state, outcome=document)
    finally:
        preserve_database()
        shutil.copy2(plan.config_path, evidence / "pipeline.json")
        from rtb.reports_root import default_reports_root
        report_root = default_reports_root()
        for directory in report_root.iterdir() if report_root.exists() else ():
            if directory.is_dir() and plan.scope.campaign_id in directory.name:
                shutil.copytree(
                    directory, evidence / "reports" / directory.name, dirs_exist_ok=True,
                )
        jobs = root / "backend/var/tester_jobs"
        if jobs.exists():
            for report in jobs.rglob("*.htm"):
                target = evidence / "tester-reports" / report.relative_to(jobs)
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(report, target)
        hashes = {str(path.relative_to(evidence)): hashlib.sha256(path.read_bytes()).hexdigest()
                  for path in evidence.rglob("*") if path.is_file()}
        (evidence / "artifact-hashes.json").write_text(
            json.dumps(hashes, indent=2), encoding="utf-8",
        )


def validate_native_result(stdout, exit_code, *, candidate_id, campaign_id, persisted_state):
    from rtb.orchestrator.bootstrap import LauncherOutcomeKind, build_result_document
    document = json.loads(stdout)
    assert isinstance(document, dict)
    allowed = {
        LauncherOutcomeKind.APPROVED: "APPROVED_FOR_DEMO",
        LauncherOutcomeKind.REJECTED_BY_GATE: "CANDIDATE_REJECTED",
        LauncherOutcomeKind.REJECTED_BY_OPERATOR: "CANDIDATE_REJECTED",
    }
    kind = LauncherOutcomeKind(document["kind"])
    assert kind in allowed, document
    expected, native_code = build_result_document(
        kind, candidate_id=candidate_id, campaign_id=campaign_id, final_state=allowed[kind],
    )
    assert set(document) == set(expected), document
    assert type(exit_code) is int and exit_code == native_code, document
    assert type(document["exit_code"]) is int and document["exit_code"] == native_code
    for field in ("candidate_id", "campaign_id", "final_state"):
        assert document[field] == expected[field], document
    assert persisted_state == expected["final_state"], document
    return document


def run_cli_owned(argv, evidence, record, *, timeout):
    """File-backed child output from launch; timeout closes only its authenticated Job."""
    from rtb.owned_process import OwnedProcessLauncher
    stdout, stderr = evidence / "drive.stdout.log", evidence / "drive.stderr.log"
    stdout.touch(exist_ok=False)
    stderr.touch(exist_ok=False)
    wrapper = (
        "import subprocess,sys; "
        "out=open(sys.argv[1],'ab',buffering=0); err=open(sys.argv[2],'ab',buffering=0); "
        "result=subprocess.run(sys.argv[3:],stdout=out,stderr=err,check=False); "
        "sys.exit(result.returncode)"
    )
    record("drive_begin", argv=argv, timeout_seconds=timeout)
    timed_out = threading.Event()
    try:
        owned = OwnedProcessLauncher().start(
            "Global\\RTB-operational-cli-" + uuid.uuid4().hex,
            (sys.executable, "-c", wrapper, str(stdout), str(stderr), *argv),
        )
    except BaseException as error:
        record("drive_failure", error_type=type(error).__name__, timed_out=False)
        raise
    def expire():
        timed_out.set()
        owned.request_termination()
    timer = threading.Timer(timeout, expire)
    try:
        owned.resume()
        timer.start()
        code, wrapper_out, wrapper_err = owned.communicate_tree(tree_timeout=30.0)
        (evidence / "drive-wrapper.stdout.log").write_text(wrapper_out, encoding="utf-8")
        (evidence / "drive-wrapper.stderr.log").write_text(wrapper_err, encoding="utf-8")
        assert owned.ownership_verified, "CLI Job cleanup was not authenticated"
        if timed_out.is_set():
            record("drive_timeout", owned_pid=owned.metadata.pid, cleanup_verified=True)
            raise TimeoutError("professional CLI exceeded its declared budget")
        record("drive_end", exit_code=code, cleanup_verified=True)
        return code
    except BaseException as error:
        record("drive_failure", error_type=type(error).__name__, timed_out=timed_out.is_set())
        raise
    finally:
        timer.cancel()
        owned.close()
