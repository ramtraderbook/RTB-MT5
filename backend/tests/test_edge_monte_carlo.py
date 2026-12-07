import dataclasses
import json

import numpy as np
import pytest

from rtb.analytics.series_metrics import trade_metrics
from rtb.robustness.config import MonteCarloConfig
from rtb.robustness.input import PnLSeries
from rtb.robustness.reference import build_monte_carlo_reference


def test_reference_quantiles_and_bands_are_deterministic():
    series = PnLSeries((10.0, -5.0, -2.0, 3.0), 100.0)
    config = MonteCarloConfig(n_simulations=40, methods=("bootstrap",), seed=42)
    result = build_monte_carlo_reference(series, config)
    assert result == build_monte_carlo_reference(series, config)
    assert result.available and result.reason is None
    assert result.methods == ("bootstrap",) and result.simulation_count == 40
    assert [row.confidence for row in result.rows] == [
        None, 50, 60, 70, 80, 90, 92, 95, 97, 98, 99, 100
    ]
    indices = np.random.Generator(np.random.PCG64(42)).integers(0, 4, size=(40, 4))
    matrix = np.asarray(series.net_pnl)[indices]
    profits = matrix.sum(axis=1)
    assert result.rows[0].net_profit == 6
    assert result.rows[0].max_drawdown_percent == pytest.approx(7.0)
    assert result.rows[1].net_profit == pytest.approx(np.percentile(profits, 50))
    assert result.rows[5].net_profit == pytest.approx(np.percentile(profits, 10))
    assert result.rows[-1].net_profit == min(profits)
    equity = 100 + np.column_stack((np.zeros(40), np.cumsum(matrix, axis=1)))
    peaks = np.maximum.accumulate(equity, axis=1)
    drawdowns = np.max(peaks - equity, axis=1) / series.starting_balance * 100
    assert result.rows[5].max_drawdown_percent == pytest.approx(np.percentile(drawdowns, 90))
    metrics = [trade_metrics(tuple(row), starting_capital=100) for row in matrix]
    for row in result.rows[1:]:
        for field in ("stagnation_trades", "max_consecutive_losses"):
            samples = [getattr(metric, field) for metric in metrics]
            assert getattr(row, field) == np.percentile(samples, row.confidence, method="higher")
    assert result.bands[-1].p5 == pytest.approx(np.percentile(equity[:, -1], 5))
    assert result.bands[-1].original == 106
    json.dumps(dataclasses.asdict(result), allow_nan=False)


def test_dropout_excludes_missing_trades_but_preserves_curve_steps():
    series = PnLSeries((-3.0, 2.0, -1.0), 100.0)
    config = MonteCarloConfig(n_simulations=2, methods=("dropout",), dropout_rate=1, seed=2)
    result = build_monte_carlo_reference(series, config)
    assert result.available
    assert result.rows[1].expectancy is None
    assert result.rows[1].stagnation_trades is None
    assert len(result.bands) == 4
    assert result.bands[-1].p50 == 100


def test_missing_or_invalid_inputs_are_unavailable():
    config = MonteCarloConfig(n_simulations=2, methods=("reorder",), seed=None)
    assert not build_monte_carlo_reference(PnLSeries((1.,), 100.), config).available
    seeded = dataclasses.replace(config, seed=1)
    assert not build_monte_carlo_reference(PnLSeries((), 100.), seeded).available
    assert not build_monte_carlo_reference(PnLSeries((float('nan'),), 100.), seeded).available


def test_bands_are_bounded_and_include_endpoints():
    series = PnLSeries(tuple([1.0, -0.5] * 150), 100.0)
    config = MonteCarloConfig(n_simulations=2, methods=("reorder",), seed=1)
    result = build_monte_carlo_reference(series, config)
    assert len(result.bands) <= 200
    assert result.bands[0].trade_index == 0
    assert result.bands[-1].trade_index == 300
