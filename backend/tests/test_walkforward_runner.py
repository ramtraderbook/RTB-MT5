"""Tests for `rtb.walkforward.runner.run_walk_forward()` (change
`campaign-walk-forward`, PR2, tasks 6.1-6.4).

Mandatory RED tests: written before `rtb/walkforward/runner.py`
existed. Every test here injects FAKE `run_backtest_fn`/`parse_report_fn`
callables (mirrors the Phase 2 fake-tester pattern,
`test_tester_backtest.py`'s `FakeBacktestRunner`) -- no real MT5
terminal is ever spawned by this file. `approved`/`ex5_path` are opaque
placeholders here: the runner never inspects them itself, it only
forwards them to the injected `run_backtest_fn`.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from rtb.tester.errors import BacktestError, ReportParseError
from rtb.tester.report import BacktestMetrics, BacktestReport
from rtb.walkforward.config import WalkForwardConfig
from rtb.walkforward.errors import (
    FoldExecutionError,
    FoldWindowError,
    InsufficientFoldTradesError,
)
from rtb.walkforward.folds import generate_fold_windows
from rtb.walkforward.professional import (
    ForwardMetrics,
    ForwardWindow,
    FrozenSelection,
    ProfessionalWalkForwardConfig,
    TrueWalkForwardEvidenceRepository,
    WalkForwardMode,
    build_forward_windows,
    run_true_walk_forward,
)
from rtb.walkforward.runner import run_walk_forward

_TRAIN_START = "2020-01-01T00:00:00Z"
_OOS_START = "2020-06-30T00:00:00Z"  # 181 days -> 5 folds of 36 days (r=1)

_APPROVED = object()  # opaque placeholder -- never inspected by the runner itself
_EX5_PATH = "C:/MT5/Research-01/MQL5/Experts/strategy.ex5"


class TestTrueWalkForwardOptimization:
    def test_anchored_windows_expand_train_and_advance_forward_only(self) -> None:
        config = ProfessionalWalkForwardConfig(
            mode=WalkForwardMode.ANCHORED,
            n_windows=3,
            train_days=60,
            validation_days=10,
            step_days=10,
        )
        windows = build_forward_windows("2025-01-01", "2025-05-01", config)
        assert [window.train_from for window in windows] == ["2025-01-01"] * 3
        assert [window.train_to for window in windows] == [
            "2025-03-01",
            "2025-03-11",
            "2025-03-21",
        ]
        assert windows[0].validation_from == "2025-03-02"
        assert windows[0].validation_to == "2025-03-11"

    def test_select_freeze_forward_stitches_only_validation_metrics(self) -> None:
        config = ProfessionalWalkForwardConfig(
            mode=WalkForwardMode.ROLLING,
            n_windows=2,
            train_days=30,
            validation_days=5,
            step_days=5,
        )
        windows = build_forward_windows("2025-01-01", "2025-03-01", config)
        selected: list[tuple[str, str]] = []
        evaluated: list[tuple[str, dict[str, object]]] = []

        def select(window):
            selected.append((window.train_from, window.train_to))
            return FrozenSelection(
                parameters={"period": window.index + 10},
                evidence_from_utc=window.train_from,
                evidence_to_utc=window.train_to,
                evidence_sha256=f"{'a' if window.index == 0 else 'b'}" * 64,
            )

        def evaluate(window, parameters):
            evaluated.append((window.validation_from, dict(parameters)))
            return ForwardMetrics(net_profit=10.0 + window.index, total_trades=5)

        result = run_true_walk_forward(windows, select_fn=select, evaluate_fn=evaluate)
        assert selected == [(w.train_from, w.train_to) for w in windows]
        assert evaluated == [
            (windows[0].validation_from, {"period": 10}),
            (windows[1].validation_from, {"period": 11}),
        ]
        assert result.total_forward_net_profit == 21.0
        assert result.total_forward_trades == 10
        assert all(fold.selection.parameters["period"] in {10, 11} for fold in result.folds)

    def test_future_informed_selection_refused_before_forward_evaluation(self) -> None:
        config = ProfessionalWalkForwardConfig(
            mode=WalkForwardMode.ANCHORED,
            n_windows=2,
            train_days=30,
            validation_days=5,
            step_days=5,
        )
        windows = build_forward_windows("2025-01-01", "2025-03-01", config)
        forward_calls = 0

        def select(window):
            return FrozenSelection(
                parameters={"period": 10},
                evidence_from_utc=window.train_from,
                evidence_to_utc=windows[window.index].validation_to,
                evidence_sha256="c" * 64,
            )

        def evaluate(window, parameters):
            nonlocal forward_calls
            forward_calls += 1
            return ForwardMetrics(net_profit=1.0, total_trades=1)

        with pytest.raises(FoldWindowError, match="future-informed"):
            run_true_walk_forward(windows, select_fn=select, evaluate_fn=evaluate)
        assert forward_calls == 0

    def test_future_informed_plan_is_refused_before_selection(self) -> None:
        selections = 0

        def select(window):
            nonlocal selections
            selections += 1
            raise AssertionError("selection must not run")

        malformed = (
            ForwardWindow(0, "2025-01-01", "2025-01-30", "2025-01-30", "2025-02-03"),
        )
        with pytest.raises(FoldWindowError, match="future-informed"):
            run_true_walk_forward(
                malformed,
                select_fn=select,
                evaluate_fn=lambda window, parameters: ForwardMetrics(1.0, 1),
            )
        assert selections == 0

    def test_legacy_fold_result_is_explicit_temporal_stability(self) -> None:
        fake = _FakeTester([_metrics(net_profit=10.0) for _ in range(2)])
        result = run_walk_forward(
            _APPROVED,
            _EX5_PATH,
            _windows(2),
            WalkForwardConfig(n_folds=2, min_fold_days=1),
            symbol="EURUSD",
            period="H1",
            run_backtest_fn=fake.run_backtest_fn,
            parse_report_fn=fake.parse_report_fn,
        )
        assert result.evidence_kind == "temporal_stability"
        assert result.satisfies_true_walk_forward is False

    def test_true_forward_evidence_is_write_once_and_campaign_config_is_pinned(self) -> None:
        from rtb.storage.schema import apply_migrations

        conn = sqlite3.connect(":memory:")
        apply_migrations(conn)
        config = ProfessionalWalkForwardConfig(
            mode=WalkForwardMode.ANCHORED,
            n_windows=2,
            train_days=30,
            validation_days=5,
            step_days=5,
        )
        windows = build_forward_windows("2025-01-01", "2025-03-01", config)
        result = run_true_walk_forward(
            windows,
            select_fn=lambda window: FrozenSelection(
                {"period": 10}, window.train_from, window.train_to, "d" * 64
            ),
            evaluate_fn=lambda window, parameters: ForwardMetrics(2.0, 3),
        )
        repo = TrueWalkForwardEvidenceRepository(conn)
        saved = repo.append(
            campaign_id=1,
            candidate_id=11,
            config=config,
            result=result,
            verdict="PASS",
            recorded_at_utc="2026-08-14T00:00:00Z",
        )
        assert saved.mode == "ANCHORED"
        with pytest.raises(sqlite3.IntegrityError, match="write-once"):
            conn.execute("UPDATE true_walk_forward_results SET verdict='FAIL'")
        different_result = run_true_walk_forward(
            windows,
            select_fn=lambda window: FrozenSelection(
                {"period": 11}, window.train_from, window.train_to, "e" * 64
            ),
            evaluate_fn=lambda window, parameters: ForwardMetrics(3.0, 4),
        )
        with pytest.raises(sqlite3.IntegrityError, match="pinned"):
            repo.append(
                campaign_id=1,
                candidate_id=12,
                config=ProfessionalWalkForwardConfig(
                    WalkForwardMode.ROLLING, 2, 30, 5, 5
                ),
                result=different_result,
                verdict="PASS",
                recorded_at_utc="2026-08-14T00:00:01Z",
            )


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
    (not a mock) -- records every dispatched fold and returns
    caller-scripted `BacktestMetrics` per call index, mirroring the
    Phase 2 `FakeBacktestRunner` pattern (filesystem/mock-free, plain
    Python objects)."""

    def __init__(self, metrics_sequence: list[BacktestMetrics]) -> None:
        self._metrics_sequence = metrics_sequence
        self.run_backtest_calls: list[dict[str, object]] = []
        self.parse_report_calls: list[Path] = []

    def run_backtest_fn(self, approved: object, ex5_path: object, **kwargs: object) -> Path:
        self.run_backtest_calls.append({"approved": approved, "ex5_path": ex5_path, **kwargs})
        # Bare, unique-per-call marker path -- parse_report_fn below maps
        # it back to the scripted metrics via call order.
        return Path(f"C:/fake/report_{len(self.run_backtest_calls)}.htm")

    def parse_report_fn(self, path: Path) -> BacktestReport:
        self.parse_report_calls.append(path)
        index = len(self.parse_report_calls) - 1
        return BacktestReport(metrics=self._metrics_sequence[index], deals=())


