"""Typed errors for `rtb.optimization` (change
`phase-9b-candidate-optimization`, PR1).

Fail-closed contract, mirroring `rtb.sensitivity.errors` in spirit but
with DISTINCT names (design decision "Layout") so the driver's
`RETRYABLE`/`NONRETRYABLE_INCONCLUSIVE` classification tuples
(`rtb.orchestrator.models`) can list this package's errors alongside
`rtb.sensitivity`'s own without any name collision: a degenerate
optimization spec, a per-point backtest execution failure, or a
zero-selectable-point grid ALWAYS raises one of these typed errors --
never a partial/silent-pass `OptimizationResult`, and never a mutated
candidate/campaign state.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:  # pragma: no cover - typing-only, avoids an import cycle
    # `rtb.optimization.models` imports THIS module, so the runtime import
    # would be circular. The annotation below is a string either way
    # (`from __future__ import annotations`), so nothing is needed at run
    # time.
    from rtb.optimization.models import OptimizationPointResult

__all__ = [
    "AllPointsUnprofitableError",
    "NoSelectablePointError",
    "OptimizationError",
    "OptimizationGridError",
    "OptimizationPointExecutionError",
]


class OptimizationError(Exception):
    """Base class for every typed error raised by `rtb.optimization`."""


class OptimizationGridError(OptimizationError):
    """Raised by `rtb.optimization.grid.generate_optimization_grid()`
    (and `rtb.optimization.models.build_optimization_result()`,
    `rtb.optimization.runner.run_optimization()`) when: the axis
    spec's cross-product point-count ceiling
    (`prod(2*n_steps+1)`) would exceed `OptimizationConfig.
    max_grid_points` (checked BEFORE any point is generated); a
    declared axis name is absent from `base_params`; a base value is a
    bool or otherwise non-numeric; an int base value is paired with a
    float `step`; a generated value falls outside a declared
    `min_value`/`max_value` bound (no clamping); or `grid_points`/
    `point_results` do not correspond one-to-one. INCONCLUSIVE at the
    driver boundary -- fails closed BEFORE any point is generated or
    dispatched."""


class OptimizationPointExecutionError(OptimizationError):
    """Raised by `rtb.optimization.runner.run_optimization()` when a
    per-point `run_backtest()`/`parse_report()` call fails. RETRYABLE at
    the driver boundary (an infrastructure error, NOT a statistical
    criterion outcome, mirroring `rtb.sensitivity.errors.
    GridPointExecutionError`): it raises WITHOUT writing any
    `optimization_results` row and WITHOUT transitioning the candidate,
    which stays `BACKTESTED` and remains safely retryable."""


class NoSelectablePointError(OptimizationError):
    """Raised by `rtb.optimization.models.build_optimization_result()`
    when every generated grid point is excluded by the objective
    (degenerate `max_drawdown`, insufficient trades, a non-finite score,
    or -- see the SUBCLASS below -- non-positive `net_profit`) -- zero
    points are selectable. INCONCLUSIVE at the driver boundary: the
    candidate stays `BACKTESTED`, remains safely retryable, and no
    `optimization_results` row is ever written for this run.

    That INCONCLUSIVE reading is preserved EXACTLY for this base class,
    and it is the right reading for the causes it still covers: a
    degenerate drawdown, too few trades, or a non-finite score are all
    "not enough evidence to judge", never a verdict on the candidate.
    What was WRONG before `AllPointsUnprofitableError` existed is that
    one further cause -- every point FAILED TO MAKE MONEY (`net_profit
    <= 0`, so a loss OR an exact breakeven) -- rode the same class.
    That one IS a verdict, and reporting it as "could not determine"
    left a definitively-unprofitable candidate parked at `BACKTESTED`
    forever (observed live: three strategies, three full real
    optimization grids, three `INCONCLUSIVE`/exit-4 reports and no
    terminal state). Splitting the verdict out of the class does not
    weaken this one: anything that is NOT the whole-grid unprofitable
    verdict still lands here, unchanged."""


class AllPointsUnprofitableError(NoSelectablePointError):
    """Raised INSTEAD of the plain `NoSelectablePointError` when zero
    points are selectable AND the whole grid carries the evidence for a
    REJECTION verdict rather than an absence of evidence:
    `rtb.optimization.models.whole_grid_unprofitable()` holds over every
    point (see that predicate for the exact per-point conditions and why
    each one is required).

    A SUBCLASS, deliberately, in both directions:

    - Every existing `except NoSelectablePointError` catcher keeps
      catching it, so no caller's documented contract changes -- notably
      `rtb.campaign.optimization_gate`'s aggregate-recompute guard, which
      launders any `OptimizationError` escaping a recompute into
      `AggregateMismatchError`, and `rtb.orchestrator.models.
      NONRETRYABLE_INCONCLUSIVE`, which lists the base class.
    - That inherited classification is the FAIL-CLOSED backstop, not the
      intended path. `rtb.orchestrator.driver._step_backtested()` catches
      this subtype BEFORE `_run_with_retry()` ever sees it and converts
      it into a persisted `CANDIDATE_REJECTED` (outcome
      `REJECTED_BY_GATE`). If this error is ever raised on some OTHER
      path -- a caller using `run_optimization()` directly, a future step
      -- it still falls back to the base class's `INCONCLUSIVE`, which is
      strictly the conservative outcome (no terminal state written), not
      a crash and not a silent approval.

    Carries the EVIDENCE it was decided from (`point_results`, plus the
    `min_trades_per_point` floor that decided "enough trades to judge"),
    so the boundary writer that persists the rejection
    (`rtb.campaign.pipeline.record_optimization_rejection()`) can
    RE-DERIVE the verdict from the same shared predicate instead of
    trusting a caller-supplied "it was unprofitable" flag -- the same
    evidence discipline `record_smoke_result()`/`record_backtest_result()`
    already apply to their own edges."""

    def __init__(
        self,
        message: str,
        *,
        point_results: tuple[OptimizationPointResult, ...],
        min_trades_per_point: int,
    ) -> None:
        super().__init__(message)
        self.point_results = point_results
        self.min_trades_per_point = min_trades_per_point
