"""Run one unattended mission through the public MCP stdio protocol only."""
from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import os
import stat
import sys
from dataclasses import dataclass
from pathlib import Path

from mcp import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client

from rtb.api.models import CampaignCreateRequest
from rtb.flow.errors import KernelIntegrityError
from rtb.flow.generation import DEFAULT_KERNEL_ROOT, validate_source_kernel_root
from rtb.flow.models import StrategyDesign, StrategyRequest
from rtb.flow.run_limits import (
    DEFAULT_DIAGNOSTIC_CAPTURE_LIMIT_BYTES,
    DEFAULT_TESTER_TIMEOUT_SECONDS,
    TesterRunLimits,
)
from rtb.mcp.unattended_client import MissionClientError, MissionRunConfig, UnattendedMissionClient
from rtb.mission import MissionAuthorization
from rtb.orchestrator.bootstrap import load_pipeline_config_file
from rtb.registry import Mode, load_registry
from rtb.reporting.pipeline_summary import (
    Measurement,
    PipelineSummary,
    Stage,
    project,
    render,
    render_ea_reference,
)
from rtb.requests.models import ResearchExecutionMode
from rtb.strategy_library.authored_revisions import AuthoredRevisionDeclaration
from rtb.walkforward.errors import FoldWindowError
from rtb.walkforward.folds import generate_fold_windows


class ConfigError(ValueError):
    """A closed launcher configuration is invalid."""


@dataclass(frozen=True)
class ServerConfig:
    terminal_id: str
    local_root: Path
    db: Path
    registry: Path
    active_binding: Path
    workspace_root: Path
    kernel_root: Path
    profile: str
    prior_sources: Path | None = None
    operational_db: Path | None = None


@dataclass(frozen=True)
class RunnerConfig:
    server: ServerConfig
    mission: MissionRunConfig
    evidence_path: Path
    stderr_path: Path


_TOP_LEVEL = frozenset({"server", "mission", "output"})
_COMPACT_TOP_LEVEL = frozenset({"prepare"})
_PREPARE = frozenset({
    "local_root", "terminal_id", "registry", "pipeline_profile", "bundle_path",
    "authorization_path", "source_path", "source_mode", "library_declaration", "authored_revision",
    "candidate_id", "bind_arguments", "drive_arguments", "max_polls",
    "poll_interval_seconds", "paths", "resume_existing_registration", "smoke_diagnostics",
    "tester_timeout_seconds", "diagnostic_capture_limit_bytes",
})
_PREPARE_REQUIRED = _PREPARE - {
    "paths", "source_path", "source_mode", "library_declaration", "authored_revision",
    "resume_existing_registration",
    "smoke_diagnostics", "tester_timeout_seconds", "diagnostic_capture_limit_bytes",
}
_PREPARE_PATHS = frozenset({
    "db", "active_binding", "workspace_root", "kernel_root", "evidence_path", "stderr_path",
    "prior_sources", "operational_db",
})
_SERVER = frozenset(
    {
        "terminal_id",
        "local_root",
        "db",
        "registry",
        "active_binding",
        "workspace_root",
        "kernel_root",
        "profile",
        "prior_sources",
        "operational_db",
    }
)
_MISSION = frozenset({
    "bundle", "authorization", "design", "source", "design_id", "candidate_id", "source_relpath",
    "source_mode", "library_declaration", "authored_revision", "bind_arguments", "drive_arguments",
    "resume_existing_registration", "source_sha256",
    "idempotency_prefix", "max_polls", "poll_interval_seconds", "smoke_diagnostics",
    "tester_timeout_seconds", "diagnostic_capture_limit_bytes",
})
_MISSION_REQUIRED = _MISSION - {
    "source", "source_relpath", "source_mode", "library_declaration", "authored_revision",
    "resume_existing_registration", "source_sha256", "smoke_diagnostics",
    "tester_timeout_seconds", "diagnostic_capture_limit_bytes",
}
_OUTPUT = frozenset({"evidence_path", "stderr_path"})
_PROTECTED = frozenset(
    {"campaign_id", "candidate_id", "design_id", "mission_id", "profile", "idempotency_key"}
)


