"""skfolio minimum-variance portfolio selector (design `Design: Phase
8d`, spec `portfolio-selection`, requirement "Deterministic
minimum-variance weight selection").

The SOLE `skfolio` import site in `rtb.portfolio` -- every other module
in this package is plain numpy/pandas. Verified against the REAL
installed API (`skfolio==0.20.1`, `clarabel==0.11.1`) rather than
assumed:

- `from skfolio.optimization import MeanRisk, ObjectiveFunction`
- `from skfolio import RiskMeasure`
- `MeanRisk(..., solver="CLARABEL", solver_params={})` is accepted; the
  fitted estimator exposes weights as `weights_`, a `numpy.ndarray` in
  the SAME column order as the input `pandas.DataFrame`.
- skfolio's own default prior estimator silently REPAIRS a
  non-positive-definite sample covariance (nearest-PSD clipping,
  `UserWarning`) rather than raising -- this module therefore never
  relies on skfolio to detect a singular/near-singular covariance; the
  eigenvalue guard below runs on our OWN `np.cov(...)` first and always
  fails closed before skfolio ever sees the data.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
from skfolio import RiskMeasure
from skfolio.optimization import MeanRisk, ObjectiveFunction

from rtb.portfolio.models import AlignedReturns, PortfolioAllocation, PortfolioError

__all__ = ["select_portfolio"]

# Design decision "Degenerate fail-closed": `min(eigvalsh(Σ)) <=
# max(_MIN_EIGENVALUE_ABSOLUTE_FLOOR, _MIN_EIGENVALUE_RELATIVE_TOLERANCE *
# max_eig)` covers singular/zero-variance/duplicated-series/T<=N
# covariance matrices. Scale-invariant (relative to the matrix's own
# largest eigenvalue) rather than a fixed absolute cutoff -- monthly
# fractional-return covariances are typically << 1.0 in magnitude, where
# an absolute-only cutoff would under-detect near-singular conditioning;
# the tiny absolute floor only guards the degenerate all-zero-matrix case
# (max_eig == 0).
_MIN_EIGENVALUE_RELATIVE_TOLERANCE = 1e-9
_MIN_EIGENVALUE_ABSOLUTE_FLOOR = 1e-15

# Design decision "Weights hygiene": fail if any w_i is materially
# negative or the raw solver sum drifts meaningfully from 1.0; otherwise
# clip to [0, inf) and renormalize to an exact sum-to-1 allocation.
_WEIGHT_NEGATIVE_TOLERANCE = -1e-8
_WEIGHT_SUM_TOLERANCE = 1e-6


def select_portfolio(aligned: AlignedReturns) -> PortfolioAllocation:
    """Deterministic minimum-variance weight selection over `aligned`'s
    T×N return matrix. Pinned `solver="CLARABEL"`; no seed anywhere in
    this call -- identical `aligned` input always produces identical
    output (spec `portfolio-selection`, scenario "Deterministic weights
    on fixed input").

    Fails closed (`PortfolioError`) on:
    - fewer than 2 assets or fewer than 2 monthly observations (design
      decision "Degenerate fail-closed" -- even though skfolio itself
      would happily return a trivial single-asset weight of `1.0`, this
      selector refuses the single-asset/single-observation case
      unconditionally, per that same design decision);
    - a singular/near-singular covariance matrix, detected via our own
      `np.linalg.eigvalsh` guard BEFORE skfolio is ever called;
    - any exception `np.cov()`/`np.linalg.eigvalsh()` themselves raise
      (`jd-fix-round-8` -- e.g. `numpy.linalg.LinAlgError`, or an
      overflow from huge-but-finite input that still passes the
      `np.isfinite()` guard above) -- wrapped, never propagated raw;
    - a solver result that is not a valid allocation (materially
      negative weight, or a weight sum that drifts from `1.0` beyond
      tolerance);
    - any exception skfolio/cvxpy raises while fitting (a non-optimal
      solver status among them) -- wrapped, never propagated raw.
    """
    n_assets = len(aligned.asset_ids)
    n_observations = aligned.matrix.shape[0]

    if n_assets < 2:
        raise PortfolioError(f"select_portfolio requires at least 2 assets, got {n_assets}")
    if n_observations < 2:
        raise PortfolioError(
            f"select_portfolio requires at least 2 monthly observations, got {n_observations}"
        )
    if not np.all(np.isfinite(aligned.matrix)):
        raise PortfolioError(
            "aligned return matrix contains non-finite values (NaN/inf); refusing to "
            "select a portfolio"
        )

    # C5 (`jd-fix-round-8`): huge-but-finite input values pass the
    # `np.isfinite(aligned.matrix)` guard above, then can overflow
    # `np.cov()` to inf, and `eigvalsh()` itself can raise
    # `numpy.linalg.LinAlgError` on a malformed/non-converging input --
    # either escapes `select_portfolio()` raw, contradicting its
    # documented fail-closed `PortfolioError` contract. Wrapped the same
    # way the `model.fit(...)` call below already is.
    try:
        covariance = np.cov(aligned.matrix, rowvar=False, ddof=1)
        eigenvalues = np.linalg.eigvalsh(covariance)
    except Exception as exc:
        raise PortfolioError(f"covariance/eigenvalue computation failed: {exc}") from exc
    if not np.all(np.isfinite(eigenvalues)):
        raise PortfolioError(
            "covariance matrix produced non-finite eigenvalues (NaN/inf); refusing to "
            "select a portfolio"
        )
    max_eigenvalue = float(np.max(eigenvalues))
    min_eigenvalue = float(np.min(eigenvalues))
    eigenvalue_threshold = max(
        _MIN_EIGENVALUE_ABSOLUTE_FLOOR, _MIN_EIGENVALUE_RELATIVE_TOLERANCE * max_eigenvalue
    )
    if min_eigenvalue <= eigenvalue_threshold:
        raise PortfolioError(
            "covariance matrix is singular or near-singular "
            f"(min eigenvalue {min_eigenvalue!r}); refusing to select a portfolio"
        )

    frame = pd.DataFrame(aligned.matrix, columns=list(aligned.asset_ids))
    model = MeanRisk(
        objective_function=ObjectiveFunction.MINIMIZE_RISK,
        risk_measure=RiskMeasure.VARIANCE,
        min_weights=0.0,
        max_weights=1.0,
        budget=1.0,
        solver="CLARABEL",
        solver_params={},
    )
    try:
        model.fit(frame)
    except Exception as exc:
        # skfolio/cvxpy raise a variety of exception types (SolverError,
        # ValueError, ...) for a non-optimal solver status; every one of
        # them is a fail-closed refusal here, never a partial/garbage
        # weight vector.
        raise PortfolioError(f"skfolio MeanRisk solver failed: {exc}") from exc

    weights = np.asarray(model.weights_, dtype=np.float64)
    if weights.shape != (n_assets,):
        raise PortfolioError(f"unexpected weights_ shape {weights.shape} for {n_assets} assets")
    if not np.all(np.isfinite(weights)):
        raise PortfolioError(f"solver produced non-finite weights: {weights!r}")

    if np.any(weights < _WEIGHT_NEGATIVE_TOLERANCE):
        raise PortfolioError(f"solver produced a materially negative weight: {weights!r}")
    weight_sum = float(weights.sum())
    if abs(weight_sum - 1.0) > _WEIGHT_SUM_TOLERANCE:
        raise PortfolioError(
            f"solver weights sum to {weight_sum!r}, expected 1.0 within tolerance"
        )

    weights = np.clip(weights, 0.0, None)
    weights = weights / weights.sum()

    portfolio_variance = float(weights @ covariance @ weights)
    volatility = float(np.sqrt(portfolio_variance))
    sigma_w = covariance @ weights
    if portfolio_variance > 0.0:
        risk_contributions = tuple(
            float(weights[i] * sigma_w[i] / portfolio_variance) for i in range(n_assets)
        )
    else:  # pragma: no cover - unreachable: the eigenvalue guard above already
        # refuses any covariance whose smallest eigenvalue is non-positive, and
        # a positive-definite Σ with a non-zero weight vector always yields a
        # strictly positive w^T Σ w. Kept as an explicit, never-`None`
        # fallback rather than a silent division by zero.
        risk_contributions = tuple(0.0 for _ in range(n_assets))

    return PortfolioAllocation(
        asset_ids=aligned.asset_ids,
        weights=tuple(float(weight) for weight in weights),
        variance=portfolio_variance,
        volatility=volatility,
        risk_contributions=risk_contributions,
        n_observations=n_observations,
        months=aligned.months,
    )
