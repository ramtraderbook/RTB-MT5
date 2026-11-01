"""Sanctioned professional profile preparation and campaign bootstrap composition."""

from __future__ import annotations

import hashlib
import json
import sqlite3
import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime

from rtb.campaign.robustness_config_store import canonical_config_json, canonical_monte_carlo_json
from rtb.campaign_scope import required_evaluation_windows
from rtb.fidelity import ExecutionFidelityPolicy
from rtb.orchestrator.models import PipelineConfigs
from rtb.owned_process import OwnedProcessLauncher
from rtb.policy_admission import (
    require_cost_compatible_profile,
    require_declared_risk_policy,
    require_declared_sensitivity_criterion,
)
from rtb.real_tick_admission import (
    CoverageAvailabilityTable,
    require_complete_real_tick_coverage,
)
from rtb.registry import TerminalConfig
from rtb.storage.campaigns import (
    Campaign,
    CampaignRepository,
    CampaignRobustnessConfigInput,
    ExecutionProfileRepository,
    validate_campaign_declaration,
)
from rtb.storage.evidence import load_professional_evidence_authority
from rtb.tester.professional_profile import require_professional_profile
from rtb.tester.profile_probe import (
    capture_budget_microseconds,
    capture_evaluation_manifest_owned,
    capture_profile,
    require_profile_capture_available,
)
from rtb.tester.tickdata import require_real_tick_coverage


@dataclass(frozen=True, slots=True)
class ProfessionalCampaignRequest:
    campaign_id: str
    spec: Mapping[str, object]
    limits: Mapping[str, float]
    train_start_utc: str
    train_end_utc: str
    validation_start_utc: str
    validation_end_utc: str
    oos_start_utc: str
    oos_end_utc: str
    symbol: str
    period: str
    real_tick_admission_policy: str = "legacy-unspecified"
    capture_wall_clock_seconds: float = 600.0
    screening_opt_in: bool = False

    def __post_init__(self) -> None:
        capture_budget_microseconds(self.capture_wall_clock_seconds)
        if self.real_tick_admission_policy not in {
            "legacy-unspecified",
            "real-ticks-only",
        }:
            raise ValueError("real_tick_admission_policy is invalid")


@dataclass(frozen=True, slots=True)
class ProfessionalProfilePreparationResult:
    """A selectable, profile-only preparation; it has no campaign side effect."""

    profile_id: int
    real_tick_admission_policy: str
    real_tick_coverage: CoverageAvailabilityTable
    capture_operation_id: str


@dataclass(frozen=True, slots=True)
class ProfessionalCaptureResult:
    profile_id: int
    campaign_id: int
    public_campaign_id: str
    real_tick_admission_policy: str = "legacy-unspecified"
    real_tick_coverage: CoverageAvailabilityTable = ()
    capture_operation_id: str = ""


def _evaluation_windows(
    request: ProfessionalCampaignRequest, configs: PipelineConfigs
) -> tuple[tuple[str, str], ...]:
    if configs.true_walk_forward is None:
        raise ValueError("professional capture requires true_walk_forward configuration")
    validate_campaign_declaration(
        limits=request.limits,
        train_start_utc=request.train_start_utc,
        train_end_utc=request.train_end_utc,
        validation_start_utc=request.validation_start_utc,
        validation_end_utc=request.validation_end_utc,
        oos_start_utc=request.oos_start_utc,
        oos_end_utc=request.oos_end_utc,
    )
    scope = Campaign(
        0,
        request.campaign_id,
        json.dumps(dict(request.spec), sort_keys=True),
        json.dumps(dict(request.limits), sort_keys=True),
        request.train_start_utc,
        request.train_end_utc,
        request.validation_start_utc,
        request.validation_end_utc,
        request.oos_start_utc,
        request.oos_end_utc,
        "ACTIVE",
        "",
    )
    return required_evaluation_windows(scope, configs)


