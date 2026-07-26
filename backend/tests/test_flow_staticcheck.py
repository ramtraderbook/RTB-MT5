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
        report = run_static_checks(
            _read_fixture("good_series_access_only.mq5"), _ONE_PARAM_DESIGN
        )

        codes = {finding.code for finding in report.findings}
        assert StaticCheckCode.HANDLE_NOT_RELEASED not in codes
        assert report.passed is True

    def test_pending_order_bypass(self) -> None:
        """task 2 remediation: CTrade's pending-order methods
        (BuyLimit/SellStop/...) are in the fragment-assembled deny set
        too, not just the market Buy()/Sell() methods."""
        report = run_static_checks(
            _read_fixture("bad_pending_order_bypass.mq5"), _ONE_PARAM_DESIGN
        )

        codes = {finding.code for finding in report.findings}
        assert codes == {StaticCheckCode.TRADE_BYPASS, StaticCheckCode.EXTRA_INCLUDE}

    def test_define_alias_bypass(self) -> None:
        """task 3 remediation: a `#define` macro aliasing a real
        trade-mutation native must be caught at the directive itself,
        even though the alias's OWN name never spells a forbidden call
        shape anywhere it is used."""
        report = run_static_checks(
            _read_fixture("bad_define_alias_bypass.mq5"), _ONE_PARAM_DESIGN
        )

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
        assert not offending, (
            f"staticcheck.py contains forbidden literal shape(s): {offending}"
        )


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
        source = _read_fixture("good.mq5").replace(
            "SStrategyContext g_ctx;",
            f"#define ALIAS_SEND \\\n   {native}\n#define WINDOW 14\n\nSStrategyContext g_ctx;",
        ).replace(
            '#include "../Include/RTB/SignalLogger.mqh"',
            '#include "../Include/RTB/SignalLogger.mqh"\n#include "evil.mqh"',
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
        source = _read_fixture("good.mq5").replace(
            '#include "../Include/RTB/StrategyContext.mqh"',
            '#if 0\n#include "../Include/RTB/StrategyContext.mqh"',
        ).replace(
            '#include "../Include/RTB/SignalLogger.mqh"',
            '#include "../Include/RTB/SignalLogger.mqh"\n#endif',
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
            "#property version   \"1.00\"",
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

    @pytest.mark.parametrize(
        "replacement", ["(10.0)", "(3)", "(-2.5)", "(FastPeriod)", '("rtb")']
    )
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
    def test_unbalanced_or_compound_replacements_are_still_rejected(
        self, replacement: str
    ) -> None:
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
