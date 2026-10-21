"""Pure admission/source contracts for approved BBATR r1 operator inputs.

These tests do not execute MQL5, simulate a broker, register a design, compile,
provision custody or measure a strategy. Diagnostic samples are hypothetical wire
records, not observations. No meaningful native behavior RED exists at this stage.
"""
from __future__ import annotations

import json
import re
from dataclasses import replace
from pathlib import Path

import pytest

from rtb.flow.diagnostics import SignalDecision, extract_signal_evals, parse_diagnostic_log
from rtb.flow.errors import ParameterBoundsError
from rtb.flow.models import StrategyDesign
from rtb.flow.semantics import ExampleVerdict, SemanticOutcome, evaluate_semantics
from rtb.flow.staticcheck import StaticCheckCode, run_static_checks
from rtb.flow.validator import validate_strategy_design_for_registration

ROOT = Path(__file__).resolve().parents[2]
DESIGN_PATH = ROOT / "config/strategy-20261014-xauusd-h1-bb-atr-001.json"
SOURCE_PATH = ROOT / "config/research-20261014-xauusd-h1-bb-atr/strategy.mq5"
EXPECTED = {
    "bb_period": ("int", 195),
    "bb_deviation": ("double", 2.0),
    "atr_period": ("int", 25),
    "entry_multiplier": ("double", 1.5),
    "sl_atr_multiplier": ("double", 3.1),
    "breakeven_pips": ("int", 25),
    "trailing_pips": ("int", 35),
    "pending_valid_bars": ("int", 32),
    "profit_target_pips": ("int", 100),
}


@pytest.fixture
def design() -> StrategyDesign:
    return StrategyDesign.model_validate_json(DESIGN_PATH.read_text(encoding="utf-8"))


@pytest.fixture
def source() -> str:
    return SOURCE_PATH.read_text(encoding="utf-8")


def test_full_registration_admission_and_static_findings(design, source):
    validate_strategy_design_for_registration(design)
    report = run_static_checks(source, design, require_dependency_declarations=True)
    # Report every finding, including warnings, rather than filtering admission.
    assert not report.findings, "\n".join(str(finding) for finding in report.findings)


def test_frozen_identity_risk_and_native_caps(design):
    assert design.schema_version == 2
    assert design.strategy_id == "20261014-xauusd-h1-bb-atr-001"
    assert (design.market.symbol, design.market.timeframe) == ("XAUUSD", "H1")
    assert set(design.declared_directions) == {"long", "short"}
    assert design.execution.evaluate_on == "tick"
    assert design.execution.max_positions == 2
    assert design.execution.max_continuous_exposure_bars is None
    assert design.risk.mode == "fixed_cash_risk"
    assert design.risk.risk_per_trade == 50
    assert (design.risk.min_lot, design.risk.max_lot) == (0.01, 100)
    assert {cap.name for cap in design.required_capabilities} == {
        "tick_signal", "fixed_cash_risk",
    }
    assert "reference_capital" not in design.model_dump()


def test_exact_parameter_contract_and_source_defaults(design, source):
    assert {p.name for p in design.parameters} == set(EXPECTED)
    for parameter in design.parameters:
        kind, default = EXPECTED[parameter.name]
        assert (parameter.type, parameter.default) == (kind, default)
        assert parameter.step > 0
        match = re.search(
            rf"input\s+{kind}\s+{parameter.name}\s*=\s*([\d.]+);", source,
        )
        assert match and float(match[1]) == default
        if parameter.name == "profit_target_pips":
            assert parameter.optimizable
            assert (parameter.minimum, parameter.maximum, parameter.step) == (30, 200, 10)
        else:
            assert not parameter.optimizable
            assert parameter.minimum == parameter.maximum == default
    names = set(re.findall(r"\binput\s+\w+\s+(\w+)", source))
    assert names == set(EXPECTED) | {
        "InpMagicNumber", "InpMaxPositions", "InpFixedLot",
        "InpRiskPerTrade", "InpDiagnosticMode",
    }


def test_mismatched_fixed_parameter_fails_actual_registration(design):
    data = json.loads(design.model_dump_json())
    data["parameters"][0]["default"] = 194
    wrong = StrategyDesign.model_validate(data)
    with pytest.raises(ParameterBoundsError):
        validate_strategy_design_for_registration(wrong)


