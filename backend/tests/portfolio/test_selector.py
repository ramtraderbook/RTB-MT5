"""Tests for `rtb.portfolio.selector` (spec `portfolio-selection`,
requirement "Deterministic minimum-variance weight selection")."""

from __future__ import annotations

import numpy as np
import pytest

from rtb.portfolio import AlignedReturns, PortfolioError
from rtb.portfolio import selector as selector_module
from rtb.portfolio.selector import select_portfolio


def _months(count: int) -> tuple[str, ...]:
    """`count` consecutive canonical `'YYYY-MM'` months from 2025-01.

    Replaces the previous fixed 12-month tuple sliced by
    `matrix.shape[0]`: that slice silently yielded only 12 months for any
    matrix with MORE than 12 rows, i.e. an `AlignedReturns` whose row
    count contradicted its own `months` -- precisely the inconsistency
    FIX B3 now refuses at construction."""
    return tuple(f"{2025 + (index // 12)}-{(index % 12) + 1:02d}" for index in range(count))


def _aligned(matrix: np.ndarray, asset_ids: tuple[str, ...]) -> AlignedReturns:
    return AlignedReturns(asset_ids=asset_ids, months=_months(matrix.shape[0]), matrix=matrix)


def _fixed_geometry_matrix() -> np.ndarray:
    """One fixed, demeaned 24×2 geometry, reused by every scale test
    below. Demeaned so that `np.cov`'s own centering is a no-op and the
    only thing a magnitude sweep changes is the MAGNITUDE -- the
    correlation structure, and therefore `cond(Σ)`, is identical at every
    scale (asserted in the tests, not assumed)."""
    generator = np.random.default_rng(20260722)
    base = generator.normal(0.0, 1.0, size=(24, 2))
    return base - base.mean(axis=0)


def _analytic_min_variance_weights(matrix: np.ndarray) -> np.ndarray:
    """The closed-form unconstrained minimum-variance solution
    `Σ⁻¹1 / (1ᵀΣ⁻¹1)`, computed from `matrix` rather than hardcoded as a
    magic tuple. It coincides with the LONG-ONLY solution exactly while
    every component is interior to `[0, 1]`; the caller asserts that
    interiority, so a future geometry change that pushes the optimum onto
    a bound fails loudly instead of silently comparing against the wrong
    truth."""
    covariance = np.cov(matrix, rowvar=False, ddof=1)
    ones = np.ones(covariance.shape[0], dtype=np.float64)
    unnormalized = np.linalg.solve(covariance, ones)
    return unnormalized / float(ones @ unnormalized)


# CLARABEL's own residual on the scale-NORMALIZED problem, measured at
# ~3.8e-7 across the whole sweep below and (by construction) no longer a
# function of the input magnitude. Pre-fix, the same sweep deviated by
# 8.1e-6 at scale 1e-1, 1.0e-2 at 1e-4 and 1.2e-1 at 1e-5 -- so this
# bound is violated at EVERY swept magnitude by the unfixed selector.
_MIN_VARIANCE_WEIGHT_TOLERANCE = 1e-6


class TestSelectPortfolioClosedForm:
    def test_two_uncorrelated_assets_match_closed_form_min_variance_weights(self) -> None:
        # Two orthogonal +/-1 patterns (zero sample covariance), scaled to
        # give asset "b" 4x the variance of asset "a". Closed-form
        # unconstrained minimum-variance weights for uncorrelated assets:
        # w_a = var_b / (var_a + var_b) = 0.8, w_b = var_a / (var_a + var_b) = 0.2.
        pattern_a = [1, -1, 1, -1, 1, -1, 1, -1, 1, -1, 1, -1]
        pattern_b = [1, 1, -1, -1, 1, 1, -1, -1, 1, 1, -1, -1]
        column_a = [0.01 * value for value in pattern_a]
        column_b = [0.02 * value for value in pattern_b]
        matrix = np.array([column_a, column_b], dtype=np.float64).T

        allocation = select_portfolio(_aligned(matrix, ("a", "b")))

        assert allocation.weights == pytest.approx((0.8, 0.2), abs=1e-2)

    def test_weights_sum_to_one(self) -> None:
        rng = np.random.default_rng(20260720)
        matrix = rng.normal(0.0, 0.02, size=(24, 3))

        allocation = select_portfolio(_aligned(matrix, ("a", "b", "c")))

        assert sum(allocation.weights) == pytest.approx(1.0, abs=1e-9)
        assert all(weight >= 0.0 for weight in allocation.weights)


