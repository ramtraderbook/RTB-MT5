"""Offline source contracts for the portable CSBB example, not native execution."""
import json
import re
from pathlib import Path

import pytest

from rtb.dependency_timeframes import timeframe_portable
from rtb.flow.diagnostics import parse_diagnostic_log
from rtb.flow.models import StrategyDesign
from rtb.flow.staticcheck import run_static_checks
from rtb.tester.attestation import instrument_mql_lifecycle, parse_mql_dependency_plan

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
    consumed = set()
    for handle, buffer, start, count in re.findall(
        r"CopyBuffer\((\w+),(\d+),(\d+),(\d+),\w+\)", source
    ):
        consumed.update((handle, int(buffer), shift)
                        for shift in range(int(start), int(start) + int(count)))
    assert consumed
    observed = {(p.handle, p.buffer, p.shift) for p in probes}
    assert observed == consumed
    assert len({p.indicator for p in probes}) == len(probes) == len(consumed)
    instrumented = instrument_mql_lifecycle(
        source, generation_input_sha256="a" * 64, dependencies=probes,
        run_timeframe=timeframe,
    )
    for handle, buffer, shift in consumed:
        assert f"CopyBuffer({handle},{buffer},{shift},1,observed)" in instrumented


def test_literal_order_refusal_diagnostics_are_parseable():
    source = (ROOT / "strategy.mq5").read_text(encoding="utf-8")
    payloads = re.findall(r'Signal_Log\(g_ctx,"order_refused","([^"]*)"\)', source)
    assert len(payloads) == 2
    sides = set()
    for payload in payloads:
        records = parse_diagnostic_log(
            f"RTB|1.0.0|order_refused|{payload};end=1", expected_kernel_version="1.0.0"
        )
        assert records[0].event == "order_refused"
        sides.add(records[0].fields["side"])
    assert sides == {"long", "short"}
