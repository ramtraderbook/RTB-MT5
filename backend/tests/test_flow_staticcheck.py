"""Tests for `rtb.flow.staticcheck` -- the static validator, validation
B (change `rtb-flow-generation-front`, Slice 2, tasks 3.1-3.5).

Covers design-slice2.md § "Testing Strategy / Definition of Green",
`test_flow_staticcheck.py` row: the good fixture passes with zero
fail-severity findings; each bad fixture under
`backend/tests/fixtures/mql5/` fires exactly its documented
`StaticCheckCode`(s); `staticcheck.py`'s own source is scan-clean
against `test_permissions.py`'s forbidden call/attribute shapes (a
LOCAL, fast-fail duplicate of that scan -- deliberately not importing
`test_permissions.py`, so this test file stays fully self-contained);
and the fragment-assembled deny patterns genuinely match the bad
fixtures (proving the assembly is non-vacuous, not merely absent).
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

import rtb.flow.staticcheck as staticcheck_module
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
_STATICCHECK_MODULE = (
    Path(__file__).resolve().parents[2] / "backend" / "src" / "rtb" / "flow" / "staticcheck.py"
)


def _read_fixture(name: str) -> str:
    return (_FIXTURES_DIR / name).read_text(encoding="utf-8")


def _base_design(*, parameters: tuple[ParameterDefinition, ...]) -> StrategyDesign:
    return StrategyDesign(
        schema_version=1,
        strategy_id="flow-slice2-fixture",
        market=MarketSpec(symbol="EURUSD", timeframe="M15"),
        behavior="Moving-average crossover fixture used only by static-check tests.",
        signals=SignalSpec(
            entry_description="Fast MA crosses above/below the prior bar's value.",
            exit_description="Kernel-managed; no explicit exit signal in this fixture.",
        ),
        risk=PositionSizing(mode=PositionSizingMode.FIXED_LOT, fixed_lot=0.10),
        execution=ExecutionSettings(evaluate_on=EvaluationTiming.CLOSED_BAR, max_positions=1),
        required_capabilities=(),
        parameters=parameters,
        assumptions=(),
        acceptance_examples=(
            AcceptanceExample(
                example_id="ex-1", given="a fast MA crossover", expect="a market order"
            ),
        ),
    )


_FAST_PERIOD = ParameterDefinition(
    name="FastPeriod",
    type=ParameterType.INT,
    default=10,
    minimum=2,
    maximum=50,
    step=1,
    optimizable=True,
)

_SLOW_PERIOD = ParameterDefinition(
    name="SlowPeriod",
    type=ParameterType.DOUBLE,
    default=20.0,
    minimum=5.0,
    maximum=100.0,
    step=1.0,
    optimizable=True,
)

_ONE_PARAM_DESIGN = _base_design(parameters=(_FAST_PERIOD,))
_TWO_PARAM_DESIGN = _base_design(parameters=(_FAST_PERIOD, _SLOW_PERIOD))


@pytest.mark.parametrize("name", [
    "Trade_PlaceOwnLimit", "Trade_ServiceOwnLimits", "Trade_FinalizeOwnLimits",
    "InpRTBRequireLimitCompletion",
])
def test_limit_lifecycle_is_refused_until_completion_is_bound(name: str) -> None:
    report = run_static_checks(f"void OnTick() {{ {name}(ctx); }}", _ONE_PARAM_DESIGN)
    assert any(
        finding.code == StaticCheckCode.TRADE_BYPASS
        and "LIMIT completion" in finding.message
        for finding in report.findings
    )


def test_limit_names_in_comments_and_strings_do_not_refuse() -> None:
    source = '// Trade_PlaceOwnLimit(ctx)\nstring note = "Trade_FinalizeOwnLimits";'
    report = run_static_checks(source, _ONE_PARAM_DESIGN)
    assert not any("LIMIT completion" in finding.message for finding in report.findings)


def _design_with_expected_exit(*, parameters: tuple[ParameterDefinition, ...]) -> StrategyDesign:
    """Change `rtb-flow-exit-verification`: identical shape to
    `_base_design` above, except its one acceptance example declares
    `expected_exit`, the shape `_check_exit_expectation_unreferenced`
    gates on."""
    return StrategyDesign(
        schema_version=1,
        strategy_id="flow-slice2-fixture-exit",
        market=MarketSpec(symbol="EURUSD", timeframe="M15"),
        behavior="Moving-average crossover fixture used only by static-check tests.",
        signals=SignalSpec(
            entry_description="Fast MA crosses above/below the prior bar's value.",
            exit_description="Kernel-managed; no explicit exit signal in this fixture.",
        ),
        risk=PositionSizing(mode=PositionSizingMode.FIXED_LOT, fixed_lot=0.10),
        execution=ExecutionSettings(evaluate_on=EvaluationTiming.CLOSED_BAR, max_positions=1),
        required_capabilities=(),
        parameters=parameters,
        assumptions=(),
        acceptance_examples=(
            AcceptanceExample(
                example_id="ex-exit",
                given="a closing bar occurs",
                expect="the position is closed",
                conditions={"rsi": 27.0},
                expected_exit=True,
            ),
        ),
    )


_ONE_PARAM_DESIGN_WITH_EXPECTED_EXIT = _design_with_expected_exit(parameters=(_FAST_PERIOD,))


class TestGoodFixturePasses:
    def test_good_fixture_has_no_fail_severity_finding(self) -> None:
        report = run_static_checks(_read_fixture("good.mq5"), _ONE_PARAM_DESIGN)

        assert report.passed is True
        assert not [finding for finding in report.findings if finding.severity == "fail"]


class TestBadFixturesFireExactCodes:
    def test_kernel_include_missing(self) -> None:
        report = run_static_checks(
            _read_fixture("bad_kernel_include_missing.mq5"), _ONE_PARAM_DESIGN
        )

        codes = {finding.code for finding in report.findings}
        assert codes == {StaticCheckCode.KERNEL_INCLUDE_MISSING}

    def test_input_contract_grouped_row(self) -> None:
        report = run_static_checks(_read_fixture("bad_input_contract.mq5"), _TWO_PARAM_DESIGN)

        codes = {finding.code for finding in report.findings}
        assert codes == {
            StaticCheckCode.RESERVED_INPUT_MISSING,
            StaticCheckCode.INPUT_MISSING,
            StaticCheckCode.INPUT_TYPE_MISMATCH,
        }

    def test_input_extra(self) -> None:
        report = run_static_checks(_read_fixture("bad_input_extra.mq5"), _ONE_PARAM_DESIGN)

        codes = {finding.code for finding in report.findings}
        assert codes == {StaticCheckCode.INPUT_EXTRA}

    def test_trade_bypass(self) -> None:
        """EXTRA_INCLUDE fires alongside TRADE_BYPASS because this
        fixture reaches its trade object the way real bypassing code
        does -- by pulling in the terminal's own `<Trade\\Trade.mqh>`.
        That directive is now a finding in its own right (generated code
        is one single statically-analysed translation unit), so both
        codes are expected here."""
        report = run_static_checks(_read_fixture("bad_trade_bypass.mq5"), _ONE_PARAM_DESIGN)

        codes = {finding.code for finding in report.findings}
        assert codes == {StaticCheckCode.TRADE_BYPASS, StaticCheckCode.EXTRA_INCLUDE}

    def test_position_bypass(self) -> None:
        report = run_static_checks(_read_fixture("bad_position_bypass.mq5"), _ONE_PARAM_DESIGN)

        codes = {finding.code for finding in report.findings}
        assert codes == {StaticCheckCode.POSITION_BYPASS}

    def test_newbar_gate_missing(self) -> None:
        report = run_static_checks(_read_fixture("bad_newbar_gate.mq5"), _ONE_PARAM_DESIGN)

        codes = {finding.code for finding in report.findings}
        assert codes == {StaticCheckCode.NEWBAR_GATE_MISSING}

    def test_handle_leak(self) -> None:
        report = run_static_checks(_read_fixture("bad_handle_leak.mq5"), _ONE_PARAM_DESIGN)

        codes = {finding.code for finding in report.findings}
        assert codes == {StaticCheckCode.HANDLE_NOT_RELEASED}

    def test_handle_release_unmatched_alone(self) -> None:
        """task 6 remediation: `release_count > 0` guards
        HANDLE_RELEASE_UNMATCHED so it never double-fires alongside
        HANDLE_NOT_RELEASED -- this fixture releases SOME (1 of 2)
        handles, so only the mismatch warning fires."""
        report = run_static_checks(
            _read_fixture("bad_handle_release_mismatch.mq5"), _ONE_PARAM_DESIGN
        )

        codes = {finding.code for finding in report.findings}
        assert codes == {StaticCheckCode.HANDLE_RELEASE_UNMATCHED}
        assert report.passed is True  # WARN-only, no FAIL finding

    def test_series_access_only_does_not_raise_handle_not_released(self) -> None:
        """task 5 remediation: an EA using only iClose(...) (a series-
        access native, never a handle-returning constructor) must not
        raise HANDLE_NOT_RELEASED."""
        report = run_static_checks(_read_fixture("good_series_access_only.mq5"), _ONE_PARAM_DESIGN)

        codes = {finding.code for finding in report.findings}
        assert StaticCheckCode.HANDLE_NOT_RELEASED not in codes
        assert report.passed is True

    def test_pending_order_bypass(self) -> None:
        """task 2 remediation: CTrade's pending-order methods
        (BuyLimit/SellStop/...) are in the fragment-assembled deny set
        too, not just the market Buy()/Sell() methods."""
        report = run_static_checks(_read_fixture("bad_pending_order_bypass.mq5"), _ONE_PARAM_DESIGN)

        codes = {finding.code for finding in report.findings}
        assert codes == {StaticCheckCode.TRADE_BYPASS, StaticCheckCode.EXTRA_INCLUDE}

    def test_define_alias_bypass(self) -> None:
        """task 3 remediation: a `#define` macro aliasing a real
        trade-mutation native must be caught at the directive itself,
        even though the alias's OWN name never spells a forbidden call
        shape anywhere it is used."""
        report = run_static_checks(_read_fixture("bad_define_alias_bypass.mq5"), _ONE_PARAM_DESIGN)

        codes = {finding.code for finding in report.findings}
        assert codes == {StaticCheckCode.TRADE_BYPASS}

    def test_blocked_capability_sendmail(self) -> None:
        """task 4 remediation: SendMail() is an exfiltration-shaped,
        sensitive-tier capability."""
        report = run_static_checks(
            _read_fixture("bad_blocked_capability_sendmail.mq5"), _ONE_PARAM_DESIGN
        )

        codes = {finding.code for finding in report.findings}
        assert codes == {StaticCheckCode.BLOCKED_CAPABILITY}

    def test_kernel_include_commented_out_still_missing(self) -> None:
        """task 7 remediation: a commented-out `#include` is inert code
        and must not satisfy the kernel-include contract."""
        report = run_static_checks(
            _read_fixture("bad_kernel_include_commented_out.mq5"), _ONE_PARAM_DESIGN
        )

        codes = {finding.code for finding in report.findings}
        assert codes == {StaticCheckCode.KERNEL_INCLUDE_MISSING}

    def test_commented_import_is_inert(self) -> None:
        """task 7 remediation: a commented-out `#import` is inert code
        and must not raise BLOCKED_CAPABILITY."""
        report = run_static_checks(
            _read_fixture("good_commented_import_is_inert.mq5"), _ONE_PARAM_DESIGN
        )

        codes = {finding.code for finding in report.findings}
        assert StaticCheckCode.BLOCKED_CAPABILITY not in codes
        assert report.passed is True

    def test_newbar_gate_fake_token_is_not_a_call(self) -> None:
        """task 7 remediation: NEWBAR_GATE_MISSING is a call-shape
        regex, not a bare substring check -- a source that merely
        SPELLS "Context_IsNewBar" inside an unrelated identifier, never
        actually calling the gate, must still fire."""
        report = run_static_checks(
            _read_fixture("bad_newbar_gate_fake_token.mq5"), _ONE_PARAM_DESIGN
        )

        codes = {finding.code for finding in report.findings}
        assert codes == {StaticCheckCode.NEWBAR_GATE_MISSING}

    def test_copybuffer_and_secret(self) -> None:
        report = run_static_checks(_read_fixture("bad_copybuffer_secret.mq5"), _ONE_PARAM_DESIGN)

        codes = {finding.code for finding in report.findings}
        assert codes == {
            StaticCheckCode.COPYBUFFER_UNCHECKED,
            StaticCheckCode.SECRET_LITERAL,
        }

    def test_blocked_capability_and_param_unreferenced(self) -> None:
        report = run_static_checks(_read_fixture("bad_blocked_param.mq5"), _ONE_PARAM_DESIGN)

        codes = {finding.code for finding in report.findings}
        assert codes == {
            StaticCheckCode.BLOCKED_CAPABILITY,
            StaticCheckCode.PARAM_UNREFERENCED,
        }

    def test_function_macro_define_bypass(self) -> None:
        """CRITICAL remediation (round 2): a function-like `#define
        NAME(...)` macro is banned outright -- a regex cannot safely
        expand macros, so this obfuscation class (a generic
        `EXEC(obj,fn) obj.fn(...)` wrapper hiding any call, including a
        trade-mutation one, behind an opaque macro-wrapped call site)
        is closed by banning the vector, not by attempting expansion."""
        report = run_static_checks(
            _read_fixture("bad_function_macro_bypass.mq5"), _ONE_PARAM_DESIGN
        )

        codes = {finding.code for finding in report.findings}
        assert codes == {StaticCheckCode.MACRO_FUNCTION_DEFINE}
        assert report.passed is False

    def test_new_handle_returning_indicator_iMFI_without_release_fires(self) -> None:
        """WARNING remediation (round 2): `_INDICATOR_HANDLE_FUNCTIONS`
        now includes iMFI (previously missing from the allowlist) --
        an iMFI() call with no matching IndicatorRelease() must still
        fire HANDLE_NOT_RELEASED, proving the addition is wired into
        the handle-creation pattern, not merely present in the tuple."""
        source = (
            "int OnInit() { int h = iMFI(_Symbol, PERIOD_M15, 14, VOLUME_TICK); "
            "return INIT_SUCCEEDED; }"
        )

        report = run_static_checks(source, _ONE_PARAM_DESIGN)

        codes = {finding.code for finding in report.findings}
        assert StaticCheckCode.HANDLE_NOT_RELEASED in codes


def test_attestation_result_statement_position_is_rejected() -> None:
    source = _read_fixture("good.mq5").replace(
        "SStrategyContext g_ctx;",
        "SStrategyContext g_ctx;\nRTBAttestationEnd();",
    )

    report = run_static_checks(source, _ONE_PARAM_DESIGN)

    assert StaticCheckCode.ATTESTATION_RESULT_UNCHECKED in {
        finding.code for finding in report.findings
    }


class TestTokenizerHandlesEscapesAndCommentLikeStrings:
    """task 1 remediation: the single-pass tokenizer must not be
    fooled by an escaped quote inside a string, or by string CONTENT
    that merely looks like a block comment delimiter.

    Both fixtures also carry the terminal's own `<Trade\\Trade.mqh>`,
    which now raises EXTRA_INCLUDE in its own right -- the assertions
    below still pin TRADE_BYPASS, which is what these cases exist to
    prove survives the tokenizer."""

    def test_trade_bypass_survives_escaped_quote_string(self) -> None:
        report = run_static_checks(
            _read_fixture("bad_trade_bypass_string_escape.mq5"), _ONE_PARAM_DESIGN
        )

        codes = {finding.code for finding in report.findings}
        assert codes == {StaticCheckCode.TRADE_BYPASS, StaticCheckCode.EXTRA_INCLUDE}

    def test_trade_bypass_survives_comment_like_string_literal(self) -> None:
        report = run_static_checks(
            _read_fixture("bad_trade_bypass_comment_like_string.mq5"), _ONE_PARAM_DESIGN
        )

        codes = {finding.code for finding in report.findings}
        assert codes == {StaticCheckCode.TRADE_BYPASS, StaticCheckCode.EXTRA_INCLUDE}


class TestFindingOrderIsDeterministic:
    def test_repeated_calls_produce_identical_finding_order(self) -> None:
        source = _read_fixture("bad_handle_leak.mq5")

        first = run_static_checks(source, _ONE_PARAM_DESIGN)
        second = run_static_checks(source, _ONE_PARAM_DESIGN)

        assert first.findings == second.findings
        lines = [finding.line for finding in first.findings]
        assert lines == sorted(lines)


class TestSelfScanRegression:
    """Local, fast-fail duplicate of `test_permissions.py`'s forbidden
    call/attribute shapes (task 3.3) -- deliberately re-declared here,
    not imported, so this test stays fully independent of that module's
    internals and fails loudly the moment a future edit to
    `staticcheck.py` reintroduces a literal forbidden token."""

    _FORBIDDEN_PATTERNS = [
        re.compile(r"\border_send\s*\("),
        re.compile(r"\border_check\s*\("),
        re.compile(r"\border_calc_\w*\s*\("),
        re.compile(r"\bBuy\s*\("),
        re.compile(r"\bSell\s*\("),
        re.compile(r"\bpositions_modify\s*\("),
        re.compile(r"\.order_send\b"),
        re.compile(r"\.order_check\b"),
        re.compile(r"\.order_calc_\w*\b"),
        re.compile(r"\.Buy\b"),
        re.compile(r"\.Sell\b"),
        re.compile(r"\.positions_modify\b"),
    ]

    def test_staticcheck_source_contains_no_forbidden_literal(self) -> None:
        text = _STATICCHECK_MODULE.read_text(encoding="utf-8")

        offending = [
            pattern.pattern for pattern in self._FORBIDDEN_PATTERNS if pattern.search(text)
        ]
        assert not offending, f"staticcheck.py contains forbidden literal shape(s): {offending}"


class TestAssembledPatternsAreNonVacuous:
    """Task 3.4: proves the fragment-assembled deny patterns actually
    match the bad trade/handle fixtures -- the self-scan test above
    only proves ABSENCE of the literal in this module's own source; this
    proves the runtime-assembled pattern is not simply vacuous (e.g.
    accidentally matching nothing at all)."""

    def test_trade_bypass_fixture_is_genuinely_matched(self) -> None:
        report = run_static_checks(_read_fixture("bad_trade_bypass.mq5"), _ONE_PARAM_DESIGN)

        trade_findings = [
            finding for finding in report.findings if finding.code == StaticCheckCode.TRADE_BYPASS
        ]
        assert trade_findings, "fragment-assembled TRADE_BYPASS pattern matched nothing"
        assert len(trade_findings) >= 2  # CTrade construction + at least one Buy/Sell call site

    def test_handle_leak_fixture_is_genuinely_matched(self) -> None:
        report = run_static_checks(_read_fixture("bad_handle_leak.mq5"), _ONE_PARAM_DESIGN)

        codes = {finding.code for finding in report.findings}
        assert StaticCheckCode.HANDLE_NOT_RELEASED in codes

    def test_handle_release_mismatch_fixture_is_genuinely_matched(self) -> None:
        """HANDLE_RELEASE_UNMATCHED's own non-vacuous proof (task 6
        remediation) -- released SOME but not all handles."""
        report = run_static_checks(
            _read_fixture("bad_handle_release_mismatch.mq5"), _ONE_PARAM_DESIGN
        )

        codes = {finding.code for finding in report.findings}
        assert StaticCheckCode.HANDLE_RELEASE_UNMATCHED in codes
        assert StaticCheckCode.HANDLE_NOT_RELEASED not in codes


class TestSingleTranslationUnitContract:
    """Judgment-Day round 1, CRITICAL group: `run_static_checks()`
    analyses exactly ONE `.mq5` text, so anything it `#include`s beyond
    the five audited kernel headers is code that reaches the compiler
    without passing a single check here.

    Before this contract existed the check merely asserted the five
    kernel BASENAMES appeared somewhere, which left two proven holes: an
    attacker-authored helper header could be pulled in freely, and a
    same-named file at any other path satisfied the kernel requirement
    while MQL5's quoted-include resolution bound the EA to it instead of
    to the hash-pinned copy."""

    def test_extra_quoted_include_fails(self) -> None:
        source = _read_fixture("good.mq5").replace(
            '#include "../Include/RTB/SignalLogger.mqh"',
            '#include "../Include/RTB/SignalLogger.mqh"\n#include "helper.mqh"',
        )

        report = run_static_checks(source, _ONE_PARAM_DESIGN)

        codes = {finding.code for finding in report.findings}
        assert StaticCheckCode.EXTRA_INCLUDE in codes
        assert report.passed is False

    def test_angle_bracket_include_fails(self) -> None:
        source = _read_fixture("good.mq5").replace(
            '#include "../Include/RTB/StrategyContext.mqh"',
            '#include <Arrays\\ArrayObj.mqh>\n#include "../Include/RTB/StrategyContext.mqh"',
        )

        report = run_static_checks(source, _ONE_PARAM_DESIGN)

        codes = {finding.code for finding in report.findings}
        assert StaticCheckCode.EXTRA_INCLUDE in codes
        assert report.passed is False

    def test_kernel_include_by_basename_alone_does_not_satisfy_the_contract(self) -> None:
        """The shadowing vector: five includes naming the right FILES at
        the wrong PATH. Every kernel requirement must still report
        missing, and each shadow path must itself be rejected."""
        source = _read_fixture("good.mq5")
        for filename in (
            "StrategyContext.mqh",
            "PositionOwnership.mqh",
            "RiskSizing.mqh",
            "TradeManagement.mqh",
            "SignalLogger.mqh",
        ):
            source = source.replace(
                f'#include "../Include/RTB/{filename}"', f'#include "{filename}"'
            )

        report = run_static_checks(source, _ONE_PARAM_DESIGN)

        missing = [
            finding
            for finding in report.findings
            if finding.code is StaticCheckCode.KERNEL_INCLUDE_MISSING
        ]
        extra = [
            finding for finding in report.findings if finding.code is StaticCheckCode.EXTRA_INCLUDE
        ]
        assert len(missing) == 5
        assert len(extra) == 5
        assert report.passed is False

    def test_good_fixture_still_passes_the_tightened_include_contract(self) -> None:
        report = run_static_checks(_read_fixture("good.mq5"), _ONE_PARAM_DESIGN)

        codes = {finding.code for finding in report.findings}
        assert StaticCheckCode.EXTRA_INCLUDE not in codes
        assert StaticCheckCode.KERNEL_INCLUDE_MISSING not in codes
        assert report.passed is True


class TestPreprocessorObfuscationVectors:
    """Judgment-Day round 1, HIGH group: proven ways to hide a forbidden
    call from a line-oriented text scanner."""

    def test_define_split_across_lines_by_continuation_fails(self) -> None:
        """`#define NAME \\` + newline + the real native. The directive
        regex reads one PHYSICAL line, so the replacement it captured was
        the lone backslash and the alias check saw nothing forbidden --
        while the preprocessor spliced the two lines into a working
        alias."""
        native = "Order" + "Send"
        source = _read_fixture("good.mq5").replace(
            "SStrategyContext g_ctx;",
            f"#define SAFE_SEND \\\n   {native}\n\nSStrategyContext g_ctx;",
        )

        report = run_static_checks(source, _ONE_PARAM_DESIGN)

        codes = {finding.code for finding in report.findings}
        assert StaticCheckCode.LINE_CONTINUATION in codes
        assert report.passed is False

    def test_identifier_split_across_lines_by_continuation_fails(self) -> None:
        """The same splice used mid-identifier: one token after
        preprocessing, two unrelated fragments to every pattern here."""
        source = _read_fixture("good.mq5").replace(
            "   const double lot = InpFixedLot;",
            "   const double lot = InpFixedLot;\n   Ord\\\ner" + "Send(1);",
        )

        report = run_static_checks(source, _ONE_PARAM_DESIGN)

        codes = {finding.code for finding in report.findings}
        assert StaticCheckCode.LINE_CONTINUATION in codes
        assert report.passed is False

    def test_define_aliasing_an_open_parenthesis_fails(self) -> None:
        """`#define LP (` carries no forbidden NAME, so the alias check
        cleared it; the call-shape patterns require the parenthesis to
        follow the native directly, so they never fired either. The
        preprocessor pastes it back into a real call site."""
        source = _read_fixture("good.mq5").replace(
            "SStrategyContext g_ctx;", "#define LP (\n\nSStrategyContext g_ctx;"
        )

        report = run_static_checks(source, _ONE_PARAM_DESIGN)

        codes = {finding.code for finding in report.findings}
        assert StaticCheckCode.MACRO_UNSAFE_REPLACEMENT in codes
        assert report.passed is False

    def test_define_aliasing_a_position_query_fails(self) -> None:
        """Parity gap: the alias check compared replacements against the
        trade and blocked-capability name sets but never against the
        position-query set, so a position bypass could be renamed past
        both the alias check and the call-shape check."""
        source = _read_fixture("good.mq5").replace(
            "SStrategyContext g_ctx;",
            "#define OPEN_COUNT PositionsTotal\n\nSStrategyContext g_ctx;",
        )

        report = run_static_checks(source, _ONE_PARAM_DESIGN)

        codes = {finding.code for finding in report.findings}
        assert StaticCheckCode.POSITION_BYPASS in codes
        assert report.passed is False

    def test_plain_constant_defines_remain_permitted(self) -> None:
        """The replacement-shape rule must not ban ordinary constants --
        a numeric, a string and a bare identifier all stay legal."""
        source = _read_fixture("good.mq5").replace(
            "SStrategyContext g_ctx;",
            '#define MAX_SLIPPAGE 3\n#define EPSILON 0.0001\n#define TAG "rtb"\n'
            "#define CSV_SEP ','\n#define ALIAS_PERIOD FastPeriod\n\nSStrategyContext g_ctx;",
        )

        report = run_static_checks(source, _ONE_PARAM_DESIGN)

        codes = {finding.code for finding in report.findings}
        assert StaticCheckCode.MACRO_UNSAFE_REPLACEMENT not in codes
        assert report.passed is True


class TestDirectiveSpellingVariants:
    """Judgment-Day round 2: the first hardening pass matched directives
    as `#include\\s+"..."`, which accepts exactly ONE of the spellings the
    preprocessor does. Both variants below compile identically and were
    invisible to every directive check, silently reopening the
    single-translation-unit hole the round-1 fix had just closed."""

    def test_whitespace_between_hash_and_directive_name_is_still_seen(self) -> None:
        source = _read_fixture("good.mq5").replace(
            '#include "../Include/RTB/SignalLogger.mqh"',
            '#include "../Include/RTB/SignalLogger.mqh"\n#  include "evil.mqh"',
        )

        report = run_static_checks(source, _ONE_PARAM_DESIGN)

        codes = {finding.code for finding in report.findings}
        assert StaticCheckCode.EXTRA_INCLUDE in codes
        assert report.passed is False

    def test_no_whitespace_before_delimiter_is_still_seen(self) -> None:
        source = _read_fixture("good.mq5").replace(
            '#include "../Include/RTB/SignalLogger.mqh"',
            '#include "../Include/RTB/SignalLogger.mqh"\n#include"evil.mqh"',
        )

        report = run_static_checks(source, _ONE_PARAM_DESIGN)

        codes = {finding.code for finding in report.findings}
        assert StaticCheckCode.EXTRA_INCLUDE in codes
        assert report.passed is False

    def test_spaced_define_is_still_seen(self) -> None:
        source = _read_fixture("good.mq5").replace(
            "SStrategyContext g_ctx;",
            "#  define OPEN_COUNT PositionsTotal\n\nSStrategyContext g_ctx;",
        )

        report = run_static_checks(source, _ONE_PARAM_DESIGN)

        codes = {finding.code for finding in report.findings}
        assert StaticCheckCode.POSITION_BYPASS in codes

    def test_spaced_import_is_still_seen(self) -> None:
        source = _read_fixture("good.mq5").replace(
            "SStrategyContext g_ctx;", '#  import "kernel32.dll"\n\nSStrategyContext g_ctx;'
        )

        report = run_static_checks(source, _ONE_PARAM_DESIGN)

        codes = {finding.code for finding in report.findings}
        assert StaticCheckCode.BLOCKED_CAPABILITY in codes


class TestCrlfSourcesAreCheckedIdenticallyToLf:
    """Judgment-Day round 2, the dual-confirmed finding: the round-1
    line-continuation ban matched `\\` followed by LF only, so on CRLF
    -- the DEFAULT line ending on the platform that produces these files
    -- the splice went undetected. `run_generation_loop()` hands the
    generator's in-memory string straight to `run_static_checks()`, with
    no file round-trip to normalize it."""

    def _crlf(self, source: str) -> str:
        return source.replace("\n", "\r\n")

    def test_line_continuation_is_detected_with_crlf_endings(self) -> None:
        native = "Order" + "Send"
        source = _read_fixture("good.mq5").replace(
            "SStrategyContext g_ctx;",
            f"#define SAFE_SEND \\\n   {native}\n\nSStrategyContext g_ctx;",
        )

        report = run_static_checks(self._crlf(source), _ONE_PARAM_DESIGN)

        codes = {finding.code for finding in report.findings}
        assert StaticCheckCode.LINE_CONTINUATION in codes
        assert report.passed is False

    def test_crlf_good_fixture_still_passes(self) -> None:
        report = run_static_checks(self._crlf(_read_fixture("good.mq5")), _ONE_PARAM_DESIGN)

        assert report.passed is True

    def test_crlf_and_lf_produce_identical_findings(self) -> None:
        """Carries a `#define` and a splice deliberately: those are the
        constructs whose patterns are line-anchored and therefore the
        ones a stray CR could actually shift. An extra `#include` alone
        would not discriminate, since its own pattern never depended on
        the line ending."""
        native = "Order" + "Send"
        source = (
            _read_fixture("good.mq5")
            .replace(
                "SStrategyContext g_ctx;",
                f"#define ALIAS_SEND \\\n   {native}\n#define WINDOW 14\n\nSStrategyContext g_ctx;",
            )
            .replace(
                '#include "../Include/RTB/SignalLogger.mqh"',
                '#include "../Include/RTB/SignalLogger.mqh"\n#include "evil.mqh"',
            )
        )

        lf_report = run_static_checks(source, _ONE_PARAM_DESIGN)
        crlf_report = run_static_checks(self._crlf(source), _ONE_PARAM_DESIGN)

        assert [(f.code, f.line) for f in lf_report.findings] == [
            (f.code, f.line) for f in crlf_report.findings
        ]
        crlf_codes = {finding.code for finding in crlf_report.findings}
        assert StaticCheckCode.LINE_CONTINUATION in crlf_codes
        assert StaticCheckCode.EXTRA_INCLUDE in crlf_codes


class TestConditionalCompilationIsBanned:
    """Round-3 finding: the text this validator reads and the text the
    compiler builds are the same file only while no `#if` appears.
    Wrapping the five kernel includes in `#if 0` left the include
    contract reporting a clean bill while the compiler saw none of
    them -- the strategy was not bound to the audited kernel at all."""

    def test_kernel_includes_inside_if_zero_do_not_satisfy_the_contract(self) -> None:
        source = (
            _read_fixture("good.mq5")
            .replace(
                '#include "../Include/RTB/StrategyContext.mqh"',
                '#if 0\n#include "../Include/RTB/StrategyContext.mqh"',
            )
            .replace(
                '#include "../Include/RTB/SignalLogger.mqh"',
                '#include "../Include/RTB/SignalLogger.mqh"\n#endif',
            )
        )

        report = run_static_checks(source, _ONE_PARAM_DESIGN)

        codes = {finding.code for finding in report.findings}
        assert StaticCheckCode.CONDITIONAL_COMPILATION in codes
        assert report.passed is False

    @pytest.mark.parametrize(
        "directive", ["#if 1", "#ifdef FOO", "#ifndef FOO", "#else", "#elif 1", "#endif"]
    )
    def test_every_conditional_directive_form_is_rejected(self, directive: str) -> None:
        source = _read_fixture("good.mq5").replace(
            "SStrategyContext g_ctx;", f"{directive}\n\nSStrategyContext g_ctx;"
        )

        report = run_static_checks(source, _ONE_PARAM_DESIGN)

        codes = {finding.code for finding in report.findings}
        assert StaticCheckCode.CONDITIONAL_COMPILATION in codes

    def test_spaced_conditional_directive_is_still_seen(self) -> None:
        source = _read_fixture("good.mq5").replace(
            "SStrategyContext g_ctx;", "#  if 0\n#  endif\n\nSStrategyContext g_ctx;"
        )

        report = run_static_checks(source, _ONE_PARAM_DESIGN)

        codes = {finding.code for finding in report.findings}
        assert StaticCheckCode.CONDITIONAL_COMPILATION in codes

    def test_good_fixture_carries_no_conditional_and_still_passes(self) -> None:
        report = run_static_checks(_read_fixture("good.mq5"), _ONE_PARAM_DESIGN)

        codes = {finding.code for finding in report.findings}
        assert StaticCheckCode.CONDITIONAL_COMPILATION not in codes
        assert report.passed is True

    @pytest.mark.parametrize(
        "directive",
        [
            '#property copyright "RTB"',
            '#property version   "1.00"',
            "#property strict",
            '#resource "\\\\Files\\\\data.bin"',
        ],
    )
    def test_ordinary_mql5_directives_are_not_flagged(self, directive: str) -> None:
        """`#property` is on essentially every real MQL5 expert, and
        `#resource` is ordinary too. Banning conditionals must not sweep
        up the rest of the preprocessor -- the good fixture alone cannot
        prove this, since it carries only `#include`."""
        source = _read_fixture("good.mq5").replace(
            "SStrategyContext g_ctx;", f"{directive}\n\nSStrategyContext g_ctx;"
        )

        report = run_static_checks(source, _ONE_PARAM_DESIGN)

        codes = {finding.code for finding in report.findings}
        assert StaticCheckCode.CONDITIONAL_COMPILATION not in codes


class TestParenthesizedConstantMacrosArePermitted:
    """Round-3 regression: `#define MAX_LOTS (10.0)` is the recommended
    C idiom -- the parentheses stop the replacement re-associating at
    its use site -- and the first version of the replacement-shape rule
    rejected it, punishing the careful spelling."""

    @pytest.mark.parametrize("replacement", ["(10.0)", "(3)", "(-2.5)", "(FastPeriod)", '("rtb")'])
    def test_balanced_parentheses_around_a_constant_are_clean(self, replacement: str) -> None:
        source = _read_fixture("good.mq5").replace(
            "SStrategyContext g_ctx;",
            f"#define MAX_LOTS {replacement}\n\nSStrategyContext g_ctx;",
        )

        report = run_static_checks(source, _ONE_PARAM_DESIGN)

        codes = {finding.code for finding in report.findings}
        assert StaticCheckCode.MACRO_UNSAFE_REPLACEMENT not in codes
        assert report.passed is True

    @pytest.mark.parametrize("replacement", ["(", ")", "(10.0", "10.0)", "(a)(b)", "(1+2)"])
    def test_unbalanced_or_compound_replacements_are_still_rejected(self, replacement: str) -> None:
        """The syntax-fragment vector the rule exists for: a stray
        parenthesis is exactly what reassembles a call site."""
        source = _read_fixture("good.mq5").replace(
            "SStrategyContext g_ctx;", f"#define LP {replacement}\n\nSStrategyContext g_ctx;"
        )

        report = run_static_checks(source, _ONE_PARAM_DESIGN)

        codes = {finding.code for finding in report.findings}
        assert StaticCheckCode.MACRO_UNSAFE_REPLACEMENT in codes


class TestDenyListCoversRemainingTradeMethods:
    """Judgment-Day round 1, MEDIUM group: three CTrade-family
    trade-mutation methods were absent from the assembled deny set."""

    def test_previously_missing_ctrade_methods_are_denied(self) -> None:
        names = (
            "Position" + "Close" + "By",
            "Buy" + "Stop" + "Limit",
            "Sell" + "Stop" + "Limit",
        )
        for name in names:
            source = _read_fixture("good.mq5").replace(
                "   const double lot = InpFixedLot;",
                f"   const double lot = InpFixedLot;\n   g_helper.{name}(1);",
            )

            report = run_static_checks(source, _ONE_PARAM_DESIGN)

            codes = {finding.code for finding in report.findings}
            assert StaticCheckCode.TRADE_BYPASS in codes, f"{name} was not denied"


class TestInvisibleWhitespaceNormalization:
    """Fix-contract G1.1: `\\f`/`\\v`/a leading BOM are legal C-family
    preprocessor whitespace before `#`, invisible to every `^[ \\t]*#`
    anchored pattern in this module. `run_static_checks()` now
    normalizes them to a plain space (one-for-one) before tokenizing and
    reports having done so."""

    def test_form_feed_before_a_define_directive_now_lets_it_fire(self) -> None:
        native = "Order" + "Send"
        source = _read_fixture("good.mq5").replace(
            "SStrategyContext g_ctx;",
            f"\f#define Fire {native}\n\nSStrategyContext g_ctx;",
        )

        report = run_static_checks(source, _ONE_PARAM_DESIGN)

        codes = {finding.code for finding in report.findings}
        assert StaticCheckCode.TRADE_BYPASS in codes
        assert StaticCheckCode.SUSPICIOUS_WHITESPACE in codes
        assert report.passed is False

    def test_vertical_tab_before_a_define_directive_now_lets_it_fire(self) -> None:
        native = "Order" + "Send"
        source = _read_fixture("good.mq5").replace(
            "SStrategyContext g_ctx;",
            f"\v#define Fire {native}\n\nSStrategyContext g_ctx;",
        )

        report = run_static_checks(source, _ONE_PARAM_DESIGN)

        codes = {finding.code for finding in report.findings}
        assert StaticCheckCode.TRADE_BYPASS in codes
        assert StaticCheckCode.SUSPICIOUS_WHITESPACE in codes
        assert report.passed is False

    def test_leading_bom_before_a_define_directive_now_lets_it_fire(self) -> None:
        """F2 (WARNING, judgment day round 2) rescoping note: this test
        used to prepend the BOM to the WHOLE FILE (before the header
        `//` comment, not before any directive at all) -- under the
        original whole-source normalization that still tripped
        SUSPICIOUS_WHITESPACE, since every invisible-whitespace
        character anywhere failed regardless of adjacency to a
        directive. Now that the check is scoped to directive position
        only (a BOM before a COMMENT hides nothing), the BOM is placed
        directly before the injected `#define`, mirroring the `\\f`/`\\v`
        siblings above -- this is what the test always meant to prove."""
        native = "Order" + "Send"
        source = _read_fixture("good.mq5").replace(
            "SStrategyContext g_ctx;",
            f"﻿#define Fire {native}\n\nSStrategyContext g_ctx;",
        )

        report = run_static_checks(source, _ONE_PARAM_DESIGN)

        codes = {finding.code for finding in report.findings}
        assert StaticCheckCode.TRADE_BYPASS in codes
        assert StaticCheckCode.SUSPICIOUS_WHITESPACE in codes
        assert report.passed is False

    def test_control_ascii_space_prefixed_define_is_unaffected(self) -> None:
        """Control: `"  #define Fire OrderSend"` (plain ASCII spaces)
        must keep firing TRADE_BYPASS exactly as before, and must NEVER
        raise SUSPICIOUS_WHITESPACE -- only invisible characters do."""
        native = "Order" + "Send"
        source = _read_fixture("good.mq5").replace(
            "SStrategyContext g_ctx;",
            f"  #define Fire {native}\n\nSStrategyContext g_ctx;",
        )

        report = run_static_checks(source, _ONE_PARAM_DESIGN)

        codes = {finding.code for finding in report.findings}
        assert StaticCheckCode.TRADE_BYPASS in codes
        assert StaticCheckCode.SUSPICIOUS_WHITESPACE not in codes

    def test_form_feed_hidden_conditional_no_longer_gives_a_clean_bill(self) -> None:
        """The also-affected vector: `\\f#if 0` / `\\f#endif` wrapping
        the five kernel includes today (pre-fix) satisfied the
        kernel-include contract while the compiler saw none of them --
        because `_CONDITIONAL_COMPILATION_PATTERN` never recognised the
        `\\f`-prefixed directive either."""
        source = (
            _read_fixture("good.mq5")
            .replace(
                '#include "../Include/RTB/StrategyContext.mqh"',
                '\f#if 0\n#include "../Include/RTB/StrategyContext.mqh"',
            )
            .replace(
                '#include "../Include/RTB/SignalLogger.mqh"',
                '#include "../Include/RTB/SignalLogger.mqh"\n\f#endif',
            )
        )

        report = run_static_checks(source, _ONE_PARAM_DESIGN)

        codes = {finding.code for finding in report.findings}
        assert StaticCheckCode.CONDITIONAL_COMPILATION in codes
        assert StaticCheckCode.SUSPICIOUS_WHITESPACE in codes
        assert report.passed is False

    def test_good_fixture_carries_no_invisible_whitespace(self) -> None:
        report = run_static_checks(_read_fixture("good.mq5"), _ONE_PARAM_DESIGN)

        codes = {finding.code for finding in report.findings}
        assert StaticCheckCode.SUSPICIOUS_WHITESPACE not in codes
        assert report.passed is True


class TestInvisibleWhitespaceIsScopedToDirectivePosition:
    """F2 (WARNING, judgment day round 2): the check used to treat every
    Unicode `Zs`/`Cf` codepoint as suspicious ANYWHERE in the file, which
    (a) failed a generated EA whose `Print()` text or a comment
    legitimately carried a decorative non-ASCII space, and (b) -- since
    normalization ran BEFORE tokenizing -- rewrote that string/comment's
    own bytes before `_check_secret_literal`/`_check_telemetry_forgery`
    ever analysed its real content. Both are fixed by running the
    normalization AFTER `_tokenize` and restricting it to lines whose
    real (already-resolved) first token is a `#`-directive prefix."""

    def test_non_breaking_space_inside_a_print_string_literal_is_not_suspicious(self) -> None:
        """Uses `Signal_Log(...)`, not `Print(...)`, as the carrier of the
        decorative non-breaking space (schema/minting hardening round,
        DEFECT 1: `Print` is now itself banned by JOURNAL_WRITE_BYPASS,
        so a `Print` call here would fail for an unrelated reason and no
        longer prove what this test exists to prove). The scoping
        behaviour under test -- a decorative invisible-whitespace
        character INSIDE a string literal's own content must never raise
        SUSPICIOUS_WHITESPACE -- is unaffected by which call carries it."""
        source = _read_fixture("good.mq5").replace(
            "   const double lot = InpFixedLot;",
            '   const double lot = InpFixedLot;\n   Signal_Log(g_ctx, "SIGNAL_EVAL", "caf latte");',
        )

        report = run_static_checks(source, _ONE_PARAM_DESIGN)

        codes = {finding.code for finding in report.findings}
        assert StaticCheckCode.SUSPICIOUS_WHITESPACE not in codes
        assert StaticCheckCode.JOURNAL_WRITE_BYPASS not in codes
        assert report.passed is True

    def test_non_breaking_space_inside_a_comment_is_not_suspicious(self) -> None:
        source = _read_fixture("good.mq5").replace(
            "SStrategyContext g_ctx;",
            "// a note with a purely decorative non-breaking space here\nSStrategyContext g_ctx;",
        )

        report = run_static_checks(source, _ONE_PARAM_DESIGN)

        codes = {finding.code for finding in report.findings}
        assert StaticCheckCode.SUSPICIOUS_WHITESPACE not in codes
        assert report.passed is True

    def test_secret_literal_content_containing_invisible_whitespace_is_read_unaltered(
        self,
    ) -> None:
        """Concern (b): the credential-shaped literal's OWN content
        (including its embedded non-breaking space) must reach
        `_check_secret_literal` exactly as authored, not as a
        pre-normalized substitute -- SECRET_LITERAL must still fire on
        it, and it must fire WITHOUT SUSPICIOUS_WHITESPACE alongside it
        (this is ordinary code, not a directive line)."""
        source = _read_fixture("good.mq5").replace(
            "   const double lot = InpFixedLot;",
            '   const double lot = InpFixedLot;\n   string api_key = "sk live1234";',
        )

        report = run_static_checks(source, _ONE_PARAM_DESIGN)

        codes = {finding.code for finding in report.findings}
        assert StaticCheckCode.SECRET_LITERAL in codes
        assert StaticCheckCode.SUSPICIOUS_WHITESPACE not in codes


class TestUnterminatedLiteralNoLongerBlanksTheRestOfTheFile:
    """Fix-contract G1.2: `_tokenize` entering `state == "string"` (or
    `"char"`/`"block_comment"`) with no matching close blanked
    everything to EOF into `code_view`, hiding the whole remainder of
    the file from every call-shape check."""

    def test_unterminated_string_literal_now_reports_the_defect(self) -> None:
        """This is the "ban outright" answer, not a "resolve" answer: an
        unterminated string still blanks everything after it into
        `code_view` (that part of the original bug is structurally
        unfixable without a real preprocessor -- the module has no sound
        way to decide where the "real" code resumes), so
        PositionSelect/trade.Buy/OrderSend after the unterminated quote
        stay genuinely invisible to TRADE_BYPASS/POSITION_BYPASS even
        after this fix. What changes is that the anomaly itself is no
        longer silent: UNTERMINATED_LITERAL now fires and the report
        that used to read as a clean bill now correctly fails."""
        source = (
            'string s = "never closed\n'
            "void OnTick() { PositionSelect(0); trade." + "Buy" + "(1.0); "
            "Order" + "Send(req, res); }\n"
        )

        report = run_static_checks(source, _ONE_PARAM_DESIGN)

        codes = {finding.code for finding in report.findings}
        assert StaticCheckCode.UNTERMINATED_LITERAL in codes
        assert StaticCheckCode.POSITION_BYPASS not in codes
        assert StaticCheckCode.TRADE_BYPASS not in codes
        assert report.passed is False

    def test_control_terminated_string_literal_still_fires_the_same_codes(self) -> None:
        source = (
            'string s = "closed";\n'
            "void OnTick() { PositionSelect(0); trade." + "Buy" + "(1.0); "
            "Order" + "Send(req, res); }\n"
        )

        report = run_static_checks(source, _ONE_PARAM_DESIGN)

        codes = {finding.code for finding in report.findings}
        assert StaticCheckCode.UNTERMINATED_LITERAL not in codes
        assert StaticCheckCode.POSITION_BYPASS in codes
        assert StaticCheckCode.TRADE_BYPASS in codes

    def test_unterminated_char_literal_fires(self) -> None:
        source = "char c = 'x\nint y = 1;\n"

        report = run_static_checks(source, _ONE_PARAM_DESIGN)

        codes = {finding.code for finding in report.findings}
        assert StaticCheckCode.UNTERMINATED_LITERAL in codes

    def test_unterminated_block_comment_fires(self) -> None:
        source = "/* never closed\nint y = 1;\n"

        report = run_static_checks(source, _ONE_PARAM_DESIGN)

        codes = {finding.code for finding in report.findings}
        assert StaticCheckCode.UNTERMINATED_LITERAL in codes

    def test_trailing_line_comment_without_a_final_newline_is_not_a_defect(self) -> None:
        """A `//` comment terminated only by EOF (no trailing newline) is
        ordinary, well-formed MQL5 -- ending in `state == "line_comment"`
        must NOT raise UNTERMINATED_LITERAL."""
        source = _read_fixture("good.mq5").rstrip("\n") + "\n// trailing note, no newline after"

        report = run_static_checks(source, _ONE_PARAM_DESIGN)

        codes = {finding.code for finding in report.findings}
        assert StaticCheckCode.UNTERMINATED_LITERAL not in codes
        assert report.passed is True


class TestMacroIndirectedIncludeIsBanned:
    """Fix-contract G1.3: `#define HELPER "../Include/RTB/Evil.mqh"`
    followed by `#include HELPER` matched neither the quoted-path nor
    the angle-bracket include pattern, so the macro-indirected include
    escaped the kernel allowlist entirely."""

    def test_macro_indirected_include_now_fails(self) -> None:
        source = _read_fixture("good.mq5").replace(
            "SStrategyContext g_ctx;",
            '#define HELPER "../Include/RTB/Evil.mqh"\n#include HELPER\n\nSStrategyContext g_ctx;',
        )

        report = run_static_checks(source, _ONE_PARAM_DESIGN)

        codes = {finding.code for finding in report.findings}
        assert StaticCheckCode.MACRO_INCLUDE in codes
        assert report.passed is False

    def test_control_direct_quoted_bad_include_still_fires_extra_include(self) -> None:
        source = _read_fixture("good.mq5").replace(
            "SStrategyContext g_ctx;",
            '#include "../Include/RTB/Evil.mqh"\n\nSStrategyContext g_ctx;',
        )

        report = run_static_checks(source, _ONE_PARAM_DESIGN)

        codes = {finding.code for finding in report.findings}
        assert StaticCheckCode.EXTRA_INCLUDE in codes
        assert StaticCheckCode.MACRO_INCLUDE not in codes

    def test_include_with_no_operand_at_all_is_banned(self) -> None:
        source = _read_fixture("good.mq5").replace(
            "SStrategyContext g_ctx;", "#include\nSStrategyContext g_ctx;"
        )

        report = run_static_checks(source, _ONE_PARAM_DESIGN)

        codes = {finding.code for finding in report.findings}
        assert StaticCheckCode.MACRO_INCLUDE in codes


class TestMalformedIncludeOperandBranchesUseTheirOwnCode:
    """F5 (WARNING, review-readability, judgment day round 2): the two
    unterminated-operand branches inside `_check_kernel_includes`
    reported `MACRO_INCLUDE`, but design-slice2.md defines that code
    only for an operand that is neither a quoted path nor an
    angle-bracket path -- an unterminated operand IS one of those
    shapes, just malformed, so the code misdescribed the defect. Neither
    branch had any dedicated test coverage before this fix."""

    def test_unterminated_quoted_operand_reports_unterminated_literal_not_macro_include(
        self,
    ) -> None:
        """Provably redundant with UNTERMINATED_LITERAL: `_tokenize` can
        only fail to find this quote's closer when no `"` exists
        anywhere later in the file, which means it is still in
        `state == "string"` at EOF -- exactly what UNTERMINATED_LITERAL
        already reports. No separate finding is raised for this branch."""
        source = '#include "unterminated\n'

        report = run_static_checks(source, _ONE_PARAM_DESIGN)

        codes = {finding.code for finding in report.findings}
        assert StaticCheckCode.UNTERMINATED_LITERAL in codes
        assert StaticCheckCode.MACRO_INCLUDE not in codes
        assert StaticCheckCode.MALFORMED_INCLUDE_OPERAND not in codes

    def test_unterminated_angle_bracket_operand_gets_its_own_code(self) -> None:
        """NOT redundant with UNTERMINATED_LITERAL: `<`/`>` are ordinary
        code characters to `_tokenize` (never a string/comment state
        trigger), so a missing closing `>` is a genuinely distinct
        defect and gets its own code."""
        source = "#include <unterminated\n"

        report = run_static_checks(source, _ONE_PARAM_DESIGN)

        codes = {finding.code for finding in report.findings}
        assert StaticCheckCode.MALFORMED_INCLUDE_OPERAND in codes
        assert StaticCheckCode.MACRO_INCLUDE not in codes
        assert StaticCheckCode.UNTERMINATED_LITERAL not in codes
        assert report.passed is False

    def test_control_macro_indirected_include_still_uses_macro_include(self) -> None:
        """The one shape MACRO_INCLUDE genuinely describes -- an operand
        that is neither quoted nor angle-bracket -- must be unaffected
        by narrowing the other two branches away from it."""
        report = run_static_checks(
            _read_fixture("good.mq5").replace(
                "SStrategyContext g_ctx;",
                '#define HELPER "../Include/RTB/Evil.mqh"\n#include HELPER\n\n'
                "SStrategyContext g_ctx;",
            ),
            _ONE_PARAM_DESIGN,
        )

        codes = {finding.code for finding in report.findings}
        assert StaticCheckCode.MACRO_INCLUDE in codes
        assert StaticCheckCode.MALFORMED_INCLUDE_OPERAND not in codes


class TestInputDeclarationParsingHardening:
    """Fix-contract G1.4/G4.1: every `input`/`sinput` declaration on a
    physical line must be parsed, not just the first one, and not just
    the ones carrying an initializer."""

    def test_second_input_on_same_physical_line_is_no_longer_invisible(self) -> None:
        source = _read_fixture("good.mq5").replace(
            "input int FastPeriod = 10;",
            "input int FastPeriod = 10; input double InpSecretAxis = 2.0;",
        )

        report = run_static_checks(source, _ONE_PARAM_DESIGN)

        codes = {finding.code for finding in report.findings}
        assert StaticCheckCode.INPUT_EXTRA in codes
        assert report.passed is False

    def test_control_second_input_on_its_own_line_still_fires_input_extra(self) -> None:
        source = _read_fixture("good.mq5").replace(
            "input int FastPeriod = 10;",
            "input int FastPeriod = 10;\ninput double InpSecretAxis = 2.0;",
        )

        report = run_static_checks(source, _ONE_PARAM_DESIGN)

        codes = {finding.code for finding in report.findings}
        assert StaticCheckCode.INPUT_EXTRA in codes

    def test_input_declaration_without_an_initializer_is_now_parsed(self) -> None:
        source = _read_fixture("good.mq5").replace(
            "input int FastPeriod = 10;",
            "input int FastPeriod = 10;\ninput double InpBackdoor;",
        )

        report = run_static_checks(source, _ONE_PARAM_DESIGN)

        codes = {finding.code for finding in report.findings}
        assert StaticCheckCode.INPUT_EXTRA in codes
        assert report.passed is False

    def test_input_group_pseudo_declaration_is_skipped_not_misparsed(self) -> None:
        source = _read_fixture("good.mq5").replace(
            "input int FastPeriod = 10;",
            'input group "Signal settings";\ninput int FastPeriod = 10;',
        )

        report = run_static_checks(source, _ONE_PARAM_DESIGN)

        codes = {finding.code for finding in report.findings}
        assert StaticCheckCode.INPUT_EXTRA not in codes
        assert StaticCheckCode.INPUT_MISSING not in codes
        assert report.passed is True

    def test_sinput_is_treated_as_an_input_declaration(self) -> None:
        source = _read_fixture("good.mq5").replace(
            "input int FastPeriod = 10;", "sinput int FastPeriod = 10;"
        )

        report = run_static_checks(source, _ONE_PARAM_DESIGN)

        codes = {finding.code for finding in report.findings}
        assert StaticCheckCode.INPUT_MISSING not in codes
        assert report.passed is True

    def test_input_with_static_modifier_is_parsed_correctly(self) -> None:
        """G4.1: the two-capture-group pattern used to read `static` as
        the TYPE and `int` as the NAME, producing a spurious
        INPUT_MISSING for the real parameter."""
        source = _read_fixture("good.mq5").replace(
            "input int FastPeriod = 10;", "input static int FastPeriod = 10;"
        )

        report = run_static_checks(source, _ONE_PARAM_DESIGN)

        codes = {finding.code for finding in report.findings}
        assert StaticCheckCode.INPUT_MISSING not in codes
        assert report.passed is True

    def test_input_with_const_and_extern_modifiers_is_parsed_correctly(self) -> None:
        source = _read_fixture("good.mq5").replace(
            "input int FastPeriod = 10;", "input const int FastPeriod = 10;"
        )

        report = run_static_checks(source, _ONE_PARAM_DESIGN)

        codes = {finding.code for finding in report.findings}
        assert StaticCheckCode.INPUT_MISSING not in codes
        assert report.passed is True

    def test_multiline_input_declaration_terminator_is_no_longer_invisible(self) -> None:
        """F3 (WARNING, judgment day round 2): the terminator lookahead
        used to require `=`/`;` on the SAME physical line as the name,
        so splitting the declaration across two lines smuggled an
        undeclared axis past INPUT_EXTRA entirely."""
        source = _read_fixture("good.mq5").replace(
            "input int FastPeriod = 10;",
            "input int FastPeriod = 10;\ninput double InpSecretAxis\n   = 2.0;",
        )

        report = run_static_checks(source, _ONE_PARAM_DESIGN)

        codes = {finding.code for finding in report.findings}
        assert StaticCheckCode.INPUT_EXTRA in codes
        assert report.passed is False

    def test_multiline_declaration_does_not_swallow_the_next_declaration(self) -> None:
        """The multi-line lookahead is zero-width and can only cross
        PURE whitespace: it must not reach past an adjacent `input`
        keyword to find some LATER declaration's terminator, which
        would misattribute that terminator to the wrong declaration."""
        source = _read_fixture("good.mq5").replace(
            "input int FastPeriod = 10;",
            "input int FastPeriod = 10;\ninput double InpSecretAxis\ninput bool InpOther = true;",
        )

        report = run_static_checks(source, _ONE_PARAM_DESIGN)

        codes = {finding.code for finding in report.findings}
        # `InpOther` is a genuine, well-formed declaration on its own
        # line and must still be visible (INPUT_EXTRA fires for IT, not
        # because it was mistaken for InpSecretAxis's terminator).
        assert StaticCheckCode.INPUT_EXTRA in codes
        input_extra_lines = {
            finding.line
            for finding in report.findings
            if finding.code == StaticCheckCode.INPUT_EXTRA
        }
        # InpSecretAxis (no reachable terminator -- next real token is
        # another `input` keyword, not whitespace) never matches at all,
        # so only InpOther's own line is reported.
        assert len(input_extra_lines) == 1

    def test_array_typed_input_declaration_is_no_longer_invisible(self) -> None:
        """F4 (WARNING, judgment day round 2): the lookahead demanded
        `=`/`;` immediately after the name, so an array-typed input
        (`Levels[5];`) never matched at all -- invisible to both
        INPUT_MISSING and INPUT_EXTRA."""
        source = _read_fixture("good.mq5").replace(
            "input int FastPeriod = 10;",
            "input int FastPeriod = 10;\ninput double Levels[5];",
        )

        report = run_static_checks(source, _ONE_PARAM_DESIGN)

        codes = {finding.code for finding in report.findings}
        assert StaticCheckCode.INPUT_EXTRA in codes
        assert report.passed is False

    def test_array_typed_input_declaration_with_initializer_is_parsed(self) -> None:
        source = _read_fixture("good.mq5").replace(
            "input int FastPeriod = 10;",
            "input int FastPeriod = 10;\ninput double Levels[5] = {1.0, 2.0, 3.0, 4.0, 5.0};",
        )

        report = run_static_checks(source, _ONE_PARAM_DESIGN)

        codes = {finding.code for finding in report.findings}
        assert StaticCheckCode.INPUT_EXTRA in codes
        assert report.passed is False


class TestIndicatorCreateIsInTheHandleAllowlist:
    """Fix-contract G1.5: `IndicatorCreate()` was missing from
    `_INDICATOR_HANDLE_FUNCTIONS`, so a design that only ever used it
    left `creation_count == 0` and the leak passed silently."""

    def test_indicator_create_without_release_now_fires(self) -> None:
        source = (
            "int OnInit() { int h = IndicatorCreate(_Symbol, PERIOD_M15, IND_MA); "
            "return INIT_SUCCEEDED; }"
        )

        report = run_static_checks(source, _ONE_PARAM_DESIGN)

        codes = {finding.code for finding in report.findings}
        assert StaticCheckCode.HANDLE_NOT_RELEASED in codes

    def test_control_ima_without_release_still_fires(self) -> None:
        report = run_static_checks(_read_fixture("bad_handle_leak.mq5"), _ONE_PARAM_DESIGN)

        codes = {finding.code for finding in report.findings}
        assert StaticCheckCode.HANDLE_NOT_RELEASED in codes

    def test_indicator_handle_without_dependency_declaration_fails(self) -> None:
        source = _read_fixture("good.mq5")

        report = run_static_checks(
            source, _ONE_PARAM_DESIGN, require_dependency_declarations=True
        )

        codes = {finding.code for finding in report.findings}
        assert StaticCheckCode.DEPENDENCY_DECLARATION_MISSING in codes
        assert report.passed is False

    def test_malformed_dependency_declaration_fails_without_indicator_use(self) -> None:
        source = "// RTB_DEPENDENCY malformed\n" + _read_fixture(
            "price_series_only.mq5"
        )

        report = run_static_checks(
            source, _ONE_PARAM_DESIGN, require_dependency_declarations=True
        )

        assert report.findings[0].code == StaticCheckCode.DEPENDENCY_DECLARATION_MISSING
        assert report.passed is False


class TestTelemetryForgeryIsBanned:
    """Fix-contract G2.1: nothing stopped a generated EA from spelling
    the audited kernel's `RTB|<version>|<event>|<payload>` diagnostic
    marker directly, fabricating Slice-3 semantic-verification evidence
    without ever executing the declared logic."""

    def test_printformat_forging_the_marker_now_fails(self) -> None:
        source = _read_fixture("good.mq5").replace(
            "SStrategyContext g_ctx;",
            "SStrategyContext g_ctx;\nvoid ForgeIt() "
            '{ PrintFormat("RTB|%s|SIGNAL_EVAL|own=1;lot=0.10", RTB_KERNEL_VERSION); }',
        )

        report = run_static_checks(source, _ONE_PARAM_DESIGN)

        codes = {finding.code for finding in report.findings}
        assert StaticCheckCode.TELEMETRY_FORGERY in codes
        assert report.passed is False

    def test_bare_print_forging_the_marker_also_fails(self) -> None:
        source = _read_fixture("good.mq5").replace(
            "SStrategyContext g_ctx;",
            'SStrategyContext g_ctx;\nvoid ForgeIt() { Print("RTB|1.2.0|SIGNAL_EVAL|x=1"); }',
        )

        report = run_static_checks(source, _ONE_PARAM_DESIGN)

        codes = {finding.code for finding in report.findings}
        assert StaticCheckCode.TELEMETRY_FORGERY in codes

    def test_commented_out_marker_mention_stays_inert(self) -> None:
        source = _read_fixture("good.mq5").replace(
            "SStrategyContext g_ctx;",
            'SStrategyContext g_ctx;\n// PrintFormat("RTB|%s|SIGNAL_EVAL|x", RTB_KERNEL_VERSION);',
        )

        report = run_static_checks(source, _ONE_PARAM_DESIGN)

        codes = {finding.code for finding in report.findings}
        assert StaticCheckCode.TELEMETRY_FORGERY not in codes
        assert report.passed is True

    def test_legitimate_signal_log_call_stays_clean(self) -> None:
        """The kernel's own `Signal_Log(ctx, event, payload)` formats the
        `RTB|...` prefix ITSELF (in `SignalLogger.mqh`, never scanned
        here); generated code calling it legitimately never needs to
        spell the marker in its own text at all."""
        source = _read_fixture("good.mq5").replace(
            "   const double lot = InpFixedLot;",
            "   const double lot = InpFixedLot;\n"
            '   Signal_Log(g_ctx, "SIGNAL_EVAL", "own=1;lot=0.10");',
        )

        report = run_static_checks(source, _ONE_PARAM_DESIGN)

        codes = {finding.code for finding in report.findings}
        assert StaticCheckCode.TELEMETRY_FORGERY not in codes
        assert report.passed is True


class TestTelemetryForgeryConcatenationIsBanned:
    """F1 (CRITICAL, judgment day round 2): the original single-literal-
    adjacency pattern (`"[^"]*RTB\\|[^"]*"`) only matched when the whole
    `RTB|` token sat adjacent inside ONE string literal -- MQL5's `+`
    string operator concatenates at RUNTIME, so splitting the marker
    across two or more literals joined by `+`, or passing the pieces as
    separate arguments to a formatting call, assembled the exact same
    forged Journal line while never spelling `RTB|` as one adjacent
    literal anywhere in the generated text."""

    def test_plus_joined_two_piece_split_fails(self) -> None:
        """The exact evading vector from the audit finding: neither
        `"RTB"` nor `"|1.2.0|..."` contains `RTB|` alone."""
        source = _read_fixture("good.mq5").replace(
            "SStrategyContext g_ctx;",
            'SStrategyContext g_ctx;\nvoid ForgeIt() { Print("RTB" + '
            '"|1.2.0|SIGNAL_EVAL|bar_time=t;shift=1;signal=long;own_count=0;'
            'max_positions=1;lot=0.10;rsi=27.0;end=1"); }',
        )

        report = run_static_checks(source, _ONE_PARAM_DESIGN)

        codes = {finding.code for finding in report.findings}
        assert StaticCheckCode.TELEMETRY_FORGERY in codes
        assert report.passed is False

    def test_three_way_plus_joined_split_fails(self) -> None:
        """Splits even the letters of `RTB` itself across three
        literals -- no single piece contains any recognisable fragment
        of the marker on its own."""
        source = _read_fixture("good.mq5").replace(
            "SStrategyContext g_ctx;",
            'SStrategyContext g_ctx;\nvoid ForgeIt() { Print("R" + "T" + '
            '"B|1.2.0|SIGNAL_EVAL|own=1;lot=0.10"); }',
        )

        report = run_static_checks(source, _ONE_PARAM_DESIGN)

        codes = {finding.code for finding in report.findings}
        assert StaticCheckCode.TELEMETRY_FORGERY in codes
        assert report.passed is False

    def test_stringformat_assembled_form_fails(self) -> None:
        """Pieces passed as separate arguments to `StringFormat`
        (comma-separated, never joined by `+`) rather than concatenated
        with the operator -- a different assembly technique the
        statement-level scan must catch the same way."""
        source = _read_fixture("good.mq5").replace(
            "SStrategyContext g_ctx;",
            "SStrategyContext g_ctx;\nvoid ForgeIt() { "
            'string s = StringFormat("%s%s%s", "RTB", "|", "1.2.0|SIGNAL_EVAL|x=1"); }',
        )

        report = run_static_checks(source, _ONE_PARAM_DESIGN)

        codes = {finding.code for finding in report.findings}
        assert StaticCheckCode.TELEMETRY_FORGERY in codes
        assert report.passed is False

    def test_control_legitimate_signal_log_call_with_semicolon_shaped_payload_stays_clean(
        self,
    ) -> None:
        """Control for the statement-boundary logic itself: the
        legitimate payload literal contains a real `;` character INSIDE
        the string (`"own=1;lot=0.10"`), which must never be mistaken
        for a real statement terminator and must never cause the
        concatenation window to spuriously merge with unrelated
        surrounding statements. The trailing unrelated statement is a
        plain variable assignment, not a `Print(...)` call (schema/
        minting hardening round, DEFECT 1: `Print` is now itself banned
        by JOURNAL_WRITE_BYPASS, which would otherwise fail this
        `report.passed is True` assertion for a reason unrelated to what
        this test proves)."""
        report = run_static_checks(
            _read_fixture("good.mq5").replace(
                "   const double lot = InpFixedLot;",
                "   const double lot = InpFixedLot;\n"
                '   Signal_Log(g_ctx, "SIGNAL_EVAL", "own=1;lot=0.10");\n'
                '   string other_note = "unrelated";',
            ),
            _ONE_PARAM_DESIGN,
        )

        codes = {finding.code for finding in report.findings}
        assert StaticCheckCode.TELEMETRY_FORGERY not in codes
        assert StaticCheckCode.JOURNAL_WRITE_BYPASS not in codes
        assert report.passed is True

    def test_for_loop_header_semicolons_do_not_disrupt_marker_detection(self) -> None:
        """R3-4 (design-round3.md § R3-4): `_telemetry_forgery_statement_
        spans()` is the SAME shared primitive `_statement_span_start()`
        uses for A1/A2, now made BRACKET-AWARE for that predicate's own
        sake -- a `;` inside parentheses (a `for` header's own clause
        separator) was never a genuine statement boundary for THIS
        check's purposes either, so no longer splitting there can only
        ever keep MORE text within one span, never less. A `for` loop's
        own header semicolons sitting elsewhere in the same file must
        not disrupt detection of an unrelated forged marker."""
        source = _read_fixture("good.mq5").replace(
            "SStrategyContext g_ctx;",
            "SStrategyContext g_ctx;\nvoid ForgeIt() { "
            "for(int i = 0; i < 3; i++) { } "
            'Print("RTB" + "|1.2.0|SIGNAL_EVAL|own=1;lot=0.10"); }',
        )

        report = run_static_checks(source, _ONE_PARAM_DESIGN)

        codes = {finding.code for finding in report.findings}
        assert StaticCheckCode.TELEMETRY_FORGERY in codes

    def test_marker_split_inside_a_for_condition_clause_is_still_caught(self) -> None:
        """Control: an assembled marker sitting INSIDE a `for` header's
        own CONDITION clause (itself bounded by the header's two internal
        `;`) must still be detected -- the concatenation window for this
        specific statement was always self-contained regardless of
        bracket-awareness, since nothing separates the two literal pieces
        but the `+` operator; this pins that the fix does not accidentally
        narrow detection for genuine in-header assemblies either."""
        source = _read_fixture("good.mq5").replace(
            "SStrategyContext g_ctx;",
            "SStrategyContext g_ctx;\nvoid ForgeIt()\n"
            "  {\n"
            '   for(int i = 0; StringLen("RTB" + "|1.2.0|SIGNAL_EVAL|own=1;lot=0.10") > 0; i++)\n'
            "     {\n      break;\n     }\n"
            "  }\n",
        )

        report = run_static_checks(source, _ONE_PARAM_DESIGN)

        codes = {finding.code for finding in report.findings}
        assert StaticCheckCode.TELEMETRY_FORGERY in codes


class TestAdjacentStringLiteralsNoLongerFakeAnInclude:
    """Fix-contract G4.2: `Print("#include " "../x.mqh");` -- two
    ADJACENT string literals -- made `_check_kernel_includes` (which ran
    on the comment-free view, preserving string CONTENT) see a real
    closing-then-opening quote pair that looked exactly like a genuine
    `#include "..."` directive. Carried by a plain string-variable
    assignment below rather than `Print(...)` (schema/minting hardening
    round, DEFECT 1: `Print` is now itself banned by JOURNAL_WRITE_
    BYPASS, unrelated to what this class exists to prove) -- the
    adjacent-literal seam this class tests for is a property of
    `code_view`/`comment_free_view` text, independent of which statement
    carries the two literals."""

    def test_adjacent_string_literals_no_longer_fake_an_include(self) -> None:
        source = _read_fixture("good.mq5").replace(
            "   const double lot = InpFixedLot;",
            '   const double lot = InpFixedLot;\n   string s = "#include " "../x.mqh";',
        )

        report = run_static_checks(source, _ONE_PARAM_DESIGN)

        codes = {finding.code for finding in report.findings}
        assert StaticCheckCode.EXTRA_INCLUDE not in codes
        assert StaticCheckCode.MACRO_INCLUDE not in codes
        assert StaticCheckCode.JOURNAL_WRITE_BYPASS not in codes
        assert report.passed is True

    def test_control_real_extra_include_still_fires(self) -> None:
        source = _read_fixture("good.mq5").replace(
            "SStrategyContext g_ctx;",
            '#include "../Include/RTB/Evil.mqh"\n\nSStrategyContext g_ctx;',
        )

        report = run_static_checks(source, _ONE_PARAM_DESIGN)

        codes = {finding.code for finding in report.findings}
        assert StaticCheckCode.EXTRA_INCLUDE in codes

    def test_escaped_quote_form_stays_inert_as_before(self) -> None:
        """An audit agent claimed this form ALSO triggered the bug; it
        did not (a single string literal with an escaped internal quote
        never produces the adjacent-quote seam the real bug needs) --
        this is a regression pin, not a new fix. Carried by a
        string-variable assignment, not `Print(...)`, for the same
        JOURNAL_WRITE_BYPASS reason as this class's other test."""
        source = _read_fixture("good.mq5").replace(
            "   const double lot = InpFixedLot;",
            '   const double lot = InpFixedLot;\n   string s = "note #include \\"x\\"";',
        )

        report = run_static_checks(source, _ONE_PARAM_DESIGN)

        codes = {finding.code for finding in report.findings}
        assert StaticCheckCode.EXTRA_INCLUDE not in codes
        assert StaticCheckCode.MACRO_INCLUDE not in codes
        assert StaticCheckCode.JOURNAL_WRITE_BYPASS not in codes
        assert report.passed is True


