"""`rtb.optimization` -- deterministic in-sample parameter-optimization
engine for a `BACKTESTED` candidate (change `phase-9b-candidate-
optimization`).

Structurally mirrors `rtb.sensitivity` (`config`/`grid`/`models`/
`errors`/`runner`), with three deliberate shape differences: the grid is
a full CROSS-PRODUCT over every declared axis (never OAT), point
selection picks the single best-scoring point under an injectable
risk-adjusted `Objective` (never an aggregate stability statistic), and
the in-sample window is REQUIRED, no-default keyword-only
(`from_date`/`to_date` on `run_optimization()`) -- this package never
reads or references a campaign's `oos_start_utc`/`oos_end_utc`; OOS
leakage is therefore structurally impossible, not merely
policy-forbidden.

Public surface: `OptimizationAxis`, `OptimizationConfig`,
`OptimizationGridPoint`, `OptimizationPointResult`, `OptimizationResult`,
`build_optimization_result()`, `whole_grid_unprofitable()`,
`generate_optimization_grid()`,
`Objective`, `mar_objective()`, `objective_from_config()`,
`run_optimization()`, and the typed error hierarchy
(`OptimizationError` and its subclasses).

`run_optimization` is re-exported LAZILY (PEP 562, change
`campaign-config-bound-at-creation`) for exactly the reason
`rtb.walkforward.__init__` documents for `run_walk_forward` -- see that
module's docstring; this package mirrors `rtb.sensitivity` and the
treatment is identical. Public surface unchanged: `from rtb.optimization
import run_optimization` still resolves, through `__getattr__` below, to
the identical function object.
"""

from __future__ import annotations

from rtb.optimization.config import (
    DEFAULT_GRID_POINTS,
    MAX_GRID_POINTS,
    OptimizationAxis,
    OptimizationConfig,
)
from rtb.optimization.errors import (
    AllPointsUnprofitableError,
    NoSelectablePointError,
    OptimizationError,
    OptimizationGridError,
    OptimizationPointExecutionError,
)
from rtb.optimization.grid import generate_optimization_grid
from rtb.optimization.models import (
    OptimizationGridPoint,
    OptimizationPointResult,
    OptimizationResult,
    build_optimization_result,
    whole_grid_unprofitable,
)
from rtb.optimization.objective import (
    DEFAULT_OBJECTIVE_NAME,
    Objective,
    mar_objective,
    objective_from_config,
)

# The names resolved on demand from `rtb.optimization.runner` -- see the
# module docstring. Kept as a frozenset so `__getattr__`/`__dir__` below
# share ONE list and can never disagree about which names are lazy.
_LAZY_RUNNER_ATTRS = frozenset({"run_optimization"})

__all__ = [
    "DEFAULT_OBJECTIVE_NAME",
    "AllPointsUnprofitableError",
    "DEFAULT_GRID_POINTS",
    "MAX_GRID_POINTS",
    "NoSelectablePointError",
    "Objective",
    "OptimizationAxis",
    "OptimizationConfig",
    "OptimizationError",
    "OptimizationGridError",
    "OptimizationGridPoint",
    "OptimizationPointExecutionError",
    "OptimizationPointResult",
    "OptimizationResult",
    "build_optimization_result",
    "generate_optimization_grid",
    "mar_objective",
    "objective_from_config",
    "run_optimization",
    "whole_grid_unprofitable",
]


def __getattr__(name: str) -> object:
    """PEP 562 lazy module attribute lookup -- imports
    `rtb.optimization.runner` (and, transitively, `rtb.tester`) only on
    first access of one of `_LAZY_RUNNER_ATTRS`, not at
    `rtb.optimization` package-import time. Every other attribute not
    already bound above is a genuine `AttributeError`, matching normal
    module behavior."""
    if name in _LAZY_RUNNER_ATTRS:
        from rtb.optimization import runner as _runner

        return getattr(_runner, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def __dir__() -> list[str]:
    """Introspection-only (PEP 562): merges the module's own globals with
    `_LAZY_RUNNER_ATTRS` so `dir(rtb.optimization)` surfaces the lazily
    re-exported name too. No behavior change -- `__getattr__` above is
    still the only thing that actually resolves it."""
    return sorted(set(globals()) | _LAZY_RUNNER_ATTRS)
