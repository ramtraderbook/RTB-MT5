"""The default risk-adjusted objective for `rtb.optimization` (change
`phase-9b-candidate-optimization`, PR1).

`Objective` is an injectable `(OptimizationPointResult) -> float | None`
function -- `None` means "not selectable", never a sentinel float
(mirrors the fail-closed spirit of every other engine in this codebase
that separates "no valid result" from "a real, possibly negative,
value"). `mar_objective()` builds the DEFAULT objective (design decision
"Objective"): `net_profit / max_drawdown` (a MAR-like, risk-adjusted
return-over-drawdown ratio), fail-closed non-selectable when:

  - `total_trades < min_trades_per_point` (insufficient evidence);
  - `net_profit <= 0` (unprofitable or breakeven -- never worth
    selecting as "best" regardless of drawdown);
  - `max_drawdown <= 0` (a non-positive drawdown makes the ratio
    meaningless or an undefined/negative division -- never divides);
  - the computed score is not `math.isfinite()` (defense-in-depth
    against a NaN/inf sneaking through despite the guards above).

`objective_from_config()` builds the default objective from an
`OptimizationConfig`'s own `min_trades_per_point`, mirroring
`rtb.sensitivity.sensitivity_gate.sensitivity_criterion_from_config()`'s
"config's own field drives its own default" pattern."""

from __future__ import annotations

import math
from collections.abc import Callable

from rtb.optimization.config import OptimizationConfig
from rtb.optimization.models import OptimizationPointResult

__all__ = ["DEFAULT_OBJECTIVE_NAME", "Objective", "mar_objective", "objective_from_config"]

DEFAULT_OBJECTIVE_NAME = "net_profit_over_max_drawdown"
"""The name persisted alongside `OptimizationResult.objective_name` --
identifies WHICH objective produced `best_score`/`best_params`, so a
gate or future reader can tell a default-objective evaluation apart from
a caller-injected custom one."""

Objective = Callable[[OptimizationPointResult], "float | None"]
"""An injectable `(OptimizationPointResult) -> float | None` scoring
function -- `None` means "not selectable"."""


def mar_objective(min_trades_per_point: int) -> Objective:
    """Build the DEFAULT objective: `net_profit / max_drawdown`,
    fail-closed non-selectable per this module's docstring."""

    def _objective(result: OptimizationPointResult) -> float | None:
        if result.total_trades < min_trades_per_point:
            return None
        if result.net_profit <= 0:
            return None
        if result.max_drawdown <= 0:
            return None
        score = result.net_profit / result.max_drawdown
        if not math.isfinite(score):
            return None
        return score

    return _objective


def objective_from_config(config: OptimizationConfig) -> Objective:
    """Build the default objective FROM an `OptimizationConfig`'s own
    `min_trades_per_point` -- the fix that makes that field actually
    CONSUMED by production code from the start (the walk-forward/
    sensitivity lesson: a config field validated at construction time but
    read by nothing until a later fix added the consuming factory)."""
    return mar_objective(config.min_trades_per_point)