class _FailingRunBacktest:
    """Fails on the Nth call (1-indexed); every earlier call succeeds
    with a passing fold."""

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


def _windows(n_folds: int = 5) -> tuple:
    config = WalkForwardConfig(n_folds=n_folds, min_fold_days=1)
    return generate_fold_windows(_TRAIN_START, _OOS_START, config)


class TestPerFoldDispatchOrder:
    def test_n_folds_dispatch_n_run_backtest_calls_in_fold_order(self) -> None:
        windows = _windows(5)
        config = WalkForwardConfig(n_folds=5, min_fold_days=1)
        fake = _FakeTester([_metrics(net_profit=100.0) for _ in range(5)])

        result = run_walk_forward(
            _APPROVED,
            _EX5_PATH,
            windows,
            config,
            symbol="EURUSD",
            period="H1",
            run_backtest_fn=fake.run_backtest_fn,
            parse_report_fn=fake.parse_report_fn,
        )

        assert len(fake.run_backtest_calls) == 5
        assert len(result.fold_results) == 5
        dispatched_from_dates = [call["from_date"].isoformat() for call in fake.run_backtest_calls]
        expected_from_dates = [window.from_date for window in windows]
        assert dispatched_from_dates == expected_from_dates

    def test_one_fold_result_per_fold_window(self) -> None:
        windows = _windows(3)
        config = WalkForwardConfig(n_folds=3, min_fold_days=1)
        fake = _FakeTester([_metrics(net_profit=50.0) for _ in range(3)])

        result = run_walk_forward(
            _APPROVED,
            _EX5_PATH,
            windows,
            config,
            symbol="EURUSD",
            period="H1",
            run_backtest_fn=fake.run_backtest_fn,
            parse_report_fn=fake.parse_report_fn,
        )

        assert [fr.index for fr in result.fold_results] == [0, 1, 2]
        assert all(fr.net_profit == 50.0 for fr in result.fold_results)


