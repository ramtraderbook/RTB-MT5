"""K3 TEST-ONLY syntax probe, never a strategy or runtime validation.

Compile only this module (PowerShell, explicit one-command opt-in):
    $env:RTB_KERNEL_COMPILE_OPT_IN='1'
    try {
        ./.venv/Scripts/python.exe -m pytest -q -s -m real_terminal `
            backend/tests/test_flow_kernel_native_compile.py
    } finally { Remove-Item Env:RTB_KERNEL_COMPILE_OPT_IN }

Requires the registered research_01 installation and its installed Trade SDK;
foreign MetaEditor ownership is refused by the unchanged native guard. No
terminal, tester, campaign, profile, database or common-file registry is used.
The printed pytest-owned workspace retains source, fresh kernel copies, the
UTF-16LE compile log and copied binary for verifier readback. Staging cleanup
belongs exclusively to the existing adapter. Compilation does not prove broker
behavior, runtime SDK semantics, file locking or crash durability.
"""

from __future__ import annotations

import os
import re
import shutil
import uuid
from pathlib import Path

import pytest

_REPO_ROOT = Path(__file__).resolve().parents[2]
_PROBE = Path(__file__).parent / "fixtures" / "mql5" / "kernel_compile_probe.mq5"
_HEADERS = (
    "StrategyContext.mqh",
    "PositionOwnership.mqh",
    "RiskSizing.mqh",
    "TradeManagement.mqh",
    "SignalLogger.mqh",
)


def test_kernel_compile_probe_is_include_only_and_inert() -> None:
    source = _PROBE.read_text(encoding="utf-8")
    source = re.sub(r"//[^\n]*", "", source)
    includes = re.findall(r'^#include "([^\"]+)"$', source, re.MULTILINE)
    assert includes == [f"../Include/RTB/{name}" for name in _HEADERS]
    source = re.sub(r"^#include .*\n", "", source, flags=re.MULTILINE)
    # Exact executable shape excludes actions, file IO, timers, globals, aliases
    # and additional dispatch hooks, rather than maintaining a partial ban list.
    assert re.sub(r"\s+", "", source) == (
        "#propertystrict"
        "intOnInit(){returnINIT_SUCCEEDED;}"
        "voidOnTick(){}"
        "voidOnDeinit(constintreason){}"
    )


@pytest.mark.real_terminal
def test_native_kernel_compile_only(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    if os.environ.get("RTB_KERNEL_COMPILE_OPT_IN") != "1":
        pytest.skip("requires explicit RTB_KERNEL_COMPILE_OPT_IN=1 compile-only authority")

    from rtb.flow import adapters
    from rtb.flow.generation import DEFAULT_KERNEL_ROOT
    from rtb.registry import load_registry
    from rtb.tester.compile import compile_ea
    from rtb.tester.guard import approve
    from rtb.tester.process import read_utf16le_log

    approved = approve(load_registry(_REPO_ROOT / "config" / "terminals.yaml"), "research_01")
    staging_root = Path(approved.path).parent / "MQL5" / "Experts"
    project = tmp_path / f"kernel-compile-probe-{uuid.uuid4().hex}"
    experts = project / "Experts"
    headers = project / "Include" / "RTB"
    experts.mkdir(parents=True)
    headers.mkdir(parents=True)
    assert {path.name for path in DEFAULT_KERNEL_ROOT.glob("*.mqh")} == set(_HEADERS)
    for name in _HEADERS:
        shutil.copyfile(DEFAULT_KERNEL_ROOT / name, headers / name)
    source = experts / "kernel_compile_probe.mq5"
    shutil.copyfile(_PROBE, source)
    proof = project / "compile-proof"

    def compile_with_retained_log(target, staged_source):
        # Delegate to the actual compiler; only its existing log cwd is scoped
        # to pytest storage. No runner substitution, spawn or guard override.
        return compile_ea(target, staged_source, cwd=proof)

    monkeypatch.setattr(adapters, "compile_ea", compile_with_retained_log)
    print(f"Native compile evidence workspace: {project}", flush=True)
    binary = adapters.make_real_compile_fn(approved, staging_root)(source)
    assert binary == source.with_suffix(".ex5")
    assert binary.is_file() and binary.stat().st_size > 0
    log = read_utf16le_log(proof / "compile.log").removeprefix("\ufeff")
    assert re.search(r"^Result: 0 errors, \d+ warnings?, .*elapsed", log, re.MULTILINE)
    assert not (staging_root / "rtb-generation" / project.name).exists()
