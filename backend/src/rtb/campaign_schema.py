"""Versioned, backend-owned descriptors for the campaign creation form."""

from __future__ import annotations

import json
from dataclasses import MISSING, fields
from typing import Any, get_args, get_origin, get_type_hints

from rtb.optimization.config import OptimizationAxis, OptimizationConfig
from rtb.robustness.config import MonteCarloConfig
from rtb.sensitivity.config import ParameterPerturbation, SensitivityConfig
from rtb.storage.campaigns import REQUIRED_LIMIT_KEYS
from rtb.walkforward.config import ProfessionalWalkForwardConfig, WalkForwardConfig

SCHEMA_VERSION = 1


def _kind(annotation: object) -> str:
    args = tuple(arg for arg in get_args(annotation) if arg is not type(None))
    base = args[0] if len(args) == 1 else annotation
    origin = get_origin(base)
    if origin in (list, tuple):
        return "collection"
    if base is bool:
        return "boolean"
    if base is int:
        return "integer"
    if base in (float, int | float):
        return "number"
    return "string"


def _collection_item_kind(annotation: object) -> str | None:
    args = tuple(arg for arg in get_args(annotation) if arg is not type(None))
    base = args[0] if len(args) == 1 else annotation
    if get_origin(base) not in (list, tuple):
        return None
    item_args = tuple(arg for arg in get_args(base) if arg is not Ellipsis)
    return _kind(item_args[0]) if item_args else "string"


def _dataclass_fields(
    cls: type[Any], prefix: str, *, required_all: bool = False
) -> list[dict[str, object]]:
    result: list[dict[str, object]] = []
    hints = get_type_hints(cls)
    for item in fields(cls):
        annotation = hints[item.name]
        nullable = type(None) in get_args(annotation)
        descriptor: dict[str, object] = {
            "path": f"{prefix}.{item.name}",
            "kind": _kind(annotation),
            "required": required_all
            or (item.default is MISSING and item.default_factory is MISSING),
            "nullable": nullable,
            "collection": _kind(annotation) == "collection",
            "write_once": True,
        }
        if item_kind := _collection_item_kind(annotation):
            descriptor["item_kind"] = item_kind
        if item.default is not MISSING and item.default is not None:
            descriptor["default"] = item.default
            if descriptor["kind"] in {"integer", "number"}:
                descriptor["default_literal"] = json.dumps(item.default)
        result.append(descriptor)
    return result


def campaign_creation_schema() -> dict[str, object]:
    """Return form metadata derived from the domain dataclasses on every call."""
    integer_limits = {
        "max_candidates",
        "max_generations",
        "max_optimization_passes",
        "max_parameter_count",
    }
    descriptors: list[dict[str, object]] = [
        {
            "path": f"limits.{name}",
            "kind": "integer" if name in integer_limits else "number",
            "required": True,
            "nullable": False,
            "collection": False,
            "write_once": True,
        }
        for name in REQUIRED_LIMIT_KEYS
    ]
    descriptors += _dataclass_fields(WalkForwardConfig, "robustness_config.walk_forward")
    descriptors += _dataclass_fields(SensitivityConfig, "robustness_config.sensitivity")
    descriptors += _dataclass_fields(MonteCarloConfig, "robustness_config.monte_carlo")
    descriptors += _dataclass_fields(OptimizationConfig, "robustness_config.optimization")
    descriptors += _dataclass_fields(
        ProfessionalWalkForwardConfig,
        "robustness_config.true_walk_forward",
        required_all=True,
    )
    # Seed is accepted by the engine object but deliberately not part of a campaign pin.
    # The declared risk policy is a nested, versioned object that the HTTP request
    # model does not accept yet (T2b), so the form must not offer it as a scalar.
    descriptors = [
        item
        for item in descriptors
        if item["path"]
        not in {"robustness_config.monte_carlo.seed", "robustness_config.monte_carlo.risk_policy"}
    ]
    descriptors += _dataclass_fields(
        ParameterPerturbation, "robustness_config.sensitivity.perturbations[]"
    )
    descriptors += _dataclass_fields(OptimizationAxis, "robustness_config.optimization.axes[]")
    return {"schema_version": SCHEMA_VERSION, "fields": descriptors}


__all__ = ["SCHEMA_VERSION", "campaign_creation_schema"]
