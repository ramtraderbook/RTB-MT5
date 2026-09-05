"""Load pipeline profiles and validate the closed execution-fidelity policy."""

from __future__ import annotations

import json
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from pathlib import Path

from rtb.fidelity import ExecutionFidelityPolicy, parse_execution_fidelity
from rtb.optimization.config import OptimizationAxis, OptimizationConfig
from rtb.robustness.config import MonteCarloConfig
from rtb.sensitivity.config import ParameterPerturbation, SensitivityConfig
from rtb.serialization import canonical_config_json, canonical_monte_carlo_json
from rtb.storage.campaigns import CampaignRobustnessConfigRecord
from rtb.walkforward.config import WalkForwardConfig
from rtb.walkforward.professional import ProfessionalWalkForwardConfig, WalkForwardMode


@dataclass(frozen=True, slots=True)
class PipelineProfile:
    walk_forward: WalkForwardConfig
    sensitivity: SensitivityConfig
    monte_carlo: MonteCarloConfig
    optimization: OptimizationConfig
    smoke: SmokeProfile
    true_walk_forward: ProfessionalWalkForwardConfig | None
    oos_criterion_name: str
    oos_promotion_policy_name: str | None = None
    execution_fidelity: ExecutionFidelityPolicy | None = None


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


def load_profile(path: Path) -> PipelineProfile:
    document = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(document, dict):
        raise ValueError("pipeline profile must be a JSON object")
    required = {"walk_forward", "sensitivity", "monte_carlo", "optimization", "smoke"}
    allowed = required | {
        "execution_fidelity",
        "oos_criterion",
        "oos_promotion_policy",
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
    sensitivity = dict(document["sensitivity"])
    sensitivity["perturbations"] = tuple(
        ParameterPerturbation(**item) for item in sensitivity["perturbations"]
    )
    optimization = dict(document["optimization"])
    optimization["axes"] = tuple(OptimizationAxis(**item) for item in optimization["axes"])
    optimization_config = OptimizationConfig(**optimization)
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
        else None
    )
    if (
        execution_fidelity is not None
        and optimization_config.promotion_shortlist_k != execution_fidelity.shortlist_size
    ):
        raise ValueError(
            "optimization.promotion_shortlist_k must equal the closed "
            "execution_fidelity shortlist_size"
        )
    return PipelineProfile(
        walk_forward=WalkForwardConfig(**document["walk_forward"]),
        sensitivity=SensitivityConfig(**sensitivity),
        monte_carlo=MonteCarloConfig(**monte_carlo),
        optimization=optimization_config,
        smoke=SmokeProfile(**document["smoke"]),
        true_walk_forward=professional,
        oos_criterion_name=oos_criterion_name,
        oos_promotion_policy_name=oos_promotion_policy_name,
        execution_fidelity=execution_fidelity,
    )


def _decode_canonical_json(value: str) -> object:
    """Decode a canonical-config document without JSON numeric type drift."""

    def reject_constant(constant: str) -> object:
        raise ValueError(f"non-standard JSON constant {constant!r}")

    def unique_object(pairs: list[tuple[str, object]]) -> dict[str, object]:
        result: dict[str, object] = {}
        for key, item in pairs:
            if key in result:
                raise ValueError(f"duplicate JSON object key {key!r}")
            result[key] = item
        return result

    return json.loads(
        value,
        parse_float=Decimal,
        parse_int=Decimal,
        parse_constant=reject_constant,
        object_pairs_hook=unique_object,
    )


def _json_values_match(left: object, right: object) -> bool:
    """Compare decoded JSON exactly, except for equivalent number spellings."""
    if isinstance(left, Decimal) and isinstance(right, Decimal):
        return left.is_finite() and right.is_finite() and left == right
    if type(left) is not type(right):
        return False
    if isinstance(left, dict):
        return left.keys() == right.keys() and all(
            _json_values_match(value, right[key]) for key, value in left.items()
        )
    if isinstance(left, list):
        return len(left) == len(right) and all(
            _json_values_match(value, right[index]) for index, value in enumerate(left)
        )
    return left == right


def _canonical_json_matches(profile_json: str, record_json: str) -> bool:
    """Fail closed for malformed records while accepting equivalent JSON numbers."""
    try:
        return _json_values_match(
            _decode_canonical_json(profile_json), _decode_canonical_json(record_json)
        )
    except (TypeError, ValueError, InvalidOperation):
        return False


def profile_matches(profile: PipelineProfile, record: CampaignRobustnessConfigRecord) -> bool:
    return (
        _canonical_json_matches(
            canonical_config_json(profile.walk_forward), record.walk_forward_json
        )
        and _canonical_json_matches(
            canonical_config_json(profile.sensitivity), record.sensitivity_json
        )
        and _canonical_json_matches(
            canonical_monte_carlo_json(profile.monte_carlo), record.monte_carlo_json
        )
        and _canonical_json_matches(
            canonical_config_json(profile.optimization), record.optimization_json
        )
    )


__all__ = ["PipelineProfile", "SmokeProfile", "load_profile", "profile_matches"]
