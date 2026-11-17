"""Offline source contracts for the portable CSBB example, not native execution."""
import json
from pathlib import Path

import pytest

from rtb.dependency_timeframes import timeframe_portable
from rtb.flow.models import StrategyDesign
from rtb.flow.staticcheck import run_static_checks
from rtb.tester.attestation import parse_mql_dependency_plan

ROOT = Path(__file__).resolve().parents[1] / "mql5/strategies/csbb_cci_stoch_bears_bulls"


def test_source_rules():
    source = (ROOT / "strategy.mq5").read_text(encoding="utf-8")
    for token in ("iCCI(", "iStochastic(", "iBearsPower(", "iBullsPower(",
                  "Trade_CloseAllOwn(g_ctx)", "Trade_TightenOwnStop(g_ctx",
                  "Risk_LotForCashRisk(g_ctx", "exit=%d", '"SIGNAL_EVAL"'):
        assert token in source
    assert source.count('"SIGNAL_EVAL"') == 1


@pytest.mark.parametrize("symbol,timeframe", [("EURUSD", "H1"), ("EURUSD", "M15"),
                                               ("USDJPY", "H4")])
def test_public_contract(symbol, timeframe):
    source = (ROOT / "strategy.mq5").read_text(encoding="utf-8")
    doc = json.loads((ROOT / "design.example.json").read_text(encoding="utf-8"))
    doc["market"] = {"symbol": symbol, "timeframe": timeframe}
    report = run_static_checks(source, StrategyDesign.model_validate(doc),
                               require_dependency_declarations=True)
    assert report.passed, report.findings
    assert timeframe_portable(source)
    probes, _ = parse_mql_dependency_plan(source, run_timeframe=timeframe)
    assert len(probes) == 4
