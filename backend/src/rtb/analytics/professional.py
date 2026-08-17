"""Pure fail-closed statistics for profile-bound professional evidence."""
from __future__ import annotations

import math
import statistics
from dataclasses import dataclass

from rtb.analytics.sharpe import SharpeAssessment, deflated_sharpe_ratio


@dataclass(frozen=True, slots=True)
class ClosedTradeNet:
    trade_id: str
    net_pnl: float
    unit: str
@dataclass(frozen=True, slots=True)
class ProfessionalStatisticsInput:
    oos: tuple[ClosedTradeNet, ...]
    stressed: tuple[ClosedTradeNet, ...]
    in_sample: tuple[ClosedTradeNet, ...]
    initial_equity: float
    expected_unit: str
    stress_attested: bool
    trials_complete: bool
    prior_dispatched_trial_sharpes: tuple[float | None, ...]
@dataclass(frozen=True, slots=True)
class ProfessionalMetrics:
    trades: int
    expectancy: float
    stressed_expectancy: float
    max_drawdown_pct: float
    profit_concentration: float
    profitable_quartile_fraction: float
    is_degradation: float
    deflated_sharpe: SharpeAssessment
@dataclass(frozen=True, slots=True)
class ProfessionalStatisticsResult:
    status: str
    metrics: ProfessionalMetrics | None
    blockers: tuple[str, ...] = ()
def _inconclusive(reason: str) -> ProfessionalStatisticsResult:
    return ProfessionalStatisticsResult("INCONCLUSIVE", None, (reason,))


def _finite_assessment(value: SharpeAssessment) -> bool:
    return all(
        item is None or math.isfinite(item)
        for item in (
            value.observed,
            value.skewness,
            value.kurtosis,
            value.selection_bar,
            value.deflated,
            value.undeflated,
        )
    )


def calculate_professional_statistics(
    inputs: ProfessionalStatisticsInput,
) -> ProfessionalStatisticsResult:
    groups = (inputs.oos, inputs.stressed, inputs.in_sample)
    if not inputs.expected_unit or any(
        trade.unit != inputs.expected_unit or not math.isfinite(trade.net_pnl)
        for group in groups for trade in group
    ):
        return _inconclusive("trade unit or net P&L is invalid")
    if not inputs.oos or not inputs.in_sample:
        return _inconclusive("trade denominator is empty")
    if len({trade.trade_id for trade in inputs.oos}) != len(inputs.oos):
        return _inconclusive("OOS trade pairing identity is duplicate")
    if [trade.trade_id for trade in inputs.oos] != [trade.trade_id for trade in inputs.stressed]:
        return _inconclusive("stress run does not pair to OOS closed trades")
    if not inputs.stress_attested:
        return _inconclusive("stress run is unattested")
    if not inputs.trials_complete or not inputs.prior_dispatched_trial_sharpes:
        return _inconclusive("trial history is incomplete")
    if any(value is not None and not math.isfinite(value)
           for value in inputs.prior_dispatched_trial_sharpes):
        return _inconclusive("trial Sharpe history is malformed")
    if not math.isfinite(inputs.initial_equity) or inputs.initial_equity <= 0:
        return _inconclusive("initial equity denominator is invalid")
    oos = [trade.net_pnl for trade in inputs.oos]
    stressed = [trade.net_pnl for trade in inputs.stressed]
    insample = [trade.net_pnl for trade in inputs.in_sample]
    positive = [value for value in oos if value > 0]
    if not positive:
        return _inconclusive("profit denominator is empty")
    try:
        equity = peak = inputs.initial_equity
        max_drawdown = 0.0
        for value in oos:
            equity += value
            if not math.isfinite(equity):
                return _inconclusive("derived equity is non-finite")
            peak = max(peak, equity)
            drawdown_amount = peak - equity
            drawdown = drawdown_amount / peak
            if not (math.isfinite(drawdown_amount) and math.isfinite(drawdown)):
                return _inconclusive("derived drawdown is non-finite")
            max_drawdown = max(max_drawdown, drawdown)
        quartiles = [
            oos[len(oos) * i // 4:len(oos) * (i + 1) // 4] for i in range(4)
        ]
        nonempty = [quarter for quarter in quartiles if quarter]
        expectancy = statistics.fmean(oos)
        stressed_expectancy = statistics.fmean(stressed)
        is_expectancy = statistics.fmean(insample)
        degradation_numerator = is_expectancy - expectancy
        degradation = max(
            0.0, degradation_numerator / max(abs(is_expectancy), 1e-12)
        )
        positive_total = sum(positive)
        concentration = max(positive) / positive_total
        quartile_means = [statistics.fmean(quarter) for quarter in nonempty]
        profitable_quartile_fraction = (
            sum(mean > 0 for mean in quartile_means) / len(nonempty)
        )
        drawdown_pct = max_drawdown * 100
        assessment = deflated_sharpe_ratio(
            oos, trial_count=len(inputs.prior_dispatched_trial_sharpes)
        )
    except (ArithmeticError, statistics.StatisticsError, ValueError):
        return _inconclusive("derived professional statistic is non-finite")
    derived = (
        expectancy,
        stressed_expectancy,
        is_expectancy,
        degradation_numerator,
        degradation,
        positive_total,
        concentration,
        *quartile_means,
        profitable_quartile_fraction,
        drawdown_pct,
    )
    if not all(math.isfinite(value) for value in derived) or not _finite_assessment(assessment):
        return _inconclusive("derived professional statistic is non-finite")
    metrics = ProfessionalMetrics(
        len(oos), expectancy, stressed_expectancy, drawdown_pct,
        concentration, profitable_quartile_fraction, degradation, assessment,
    )
    if metrics.deflated_sharpe.deflated is None:
        return _inconclusive("deflated Sharpe denominator is undefined")
    return ProfessionalStatisticsResult("PASS", metrics)
