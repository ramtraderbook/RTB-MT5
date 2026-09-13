"""Bounded differential checks for the statistical characterization harness.

These selected fixed samples are representative only, not an exhaustive equivalence
proof of the vectorized matrix and the production implementations.
"""

from __future__ import annotations

import math
import sys
from pathlib import Path

import numpy as np
import pytest

from rtb.analytics.sharpe import (
    deflated_sharpe_ratio,
    expected_maximum_sharpe,
    probabilistic_sharpe_ratio,
    sample_moments,
    sharpe_ratio,
)
from rtb.reporting.significance import assess_edge, assess_net_results

sys.path.insert(0, str(Path(__file__).parent))
import test_statistical_characterization as characterization
from test_statistical_characterization import (
    SEEDS,
    _sharpe_sample_metrics,
    _sharpe_samples,
    _significance_sample_metrics,
    _significance_samples,
)

_TOLERANCE = {"rel": 1e-12, "abs": 1e-12}


def _assert_same(actual: object, expected: object) -> None:
    if isinstance(expected, float):
        assert actual == pytest.approx(expected, **_TOLERANCE)
    else:
        assert actual == expected


def test_significance_matrix_calls_per_sample_metrics(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = 0
    original = characterization._significance_sample_metrics

    def wrapped(values: np.ndarray) -> dict[str, np.ndarray]:
        nonlocal calls
        calls += 1
        return original(values)

    monkeypatch.setattr(characterization, "_significance_sample_metrics", wrapped)
    rows = characterization._significance_rows(20)
    assert calls == len(rows) * len(SEEDS)


def test_sharpe_matrix_calls_per_sample_metrics(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = 0
    original = characterization._sharpe_sample_metrics

    def wrapped(values: np.ndarray, *, trial_count: int) -> dict[str, np.ndarray]:
        nonlocal calls
        calls += 1
        return original(values, trial_count=trial_count)

    monkeypatch.setattr(characterization, "_sharpe_sample_metrics", wrapped)
    rows = characterization._sharpe_rows(10)
    assert calls == len(rows) * len(SEEDS)


@pytest.mark.parametrize("payoff", ("fixed", "lognormal"))
@pytest.mark.parametrize("dependence,block", (("iid", 1), ("block5", 5), ("block20", 20)))
@pytest.mark.parametrize("p", (0.5, 0.6))
def test_selected_significance_samples_match_production(
    payoff: str, dependence: str, block: int, p: float
) -> None:
    samples = _significance_samples(
        seed=SEEDS[0], repetitions=30, n=20, payoff=payoff, p=p, block=block
    )
    harness = _significance_sample_metrics(samples)
    fields = {
        "observed_win_rate_percent": "observed",
        "payoff_ratio": "payoff",
        "breakeven_win_rate_percent": "breakeven",
        "margin_percentage_points": "margin",
        "standard_error_percentage_points": "se",
        "confidence_low_percent": "low",
        "confidence_high_percent": "high",
        "margin_in_standard_errors": "margin_in_se",
    }
    for index in range(3):
        actual = assess_net_results(samples[index].tolist())
        for production_field, harness_field in fields.items():
            _assert_same(getattr(actual, production_field), harness[harness_field][index])
        assert actual.measurable is bool(harness["measurable"][index])
        assert (actual.verdict.name if actual.verdict else None) == harness["verdict"][index]
        assert actual.crosses_breakeven is harness["crosses"][index]
        assert actual.normal_approximation_adequate is bool(harness["adequate"][index])
        assert actual.trade_count == int(harness["trade_count"][index])
        assert actual.win_count == int(harness["win_count"][index])


@pytest.mark.parametrize(
    "values", ([1.0, -1.0], [1.0, 0.0, -1.0], [1.0], [1.0, 1.0], [-1.0, -1.0], [math.nan, 1.0])
)
def test_significance_boundary_samples_match_production(values: list[float]) -> None:
    harness = _significance_sample_metrics(np.asarray([values], dtype=float))
    actual = assess_net_results(values)
    for production_field, harness_field in (
        ("observed_win_rate_percent", "observed"), ("payoff_ratio", "payoff"),
        ("breakeven_win_rate_percent", "breakeven"), ("margin_percentage_points", "margin"),
        ("standard_error_percentage_points", "se"), ("confidence_low_percent", "low"),
        ("confidence_high_percent", "high"), ("margin_in_standard_errors", "margin_in_se"),
    ):
        _assert_same(getattr(actual, production_field), harness[harness_field][0])
    assert actual.measurable is bool(harness["measurable"][0])
    assert (actual.verdict.name if actual.verdict else None) == harness["verdict"][0]


def test_assess_edge_matches_harness_primitives() -> None:
    values = np.asarray([[1.0, 0.0, -2.0]], dtype=float)
    harness = _significance_sample_metrics(values)
    actual = assess_edge(
        trade_count=3, win_count=1, observed_win_rate_percent=100.0 / 3.0,
        average_win=1.0, average_loss=-2.0,
    )
    for production_field, harness_field in (
        ("observed_win_rate_percent", "observed"), ("payoff_ratio", "payoff"),
        ("breakeven_win_rate_percent", "breakeven"), ("margin_percentage_points", "margin"),
        ("standard_error_percentage_points", "se"), ("confidence_low_percent", "low"),
        ("confidence_high_percent", "high"), ("margin_in_standard_errors", "margin_in_se"),
    ):
        _assert_same(getattr(actual, production_field), harness[harness_field][0])
    assert actual.measurable is bool(harness["measurable"][0])
    assert (actual.verdict.name if actual.verdict else None) == harness["verdict"][0]


@pytest.mark.parametrize("mechanism", ("gaussian", "lognormal"))
@pytest.mark.parametrize("rho", (0.0, 0.8))
@pytest.mark.parametrize("edge", ("null", "positive"))
@pytest.mark.parametrize("n,m", ((20, 5), (20, 1), (100, 100)))
def test_selected_sharpe_samples_match_production(
    mechanism: str, rho: float, edge: str, n: int, m: int
) -> None:
    samples = _sharpe_samples(
        seed=SEEDS[0], repetitions=1, n=n, m=m, rho=rho, mechanism=mechanism, edge=edge
    )
    harness = _sharpe_sample_metrics(samples, trial_count=m)
    selected = int(harness["selected_index"][0])
    values = samples[0, :, selected].tolist()
    actual = deflated_sharpe_ratio(values, trial_count=m)
    for field in ("observed", "skewness", "kurtosis", "selection_bar", "deflated", "undeflated"):
        _assert_same(getattr(actual, field), harness[field][0])
    assert actual.clears_selection_bar is harness["clears"][0]


@pytest.mark.parametrize(
    "values,trial_count", (([1.0], 1), ([2.0, 2.0], 1), ([math.inf, 1.0], 1), ([1.0, -1.0], 0))
)
def test_sharpe_boundary_samples_match_production(values: list[float], trial_count: int) -> None:
    actual = deflated_sharpe_ratio(values, trial_count=trial_count)
    harness = _sharpe_sample_metrics(
        np.asarray(values, dtype=float)[None, :, None], trial_count=trial_count
    )
    for field in ("observed", "skewness", "kurtosis", "selection_bar", "deflated", "undeflated"):
        _assert_same(getattr(actual, field), harness[field][0])
    assert actual.clears_selection_bar is harness["clears"][0]


def test_sharpe_public_refusals_are_explicit() -> None:
    assert expected_maximum_sharpe(trial_count=0, sharpe_dispersion=1.0) is None
    assert expected_maximum_sharpe(trial_count=2, sharpe_dispersion=math.nan) is None
    assert probabilistic_sharpe_ratio(
        observed=1.0, benchmark=0.0, sample_size=1, skewness=0.0, kurtosis=3.0
    ) is None
    assert probabilistic_sharpe_ratio(
        observed=1.0, benchmark=0.0, sample_size=2, skewness=4.0, kurtosis=1.0
    ) is None
    assert sharpe_ratio([1.0]) is None
    assert sample_moments([1.0, math.nan]) is None
