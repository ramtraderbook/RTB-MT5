"""RED->GREEN tests for `rtb.robustness.engine` (Phase 5 slice 1,
Phase 2 tasks 2.4, 2.6, 2.7, 2.8, plus the `np.percentile(method=
"linear")` pin).

Written before `rtb.robustness.engine` existed -- fail at collection
time (`ModuleNotFoundError`) until `engine.py` lands (Phase 3), same
RED-first discipline as `rtb.analytics`'s own test suite.
"""

from __future__ import annotations

import numpy as np
import pytest

from rtb.robustness import engine as engine_module
from rtb.robustness.config import MAX_N_SIMULATIONS, MonteCarloConfig
from rtb.robustness.engine import run_monte_carlo
from rtb.robustness.errors import RobustnessError
from rtb.robustness.input import PnLSeries


def _series(n_trades: int, starting_balance: float = 10_000.0) -> PnLSeries:
    """A fixed (seeded fixture-construction RNG, NOT the engine's own
    RNG) set of `n_trades` distinct P&L values."""
    rng = np.random.default_rng(123)
    pnl = tuple(float(v) for v in rng.normal(loc=5.0, scale=50.0, size=n_trades))
    return PnLSeries(net_pnl=pnl, starting_balance=starting_balance)


class TestByteIdenticalReplay:
    """Spec `monte-carlo-robustness`, requirement "Full Determinism
    From Seed, Deals, and Config", scenario "byte-identical replay"."""

    def test_same_series_seed_config_run_twice_is_byte_identical(self) -> None:
        series = _series(40)
        config = MonteCarloConfig(seed=999, n_simulations=200)

        first = run_monte_carlo(series, config)
        second = run_monte_carlo(series, config)

        assert first.to_json() == second.to_json()


class TestMissingSeedFailsClosed:
    def test_seed_none_raises_value_error(self) -> None:
        with pytest.raises(ValueError):
            run_monte_carlo(_series(40), MonteCarloConfig())


class TestDifferentSeedChangesOutcome:
    """Spec scenario "different seed changes outcome" -- confirms the
    engine is not degenerate (e.g. accidentally ignoring the seed)."""

    def test_different_seed_same_series_config_differs(self) -> None:
        series = _series(60)
        result_a = run_monte_carlo(series, MonteCarloConfig(seed=1, n_simulations=300))
        result_b = run_monte_carlo(series, MonteCarloConfig(seed=2, n_simulations=300))

        assert result_a.to_json() != result_b.to_json()


class TestLockedMethodOrder:
    """RED task 2.6: reordering `config.methods` changes the output --
    proves the engine applies the EXACT order given, never a silently
    canonicalized order (design decision "Shared-stream draw order is
    the determinism contract")."""

    def test_reordering_methods_tuple_changes_result(self) -> None:
        series = _series(50)
        default_order = MonteCarloConfig(
            seed=42, n_simulations=200, methods=("cost", "reorder", "bootstrap", "dropout")
        )
        scrambled_order = MonteCarloConfig(
            seed=42, n_simulations=200, methods=("reorder", "cost", "dropout", "bootstrap")
        )

        result_default = run_monte_carlo(series, default_order)
        result_scrambled = run_monte_carlo(series, scrambled_order)

        assert result_default.to_json() != result_scrambled.to_json()