class TestInsufficientFoldTrades:
    def test_fold_below_min_trades_raises_no_partial_result(self) -> None:
        windows = _windows(3)
        config = WalkForwardConfig(n_folds=3, min_fold_days=1, min_trades_per_fold=10)
        fake = _FakeTester(
            [
                _metrics(net_profit=50.0, total_trades=15),
                _metrics(net_profit=50.0, total_trades=3),  # below min_trades_per_fold
                _metrics(net_profit=50.0, total_trades=15),
            ]
        )

        with pytest.raises(InsufficientFoldTradesError, match="fold 1"):
            run_walk_forward(
                _APPROVED,
                _EX5_PATH,
                windows,
                config,
                symbol="EURUSD",
                period="H1",
                run_backtest_fn=fake.run_backtest_fn,
                parse_report_fn=fake.parse_report_fn,
            )

        # Only 2 run_backtest calls happened before the raise (fold 2 --
        # index 2 -- never dispatched) -- no partial WalkForwardResult
        # ever escapes this function on this path.
        assert len(fake.run_backtest_calls) == 2


class TestMidLoopBacktestFailure:
    def test_run_backtest_failure_raises_fold_execution_error(self) -> None:
        windows = _windows(4)
        config = WalkForwardConfig(n_folds=4, min_fold_days=1)
        failing = _FailingRunBacktest(fail_at_call=3)

        with pytest.raises(FoldExecutionError, match="fold 2"):
            run_walk_forward(
                _APPROVED,
                _EX5_PATH,
                windows,
                config,
                symbol="EURUSD",
                period="H1",
                run_backtest_fn=failing.run_backtest_fn,
                parse_report_fn=failing.parse_report_fn,
            )

    def test_report_parse_failure_raises_fold_execution_error(self) -> None:
        windows = _windows(2)
        config = WalkForwardConfig(n_folds=2, min_fold_days=1)

        def _run_backtest_fn(approved: object, ex5_path: object, **kwargs: object) -> Path:
            return Path("C:/fake/report.htm")

        def _parse_report_fn(path: Path) -> BacktestReport:
            raise ReportParseError("simulated malformed report")

        with pytest.raises(FoldExecutionError, match="fold 0"):
            run_walk_forward(
                _APPROVED,
                _EX5_PATH,
                windows,
                config,
                symbol="EURUSD",
                period="H1",
                run_backtest_fn=_run_backtest_fn,
                parse_report_fn=_parse_report_fn,
            )


