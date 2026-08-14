"""Frozen, JSON-serializable walk-forward result models (change
`campaign-walk-forward`, PR1, task 1.3/3.3).

Mirrors `rtb.robustness.models`'s determinism discipline: fixed
`to_dict()` key order, compact `to_json()` (`separators=(",", ":")`,
no `sort_keys` -- the order is already fixed by `to_dict()`'s own
code) -- spec `walk-forward-robustness`, requirement "Deterministic
Orchestration Over Independently Deterministic Per-Fold Backtests"
("byte-identical aggregated results").

`build_walk_forward_result()` is the pure aggregation builder (design
decision 2, "Default stability criterion"): `total_net_profit` is the
sum of every fold's `net_profit`; `profitable_fold_fraction` is the
fraction of folds with `net_profit > 0`; `max_fold_profit_share` is the
DOMINANCE bound -- the single largest profitable fold's `net_profit`
divided by the sum of every POSITIVE fold `net_profit` -- with a `0.0`
sentinel when no fold is profitable (the `profitable_fold_fraction`
check already rejects that case, so the sentinel is never load-bearing
on its own); `worst_fold_net_profit` is the minimum fold `net_profit`.
"""

from __future__ import annotations

import json
from dataclasses import dataclass

from rtb.walkforward.errors import FoldWindowError

__all__ = [
    "FoldResult",
    "FoldWindow",
    "WalkForwardResult",
    "build_walk_forward_result",
]


@dataclass(frozen=True, slots=True)
class FoldWindow:
    """One generated in-sample fold window -- pure output of
    `rtb.walkforward.folds.generate_fold_windows()`. `from_date`/
    `to_date` are ISO `YYYY-MM-DD` calendar-date strings, inclusive on
    both ends."""

    index: int
    from_date: str
    to_date: str

    def to_dict(self) -> dict[str, object]:
        return {
            "index": self.index,
            "from_date": self.from_date,
            "to_date": self.to_date,
        }


@dataclass(frozen=True, slots=True)
class FoldResult:
    """One fold's backtest outcome -- derived from
    `rtb.tester.report.BacktestMetrics` plus the fold's own identity
    (`index`/`from_date`/`to_date`, carried over from the `FoldWindow`
    it was dispatched for)."""

    index: int
    from_date: str
    to_date: str
    net_profit: float
    profit_factor: float
    expected_payoff: float
    total_trades: int
    max_drawdown: float
    max_drawdown_percent: float

    def to_dict(self) -> dict[str, object]:
        return {
            "index": self.index,
            "from_date": self.from_date,
            "to_date": self.to_date,
            "net_profit": self.net_profit,
            "profit_factor": self.profit_factor,
            "expected_payoff": self.expected_payoff,
            "total_trades": self.total_trades,
            "max_drawdown": self.max_drawdown,
            "max_drawdown_percent": self.max_drawdown_percent,
        }


@dataclass(frozen=True, slots=True)
class WalkForwardResult:
    """The full aggregated walk-forward evaluation for one candidate --
    every fold window, every fold's backtest outcome, and the
    aggregate stability statistics the gate's criterion reads."""

    n_folds: int
    fold_windows: tuple[FoldWindow, ...]
    fold_results: tuple[FoldResult, ...]
    total_net_profit: float
    profitable_fold_fraction: float
    max_fold_profit_share: float
    worst_fold_net_profit: float

    @property
    def evidence_kind(self) -> str:
        """The historical disjoint-fold statistic is not true WFO authority."""
        return "temporal_stability"

    @property
    def satisfies_true_walk_forward(self) -> bool:
        return False

    def to_dict(self) -> dict[str, object]:
        return {
            "n_folds": self.n_folds,
            "fold_windows": [window.to_dict() for window in self.fold_windows],
            "fold_results": [result.to_dict() for result in self.fold_results],
            "total_net_profit": self.total_net_profit,
            "profitable_fold_fraction": self.profitable_fold_fraction,
            "max_fold_profit_share": self.max_fold_profit_share,
            "worst_fold_net_profit": self.worst_fold_net_profit,
        }

    def to_json(self) -> str:
        """Compact, deterministic JSON serialization (spec
        `walk-forward-robustness`, requirement "Byte-identical
        orchestration replay")."""
        return json.dumps(self.to_dict(), separators=(",", ":"))


