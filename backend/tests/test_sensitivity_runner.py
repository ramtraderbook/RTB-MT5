"""Tests for `rtb.sensitivity.runner.run_sensitivity()` (change
`campaign-sensitivity`, PR2, tasks 6.1-6.4).

Mandatory RED tests: written before `rtb/sensitivity/runner.py` existed.
Every test here injects FAKE `run_backtest_fn`/`parse_report_fn`
callables (mirrors `test_walkforward_runner.py`'s `_FakeTester`/
`_FailingRunBacktest` fixture pattern, flat test-file convention, no
separate conftest) -- no real MT5 terminal is ever spawned by this file.
`approved`/`ex5_path` are opaque placeholders here: the runner never
inspects them itself, it only forwards them to the injected
`run_backtest_fn`.
"""

from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest
from backend.tests.test_sensitivity_profile_plan import no_external_execution  # noqa: F401

from rtb.sensitivity.config import ParameterPerturbation, SensitivityConfig
from rtb.sensitivity.errors import (
    GridPointExecutionError,
    GridSpecError,
    InsufficientPointTradesError,
)
from rtb.sensitivity.grid import generate_perturbation_grid
from rtb.sensitivity.models import GridPoint, GridPointResult
from rtb.sensitivity.runner import run_sensitivity
from rtb.tester.errors import BacktestError, ReportParseError
from rtb.tester.report import BacktestMetrics, BacktestReport

_FROM_DATE = date(2020, 1, 1)
_TO_DATE = date(2020, 6, 30)

_APPROVED = object()  # opaque placeholder -- never inspected by the runner itself
_EX5_PATH = "C:/MT5/Research-01/MQL5/Experts/strategy.ex5"


def _metrics(*, net_profit: float, total_trades: int = 15) -> BacktestMetrics:
    return BacktestMetrics(
        total_net_profit=net_profit,
        gross_profit=max(net_profit, 0.0) + 50.0,
        gross_loss=min(net_profit, 0.0) - 50.0,
        profit_factor=1.5,
        expected_payoff=net_profit / max(total_trades, 1),
        total_trades=total_trades,
        max_drawdown=100.0,
        max_drawdown_percent=5.0,
    )


class _FakeTester:
    """A real, standalone double for `run_backtest_fn`/`parse_report_fn`
    (not a mock) -- records every dispatched point and returns
    caller-scripted `BacktestMetrics` per call index."""

    def __init__(self, metrics_sequence: list[BacktestMetrics]) -> None:
        self._metrics_sequence = metrics_sequence
        self.run_backtest_calls: list[dict[str, object]] = []
        self.parse_report_calls: list[Path] = []

    def run_backtest_fn(self, approved: object, ex5_path: object, **kwargs: object) -> Path:
        self.run_backtest_calls.append({"approved": approved, "ex5_path": ex5_path, **kwargs})
        return Path(f"C:/fake/report_{len(self.run_backtest_calls)}.htm")

    def parse_report_fn(self, path: Path) -> BacktestReport:
        self.parse_report_calls.append(path)
        index = len(self.parse_report_calls) - 1
        return BacktestReport(metrics=self._metrics_sequence[index], deals=())


class _FailingRunBacktest:
    """Fails on the Nth call (1-indexed); every earlier call succeeds
    with a passing point."""

    def __init__(self, fail_at_call: int) -> None:
        self._fail_at_call = fail_at_call
        self._calls = 0

    def run_backtest_fn(self, approved: object, ex5_path: object, **kwargs: object) -> Path:
        self._calls += 1
        if self._calls == self._fail_at_call:
            raise BacktestError("simulated tester crash")
        return Path(f"C:/fake/report_{self._calls}.htm")

    def parse_report_fn(self, path: Path) -> BacktestReport:
        return BacktestReport(metrics=_metrics(net_profit=100.0), deals=())


def _grid(n_steps: int = 2, base_params: dict | None = None):
    base_params = base_params if base_params is not None else {"period": 14}
    config = SensitivityConfig(
        perturbations=(ParameterPerturbation(name="period", step=1, n_steps=n_steps),)
    )
    return generate_perturbation_grid(base_params, config), config