class TestBackslashSpliceInsideLineCommentIsBanned:
    """Fix-contract G4.3: `// note \\` + newline + `#include "evil.mqh"`
    spliced (by the real preprocessor) before `//` is even recognised,
    so the include line is not really independent code -- but the
    tokenizer ended the line comment at the newline regardless and
    `_check_line_continuation` never saw the backslash (blanked while in
    `state == "line_comment"`), so only a spurious EXTRA_INCLUDE was
    reported."""

    def test_backslash_splice_inside_line_comment_is_now_detected(self) -> None:
        source = _read_fixture("good.mq5").replace(
            "SStrategyContext g_ctx;",
            '// note \\\n#include "evil.mqh"\n\nSStrategyContext g_ctx;',
        )

        report = run_static_checks(source, _ONE_PARAM_DESIGN)

        codes = {finding.code for finding in report.findings}
        assert StaticCheckCode.LINE_CONTINUATION in codes
        assert report.passed is False

    def test_ordinary_comment_without_a_trailing_backslash_is_unaffected(self) -> None:
        source = _read_fixture("good.mq5").replace(
            "SStrategyContext g_ctx;",
            "// ordinary comment, no splice\nSStrategyContext g_ctx;",
        )

        report = run_static_checks(source, _ONE_PARAM_DESIGN)

        codes = {finding.code for finding in report.findings}
        assert StaticCheckCode.LINE_CONTINUATION not in codes
        assert report.passed is True

    def test_control_code_state_splice_still_detected(self) -> None:
        """The pre-existing code-state splice ban (task 1 era) must keep
        working -- this fix only ADDS detection inside a line comment,
        it must not regress the original."""
        native = "Order" + "Send"
        source = _read_fixture("good.mq5").replace(
            "SStrategyContext g_ctx;",
            f"#define SAFE_SEND \\\n   {native}\n\nSStrategyContext g_ctx;",
        )

        report = run_static_checks(source, _ONE_PARAM_DESIGN)

        codes = {finding.code for finding in report.findings}
        assert StaticCheckCode.LINE_CONTINUATION in codes
        assert report.passed is False