def build_walk_forward_result(
    fold_windows: tuple[FoldWindow, ...], fold_results: tuple[FoldResult, ...]
) -> WalkForwardResult:
    """Pure aggregation over `fold_results` (see module docstring for
    the exact formulas) -- no DB access, no clock/random reads. Callers
    (the runner) are responsible for ensuring `fold_results` is
    non-empty and fully populated before calling this.

    Raises `FoldWindowError` -- a typed, fail-closed error, NEVER a bare
    `ZeroDivisionError` -- if `fold_results` is empty (spec
    `walk-forward-robustness`, requirement "Degenerate fold input fails
    closed with a typed error"). `run_walk_forward()` already guards
    this at its own entry; this is the defensive second layer for any
    other caller of this pure aggregation function.

    Also raises `FoldWindowError` if `fold_windows` and `fold_results`
    do not have the same length (Judgment Day round-2 hardening,
    `campaign-walk-forward`): the two tuples MUST correspond fold-for-
    fold -- without this a caller could construct a `WalkForwardResult`
    with a confined-or-EMPTY `fold_windows` alongside a non-empty,
    OOS-crossing `fold_results`, which would evade
    `walk_forward_gate._validate_fold_confinement()`'s per-window check
    entirely while still persisting the OOS-crossing `fold_results`
    dates via `fold_metrics_json`. Requiring equal length makes that
    malformed shape unconstructable in the first place; the gate's own
    guard still validates `fold_results` dates directly too, as
    defense-in-depth.

    ALSO raises `FoldWindowError` (FIX 5a, walk-forward evidence
    integrity edges) if any `fold_windows[i]`/`fold_results[i]` pair
    disagrees on `index` OR `from_date`/`to_date` -- equal LENGTH alone
    (the round-2 hardening above) does not guarantee the two tuples
    correspond POSITIONALLY: a caller could still supply an
    equal-length `fold_results` tuple that has been silently reordered
    or re-labeled relative to its own `fold_windows`, which the gate's
    per-collection confinement check (each collection validated against
    the campaign's own bounds independently) would not by itself catch
    if both collections individually stayed confined. Requiring each
    pair's `index`/`from_date`/`to_date` to agree makes that
    positional-mismatch shape unconstructable too."""
    if not fold_results:
        raise FoldWindowError(
            "build_walk_forward_result() requires at least one FoldResult; got "
            "zero -- refusing to aggregate an empty fold set"
        )
    if len(fold_windows) != len(fold_results):
        raise FoldWindowError(
            f"build_walk_forward_result() requires fold_windows and fold_results "
            f"to correspond one-to-one; got {len(fold_windows)} fold window(s) and "
            f"{len(fold_results)} fold result(s) -- refusing to aggregate a "
            "structurally inconsistent fold set"
        )
    for window, result in zip(fold_windows, fold_results, strict=True):
        if (
            window.index != result.index
            or window.from_date != result.from_date
            or window.to_date != result.to_date
        ):
            raise FoldWindowError(
                f"build_walk_forward_result() requires fold_windows[i] and "
                f"fold_results[i] to agree on index/from_date/to_date at every "
                f"position; got fold window {window.index} "
                f"({window.from_date}..{window.to_date}) paired with fold result "
                f"{result.index} ({result.from_date}..{result.to_date}) -- refusing "
                "to aggregate a positionally inconsistent fold set (FIX 5a)"
            )

    total_net_profit = sum(result.net_profit for result in fold_results)
    profitable = [result for result in fold_results if result.net_profit > 0]
    profitable_fold_fraction = len(profitable) / len(fold_results)

    positive_profits = [result.net_profit for result in fold_results if result.net_profit > 0]
    max_fold_profit_share = (
        max(positive_profits) / sum(positive_profits) if positive_profits else 0.0
    )

    worst_fold_net_profit = min(result.net_profit for result in fold_results)

    return WalkForwardResult(
        n_folds=len(fold_results),
        fold_windows=fold_windows,
        fold_results=fold_results,
        total_net_profit=total_net_profit,
        profitable_fold_fraction=profitable_fold_fraction,
        max_fold_profit_share=max_fold_profit_share,
        worst_fold_net_profit=worst_fold_net_profit,
    )