class TestPerPointDispatchOrder:
    def test_n_points_dispatch_n_run_backtest_calls_in_grid_order(self) -> None:
        grid, config = _grid(n_steps=2)
        fake = _FakeTester([_metrics(net_profit=100.0) for _ in range(len(grid))])

        result = run_sensitivity(
            _APPROVED,
            _EX5_PATH,
            grid,
            config,
            symbol="EURUSD",
            period="H1",
            from_date=_FROM_DATE,
            to_date=_TO_DATE,
            run_backtest_fn=fake.run_backtest_fn,
            parse_report_fn=fake.parse_report_fn,
        )

        assert len(fake.run_backtest_calls) == len(grid)
        assert len(result.point_results) == len(grid)
        dispatched_inputs = [call["inputs"] for call in fake.run_backtest_calls]
        expected_inputs = [point.params for point in grid]
        assert dispatched_inputs == expected_inputs

    def test_one_point_result_per_grid_point(self) -> None:
        grid, config = _grid(n_steps=1)
        fake = _FakeTester([_metrics(net_profit=50.0) for _ in range(len(grid))])

        result = run_sensitivity(
            _APPROVED,
            _EX5_PATH,
            grid,
            config,
            symbol="EURUSD",
            period="H1",
            from_date=_FROM_DATE,
            to_date=_TO_DATE,
            run_backtest_fn=fake.run_backtest_fn,
            parse_report_fn=fake.parse_report_fn,
        )

        assert [pr.index for pr in result.point_results] == [p.index for p in grid]
        assert all(pr.net_profit == 50.0 for pr in result.point_results)


class TestInsufficientPointTrades:
    def test_point_below_min_trades_raises_no_partial_result(self) -> None:
        grid, config = _grid(n_steps=1)  # 3 points
        fake = _FakeTester(
            [
                _metrics(net_profit=50.0, total_trades=15),
                _metrics(net_profit=50.0, total_trades=3),  # below min_trades_per_point
                _metrics(net_profit=50.0, total_trades=15),
            ]
        )

        with pytest.raises(InsufficientPointTradesError, match="grid point 1"):
            run_sensitivity(
                _APPROVED,
                _EX5_PATH,
                grid,
                config,
                symbol="EURUSD",
                period="H1",
                from_date=_FROM_DATE,
                to_date=_TO_DATE,
                run_backtest_fn=fake.run_backtest_fn,
                parse_report_fn=fake.parse_report_fn,
            )

        # Only 2 run_backtest calls happened before the raise -- no
        # partial SensitivityResult ever escapes this function.
        assert len(fake.run_backtest_calls) == 2


class TestMidLoopBacktestFailure:
    def test_run_backtest_failure_raises_grid_point_execution_error(self) -> None:
        grid, config = _grid(n_steps=2)  # 5 points
        failing = _FailingRunBacktest(fail_at_call=3)

        with pytest.raises(GridPointExecutionError, match="grid point 2"):
            run_sensitivity(
                _APPROVED,
                _EX5_PATH,
                grid,
                config,
                symbol="EURUSD",
                period="H1",
                from_date=_FROM_DATE,
                to_date=_TO_DATE,
                run_backtest_fn=failing.run_backtest_fn,
                parse_report_fn=failing.parse_report_fn,
            )


