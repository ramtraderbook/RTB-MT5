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