class TestSelectPortfolioScaleInvariantCorrectness:
    """FIX A1 regression -- the reason the scale normalization in
    `selector.py` exists.

    CLARABEL converges on ABSOLUTE tolerances while the minimize-variance
    objective scales as the SQUARE of the return matrix, so a
    small-magnitude input drops the entire objective under solver
    tolerance and every feasible point looks optimal. The result is a
    materially WRONG allocation returned with no error and no warning,
    on a covariance that is perfectly conditioned -- which is exactly why
    the eigenvalue guard cannot and does not catch it.

    This sweep is the behavioral proof. It is deliberately anchored to an
    analytic reference recomputed inside the test, not to a recorded
    output, so it cannot rot into a snapshot of whatever the solver
    happens to return."""

    def test_weights_match_analytic_minimum_variance_at_every_magnitude(self) -> None:
        base = _fixed_geometry_matrix()
        expected = _analytic_min_variance_weights(base)
        # Interior optimum => the unconstrained closed form IS the
        # long-only answer, so comparing against it is legitimate.
        assert np.all(expected > 0.05)
        assert np.all(expected < 0.95)
        base_covariance = np.cov(base, rowvar=False, ddof=1)
        base_condition = float(np.linalg.cond(base_covariance))

        for exponent in range(1, 8):
            scale = 10.0**-exponent
            matrix = base * scale

            # The geometry -- and therefore the conditioning -- is
            # unchanged; only the magnitude moves. Nothing here is
            # numerically degenerate at any point in the sweep.
            covariance = np.cov(matrix, rowvar=False, ddof=1)
            assert float(np.linalg.cond(covariance)) == pytest.approx(base_condition, rel=1e-9)

            allocation = select_portfolio(_aligned(matrix, ("a", "b")))

            deviation = float(np.max(np.abs(np.array(allocation.weights) - expected)))
            assert deviation < _MIN_VARIANCE_WEIGHT_TOLERANCE, (
                f"scale 1e-{exponent}: weights {allocation.weights} deviate by {deviation} "
                f"from the analytic minimum-variance solution {tuple(expected)}"
            )

    def test_reported_variance_stays_in_the_callers_original_units(self) -> None:
        """The weights are solved on a normalized matrix, but
        `variance`/`volatility` must still describe the input the caller
        actually passed -- i.e. scale as `scale²`, not collapse to the
        normalized problem's O(1) value."""
        base = _fixed_geometry_matrix()
        expected = _analytic_min_variance_weights(base)
        base_variance = float(expected @ np.cov(base, rowvar=False, ddof=1) @ expected)

        for exponent in range(1, 8):
            scale = 10.0**-exponent

            allocation = select_portfolio(_aligned(base * scale, ("a", "b")))

            assert allocation.variance == pytest.approx(base_variance * scale**2, rel=1e-6)
            assert allocation.volatility == pytest.approx(np.sqrt(allocation.variance), rel=1e-12)
            assert sum(allocation.risk_contributions) == pytest.approx(1.0, abs=1e-9)