class TestPartialGridResume:
    def test_retry_dispatches_only_points_missing_from_durable_evidence(self) -> None:
        grid, config = _grid(n_steps=2)
        persisted: dict[int, GridPointResult] = {}
        first = _FakeTester([_metrics(net_profit=100.0) for _ in range(2)])

        def persist(point: GridPoint, report: BacktestReport) -> int:
            backtest_id = 1000 + point.index
            persisted[point.index] = GridPointResult(
                index=point.index,
                param_name=point.param_name,
                offset=point.offset,
                net_profit=report.metrics.total_net_profit,
                profit_factor=report.metrics.profit_factor,
                expected_payoff=report.metrics.expected_payoff,
                total_trades=report.metrics.total_trades,
                max_drawdown=report.metrics.max_drawdown,
                max_drawdown_percent=report.metrics.max_drawdown_percent,
                backtest_id=backtest_id,
            )
            if point.index == 1:
                raise BacktestError("simulated crash after two durable points")
            return backtest_id

        with pytest.raises(BacktestError, match="after two durable points"):
            run_sensitivity(
                _APPROVED,
                _EX5_PATH,
                grid,
                config,
                symbol="EURUSD",
                period="H1",
                from_date=_FROM_DATE,
                to_date=_TO_DATE,
                run_backtest_fn=first.run_backtest_fn,
                parse_report_fn=first.parse_report_fn,
                load_point_result_fn=lambda point: persisted.get(point.index),
                persist_point_report_fn=persist,
            )

        assert set(persisted) == {0, 1}

        retry = _FakeTester(
            [_metrics(net_profit=100.0) for _ in range(len(grid) - len(persisted))]
        )

        def persist_retry(point: GridPoint, report: BacktestReport) -> int:
            backtest_id = 1000 + point.index
            persisted[point.index] = GridPointResult(
                index=point.index,
                param_name=point.param_name,
                offset=point.offset,
                net_profit=report.metrics.total_net_profit,
                profit_factor=report.metrics.profit_factor,
                expected_payoff=report.metrics.expected_payoff,
                total_trades=report.metrics.total_trades,
                max_drawdown=report.metrics.max_drawdown,
                max_drawdown_percent=report.metrics.max_drawdown_percent,
                backtest_id=backtest_id,
            )
            return backtest_id

        result = run_sensitivity(
            _APPROVED,
            _EX5_PATH,
            grid,
            config,
            symbol="EURUSD",
            period="H1",
            from_date=_FROM_DATE,
            to_date=_TO_DATE,
            run_backtest_fn=retry.run_backtest_fn,
            parse_report_fn=retry.parse_report_fn,
            load_point_result_fn=lambda point: persisted.get(point.index),
            persist_point_report_fn=persist_retry,
        )

        assert [call["inputs"] for call in retry.run_backtest_calls] == [
            point.params for point in grid[2:]
        ]
        assert [point.backtest_id for point in result.point_results] == [
            1000 + point.index for point in grid
        ]

    def test_report_parse_failure_raises_grid_point_execution_error(self) -> None:
        grid, config = _grid(n_steps=1)  # 3 points

        def _run_backtest_fn(approved: object, ex5_path: object, **kwargs: object) -> Path:
            return Path("C:/fake/report.htm")

        def _parse_report_fn(path: Path) -> BacktestReport:
            raise ReportParseError("simulated malformed report")

        with pytest.raises(GridPointExecutionError, match="grid point 0"):
            run_sensitivity(
                _APPROVED,
                _EX5_PATH,
                grid,
                config,
                symbol="EURUSD",
                period="H1",
                from_date=_FROM_DATE,
                to_date=_TO_DATE,
                run_backtest_fn=_run_backtest_fn,
                parse_report_fn=_parse_report_fn,
            )


class TestPerPointCwdIsolation:
    def test_shared_cwd_is_split_into_a_per_point_subdirectory(self) -> None:
        grid, config = _grid(n_steps=1)  # 3 points
        fake = _FakeTester([_metrics(net_profit=50.0) for _ in range(len(grid))])

        run_sensitivity(
            _APPROVED,
            _EX5_PATH,
            grid,
            config,
            symbol="EURUSD",
            period="H1",
            from_date=_FROM_DATE,
            to_date=_TO_DATE,
            run_backtest_fn=fake.run_backtest_fn,
            parse_report_fn=fake.parse_report_fn,
            cwd="C:/fake/job",
        )

        dispatched_cwds = [call["cwd"] for call in fake.run_backtest_calls]
        assert dispatched_cwds == [
            Path("C:/fake/job") / "point_0",
            Path("C:/fake/job") / "point_1",
            Path("C:/fake/job") / "point_2",
        ]
        assert len(set(dispatched_cwds)) == 3


