"""Chart-relative authored contracts, never synthetic native-performance evidence."""
from __future__ import annotations

import hashlib
from dataclasses import replace
from pathlib import Path

import pytest

from rtb.flow.staticcheck import StaticCheckCode, run_static_checks
from rtb.tester.attestation import (
    TickAttestationError,
    instrument_mql_lifecycle,
    mql_tick_attestation_source,
    parse_mql_dependency_plan,
)
from tests.test_flow_staticcheck import _ONE_PARAM_DESIGN

_FIXTURE = Path(__file__).parent / "fixtures" / "mql5" / "good.mq5"
_INDICATOR_FREE = Path(__file__).parent / "fixtures" / "mql5" / "indicator_free_chart_relative.mq5"


def test_indicator_free_chart_relative_source_is_portable():
    from rtb.dependency_timeframes import timeframe_portable

    assert timeframe_portable(_INDICATOR_FREE.read_text(encoding="utf-8")) is True


def _tick_size_source():
    return _INDICATOR_FREE.read_text(encoding="utf-8").replace(
        "MqlTick quote;",
        "double tick_size = SymbolInfoDouble(_Symbol, SYMBOL_TRADE_TICK_SIZE);\n"
        "   MqlTick quote;"
    )


def test_indicator_free_tick_size_query_is_portable():
    from rtb.dependency_timeframes import timeframe_portable

    assert timeframe_portable(_tick_size_source()) is True


@pytest.mark.parametrize("query", [
    'SymbolInfoDouble("EURUSD", SYMBOL_TRADE_TICK_SIZE)',
    'SymbolInfoDouble(other_symbol, SYMBOL_TRADE_TICK_SIZE)',
    'SymbolInfoDouble(_Symbol, SYMBOL_POINT)',
    'SymbolInfoDouble(_Symbol, SYMBOL_TRADE_TICK_SIZE, value)',
    'SymbolInfoDouble(_Symbol)',
    'SymbolInfoDouble((_Symbol), SYMBOL_TRADE_TICK_SIZE)',
    'SymbolInfoDouble(_Symbol, (SYMBOL_TRADE_TICK_SIZE))',
    'SymbolInfoDouble(_Symbol, Other(SYMBOL_TRADE_TICK_SIZE))',
    'obj.SymbolInfoDouble(_Symbol, SYMBOL_TRADE_TICK_SIZE)',
])
def test_indicator_free_tick_size_query_refuses_other_forms(query):
    from rtb.dependency_timeframes import timeframe_portable

    source = _tick_size_source().replace(
        'SymbolInfoDouble(_Symbol, SYMBOL_TRADE_TICK_SIZE)', query
    )
    assert timeframe_portable(source) is False


@pytest.mark.parametrize("extra", [
    'double (*alias)() = SymbolInfoDouble;',
    'double SymbolInfoDouble(string s, int p) { return 0; }',
    'string extra = _Symbol;',
    '#define TickSize SymbolInfoDouble',
])
def test_indicator_free_tick_size_query_refuses_indirection_and_extra_bindings(extra):
    from rtb.dependency_timeframes import timeframe_portable

    assert timeframe_portable(_tick_size_source() + '\n' + extra + '\n') is False


def test_portability_keeps_literal_and_relative_declaration_branches():
    from rtb.dependency_timeframes import timeframe_portable

    assert timeframe_portable(_source()) is True
    assert timeframe_portable(_source('PERIOD_H1', 'PERIOD_H1', 'PERIOD_H1')) is False