class TestMultilineCopybufferCallIsDetected:
    """Fix-contract G4.4: `_COPYBUFFER_STATEMENT_PATTERN` could not span
    lines, so wrapping a bare (unchecked) `CopyBuffer(...)` call's
    argument list onto a second physical line escaped the check."""

    def test_multiline_bare_copybuffer_call_is_now_detected(self) -> None:
        source = _read_fixture("good.mq5").replace(
            "   if(CopyBuffer(g_ma_handle, 0, 0, 3, ma_buffer) < 3)\n      return;\n",
            "   CopyBuffer(g_ma_handle, 0, 0, 3,\n       ma_buffer);\n",
        )

        report = run_static_checks(source, _ONE_PARAM_DESIGN)

        codes = {finding.code for finding in report.findings}
        assert StaticCheckCode.COPYBUFFER_UNCHECKED in codes
        assert report.passed is False

    def test_control_single_line_bare_call_still_fires(self) -> None:
        report = run_static_checks(_read_fixture("bad_copybuffer_secret.mq5"), _ONE_PARAM_DESIGN)

        codes = {finding.code for finding in report.findings}
        assert StaticCheckCode.COPYBUFFER_UNCHECKED in codes

    def test_multiline_checked_copybuffer_call_still_passes(self) -> None:
        """The wrapped form of `if(CopyBuffer(...) < 0)` -- `CopyBuffer`
        is never the first token on its own line -- must keep passing,
        multi-line or not."""
        source = _read_fixture("good.mq5").replace(
            "   if(CopyBuffer(g_ma_handle, 0, 0, 3, ma_buffer) < 3)\n      return;",
            "   if(CopyBuffer(g_ma_handle, 0, 0, 3,\n       ma_buffer) < 3)\n      return;",
        )

        report = run_static_checks(source, _ONE_PARAM_DESIGN)

        codes = {finding.code for finding in report.findings}
        assert StaticCheckCode.COPYBUFFER_UNCHECKED not in codes
        assert report.passed is True


