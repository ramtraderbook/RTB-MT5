"""EA12 source contracts only; native execution needs separate verification."""
import re
from pathlib import Path

import pytest

from rtb.dependency_timeframes import timeframe_portable
from rtb.flow.models import StrategyDesign
from rtb.flow.staticcheck import run_static_checks
from rtb.tester.attestation import instrument_mql_lifecycle, parse_mql_dependency_plan

SOURCE = Path(__file__).parents[1] / "mql5/strategies/ea12_sessionbreak/ea12_sessionbreak.mq5"
DESIGN = SOURCE.with_name("design.example.json")


@pytest.mark.parametrize("period", ["M15", "H1"])
def test_portable_dependency(period):
    source = SOURCE.read_text(encoding="utf-8")
    assert timeframe_portable(source)
    probes, manifest = parse_mql_dependency_plan(source, run_timeframe=period)
    assert {(p.handle, p.buffer, p.shift) for p in probes} == {("g_atr", 0, 1)}
    instrumented = instrument_mql_lifecycle(source, generation_input_sha256="a" * 64,
                                            dependencies=probes, run_timeframe=period)
    assert parse_mql_dependency_plan(instrumented, run_timeframe=period) == (probes, manifest)


def test_design_and_static_gate():
    design = StrategyDesign.model_validate_json(DESIGN.read_text(encoding="utf-8"))
    assert {p.name for p in design.parameters} == {
        "RewardRisk", "MaxDisplacementATR", "MinRangeATR", "MaxRangeATR"
    }
    report = run_static_checks(SOURCE.read_text(encoding="utf-8"), design,
                               require_dependency_declarations=True)
    assert report.passed, report


def test_source_contract():
    source = SOURCE.read_text(encoding="utf-8")
    for fragment in ("RewardRisk = 1.5", "MaxDisplacementATR = 1.0", "MinRangeATR = 3.0",
                     "MaxRangeATR = 16.0", "InpRiskPerTrade = 50.0", "iATR(_Symbol, _Period, 14)",
                     "Trade_OpenLongChecked", "Trade_OpenShortChecked", "Risk_LotForCashRisk"):
        assert fragment in source
    code = "\n".join(line for line in source.splitlines() if not line.lstrip().startswith("//"))
    assert not re.search(r"EURUSD|PERIOD_(M|H|D|W)\d*\b|D'\d{4}", code)


def test_design_registration_policy():
    from rtb.flow.validator import validate_strategy_design_for_registration

    validate_strategy_design_for_registration(StrategyDesign.model_validate_json(DESIGN.read_text(encoding="utf-8")))