@pytest.mark.parametrize("mutation", [
    lambda s: s.replace("CopyRates(_Symbol, _Period", "CopyRates(\"EURUSD\", _Period"),
    lambda s: s.replace("CopyRates(_Symbol, _Period", "CopyRates(_Symbol, PERIOD_H1"),
    lambda s: s.replace("InpMagicNumber, _Symbol, _Period", "InpMagicNumber, _Symbol, PERIOD_H1"),
    lambda s: s.replace("SymbolInfoTick(_Symbol", "SymbolInfoTick(\"EURUSD\""),
    lambda s: s.replace("PeriodSeconds(_Period)", "PeriodSeconds(PERIOD_H1)"),
    lambda s: s.replace("int OnInit()", "int OtherInit()"),
    lambda s: s.replace("void OnDeinit", "void OtherDeinit"),
    lambda s: s.replace("void OnTick", "void OtherTick"),
    lambda s: s.replace("CopyRates(_Symbol", "// CopyRates(_Symbol"),
    lambda s: s + "\n#define _Symbol \"EURUSD\"\n",
    lambda s: s + "\nstring _Symbol = \"EURUSD\";\n",
    lambda s: s + "\nint _Period = PERIOD_H1;\n",
    lambda s: s + "\n#include \"foreign.mqh\"\n",
    lambda s: s + "\nvoid wrapper() { CopyClose(_Symbol, PERIOD_H1, 0, 1, x); }\n",
    lambda s: s + "\nvoid wrapper() { Evil(); }\n",
    lambda s: s + "\nint h = iMA(_Symbol, _Period, 5, 0, 0, 0);\n",
    lambda s: s + "\nint h = INVALID_HANDLE;\n",
    lambda s: s.replace("if(!Context_Init", "if(false) if(!Context_Init"),
    lambda s: s.replace("CopyRates(_Symbol", "obj.CopyRates(_Symbol"),
    lambda s: s + "\nvoid OnTimer() {}\n",
    lambda s: s.replace("MqlTick quote;", '(*CopyRates)("EURUSD", 0, 0, 1, bars);\n'
                        '   MqlTick quote;'),
    lambda s: s + "\nvoid mutate() { g_ctx.symbol = \"EURUSD\"; }\n",
    lambda s: s.replace("int OnInit()", "bool SymbolInfoTick(string s, MqlTick &q) "
                        "{ return true; }\nint OnInit()"),
    lambda s: s.replace("InpMagicNumber, _Symbol", "_Symbol, _Symbol"),
    lambda s: s + "\n// \\\nCopyClose(_Symbol,PERIOD_H1,0,1,x);\n",
])
def test_indicator_free_portability_rejects_unproven_syntax(mutation):
    from rtb.dependency_timeframes import timeframe_portable

    assert timeframe_portable(mutation(_INDICATOR_FREE.read_text(encoding="utf-8"))) is False


def _source(period="PERIOD_CURRENT", handle="_Period", context="_Period"):
    text = _FIXTURE.read_text(encoding="utf-8")
    text = text.replace(
        "_Symbol, PERIOD_M15, InpMaxPositions", f"_Symbol, {context}, InpMaxPositions"
    )
    text = text.replace("iMA(_Symbol, PERIOD_M15,", f"iMA(_Symbol, {handle},")
    return f"// RTB_DEPENDENCY iMA {period} g_ma_handle 0 1 20\n" + text


def _multi_observation_source():
    source = _source().replace("RTB_DEPENDENCY iMA", "RTB_DEPENDENCY MACDMain")
    source = source.replace(
        "iMA(_Symbol, _Period, FastPeriod, 0, MODE_SMA, PRICE_CLOSE)",
        "iMACD(_Symbol, _Period, 12, 26, 9, PRICE_CLOSE)",
    )
    source = (
        "// RTB_DEPENDENCY MACDSignal PERIOD_CURRENT g_ma_handle 1 1 35\n"
        "// RTB_DEPENDENCY MACDPrior PERIOD_CURRENT g_ma_handle 0 2 36\n"
        "// RTB_DEPENDENCY Daily PERIOD_D1 daily 0 1 50\n"
        "int daily = INVALID_HANDLE;\n" + source
    )
    return source.replace(
        "   return INIT_SUCCEEDED;",
        "   daily = iMA(_Symbol, PERIOD_D1, 50, 0, MODE_SMA, PRICE_CLOSE);\n"
        "   return INIT_SUCCEEDED;",
    )