class TestJournalWriteBypassClosesTheChannel:
    """Schema/minting hardening round, DEFECT 1 (confirmed by execution):
    TELEMETRY_FORGERY's statement-level literal scan is defeated four
    ways -- a two-statement split assigned to variables before the
    banned call, and three flavours of byte-by-byte (`%c`/`CharToString`)
    assembly where the marker never appears as string-literal TEXT
    anywhere at all. Widening TELEMETRY_FORGERY's pattern cannot close
    the `%c` class by construction -- there is no marker-shaped substring
    left to widen a regex around. JOURNAL_WRITE_BYPASS closes the
    CHANNEL instead: with every direct MT5 Journal/UI writer banned, an
    assembled marker string has nowhere to go regardless of how it was
    built, so every evasion below is now caught -- and every control
    that TELEMETRY_FORGERY already detected keeps firing exactly as
    before."""

    def _inject(self, body: str) -> str:
        return _read_fixture("good.mq5").replace(
            "SStrategyContext g_ctx;",
            f"SStrategyContext g_ctx;\nvoid ForgeIt() {{ {body} }}",
        )

    # ---- evasion vectors: confirmed to defeat TELEMETRY_FORGERY alone ----

    def test_evasion_two_statement_variable_split_fails(self) -> None:
        """`string a = "RT"; string b = "B|...end=1"; Print(a + b);` --
        the marker is split across the FIRST TWO statements' own
        literals (neither of which spells `RTB|` alone), then
        concatenated from VARIABLES (not literals) in a THIRD statement
        that TELEMETRY_FORGERY's literal scan finds nothing to read at
        all. Confirmed: TELEMETRY_FORGERY does not fire; JOURNAL_WRITE_
        BYPASS does, via the `Print` call."""
        source = self._inject(
            'string a = "RT"; string b = "B|1.2.0|SIGNAL_EVAL|end=1"; Print(a + b);'
        )

        report = run_static_checks(source, _ONE_PARAM_DESIGN)

        codes = {finding.code for finding in report.findings}
        assert StaticCheckCode.JOURNAL_WRITE_BYPASS in codes
        assert StaticCheckCode.TELEMETRY_FORGERY not in codes
        assert report.passed is False

    def test_evasion_printformat_percent_c_byte_assembly_fails(self) -> None:
        """`PrintFormat("%c%c%c%c%s", 82, 84, 66, 124, "1.2.0|...")` --
        the marker's first four bytes exist only as ASCII integer
        VALUES, never as string-literal text; the only string literals
        in the statement (`"%c%c%c%c%s"`, `"1.2.0|SIGNAL_EVAL|end=1"`)
        never spell `RTB|` when concatenated."""
        source = self._inject(
            'PrintFormat("%c%c%c%c%s", 82, 84, 66, 124, "1.2.0|SIGNAL_EVAL|end=1")'
        )

        report = run_static_checks(source, _ONE_PARAM_DESIGN)

        codes = {finding.code for finding in report.findings}
        assert StaticCheckCode.JOURNAL_WRITE_BYPASS in codes
        assert StaticCheckCode.TELEMETRY_FORGERY not in codes
        assert report.passed is False

    def test_evasion_print_stringformat_percent_c_char_literals_fails(self) -> None:
        """`Print(StringFormat("%c%c%c%c%s", 'R','T','B','|', "1.2.0|..."))`
        -- `'R'`/`'T'`/`'B'`/`'|'` are CHAR literals (single-quoted), not
        string literals, so `_STRING_LITERAL_CONTENT_PATTERN` (double-
        quote only) never reads them as literal content at all."""
        source = self._inject(
            "Print(StringFormat(\"%c%c%c%c%s\", 'R','T','B','|', \"1.2.0|SIGNAL_EVAL|end=1\"))"
        )

        report = run_static_checks(source, _ONE_PARAM_DESIGN)

        codes = {finding.code for finding in report.findings}
        assert StaticCheckCode.JOURNAL_WRITE_BYPASS in codes
        assert StaticCheckCode.TELEMETRY_FORGERY not in codes
        assert report.passed is False

    def test_evasion_chartostring_byte_assembly_fails(self) -> None:
        """`Print(CharToString(82)+CharToString(84)+CharToString(66)+
        CharToString(124)+"1.2.0|...")` -- the marker's first four bytes
        exist only as `CharToString()` integer arguments; the one string
        literal present never spells `RTB|` alone."""
        source = self._inject(
            "Print(CharToString(82)+CharToString(84)+CharToString(66)+"
            'CharToString(124)+"1.2.0|SIGNAL_EVAL|end=1")'
        )

        report = run_static_checks(source, _ONE_PARAM_DESIGN)

        codes = {finding.code for finding in report.findings}
        assert StaticCheckCode.JOURNAL_WRITE_BYPASS in codes
        assert StaticCheckCode.TELEMETRY_FORGERY not in codes
        assert report.passed is False

    # ---- controls: the pre-existing detected forms must keep firing ----

    def test_control_plus_concatenation_still_fires_both_codes(self) -> None:
        source = self._inject('Print("RTB" + "|1.2.0|SIGNAL_EVAL|end=1")')

        report = run_static_checks(source, _ONE_PARAM_DESIGN)

        codes = {finding.code for finding in report.findings}
        assert StaticCheckCode.TELEMETRY_FORGERY in codes
        assert StaticCheckCode.JOURNAL_WRITE_BYPASS in codes
        assert report.passed is False

    def test_control_three_way_split_still_fires_both_codes(self) -> None:
        source = self._inject('Print("R" + "T" + "B|1.2.0|SIGNAL_EVAL|end=1")')

        report = run_static_checks(source, _ONE_PARAM_DESIGN)

        codes = {finding.code for finding in report.findings}
        assert StaticCheckCode.TELEMETRY_FORGERY in codes
        assert StaticCheckCode.JOURNAL_WRITE_BYPASS in codes
        assert report.passed is False

    def test_control_stringformat_separate_literal_arguments_still_fires_both_codes(
        self,
    ) -> None:
        source = self._inject('Print(StringFormat("%s%s", "RTB", "|1.2.0|SIGNAL_EVAL|end=1"))')

        report = run_static_checks(source, _ONE_PARAM_DESIGN)

        codes = {finding.code for finding in report.findings}
        assert StaticCheckCode.TELEMETRY_FORGERY in codes
        assert StaticCheckCode.JOURNAL_WRITE_BYPASS in codes
        assert report.passed is False

    def test_control_stringconcatenate_then_print_still_fires_both_codes(self) -> None:
        """`StringConcatenate` itself is not a banned Journal writer --
        only the subsequent `Print(s)` call is -- so JOURNAL_WRITE_
        BYPASS fires because of `Print`, not `StringConcatenate`, while
        TELEMETRY_FORGERY fires on `StringConcatenate`'s own two literal
        arguments (`"RTB"` + `"|1.2.0|...end=1"`) assembling the marker
        within that one statement."""
        source = self._inject(
            'string s; StringConcatenate(s, "RTB", "|1.2.0|SIGNAL_EVAL|end=1"); Print(s);'
        )

        report = run_static_checks(source, _ONE_PARAM_DESIGN)

        codes = {finding.code for finding in report.findings}
        assert StaticCheckCode.TELEMETRY_FORGERY in codes
        assert StaticCheckCode.JOURNAL_WRITE_BYPASS in codes
        assert report.passed is False

    # ---- the legitimate channel must stay clean ----

    def test_legitimate_signal_log_call_with_stringformat_payload_stays_clean(self) -> None:
        """`Signal_Log(ctx, event, StringFormat("rsi=%.2f;...", rsi))` --
        `StringFormat` itself must stay legal (the generated EA needs it
        to build its own payload); only `Signal_Log` may write the
        result to the Journal, and it is the one sanctioned writer."""
        source = _read_fixture("good.mq5").replace(
            "   const double lot = InpFixedLot;",
            "   const double lot = InpFixedLot;\n"
            '   Signal_Log(g_ctx, "SIGNAL_EVAL", StringFormat("rsi=%.2f;own=1", 27.0));',
        )

        report = run_static_checks(source, _ONE_PARAM_DESIGN)

        codes = {finding.code for finding in report.findings}
        assert StaticCheckCode.JOURNAL_WRITE_BYPASS not in codes
        assert StaticCheckCode.TELEMETRY_FORGERY not in codes
        assert report.passed is True

    def test_journal_write_bypass_call_shape_matches_each_banned_native(self) -> None:
        """Non-vacuous proof (mirrors `TestAssembledPatternsAreNonVacuous`
        for the trade/handle patterns): each of the six banned natives
        genuinely matches its own call shape, one at a time."""
        for native in ("Print", "PrintFormat", "Comment", "Alert", "MessageBox", "ArrayPrint"):
            source = self._inject(f'{native}("harmless");')

            report = run_static_checks(source, _ONE_PARAM_DESIGN)

            codes = {finding.code for finding in report.findings}
            assert StaticCheckCode.JOURNAL_WRITE_BYPASS in codes, f"{native} was not denied"

    def test_journal_write_bypass_alias_is_denied(self) -> None:
        """Alias parity (DEFECT 1, extended defense-in-depth): `#define
        SILENT Print` then `SILENT("RTB|...")` must not hide the write
        the way an un-aliased trade/position/blocked-capability native
        would otherwise be hidden."""
        source = _read_fixture("good.mq5").replace(
            "SStrategyContext g_ctx;",
            "#define SILENT Print\n\nSStrategyContext g_ctx;",
        )

        report = run_static_checks(source, _ONE_PARAM_DESIGN)

        codes = {finding.code for finding in report.findings}
        assert StaticCheckCode.JOURNAL_WRITE_BYPASS in codes
        assert report.passed is False

    def test_journal_write_bypass_alias_ignores_word_inside_quoted_string(self) -> None:
        """H2 (Judgment Day fix round, blind judge A, confirmed by
        execution): the journal-writer alias arm used to scan the
        replacement text with a bare `\\bComment\\b`/`\\bPrint\\b` word
        pattern, including INSIDE a quoted string constant --
        `_SAFE_MACRO_REPLACEMENT_PATTERN` explicitly permits
        `#define NOTE "No Comment"`/`#define BANNER "Print run summary"`
        as harmless string constants, yet both used to false-positive as
        JOURNAL_WRITE_BYPASS merely because the word sits inertly inside
        the quotes. A quoted string can never be pasted into a call
        position, so it must stay clean."""
        for macro, replacement in (
            ("NOTE", '"No Comment"'),
            ("BANNER", '"Print run summary"'),
        ):
            source = _read_fixture("good.mq5").replace(
                "SStrategyContext g_ctx;",
                f"#define {macro} {replacement}\n\nSStrategyContext g_ctx;",
            )

            report = run_static_checks(source, _ONE_PARAM_DESIGN)

            codes = {finding.code for finding in report.findings}
            assert StaticCheckCode.JOURNAL_WRITE_BYPASS not in codes, (
                f"#define {macro} {replacement} false-positived as JOURNAL_WRITE_BYPASS"
            )
            assert report.passed is True

    def test_journal_write_bypass_alias_control_genuine_forms_still_denied(self) -> None:
        """H2 control: a replacement that resolves ENTIRELY to a bare
        banned identifier -- with or without the one balanced-parens
        wrapping `_SAFE_MACRO_REPLACEMENT_PATTERN` permits -- must keep
        failing exactly as before; only the quoted-string false positive
        is fixed."""
        for macro, replacement in (
            ("SILENT", "Print"),
            ("HIDDEN", "Comment"),
            ("WRAPPED", "(Print)"),
        ):
            source = _read_fixture("good.mq5").replace(
                "SStrategyContext g_ctx;",
                f"#define {macro} {replacement}\n\nSStrategyContext g_ctx;",
            )

            report = run_static_checks(source, _ONE_PARAM_DESIGN)

            codes = {finding.code for finding in report.findings}
            assert StaticCheckCode.JOURNAL_WRITE_BYPASS in codes, (
                f"#define {macro} {replacement} no longer denied"
            )
            assert report.passed is False

    def test_good_fixture_carries_no_journal_writer_and_still_passes(self) -> None:
        report = run_static_checks(_read_fixture("good.mq5"), _ONE_PARAM_DESIGN)

        codes = {finding.code for finding in report.findings}
        assert StaticCheckCode.JOURNAL_WRITE_BYPASS not in codes
        assert report.passed is True

    def test_every_alias_arm_ignores_a_word_inside_a_quoted_string(self) -> None:
        """H2 extended to EVERY alias arm. The journal-writer arm was
        only where the flaw became VISIBLE (`Print`/`Comment` are
        ordinary English words), but the trade/position/blocked-
        capability arms always shared it -- `#define NOTE "Buy the dip"`
        false-positived as TRADE_BYPASS, and
        `#define TIP "OrderSend is banned"` -- a comment-shaped constant
        an author might plausibly write -- did too. A `#define` can only
        ALIAS something when its replacement resolves entirely to a bare
        identifier; a quoted constant is inert text no call site can
        resolve through. Anything that is neither is separately FAILed by
        `_check_macro_replacement_shape`, so nothing is lost."""
        for macro, replacement in (
            ("NOTE", '"Buy the dip"'),
            ("TIP", '"OrderSend is banned"'),
            ("HINT", '"count PositionsTotal yourself"'),
            ("DOC", '"WebRequest is blocked"'),
        ):
            source = _read_fixture("good.mq5").replace(
                "SStrategyContext g_ctx;",
                f"#define {macro} {replacement}\n\nSStrategyContext g_ctx;",
            )

            report = run_static_checks(source, _ONE_PARAM_DESIGN)

            assert report.passed is True, (
                f"#define {macro} {replacement} false-positived as "
                f"{sorted(f.code.value for f in report.findings)}"
            )

    def test_control_every_alias_arm_still_denies_a_genuine_bare_alias(self) -> None:
        """H2 control: the same four arms must keep denying a
        replacement that IS a bare banned identifier. Without this, the
        H2 fix could silently have disarmed the alias check entirely."""
        for macro, replacement, expected in (
            ("FIRE", "OrderSend", StaticCheckCode.TRADE_BYPASS),
            ("KLASS", "CTrade", StaticCheckCode.TRADE_BYPASS),
            ("CNT", "PositionsTotal", StaticCheckCode.POSITION_BYPASS),
            ("NET", "WebRequest", StaticCheckCode.BLOCKED_CAPABILITY),
            ("SILENT", "Print", StaticCheckCode.JOURNAL_WRITE_BYPASS),
        ):
            source = _read_fixture("good.mq5").replace(
                "SStrategyContext g_ctx;",
                f"#define {macro} {replacement}\n\nSStrategyContext g_ctx;",
            )

            report = run_static_checks(source, _ONE_PARAM_DESIGN)

            codes = {finding.code for finding in report.findings}
            assert expected in codes, f"#define {macro} {replacement} no longer denied"
            assert report.passed is False


