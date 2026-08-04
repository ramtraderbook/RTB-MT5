"""Tests for `rtb.optimization.runner.run_optimization()` (change
`phase-9b-candidate-optimization`, PR1, tasks 1.15-1.20).

Mandatory RED tests: written before `rtb/optimization/runner.py`
existed. Mirrors `test_sensitivity_runner.py`'s fake-tester DI pattern --
no real MT5 terminal is ever spawned by this file."""

from __future__ import annotations

import dataclasses
import inspect
from datetime import date
from pathlib import Path

import pytest

from rtb.optimization.config import OptimizationAxis, OptimizationConfig
from rtb.optimization.errors import (
    AllPointsUnprofitableError,
    NoSelectablePointError,
    OptimizationPointExecutionError,
)
from rtb.optimization.grid import generate_optimization_grid
from rtb.optimization.models import (
    OptimizationPointResult,
    build_optimization_result,
    whole_grid_unprofitable,
)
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


class TestUnprofitableVerdictIsSplitFromInconclusive:
    """`NoSelectablePointError` used to conflate FOUR causes, one of
    which is a verdict (every measured point lost money) and three of
    which are an absence of evidence. These tests pin the split at the
    engine boundary; `test_orchestrator_driver.py` pins what the driver
    then does with each.

    All four causes still produce ZERO selectable points and still raise
    a `NoSelectablePointError` -- only the SUBTYPE differs, which is what
    keeps every existing catcher working."""

    def _run(self, grid, config, base_params, fake):
        return run_optimization(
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

    def test_whole_grid_measured_and_losing_raises_the_verdict_subtype(self) -> None:
        """PINS: every point measured (20 trades >= the default floor of
        10) with a real loss and a real drawdown is a REJECTION verdict,
        raised as `AllPointsUnprofitableError`, carrying the evidence it
        was decided from."""
        grid, config, base_params = _grid(n_steps=1)  # 3 points
        fake = _FakeTester(
            [_metrics(net_profit=-10.0, max_drawdown=10.0, total_trades=20) for _ in grid]
        )

        with pytest.raises(AllPointsUnprofitableError) as excinfo:
            self._run(grid, config, base_params, fake)

        assert len(excinfo.value.point_results) == len(grid)
        assert excinfo.value.min_trades_per_point == config.min_trades_per_point
        # Still a `NoSelectablePointError` -- every existing catcher,
        # including `NONRETRYABLE_INCONCLUSIVE`'s own entry, keeps
        # matching it. That inherited classification is the fail-closed
        # backstop, not the intended path.
        assert isinstance(excinfo.value, NoSelectablePointError)

    def test_insufficient_trades_everywhere_stays_the_plain_inconclusive_error(self) -> None:
        """PINS: an UNMEASURED grid is not a verdict. Every point here
        has `net_profit <= 0` too (a 1-trade point that lost), but only
        1 trade against a floor of 10 -- absence of evidence, so the
        plain base error (INCONCLUSIVE at the driver) is raised, NOT the
        verdict subtype."""
        grid, config, base_params = _grid(n_steps=1)
        fake = _FakeTester(
            [_metrics(net_profit=-10.0, max_drawdown=10.0, total_trades=1) for _ in grid]
        )

        with pytest.raises(NoSelectablePointError) as excinfo:
            self._run(grid, config, base_params, fake)

        assert not isinstance(excinfo.value, AllPointsUnprofitableError)

    def test_zero_trade_points_are_never_a_verdict(self) -> None:
        """PINS the trap this split exists to avoid: a zero-trade point
        reports `net_profit == 0.0`, which satisfies `net_profit <= 0`.
        Without the evidence floor, a grid that never traded at all
        would read as a unanimous "it lost money" verdict."""
        grid, config, base_params = _grid(n_steps=1)
        fake = _FakeTester(
            [_metrics(net_profit=0.0, max_drawdown=0.0, total_trades=0) for _ in grid]
        )

        with pytest.raises(NoSelectablePointError) as excinfo:
            self._run(grid, config, base_params, fake)

        assert not isinstance(excinfo.value, AllPointsUnprofitableError)

    def test_mixed_grid_falls_back_to_inconclusive(self) -> None:
        """PINS the MIXED case: one measured loser, one unmeasured
        point, one degenerate-drawdown point. Zero points are selectable
        either way, but the grid does not support a unanimous verdict --
        fail toward INCONCLUSIVE, because claiming a verdict you do not
        have is the worse error."""
        grid, config, base_params = _grid(n_steps=1)
        fake = _FakeTester(
            [
                _metrics(net_profit=-10.0, max_drawdown=10.0, total_trades=20),  # measured loss
                _metrics(net_profit=-10.0, max_drawdown=10.0, total_trades=1),  # unmeasured
                _metrics(net_profit=-10.0, max_drawdown=0.0, total_trades=20),  # degenerate dd
            ]
        )

        with pytest.raises(NoSelectablePointError) as excinfo:
            self._run(grid, config, base_params, fake)

        assert not isinstance(excinfo.value, AllPointsUnprofitableError)


class TestWholeGridUnprofitablePredicate:
    """Direct unit coverage of the shared predicate
    `rtb.optimization.models.whole_grid_unprofitable()` -- the ONE
    definition of the verdict, used by both the raise site and the
    boundary writer that persists the rejection."""

    def _point(
        self, index: int = 0, *, net_profit: float, max_drawdown: float, total_trades: int
    ) -> OptimizationPointResult:
        return OptimizationPointResult(
            index=index,
            offsets={"period": 0},
            net_profit=net_profit,
            max_drawdown=max_drawdown,
            total_trades=total_trades,
        )

    def test_measured_losses_hold(self) -> None:
        points = (self._point(net_profit=-1.0, max_drawdown=5.0, total_trades=10),)
        assert whole_grid_unprofitable(points, min_trades_per_point=10) is True

    def test_exact_breakeven_with_real_trades_still_holds(self) -> None:
        """PINS the `net_profit <= 0` boundary that both Judgment Day
        judges flagged: a fully-measured grid whose every point closed at
        EXACTLY 0.0 -- real trades above the floor, a positive drawdown,
        never a loss -- still satisfies the verdict.

        That is deliberate and it is why the prose says "failed to make
        money" rather than "lost money". `mar_objective()` excludes on the
        identical `net_profit <= 0` comparison, so such a grid can never
        yield a selectable point either; calling it inconclusive would
        leave a candidate stuck at BACKTESTED that no objective will ever
        select. The distinction is only in the WORDS, and this pins that
        the words now match the comparison."""
        points = (
            self._point(0, net_profit=0.0, max_drawdown=5.0, total_trades=10),
            self._point(1, net_profit=0.0, max_drawdown=3.0, total_trades=12),
        )
        assert whole_grid_unprofitable(points, min_trades_per_point=10) is True

    def test_breakeven_below_the_trades_floor_is_not_a_verdict(self) -> None:
        """The companion half: 0.0 profit is only a verdict when the point
        was genuinely MEASURED. Below the floor it is the untraded case,
        which must stay inconclusive -- otherwise a grid that never
        traded reads as a unanimous failure."""
        points = (self._point(net_profit=0.0, max_drawdown=5.0, total_trades=9),)
        assert whole_grid_unprofitable(points, min_trades_per_point=10) is False

    def test_a_single_profitable_point_breaks_the_verdict(self) -> None:
        points = (
            self._point(0, net_profit=-1.0, max_drawdown=5.0, total_trades=10),
            self._point(1, net_profit=0.01, max_drawdown=5.0, total_trades=10),
        )
        assert whole_grid_unprofitable(points, min_trades_per_point=10) is False

    def test_empty_evidence_is_never_a_verdict(self) -> None:
        """PINS: `all()` over an empty sequence is `True`. "Zero points
        all lost money" is not a verdict about anything."""
        assert whole_grid_unprofitable((), min_trades_per_point=10) is False

    @pytest.mark.parametrize("floor", [0, -1, True, 10.0, float("nan")])
    def test_a_floor_that_is_not_a_real_int_yields_no_verdict(self, floor: object) -> None:
        """PINS the fail-closed DIRECTION on the floor itself.
        `total_trades < float('nan')` is `False`, so a NaN floor would
        admit every point as adequately measured -- fail-OPEN, toward a
        verdict this predicate has no right to claim. For a floor, the
        permissive side is the one that must be refused."""
        points = (self._point(net_profit=-1.0, max_drawdown=5.0, total_trades=0),)
        assert whole_grid_unprofitable(points, min_trades_per_point=floor) is False  # type: ignore[arg-type]

    def test_non_finite_metrics_yield_no_verdict(self) -> None:
        points = (
            self._point(net_profit=float("nan"), max_drawdown=5.0, total_trades=50),
        )
        assert whole_grid_unprofitable(points, min_trades_per_point=10) is False

    def test_builder_without_a_declared_floor_keeps_the_old_behaviour(self) -> None:
        """PINS backward compatibility: `min_trades_per_point` defaults
        to `None`, and a caller that omits it (e.g.
        `rtb.campaign.optimization_gate`'s aggregate-recompute guard)
        gets exactly the pre-split plain error, never the verdict."""
        grid, config, base_params = _grid(n_steps=1)
        points = tuple(
            OptimizationPointResult(
                index=point.index,
                offsets=point.offsets,
                net_profit=-10.0,
                max_drawdown=10.0,
                total_trades=50,
            )
            for point in grid
        )

        with pytest.raises(NoSelectablePointError) as excinfo:
            build_optimization_result(
                base_params,
                grid,
                points,
                objective=lambda _result: None,
                objective_name="always-none",
            )

        assert not isinstance(excinfo.value, AllPointsUnprofitableError)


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


class TestPerPointReportObserver:
    """`on_point_report` is observational and cannot reach the verdict.

    The observer exists so the aggregate report can carry per-point
    metric detail. `OptimizationPointResult` was deliberately NOT
    widened for it: that model is recomputed by exact equality in
    `optimization_gate` and serialized as the gate's evidence, so a
    presentation field there would move evidence bytes.
    """

    def _run(self, observer, *, profits=(300.0, -50.0, 200.0)):
        grid, config, base_params = _grid(n_steps=1)
        fake = _FakeTester([_metrics(net_profit=p) for p in profits])
        return run_optimization(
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
            on_point_report=observer,
        )

    def test_it_fires_exactly_once_per_grid_point(self) -> None:
        # Pins the COUNT, not merely that it fires. A duplicated observer
        # block would double every point's work while leaving every
        # assertion about the RESULT green -- the collector is keyed by
        # index, so the second call silently overwrites the first.
        seen: list[int] = []
        result = self._run(lambda point, report: seen.append(point.index))
        assert seen == [point.index for point in result.grid_points]

    def test_an_observer_cannot_rewrite_the_recorded_grid(self) -> None:
        """The channel a re-judgment found, closed and pinned.

        `OptimizationGridPoint` is frozen, which stops an observer
        REBINDING `point.params` and stops nothing else: the mapping
        underneath is an ordinary dict, and the same dict object is
        aliased into `grid` -> `OptimizationResult.grid_points`, which
        `optimization_gate` recomputes for exact equality and serializes
        as the gate's evidence. `point.params[axis] = x` needs no bypass.
        """
        attempts: list[Exception] = []

        def vandal(point: object, report: object) -> None:
            try:
                point.params["period"] = 999.0  # type: ignore[index]
            except Exception as exc:  # noqa: BLE001 -- the refusal IS the assertion
                attempts.append(exc)
                raise

        result = self._run(vandal)
        assert attempts, "the observer's write neither raised nor was attempted"
        assert all(isinstance(exc, TypeError) for exc in attempts)
        assert all(
            dict(point.params).get("period") != 999.0 for point in result.grid_points
        )

    def test_the_observer_still_sees_the_real_coordinates(self) -> None:
        # The copy must not cost the observer what it came for: a report
        # keyed by a point whose parameters were hidden is useless.
        seen: list[dict] = []
        result = self._run(lambda point, report: seen.append(dict(point.params)))
        assert seen == [dict(point.params) for point in result.grid_points]

    def test_it_sees_the_report_that_produced_its_own_point(self) -> None:
        pairs: list[tuple[int, float]] = []
        self._run(
            lambda point, report: pairs.append(
                (point.index, report.metrics.total_net_profit)
            )
        )
        assert pairs == [(0, 300.0), (1, -50.0), (2, 200.0)]

    def test_a_raising_observer_does_not_fail_the_grid(self) -> None:
        def explode(point: object, report: object) -> None:
            raise RuntimeError("reporting is not allowed to cost a measurement")

        quiet = self._run(None)
        loud = self._run(explode)
        assert [p.to_dict() for p in loud.point_results] == [
            p.to_dict() for p in quiet.point_results
        ]
        assert loud.best_index == quiet.best_index

    def test_the_point_result_is_recorded_before_the_observer_runs(self) -> None:
        # The ordering IS the guarantee. `BacktestReport`/`BacktestMetrics`
        # are frozen today, so an observer cannot mutate what it is handed
        # -- but recording first means the evidence is fixed before any
        # third-party code touches the report at all, which does not
        # depend on that frozenness surviving a future refactor.
        # Anchored on the CALL, not on its argument list -- a first
        # version matched `on_point_report(point, report)` literally and
        # broke the moment the point started being copied on the way out,
        # which is a change to what is handed over, not to the ordering
        # this test exists to pin.
        source = inspect.getsource(run_optimization)
        assert source.index("point_results.append(") < source.index("on_point_report(")

    def test_the_ordering_pin_above_is_a_source_check_and_here_is_why(self) -> None:
        # Stated rather than hidden: with `BacktestReport` frozen and the
        # point handed over as a copy, an observer has NO channel through
        # which a before-vs-after ordering could change an observable
        # value -- which is the point of those two locks. So there is no
        # behavioural discriminator left to write, and a source check is
        # the honest remaining tool. If a future change gives the
        # observer a mutable channel, THAT is when a behavioural test
        # becomes both possible and necessary.
        report = _FakeTester([_metrics(net_profit=1.0)]).parse_report_fn(Path("x"))
        assert dataclasses.is_dataclass(report)
        assert report.__dataclass_params__.frozen  # type: ignore[attr-defined]

    def test_the_report_handed_over_is_frozen(self) -> None:
        # The second lock on the same door, pinned so that unfreezing
        # either model fails HERE rather than silently widening what an
        # observer can reach.
        import dataclasses

        captured: list[BacktestReport] = []
        self._run(lambda point, report: captured.append(report))
        assert captured
        with pytest.raises(dataclasses.FrozenInstanceError):
            captured[0].metrics.total_net_profit = -1.0  # type: ignore[misc]

    def test_omitting_the_observer_changes_nothing(self) -> None:
        # It defaults to None and every existing caller omits it, so the
        # no-observer path must stay byte-identical to the pre-change
        # behaviour.
        grid, config, base_params = _grid(n_steps=1)
        profits = [300.0, -50.0, 200.0]

        def _call(**extra: object):
            fake = _FakeTester([_metrics(net_profit=p) for p in profits])
            return run_optimization(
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
                **extra,
            )

        assert _call().to_json() == _call(on_point_report=None).to_json()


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