@pytest.mark.parametrize("period", ["M30", "M15", "H1"])
def test_multi_observation_plan_and_instrumentation(period):
    source = _multi_observation_source()
    digest = hashlib.sha256(source.encode()).hexdigest()
    assert _dependency_findings(source) == []
    probes, manifest = parse_mql_dependency_plan(source, run_timeframe=period)
    assert [(p.indicator, p.timeframe, p.handle, p.buffer, p.shift) for p in probes] == [
        ("Daily", "PERIOD_D1", "daily", 0, 1),
        ("MACDMain", f"PERIOD_{period}", "g_ma_handle", 0, 1),
        ("MACDPrior", f"PERIOD_{period}", "g_ma_handle", 0, 2),
        ("MACDSignal", f"PERIOD_{period}", "g_ma_handle", 1, 1),
    ]
    assert manifest == (("Daily", "D1", 50), ("MACDMain", period, 20),
                        ("MACDPrior", period, 36), ("MACDSignal", period, 35))
    out = instrument_mql_lifecycle(
        source, generation_input_sha256="a" * 64, dependencies=probes, run_timeframe=period,
    )
    assert parse_mql_dependency_plan(out, run_timeframe=period) == (probes, manifest)
    for probe in probes:
        assert f"CopyBuffer({probe.handle},{probe.buffer},{probe.shift},1,observed)" in out
        assert f"iTime(_Symbol,{probe.timeframe},{probe.shift})" in out
    assert hashlib.sha256(source.encode()).hexdigest() == digest


@pytest.mark.parametrize("fault", ["conflict", "duplicate"])
def test_multi_observation_invalid_contract_refuses(fault):
    source = _multi_observation_source()
    if fault == "conflict":
        source = source.replace("MACDSignal PERIOD_CURRENT", "MACDSignal PERIOD_H1")
    else:
        source = source.replace("MACDSignal PERIOD_CURRENT g_ma_handle 1 1 35",
                                "MACDSignal PERIOD_CURRENT g_ma_handle 0 1 35")
    before = hashlib.sha256(source.encode()).hexdigest()
    assert _dependency_findings(source)
    with pytest.raises(TickAttestationError):
        parse_mql_dependency_plan(source, run_timeframe="H1")
    with pytest.raises(TickAttestationError):
        instrument_mql_lifecycle(source, generation_input_sha256="a" * 64,
                                 dependencies=(), run_timeframe="H1")
    assert hashlib.sha256(source.encode()).hexdigest() == before


def _dependency_findings(source):
    return [f for f in run_static_checks(
        source, _ONE_PARAM_DESIGN, require_dependency_declarations=True
    ).findings if f.code == StaticCheckCode.DEPENDENCY_DECLARATION_MISSING]


@pytest.mark.parametrize("argument", ["_Period", "PERIOD_CURRENT", "0"])
def test_static_contract_is_valid_without_a_run_manifest(argument):
    assert _dependency_findings(_source(handle=argument)) == []


@pytest.mark.parametrize("period", ["H1", "M15"])
def test_same_authored_bytes_resolve_each_run_before_observation(period):
    source = _source()
    digest = hashlib.sha256(source.encode()).hexdigest()
    probes, manifest = parse_mql_dependency_plan(source, run_timeframe=period)
    assert manifest == (("iMA", period, 20),)
    assert probes[0].timeframe == f"PERIOD_{period}"
    observer = mql_tick_attestation_source(dependencies=probes)
    assert f"iTime(_Symbol,PERIOD_{period}," in observer
    assert "PERIOD_CURRENT" not in observer
    assert hashlib.sha256(source.encode()).hexdigest() == digest


@pytest.mark.parametrize("period", [None, "", "CURRENT", "M2", "PERIOD_H1", 0, True])
def test_concrete_plan_refuses_missing_or_unsupported_run(period):
    with pytest.raises(TickAttestationError):
        parse_mql_dependency_plan(_source(), run_timeframe=period)