def _object(value: object, name: str) -> dict[str, object]:
    if not isinstance(value, dict):
        raise ConfigError(f"{name} must be an object")
    return value


def _closed(
    value: dict[str, object],
    allowed: frozenset[str],
    name: str,
    *,
    required: frozenset[str] | None = None,
) -> None:
    unknown = sorted(set(value) - allowed)
    missing = sorted((allowed if required is None else required) - set(value))
    if unknown:
        raise ConfigError(f"{name} has unknown fields: {', '.join(unknown)}")
    if missing:
        raise ConfigError(f"{name} is missing required fields: {', '.join(missing)}")


def _string(value: dict[str, object], name: str) -> str:
    item = value.get(name)
    if not isinstance(item, str) or not item:
        raise ConfigError(f"{name} must be a non-empty string")
    return item


def _path(base: Path, value: dict[str, object], name: str) -> Path:
    path = Path(_string(value, name))
    return (path if path.is_absolute() else base / path).resolve(strict=False)


def _require_local(path: Path, local_root: Path, name: str) -> Path:
    if not path.is_relative_to(local_root):
        raise ConfigError(f"{name} must be within local_root")
    return path


def _arguments(value: dict[str, object], name: str) -> dict[str, object]:
    arguments = _object(value.get(name), name)
    protected = sorted(set(arguments) & _PROTECTED)
    if protected:
        raise ConfigError(f"{name} has protected identity override fields: {', '.join(protected)}")
    return arguments


def _read_json_object(path: Path, name: str) -> dict[str, object]:
    try:
        return _object(json.loads(path.read_text(encoding="utf-8")), name)
    except (OSError, json.JSONDecodeError) as exc:
        raise ConfigError(f"cannot read {name}: {exc}") from exc


def _validate_compact_bundle(bundle: dict[str, object]) -> tuple[dict[str, object], StrategyDesign]:
    try:
        campaign = CampaignCreateRequest.model_validate(bundle.get("campaign"))
        request = StrategyRequest.model_validate(bundle.get("strategy_request"))
        design = StrategyDesign.model_validate(bundle.get("strategy_design"))
        _string(bundle, "instruction")
        _string(bundle, "idempotency_key")
        for name in ("assumptions", "ambiguities"):
            if name in bundle and not isinstance(bundle[name], list):
                raise ValueError(f"{name} must be an array")
        mode = bundle.get("mode", ResearchExecutionMode.AUTOMATIC.value)
        if not isinstance(mode, str):
            raise ValueError("mode must be a string")
        ResearchExecutionMode(mode)
    except (TypeError, ValueError) as exc:
        raise ConfigError(f"invalid bundle declaration: {exc}") from exc
    if campaign.symbol is not None and campaign.symbol != request.symbol:
        raise ConfigError("bundle campaign symbol contradicts strategy request symbol")
    if campaign.timeframe is not None and campaign.timeframe != request.timeframe:
        raise ConfigError("bundle campaign timeframe contradicts strategy request timeframe")
    if request.symbol != design.market.symbol:
        raise ConfigError("bundle strategy request symbol contradicts strategy design symbol")
    if request.timeframe != design.market.timeframe:
        raise ConfigError("bundle strategy request timeframe contradicts strategy design timeframe")
    if request.position_sizing != design.risk:
        raise ConfigError("bundle strategy request risk contradicts strategy design")
    return bundle, design


def _compact_path(base: Path, value: dict[str, object], name: str, default: Path) -> Path:
    configured = value.get(name)
    if configured is None and (name not in value or name not in {
        "prior_sources", "operational_db"
    }):
        return default.resolve(strict=False)
    if not isinstance(configured, str) or not configured:
        raise ConfigError(f"paths.{name} must be a non-empty string")
    path = Path(configured)
    return (path if path.is_absolute() else base / path).resolve(strict=False)


