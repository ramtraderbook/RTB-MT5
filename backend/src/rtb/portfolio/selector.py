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

# Design decision "Degenerate fail-closed", as REWRITTEN by the
# phase-8 consolidated audit (fixes A1/A2/A3). The previous version of
# this comment claimed the guard was "Scale-invariant" and that the
# absolute floor "only guards the degenerate all-zero-matrix case
# (max_eig == 0)". BOTH claims were false, and stating them is precisely
# what let several independent reviews under-rate this code. What
# follows describes what the code actually does.
#
# Two distinct scale defects lived here, with one shared root cause --
# absolute thresholds applied to a quantity that scales with the input:
#
# A1 (silent wrong answer). CLARABEL converges on ABSOLUTE primal/dual
#   tolerances, while the MINIMIZE_RISK objective (w^T Σ w) scales as the
#   SQUARE of the return matrix. Shrink the input by 1e-4 and the entire
#   objective drops by 1e-8, under solver tolerance: every feasible point
#   then looks optimal and the solve returns a materially WRONG
#   allocation with no error at all. Measured on a fixed 24x2 geometry
#   whose cond(Σ) is 2.07 at EVERY magnitude, against the analytic
#   long-only minimum-variance solution: max abs weight error 8e-6 at
#   scale 1e-1, 1.0e-2 at 1e-4, 1.1e-1 at 1e-5, and an exact collapse to
#   equal weights (0.5, 0.5) at 1e-7. Because the covariance stays
#   perfectly conditioned throughout, NO eigenvalue guard can detect
#   this -- there is nothing degenerate to detect.
# A2 (false rejection). `max(1e-15, 1e-9 * max_eig)` is only relative
#   while `1e-9 * max_eig > 1e-15`, i.e. while `max_eig > 1e-6`. Monthly
#   fractional-return covariances sit well below that, so the absolute
#   floor -- not the relative term -- routinely decided the outcome, and
#   the same cond=2.07 matrix was refused as "singular or near-singular"
#   at scale 1e-8 purely for being small.
#
# The fix for both is to SCALE-NORMALIZE first and apply the guard (and
# the solve) where the relative criterion genuinely governs. This is
# exact, not an approximation: minimum-variance weights are invariant
# under a positive rescaling of all returns, since
# `argmin_w w^T (c^2 Σ) w == argmin_w w^T Σ w` for any c > 0 over the
# same budget/bounds simplex, so weights computed on the normalized
# matrix transfer back to the original units unchanged. Normalization
# pins `mean(diag(Σ_norm)) == 1.0`, hence `trace(Σ_norm) == N` and
# `max_eig_norm >= 1.0`, so `1e-9 * max_eig_norm >= 1e-9` always
# dominates the absolute floor below and the threshold is finally
# scale-invariant in fact and not just in a comment. Every genuinely
# degenerate covariance (collinear/duplicated columns, a zero-variance
# column, T <= N rank deficiency) has `min_eig_norm` at or near 0 by
# RATIO and is still refused; a fully zero matrix has no positive scale
# factor at all and is refused one step earlier.
#
# Deliberately NOT fixed by relaxing `solver_params` tolerances: that
# would only slide the magnitude at which the identical silent
# wrongness reappears, and would leave the reported numbers dependent on
# how large the caller's returns happen to be.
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

    The eigenvalue guard and the skfolio solve BOTH run on a
    scale-normalized copy of the matrix, never on the caller's raw
    magnitudes -- see the module-level design note above for why that is
    load-bearing rather than cosmetic.

    What the returned numbers MEAN (phase-8-round2 FIX E1 -- the previous
    wording of this paragraph claimed `variance`, `volatility` AND
    `risk_contributions` all "stay in the caller's own units", and that
    was false for the third one):

    - `weights` are dimensionless portfolio shares summing to `1.0`.
    - `variance` and `volatility` ARE in the caller's own units: both are
      contracted from the ORIGINAL `covariance` (not the normalized
      spectrum the guard and solver use), so `variance` scales as the
      input's `scale**2` and `volatility` as its `scale`.
    - `risk_contributions` are NOT in the caller's units and cannot be.
      Each one is `w_i * (Sigma @ w)_i / (w @ Sigma @ w)` -- a RATIO of
      two quantities that carry the same `scale**2`, so the scale
      cancels identically. They are dimensionless FRACTIONS of total
      portfolio variance, sum to `1.0` by construction, and are
      invariant under a rescaling of the input up to floating-point
      rounding only (measured agreement ~1e-11 relative): the same
      geometry at scale 1e-1 and 1e-2 yields the same contributions
      while `variance` differs by 100x.

    Fails closed (`PortfolioError`) on:
    - fewer than 2 assets or fewer than 2 monthly observations (design
      decision "Degenerate fail-closed" -- even though skfolio itself
      would happily return a trivial single-asset weight of `1.0`, this
      selector refuses the single-asset/single-observation case
      unconditionally, per that same design decision);
    - a return matrix with no usable dispersion at all -- a non-finite
      or non-positive normalization scale factor. That is a genuinely
      all-zero matrix, OR a non-zero one whose per-asset variances
      underflowed `float64` (phase-8-round2 FIX B2; see the comment at
      the guard for the exact representable limit);
    - a singular/near-singular covariance matrix, detected via our own
      `np.linalg.eigvalsh` guard, applied to the SCALE-NORMALIZED
      spectrum, BEFORE skfolio is ever called;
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
    # FIX A1/A2: the normalization scale factor is the RMS per-asset
    # volatility -- `sqrt(mean(diag(Σ)))`. Derived deterministically from
    # the input alone (no constant, no seed, no caller knob), independent
    # of column order, and it normalizes the MEAN asset variance to
    # exactly 1.0, which is what makes the relative eigenvalue term below
    # dominate the absolute floor.
    scale_factor = float(np.sqrt(np.mean(np.diag(covariance))))
    # phase-8-round2 FIX B2: this refusal used to assert "an all-zero
    # return matrix cannot yield a minimum-variance allocation", which is
    # a FALSE diagnosis for one real input class. `covariance` is
    # computed from the RAW matrix, before any normalization, so a
    # non-zero and perfectly well-conditioned matrix of small enough
    # magnitude has its variances (which go as the SQUARE of the returns)
    # underflow to exactly 0.0 in `np.cov` -- and then this guard blames
    # the user for an all-zero matrix they did not pass. Measured on a
    # fixed, well-conditioned 24x2 geometry: accepted at scale 1e-160
    # (diag(Sigma) ~ 1.5e-320, subnormal but non-zero), refused at 1e-162
    # and below (diag(Sigma) == 0.0 exactly).
    #
    # The LIMIT is therefore structural, not a tunable: `float64`'s
    # smallest positive subnormal is ~5e-324, so a per-asset variance
    # below that is unrepresentable and any per-asset RMS monthly return
    # below roughly 1e-162 loses all dispersion here. That magnitude is
    # ~150 orders of magnitude outside any financial return range, so the
    # limit is documented and failed CLOSED rather than chased with
    # pre-scaling gymnastics that would add a second scale-dependent code
    # path for input that cannot legitimately occur. Only the message is
    # corrected: it now states both possible causes instead of asserting
    # the wrong one.
    if not np.isfinite(scale_factor) or scale_factor <= 0.0:
        raise PortfolioError(
            f"aligned return matrix has no usable dispersion (scale factor {scale_factor!r} "
            "is not finite and strictly positive): every per-asset variance is zero or "
            "non-finite. Either the return matrix is genuinely all-zero, or its variances "
            "underflowed float64 -- a variance below ~5e-324 (the smallest positive "
            "subnormal) is not representable, i.e. a per-asset RMS return below ~1e-162. "
            "Neither case can yield a minimum-variance allocation"
        )

    # Two sequential divisions rather than one by `scale_factor ** 2`.
    # phase-8-round2 FIX E2: the previous comment here justified this
    # form by warning that `scale_factor ** 2` "can underflow to 0.0 and
    # manufacture an `inf` spectrum". That failure mode is UNREACHABLE.
    # `scale_factor` is a `sqrt`, and the guard three lines above already
    # refused everything non-finite or <= 0.0, so the smallest value that
    # can reach this line is `sqrt(5e-324) == 2.2227587494850775e-162`,
    # whose square is `5e-324` -- subnormal, but never 0.0. No positive
    # `float64` survives `sqrt` small enough to square to zero.
    #
    # What the two divisions actually buy is PRECISION: `scale_factor **
    # 2` can land in the subnormal range where the significand is
    # truncated, and dividing once by that mangled square loses bits that
    # dividing twice by the well-formed `scale_factor` does not. Keeping
    # the form for that reason; it is cheap and strictly more accurate.
    normalized_eigenvalues = (eigenvalues / scale_factor) / scale_factor
    normalized_max_eigenvalue = float(np.max(normalized_eigenvalues))
    normalized_min_eigenvalue = float(np.min(normalized_eigenvalues))
    eigenvalue_threshold = max(
        _MIN_EIGENVALUE_ABSOLUTE_FLOOR,
        _MIN_EIGENVALUE_RELATIVE_TOLERANCE * normalized_max_eigenvalue,
    )
    if normalized_min_eigenvalue <= eigenvalue_threshold:
        raise PortfolioError(
            "covariance matrix is singular or near-singular (min eigenvalue "
            f"{float(np.min(eigenvalues))!r}, scale-normalized "
            f"{normalized_min_eigenvalue!r}); refusing to select a portfolio"
        )

    # FIX A1: skfolio/CLARABEL only ever see the normalized matrix. The
    # weights come back in the original problem's units untouched,
    # because minimum-variance weights are invariant under this rescaling
    # (module-level design note above).
    normalized_matrix = np.asarray(aligned.matrix, dtype=np.float64) / scale_factor
    frame = pd.DataFrame(normalized_matrix, columns=list(aligned.asset_ids))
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

    # FIX A1: reported in the CALLER's original units -- the ORIGINAL
    # `covariance` (not the normalized spectrum used by the guard/solve
    # above) contracted with the returned weights. Normalization changes
    # which numbers the solver sees, never what these numbers mean.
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