def test_mixed_dependencies_keep_fixed_period_fixed():
    source = _source().replace(
        "return INIT_SUCCEEDED;",
        "g_rsi = iRSI(_Symbol, PERIOD_H4, 14, PRICE_CLOSE);\n   return INIT_SUCCEEDED;",
    )
    source = "// RTB_DEPENDENCY iRSI PERIOD_H4 g_rsi 0 1 14\nint g_rsi = INVALID_HANDLE;\n" + source
    assert _dependency_findings(source) == []
    probes, manifest = parse_mql_dependency_plan(source, run_timeframe="M15")
    assert manifest == (("iMA", "M15", 20), ("iRSI", "H4", 14))
    assert [p.timeframe for p in probes] == ["PERIOD_M15", "PERIOD_H4"]


@pytest.mark.parametrize("edit", [
    lambda s: s.replace("iMA(_Symbol, _Period,", "iMA(_Symbol, PERIOD_H1,"),
    lambda s: s.replace("_Symbol, _Period, InpMaxPositions", "_Symbol, 0, InpMaxPositions"),
    lambda s: s.replace("_Symbol, _Period, InpMaxPositions", "_Symbol, PERIOD_H1, InpMaxPositions"),
    lambda s: s.replace("g_ma_handle = iMA", "other_handle = iMA"),
    lambda s: s + "\nvoid wrong(){g_ma_handle=iMA(_Symbol,PERIOD_H1,10,0,MODE_SMA,PRICE_CLOSE);}\n",
    lambda s: s + "\nvoid wrong(){g_ma_handle=other_handle;}\n",
    lambda s: "#if 0\n" + s + "\n#endif\n",
    lambda s: "#define _Period PERIOD_H1\n" + s,
    lambda s: "/*\n" + s.splitlines()[0] + "\n*/\n" + "\n".join(s.splitlines()[1:]),
    lambda s: s.replace("g_ma_handle = iMA", "// g_ma_handle = iMA"),
    lambda s: s.replace("_Period, FastPeriod", "ChoosePeriod(), FastPeriod"),
    lambda s: s.replace("   if(!Context_Init", "   // if(!Context_Init"),
    lambda s: s.replace("g_ma_handle = iMA", "if(false) g_ma_handle = iMA"),
    lambda s: s.replace("g_ma_handle = iMA", "other.g_ma_handle = iMA"),
    lambda s: s.replace("   if(!Context_Init", "   if(false) if(!Context_Init"),
    lambda s: s.replace("g_ma_handle = iMA", "{g_ma_handle = iMA").replace(
        "   return INIT_SUCCEEDED;", "   } return INIT_SUCCEEDED;"
    ),
])
def test_relative_contract_refuses_unproven_bindings(edit):
    source = edit(_source())
    assert _dependency_findings(source)
    with pytest.raises(TickAttestationError):
        parse_mql_dependency_plan(source, run_timeframe="H1")


def test_contradictory_declaration_refuses_before_concrete_plan():
    source = "// RTB_DEPENDENCY iMA PERIOD_H1 g_ma_handle 0 1 20\n" + _source()
    assert _dependency_findings(source)
    with pytest.raises(TickAttestationError):
        parse_mql_dependency_plan(source, run_timeframe="H1")


@pytest.mark.parametrize("declaration,handle", [
    ("PERIOD_M15", "PERIOD_M15"), ("PERIOD_H1", "_Period"), ("PERIOD_H1", "PERIOD_M15"),
])
def test_literal_legacy_characterization_is_unchanged(declaration, handle):
    source = _source(declaration, handle, "PERIOD_M15")
    assert _dependency_findings(source) == []
    probes, manifest = parse_mql_dependency_plan(source)
    assert manifest == (("iMA", declaration.removeprefix("PERIOD_"), 20),)
    assert probes[0].timeframe == declaration


