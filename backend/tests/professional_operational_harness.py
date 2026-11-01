"""Disposable professional rehearsal using native services, never synthetic receipts."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import sys
import tempfile
import threading
import uuid
from collections.abc import Callable
from contextlib import chdir
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace

from rtb.api.models import CampaignCreateRequest, RobustnessConfigRequest
from rtb.campaign_scope import required_evaluation_windows
from rtb.fidelity import ExecutionFidelityPolicy, pipeline_profile_sha256
from rtb.identifiers import mint_identifier, validate_identifier
from rtb.orchestrator.bootstrap import load_pipeline_config_file
from rtb.orchestrator.models import PipelineConfigs

AUTHORING_FROM_DATE = "2020-01-02"
AUTHORING_TO_DATE = "2020-01-09"
OPERATIONAL_SOURCE = Path(__file__).parent / "fixtures/mql5/operational_control_m15.mq5"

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
    key = mint_identifier("isolated-operational-" + uuid.uuid4().hex[:12])
    for kind, value in (("campaign_id", key), ("design_id", key + "-design"),
                        ("candidate_id", key + "-candidate")):
        validate_identifier(value, kind=kind)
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
        "sensitivity": {"perturbations": [{**axis, "min_value": 8, "max_value": 12}],
                        "max_grid_points": 3, "mode": "distribution-oat-v1",
                        "criterion": {"version": "distribution-v1"}},
        "optimization": {"axes": [axis], "max_grid_points": 3, "promotion_shortlist_k": 2},
        "monte_carlo": {},
    }
    robustness = RobustnessConfigRequest.model_validate(body)
    body["smoke"] = {"window_days": 7, "min_smoke_trades": 1}
    body["oos_criterion"] = "default"
    body["oos_promotion_policy"] = "professional"
    body["execution_fidelity"] = json.loads(ExecutionFidelityPolicy().canonical_json())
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
    preflight_authoring(plan, root / "preflight", evidence)
    database = root / "operational.db"
    workspace = root / "generation"
    events = evidence / "stages.jsonl"
    def record(stage, **details):
        with events.open("a", encoding="utf-8") as stream:
            stream.write(json.dumps({"stage": stage, "utc": cli._now_utc_iso(), **details}) + "\n")
    def preserve_database():
        from tests.operational_evidence import stable_database_backup
        if database.exists():
            stable_database_backup(database, evidence / "operational.db")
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
                request = campaign_request(plan, profile_id)
                campaign = create_profile_bound_campaign(conn, CampaignCreationRequest(
                    **request.model_dump(exclude={"robustness_config"}),
                    robustness_config=request.robustness_config,
                ), now_fn=cli._now_utc_iso)
                record("campaign_created", campaign_id=campaign.campaign_id, profile_id=profile_id)
            design = operational_design(plan.scope.campaign_id)
            design_id = plan.scope.campaign_id + "-design"
            args = fixtures._mcp_argv(db_path=database, workspace_root=workspace,
                                      campaign_id=campaign.campaign_id)
            for flag, value in {"--registry": registry_path,
                                "--staging-root": terminal_root / "staging",
                                "--from-date": AUTHORING_FROM_DATE,
                                "--to-date": AUTHORING_TO_DATE}.items():
                args[args.index(flag) + 1] = str(value)
            with authoring_working_directory(root):
                server, connection = mcp._bootstrap(
                    args, mt5_api_factory=mcp._default_mt5_api_factory,
                )
                try:
                    mint = fixtures._walk_authoring_to_mint(
                        AuthoringTrace(server, evidence, record),
                        design=design, design_id=design_id, campaign=campaign,
                        candidate_id=plan.candidate_key,
                        source=OPERATIONAL_SOURCE.read_text(encoding="utf-8"),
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
                    "--profile-sha256", pipeline_profile_sha256(plan.config_path),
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
                    conn=conn, configs=plan.configs,
                    screening_report_root=root / "backend/var/tester_jobs/exploratory",
                )
                record("terminal", candidate_state=candidate.state, outcome=document)
    finally:
        from tests.operational_evidence import preserve_best_effort
        preserved = preserve_best_effort(preserve_database, record)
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
        record("preservation_end", database_preserved=preserved)
        hashes = {str(path.relative_to(evidence)): hashlib.sha256(path.read_bytes()).hexdigest()
                  for path in evidence.rglob("*") if path.is_file()}
        (evidence / "artifact-hashes.json").write_text(
            json.dumps(hashes, indent=2), encoding="utf-8",
        )

        if not preserved and sys.exception() is None:
            raise OSError("Operational database preservation failed; see stages.jsonl")


def validate_native_result(stdout, exit_code, *, candidate_id, campaign_id, persisted_state,
                           conn=None, configs=None, screening_report_root=None):
    from rtb.orchestrator.bootstrap import LauncherOutcomeKind, build_result_document
    document = json.loads(stdout)
    assert isinstance(document, dict)
    allowed = {
        LauncherOutcomeKind.APPROVED: "APPROVED_FOR_DEMO",
        LauncherOutcomeKind.REJECTED_BY_GATE: "CANDIDATE_REJECTED",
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
    if kind is LauncherOutcomeKind.REJECTED_BY_GATE:
        from tests.operational_metrics import require_metric_rejection
        assert conn is not None and configs is not None, "Metrics evidence is required"
        require_metric_rejection(
            conn, candidate_id, campaign_id, configs, screening_report_root,
        )
    return document


def run_cli_owned(
    argv, evidence, record, *, timeout, before_timeout: Callable[[], None] | None = None,
):
    """File-backed child output from launch; timeout closes only its authenticated Job.

    `before_timeout` optionally runs after the child resumes and before the timer
    arms, so a caller observing a condition (a flushed partial stream) does not
    spend its window waiting; `None` arms the timer immediately, as before. A
    failing hook flows through the existing failure recorder and `finally`
    close() -- never a timeout receipt, and never a signal of its own.
    """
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
        if before_timeout is not None:
            before_timeout()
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


def campaign_request(plan: CampaignPlan, profile_id: int) -> CampaignCreateRequest:
    from tests.test_production_path_integration import _LIMITS

    return CampaignCreateRequest(
        **vars(plan.scope),
        spec={"symbol": "EURUSD", "timeframe": "M15"},
        limits={
            **_LIMITS,
            "max_candidates": 1,
            "max_optimization_passes": 40,
            "max_campaign_runtime_seconds": 10800,
        },
        robustness_config=plan.robustness,
        execution_profile_id=profile_id,
        screening_opt_in=False,
        real_tick_admission_policy="real-ticks-only",
        oos_promotion_policy="professional",
    )


def authoring_working_directory(root):
    """MCP's native default jobs path is relative; scope it without changing defaults."""
    return chdir(root.resolve())


