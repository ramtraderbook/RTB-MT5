"""Focused contract coverage for the unattended mission stdio launcher."""

from __future__ import annotations

import importlib.util
import json
import os
import sqlite3
import subprocess
import sys
from contextlib import asynccontextmanager
from pathlib import Path

import pytest

from rtb.storage import db
from tests.test_production_path_integration import _GOOD_SOURCE
from tests.test_unattended_mission_stdio import _bundle, _prepare_profile


def _runner():
    path = Path(__file__).resolve().parents[2] / "scripts" / "run_unattended_mission.py"
    spec = importlib.util.spec_from_file_location("run_unattended_mission", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


_KERNEL_FILES = (
    "PositionOwnership.mqh",
    "RiskSizing.mqh",
    "SignalLogger.mqh",
    "StrategyContext.mqh",
    "TradeManagement.mqh",
)


def _write_valid_kernel(root: Path, *, strategy_context: str | None = None) -> None:
    """Create an isolated complete kernel tree for launcher config tests."""
    root.mkdir(parents=True, exist_ok=True)
    for filename in _KERNEL_FILES:
        content = "// isolated test kernel\n"
        if filename == "StrategyContext.mqh":
            content = strategy_context or '#define RTB_KERNEL_VERSION "1.8.0"\n'
        (root / filename).write_text(content, encoding="utf-8")


def _config() -> dict[str, object]:
    return {
        "server": {
            "terminal_id": "research_01",
            "local_root": ".",
            "db": "mission.sqlite3",
            "registry": "terminals.yaml",
            "active_binding": "active-research.json",
            "workspace_root": "generation",
            "kernel_root": "kernel",
            "profile": "profile.json",
        },
        "mission": {
            "bundle": {
                "campaign": {
                    "campaign_id": "20260101-eurusd-h1-runner-001",
                    "limits": {"max_strategy_complexity_score": 2.0},
                }
            },
            "authorization": {"expires_at_utc": "2099-01-01T00:00:00Z", "allow_final_oos": True},
            "design": {"schema_version": 1},
            "source": "// source",
            "design_id": "20260101-eurusd-h1-runner-design-001",
            "candidate_id": "20260101-eurusd-h1-runner-candidate-001",
            "source_relpath": "runner.mq5",
            "bind_arguments": {"min_trades": 1, "staging_root": "staging"},
            "drive_arguments": {"terminal_id": "research_01", "oos_spend_confirmed": True},
            "idempotency_prefix": "runner-001",
            "max_polls": 2,
            "poll_interval_seconds": 0,
        },
        "output": {"evidence_path": "evidence.json", "stderr_path": "stderr.log"},
    }


def _write_config(
    tmp_path: Path,
    body: dict[str, object] | None = None,
    *,
    filename: str = "mission.json",
    create_kernel: bool = True,
) -> Path:
    """Write config plus an isolated valid kernel unless a test needs it invalid."""
    config_path = tmp_path / filename
    body = _config() if body is None else body
    if create_kernel:
        kernel_root = Path(body["server"]["kernel_root"])  # type: ignore[index]
        if not kernel_root.is_absolute():
            kernel_root = config_path.parent / kernel_root
        _write_valid_kernel(kernel_root)
    config_path.write_text(json.dumps(body), encoding="utf-8")
    return config_path


def test_load_config_resolves_all_local_paths_and_derives_workspace(tmp_path: Path) -> None:
    runner = _runner()
    config_path = _write_config(tmp_path)

    loaded = runner.load_config(config_path)

    assert loaded.server.local_root == tmp_path
    assert loaded.server.db == tmp_path / "mission.sqlite3"
    assert loaded.server.active_binding == tmp_path / "active-research.json"
    assert loaded.server.profile == str(tmp_path / "profile.json")
    assert loaded.mission.bind_arguments["staging_root"] == str(tmp_path / "staging")
    assert loaded.mission.drive_arguments["workspace_root"] == str(tmp_path / "generation")
    assert loaded.mission.expected_workspace_dir == str(
        tmp_path / "generation" / "20260101-eurusd-h1-runner-design-001"
    )
    assert loaded.evidence_path == tmp_path / "evidence.json"


def _assert_kernel_config_error(
    exc: Exception, *, configured: str, resolved: Path, cause: str
) -> None:
    message = str(exc)
    assert "kernel_root" in message
    assert configured in message
    assert str(resolved) in message
    assert cause in message


def test_load_config_rejects_kernel_root_parent_before_launch(tmp_path: Path) -> None:
    runner = _runner()
    _write_valid_kernel(tmp_path / "kernel")
    body = _config()
    body["server"]["kernel_root"] = "."  # type: ignore[index]
    config_path = _write_config(tmp_path, body, create_kernel=False)

    with pytest.raises(runner.ConfigError) as raised:
        runner.load_config(config_path)

    _assert_kernel_config_error(
        raised.value,
        configured=".",
        resolved=tmp_path,
        cause="kernel directory",
    )


def test_load_config_reports_missing_required_kernel_source_file(tmp_path: Path) -> None:
    runner = _runner()
    kernel_root = tmp_path / "kernel"
    kernel_root.mkdir()
    for filename in _KERNEL_FILES:
        if filename != "StrategyContext.mqh":
            (kernel_root / filename).write_text("// isolated test kernel\n", encoding="utf-8")
    config_path = _write_config(tmp_path, create_kernel=False)

    with pytest.raises(runner.ConfigError) as raised:
        runner.load_config(config_path)

    _assert_kernel_config_error(
        raised.value,
        configured="kernel",
        resolved=kernel_root,
        cause="StrategyContext.mqh",
    )
    assert "missing" in str(raised.value)


def test_load_config_reports_unreadable_required_kernel_source_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    runner = _runner()
    config_path = _write_config(tmp_path)
    kernel_root = tmp_path / "kernel"
    source_file = kernel_root / "StrategyContext.mqh"
    original_read_text = Path.read_text

    def read_text_or_deny(self: Path, *args: object, **kwargs: object) -> str:
        if self == source_file:
            raise OSError("access denied")
        return original_read_text(self, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", read_text_or_deny)

    with pytest.raises(runner.ConfigError) as raised:
        runner.load_config(config_path)

    _assert_kernel_config_error(
        raised.value,
        configured="kernel",
        resolved=kernel_root,
        cause="access denied",
    )
    assert "cannot read" in str(raised.value)


@pytest.mark.parametrize(
    ("strategy_context", "cause"),
    (
        ("// RTB kernel without a version\n", "missing RTB_KERNEL_VERSION"),
        ("#define RTB_KERNEL_VERSION 1.8.0\n", "invalid RTB_KERNEL_VERSION"),
    ),
)
def test_load_config_reports_missing_or_invalid_kernel_version(
    tmp_path: Path, strategy_context: str, cause: str
) -> None:
    runner = _runner()
    _write_valid_kernel(tmp_path / "kernel", strategy_context=strategy_context)
    config_path = _write_config(tmp_path, create_kernel=False)

    with pytest.raises(runner.ConfigError) as raised:
        runner.load_config(config_path)

    _assert_kernel_config_error(
        raised.value,
        configured="kernel",
        resolved=tmp_path / "kernel",
        cause=cause,
    )


def test_load_config_accepts_complete_kernel_without_modifying_it(tmp_path: Path) -> None:
    runner = _runner()
    config_path = _write_config(tmp_path)
    kernel_root = tmp_path / "kernel"
    before = {path.name: path.read_bytes() for path in kernel_root.iterdir()}

    loaded = runner.load_config(config_path)

    assert loaded.server.kernel_root == kernel_root
    assert {path.name: path.read_bytes() for path in kernel_root.iterdir()} == before


def test_load_config_resolves_relative_kernel_root_with_spaces_and_unicode(tmp_path: Path) -> None:
    runner = _runner()
    config_dir = tmp_path / "configuración con espacios"
    config_dir.mkdir()
    body = _config()
    body["server"]["kernel_root"] = "núcleo con espacios"  # type: ignore[index]
    config_path = _write_config(config_dir, body)

    loaded = runner.load_config(config_path)

    assert loaded.server.kernel_root == config_dir / "núcleo con espacios"


def test_main_rejects_invalid_kernel_root_without_starting_runner_or_writing_artifacts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    runner = _runner()
    _write_valid_kernel(tmp_path / "kernel")
    body = _config()
    body["server"]["kernel_root"] = "."  # type: ignore[index]
    body["server"]["workspace_root"] = "workspace-artifact"
    body["output"] = {
        "evidence_path": "artifacts/evidence.json",
        "stderr_path": "artifacts/stderr.log",
    }
    config_path = _write_config(tmp_path, body, create_kernel=False)
    calls: list[str] = []

    def forbidden_run(*_args: object, **_kwargs: object) -> object:
        calls.append("_run")
        raise AssertionError("_run must not be called for invalid kernel configuration")

    def forbidden_asyncio_run(*_args: object, **_kwargs: object) -> object:
        calls.append("asyncio.run")
        raise AssertionError("asyncio.run must not be called for invalid kernel configuration")

    def forbidden_server_parameters(*_args: object, **_kwargs: object) -> object:
        calls.append("server parameters")
        raise AssertionError("stdio/process launch path must not be reached")

    def forbidden_stdio_client(*_args: object, **_kwargs: object) -> object:
        calls.append("stdio_client")
        raise AssertionError("stdio must not be called for invalid kernel configuration")

    monkeypatch.setattr(runner, "_run", forbidden_run)
    monkeypatch.setattr(runner.asyncio, "run", forbidden_asyncio_run)
    monkeypatch.setattr(runner, "_server_parameters", forbidden_server_parameters)
    monkeypatch.setattr(runner, "stdio_client", forbidden_stdio_client)

    assert runner.main(["--config", str(config_path)]) == 1
    assert calls == []
    assert not (tmp_path / "artifacts" / "evidence.json").exists()
    assert not (tmp_path / "artifacts" / "stderr.log").exists()
    assert not (tmp_path / "workspace-artifact").exists()


@pytest.mark.parametrize(
    ("section", "field", "value"),
    (
        ("server", "db", "../outside.sqlite3"),
        ("server", "active_binding", "/tmp/outside-binding.json"),
        ("server", "workspace_root", "../workspace"),
        ("output", "evidence_path", "../evidence.json"),
        ("output", "stderr_path", "/tmp/stderr.log"),
    ),
)
def test_load_config_refuses_mutable_paths_outside_local_root(
    tmp_path: Path, section: str, field: str, value: str
) -> None:
    runner = _runner()
    body = _config()
    body[section][field] = value  # type: ignore[index]
    config_path = _write_config(tmp_path, body)

    with pytest.raises(runner.ConfigError, match="local_root"):
        runner.load_config(config_path)


def test_load_config_rejects_drive_workspace_other_than_authoritative_server_root(
    tmp_path: Path,
) -> None:
    runner = _runner()
    body = _config()
    body["mission"]["drive_arguments"]["workspace_root"] = "other-workspace"  # type: ignore[index]
    config_path = _write_config(tmp_path, body)

    with pytest.raises(runner.ConfigError, match="workspace_root"):
        runner.load_config(config_path)


def test_load_config_refuses_file_local_root_and_global_active_binding(tmp_path: Path) -> None:
    runner = _runner()
    body = _config()
    local_root = tmp_path / "root-file"
    local_root.write_text("not a directory", encoding="utf-8")
    body["server"]["local_root"] = str(local_root)
    config_path = _write_config(tmp_path, body)
    with pytest.raises(runner.ConfigError, match="local_root"):
        runner.load_config(config_path)

    checkout = Path(__file__).resolve().parents[2]
    body = _config()
    body["server"]["local_root"] = str(checkout)
    body["server"]["db"] = str(checkout / "runner-test.sqlite3")
    body["server"]["workspace_root"] = str(checkout / "runner-workspace")
    body["server"]["active_binding"] = str(checkout / "config" / "active-research.json")
    body["output"] = {
        "evidence_path": str(checkout / "runner-evidence.json"),
        "stderr_path": str(checkout / "runner-stderr.log"),
    }
    config_path.write_text(json.dumps(body), encoding="utf-8")
    with pytest.raises(runner.ConfigError, match="global active binding"):
        runner.load_config(config_path)


def test_transport_initialization_failure_writes_error_evidence_and_returns_nonzero(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    runner = _runner()
    config_path = _write_config(tmp_path)

    @asynccontextmanager
    async def failing_stdio_client(*_args: object, **_kwargs: object):
        raise RuntimeError("spawn failed")
        yield None

    monkeypatch.setattr(runner, "stdio_client", failing_stdio_client)

    assert runner.main(["--config", str(config_path)]) == 1
    evidence = json.loads((tmp_path / "evidence.json").read_text(encoding="utf-8"))
    assert evidence == {
        "status": "error",
        "stage": "transport",
        "tool": "python -m rtb.mcp",
        "original_error": "RuntimeError('spawn failed')",
        "original_payload": None,
        "events": [],
    }


def test_load_config_rejects_unknown_and_identity_override_fields(tmp_path: Path) -> None:
    runner = _runner()
    body = _config()
    body["unknown"] = {}
    config_path = _write_config(tmp_path, body, filename="unknown.json")
    try:
        runner.load_config(config_path)
    except runner.ConfigError as exc:
        assert "unknown" in str(exc)
    else:
        raise AssertionError("unknown section was accepted")

    body = _config()
    body["mission"]["bind_arguments"]["campaign_id"] = "override"  # type: ignore[index]
    config_path.write_text(json.dumps(body), encoding="utf-8")
    try:
        runner.load_config(config_path)
    except runner.ConfigError as exc:
        assert "protected" in str(exc)
    else:
        raise AssertionError("protected identity override was accepted")


def test_runner_uses_actual_public_mcp_entrypoint_with_only_external_boundaries_fake(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    database = tmp_path / "mission.sqlite3"
    db.connect(database).close()
    profile_id = _prepare_profile(database, monkeypatch)
    checkout = Path(__file__).resolve().parents[2]
    registry = tmp_path / "terminals.yaml"
    registry.write_text(
        "terminals:\n  - id: research_01\n"
        "    path: C:/MT5/Research-01/terminal64.exe\n    mode: research\n",
        encoding="utf-8",
    )
    marker = tmp_path / "launch.marker"
    site_dir = tmp_path / "site"
    site_dir.mkdir()
    (site_dir / "sitecustomize.py").write_text(
        """
import os
from pathlib import Path
from rtb.flow import adapters
from rtb.flow.deps import SmokeReport
from rtb.operator_jobs import supervisor


def compile_factory(_approved, _staging_root):
    def compile_project(source):
        output = Path(source).with_suffix('.ex5')
        output.write_bytes(b'runner-fake-ex5')
        return output
    return compile_project


def smoke_factory(
    _approved,
    *,
    symbol,
    period,
    from_date,
    to_date,
    min_trades,
    deposit=10000.0,
    report_sink=None,
    report_identity=None,
):
    return lambda _ex5, _inputs: SmokeReport(passed=True, trades=3)


def diagnostic_factory(
    _approved,
    *,
    symbol,
    period,
    from_date,
    to_date,
    deposit=10000.0,
    report_sink=None,
    report_identity=None,
):
    prefix = 'RTB|1.8.0|SIGNAL_EVAL|'
    fields = (
        'shift=1;signal=long;own_count=0;max_positions=1;'
        'lot=0.10;fast_ma=1.2345;end=1'
    )
    return lambda _ex5, _inputs: '\\n'.join((
        prefix + 'bar_time=2024.01.02 09:45:00;' + fields,
        prefix + 'bar_time=2024.01.02 10:00:00;' + fields,
    ))


def fake_launch(db_path, job_id, _arguments):
    from rtb.storage import db
    from rtb.storage.operator_jobs import OperatorJobRepository

    conn = db.connect(db_path, check_same_thread=False)
    try:
        candidate = conn.execute(
            'SELECT candidate_public_id FROM operator_jobs WHERE id=?', (job_id,)
        ).fetchone()
        binding = conn.execute(
            'SELECT mission_id, final_oos_effect_id '
            'FROM unattended_mission_drive_bindings WHERE operator_job_id=?',
            (job_id,),
        ).fetchone()
        effect = None
        if binding:
            effect = conn.execute(
                "SELECT 1 FROM unattended_mission_effects "
                "WHERE mission_id=? AND effect_id=? AND kind='FINAL_OOS' "
                "AND state='DISPATCHED'",
                binding,
            ).fetchone()
        assert candidate is not None and binding is not None and effect is not None
        OperatorJobRepository(conn).finish(
            job_id, state='succeeded', exit_code=0, stdout='', stderr=''
        )
        conn.execute(
            "UPDATE candidates SET state='CANDIDATE_REJECTED' WHERE candidate_id=?",
            candidate,
        )
        conn.commit()
        marker = Path(os.environ['RTB_RUNNER_LAUNCH_MARKER'])
        assert not marker.exists(), 'launch must be unique'
        marker.write_text(job_id, encoding='utf-8')
    finally:
        conn.close()

adapters.make_real_compile_fn = compile_factory
adapters.make_real_smoke_fn = smoke_factory
adapters.make_real_diagnostic_fn = diagnostic_factory
supervisor.launch_job = fake_launch
""".lstrip(),
        encoding="utf-8",
    )
    bundle = _bundle(profile_id)
    config = {
        "server": {
            "terminal_id": "research_01",
            "local_root": str(tmp_path),
            "db": str(database),
            "registry": str(registry),
            "active_binding": "active-research.json",
            "workspace_root": "generation",
            "kernel_root": str(checkout / "backend" / "mql5" / "kernel"),
            "profile": str(
                checkout
                / "backend"
                / "tests"
                / "fixtures"
                / "unattended-mission-runner"
                / "config"
                / "profile.json"
            ),
        },
        "mission": {
            "bundle": bundle,
            "authorization": {
                "expires_at_utc": "2099-01-01T00:00:00Z",
                "allow_final_oos": True,
                "execution_budget": {
                    "model1_dispatches": 3,
                    "drive_admissions": 1,
                    "model4_revalidation_dispatches": 1,
                    "final_oos_dispatches": 1,
                    "global_transient_retries": 1,
                    "wall_clock_seconds": 3600,
                },
            },
            "design": bundle["strategy_design"],
            "source": "// RTB_DEPENDENCY EMA PERIOD_M15 g_ma_handle 0 2 50\n" + _GOOD_SOURCE,
            "design_id": "20260101-eurusd-h1-runner-design-001",
            "candidate_id": "20260101-eurusd-h1-runner-candidate-001",
            "source_relpath": "stdio-mission-design.mq5",
            "bind_arguments": {"min_trades": 1, "staging_root": "C:/MT5/Research-01/staging"},
            "drive_arguments": {"terminal_id": "research_01", "oos_spend_confirmed": True},
            "idempotency_prefix": "runner-001",
            "max_polls": 2,
            "poll_interval_seconds": 0,
        },
        "output": {"evidence_path": "evidence.json", "stderr_path": "server.stderr"},
    }
    config_path = tmp_path / "mission.json"
    config_path.write_text(json.dumps(config), encoding="utf-8")
    global_binding = checkout / "config" / "active-research.json"
    before = global_binding.read_bytes() if global_binding.exists() else None
    completed = subprocess.run(
        [
            sys.executable,
            str(checkout / "scripts" / "run_unattended_mission.py"),
            "--config",
            str(config_path),
        ],
        cwd=checkout,
        env={
            **os.environ,
            "PYTHONPATH": os.pathsep.join(
                (str(site_dir), str(checkout / "backend" / "src"), str(checkout / "backend"))
            ),
            "RTB_RUNNER_LAUNCH_MARKER": str(marker),
            "RTB_PROFESSIONAL_EVIDENCE_KEY": "ab" * 32,
        },
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert completed.returncode == 0, completed.stderr
    evidence = json.loads((tmp_path / "evidence.json").read_text(encoding="utf-8"))
    assert evidence["status"] == "success"
    assert evidence["outcome"]["mission_state"] == "REJECTED"
    assert marker.exists()
    assert [event["tool"] for event in evidence["events"] if event["event"] == "response"] == [
        "preview_unattended_mission",
        "authorize_unattended_mission",
        "bind_campaign",
        "check_prior_attempts",
        "pull_unattended_mission_action",
        "advance_research_request",
        "register_strategy_design",
        "write_project_file",
        "compile_project",
        "run_static_checks",
        "run_smoke",
        "run_semantic",
        "freeze_and_mint",
        "submit_unattended_mission_result",
        "pull_unattended_mission_action",
        "drive_candidate",
        "get_operator_job_progress",
        "get_unattended_mission_progress",
        "submit_unattended_mission_result",
    ]
    assert all("complexity_score" not in event.get("arguments", {}) for event in evidence["events"])
    assert (global_binding.read_bytes() if global_binding.exists() else None) == before
    conn = sqlite3.connect(database)
    try:
        assert conn.execute("SELECT state FROM candidates").fetchone() == ("CANDIDATE_REJECTED",)
        assert conn.execute("SELECT state FROM operator_jobs").fetchone() == ("succeeded",)
        assert conn.execute(
            "SELECT kind, state FROM unattended_mission_effects ORDER BY kind"
        ).fetchall() == [
            ("AUTHOR_VERIFIED", "ACKNOWLEDGED"),
            ("FINAL_OOS", "DISPATCHED"),
            ("PIPELINE_ADMITTED", "ACKNOWLEDGED"),
        ]
        assert conn.execute(
            "SELECT kind, count(*) FROM unattended_mission_budget_reservations "
            "GROUP BY kind ORDER BY kind"
        ).fetchall() == [("DRIVE_ADMISSION", 1), ("MODEL1", 3)]
    finally:
        conn.close()