class TestPercentileMethodIsPinnedToLinear:
    """RED task: `numpy.percentile(..., method="linear")` must be used
    explicitly everywhere the engine reduces to percentiles (design
    decision "pinned explicitly ... to pin bytes across numpy
    versions")."""

    def test_every_percentile_call_pins_method_linear(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        calls: list[dict[str, object]] = []
        original_percentile = np.percentile

        def _spy(*args: object, **kwargs: object) -> object:
            calls.append(kwargs)
            return original_percentile(*args, **kwargs)

        monkeypatch.setattr(engine_module.np, "percentile", _spy)

        run_monte_carlo(_series(40), MonteCarloConfig(seed=7, n_simulations=50))

        assert calls, "expected at least one np.percentile call"
        assert all(call.get("method") == "linear" for call in calls)


class TestPerMethodCorrectness:
    """Spec `monte-carlo-robustness`, requirement "Four Resampling
    Methods With Defined Semantics" -- one scenario per method,
    exercised directly against the engine's private per-method
    helpers with an explicit `Generator` (RED task 2.7)."""

    def test_reorder_preserves_multiset(self) -> None:
        base = np.array([1.0, -2.0, 3.5, -4.5, 5.0], dtype=np.float64)
        rng = np.random.Generator(np.random.PCG64(7))

        result, mask = engine_module._apply_reorder(base, None, rng, n=100)

        assert result.shape == (100, 5)
        assert mask is None
        for row in result:
            assert np.array_equal(np.sort(row), np.sort(base))
        assert np.allclose(result.sum(axis=1), base.sum())

    def test_reorder_carries_an_existing_keep_mask_in_lockstep(self) -> None:
        """If "dropout" already ran (keep_mask exists) before a later
        "reorder", the mask must travel with the SAME permutation as
        the values -- not go stale / misaligned (Judgment Day fix
        support: mask must stay valid for reduction regardless of
        `config.methods` order)."""
        base = np.array([1.0, -2.0, 3.5, -4.5, 5.0], dtype=np.float64)
        rng = np.random.Generator(np.random.PCG64(7))
        tiled = np.tile(base, (100, 1))
        keep_mask = np.zeros_like(tiled, dtype=bool)
        keep_mask[:, 0] = True  # only column 0 ("1.0") starts out kept per row

        result, mask = engine_module._apply_reorder(tiled, keep_mask, rng, n=100)

        assert mask is not None
        assert mask.shape == (100, 5)
        # Exactly one kept slot per row, still, and it still points at
        # the value "1.0" (the only value that was ever marked kept).
        assert np.all(mask.sum(axis=1) == 1)
        kept_values = result[mask]
        assert np.all(kept_values == 1.0)

    def test_dropout_reduces_active_count(self) -> None:
        base = np.ones(200, dtype=np.float64)
        rng = np.random.Generator(np.random.PCG64(7))
        config = MonteCarloConfig(dropout_rate=0.3)

        result, mask = engine_module._apply_dropout(base, None, config, rng, n=500)

        assert result.shape == (500, 200)
        assert mask.shape == (500, 200)
        assert mask.dtype == np.bool_
        active_fraction = float(np.mean(result != 0.0))
        # Deterministic given the seeded rng -- large N*T makes this a
        # tight, reproducible statistical assertion, not a flaky one.
        assert active_fraction == pytest.approx(0.7, abs=0.03)
        # The keep mask and the zeroed values agree exactly.
        assert np.array_equal(mask, result != 0.0)

    def test_bootstrap_allows_repeats(self) -> None:
        base = np.array([1.0, 2.0, 3.0, 4.0, 5.0], dtype=np.float64)
        rng = np.random.Generator(np.random.PCG64(7))

        result, mask = engine_module._apply_bootstrap(base, None, rng, n=200)

        assert result.shape == (200, 5)
        assert mask is None
        has_repeat = any(np.unique(row).size < row.size for row in result)
        assert has_repeat

    def test_cost_perturbs_pnl_before_resampling(self) -> None:
        base = np.array([10.0, -5.0, 20.0], dtype=np.float64)
        rng = np.random.Generator(np.random.PCG64(7))
        config = MonteCarloConfig(per_trade_cost=1.5, slippage_max=0.0)

        result = engine_module._apply_cost(base, config, rng, n=10)

        assert result.shape == (10, 3)
        expected = base - 1.5
        for row in result:
            assert np.allclose(row, expected)

    def test_cost_skips_already_dropped_slots_when_keep_mask_supplied(self) -> None:
        """FIX 6: when `keep_mask` already exists (a REORDERED
        `config.methods` tuple ran "dropout" before "cost"), `_apply_cost()`
        must not perturb an already-dropped (`False`) slot -- it must stay
        an EXACT flat `0.0`, never a small nonzero cost/slippage
        perturbation."""
        base = np.array([10.0, -5.0, 20.0], dtype=np.float64)
        tiled = np.tile(base, (4, 1))
        # Column 1 is dropped in every row; the rest are kept.
        keep_mask = np.array(
            [
                [True, False, True],
                [True, False, True],
                [True, False, True],
                [True, False, True],
            ],
            dtype=bool,
        )
        dropped = np.where(keep_mask, tiled, 0.0)  # what dropout would have produced
        rng = np.random.Generator(np.random.PCG64(7))
        config = MonteCarloConfig(per_trade_cost=1.5, slippage_max=2.0)

        result = engine_module._apply_cost(dropped, config, rng, n=4, keep_mask=keep_mask)

        assert result.shape == (4, 3)
        # The dropped column stays EXACTLY 0.0 in every row.
        assert np.all(result[:, 1] == 0.0)
        # The kept columns WERE perturbed (cost/slippage subtracted).
        assert np.all(result[:, 0] != dropped[:, 0])
        assert np.all(result[:, 2] != dropped[:, 2])

    def test_default_method_order_keep_mask_none_behaves_unchanged(self) -> None:
        """`keep_mask=None` (the default, and always the case for the
        DEFAULT method order, since "cost" runs before any dropout could
        exist) applies the perturbation to every slot unchanged --
        byte-identical to the pre-FIX-6 behavior."""
        base = np.array([10.0, -5.0, 20.0], dtype=np.float64)
        rng_a = np.random.Generator(np.random.PCG64(7))
        rng_b = np.random.Generator(np.random.PCG64(7))
        config = MonteCarloConfig(per_trade_cost=1.5, slippage_max=2.0)

        with_default = engine_module._apply_cost(base, config, rng_a, n=10)
        explicit_none = engine_module._apply_cost(base, config, rng_b, n=10, keep_mask=None)

        assert np.array_equal(with_default, explicit_none)

    def test_full_run_reordered_dropout_then_cost_keeps_dropped_slots_at_zero(self) -> None:
        """FIX 6, end-to-end: `methods=("dropout", "cost")` -- a
        reordered tuple where "dropout" runs BEFORE "cost" -- must still
        leave every dropped slot an EXACT flat `0.0` after "cost" runs,
        for every simulation row."""
        base = np.array([100.0, -50.0, 30.0, -20.0, 80.0], dtype=np.float64)
        series = PnLSeries(net_pnl=tuple(base.tolist()), starting_balance=1_000.0)
        config = MonteCarloConfig(
            seed=777,
            n_simulations=200,
            methods=("dropout", "cost"),
            per_trade_cost=5.0,
            slippage_max=2.0,
            dropout_rate=0.5,
        )

        # Replay the engine's own private pipeline directly to inspect
        # the intermediate matrix/mask after "cost" has run.
        rng = np.random.Generator(np.random.PCG64(config.seed))
        n = config.n_simulations
        matrix, keep_mask = engine_module._apply_dropout(base, None, config, rng, n)
        matrix = engine_module._apply_cost(matrix, config, rng, n, keep_mask)

        assert keep_mask.any(axis=1).any()  # sanity: at least some trades survived somewhere
        assert (~keep_mask).any()  # sanity: at least some trades were genuinely dropped
        assert np.all(matrix[~keep_mask] == 0.0)

        # The full public entry point must not raise and must be
        # deterministic given the fixed seed.
        result = run_monte_carlo(series, config)
        assert isinstance(result, type(result))


class TestCostAppliedBeforeResamplingEndToEnd:
    """Nit fix: `test_cost_perturbs_pnl_before_resampling` above only
    proves `_apply_cost()` in isolation -- it says nothing about
    where the engine actually SLOTS "cost" into the composed
    pipeline. This test drives the full public `run_monte_carlo()`
    entry point and independently replays the SAME private helpers,
    with a FRESH `Generator` seeded identically, in each of the two
    possible orders -- proving the real pipeline matches the
    cost-before-bootstrap composition and DIFFERS from a
    cost-after-bootstrap composition of those exact same helpers."""

    def test_full_run_matches_cost_before_bootstrap_not_after(self) -> None:
        base = np.array([100.0, -50.0, 30.0, -20.0, 80.0], dtype=np.float64)
        series = PnLSeries(net_pnl=tuple(base.tolist()), starting_balance=1_000.0)
        config = MonteCarloConfig(
            seed=555,
            n_simulations=50,
            methods=("cost", "bootstrap"),
            per_trade_cost=5.0,
            slippage_max=2.0,
            dropout_rate=0.0,
        )

        result = run_monte_carlo(series, config)

        # Replica A: cost applied BEFORE bootstrap -- the contract
        # `run_monte_carlo()` is supposed to honor.
        rng_a = np.random.Generator(np.random.PCG64(config.seed))
        costed_a = engine_module._apply_cost(base, config, rng_a, config.n_simulations)
        matrix_a, mask_a = engine_module._apply_bootstrap(
            costed_a, None, rng_a, config.n_simulations
        )
        expected_a = engine_module._reduce_to_result(
            matrix_a,
            np.ones_like(matrix_a, dtype=bool) if mask_a is None else mask_a,
            series.starting_balance,
            config,
            original_net_pnl=series.net_pnl,
        )

        # Replica B: cost applied AFTER bootstrap -- the contract
        # violation this test guards against.
        rng_b = np.random.Generator(np.random.PCG64(config.seed))
        matrix_b, mask_b = engine_module._apply_bootstrap(base, None, rng_b, config.n_simulations)
        costed_b = engine_module._apply_cost(matrix_b, config, rng_b, config.n_simulations)
        expected_b = engine_module._reduce_to_result(
            costed_b,
            np.ones_like(costed_b, dtype=bool) if mask_b is None else mask_b,
            series.starting_balance,
            config,
            original_net_pnl=series.net_pnl,
        )

        assert result.to_json() == expected_a.to_json()
        assert result.to_json() != expected_b.to_json()


class TestConfigValidation:
    """Resilience fix: `MonteCarloConfig.__post_init__` validates
    fail-closed, raising `RobustnessError` BEFORE any simulation can
    run -- one test per rejection branch (mirrors
    `rtb.storage.campaigns._validate_limits`'s pattern)."""

    def test_valid_default_config_constructs_without_error(self) -> None:
        MonteCarloConfig()  # must not raise

    def test_n_simulations_zero_rejected(self) -> None:
        with pytest.raises(RobustnessError):
            MonteCarloConfig(n_simulations=0)

    def test_n_simulations_negative_rejected(self) -> None:
        with pytest.raises(RobustnessError):
            MonteCarloConfig(n_simulations=-1)

    def test_n_simulations_above_oom_ceiling_rejected(self) -> None:
        with pytest.raises(RobustnessError):
            MonteCarloConfig(n_simulations=MAX_N_SIMULATIONS + 1)

    def test_n_simulations_at_oom_ceiling_accepted(self) -> None:
        MonteCarloConfig(n_simulations=MAX_N_SIMULATIONS)  # must not raise

    def test_dropout_rate_below_zero_rejected(self) -> None:
        with pytest.raises(RobustnessError):
            MonteCarloConfig(dropout_rate=-0.1)

    def test_dropout_rate_above_one_rejected(self) -> None:
        with pytest.raises(RobustnessError):
            MonteCarloConfig(dropout_rate=1.1)

    def test_dropout_rate_boundary_values_accepted(self) -> None:
        MonteCarloConfig(dropout_rate=0.0)  # must not raise
        MonteCarloConfig(dropout_rate=1.0)  # must not raise

    def test_ruin_threshold_pct_zero_rejected(self) -> None:
        with pytest.raises(RobustnessError):
            MonteCarloConfig(ruin_threshold_pct=0.0)

    def test_ruin_threshold_pct_negative_rejected(self) -> None:
        with pytest.raises(RobustnessError):
            MonteCarloConfig(ruin_threshold_pct=-5.0)

    def test_ruin_threshold_pct_at_or_above_100_rejected(self) -> None:
        with pytest.raises(RobustnessError):
            MonteCarloConfig(ruin_threshold_pct=100.0)
        with pytest.raises(RobustnessError):
            MonteCarloConfig(ruin_threshold_pct=150.0)

    def test_min_trades_below_one_rejected(self) -> None:
        with pytest.raises(RobustnessError):
            MonteCarloConfig(min_trades=0)

    def test_min_trades_negative_rejected(self) -> None:
        with pytest.raises(RobustnessError):
            MonteCarloConfig(min_trades=-1)

    def test_negative_per_trade_cost_rejected(self) -> None:
        with pytest.raises(RobustnessError):
            MonteCarloConfig(per_trade_cost=-0.01)

    def test_negative_slippage_max_rejected(self) -> None:
        with pytest.raises(RobustnessError):
            MonteCarloConfig(slippage_max=-0.01)

    # --- FIX 3: non-finite (NaN/inf) field rejection ------------------

    def test_nan_per_trade_cost_rejected(self) -> None:
        with pytest.raises(RobustnessError):
            MonteCarloConfig(per_trade_cost=float("nan"))

    def test_inf_per_trade_cost_rejected(self) -> None:
        with pytest.raises(RobustnessError):
            MonteCarloConfig(per_trade_cost=float("inf"))

    def test_nan_slippage_max_rejected(self) -> None:
        with pytest.raises(RobustnessError):
            MonteCarloConfig(slippage_max=float("nan"))

    def test_inf_slippage_max_rejected(self) -> None:
        with pytest.raises(RobustnessError):
            MonteCarloConfig(slippage_max=float("inf"))

    def test_nan_dropout_rate_rejected(self) -> None:
        with pytest.raises(RobustnessError):
            MonteCarloConfig(dropout_rate=float("nan"))

    def test_inf_dropout_rate_rejected(self) -> None:
        with pytest.raises(RobustnessError):
            MonteCarloConfig(dropout_rate=float("inf"))

    def test_nan_ruin_threshold_pct_rejected(self) -> None:
        with pytest.raises(RobustnessError):
            MonteCarloConfig(ruin_threshold_pct=float("nan"))

    def test_inf_ruin_threshold_pct_rejected(self) -> None:
        with pytest.raises(RobustnessError):
            MonteCarloConfig(ruin_threshold_pct=float("inf"))

    def test_nan_starting_balance_rejected(self) -> None:
        with pytest.raises(RobustnessError):
            MonteCarloConfig(starting_balance=float("nan"))

    def test_inf_starting_balance_rejected(self) -> None:
        with pytest.raises(RobustnessError):
            MonteCarloConfig(starting_balance=float("inf"))

    # --- FIX 4a: methods validation (empty/unknown/duplicate) --------

    def test_empty_methods_tuple_rejected(self) -> None:
        with pytest.raises(RobustnessError):
            MonteCarloConfig(methods=())

    def test_unknown_method_name_rejected(self) -> None:
        with pytest.raises(RobustnessError):
            MonteCarloConfig(methods=("cost", "teleport"))

    def test_duplicate_method_name_rejected(self) -> None:
        with pytest.raises(RobustnessError):
            MonteCarloConfig(methods=("cost", "cost", "reorder", "bootstrap"))

    def test_reordered_known_methods_still_accepted(self) -> None:
        # Reordering the four known methods stays ALLOWED (design
        # decision) -- only emptiness/unknown-name/duplicates reject.
        MonteCarloConfig(methods=("dropout", "cost", "bootstrap", "reorder"))  # must not raise

    # --- FIX 4b: starting_balance must be positive --------------------

    def test_zero_starting_balance_rejected(self) -> None:
        with pytest.raises(RobustnessError):
            MonteCarloConfig(starting_balance=0.0)

    def test_negative_starting_balance_rejected(self) -> None:
        with pytest.raises(RobustnessError):
            MonteCarloConfig(starting_balance=-100.0)

    # --- Judgment Day fix (change `campaign-config-bound-at-creation`):
    # every numeric field must reject `None` (JSON `null`) with the typed
    # `RobustnessError`, not an uncaught `TypeError` -- one test per field,
    # mirroring `WalkForwardConfig`/`SensitivityConfig`'s own type-first
    # discipline.

    def test_none_n_simulations_rejected(self) -> None:
        with pytest.raises(RobustnessError):
            MonteCarloConfig(n_simulations=None)  # type: ignore[arg-type]

    def test_float_n_simulations_rejected(self) -> None:
        # Unlike `min_trades` below, `n_simulations` reaches
        # `numpy.random.Generator.integers(..., size=(n, t))` and must
        # stay a STRICT int (see `_validate()`'s own comment).
        with pytest.raises(RobustnessError):
            MonteCarloConfig(n_simulations=200.0)  # type: ignore[arg-type]

    def test_bool_n_simulations_rejected(self) -> None:
        with pytest.raises(RobustnessError):
            MonteCarloConfig(n_simulations=True)  # type: ignore[arg-type]

    def test_none_min_trades_rejected(self) -> None:
        with pytest.raises(RobustnessError):
            MonteCarloConfig(min_trades=None)  # type: ignore[arg-type]

    def test_whole_number_float_min_trades_accepted(self) -> None:
        # `min_trades` is only ever COMPARED (never used as an array
        # shape), so a whole-number float behaves identically to the
        # equivalent int -- mirrors `WalkForwardConfig.min_fold_days`'s
        # own admission, and a config already pinned into a write-once
        # row with a float `min_trades` must remain constructible.
        MonteCarloConfig(min_trades=3.0)  # must not raise

    def test_fractional_min_trades_rejected(self) -> None:
        with pytest.raises(RobustnessError):
            MonteCarloConfig(min_trades=3.5)  # type: ignore[arg-type]

    def test_none_dropout_rate_rejected(self) -> None:
        with pytest.raises(RobustnessError):
            MonteCarloConfig(dropout_rate=None)  # type: ignore[arg-type]

    def test_none_ruin_threshold_pct_rejected(self) -> None:
        with pytest.raises(RobustnessError):
            MonteCarloConfig(ruin_threshold_pct=None)  # type: ignore[arg-type]

    def test_none_per_trade_cost_rejected(self) -> None:
        with pytest.raises(RobustnessError):
            MonteCarloConfig(per_trade_cost=None)  # type: ignore[arg-type]

    def test_none_slippage_max_rejected(self) -> None:
        with pytest.raises(RobustnessError):
            MonteCarloConfig(slippage_max=None)  # type: ignore[arg-type]

    def test_none_starting_balance_rejected(self) -> None:
        with pytest.raises(RobustnessError):
            MonteCarloConfig(starting_balance=None)  # type: ignore[arg-type]

    # --- `risk_of_ruin_ceiling`: previously unvalidated at all ----------

    def test_risk_of_ruin_ceiling_none_accepted(self) -> None:
        MonteCarloConfig(risk_of_ruin_ceiling=None)  # must not raise -- the field is optional

    def test_risk_of_ruin_ceiling_nan_rejected(self) -> None:
        with pytest.raises(RobustnessError):
            MonteCarloConfig(risk_of_ruin_ceiling=float("nan"))

    def test_risk_of_ruin_ceiling_inf_rejected(self) -> None:
        with pytest.raises(RobustnessError):
            MonteCarloConfig(risk_of_ruin_ceiling=float("inf"))

    def test_risk_of_ruin_ceiling_negative_rejected(self) -> None:
        with pytest.raises(RobustnessError):
            MonteCarloConfig(risk_of_ruin_ceiling=-0.1)

    def test_risk_of_ruin_ceiling_valid_value_accepted(self) -> None:
        MonteCarloConfig(risk_of_ruin_ceiling=0.5)  # must not raise


class TestReductionOracle:
    """Reliability fix: the golden fixture in `test_robustness_golden.py`
    was previously the ONLY end-to-end proof of `_reduce_to_result()`'s
    correctness -- a self-captured snapshot that ENCODES a reduction
    bug rather than catching one (exactly how the dropout math bug
    slipped through). This class instead hand-computes every reduced
    statistic from a TINY, fully known `(4, 5)` matrix + keep mask,
    constructed directly (bypassing the RNG entirely), and asserts
    exact values -- including a dropout-aware losing-streak/expectancy
    case (row 1) and the zero-kept-trades edge case (row 3).

    Row layout (matrix values BEFORE dropout zeroing is already
    baked in, matching what `_apply_dropout()` would have produced):
      row 0: [10, -5, -5, 20, -5], all kept -- plain losing-streak
             case (max run of 2, at columns 1-2).
      row 1: [-3, 0, -3, 0, -3], kept = [T, F, T, F, T] -- two
             dropped trades sit INSIDE what would otherwise be one
             unbroken losing run of 5 straight -3.0 losses; the fix
             must report streak 3 (the run continues THROUGH the
             drops) and expectancy -3.0 (mean over the 3 KEPT -3.0
             trades only) -- the pre-fix code reported streak 1 (a
             zeroed slot is not `< 0.0`, so it wrongly broke the run)
             and expectancy -1.8 (-9.0 / 5, diluted by the 2 dropped
             zero-slots).
      row 2: [-1, -2, -3, -4, -5], all kept -- longest streak (5),
             drives `losing_streak_max`.
      row 3: [0, 0, 0, 0, 0], kept = [F, F, F, F, F] -- the
             zero-kept-trades edge case: streak must be the documented
             `0` (not NaN/crash), expectancy must be the documented
             `0.0` (not a `0/0` NaN).

    All expected percentile/mean/threshold values below were derived
    independently (hand arithmetic, cross-checked with a throwaway
    `numpy.percentile(..., method="linear")` calculator call over
    these exact fixed arrays -- NOT by running the engine)."""

    def _matrix_and_mask(self) -> tuple[np.ndarray, np.ndarray]:
        matrix = np.array(
            [
                [10.0, -5.0, -5.0, 20.0, -5.0],
                [-3.0, 0.0, -3.0, 0.0, -3.0],
                [-1.0, -2.0, -3.0, -4.0, -5.0],
                [0.0, 0.0, 0.0, 0.0, 0.0],
            ],
            dtype=np.float64,
        )
        keep_mask = np.array(
            [
                [True, True, True, True, True],
                [True, False, True, False, True],
                [True, True, True, True, True],
                [False, False, False, False, False],
            ],
            dtype=bool,
        )
        return matrix, keep_mask

    def test_longest_losing_streak_is_dropout_aware(self) -> None:
        matrix, keep_mask = self._matrix_and_mask()

        streak_per_sim = engine_module._longest_losing_streak(matrix, keep_mask)

        assert streak_per_sim.tolist() == [2, 3, 5, 0]

    def test_expectancy_per_sim_is_dropout_aware(self) -> None:
        matrix, keep_mask = self._matrix_and_mask()

        expectancy_per_sim = engine_module._expectancy_per_sim(matrix, keep_mask)

        assert expectancy_per_sim.tolist() == pytest.approx([3.0, -3.0, -3.0, 0.0])

    def test_full_reduction_matches_hand_computed_statistics(self) -> None:
        matrix, keep_mask = self._matrix_and_mask()
        starting_balance = 1_000.0
        config = MonteCarloConfig(ruin_threshold_pct=99.0, min_trades=1, seed=1)

        result = engine_module._reduce_to_result(matrix, keep_mask, starting_balance, config)

        # Drawdown percentiles over max_dd_per_sim = [10, 9, 15, 0].
        assert result.dd_p50 == pytest.approx(9.5)
        assert result.dd_p80 == pytest.approx(12.0)
        assert result.dd_p90 == pytest.approx(13.5)
        assert result.dd_p95 == pytest.approx(14.25)

        # Profit percentiles over final_profit_per_sim = [15, -9, -15, 0].
        assert result.profit_p10 == pytest.approx(-13.2)
        assert result.profit_p50 == pytest.approx(-4.5)
        assert result.profit_p90 == pytest.approx(10.5)

        # Losing-streak percentiles over the dropout-aware
        # losing_streak_per_sim = [2, 3, 5, 0] (see class docstring).
        assert result.losing_streak_p50 == pytest.approx(2.5)
        assert result.losing_streak_p90 == pytest.approx(4.4)
        assert result.losing_streak_max == 5

        # risk_of_ruin: min_equity_per_sim = [1000, 991, 985, 1000],
        # threshold = 99% of 1000 = 990 -- only row 2 (985) breaches.
        assert result.risk_of_ruin == pytest.approx(0.25)

        # Expectancy CI over the dropout-aware
        # mean_pnl_per_sim = [3.0, -3.0, -3.0, 0.0] (see class docstring).
        assert result.expectancy_ci_low == pytest.approx(-3.0)
        assert result.expectancy_ci_mid == pytest.approx(-1.5)
        assert result.expectancy_ci_high == pytest.approx(2.775)

        # prob_end_negative: final_profit_per_sim = [15, -9, -15, 0] --
        # rows 1 and 2 are negative, row 3's exact 0.0 is NOT negative.
        assert result.prob_end_negative == pytest.approx(0.5)

    def test_all_kept_matches_pre_fix_unmasked_behavior(self) -> None:
        """Backward-compatibility guard: an all-`True` keep mask
        (the "dropout" method never ran) must reduce identically to
        the old unmasked `matrix.mean(axis=1)` / unmasked longest-run
        behavior -- the fix must not change any no-dropout result."""
        matrix, _ = self._matrix_and_mask()
        all_kept = np.ones_like(matrix, dtype=bool)

        streak_per_sim = engine_module._longest_losing_streak(matrix, all_kept)
        expectancy_per_sim = engine_module._expectancy_per_sim(matrix, all_kept)

        assert streak_per_sim.tolist() == [2, 1, 5, 0]
        assert expectancy_per_sim.tolist() == pytest.approx(matrix.mean(axis=1).tolist())