class TestSelectPortfolioTinyMagnitudeAccepted:
    """FIX A2 -- the same root cause seen from the other side.

    `max(1e-15, 1e-9 * max_eig)` is only a relative criterion while
    `max_eig > 1e-6`; below that the absolute floor decides, so a
    perfectly conditioned covariance was refused as "singular or
    near-singular" purely for being small. Normalizing first pins
    `max_eig_norm >= 1.0`, so the relative term always governs."""

    def test_well_conditioned_but_tiny_magnitude_matrix_is_accepted(self) -> None:
        matrix = _fixed_geometry_matrix() * 1e-8
        covariance = np.cov(matrix, rowvar=False, ddof=1)
        eigenvalues = np.linalg.eigvalsh(covariance)
        # Well conditioned by ratio ...
        assert float(np.linalg.cond(covariance)) < 10.0
        # ... yet far below the old 1e-15 absolute floor's crossover
        # point, which is what used to get it rejected.
        assert float(np.max(eigenvalues)) < 1e-6

        allocation = select_portfolio(_aligned(matrix, ("a", "b")))

        assert sum(allocation.weights) == pytest.approx(1.0, abs=1e-9)
        deviation = float(
            np.max(np.abs(np.array(allocation.weights) - _analytic_min_variance_weights(matrix)))
        )
        assert deviation < _MIN_VARIANCE_WEIGHT_TOLERANCE


class TestSelectPortfolioDegenerateStillRefusedAtEveryMagnitude:
    """FIX A2's other half: relaxing the guard for tiny-but-healthy
    matrices must NOT relax it for genuinely degenerate ones. Each case
    below is swept across the same magnitudes as the A1 regression -- a
    guard that only fires at scale 1.0 would be no guard at all."""

    _SCALES = (1.0, 1e-2, 1e-4, 1e-6, 1e-8)

    @pytest.mark.parametrize("scale", _SCALES)
    def test_duplicated_column_refused(self, scale: float) -> None:
        column = _fixed_geometry_matrix()[:, 0] * scale
        matrix = np.column_stack([column, column])

        with pytest.raises(PortfolioError, match="singular"):
            select_portfolio(_aligned(matrix, ("a", "b")))

    @pytest.mark.parametrize("scale", _SCALES)
    def test_collinear_columns_refused(self, scale: float) -> None:
        column = _fixed_geometry_matrix()[:, 0] * scale
        matrix = np.column_stack([column, column * -3.5])

        with pytest.raises(PortfolioError, match="singular"):
            select_portfolio(_aligned(matrix, ("a", "b")))

    @pytest.mark.parametrize("scale", _SCALES)
    def test_zero_variance_column_refused(self, scale: float) -> None:
        column = _fixed_geometry_matrix()[:, 0] * scale
        matrix = np.column_stack([column, np.zeros(column.shape[0], dtype=np.float64)])

        with pytest.raises(PortfolioError, match="singular"):
            select_portfolio(_aligned(matrix, ("a", "b")))

    @pytest.mark.parametrize("scale", _SCALES)
    def test_fewer_observations_than_assets_refused(self, scale: float) -> None:
        generator = np.random.default_rng(501)
        matrix = generator.normal(0.0, 1.0, size=(2, 3)) * scale

        with pytest.raises(PortfolioError, match="singular"):
            select_portfolio(_aligned(matrix, ("a", "b", "c")))

    def test_all_zero_matrix_refused(self) -> None:
        """Still refused, one step earlier than before: an all-zero
        matrix has no positive scale factor to normalize by, so it is
        rejected by the dispersion guard rather than by the (now
        relative-only) eigenvalue guard. The OUTCOME -- a `PortfolioError`
        and no weights -- is unchanged."""
        matrix = np.zeros((12, 2), dtype=np.float64)

        with pytest.raises(PortfolioError, match="dispersion"):
            select_portfolio(_aligned(matrix, ("a", "b")))