@pytest.mark.parametrize("period", ["H1", "M15"])
def test_instrumented_plan_remains_concrete_and_resolves_source_comments(period):
    from rtb.tester.attestation import instrument_mql_lifecycle

    source = _source()
    probes, manifest = parse_mql_dependency_plan(source, run_timeframe=period)
    instrumented = instrument_mql_lifecycle(
        source, generation_input_sha256="a" * 64, dependencies=probes,
        run_timeframe=period
    )
    assert parse_mql_dependency_plan(instrumented, run_timeframe=period) == (probes, manifest)


def test_unresolved_token_cannot_be_given_to_observer():
    from rtb.tester.attestation import MqlDependencyProbe

    with pytest.raises(TickAttestationError):
        mql_tick_attestation_source(
            dependencies=(MqlDependencyProbe("iMA", "PERIOD_CURRENT", "h", 0, 1),)
        )


@pytest.mark.parametrize("period,relative", [("H1", True), ("M15", True), ("M15", False)])
def test_generation_loop_records_run_concrete_seed_without_reauthoring(tmp_path, period, relative):
    import dataclasses
    import json

    from rtb.flow.generation import GenerationOutcomeKind
    from rtb.storage.generation_attempts import GenerationAttemptRepository
    from tests import test_flow_generation as helpers

    design = helpers._structured_design()
    design = design.model_copy(update={
        "market": design.market.model_copy(update={"timeframe": period})
    })
    conn = helpers._authority_conn(tmp_path, design)
    deps, _generator, _compiler = helpers._authority_deps(conn)
    source = _source() if relative else _source("PERIOD_M15", "PERIOD_M15", "PERIOD_M15")
    deps = dataclasses.replace(deps, generate_mq5_fn=lambda *_: source)
    outcome = helpers._run_authority_loop(design, deps, tmp_path / "generation")
    assert outcome.kind == GenerationOutcomeKind.GENERATED
    selected = GenerationAttemptRepository(conn).selected(helpers._AUTHORITY_CANDIDATE)
    plan = json.loads(selected.seed.plan_json)
    assert plan["authored_source"] == source
    assert plan["authored_source_sha256"] == hashlib.sha256(source.encode()).hexdigest()
    assert plan["dependencies"] == [["iMA", period, 20]]
    assert f"iTime(_Symbol,PERIOD_{period}," in outcome.ex5_path.with_suffix(".mq5").read_text()
    conn.close()


@pytest.mark.parametrize("period,relative", [("H1", True), ("M15", True), ("M15", False)])
def test_mcp_mint_and_publication_resolve_origin_design_not_default(
    tmp_path, monkeypatch, period, relative
):
    from rtb.storage.db import connect
    from tests import test_strategy_library_publication as helpers

    conn = connect(tmp_path / "origin.sqlite3")
    campaign = helpers._campaign(conn)
    design = helpers._design()
    design = design.model_copy(update={
        "market": design.market.model_copy(update={"timeframe": period})
    })
    source = _source() if relative else _source("PERIOD_M15", "PERIOD_M15", "PERIOD_M15")
    result = _mint_with_synthetic_profile_boundary(
        conn, tmp_path, monkeypatch, helpers, campaign, design, source,
    )
    assert result["status"] == "minted"
    provenance = helpers._service(conn, tmp_path).resolve_provenance(
        design_id="relative-design", campaign_id=campaign.campaign_id,
        candidate_id="relative-candidate",
    )
    assert provenance.authored_source == source
    assert provenance.authored_source_sha256 == hashlib.sha256(source.encode()).hexdigest()
    assert provenance.timeframe == period
    assert provenance.indicator_dependencies == (("iMA", period, 20),)
    conn.close()