def test_dropped_return_fails_actual_static_checker(design, source):
    needle = "if(!Trade_TightenOwnStopByTicket(g_ctx, tickets[i], target))"
    assert source.count(needle) == 1
    broken = source.replace(
        needle,
        "Trade_TightenOwnStopByTicket(g_ctx, tickets[i], target);\n         if(true)",
    )
    report = run_static_checks(broken, design, require_dependency_declarations=True)
    assert StaticCheckCode.TRADE_RESULT_UNCHECKED in {f.code for f in report.findings}


def test_checked_book_close_history_and_restart_contract(source):
    body = source.split("void OnTick()", 1)[1]
    assert "if(!Trade_ReadOwnBook(g_ctx, own, pending))" in body
    assert "own != 0 || pending != 0 || close_in_bar" in body
    assert "if(!Trade_ReadOwnCloseBetween(g_ctx, bar, now, close_in_bar))" in body
    assert "Ownership_CountOwn(" not in source
    assert "now - pending_valid_bars * 3600" in body
    assert "bar + pending_valid_bars * 3600" in body
    assert "Intent(past_bar, side == 0 ? 1 : -1)" in body
    assert "state != TRADE_PENDING_NEVER_RESERVED" in body
    assert "state == TRADE_PENDING_UNKNOWN" in body
    assert "pending != live" in body
    assert "g_observed_bar = iTime(_Symbol, PERIOD_H1, 0);" in source
    assert "clock.day_of_week == 5 && clock.hour >= 21" in body
    assert "if(!Trade_CancelOwnStop(g_ctx, g_active[i]))" in body
    assert "const bool accepted = Trade_CloseOwn(g_ctx, tickets[i]);" in body
    assert body.index("if(!Trade_CancelOwnStop") < body.index("if(!new_bar)")
    assert body.index("Trade_CloseOwn(g_ctx, tickets[i])") < body.index("if(!new_bar)")
    assert "RtbPending_" not in source
    for name in ("Trade_OwnStopStatus", "Trade_PlaceOwnStop", "Trade_CancelOwnStop",
                 "Trade_CloseOwn", "Trade_TightenOwnStopByTicket"):
        assert name not in source.split("void OnTick()", 1)[0]


def test_frozen_geometry_and_actual_fill_stop_management(source):
    for fragment in (
        "GoldPip = 0.10", "distance >= 3.0 && distance <= 20.0",
        "entry_multiplier * ((upper[0] - lower[0]) / middle[0]) * open",
        "sl_atr_multiplier * atr[0]", "direction * profit_target_pips * GoldPip",
        "Risk_LotForCashRisk(g_ctx, InpRiskPerTrade, distance / point",
        "SYMBOL_TRADE_TICK_SIZE", "POSITION_TYPE_BUY", "price - position.opened",
        "profit >= breakeven_pips * GoldPip", "profit >= trailing_pips * GoldPip",
        "target > position.sl : target < position.sl",
        "Trade_ReadOwnStopByTicket(g_ctx, tickets[i], position)",
    ):
        assert fragment in source
    assert "NormalizeDouble(" not in source
    assert "TRADE_PENDING_CANCELED" not in source  # no cancellation-as-position-exit branch
    assert source.count('"exit=1;') == 0  # release bit belongs to a management record
    assert "lot=0;exit=%d;phase=0" in source


@pytest.mark.parametrize("direction,label", [(1, "long"), (-1, "short")])
def test_direction_specific_hypothetical_wire_records(design, direction, label):
    # Exercise the actual parser, not an MQL5 execution mirror.
    text = (
        "RTB|1.15.0|SIGNAL_EVAL|bar_time=2026.10.14 12:00:00;shift=1;"
        f"signal={label};own_count=0;max_positions=2;lot=0.01;exit=0;"
        f"phase=1;direction={direction};eligible=1;geometry_ok=1;"
        "friday_block=0;close_in_bar=0;end=1"
    )
    records = parse_diagnostic_log(text, expected_kernel_version="1.15.0")
    signals = extract_signal_evals(records)
    assert len(signals) == 1
    assert signals[0].signal == label
    examples = [e for e in design.acceptance_examples
                if e.conditions.get("direction") == direction]
    assert len(examples) == 1
    assert examples[0].expected_long_signal == (direction == 1)
    assert examples[0].expected_short_signal == (direction == -1)
    assert examples[0].expected_exit is False