def _validate_authorization_for_client(authorization: dict[str, object]) -> None:
    """Validate deferred client-owned preview digest without mutating its payload."""
    for_validation = dict(authorization)
    if for_validation.get("mission_digest") is None:
        for_validation["mission_digest"] = "0" * 64
    try:
        MissionAuthorization.model_validate(for_validation)
    except ValueError as exc:
        raise ConfigError(f"invalid authorization declaration: {exc}") from exc


def _validate_authored_revision(body: dict[str, object], source_mode: object) -> None:
    if "authored_revision" not in body:
        return
    if source_mode != "authored":
        raise ConfigError("authored_revision requires authored mode")
    try:
        AuthoredRevisionDeclaration.parse(body["authored_revision"])
    except ValueError as exc:
        raise ConfigError(str(exc)) from exc
    if body.get("resume_existing_registration", False) is True:
        raise ConfigError("authored_revision cannot resume without binding proof")


def _load_compact_config(root: dict[str, object], config_path: Path) -> RunnerConfig:
    """Expand compact declarations, then use the complete-config parser unchanged."""
    prepare = _object(root["prepare"], "prepare")
    _closed(prepare, _PREPARE, "prepare", required=_PREPARE_REQUIRED)
    limits = _verification_limits(prepare)
    paths = _object(prepare.get("paths", {}), "prepare.paths")
    _closed(paths, _PREPARE_PATHS, "prepare.paths", required=frozenset())
    base = config_path.parent.resolve()
    local_root = _path(base, prepare, "local_root")
    if local_root.is_file():
        raise ConfigError("local_root must not be a file")
    registry_path = _path(base, prepare, "registry")
    try:
        terminal = load_registry(registry_path).get(_string(prepare, "terminal_id"))
    except (KeyError, OSError, ValueError) as exc:
        raise ConfigError(f"invalid selected terminal: {exc}") from exc
    if terminal.mode is not Mode.RESEARCH:
        raise ConfigError("selected terminal must be research mode")
    pipeline_profile = _path(base, prepare, "pipeline_profile")
    try:
        configs = load_pipeline_config_file(pipeline_profile)
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        raise ConfigError(f"invalid pipeline_profile: {exc}") from exc
    bundle_path = _path(base, prepare, "bundle_path")
    authorization_path = _path(base, prepare, "authorization_path")
    source_mode = prepare.get("source_mode", "authored")
    if not isinstance(source_mode, str) or source_mode not in {"authored", "library"}:
        raise ConfigError("prepare.source_mode must be authored or library")
    _validate_authored_revision(prepare, source_mode)
    bundle, design = _validate_compact_bundle(_read_json_object(bundle_path, "bundle"))
    campaign = CampaignCreateRequest.model_validate(bundle["campaign"])
    try:
        walk_forward = getattr(configs, "walk_forward", None)
        if walk_forward is not None:
            generate_fold_windows(campaign.train_start_utc, campaign.oos_start_utc, walk_forward)
    except FoldWindowError as exc:
        raise ConfigError(f"invalid campaign/pipeline fold geometry: {exc}") from exc
    authorization = _read_json_object(authorization_path, "authorization")
    _validate_authorization_for_client(authorization)
    library_declaration = prepare.get("library_declaration")
    source = ""
    source_relpath = ""
    if source_mode == "authored":
        if library_declaration is not None or "source_path" not in prepare:
            raise ConfigError("authored mode requires source_path and forbids library_declaration")
        source_path = _path(base, prepare, "source_path")
        try:
            source = source_path.read_bytes().decode("utf-8")
        except OSError as exc:
            raise ConfigError(f"cannot read source: {exc}") from exc
        if not source_path.name.endswith(".mq5"):
            raise ConfigError("source_path must name a bare .mq5 file")
        source_relpath = f"{design.strategy_id}.mq5"
    else:
        if "source_path" in prepare or not isinstance(library_declaration, dict):
            raise ConfigError("library mode requires library_declaration and forbids source_path")
        source_relpath = f"{design.strategy_id}.mq5"
    def path_value(name: str, default: Path) -> str:
        return str(_compact_path(local_root, paths, name, default))
    drive_arguments = dict(_arguments(prepare, "drive_arguments"))
    drive_arguments.setdefault("terminal_id", terminal.id)
    expanded = {
        "server": {
            "terminal_id": terminal.id,
            "local_root": str(local_root),
            "db": path_value("db", local_root / "pilot.db"),
            "registry": str(registry_path),
            "active_binding": path_value(
                "active_binding", local_root / "config" / "active-research.json"
            ),
            "workspace_root": path_value("workspace_root", local_root / "generation"),
            "kernel_root": str(
                _compact_path(local_root, paths, "kernel_root", DEFAULT_KERNEL_ROOT)
            ),
            "profile": str(pipeline_profile),
            **{name: path_value(name, local_root / name) for name in
               ("prior_sources", "operational_db") if name in paths},
        },
        "mission": {
            "bundle": bundle,
            "authorization": authorization,
            "design": bundle["strategy_design"],
            "design_id": design.strategy_id,
            "candidate_id": _string(prepare, "candidate_id"),
            "source_mode": source_mode,
            **({"authored_revision": prepare["authored_revision"]}
               if "authored_revision" in prepare else {}),
            "resume_existing_registration": prepare.get("resume_existing_registration", False),
            "smoke_diagnostics": prepare.get("smoke_diagnostics", False),
            "tester_timeout_seconds": limits.timeout_seconds,
            "diagnostic_capture_limit_bytes": limits.capture_limit_bytes,
            **(
                {"source": source, "source_relpath": source_relpath,
                 "source_sha256": hashlib.sha256(source.encode("utf-8")).hexdigest()}
                if source_mode == "authored"
                else {"library_declaration": library_declaration}
            ),
            "bind_arguments": _arguments(prepare, "bind_arguments"),
            "drive_arguments": drive_arguments,
            "idempotency_prefix": CampaignCreateRequest.model_validate(
                bundle["campaign"]
            ).campaign_id,
            "max_polls": prepare["max_polls"],
            "poll_interval_seconds": prepare["poll_interval_seconds"],
        },
        "output": {
            "evidence_path": path_value(
                "evidence_path", local_root / "evidence" / "unattended-run.json"
            ),
            "stderr_path": path_value(
                "stderr_path", local_root / "evidence" / "unattended-run.stderr.log"
            ),
        },
    }
    return _parse_full_config(expanded, config_path)


