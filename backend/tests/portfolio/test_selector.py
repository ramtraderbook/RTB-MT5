"""Tests for `rtb.portfolio.selector` (spec `portfolio-selection`,
requirement "Deterministic minimum-variance weight selection")."""

from __future__ import annotations

import numpy as np
import pytest

from rtb.portfolio import AlignedReturns, PortfolioError
from rtb.portfolio import selector as selector_module
from rtb.portfolio.selector import select_portfolio

_TWELVE_MONTHS = tuple(f"2025-{month:02d}" for month in range(1, 13))


def _aligned(matrix: np.ndarray, asset_ids: tuple[str, ...]) -> AlignedReturns:
    months = _TWELVE_MONTHS[: matrix.shape[0]]
    return AlignedReturns(asset_ids=asset_ids, months=months, matrix=matrix)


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
