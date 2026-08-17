from __future__ import annotations

import importlib.util
import json
import sqlite3
import sys
from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path

from rtb.orchestrator.bootstrap import load_pipeline_config_file
from rtb.process_inventory import list_terminal_processes, same_executable
from rtb.registry import Mode, load_registry
from rtb.storage.schema import latest_version
from rtb.tester.profile import TesterExecutionProfile

_DECLARED_PROFILE_FIELDS = frozenset(
    (
        "model deposit tester_agent commission_per_lot slippage_points sessions timezone "
        "dataset_snapshot_json dataset_sha256"
    ).split()
)
_CORRECTABLE_OBSERVED_FIELDS = frozenset(
    (
        "currency leverage terminal_build broker data_server account_mode symbol symbol_suffix "
        "symbol_digits point contract_size volume_min volume_max volume_step stops_level_points "
        "freeze_level_points spread_points swap_long swap_short"
    ).split()
)


def _valid_capture_timestamp(value: object) -> bool:
    if not isinstance(value, str) or not value or value.strip() != value:
        return False
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return False
    return parsed.tzinfo is not None and parsed.utcoffset() == UTC.utcoffset(parsed)


def _valid_provenance(
    field: str,
    *,
    source_kind: object,
    source_identity: object,
    captured_at: object,
    verification: object,
    terminal_id: object,
) -> bool:
    if (
        not isinstance(source_identity, str)
        or not source_identity
        or source_identity.strip() != source_identity
        or not isinstance(verification, str)
        or not verification
        or verification.strip() != verification
        or not _valid_capture_timestamp(captured_at)
    ):
        return False
    if field in _DECLARED_PROFILE_FIELDS:
        return source_kind == "declared" and verification == "verified"
    if source_kind == "observed":
        return source_identity == terminal_id and verification == "verified"
    return (
        field in _CORRECTABLE_OBSERVED_FIELDS
        and source_kind == "declared"
        and verification == "operator-corrected"
    )


def _has_complete_profile(conn: sqlite3.Connection) -> bool:
    for profile_id, schema_version, model, profile_json, profile_sha256 in conn.execute(
        "SELECT id,schema_version,model,profile_json,profile_sha256 FROM tester_execution_profiles"
    ):
        try:
            raw_json = str(profile_json)
            if sha256(raw_json.encode("utf-8")).hexdigest() != profile_sha256:
                continue
            identity = json.loads(raw_json)
            if not isinstance(identity, dict):
                continue
            if schema_version == 2:
                identity_fields = identity
                expected = {
                    field: provenance["value"]
                    for field, provenance in identity_fields.items()
                    if isinstance(provenance, dict) and "value" in provenance
                }
                if len(expected) != len(identity_fields):
                    continue
                profile = TesterExecutionProfile.from_json(
                    json.dumps(expected, sort_keys=True, separators=(",", ":"))
                )
            else:
                # Schema-v1 value-only identities remain readable and bindable,
                # but they carry no provenance-bound authority for readiness.
                continue
            if profile.model != model or profile.model != 4:
                continue
        except KeyError, TypeError, ValueError:
            continue
        rows = conn.execute(
            "SELECT field_name,value_json,source_kind,source_identity,captured_at_utc,"
            "verification FROM execution_profile_fields WHERE profile_id=?",
            (profile_id,),
        ).fetchall()
        try:
            actual = {str(row[0]): json.loads(str(row[1])) for row in rows}
        except TypeError, ValueError:
            continue
        if len(rows) != len(expected) or actual != expected:
            continue
        valid = True
        for field, _value, source_kind, source_identity, captured_at, verification in rows:
            field = str(field)
            if not _valid_provenance(
                field,
                source_kind=source_kind,
                source_identity=source_identity,
                captured_at=captured_at,
                verification=verification,
                terminal_id=expected.get("terminal_id"),
            ):
                valid = False
                break
            if identity_fields is not None and identity_fields.get(field) != {
                "value": expected[field],
                "source_kind": source_kind,
                "source_identity": source_identity,
                "captured_at": captured_at,
                "verification": verification,
            }:
                valid = False
                break
        if valid:
            return True
    return False


def diagnose(*, registry_path: Path, database: Path, pipeline: Path) -> dict[str, object]:
    blockers: list[str] = []
    if sys.version_info[:2] != (3, 14):
        blockers.append("locked Python 3.14 environment is not active")
    try:
        registry = load_registry(registry_path)
        research = [item for item in registry if item.mode is Mode.RESEARCH and item.installed]
        if not research:
            blockers.append("no installed research terminal is registered")
        else:
            running = list_terminal_processes()
            for terminal in research:
                if any(same_executable(item.executable_path, terminal.path) for item in running):
                    blockers.append(f"{terminal.id} has a foreign running terminal")
    except Exception as error:  # noqa: BLE001 - doctor reports every setup blocker
        blockers.append(f"terminal registry is unusable: {error}")
    if not database.is_file():
        blockers.append("database does not exist")
    else:
        try:
            uri = f"file:{database.resolve().as_posix()}?mode=ro"
            with sqlite3.connect(uri, uri=True) as conn:
                version = int(conn.execute("PRAGMA user_version").fetchone()[0])
                if version != latest_version():
                    blockers.append(f"database schema is {version}, expected {latest_version()}")
                if not _has_complete_profile(conn):
                    blockers.append("no complete captured execution profile exists")
        except sqlite3.Error as error:
            blockers.append(f"database is unusable: {error}")
    if not pipeline.is_file():
        blockers.append("pipeline configuration does not exist")
    else:
        try:
            load_pipeline_config_file(pipeline)
        except Exception as error:  # noqa: BLE001 - doctor reports every setup blocker
            blockers.append(
                f"pipeline configuration is unusable: {type(error).__name__}: {error}"
            )
    if importlib.util.find_spec("rtb.mcp") is None:
        blockers.append("research MCP binding is unavailable")
    return {"ready": not blockers, "blockers": blockers, "schema_version": latest_version()}
