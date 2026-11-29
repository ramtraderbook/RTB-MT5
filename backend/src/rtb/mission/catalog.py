"""Composable strategy capability catalogue for unattended mission preview.

This is deliberately separate from ``rtb.permissions.Capability``: permission
controls which MCP tools a terminal exposes, while this catalogue describes the
strategy behaviours the verified authoring pipeline knows how to evidence.
Extensions must register a complete immutable ``StrategyCapability`` here (or
through ``register_extension`` during application composition); a bare string
never grants a strategy behaviour.
"""
from __future__ import annotations
# ruff: noqa: I001

from dataclasses import dataclass
from types import MappingProxyType
from typing import Literal


CapabilityKind = Literal["signal", "execution", "other"]


@dataclass(frozen=True, slots=True)
class StrategyCapability:
    name: str
    implementation: str
    required_evidence: tuple[str, ...]
    kind: CapabilityKind = "other"


_BUILT_INS = {
    "closed_bar_signal": StrategyCapability(
        "closed_bar_signal", "rtb.flow.adapters.run_semantic", ("static", "semantic")
    ),
    "tick_signal": StrategyCapability(
        "tick_signal", "rtb.flow.adapters.run_semantic", ("static", "semantic")
    ),
    "fixed_lot": StrategyCapability(
        "fixed_lot", "rtb.flow.validator.validate_strategy_design_for_registration", ("static",)
    ),
    "fixed_cash_risk": StrategyCapability(
        "fixed_cash_risk",
        "rtb.flow.validator.validate_strategy_design_for_registration",
        ("static", "semantic"),
    ),
    "tester_limit_4_observed_bars": StrategyCapability(
        "tester_limit_4_observed_bars", "rtb.tester.backtest.run_backtest",
        ("static", "semantic"), kind="execution",
    ),
}
CATALOG = MappingProxyType(_BUILT_INS)


def resolve_capability(name: str) -> StrategyCapability:
    try:
        return CATALOG[name]
    except KeyError as exc:
        raise ValueError(f"{name!r} is unsupported; extension-required") from exc


def register_extension(capability: StrategyCapability) -> None:
    """Register a reviewed capability during composition, before preview use.

    The production package does not call this dynamically.  An extension must
    provide a unique name, concrete implementation path, and both static and
    semantic evidence where its behaviour affects signals or execution.
    """
    if not capability.name or not capability.implementation or not capability.required_evidence:
        raise ValueError("extension capability requires name, implementation, and evidence")
    if capability.kind not in {"signal", "execution", "other"}:
        raise ValueError("extension capability kind is unsupported")
    if capability.kind in {"signal", "execution"} and not {
        "static", "semantic"
    }.issubset(capability.required_evidence):
        raise ValueError("signal/execution extensions require static and semantic evidence")
    if capability.name in _BUILT_INS:
        raise ValueError(f"capability {capability.name!r} is already registered")
    _BUILT_INS[capability.name] = capability