@pytest.mark.parametrize("period,relative", [("H1", True), ("M15", True), ("M15", False)])
def test_owned_professional_boundary_passes_actual_run_period_before_native_io(
    tmp_path, monkeypatch, period, relative
):
    from types import SimpleNamespace

    import rtb.tester.attestation as attestation
    import rtb.tester.backtest as backtest
    from rtb.orchestrator.producers import OwnedMt5ProfessionalBoundary

    source = _source() if relative else _source("PERIOD_M15", "PERIOD_M15", "PERIOD_M15")
    probes, _manifest = parse_mql_dependency_plan(source, run_timeframe=period)
    path = tmp_path / "source.mq5"
    path.write_text(attestation.instrument_mql_lifecycle(
        source, generation_input_sha256="a" * 64, dependencies=probes,
        run_timeframe=period,
    ), encoding="utf-8")
    captured = []
    real = attestation.parse_mql_dependency_plan

    class BeforeNativeIO(Exception):
        pass

    def capture(text, **kwargs):
        assert kwargs == ({"run_timeframe": period} if relative else {})
        resolved = real(text, **kwargs)
        captured.append(resolved)
        raise BeforeNativeIO

    monkeypatch.setattr(attestation, "parse_mql_dependency_plan", capture)
    monkeypatch.setattr(backtest, "_bind_profile_pending_authority", lambda *_: None)
    boundary = OwnedMt5ProfessionalBoundary(
        terminal_data_dir=tmp_path, copy_ticks_range=lambda *_: None,
    )
    with pytest.raises(BeforeNativeIO):
        boundary(
            approved=None, artifacts=SimpleNamespace(
                mq5_path=path, **({"period": period} if relative else {})
            ),
            reservation=None, stage="winner-revalidation", ordinal=1,
            professional_profile=SimpleNamespace(require_professional_decisive=lambda: None),
            attempt_id="a" * 64,
        )
    assert captured[0][1] == (("iMA", period, 20),)


@pytest.mark.parametrize("fault", [
    "handle", "malformed", "collision", "shadow", "reference", "reset", "prefix", "compound",
])
def test_refused_relative_mint_spends_no_authority_and_changes_no_bytes(
    tmp_path, monkeypatch, fault
):
    from rtb.flow.verification import VerificationWorkspace, freeze_and_mint
    from rtb.storage.db import connect
    from rtb.storage.generation_attempts import GenerationAttemptRepository
    from tests import test_strategy_library_publication as helpers

    conn = connect(tmp_path / "origin.sqlite3")
    campaign = helpers._campaign(conn)
    design = helpers._design()
    source = _source()
    if fault == "handle":
        source = source.replace("iMA(_Symbol, _Period,", "iMA(_Symbol, PERIOD_H1,")
    elif fault == "malformed":
        source = source.replace("g_ma_handle 0 1 20", "g_ma_handle -1 1 20")
    elif fault in {"shadow", "reference", "reset", "prefix", "compound"}:
        source = _binding_fault_source(fault)
    else:
        source = "// RTB_DEPENDENCY iMA PERIOD_M15 second 0 1 20\n" + source
        source = source.replace(
            "SStrategyContext g_ctx;", "int second=INVALID_HANDLE;\nSStrategyContext g_ctx;"
        )
        source = source.replace(
            "   return INIT_SUCCEEDED;",
            "   second=iMA(_Symbol,PERIOD_M15,10,0,MODE_SMA,PRICE_CLOSE);\n"
            "   return INIT_SUCCEEDED;",
        )
    helpers._register(
        conn, tmp_path, design=design, design_id="refused-relative",
        campaign=campaign, source=source,
    )
    helpers._write_receipt(tmp_path, "refused-relative", design.strategy_id)
    from types import SimpleNamespace

    from rtb.storage.campaigns import ExecutionProfileRepository

    monkeypatch.setattr(ExecutionProfileRepository, "project_for_campaign",
                        lambda *_: SimpleNamespace(profile_id="synthetic-profile"))
    before = {p.relative_to(tmp_path).as_posix(): p.read_bytes()
              for p in tmp_path.rglob("*") if p.is_file()}
    with pytest.raises(TickAttestationError):
        freeze_and_mint(
            VerificationWorkspace(
                conn=conn, workspace_root=helpers._workspace_root(tmp_path),
                kernel_root=helpers.DEFAULT_KERNEL_ROOT,
            ), helpers._deps(), design_id="refused-relative", campaign_id=campaign.campaign_id,
            candidate_id="refused-relative-candidate", generation=1, complexity_score=1.0,
            now_utc="2020-02-02T00:00:00Z", usage_fn=helpers._usage_fn,
        )
    assert GenerationAttemptRepository(conn).latest("refused-relative") is None
    assert {p.relative_to(tmp_path).as_posix(): p.read_bytes()
            for p in tmp_path.rglob("*") if p.is_file()} == before
    conn.close()


