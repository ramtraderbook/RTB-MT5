"""Per-simulation metric distribution of one Monte Carlo run (T4.2).

Computed from the SAME matrix, keep mask, equity curve, drawdown and losing
streak `rtb.robustness.engine._reduce_to_result()` already produces: no new
random draw, no MT5 run, no change to any existing scalar, gate or verdict.

Definitions, per simulation (row) and before any quantile:

- `net_profit` = final balance - initial capital; `net_profit_pct` = 100 x
  that / initial capital.
- `max_drawdown` = the existing peak-to-trough drop of the balance path;
  `max_drawdown_pct` = 100 x that / INITIAL capital (the risk policy's basis),
  not the peak-relative percentage some tools print.
- `profit_factor` = sum of positive kept results / |sum of negative kept
  results|; undefined without a losing kept trade.
- `win_rate_pct` = 100 x kept wins / kept trades. A kept breakeven counts in
  the denominator and never as a win; a dropped trade counts in neither.
- `return_to_drawdown` = net profit / max drawdown; undefined at zero drawdown.
- `max_losing_streak` / `expectancy`: the engine's existing kept-trade
  reductions, undefined (not 0) for a row that kept no trade.
- `stagnation` = the longest run of trade SLOTS without a strictly new balance
  high, dropped slots included as flat steps. Its unit is trade slots of the
  simulated sequence; it is never a calendar duration.

Undefined samples are counted with their reason and excluded from that
metric's quantiles, so every quantile is conditional on its defined samples.
Nothing is ever stored as NaN, infinity or a substituted zero.

`original` applies the same definitions once to the bound, unshuffled,
pre-stress trade sequence with every trade kept.
"""

from __future__ import annotations

from collections.abc import Sequence

import numpy as np

from rtb.reports_root import (
    DISTRIBUTION_LEVELS,
    DISTRIBUTION_METRICS,
    MONTE_CARLO_DISTRIBUTION_VERSION,
    validate_monte_carlo_distribution,
)

__all__ = ["summarize_distribution"]

_NO_KEPT = "no_kept_trades"
_NO_LOSSES = "no_losing_trades"
_ZERO_DRAWDOWN = "zero_drawdown"


def _stagnation(equity: np.ndarray, running_peak: np.ndarray) -> np.ndarray:
    """Longest run of slots whose balance is not a strictly new high."""
    n_rows, steps = equity.shape
    run = np.zeros(n_rows, dtype=np.int64)
    longest = np.zeros(n_rows, dtype=np.int64)
    for col in range(1, steps):
        new_high = equity[:, col] > running_peak[:, col - 1]
        run = np.where(new_high, 0, run + 1)
        longest = np.maximum(longest, run)
    return longest


def _per_simulation(
    matrix: np.ndarray,
    keep_mask: np.ndarray,
    equity: np.ndarray,
    running_peak: np.ndarray,
    max_drawdown: np.ndarray,
    losing_streak: np.ndarray,
    starting_balance: float,
) -> dict[str, tuple[np.ndarray, np.ndarray]]:
    """`name -> (values, reason_codes)`; reason code "" marks a defined value."""
    kept = keep_mask.sum(axis=1)
    kept_values = np.where(keep_mask, matrix, 0.0)
    positive = np.where(keep_mask & (matrix > 0.0), matrix, 0.0).sum(axis=1)
    negative = -np.where(keep_mask & (matrix < 0.0), matrix, 0.0).sum(axis=1)
    wins = (keep_mask & (matrix > 0.0)).sum(axis=1)
    net = equity[:, -1] - starting_balance

    defined = np.full(matrix.shape[0], "", dtype=object)
    no_kept = np.where(kept == 0, _NO_KEPT, "").astype(object)
    pf_reason = np.where(kept == 0, _NO_KEPT, np.where(negative == 0.0, _NO_LOSSES, ""))
    dd_reason = np.where(max_drawdown == 0.0, _ZERO_DRAWDOWN, "").astype(object)

    def safe_divide(numerator: np.ndarray, denominator: np.ndarray, ok: np.ndarray) -> np.ndarray:
        return np.divide(
            numerator, denominator, out=np.zeros_like(numerator, dtype=np.float64), where=ok
        )

    has_kept = kept > 0
    return {
        "net_profit": (net, defined),
        "net_profit_pct": (100.0 * net / starting_balance, defined),
        "max_drawdown": (max_drawdown, defined),
        "max_drawdown_pct": (100.0 * max_drawdown / starting_balance, defined),
        "profit_factor": (
            safe_divide(positive, negative, pf_reason == ""),
            pf_reason.astype(object),
        ),
        "win_rate_pct": (100.0 * safe_divide(wins.astype(np.float64), kept, has_kept), no_kept),
        "return_to_drawdown": (safe_divide(net, max_drawdown, dd_reason == ""), dd_reason),
        "max_losing_streak": (losing_streak.astype(np.float64), no_kept),
        "expectancy": (safe_divide(kept_values.sum(axis=1), kept, has_kept), no_kept),
        "stagnation": (_stagnation(equity, running_peak).astype(np.float64), defined),
    }


