"""Frozen, JSON-serializable `MonteCarloResult` (Phase 5 slice 1, task 1.3).

Mirrors `rtb.analytics.models`'s determinism discipline: fixed
`to_dict()` key order, compact `to_json()` (`separators=(",", ":")`,
no `sort_keys` -- the order is already fixed by `to_dict()`'s own
code) -- spec `monte-carlo-robustness`, requirement "MonteCarloResult
Output Contract" ("JSON-serializable, fixed key order").
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass

__all__ = ["MonteCarloResult"]


# TODO(Judgment Day Phase-9 audit round 2, item RC2/NICE-optional): this
# helper is byte-identical across 6 modules (this file, campaign/
# walk_forward_gate.py, campaign/sensitivity_gate.py, campaign/
# optimization_gate.py, optimization/models.py, sensitivity/models.py).
# Left as local per-module duplication, matching this codebase's existing
# convention of duplicating small helpers across layer boundaries (e.g.
# compile.py's own copy of guard.py's realpath confinement check) rather
# than introducing a new shared leaf module at this stage.
def _sanitize_non_finite(value: object) -> object:
    """Recursively replace any non-finite (NaN/inf) float, anywhere in a
    JSON-serializable value (nested dicts/lists), with `None` -- used
    before every `json.dumps(..., allow_nan=False)` call below, so that
    flag is a fail-loud tripwire that can never actually fire in normal
    operation."""
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, dict):
        return {key: _sanitize_non_finite(v) for key, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_sanitize_non_finite(v) for v in value]
    return value


@dataclass(frozen=True, slots=True)
class MonteCarloResult:
    """The full distributional statistic set produced by
    `rtb.robustness.engine.run_monte_carlo()` over one candidate's
    already-paired trade P&L series.

    `dd_p50/p80/p90/p95` -- max-drawdown percentiles across
    simulations. `profit_p10/p50/p90` -- final cumulative-profit
    percentiles. `losing_streak_p50/p90/max` -- longest consecutive
    losing-trade run per simulation, reduced to its p50/p90 percentile
    and observed maximum. `risk_of_ruin` -- fraction of simulations
    whose equity curve breaches `config.ruin_threshold_pct` of
    starting balance. `expectancy_ci_low/mid/high` -- 95% CI
    (2.5/50/97.5 percentiles) of the per-simulation mean trade P&L.
    `prob_end_negative` -- fraction of simulations ending with
    negative cumulative profit. All percentiles are computed via
    `numpy.percentile(..., method="linear")` explicitly (design
    decision "pinned explicitly ... to pin bytes across numpy
    versions").
    """

    n_simulations: int
    seed: int
    methods: tuple[str, ...]
    starting_balance: float
    dd_p50: float
    dd_p80: float
    dd_p90: float
    dd_p95: float
    profit_p10: float
    profit_p50: float
    profit_p90: float
    losing_streak_p50: float
    losing_streak_p90: float
    losing_streak_max: int
    risk_of_ruin: float
    expectancy_ci_low: float
    expectancy_ci_mid: float
    expectancy_ci_high: float
    prob_end_negative: float

    def to_dict(self) -> dict[str, object]:
        return {
            "n_simulations": self.n_simulations,
            "seed": self.seed,
            "methods": list(self.methods),
            "starting_balance": self.starting_balance,
            "dd_p50": self.dd_p50,
            "dd_p80": self.dd_p80,
            "dd_p90": self.dd_p90,
            "dd_p95": self.dd_p95,
            "profit_p10": self.profit_p10,
            "profit_p50": self.profit_p50,
            "profit_p90": self.profit_p90,
            "losing_streak_p50": self.losing_streak_p50,
            "losing_streak_p90": self.losing_streak_p90,
            "losing_streak_max": self.losing_streak_max,
            "risk_of_ruin": self.risk_of_ruin,
            "expectancy_ci_low": self.expectancy_ci_low,
            "expectancy_ci_mid": self.expectancy_ci_mid,
            "expectancy_ci_high": self.expectancy_ci_high,
            "prob_end_negative": self.prob_end_negative,
        }

    def to_json(self) -> str:
        """Compact, deterministic JSON serialization (spec
        `monte-carlo-robustness`, requirement "Full Determinism From
        Seed, Deals, and Config" -- "byte-identical MonteCarloResult").

        Sanitizes any non-finite (NaN/inf) float to `None` before
        serializing with `allow_nan=False` (Judgment Day Phase-9 audit
        round 2, item P1 -- the last of the four gates' persisted-
        evidence serializers to receive this treatment, RC2 having
        already covered `optimization_gate`/`sensitivity_gate`/
        `walk_forward_gate`). Reachability is theoretical here --
        `rtb.robustness.input` already validates every input is finite
        before simulation runs -- but this closes the family so ALL
        persisted gate-evidence JSON is strict-valid, uniformly, with
        `allow_nan=False` as an unreachable defensive tripwire rather
        than a bare flag on an un-sanitized payload."""
        return json.dumps(
            _sanitize_non_finite(self.to_dict()), separators=(",", ":"), allow_nan=False
        )