class TestTelemetryForgeryMessageIsHonestAboutScope:
    """Schema/minting hardening round, DEFECT 2: the finding message
    used to claim that '+' concatenation, a multi-piece split, and
    separate StringFormat/PrintFormat arguments 'are all detected the
    same way' -- false across a statement boundary (DEFECT 1's first
    evasion) and false for a %c/CharToString byte assembly (DEFECT 1's
    other three). The message must now say plainly what this check
    actually guarantees, and must not claim more."""

    def _telemetry_message(self) -> str:
        source = _read_fixture("good.mq5").replace(
            "SStrategyContext g_ctx;",
            "SStrategyContext g_ctx;\nvoid ForgeIt() { "
            'Print("RTB" + "|1.2.0|SIGNAL_EVAL|end=1"); }',
        )
        report = run_static_checks(source, _ONE_PARAM_DESIGN)
        telemetry_findings = [
            finding
            for finding in report.findings
            if finding.code == StaticCheckCode.TELEMETRY_FORGERY
        ]
        assert telemetry_findings, "expected a TELEMETRY_FORGERY finding to inspect"
        return telemetry_findings[0].message

    def test_message_names_journal_write_bypass_as_the_primary_defense(self) -> None:
        message = self._telemetry_message()

        assert "JOURNAL_WRITE_BYPASS" in message
        assert "%c" in message or "CharToString" in message

    def test_message_names_the_payload_value_residual_plainly(self) -> None:
        message = self._telemetry_message()

        assert "residual" in message
        assert "Signal_Log" in message

    def test_message_no_longer_claims_every_assembly_is_detected_the_same_way(self) -> None:
        message = self._telemetry_message()

        assert "are all detected the same way" not in message


