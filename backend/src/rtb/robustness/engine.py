"""Seeded Monte-Carlo resampling engine (Phase 5 slice 1, task 3.2-3.3).

`run_monte_carlo()` is a pure function of `(series, config)`: ONE
`numpy.random.Generator(numpy.random.PCG64(config.seed))` drives EVERY
random draw for the whole run, one vectorized `(n_simulations, T)`
call per enabled method, applied in the EXACT order `config.methods`
lists them (design decision "Randomness = ONE ... Generator ...;
methods drawn in FIXED order"; "Shared-stream draw order is the
determinism contract"). Same `series` + `config` (same `seed`) ALWAYS
produces byte-identical `MonteCarloResult.to_json()` output within a
pinned numpy version (spec `monte-carlo-robustness`, requirement "Full
Determinism From Seed, Deals, and Config") -- the golden fixture in
`test_robustness_golden.py` is the guard against numpy version drift
shifting percentile-interpolation or RNG-stream bytes.

Method semantics (spec `monte-carlo-robustness`, requirement "Four
Resampling Methods With Defined Semantics"):
- `"cost"` -- subtracts `per_trade_cost + Uniform(0, slippage_max)`
  from every trade, BEFORE any reordering/resampling/dropout in the
  DEFAULT method order. For a REORDERED `config.methods` tuple where
  "dropout" runs before "cost" (FIX 6), `_apply_cost()` receives the
  existing `keep_mask` and skips the perturbation at every already-
  dropped slot, so a dropped trade stays an EXACT flat `0.0` step
  regardless of where "cost" sits in the declared order -- see
  `_apply_cost()`'s own docstring.
- `"reorder"` -- a random permutation per simulation row, preserving
  the exact trade multiset (same sum, same sorted values).
- `"bootstrap"` -- resample-with-replacement to the SAME length `T`;
  a trade may recur within one simulation row.
- `"dropout"` -- zeroes each trade's contribution independently with
  probability `config.dropout_rate` (simulates a trade never having
  been taken). A dropped trade is a zero-P&L (flat) step on the
  EQUITY/drawdown/risk-of-ruin curve -- that path is unchanged by the
  fix below. For `losing_streak` and `expectancy`, a dropped trade is
  instead REMOVED from the sequence (Judgment Day fix): it neither
  counts as a loss (which would wrongly BREAK a losing run) nor
  dilutes the expectancy average by padding the denominator with a
  0.0 that was never really "no trade" in expectancy terms -- see
  `_KEPT_ONLY_REDUCTIONS_NOTE` below and `_longest_losing_streak()` /
  `_expectancy_per_sim()`.

Reduction: the equity curve is `starting_balance + cumsum(matrix,
axis=1)`, prefixed with the starting point itself so the very first
"peak" candidate is `starting_balance`. Max-drawdown is `peak - equity`
via `np.maximum.accumulate`; `risk_of_ruin` is the fraction of
simulations whose MINIMUM equity ever breaches
`config.ruin_threshold_pct` of `starting_balance`. Every percentile
reduction pins `method="linear"` explicitly (design decision "to pin
bytes across numpy versions"); the percentile LEVELS themselves are
named module constants below, not inline literals -- `_DRAWDOWN_
PERCENTILES` includes `90.0`, which `rtb.campaign.montecarlo_gate`'s
`default_monte_carlo_criterion()` reads back out as `result.dd_p90`;
do not change that numeric level without updating the gate's default
criterion in lockstep.
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
import math
from collections.abc import Sequence

import numpy as np

from rtb.robustness.config import MonteCarloConfig
from rtb.robustness.costs import CONVERSION_LIMITATIONS, COST_STRESS_LIMITATIONS
from rtb.robustness.distribution import summarize_distribution
from rtb.robustness.errors import RobustnessError
from rtb.robustness.input import PnLSeries
from rtb.robustness.models import (
    MAX_REPRESENTATIVE_PATHS,
    MAX_VISUALIZATION_STEPS,
    MIN_REPRESENTATIVE_PATHS,
    VISUALIZATION_PERCENTILES,
    MonteCarloResult,
    MonteCarloVisualizationV1,
    RepresentativePathV1,
    VisualizationProvenanceV1,
)
from rtb.serialization import monte_carlo_provenance_json

__all__ = ["run_monte_carlo", "run_monte_carlo_with_visualization"]

_VISUALIZATION_ENGINE_VERSION = "rtb-monte-carlo-v1"

# Named percentile levels (nit fix) -- see module docstring for the
# `_DRAWDOWN_PERCENTILES` / gate-default coupling note.
_DRAWDOWN_PERCENTILES = (50.0, 80.0, 90.0, 95.0)
_PROFIT_PERCENTILES = (10.0, 50.0, 90.0)
_LOSING_STREAK_PERCENTILES = (50.0, 90.0)
_EXPECTANCY_CI_PERCENTILES = (2.5, 50.0, 97.5)

# `_KEPT_ONLY_REDUCTIONS_NOTE`: the documented, deterministic values
# used for `losing_streak` / `expectancy` on a simulation row whose
# every trade was dropped (zero kept trades) -- no NaN, no crash. A
# fully-dropped row contributes NO losing run (streak 0) and no
# expectancy signal (0.0), rather than an undefined average.
_EMPTY_ROW_STREAK = 0
_EMPTY_ROW_EXPECTANCY = 0.0

_COST_STRESS_STREAM = 1
"""Spawn key of the separate generator a declared cost stress draws from.
Keeping those draws OFF the shared generator leaves every reorder, bootstrap
and dropout draw identical for the same seed, so for the same draws a declared
additional adverse cost can only lower each simulated trade."""


def run_monte_carlo(series: PnLSeries, config: MonteCarloConfig) -> MonteCarloResult:
    """Run `config.n_simulations` seeded resamples of `series.net_pnl`
    and reduce them to a `MonteCarloResult`.

    Raises `ValueError` if `config.seed` is `None` -- the determinism
    contract requires an explicit, resolved seed at call time (derive
    one with `rtb.robustness.input.derive_seed()` or set it directly).
    """
    matrix, keep_mask = _simulate_matrix(series, config)
    return _with_cost_stress(
        _reduce_to_result(
            matrix, keep_mask, series.starting_balance, config,
            original_net_pnl=series.net_pnl,
        ),
        series,
        config,
    )


def _with_cost_stress(
    result: MonteCarloResult, series: PnLSeries, config: MonteCarloConfig
) -> MonteCarloResult:
    """Retain the declaration, bound instrument facts, coverage and model
    limitations on a stressed result; an unstressed result is returned as-is."""
    if config.cost_stress is None:
        return result
    exposure = series.cost_exposure
    assert exposure is not None  # checked before simulation
    converted = exposure.conversion is not None
    summary = {
        "model": "additional_adverse_cost_v2" if converted else "additional_adverse_cost_v1",
        "declaration": config.cost_stress.document(),
        "instrument": exposure.facts.document(),
        "coverage": {
            "trades": len(series.net_pnl),
            "covered_trades": len(exposure.charge_nights),
            "charged_trades": sum(1 for nights in exposure.charge_nights if nights > 0),
            "total_charge_nights": sum(exposure.charge_nights),
            "total_lot_charge_nights": math.fsum(exposure.swap_lot_charge_nights),
        },
        "limitations": list(COST_STRESS_LIMITATIONS)
        + (list(CONVERSION_LIMITATIONS) if converted else []),
    }
    # Only a converted stress carries this block, so v1 records keep their bytes.
    if converted:
        summary["conversion"] = exposure.conversion.summary()  # type: ignore[union-attr]
    return dataclasses.replace(result, cost_stress=summary)


def _require_cost_exposure(series: PnLSeries, config: MonteCarloConfig) -> None:
    exposure = series.cost_exposure
    if config.cost_stress is None:
        if exposure is not None:
            raise RobustnessError(
                "the series carries cost exposure but the config declares no cost_stress"
            )
        return
    if exposure is None:
        raise RobustnessError(
            "the config declares a cost_stress but the series carries no bound exposure; "
            "build it with extract_pnl_series(..., cost_facts=...)"
        )
    t = len(series.net_pnl)
    if len(exposure.spread_cash_per_point) != t or len(exposure.swap_lot_charge_nights) != t:
        raise RobustnessError("the bound cost exposure is not aligned with the trade series")


def _simulate_matrix(series: PnLSeries, config: MonteCarloConfig) -> tuple[np.ndarray, np.ndarray]:
    if config.seed is None:
        raise ValueError(
            "MonteCarloConfig.seed must be set before running the engine -- "
            "derive one with rtb.robustness.input.derive_seed() or set it explicitly"
        )
    _require_cost_exposure(series, config)
    rng = np.random.Generator(np.random.PCG64(config.seed))
    n = config.n_simulations
    base = np.asarray(series.net_pnl, dtype=np.float64)

    matrix: np.ndarray = base
    # `keep_mask` stays `None` until "dropout" first runs -- at that
    # point it is created at the matrix's current `(n, T)` shape and
    # carried forward (permuted/resampled in lockstep with `matrix`)
    # by any LATER "reorder"/"bootstrap" step, so `losing_streak`/
    # `expectancy` reduction always sees a mask that lines up with the
    # exact trade positions in the final `matrix`, regardless of where
    # "dropout" sits in `config.methods`.
    keep_mask: np.ndarray | None = None
    for method in config.methods:
        if method == "cost":
            matrix = _apply_cost(matrix, config, rng, n, keep_mask, series)
        elif method == "reorder":
            matrix, keep_mask = _apply_reorder(matrix, keep_mask, rng, n)
        elif method == "bootstrap":
            matrix, keep_mask = _apply_bootstrap(matrix, keep_mask, rng, n)
        elif method == "dropout":
            matrix, keep_mask = _apply_dropout(matrix, keep_mask, config, rng, n)
        else:
            raise ValueError(f"unknown Monte Carlo method {method!r}")

    matrix = _ensure_matrix(matrix, n)
    if keep_mask is None:
        # No "dropout" step ran -- every trade in every simulation was
        # kept, matching the pre-fix behavior exactly (backward
        # compatible: `losing_streak`/`expectancy` reduce over the
        # full row, identical to `matrix.mean(axis=1)` and the
        # unmasked longest-run before this fix).
        keep_mask = np.ones_like(matrix, dtype=bool)

    return matrix, keep_mask


def run_monte_carlo_with_visualization(
    series: PnLSeries, config: MonteCarloConfig
) -> tuple[MonteCarloResult, MonteCarloVisualizationV1]:
    """Return unchanged aggregates and bounded evidence from the same matrix."""
    if config.n_simulations < MIN_REPRESENTATIVE_PATHS:
        raise RobustnessError("Monte Carlo visualization requires at least 20 simulations")
    visualization_steps = len(series.net_pnl) + 1
    if visualization_steps > MAX_VISUALIZATION_STEPS:
        raise RobustnessError(
            "Monte Carlo visualization requires at most "
            f"{MAX_VISUALIZATION_STEPS - 1} trades ({MAX_VISUALIZATION_STEPS} balance steps "
            "including the initial balance)"
        )
    if not np.isfinite(series.starting_balance) or not np.all(np.isfinite(series.net_pnl)):
        raise RobustnessError("Monte Carlo visualization input must contain only finite values")
    matrix, keep_mask = _simulate_matrix(series, config)
    result = _with_cost_stress(
        _reduce_to_result(
            matrix, keep_mask, series.starting_balance, config,
            original_net_pnl=series.net_pnl,
        ),
        series,
        config,
    )
    equity = series.starting_balance + np.c_[np.zeros(matrix.shape[0]), np.cumsum(matrix, axis=1)]
    observed = series.starting_balance + np.r_[0.0, np.cumsum(np.asarray(series.net_pnl))]
    percentiles = np.percentile(equity, VISUALIZATION_PERCENTILES, axis=0, method="linear")
    assert config.seed is not None
    artifact = MonteCarloVisualizationV1(
        schema_version=1,
        step_axis=tuple(range(equity.shape[1])),
        unit="account_currency_balance",
        observed=tuple(float(v) for v in observed),
        percentile_curves=tuple(tuple(float(v) for v in row) for row in percentiles),
        representative_paths=_representative_paths(equity),
        provenance=VisualizationProvenanceV1(
            seed=config.seed,
            config_json=monte_carlo_provenance_json(config),
            input_sha256=pnl_series_sha256(series),
            engine_version=_VISUALIZATION_ENGINE_VERSION,
            numpy_version=np.__version__,
        ),
    )
    return result, artifact


def _representative_paths(equity: np.ndarray) -> tuple[RepresentativePathV1, ...]:
    n = equity.shape[0]
    ranks = tuple(
        dict.fromkeys(int(v) for v in np.rint(np.linspace(0, n - 1, MAX_REPRESENTATIVE_PATHS)))
    )
    order = np.lexsort((np.arange(n), equity[:, -1]))
    return tuple(
        RepresentativePathV1(
            rank=rank,
            simulation_index=int(order[rank]),
            values=tuple(float(v) for v in equity[order[rank]]),
        )
        for rank in ranks
    )


def canonical_pnl_series_json(series: PnLSeries) -> str:
    document: dict[str, object] = {
        "net_pnl": list(series.net_pnl),
        "starting_balance": series.starting_balance,
    }
    # Bound cost exposure is part of the input identity; absent, the bytes
    # (and every persisted input hash) are exactly the legacy ones.
    if series.cost_exposure is not None:
        document["cost_exposure"] = series.cost_exposure.document()
    return json.dumps(
        document,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    )


def pnl_series_sha256(series: PnLSeries) -> str:
    return hashlib.sha256(canonical_pnl_series_json(series).encode()).hexdigest()


def _ensure_matrix(values: np.ndarray, n: int) -> np.ndarray:
    """Tile a still-1D `(T,)` array into an `(n, T)` matrix -- a
    no-op once any earlier method has already produced a 2D matrix."""
    return values if values.ndim == 2 else np.tile(values, (n, 1))


def _apply_cost(
    matrix: np.ndarray,
    config: MonteCarloConfig,
    rng: np.random.Generator,
    n: int,
    keep_mask: np.ndarray | None = None,
    series: PnLSeries | None = None,
) -> np.ndarray:
    """Additive per-trade cost/slippage perturbation, subtracted
    BEFORE reordering/resampling/dropout (spec requirement "additive
    cost/slippage perturbation ... applied BEFORE reordering/
    resampling/dropout").

    `keep_mask` (FIX 6, reorder cost-after-dropout semantic edge):
    when a `config.methods` tuple is REORDERED so that "dropout" runs
    BEFORE "cost" (never the default order -- see module docstring),
    `keep_mask` already exists at this point and marks which slots were
    already zeroed by that earlier dropout pass. Without this, a
    dropped (flat `0.0`) slot would be perturbed by cost/slippage here
    and become a small NONZERO value, silently breaking the documented
    "a dropped trade is a flat 0.0 step" invariant for reordered method
    tuples. The perturbation is therefore zeroed at every `~keep_mask`
    slot, via `np.where`, so an already-dropped slot stays EXACTLY
    `0.0` after this call too. `keep_mask=None` (the default, and
    always the case for the DEFAULT method order, where "cost" runs
    FIRST before any dropout could exist) applies the perturbation to
    every slot unchanged -- byte-identical to the pre-fix behavior."""
    shape = matrix.shape if matrix.ndim == 2 else (n, matrix.shape[-1])
    perturbation = config.per_trade_cost + rng.uniform(0.0, max(config.slippage_max, 0.0), shape)
    if config.cost_stress is not None:
        # Config validation guarantees this step precedes reorder/bootstrap,
        # so column j is still trade j and its exposure applies to it.
        perturbation = perturbation + _cost_stress_draws(series, config, shape)
    if keep_mask is not None:
        tiled = _ensure_matrix(matrix, n)
        perturbation = np.where(keep_mask, perturbation, 0.0)
        return tiled - perturbation
    return matrix - perturbation


def _cost_stress_draws(
    series: PnLSeries | None, config: MonteCarloConfig, shape: tuple[int, ...]
) -> np.ndarray:
    """Per-simulation, per-trade declared additional adverse cost (>= 0).

    One uniform draw in each declared range, multiplied by the trade's
    precomputed exposure: extra spread points x cash per point, plus extra
    swap per lot-night x lot charge-nights. Drawn from a separate generator
    (`_COST_STRESS_STREAM`)."""
    assert series is not None and series.cost_exposure is not None
    assert config.cost_stress is not None and config.seed is not None
    stress = config.cost_stress
    exposure = series.cost_exposure
    rng = np.random.Generator(
        np.random.PCG64(np.random.SeedSequence(config.seed, spawn_key=(_COST_STRESS_STREAM,)))
    )
    spread = rng.uniform(stress.spread_extra_points_min, stress.spread_extra_points_max, shape)
    swap = rng.uniform(
        stress.swap_extra_per_lot_night_min, stress.swap_extra_per_lot_night_max, shape
    )
    return spread * np.asarray(exposure.spread_cash_per_point) + swap * np.asarray(
        exposure.swap_lot_charge_nights
    )


def _apply_reorder(
    matrix: np.ndarray, keep_mask: np.ndarray | None, rng: np.random.Generator, n: int
) -> tuple[np.ndarray, np.ndarray | None]:
    """Random permutation per simulation row -- preserves the exact
    trade multiset (spec scenario "reorder preserves multiset").

    Draws the permutation as explicit per-row INDICES via
    `rng.permuted()` on a plain index array rather than shuffling
    `matrix`'s values directly -- `Generator.permuted()`'s Fisher-Yates
    shuffle consumes randomness based on the axis length only, never
    the array's dtype/values, so this produces byte-identical `matrix`
    output to the old direct-shuffle call while ALSO letting an
    already-existing `keep_mask` (an earlier "dropout" step ran first
    in `config.methods`) be carried along with the exact same
    permutation, via `np.take_along_axis`, at zero extra RNG draws."""
    tiled = _ensure_matrix(matrix, n)
    t = tiled.shape[1]
    index_grid = np.tile(np.arange(t), (n, 1))
    permuted_index = rng.permuted(index_grid, axis=1)
    reordered = np.take_along_axis(tiled, permuted_index, axis=1)
    reordered_mask = (
        None if keep_mask is None else np.take_along_axis(keep_mask, permuted_index, axis=1)
    )
    return reordered, reordered_mask


def _apply_bootstrap(
    matrix: np.ndarray, keep_mask: np.ndarray | None, rng: np.random.Generator, n: int
) -> tuple[np.ndarray, np.ndarray | None]:
    """Resample-with-replacement to the same length `T`, independently
    per simulation row -- repeats allowed (spec scenario "bootstrap
    allows repeats"). Reuses the SAME drawn `indices` to also gather
    `keep_mask` (when one already exists from an earlier "dropout"
    step), at zero extra RNG draws."""
    tiled = _ensure_matrix(matrix, n)
    t = tiled.shape[1]
    indices = rng.integers(0, t, size=(n, t))
    resampled = np.take_along_axis(tiled, indices, axis=1)
    resampled_mask = None if keep_mask is None else np.take_along_axis(keep_mask, indices, axis=1)
    return resampled, resampled_mask


def _apply_dropout(
    matrix: np.ndarray,
    keep_mask: np.ndarray | None,
    config: MonteCarloConfig,
    rng: np.random.Generator,
    n: int,
) -> tuple[np.ndarray, np.ndarray]:
    """Zero out each trade's contribution independently with
    probability `config.dropout_rate` -- reduces the row's active
    count (spec scenario "dropout reduces count"). The EQUITY/
    drawdown/risk-of-ruin path deliberately still sees the dropped
    trade as a flat (`0.0`) step -- that is correct "trade not taken"
    behavior on an equity curve, unchanged by this fix. Also returns
    the boolean KEEP mask (Judgment Day fix) so `losing_streak`/
    `expectancy` reduction can treat a dropped trade as REMOVED from
    the sequence instead: neither breaking a losing run (a zeroed
    entry is not `< 0.0`) nor diluting the expectancy average's
    denominator with a slot that was never a real "flat" trade for
    expectancy purposes.

    If `keep_mask` already exists (an earlier "dropout" step ran
    first in `config.methods`), the two masks are combined with a
    logical AND -- a trade dropped by either pass stays dropped."""
    tiled = _ensure_matrix(matrix, n)
    keep = rng.random(tiled.shape) >= config.dropout_rate
    if keep_mask is not None:
        keep = keep & keep_mask
    return np.where(keep, tiled, 0.0), keep


def _longest_losing_streak(matrix: np.ndarray, keep_mask: np.ndarray) -> np.ndarray:
    """Longest run of consecutive KEPT losing trades per row (Judgment
    Day fix). A dropped trade (`keep_mask` `False`) is skipped --
    treated as absent from the sequence -- so it neither extends nor
    breaks a run in progress; the running length simply carries
    forward unchanged across it. A row with zero kept trades has no
    losing run at all: `_EMPTY_ROW_STREAK` (`0`), never `NaN`."""
    n_rows, t = matrix.shape
    losing = matrix < 0.0
    run_lengths = np.zeros((n_rows, t), dtype=np.int64)
    prev = np.full(n_rows, _EMPTY_ROW_STREAK, dtype=np.int64)
    for col in range(t):
        kept_col = keep_mask[:, col]
        losing_col = losing[:, col]
        extended = prev + 1
        run_lengths[:, col] = np.select(
            [kept_col & losing_col, kept_col & ~losing_col, ~kept_col],
            [extended, np.zeros(n_rows, dtype=np.int64), prev],
        )
        prev = run_lengths[:, col]
    return run_lengths.max(axis=1)


def _expectancy_per_sim(matrix: np.ndarray, keep_mask: np.ndarray) -> np.ndarray:
    """Mean trade P&L per simulation row, over KEPT trades only
    (Judgment Day fix) -- a dropped trade no longer dilutes the
    average toward zero by padding a full-width `T` denominator with
    a P&L-`0.0` slot that was never a real "flat" trade for
    expectancy purposes. A row with zero kept trades gets the
    documented `_EMPTY_ROW_EXPECTANCY` (`0.0`) contribution instead of
    a `0/0` `NaN`."""
    kept_count = keep_mask.sum(axis=1)
    kept_sum = np.where(keep_mask, matrix, 0.0).sum(axis=1)
    return np.divide(
        kept_sum,
        kept_count,
        out=np.full(kept_sum.shape, _EMPTY_ROW_EXPECTANCY, dtype=np.float64),
        where=kept_count > 0,
    )


def _reduce_to_result(
    matrix: np.ndarray,
    keep_mask: np.ndarray,
    starting_balance: float,
    config: MonteCarloConfig,
    *,
    original_net_pnl: Sequence[float] | None = None,
) -> MonteCarloResult:
    """Reduce one simulation matrix to the persisted result.

    `original_net_pnl` (the bound, unshuffled, pre-stress sequence) enables
    the T4.2 `distribution` summary, computed from the SAME equity, drawdown
    and streak arrays below; every existing scalar is unchanged by it."""
    n = matrix.shape[0]
    zeros_column = np.zeros((n, 1), dtype=np.float64)
    # Equity/drawdown/risk-of-ruin: unchanged by the dropout fix --
    # `matrix` already carries dropped trades as `0.0` flat steps.
    equity = starting_balance + np.concatenate([zeros_column, np.cumsum(matrix, axis=1)], axis=1)

    running_peak = np.maximum.accumulate(equity, axis=1)
    drawdown = running_peak - equity
    max_dd_per_sim = drawdown.max(axis=1)

    final_profit_per_sim = equity[:, -1] - starting_balance
    min_equity_per_sim = equity.min(axis=1)

    # `losing_streak` / `expectancy`: KEPT trades only (Judgment Day
    # fix) -- see `_longest_losing_streak()` / `_expectancy_per_sim()`.
    losing_streak_per_sim = _longest_losing_streak(matrix, keep_mask)
    mean_pnl_per_sim = _expectancy_per_sim(matrix, keep_mask)

    ruin_threshold = (config.ruin_threshold_pct / 100.0) * starting_balance
    risk_of_ruin = float(np.mean(min_equity_per_sim <= ruin_threshold))
    prob_end_negative = float(np.mean(final_profit_per_sim < 0.0))

    dd_p50, dd_p80, dd_p90, dd_p95 = (
        float(v)
        for v in np.percentile(max_dd_per_sim, list(_DRAWDOWN_PERCENTILES), method="linear")
    )
    profit_p10, profit_p50, profit_p90 = (
        float(v)
        for v in np.percentile(final_profit_per_sim, list(_PROFIT_PERCENTILES), method="linear")
    )
    streak_p50, streak_p90 = (
        float(v)
        for v in np.percentile(
            losing_streak_per_sim, list(_LOSING_STREAK_PERCENTILES), method="linear"
        )
    )
    ci_low, ci_mid, ci_high = (
        float(v)
        for v in np.percentile(mean_pnl_per_sim, list(_EXPECTANCY_CI_PERCENTILES), method="linear")
    )

    assert config.seed is not None  # narrowed by run_monte_carlo()'s own guard

    return MonteCarloResult(
        n_simulations=n,
        seed=config.seed,
        methods=tuple(config.methods),
        starting_balance=float(starting_balance),
        dd_p50=dd_p50,
        dd_p80=dd_p80,
        dd_p90=dd_p90,
        dd_p95=dd_p95,
        profit_p10=profit_p10,
        profit_p50=profit_p50,
        profit_p90=profit_p90,
        losing_streak_p50=streak_p50,
        losing_streak_p90=streak_p90,
        losing_streak_max=int(losing_streak_per_sim.max()),
        risk_of_ruin=risk_of_ruin,
        expectancy_ci_low=ci_low,
        expectancy_ci_mid=ci_mid,
        expectancy_ci_high=ci_high,
        prob_end_negative=prob_end_negative,
        distribution=None
        if original_net_pnl is None
        else summarize_distribution(
            matrix,
            keep_mask,
            equity=equity,
            running_peak=running_peak,
            max_drawdown=max_dd_per_sim,
            losing_streak=losing_streak_per_sim,
            starting_balance=float(starting_balance),
            original_net_pnl=original_net_pnl,
        ),
    )