def _verification_limits(body: dict[str, object]) -> TesterRunLimits:
    """Use the canonical strict policy before preparing paths or transport."""
    try:
        return TesterRunLimits(
            body.get("tester_timeout_seconds", DEFAULT_TESTER_TIMEOUT_SECONDS),
            body.get("diagnostic_capture_limit_bytes", DEFAULT_DIAGNOSTIC_CAPTURE_LIMIT_BYTES),
        )
    except ValueError as exc:
        raise ConfigError(str(exc)) from exc


def _parse_full_config(root: dict[str, object], config_path: Path) -> RunnerConfig:
    """Validate and normalize the complete public runner contract."""
    _closed(root, _TOP_LEVEL, "config")
    server_body = _object(root["server"], "server")
    mission_body = _object(root["mission"], "mission")
    output_body = _object(root["output"], "output")
    _closed(server_body, _SERVER, "server", required=_SERVER - {"prior_sources", "operational_db"})
    _closed(mission_body, _MISSION, "mission", required=_MISSION_REQUIRED)
    _closed(output_body, _OUTPUT, "output")
    limits = _verification_limits(mission_body)
    smoke_diagnostics = mission_body.get("smoke_diagnostics", False)
    if type(smoke_diagnostics) is not bool:
        raise ConfigError("smoke_diagnostics must be a boolean")
    base = config_path.parent.resolve()
    local_root = _path(base, server_body, "local_root")
    if local_root.is_file():
        raise ConfigError("local_root must not be a file")
    db_path = _require_local(_path(base, server_body, "db"), local_root, "db")
    active_binding = _require_local(
        _path(base, server_body, "active_binding"), local_root, "active_binding"
    )
    global_binding = (
        Path(__file__).resolve().parents[1] / "config" / "active-research.json"
    ).resolve(strict=False)
    if active_binding == global_binding:
        raise ConfigError("active_binding must not be the global active binding")
    workspace_root = _require_local(
        _path(base, server_body, "workspace_root"), local_root, "workspace_root"
    )
    kernel_root_configured = _string(server_body, "kernel_root")
    kernel_root = _path(base, server_body, "kernel_root")
    try:
        validate_source_kernel_root(kernel_root)
    except (KernelIntegrityError, OSError, UnicodeDecodeError) as exc:
        raise ConfigError(
            "server.kernel_root "
            f"{kernel_root_configured!r} resolved to {kernel_root}: "
            f"cannot validate source kernel: {exc}"
        ) from exc
    evidence_path = _require_local(
        _path(base, output_body, "evidence_path"), local_root, "evidence_path"
    )
    stderr_path = _require_local(
        _path(base, output_body, "stderr_path"), local_root, "stderr_path"
    )
    server = ServerConfig(
        terminal_id=_string(server_body, "terminal_id"),
        local_root=local_root,
        db=db_path,
        registry=_path(base, server_body, "registry"),
        active_binding=active_binding,
        workspace_root=workspace_root,
        kernel_root=kernel_root,
        profile=str(_path(base, server_body, "profile")),
        prior_sources=(_require_local(_path(base, server_body, "prior_sources"), local_root,
                                      "prior_sources") if "prior_sources" in server_body else None),
        operational_db=(
            _require_local(_path(base, server_body, "operational_db"), local_root, "operational_db")
            if "operational_db" in server_body else None
        ),
    )
    design_id = _string(mission_body, "design_id")
    source_mode = mission_body.get("source_mode", "authored")
    if not isinstance(source_mode, str) or source_mode not in {"authored", "library"}:
        raise ConfigError("mission.source_mode must be authored or library")
    _validate_authored_revision(mission_body, source_mode)
    library_declaration = mission_body.get("library_declaration")
    if source_mode == "authored":
        if library_declaration is not None:
            raise ConfigError("authored mode cannot include library_declaration")
        source = _string(mission_body, "source")
        source_relpath = _string(mission_body, "source_relpath")
    else:
        if "source" in mission_body or "source_relpath" in mission_body:
            raise ConfigError("library mode forbids source text and source_relpath")
        if not isinstance(library_declaration, dict):
            raise ConfigError("library mode requires library_declaration")
        source = ""
        source_relpath = ""
    bundle = _object(mission_body["bundle"], "bundle")
    if "strategy_design" in bundle:
        bundled_design = bundle["strategy_design"]
        bundled_design = _object(bundled_design, "bundle.strategy_design")
        try:
            validated_design = StrategyDesign.model_validate(bundled_design)
        except ValueError as exc:
            raise ConfigError(f"invalid bundle.strategy_design: {exc}") from exc
        try:
            mission_design = StrategyDesign.model_validate(mission_body["design"])
        except ValueError as exc:
            raise ConfigError(f"invalid mission.design: {exc}") from exc
        if mission_design != validated_design:
            raise ConfigError("mission.design must match bundle.strategy_design")
        if design_id != validated_design.strategy_id:
            raise ConfigError("mission.design_id contradicts bundle.strategy_design")
    if source_mode == "authored":
        strategy_id = _string(_object(mission_body["design"], "mission.design"), "strategy_id")
        if source_relpath != f"{strategy_id}.mq5":
            raise ConfigError("authored source_relpath must equal <strategy_id>.mq5")
    resume = mission_body.get("resume_existing_registration", False)
    source_sha256 = mission_body.get("source_sha256")
    if type(resume) is not bool or (resume and source_mode != "authored"):
        raise ConfigError("resume_existing_registration requires a boolean and authored mode")
    actual_sha256 = hashlib.sha256(source.encode("utf-8")).hexdigest()
    if resume and source_sha256 is None:
        raise ConfigError("registered continuation requires source_sha256")
    if source_sha256 is not None and (
        not isinstance(source_sha256, str) or len(source_sha256) != 64
        or any(char not in "0123456789abcdef" for char in source_sha256)
        or source_sha256 != actual_sha256
    ):
        raise ConfigError("source_sha256 must match exact source bytes")
    spec = _object(bundle.get("campaign", {}), "campaign").get("spec", {})
    if isinstance(spec, dict) and "source_sha256" in spec:
        if spec["source_sha256"] != actual_sha256:
            raise ConfigError("campaign source_sha256 mismatch")
    bind_arguments = _arguments(mission_body, "bind_arguments")
    staging_root = bind_arguments.get("staging_root")
    if isinstance(staging_root, str) and staging_root:
        staging_path = Path(staging_root)
        if not staging_path.is_absolute():
            staging_path = base / staging_path
        bind_arguments["staging_root"] = str(staging_path.resolve(strict=False))
    drive_arguments = _arguments(mission_body, "drive_arguments")
    configured_terminal = drive_arguments.get("terminal_id")
    if (
        configured_terminal is not None
        and configured_terminal != _string(server_body, "terminal_id")
    ):
        raise ConfigError("drive_arguments.terminal_id must equal server.terminal_id")
    configured_workspace = drive_arguments.get("workspace_root")
    if configured_workspace is not None:
        if not isinstance(configured_workspace, str) or not configured_workspace:
            raise ConfigError("drive_arguments.workspace_root must be a non-empty string")
        workspace_path = Path(configured_workspace)
        if not workspace_path.is_absolute():
            workspace_path = base / workspace_path
        if workspace_path.resolve(strict=False) != workspace_root:
            raise ConfigError("drive_arguments.workspace_root must equal server.workspace_root")
    drive_arguments["workspace_root"] = str(workspace_root)
    mission = MissionRunConfig(
        bundle=_object(mission_body["bundle"], "bundle"),
        authorization=_object(mission_body["authorization"], "authorization"),
        design=_object(mission_body["design"], "design"),
        source=source,
        design_id=design_id,
        candidate_id=_string(mission_body, "candidate_id"),
        source_relpath=source_relpath,
        bind_arguments=bind_arguments,
        drive_arguments=drive_arguments,
        profile=server.profile,
        idempotency_prefix=_string(mission_body, "idempotency_prefix"),
        max_polls=mission_body["max_polls"],
        poll_interval_seconds=mission_body["poll_interval_seconds"],
        expected_workspace_dir=str(server.workspace_root / design_id),
        source_mode=source_mode,
        library_declaration=library_declaration,
        **({"authored_revision": mission_body["authored_revision"]}
           if "authored_revision" in mission_body else {}),
        resume_existing_registration=resume,
        source_sha256=source_sha256,
        smoke_diagnostics=smoke_diagnostics,
        tester_timeout_seconds=limits.timeout_seconds,
        diagnostic_capture_limit_bytes=limits.capture_limit_bytes,
    )
    return RunnerConfig(server, mission, evidence_path, stderr_path)