def test_examples_include_blocked_cases_without_measured_prices(design):
    examples = {e.example_id: e for e in design.acceptance_examples}
    for key in ("invalid-stop-distance", "friday-entry-block", "own-close-entry-block"):
        example = examples[key]
        assert example.expected_long_signal is False
        assert example.expected_short_signal is None
        counterpart = examples[key + "-short"]
        assert counterpart.conditions == example.conditions
        assert counterpart.expected_long_signal is None
        assert counterpart.expected_short_signal is False
        assert counterpart.expected_exit is False
        assert example.expected_exit is False
        assert "Hypothetical" in example.given
    assert all(e.conditions and "phase" in e.conditions for e in examples.values())
    assert all(not e.condition_tolerances for e in examples.values())
    assert "UNKNOWN" in " ".join(design.assumptions)


@pytest.mark.parametrize("ack,before_ok,after_ok,before,after,expected", [
    ("PLACED", True, True, 2, 2, False),
    ("DONE_PARTIAL", True, True, 2, 2, False),
    ("DONE", True, True, 2, 1, True),
    ("DONE", False, True, 2, 0, False),
    ("DONE", True, False, 2, 0, False),
    ("REFUSED", True, True, 2, 1, False),
])
def test_friday_exit_requires_positive_checked_release(
    source, ack, before_ok, after_ok, before, after, expected,
):
    # Source-bound predicate model, NOT execution of MQL5 or broker ACKs.
    # The kernel may return true for PLACED/DONE_PARTIAL as well as DONE.
    branch = source.split("if(friday_block)\n        {", 1)[1].split(
        "STradeStopSnapshot position;", 1,
    )[0]
    predicate = (
        "const bool released = accepted && before_ok && after_ok && remaining < before_close;"
    )
    assert predicate in branch
    assert branch.index("Trade_ReadOwnBook(g_ctx, before_close, before_pending)") < (
        branch.index("Trade_CloseOwn(g_ctx, tickets[i])")
    )
    assert branch.index("Trade_CloseOwn(g_ctx, tickets[i])") < branch.index(
        "Trade_ReadOwnBook(g_ctx, remaining, resting)",
    )
    assert "remaining, released ? 1 : 0" in branch
    assert 'Diagnostic("post_close_book_uncertain_exit_0")' in branch
    released = ack != "REFUSED" and before_ok and after_ok and after < before
    assert released is expected


def geometry_records(direction=1, mutation=None, atr=4.0, scale=1.0):
    """Hypothetical actual-request facts: no execution, no measured market data."""
    open_price, middle, upper, lower = (
        value * scale for value in (3000.0, 3000.0, 3010.0, 2990.0)
    )
    entry = open_price + direction * 30.0 * scale
    if mutation == "entry":
        entry += direction * 30.0  # Wrong offset, otherwise consistent SL and TP.
    sl = entry - direction * (12.4 if atr == 4 else 24.8)
    tp = entry + direction * 10.0
    if mutation == "sl":
        sl -= direction * 12.4
    elif mutation == "tp":
        tp += direction * 10.0
    facts = {
        "phase": 1, "direction": direction, "eligible": 1, "geometry_ok": 1,
        "new_bar": 1, "book_ok": 1, "flat_positions": 0, "own_pending": 0,
        "close_query_ok": 1, "close_in_bar": 0, "friday_block": 0,
        "warmup_ok": 1, "lot_positive": 1,
        "open": open_price, "middle": middle, "upper": upper, "lower": lower,
        "atr": atr, "request_entry": entry, "request_sl": sl, "request_tp": tp,
        "entry_ratio": direction * (entry - open_price) / ((upper - lower) / middle * open_price),
        "sl_ratio": direction * (entry - sl) / atr,
        "sl_distance_price": direction * (entry - sl),
        "sl_in_range": int(3 <= direction * (entry - sl) <= 20),
        "tp_pips": direction * (tp - entry) / 0.10,
    }
    label = "long" if direction == 1 else "short"
    if atr == 8:
        facts.update(eligible=0, geometry_ok=0, lot_positive=0)
        label = "none"
    payload = ";".join(f"{key}={value}" for key, value in facts.items())
    lot = 0.0 if atr == 8 else 0.01
    text = "\n".join(
        f"RTB|1.15.0|SIGNAL_EVAL|bar_time=2026.10.14 {hour}:00:00;shift=1;"
        f"signal={label};own_count=0;max_positions=2;lot={lot};exit=0;{payload};end=1"
        for hour in ("12", "13")
    )
    return extract_signal_evals(parse_diagnostic_log(text, expected_kernel_version="1.15.0"))


