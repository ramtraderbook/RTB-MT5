"""Gated MT5 feasibility probe. No strategy, OOS window, database or broker order."""

from __future__ import annotations

import json
import os
import re
import uuid
from datetime import date
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parents[2]
_TEMPLATE = Path(__file__).parent / "fixtures/mql5/tester_limit_expiry_probe.mq5.in"


@pytest.mark.real_terminal
@pytest.mark.parametrize("model", (1, 4), ids=("model1", "model4"))
@pytest.mark.parametrize(("period", "seconds"), (("M15", 900), ("H1", 3600)))
def test_tester_can_arm_native_limit_expiry_in_the_fourth_observed_bar(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, period: str, seconds: int, model: int,
) -> None:
    if os.environ.get("RTB_LIMIT_EXPIRY_NATIVE_OPT_IN") != "1":
        pytest.skip("requires RTB_LIMIT_EXPIRY_NATIVE_OPT_IN=1 controlled tester authority")

    from rtb.flow import adapters
    from rtb.flow.diagnostics import parse_diagnostic_log
    from rtb.registry import load_registry
    from rtb.tester.backtest import run_backtest
    from rtb.tester.compile import compile_ea
    from rtb.tester.guard import approve

    default_registry = _ROOT / "config/terminals.yaml"
    registry = Path(os.environ.get("RTB_LIMIT_EXPIRY_TEST_REGISTRY", default_registry))
    approved = approve(load_registry(registry), "research_01")
    staging = Path(approved.path).parent / "MQL5/Experts"
    project = tmp_path / f"limit-expiry-{period.lower()}-{uuid.uuid4().hex}"
    experts = project / "Experts"
    experts.mkdir(parents=True)
    kernel = (_ROOT / "backend/mql5/kernel/StrategyContext.mqh").read_text(encoding="utf-8")
    version = re.search(r'#define RTB_KERNEL_VERSION "([^"]+)"', kernel)[1]
    expert = experts / "tester_limit_expiry_probe.mq5"
    expert.write_text(_TEMPLATE.read_text(encoding="utf-8").replace("@@VERSION@@", version),
                      encoding="utf-8")

    def isolated_compile(target, staged_source):
        return compile_ea(target, staged_source, cwd=tmp_path / "compile")

    def isolated_backtest(*args, **kwargs):
        kwargs["model"] = model
        return run_backtest(*args, jobs_root=tmp_path / "tester-jobs", **kwargs)

    monkeypatch.setattr(adapters, "compile_ea", isolated_compile)
    monkeypatch.setattr(adapters, "run_backtest", isolated_backtest)
    binary = adapters.make_real_compile_fn(approved, staging)(expert)
    smoke = adapters.make_real_smoke_fn(
        approved, symbol="EURUSD", period=period, from_date=date(2021, 1, 8),
        to_date=date(2021, 1, 12), min_trades=1, deposit=10_000.0,
    )(binary, {"InpDiagnosticMode": True})
    assert smoke.trades == 0 and not smoke.passed
    assert smoke.diagnostics is not None
    document = json.loads(Path(smoke.diagnostics["artifact_path"]).read_text(encoding="utf-8"))
    records = parse_diagnostic_log(document["payload"], expected_kernel_version=version)
    probe = [dict(record.fields) for record in records if record.event == "limit_expiry_probe"]
    assert len(probe) == 1, probe
    observed = probe[0]
    assert observed["phase"] == "4", observed
    assert observed["eligible"] == "4", observed
    assert int(observed["deadline"]) - int(observed["placed"]) > 5 * seconds, observed
    assert int(observed["observed"]) >= int(observed["deadline"]), observed
    assert not (staging / "rtb-generation" / project.name).exists()
    print(f"{period} with tester Model={model} requested, across a weekend: {observed}")
