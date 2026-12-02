"""EA31337 contracts; native execution requires separate verification."""
import re
from pathlib import Path

import pytest

from rtb.dependency_timeframes import timeframe_portable
from rtb.flow.diagnostics import (
    _RESERVED_SIGNAL_EVAL_KEYS,
    extract_signal_evals,
    parse_diagnostic_log,
)
from rtb.flow.models import StrategyDesign
from rtb.flow.semantics import ExampleVerdict, evaluate_semantics
from rtb.flow.staticcheck import run_static_checks
from rtb.flow.validator import validate_strategy_design_for_registration
from rtb.optimization.grid import generate_optimization_grid
from rtb.orchestrator.bootstrap import load_pipeline_config_file
from rtb.sensitivity.grid import generate_perturbation_grid
from rtb.tester.attestation import parse_mql_dependency_plan

SOURCE = Path(__file__).parents[1] / "mql5/strategies/ea31337_rsi/ea31337_rsi.mq5"
DESIGN = SOURCE.with_name("design.example.json")


@pytest.mark.parametrize("period", ["M15", "H1"])
def test_portable_dependency(period):
    source = SOURCE.read_text(encoding="utf-8")
    assert timeframe_portable(source)
    probes, _ = parse_mql_dependency_plan(source, run_timeframe=period)
    assert {(p.handle, p.buffer, p.shift) for p in probes} == {("g_rsi", 0, 1)}


def test_design_and_static_gate():
    design = StrategyDesign.model_validate_json(DESIGN.read_text(encoding="utf-8"))
    assert {p.name for p in design.parameters if p.optimizable} == {
        "RsiPeriod", "OpenLevel", "CloseLossPips", "CloseTimeBars"
    }
    validate_strategy_design_for_registration(design)
    report = run_static_checks(SOURCE.read_text(encoding="utf-8"), design,
                               require_dependency_declarations=True)
    assert report.passed, report


def test_every_optimization_point_supports_sensitivity():
    design = StrategyDesign.model_validate_json(DESIGN.read_text(encoding="utf-8"))
    params = {p.name: p.default for p in design.parameters}
    pipeline = (Path(__file__).parents[1] / "var/missions/"
                "20261202-eurusd-m15-ea31337-rsi-003/config/pipeline.json")
    configs = load_pipeline_config_file(pipeline)
    points = generate_optimization_grid(params, configs.optimization)
    assert len(points) == 81
    expected = {"RsiPeriod": {12, 16, 20}, "OpenLevel": {20, 24, 28},
                "CloseLossPips": {40, 80, 120}, "CloseTimeBars": {20, 30, 40}}
    assert {name: {point.params[name] for point in points} for name in expected} == expected
    bounds = {p.name: (p.minimum, p.maximum) for p in design.parameters}
    for point in points:
        grid = generate_perturbation_grid(point.params, configs.sensitivity)
        assert len(grid) == 9
        for neighbor in grid:
            assert all(bounds[name][0] <= neighbor.params[name] <= bounds[name][1]
                       for name in expected)


def test_source_contract():
    source = SOURCE.read_text(encoding="utf-8")
    for fragment in ("RsiPeriod = 16", "RsiAppliedPrice = PRICE_WEIGHTED", "OpenLevel = 24",
                     "CloseLevel = 24", "CloseLossPips = 80", "CloseProfitPips = 80",
                     "CloseTimeBars = 30", "MaxSpreadPips = 4", "RiskUsd = 50",
                     "Trade_OpenLongChecked", "Trade_OpenShortChecked", "Trade_CloseAllOwn"):
        assert fragment in source
    code = "\n".join(line for line in source.splitlines() if not line.lstrip().startswith("//"))
    assert not re.search(r"EURUSD|PERIOD_(M|H|D|W)\d*\b|D'\d{4}", code)


