"""Run one unattended mission through the public MCP stdio protocol only."""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from dataclasses import dataclass
from pathlib import Path

from mcp import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client

from rtb.flow.errors import KernelIntegrityError
from rtb.flow.generation import validate_source_kernel_root
from rtb.mcp.unattended_client import MissionClientError, MissionRunConfig, UnattendedMissionClient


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


@dataclass(frozen=True)
class RunnerConfig:
    server: ServerConfig
    mission: MissionRunConfig
    evidence_path: Path
    stderr_path: Path


_TOP_LEVEL = frozenset({"server", "mission", "output"})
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
    }
)
_MISSION = frozenset({
    "bundle", "authorization", "design", "source", "design_id", "candidate_id", "source_relpath",
    "bind_arguments", "drive_arguments", "idempotency_prefix", "max_polls", "poll_interval_seconds",
})
_OUTPUT = frozenset({"evidence_path", "stderr_path"})
_PROTECTED = frozenset(
    {"campaign_id", "candidate_id", "design_id", "mission_id", "profile", "idempotency_key"}
)


def _object(value: object, name: str) -> dict[str, object]:
    if not isinstance(value, dict):
        raise ConfigError(f"{name} must be an object")
    return value


def _closed(value: dict[str, object], allowed: frozenset[str], name: str) -> None:
    unknown = sorted(set(value) - allowed)
    missing = sorted(allowed - set(value))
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


def load_config(config_path: Path) -> RunnerConfig:
    """Read one closed JSON config; every relative path is config-file relative."""
    try:
        payload = json.loads(config_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ConfigError(f"cannot read config: {exc}") from exc
    root = _object(payload, "config")
    _closed(root, _TOP_LEVEL, "config")
    server_body = _object(root["server"], "server")
    mission_body = _object(root["mission"], "mission")
    output_body = _object(root["output"], "output")
    _closed(server_body, _SERVER, "server")
    _closed(mission_body, _MISSION, "mission")
    _closed(output_body, _OUTPUT, "output")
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
    )
    design_id = _string(mission_body, "design_id")
    bind_arguments = _arguments(mission_body, "bind_arguments")
    staging_root = bind_arguments.get("staging_root")
    if isinstance(staging_root, str) and staging_root:
        staging_path = Path(staging_root)
        if not staging_path.is_absolute():
            staging_path = base / staging_path
        bind_arguments["staging_root"] = str(staging_path.resolve(strict=False))
    drive_arguments = _arguments(mission_body, "drive_arguments")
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
        source=_string(mission_body, "source"),
        design_id=design_id,
        candidate_id=_string(mission_body, "candidate_id"),
        source_relpath=_string(mission_body, "source_relpath"),
        bind_arguments=bind_arguments,
        drive_arguments=drive_arguments,
        profile=server.profile,
        idempotency_prefix=_string(mission_body, "idempotency_prefix"),
        max_polls=mission_body["max_polls"],
        poll_interval_seconds=mission_body["poll_interval_seconds"],
        expected_workspace_dir=str(server.workspace_root / design_id),
    )
    return RunnerConfig(server, mission, evidence_path, stderr_path)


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


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        config = load_config(args.config.resolve())
        evidence = asyncio.run(_run(config))
        write_evidence(config.evidence_path, evidence)
        return 0 if evidence["status"] == "success" else 1
    except (ConfigError, OSError, RuntimeError) as exc:
        print(f"run_unattended_mission: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
