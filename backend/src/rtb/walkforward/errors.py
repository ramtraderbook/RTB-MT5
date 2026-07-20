"""Typed errors for `rtb.walkforward` (change `campaign-walk-forward`,
PR1, task 1.1).

Fail-closed contract (spec `walk-forward-robustness`, requirement
"Fail-Closed on Degenerate Fold Input or Per-Fold Failure"): a
degenerate fold configuration, an insufficient-trades fold, or a
per-fold backtest execution failure ALWAYS raises one of these typed
errors -- never a partial/silent-pass `WalkForwardResult`, and never a
mutated candidate/campaign state. This mirrors `rtb.robustness.errors`
(`DegradedInputError`/`EmptyInputError`/`InsufficientTradesError`
raise, never silently degrade) and the Monte-Carlo gate precedent of
raising rather than rejecting on an infrastructure failure.
"""

from __future__ import annotations

__all__ = [
    "FoldExecutionError",
    "FoldWindowError",
    "InsufficientFoldTradesError",
    "WalkForwardError",
]


class WalkForwardError(Exception):
    """Base class for every typed error raised by `rtb.walkforward`."""


class FoldWindowError(WalkForwardError):
    """Raised by `rtb.walkforward.folds.generate_fold_windows()` when
    the computed fold length would fall below
    `WalkForwardConfig.min_fold_days`, or a fold window would
    intersect/cross `oos_start_utc` -- fails closed BEFORE any fold is
    produced or dispatched (spec `walk-forward-robustness`, requirement
    "In-Sample Fold Confinement Is Load-Bearing")."""


class FoldExecutionError(WalkForwardError):
    """Raised by `rtb.walkforward.runner.run_walk_forward()` when a
    per-fold `run_backtest()`/`parse_report()` call fails. This is
    INCONCLUSIVE -- an infrastructure error, NOT a statistical
    criterion FAIL (design decision 3, "Per-fold failure semantics"):
    it raises WITHOUT writing any `walk_forward_results` row and
    WITHOUT transitioning the candidate, which stays
    `OUT_OF_SAMPLE_PASSED` and remains safely retryable."""


class InsufficientFoldTradesError(WalkForwardError):
    """Raised when one fold's backtest produces fewer trades than
    `WalkForwardConfig.min_trades_per_fold`. Also INCONCLUSIVE, not a
    criterion FAIL (design decision 4, "Minimum-fold-size rule") --
    same no-mutation, retry-safe contract as `FoldExecutionError`."""
