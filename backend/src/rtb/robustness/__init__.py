"""`rtb.robustness` -- deterministic Monte-Carlo resampling over a
candidate's already-stored per-deal trade sequence (Phase 5 slice 1).

Public surface: `MonteCarloConfig`, `MonteCarloResult`, `PnLSeries`,
`extract_pnl_series()`, `derive_seed()`, `run_monte_carlo()`, and the
typed error hierarchy (`RobustnessError` and its subclasses).
"""

from __future__ import annotations

from rtb.robustness.config import MonteCarloConfig
from rtb.robustness.engine import run_monte_carlo, run_monte_carlo_with_visualization
from rtb.robustness.errors import (
    DegradedInputError,
    EmptyInputError,
    InsufficientTradesError,
    RobustnessError,
)
from rtb.robustness.input import PnLSeries, derive_seed, extract_pnl_series
from rtb.robustness.models import MonteCarloResult, MonteCarloVisualizationV1

__all__ = [
    "DegradedInputError",
    "EmptyInputError",
    "InsufficientTradesError",
    "MonteCarloConfig",
    "MonteCarloResult",
    "MonteCarloVisualizationV1",
    "PnLSeries",
    "RobustnessError",
    "derive_seed",
    "extract_pnl_series",
    "run_monte_carlo",
    "run_monte_carlo_with_visualization",
]
