"""`AuditThresholdConfig` + `MetricTolerance` (change
`phase-7-audit-tooling`, PR2, spec `audit-verdict`, requirement
"AuditThresholdConfig Is Fail-Closed and Bounded").

Frozen and slotted, mirroring `rtb.robustness.config.MonteCarloConfig`'s
discipline: `__post_init__` validates fail-closed via `_validate()`,
raising `rtb.audit.errors.AuditError` immediately at construction time
so an invalid config can never reach `evaluate_audit()`. JSON-
serializable (`to_dict()`/`to_json()`) with a fixed key order, mirroring
`rtb.analytics.models`'s determinism discipline.

The SAME `AuditThresholdConfig` and criterion apply regardless of
whether the audited account is demo or real -- there is deliberately no
account-kind branch anywhere in this module (spec requirement "Same
config applies to demo and real")."""

from __future__ import annotations

import json
import math
from dataclasses import dataclass, field

# Design decision "AuditThresholdConfig + criterion": a tolerance's
# `metric` must be one of `compare_to_baseline()`'s own compared metric
# names -- reusing that fixed set (rather than duplicating it here)
# keeps the two from silently drifting apart, mirroring
# `rtb.sensitivity.config`'s single-source-of-truth discipline.
from rtb.analytics.baseline import _METRIC_NAMES
from rtb.audit.errors import AuditError

__all__ = ["DEFAULT_BALANCE_TOLERANCE", "AuditThresholdConfig", "MetricTolerance"]

# Shared default (opportunistic cleanup, `jd-fix-round-1`) for the
# live-terminal balance cross-check tolerance -- both
# `AuditThresholdConfig.balance_tolerance` (this module) and
# `rtb.audit.adapter.adapt_live_deals()`'s own `balance_tolerance`
# parameter default to this SAME value, so the two can never silently
# drift apart.
DEFAULT_BALANCE_TOLERANCE = 0.01

_VALID_ADVERSE_DIRECTIONS = ("above", "below")


def _validate_tolerance(tolerance: MetricTolerance) -> None:
    if not tolerance.metric:
        raise AuditError("MetricTolerance.metric must be non-empty")
    if tolerance.metric not in _METRIC_NAMES:
        raise AuditError(
            f"MetricTolerance.metric {tolerance.metric!r} is not a known "
            f"BaselineComparison metric; expected one of {_METRIC_NAMES!r}"
        )
    if tolerance.adverse not in _VALID_ADVERSE_DIRECTIONS:
        raise AuditError(
            f"MetricTolerance({tolerance.metric!r}).adverse must be one of "
            f"{_VALID_ADVERSE_DIRECTIONS!r}, got {tolerance.adverse!r}"
        )
    if not math.isfinite(tolerance.max_adverse_pct) or tolerance.max_adverse_pct <= 0.0:
        raise AuditError(
            f"MetricTolerance({tolerance.metric!r}).max_adverse_pct must be a finite "
            f"value > 0, got {tolerance.max_adverse_pct!r}"
        )


@dataclass(frozen=True, slots=True)
class MetricTolerance:
    """One gated metric's adverse-deviation tolerance -- `adverse` names
    the direction of deviation that counts as BAD ("above" or "below"
    the baseline), `max_adverse_pct` caps how large an adverse
    `delta_pct` is tolerated before this metric breaches."""

    metric: str
    adverse: str
    max_adverse_pct: float

    def __post_init__(self) -> None:
        _validate_tolerance(self)

    def to_dict(self) -> dict[str, object]:
        return {
            "metric": self.metric,
            "adverse": self.adverse,
            "max_adverse_pct": self.max_adverse_pct,
        }


def _default_tolerances() -> tuple[MetricTolerance, ...]:
    return (
        MetricTolerance("net_profit", "below", 50.0),
        MetricTolerance("profit_factor", "below", 30.0),
        MetricTolerance("win_rate", "below", 30.0),
        MetricTolerance("max_drawdown_percent", "above", 50.0),
    )


def _validate_config(config: AuditThresholdConfig) -> None:
    if not config.tolerances:
        raise AuditError("AuditThresholdConfig.tolerances must be non-empty")
    metrics = [t.metric for t in config.tolerances]
    if len(metrics) != len(set(metrics)):
        raise AuditError(
            f"AuditThresholdConfig.tolerances must have unique metric names, got {metrics!r}"
        )
    if config.min_trades < 1:
        raise AuditError(
            f"AuditThresholdConfig.min_trades must be >= 1, got {config.min_trades!r}"
        )
    if not math.isfinite(config.balance_tolerance) or config.balance_tolerance < 0.0:
        raise AuditError(
            "AuditThresholdConfig.balance_tolerance must be a finite value >= 0, got "
            f"{config.balance_tolerance!r}"
        )


@dataclass(frozen=True, slots=True)
class AuditThresholdConfig:
    """Fail-closed, bounded audit threshold policy (spec `audit-verdict`).
    The SAME instance and criterion apply to demo and real accounts --
    no account-kind branch anywhere. `min_trades` mirrors
    `MonteCarloConfig.min_trades`'s default; `balance_tolerance` is the
    live-terminal cross-check tolerance `rtb.audit.adapter.
    adapt_live_deals()` consumes, in account currency units."""

    tolerances: tuple[MetricTolerance, ...] = field(default_factory=_default_tolerances)
    min_trades: int = 30
    balance_tolerance: float = DEFAULT_BALANCE_TOLERANCE

    def __post_init__(self) -> None:
        _validate_config(self)

    def to_dict(self) -> dict[str, object]:
        return {
            "tolerances": [t.to_dict() for t in self.tolerances],
            "min_trades": self.min_trades,
            "balance_tolerance": self.balance_tolerance,
        }

    def to_json(self) -> str:
        """Compact, deterministic JSON serialization -- the same config
        ALWAYS produces byte-identical output."""
        return json.dumps(self.to_dict(), separators=(",", ":"))
