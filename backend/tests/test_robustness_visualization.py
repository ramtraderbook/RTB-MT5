from __future__ import annotations

import hashlib
import json
from dataclasses import replace

import numpy as np
import pytest

from rtb.robustness import engine as engine_module
from rtb.robustness import models as models_module
from rtb.robustness.config import MonteCarloConfig
from rtb.robustness.errors import RobustnessError
from rtb.robustness.input import PnLSeries
from rtb.robustness.models import (
    MAX_VISUALIZATION_STEPS,
)


def _series(values: tuple[float, ...] = (10.0, -4.0, 8.0)) -> PnLSeries:
    return PnLSeries(net_pnl=values, starting_balance=1_000.0)


def _config(n: int = 30) -> MonteCarloConfig:
    return MonteCarloConfig(seed=17, n_simulations=n, methods=("dropout",), dropout_rate=0.0)


def test_companion_run_preserves_aggregate_bytes_and_is_byte_identical() -> None:
    series, config = _series(), _config()
    expected = engine_module.run_monte_carlo(series, config).to_json()
    first_result, first_artifact = engine_module.run_monte_carlo_with_visualization(series, config)
    second_result, second_artifact = engine_module.run_monte_carlo_with_visualization(
        series, config
    )
    assert first_result.to_json() == second_result.to_json() == expected
    assert first_artifact.to_json() == second_artifact.to_json()
    assert first_artifact.sha256 == hashlib.sha256(first_artifact.to_json().encode()).hexdigest()


def test_percentile_curves_match_independent_linear_oracle(monkeypatch: pytest.MonkeyPatch) -> None:
    matrix = np.tile(
        np.array([[0.0, 4.0], [2.0, -2.0], [4.0, 8.0], [6.0, 0.0]]),
        (5, 1),
    )
    monkeypatch.setattr(
        engine_module, "_simulate_matrix", lambda *_: (matrix, np.ones_like(matrix, bool))
    )
    _, artifact = engine_module.run_monte_carlo_with_visualization(_series((1.0, 2.0)), _config(20))
    equity = 1_000.0 + np.c_[np.zeros(20), np.cumsum(matrix, axis=1)]
    assert artifact.percentile_curves == tuple(
        tuple(float(v) for v in row)
        for row in np.percentile(equity, [5, 10, 25, 50, 75, 90, 95], axis=0, method="linear")
    )


def test_rank_selection_is_stable_and_ties_use_simulation_index() -> None:
    matrix = np.zeros((30, 1), dtype=float)
    matrix[:, 0] = np.arange(30) % 3
    paths = engine_module._representative_paths(1_000.0 + np.c_[np.zeros(30), matrix])
    ordered = np.lexsort((np.arange(30), matrix[:, 0]))
    assert len(paths) == 25
    assert [p.simulation_index for p in paths] == [int(ordered[p.rank]) for p in paths]


def test_visualization_rejects_fewer_than_20_simulations_before_matrix(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    called = False

    def should_not_allocate(*_: object) -> object:
        nonlocal called
        called = True
        raise AssertionError("matrix allocation must not run")

    monkeypatch.setattr(engine_module, "_simulate_matrix", should_not_allocate)
    with pytest.raises(RobustnessError, match="at least 20 simulations"):
        engine_module.run_monte_carlo_with_visualization(_series(), _config(19))
    assert not called


def test_twenty_simulations_produce_exactly_twenty_paths() -> None:
    _, artifact = engine_module.run_monte_carlo_with_visualization(_series(), _config(20))
    assert len(artifact.representative_paths) == 20


def test_dropout_slots_remain_flat_and_observed_curve_is_original() -> None:
    _, artifact = engine_module.run_monte_carlo_with_visualization(
        _series((10.0, -4.0, 8.0)),
        MonteCarloConfig(seed=9, n_simulations=30, methods=("dropout",), dropout_rate=1.0),
    )
    assert artifact.observed == (1_000.0, 1_010.0, 1_006.0, 1_014.0)
    assert all(len(set(path.values)) == 1 for path in artifact.representative_paths)


def test_provenance_has_complete_config_versions_and_canonical_input_hash() -> None:
    series, config = _series(), _config()
    _, artifact = engine_module.run_monte_carlo_with_visualization(series, config)
    payload = json.loads(artifact.to_json())
    assert payload["provenance"]["config"]["seed"] == config.seed
    assert payload["provenance"]["numpy_version"] == np.__version__
    assert payload["provenance"]["input_sha256"] == engine_module.pnl_series_sha256(series)


def test_rejects_non_finite_or_misaligned_artifact() -> None:
    _, artifact = engine_module.run_monte_carlo_with_visualization(_series(), _config())
    with pytest.raises(RobustnessError):
        replace(artifact, observed=(1_000.0, float("nan")))


def test_artifact_model_rejects_fewer_than_twenty_representative_paths() -> None:
    _, artifact = engine_module.run_monte_carlo_with_visualization(_series(), _config())
    with pytest.raises(RobustnessError, match="20 to 25 representative paths"):
        replace(artifact, representative_paths=artifact.representative_paths[:19])


def test_step_bound_rejects_more_than_4096_axis_points_before_matrix_allocation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    called = False

    def should_not_allocate(*_: object) -> object:
        nonlocal called
        called = True
        raise AssertionError("matrix allocation must not run")

    monkeypatch.setattr(engine_module, "_simulate_matrix", should_not_allocate)
    series = _series(tuple(0.0 for _ in range(MAX_VISUALIZATION_STEPS)))
    with pytest.raises(
        RobustnessError,
        match=r"at most 4095 trades \(4096 balance steps including the initial balance\)",
    ):
        engine_module.run_monte_carlo_with_visualization(series, _config(20))
    assert not called


def test_visualization_step_bound_does_not_restrict_aggregate_only_run() -> None:
    series = _series(tuple(0.0 for _ in range(MAX_VISUALIZATION_STEPS)))
    result = engine_module.run_monte_carlo(series, _config(1))
    assert result.n_simulations == 1


def test_maximum_axis_and_point_count_are_accepted() -> None:
    series = _series(tuple(0.0 for _ in range(MAX_VISUALIZATION_STEPS - 1)))
    _, artifact = engine_module.run_monte_carlo_with_visualization(series, _config(25))
    curves = (
        artifact.observed,
        *artifact.percentile_curves,
        *(p.values for p in artifact.representative_paths),
    )
    assert len(artifact.step_axis) == MAX_VISUALIZATION_STEPS
    assert len(artifact.representative_paths) == 25
    assert sum(map(len, curves)) == models_module.MAX_VISUALIZATION_POINTS


def test_canonical_json_byte_cap_fails_closed(monkeypatch: pytest.MonkeyPatch) -> None:
    _, artifact = engine_module.run_monte_carlo_with_visualization(_series(), _config())
    monkeypatch.setattr(models_module, "MAX_VISUALIZATION_JSON_BYTES", 1)
    with pytest.raises(RobustnessError, match="2 MiB"):
        replace(artifact)


def test_companion_reuses_one_simulation_matrix(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = 0
    original = engine_module._simulate_matrix

    def spy(*args: object) -> object:
        nonlocal calls
        calls += 1
        return original(*args)

    monkeypatch.setattr(engine_module, "_simulate_matrix", spy)
    engine_module.run_monte_carlo_with_visualization(_series(), _config())
    assert calls == 1