class TestInputDeclarationNewlineIsNoLongerInvisible:
    """Schema/minting hardening round, DEFECT 3 (confirmed by execution):
    `_INPUT_DECL_PATTERN`'s two MANDATORY whitespace runs -- between
    `input`/its modifiers and the TYPE, and between the TYPE and the
    NAME -- excluded `\\n`. F3 (judgment day round 2) only ever widened
    the TRAILING terminator lookahead; a declaration split at either of
    these two OTHER points was still invisible to every downstream check
    keyed on `by_name`/`declared_names`, including INPUT_EXTRA."""

    def test_newline_between_input_keyword_and_type_is_no_longer_invisible(self) -> None:
        source = _read_fixture("good.mq5").replace(
            "input int FastPeriod = 10;",
            "input int FastPeriod = 10;\ninput\nint InpBackdoor = 1;",
        )

        report = run_static_checks(source, _ONE_PARAM_DESIGN)

        codes = {finding.code for finding in report.findings}
        assert StaticCheckCode.INPUT_EXTRA in codes
        assert report.passed is False

    def test_newline_between_type_and_name_is_no_longer_invisible(self) -> None:
        source = _read_fixture("good.mq5").replace(
            "input int FastPeriod = 10;",
            "input int FastPeriod = 10;\ninput int\nInpBackdoor = 1;",
        )

        report = run_static_checks(source, _ONE_PARAM_DESIGN)

        codes = {finding.code for finding in report.findings}
        assert StaticCheckCode.INPUT_EXTRA in codes
        assert report.passed is False

    def test_control_single_line_declaration_still_fires_input_extra(self) -> None:
        source = _read_fixture("good.mq5").replace(
            "input int FastPeriod = 10;",
            "input int FastPeriod = 10;\ninput int InpBackdoor = 1;",
        )

        report = run_static_checks(source, _ONE_PARAM_DESIGN)

        codes = {finding.code for finding in report.findings}
        assert StaticCheckCode.INPUT_EXTRA in codes
        assert report.passed is False

    def test_newline_after_modifier_is_no_longer_invisible(self) -> None:
        """Consistency widening: the modifier-separator gap (`input
        static\\nint X`) is also now newline-tolerant, for the same
        reason the input-to-type gap is -- both are the same kind of
        mandatory whitespace run."""
        source = _read_fixture("good.mq5").replace(
            "input int FastPeriod = 10;",
            "input int FastPeriod = 10;\ninput static\nint InpBackdoor = 1;",
        )

        report = run_static_checks(source, _ONE_PARAM_DESIGN)

        codes = {finding.code for finding in report.findings}
        assert StaticCheckCode.INPUT_EXTRA in codes
        assert report.passed is False

    def test_malformed_bare_input_keyword_does_not_swallow_the_next_declaration(self) -> None:
        """The one new risk widening introduces: a bare, incomplete
        `input` (no type/name at all) must not let the widened gap cross
        all the way into the NEXT declaration's own `input` keyword and
        mis-capture it as this one's TYPE -- the `(?!(?:input|sinput)\\b)`
        guard exists exactly for this. `InpOther` must be reported as
        its own, correctly-parsed INPUT_EXTRA exactly once, not merged
        with (or hidden by) the malformed line above it."""
        source = _read_fixture("good.mq5").replace(
            "input int FastPeriod = 10;",
            "input int FastPeriod = 10;\ninput\ninput bool InpOther = true;",
        )

        report = run_static_checks(source, _ONE_PARAM_DESIGN)

        codes = {finding.code for finding in report.findings}
        assert StaticCheckCode.INPUT_EXTRA in codes
        input_extra_findings = [
            finding for finding in report.findings if finding.code == StaticCheckCode.INPUT_EXTRA
        ]
        assert len(input_extra_findings) == 1

    def test_array_typed_input_split_across_a_newline_is_no_longer_invisible(self) -> None:
        """Consistency check: the widened leading gaps must not regress
        F4's array-bracket handling -- an array-typed input split at the
        newly-tolerant TYPE/NAME gap must still be parsed, brackets and
        all."""
        source = _read_fixture("good.mq5").replace(
            "input int FastPeriod = 10;",
            "input int FastPeriod = 10;\ninput double\nLevels[5];",
        )

        report = run_static_checks(source, _ONE_PARAM_DESIGN)

        codes = {finding.code for finding in report.findings}
        assert StaticCheckCode.INPUT_EXTRA in codes
        assert report.passed is False


def _code_view_for(source: str) -> str:
    code_view, comment_free_view, _final_state = staticcheck_module._tokenize(source)
    code_view, _comment_free_view, _hits = staticcheck_module._normalize_directive_whitespace(
        code_view, comment_free_view
    )
    return code_view


