from __future__ import annotations

import importlib.util
import json
import sqlite3
import sys
from datetime import UTC, datetime
from pathlib import Path

from rtb.campaign.robustness_config_store import (
    canonical_config_json,
    canonical_monte_carlo_json,
)
from rtb.campaign_scope import required_evaluation_windows
from rtb.orchestrator.bootstrap import load_pipeline_config_file, resolve_pipeline_jobs_root
from rtb.orchestrator.models import PipelineConfigs
from rtb.process_inventory import list_terminal_processes, same_executable
from rtb.registry import Mode, load_registry
from rtb.storage.campaigns import (
    CampaignRepository,
    CampaignRobustnessConfigRepository,
    CampaignTrueWalkForwardConfigRepository,
    ExecutionProfileRepository,
)
from rtb.storage.schema import latest_version
from rtb.tester.professional_profile import require_professional_profile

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
    return any(item.readiness == "READY" for item in ExecutionProfileRepository(conn).list_stored())


def _has_driver_ready_campaign(
    conn: sqlite3.Connection, *, terminal_ids: set[str], configs: PipelineConfigs
) -> bool:
    """Return whether one stored campaign passes the driver's profile preflight."""
    if configs.true_walk_forward is None:
        return False
    expected_configs = (
        canonical_config_json(configs.walk_forward),
        canonical_config_json(configs.sensitivity),
        canonical_monte_carlo_json(configs.monte_carlo),
        canonical_config_json(configs.optimization),
    )
    profile_repo = ExecutionProfileRepository(conn)
    robustness_repo = CampaignRobustnessConfigRepository(conn)
    professional_repo = CampaignTrueWalkForwardConfigRepository(conn)
    for campaign in CampaignRepository(conn).list_campaigns():
        projection = profile_repo.project_for_campaign(campaign.id)
        if projection.profile_id is None or projection.decisive_status != "PROFILE_ELIGIBLE":
            continue
        persisted = robustness_repo.get(campaign.id)
        professional = professional_repo.get(campaign.id)
        if (
            persisted is None
            or professional is None
            or (
                persisted.walk_forward_json,
                persisted.sensitivity_json,
                persisted.monte_carlo_json,
                persisted.optimization_json,
            )
            != expected_configs
            or not configs.true_walk_forward.matches_persisted_json(professional.config_json)
        ):
            continue
        try:
            spec = json.loads(campaign.spec_json)
            symbol = spec["symbol"]
            period = spec["timeframe"]
            if (
                not isinstance(symbol, str)
                or not symbol
                or not isinstance(period, str)
                or not period
            ):
                continue
            runtime_profile = profile_repo.runtime_projection(projection.profile_id).runtime_profile
            windows = required_evaluation_windows(campaign, configs)
            for terminal_id in terminal_ids:
                try:
                    require_professional_profile(
                        runtime_profile,
                        terminal_id=terminal_id,
                        symbol=symbol,
                        period=period,
                        windows=windows,
                    )
                except ValueError:
                    continue
                return True
        except (KeyError, TypeError, ValueError, json.JSONDecodeError):
            continue
    return False


def diagnose(*, registry_path: Path, database: Path, pipeline: Path) -> dict[str, object]:
    blockers: list[str] = []
    research_terminal_ids: set[str] | None = None
    configs: PipelineConfigs | None = None
    if sys.version_info[:2] != (3, 14):
        blockers.append("locked Python 3.14 environment is not active")
    try:
        registry = load_registry(registry_path)
        research = [item for item in registry if item.mode is Mode.RESEARCH and item.installed]
        if not research:
            blockers.append("no installed research terminal is registered")
        else:
            research_terminal_ids = {item.id for item in research}
            running = list_terminal_processes()
            for terminal in research:
                if any(same_executable(item.executable_path, terminal.path) for item in running):
                    blockers.append(f"{terminal.id} has a foreign running terminal")
    except Exception as error:  # noqa: BLE001 - doctor reports every setup blocker
        blockers.append(f"terminal registry is unusable: {error}")
    if not pipeline.is_file():
        blockers.append("pipeline configuration does not exist")
    else:
        try:
            resolve_pipeline_jobs_root(pipeline)
            configs = load_pipeline_config_file(pipeline)
        except Exception as error:  # noqa: BLE001 - doctor reports every setup blocker
            blockers.append(f"pipeline configuration is unusable: {type(error).__name__}: {error}")
    if not database.is_file():
        blockers.append("database does not exist")
    else:
        try:
            uri = f"file:{database.resolve().as_posix()}?mode=ro"
            with sqlite3.connect(uri, uri=True) as conn:
                version = int(conn.execute("PRAGMA user_version").fetchone()[0])
                if version != latest_version():
                    blockers.append(f"database schema is {version}, expected {latest_version()}")
                elif (
                    research_terminal_ids is not None
                    and configs is not None
                    and not _has_driver_ready_campaign(
                        conn, terminal_ids=research_terminal_ids, configs=configs
                    )
                ):
                    blockers.append(
                        "no campaign is bound to a READY execution profile accepted by the "
                        "professional driver"
                    )
        except sqlite3.Error as error:
            blockers.append(f"database is unusable: {error}")
    if importlib.util.find_spec("rtb.mcp") is None:
        blockers.append("research MCP binding is unavailable")
    return {"ready": not blockers, "blockers": blockers, "schema_version": latest_version()}
