"""Read-only sensitivity reference; descriptive, never a gate.

Neighbour medians use the empirical type-7 50th percentile (the arithmetic
mean of the middle two observations for an even sample). Each metric omits
unavailable neighbours and reports both counts. The percentage is
100 * median / original, available only for finite, strictly positive original
and finite median. Stagnation units are explicitly trades and elapsed days.
"""

from __future__ import annotations

import json
import math
import sqlite3
import statistics
from dataclasses import dataclass
from datetime import datetime

from rtb.analytics.errors import AnalyticsError
from rtb.analytics.pairing import pair_deals
from rtb.analytics.performance import max_stagnation_days
from rtb.analytics.series_metrics import trade_metrics
from rtb.sensitivity.models import sensitivity_stage
from rtb.storage.campaigns import CandidateBacktestRepository, SensitivityResultRepository
from rtb.storage.repositories import DealRepository
from rtb.storage.trade_metrics import assemble_trade_metric_inputs


@dataclass(frozen=True, slots=True)
class SensitivityReferenceRow:
    metric: str
    original: float | None
    original_reason: str | None
    median: float | None
    median_reason: str | None
    median_as_percent_of_original: float | None
    percent_reason: str | None
    available_neighbours: int
    unavailable_neighbours: int


@dataclass(frozen=True, slots=True)
class SensitivityReference:
    available: bool
    reason: str | None
    baseline_point: int | None
    neighbour_count: int
    rows: tuple[SensitivityReferenceRow, ...]


_METRICS = ('net_profit', 'max_drawdown_percent', 'return_to_drawdown', 'average_trade',
            'payout_ratio', 'stagnation_trades', 'stagnation_days', 'sqn',
            'stability_r_squared', 'trade_count')


def _number(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    return float(value) if math.isfinite(value) else None


def _point(conn: sqlite3.Connection, candidate: int, point: dict) -> dict[str, float | None]:
    values = {name: None for name in _METRICS}
    for name, key in (('net_profit', 'net_profit'),
                      ('max_drawdown_percent', 'max_drawdown_percent'),
                      ('average_trade', 'expected_payoff'), ('trade_count', 'total_trades')):
        values[name] = _number(point.get(key))
    profit, drawdown = values['net_profit'], _number(point.get('max_drawdown'))
    if profit is not None and drawdown is not None and drawdown > 0:
        values['return_to_drawdown'] = _number(profit / drawdown)
    backtest = CandidateBacktestRepository(conn).get(candidate, sensitivity_stage(point['index']))
    if backtest is None or point.get('backtest_id') != backtest:
        return values
    deals = DealRepository(conn).list_for_backtest(backtest)
    try:
        paired = pair_deals(deals)
        if paired.pairing_ok and paired.trades:
            capital = None
            if values['max_drawdown_percent'] is None:
                inputs = assemble_trade_metric_inputs(conn, backtest)
                capital = _number(inputs['initial_capital'])
                if deals[0].type == 'balance':
                    deposit = _number(deals[0].balance if deals[0].balance is not None
                                      else deals[0].profit)
                    if inputs['capital_conflict'] or (capital is not None and deposit != capital):
                        capital = None
                    else:
                        capital = deposit
                if capital is not None and capital <= 0:
                    capital = None
            metrics = trade_metrics([t.profit + t.commission + t.swap for t in paired.trades],
                                    starting_capital=capital)
            if values['max_drawdown_percent'] is None:
                values['max_drawdown_percent'] = _number(metrics.max_drawdown_percent)
            for name, derived in (('net_profit', metrics.net_profit),
                                  ('average_trade', metrics.expectancy),
                                  ('trade_count', len(paired.trades))):
                if values[name] is None:
                    values[name] = _number(derived)
            if values['return_to_drawdown'] is None:
                effective_drawdown = drawdown if drawdown is not None else metrics.max_drawdown
                if (values['net_profit'] is not None and effective_drawdown is not None
                        and effective_drawdown > 0):
                    values['return_to_drawdown'] = _number(
                        values['net_profit'] / effective_drawdown
                    )
            for name in ('payout_ratio', 'stagnation_trades', 'sqn', 'stability_r_squared'):
                values[name] = _number(getattr(metrics, name))
        if deals and paired.pairing_ok and paired.trades:
            balance = 0.0
            curve = []
            have_balances = all(_number(deal.balance) is not None for deal in deals)
            for deal in deals:
                balance = (deal.balance if have_balances else
                           balance + deal.profit + deal.commission + deal.swap)
                curve.append((datetime.fromisoformat(deal.time_value), balance))
            values['stagnation_days'] = _number(max_stagnation_days(curve))
    except (ValueError, TypeError, AnalyticsError, OverflowError):
        pass
    return values


def load_sensitivity_reference(
    conn: sqlite3.Connection, *, campaign_row_id: int, candidate_row_id: int
) -> SensitivityReference:
    """Load persisted point scalars and deal-derived metrics without writes."""
    def unavailable(reason: str) -> SensitivityReference:
        return SensitivityReference(False, reason, None, 0, ())

    try:
        owner = conn.execute('SELECT campaign_id FROM candidates WHERE id = ?',
                             (candidate_row_id,)).fetchone()
        if owner is None or owner[0] != campaign_row_id:
            return unavailable('candidate or campaign ownership is unavailable')
        result = SensitivityResultRepository(conn).get(candidate_row_id)
        if result is None:
            return unavailable('persisted sensitivity result is unavailable')
        points = json.loads(result.grid_points_json)
        metrics = json.loads(result.grid_metrics_json)
        if not isinstance(points, list) or not isinstance(metrics, list) or not metrics:
            return unavailable('sensitivity points are unavailable')
        if len(points) != len(metrics):
            return unavailable('sensitivity points are inconsistent')
        indices = [p['index'] for p in points]
        if (any(isinstance(i, bool) or not isinstance(i, int) or i < 0 for i in indices)
                or len(set(indices)) != len(indices) or 0 not in indices
                or any(p['index'] != m['index'] or p['param_name'] != m['param_name']
                       or p['offset'] != m['offset']
                       for p, m in zip(points, metrics, strict=True))):
            return unavailable('sensitivity points are inconsistent')
        by_index = {p['index']: _point(conn, candidate_row_id, p) for p in metrics}
        original = by_index.pop(0)
        rows = []
        for name in _METRICS:
            samples = [v[name] for v in by_index.values() if v[name] is not None]
            median = _number(statistics.median(samples)) if samples else None
            baseline = original[name]
            reason = None
            percent = None
            if baseline is None or baseline <= 0:
                reason = 'original is missing, non-finite or not strictly positive'
            elif median is None:
                reason = 'median is missing or non-finite'
            else:
                percent = _number(100 * (median / baseline))
                if percent is None:
                    reason = 'percentage is non-finite'
            original_reason = None if baseline is not None else (
                'point metric unavailable; deals or evidenced capital may be missing'
                if name == 'max_drawdown_percent' else 'point metric evidence unavailable'
            )
            median_reason = None if median is not None else 'no usable neighbour metric evidence'
            rows.append(SensitivityReferenceRow(name, baseline, original_reason, median,
                                                median_reason, percent, reason, len(samples),
                                                len(by_index) - len(samples)))
        return SensitivityReference(True, None, 0, len(by_index), tuple(rows))
    except (sqlite3.Error, KeyError, TypeError, ValueError, OverflowError) as exc:
        return unavailable(f'sensitivity evidence unavailable: {exc}')