class TestSelectPortfolioUnderflowRefusalIsHonest:
    """`phase-8-round2` FIX B2: `np.cov` runs on the RAW matrix, before
    normalization, so a non-zero and perfectly well-conditioned matrix of
    small enough magnitude has its variances (which go as the SQUARE of
    the returns) underflow to exactly 0.0 -- and the dispersion guard
    then blamed "an all-zero return matrix", which is simply false for
    that input.

    The refusal itself is correct and stays (it fails CLOSED, and the
    magnitude is ~150 orders below any financial return). What changed is
    that the message no longer asserts a cause it cannot know, and states
    the representable limit instead."""

    def test_underflowing_matrix_is_not_blamed_on_being_all_zero(self) -> None:
        matrix = _fixed_geometry_matrix() * 1e-170

        # The input is emphatically NOT all-zero ...
        assert np.any(matrix != 0.0)
        # ... yet its covariance diagonal underflows to exactly zero,
        # which is what trips the dispersion guard.
        assert np.all(np.diag(np.cov(matrix, rowvar=False, ddof=1)) == 0.0)

        with pytest.raises(PortfolioError, match="dispersion") as excinfo:
            select_portfolio(_aligned(matrix, ("a", "b")))

        message = str(excinfo.value)
        assert "underflow" in message
        assert "5e-324" in message
        # The pre-fix message asserted the all-zero diagnosis outright.
        assert "an all-zero return matrix cannot yield" not in message

    def test_genuinely_all_zero_matrix_hits_the_same_guard(self) -> None:
        """The all-zero case is still refused -- the corrected message
        offers it as one of two possible causes rather than the only
        one."""
        matrix = np.zeros((24, 2), dtype=np.float64)

        with pytest.raises(PortfolioError, match="genuinely all-zero"):
            select_portfolio(_aligned(matrix, ("a", "b")))


class TestSelectPortfolioRiskContributionsAreDimensionless:
    """`phase-8-round2` FIX E1: `select_portfolio`'s docstring claimed
    that `variance`, `volatility` AND `risk_contributions` are all
    "computed from the ORIGINAL covariance ... so every user-visible
    number stays in the caller's own units". That is true for the first
    two and FALSE for the third: each contribution is
    `w_i (Sigma w)_i / (w Sigma w)`, a ratio in which the input scale
    cancels identically, so it is a dimensionless share of total variance
    that sums to 1.0 at every magnitude.

    This test pins the actual behavior the corrected docstring describes,
    so the two cannot drift apart again."""

    def test_contributions_are_scale_invariant_while_variance_is_not(self) -> None:
        base = _fixed_geometry_matrix()

        coarse = select_portfolio(_aligned(base * 1e-1, ("a", "b")))
        fine = select_portfolio(_aligned(base * 1e-2, ("a", "b")))

        # Dimensionless: identical shares at both magnitudes ...
        assert fine.risk_contributions == pytest.approx(coarse.risk_contributions, rel=1e-9)
        assert sum(coarse.risk_contributions) == pytest.approx(1.0, abs=1e-12)
        assert sum(fine.risk_contributions) == pytest.approx(1.0, abs=1e-12)
        # ... while variance/volatility DO carry the caller's units.
        assert fine.variance == pytest.approx(coarse.variance * 1e-2, rel=1e-6)
        assert fine.volatility == pytest.approx(coarse.volatility * 1e-1, rel=1e-6)


class TestSelectPortfolioDeterminism:
    def test_double_fit_on_identical_input_is_exactly_equal(self) -> None:
        rng = np.random.default_rng(42)
        matrix = rng.normal(0.0, 0.02, size=(18, 4))
        aligned = _aligned(matrix, ("a", "b", "c", "d"))

        first = select_portfolio(aligned)
        second = select_portfolio(aligned)

        assert np.array_equal(np.array(first.weights), np.array(second.weights))
        assert first.variance == second.variance
        assert first.volatility == second.volatility
        assert first.risk_contributions == second.risk_contributions


class TestSelectPortfolioDegenerateFailClosed:
    def test_single_asset_raises(self) -> None:
        matrix = np.ones((12, 1), dtype=np.float64) * 0.01

        with pytest.raises(PortfolioError, match="at least 2 assets"):
            select_portfolio(_aligned(matrix, ("a",)))

    def test_single_observation_raises(self) -> None:
        matrix = np.array([[0.01, 0.02]], dtype=np.float64)

        with pytest.raises(PortfolioError, match="at least 2 monthly observations"):
            select_portfolio(_aligned(matrix, ("a", "b")))

    def test_duplicated_column_singular_covariance_raises(self) -> None:
        rng = np.random.default_rng(7)
        column = rng.normal(0.0, 0.02, size=12)
        matrix = np.column_stack([column, column])

        with pytest.raises(PortfolioError, match="singular"):
            select_portfolio(_aligned(matrix, ("a", "b")))

    def test_constant_zero_variance_column_raises(self) -> None:
        rng = np.random.default_rng(11)
        column_a = rng.normal(0.0, 0.02, size=12)
        column_b = np.zeros(12, dtype=np.float64)
        matrix = np.column_stack([column_a, column_b])

        with pytest.raises(PortfolioError, match="singular"):
            select_portfolio(_aligned(matrix, ("a", "b")))


