"""`rtb.sensitivity` -- deterministic parameter-sensitivity (OAT)
robustness orchestration over a candidate's optimized parameter set
(change `campaign-sensitivity`).

Public surface: `SensitivityConfig`, `ParameterPerturbation`,
`GridPoint`, `GridPointResult`, `SensitivityResult`,
`build_sensitivity_result()`, `generate_perturbation_grid()`,
`run_sensitivity()`, and the typed error hierarchy (`SensitivityError`
and its subclasses).

PR1: `config`, `grid`, `models`, `errors`. PR2 adds `runner.py` --
`run_sensitivity()`, the per-point orchestrator looping the existing
`rtb.tester.backtest.run_backtest()`.

`run_sensitivity` is re-exported LAZILY (PEP 562, change
`campaign-config-bound-at-creation`) for exactly the reason
`rtb.walkforward.__init__` documents for `run_walk_forward` -- see that
module's docstring; this package is its structural mirror and the
treatment is identical. Public surface unchanged: `from rtb.sensitivity
import run_sensitivity` still resolves, through `__getattr__` below, to
the identical function object.
"""

from __future__ import annotations

from rtb.sensitivity.config import (
    DEFAULT_MAX_NEIGHBOR_PROFIT_DEGRADATION,
    DEFAULT_MIN_ROBUST_POINT_FRACTION,
    MAX_GRID_POINTS,
    ParameterPerturbation,
    SensitivityConfig,
)
from rtb.sensitivity.errors import (
    GridPointExecutionError,
    GridSpecError,
    InsufficientPointTradesError,
    SensitivityError,
)
from rtb.sensitivity.grid import generate_perturbation_grid
from rtb.sensitivity.models import (
    GridPoint,
    GridPointResult,
    SensitivityResult,
    build_sensitivity_result,
)

# The names resolved on demand from `rtb.sensitivity.runner` -- see the
# module docstring. Kept as a frozenset so `__getattr__`/`__dir__` below
# share ONE list and can never disagree about which names are lazy.
_LAZY_RUNNER_ATTRS = frozenset({"run_sensitivity"})

__all__ = [
    "DEFAULT_MAX_NEIGHBOR_PROFIT_DEGRADATION",
    "DEFAULT_MIN_ROBUST_POINT_FRACTION",
    "GridPoint",
    "GridPointExecutionError",
    "GridPointResult",
    "GridSpecError",
    "InsufficientPointTradesError",
    "MAX_GRID_POINTS",
    "ParameterPerturbation",
    "SensitivityConfig",
    "SensitivityError",
    "SensitivityResult",
    "build_sensitivity_result",
    "generate_perturbation_grid",
    "run_sensitivity",
]


def __getattr__(name: str) -> object:
    """PEP 562 lazy module attribute lookup -- imports
    `rtb.sensitivity.runner` (and, transitively, `rtb.tester`) only on
    first access of one of `_LAZY_RUNNER_ATTRS`, not at
    `rtb.sensitivity` package-import time. Every other attribute not
    already bound above is a genuine `AttributeError`, matching normal
    module behavior."""
    if name in _LAZY_RUNNER_ATTRS:
        from rtb.sensitivity import runner as _runner

        return getattr(_runner, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def __dir__() -> list[str]:
    """Introspection-only (PEP 562): merges the module's own globals with
    `_LAZY_RUNNER_ATTRS` so `dir(rtb.sensitivity)` surfaces the lazily
    re-exported name too. No behavior change -- `__getattr__` above is
    still the only thing that actually resolves it."""
    return sorted(set(globals()) | _LAZY_RUNNER_ATTRS)
