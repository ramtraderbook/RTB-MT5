"""Typed errors for `rtb.sensitivity` (change `campaign-sensitivity`,
PR1, task 1.1).

Fail-closed contract, mirroring `rtb.walkforward.errors` verbatim in
spirit: a degenerate perturbation spec, an insufficient-trades grid
point, or a per-point backtest execution failure ALWAYS raises one of
these typed errors -- never a partial/silent-pass `SensitivityResult`,
and never a mutated candidate/campaign state.
"""

from __future__ import annotations

__all__ = [
    "GridPointExecutionError",
    "GridSpecError",
    "InsufficientPointTradesError",
    "SensitivityError",
]


class SensitivityError(Exception):
    """Base class for every typed error raised by `rtb.sensitivity`."""


class GridSpecError(SensitivityError):
    """Raised by `rtb.sensitivity.grid.generate_perturbation_grid()` (and
    `rtb.sensitivity.models.build_sensitivity_result()`) when: the
    perturbation spec's formula total would exceed
    `SensitivityConfig.max_grid_points` (checked BEFORE any point is
    generated); a declared parameter name is absent from `base_params`;
    a base value is a bool or otherwise non-numeric; an int base value is
    paired with a float `step`; a generated value falls outside a
    declared `min_value`/`max_value` bound (no clamping); or
    `grid_points`/`point_results` do not correspond one-to-one. Fails
    closed BEFORE any point is generated or dispatched (spec
    `parameter-sensitivity-robustness`, requirement "Declared Parameter
    Spec Binds to Candidate Params, Fails Closed")."""


class GridPointExecutionError(SensitivityError):
    """Raised by `rtb.sensitivity.runner.run_sensitivity()` when a
    per-point `run_backtest()`/`parse_report()` call fails. This is
    INCONCLUSIVE -- an infrastructure error, NOT a statistical criterion
    FAIL (design decision 4, "Per-point failure semantics", mirroring
    `rtb.walkforward.errors.FoldExecutionError` verbatim): it raises
    WITHOUT writing any `sensitivity_results` row and WITHOUT
    transitioning the candidate, which stays `WALK_FORWARD_PASSED` and
    remains safely retryable."""


class InsufficientPointTradesError(SensitivityError):
    """Raised when one grid point's backtest produces fewer trades than
    `SensitivityConfig.min_trades_per_point`. Also INCONCLUSIVE, not a
    criterion FAIL -- same no-mutation, retry-safe contract as
    `GridPointExecutionError`."""