class TestSameWindowForEveryPoint:
    def test_every_point_dispatched_over_the_same_from_to_date(self) -> None:
        grid, config = _grid(n_steps=1)
        fake = _FakeTester([_metrics(net_profit=50.0) for _ in range(len(grid))])

        run_sensitivity(
            _APPROVED,
            _EX5_PATH,
            grid,
            config,
            symbol="EURUSD",
            period="H1",
            from_date=_FROM_DATE,
            to_date=_TO_DATE,
            run_backtest_fn=fake.run_backtest_fn,
            parse_report_fn=fake.parse_report_fn,
        )

        assert all(call["from_date"] == _FROM_DATE for call in fake.run_backtest_calls)
        assert all(call["to_date"] == _TO_DATE for call in fake.run_backtest_calls)


class TestByteIdenticalReplay:
    def test_same_fake_fixtures_run_twice_produce_equal_json(self) -> None:
        grid, config = _grid(n_steps=2)
        profits = [300.0, -50.0, 200.0, -100.0, 50.0]

        fake_a = _FakeTester([_metrics(net_profit=p) for p in profits])
        result_a = run_sensitivity(
            _APPROVED,
            _EX5_PATH,
            grid,
            config,
            symbol="EURUSD",
            period="H1",
            from_date=_FROM_DATE,
            to_date=_TO_DATE,
            run_backtest_fn=fake_a.run_backtest_fn,
            parse_report_fn=fake_a.parse_report_fn,
        )

        fake_b = _FakeTester([_metrics(net_profit=p) for p in profits])
        result_b = run_sensitivity(
            _APPROVED,
            _EX5_PATH,
            grid,
            config,
            symbol="EURUSD",
            period="H1",
            from_date=_FROM_DATE,
            to_date=_TO_DATE,
            run_backtest_fn=fake_b.run_backtest_fn,
            parse_report_fn=fake_b.parse_report_fn,
        )

        assert result_a.to_json() == result_b.to_json()


class TestFloatPerturbedValueSerializationPinned:
    """Task 3.5 note (test-pinned, not a blocker): a float perturbed
    value forwarded as `inputs=` is the exact unrounded arithmetic
    result -- e.g. `0.1 + 1*0.05 == 0.15000000000000002` in binary
    floating point -- this is deterministic but NOT quantized; this test
    pins that exact documented behavior rather than silently rounding
    it away."""

    def test_ugly_float_perturbed_value_is_forwarded_verbatim(self) -> None:
        config = SensitivityConfig(
            perturbations=(ParameterPerturbation(name="lots", step=0.05, n_steps=1),)
        )
        grid = generate_perturbation_grid({"lots": 0.1}, config)
        fake = _FakeTester([_metrics(net_profit=50.0) for _ in range(len(grid))])

        run_sensitivity(
            _APPROVED,
            _EX5_PATH,
            grid,
            config,
            symbol="EURUSD",
            period="H1",
            from_date=_FROM_DATE,
            to_date=_TO_DATE,
            run_backtest_fn=fake.run_backtest_fn,
            parse_report_fn=fake.parse_report_fn,
        )

        plus_one_index = next(point.index for point in grid if point.offset == 1)
        plus_one_call = fake.run_backtest_calls[plus_one_index]
        assert plus_one_call["inputs"]["lots"] == 0.1 + 1 * 0.05
        assert plus_one_call["inputs"]["lots"] != 0.15  # the ugly, unrounded artifact


class TestGridCapReCheckedAtDispatch:
    """Resilience SUGGESTION fix: `run_sensitivity()` enforces
    `SensitivityConfig.max_grid_points` itself, at dispatch time, not
    only via `generate_perturbation_grid()` -- a caller passing a
    hand-built `grid` that bypasses grid generation must not be able to
    dispatch an unbounded number of backtests."""

    def test_hand_built_grid_exceeding_max_grid_points_rejected_before_dispatch(
        self,
    ) -> None:
        config = SensitivityConfig(
            perturbations=(ParameterPerturbation(name="period", step=1, n_steps=1),),
            max_grid_points=3,
        )
        oversized_grid = (
            GridPoint(index=0, param_name=None, offset=0, params={"period": 14}),
            GridPoint(index=1, param_name="period", offset=1, params={"period": 15}),
            GridPoint(index=2, param_name="period", offset=2, params={"period": 16}),
            GridPoint(index=3, param_name="period", offset=3, params={"period": 17}),
        )
        fake = _FakeTester([])

        with pytest.raises(GridSpecError, match="max_grid_points"):
            run_sensitivity(
                _APPROVED,
                _EX5_PATH,
                oversized_grid,
                config,
                symbol="EURUSD",
                period="H1",
                from_date=_FROM_DATE,
                to_date=_TO_DATE,
                run_backtest_fn=fake.run_backtest_fn,
                parse_report_fn=fake.parse_report_fn,
            )

        assert len(fake.run_backtest_calls) == 0