def test_restart_and_bar_age_source_contract():
    source = SOURCE.read_text(encoding="utf-8")
    assert "g_entry_bar==0" in source
    assert "iBarShift(_Symbol,_Period,g_entry_bar,true)" in source
    assert "result==TRADE_MARKET_FILLED" in source
    assert "g_entry_bar=iTime(_Symbol,_Period,0)" in source
    assert not re.search(
        r"\b(?:PositionSelectByTicket|PositionGetInteger|GlobalVariable\w*)\s*\(", source
    )


def test_signal_eval_diagnostic_contract():
    source = SOURCE.read_text(encoding="utf-8")
    match = re.search(r'Signal_Log\(g_ctx,"SIGNAL_EVAL",StringFormat\("([^"]+)"', source)
    assert match
    template = match.group(1)
    assert set(_RESERVED_SIGNAL_EVAL_KEYS) <= set(re.findall(r'(?:^|;)(\w+)=', template))
    values = iter(("2022.01.03 05:30:00", "none", "0", "1", "0.00000000", "0", "0", "1", "0"))
    payload = re.sub(r'%[.0-9]*[sdf]', lambda _: next(values), template)
    records = parse_diagnostic_log(
        f"RTB|1.3.0|SIGNAL_EVAL|{payload};end=1", expected_kernel_version="1.3.0"
    )
    assert extract_signal_evals(records)[0].signal == "none"
    assert source.index('if(logged_early) LogEvaluation', source.index('const bool close_sell')) < (
        source.index('if(own==1)', source.index('const bool close_sell'))
    )


def test_acceptance_examples_ignore_blocked_raw_signals():
    design = StrategyDesign.model_validate_json(DESIGN.read_text(encoding="utf-8"))
    samples = [
        ("long", 0, 0.1, 1, 0, 1, 1),
        ("short", 0, 0.1, 0, 1, 1, 1),
        ("none", 1, 0, 1, 0, 0, 0),
        ("none", 0, 0, 1, 0, 1, 0),
        ("none", 0, 0, 0, 1, 1, 0),
        ("none", 0, 0, 0, 0, 1, 0),
    ]
    lines = []
    for i, (signal, own, lot, buy, sell, flat, ready) in enumerate(samples, 1):
        lines.append(
            f"RTB|1.3.0|SIGNAL_EVAL|bar_time=2022.01.03 05:{i:02d}:00;shift=1;"
            f"signal={signal};own_count={own};max_positions=1;lot={lot};"
            f"raw_buy={buy};raw_sell={sell};flat={flat};entry_ready={ready};end=1"
        )
    records = extract_signal_evals(parse_diagnostic_log(
        "\n".join(lines), expected_kernel_version="1.3.0"
    ))
    result = evaluate_semantics(design, records)
    assert ExampleVerdict.REFUTED not in result.example_verdicts.values()
    assert result.example_matched_sequences["eligible-long"] == (1,)
    assert result.example_matched_sequences["eligible-short"] == (2,)
    assert result.example_matched_sequences["no-raw-signal"] == (6,)


def test_signal_and_execution_source_contract():
    source = SOURCE.read_text(encoding="utf-8")
    for fragment in (
        "CopyBuffer(g_rsi,0,1,3,rsi)",
        "rsi[0]<50-OpenLevel && rsi[0]>rsi[1] && change>OpenLevel/10.0",
        "rsi[0]>50+OpenLevel && rsi[0]<rsi[1] && change<OpenLevel/10.0",
        "rsi[0]>50+CloseLevel && rsi[0]<rsi[1] && change<CloseLevel/10.0",
        "rsi[0]<50-CloseLevel && rsi[0]>rsi[1] && change>CloseLevel/10.0",
        "held>=CloseTimeBars", "if(!opposite) return", "own!=0 || pending!=0",
        "tick.ask-tick.bid>MaxSpreadPips*pip",
        "Risk_LotForCashRisk(g_ctx,RiskUsd*tickvalue/lossvalue,distance/_Point)",
        "(_Digits==3 || _Digits==5) ? 10*_Point : _Point",
    ):
        assert fragment in source