def prepare_professional_profile(
    conn: sqlite3.Connection,
    terminal: TerminalConfig,
    request: ProfessionalCampaignRequest,
    profile_declarations: Mapping[str, object],
    configs: PipelineConfigs,
    *,
    launcher: OwnedProcessLauncher,
) -> ProfessionalProfilePreparationResult:
    """Capture and validate a selectable Model-4 profile without creating a campaign."""
    windows = _evaluation_windows(request, configs)
    if profile_declarations.get("model") != 4:
        raise ValueError("professional capture requires MT5 Model 4")
    if profile_declarations.get("symbol") != request.symbol:
        raise ValueError("profile symbol differs from campaign symbol")

    timeout = request.capture_wall_clock_seconds
    require_profile_capture_available(conn, terminal, launcher=launcher, timeout=timeout)
    # The same authority required by professional execution must exist before
    # starting an owned terminal or observing external data.
    load_professional_evidence_authority(required=True)
    empty_snapshot = "{}"
    declarations = {
        **dict(profile_declarations),
        "dataset_snapshot_json": empty_snapshot,
        "dataset_sha256": hashlib.sha256(empty_snapshot.encode()).hexdigest(),
    }
    capture_operation_id = uuid.uuid4().hex
    profile_id = capture_profile(
        conn,
        terminal,
        declarations,
        launcher=launcher,
        post_observation_dataset_snapshot=lambda operation_id, deadline: (
            capture_evaluation_manifest_owned(
                conn,
                operation_id,
                deadline,
                terminal,
                symbol=request.symbol,
                period=request.period,
                windows=windows,
                launcher=launcher,
            )
        ),
        timeout=timeout,
        actor="professional-capture",
        operation_id=capture_operation_id,
        profile_validator=lambda profile: require_complete_real_tick_coverage(
            require_real_tick_coverage(
                require_professional_profile(
                    profile,
                    terminal_id=terminal.id,
                    symbol=request.symbol,
                    period=request.period,
                    windows=windows,
                )
            )
        ),
    )

    profiles = ExecutionProfileRepository(conn)
    profiles.get_selectable(profile_id)
    runtime = profiles.runtime_projection(profile_id).runtime_profile
    manifest = require_professional_profile(
        runtime,
        terminal_id=terminal.id,
        symbol=request.symbol,
        period=request.period,
        windows=windows,
    )
    coverage_table = require_complete_real_tick_coverage(
        require_real_tick_coverage(manifest)
    )
    return ProfessionalProfilePreparationResult(
        profile_id,
        request.real_tick_admission_policy,
        coverage_table,
        capture_operation_id,
    )


def capture_professional_campaign(
    conn: sqlite3.Connection,
    terminal: TerminalConfig,
    request: ProfessionalCampaignRequest,
    profile_declarations: Mapping[str, object],
    configs: PipelineConfigs,
    *,
    launcher: OwnedProcessLauncher,
) -> ProfessionalCaptureResult:
    """Preserve combined capture by composing profile preparation and campaign binding."""
    # T2b/T3c: declaration completeness is refused before the terminal profile
    # capture starts, so nothing is prepared.
    require_declared_risk_policy(configs.monte_carlo, surface="professional capture")
    require_declared_sensitivity_criterion(configs.sensitivity, surface="professional capture")
    preparation = prepare_professional_profile(
        conn, terminal, request, profile_declarations, configs, launcher=launcher
    )
    # T3c: the prepared profile must support the declared cost stress before any
    # campaign write. A refusal keeps the prepared profile usable for later runs.
    require_cost_compatible_profile(
        conn,
        profile_id=preparation.profile_id,
        config=configs.monte_carlo,
        train_start_utc=request.train_start_utc,
        train_end_utc=request.train_end_utc,
        oos_start_utc=request.oos_start_utc,
        surface="professional capture",
    )
    windows = _evaluation_windows(request, configs)
    config = CampaignRobustnessConfigInput(
        walk_forward_json=canonical_config_json(configs.walk_forward),
        sensitivity_json=canonical_config_json(configs.sensitivity),
        monte_carlo_json=canonical_monte_carlo_json(configs.monte_carlo),
        optimization_json=canonical_config_json(configs.optimization),
        true_walk_forward_json=configs.true_walk_forward.canonical_json(),
        real_tick_admission_policy=request.real_tick_admission_policy,
    )
    spec = {**dict(request.spec), "symbol": request.symbol, "timeframe": request.period}
    campaign = CampaignRepository(conn).create(
        campaign_id=request.campaign_id,
        spec_json=json.dumps(spec, sort_keys=True),
        limits=request.limits,
        train_start_utc=request.train_start_utc,
        train_end_utc=request.train_end_utc,
        validation_start_utc=request.validation_start_utc,
        validation_end_utc=request.validation_end_utc,
        oos_start_utc=request.oos_start_utc,
        oos_end_utc=request.oos_end_utc,
        created_at_utc=datetime.now(UTC).isoformat(timespec="seconds").replace("+00:00", "Z"),
        robustness_config=config,
        selectable_execution_profile_id=preparation.profile_id,
        execution_profile_symbol=request.symbol,
        execution_profile_period=request.period,
        execution_profile_windows=windows,
        screening_opt_in=request.screening_opt_in,
        execution_fidelity=ExecutionFidelityPolicy(),
        oos_promotion_policy=configs.oos_promotion_policy,
    )
    return ProfessionalCaptureResult(
        preparation.profile_id,
        campaign.id,
        campaign.campaign_id,
        preparation.real_tick_admission_policy,
        preparation.real_tick_coverage,
        preparation.capture_operation_id,
    )


__all__ = [
    "ProfessionalCampaignRequest",
    "ProfessionalCaptureResult",
    "ProfessionalProfilePreparationResult",
    "capture_professional_campaign",
    "prepare_professional_profile",
]