class TestBaselineMustBeAtIndexZero:
    """FIX 7: `run_sensitivity()` asserts `grid[0].param_name is None`
    (a genuine baseline point) BEFORE using `grid[0].params` as
    `base_params` -- fails fast at the runner instead of silently
    dispatching every point's backtest first and only being caught
    downstream by the sensitivity gate's own evidence guard."""

    def test_non_baseline_grid_zero_raises_grid_spec_error_before_any_dispatch(self) -> None:
        hand_built_grid = (
            GridPoint(index=0, param_name="period", offset=1, params={"period": 15}),
            GridPoint(index=1, param_name="period", offset=2, params={"period": 16}),
        )
        config = SensitivityConfig(
            perturbations=(ParameterPerturbation(name="period", step=1, n_steps=2),)
        )
        fake = _FakeTester([])

        with pytest.raises(GridSpecError, match="baseline"):
            run_sensitivity(
                _APPROVED,
                _EX5_PATH,
                hand_built_grid,
                config,
                symbol="EURUSD",
                period="H1",
                from_date=_FROM_DATE,
                to_date=_TO_DATE,
                run_backtest_fn=fake.run_backtest_fn,
                parse_report_fn=fake.parse_report_fn,
            )

        # Fails BEFORE any backtest dispatch -- not merely before
        # aggregation.
        assert len(fake.run_backtest_calls) == 0


class TestEmptyGridFailsClosed:
    def test_empty_grid_raises_typed_error(self) -> None:
        config = SensitivityConfig(
            perturbations=(ParameterPerturbation(name="period", step=1, n_steps=1),)
        )
        fake = _FakeTester([])

        with pytest.raises(GridSpecError):
            run_sensitivity(
                _APPROVED,
                _EX5_PATH,
                (),
                config,
                symbol="EURUSD",
                period="H1",
                from_date=_FROM_DATE,
                to_date=_TO_DATE,
                run_backtest_fn=fake.run_backtest_fn,
                parse_report_fn=fake.parse_report_fn,
            )
        assert len(fake.run_backtest_calls) == 0


def test_percentage_oat_runner_reuses_all_points_without_new_fake_dispatch(monkeypatch):
    from unittest.mock import Mock

    from rtb.optimization.profile_config import EligibleParameter, PercentAxis
    from rtb.sensitivity.profile_config import PercentageOatConfig

    config = PercentageOatConfig(
        (PercentAxis("period"),), (EligibleParameter("period", "int", 10, 0, 100),),
        "strategy", "r1",
    )
    grid = generate_perturbation_grid({"period": 20}, config)
    fake = _FakeTester([_metrics(net_profit=100.0)] * len(grid))
    outcomes = {}

    def reuse(point):
        return outcomes.get(point.index)

    result = run_sensitivity(
        _APPROVED, _EX5_PATH, grid, config, symbol="EURUSD", period="H1",
        from_date=_FROM_DATE, to_date=_TO_DATE,
        run_backtest_fn=fake.run_backtest_fn, parse_report_fn=fake.parse_report_fn,
        load_point_result_fn=reuse,
    )
    outcomes.update({point.index: point for point in result.point_results})
    forbidden = Mock(side_effect=AssertionError("resume must not dispatch"))
    repeated = run_sensitivity(
        _APPROVED, _EX5_PATH, grid, config, symbol="EURUSD", period="H1",
        from_date=_FROM_DATE, to_date=_TO_DATE,
        run_backtest_fn=forbidden, parse_report_fn=forbidden,
        load_point_result_fn=reuse,
    )
    assert repeated == result and len(fake.run_backtest_calls) == 5
    forbidden.assert_not_called()
