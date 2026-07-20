"""`rtb.walkforward` -- deterministic walk-forward robustness
orchestration over a candidate's in-sample range (change
`campaign-walk-forward`).

Public surface: `WalkForwardConfig`, `FoldWindow`, `FoldResult`,
`WalkForwardResult`, `build_walk_forward_result()`,
`generate_fold_windows()`, `run_walk_forward()`, and the typed error
hierarchy (`WalkForwardError` and its subclasses).

PR1: `config`, `folds`, `models`, `errors`. PR2 (this state) adds
`runner.py` -- `run_walk_forward()`, the per-fold orchestrator looping
the existing `rtb.tester.backtest.run_backtest()`.
"""

from __future__ import annotations

from rtb.walkforward.config import WalkForwardConfig
from rtb.walkforward.errors import (
    FoldExecutionError,
    FoldWindowError,
    InsufficientFoldTradesError,
    WalkForwardError,
)
from rtb.walkforward.folds import generate_fold_windows, parse_utc_date
from rtb.walkforward.models import (
    FoldResult,
    FoldWindow,
    WalkForwardResult,
    build_walk_forward_result,
)
from rtb.walkforward.runner import run_walk_forward

__all__ = [
    "FoldExecutionError",
    "FoldResult",
    "FoldWindow",
    "FoldWindowError",
    "InsufficientFoldTradesError",
    "WalkForwardConfig",
    "WalkForwardError",
    "WalkForwardResult",
    "build_walk_forward_result",
    "generate_fold_windows",
    "parse_utc_date",
    "run_walk_forward",
]
