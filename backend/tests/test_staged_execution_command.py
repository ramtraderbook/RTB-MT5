import hashlib
import json
import sqlite3
from pathlib import Path
from types import SimpleNamespace

import pytest
from backend.tests.test_orchestrator_bootstrap import _valid_config

from rtb.orchestrator import staged_execution
from rtb.orchestrator.bootstrap import (
    ConfigLoadError,
    load_pipeline_config_file,
    resolve_pipeline_jobs_root,
)
from rtb.orchestrator.models import CandidateArtifacts
from rtb.orchestrator.staged_execution import (
    StagedExecutionRefusal,
    _parser,
    _require_supervised_binding,
    execute_exact_dispatch,
)
from rtb.storage.evidence import StagedAttemptAdmissionKind


def _args(symbol: str = "EURUSD", config: str = "config/pipeline.json"):
    return SimpleNamespace(
        candidate_id="candidate", dispatch_id="d" * 64, terminal_id="research_01",
        symbol=symbol, config=config, profile_sha256="a" * 64,
        loaded_profile=SimpleNamespace(
            sha256="a" * 64, profile=SimpleNamespace(execution_fidelity=object()),
        ),
    )


def _objects():
    candidate = SimpleNamespace(
        id=7, candidate_id="candidate", campaign_id=3, state="BACKTESTED",
        params_json='{"n":6}',
    )
    campaign = SimpleNamespace(id=3, campaign_id="campaign")
    dispatch = SimpleNamespace(
        dispatch_id="d" * 64, candidate_id=7, stage="DECISIVE_MODEL4",
        point_ordinal=0, attempt_ordinal=2,
        identity_json='{"professional_ordinal":9,"parameters":{"n":6}}',
    )
    return candidate, campaign, dispatch


def _admit(monkeypatch: pytest.MonkeyPatch, dispatch, *, claimed=False, outcome=None):
    repository = SimpleNamespace(get_dispatch=lambda _dispatch_id: dispatch)
    monkeypatch.setattr(staged_execution, "current_version", lambda _conn: 47)
    monkeypatch.setattr(staged_execution, "latest_version", lambda: 47)
    monkeypatch.setattr(staged_execution, "verify_migration_attestation", lambda _conn: None)
    monkeypatch.setattr(
        staged_execution, "OperatorJobRepository",
        lambda _conn: SimpleNamespace(active_drive=lambda **_kwargs: None),
    )
    monkeypatch.setattr(staged_execution, "StagedOptimizationRepository", lambda _conn: repository)
    monkeypatch.setattr(
        staged_execution, "StrategyDesignRepository",
        lambda _conn: SimpleNamespace(get_by_candidate=lambda _candidate_id: None),
    )
    monkeypatch.setattr(
        staged_execution, "resolve_staged_attempt",
        lambda *_args, **_kwargs: SimpleNamespace(
            dispatch=dispatch, outcome=outcome, claimed_uncommitted=claimed,
            admission=StagedAttemptAdmissionKind.CURRENT_LIVE,
        ),
    )
    monkeypatch.setattr(
        staged_execution, "_oos_counts",
        lambda *_args: {"global_results": 3, "target_results": 0,
                       "target_dispatch_owners": 0, "target_final_owners": 0,
                       "target_final_bindings": 0},
    )
    monkeypatch.setattr(staged_execution, "_report_guard", lambda *_args: None)
    monkeypatch.setattr(
        staged_execution, "require_campaign_execution_fidelity", lambda *_args, **_kwargs: None,
    )


