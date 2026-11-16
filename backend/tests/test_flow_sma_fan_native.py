"""Source-bound MQL lifecycle execution with controlled dependency observations.

RTB_SMA_FAN_NATIVE_OPT_IN=1 and -m real_terminal enable the native fixture.
No real kernel/SDK order code is compiled. This is not broker, whole-EA,
OnInit/indicator-initialization or economic proof. Native execution is parent-owned.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import uuid
from datetime import date
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parents[2]
_SOURCE = _ROOT / "backend/mql5/strategies/sma_two_groups_fan/strategy.mq5"
_TEMPLATE = Path(__file__).parent / "fixtures/mql5/sma_fan_lifecycle_harness.mq5.in"
_KERNEL_CONTEXT = _ROOT / "backend/mql5/kernel/StrategyContext.mqh"
_SOURCE_SHA256 = "b39a57fc006fe711e4e945e91f1f7ee16ae165668e3f9fcbbca1e06343e422e3"
_FUNCTIONS = ("OnGrid", "Valid3", "LongFan", "ShortFan", "OnTick")
_EARLY_RETURN_FAILURES = {
    "HELD_CROSS_EXIT", "OPPOSITE_CLOSE_REARM", "CLOSE_STAYS_OPEN",
    "CLOSE_PENDING_READBACK", "CLOSE_READ_FAILURE", "HELD_FAILED_INDICATORS",
}


def _definition(source: str, name: str) -> str:
    """Balanced extraction for this constrained source, not arbitrary MQL parsing."""
    pattern = r"\b(?:void|bool|double)\s+" + re.escape(name) + r"\([^)]*\)\s*\{"
    matches = list(re.finditer(pattern, source))
    assert len(matches) == 1, name
    match = matches[0]
    cursor, depth = match.end(), 1
    while depth:
        assert cursor < len(source), name
        depth += (source[cursor] == "{") - (source[cursor] == "}")
        cursor += 1
    return source[match.start():cursor]


def _case_names() -> list[str]:
    template = _TEMPLATE.read_text(encoding="utf-8")
    match = re.search(r"enum FIXTURE_CASE\s*\{([^}]+)\}", template, re.S)
    assert match is not None
    names = [name.strip() for name in match[1].split(",") if name.strip()]
    assert names.pop() == "FIXTURE_CASE_COUNT"
    assert len(names) == len(set(names)) and _EARLY_RETURN_FAILURES <= set(names)
    return names


def _assembled(*, early_return: bool = False) -> tuple[str, str]:
    source = _SOURCE.read_text(encoding="utf-8")
    assert hashlib.sha256(source.encode()).hexdigest() == _SOURCE_SHA256
    declarations = source[source.index("input long InpMagicNumber"):source.index("int OnInit()")]
    functions = [_definition(source, name) for name in _FUNCTIONS]
    if early_return:
        marker = "// Do not return here: bar-close exits also apply to a held position."
        assert functions[-1].count(marker) == 1
        functions[-1] = functions[-1].replace(marker, "return; // Negative control: old bypass.")
    block = "\n\n".join(functions)
    digest = hashlib.sha256(block.encode()).hexdigest()
    version = re.search(r'#define RTB_KERNEL_VERSION "([^"]+)"',
                        _KERNEL_CONTEXT.read_text(encoding="utf-8"))[1]
    template = _TEMPLATE.read_text(encoding="utf-8")
    assembled = template.replace("@@DECLARATIONS@@", declarations).replace(
        "@@PRODUCTION@@", block
    ).replace("@@VERSION@@", version).replace("@@DIGEST@@", digest).replace(
        "@@CONTROL@@", "early-return" if early_return else "production"
    )
    assert "@@" not in assembled and assembled.count(block) == 1
    return assembled, digest


def test_source_identity_and_exact_functions() -> None:
    source = _SOURCE.read_text(encoding="utf-8")
    assembled, digest = _assembled()
    assert len(digest) == 64
    for name in _FUNCTIONS:
        assert assembled.count(_definition(source, name)) == 1
    assert "#define OnTick Strategy_OnTick" in assembled
    assert "#undef OnTick" in assembled and "void OnTick() {}" in assembled


def test_missing_function_is_refused() -> None:
    with pytest.raises(AssertionError):
        _definition("void SomethingElse() {}", "OnTick")


def test_fixture_has_no_real_order_or_sdk_capability() -> None:
    source, _ = _assembled()
    assert "#include" not in source
    assert not re.search(r"\b(?:OrderSend|OrderSendAsync|CTrade)\b", source)
    assert "return FixtureEntry(1, lot, sl, tp);" in source
    assert "return FixtureEntry(-1, lot, sl, tp);" in source
    assert "for(int c = 0; c < FIXTURE_CASE_COUNT; c++)" in source
    assert "for(int side = -1; side <= 1; side += 2)" in source
    names = _case_names()
    for name in names:
        assert re.search(r"which == " + name + r"\b", source), name


def test_fixture_case_record_uses_complete_diagnostic_envelope() -> None:
    from rtb.flow.diagnostics import parse_diagnostic_log

    source, digest = _assembled()
    assert ";control=production;end=1" in source
    version = re.search(r'#define RTB_KERNEL_VERSION "([^\"]+)"',
                        _KERNEL_CONTEXT.read_text(encoding="utf-8"))[1]
    line = (f"RTB|{version}|sma_lifecycle_case|case=0;side=1;passed=1;"
            f"production_sha={digest};control=production;end=1")
    records = parse_diagnostic_log(line, expected_kernel_version=version)
    assert len(records) == 1 and records[0].event == "sma_lifecycle_case"


def test_negative_control_changes_only_held_return() -> None:
    ordinary, digest = _assembled()
    control, control_digest = _assembled(early_return=True)
    assert digest != control_digest
    marker = "// Do not return here: bar-close exits also apply to a held position."
    restored = control.replace("return; // Negative control: old bypass.", marker)
    restored = restored.replace(control_digest, digest).replace("control=early-return",
                                                             "control=production")
    assert restored == ordinary


@pytest.mark.real_terminal
@pytest.mark.parametrize("early_return", (False, True), ids=("production", "early-return-control"))
def test_native_sma_fan_lifecycle(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                early_return: bool) -> None:
    if os.environ.get("RTB_SMA_FAN_NATIVE_OPT_IN") != "1":
        pytest.skip("requires RTB_SMA_FAN_NATIVE_OPT_IN=1 controlled MQL authority")

    from rtb.flow import adapters
    from rtb.flow.diagnostics import parse_diagnostic_log
    from rtb.registry import load_registry
    from rtb.tester.backtest import run_backtest
    from rtb.tester.compile import compile_ea
    from rtb.tester.guard import approve

    approved = approve(load_registry(_ROOT / "config/terminals.yaml"), "research_01")
    staging = Path(approved.path).parent / "MQL5/Experts"
    project = tmp_path / f"sma-lifecycle-{uuid.uuid4().hex}"
    experts = project / "Experts"
    experts.mkdir(parents=True)
    # Diagnostic attribution reads this header's version as data. The harness has
    # no include directives, so no kernel/SDK implementation is compiled.
    headers = project / "Include/RTB"
    headers.mkdir(parents=True)
    (headers / "StrategyContext.mqh").write_bytes(_KERNEL_CONTEXT.read_bytes())
    print(f"Native lifecycle workspace: {project}", flush=True)
    assembled, digest = _assembled(early_return=early_return)
    expert = experts / "sma_lifecycle_harness.mq5"
    expert.write_text(assembled, encoding="utf-8", newline="\n")

    def isolated_compile(target, staged_source):
        return compile_ea(target, staged_source, cwd=project / "compile-proof")

    def isolated_backtest(*args, **kwargs):
        return run_backtest(*args, jobs_root=tmp_path / "tester-jobs", **kwargs)

    monkeypatch.setattr(adapters, "compile_ea", isolated_compile)
    monkeypatch.setattr(adapters, "run_backtest", isolated_backtest)
    binary = adapters.make_real_compile_fn(approved, staging)(expert)
    smoke = adapters.make_real_smoke_fn(
        approved, symbol="EURUSD", period="M15", from_date=date(2022, 1, 3),
        to_date=date(2022, 1, 4), min_trades=1, deposit=10_000.0,
    )(binary, {"InpDiagnosticMode": True})
    assert smoke.trades == 0 and smoke.passed is False
    assert smoke.diagnostics is not None
    artifact = Path(smoke.diagnostics["artifact_path"])
    document = json.loads(artifact.read_text(encoding="utf-8"))
    version = re.search(r'#define RTB_KERNEL_VERSION "([^"]+)"',
                        _KERNEL_CONTEXT.read_text(encoding="utf-8"))[1]
    records = parse_diagnostic_log(document["payload"], expected_kernel_version=version)
    assert records and all(r.event == "sma_lifecycle_case" for r in records)
    names = _case_names()
    expected = {(case, side) for case in range(len(names)) for side in (-1, 1)}
    observed, failed = [], set()
    for record in records:
        fields = dict(record.fields)
        key = (int(fields["case"]), int(fields["side"]))
        observed.append(key)
        assert fields["production_sha"] == digest
        assert fields["control"] == ("early-return" if early_return else "production")
        assert fields["passed"] in {"0", "1"}
        if fields["passed"] == "0":
            failed.add(key)
    assert len(observed) == len(expected) and set(observed) == expected
    expected_failures = {(names.index(name), side)
                         for name in _EARLY_RETURN_FAILURES for side in (-1, 1)}
    evidence = {
        "source_sha256": _SOURCE_SHA256, "extracted_functions_sha256": digest,
        "control": early_return, "case_names": names, "observed": observed,
        "failed": sorted(failed),
        "expected_failures": sorted(expected_failures if early_return else []),
        "trades": smoke.trades, "smoke_passed": smoke.passed,
        "diagnostic_artifact": str(artifact), "project": str(project),
        "binary_sha256": hashlib.sha256(binary.read_bytes()).hexdigest(),
    }
    # Retain a bounded copy outside pytest cleanup, only when the parent opts in.
    retain = os.environ.get("RTB_SMA_FAN_NATIVE_EVIDENCE_ROOT")
    if retain:
        target = Path(retain).resolve()
        assert target.is_relative_to((_ROOT / "backend/var/strategy-corrections").resolve())
        target.mkdir(parents=True, exist_ok=True)
        label = "early-return" if early_return else "production"
        output = target / f"{label}.evidence.json"
        with output.open("x", encoding="utf-8") as stream:
            json.dump(evidence, stream, indent=2)
        with (target / f"{label}.diagnostics.json").open("x", encoding="utf-8") as stream:
            json.dump(document, stream)
        with (target / f"{label}.mq5").open("x", encoding="utf-8") as stream:
            stream.write(assembled)
        for suffix, retained_source in (
            ("compile.log", project / "compile-proof/compile.log"), ("ex5", binary),
        ):
            with (target / f"{label}.{suffix}").open("xb") as stream:
                stream.write(retained_source.read_bytes())
    print(f"MQL lifecycle cases={len(observed)} control={early_return} "
          f"failures={sorted(failed)} source={_SOURCE_SHA256} functions={digest}", flush=True)
    assert failed == (expected_failures if early_return else set())
    assert not (staging / "rtb-generation" / project.name).exists()
