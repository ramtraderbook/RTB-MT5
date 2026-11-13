"""Actual production MQL branch execution with controlled SDK/read dependencies.

RTB_CHECKED_MARKET_NATIVE_OPT_IN=1 plus -m real_terminal enables the isolated
Model1 fixture. It sends NO broker orders, writes no campaign/database/profile,
and is NOT strategy, broker-runtime, restart or crash-durability proof.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import uuid
from datetime import date
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parents[2]
_KERNEL = _ROOT / "backend/mql5/kernel"
_TEMPLATE = Path(__file__).parent / "fixtures/mql5/checked_market_harness.mq5.in"


def _definition(source: str, name: str, *, structure: bool = False) -> str:
    prefix = r"struct\s+" if structure else r"\b(?:bool|int|void)\s+"
    suffix = r"\s*\{" if structure else r"\([^)]*\)\s*\{"
    match = re.search(prefix + name + suffix, source)
    assert match is not None, name
    depth = 1
    cursor = match.end()
    while depth:
        assert cursor < len(source), name
        depth += (source[cursor] == "{") - (source[cursor] == "}")
        cursor += 1
    if structure:
        assert source[cursor] == ";"
        cursor += 1
    return source[match.start():cursor]


def _case_names(template: str) -> list[str]:
    body = re.search(r"enum FIXTURE_CASE\s*\{([^}]+)\}", template, re.S)[1]
    names = [name.strip() for name in body.split(",") if name.strip()]
    assert names[-1] == "FIXTURE_CASE_COUNT" and len(set(names)) == len(names)
    return names[:-1]


def _assembled(*, unsafe_control: bool = False) -> tuple[str, str, int]:
    kernel = (_KERNEL / "TradeManagement.mqh").read_text(encoding="utf-8")
    context = (_KERNEL / "StrategyContext.mqh").read_text(encoding="utf-8")
    version = re.search(r'#define RTB_KERNEL_VERSION "([^"]+)"', context)[1]
    block = kernel.split("// BEGIN CHECKED MARKET ENTRY\n", 1)[1]
    block = block.split("// END CHECKED MARKET ENTRY", 1)[0]
    if unsafe_control:
        predicate = "if(retcode == TRADE_RETCODE_NO_MONEY &&"
        assert block.count(predicate) == 1
        block = block.replace(
            predicate,
            "if((retcode == TRADE_RETCODE_NO_MONEY || retcode == TRADE_RETCODE_TIMEOUT) &&",
            1,
        )
    definitions = "\n\n".join(_definition(kernel, name) for name in (
        "Trade_Block", "Trade_StopSnapshotMatches", "Trade_ResultIsSuccess",
        "Trade_CloseOwn", "Trade_CloseAllOwn",
    ))
    types = _definition(context, "SStrategyContext", structure=True)
    types += "\n" + _definition(kernel, "STradeStopSnapshot", structure=True)
    template = _TEMPLATE.read_text(encoding="utf-8")
    names = _case_names(template)
    assembled = template.replace("@@TYPES@@", types).replace(
        "@@PRODUCTION@@", definitions + "\n\n" + block
    ).replace("@@VERSION@@", version)
    assert "@@" not in assembled
    assert assembled.count(block) == 1
    return assembled, hashlib.sha256(block.encode()).hexdigest(), len(names)


def test_native_fixture_uses_exact_production_and_no_broker_sdk() -> None:
    source, digest, cases = _assembled()
    assert len(digest) == 64 and cases > 0
    assert "class CTrade\n" in source
    assert "#include" not in source
    assert "void OnTick() {}" in source
    assert "FIXTURE_CASE_COUNT" in source
    assert not re.search(r"\b(?:OrderSend|OrderSendAsync)\s*\(", source)
    assert "g_sends != 1" in source
    assert "Trade_CloseAllOwn(ctx) != 1" in source


@pytest.mark.real_terminal
@pytest.mark.parametrize("unsafe_control", (False, True), ids=("production", "timeout-control"))
def test_native_checked_market_cases(
    tmp_path: Path, unsafe_control: bool, monkeypatch: pytest.MonkeyPatch,
) -> None:
    if os.environ.get("RTB_CHECKED_MARKET_NATIVE_OPT_IN") != "1":
        pytest.skip("requires RTB_CHECKED_MARKET_NATIVE_OPT_IN=1 controlled MQL authority")

    from rtb.flow import adapters
    from rtb.flow.diagnostics import parse_diagnostic_log
    from rtb.registry import load_registry
    from rtb.tester.backtest import run_backtest
    from rtb.tester.compile import compile_ea
    from rtb.tester.guard import approve

    approved = approve(load_registry(_ROOT / "config/terminals.yaml"), "research_01")
    staging = Path(approved.path).parent / "MQL5/Experts"
    project = tmp_path / f"checked-market-{uuid.uuid4().hex}"
    experts = project / "Experts"
    headers = project / "Include/RTB"
    experts.mkdir(parents=True)
    headers.mkdir(parents=True)
    for header in _KERNEL.glob("*.mqh"):
        shutil.copyfile(header, headers / header.name)
    source, digest, cases = _assembled(unsafe_control=unsafe_control)
    expert = experts / "checked_market_harness.mq5"
    expert.write_text(source, encoding="utf-8")
    def isolated_compile(target, staged_source):
        return compile_ea(target, staged_source, cwd=project / "compile-proof")

    def isolated_backtest(*args, **kwargs):
        return run_backtest(*args, jobs_root=tmp_path / "tester-jobs", **kwargs)

    # Relocate only owned artifacts. Real compiler/tester/guard/runner remain intact.
    monkeypatch.setattr(adapters, "compile_ea", isolated_compile)
    monkeypatch.setattr(adapters, "run_backtest", isolated_backtest)
    binary = adapters.make_real_compile_fn(approved, staging)(expert)
    # Keep the existing smoke gate intact: zero trades MUST fail that gate.
    # This test instead asserts the independent native fixture-case verdicts.
    smoke = adapters.make_real_smoke_fn(
        approved, symbol="EURUSD", period="M15", from_date=date(2022, 1, 3),
        to_date=date(2022, 1, 4), min_trades=1, deposit=10_000.0,
    )(binary, {"InpDiagnosticMode": True})
    assert smoke.trades == 0 and smoke.passed is False
    assert smoke.diagnostics is not None
    artifact = Path(smoke.diagnostics["artifact_path"])
    document = json.loads(artifact.read_text(encoding="utf-8"))
    version = re.search(r'#define RTB_KERNEL_VERSION "([^"]+)"',
                        (_KERNEL / "StrategyContext.mqh").read_text())[1]
    records = parse_diagnostic_log(document["payload"], expected_kernel_version=version)
    assert records and not any(record.event == "kernel_fixture_failure" for record in records)
    observed, failed = [], set()
    for record in records:
        assert record.event == "kernel_fixture_case"
        fields = dict(record.fields)
        key = (int(fields["case"]), int(fields["side"]))
        observed.append(key)
        assert fields["passed"] in {"0", "1"}
        if fields["passed"] == "0":
            failed.add(key)
        else:
            assert fields["actual"] == fields["expected"], fields
    expected = {(case, side) for case in range(cases) for side in range(2)}
    assert len(observed) == len(expected) and set(observed) == expected
    names = _case_names(_TEMPLATE.read_text(encoding="utf-8"))
    expected_failures = {(names.index("TIMEOUT_RESULT"), side) for side in range(2)}
    assert failed == (expected_failures if unsafe_control else set()), failed
    assert not (staging / "rtb-generation" / project.name).exists()
    print(f"Actual MQL cases: {len(observed)}; unsafe control: {unsafe_control}; "
          f"detected failures: {len(failed)}; tested block SHA256: {digest}")