def _mint_with_synthetic_profile_boundary(
    conn, tmp_path, monkeypatch, helpers, campaign, design, source,
):
    """Real MCP authority/seed/mint path; only profile presence and native calls are fake."""
    from types import SimpleNamespace

    from rtb.flow.verification import VerificationWorkspace, freeze_and_mint
    from rtb.storage.campaigns import ExecutionProfileRepository

    helpers._register(
        conn, tmp_path, design=design, design_id="relative-design",
        campaign=campaign, source=source,
    )
    helpers._write_receipt(tmp_path, "relative-design", design.strategy_id)
    monkeypatch.setattr(ExecutionProfileRepository, "project_for_campaign",
                        lambda *_: SimpleNamespace(profile_id="synthetic-profile"))
    return freeze_and_mint(
        VerificationWorkspace(
            conn=conn, workspace_root=helpers._workspace_root(tmp_path),
            kernel_root=helpers.DEFAULT_KERNEL_ROOT,
        ), helpers._deps(), design_id="relative-design", campaign_id=campaign.campaign_id,
        candidate_id="relative-candidate", generation=1, complexity_score=1.0,
        now_utc="2020-02-02T00:00:00Z", usage_fn=helpers._usage_fn,
    )


def test_dependency_names_are_labels_and_support_two_averages_on_the_same_period():
    source = _source().replace("RTB_DEPENDENCY iMA", "RTB_DEPENDENCY EMAfast")
    source = "// RTB_DEPENDENCY EMAslow PERIOD_CURRENT slow 0 1 50\n" + source
    source = source.replace(
        "SStrategyContext g_ctx;", "int slow=INVALID_HANDLE;\nSStrategyContext g_ctx;"
    )
    source = source.replace(
        "   return INIT_SUCCEEDED;",
        "   slow=iMA(_Symbol,_Period,50,0,MODE_SMA,PRICE_CLOSE);\n   return INIT_SUCCEEDED;",
    )
    assert _dependency_findings(source) == []
    _probes, manifest = parse_mql_dependency_plan(source, run_timeframe="M15")
    assert manifest == (("EMAfast", "M15", 20), ("EMAslow", "M15", 50))

def _binding_fault_source(fault):
    source = _source()
    if fault == "shadow":
        source = source.replace("   g_ma_handle = iMA", "   int g_ma_handle = iMA")
    else:
        mutation = {
            "reference": "ClearHandle(g_ma_handle);",
            "reset": "g_ma_handle = INVALID_HANDLE;",
            "prefix": "++g_ma_handle;",
            "compound": "g_ma_handle *= 2;",
        }[fault]
        source = source.replace(
            "   return INIT_SUCCEEDED;",
            "   " + mutation + chr(10) + "   return INIT_SUCCEEDED;",
        )
        if fault == "reference":
            source += chr(10) + "void ClearHandle(int &h) {h=INVALID_HANDLE;}" + chr(10)
    return source


@pytest.mark.parametrize("fault", ["shadow", "reference", "reset", "prefix", "compound"])
def test_relative_handle_binding_cannot_be_replaced_or_shadowed(fault):
    source = _binding_fault_source(fault)
    assert _dependency_findings(source)
    with pytest.raises(TickAttestationError):
        parse_mql_dependency_plan(source, run_timeframe="H1")


