"""Focused contract coverage for the unattended mission stdio launcher."""

from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import sqlite3
import stat
import subprocess
import sys
from contextlib import asynccontextmanager, contextmanager
from pathlib import Path

import pytest

from rtb.storage import db
from tests.test_production_path_integration import _GOOD_SOURCE
from tests.test_unattended_mission_stdio import _bundle, _prepare_profile


def _pipeline_fixture():
    from types import SimpleNamespace

    from rtb.walkforward.config import WalkForwardConfig

    return SimpleNamespace(walk_forward=WalkForwardConfig(n_folds=2, min_fold_days=1))


def _runner():
    path = Path(__file__).resolve().parents[2] / "scripts" / "run_unattended_mission.py"
    spec = importlib.util.spec_from_file_location("run_unattended_mission", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


_OUTPUT_FIELDS = {"evidence_path": "evidence.json", "stderr_path": "stderr.log"}


@contextmanager
def _redirected_stream(stream_fd: int, target: Path, *, mode: str = "wb"):
    """Point a real process stream fd at *target* for the duration of the block."""
    saved = os.dup(stream_fd)
    handle = target.open(mode)
    try:
        os.dup2(handle.fileno(), stream_fd)
        yield handle
    finally:
        os.dup2(saved, stream_fd)
        os.close(saved)
        handle.close()


def _forbid_mission_work(runner, monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Record (and forbid) every effect that may only happen after the guard passes."""
    calls: list[str] = []
    monkeypatch.setattr(
        runner, "_run", lambda _config: calls.append("_run") or {"status": "success"}
    )
    monkeypatch.setattr(
        runner.asyncio,
        "run",
        lambda _value: calls.append("asyncio.run") or {"status": "success"},
    )
    monkeypatch.setattr(
        runner, "stdio_client", lambda *_args, **_kwargs: calls.append("stdio_client")
    )
    monkeypatch.setattr(
        runner, "write_evidence", lambda *_args, **_kwargs: calls.append("write_evidence")
    )
    return calls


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
            "design": {
                "schema_version": 1,
                "strategy_id": "20260101-eurusd-h1-runner-design-001",
            },
            "source": "// source",
            "design_id": "20260101-eurusd-h1-runner-design-001",
            "candidate_id": "20260101-eurusd-h1-runner-candidate-001",
            "source_relpath": "20260101-eurusd-h1-runner-design-001.mq5",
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


def _compact_config(
    tmp_path: Path, *, bundle: dict[str, object] | None = None
) -> dict[str, object]:
    """Create a closed compact declaration without performing any preparation work."""
    checkout = Path(__file__).resolve().parents[2]
    bundle = _bundle(1) if bundle is None else bundle
    declarations = tmp_path / "declarations"
    declarations.mkdir(exist_ok=True)
    (declarations / "bundle.json").write_text(json.dumps(bundle), encoding="utf-8")
    (declarations / "authorization.json").write_text(
        json.dumps(
            {
                "mission_digest": "a" * 64,
                "expires_at_utc": "2099-01-01T00:00:00Z",
                "allow_final_oos": True,
            }
        ),
        encoding="utf-8",
    )
    (declarations / "source file.mq5").write_text("// source", encoding="utf-8")
    registry = declarations / "terminals.yaml"
    registry.write_text(
        "terminals:\n  - id: research_01\n"
        "    path: C:/MT5/Research-01/terminal64.exe\n    mode: research\n",
        encoding="utf-8",
    )
    return {
        "prepare": {
            "local_root": "mission root",
            "terminal_id": "research_01",
            "registry": "declarations/terminals.yaml",
            "pipeline_profile": "declarations/pipeline.json",
            "bundle_path": "declarations/bundle.json",
            "authorization_path": "declarations/authorization.json",
            "source_path": "declarations/source file.mq5",
            "candidate_id": "20260101-eurusd-h1-runner-candidate-001",
            "bind_arguments": {"min_trades": 1, "staging_root": "C:/MT5/Research-01/staging"},
            "drive_arguments": {"oos_spend_confirmed": True},
            "max_polls": 2,
            "poll_interval_seconds": 0,
            "paths": {"kernel_root": str(checkout / "backend" / "mql5" / "kernel")},
        }
    }


@pytest.mark.parametrize("symbol", ["EURUSD", "GBPUSD"])
def test_compact_rejects_fold_geometry_before_database_open(tmp_path, monkeypatch, symbol):
    runner = _runner()
    bundle = _bundle(1)
    bundle["campaign"].update({"symbol": symbol, "train_start_utc": "2020-01-01",
                               "oos_start_utc": "2024-11-26"})
    bundle["strategy_request"]["symbol"] = symbol
    bundle["strategy_design"]["market"]["symbol"] = symbol
    body = _compact_config(tmp_path, bundle=bundle)
    from types import SimpleNamespace

    from rtb.walkforward.config import WalkForwardConfig

    monkeypatch.setattr(runner, "load_pipeline_config_file", lambda _: SimpleNamespace(
        walk_forward=WalkForwardConfig(n_folds=5, min_fold_days=365)))
    opened = []
    monkeypatch.setattr(sqlite3, "connect", lambda *a, **kw: opened.append(a))
    path = _write_config(tmp_path, body, create_kernel=False)
    with pytest.raises(runner.ConfigError, match=r"358 day\(s\).*1791-day.*5 fold\(s\).*365"):
        runner.load_config(path)
    assert opened == []


@pytest.mark.parametrize("field", ["db", "active_binding", "workspace_root", "kernel_root",
                                   "evidence_path", "stderr_path"])
def test_existing_compact_null_path_keeps_default(tmp_path, monkeypatch, field):
    runner = _runner()
    body = _compact_config(tmp_path)
    monkeypatch.setattr(runner, "load_pipeline_config_file", lambda _path: _pipeline_fixture())
    original = _write_config(tmp_path, body, create_kernel=False)
    expected = runner.load_config(original)
    body["prepare"]["paths"][field] = None
    observed = runner.load_config(_write_config(tmp_path, body, create_kernel=False))
    assert observed == expected


def test_existing_compact_null_db_keeps_default(tmp_path, monkeypatch):
    runner = _runner()
    body = _compact_config(tmp_path)
    body["prepare"]["paths"]["db"] = None
    monkeypatch.setattr(runner, "load_pipeline_config_file", lambda _path: _pipeline_fixture())
    path = _write_config(tmp_path, body, create_kernel=False)
    assert runner.load_config(path).server.db == tmp_path / "mission root" / "pilot.db"


@pytest.mark.parametrize("field", ["prior_sources", "operational_db"])
def test_compact_prior_lookup_paths_reject_null(tmp_path, monkeypatch, field):
    runner = _runner()
    body = _compact_config(tmp_path)
    body["prepare"]["paths"][field] = None
    monkeypatch.setattr(runner, "load_pipeline_config_file", lambda _path: _pipeline_fixture())
    path = _write_config(tmp_path, body, create_kernel=False)
    with pytest.raises(runner.ConfigError, match=field):
        runner.load_config(path)


def test_prior_source_paths_are_confined_and_forwarded(tmp_path):
    runner = _runner()
    body = _config()
    body["server"].update(prior_sources="prior.json", operational_db="operational.db")
    config = runner.load_config(_write_config(tmp_path, body))
    args = runner._server_parameters(config.server).args
    assert args[args.index("--prior-sources") + 1] == str(tmp_path / "prior.json")
    assert args[args.index("--operational-db") + 1] == str(tmp_path / "operational.db")
    body["server"]["prior_sources"] = "../outside.json"
    with pytest.raises(runner.ConfigError, match="within local_root"):
        runner.load_config(_write_config(tmp_path, body))


@pytest.mark.parametrize("compact", [False, True])
@pytest.mark.parametrize("limits", [
    {}, {"tester_timeout_seconds": 300, "diagnostic_capture_limit_bytes": 8388608},
    {"tester_timeout_seconds": 900}, {"diagnostic_capture_limit_bytes": 134217728},
    {"tester_timeout_seconds": 3600, "diagnostic_capture_limit_bytes": 1},
])
def test_optional_verification_limits_normalize(tmp_path, monkeypatch, compact, limits):
    runner = _runner()
    body = _compact_config(tmp_path) if compact else _config()
    section = body["prepare" if compact else "mission"]
    section.update(limits)
    path = _write_config(tmp_path, body, create_kernel=not compact)
    monkeypatch.setattr(runner, "load_pipeline_config_file", lambda _path: _pipeline_fixture())
    existing = set(tmp_path.rglob("*"))
    config = runner.load_config(path)
    assert config.mission.tester_timeout_seconds == limits.get("tester_timeout_seconds", 300.0)
    assert type(config.mission.tester_timeout_seconds) is float
    assert config.mission.diagnostic_capture_limit_bytes == limits.get(
        "diagnostic_capture_limit_bytes", 8388608
    )
    assert type(config.mission.diagnostic_capture_limit_bytes) is int
    assert config.mission.smoke_diagnostics is False
    assert set(tmp_path.rglob("*")) == existing


@pytest.mark.parametrize("compact", [False, True])
@pytest.mark.parametrize("field,value", [
    (field, value)
    for field in ("tester_timeout_seconds", "diagnostic_capture_limit_bytes")
    for value in (None, True, False, "900", 0, -1, float("nan"), float("inf"),
                  -float("inf"), [], {}, 10**1000)
] + [("tester_timeout_seconds", 3600.01), ("diagnostic_capture_limit_bytes", 134217729),
     ("diagnostic_capture_limit_bytes", 1.5), ("diagnostic_capture_limit_bytes", 8388608.0)])
def test_invalid_limits_refuse_before_transport_and_artifacts(
    tmp_path, monkeypatch, compact, field, value
):
    runner = _runner()
    body = _compact_config(tmp_path) if compact else _config()
    body["prepare" if compact else "mission"][field] = value
    path = _write_config(tmp_path, body, create_kernel=not compact)
    existing = set(tmp_path.rglob("*"))
    calls = []
    monkeypatch.setattr(runner, "stdio_client", lambda *args, **kwargs: calls.append(args))
    with pytest.raises(runner.ConfigError, match="timeout_seconds|capture_limit_bytes"):
        runner.load_config(path)
    assert runner.main(["--config", str(path)]) == 1
    assert calls == []
    assert set(tmp_path.rglob("*")) == existing


@pytest.mark.parametrize("compact", [False, True])
def test_registered_resume_fields_preserve_raw_source(tmp_path, monkeypatch, compact):
    runner = _runner()
    raw = b"// approved\r\n// source\r\n"
    digest = hashlib.sha256(raw).hexdigest()
    if compact:
        body = _compact_config(tmp_path)
        body["prepare"]["resume_existing_registration"] = True
        (tmp_path / "declarations" / "source file.mq5").write_bytes(raw)
        monkeypatch.setattr(runner, "load_pipeline_config_file", lambda _path: _pipeline_fixture())
        path = tmp_path / "compact.json"
    else:
        body = _config()
        body["mission"].update(source=raw.decode(), source_sha256=digest,
                               resume_existing_registration=True)
        path = _write_config(tmp_path, body)
    path.write_text(json.dumps(body), encoding="utf-8")
    loaded = runner.load_config(path).mission
    assert loaded.resume_existing_registration is True
    assert loaded.source.encode() == raw
    assert loaded.source_sha256 == digest
    section = body["prepare" if compact else "mission"]
    section["resume_existing_registration"] = "true"
    path.write_text(json.dumps(body), encoding="utf-8")
    with pytest.raises(runner.ConfigError, match="boolean"):
        runner.load_config(path)
    if not compact:
        section["resume_existing_registration"] = True
        section["source_sha256"] = "f" * 64
        path.write_text(json.dumps(body), encoding="utf-8")
        with pytest.raises(runner.ConfigError, match="exact source bytes"):
            runner.load_config(path)


def test_compact_library_mode_omits_source_path_and_derives_source_filename(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    runner = _runner()
    bundle = _bundle(1)
    body = _compact_config(tmp_path, bundle=bundle)
    prepare = body["prepare"]  # type: ignore[index]
    prepare.pop("source_path")
    prepare["source_mode"] = "library"
    prepare["library_declaration"] = {
        "version_id": "version-001",
        "expected_manifest_sha256": "a" * 64,
        "symbol": bundle["strategy_design"]["market"]["symbol"],  # type: ignore[index]
        "timeframe": bundle["strategy_design"]["market"]["timeframe"],  # type: ignore[index]
        "direction": "LONG",
        "profile_id": bundle["campaign"]["execution_profile_id"],  # type: ignore[index]
        "requested_capital": bundle["strategy_request"]["reference_capital"],  # type: ignore[index]
        "requested_inputs": {},
        "evaluation_windows": [["2020-01-01T00:00:00Z", "2021-01-01T00:00:00Z"]],
    }
    monkeypatch.setattr(runner, "load_pipeline_config_file", lambda _path: _pipeline_fixture())
    path = tmp_path / "library.json"
    path.write_text(json.dumps(body), encoding="utf-8")

    loaded = runner.load_config(path)

    assert loaded.mission.source_mode == "library"
    assert loaded.mission.source == ""
    assert loaded.mission.source_relpath == ""
    assert loaded.mission.library_declaration == prepare["library_declaration"]
    assert "source" not in body["prepare"]


def test_full_library_config_omits_source_fields_and_preserves_pinned_declaration(
    tmp_path: Path,
) -> None:
    runner = _runner()
    bundle = _bundle(1)
    body = _config()
    mission = body["mission"]  # type: ignore[index]
    mission["bundle"] = bundle
    mission["design"] = bundle["strategy_design"]
    mission["design_id"] = bundle["strategy_design"]["strategy_id"]
    mission.pop("source")
    mission.pop("source_relpath")
    mission["source_mode"] = "library"
    declaration = {
        "version_id": "version-001",
        "expected_manifest_sha256": "a" * 64,
        "symbol": bundle["strategy_design"]["market"]["symbol"],  # type: ignore[index]
        "timeframe": bundle["strategy_design"]["market"]["timeframe"],  # type: ignore[index]
        "direction": "LONG",
        "profile_id": bundle["campaign"]["execution_profile_id"],  # type: ignore[index]
        "requested_capital": bundle["strategy_request"]["reference_capital"],  # type: ignore[index]
        "requested_inputs": {},
        "evaluation_windows": [["2020-01-01T00:00:00Z", "2021-01-01T00:00:00Z"]],
    }
    mission["library_declaration"] = declaration
    config_path = _write_config(tmp_path, body)

    loaded = runner.load_config(config_path)

    assert loaded.mission.source_mode == "library"
    assert loaded.mission.source == ""
    assert loaded.mission.source_relpath == ""
    assert loaded.mission.library_declaration == declaration


def test_library_config_rejects_mixed_source_declaration_before_launch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    runner = _runner()
    body = _compact_config(tmp_path)
    prepare = body["prepare"]  # type: ignore[index]
    prepare["source_mode"] = "library"
    prepare["library_declaration"] = {"version_id": "version-001"}
    monkeypatch.setattr(runner, "load_pipeline_config_file", lambda _path: _pipeline_fixture())
    path = tmp_path / "mixed.json"
    path.write_text(json.dumps(body), encoding="utf-8")

    with pytest.raises(runner.ConfigError, match="forbids source_path"):
        runner.load_config(path)


def test_full_authored_filename_mismatch_refuses_before_artifacts(tmp_path: Path) -> None:
    runner = _runner()
    body = _config()
    body["mission"]["source_relpath"] = "strategy.mq5"
    config_path = _write_config(tmp_path, body)
    existing = set(tmp_path.iterdir())
    with pytest.raises(runner.ConfigError, match="source_relpath must equal"):
        runner.load_config(config_path)
    assert set(tmp_path.iterdir()) == existing


def test_compact_config_normalizes_to_the_existing_runner_contract(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """RED: compact declarations must normalize before the public client is entered."""
    runner = _runner()
    body = _compact_config(tmp_path)
    config_path = tmp_path / "mission configuración con espacios.json"
    config_path.write_text(json.dumps(body), encoding="utf-8")
    calls: list[Path] = []
    monkeypatch.setattr(runner, "load_pipeline_config_file",
                        lambda path: calls.append(Path(path)) or _pipeline_fixture())

    loaded = runner.load_config(config_path)

    assert calls == [tmp_path / "declarations" / "pipeline.json"]
    assert loaded.server.local_root == tmp_path / "mission root"
    assert loaded.server.db == loaded.server.local_root / "pilot.db"
    assert loaded.server.active_binding == (
        loaded.server.local_root / "config" / "active-research.json"
    )
    assert loaded.server.workspace_root == loaded.server.local_root / "generation"
    assert loaded.evidence_path == loaded.server.local_root / "evidence" / "unattended-run.json"
    assert loaded.stderr_path == loaded.server.local_root / "evidence" / "unattended-run.stderr.log"
    assert loaded.mission.smoke_diagnostics is False
    assert loaded.mission.design == _bundle(1)["strategy_design"]
    assert loaded.mission.design_id == "stdio-mission-design"
    assert loaded.mission.source_relpath == "stdio-mission-design.mq5"
    assert loaded.mission.drive_arguments["terminal_id"] == "research_01"
    assert loaded.server.kernel_root == Path(body["prepare"]["paths"]["kernel_root"])  # type: ignore[index]

    body["prepare"]["paths"] = {}  # type: ignore[index]
    config_path.write_text(json.dumps(body), encoding="utf-8")
    assert runner.load_config(config_path).server.kernel_root == runner.DEFAULT_KERNEL_ROOT

    bundle = _bundle(1)
    bundle.pop("mode")
    (tmp_path / "declarations" / "bundle.json").write_text(
        json.dumps(bundle), encoding="utf-8"
    )
    assert "mode" not in runner.load_config(config_path).mission.bundle
    bundle["mode"] = "invalid"
    (tmp_path / "declarations" / "bundle.json").write_text(
        json.dumps(bundle), encoding="utf-8"
    )
    with pytest.raises(runner.ConfigError, match="invalid bundle"):
        runner.load_config(config_path)


def test_compact_and_full_configs_normalize_equivalently(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    runner = _runner()
    bundle = _bundle(1)
    bundle["strategy_design"]["acceptance_examples"][0].pop("condition_tolerances")  # type: ignore[index]
    compact = _compact_config(tmp_path, bundle=bundle)
    monkeypatch.setattr(runner, "load_pipeline_config_file", lambda _path: _pipeline_fixture())
    compact_path = tmp_path / "compact.json"
    compact_path.write_text(json.dumps(compact), encoding="utf-8")
    authorization = json.loads(
        (tmp_path / "declarations" / "authorization.json").read_text(encoding="utf-8")
    )
    root = tmp_path / "mission root"
    full = {
        "server": {
            "terminal_id": "research_01",
            "local_root": str(root),
            "db": str(root / "pilot.db"),
            "registry": str(tmp_path / "declarations" / "terminals.yaml"),
            "active_binding": str(root / "config" / "active-research.json"),
            "workspace_root": str(root / "generation"),
            "kernel_root": str(Path(__file__).resolve().parents[2] / "backend" / "mql5" / "kernel"),
            "profile": str(tmp_path / "declarations" / "pipeline.json"),
        },
        "mission": {
            "bundle": bundle,
            "authorization": authorization,
            "design": bundle["strategy_design"],
            "source": "// source",
            "design_id": bundle["strategy_design"]["strategy_id"],
            "candidate_id": "20260101-eurusd-h1-runner-candidate-001",
            "source_relpath": "stdio-mission-design.mq5",
            "source_sha256": hashlib.sha256(b"// source").hexdigest(),
            "bind_arguments": {"min_trades": 1, "staging_root": "C:/MT5/Research-01/staging"},
            "drive_arguments": {"terminal_id": "research_01", "oos_spend_confirmed": True},
            "idempotency_prefix": bundle["campaign"]["campaign_id"],
            "max_polls": 2,
            "poll_interval_seconds": 0,
        },
        "output": {
            "evidence_path": str(root / "evidence" / "unattended-run.json"),
            "stderr_path": str(root / "evidence" / "unattended-run.stderr.log"),
        },
    }
    full_path = tmp_path / "full.json"
    full_path.write_text(json.dumps(full), encoding="utf-8")

    compact_loaded = runner.load_config(compact_path)
    full_loaded = runner.load_config(full_path)

    assert compact_loaded == full_loaded
    assert compact_loaded.mission.design == bundle["strategy_design"]
    assert compact_loaded.mission.bundle["campaign"]["execution_profile_id"] == 1  # type: ignore[index]
    assert compact_loaded.mission.authorization == authorization
    assert compact_loaded.mission.source == "// source"
    assert compact_loaded.mission.drive_arguments["terminal_id"] == "research_01"
    assert compact_loaded.mission.design["required_capabilities"] == []


@pytest.mark.parametrize(
    ("mutation", "message"),
    (
        (
            lambda body: body["prepare"]["drive_arguments"].update({"terminal_id": "other"}),
            "must equal",
        ),  # type: ignore[index]
        (lambda body: body["prepare"].update({"terminal_id": "missing"}), "selected terminal"),  # type: ignore[index]
    ),
)
def test_compact_refuses_terminal_contradictions_before_running(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, mutation: object, message: str
) -> None:
    runner = _runner()
    monkeypatch.setattr(runner, "load_pipeline_config_file", lambda _path: _pipeline_fixture())
    body = _compact_config(tmp_path)
    mutation(body)  # type: ignore[operator]
    path = tmp_path / "compact.json"
    path.write_text(json.dumps(body), encoding="utf-8")

    with pytest.raises(runner.ConfigError, match=message):
        runner.load_config(path)


def test_compact_refuses_audit_terminal_and_invalid_pipeline_before_artifacts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    runner = _runner()
    body = _compact_config(tmp_path)
    registry = tmp_path / "declarations" / "terminals.yaml"
    registry.write_text(
        "terminals:\n  - id: research_01\n"
        "    path: C:/MT5/Audit/terminal64.exe\n    mode: audit_readonly\n",
        encoding="utf-8",
    )
    path = tmp_path / "compact.json"
    path.write_text(json.dumps(body), encoding="utf-8")
    monkeypatch.setattr(
        runner,
        "_run",
        lambda _config: (_ for _ in ()).throw(AssertionError("must not run")),
    )

    with pytest.raises(runner.ConfigError, match="research mode"):
        runner.load_config(path)

    registry.write_text(
        "terminals:\n  - id: research_01\n"
        "    path: C:/MT5/Research/terminal64.exe\n    mode: research\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(
        runner,
        "load_pipeline_config_file",
        lambda _path: (_ for _ in ()).throw(ValueError("bad profile")),
    )
    with pytest.raises(runner.ConfigError, match="pipeline_profile"):
        runner.load_config(path)
    assert not (tmp_path / "mission root" / "pilot.db").exists()
    assert not (tmp_path / "mission root" / "generation").exists()


def test_compact_preserves_authorization_and_rejects_bundle_contradictions(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    runner = _runner()
    monkeypatch.setattr(runner, "load_pipeline_config_file", lambda _path: _pipeline_fixture())
    body = _compact_config(tmp_path)
    authorization = tmp_path / "declarations" / "authorization.json"
    authorization.write_text(
        json.dumps(
            {
                "mission_digest": "b" * 64,
                "expires_at_utc": "2099-01-01T00:00:00Z",
                "allow_final_oos": True,
                "prior_family_policy": "allow",
                "execution_budget": {"model1_dispatches": 3, "wall_clock_seconds": 60},
            }
        ),
        encoding="utf-8",
    )
    path = tmp_path / "compact.json"
    path.write_text(json.dumps(body), encoding="utf-8")
    loaded = runner.load_config(path)
    assert loaded.mission.authorization == json.loads(authorization.read_text(encoding="utf-8"))
    assert loaded.mission.bundle["campaign"]["execution_profile_id"] == 1  # type: ignore[index]

    bundle = _bundle(1)
    bundle["strategy_request"]["symbol"] = "GBPUSD"  # type: ignore[index]
    body = _compact_config(tmp_path, bundle=bundle)
    path.write_text(json.dumps(body), encoding="utf-8")
    with pytest.raises(runner.ConfigError, match="symbol contradicts"):
        runner.load_config(path)


def test_compact_preserves_deferred_authorization_digest_and_bundle_defaults(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """RED: client-owned digest binding and omitted native defaults stay untouched."""
    runner = _runner()
    monkeypatch.setattr(runner, "load_pipeline_config_file", lambda _path: _pipeline_fixture())
    body = _compact_config(tmp_path)
    authorization_path = tmp_path / "declarations" / "authorization.json"
    bundle_path = tmp_path / "declarations" / "bundle.json"
    authorization = {
        "expires_at_utc": "2099-01-01T00:00:00Z",
        "allow_final_oos": True,
        "execution_budget": {"model1_dispatches": 3, "wall_clock_seconds": 60},
    }
    authorization_path.write_text(json.dumps(authorization), encoding="utf-8")
    bundle = _bundle(1)
    bundle.pop("assumptions")
    bundle.pop("ambiguities")
    bundle_path.write_text(json.dumps(bundle), encoding="utf-8")
    config_path = tmp_path / "compact.json"
    config_path.write_text(json.dumps(body), encoding="utf-8")

    loaded = runner.load_config(config_path)

    assert loaded.mission.authorization == authorization
    assert "assumptions" not in loaded.mission.bundle
    assert "ambiguities" not in loaded.mission.bundle

    authorization["mission_digest"] = None
    authorization_path.write_text(json.dumps(authorization), encoding="utf-8")
    assert runner.load_config(config_path).mission.authorization == authorization
    authorization["mission_digest"] = "not-a-digest"
    authorization_path.write_text(json.dumps(authorization), encoding="utf-8")
    with pytest.raises(runner.ConfigError, match="authorization"):
        runner.load_config(config_path)


def test_compact_accepts_omitted_optional_campaign_market_fields(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    runner = _runner()
    monkeypatch.setattr(runner, "load_pipeline_config_file", lambda _path: _pipeline_fixture())
    bundle = _bundle(1)
    bundle["campaign"].pop("symbol", None)  # type: ignore[index]
    bundle["campaign"].pop("timeframe", None)  # type: ignore[index]
    body = _compact_config(tmp_path, bundle=bundle)
    config_path = tmp_path / "compact.json"
    config_path.write_text(json.dumps(body), encoding="utf-8")

    loaded = runner.load_config(config_path)

    assert loaded.mission.bundle["campaign"].get("symbol") is None  # type: ignore[index]
    assert loaded.mission.bundle["campaign"].get("timeframe") is None  # type: ignore[index]


def test_compact_checks_each_market_and_risk_identity(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    runner = _runner()
    monkeypatch.setattr(runner, "load_pipeline_config_file", lambda _path: _pipeline_fixture())
    cases = (
        ("campaign", "symbol", "GBPUSD", "campaign symbol"),
        ("campaign", "timeframe", "M15", "campaign timeframe"),
        ("strategy_request", "symbol", "GBPUSD", "request symbol"),
        ("strategy_request", "timeframe", "M15", "request timeframe"),
        ("strategy_request", "position_sizing", {"mode": "fixed_lot", "fixed_lot": 0.2}, "risk"),
    )
    for section, field, value, message in cases:
        bundle = _bundle(1)
        bundle[section][field] = value  # type: ignore[index]
        body = _compact_config(tmp_path, bundle=bundle)
        config_path = tmp_path / f"{section}-{field}.json"
        config_path.write_text(json.dumps(body), encoding="utf-8")
        with pytest.raises(runner.ConfigError, match=message):
            runner.load_config(config_path)


def test_compact_paths_relocate_and_remain_confined(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    runner = _runner()
    monkeypatch.setattr(runner, "load_pipeline_config_file", lambda _path: _pipeline_fixture())
    relocated = tmp_path / "relocated configuración ñ"
    relocated.mkdir()
    body = _compact_config(relocated)
    paths = body["prepare"]["paths"]  # type: ignore[index]
    paths.update({
        "db": "state/pilot.db",
        "active_binding": "state/active.json",
        "workspace_root": "work space",
        "evidence_path": "evidence/out.json",
        "stderr_path": "evidence/out.log",
    })
    config_path = relocated / "mission config.json"
    config_path.write_text(json.dumps(body), encoding="utf-8")
    loaded = runner.load_config(config_path)
    root = relocated / "mission root"
    assert loaded.server.db == root / "state" / "pilot.db"
    assert loaded.server.workspace_root == root / "work space"
    assert loaded.server.active_binding == root / "state" / "active.json"
    assert loaded.evidence_path == root / "evidence" / "out.json"
    assert loaded.stderr_path == root / "evidence" / "out.log"

    _write_valid_kernel(root / "kernel")
    paths["kernel_root"] = "kernel"
    config_path.write_text(json.dumps(body), encoding="utf-8")
    assert runner.load_config(config_path).server.kernel_root == root / "kernel"

    paths["db"] = "../outside.db"
    config_path.write_text(json.dumps(body), encoding="utf-8")
    with pytest.raises(runner.ConfigError, match="within local_root"):
        runner.load_config(config_path)


def test_compact_closed_shape_and_invalid_main_never_launches(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    runner = _runner()
    body = _compact_config(tmp_path)
    body["prepare"]["unknown"] = True  # type: ignore[index]
    config_path = tmp_path / "invalid.json"
    config_path.write_text(json.dumps(body), encoding="utf-8")
    calls: list[str] = []
    monkeypatch.setattr(runner, "_run", lambda _config: calls.append("run"))
    monkeypatch.setattr(runner.asyncio, "run", lambda _value: calls.append("asyncio"))
    monkeypatch.setattr(runner, "stdio_client", lambda *_args, **_kwargs: calls.append("stdio"))
    monkeypatch.setattr(
        runner,
        "write_evidence",
        lambda *_args, **_kwargs: calls.append("evidence"),
    )

    assert runner.main(["--config", str(config_path)]) == 1
    assert calls == []
    assert not (tmp_path / "mission root").exists()

    mixed = {"prepare": body["prepare"], "server": {}}
    config_path.write_text(json.dumps(mixed), encoding="utf-8")
    with pytest.raises(runner.ConfigError, match="mutually exclusive"):
        runner.load_config(config_path)


def test_compact_uses_real_pipeline_profile_loader(tmp_path: Path) -> None:
    runner = _runner()
    body = _compact_config(tmp_path)
    fixture = Path(__file__).parent / "fixtures" / "operational_admission" / "refused-pipeline.json"
    pipeline = tmp_path / "declarations" / "pipeline.json"
    pipeline.write_bytes(fixture.read_bytes())
    config_path = tmp_path / "compact.json"
    config_path.write_text(json.dumps(body), encoding="utf-8")

    assert runner.load_config(config_path).server.profile == str(pipeline)


def test_main_refuses_explicit_null_bundle_design_before_artifacts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """RED: an explicit null is not the compatible absent legacy field."""
    runner = _runner()
    body = _config()
    body["mission"]["bundle"] = {"strategy_design": None}  # type: ignore[index]
    config_path = _write_config(tmp_path, body)
    calls: list[str] = []
    monkeypatch.setattr(runner, "_run", lambda _config: calls.append("run"))
    monkeypatch.setattr(runner.asyncio, "run", lambda _value: calls.append("asyncio"))
    monkeypatch.setattr(runner, "stdio_client", lambda *_args, **_kwargs: calls.append("stdio"))

    assert runner.main(["--config", str(config_path)]) == 1
    assert calls == []
    assert not (tmp_path / "evidence.json").exists()
    assert not (tmp_path / "stderr.log").exists()
    assert not (tmp_path / "generation").exists()
    assert not (tmp_path / "mission.sqlite3").exists()
    assert not (tmp_path / "active-research.json").exists()


def test_full_config_compares_normalized_designs(tmp_path: Path) -> None:
    runner = _runner()
    bundle = _bundle(1)
    body = _config()
    body["mission"]["bundle"] = bundle  # type: ignore[index]
    normalized_design = json.loads(json.dumps(bundle["strategy_design"]))
    normalized_design["acceptance_examples"][0].pop("condition_tolerances")
    body["mission"]["design"] = normalized_design  # type: ignore[index]
    body["mission"]["design_id"] = bundle["strategy_design"]["strategy_id"]  # type: ignore[index]
    body["mission"]["source_relpath"] = "stdio-mission-design.mq5"  # type: ignore[index]
    config_path = _write_config(tmp_path, body)

    assert runner.load_config(config_path).mission.design == normalized_design


def test_full_config_refuses_design_identity_contradictions(tmp_path: Path) -> None:
    """RED: full input must reject duplicate identities before client execution."""
    runner = _runner()
    bundle = _bundle(1)
    body = _config()
    body["mission"]["bundle"] = bundle  # type: ignore[index]
    body["mission"]["design"] = bundle["strategy_design"]  # type: ignore[index]
    body["mission"]["design_id"] = bundle["strategy_design"]["strategy_id"]  # type: ignore[index]
    body["mission"]["source_relpath"] = "stdio-mission-design.mq5"  # type: ignore[index]
    config_path = _write_config(tmp_path, body)

    body["mission"]["drive_arguments"]["terminal_id"] = "other"  # type: ignore[index]
    config_path.write_text(json.dumps(body), encoding="utf-8")
    with pytest.raises(runner.ConfigError, match="terminal_id"):
        runner.load_config(config_path)

    body["mission"]["drive_arguments"]["terminal_id"] = "research_01"  # type: ignore[index]
    body["mission"]["design"] = {"not": "the bundled design"}  # type: ignore[index]
    config_path.write_text(json.dumps(body), encoding="utf-8")
    with pytest.raises(runner.ConfigError, match="mission.design"):
        runner.load_config(config_path)

    body["mission"]["design"] = bundle["strategy_design"]  # type: ignore[index]
    body["mission"]["design_id"] = "other-design"  # type: ignore[index]
    config_path.write_text(json.dumps(body), encoding="utf-8")
    with pytest.raises(runner.ConfigError, match="mission.design_id"):
        runner.load_config(config_path)


@pytest.mark.parametrize("compact", [False, True])
@pytest.mark.parametrize("diagnostic", [False, True, None, 0, 1, "true"])
def test_smoke_diagnostics_closed_config(tmp_path, monkeypatch, compact, diagnostic) -> None:
    runner = _runner()
    body = _compact_config(tmp_path) if compact else _config()
    body["prepare" if compact else "mission"]["smoke_diagnostics"] = diagnostic
    path = _write_config(tmp_path, body, create_kernel=not compact)
    monkeypatch.setattr(runner, "load_pipeline_config_file", lambda _path: _pipeline_fixture())
    if type(diagnostic) is bool:
        assert runner.load_config(path).mission.smoke_diagnostics is diagnostic
    else:
        with pytest.raises(runner.ConfigError, match="smoke_diagnostics must be a boolean"):
            runner.load_config(path)
    assert not (tmp_path / "evidence.json").exists()
    assert not (tmp_path / "mission root").exists()


def test_load_config_resolves_all_local_paths_and_derives_workspace(tmp_path: Path) -> None:
    runner = _runner()
    config_path = _write_config(tmp_path)

    loaded = runner.load_config(config_path)

    assert loaded.mission.smoke_diagnostics is False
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


@pytest.mark.parametrize("index_failure", (False, True))
def test_main_reports_actual_source_reference_without_changing_evidence(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str], index_failure,
) -> None:
    runner = _runner()
    body = _config()
    config_path = _write_config(tmp_path, body)
    mission = body["mission"]
    payload = {"ok": True, "relpath": mission["source_relpath"],
               "bytes_written": len(mission["source"].encode("utf-8"))}
    if index_failure:
        payload.update(ok=False, status="error", error="CatalogueIndexUnavailable",
                       source_written=True, catalogue_visibility="unavailable")
    events = [{"event": "response", "stage": "write", "tool": "write_project_file",
               "payload": payload}]
    evidence = {"status": "success", "outcome": {}, "events": events}

    if index_failure:
        # _run already converts client errors into structured evidence. main()
        # consumes that result; a thrown RuntimeError is a different boundary.
        evidence = {"status": "error", "stage": "write", "tool": "write_project_file",
                    "original_error": "native source index unavailable",
                    "original_payload": payload, "events": events}

    async def fake_run(_config):
        return evidence

    canonical = "| Stage | Status | Detail |\nRETAINED_CLOSURE"
    monkeypatch.setattr(runner, "_run", fake_run)
    monkeypatch.setattr(runner, "render", lambda _summary: canonical)
    assert runner.main(["--config", str(config_path)]) == (1 if index_failure else 0)
    captured = capsys.readouterr()
    state = "catalogue indexing unavailable" if index_failure else "publication not recorded"
    expected = f"EA reference: authored {mission['design_id']} (source written; {state})"
    assert captured.out == f"{canonical}\n{expected}\nEA catalogue: /strategies\n"
    assert captured.out.count("| Stage | Status | Detail |") == 1
    assert captured.err == ""
    stored = json.loads((tmp_path / "evidence.json").read_text(encoding="utf-8"))
    assert stored == evidence
    assert not (tmp_path / "mission.sqlite3").exists()


def test_ea_reference_failure_does_not_duplicate_or_hide_the_closure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    runner = _runner()
    config_path = _write_config(tmp_path)
    evidence = {"status": "success", "outcome": {"mission_state": "REJECTED"}, "events": []}

    async def fake_run(_config):
        return evidence

    def fail_reference(*_args, **_kwargs):
        raise RuntimeError("PRIVATE_REFERENCE_ERROR")

    monkeypatch.setattr(runner, "_run", fake_run)
    monkeypatch.setattr(runner, "render_ea_reference", fail_reference)
    canonical = "Outcome: REJECTED\n| Stage | Status | Detail |"
    monkeypatch.setattr(runner, "render", lambda _summary: canonical)
    assert runner.main(["--config", str(config_path)]) == 0
    captured = capsys.readouterr()
    assert "Outcome: REJECTED\n" in captured.out
    assert captured.out == f"{canonical}\nEA reference: unavailable\nEA catalogue: /strategies\n"
    assert captured.out.count("| Stage | Status | Detail |") == 1
    assert "PRIVATE_REFERENCE_ERROR" not in captured.out
    assert captured.err == ""
    assert json.loads((tmp_path / "evidence.json").read_text(encoding="utf-8")) == evidence
    assert not (tmp_path / "mission.sqlite3").exists()


def test_transport_failure_prints_a_controlled_closure_table(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    runner = _runner()
    config_path = _write_config(tmp_path)

    @asynccontextmanager
    async def failing_stdio_client(*_args: object, **_kwargs: object):
        raise RuntimeError("spawn failed")
        yield None

    monkeypatch.setattr(runner, "stdio_client", failing_stdio_client)
    assert runner.main(["--config", str(config_path)]) == 1
    captured = capsys.readouterr()
    assert captured.err == ""
    assert "| Stage | Status |" in captured.out
    assert "transport" in captured.out.lower()
    assert "error" in captured.out.lower()
    assert "IS" in captured.out and "OOS" in captured.out
    assert json.loads((tmp_path / "evidence.json").read_text(encoding="utf-8")) == {
        "status": "error",
        "stage": "transport",
        "tool": "python -m rtb.mcp",
        "original_error": "RuntimeError('spawn failed')",
        "original_payload": None,
        "events": [],
    }
    assert not (tmp_path / "mission.sqlite3").exists()


def test_projection_failure_preserves_terminal_rejection_and_evidence(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    runner = _runner()
    config_path = _write_config(tmp_path)
    evidence = {"status": "success", "outcome": {"mission_state": "REJECTED"}, "events": []}

    async def fake_run(_config):
        return evidence

    def fail_projection(*args, **kwargs):
        raise RuntimeError("private detail")

    monkeypatch.setattr(runner, "_run", fake_run)
    monkeypatch.setattr(runner, "project", fail_projection)
    assert runner.main(["--config", str(config_path)]) == 0
    captured = capsys.readouterr()
    assert captured.err == ""
    assert "Outcome: REJECTED\n" in captured.out
    assert "Summary projection unavailable" in captured.out
    assert "private detail" not in captured.out
    assert json.loads((tmp_path / "evidence.json").read_text(encoding="utf-8")) == evidence
    assert not (tmp_path / "mission.sqlite3").exists()


@pytest.mark.parametrize("state", ["APPROVED", "REJECTED", "NEEDS_DECISION"])
def test_main_preserves_mission_terminal_evidence(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], state: str
) -> None:
    runner = _runner()
    path = _write_config(tmp_path)
    evidence = {"status": "success", "outcome": {"mission_state": state}, "events": []}

    async def fake_run(_config):
        return evidence

    monkeypatch.setattr(runner, "_run", fake_run)
    assert runner.main(["--config", str(path)]) == 0
    captured = capsys.readouterr()
    assert captured.err == ""
    assert f"Outcome: {state}\n" in captured.out
    assert "| Stage | Status | Detail |" in captured.out
    assert json.loads((tmp_path / "evidence.json").read_text(encoding="utf-8")) == evidence
    assert not (tmp_path / "mission.sqlite3").exists()


def test_main_invalid_config_prints_minimal_closure_without_database(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    runner = _runner()
    path = tmp_path / "missing.json"
    assert runner.main(["--config", str(path)]) == 1
    captured = capsys.readouterr()
    assert captured.err.startswith("run_unattended_mission: cannot read config:")
    assert "Outcome: error\n" in captured.out
    assert "| config | error |" in captured.out
    assert list(tmp_path.iterdir()) == []


def test_main_reports_retained_rejection_threshold(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from types import SimpleNamespace

    import rtb.reporting.pipeline_summary as projection

    runner = _runner()
    path = _write_config(tmp_path)
    sqlite3.connect(tmp_path / "mission.sqlite3").close()
    evidence = {"status": "success", "outcome": {"mission_state": "REJECTED"}, "events": []}

    async def fake_run(_config):
        return evidence

    monkeypatch.setattr(runner, "_run", fake_run)
    monkeypatch.setattr(projection, "CandidateRepository", lambda conn: SimpleNamespace(
        get=lambda candidate: SimpleNamespace(id=1, campaign_id=1, state="CANDIDATE_REJECTED")))
    monkeypatch.setattr(projection, "TransitionLogRepository", lambda conn: SimpleNamespace(
        list_for_candidate=lambda candidate: [SimpleNamespace(to_state="CANDIDATE_REJECTED",
            reason="montecarlo:rejected:robust_point_fraction:value=0.5:threshold=1.0")]))
    assert runner.main(["--config", str(path)]) == 0
    captured = capsys.readouterr()
    assert captured.err == ""
    assert "Outcome: REJECTED\n" in captured.out
    assert "robust_point_fraction: observed 0.5; required 1.0" in captured.out
    assert json.loads((tmp_path / "evidence.json").read_text(encoding="utf-8")) == evidence


def test_main_renders_real_persisted_is_and_oos(tmp_path, monkeypatch, capsys):
    from rtb.storage.campaigns import CandidateBacktestRepository, CandidateRepository
    from rtb.storage.repositories import BacktestOpeningRepository, StrategyRepository
    from tests.recall_fixtures import _seed_campaign, _seed_out_of_sample
    from tests.test_reporting_approval import _backtest, _deals

    runner = _runner()
    body = _config()
    body["mission"]["candidate_id"] = "cand-recall"
    path = _write_config(tmp_path, body)
    conn = db.connect(tmp_path / "mission.sqlite3")
    StrategyRepository(conn).register(strategy_id="s", version=1, magic_number=990500,
        symbol="EURUSD", timeframe="D1", created_at_utc="2020-01-01T00:00:00Z")
    _seed_campaign(conn, lineage_strategy_id="s")
    candidate = CandidateRepository(conn).get("cand-recall")
    for stage in ("in-sample", "out-of-sample"):
        backtest = _backtest(conn, "main-" + stage, trades=1)
        _deals(conn, backtest, [("buy", "in", 0.0), ("sell", "out", 10.0)])
        BacktestOpeningRepository(conn).record(backtest_id=backtest, opening_balance=10000.0,
            opening_balance_at_utc="2020-01-01T00:00:00Z")
        if stage == "in-sample":
            CandidateBacktestRepository(conn).record(candidate_id=candidate.id, stage=stage,
                backtest_id=backtest, recorded_at_utc="2020-01-01T00:00:00Z")
            conn.commit()
        else:
            _seed_out_of_sample(conn, backtest_id=backtest)
    conn.close()
    evidence = {"status": "success", "outcome": {"mission_state": "APPROVED"}, "events": []}

    async def fake_run(_config):
        return evidence

    monkeypatch.setattr(runner, "_run", fake_run)
    assert runner.main(["--config", str(path)]) == 0
    captured = capsys.readouterr()
    assert captured.err == ""
    assert "| IS | measured | 10.0 | 1.67 | 1 |" in captured.out
    assert "| OOS | measured | 10.0 | 1.67 | 1 |" in captured.out
    assert "currency: unavailable" in captured.out
    assert json.loads((tmp_path / "evidence.json").read_text(encoding="utf-8")) == evidence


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


def _assert_single_origin_for(library_root: Path, database: Path) -> None:
    """The mint registered exactly this test's database as a catalogue origin."""
    descriptors = sorted((library_root / "origins").glob("*.json"))
    assert len(descriptors) == 1, descriptors
    recorded = json.loads(descriptors[0].read_text(encoding="utf-8"))["database_path"]
    assert os.path.normcase(os.path.realpath(recorded)) == os.path.normcase(
        os.path.realpath(database)
    )


@pytest.mark.parametrize("config_form", ("full", "compact"))
@pytest.mark.parametrize("measured", (False, True))
def test_runner_uses_actual_public_mcp_entrypoint_with_only_external_boundaries_fake(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, config_form: str, measured: bool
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
    common_ini = tmp_path / "common.ini"
    common_ini.write_text("[Charts]\nMaxBars=5000000\n", encoding="utf-16")
    site_dir = tmp_path / "site"
    site_dir.mkdir()
    (site_dir / "sitecustomize.py").write_text(
        """
import os
import sys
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
    from rtb.flow.verification import read_workspace_kernel_version

    fields = (
        'shift=1;signal=long;own_count=0;max_positions=1;'
        'lot=0.10;fast_ma=1.2345;end=1'
    )
    def run(ex5, _inputs):
        version = read_workspace_kernel_version(Path(ex5).parent.parent)
        prefix = f'RTB|{version}|SIGNAL_EVAL|'
        return '\\n'.join((
            prefix + 'bar_time=2024.01.02 09:45:00;' + fields,
            prefix + 'bar_time=2024.01.02 10:00:00;' + fields,
        ))
    return run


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

# The research terminal is an external boundary. A real run elsewhere on this
# machine must not decide the test: inventory sees no attached terminal, and
# the real MaxBars parser reads a test-owned common.ini, not C:/MT5.
from rtb import m1_capacity
from rtb.operator_jobs import admission
admission.list_terminal_processes = lambda: ()
_real_declared_capacity = m1_capacity._declared_capacity
m1_capacity._declared_capacity = lambda _path: _real_declared_capacity(
    Path(os.environ['RTB_RUNNER_COMMON_INI'])
)

# Root-only relocation: `python -m rtb.mcp` passes this constant explicitly as
# its library_artifact_root, and this runs before that module's import reads it.
# Publication itself is untouched; only WHERE it writes moves out of the real
# program library into this test's own directory.
from rtb.mcp import session
session.DEFAULT_STRATEGY_LIBRARY_ROOT = Path(os.environ['RTB_RUNNER_LIBRARY_ROOT'])
""".lstrip(),
        encoding="utf-8",
    )
    bundle = _bundle(profile_id)
    bundle["strategy_design"]["strategy_id"] = "20260101-eurusd-h1-runner-design-001"  # type: ignore[index]
    config = {
        "server": {
            "terminal_id": "research_01",
            "local_root": str(tmp_path),
            "db": str(database),
            "registry": str(registry),
            "prior_sources": str(tmp_path / "absent-prior-sources.json"),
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
            "source_relpath": "20260101-eurusd-h1-runner-design-001.mq5",
            "bind_arguments": {"min_trades": 1, "staging_root": "C:/MT5/Research-01/staging"},
            "drive_arguments": {"terminal_id": "research_01", "oos_spend_confirmed": True},
            "idempotency_prefix": "runner-001",
            "max_polls": 2,
            "poll_interval_seconds": 0,
        },
        "output": {"evidence_path": "evidence.json", "stderr_path": "server.stderr"},
    }
    prior_path = tmp_path / "absent-prior-sources.json"
    operational_path = tmp_path / "other.db"
    if measured:
        from backend.tests.test_flow_authoring import _make_campaign

        from rtb.flow.fingerprint import strategy_fingerprint
        from rtb.flow.models import StrategyDesign
        from rtb.storage.campaigns import CandidateRepository
        from rtb.storage.strategy_designs import StrategyDesignRepository

        source = db.connect(operational_path)
        design = StrategyDesign.model_validate(bundle["strategy_design"])
        campaign = _make_campaign(source)
        designs = StrategyDesignRepository(source)
        designs.draft(campaign_id=campaign.id, design_id="other-design",
                      design_json=design.model_dump_json(), created_at_utc="2020-02-01T00:00:00Z",
                      fingerprint=strategy_fingerprint(design))
        candidate = CandidateRepository(source).create(
            campaign_id=campaign.id, candidate_id="other-candidate", params_json="{}",
            generation=1, parameter_count=1, complexity_score=1.0,
            created_at_utc="2020-02-02T00:00:00Z",
        )
        source.execute("UPDATE candidates SET state='GENERATED' WHERE id=?", (candidate.id,))
        source.commit()
        designs.finalize_generated(design_id="other-design", candidate_id=candidate.id,
                                   code_sha256="a" * 64, finalized_at_utc="2020-02-02T00:00:00Z")
        source.execute("UPDATE candidates SET state='BACKTESTED' WHERE id=?", (candidate.id,))
        source.commit()
        source.close()
        prior_path.write_text(json.dumps({"schema_version": 2, "sources": [
            {"id": "api", "label": "Other", "database": "api"}], "discovery_roots": []}))
        config["server"]["operational_db"] = str(operational_path)
    config_path = tmp_path / "mission.json"
    if config_form == "compact":
        declarations = tmp_path / "declarations"
        declarations.mkdir()
        bundle_path = declarations / "bundle.json"
        authorization_path = declarations / "authorization.json"
        source_path = declarations / "20260101-eurusd-h1-runner-design-001.mq5"
        pipeline_path = Path(config["server"]["profile"])
        bundle_path.write_text(json.dumps(bundle), encoding="utf-8")
        authorization_path.write_text(
            json.dumps(config["mission"]["authorization"]), encoding="utf-8"
        )
        source_path.write_text(config["mission"]["source"], encoding="utf-8")
        config = {
            "prepare": {
                "local_root": str(tmp_path),
                "terminal_id": "research_01",
                "registry": str(registry),
                "pipeline_profile": str(pipeline_path),
                "bundle_path": str(bundle_path),
                "authorization_path": str(authorization_path),
                "source_path": str(source_path),
                "candidate_id": "20260101-eurusd-h1-runner-candidate-001",
                "bind_arguments": config["mission"]["bind_arguments"],
                "drive_arguments": config["mission"]["drive_arguments"],
                "max_polls": 2,
                "poll_interval_seconds": 0,
                "paths": {
                    "db": str(database),
                    "prior_sources": str(tmp_path / "absent-prior-sources.json"),
                    **({"operational_db": str(operational_path)} if measured else {}),
                    "active_binding": str(tmp_path / "active-research.json"),
                    "workspace_root": str(tmp_path / "generation"),
                    "kernel_root": str(checkout / "backend" / "mql5" / "kernel"),
                    "evidence_path": str(tmp_path / "evidence.json"),
                    "stderr_path": str(tmp_path / "server.stderr"),
                },
            }
        }
    config_path.write_text(json.dumps(config), encoding="utf-8")
    library_root = tmp_path / "strategy-library"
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
            "RTB_RUNNER_COMMON_INI": str(common_ini),
            "RTB_RUNNER_LIBRARY_ROOT": str(library_root),
            "RTB_PROFESSIONAL_EVIDENCE_KEY": "ab" * 32,
        },
        capture_output=True,
        text=True,
        timeout=30,
    )
    if measured:
        assert completed.returncode == 1, completed.stderr
        evidence = json.loads((tmp_path / "evidence.json").read_text(encoding="utf-8"))
        assert evidence["stage"] == "prior_attempts"
        assert "other.db" in evidence["original_error"]
        assert not marker.exists()
        return
    assert completed.returncode == 0, completed.stderr
    _assert_single_origin_for(library_root, database)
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


def test_regular_file_identity_requires_a_positive_regular_file_identity(tmp_path: Path) -> None:
    """RED: missing, non-regular and zero identities are non-aliases, never guesses."""
    runner = _runner()
    regular = stat.S_IFREG | 0o644
    pipe = stat.S_IFIFO | 0o644

    def result(mode: int, ino: int, dev: int) -> os.stat_result:
        return os.stat_result((mode, ino, dev, 1, 0, 0, 0, 0, 0, 0))

    assert runner._regular_file_identity(None) is None
    assert runner._regular_file_identity(result(pipe, 0, 0)) is None
    assert runner._regular_file_identity(result(regular, 0, 0)) is None
    assert runner._regular_file_identity(result(regular, 0, 7)) is None
    assert runner._regular_file_identity(result(regular, 9, 0)) is None
    assert runner._regular_file_identity(result(regular, 34, 12)) == (12, 34)
    assert runner._stream_identity(2**30) is None
    assert runner._output_identity(tmp_path / "definitely-missing-runner-output.json") is None


@pytest.mark.parametrize(
    ("stream_fd", "stream_name", "field"),
    (
        (1, "stdout", "evidence_path"),
        (1, "stdout", "stderr_path"),
        (2, "stderr", "evidence_path"),
        (2, "stderr", "stderr_path"),
    ),
)
def test_main_refuses_process_stream_redirected_onto_a_runner_output_file(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    stream_fd: int,
    stream_name: str,
    field: str,
) -> None:
    """RED: a process stream redirected onto a runner-owned output file must fail closed."""
    runner = _runner()
    config_path = _write_config(tmp_path, _config())
    calls = _forbid_mission_work(runner, monkeypatch)
    output_path = tmp_path / _OUTPUT_FIELDS[field]

    with _redirected_stream(stream_fd, output_path):
        assert runner.main(["--config", str(config_path)]) == 1

    assert calls == []
    assert output_path.read_bytes() == b""
    assert not (tmp_path / "generation").exists()
    assert not (tmp_path / "mission.sqlite3").exists()
    assert not (tmp_path / "active-research.json").exists()
    captured = capsys.readouterr()
    assert stream_name in captured.err
    assert f"output.{field}" in captured.err
    assert str(output_path) in captured.err
    assert "Do not redirect" in captured.err
    assert "not started" in captured.err


def test_refusal_happens_after_config_load_and_before_mission_work(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """RED: the guard runs inside main after load_config and before _run/asyncio.run."""
    runner = _runner()
    config_path = _write_config(tmp_path, _config())
    evidence_path = tmp_path / "evidence.json"
    loaded: list[str] = []
    real_load_config = runner.load_config
    monkeypatch.setattr(
        runner,
        "load_config",
        lambda path: loaded.append("load_config") or real_load_config(path),
    )
    calls = _forbid_mission_work(runner, monkeypatch)

    with _redirected_stream(1, evidence_path):
        assert runner.main(["--config", str(config_path)]) == 1

    assert loaded == ["load_config"]
    assert calls == []
    assert evidence_path.read_bytes() == b""
    assert "not started" in capsys.readouterr().err


def test_refusal_precedes_runner_truncation_and_output_directory_creation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """RED: refusal must precede stderr truncation and any output-directory creation."""
    runner = _runner()
    body = _config()
    body["output"] = {"evidence_path": "evidence.json", "stderr_path": "nested/deep/stderr.log"}
    config_path = _write_config(tmp_path, body)
    calls = _forbid_mission_work(runner, monkeypatch)
    evidence_path = tmp_path / "evidence.json"
    evidence_path.write_bytes(b"shell-sentinel\n")

    with _redirected_stream(2, evidence_path, mode="ab"):
        assert runner.main(["--config", str(config_path)]) == 1

    assert calls == []
    assert evidence_path.read_bytes() == b"shell-sentinel\n"
    assert not (tmp_path / "nested").exists()
    captured = capsys.readouterr()
    assert "stderr" in captured.err
    assert "output.evidence_path" in captured.err


def test_refusal_detects_a_hard_link_alias_of_a_runner_output_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """RED: identity decides, not pathname — a hard link is the same output file."""
    runner = _runner()
    config_path = _write_config(tmp_path, _config())
    calls = _forbid_mission_work(runner, monkeypatch)
    evidence_path = tmp_path / "evidence.json"
    evidence_path.write_bytes(b"shell-sentinel\n")
    alias = tmp_path / "shell-stdout.log"
    try:
        os.link(evidence_path, alias)
    except OSError as exc:  # pragma: no cover - filesystem capability
        pytest.skip(f"hard links unavailable here: {exc}")

    with _redirected_stream(1, alias, mode="ab"):
        assert runner.main(["--config", str(config_path)]) == 1

    assert calls == []
    assert evidence_path.read_bytes() == b"shell-sentinel\n"
    captured = capsys.readouterr()
    assert "stdout" in captured.err
    assert "output.evidence_path" in captured.err


def test_refusal_follows_a_symlink_alias_of_a_runner_output_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """RED: os.stat follows symlinks, so a symlinked target is the same output file."""
    runner = _runner()
    config_path = _write_config(tmp_path, _config())
    calls = _forbid_mission_work(runner, monkeypatch)
    evidence_path = tmp_path / "evidence.json"
    evidence_path.write_bytes(b"shell-sentinel\n")
    link = tmp_path / "shell-stdout.log"
    try:
        os.symlink(evidence_path, link)
    except (OSError, NotImplementedError) as exc:  # pragma: no cover - capability
        pytest.skip(f"symlinks unavailable here: {exc}")

    with _redirected_stream(1, link, mode="ab"):
        assert runner.main(["--config", str(config_path)]) == 1

    assert calls == []
    assert evidence_path.read_bytes() == b"shell-sentinel\n"
    captured = capsys.readouterr()
    assert "stdout" in captured.err
    assert "output.evidence_path" in captured.err


def test_main_refuses_evidence_and_stderr_naming_the_same_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """RED: two runner writers onto one file collide with no shell redirection at all."""
    runner = _runner()
    body = _config()
    body["output"] = {
        "evidence_path": "runner-output.json",
        "stderr_path": "./runner-output.json",
    }
    config_path = _write_config(tmp_path, body)
    calls = _forbid_mission_work(runner, monkeypatch)

    assert runner.main(["--config", str(config_path)]) == 1

    assert calls == []
    assert not (tmp_path / "runner-output.json").exists()
    captured = capsys.readouterr()
    assert "same file" in captured.err
    assert "output.evidence_path" in captured.err
    assert "output.stderr_path" in captured.err
    assert "not started" in captured.err


def test_main_refuses_evidence_and_stderr_hard_linked_to_one_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """RED: distinct names for one inode still give the two runner writers one file."""
    runner = _runner()
    body = _config()
    body["output"] = {
        "evidence_path": "runner-output.json",
        "stderr_path": "runner-stderr.log",
    }
    config_path = _write_config(tmp_path, body)
    calls = _forbid_mission_work(runner, monkeypatch)
    (tmp_path / "runner-output.json").write_bytes(b"shell-sentinel\n")
    try:
        os.link(tmp_path / "runner-output.json", tmp_path / "runner-stderr.log")
    except OSError as exc:  # pragma: no cover - filesystem capability
        pytest.skip(f"hard links unavailable here: {exc}")

    assert runner.main(["--config", str(config_path)]) == 1

    assert calls == []
    captured = capsys.readouterr()
    assert "same file" in captured.err
    assert "output.evidence_path" in captured.err
    assert "output.stderr_path" in captured.err


@pytest.mark.parametrize(("stream_fd", "stream_name"), ((1, "stdout"), (2, "stderr")))
def test_unrelated_stream_redirection_is_preserved(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, stream_fd: int, stream_name: str
) -> None:
    """RED: only runner-owned targets are refused; unrelated redirection keeps working."""
    runner = _runner()
    config_path = _write_config(tmp_path, _config())
    sentinel = f"shell-{stream_name}\n".encode()
    unrelated = tmp_path / f"shell-{stream_name}.log"
    unrelated.write_bytes(sentinel)
    calls: list[str] = []
    monkeypatch.setattr(
        runner, "_run", lambda _config: calls.append("_run") or {"status": "success"}
    )
    monkeypatch.setattr(runner.asyncio, "run", lambda value: value)

    with _redirected_stream(stream_fd, unrelated, mode="ab"):
        assert runner.main(["--config", str(config_path)]) == 0
        os.write(stream_fd, b"still-owned-by-the-caller\n")

    assert calls == ["_run"]
    assert unrelated.read_bytes() == sentinel + b"still-owned-by-the-caller\n"
    assert json.loads((tmp_path / "evidence.json").read_text(encoding="utf-8")) == {
        "status": "success"
    }


def test_non_regular_process_stream_is_not_an_output_alias(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """RED: a pipe (harness-style non-regular stream) is never a regular-file alias."""
    runner = _runner()
    config_path = _write_config(tmp_path, _config())
    (tmp_path / "evidence.json").write_bytes(b"")
    calls: list[str] = []
    monkeypatch.setattr(
        runner, "_run", lambda _config: calls.append("_run") or {"status": "success"}
    )
    monkeypatch.setattr(runner.asyncio, "run", lambda value: value)
    read_fd, write_fd = os.pipe()
    saved = os.dup(1)
    try:
        os.dup2(read_fd, 1)
        assert runner.main(["--config", str(config_path)]) == 0
    finally:
        os.dup2(saved, 1)
        os.close(saved)
        os.close(read_fd)
        os.close(write_fd)

    assert calls == ["_run"]
    assert json.loads((tmp_path / "evidence.json").read_text(encoding="utf-8")) == {
        "status": "success"
    }


@pytest.mark.parametrize(
    ("stream_fd", "stream_name", "field"),
    (
        (1, "stdout", "evidence_path"),
        (1, "stdout", "stderr_path"),
        (2, "stderr", "evidence_path"),
        (2, "stderr", "stderr_path"),
    ),
)
def test_real_subprocess_redirection_onto_a_runner_output_file_is_refused(
    tmp_path: Path, stream_fd: int, stream_name: str, field: str
) -> None:
    """RED: a real shell-style redirection of the process streams must fail closed."""
    checkout = Path(__file__).resolve().parents[2]
    config_path = _write_config(tmp_path, _config())
    output_path = tmp_path / _OUTPUT_FIELDS[field]
    handle = output_path.open("wb")
    kwargs: dict[str, object] = {"stdout": subprocess.PIPE, "stderr": subprocess.PIPE}
    kwargs["stdout" if stream_fd == 1 else "stderr"] = handle
    try:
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
                    (str(checkout / "backend" / "src"), str(checkout / "backend"))
                ),
            },
            text=True,
            timeout=120,
            **kwargs,
        )
    finally:
        handle.close()

    assert completed.returncode == 1
    if stream_fd == 1:
        message = completed.stderr
    else:
        message = output_path.read_text(encoding="utf-8", errors="replace")
    assert stream_name in message
    assert f"output.{field}" in message
    assert "Do not redirect" in message
    assert "not started" in message
    assert not (tmp_path / "mission.sqlite3").exists()
