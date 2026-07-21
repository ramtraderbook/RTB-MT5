"""Tests for `rtb.optimization.runner.run_optimization()` (change
`phase-9b-candidate-optimization`, PR1, tasks 1.15-1.20).

Mandatory RED tests: written before `rtb/optimization/runner.py`
existed. Mirrors `test_sensitivity_runner.py`'s fake-tester DI pattern --
no real MT5 terminal is ever spawned by this file."""

from __future__ import annotations

import inspect
from datetime import date
from pathlib import Path

import pytest

from rtb.optimization.config import OptimizationAxis, OptimizationConfig
from rtb.optimization.errors import NoSelectablePointError, OptimizationPointExecutionError
from rtb.optimization.grid import generate_optimization_grid
from rtb.optimization.runner import run_optimization
from rtb.tester.errors import BacktestError, ReportParseError
from rtb.tester.report import BacktestMetrics, BacktestReport

_FROM_DATE = date(2020, 1, 1)
_TO_DATE = date(2020, 6, 30)

_APPROVED = object()  # opaque placeholder -- never inspected by the runner itself
_EX5_PATH = "C:/MT5/Research-01/MQL5/Experts/strategy.ex5"


def _metrics(
    *, net_profit: float, max_drawdown: float = 10.0, total_trades: int = 20
) -> BacktestMetrics:
    return BacktestMetrics(
        total_net_profit=net_profit,
        gross_profit=max(net_profit, 0.0) + 50.0,
        gross_loss=min(net_profit, 0.0) - 50.0,
        profit_factor=1.5,
        expected_payoff=net_profit / max(total_trades, 1),
        total_trades=total_trades,
        max_drawdown=max_drawdown,
        max_drawdown_percent=5.0,
    )


class _FakeTester:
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


def _grid(n_steps: int = 1, base_params: dict | None = None):
    base_params = base_params if base_params is not None else {"period": 14.0}
    config = OptimizationConfig(axes=(OptimizationAxis(name="period", step=1.0, n_steps=n_steps),))
    return generate_optimization_grid(base_params, config), config, base_params


class TestMissingWindowKwargsIsConstructionError:
    def test_missing_from_date_and_to_date_raises_before_any_point_runs(self) -> None:
        grid, config, base_params = _grid()
        fake = _FakeTester([])

        with pytest.raises(TypeError):
            run_optimization(  # type: ignore[call-arg]
                _APPROVED,
                _EX5_PATH,
                grid,
                config,
                base_params=base_params,
                symbol="EURUSD",
                period="H1",
                run_backtest_fn=fake.run_backtest_fn,
                parse_report_fn=fake.parse_report_fn,
            )
        assert len(fake.run_backtest_calls) == 0

    def test_from_date_and_to_date_are_required_keyword_only_no_default(self) -> None:
        signature = inspect.signature(run_optimization)
        for name in ("from_date", "to_date"):
            param = signature.parameters[name]
            assert param.kind is inspect.Parameter.KEYWORD_ONLY
            assert param.default is inspect.Parameter.empty


class TestPerPointExecutionFailureAbortsRun:
    def test_run_backtest_failure_raises_point_execution_error_no_partial_aggregation(
        self,
    ) -> None:
        grid, config, base_params = _grid(n_steps=2)  # 5 points
        failing = _FailingRunBacktest(fail_at_call=3)

        with pytest.raises(OptimizationPointExecutionError, match="grid point 2"):
            run_optimization(
                _APPROVED,
                _EX5_PATH,
                grid,
                config,
                base_params=base_params,
                symbol="EURUSD",
                period="H1",
                from_date=_FROM_DATE,
                to_date=_TO_DATE,
                run_backtest_fn=failing.run_backtest_fn,
                parse_report_fn=failing.parse_report_fn,
            )

    def test_report_parse_failure_raises_point_execution_error(self) -> None:
        grid, config, base_params = _grid(n_steps=1)

        def _run_backtest_fn(approved: object, ex5_path: object, **kwargs: object) -> Path:
            return Path("C:/fake/report.htm")

        def _parse_report_fn(path: Path) -> BacktestReport:
            raise ReportParseError("simulated malformed report")

        with pytest.raises(OptimizationPointExecutionError, match="grid point 0"):
            run_optimization(
                _APPROVED,
                _EX5_PATH,
                grid,
                config,
                base_params=base_params,
                symbol="EURUSD",
                period="H1",
                from_date=_FROM_DATE,
                to_date=_TO_DATE,
                run_backtest_fn=_run_backtest_fn,
                parse_report_fn=_parse_report_fn,
            )