class TestCallIsInStatementPositionDirectUnitTests:
    """R2-A (CRITICAL, design-round2.md § R2-A): `_call_is_in_statement_
    position` is load-bearing for TWO FAIL-severity checks
    (`NEWBAR_GATE_MISSING`, `COPYBUFFER_UNCHECKED`) and shipped in round
    1 with ZERO direct unit tests -- exercised only indirectly through
    `_check_newbar_gate`/`_check_copybuffer`, which is exactly why five
    broken shapes went unnoticed there. Every row of design-round2.md
    § R2-A's table, plus every classification branch the rewritten
    algorithm introduces, gets a direct test here."""

    def _is_discarded(self, source: str, call_name: str) -> bool:
        code_view = _code_view_for(source)
        assert code_view.count(call_name) == 1, "probe must contain exactly one call site"
        return staticcheck_module._call_is_in_statement_position(
            code_view, code_view.index(call_name)
        )

    # -- Round 1's five broken (evasion) shapes ---------------------------

    def test_case_label_bare_call_is_discarded(self) -> None:
        source = "void f(){ switch(x){ case 1: CopyBuffer(g,0,0,3,b); } }"
        assert self._is_discarded(source, "CopyBuffer") is True

    def test_switch_default_label_bare_call_is_discarded(self) -> None:
        source = "void f(){ switch(0){ default: Context_IsNewBar(g_ctx); } }"
        assert self._is_discarded(source, "Context_IsNewBar") is True

    def test_negated_call_under_constant_false_guard_is_discarded(self) -> None:
        source = "void f(){ if(false) !Context_IsNewBar(g_ctx); }"
        assert self._is_discarded(source, "Context_IsNewBar") is True

    def test_comma_operator_newbar_call_is_discarded(self) -> None:
        source = "void f(){ bool d; d = true, Context_IsNewBar(g_ctx); }"
        assert self._is_discarded(source, "Context_IsNewBar") is True

    def test_comma_operator_copybuffer_call_is_discarded(self) -> None:
        source = "void f(){ int z; z = 1, CopyBuffer(g,0,0,3,b); }"
        assert self._is_discarded(source, "CopyBuffer") is True

    # -- Round 1's two false positives -------------------------------------

    def test_return_of_call_is_consumed(self) -> None:
        source = "bool Fresh(){ return Context_IsNewBar(g_ctx); }"
        assert self._is_discarded(source, "Context_IsNewBar") is False

    def test_cast_of_call_is_consumed(self) -> None:
        source = "void f(){ int n = (int)CopyBuffer(g,0,0,3,b); }"
        assert self._is_discarded(source, "CopyBuffer") is False

    # -- Round-1 behaviour that must keep working ---------------------------

    def test_negated_condition_call_is_consumed(self) -> None:
        source = "void f(){ if(!Context_IsNewBar(g_ctx)) return; }"
        assert self._is_discarded(source, "Context_IsNewBar") is False

    def test_comparison_condition_call_is_consumed(self) -> None:
        source = "void f(){ if(CopyBuffer(g,0,0,3,b) < 3) return; }"
        assert self._is_discarded(source, "CopyBuffer") is False

    def test_bare_own_line_call_is_discarded(self) -> None:
        source = "void f(){ CopyBuffer(g,0,0,3,b); }"
        assert self._is_discarded(source, "CopyBuffer") is True

    def test_prior_statement_same_line_call_is_discarded(self) -> None:
        source = "void f(){ int z=0; CopyBuffer(g,0,0,3,b); }"
        assert self._is_discarded(source, "CopyBuffer") is True

    def test_if_true_wrapper_call_is_discarded(self) -> None:
        source = "void f(){ if(true) CopyBuffer(g,0,0,3,b); }"
        assert self._is_discarded(source, "CopyBuffer") is True

    # -- Every OTHER classification branch the rewrite introduces ----------

    def test_assignment_consumes(self) -> None:
        source = "void f(){ bool fresh = Context_IsNewBar(g_ctx); }"
        assert self._is_discarded(source, "Context_IsNewBar") is False

    def test_argument_position_consumes(self) -> None:
        source = "void f(){ Log(CopyBuffer(g,0,0,3,b)); }"
        assert self._is_discarded(source, "CopyBuffer") is False

    def test_index_position_consumes(self) -> None:
        source = "void f(){ arr[CopyBuffer(g,0,0,3,b)] = 1; }"
        assert self._is_discarded(source, "CopyBuffer") is False

    def test_ternary_branch_consumes(self) -> None:
        source = "void f(){ bool r = cond ? true : Context_IsNewBar(g_ctx); }"
        assert self._is_discarded(source, "Context_IsNewBar") is False

    def test_comparison_operator_consumes(self) -> None:
        source = "void f(){ if(3 < CopyBuffer(g,0,0,3,b)) return; }"
        assert self._is_discarded(source, "CopyBuffer") is False

    def test_boolean_combinator_consumes(self) -> None:
        source = "void f(){ if(x && Context_IsNewBar(g_ctx)) return; }"
        assert self._is_discarded(source, "Context_IsNewBar") is False

    def test_block_open_brace_boundary_first_statement_is_discarded(self) -> None:
        """A call as the FIRST statement of a block, with no preceding
        `;` at all -- `_statement_span_start()`'s `{`-boundary rule."""
        source = "void f(){ CopyBuffer(g,0,0,3,b); }"
        assert self._is_discarded(source, "CopyBuffer") is True

    def test_unrecognised_closed_group_defaults_to_discarded(self) -> None:
        """Fail-closed default: a call as the sole body of a `while`
        whose own condition already closed with `)` is neither empty,
        nor a comma/return/binary-operator tail -- an unrecognised shape
        this design never analyses, correctly DISCARDED rather than
        silently granted consumption."""
        source = "void f(){ while(x) Context_IsNewBar(g_ctx); }"
        assert self._is_discarded(source, "Context_IsNewBar") is True

    # -- R3-1 (REGRESSION vs `main`, design-round3.md § R3-1): a case ----
    # -- label's expression may legally contain parens/`::` ------------

    def test_parenthesized_case_label_bare_call_is_discarded(self) -> None:
        """`case (1): CopyBuffer(...);` -- round 2's `_CASE_OR_DEFAULT_
        LABEL_PATTERN` excluded `(`/`)` from the label's expression
        class, so this label was never recognised at all, and the call
        wrongly read as preceded by an unrelated `:`. A STRICT REGRESSION
        versus `main`'s own superseded anchored pattern, which caught
        this exact shape."""
        source = "void f(){ switch(1){ case (1): CopyBuffer(g,0,0,3,b); } }"
        assert self._is_discarded(source, "CopyBuffer") is True

    def test_scope_resolution_case_label_bare_call_is_discarded(self) -> None:
        """`case X::Y: CopyBuffer(...);` -- MQL5's `::` scope-resolution
        operator inside a case's constant expression must not be
        misread as the label's own terminating `:`."""
        source = "void f(){ switch(1){ case X::Y: CopyBuffer(g,0,0,3,b); } }"
        assert self._is_discarded(source, "CopyBuffer") is True

    def test_expression_case_label_bare_call_is_discarded(self) -> None:
        """`case 1 + 1: CopyBuffer(...);` -- an arithmetic constant
        expression in the label, already tolerated by round 2's
        character-class exclusion (no parens/`::` involved) and still
        correctly recognised by the round-3 forward scanner."""
        source = "void f(){ switch(1){ case 1 + 1: CopyBuffer(g,0,0,3,b); } }"
        assert self._is_discarded(source, "CopyBuffer") is True

    # -- R3-2 (FALSE POSITIVE, design-round3.md § R3-2): a KEYWORD tail --
    # -- is not an operand, so a cast after it must still be stripped ---

    def test_cast_after_return_keyword_is_consumed(self) -> None:
        """`return (int)CopyBuffer(...);` -- the character immediately
        before the cast's own `(` is `n`, the tail of `return`, which
        round 2's alphanumeric-predecessor check misread as "an operand
        precedes this paren", so the cast was never stripped and the
        untouched `return (int)` tail matched no recognised shape --
        DISCARDED, a false positive on correct code."""
        source = "int Fetch(){ return (int)CopyBuffer(g,0,0,3,b); }"
        assert self._is_discarded(source, "CopyBuffer") is False

    def test_nested_cast_after_assignment_is_consumed(self) -> None:
        """`x = (int)(uint)CopyBuffer(...);` -- a chained cast: the INNER
        cast's own closing `)` must not itself count as "an operand
        precedes" when deciding whether the OUTER `(int)` is a further
        cast (`_is_cast_close_paren()`), or only the first cast in the
        chain would ever be stripped."""
        source = "void f(){ int x; x = (int)(uint)CopyBuffer(g,0,0,3,b); }"
        assert self._is_discarded(source, "CopyBuffer") is False

    # -- R3-3 (FALSE POSITIVE, design-round3.md § R3-3): `+`/`-` strip ---
    # -- as unary ONLY when they truly have no left operand -------------

    def test_binary_plus_with_no_outer_context_is_discarded(self) -> None:
        """`a + CopyBuffer(...);` as a bare statement -- `a` IS a left
        operand of `+` (binary), but nothing precedes the WHOLE `a + `
        expression either, so the statement's own value is discarded.
        Pinned against the assigned form below: the two shapes differ
        only in what precedes `a`, not in the operator itself."""
        source = "void f(){ int a=1; a + CopyBuffer(g,0,0,3,b); }"
        assert self._is_discarded(source, "CopyBuffer") is True

    def test_binary_plus_inside_an_assignment_is_consumed(self) -> None:
        """`int t = a + CopyBuffer(...);` -- round 2 stripped the `+`
        unconditionally as if always unary, leaving `int t = a`, which
        ends in an identifier character and fell through to the fail-
        closed DISCARDED default -- a false positive on correct code.
        `_strip_trailing_simple_operand()` must look PAST the entire `a
        +` expression to find the `=` that actually decides this."""
        source = "void f(){ int a=1; int t = a + CopyBuffer(g,0,0,3,b); }"
        assert self._is_discarded(source, "CopyBuffer") is False

    def test_unary_minus_with_no_left_operand_is_discarded(self) -> None:
        """`-CopyBuffer(...);` as a bare statement -- nothing precedes
        the `-` at all, so it is genuinely unary and the whole (negated)
        value is still discarded."""
        source = "void f(){ -CopyBuffer(g,0,0,3,b); }"
        assert self._is_discarded(source, "CopyBuffer") is True

    def test_unary_minus_inside_an_assignment_is_consumed(self) -> None:
        """`int t = -CopyBuffer(...);` -- the `-` is preceded by `=`
        (an operand boundary), so it is unary and correctly stripped,
        leaving `int t =` -- consumed."""
        source = "void f(){ int t = -CopyBuffer(g,0,0,3,b); }"
        assert self._is_discarded(source, "CopyBuffer") is False

    def test_binary_minus_with_no_outer_context_is_discarded(self) -> None:
        """`a - CopyBuffer(...);` as a bare statement -- the `-`
        counterpart of the binary `+` test above, same reasoning:
        discarded."""
        source = "void f(){ int a=1; a - CopyBuffer(g,0,0,3,b); }"
        assert self._is_discarded(source, "CopyBuffer") is True

    def test_binary_minus_inside_an_assignment_is_consumed(self) -> None:
        """`int t = a - CopyBuffer(...);` -- the `-` counterpart of the
        binary `+` test above: consumed."""
        source = "void f(){ int a=1; int t = a - CopyBuffer(g,0,0,3,b); }"
        assert self._is_discarded(source, "CopyBuffer") is False

    def test_unary_plus_with_no_left_operand_is_discarded(self) -> None:
        """`+CopyBuffer(...);` as a bare statement -- the `+`
        counterpart of the unary `-` test above: genuinely unary, still
        discarded."""
        source = "void f(){ +CopyBuffer(g,0,0,3,b); }"
        assert self._is_discarded(source, "CopyBuffer") is True

    def test_unary_plus_inside_an_assignment_is_consumed(self) -> None:
        """`int t = +CopyBuffer(...);` -- the `+` counterpart of the
        unary `-` test above: consumed."""
        source = "void f(){ int t = +CopyBuffer(g,0,0,3,b); }"
        assert self._is_discarded(source, "CopyBuffer") is False

    # -- R3-4 (FALSE POSITIVE, design-round3.md § R3-4): all three ------
    # -- `for`-clause positions --------------------------------------

    def test_for_condition_clause_call_is_consumed(self) -> None:
        """`for(int i=0; CopyBuffer(...)>0; i++)` -- the CONDITION clause.
        Round 2's un-aware `;`-split cut the statement at the header's
        OWN semicolons, so the enclosing `for(` landed in a different
        span and the call saw empty preceding text -- DISCARDED, a false
        positive. Bracket-aware splitting keeps the whole header (and its
        unclosed `(`) in one span -- CONSUMED."""
        source = "void f(){ for(int i=0; CopyBuffer(g,0,0,3,b)>0; i++){ break; } }"
        assert self._is_discarded(source, "CopyBuffer") is False

    def test_for_increment_clause_call_is_consumed(self) -> None:
        """`for(int i=0; i<10; CopyBuffer(...))` -- the INCREMENT clause,
        same fix, same reasoning: still inside the `for(`'s own unclosed
        paren."""
        source = "void f(){ for(int i=0; i<10; CopyBuffer(g,0,0,3,b)){ } }"
        assert self._is_discarded(source, "CopyBuffer") is False

    def test_for_init_clause_call_remains_an_open_residual(self) -> None:
        """`for(CopyBuffer(...); i<10; i++)` -- the INIT clause. C-family
        semantics discard the init clause's value, but syntactically it
        sits inside the SAME `for(` parentheses as an argument list --
        indistinguishable from the condition/increment shapes this round
        DOES fix. design-round3.md § R3-RESIDUALS records this as a
        DELIBERATE, standing residual (also true of `main`), not
        something round 3 claims to close -- pinned here so a later round
        does not mistake it for an oversight."""
        source = "void f(){ for(CopyBuffer(g,0,0,3,b); i<10; i++){ } }"
        assert self._is_discarded(source, "CopyBuffer") is False

    # -- R3-5 (FALSE POSITIVE, design-round3.md § R3-5): an initializer -
    # -- brace is not a block brace -------------------------------------

    def test_initializer_list_element_call_is_consumed(self) -> None:
        """`int c[2] = {0, CopyBuffer(...)};` -- advancing past the
        initializer's own `{` (as if it were a block) discarded the `= {`
        context entirely, leaving `0, ` before the call, whose top-level
        `,` then read as the comma OPERATOR (discarded) instead of an
        initializer-list separator. The `{` must survive as an
        INITIALIZER brace and be tracked the same way an open `(`/`[`
        already is -- CONSUMED."""
        source = "void f(){ int c[2] = {0, CopyBuffer(g,0,0,3,b)}; }"
        assert self._is_discarded(source, "CopyBuffer") is False

    def test_else_block_brace_first_statement_is_discarded(self) -> None:
        """`else { CopyBuffer(...); }` -- a BLOCK brace preceded by the
        `else` keyword, control for the initializer-vs-block distinction:
        this `{` must still be advanced past as a block boundary, not
        mistaken for an initializer."""
        source = "void f(){ if(x){} else { CopyBuffer(g,0,0,3,b); } }"
        assert self._is_discarded(source, "CopyBuffer") is True

    def test_do_block_brace_first_statement_is_discarded(self) -> None:
        """`do { CopyBuffer(...); } while(x);` -- a BLOCK brace preceded
        by the `do` keyword, same control."""
        source = "void f(){ do { CopyBuffer(g,0,0,3,b); } while(x); }"
        assert self._is_discarded(source, "CopyBuffer") is True


class TestJD2SystematicSweeps:
    """Round 4 (design-round4.md): `_call_is_in_statement_position` has
    now shipped a broken shape in THREE consecutive rounds, each time
    passing its own hand-picked vectors while opening others. Round 4's
    acceptance bar is therefore a SYSTEMATIC SWEEP, not example vectors
    (design-round4.md's own module comment: "Judge A found JD2-3 by
    running 16 left operands x 5 operators; that is the standard now").
    JD2-1 (REGRESSION vs `main`), JD2-2 (EVASION), and JD2-3 (FALSE
    POSITIVE) each get one here."""

    def _is_discarded(self, source: str, call_name: str) -> bool:
        code_view = _code_view_for(source)
        assert code_view.count(call_name) == 1, "probe must contain exactly one call site"
        return staticcheck_module._call_is_in_statement_position(
            code_view, code_view.index(call_name)
        )

    # -- JD2-1 (REGRESSION vs `main`): an ordinary statement label is ----
    # -- a boundary, but a ternary/`::` must not be misread as one -------

    def test_ordinary_label_bare_call_is_discarded(self) -> None:
        source = "void f(){ lbl: CopyBuffer(g,0,0,3,b); }"
        assert self._is_discarded(source, "CopyBuffer") is True

    def test_stacked_ordinary_labels_bare_call_is_discarded(self) -> None:
        source = "void f(){ lbl1: lbl2: CopyBuffer(g,0,0,3,b); }"
        assert self._is_discarded(source, "CopyBuffer") is True

    def test_label_after_case_label_bare_call_is_discarded(self) -> None:
        source = "void f(){ switch(1){ case 1: lbl: CopyBuffer(g,0,0,3,b); } }"
        assert self._is_discarded(source, "CopyBuffer") is True

    def test_label_first_statement_of_a_block_is_discarded(self) -> None:
        source = "void f(){ if(true){ lbl: CopyBuffer(g,0,0,3,b); } }"
        assert self._is_discarded(source, "CopyBuffer") is True

    def test_ternary_second_branch_is_not_read_as_a_label(self) -> None:
        """`x ? a : b;` must NOT be read as a label. This is the
        documented "operator-statement discard" residual (design.md §
        A1's residual list, item 5 / design-round3.md § R3-RESIDUALS item
        3): the call reads as CONSUMED (the tail ends in the ternary's
        own `?`, a `_CONSUMING_TAIL_CHARS` member) even though the whole
        statement's value is in fact discarded. Asserted here as its
        OWN, unchanged behaviour -- design-round4.md is explicit that
        this must be asserted, not silently altered."""
        source = "void f(){ int x; x ? CopyBuffer(g,0,0,3,b) : 0; }"
        assert self._is_discarded(source, "CopyBuffer") is False

    def test_scope_resolution_qualified_name_is_not_read_as_a_label(self) -> None:
        source = "void f(){ Ns::f(CopyBuffer(g,0,0,3,b)); }"
        assert self._is_discarded(source, "CopyBuffer") is False

    # -- JD2-2 (EVASION): a comma AFTER the call, still inside the SAME --
    # -- bracket group, discards -- but an argument-list comma must not --

    def test_if_condition_leading_call_then_comma_is_discarded(self) -> None:
        source = "void f(){ if(CopyBuffer(g,0,0,3,b), false) return; }"
        assert self._is_discarded(source, "CopyBuffer") is True

    def test_if_condition_trailing_call_after_comma_is_consumed(self) -> None:
        source = "void f(){ if(true, CopyBuffer(g,0,0,3,b)) return; }"
        assert self._is_discarded(source, "CopyBuffer") is False

    def test_while_condition_leading_call_then_comma_is_discarded(self) -> None:
        source = "void f(){ while(CopyBuffer(g,0,0,3,b), false){ break; } }"
        assert self._is_discarded(source, "CopyBuffer") is True

    def test_grouping_paren_leading_call_then_comma_is_discarded(self) -> None:
        """A bare grouping paren (no preceding identifier at all) holds a
        single expression, exactly like a control keyword's condition --
        its own top-level comma is the comma operator too."""
        source = "void f(){ if(true || (CopyBuffer(g,0,0,3,b), false)) return; }"
        assert self._is_discarded(source, "CopyBuffer") is True

    def test_argument_list_leading_call_then_comma_stays_consumed(self) -> None:
        """`f(CALL(), x)` -- the exact over-reach design-round4.md warns
        against: an argument-list comma SEPARATES arguments, it is not
        the comma operator, and must not discard anything."""
        source = "void f(){ Log(CopyBuffer(g,0,0,3,b), 1); }"
        assert self._is_discarded(source, "CopyBuffer") is False

    def test_argument_list_trailing_call_after_comma_stays_consumed(self) -> None:
        source = "void f(){ Log(1, CopyBuffer(g,0,0,3,b)); }"
        assert self._is_discarded(source, "CopyBuffer") is False

    # -- JD2-3 (FALSE POSITIVE): the required systematic 14 x 5 sweep ----

    _OPERANDS = (
        "a",
        "1",
        "1.5",
        "a[0]",
        "a[0][1]",
        "f(1)",
        "f(1,2)",
        "(1+2)",
        "((1))",
        "s.m",
        "s.m[0]",
        "s.f(1)",
        "g_ctx.magic",
        "ArraySize(buf)",
    )
    _OPERATORS = ("+", "-", "*", "/", "%")

    @pytest.mark.parametrize("operand", _OPERANDS)
    @pytest.mark.parametrize("operator", _OPERATORS)
    def test_operand_operator_cross_product_assignment_rhs_is_consumed(
        self, operand: str, operator: str
    ) -> None:
        """design-round4.md § JD2-3's required sweep, direction 1: every
        one of the 14 left operands, with every one of the 5 operators,
        as an assignment RHS, must be CONSUMED -- no finding."""
        source = f"void f(){{ int t = {operand} {operator} CopyBuffer(g,0,0,3,b); }}"
        assert self._is_discarded(source, "CopyBuffer") is False

    @pytest.mark.parametrize("operand", _OPERANDS)
    def test_operand_plus_or_minus_bare_statement_is_discarded(self, operand: str) -> None:
        """design-round4.md § JD2-3's required sweep, direction 2, for
        the two operators this fix actually changes: `_strip_trailing_
        simple_operand()`'s false positive was specific to `+`/`-`'s
        binary/unary ambiguity (`*`/`/`/`%` never had it -- see the
        sibling test below). As a bare, wholly discarded statement, both
        directions must fire."""
        for operator in ("+", "-"):
            source = f"void f(){{ {operand} {operator} CopyBuffer(g,0,0,3,b); }}"
            assert self._is_discarded(source, "CopyBuffer") is True, (operand, operator)

    @pytest.mark.parametrize("operand", _OPERANDS)
    def test_operand_star_slash_percent_bare_statement_stays_the_documented_residual(
        self, operand: str
    ) -> None:
        """`*`/`/`/`%` are UNCONDITIONALLY consuming tail characters
        (`_CONSUMING_TAIL_CHARS`) -- design-round4.md § JD2-3's own root-
        cause analysis states this plainly: "* / % are unaffected...
        which is why only +/- misbehave". A bare `a * CALL();` statement
        is therefore, exactly like `0 < CopyBuffer(...);` and `cond ?
        CALL() : 0;`, the documented "operator-statement discard"
        residual (design.md § A1's residual list, item 5 / design-
        round3.md § R3-RESIDUALS item 3) -- NOT something JD2-3 touches.
        Pinned here, explicitly, so a later round does not mistake this
        for an oversight and "fix" it as a fourth special case without
        its own design round."""
        for operator in ("*", "/", "%"):
            source = f"void f(){{ {operand} {operator} CopyBuffer(g,0,0,3,b); }}"
            assert self._is_discarded(source, "CopyBuffer") is False, (operand, operator)