def _sequence_reductions(row: np.ndarray, starting_balance: float):
    """Equity, peak, drawdown and kept losing streak of one fully kept row."""
    equity = starting_balance + np.concatenate([[0.0], np.cumsum(row)])[np.newaxis, :]
    peak = np.maximum.accumulate(equity, axis=1)
    drawdown = (peak - equity).max(axis=1)
    streak = run = 0
    for value in row:
        run = run + 1 if value < 0.0 else 0
        streak = max(streak, run)
    return equity, peak, drawdown, np.array([streak], dtype=np.int64)


def summarize_distribution(
    matrix: np.ndarray,
    keep_mask: np.ndarray,
    *,
    equity: np.ndarray,
    running_peak: np.ndarray,
    max_drawdown: np.ndarray,
    losing_streak: np.ndarray,
    starting_balance: float,
    original_net_pnl: Sequence[float],
) -> dict[str, object]:
    """The validated version-1 distribution document for one run."""
    n_simulations = matrix.shape[0]
    per_sim = _per_simulation(
        matrix, keep_mask, equity, running_peak, max_drawdown, losing_streak, starting_balance
    )
    original_row = np.asarray(tuple(original_net_pnl), dtype=np.float64)
    o_equity, o_peak, o_drawdown, o_streak = _sequence_reductions(original_row, starting_balance)
    original = _per_simulation(
        original_row[np.newaxis, :],
        np.ones((1, original_row.shape[0]), dtype=bool),
        o_equity,
        o_peak,
        o_drawdown,
        o_streak,
        starting_balance,
    )
    metrics: list[dict[str, object]] = []
    for name, unit, tail in DISTRIBUTION_METRICS:
        values, reasons = per_sim[name]
        defined_mask = reasons == ""
        sample = values[defined_mask]
        if sample.size:
            percentiles = [
                100 - level if tail == "lower" else level for level in DISTRIBUTION_LEVELS
            ]
            quantiles = [
                float(value) for value in np.percentile(sample, percentiles, method="linear")
            ]
            worst = float(sample.min() if tail == "lower" else sample.max())
        else:
            quantiles = [None] * len(DISTRIBUTION_LEVELS)
            worst = None
        counted: dict[str, int] = {}
        for reason in reasons[~defined_mask]:
            counted[str(reason)] = counted.get(str(reason), 0) + 1
        original_values, original_reasons = original[name]
        original_reason = str(original_reasons[0])
        metrics.append(
            {
                "name": name,
                "unit": unit,
                "tail": tail,
                "original": float(original_values[0]) if original_reason == "" else None,
                "original_unavailable_reason": original_reason or None,
                "quantiles": quantiles,
                "worst_observed": worst,
                "evaluated": int(n_simulations),
                "defined": int(sample.size),
                "unavailable": int(n_simulations - sample.size),
                "unavailable_reasons": dict(sorted(counted.items())),
            }
        )
    return validate_monte_carlo_distribution(
        {
            "version": MONTE_CARLO_DISTRIBUTION_VERSION,
            "levels": list(DISTRIBUTION_LEVELS),
            "capital": {"amount": float(starting_balance), "basis": "initial_capital"},
            "metrics": metrics,
        }
    )