class TestZeroSelectablePointsRaises:
    def test_every_point_degenerate_raises_no_selectable_point_error(self) -> None:
        grid, config, base_params = _grid(n_steps=1)  # 3 points
        fake = _FakeTester([_metrics(net_profit=-10.0) for _ in range(len(grid))])

        with pytest.raises(NoSelectablePointError):
            run_optimization(
                _APPROVED,
                _EX5_PATH,
                grid,
                config,
                base_params=base_params,
                symbol="EURUSD",
                period="H1",
                from_date=_FROM_DATE,
                to_date=_TO_DATE,
                run_backtest_fn=fake.run_backtest_fn,
                parse_report_fn=fake.parse_report_fn,
            )


class TestBestPointSelectionTieBreak:
    def test_tie_breaks_to_lowest_index(self) -> None:
        grid, config, base_params = _grid(n_steps=1)  # 3 points, indices 0,1,2
        fake = _FakeTester(
            [
                _metrics(net_profit=100.0, max_drawdown=10.0),  # score 10.0
                _metrics(net_profit=200.0, max_drawdown=20.0),  # score 10.0 (tie)
                _metrics(net_profit=50.0, max_drawdown=10.0),  # score 5.0
            ]
        )
        result = run_optimization(
            _APPROVED,
            _EX5_PATH,
            grid,
            config,
            base_params=base_params,
            symbol="EURUSD",
            period="H1",
            from_date=_FROM_DATE,
            to_date=_TO_DATE,
            run_backtest_fn=fake.run_backtest_fn,
            parse_report_fn=fake.parse_report_fn,
        )
        assert result.best_index == 0
        assert result.best_score == 10.0

    def test_max_score_wins_when_no_tie(self) -> None:
        grid, config, base_params = _grid(n_steps=1)
        fake = _FakeTester(
            [
                _metrics(net_profit=50.0, max_drawdown=10.0),  # 5.0
                _metrics(net_profit=300.0, max_drawdown=10.0),  # 30.0 -- winner
                _metrics(net_profit=100.0, max_drawdown=10.0),  # 10.0
            ]
        )
        result = run_optimization(
            _APPROVED,
            _EX5_PATH,
            grid,
            config,
            base_params=base_params,
            symbol="EURUSD",
            period="H1",
            from_date=_FROM_DATE,
            to_date=_TO_DATE,
            run_backtest_fn=fake.run_backtest_fn,
            parse_report_fn=fake.parse_report_fn,
        )
        assert result.best_index == 1


class TestDeterminism:
    def test_two_identical_runs_produce_byte_identical_grid_and_best_point(self) -> None:
        grid, config, base_params = _grid(n_steps=2)
        profits = [300.0, -50.0, 200.0, -100.0, 50.0]

        fake_a = _FakeTester([_metrics(net_profit=p) for p in profits])
        result_a = run_optimization(
            _APPROVED,
            _EX5_PATH,
            grid,
            config,
            base_params=base_params,
            symbol="EURUSD",
            period="H1",
            from_date=_FROM_DATE,
            to_date=_TO_DATE,
            run_backtest_fn=fake_a.run_backtest_fn,
            parse_report_fn=fake_a.parse_report_fn,
        )

        fake_b = _FakeTester([_metrics(net_profit=p) for p in profits])
        result_b = run_optimization(
            _APPROVED,
            _EX5_PATH,
            grid,
            config,
            base_params=base_params,
            symbol="EURUSD",
            period="H1",
            from_date=_FROM_DATE,
            to_date=_TO_DATE,
            run_backtest_fn=fake_b.run_backtest_fn,
            parse_report_fn=fake_b.parse_report_fn,
        )

        assert result_a.to_json() == result_b.to_json()