class AuthoringTrace:
    """Persist each actual native reply before refusing the first unsuccessful call."""

    def __init__(self, server, evidence, record):
        self.server, self.evidence, self.record = server, evidence, record

    def dispatch(self, name, arguments):
        from tests.test_production_path_integration import _assert_no_error, _payload

        self.record("authoring_begin", tool=name)
        result = self.server.dispatch(name, arguments)
        reply = _payload(result)
        (self.evidence / ("authoring-" + name + ".json")).write_text(
            json.dumps(reply, indent=2),
            encoding="utf-8",
        )
        try:
            _assert_no_error(name, reply)
            assert reply.get("ok") is True, f"tool {name!r} did not succeed: {reply}"
            if name in {"run_static_checks", "run_smoke"}:
                assert reply["passed"] is True, f"tool {name!r} rejected the source: {reply}"
            if name == "run_semantic":
                assert reply["outcome"] == "VERIFIED", f"tool {name!r} did not verify: {reply}"
        except BaseException:
            self.record("authoring_failure", tool=name, reply=reply)
            raise
        self.record("authoring_end", tool=name)
        return result


def preflight_authoring(plan, root, evidence):
    """Admit real requests/source offline; never manufacture execution evidence.

    The separate unprofiled declaration DB is not a professional execution proof.
    Compile reaches an explicit denied dependency; later handlers must refuse the
    absent binary. Professional static dependency checks run directly as well.
    """
    from datetime import date

    from rtb.flow.authoring import AuthoringWorkspace
    from rtb.flow.generation import DEFAULT_KERNEL_ROOT
    from rtb.flow.staticcheck import run_static_checks
    from rtb.flow.verification import VerificationDeps, VerificationWorkspace
    from rtb.mcp.__main__ import _validate_evidence_window_or_exit
    from rtb.mcp.authoring import AuthoringContext, build_authoring_tool_definitions
    from rtb.mcp.campaign_binding import BoundCampaign
    from rtb.mcp.requests import ResearchRequestContext, build_request_tool_definitions
    from rtb.mcp.verification import (
        VerificationContext,
        build_mint_tool_definitions,
        build_verify_tool_definitions,
    )
    from rtb.storage import db
    from rtb.storage.campaigns import CampaignRepository
    from rtb.storage.strategy_designs import StrategyDesignRepository
    from tests import test_production_path_integration as fixtures

    class OfflineExecutionBoundary(RuntimeError):
        pass

    denied = []

    def deny_compile(path):
        denied.append(str(path))
        raise OfflineExecutionBoundary("Compilation is forbidden in admission preflight")

    def forbidden(*args, **kwargs):
        raise AssertionError("Preflight unexpectedly attempted runtime evidence or usage")

    root.mkdir(parents=True, exist_ok=False)
    request = campaign_request(plan, 1)  # Validate API inputs, not profile existence.
    def now():
        return "2020-01-02T00:00:00Z"
    conn = db.connect(root / "admission.db")
    try:
        campaign = CampaignRepository(conn).create(
            **vars(plan.scope),
            spec_json=json.dumps(request.spec),
            limits=request.limits,
            created_at_utc=now(),
            robustness_config=request.robustness_config.to_canonical_json(
                real_tick_admission_policy=request.real_tick_admission_policy,
            ),
            oos_promotion_policy=plan.configs.oos_promotion_policy,
        )
        _validate_evidence_window_or_exit(
            campaign, from_date=date.fromisoformat(AUTHORING_FROM_DATE),
            to_date=date.fromisoformat(AUTHORING_TO_DATE),
        )
        bound = BoundCampaign(campaign.id, campaign.campaign_id)
        workspace = root / "generation"
        author = AuthoringContext(
            AuthoringWorkspace(conn, workspace, DEFAULT_KERNEL_ROOT), now, bound
        )
        verify = VerificationContext(
            VerificationWorkspace(conn, workspace, DEFAULT_KERNEL_ROOT),
            VerificationDeps(deny_compile, forbidden, forbidden),
            now,
            forbidden,
            bound,
        )
        definitions = {
            d.tool.name: d
            for d in (
                *build_request_tool_definitions(ResearchRequestContext(conn, now, bound)),
                *build_authoring_tool_definitions(author),
                *build_verify_tool_definitions(verify),
                *build_mint_tool_definitions(verify),
            )
        }
        replies = {}

        class NativeDispatch:
            def dispatch(self, name, arguments):
                result = definitions[name].handler(None, arguments)
                reply = fixtures._payload(result)
                replies[name] = reply
                (evidence / "preflight-replies.json").write_text(
                    json.dumps(replies, indent=2),
                    encoding="utf-8",
                )
                return result

        server = NativeDispatch()
        design_id = plan.scope.campaign_id + "-design"
        design = operational_design(plan.scope.campaign_id)
        source = OPERATIONAL_SOURCE.read_text(encoding="utf-8")
        try:
            fixtures._walk_authoring_to_mint(
                AuthoringTrace(server, evidence, lambda *_args, **_kwargs: None),
                design=design,
                design_id=design_id,
                campaign=campaign,
                candidate_id=plan.candidate_key,
                source=source,
            )
        except OfflineExecutionBoundary:
            assert len(denied) == 1
        else:
            raise AssertionError("Preflight did not reach the denied compile dependency")
        record = StrategyDesignRepository(conn).get(design_id)
        assert record is not None and record.campaign_id == campaign.id
        assert json.loads(record.design_json) == design.model_dump(mode="json")
        assert record.fingerprint is not None and record.candidate_id is None
        preflight_fresh_config(conn, campaign, design, record, plan)
        authored = workspace / design_id / "Experts" / f"{design.strategy_id}.mq5"
        assert authored.read_text(encoding="utf-8") == source
        assert run_static_checks(source, design, require_dependency_declarations=True).passed
        for name in ("run_static_checks", "run_smoke", "run_semantic", "freeze_and_mint"):
            arguments = {"design_id": design_id}
            if name == "freeze_and_mint":
                arguments.update(
                    campaign_id=campaign.campaign_id,
                    candidate_id=plan.candidate_key,
                    generation=0,
                    complexity_score=1.0,
                )
            reply = fixtures._payload(server.dispatch(name, arguments))
            if name == "run_static_checks":
                fixtures._assert_no_error(name, reply)
                assert reply["passed"] is True
            else:
                assert reply.get("error") == "CompiledArtifactMissingError", reply
        result = {
            "fresh_config_admitted": True,
            "admitted_tools": list(replies),
            "compile_dependency_calls": len(denied),
            "source_sha256": hashlib.sha256(authored.read_bytes()).hexdigest(),
            "runtime_proof": False,
            "campaign_profile_verified": False,
        }
        (evidence / "preflight.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
        return result
    finally:
        conn.close()


def preflight_fresh_config(conn, campaign, design, record, plan):
    """Call CLI admission on an explicitly unpersisted future-candidate projection."""
    from rtb.campaign.limits import CampaignLimits, CampaignUsageInputs, first_violated_limit
    from rtb.campaign.usage import compute_campaign_usage
    from rtb.flow.minting import _selected_params_json
    from rtb.orchestrator import __main__ as cli
    from rtb.storage.campaigns import Candidate

    usage = compute_campaign_usage(
        conn, campaign, design,
        CampaignUsageInputs(now_utc=campaign.created_at_utc, design_row_id=record.id),
    )
    assert first_violated_limit(CampaignLimits.from_mapping(json.loads(campaign.limits_json)),
                                usage) is None
    candidate = Candidate(
        0, campaign.id, plan.candidate_key, "GENERATED", _selected_params_json(design),
        None, usage.generation, usage.optimization_passes, usage.parameter_count,
        usage.complexity_score, campaign.created_at_utc,
    )
    cli._check_campaign_is_active(campaign)
    cli._check_entry_state(candidate)
    cli._verify_campaign_config(conn, campaign, plan.configs)
    cli._verify_robustness_config(conn, candidate, plan.configs)
    assert required_evaluation_windows(campaign, plan.configs) == plan.windows


def operational_design(strategy_id):
    """A fixed, non-edge long/flat control; no shared receipt-fixture mutation."""
    from rtb.flow.models import StrategyDesign
    from tests.test_production_path_integration import _technical_control_design
    body = _technical_control_design(strategy_id=strategy_id).model_dump(mode="json")
    body["behavior"] = "Operational long/flat control with closed-bar slope exits; no edge claim."
    body["signals"]["exit_description"] = (
        "Close owned positions when closed-bar MA slope is nonpositive."
    )
    body["parameters"][0].update(minimum=8, maximum=12)
    body["acceptance_examples"].append({
        **body["acceptance_examples"][0],
        "example_id": "operational-control-flat",
        "given": "the closed-bar MA slope is nonpositive and an owned position exists",
        "expect": "the control reports a confirmed close of owned exposure",
        "conditions": {"ma_cross_up": 0.0, "has_own_position": 1.0},
        "condition_scales": {"ma_cross_up": "unit_interval", "has_own_position": "unit_interval"},
        "expected_long_signal": None,
        "expected_short_signal": None,
        "expected_exit": True,
    })
    return StrategyDesign.model_validate(body)
