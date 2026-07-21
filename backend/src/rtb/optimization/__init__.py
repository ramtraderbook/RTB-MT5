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
`build_optimization_result()`, `generate_optimization_grid()`,
`Objective`, `mar_objective()`, `objective_from_config()`,
`run_optimization()`, and the typed error hierarchy
(`OptimizationError` and its subclasses).
"""

from __future__ import annotations

from rtb.optimization.config import MAX_GRID_POINTS, OptimizationAxis, OptimizationConfig
from rtb.optimization.errors import (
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
)
from rtb.optimization.objective import (
    DEFAULT_OBJECTIVE_NAME,
    Objective,
    mar_objective,
    objective_from_config,
)
from rtb.optimization.runner import run_optimization

__all__ = [
    "DEFAULT_OBJECTIVE_NAME",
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
]