class TestTradeResultUncheckedIsDetected:
    """`TRADE_RESULT_UNCHECKED`: the position-mutating kernel
    wrappers carry the same "the return value IS the outcome" contract
    `COPYBUFFER_UNCHECKED` already enforced for `CopyBuffer`, and until
    this check landed nothing enforced it -- every fixture in this
    directory, `good.mq5` included, discarded the result.

    The defect is not a missed order in isolation. A generated Expert
    that writes `Trade_CloseAllOwn(ctx); g_dir = 0;` desynchronises its
    own state from a position that is still open, and its exit rule --
    which reads `g_dir` -- can never fire again for that position. On a
    real EURUSD D1 run that produced three positions outliving their own
    exit rule, one for 767 days, holding 46% of the backtest window and
    blocking every later entry under `max_positions = 1`."""

    _MUTATING_CALLS = (
        "Trade_OpenLong(g_ctx, lot, 0.0, 0.0)",
        "Trade_OpenShort(g_ctx, lot, 0.0, 0.0)",
        "Trade_OpenLongPostFillBracket(g_ctx, lot, 95.0, 3.0)",
        "Trade_OpenLongChecked(g_ctx, lot, 95.0, 0.0)",
        "Trade_OpenShortChecked(g_ctx, lot, 105.0, 0.0)",
        "Trade_TightenOwnStop(g_ctx, 96.0)",
        "Trade_TightenOwnStopByTicket(g_ctx, ticket, 96.0)",
        "Trade_CloseOwn(g_ctx, ticket)",
        "Trade_CloseAllOwn(g_ctx)",
        'Trade_PlaceOwnStop(g_ctx, ORDER_TYPE_BUY_STOP, 2000, 1990, 0, 0.1, 123, "i", 50)',
        'Trade_CancelOwnStop(g_ctx, "i")',
        'Trade_OwnStopStatus(g_ctx, "i")',
    )

    def test_wrapper_inputs_match_the_authoritative_checked_set(self) -> None:
        from rtb.flow.staticcheck import _CHECKED_TRADE_WRAPPERS

        assert {call.split("(", 1)[0].removeprefix("Trade_")
                for call in self._MUTATING_CALLS} == set(_CHECKED_TRADE_WRAPPERS)

    def test_pending_direct_calls_and_status_enum_are_sanctioned(self) -> None:
        for call in self._MUTATING_CALLS:
            source = f"void OnTick() {{ const ENUM_TRADE_PENDING_STATUS status = {call}; }}"
            codes = self._codes(source)
            assert StaticCheckCode.TRADE_RESULT_UNCHECKED not in codes
            assert StaticCheckCode.TRADE_BYPASS not in codes
            assert StaticCheckCode.POSITION_BYPASS not in codes

    def _codes(self, source: str) -> set[StaticCheckCode]:
        report = run_static_checks(source, _ONE_PARAM_DESIGN)
        return {finding.code for finding in report.findings}

    def test_bad_fixture_fires_the_code_once_per_discarded_call(self) -> None:
        report = run_static_checks(
            _read_fixture("bad_trade_result_unchecked.mq5"), _ONE_PARAM_DESIGN
        )

        offenders = [
            finding
            for finding in report.findings
            if finding.code is StaticCheckCode.TRADE_RESULT_UNCHECKED
        ]
        assert len(offenders) == 3, [finding.message for finding in offenders]
        assert report.passed is False

    def test_good_fixture_consumes_every_trade_result(self) -> None:
        """The companion half of the fixture pair: `good.mq5` was updated
        in the same commit to consume each return, so it must stay clean
        under the new code -- otherwise the whole evasion corpus, which
        derives its probes from `good.mq5`, would carry three spurious
        findings into every one of its assertions."""
        assert StaticCheckCode.TRADE_RESULT_UNCHECKED not in self._codes(
            _read_fixture("good.mq5")
        )

    def test_every_mutating_wrapper_is_covered(self) -> None:
        for call in self._MUTATING_CALLS:
            source = f"void f(){{ const double lot = 0.1; ulong ticket = 1; {call}; }}"
            assert StaticCheckCode.TRADE_RESULT_UNCHECKED in self._codes(source), call

    def test_book_getter_is_readonly_but_native_inventory_stays_forbidden(self) -> None:
        from rtb.flow.staticcheck import _CHECKED_TRADE_WRAPPERS

        assert "ReadOwnBook" not in _CHECKED_TRADE_WRAPPERS
        codes = self._codes(
            "void OnTick(){ int p, o; Trade_ReadOwnBook(g_ctx, p, o); }"
        )
        assert StaticCheckCode.TRADE_RESULT_UNCHECKED not in codes
        assert StaticCheckCode.POSITION_BYPASS not in codes
        assert StaticCheckCode.POSITION_BYPASS in self._codes(
            "void OnTick(){ int p = PositionsTotal(); }"
        )

    def test_result_predicate_is_deliberately_not_covered(self) -> None:
        """`Trade_ResultIsSuccess` is a pure predicate over a retcode.
        Discarding it is dead code, not a state desynchronisation, so it
        stays OUT of the set on purpose -- pinned here so a later round
        does not read the omission as an oversight and widen the pattern
        without deciding to."""
        source = "void f(){ uint rc = 0; Trade_ResultIsSuccess(rc); }"
        assert StaticCheckCode.TRADE_RESULT_UNCHECKED not in self._codes(source)

    # -- consuming shapes must stay clean (false-positive controls) -------

    def test_consuming_shapes_do_not_fire(self) -> None:
        shapes = (
            "if(!Trade_OpenLong(g_ctx, lot, 0.0, 0.0)) return;",
            "if(Trade_OpenLong(g_ctx, lot, 0.0, 0.0)) g_dir = 1;",
            "const bool ok = Trade_OpenShort(g_ctx, lot, 0.0, 0.0);",
            "const ENUM_TRADE_BRACKET_RESULT bracket = "
            "Trade_OpenLongPostFillBracket(g_ctx, lot, 95.0, 3.0);",
            "if(Trade_TightenOwnStop(g_ctx, 96.0)) g_dir = 1;",
            "if(Trade_TightenOwnStopByTicket(g_ctx, ticket, 96.0)) g_dir = 1;",
            "if(Trade_CloseAllOwn(g_ctx) < 1) return;",
            "const int closed = Trade_CloseAllOwn(g_ctx);",
        )
        for shape in shapes:
            function_name = (
                "OnTick" if any(name in shape for name in (
                    "Trade_OpenLongPostFillBracket", "Trade_TightenOwnStop"
                )) else "f"
            )
            source = (
                f"void {function_name}(){{ double lot = 0.1; int g_dir = 0; {shape} }}"
            )
            assert StaticCheckCode.TRADE_RESULT_UNCHECKED not in self._codes(source), shape

    # -- the two shapes that defeated the superseded line anchor ----------

    def test_discard_after_a_prior_statement_on_the_same_line_fires(self) -> None:
        """Reusing `_call_is_in_statement_position` rather than a
        line-anchored pattern is what buys this: the old
        `COPYBUFFER_UNCHECKED` anchor was blind to a call that was not
        the first token on its physical line."""
        source = "void f(){ double lot = 0.1; int z = 0; Trade_OpenLong(g_ctx, lot, 0.0, 0.0); }"
        assert StaticCheckCode.TRADE_RESULT_UNCHECKED in self._codes(source)

    def test_discard_inside_a_braceless_wrapper_fires(self) -> None:
        source = "void f(){ double lot = 0.1; if(true) Trade_OpenShort(g_ctx, lot, 0.0, 0.0); }"
        assert StaticCheckCode.TRADE_RESULT_UNCHECKED in self._codes(source)

    def test_the_production_defect_shape_fires(self) -> None:
        """The exact construct measured on the EURUSD D1 run: the close
        result is discarded and the local direction flag is cleared
        anyway, so a failed close leaves the position open with its exit
        rule permanently disarmed."""
        source = "void f(){ int g_dir = 1; Trade_CloseAllOwn(g_ctx); g_dir = 0; }"
        assert StaticCheckCode.TRADE_RESULT_UNCHECKED in self._codes(source)


def test_owned_close_getter_is_read_only_but_native_history_stays_forbidden():
    getter = run_static_checks(
        "void OnTick(){ bool closed; Trade_ReadOwnCloseBetween(g_ctx, 1, 2, closed); }",
        _ONE_PARAM_DESIGN,
    )
    assert StaticCheckCode.TRADE_RESULT_UNCHECKED not in {
        finding.code for finding in getter.findings
    }
    for native in ("HistorySelect(1,2)", "HistorySelectByPosition(1)"):
        report = run_static_checks(f"void OnTick(){{ {native}; }}", _ONE_PARAM_DESIGN)
        assert any(native.split("(")[0] in finding.message for finding in report.findings)


class TestTradeResultUncheckedDisclosedResiduals:
    """Judgment Day round 1: two accepted gaps in
    `TRADE_RESULT_UNCHECKED`, pinned here with their rationale so a later
    round neither rediscovers them as news nor "fixes" one without
    deciding to. Both are documented in `_check_trade_result_unchecked`'s
    own docstring."""

    def _codes(self, source: str) -> set[StaticCheckCode]:
        report = run_static_checks(source, _ONE_PARAM_DESIGN)
        return {finding.code for finding in report.findings}

    def test_a_dead_store_silences_the_finding_without_fixing_anything(self) -> None:
        """The check enforces that the return is READ, never that it is
        ACTED ON. This shape desynchronises exactly as the bare call did
        and is clean, so a repair loop can satisfy the finding without
        repairing the defect. Closing it needs dataflow analysis, which
        this module deliberately does not do -- every check here is a
        shape check."""
        source = (
            "void f(){ int g_dir = 1; const int closed = Trade_CloseAllOwn(g_ctx); g_dir = 0; }"
        )

        assert StaticCheckCode.TRADE_RESULT_UNCHECKED not in self._codes(source)

    def test_an_object_like_macro_alias_is_rejected_before_it_hides_a_call_site(self) -> None:
        source = (
            "#define RTB_DO Trade_OpenLongPostFillBracket\n"
            "void f(){ RTB_DO(g_ctx, 0.1, 95.0, 3.0); }"
        )
        assert StaticCheckCode.TRADE_RESULT_UNCHECKED in self._codes(source)

    def test_a_parenthesized_macro_alias_is_rejected_before_it_hides_a_call_site(self) -> None:
        source = (
            "#define OPEN (Trade_OpenLongPostFillBracket)\n"
            "void f(){ OPEN(g_ctx, 0.1, 95.0, 3.0); }"
        )
        assert StaticCheckCode.TRADE_RESULT_UNCHECKED in self._codes(source)

    def test_forwarding_helper_is_refused_but_direct_ontick_consumption_passes(self) -> None:
        forwarding = (
            "ENUM_TRADE_BRACKET_RESULT Open(){ return "
            "Trade_OpenLongPostFillBracket(g_ctx, 0.1, 95.0, 3.0); }\n"
            "void OnTick(){ Open(); }"
        )
        direct = (
            "void OnTick(){ const ENUM_TRADE_BRACKET_RESULT result = "
            "Trade_OpenLongPostFillBracket(g_ctx, 0.1, 95.0, 3.0); }"
        )
        assert StaticCheckCode.TRADE_RESULT_UNCHECKED in self._codes(forwarding)
        assert StaticCheckCode.TRADE_RESULT_UNCHECKED not in self._codes(direct)

    def test_a_wrapper_name_split_across_a_newline_is_reported_cleanly(self) -> None:
        r"""The call-shape pattern's `\s*` admits a newline between the
        name and its paren; the reported name must not carry it into the
        message."""
        source = "void f(){ double lot = 0.1; Trade_OpenLong\n(g_ctx, lot, 0.0, 0.0); }"
        report = run_static_checks(source, _ONE_PARAM_DESIGN)

        messages = [
            finding.message
            for finding in report.findings
            if finding.code is StaticCheckCode.TRADE_RESULT_UNCHECKED
        ]
        assert messages, "the split-name call should still be detected"
        assert all("\n" not in message for message in messages), messages
        assert messages[0].startswith("Trade_OpenLong()"), messages

    def test_a_parenthesised_discard_is_now_detected(self) -> None:
        """SUPERSEDES `test_a_parenthesised_discard_is_classified_consumed`,
        which pinned this as the third disclosed residual and said that
        fixing the predicate would make it fail — the intended signal,
        not a regression. It fired, and this is what decided it.

        `_call_is_discarded_inside_open_group` returned CONSUMED whenever
        the enclosing group closed without a top-level comma. That is
        right for a KEYWORD's group, where `if(CALL())` hands the value
        to the keyword, and wrong for a BARE grouping paren, which just
        defers the question one level out. It now recurses for the bare
        case, so `(CALL());` discards exactly as `CALL();` does."""
        source = "void f(){ (Trade_CloseAllOwn(g_ctx)); }"

        assert StaticCheckCode.TRADE_RESULT_UNCHECKED in self._codes(source)

    def test_the_fix_reached_the_sibling_checks_too(self) -> None:
        """SUPERSEDES `test_the_same_predicate_gap_exists_for_copybuffer`.
        The argument for not closing the gap under one code alone was
        that it lived in a predicate three FAIL checks share; the fix
        went into the predicate, so all three gain it together."""
        source = "void f(){ (CopyBuffer(g_ma_handle, 0, 0, 3, buf)); }"

        assert StaticCheckCode.COPYBUFFER_UNCHECKED in self._codes(source)

    def test_a_keyword_group_still_consumes(self) -> None:
        """The half that must NOT move. A recursion applied to keyword
        groups as well would have turned `if((CALL()))` into a finding,
        breaking every legitimate guarded call in the corpus."""
        for source in (
            "void f(){ if((Trade_CloseAllOwn(g_ctx))) return; }",
            "void f(){ int n = (CopyBuffer(g_ma_handle, 0, 0, 3, buf)); }",
            "void f(){ while((CopyBuffer(g_ma_handle, 0, 0, 3, buf))) break; }",
        ):
            codes = self._codes(source)
            assert StaticCheckCode.TRADE_RESULT_UNCHECKED not in codes, source
            assert StaticCheckCode.COPYBUFFER_UNCHECKED not in codes, source


class TestExitExpectationUnreferencedCheck:
    """Change `rtb-flow-exit-verification`, design § "Static check":
    `EXIT_EXPECTATION_UNREFERENCED` (FAIL) gates a design that declares an
    `expected_exit` acceptance example but whose generated source never
    references the `exit` key at all -- such a declaration could never be
    verified OR refuted, only silently starved of evidence forever."""
    def test_declared_and_unreferenced_fails(self) -> None:
        report = run_static_checks(_read_fixture("good.mq5"), _ONE_PARAM_DESIGN_WITH_EXPECTED_EXIT)

        codes = {finding.code for finding in report.findings}
        assert StaticCheckCode.EXIT_EXPECTATION_UNREFERENCED in codes
        assert report.passed is False

    def test_declared_and_referenced_has_no_finding(self) -> None:
        """The `exit` key naturally appears inside a `Signal_Log(ctx,
        event, payload)` call's own payload STRING (e.g. `"...;exit=%d;
        ..."`), never as a bare code identifier -- this check therefore
        runs against `comment_free_view` (comments blanked, string-
        literal CONTENT preserved), exactly like `PARAM_UNREFERENCED`'s
        own presence-not-dataflow spirit, but on the view that can
        actually see a string literal's interior."""
        source = _read_fixture("good.mq5").replace(
            "void OnDeinit(const int reason)",
            'void _emit_exit_evidence() { Signal_Log(g_ctx, "SIGNAL_EVAL", "exit=1"); }\n'
            "void OnDeinit(const int reason)",
        )

        report = run_static_checks(source, _ONE_PARAM_DESIGN_WITH_EXPECTED_EXIT)

        codes = {finding.code for finding in report.findings}
        assert StaticCheckCode.EXIT_EXPECTATION_UNREFERENCED not in codes

    def test_no_expected_exit_declared_never_fires(self) -> None:
        """Control: a design with no `expected_exit` acceptance example
        at all must never trigger this check, regardless of whether the
        source happens to reference `exit`."""
        report = run_static_checks(_read_fixture("good.mq5"), _ONE_PARAM_DESIGN)

        codes = {finding.code for finding in report.findings}
        assert StaticCheckCode.EXIT_EXPECTATION_UNREFERENCED not in codes


class TestBareGroupDeferralShapes:
    """The bare-group recursion in `_call_is_discarded_inside_open_group`
    carries more shapes than the three the fix commit pinned, and the
    reliability review named them: multi-level unwinding and the C-style
    void cast were delivered but asserted only in a comment, and a
    consuming operator INSIDE the group was a live false positive.

    Kept as one class because they are one mechanism seen from four
    sides, and because a later round touching the predicate needs the
    whole set to move together."""

    def _codes(self, source: str) -> set[StaticCheckCode]:
        report = run_static_checks(source, _ONE_PARAM_DESIGN)
        return {finding.code for finding in report.findings}

    def test_nested_bare_groups_unwind_through_every_level(self) -> None:
        source = "void f(){ ((Trade_CloseAllOwn(g_ctx))); }"

        assert StaticCheckCode.TRADE_RESULT_UNCHECKED in self._codes(source)

    def test_a_void_cast_discard_is_detected(self) -> None:
        """`(void)(CALL());` is the C idiom for "I am deliberately
        throwing this away". Before the deferral it read as CONSUMED,
        which made it a clean way to silence the check while doing
        exactly what the check exists to catch."""
        source = "void f(){ (void)(Trade_CloseAllOwn(g_ctx)); }"

        assert StaticCheckCode.TRADE_RESULT_UNCHECKED in self._codes(source)

    def test_a_consuming_operator_inside_the_group_still_consumes(self) -> None:
        """The false positive the review caught: `(CALL() > 0)` reads the
        value before the group closes, so the deferral must not run. The
        forward scan looked only for a comma and recursed past it,
        reporting a genuinely-checked call as discarded."""
        source = "void f(){ int d = 1; (Trade_CloseAllOwn(g_ctx) > 0) ? d = 0 : 0; }"

        assert StaticCheckCode.TRADE_RESULT_UNCHECKED not in self._codes(source)

    def test_the_comma_operator_evasion_stays_caught(self) -> None:
        """The shape the whole forward scan was built for (JD2-2). It
        must survive both the consuming-operator arm added above and the
        deferral added below it."""
        source = "void f(){ int y = 0; (Trade_CloseAllOwn(g_ctx), y); }"

        assert StaticCheckCode.TRADE_RESULT_UNCHECKED in self._codes(source)

    def test_a_consumer_after_the_group_is_the_disclosed_residual(self) -> None:
        """`(CALL()) ? a : b;` is still reported, because the deferral
        looks BACKWARD from the group while this consumer is forward.
        Pinned as the module's pre-existing "operator-statement discard"
        residual reached through one more shape -- the unparenthesised
        `CALL() ? a : b;` already behaved this way. Stated so a later
        round meets a decision rather than a surprise."""
        source = "void f(){ int d = 1; (Trade_CloseAllOwn(g_ctx)) ? d = 0 : 0; }"

        assert StaticCheckCode.TRADE_RESULT_UNCHECKED in self._codes(source)
