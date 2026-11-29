"""Offline checks for the temporary fail-closed LIMIT source boundary."""

from pathlib import Path

import pytest

from rtb.flow import limit_requirements, staticcheck
from rtb.flow.limit_requirements import TESTER_LIMIT_CAPABILITY, bind_limit_requirement
from rtb.flow.models import CapabilityDefinition, CapabilityTier, StrategyDesign
from rtb.flow.staticcheck import StaticCheckCode, run_static_checks
from tests.test_flow_staticcheck import _ONE_PARAM_DESIGN

_SOURCE = b"Trade_PlaceOwnLimit(ctx); Trade_ServiceOwnLimits(ctx); Trade_FinalizeOwnLimits(ctx);"
_REQUIRED = _ONE_PARAM_DESIGN.model_copy(update={"required_capabilities": (
    CapabilityDefinition(name=TESTER_LIMIT_CAPABILITY, tier=CapabilityTier.AUDITED,
                         rationale="test"),
)})


def test_source_evidence_binds_exact_bytes_and_complete_design():
    evidence = bind_limit_requirement(_REQUIRED, _SOURCE)
    assert evidence is not None
    assert evidence.matches(_REQUIRED, _SOURCE)
    assert not evidence.matches(_REQUIRED, _SOURCE + b"\n")
    assert not evidence.matches(_REQUIRED.model_copy(update={"strategy_id": "other"}), _SOURCE)
    assert not evidence.matches(_REQUIRED.model_copy(update={"behavior": "different"}), _SOURCE)
    report = run_static_checks(_SOURCE.decode("utf-8"), _REQUIRED)
    assert any("LIMIT completion" in finding.message for finding in report.findings)
    assert bind_limit_requirement(_ONE_PARAM_DESIGN, b"void OnTick() {}") is None
    assert bind_limit_requirement(_ONE_PARAM_DESIGN, None) is None


@pytest.mark.parametrize("design,source", [
    (_REQUIRED, None),
    (_ONE_PARAM_DESIGN, _SOURCE),
    (_ONE_PARAM_DESIGN, b"// note\rTrade_PlaceOwnLimit(ctx);"),
    (_REQUIRED, b"Trade_PlaceOwnLimit(ctx); Trade_ServiceOwnLimits(ctx);"),
    (_REQUIRED, _SOURCE + b" InpRTBRequireLimitCompletion;"),
    (_REQUIRED, b'// Trade_PlaceOwnLimit Trade_ServiceOwnLimits Trade_FinalizeOwnLimits'),
    (_REQUIRED, _SOURCE + b' /*'),
    (_REQUIRED, b'\xff'),
])
def test_invalid_source_requirement_refuses(design, source):
    with pytest.raises(ValueError):
        bind_limit_requirement(design, source)


def test_comment_and_string_names_are_not_usage():
    assert bind_limit_requirement(
        _ONE_PARAM_DESIGN,
        b'// Trade_PlaceOwnLimit\n'
        b'string s = "Trade_ServiceOwnLimits InpRTBRequireLimitCompletion";',
    ) is None


def test_nonaudited_limit_capability_cannot_claim_source_evidence():
    custom = CapabilityDefinition(name=TESTER_LIMIT_CAPABILITY, tier=CapabilityTier.CUSTOM,
                                  rationale="test")
    design = _ONE_PARAM_DESIGN.model_copy(update={"required_capabilities": (custom,)})
    with pytest.raises(ValueError, match="audited"):
        bind_limit_requirement(design, _SOURCE)


_LAYOUT = b"""
#property strict
SStrategyContext ctx;
int OnInit() { if(!MQLInfoInteger(MQL_TESTER)) return INIT_FAILED; return INIT_SUCCEEDED; }
void OnTick() {
    if(!Trade_ServiceOwnLimits(ctx)) return;
    if(!Context_IsNewBar(ctx)) return;
    if(!Trade_PlaceOwnLimit(ctx, side, entry, sl, tp, lots, intent, cash)) return;
}
double OnTester() { return Trade_FinalizeOwnLimits(ctx) ? 1.0 : 0.0; }
"""


def test_real_authored_ea08_has_the_required_limit_layout():
    strategies = Path(__file__).resolve().parents[1] / "mql5" / "strategies"
    source = (strategies / "ea08_setforget" / "ea08_setforget.mq5").read_bytes()
    assert limit_requirements.bind_limit_lifecycle(_REQUIRED, source).matches(_REQUIRED, source)


def test_limit_lifecycle_binding_keeps_static_admission_closed():
    source = _LAYOUT.replace(b"\n", b"\r\n")
    evidence = limit_requirements.bind_limit_lifecycle(_REQUIRED, source)
    assert evidence == bind_limit_requirement(_REQUIRED, source)
    assert evidence.matches(_REQUIRED, source)
    report = run_static_checks(source.decode("utf-8"), _REQUIRED)
    assert any("LIMIT completion" in finding.message for finding in report.findings)


def test_limit_verification_static_path_preserves_every_non_lifecycle_finding():
    source = _LAYOUT.replace(
        b"if(!Context_IsNewBar(ctx))", b"RtbPending_Open(ctx);\n    if(!Context_IsNewBar(ctx))",
    )
    normal = run_static_checks(source.decode("utf-8"), _REQUIRED)
    guarded = staticcheck._run_limit_verification_static_checks(source, _REQUIRED)
    assert guarded.findings == tuple(
        finding for finding in normal.findings
        if "LIMIT completion authority" not in finding.message
    )
    assert not normal.passed and not guarded.passed
    assert any("pending journal internals" in finding.message for finding in guarded.findings)


