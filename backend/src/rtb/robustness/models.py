"""Frozen, JSON-serializable `MonteCarloResult` (Phase 5 slice 1, task 1.3).

Mirrors `rtb.analytics.models`'s determinism discipline: fixed
`to_dict()` key order, compact `to_json()` (`separators=(",", ":")`,
no `sort_keys` -- the order is already fixed by `to_dict()`'s own
code) -- spec `monte-carlo-robustness`, requirement "MonteCarloResult
Output Contract" ("JSON-serializable, fixed key order").
"""

from __future__ import annotations

import hashlib
import json
import math
from dataclasses import dataclass

from rtb.robustness.errors import RobustnessError
from rtb.serialization import sanitize_non_finite

MAX_VISUALIZATION_STEPS = 4096
MIN_REPRESENTATIVE_PATHS = 20
MAX_REPRESENTATIVE_PATHS = 25
MAX_VISUALIZATION_POINTS = 135_168
MAX_VISUALIZATION_JSON_BYTES = 2 * 1024 * 1024
VISUALIZATION_PERCENTILES = (5, 10, 25, 50, 75, 90, 95)

__all__ = [
    "MAX_VISUALIZATION_STEPS",
    "MIN_REPRESENTATIVE_PATHS",
    "MonteCarloResult",
    "MonteCarloVisualizationV1",
    "RepresentativePathV1",
    "VisualizationProvenanceV1",
]


@dataclass(frozen=True, slots=True)
class RepresentativePathV1:
    rank: int
    simulation_index: int
    values: tuple[float, ...]

    def to_dict(self) -> dict[str, object]:
        return {
            "rank": self.rank,
            "simulation_index": self.simulation_index,
            "values": list(self.values),
        }


@dataclass(frozen=True, slots=True)
class VisualizationProvenanceV1:
    seed: int
    config_json: str
    input_sha256: str
    engine_version: str
    numpy_version: str

    def to_dict(self) -> dict[str, object]:
        return {
            "seed": self.seed,
            "config": json.loads(self.config_json),
            "input_sha256": self.input_sha256,
            "engine_version": self.engine_version,
            "numpy_version": self.numpy_version,
        }


@dataclass(frozen=True, slots=True)
class MonteCarloVisualizationV1:
    """Bounded, immutable evidence derived from the original simulation matrix."""

    schema_version: int
    step_axis: tuple[int, ...]
    unit: str
    observed: tuple[float, ...]
    percentile_curves: tuple[tuple[float, ...], ...]
    representative_paths: tuple[RepresentativePathV1, ...]
    provenance: VisualizationProvenanceV1

    def __post_init__(self) -> None:
        size = len(self.step_axis)
        curves = (
            self.observed,
            *self.percentile_curves,
            *(p.values for p in self.representative_paths),
        )
        if self.schema_version != 1:
            raise RobustnessError("unsupported Monte Carlo visualization schema version")
        if not 1 <= size <= MAX_VISUALIZATION_STEPS or self.step_axis != tuple(range(size)):
            raise RobustnessError(
                f"visualization step axis must be aligned and <= {MAX_VISUALIZATION_STEPS}"
            )
        if len(self.percentile_curves) != len(VISUALIZATION_PERCENTILES):
            raise RobustnessError("visualization requires exactly seven percentile curves")
        if not (
            MIN_REPRESENTATIVE_PATHS
            <= len(self.representative_paths)
            <= MAX_REPRESENTATIVE_PATHS
        ):
            raise RobustnessError("visualization requires 20 to 25 representative paths")
        if any(len(curve) != size for curve in curves):
            raise RobustnessError("visualization curves are not aligned to step_axis")
        if sum(len(curve) for curve in curves) > MAX_VISUALIZATION_POINTS:
            raise RobustnessError("visualization numeric point limit exceeded")
        if any(not math.isfinite(value) for curve in curves for value in curve):
            raise RobustnessError("visualization contains a non-finite value")
        if len(self._json().encode()) > MAX_VISUALIZATION_JSON_BYTES:
            raise RobustnessError("visualization canonical JSON exceeds 2 MiB")

    def to_dict(self) -> dict[str, object]:
        return {
            "schema_version": self.schema_version,
            "step_axis": list(self.step_axis),
            "unit": self.unit,
            "observed": list(self.observed),
            "percentiles": {
                f"p{level:02d}": list(values)
                for level, values in zip(
                    VISUALIZATION_PERCENTILES, self.percentile_curves, strict=True
                )
            },
            "representative_paths": [path.to_dict() for path in self.representative_paths],
            "provenance": self.provenance.to_dict(),
        }

    def _json(self) -> str:
        return json.dumps(self.to_dict(), separators=(",", ":"), allow_nan=False)

    def to_json(self) -> str:
        return self._json()

    @property
    def sha256(self) -> str:
        return hashlib.sha256(self.to_json().encode()).hexdigest()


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
    # Present exactly when a cost stress was declared (T3b): the declaration,
    # bound instrument facts, coverage and model limitations. Omitted from
    # `to_dict()` when absent, so legacy persisted results keep their bytes.
    cost_stress: dict[str, object] | None = None
    # Present for every result produced since T4.2: the versioned per-metric
    # distribution of the same simulations (`rtb.robustness.distribution`).
    # Omitted from `to_dict()` when absent, so older persisted results keep
    # their exact bytes, hashes and reload; a present value must validate.
    distribution: dict[str, object] | None = None

    def __post_init__(self) -> None:
        if self.distribution is not None:
            from rtb.reports_root import validate_monte_carlo_distribution

            validate_monte_carlo_distribution(self.distribution)

    def to_dict(self) -> dict[str, object]:
        document = self._aggregates()
        if self.cost_stress is not None:
            document["cost_stress"] = self.cost_stress
        if self.distribution is not None:
            document["distribution"] = self.distribution
        return document

    def _aggregates(self) -> dict[str, object]:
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
            sanitize_non_finite(self.to_dict()), separators=(",", ":"), allow_nan=False
        )
