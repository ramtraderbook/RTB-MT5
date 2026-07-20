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
from rtb.sensitivity.runner import run_sensitivity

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
