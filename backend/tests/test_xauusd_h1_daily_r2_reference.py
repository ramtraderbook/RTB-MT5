"""Deterministic contract for the reviewed H1 previous-day R2 fixture.

This is a source/oracle contract only: no MT5 terminal, campaign, or market data
is involved.  The fixture is the byte-for-byte reviewed source for a later fresh
workspace copy.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import pytest

from rtb.flow.models import (
    AcceptanceExample,
    EvaluationTiming,
    ExecutionSettings,
    MarketSpec,
    ParameterDefinition,
    ParameterType,
    PositionSizing,
    PositionSizingMode,
    SignalSpec,
    StrategyDesign,
)
from rtb.flow.staticcheck import run_static_checks

_REPO_ROOT = Path(__file__).resolve().parents[2]
_SOURCE = _REPO_ROOT / "backend" / "tests" / "fixtures" / "mql5" / "xauusd_h1_daily_r2.mq5"

OK = 0
INSUFFICIENT_HISTORY = 1
INVALID_DISTANCE = 2
INVALID_TICK_SIZE = 3
NORMALIZATION_INVALID = 4
INVALID_RISK = 5
POSITION_EXISTS = 6
DUPLICATE_SIGNAL = 7
SIZING_REFUSED = 8
BRACKET_REFUSED = 9
SIGNAL_TIME_UNAVAILABLE = 10
KERNEL_BLOCKED = 11
BRACKET_FINALIZED = 12
CLOSED_VERIFIED = 13
CLOSE_UNCONFIRMED_ESCALATED = 14
INVALID_DIAGNOSTIC_LOOKBACK = 15
INVALID_DIAGNOSTIC_REWARD = 16

_DIAGNOSTIC_LOOKBACK_BARS = 6
_DIAGNOSTIC_REWARD_RISK = 3.0


@dataclass(frozen=True)
class DailyBar:
    open_time: datetime
    high: float
    low: float
    close: float


@dataclass(frozen=True)
class Decision:
    entered: bool
    reason: int
    stop: float | None = None
    volume: float | None = None
    take_profit: float | None = None


def _ceil_tick(value: float, tick_size: float) -> float | None:
    if not math.isfinite(value) or not math.isfinite(tick_size) or tick_size <= 0.0:
        return None
    normalized = math.ceil(value / tick_size - 1e-8) * tick_size
    return normalized if math.isfinite(normalized) and normalized > 0.0 else None


def _floor_tick(value: float, tick_size: float) -> float | None:
    if not math.isfinite(value) or not math.isfinite(tick_size) or tick_size <= 0.0:
        return None
    normalized = math.floor(value / tick_size + 1e-8) * tick_size
    return normalized if math.isfinite(normalized) and normalized > 0.0 else None


def _previous_completed_day(signal_time: datetime, days: list[DailyBar]) -> DailyBar | None:
    containing = next(
        (index for index, bar in enumerate(days) if bar.open_time <= signal_time), None
    )
    if containing is None or containing + 1 >= len(days):
        return None
    return days[containing + 1]


def _size(risk: float, distance: float, *, raw_lot: float) -> float:
    if not all(math.isfinite(value) for value in (risk, distance, raw_lot)):
        return 0.0
    if risk <= 0.0 or distance <= 0.0:
        return 0.0
    return math.floor(raw_lot / 0.1 + 1e-8) * 0.1 if raw_lot >= 0.1 else 0.0


def _evaluate(
    *,
    signal_time: datetime | None,
    signal_close: float,
    prior_closes: list[float],
    days: list[DailyBar],
    next_tick_ask: float,
    actual_fill: float,
    tick_size: float,
    risk: float,
    stop_lookback_bars: int = _DIAGNOSTIC_LOOKBACK_BARS,
    reward_risk: float = _DIAGNOSTIC_REWARD_RISK,
    point: float = 0.01,
    raw_lot: float = 0.1,
    own_positions: int = 0,
    already_attempted: bool = False,
    kernel_blocked: bool = False,
    bracket_result: str = "FINALIZED",
) -> Decision:
    if signal_time is None:
        return Decision(False, SIGNAL_TIME_UNAVAILABLE)
    previous_day = _previous_completed_day(signal_time, days)
    if previous_day is None:
        return Decision(False, INSUFFICIENT_HISTORY)
    if not all(math.isfinite(value) and value > 0.0 for value in (
        previous_day.high, previous_day.low, previous_day.close, signal_close
    )) or previous_day.high < previous_day.low:
        return Decision(False, INSUFFICIENT_HISTORY)
    pivot = (previous_day.high + previous_day.low + previous_day.close) / 3.0
    r2 = pivot + (previous_day.high - previous_day.low)
    if not signal_close > r2:
        return Decision(False, OK)
    if own_positions != 0:
        return Decision(False, POSITION_EXISTS)
    if already_attempted:
        return Decision(False, DUPLICATE_SIGNAL)
    if kernel_blocked:
        return Decision(False, KERNEL_BLOCKED)
    if (
        not isinstance(stop_lookback_bars, int)
        or isinstance(stop_lookback_bars, bool)
        or not 5 <= stop_lookback_bars <= 7
    ):
        return Decision(False, INVALID_DIAGNOSTIC_LOOKBACK)
    if (
        not isinstance(reward_risk, (int, float))
        or isinstance(reward_risk, bool)
        or not math.isfinite(reward_risk)
        or not 2.5 <= reward_risk <= 3.5
    ):
        return Decision(False, INVALID_DIAGNOSTIC_REWARD)
    if len(prior_closes) != stop_lookback_bars or not all(
        math.isfinite(value) and value > 0.0 for value in prior_closes
    ):
        return Decision(False, INSUFFICIENT_HISTORY)
    stop = _ceil_tick(min(prior_closes), tick_size)
    if stop is None or not math.isfinite(next_tick_ask) or next_tick_ask <= 0.0:
        return Decision(False, INVALID_TICK_SIZE)
    distance = next_tick_ask - stop
    if not math.isfinite(distance) or distance <= 0.0:
        return Decision(False, NORMALIZATION_INVALID)
    if not math.isfinite(risk) or risk <= 0.0:
        return Decision(False, INVALID_RISK)
    if not math.isfinite(point) or point <= 0.0:
        return Decision(False, INVALID_DISTANCE)
    lot = _size(risk, distance / point, raw_lot=raw_lot)
    if lot <= 0.0:
        return Decision(False, SIZING_REFUSED)
    final_tp = _floor_tick(actual_fill + reward_risk * (actual_fill - stop), tick_size)
    if bracket_result == "FINALIZED":
        return Decision(True, BRACKET_FINALIZED, stop, lot, final_tp)
    if bracket_result == "CLOSED_VERIFIED":
        return Decision(False, CLOSED_VERIFIED, stop, lot)
    if bracket_result == "CLOSE_UNCONFIRMED_ESCALATED":
        return Decision(False, CLOSE_UNCONFIRMED_ESCALATED, stop, lot)
    if bracket_result == "REFUSED_BLOCKED":
        return Decision(False, KERNEL_BLOCKED, stop, lot)
    return Decision(False, BRACKET_REFUSED, stop, lot)

def _days() -> list[DailyBar]:
    return [
        DailyBar(datetime(2026, 3, 30), 101.0, 91.0, 96.0),
        DailyBar(datetime(2026, 3, 29, 23), 100.0, 90.0, 95.0),
        DailyBar(datetime(2026, 3, 27, 22), 99.0, 89.0, 94.0),
    ]


def _common() -> dict[str, object]:
    return dict(
        signal_time=datetime(2026, 3, 30, 1), signal_close=110.0,
        prior_closes=[108.0, 107.0, 103.01, 106.0, 105.0, 104.0],
        days=_days(), next_tick_ask=110.04, actual_fill=110.04,
        tick_size=0.1, risk=10.0,
    )


def _fixture_design() -> StrategyDesign:
    risk = ParameterDefinition(
        name="InpRiskPerTrade", type=ParameterType.DOUBLE, default=50.0,
        minimum=0.01, maximum=100000.0, step=0.01, optimizable=False,
    )
    stop_lookback = ParameterDefinition(
        name="InpStopLookbackBars", type=ParameterType.INT, default=6,
        minimum=5, maximum=7, step=1, optimizable=False,
    )
    reward_risk = ParameterDefinition(
        name="InpRewardRisk", type=ParameterType.DOUBLE, default=3.0,
        minimum=2.5, maximum=3.5, step=0.5, optimizable=False,
    )
    return StrategyDesign(
        schema_version=1, strategy_id="xauusd-r2-reference",
        market=MarketSpec(symbol="XAUUSD", timeframe="H1"),
        behavior="Previous completed broker-day R2 strict breakout.",
        signals=SignalSpec(
            entry_description="Close is strictly above R2.", exit_description="Kernel bracket."
        ),
        risk=PositionSizing(
            mode=PositionSizingMode.FIXED_CASH_RISK,
            risk_per_trade=50.0,
            min_lot=0.01,
            max_lot=100.0,
        ),
        execution=ExecutionSettings(
            evaluate_on=EvaluationTiming.CLOSED_BAR, max_positions=1
        ),
        required_capabilities=(),
        parameters=(risk, stop_lookback, reward_risk),
        assumptions=(),
        acceptance_examples=(
            AcceptanceExample(
                example_id="r2", given="a closed H1 bar", expect="a bracketed long"
            ),
        ),
    )


class TestSourceContract:
    def test_runtime_defaults_match_the_campaign_safe_contract(self) -> None:
        source = _SOURCE.read_text(encoding="utf-8")

        assert "input double InpRiskPerTrade   = 50.0;" in source
        assert "const double DesignMinLot = 0.01;" in source
        assert "const double DesignMaxLot = 100.0;" in source

        design = _fixture_design()
        assert design.risk.risk_per_trade == 50.0
        assert design.risk.min_lot == 0.01
        assert design.risk.max_lot == 100.0
        parameters = {parameter.name: parameter for parameter in design.parameters}
        assert parameters["InpRiskPerTrade"].default == 50.0

    def test_direct_post_fill_wrapper_is_consumed_and_branches_in_ontick(self) -> None:
        source = _SOURCE.read_text(encoding="utf-8")
        on_tick = source[source.index("void OnTick()"):]
        assert (
            "ENUM_TRADE_BRACKET_RESULT bracket_result = Trade_OpenLongPostFillBracket("
            in on_tick
        )
        assert "if(bracket_result == TRADE_BRACKET_FINALIZED)" in on_tick
        assert "TRADE_BRACKET_CLOSED_VERIFIED" in on_tick
        assert "TRADE_BRACKET_CLOSE_UNCONFIRMED_ESCALATED" in on_tick
        assert "Trade_OpenLong(g_ctx" not in source
        assert "CTrade" not in source
        assert "PositionModify" not in source and "PositionClose" not in source
        assert "HistoryDeal" not in source and "HistorySelect" not in source

    def test_real_static_checker_accepts_the_candidate_without_fail_findings(self) -> None:
        report = run_static_checks(_SOURCE.read_text(encoding="utf-8"), _fixture_design())
        failures = [finding for finding in report.findings if finding.severity == "fail"]
        assert not failures, report.findings

    def test_source_preserves_closed_bar_previous_day_and_explicit_telemetry(self) -> None:
        source = _SOURCE.read_text(encoding="utf-8")
        assert "Context_IsNewBar(g_ctx)" in source
        assert "iBarShift(_Symbol, PERIOD_D1, signal_time, false)" in source
        assert "const int previous_day = signal_day + 1;" in source
        assert "input int InpStopLookbackBars = 6;" in source
        assert "input double InpRewardRisk = 3.0;" in source
        assert "lookback <= InpStopLookbackBars + 1" in source
        assert "g_ctx, lot, stop_price, InpRewardRisk" in source
        assert "iLow(_Symbol, PERIOD_H1" not in source
        assert "signal_close > resistance_two" in source
        assert "Trade_IsBlocked()" in source
        assert "SymbolInfoTick(_Symbol, tick)" in source
        assert "NormalizeDownToTick(tick.ask" not in source
        for reason in (
            "REASON_SIGNAL_TIME_UNAVAILABLE",
            "REASON_INSUFFICIENT_HISTORY",
            "REASON_KERNEL_BLOCKED",
            "REASON_BRACKET_FINALIZED",
            "REASON_CLOSED_VERIFIED",
            "REASON_CLOSE_UNCONFIRMED_ESCALATED",
            "REASON_INVALID_DIAGNOSTIC_LOOKBACK",
            "REASON_INVALID_DIAGNOSTIC_REWARD",
        ):
            assert reason in source


class TestOracle:
    def test_previous_completed_day_has_no_lookahead_and_strict_r2_has_no_crossover(self) -> None:
        common = _common()
        r2 = (100.0 + 90.0 + 95.0) / 3.0 + 10.0
        assert _previous_completed_day(common["signal_time"], _days()) == _days()[1]  # type: ignore[arg-type]
        assert _evaluate(**(common | {"signal_close": r2})).reason == OK  # type: ignore[arg-type]
        assert _evaluate(**(common | {"signal_close": r2 + 0.1})).entered  # type: ignore[arg-type]

    @pytest.mark.parametrize(
        ("raw_stop", "expected_stop"), [(103.01, 103.1), (103.10, 103.1), (103.11, 103.2)]
    )
    def test_long_stop_normalizes_upward_on_off_grid_values(
        self, raw_stop: float, expected_stop: float
    ) -> None:
        result = _evaluate(
            **(_common() | {"prior_closes": [108, 107, raw_stop, 106, 105, 104]})
        )  # type: ignore[arg-type]
        assert result.stop == pytest.approx(expected_stop)

    def test_authorized_sensitivity_grid_is_additive_oat_and_preserves_baseline(self) -> None:
        from rtb.sensitivity.config import ParameterPerturbation, SensitivityConfig
        from rtb.sensitivity.grid import generate_perturbation_grid

        base_params = {
            "InpStopLookbackBars": _DIAGNOSTIC_LOOKBACK_BARS,
            "InpRewardRisk": _DIAGNOSTIC_REWARD_RISK,
        }
        config = SensitivityConfig(
            perturbations=(
                ParameterPerturbation(
                    name="InpStopLookbackBars", step=1, n_steps=1, min_value=5, max_value=7
                ),
                ParameterPerturbation(
                    name="InpRewardRisk", step=0.5, n_steps=1, min_value=2.5, max_value=3.5
                ),
            )
        )
        grid = generate_perturbation_grid(base_params, config)

        assert grid[0].params == base_params
        grid_pairs = {
            (point.params["InpStopLookbackBars"], point.params["InpRewardRisk"])
            for point in grid
        }
        assert grid_pairs == {(6, 3.0), (5, 3.0), (7, 3.0), (6, 2.5), (6, 3.5)}
        assert len(grid) == 5

    def test_design_declares_diagnostic_parameters_non_optimizable(
        self,
    ) -> None:
        from rtb.optimization.config import OptimizationConfig

        design = _fixture_design()
        parameters = {parameter.name: parameter for parameter in design.parameters}

        assert parameters["InpStopLookbackBars"].default == 6
        assert parameters["InpStopLookbackBars"].optimizable is False
        assert parameters["InpRewardRisk"].default == 3.0
        assert parameters["InpRewardRisk"].optimizable is False
        assert OptimizationConfig(axes=()).axes == ()

    @pytest.mark.parametrize(
        ("kwargs", "reason"),
        [
            ({"stop_lookback_bars": 4, "prior_closes": [103.0] * 4}, INVALID_DIAGNOSTIC_LOOKBACK),
            ({"stop_lookback_bars": 8, "prior_closes": [103.0] * 8}, INVALID_DIAGNOSTIC_LOOKBACK),
            ({"reward_risk": 2.4}, INVALID_DIAGNOSTIC_REWARD),
            ({"reward_risk": 3.6}, INVALID_DIAGNOSTIC_REWARD),
            ({"reward_risk": float("nan")}, INVALID_DIAGNOSTIC_REWARD),
            ({"reward_risk": 0.0}, INVALID_DIAGNOSTIC_REWARD),
        ],
    )
    def test_diagnostic_parameter_refusals_have_deterministic_reasons(
        self, kwargs: dict[str, object], reason: int
    ) -> None:
        assert _evaluate(**(_common() | kwargs)).reason == reason  # type: ignore[arg-type]

    def test_authorized_neighbors_change_the_consumed_stop_or_reward_logic(self) -> None:
        lookback_five = _evaluate(
            **(
                _common()
                | {
                    "stop_lookback_bars": 5,
                    "prior_closes": [108.0, 107.0, 106.0, 105.0, 104.0],
                }
            )
        )  # type: ignore[arg-type]
        lookback_seven = _evaluate(
            **(
                _common()
                | {
                    "stop_lookback_bars": 7,
                    "prior_closes": [108.0, 107.0, 103.01, 106.0, 105.0, 104.0, 102.01],
                }
            )
        )  # type: ignore[arg-type]
        reward_low = _evaluate(**(_common() | {"reward_risk": 2.5}))  # type: ignore[arg-type]
        reward_high = _evaluate(**(_common() | {"reward_risk": 3.5}))  # type: ignore[arg-type]

        assert lookback_five.stop == pytest.approx(104.0)
        assert lookback_seven.stop == pytest.approx(102.1)
        assert reward_low.take_profit == pytest.approx(127.3)
        assert reward_high.take_profit == pytest.approx(134.3)

    @pytest.mark.parametrize(
        ("actual_fill", "expected_tp"), [(110.27, 131.7), (109.83, 130.0)]
    )
    def test_final_tp_uses_actual_fill_not_next_tick_ask(
        self, actual_fill: float, expected_tp: float
    ) -> None:
        result = _evaluate(**(_common() | {"actual_fill": actual_fill}))  # type: ignore[arg-type]
        assert result.entered and result.take_profit == pytest.approx(expected_tp)

    @pytest.mark.parametrize(("bracket_result", "reason"), [
        ("FINALIZED", BRACKET_FINALIZED),
        ("CLOSED_VERIFIED", CLOSED_VERIFIED),
        ("CLOSE_UNCONFIRMED_ESCALATED", CLOSE_UNCONFIRMED_ESCALATED),
        ("REFUSED_BLOCKED", KERNEL_BLOCKED),
        ("REFUSED_INPUT", BRACKET_REFUSED),
    ])
    def test_bracket_results_map_to_source_reasons(
        self, bracket_result: str, reason: int
    ) -> None:
        result = _evaluate(**(_common() | {"bracket_result": bracket_result}))  # type: ignore[arg-type]
        assert result.reason == reason
        assert result.entered is (bracket_result == "FINALIZED")

    @pytest.mark.parametrize(("kwargs", "reason"), [
        ({"signal_time": None}, SIGNAL_TIME_UNAVAILABLE),
        ({"prior_closes": [103.0] * 5}, INSUFFICIENT_HISTORY),
        ({"tick_size": 0.0}, INVALID_TICK_SIZE),
        ({"next_tick_ask": 90.0}, NORMALIZATION_INVALID),
        ({"risk": 0.0}, INVALID_RISK),
        ({"point": 0.0}, INVALID_DISTANCE),
        ({"raw_lot": 0.09}, SIZING_REFUSED),
        ({"own_positions": 1}, POSITION_EXISTS),
        ({"already_attempted": True}, DUPLICATE_SIGNAL),
        ({"kernel_blocked": True}, KERNEL_BLOCKED),
    ])
    def test_every_refusal_has_a_deterministic_reason(
        self, kwargs: dict[str, object], reason: int
    ) -> None:
        result = _evaluate(**(_common() | kwargs))  # type: ignore[arg-type]
        assert not result.entered and result.reason == reason

    @pytest.mark.parametrize(("kwargs", "reason"), [
        ({"own_positions": 1, "prior_closes": [0.0] * 6}, POSITION_EXISTS),
        ({"already_attempted": True, "prior_closes": [0.0] * 6}, DUPLICATE_SIGNAL),
        ({"kernel_blocked": True, "prior_closes": [0.0] * 6}, KERNEL_BLOCKED),
        ({"prior_closes": [0.0] * 6, "tick_size": 0.0}, INSUFFICIENT_HISTORY),
        ({"point": 0.0, "raw_lot": 0.09}, INVALID_DISTANCE),
    ])
    def test_combined_invalid_inputs_follow_source_reason_precedence(
        self, kwargs: dict[str, object], reason: int
    ) -> None:
        assert _evaluate(**(_common() | kwargs)).reason == reason  # type: ignore[arg-type]

    def test_partial_fill_is_finalized_from_actual_fill_and_block_prevents_duplicates(self) -> None:
        partial = _evaluate(**(_common() | {"actual_fill": 110.27, "bracket_result": "FINALIZED"}))  # type: ignore[arg-type]
        assert partial.entered and partial.take_profit == pytest.approx(131.7)
        assert _evaluate(**(_common() | {"kernel_blocked": True})).reason == KERNEL_BLOCKED  # type: ignore[arg-type]