@pytest.mark.parametrize("symbol", ["EURUSD", "USDJPY"])
def test_exact_execution_uses_bound_dispatch_without_search_or_oos(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, symbol: str,
) -> None:
    candidate, campaign, dispatch = _objects()
    _admit(monkeypatch, dispatch)
    calls = []

    def builder(boundary, *, dispatch_id):
        calls.append((boundary, dispatch_id))
        return lambda **kwargs: {
            "dispatch_id": dispatch_id, "params": kwargs["parameters"],
            "jobs_cwd": str(kwargs["artifacts"].jobs_cwd),
        }

    monkeypatch.setattr(staged_execution, "build_optimization_producer", builder)
    config = tmp_path / "configured-root" / "config" / "pipeline.json"
    config.parent.mkdir(parents=True)
    config.write_text(json.dumps(_valid_config()), encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    result = execute_exact_dispatch(
        object(), args=_args(symbol, str(config)), approved="approved", campaign=campaign,
        candidate=candidate,
        artifacts=CandidateArtifacts(Path("candidate.ex5"), symbol, "H1", "a" * 64),
        configs=SimpleNamespace(optimization="optimization"), boundary="boundary",
    )

    assert calls == [("boundary", dispatch.dispatch_id)]
    assert result["outcome"]["params"] == {"n": 6}
    assert result["outcome"]["jobs_cwd"] == str(config.parent.parent / "backend/var/tester_jobs")
    assert result["oos_before"] == result["oos_after"]


@pytest.mark.parametrize("mode", ["model1", "model4"])
def test_reused_dispatch_authenticates_each_native_point(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, mode: str,
) -> None:
    candidate, campaign, dispatch = _objects()
    _admit(monkeypatch, dispatch)
    monkeypatch.setattr(
        staged_execution, "_restore_reused_magic_for_reconstruction",
        lambda _conn, _candidate, parameters: parameters,
    )
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    staged = tmp_path / "staged.ex5"
    staged.write_bytes(b"authenticated-binary")
    artifacts = CandidateArtifacts(staged, "EURUSD", "H1", "a" * 64)
    design_record = SimpleNamespace(design_id="design-linked")
    monkeypatch.setattr(
        staged_execution, "StrategyDesignRepository",
        lambda _conn: SimpleNamespace(get_by_candidate=lambda _candidate_id: design_record),
    )

    class Authority:
        def __init__(self, _conn):
            pass

        def dispatch_binding(self, **_kwargs):
            return object()

        def require_candidate_link(self, **_kwargs):
            return None

    monkeypatch.setattr(staged_execution, "StrategyReuseMagicAuthority", Authority)
    import rtb.strategy_library.service as library_service

    def verify(_conn, **kwargs):
        assert kwargs["workspace_root"] == workspace
        assert kwargs["design_id"] == design_record.design_id
        assert kwargs["candidate_id"] == candidate.candidate_id
        assert Path(kwargs["staged_ex5_path"]).read_bytes() == b"authenticated-binary"

    monkeypatch.setattr(library_service, "verify_reuse_dispatch_provenance", verify)
    native_calls = []

    class Boundary:
        def execute_exploratory(self, **kwargs):
            kwargs["before_dispatch"]()
            native_calls.append("model1")

        def __call__(self, **kwargs):
            kwargs["before_dispatch"]()
            native_calls.append("model4")

    def producer(boundary, *, dispatch_id):
        def run(**_kwargs):
            for _ in range(2):
                if mode == "model1":
                    boundary.execute_exploratory(artifacts=artifacts)
                else:
                    boundary(artifacts=artifacts)
            return dispatch_id
        return run

    monkeypatch.setattr(staged_execution, "build_optimization_producer", producer)
    config = tmp_path / "config" / "pipeline.json"
    config.parent.mkdir()
    config.write_text(json.dumps(_valid_config()), encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    args = _args(config=str(config))
    args.workspace_root = workspace
    result = execute_exact_dispatch(
        sqlite3.connect(":memory:"), args=args, approved="approved",
        campaign=campaign, candidate=candidate, artifacts=artifacts,
        configs=SimpleNamespace(optimization="optimization"), boundary=Boundary(),
    )
    assert result["outcome"] == dispatch.dispatch_id
    assert native_calls == [mode, mode]


@pytest.mark.parametrize(
    "failure", ["tampered", "substituted", "refused-link", "identity", "pending-marker"]
)
def test_reused_dispatch_refusal_prevents_any_native_call(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, failure: str,
) -> None:
    candidate, campaign, dispatch = _objects()
    _admit(monkeypatch, dispatch)
    monkeypatch.setattr(
        staged_execution, "_restore_reused_magic_for_reconstruction",
        lambda _conn, _candidate, parameters: parameters,
    )
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    staged = tmp_path / "staged.ex5"
    staged.write_bytes(b"authenticated-binary")
    substitute = tmp_path / "substitute.ex5"
    substitute.write_bytes(b"different-binary")
    artifacts = CandidateArtifacts(staged, "EURUSD", "H1", "a" * 64)
    design_record = SimpleNamespace(design_id="design-linked")
    monkeypatch.setattr(
        staged_execution, "StrategyDesignRepository",
        lambda _conn: SimpleNamespace(get_by_candidate=lambda _candidate_id: design_record),
    )

    class Authority:
        def __init__(self, _conn):
            pass

        def dispatch_binding(self, **_kwargs):
            if failure == "pending-marker":
                raise staged_execution.StrategyMagicBindingRefusedError(
                    "unresolved pending library-reuse marker"
                )
            return object()

        def require_candidate_link(self, **_kwargs):
            if failure == "refused-link":
                raise staged_execution.StrategyMagicBindingRefusedError("refused link")

    monkeypatch.setattr(staged_execution, "StrategyReuseMagicAuthority", Authority)
    import rtb.strategy_library.service as library_service

    def verify(_conn, **kwargs):
        if Path(kwargs["staged_ex5_path"]).read_bytes() != b"authenticated-binary":
            raise library_service.ProvenanceMismatchError("binary digest mismatch")

    monkeypatch.setattr(library_service, "verify_reuse_dispatch_provenance", verify)
    native_calls = []

    class Boundary:
        def execute_exploratory(self, **kwargs):
            kwargs["before_dispatch"]()
            native_calls.append("model1")

        def __call__(self, **kwargs):
            kwargs["before_dispatch"]()
            native_calls.append("model4")

    def producer(boundary, *, dispatch_id):
        def run(**_kwargs):
            if failure == "tampered":
                staged.write_bytes(b"tampered-binary")
                current = artifacts
            elif failure == "substituted":
                current = CandidateArtifacts(substitute, "EURUSD", "H1", "b" * 64)
            elif failure == "identity":
                # Producer staging has completed; change the persisted candidate
                # link before the guarded Model4 callback reaches the tester.
                design_record.design_id = "substituted-design"
                current = artifacts
            else:
                current = artifacts
            boundary(artifacts=current)
            return dispatch_id
        return run

    monkeypatch.setattr(staged_execution, "build_optimization_producer", producer)
    config = tmp_path / "config" / "pipeline.json"
    config.parent.mkdir()
    config.write_text(json.dumps(_valid_config()), encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    args = _args(config=str(config))
    args.workspace_root = workspace
    with pytest.raises(staged_execution.StagedExecutionRefusal):
        execute_exact_dispatch(
            sqlite3.connect(":memory:"), args=args, approved="approved",
            campaign=campaign, candidate=candidate, artifacts=artifacts,
            configs=SimpleNamespace(optimization="optimization"), boundary=Boundary(),
        )
    assert native_calls == []


def test_pipeline_jobs_root_refuses_symlinked_config_identity(tmp_path: Path) -> None:
    target = tmp_path / "real" / "config" / "pipeline.json"
    target.parent.mkdir(parents=True)
    target.write_text(json.dumps(_valid_config()), encoding="utf-8")
    link = tmp_path / "alias" / "config" / "pipeline.json"
    link.parent.mkdir(parents=True)
    try:
        link.symlink_to(target)
    except OSError as error:
        pytest.skip(f"platform cannot create a file symlink: {error}")

    with pytest.raises(ConfigLoadError, match="missing or ambiguous"):
        resolve_pipeline_jobs_root(link)


@pytest.mark.parametrize("reader", [load_pipeline_config_file, resolve_pipeline_jobs_root])
def test_pipeline_paths_refuse_symlinked_existing_ancestor_before_resolve(
    tmp_path: Path, reader,
) -> None:
    target = tmp_path / "real" / "config" / "pipeline.json"
    target.parent.mkdir(parents=True)
    target.write_text(json.dumps(_valid_config()), encoding="utf-8")
    link = tmp_path / "alias" / "config"
    link.parent.mkdir()
    try:
        link.symlink_to(target.parent, target_is_directory=True)
    except OSError as error:
        pytest.skip(f"platform cannot create a directory symlink: {error}")

    with pytest.raises(ConfigLoadError, match="missing or ambiguous"):
        reader(link / "pipeline.json")


@pytest.mark.parametrize("claimed,outcome", [(True, None), (False, ("PASS", "{}", None))])
def test_exact_execution_refuses_claimed_or_completed_dispatch(
    monkeypatch: pytest.MonkeyPatch, claimed: bool, outcome,
) -> None:
    candidate, campaign, dispatch = _objects()
    _admit(monkeypatch, dispatch, claimed=claimed, outcome=outcome)

    with pytest.raises(StagedExecutionRefusal, match="latest eligible"):
        execute_exact_dispatch(
            object(), args=_args(), approved=None, campaign=campaign,
            candidate=candidate, artifacts=None,
            configs=SimpleNamespace(optimization=None), boundary=None,
        )


@pytest.mark.parametrize("reason", ["missing", "mismatched"])
def test_exact_execution_refuses_campaign_policy_before_tester_dispatch(
    monkeypatch: pytest.MonkeyPatch, reason: str,
) -> None:
    candidate, campaign, dispatch = _objects()
    _admit(monkeypatch, dispatch)
    monkeypatch.setattr(
        staged_execution,
        "require_campaign_execution_fidelity",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(
            StagedExecutionRefusal(f"campaign policy is {reason}")
        ),
        raising=False,
    )
    monkeypatch.setattr(
        staged_execution,
        "build_optimization_producer",
        lambda *_args, **_kwargs: pytest.fail("tester dispatch must not occur"),
    )

    with pytest.raises(StagedExecutionRefusal, match=f"campaign policy is {reason}"):
        execute_exact_dispatch(
            object(), args=_args(), approved=None, campaign=campaign,
            candidate=candidate, artifacts=None,
            configs=SimpleNamespace(optimization=None, execution_fidelity=object()), boundary=None,
        )


def test_execution_failure_leaves_claimed_pair_for_recovery(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    candidate, campaign, dispatch = _objects()
    _admit(monkeypatch, dispatch)
    monkeypatch.setattr(
        staged_execution, "build_optimization_producer",
        lambda *_args, **_kwargs: lambda **_call: (_ for _ in ()).throw(RuntimeError("tester")),
    )

    with pytest.raises(RuntimeError, match="tester"):
        execute_exact_dispatch(
            object(), args=_args(), approved=None, campaign=campaign,
            candidate=candidate, artifacts=None,
            configs=SimpleNamespace(optimization=None), boundary=None,
        )


def test_worker_profile_document_is_read_once_and_second_bytes_cannot_change_execution_config(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    path = tmp_path / "config" / "pipeline.json"
    path.parent.mkdir()
    path.write_text(json.dumps(_valid_config()), encoding="utf-8")
    args = _args(config=str(path))
    args.profile_sha256 = hashlib.sha256(json.dumps(_valid_config()).encode()).hexdigest()
    original = staged_execution.load_profile_document
    reads: list[Path] = []
    monkeypatch.setattr(
        staged_execution,
        "load_profile_document",
        lambda supplied: reads.append(supplied) or original(supplied),
    )

    loaded = staged_execution._load_admitted_profile(args)
    path.write_text("{}", encoding="utf-8")
    configs = loaded.profile.to_pipeline_configs()

    assert reads == [path]
    assert configs.optimization.axes[0].name == "period"


@pytest.mark.parametrize("limit", [300, 900])
def test_owned_worker_main_propagates_m1_runtime_limit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys, limit: int,
) -> None:
    """Exercise worker main, real profile loader and exploratory runner construction."""
    from datetime import date

    config = tmp_path / "config" / "pipeline.json"
    config.parent.mkdir()
    document = _valid_config()
    document["m1_tester_timeout_seconds"] = limit
    config.write_text(json.dumps(document), encoding="utf-8")
    args = SimpleNamespace(
        wall_clock_seconds=60, db=str(tmp_path / "isolated.db"),
        workspace_root=str(tmp_path), owned_worker=True, config=str(config),
        profile_sha256=hashlib.sha256(config.read_bytes()).hexdigest(),
        dispatch_id="d" * 64, registry="unused", terminal_id="research_01",
        candidate_id="candidate", tick_pin_terminal_dir=str(tmp_path),
    )
    monkeypatch.setattr(
        staged_execution, "_parser", lambda: SimpleNamespace(parse_args=lambda _argv: args),
    )
    monkeypatch.setattr(staged_execution, "_require_supervised_binding", lambda *_args: "fake-job")
    monkeypatch.setattr(staged_execution, "_drive_args", lambda _args: _args)
    composition = staged_execution.composition
    monkeypatch.setattr(
        composition, "_dry_compose", lambda *_args, **_kwargs: ({"result": "PASS"}, 0),
    )
    monkeypatch.setattr(composition, "_load_registry", lambda _path: object())
    monkeypatch.setattr(
        composition, "_approve", lambda *_args: SimpleNamespace(path=tmp_path / "terminal.exe"),
    )
    monkeypatch.setattr(staged_execution, "list_terminal_processes", lambda: [])
    candidate = SimpleNamespace(campaign_id=1, state="BACKTESTED", candidate_id="candidate")
    campaign = SimpleNamespace(
        train_start_utc="2022-01-01T00:00:00Z", oos_start_utc="2025-11-01T00:00:00Z",
    )
    monkeypatch.setattr(
        staged_execution, "CandidateRepository",
        lambda _conn: SimpleNamespace(get=lambda _id: candidate),
    )
    monkeypatch.setattr(
        staged_execution, "CampaignRepository",
        lambda _conn: SimpleNamespace(get_by_row_id=lambda _id: campaign),
    )
    monkeypatch.setattr(staged_execution, "validate_m1_capacity", lambda **_kwargs: None)
    monkeypatch.setattr(composition, "_resolve_design", lambda *_args: object())
    artifacts = SimpleNamespace(
        code_sha256="b" * 64, jobs_cwd=str(tmp_path), ex5_path=tmp_path / "x.ex5", period="H1",
    )
    monkeypatch.setattr(composition, "_compose_artifacts", lambda *_args, **_kwargs: artifacts)
    monkeypatch.setattr(composition, "_stage_artifacts", lambda *_args: artifacts)
    monkeypatch.setattr(
        staged_execution.OperatorJobProgressRecorder, "from_environment", lambda _conn: None,
    )
    pinned = SimpleNamespace(
        window_from_utc="2022-01-01T00:00:00Z", window_to_utc="2022-02-01T00:00:00Z",
        canonical_sha256=lambda: "d" * 64,
    )
    monkeypatch.setattr("rtb.tester.read_owned_m1_identity", lambda *_args: pinned)
    captured = []

    def runner(**kwargs):
        captured.append(kwargs["runtime_timeout_seconds"])
        raise RuntimeError("fake runner boundary")

    monkeypatch.setattr("rtb.orchestrator.producers.make_owned_process_runner", runner)

    def dispatch(_conn, *, boundary, **kwargs):
        assert kwargs["configs"].m1_tester_timeout_seconds == limit
        with pytest.raises(RuntimeError, match="fake runner boundary"):
            boundary.execute_exploratory(
                approved=object(), artifacts=artifacts, candidate=candidate, parameters={},
                dispatch=SimpleNamespace(dispatch_id="e" * 64, plan_sha256="f" * 64),
                generation=SimpleNamespace(attempt_id="a" * 64),
                professional_profile=SimpleNamespace(
                    symbol="EURUSD", canonical_sha256=lambda: "c" * 64,
                ),
                from_date=date(2022, 1, 1), to_date=date(2022, 1, 31),
                recorded_at_utc="2026-11-14T00:00:00Z",
            )
        return {"status": "fake-completed"}

    monkeypatch.setattr(staged_execution, "execute_exact_dispatch", dispatch)
    assert staged_execution.main([]) == 0
    assert captured == [limit]
    assert json.loads(capsys.readouterr().out) == {"status": "fake-completed"}


def test_command_requires_explicit_authorization_and_json() -> None:
    base = [
        "--candidate-id", "c", "--dispatch-id", "d", "--db", "db",
        "--registry", "registry", "--terminal-id", "t", "--config", "config",
        "--profile-sha256", "a" * 64, "--symbol", "EURUSD", "--period", "H1",
        "--tick-pin-terminal-dir", "terminal", "--wall-clock-seconds", "60",
    ]
    with pytest.raises(SystemExit):
        _parser().parse_args([*base, "--json"])
    parsed = _parser().parse_args([*base, "--authorize-execution", "--json"])
    assert parsed.authorize_execution is parsed.json is True


@pytest.mark.parametrize("missing", [
    "--candidate-id", "--dispatch-id", "--db", "--registry", "--terminal-id",
    "--config", "--profile-sha256", "--symbol", "--period", "--tick-pin-terminal-dir",
    "--wall-clock-seconds",
])
def test_exact_command_requires_every_identity_argument(missing, capsys) -> None:
    args = [
        "--candidate-id", "c", "--dispatch-id", "d", "--db", "isolated.db",
        "--registry", "registry", "--terminal-id", "t", "--config", "config",
        "--profile-sha256", "a" * 64, "--symbol", "EURUSD", "--period", "H1",
        "--tick-pin-terminal-dir", "terminal", "--wall-clock-seconds", "60",
        "--authorize-execution", "--json",
    ]
    index = args.index(missing)
    del args[index:index + 2]
    with pytest.raises(SystemExit) as error:
        _parser().parse_args(args)
    assert error.value.code == 2
    captured = capsys.readouterr()
    assert captured.out == ""
    assert missing in captured.err


def test_worker_refuses_missing_durable_operator_binding(monkeypatch) -> None:
    monkeypatch.delenv("RTB_OPERATOR_JOB_ID", raising=False)
    monkeypatch.delenv("RTB_OPERATOR_JOB_OWNER", raising=False)
    with pytest.raises(StagedExecutionRefusal, match="binding is missing"):
        args = _args()
        args.db = "research.db"
        args.registry = "config/terminals.yaml"
        args.config = "config/pipeline.json"
        args.period = "H1"
        args.tick_pin_terminal_dir = "C:/MT5/Research-01"
        args.workspace_root = None
        args.strategy_version = 1
        args.wall_clock_seconds = 60
        _require_supervised_binding(object(), args)