@pytest.mark.parametrize("fault", [
    "omitted", "empty", "timeframe", "handle", "buffer", "shift", "indicator",
])
def test_relative_instrumentation_rejects_unbound_or_substituted_probes(fault):
    source = _source()
    probes, _manifest = parse_mql_dependency_plan(source, run_timeframe="H1")
    kwargs = {}
    if fault == "empty":
        kwargs["dependencies"] = ()
    elif fault != "omitted":
        kwargs["run_timeframe"] = "H1"
        value = {
            "timeframe": "PERIOD_M15", "handle": "foreign", "buffer": 1,
            "shift": 2, "indicator": "foreign",
        }[fault]
        kwargs["dependencies"] = (replace(probes[0], **{fault: value}),)
    with pytest.raises(TickAttestationError):
        instrument_mql_lifecycle(source, generation_input_sha256="a" * 64, **kwargs)


@pytest.mark.parametrize("fault", ["no_run", "unsupported_run", "empty", "duplicate", "wrong_run"])
def test_relative_instrumentation_requires_exact_concrete_run_binding(fault):
    source = _source()
    probes, _manifest = parse_mql_dependency_plan(source, run_timeframe="H1")
    period = {"no_run": None, "unsupported_run": "M2", "wrong_run": "M15"}.get(fault, "H1")
    supplied = () if fault == "empty" else probes * 2 if fault == "duplicate" else probes
    with pytest.raises(TickAttestationError):
        instrument_mql_lifecycle(
            source, generation_input_sha256="a" * 64, dependencies=supplied, run_timeframe=period,
        )


def _recheck_mixed_source():
    text = _source().replace("RTB_DEPENDENCY iMA", "RTB_DEPENDENCY EMA")
    text = (
        "// RTB_DEPENDENCY RSI PERIOD_H4 fixed 0 1 14\n"
        "int fixed = INVALID_HANDLE;\n" + text
    )
    return text.replace(
        "   return INIT_SUCCEEDED;",
        "   fixed = iRSI(_Symbol, PERIOD_H4, 14, PRICE_CLOSE);\n   return INIT_SUCCEEDED;",
    )


@pytest.mark.parametrize("period", ["H1", "M15"])
def test_recheck_mixed_concrete_instrumentation_roundtrip(period):
    text = _recheck_mixed_source()
    before = hashlib.sha256(text.encode()).hexdigest()
    probes, manifest = parse_mql_dependency_plan(text, run_timeframe=period)
    assert manifest == (("EMA", period, 20), ("RSI", "H4", 14))
    out = instrument_mql_lifecycle(
        text, generation_input_sha256="a" * 64, dependencies=probes, run_timeframe=period,
    )
    assert parse_mql_dependency_plan(out, run_timeframe=period) == (probes, manifest)
    assert "iTime(_Symbol,PERIOD_H4," in out
    assert f"iTime(_Symbol,PERIOD_{period}," in out
    assert hashlib.sha256(text.encode()).hexdigest() == before


@pytest.mark.parametrize("fault", ["order", "count", "duplicate", "extra", "wrong_run"])
def test_recheck_exact_plan_sequence_and_explicit_context(fault):
    text = _recheck_mixed_source()
    probes, _manifest = parse_mql_dependency_plan(text, run_timeframe="H1")
    supplied = {
        "order": probes[::-1], "count": probes[:1], "duplicate": probes[:1] * 2,
        "extra": probes + (replace(probes[0], indicator="Other"),), "wrong_run": probes,
    }[fault]
    with pytest.raises(
        TickAttestationError, match="^relative instrumentation probes differ from the RUN plan$",
    ):
        instrument_mql_lifecycle(
            text, generation_input_sha256="a" * 64, dependencies=supplied,
            run_timeframe="M15" if fault == "wrong_run" else "H1",
        )


@pytest.mark.parametrize("period", [None, "M2", "", 0, True])
def test_recheck_actual_context_is_required_even_with_good_probes(period):
    probes, _manifest = parse_mql_dependency_plan(_source(), run_timeframe="H1")
    with pytest.raises(
        TickAttestationError,
        match="^relative dependency plan requires a supported RUN timeframe$",
    ):
        instrument_mql_lifecycle(
            _source(), generation_input_sha256="a" * 64, dependencies=probes, run_timeframe=period,
        )