def load_config(config_path: Path) -> RunnerConfig:
    """Read one closed JSON config; every relative path is config-file relative."""
    try:
        payload = json.loads(config_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ConfigError(f"cannot read config: {exc}") from exc
    root = _object(payload, "config")
    if set(root) == _COMPACT_TOP_LEVEL:
        return _load_compact_config(root, config_path)
    if "prepare" in root:
        raise ConfigError("prepare is mutually exclusive with the full config shape")
    return _parse_full_config(root, config_path)


_STREAMS = ((1, "stdout"), (2, "stderr"))


def _regular_file_identity(status: os.stat_result | None) -> tuple[int, int] | None:
    """Return a positive regular-file ``(st_dev, st_ino)`` identity, else ``None``.

    A missing status, a non-regular file and a zero identity are all reported as
    unavailable rather than compared: ``(0, 0)`` is what Windows reports for a
    pipe, and treating an unavailable identity as a match would refuse a
    legitimate invocation that merely shares an unknown identity.
    """
    if status is None or not stat.S_ISREG(status.st_mode):
        return None
    identity = (status.st_dev, status.st_ino)
    if identity[0] == 0 or identity[1] == 0:
        return None
    return identity


def _stream_identity(stream_fd: int) -> tuple[int, int] | None:
    """Identity of a process stream, or ``None`` when it is not a regular file."""
    try:
        return _regular_file_identity(os.fstat(stream_fd))
    except OSError:
        return None


def _output_identity(path: Path) -> tuple[int, int] | None:
    """Identity of a configured output target, following symlinks like ``os.stat``."""
    try:
        return _regular_file_identity(os.stat(path))
    except OSError:
        return None


def _refuse_output_collisions(config: RunnerConfig) -> None:
    """Fail closed when the runner's own output files are an invoking process stream.

    The runner atomically replaces ``evidence_path`` and truncates
    ``stderr_path``. If the caller redirects its own stdout or stderr onto either
    file, the shell and the runner become competing writers for one file and the
    evidence publication can fail (or output can be silently clobbered) only
    after the mission has already run and spent its authority. Detection is
    deliberately placed before any mission work so the caller can rerun with
    safe redirection.
    """
    evidence, stderr = config.evidence_path, config.stderr_path
    evidence_identity = _output_identity(evidence)
    if evidence == stderr or (
        evidence_identity is not None and evidence_identity == _output_identity(stderr)
    ):
        raise ConfigError(
            "output.evidence_path and output.stderr_path name the same file "
            f"({evidence}); the runner writes evidence and server stderr separately, "
            "so two writers would collide there even without shell redirection. "
            "Configure distinct output paths and rerun. Mission execution was not started."
        )
    stream_identities = {stream_fd: _stream_identity(stream_fd) for stream_fd, _ in _STREAMS}
    for field, path in (("evidence_path", evidence), ("stderr_path", stderr)):
        path_identity = _output_identity(path)
        if path_identity is None:
            continue
        for stream_fd, stream_name in _STREAMS:
            if stream_identities[stream_fd] == path_identity:
                output_action = (
                    "atomically replaces evidence"
                    if field == "evidence_path"
                    else "truncates server stderr"
                )
                raise ConfigError(
                    f"the invoking process {stream_name} is redirected onto the "
                    f"runner-owned output field output.{field} ({path}); the runner "
                    f"{output_action} there, so the shell and the runner would be "
                    "competing writers for one file. "
                    f"Do not redirect process {stream_name} onto runner-owned output "
                    "files: point the redirection at a separate path or leave the "
                    "stream inherited. Mission execution was not started."
                )


def _json_safe(value: object) -> object:
    try:
        json.dumps(value, ensure_ascii=True)
    except (TypeError, ValueError):
        return repr(value)
    return value


def write_evidence(path: Path, value: dict[str, object]) -> None:
    """Atomically publish the only launcher artifact."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.tmp")
    temporary.write_text(
        json.dumps(value, ensure_ascii=True, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    os.replace(temporary, path)


def _server_parameters(config: ServerConfig) -> StdioServerParameters:
    return StdioServerParameters(
        command=sys.executable,
        args=[
            "-m", "rtb.mcp", "--terminal-id", config.terminal_id,
            "--db", str(config.db), "--registry", str(config.registry),
            "--no-active-binding", "--active-binding", str(config.active_binding),
            "--workspace-root", str(config.workspace_root),
            "--kernel-root", str(config.kernel_root), "--no-report",
            *(["--prior-sources", str(config.prior_sources)] if config.prior_sources else []),
            *(["--operational-db", str(config.operational_db)] if config.operational_db else []),
        ],
        env=dict(os.environ),
    )


def _mission_error_record(exc: MissionClientError) -> dict[str, object]:
    return {
        "status": "error",
        "stage": exc.stage,
        "tool": exc.tool,
        "original_error": repr(exc.original_error),
        "original_payload": _json_safe(exc.original_payload),
        "events": list(exc.events),
    }


async def _run(config: RunnerConfig) -> dict[str, object]:
    config.mission.verification_limits()
    events: list[dict[str, object]] = []
    try:
        config.stderr_path.parent.mkdir(parents=True, exist_ok=True)
        with config.stderr_path.open("w", encoding="utf-8") as stderr:
            async with stdio_client(_server_parameters(config.server), errlog=stderr) as (
                read,
                write,
            ):
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    client = UnattendedMissionClient(session, evidence_sink=events.append)
                    try:
                        outcome = await client.run(config.mission)
                    except MissionClientError as exc:
                        return _mission_error_record(exc)
                    return {"status": "success", "outcome": outcome, "events": events}
    except Exception as exc:
        return {
            "status": "error",
            "stage": "transport",
            "tool": "python -m rtb.mcp",
            "original_error": repr(exc),
            "original_payload": None,
            "events": events,
        }


def _print_closure(config: RunnerConfig | None, evidence: dict[str, object]) -> None:
    try:
        campaign = config.mission.bundle.get("campaign", {}) if config else {}
        campaign = campaign if isinstance(campaign, dict) else {}
        market = config.mission.design.get("market", {}) if config else {}
        market = market if isinstance(market, dict) else {}
        summary = project(
            config.server.db if config else None,
            config.mission.candidate_id if config else None,
            evidence,
            run=campaign.get("campaign_id", "unknown"),
            symbol=market.get("symbol", "unknown"),
            timeframe=market.get("timeframe", "unknown"),
        )
        print(render(summary))
    except Exception:
        # A broken projection must never change or conceal the runner's outcome.
        outcome = evidence.get("outcome")
        outcome = outcome if isinstance(outcome, dict) else {}
        terminal = outcome.get("mission_state")
        terminal = terminal if terminal in {
            "APPROVED", "REJECTED", "NEEDS_DECISION", "INSUFFICIENT_EVIDENCE"
        } else ("error" if evidence.get("status") == "error" else "unknown")
        print(render(PipelineSummary(
            "unknown", "unknown", "unknown", terminal,
            (Stage("pipeline", "unknown"),), Measurement("unavailable"),
            Measurement("unavailable"), "Summary projection unavailable",
            "Inspect persisted state and retained evidence",
        )))
    try:
        mission = config.mission if config else None
        source = getattr(mission, "source", None)
        bundle = getattr(mission, "bundle", {})
        campaign = bundle.get("campaign", {}) if isinstance(bundle, dict) else {}
        print(render_ea_reference(
            evidence, design_id=getattr(mission, "design_id", None),
            candidate_id=getattr(mission, "candidate_id", None),
            campaign_id=campaign.get("campaign_id") if isinstance(campaign, dict) else None,
            source_relpath=getattr(mission, "source_relpath", None),
            source_bytes=len(source.encode("utf-8")) if isinstance(source, str) else None,
            library_declaration=getattr(mission, "library_declaration", None),
        ))
    except Exception:
        # EA projection must not duplicate or replace the already printed table,
        # change the exit code/evidence, or leak an arbitrary exception message.
        print("EA reference: unavailable\nEA catalogue: /strategies")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=("Run one unattended mission and print its closure summary "
                     "and retained EA reference.")
    )
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument(
        "--summary-only", action="store_true",
        help="Print retained closure only; never start MCP, dispatch work, or write evidence.",
    )
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        if exc.code != 0:
            _print_closure(None, {"status": "error", "stage": "arguments"})
        raise
    config = None
    try:
        config = load_config(args.config.resolve())
        if args.summary_only:
            try:
                evidence = json.loads(config.evidence_path.read_text(encoding="utf-8"))
                if not isinstance(evidence, dict) or evidence.get("status") not in (
                    "success", "error"
                ):
                    raise ValueError("invalid retained evidence")
            except (OSError, ValueError):
                raise ConfigError("retained closure evidence unavailable or invalid") from None
            _print_closure(config, evidence)
            # Success means the inspection ran, not that the research was approved.
            return 0
        _refuse_output_collisions(config)
        evidence = asyncio.run(_run(config))
        write_evidence(config.evidence_path, evidence)
        _print_closure(config, evidence)
        return 0 if evidence["status"] == "success" else 1
    except (ConfigError, OSError, RuntimeError) as exc:
        print(f"run_unattended_mission: {exc}", file=sys.stderr)
        _print_closure(
            config, {"status": "error", "stage": "config" if config is None else "runner"}
        )
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