class TestPerPointCwdIsolation:
    def test_shared_cwd_is_split_into_a_per_point_subdirectory(self) -> None:
        grid, config, base_params = _grid(n_steps=1)  # 3 points
        fake = _FakeTester([_metrics(net_profit=50.0) for _ in range(len(grid))])

        run_optimization(
            _APPROVED,
            _EX5_PATH,
            grid,
            config,
            base_params=base_params,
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


class TestBaseParamsThreadedVerbatimNoReconstruction:
    """Judgment Day FIX-1 (CRITICAL): `run_optimization()` takes
    `base_params` as an explicit, required, no-default keyword-only
    argument and threads it VERBATIM into `OptimizationResult.
    base_params` -- it is NEVER reconstructed via arithmetic from a grid
    point's own `params`/`offsets` (the pre-fix `_reconstruct_base_
    params()`, which inverted `base + offset*step` and was NOT an exact
    inverse for non-dyadic floats). Mirrors `rtb.sensitivity.runner.
    run_sensitivity()`'s own exact-read discipline (`base_params =
    grid[0].params`)."""

    def test_base_params_is_a_required_keyword_only_no_default_argument(self) -> None:
        signature = inspect.signature(run_optimization)
        param = signature.parameters["base_params"]
        assert param.kind is inspect.Parameter.KEYWORD_ONLY
        assert param.default is inspect.Parameter.empty

    def test_fractional_float_axis_base_params_is_byte_identical_not_reconstructed(
        self,
    ) -> None:
        """`base=0.1`, `step=0.7` is NOT float-invertible via
        `point.params[name] - offset*step` -- a pre-fix reconstruction
        would silently disagree with the caller's own exact
        `base_params` at the bit level. `result.base_params` must equal
        the caller-supplied `base_params` EXACTLY (`==`, not merely
        numerically close), for every grid point in the fixture,
        including grid point 0 (whose own offsets are all `-n_steps`,
        never a distinguished "baseline" the way sensitivity's OAT grid
        has one at index 0)."""
        fractional_base_params = {"period": 0.1}
        config = OptimizationConfig(
            axes=(OptimizationAxis(name="period", step=0.7, n_steps=2),)
        )
        grid = generate_optimization_grid(fractional_base_params, config)
        # Sanity check that this fixture actually reproduces the
        # non-invertibility this fix targets: naive float reconstruction
        # from grid point 0 must NOT equal the exact original.
        point_0 = grid[0]
        naive_reconstruction = {
            "period": point_0.params["period"] - point_0.offsets["period"] * config.axes[0].step
        }
        assert naive_reconstruction != fractional_base_params

        fake = _FakeTester([_metrics(net_profit=50.0) for _ in range(len(grid))])
        result = run_optimization(
            _APPROVED,
            _EX5_PATH,
            grid,
            config,
            base_params=fractional_base_params,
            symbol="EURUSD",
            period="H1",
            from_date=_FROM_DATE,
            to_date=_TO_DATE,
            run_backtest_fn=fake.run_backtest_fn,
            parse_report_fn=fake.parse_report_fn,
        )

        assert result.base_params == fractional_base_params

    def test_run_optimization_source_never_reconstructs_base_params(self) -> None:
        import rtb.optimization.runner as runner_module

        source = inspect.getsource(runner_module)
        assert "_reconstruct_base_params" not in source


class TestNeverReferencesOOSWindow:
    def test_run_optimization_source_never_mentions_oos_fields(self) -> None:
        import rtb.optimization.runner as runner_module

        source = inspect.getsource(runner_module)
        assert "oos_start_utc" not in source
        assert "oos_end_utc" not in source