class TestEmptyWindowsFailsClosed:
    """Fix 1: an empty `windows` tuple must raise a TYPED error
    (`FoldWindowError`) at `run_walk_forward()`'s own entry, never a
    bare `ZeroDivisionError` surfacing from the aggregation step."""

    def test_empty_windows_raises_typed_error_not_zero_division(self) -> None:
        config = WalkForwardConfig(n_folds=5, min_fold_days=1)
        fake = _FakeTester([])

        with pytest.raises(FoldWindowError):
            run_walk_forward(
                _APPROVED,
                _EX5_PATH,
                (),
                config,
                symbol="EURUSD",
                period="H1",
                run_backtest_fn=fake.run_backtest_fn,
                parse_report_fn=fake.parse_report_fn,
            )

        # No fold was ever dispatched -- the guard fires BEFORE the loop.
        assert len(fake.run_backtest_calls) == 0


class TestPerFoldCwdIsolation:
    """Fix 5: a caller-supplied `cwd` must NOT be forwarded verbatim to
    every fold -- that would make all N folds share one job directory,
    silently overwriting each fold's report with the next."""

    def test_shared_cwd_is_split_into_a_per_fold_subdirectory(self) -> None:
        windows = _windows(3)
        config = WalkForwardConfig(n_folds=3, min_fold_days=1)
        fake = _FakeTester([_metrics(net_profit=50.0) for _ in range(3)])

        run_walk_forward(
            _APPROVED,
            _EX5_PATH,
            windows,
            config,
            symbol="EURUSD",
            period="H1",
            run_backtest_fn=fake.run_backtest_fn,
            parse_report_fn=fake.parse_report_fn,
            cwd="C:/fake/job",
        )

        dispatched_cwds = [call["cwd"] for call in fake.run_backtest_calls]
        assert dispatched_cwds == [
            Path("C:/fake/job") / "fold_0",
            Path("C:/fake/job") / "fold_1",
            Path("C:/fake/job") / "fold_2",
        ]
        # Every fold got its OWN subdirectory -- none collide.
        assert len(set(dispatched_cwds)) == 3


class TestByteIdenticalReplay:
    def test_same_fake_fixtures_run_twice_produce_equal_json(self) -> None:
        windows = _windows(5)
        config = WalkForwardConfig(n_folds=5, min_fold_days=1)
        profits = [300.0, -50.0, 200.0, -100.0, 50.0]

        fake_a = _FakeTester([_metrics(net_profit=p) for p in profits])
        result_a = run_walk_forward(
            _APPROVED,
            _EX5_PATH,
            windows,
            config,
            symbol="EURUSD",
            period="H1",
            run_backtest_fn=fake_a.run_backtest_fn,
            parse_report_fn=fake_a.parse_report_fn,
        )

        fake_b = _FakeTester([_metrics(net_profit=p) for p in profits])
        result_b = run_walk_forward(
            _APPROVED,
            _EX5_PATH,
            windows,
            config,
            symbol="EURUSD",
            period="H1",
            run_backtest_fn=fake_b.run_backtest_fn,
            parse_report_fn=fake_b.parse_report_fn,
        )

        assert result_a.to_json() == result_b.to_json()
