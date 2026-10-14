"""Standing evasion corpus for `rtb.flow.staticcheck` (change
`rtb-flow-verification-hardening-r1`, tasks.md 4.1).

Every probe a six-way cross-agent Judgment Day audit reproduced against
the static validator (proposal.md's Group A, "static-check evasions"),
plus every REFUTED claim from the same audits (proposal.md, "Out of
scope -- refuted claims") that concerns THIS module specifically, lives
here as a NAMED test -- including the probes that already passed before
this round, so this file is a standing corpus a later round extends
rather than a one-round artifact that gets deleted once its findings are
closed.

Deliberately self-contained (does not import from `test_flow_
staticcheck.py`), mirroring that file's own stated discipline, so this
corpus never depends on fixtures another test module might rename or
remove.

Every probe is built from `good.mq5` (`backend/tests/fixtures/mql5/`)
via a small, targeted text substitution -- this keeps every probe
otherwise identical to a genuinely clean generated EA, so the ONE
finding (or absence of one) each test asserts is never accidentally
entangled with an unrelated defect the base fixture might have.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from rtb.flow.models import (
    AcceptanceExample,
    EvaluationTiming,
    ExecutionSettings,
    MarketSpec,
    ParameterDefinition,
    ParameterType,
    PositionSizing,
    PositionSizingMode,
    SignalSpec,
    StrategyDesign,
)
from rtb.flow.staticcheck import StaticCheckCode, run_static_checks

_FIXTURES_DIR = Path(__file__).resolve().parent / "fixtures" / "mql5"
_KERNEL_DIR = Path(__file__).resolve().parents[2] / "backend" / "mql5" / "kernel"

_GOOD_SOURCE = (_FIXTURES_DIR / "good.mq5").read_text(encoding="utf-8")


@pytest.mark.parametrize("probe", [
    "RtbPending_Append();", "int x = RtbPending_handle;",
    "RtbPending_ready = true;", "RtbPending_Row item;",
    "#define ALIAS RtbPending_Reserve", "#define RtbPending_future 1",
])
def test_pending_internal_namespace_is_not_a_generated_capability(probe):
    source = _GOOD_SOURCE + "\n" + probe + "\n"
    report = run_static_checks(source, _design())
    assert any(f.code == StaticCheckCode.TRADE_BYPASS for f in report.findings)


@pytest.mark.parametrize("probe", [
    "#define CAT(a,b) a ## b\nvoid bad(){ CAT(Rtb,Pending_Append)(); }",
    "#define A Rtb\n#define B Pending_Append\n#define CAT(a,b) a ## b\n"
    "void bad(){ CAT(A,B)(); }",
])
def test_pending_token_pasting_cannot_create_internal_authority(probe):
    report = run_static_checks(_GOOD_SOURCE + "\n" + probe, _design())
    assert any(f.severity.value == "fail" for f in report.findings)


def test_pending_prefix_in_comments_and_unrelated_names_is_inert():
    source = _GOOD_SOURCE + '\n// RtbPending_Append();\nint MyRtbPending_value = 0;\n'
    report = run_static_checks(source, _design())
    assert not any(f.code == StaticCheckCode.TRADE_BYPASS for f in report.findings)


# The exact text of good.mq5's own closed-bar gate -- probes mutate THIS
# substring, leaving everything else in the fixture untouched.
_GATE_BLOCK = "   if(!Context_IsNewBar(g_ctx))\n      return;\n"
assert _GATE_BLOCK in _GOOD_SOURCE

# The exact text of good.mq5's own CHECKED CopyBuffer call.
_COPYBUFFER_CHECKED_BLOCK = (
    "   if(CopyBuffer(g_ma_handle, 0, 0, 3, ma_buffer) < 3)\n      return;\n"
)
assert _COPYBUFFER_CHECKED_BLOCK in _GOOD_SOURCE

_MAGIC_INPUT_LINE = "input long   InpMagicNumber    = 20260001;\n"
assert _MAGIC_INPUT_LINE in _GOOD_SOURCE

# Inserted immediately after the last kernel `#include` -- a safe,
# neutral spot for a `#define` directive that must not interact with any
# other check in this module.
_LAST_INCLUDE_LINE = '#include "../Include/RTB/SignalLogger.mqh"\n'
assert _LAST_INCLUDE_LINE in _GOOD_SOURCE


def _design(
    *, evaluate_on: EvaluationTiming = EvaluationTiming.CLOSED_BAR
) -> StrategyDesign:
    return StrategyDesign(
        schema_version=1,
        strategy_id="evasion-corpus-fixture",
        market=MarketSpec(symbol="EURUSD", timeframe="M15"),
        behavior="Moving-average crossover fixture used only by the evasion corpus.",
        signals=SignalSpec(
            entry_description="Fast MA crosses above/below the prior bar's value.",
            exit_description="Kernel-managed; no explicit exit signal in this fixture.",
        ),
        risk=PositionSizing(mode=PositionSizingMode.FIXED_LOT, fixed_lot=0.10),
        execution=ExecutionSettings(evaluate_on=evaluate_on, max_positions=1),
        required_capabilities=(),
        parameters=(
            ParameterDefinition(
                name="FastPeriod",
                type=ParameterType.INT,
                default=10,
                minimum=2,
                maximum=50,
                step=1,
                optimizable=True,
            ),
        ),
        assumptions=(),
        acceptance_examples=(
            AcceptanceExample(
                example_id="ex-1", given="a fast MA crossover", expect="a market order"
            ),
        ),
    )


_CLOSED_BAR_DESIGN = _design()
_TICK_DESIGN = _design(evaluate_on=EvaluationTiming.TICK)


def _codes(source: str, design: StrategyDesign = _CLOSED_BAR_DESIGN) -> set[StaticCheckCode]:
    return {finding.code for finding in run_static_checks(source, design).findings}


def _inject_after_gate(snippet: str) -> str:
    return _GOOD_SOURCE.replace(_GATE_BLOCK, _GATE_BLOCK + snippet, 1)


def _inject_after_last_include(snippet: str) -> str:
    return _GOOD_SOURCE.replace(_LAST_INCLUDE_LINE, _LAST_INCLUDE_LINE + snippet, 1)


class TestStopTighteningCheckedResultBoundary:
    """Exercise the public validator; these probes never execute MQL5."""

    def test_consumed_direct_call_stays_clean(self) -> None:
        source = _inject_after_gate(
            "   if(!Trade_TightenOwnStop(g_ctx, 96.0)) return;\n"
        )
        assert not _codes(source)

    def test_aliases_cannot_hide_a_discard(self) -> None:
        for replacement in ("Trade_TightenOwnStop", "(Trade_TightenOwnStop)"):
            source = _inject_after_last_include(f"#define TIGHTEN {replacement}\n")
            source = source.replace(_GATE_BLOCK, _GATE_BLOCK + "   TIGHTEN(g_ctx, 96.0);\n")
            assert StaticCheckCode.TRADE_RESULT_UNCHECKED in _codes(source)

    def test_forwarding_cannot_hide_a_discard(self) -> None:
        source = _inject_after_last_include(
            "bool Tighten(){ return Trade_TightenOwnStop(g_ctx, 96.0); }\n"
        )
        source = source.replace(_GATE_BLOCK, _GATE_BLOCK + "   Tighten();\n")
        assert StaticCheckCode.TRADE_RESULT_UNCHECKED in _codes(source)

    def test_native_modify_and_ticket_discovery_stay_forbidden(self) -> None:
        modify = _inject_after_gate("   manager.PositionModify(7, 96.0, 120.0);\n")
        query = _inject_after_gate("   ulong ticket = PositionGetTicket(0);\n")
        assert StaticCheckCode.TRADE_BYPASS in _codes(modify)
        assert StaticCheckCode.POSITION_BYPASS in _codes(query)


class TestTicketStopTighteningBoundary:
    @pytest.mark.parametrize("call", [
        "Trade_TightenOwnStopByTicket(g_ctx, 7, 96.0)",
        "::Trade_TightenOwnStopByTicket(g_ctx, 7, 96.0)",
    ])
    def test_checked_direct_call(self, call):
        assert not _codes(_inject_after_gate(f"   if(!{call}) return;\n"))

    @pytest.mark.parametrize("replacement", [
        "Trade_TightenOwnStopByTicket", "(Trade_TightenOwnStopByTicket)",
    ])
    def test_macro_alias_refuses(self, replacement):
        source = _inject_after_last_include(f"#define TIGHTEN {replacement}\n")
        assert StaticCheckCode.TRADE_RESULT_UNCHECKED in _codes(source)

    @pytest.mark.parametrize("snippet", [
        "bool Helper(){ return Trade_TightenOwnStopByTicket(g_ctx, 7, 96.0); }\n",
        "#define TIGHTEN(c,t,s) Trade_TightenOwnStopByTicket(c,t,s)\n",
    ])
    def test_forwarding_refuses(self, snippet):
        assert StaticCheckCode.TRADE_RESULT_UNCHECKED in _codes(
            _inject_after_last_include(snippet)
        )

    @pytest.mark.parametrize("call", [
        "x.Trade_TightenOwnStopByTicket(g_ctx, 7, 96.0)",
        "Fake::Trade_TightenOwnStopByTicket(g_ctx, 7, 96.0)",
        "x . Trade_TightenOwnStopByTicket(g_ctx, 7, 96.0)",
        "Outer :: Inner :: Trade_TightenOwnStopByTicket(g_ctx, 7, 96.0)",
    ])
    def test_qualified_non_kernel_call_refuses(self, call):
        assert StaticCheckCode.TRADE_BYPASS in _codes(
            _inject_after_gate(f"   if(!{call}) return;\n")
        )


class TestGoodFixtureBaseline:
    """The unmutated base every probe below diffs against must itself be
    clean -- if this ever fails, every other test in this file is
    diffing against a fixture that is no longer a trustworthy baseline."""

    def test_good_fixture_has_no_fail_finding(self) -> None:
        report = run_static_checks(_GOOD_SOURCE, _CLOSED_BAR_DESIGN)
        assert report.passed is True


class TestA1NewBarGateMustConsumeItsResult:
    """A1 (design.md § A1): presence alone is not enough -- the gate's
    boolean result must be CONSUMED by at least one occurrence."""

    def test_dead_call_in_constant_false_guard_fires(self) -> None:
        """The probe-confirmed evasion itself:
        `if(false) Context_IsNewBar(g_ctx);` -- present, but every
        occurrence discards its result."""
        source = _GOOD_SOURCE.replace(
            _GATE_BLOCK, "   if(false) Context_IsNewBar(g_ctx);\n", 1
        )
        assert StaticCheckCode.NEWBAR_GATE_MISSING in _codes(source)

    def test_switch_default_label_dead_call_fires(self) -> None:
        """R2-A (CRITICAL, design-round2.md § R2-A): `switch(0){ default:
        Context_IsNewBar(g_ctx); }` -- round 1's single-preceding-
        character predicate read the label's `:` as a ternary (value
        position, consumed) and missed this entirely."""
        source = _GOOD_SOURCE.replace(
            _GATE_BLOCK,
            "   switch(0)\n   {\n      default: Context_IsNewBar(g_ctx);\n   }\n",
            1,
        )
        assert StaticCheckCode.NEWBAR_GATE_MISSING in _codes(source)

    def test_negated_dead_call_under_constant_false_guard_fires(self) -> None:
        """R2-A: `if(false) !Context_IsNewBar(g_ctx);` -- a `!` prefix
        directly before the call read as "value position" under round
        1's rule no matter what followed it, evading with a single
        extra character."""
        source = _GOOD_SOURCE.replace(
            _GATE_BLOCK, "   if(false) !Context_IsNewBar(g_ctx);\n", 1
        )
        assert StaticCheckCode.NEWBAR_GATE_MISSING in _codes(source)

    def test_comma_operator_dead_call_fires(self) -> None:
        """R2-A: `d = true, Context_IsNewBar(g_ctx);` -- the comma
        operator's discarded tail value, which round 1's rule read as an
        argument-separator-shaped "value position" instead."""
        source = _GOOD_SOURCE.replace(
            _GATE_BLOCK, "   bool d;\n   d = true, Context_IsNewBar(g_ctx);\n", 1
        )
        assert StaticCheckCode.NEWBAR_GATE_MISSING in _codes(source)

    def test_return_of_call_in_a_separate_function_still_passes(self) -> None:
        """R2-A false-positive fix: `bool Fresh(){ return Context_
        IsNewBar(g_ctx); }` must NOT report NEWBAR_GATE_MISSING -- `return`
        consumes the result. The canonical gate is removed entirely so
        this helper is the ONLY `Context_IsNewBar(` occurrence left in
        the file."""
        source = _inject_after_last_include(
            "bool Fresh(SStrategyContext &ctx){ return Context_IsNewBar(ctx); }\n"
        )
        source = source.replace(_GATE_BLOCK, "", 1)
        assert StaticCheckCode.NEWBAR_GATE_MISSING not in _codes(source)

    def test_canonical_negation_form_still_passes(self) -> None:
        """The canonical, documented form -- `if(!Context_IsNewBar(g_ctx))
        return;` -- must keep passing (this is good.mq5 unmutated)."""
        assert StaticCheckCode.NEWBAR_GATE_MISSING not in _codes(_GOOD_SOURCE)

    def test_assignment_form_consumes_and_passes(self) -> None:
        """`bool fresh = Context_IsNewBar(g_ctx);` -- an assignment
        consumes the result (preceded by `=`), so this must pass even
        though the canonical negation form is gone entirely."""
        source = _GOOD_SOURCE.replace(
            _GATE_BLOCK, "   bool fresh = Context_IsNewBar(g_ctx);\n", 1
        )
        assert StaticCheckCode.NEWBAR_GATE_MISSING not in _codes(source)

    def test_tick_mode_short_circuits_regardless_of_gate_shape(self) -> None:
        """`evaluate_on == tick` is a documented non-goal (design.md § A1)
        -- neither the presence nor the consumption rule is ever
        evaluated, even when the gate is entirely absent."""
        source = _GOOD_SOURCE.replace(_GATE_BLOCK, "", 1)
        assert "Context_IsNewBar" not in source
        assert StaticCheckCode.NEWBAR_GATE_MISSING not in _codes(source, _TICK_DESIGN)


class TestA2CopybufferMustNotDependOnLineLayout:
    """A2 (design.md § A2): `_COPYBUFFER_STATEMENT_PATTERN`'s line anchor
    is replaced by the shared `_call_is_in_statement_position` predicate
    -- line layout stops mattering entirely."""

    def test_prior_statement_same_line_fires(self) -> None:
        """`int z = 0; CopyBuffer(...);` -- the bare call is NOT the
        first token on its physical line, which evaded the old
        line-anchored pattern."""
        source = _GOOD_SOURCE.replace(
            _COPYBUFFER_CHECKED_BLOCK,
            "   int z = 0; CopyBuffer(g_ma_handle, 0, 0, 3, ma_buffer);\n",
            1,
        )
        assert StaticCheckCode.COPYBUFFER_UNCHECKED in _codes(source)

    def test_if_true_wrapper_fires(self) -> None:
        """`if(true) CopyBuffer(...);` -- the bare call sits as an `if`
        body, preceded by `)`, which also evaded the old pattern."""
        source = _GOOD_SOURCE.replace(
            _COPYBUFFER_CHECKED_BLOCK,
            "   if(true) CopyBuffer(g_ma_handle, 0, 0, 3, ma_buffer);\n",
            1,
        )
        assert StaticCheckCode.COPYBUFFER_UNCHECKED in _codes(source)

    def test_case_label_bare_call_fires(self) -> None:
        """R2-A (CRITICAL, design-round2.md § R2-A): `case 1: CopyBuffer(
        ...);` -- a STRICT REGRESSION versus the pre-round-1 line-anchored
        pattern, which caught this exact line-start-in-a-case-body shape;
        round 1's single-preceding-character predicate read the label's
        `:` as a ternary (value position, consumed) and lost it."""
        source = _GOOD_SOURCE.replace(
            _COPYBUFFER_CHECKED_BLOCK,
            "   switch(1)\n"
            "   {\n"
            "      case 1: CopyBuffer(g_ma_handle, 0, 0, 3, ma_buffer);\n"
            "   }\n",
            1,
        )
        assert StaticCheckCode.COPYBUFFER_UNCHECKED in _codes(source)

    def test_comma_operator_bare_call_fires(self) -> None:
        """R2-A: `z = 1, CopyBuffer(...);` -- the comma operator's
        discarded tail value, which round 1's rule read as an argument-
        separator-shaped "value position" instead."""
        source = _GOOD_SOURCE.replace(
            _COPYBUFFER_CHECKED_BLOCK,
            "   int z;\n   z = 1, CopyBuffer(g_ma_handle, 0, 0, 3, ma_buffer);\n",
            1,
        )
        assert StaticCheckCode.COPYBUFFER_UNCHECKED in _codes(source)

    def test_cast_form_still_passes(self) -> None:
        """R2-A false-positive fix: `int n = (int)CopyBuffer(...);` -- a
        cast closes with `)` exactly like an `if` condition does; round
        1's single-character rule could not tell the two apart and
        wrongly flagged this."""
        source = _GOOD_SOURCE.replace(
            _COPYBUFFER_CHECKED_BLOCK,
            "   int n = (int)CopyBuffer(g_ma_handle, 0, 0, 3, ma_buffer);\n",
            1,
        )
        assert StaticCheckCode.COPYBUFFER_UNCHECKED not in _codes(source)

    def test_checked_form_still_passes(self) -> None:
        """`if(CopyBuffer(...) < 3)` -- the call is preceded by `(`
        (value position): this is good.mq5 unmutated."""
        assert StaticCheckCode.COPYBUFFER_UNCHECKED not in _codes(_GOOD_SOURCE)

    def test_assignment_form_still_passes(self) -> None:
        """`const int n = CopyBuffer(...);` -- preceded by `=` (value
        position): consumed, no finding."""
        source = _GOOD_SOURCE.replace(
            _COPYBUFFER_CHECKED_BLOCK,
            "   const int n = CopyBuffer(g_ma_handle, 0, 0, 3, ma_buffer);\n",
            1,
        )
        assert StaticCheckCode.COPYBUFFER_UNCHECKED not in _codes(source)

    def test_multiline_arguments_still_detected(self) -> None:
        """Guards the G4.4 regression the rewrite supersedes: a bare,
        unchecked call whose ARGUMENTS wrap across physical lines must
        still be classified correctly (statement position, FAIL) --
        `_call_is_in_statement_position` looks BACKWARD from the call's
        own start, never forward through the argument list."""
        source = _GOOD_SOURCE.replace(
            _COPYBUFFER_CHECKED_BLOCK,
            "   CopyBuffer(\n      g_ma_handle, 0, 0, 3, ma_buffer\n   );\n",
            1,
        )
        assert StaticCheckCode.COPYBUFFER_UNCHECKED in _codes(source)

    def test_parenthesized_case_label_bare_call_fires(self) -> None:
        """R3-1 (REGRESSION vs `main`, design-round3.md § R3-1): `case
        (1): CopyBuffer(...);` -- round 2's label pattern excluded `(`/
        `)` from the label's own expression class entirely, so this
        shape was never recognised as a label at all, and the call
        wrongly read as preceded by an unrelated ternary `:`. `main`'s
        superseded anchored pattern caught this exact same-line-start
        shape; both round 1 and round 2 lost it -- a STRICT REGRESSION."""
        source = _GOOD_SOURCE.replace(
            _COPYBUFFER_CHECKED_BLOCK,
            "   switch(1)\n"
            "   {\n"
            "      case (1): CopyBuffer(g_ma_handle, 0, 0, 3, ma_buffer);\n"
            "   }\n",
            1,
        )
        assert StaticCheckCode.COPYBUFFER_UNCHECKED in _codes(source)

    def test_return_of_cast_call_in_a_separate_function_still_passes(self) -> None:
        """R3-2 (FALSE POSITIVE, design-round3.md § R3-2): `return (int)
        CopyBuffer(...);` -- the character immediately before the cast's
        own `(` is `n`, the tail of the `return` keyword, which round 2
        misread as "an operand precedes this paren", so the cast was
        never stripped and the untouched `return (int)` tail matched no
        recognised shape."""
        source = _inject_after_last_include(
            "int Fetch(){ return (int)CopyBuffer(g_ma_handle, 0, 0, 3, ma_buffer); }\n"
        )
        assert StaticCheckCode.COPYBUFFER_UNCHECKED not in _codes(source)

    def test_binary_plus_operand_form_still_passes(self) -> None:
        """R3-3 (FALSE POSITIVE, design-round3.md § R3-3): `int t = a +
        CopyBuffer(...);` -- round 2 stripped the `+` unconditionally as
        if it were always unary, leaving `int t = a`, which ends in an
        identifier character and fell through to the fail-closed
        DISCARDED default."""
        source = _GOOD_SOURCE.replace(
            _COPYBUFFER_CHECKED_BLOCK,
            "   int a = 1;\n   int t = a + CopyBuffer(g_ma_handle, 0, 0, 3, ma_buffer);\n",
            1,
        )
        assert StaticCheckCode.COPYBUFFER_UNCHECKED not in _codes(source)

    def test_binary_plus_bare_statement_still_fires(self) -> None:
        """Regression guard, pinned against the previous test: `a +
        CopyBuffer(...);` as a BARE statement carries the same `+`
        operator, but nothing precedes the WHOLE `a + ` expression
        either, so the statement's own value is still discarded -- the
        two shapes must classify oppositely (no left operand: discarded
        here; consumed by the assignment above)."""
        source = _GOOD_SOURCE.replace(
            _COPYBUFFER_CHECKED_BLOCK,
            "   int a = 1;\n   a + CopyBuffer(g_ma_handle, 0, 0, 3, ma_buffer);\n",
            1,
        )
        assert StaticCheckCode.COPYBUFFER_UNCHECKED in _codes(source)

    def test_for_condition_clause_call_still_passes(self) -> None:
        """R3-4 (FALSE POSITIVE, design-round3.md § R3-4): `for(int i=0;
        CopyBuffer(...) > 0; i++){ break; }` -- round 2's bracket-unaware
        `;` split cut the statement at the `for` header's OWN clause
        semicolons, so the enclosing `for(` landed in a different span
        and the call saw empty preceding text, reading as discarded."""
        source = _GOOD_SOURCE.replace(
            _COPYBUFFER_CHECKED_BLOCK,
            "   for(int i = 0; CopyBuffer(g_ma_handle, 0, 0, 3, ma_buffer) > 0; i++)\n"
            "   {\n      break;\n   }\n",
            1,
        )
        assert StaticCheckCode.COPYBUFFER_UNCHECKED not in _codes(source)

    def test_initializer_list_element_still_passes(self) -> None:
        """R3-5 (FALSE POSITIVE, design-round3.md § R3-5): `int c[2] =
        {0, CopyBuffer(...)};` -- advancing past the initializer's own
        `{` as if it were a block brace discarded the `= {` context
        entirely, leaving `0, ` before the call, whose top-level `,`
        then read as the comma OPERATOR (discarded) instead of an
        initializer-list separator."""
        source = _GOOD_SOURCE.replace(
            _COPYBUFFER_CHECKED_BLOCK,
            "   int c[2] = {0, CopyBuffer(g_ma_handle, 0, 0, 3, ma_buffer)};\n",
            1,
        )
        assert StaticCheckCode.COPYBUFFER_UNCHECKED not in _codes(source)


class TestA3HistoryAndOrderSurfaceIsCovered:
    """A3 (tasks.md 1.3): the order/deal history surface is covered by
    the SAME POSITION_BYPASS contract the open-position surface already
    enforced."""

    def test_history_select_and_deal_get_double_fire(self) -> None:
        source = _inject_after_gate(
            "   HistorySelect(0, TimeCurrent());\n"
            "   double p = HistoryDealGetDouble(0, DEAL_PROFIT);\n"
        )
        assert StaticCheckCode.POSITION_BYPASS in _codes(source)

    def test_order_select_fires(self) -> None:
        source = _inject_after_gate("   OrderSelect(0);\n")
        assert StaticCheckCode.POSITION_BYPASS in _codes(source)

    def test_history_deal_select_and_history_order_select_fire(self) -> None:
        """R2-G (SUGGESTION, design-round2.md § R2-G): `\\bHistorySelect\\b`
        matches neither name (the trailing `Deal`/`Order` breaks the word
        boundary) -- both are real MQL5 natives and were missing from the
        deny set entirely before this round."""
        source = _inject_after_gate("   HistoryDealSelect(12345);\n")
        assert StaticCheckCode.POSITION_BYPASS in _codes(source)

        source = _inject_after_gate("   HistoryOrderSelect(12345);\n")
        assert StaticCheckCode.POSITION_BYPASS in _codes(source)

    def test_history_define_alias_fires(self) -> None:
        source = _inject_after_last_include("#define H HistorySelect\n")
        source = source.replace(_GATE_BLOCK, _GATE_BLOCK + "   H(0, TimeCurrent());\n", 1)
        assert StaticCheckCode.POSITION_BYPASS in _codes(source)

    def test_kernel_source_uses_only_the_audited_deal_history_chain(self) -> None:
        """The static validator never scans kernel source at all (module
        docstring, "Defense-in-depth, not a sandbox") -- generated code
        remains denied every history selector. The audited kernel alone may
        select CTrade's ResultDeal for market fills and exact saved pending
        orders/history/deals for lifecycle authentication. No other kernel file
        acquires that authority; generated-source denies remain unchanged."""
        history_names = (
            "HistorySelect",
            "HistorySelectByPosition",
            "HistoryOrderSelect",
            "HistoryDealsTotal",
            "HistoryOrdersTotal",
            "HistoryDealGetTicket",
            "HistoryDealGetDouble",
            "HistoryDealGetString",
            "HistoryOrderGetTicket",
            "HistoryOrderGetInteger",
            "HistoryOrderGetDouble",
            "HistoryOrderGetString",
            "OrderSelect",
            "OrdersTotal",
            "OrderGetTicket",
            "OrderGetInteger",
            "OrderGetDouble",
            "OrderGetString",
        )
        for mqh_path in _KERNEL_DIR.glob("*.mqh"):
            text = mqh_path.read_text(encoding="utf-8")
            if mqh_path.name != "TradeManagement.mqh":
                for name in history_names:
                    assert name not in text, f"{mqh_path.name} unexpectedly uses {name!r}"
            for name in history_names:
                source = _inject_after_gate(f"   {name}(0);\n")
                assert StaticCheckCode.POSITION_BYPASS in _codes(source)

        trade_kernel = (_KERNEL_DIR / "TradeManagement.mqh").read_text(encoding="utf-8")
        assert "HistoryDealSelect(deal)" in trade_kernel
        assert "HistoryDealGetInteger(deal, DEAL_POSITION_ID, position_identifier)" in trade_kernel


class TestA4FolderCapabilitiesAreCovered:
    """A4 (tasks.md 1.4): the folder-manipulation natives are a SEPARATE
    name family from `File*` and needed their own explicit pattern."""

    def test_folder_create_fires(self) -> None:
        source = _inject_after_gate('   FolderCreate("evasion-probe");\n')
        assert StaticCheckCode.BLOCKED_CAPABILITY in _codes(source)

    def test_folder_delete_fires(self) -> None:
        source = _inject_after_gate('   FolderDelete("evasion-probe");\n')
        assert StaticCheckCode.BLOCKED_CAPABILITY in _codes(source)

    def test_folder_clean_fires(self) -> None:
        source = _inject_after_gate('   FolderClean("evasion-probe");\n')
        assert StaticCheckCode.BLOCKED_CAPABILITY in _codes(source)

    def test_file_open_still_fires_no_regression(self) -> None:
        source = _inject_after_gate('   int h = FileOpen("x.txt", FILE_WRITE|FILE_TXT);\n')
        assert StaticCheckCode.BLOCKED_CAPABILITY in _codes(source)


class TestA5ReservedInputTypeIsChecked:
    """A5 (tasks.md 1.5): a reserved kernel input's declared MQL5 TYPE is
    now checked, not just its NAME."""

    def test_wrong_type_reserved_input_fires(self) -> None:
        source = _GOOD_SOURCE.replace(
            _MAGIC_INPUT_LINE, 'input string InpMagicNumber    = "1";\n', 1
        )
        assert StaticCheckCode.INPUT_TYPE_MISMATCH in _codes(source)

    def test_good_fixture_reserved_input_types_all_pass(self) -> None:
        """good.mq5's own five reserved inputs are all correctly typed --
        no INPUT_TYPE_MISMATCH anywhere in the unmutated baseline."""
        assert StaticCheckCode.INPUT_TYPE_MISMATCH not in _codes(_GOOD_SOURCE)


class TestA6DefineWithNoReplacementIsCovered:
    """A6 (tasks.md 1.6): `#define NAME` with no replacement token at all
    used to be invisible to every `#define`-related check."""

    def test_bare_define_fires(self) -> None:
        source = _inject_after_last_include("#define BARE\n")
        assert StaticCheckCode.MACRO_UNSAFE_REPLACEMENT in _codes(source)

    def test_ordinary_define_still_passes(self) -> None:
        source = _inject_after_last_include("#define OK 14\n")
        assert StaticCheckCode.MACRO_UNSAFE_REPLACEMENT not in _codes(source)


class TestRefutedClaimsStayRefuted:
    """Every claim proposal.md's "Out of scope -- refuted claims" section
    recorded as NOT a defect, pinned here so a later round does not spend
    effort re-litigating (or worse, "fixing") a non-defect."""

    def test_position_select_with_a_symbol_argument_fires(self) -> None:
        """`PositionSelectBySymbol`/`PositionSelectByMagic` do not exist
        in MQL5 -- the REAL symbol-scoped selector, `PositionSelect
        (symbol)`, is already covered by `_POSITION_BYPASS_NAMES`."""
        source = _inject_after_gate('   PositionSelect("GBPUSD");\n')
        assert StaticCheckCode.POSITION_BYPASS in _codes(source)

    def test_param_unreferenced_macro_alias_does_not_false_positive(self) -> None:
        """`PARAM_UNREFERENCED` does not false-positive on a macro alias:
        the `#define` line itself counts as a textual reference (the
        parameter name appears at least twice -- its own `input`
        declaration, plus the `#define` line -- so `_check_param_
        unreferenced`'s `occurrences <= 1` short-circuit never fires)."""
        source = _inject_after_last_include("#define P FastPeriod\n")
        assert StaticCheckCode.PARAM_UNREFERENCED not in _codes(source)

    def test_define_alias_search_fullmatch_asymmetry_is_behaviourally_inert(self) -> None:
        """The `.search()`/`.fullmatch()` asymmetry in `_check_define_
        alias` is behaviourally inert: aliases are `\\w+` identifiers, so
        `\\bX\\b` search and fullmatch coincide. `BuyNow` CONTAINS `Buy`
        as a substring but is a different whole identifier -- `\\bBuy\\b`
        finds no word boundary between `Buy` and `Now`, so neither a
        `.search()` nor an equivalent `.fullmatch()`-based check would
        ever flag it. The exact identifier `Buy`, by contrast, must still
        fire (control)."""
        no_alias_source = _inject_after_last_include("#define ALIAS BuyNow\n")
        assert StaticCheckCode.TRADE_BYPASS not in _codes(no_alias_source)

        real_alias_source = _inject_after_last_include("#define ALIAS Buy\n")
        assert StaticCheckCode.TRADE_BYPASS in _codes(real_alias_source)

    def test_position_select_by_ticket_in_generated_code_still_fires(self) -> None:
        """`PositionSelectByTicket` being in the deny-list while the
        kernel uses it is not a defect: the static validator never scans
        kernel source at all (module docstring). Generated code calling
        the SAME name is not exempt -- it still fires."""
        source = _inject_after_gate("   PositionSelectByTicket(0);\n")
        assert StaticCheckCode.POSITION_BYPASS in _codes(source)


class TestJD2RegressionRound4:
    """Round 4 (design-round4.md, Judgment Day round 2): `_call_is_in_
    statement_position` has now failed in THREE consecutive rounds --
    every shape below is a probe-confirmed EVASION or FALSE POSITIVE the
    user verified directly against `main`/this branch before round 4."""

    def test_ordinary_label_evades_before_the_fix(self) -> None:
        """JD2-1 (REGRESSION vs `main`): an ordinary `goto` label is a
        statement boundary exactly like `case`/`default`; before this
        round its `:` survived into the tail and read as a ternary,
        misclassifying the discarded call as consumed."""
        source = _GOOD_SOURCE.replace(
            _COPYBUFFER_CHECKED_BLOCK,
            "lbl:\n   CopyBuffer(g_ma_handle, 0, 0, 3, ma_buffer);\n",
            1,
        )
        assert StaticCheckCode.COPYBUFFER_UNCHECKED in _codes(source)

    def test_newbar_gate_comma_after_call_evades_before_the_fix(self) -> None:
        """JD2-2 (EVASION): `if(Context_IsNewBar(g_ctx), false) return;`
        -- a comma operator INSIDE `if`'s own parens discards the gate's
        result AFTER the call, invisible to a purely backward-looking
        comma check."""
        source = _GOOD_SOURCE.replace(
            _GATE_BLOCK, "   if(Context_IsNewBar(g_ctx), false) return;\n", 1
        )
        assert StaticCheckCode.NEWBAR_GATE_MISSING in _codes(source)

    def test_copybuffer_comma_after_call_evades_before_the_fix(self) -> None:
        """JD2-2 (EVASION), the `COPYBUFFER_UNCHECKED` counterpart of the
        probe immediately above."""
        source = _GOOD_SOURCE.replace(
            _COPYBUFFER_CHECKED_BLOCK,
            "   if(CopyBuffer(g_ma_handle, 0, 0, 3, ma_buffer), false) return;\n",
            1,
        )
        assert StaticCheckCode.COPYBUFFER_UNCHECKED in _codes(source)

    def test_bracketed_array_index_left_operand_false_positive(self) -> None:
        """JD2-3 (FALSE POSITIVE): `ma_buffer[0] - CopyBuffer(...)` --
        the left operand ends in a balanced `]` group, which `_strip_
        trailing_simple_operand()` did not know how to consume."""
        source = _GOOD_SOURCE.replace(
            _COPYBUFFER_CHECKED_BLOCK,
            "   int zz = ma_buffer[0] - CopyBuffer(g_ma_handle, 0, 0, 3, ma_buffer);\n",
            1,
        )
        assert StaticCheckCode.COPYBUFFER_UNCHECKED not in _codes(source)

    def test_call_left_operand_false_positive(self) -> None:
        """JD2-3 (FALSE POSITIVE): `MathMax(1,2) + CopyBuffer(...)` -- the
        left operand ends in a balanced `)` group (a call, however
        complex internally)."""
        source = _GOOD_SOURCE.replace(
            _COPYBUFFER_CHECKED_BLOCK,
            "   int zz = MathMax(1,2) + CopyBuffer(g_ma_handle, 0, 0, 3, ma_buffer);\n",
            1,
        )
        assert StaticCheckCode.COPYBUFFER_UNCHECKED not in _codes(source)

    def test_grouping_paren_left_operand_false_positive(self) -> None:
        """JD2-3 (FALSE POSITIVE): `(1+2) - CopyBuffer(...)` -- a bare
        grouping paren, not a call, must be consumed as one operand too."""
        source = _GOOD_SOURCE.replace(
            _COPYBUFFER_CHECKED_BLOCK,
            "   int zz = (1+2) - CopyBuffer(g_ma_handle, 0, 0, 3, ma_buffer);\n",
            1,
        )
        assert StaticCheckCode.COPYBUFFER_UNCHECKED not in _codes(source)

    def test_member_access_left_operand_false_positive(self) -> None:
        """JD2-3 (FALSE POSITIVE): `g_ctx.magic + CopyBuffer(...)` -- the
        left operand is a `.`-qualified member-access chain."""
        source = _GOOD_SOURCE.replace(
            _COPYBUFFER_CHECKED_BLOCK,
            "   int zz = g_ctx.magic + CopyBuffer(g_ma_handle, 0, 0, 3, ma_buffer);\n",
            1,
        )
        assert StaticCheckCode.COPYBUFFER_UNCHECKED not in _codes(source)

    def test_named_call_left_operand_false_positive(self) -> None:
        """JD2-3 (FALSE POSITIVE): `ArraySize(ma_buffer) + CopyBuffer(...)`
        -- the fifth reproduced false positive, another balanced `)`
        group left operand."""
        source = _GOOD_SOURCE.replace(
            _COPYBUFFER_CHECKED_BLOCK,
            "   int zz = ArraySize(ma_buffer) + CopyBuffer(g_ma_handle, 0, 0, 3, ma_buffer);\n",
            1,
        )
        assert StaticCheckCode.COPYBUFFER_UNCHECKED not in _codes(source)
