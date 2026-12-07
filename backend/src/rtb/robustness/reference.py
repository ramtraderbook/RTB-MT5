"""Read-only descriptive Monte Carlo reference values.

Confidence c uses the c-th percentile for adverse-high measures and the
(100-c)-th percentile for adverse-low measures, with linear interpolation for
continuous metrics. Integer-valued adverse-high metrics use the higher observed
simulation value instead, avoiding fractional trades or streaks.
A metric is unavailable if any simulated value is undefined: dropping those
runs would overstate what the requested fraction of all simulations meets.
Dropped trades are excluded from trade statistics but remain flat chart steps.
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
import math
import sqlite3
from dataclasses import dataclass

import numpy as np

from rtb.analytics.series_metrics import trade_metrics
from rtb.robustness.config import MonteCarloConfig
from rtb.robustness.engine import _simulate_matrix, pnl_series_sha256, run_monte_carlo
from rtb.robustness.errors import RobustnessError
from rtb.robustness.input import (
    PnLSeries,
    cost_inputs_for_evaluation,
    extract_pnl_series,
    opening_balance_for,
)
from rtb.serialization import monte_carlo_provenance_json
from rtb.storage.campaigns import (
    CampaignRobustnessConfigRepository,
    CandidateBacktestRepository,
    MonteCarloResultRepository,
    MonteCarloVisualizationArtifactRepository,
)
from rtb.storage.repositories import DealRepository

CONFIDENCE_LEVELS = (50, 60, 70, 80, 90, 92, 95, 97, 98, 99, 100)


@dataclass(frozen=True, slots=True)
class ReferenceRow:
    confidence: int | None
    net_profit: float | None
    max_drawdown_percent: float | None
    profit_factor: float | None
    stagnation_trades: float | None
    win_rate_percent: float | None
    return_to_drawdown: float | None
    sqn: float | None
    average_trade: float | None
    max_consecutive_losses: float | None
    payout_ratio: float | None
    expectancy: float | None
    max_loss: float | None


@dataclass(frozen=True, slots=True)
class BalanceBand:
    trade_index: int
    original: float
    p5: float
    p25: float
    p50: float
    p75: float
    p95: float


@dataclass(frozen=True, slots=True)
class MonteCarloReference:
    available: bool
    reason: str | None
    methods: tuple[str, ...]
    simulation_count: int | None
    rows: tuple[ReferenceRow, ...]
    bands: tuple[BalanceBand, ...]
    max_drawdown_percent_reason: str | None = None
    initial_capital: float | None = None


def _row(values: tuple[float, ...], capital: float, confidence: int | None) -> ReferenceRow:
    m = trade_metrics(values, starting_capital=capital)
    ratio = (m.net_profit / m.max_drawdown if m.net_profit is not None
             and m.max_drawdown is not None and m.max_drawdown > 0 else None)
    dd_percent = 100 * m.max_drawdown / capital if m.max_drawdown is not None else None
    return ReferenceRow(confidence, m.net_profit, dd_percent, m.profit_factor,
                        m.stagnation_trades, m.win_rate_percent, ratio, m.sqn, m.expectancy,
                        m.max_consecutive_losses, m.payout_ratio, m.expectancy, m.max_loss)


def build_monte_carlo_reference(series: PnLSeries, config: MonteCarloConfig) -> MonteCarloReference:
    """Recompute from the engine's exact resolved config and bound cost exposure.

    This is descriptive only. No persisted aggregates are authenticated here;
    consumers must not present this as a verified persisted run until checked.
    """
    unavailable = lambda reason: MonteCarloReference(False, reason, (), None, (), ())  # noqa: E731
    if config.seed is None:
        return unavailable("Monte Carlo seed is unavailable")
    if (
        not series.net_pnl or not math.isfinite(series.starting_balance)
        or series.starting_balance <= 0
    ):
        return unavailable("trade series or starting capital is unavailable")
    if not all(math.isfinite(v) for v in series.net_pnl):
        return unavailable("trade series contains non-finite values")
    try:
        matrix, mask = _simulate_matrix(series, config)
        if not np.all(np.isfinite(matrix)):
            return unavailable("simulated series contains non-finite values")
        original = _row(series.net_pnl, series.starting_balance, None)
        samples = [_row(tuple(row[kept]), series.starting_balance, None)
                   for row, kept in zip(matrix, mask, strict=True)]
        fields = tuple(ReferenceRow.__dataclass_fields__)[1:]
        adverse_high = {"max_drawdown_percent", "stagnation_trades", "max_consecutive_losses"}
        rows = [original]
        for confidence in CONFIDENCE_LEVELS:
            values = []
            for field in fields:
                sample = [getattr(row, field) for row in samples]
                values.append(None if any(v is None for v in sample) else float(np.percentile(
                    sample, confidence if field in adverse_high else 100 - confidence,
                    method="higher" if field in {"stagnation_trades", "max_consecutive_losses"}
                    else "linear")))
            rows.append(ReferenceRow(confidence, *values))
        equity = series.starting_balance + np.column_stack((
            np.zeros(matrix.shape[0]), np.cumsum(matrix, axis=1)))
        observed = series.starting_balance + np.r_[0.0, np.cumsum(series.net_pnl)]
        indices = np.unique(np.linspace(0, len(series.net_pnl), min(200, len(observed)), dtype=int))
        percentiles = np.percentile(
            equity[:, indices], (5, 25, 50, 75, 95), axis=0, method="linear"
        )
        bands = tuple(BalanceBand(int(index), float(observed[index]),
                                  *(float(v) for v in percentiles[:, i]))
                      for i, index in enumerate(indices))
        return MonteCarloReference(True, None, tuple(config.methods), config.n_simulations,
                                   tuple(rows), bands)
    except (ValueError, TypeError, RobustnessError) as exc:
        return unavailable(str(exc))


_AGGREGATE_FIELDS = (
    "dd_p50", "dd_p80", "dd_p90", "dd_p95", "profit_p10", "profit_p50", "profit_p90",
    "losing_streak_p50", "losing_streak_p90", "losing_streak_max",
)


def load_monte_carlo_reference(
    conn: sqlite3.Connection, *, campaign_row_id: int, candidate_row_id: int
) -> MonteCarloReference:
    """Rebuild frozen evidence read-only, comparing persisted aggregates exactly.

    An exact comparison is appropriate because both values use the same engine,
    seed and numpy percentile algorithm. Missing, invalid or mismatched evidence
    is unavailable; no gate or verdict is evaluated.
    """
    def unavailable(reason: str) -> MonteCarloReference:
        return MonteCarloReference(False, reason, (), None, (), ())

    try:
        owner = conn.execute(
            "SELECT campaign_id FROM candidates WHERE id = ?", (candidate_row_id,)
        ).fetchone()
        if owner is None or owner[0] != campaign_row_id:
            return unavailable("candidate or campaign ownership is unavailable")
        stored = MonteCarloResultRepository(conn).get(candidate_row_id)
        if stored is None:
            return unavailable("persisted Monte Carlo result is unavailable")
        baseline = CandidateBacktestRepository(conn).get(candidate_row_id, "sensitivity:0")
        if baseline is None or baseline != stored.backtest_id:
            return unavailable("sensitivity:0 baseline is unavailable or mismatched")
        pinned = CampaignRobustnessConfigRepository(conn).get(campaign_row_id)
        if pinned is None:
            return unavailable("frozen Monte Carlo config is unavailable")
        payload = json.loads(stored.result_json)
        raw_config = json.loads(pinned.monte_carlo_json)
        raw_config["methods"] = tuple(raw_config["methods"])
        config = MonteCarloConfig(**raw_config)
        seed = payload["seed"]
        if isinstance(seed, bool) or not isinstance(seed, int):
            return unavailable("persisted Monte Carlo seed is unavailable")
        config = dataclasses.replace(config, seed=seed)
        facts, conversion = cost_inputs_for_evaluation(
            conn, campaign_row_id, config, candidate_row_id=candidate_row_id,
            backtest_id=baseline,
        )
        deals = DealRepository(conn).list_for_backtest(baseline)
        opening = opening_balance_for(conn, baseline)
        series = extract_pnl_series(
            deals, config, opening_balance=opening,
            cost_facts=facts, cost_conversion=conversion,
        )
        actual = run_monte_carlo(series, config)
        for field in _AGGREGATE_FIELDS:
            value = payload.get(field)
            if isinstance(value, bool) or not isinstance(value, int | float) or (
                not math.isfinite(value) or value != getattr(actual, field)
            ):
                return unavailable(f"persisted Monte Carlo mismatch: {field}")
        artifact = MonteCarloVisualizationArtifactRepository(conn).get(candidate_row_id)
        if artifact is None:
            return unavailable("Monte Carlo provenance is unavailable")
        provenance = json.loads(artifact.artifact_json)["provenance"]
        digest = hashlib.sha256(artifact.artifact_json.encode()).hexdigest()
        if (
            artifact.schema_version != 1
            or digest != artifact.artifact_sha256
            or provenance["seed"] != seed
            or json.dumps(provenance["config"], sort_keys=True, separators=(",", ":"))
            != monte_carlo_provenance_json(config)
            or provenance["input_sha256"] != pnl_series_sha256(series)
        ):
            return unavailable("Monte Carlo provenance does not match the frozen inputs")
        result = build_monte_carlo_reference(series, config)
        if not result.available:
            return result
        leading = min(deals, key=lambda deal: deal.seq)
        deposit = (leading.balance if leading.balance is not None else leading.profit) if (
            leading.type == "balance"
        ) else None
        def valid(value: object) -> bool:
            return (isinstance(value, int | float) and not isinstance(value, bool)
                    and math.isfinite(value) and value > 0)
        capital = deposit if valid(deposit) else opening if valid(opening) else None
        if valid(deposit) and valid(opening) and not math.isclose(
            deposit, opening, rel_tol=0.0, abs_tol=1e-9
        ):
            capital = None
        reason = None
        if capital is None:
            reason = "recorded initial capital is unavailable or inconsistent"
        rows = tuple(dataclasses.replace(
            row, max_drawdown_percent=(
                row.max_drawdown_percent * series.starting_balance / capital
                if capital is not None and row.max_drawdown_percent is not None else None
            )
        ) for row in result.rows)
        return dataclasses.replace(
            result, rows=rows, max_drawdown_percent_reason=reason, initial_capital=capital
        )
    except (KeyError, TypeError, ValueError, sqlite3.Error, RobustnessError) as exc:
        return unavailable(f"Monte Carlo evidence unavailable: {exc}")