@pytest.mark.parametrize("direction", [1, -1])
@pytest.mark.parametrize("scale", [1.0, 2.0])
def test_geometry_oracle_transfers_concrete_case_to_two_distinct_bars(design, direction, scale):
    records = geometry_records(direction, scale=scale)
    facts = records[0].conditions
    assert facts["request_entry"] == (3030 if direction == 1 else 2970) * scale
    assert facts["sl_distance_price"] == pytest.approx(12.4)
    assert facts["tp_pips"] == pytest.approx(100)
    assert len({record.bar_time for record in records}) == 2
    evaluation = evaluate_semantics(design, records)
    key = "eligible-long-decision" if direction == 1 else "eligible-short-decision"
    assert evaluation.example_verdicts[key] is ExampleVerdict.VERIFIED
    assert len(evaluation.example_matched_sequences[key]) == 2
    assert not evaluation.structural_violations
    assert evaluation.outcome is SemanticOutcome.VERIFIED


@pytest.mark.parametrize("direction", [1, -1])
@pytest.mark.parametrize("mutation", ["entry", "sl", "tp"])
def test_wrong_request_geometry_cannot_verify_even_with_eligible_one(design, direction, mutation):
    records = geometry_records(direction, mutation)
    assert all(record.conditions["eligible"] == 1 for record in records)
    evaluation = evaluate_semantics(design, records)
    assert ExampleVerdict.VERIFIED not in evaluation.example_verdicts.values()
    assert evaluation.outcome is not SemanticOutcome.VERIFIED


def test_atr_eight_requires_no_entry_without_refuting_valid_action(design):
    evaluation = evaluate_semantics(design, geometry_records(atr=8))
    assert evaluation.example_verdicts["invalid-stop-distance"] is ExampleVerdict.VERIFIED
    assert evaluation.example_verdicts["invalid-stop-distance-short"] is ExampleVerdict.VERIFIED
    assert evaluation.example_verdicts["eligible-long-decision"] is ExampleVerdict.NOT_OBSERVED
    assert evaluation.outcome is SemanticOutcome.VERIFIED


@pytest.mark.parametrize("atr,wrong_label", [(4.0, "none"), (8.0, "long")])
def test_correct_geometry_still_requires_approved_action_or_no_action(design, atr, wrong_label):
    # Mutation of the parsed record's decision, independent of the geometry facts.
    records = tuple(replace(record, signal=SignalDecision(wrong_label))
                    for record in geometry_records(atr=atr))
    evaluation = evaluate_semantics(design, records)
    key = "eligible-long-decision" if atr == 4 else "invalid-stop-distance"
    assert evaluation.example_verdicts[key] is ExampleVerdict.REFUTED
    assert evaluation.outcome is SemanticOutcome.REFUTED


def test_geometry_telemetry_is_bound_to_actual_request_not_eligibility(source, design):
    positives = [e for e in design.acceptance_examples if e.example_id.startswith("eligible-")]
    assert all("eligible" not in e.conditions for e in positives)
    for expression in (
        "direction * (request_entry - open) / band_price",
        "direction * (request_entry - request_sl) / atr",
        "direction * (request_tp - request_entry) / GoldPip",
    ):
        assert expression in source
    assert "RequestFacts(direction, open, middle[0], upper[0], lower[0], atr[0]," in source
    assert "entry[side], sl[side], tp[side], own, pending, lot[side])" in source
    assert "Trade_PlaceOwnStop(g_ctx, kind, entry[side], sl[side], tp[side]," in source
    assert '"request_entry=%.10f;request_sl=%.10f;request_tp=%.10f;"' in source
    assert "open, middle, upper, lower, atr, request_entry, request_sl, request_tp," in source
    assert "entry_ratio, sl_ratio, tp_pips, sl_distance_price, own, pending," in source
    assert "const double band_price = ((upper - lower) / middle) * open;" in source
    body = source.split("void OnTick()", 1)[1]
    # The helper cannot emit successful-read claims on pre-read/failed-input paths.
    assert body.index("if(!new_bar)") < body.index("RequestFacts(")
    assert body.index("if(!Trade_ReadOwnCloseBetween") < body.index("RequestFacts(")
    assert body.index("CopyBuffer(g_bands_handle, 0, 1, 1, middle)") < body.index("RequestFacts(")


def test_authored_size_budget(source):
    total = sum(len(path.read_text(encoding="utf-8").splitlines())
                for path in (DESIGN_PATH, SOURCE_PATH, Path(__file__)))
    assert total <= 1100