class TestSelectPortfolioNonFiniteInputFailClosed:
    """`jd-fix-round-8` (NaN/idempotency hardening): a NaN/inf slipping into
    `aligned.matrix` (e.g. from an upstream non-finite monthly return)
    must be refused BEFORE the eigenvalue guard/skfolio ever see it --
    pre-fix, this NaN passed straight through `np.cov`/`eigvalsh` into
    skfolio undetected."""

    def test_nan_in_matrix_raises(self) -> None:
        rng = np.random.default_rng(201)
        matrix = rng.normal(0.0, 0.02, size=(12, 2))
        matrix[3, 1] = float("nan")

        with pytest.raises(PortfolioError, match="non-finite"):
            select_portfolio(_aligned(matrix, ("a", "b")))

    def test_inf_in_matrix_raises(self) -> None:
        rng = np.random.default_rng(202)
        matrix = rng.normal(0.0, 0.02, size=(12, 2))
        matrix[5, 0] = float("inf")

        with pytest.raises(PortfolioError, match="non-finite"):
            select_portfolio(_aligned(matrix, ("a", "b")))


class TestSelectPortfolioCovarianceComputationWrapped:
    """C5 (`jd-fix-round-8`): huge-but-finite input values pass the
    `np.isfinite(aligned.matrix)` guard, then can overflow `np.cov()` to
    inf, and `np.linalg.eigvalsh()` itself can raise
    `numpy.linalg.LinAlgError` -- either escapes `select_portfolio()`
    raw, contradicting its documented fail-closed `PortfolioError`
    contract. Wrapped exactly like the `model.fit()` call below."""

    def test_eigvalsh_exception_is_wrapped_as_portfolio_error(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        rng = np.random.default_rng(301)
        matrix = rng.normal(0.0, 0.02, size=(12, 2))

        def _boom(*args: object, **kwargs: object) -> None:
            raise np.linalg.LinAlgError("synthetic eigvalsh failure")

        monkeypatch.setattr(selector_module.np.linalg, "eigvalsh", _boom)

        with pytest.raises(PortfolioError, match="covariance/eigenvalue"):
            select_portfolio(_aligned(matrix, ("a", "b")))


class TestSelectPortfolioSolverFailureWrapped:
    def test_solver_exception_is_wrapped_as_portfolio_error(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        rng = np.random.default_rng(3)
        matrix = rng.normal(0.0, 0.02, size=(12, 2))

        def _boom(self: object, X: object, y: object = None) -> None:
            raise RuntimeError("solver exploded")

        monkeypatch.setattr(selector_module.MeanRisk, "fit", _boom)

        with pytest.raises(PortfolioError, match="solver failed"):
            select_portfolio(_aligned(matrix, ("a", "b")))


def _rig_fitted_weights(monkeypatch: pytest.MonkeyPatch, weights: np.ndarray) -> None:
    """Monkeypatch `MeanRisk.fit` so the fitted estimator returns a
    caller-chosen (possibly hygiene-violating) `weights_` array, without
    touching the real CLARABEL solve -- isolates the post-fit weight
    hygiene guards in `select_portfolio` themselves."""

    def _fake_fit(self: object, X: object, y: object = None) -> object:
        self.weights_ = weights  # type: ignore[attr-defined]
        return self

    monkeypatch.setattr(selector_module.MeanRisk, "fit", _fake_fit)


class TestSelectPortfolioWeightHygieneFailClosed:
    """FIX-2: force each of the three post-fit weight-hygiene guards via
    a monkeypatched fitted estimator returning a deliberately bad
    `weights_`, rather than relying on skfolio ever actually producing
    one (design decision "Weights hygiene")."""

    def test_non_finite_weight_raises(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """`jd-fix-round-8` (NaN/idempotency hardening): a solver-returned
        NaN weight is refused BEFORE the negative/sum-drift guards below
        (both of which are NaN-blind: `NaN < x` and `abs(NaN - 1.0) >
        tol` are always False, so pre-fix a NaN weight silently passed
        through both and reached the caller)."""
        rng = np.random.default_rng(105)
        matrix = rng.normal(0.0, 0.02, size=(12, 2))
        _rig_fitted_weights(monkeypatch, np.array([float("nan"), 1.0], dtype=np.float64))

        with pytest.raises(PortfolioError, match="non-finite"):
            select_portfolio(_aligned(matrix, ("a", "b")))

    def test_materially_negative_weight_raises(self, monkeypatch: pytest.MonkeyPatch) -> None:
        rng = np.random.default_rng(101)
        matrix = rng.normal(0.0, 0.02, size=(12, 2))
        _rig_fitted_weights(monkeypatch, np.array([-0.5, 1.5], dtype=np.float64))

        with pytest.raises(PortfolioError, match="negative"):
            select_portfolio(_aligned(matrix, ("a", "b")))

    def test_weight_sum_drift_raises(self, monkeypatch: pytest.MonkeyPatch) -> None:
        rng = np.random.default_rng(102)
        matrix = rng.normal(0.0, 0.02, size=(12, 2))
        _rig_fitted_weights(monkeypatch, np.array([0.6, 0.6], dtype=np.float64))

        with pytest.raises(PortfolioError, match="sum to"):
            select_portfolio(_aligned(matrix, ("a", "b")))

    def test_unexpected_weights_shape_raises(self, monkeypatch: pytest.MonkeyPatch) -> None:
        rng = np.random.default_rng(103)
        matrix = rng.normal(0.0, 0.02, size=(12, 2))
        _rig_fitted_weights(monkeypatch, np.array([0.5, 0.3, 0.2], dtype=np.float64))

        with pytest.raises(PortfolioError, match="unexpected weights_ shape"):
            select_portfolio(_aligned(matrix, ("a", "b")))


class TestSelectPortfolioRankDeficientFailClosed:
    def test_fewer_observations_than_assets_raises(self) -> None:
        # T=2 observations, N=3 assets -- the sample covariance is rank
        # <= 1, so at least two eigenvalues are ~0: the eigenvalue guard
        # must fail closed before skfolio is ever called.
        rng = np.random.default_rng(104)
        matrix = rng.normal(0.0, 0.02, size=(2, 3))

        with pytest.raises(PortfolioError, match="singular"):
            select_portfolio(_aligned(matrix, ("a", "b", "c")))


class TestAlignedReturnsFailClosedBoundary:
    """FIX B3/B4: `AlignedReturns` is a public, hand-constructible
    dataclass exactly like `ReturnSeries`, and `select_portfolio`
    documents that ANY failure arrives as `PortfolioError`. It now gets
    the same boundary hardening `ReturnSeries` already had (FIX-1) --
    each case below used to escape as a RAW builtin, from deep inside
    `select_portfolio`/`__post_init__` rather than from the construction
    that was actually malformed."""

    def test_column_count_disagreeing_with_asset_ids_raises(self) -> None:
        """Used to reach the unwrapped `pd.DataFrame(matrix,
        columns=asset_ids)` inside `select_portfolio` and raise a raw
        `ValueError: Shape of passed values is (24, 3), indices imply
        (24, 2)`."""
        generator = np.random.default_rng(601)
        matrix = generator.normal(0.0, 0.02, size=(24, 3))

        with pytest.raises(PortfolioError, match="column"):
            AlignedReturns(asset_ids=("a", "b"), months=_months(24), matrix=matrix)

    def test_row_count_disagreeing_with_months_raises(self) -> None:
        generator = np.random.default_rng(602)
        matrix = generator.normal(0.0, 0.02, size=(24, 2))

        with pytest.raises(PortfolioError, match="row"):
            AlignedReturns(asset_ids=("a", "b"), months=_months(12), matrix=matrix)

    def test_non_ndarray_matrix_raises(self) -> None:
        """Used to raise a raw `AttributeError: 'list' object has no
        attribute 'flags'` from the in-place freeze."""
        with pytest.raises(PortfolioError, match="numpy.ndarray"):
            AlignedReturns(
                asset_ids=("a", "b"),
                months=_months(1),
                matrix=[[1.0, 2.0]],  # type: ignore[arg-type]
            )

    def test_one_dimensional_matrix_raises(self) -> None:
        with pytest.raises(PortfolioError, match="2-D"):
            AlignedReturns(
                asset_ids=("a", "b"),
                months=_months(1),
                matrix=np.array([1.0, 2.0], dtype=np.float64),
            )

    def test_object_dtype_matrix_raises(self) -> None:
        """`phase-8-consolidated-audit R2`: an `object`-dtype matrix of
        the CORRECT shape used to pass construction untouched and only
        fail inside `select_portfolio`, as a raw `TypeError: ufunc
        'isfinite' not supported for the input types` from
        `np.all(np.isfinite(aligned.matrix))`."""
        matrix = np.array([["a", "b"]] * 24, dtype=object)

        with pytest.raises(PortfolioError, match="numeric"):
            AlignedReturns(asset_ids=("a", "b"), months=_months(24), matrix=matrix)

    def test_str_dtype_matrix_raises(self) -> None:
        matrix = np.array([["0.01", "0.02"]] * 24)

        assert matrix.dtype.kind == "U"
        with pytest.raises(PortfolioError, match="numeric"):
            AlignedReturns(asset_ids=("a", "b"), months=_months(24), matrix=matrix)

    def test_empty_asset_ids_raises(self) -> None:
        with pytest.raises(PortfolioError, match="empty asset_ids"):
            AlignedReturns(
                asset_ids=(), months=_months(12), matrix=np.zeros((12, 0), dtype=np.float64)
            )

    def test_empty_months_raises(self) -> None:
        with pytest.raises(PortfolioError, match="empty months"):
            AlignedReturns(
                asset_ids=("a", "b"), months=(), matrix=np.zeros((0, 2), dtype=np.float64)
            )


class TestAlignedReturnsDefensiveCopy:
    """FIX B5: freezing used to mutate the CALLER's own array
    (`self.matrix.flags.writeable = False`) -- a side effect on an object
    this dataclass does not own, and only a partial guarantee anyway,
    since a read-only VIEW's base array stays writable and can be
    mutated straight through it. The stored matrix is now a defensive,
    base-less copy."""

    def test_callers_array_is_left_writable_and_decoupled(self) -> None:
        caller_matrix = np.full((12, 2), 0.01, dtype=np.float64)

        aligned = AlignedReturns(
            asset_ids=("a", "b"), months=_months(12), matrix=caller_matrix
        )

        assert caller_matrix.flags.writeable is True
        caller_matrix[0, 0] = 999.0
        assert aligned.matrix[0, 0] == pytest.approx(0.01)

    def test_stored_matrix_is_read_only(self) -> None:
        aligned = AlignedReturns(
            asset_ids=("a", "b"),
            months=_months(12),
            matrix=np.full((12, 2), 0.01, dtype=np.float64),
        )

        assert aligned.matrix.flags.writeable is False
        with pytest.raises(ValueError, match="read-only"):
            aligned.matrix[0, 0] = 1.0

    def test_a_view_cannot_be_mutated_through_its_base(self) -> None:
        source = np.full((12, 4), 0.01, dtype=np.float64)

        aligned = AlignedReturns(
            asset_ids=("a", "b"), months=_months(12), matrix=source[:, :2]
        )

        assert aligned.matrix.base is None
        source[0, 0] = 999.0
        assert aligned.matrix[0, 0] == pytest.approx(0.01)