@pytest.mark.parametrize("old,new", [
    (b"if(!MQLInfoInteger(MQL_TESTER))", b"log(); if(!MQLInfoInteger(MQL_TESTER))"),
    (b"if(!Trade_ServiceOwnLimits(ctx))", b"log(); if(!Trade_ServiceOwnLimits(ctx))"),
    (b"Trade_ServiceOwnLimits(ctx)", b"Trade_ServiceOwnLimits(foreign)"),
    (b"void OnTick() {", b"void OnTick() {}\nvoid Helper() {"),
    (b"if(!Trade_PlaceOwnLimit", b"if(Trade_PlaceOwnLimit"),
    (b"double OnTester() {", b"double OnTester() { log();"),
    (b"if(!Trade_PlaceOwnLimit", b"if(OnTester() != 1.0) return; if(!Trade_PlaceOwnLimit"),
    (b"#property strict", b"#property strict\nvoid OnDeinit(const int reason) { OnTick(); }"),
    (b"1.0 : 0.0", b"1.0 : 1.0"),
    (b"#property strict", b"#define MQLInfoInteger(x) true"),
    (b"#property strict", b"#property strict\nSStrategyContext foreign;"),
    (b"#property strict", b"#property strict\nint alias = Trade_FinalizeOwnLimits;"),
])
def test_limit_lifecycle_rejects_bad_layout_despite_all_lexical_roles(old, new):
    source = _LAYOUT.replace(old, new)
    assert source != _LAYOUT
    assert bind_limit_requirement(_REQUIRED, source) is not None
    with pytest.raises(ValueError, match="LIMIT"):
        limit_requirements.bind_limit_lifecycle(_REQUIRED, source)


def _ea08_baked_case(timeframe):
    from rtb.tester.attestation import (
        KERNEL_INPUT_TYPES,
        instrument_mql_lifecycle,
        parse_mql_dependency_plan,
    )

    design = StrategyDesign.model_validate({
        "schema_version": 1, "assumptions": [], "strategy_id": "ea08-setforget-r1",
        "market": {"symbol": "EURUSD", "timeframe": timeframe},
        "declared_directions": ["long", "short"], "behavior": "Closed-bar rejection.",
        "signals": {"entry_description": "Pin", "exit_description": "Stop"},
        "risk": {"mode": "fixed_cash_risk", "risk_per_trade": 50.0, "min_lot": 0.01},
        "execution": {"evaluate_on": "closed_bar", "max_positions": 1},
        "required_capabilities": [{"name": TESTER_LIMIT_CAPABILITY, "tier": "audited",
                                   "rationale": "Tester only"}],
        "parameters": [{"name": "AtrPeriod", "type": "int", "default": 14,
                        "minimum": 12, "maximum": 16, "step": 2, "optimizable": True}],
        "acceptance_examples": [{"example_id": "ex-1", "given": "Pin", "expect": "Limit"}],
    })
    path = Path(__file__).resolve().parents[1] / "mql5/strategies/ea08_setforget/ea08_setforget.mq5"
    raw = path.read_bytes()
    source = raw.decode("utf-8").replace("\r\n", "\n").replace("\r", "\n")
    probes, _ = parse_mql_dependency_plan(source, run_timeframe=timeframe)
    baked = instrument_mql_lifecycle(
        source, generation_input_sha256="a" * 64,
        inputs={"AtrPeriod": "int", **KERNEL_INPUT_TYPES}, dependencies=probes,
        run_timeframe=timeframe,
    ).encode("utf-8")
    return design, raw, baked


@pytest.mark.parametrize("timeframe", ["M15", "H1"])
def test_baked_preflight_exact_real_source_and_static_boundary(timeframe):
    design, raw, baked = _ea08_baked_case(timeframe)
    bind = limit_requirements.bind_baked_limit_source
    assert bind(design, raw, baked, generation_input_sha256="a" * 64) == (
        bind_limit_requirement(design, raw)
    )
    for altered in (baked + b"\n", baked.replace(b"RTBUserOnTick", b"RTBUserOnTock", 1)):
        with pytest.raises(ValueError):
            bind(design, raw, altered, generation_input_sha256="a" * 64)
    with pytest.raises(ValueError):
        bind(design, raw, baked, generation_input_sha256="b" * 64)
    bad = raw.replace(
        b"if(Context_IsNewBar(ctx))", b"RtbPending_Open(ctx); if(Context_IsNewBar(ctx))",
    )
    with pytest.raises(ValueError):
        bind(design, bad, baked, generation_input_sha256="a" * 64)
    assert not run_static_checks(raw.decode("utf-8"), design).passed


def test_limit_identifier_in_macro_is_refused_without_dispatch_authority():
    report = run_static_checks(
        "#define PLACE Trade_PlaceOwnLimit\nvoid OnTick() {}", _ONE_PARAM_DESIGN
    )
    assert any(
        finding.code == StaticCheckCode.TRADE_BYPASS
        and "LIMIT completion" in finding.message
        for finding in report.findings
    )
