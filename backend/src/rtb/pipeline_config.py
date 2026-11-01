"""Load pipeline profiles and validate the closed execution-fidelity policy."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from pathlib import Path

from rtb.fidelity import (
    ExecutionFidelityPolicy,
    default_execution_fidelity,
    parse_execution_fidelity,
)
from rtb.oos_metrics import OOSPromotionPolicy
from rtb.optimization.config import OptimizationConfig
from rtb.optimization.profile_config import AutomaticProfileConfig, parse_optimization_config
from rtb.robustness.config import MonteCarloConfig
from rtb.sensitivity.config import SensitivityConfig
from rtb.sensitivity.profile_config import PercentageOatConfig, parse_sensitivity_config
from rtb.serialization import (
    canonical_config_json,
    canonical_json_matches,
    canonical_monte_carlo_json,
)
from rtb.storage.campaigns import CampaignRobustnessConfigRecord
from rtb.walkforward.config import WalkForwardConfig
from rtb.walkforward.professional import ProfessionalWalkForwardConfig, WalkForwardMode

DEFAULT_M1_TESTER_TIMEOUT_SECONDS = 300.0
"""Default bound, in seconds, for one ordinary Model1 tester dispatch.

Mirrors `rtb.tester.backtest.run_backtest()`'s own `timeout` default and
`rtb.flow.run_limits.DEFAULT_TESTER_TIMEOUT_SECONDS`. Declared locally:
`rtb.pipeline_config` is imported by `rtb.api`, which must never eagerly
import `rtb.orchestrator`, `rtb.tester` or `rtb.flow`, and the mirror is
pinned equal by a test rather than by an import.
"""

MAX_M1_TESTER_TIMEOUT_SECONDS = 3600.0
"""Inclusive upper bound; mirrors `rtb.flow.run_limits.MAX_TESTER_TIMEOUT_SECONDS`."""


def validate_m1_tester_timeout_seconds(value: object) -> float:
    """Fail-closed validation of the optional ordinary-M1 tester bound.

    Pure: stdlib only, no `rtb` import, so this module's import graph (and
    therefore `rtb.api`'s) is unchanged. `bool` is refused explicitly
    because it is an `int` subclass; `None`, `str`, every other type, a
    non-finite value (`0 < nan <= 3600` is `False`), a non-positive value
    and anything above `MAX_M1_TESTER_TIMEOUT_SECONDS` are all refused. An
    accepted `int` is normalized to `float`.

    The range is judged on the RAW value, before any conversion: converting
    first raised `OverflowError` for a huge Python/JSON integer and escaped
    this closed refusal. `int`/`float` comparison is exact in Python, so the
    bound is lossless either way, and `0 < value <= 3600` still excludes
    `NaN`, both infinities, zero/negative values and huge magnitudes of
    either sign -- all of them as the same `ValueError`.
    """
    message = (
        "pipeline profile m1_tester_timeout_seconds must be an int or float in "
        f"(0, {MAX_M1_TESTER_TIMEOUT_SECONDS}], got {value!r}"
    )
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(message)
    if not (0 < value <= MAX_M1_TESTER_TIMEOUT_SECONDS):
        raise ValueError(message)
    return float(value)


def validate_stop_after_in_sample(value: object) -> bool:
    """Fail-closed exact-`bool` validation of the optional IS-only checkpoint.

    Declared locally, like `validate_m1_tester_timeout_seconds()` above and
    for the same reason: this module's import graph (and therefore
    `rtb.api`'s) must stay free of `rtb.orchestrator`, so the check cannot
    borrow `rtb.orchestrator.models._require_stop_after_in_sample()`. The
    two are pinned equal by a test rather than by an import.

    ONLY the two booleans are accepted. `0`, `1`, `None`, `"true"`, floats,
    objects and lists are all refused rather than coerced, because JSON
    `true` and JSON `1` are different declarations and a stopped drive is
    an operator checkpoint, not a truthiness accident.
    """
    if not isinstance(value, bool):
        raise ValueError(
            f"pipeline profile stop_after_in_sample must be a bool, got {value!r}"
        )
    return value


@dataclass(frozen=True, slots=True)
class PipelineProfile:
    walk_forward: WalkForwardConfig
    sensitivity: SensitivityConfig | PercentageOatConfig
    monte_carlo: MonteCarloConfig
    optimization: OptimizationConfig | AutomaticProfileConfig
    smoke: SmokeProfile
    true_walk_forward: ProfessionalWalkForwardConfig | None
    oos_criterion_name: str
    oos_promotion_policy_name: str | None = None
    execution_fidelity: ExecutionFidelityPolicy = field(default_factory=default_execution_fidelity)
    m1_tester_timeout_seconds: float = DEFAULT_M1_TESTER_TIMEOUT_SECONDS
    """Per-dispatch ordinary-M1 tester bound; see `validate_m1_tester_timeout_seconds`."""
    stop_after_in_sample: bool = False
    """Operator checkpoint: stop the canonical drive at persisted `BACKTESTED`.

    `False` (omitted, or explicitly `false`) preserves the normal pipeline.
    `True` makes `run_candidate_pipeline()` pause BEFORE optimization and
    every downstream stage under `OPERATOR_DECISION_REQUIRED`; the in-sample
    measurement already persisted is kept as evidence, never reinterpreted
    as rejection, approval or budget exhaustion. See
    `rtb.orchestrator.models.PipelineConfigs.stop_after_in_sample`.
    """

    def to_oos_promotion_policy(self) -> OOSPromotionPolicy | None:
        return (
            OOSPromotionPolicy.current_professional()
            if self.oos_promotion_policy_name == "professional"
            else None
        )

    def to_pipeline_configs(self):
        """Adapt this already-parsed document for the legacy driver seam."""
        from rtb.orchestrator.models import PipelineConfigs, SmokeConfig, default_oos_criterion

        return PipelineConfigs(
            walk_forward=self.walk_forward,
            sensitivity=self.sensitivity,
            monte_carlo=self.monte_carlo,
            optimization=self.optimization,
            smoke=SmokeConfig(
                window_days=self.smoke.window_days,
                min_smoke_trades=self.smoke.min_smoke_trades,
            ),
            true_walk_forward=self.true_walk_forward,
            oos_criterion=default_oos_criterion,
            oos_promotion_policy=self.to_oos_promotion_policy(),
            execution_fidelity=self.execution_fidelity,
            m1_tester_timeout_seconds=self.m1_tester_timeout_seconds,
            stop_after_in_sample=self.stop_after_in_sample,
        )


@dataclass(frozen=True, slots=True)
class LoadedPipelineProfile:
    """A profile parsed from, and cryptographically bound to, one byte read."""

    profile: PipelineProfile
    sha256: str


@dataclass(frozen=True, slots=True)
class SmokeProfile:
    """Tester-free mechanical smoke declaration used for readiness validation."""

    window_days: int
    min_smoke_trades: int = 1

    def __post_init__(self) -> None:
        if (
            isinstance(self.window_days, bool)
            or not isinstance(self.window_days, int)
            or self.window_days <= 0
        ):
            raise ValueError(f"smoke.window_days must be an int >= 1, got {self.window_days!r}")
        if (
            isinstance(self.min_smoke_trades, bool)
            or not isinstance(self.min_smoke_trades, int)
            or self.min_smoke_trades < 1
        ):
            raise ValueError(
                f"smoke.min_smoke_trades must be an int >= 1, got {self.min_smoke_trades!r}"
            )


def load_profile_document(path: Path) -> LoadedPipelineProfile:
    """Read, validate, and digest a profile atomically from one byte sequence."""
    raw = path.read_bytes()
    document = json.loads(raw)
    if not isinstance(document, dict):
        raise ValueError("pipeline profile must be a JSON object")
    required = {"walk_forward", "sensitivity", "monte_carlo", "optimization", "smoke"}
    allowed = required | {
        "execution_fidelity",
        "m1_tester_timeout_seconds",
        "oos_criterion",
        "oos_promotion_policy",
        "stop_after_in_sample",
        "true_walk_forward",
    }
    if missing := required - set(document):
        raise ValueError(f"pipeline profile is missing required sections: {sorted(missing)!r}")
    if unknown := set(document) - allowed:
        raise ValueError(f"pipeline profile has unknown sections: {sorted(unknown)!r}")
    oos_criterion_name = document.get("oos_criterion", "default")
    if oos_criterion_name != "default":
        raise ValueError("pipeline profile oos_criterion must be the closed name 'default'")
    oos_promotion_policy_name = document.get("oos_promotion_policy")
    if oos_promotion_policy_name not in (None, "professional"):
        raise ValueError(
            "pipeline profile oos_promotion_policy must be the fixed name 'professional'"
        )
    sensitivity_config = parse_sensitivity_config(document["sensitivity"])
    optimization_config = parse_optimization_config(document["optimization"])
    monte_carlo = dict(document["monte_carlo"])
    if "methods" in monte_carlo:
        monte_carlo["methods"] = tuple(monte_carlo["methods"])
    professional = None
    if "true_walk_forward" in document:
        raw_professional = document["true_walk_forward"]
        if not isinstance(raw_professional, dict):
            raise ValueError("pipeline profile true_walk_forward must be a JSON object")
        try:
            professional = ProfessionalWalkForwardConfig(
                **{**raw_professional, "mode": WalkForwardMode(raw_professional.get("mode"))}
            )
        except (TypeError, ValueError) as error:
            raise ValueError(f"pipeline profile true_walk_forward is invalid: {error}") from error
    execution_fidelity = (
        parse_execution_fidelity(document["execution_fidelity"])
        if "execution_fidelity" in document
        else default_execution_fidelity()
    )
    if optimization_config.promotion_shortlist_k != execution_fidelity.shortlist_size:
        raise ValueError(
            "optimization.promotion_shortlist_k must equal the closed "
            "execution_fidelity shortlist_size"
        )
    return LoadedPipelineProfile(
        profile=PipelineProfile(
            walk_forward=WalkForwardConfig(**document["walk_forward"]),
            sensitivity=sensitivity_config,
            monte_carlo=MonteCarloConfig(**monte_carlo),
            optimization=optimization_config,
            smoke=SmokeProfile(**document["smoke"]),
            true_walk_forward=professional,
            oos_criterion_name=oos_criterion_name,
            oos_promotion_policy_name=oos_promotion_policy_name,
            execution_fidelity=execution_fidelity,
            m1_tester_timeout_seconds=validate_m1_tester_timeout_seconds(
                document.get(
                    "m1_tester_timeout_seconds", DEFAULT_M1_TESTER_TIMEOUT_SECONDS
                )
            ),
            stop_after_in_sample=validate_stop_after_in_sample(
                document.get("stop_after_in_sample", False)
            ),
        ),
        sha256=hashlib.sha256(raw).hexdigest(),
    )


def load_profile(path: Path) -> PipelineProfile:
    """Load a profile for callers that do not need its byte identity."""
    return load_profile_document(path).profile


def profile_matches(profile: PipelineProfile, record: CampaignRobustnessConfigRecord) -> bool:
    return (
        canonical_json_matches(
            canonical_config_json(profile.walk_forward), record.walk_forward_json
        )
        and canonical_json_matches(
            canonical_config_json(profile.sensitivity), record.sensitivity_json
        )
        and canonical_json_matches(
            canonical_monte_carlo_json(profile.monte_carlo), record.monte_carlo_json
        )
        and canonical_json_matches(
            canonical_config_json(profile.optimization), record.optimization_json
        )
    )


__all__ = [
    "DEFAULT_M1_TESTER_TIMEOUT_SECONDS",
    "LoadedPipelineProfile",
    "MAX_M1_TESTER_TIMEOUT_SECONDS",
    "PipelineProfile",
    "SmokeProfile",
    "load_profile",
    "load_profile_document",
    "profile_matches",
    "validate_m1_tester_timeout_seconds",
    "validate_stop_after_in_sample",
]
