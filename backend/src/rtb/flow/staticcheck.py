"""Static validator, validation B (change `rtb-flow-generation-front`,
Slice 2, design § "Static Validator (validation B) — check list").

`run_static_checks(source, design)` is a PURE, no-IO analyzer of one
generated `Experts/<strategy_id>.mq5` TEXT — findings are DATA
(`StaticCheckReport`/`StaticFinding`), fed back into
`rtb.flow.generation.run_generation_loop()`'s repair loop as
`StageFeedback`, never exceptions. The kernel (`backend/mql5/kernel/`)
is hash-pinned by the generation loop and is deliberately EXCLUDED from
this scan — its own `CTrade`/`PositionGet*` use is audited once, not
re-scanned on every generated candidate.

## CRITICAL — forbidden-literal avoidance (design § "CRITICAL")

`backend/tests/test_permissions.py`'s whole-tree structural source scan
walks every `.py` file under `backend/src/rtb` for a short, fixed list
of MT5 trade-mutation call/attribute shapes (see that module's own
docstring for the exact list). This module's OWN job is to detect
exactly those shapes inside GENERATED MQL5 text — but it must never
itself SPELL one of those literal tokens as an adjacent substring
anywhere in its own source (code, comment, OR docstring), or it would
trip the very gate it lives under.

Two mechanisms, both mandatory (design § "CRITICAL"):

1. **Allowlist inversion first.** The kernel's audited trade-management
   entry points (`Trade_OpenLong`/`Trade_OpenShort`/`Trade_OpenLongPostFillBracket`/
   `Trade_TightenOwnStop`/`Trade_TightenOwnStopByTicket`/
   `Trade_PlaceOwnStop`/`Trade_CancelOwnStop`/
   `Trade_OwnStopStatus`/`Trade_CloseOwn`/`Trade_CloseAllOwn`/`Trade_ResultIsSuccess`,
   `backend/mql5/kernel/TradeManagement.mqh`) are the ONLY sanctioned way
   generated logic may touch a position. `_TRADE_BYPASS_PATTERN` below
   never mentions those names as something to ALLOW — it
   only ever matches the OTHER (bypass) shapes, so a generated `.mq5`
   that never calls anything outside the audited kernel wrappers produces
   zero `TRADE_BYPASS` findings without this module needing any positive
   allowlist regex at all.
2. **Fragment-assembled deny patterns.** Every MQL5 native/CTrade-method
   name this module searches GENERATED TEXT for is assembled at import
   time by concatenating fragments — none of which is itself a
   forbidden token (e.g. two short fragments concatenate into the CTrade
   buy-side method name, never spelled as one adjacent literal anywhere
   in this file's own source). Fragments are never passed to
   `getattr`/`__import__`. This docstring, and every other comment/
   string in this module, also never spells a forbidden call shape (the
   Slice-1 docstring lesson — design § "CRITICAL"). Every fragment set
   added for `#define`-alias detection (`_check_define_alias`) and the
   broadened pending/position-method deny set follows this exact same
   discipline — no exceptions for "new" detection code.

## Defense-in-depth, not a sandbox

This module is TEXT-BASED static analysis over one generated `.mq5`
file. It cannot be, and does not claim to be, a COMPLETE adversarial
guarantee against every possible obfuscation a sufficiently adversarial
generator might attempt. It is one layer among several: MetaEditor
compile, THIS static check, the smoke backtest, and — the actual
structural backstop — the fact that generated code only ever runs
against a `research`-mode terminal (never `audit_readonly` or a real
account), per this codebase's root safety invariant. None of those
other layers is optional just because this one exists.

Where a construct cannot be RESOLVED soundly by text analysis, this
module's consistent answer is to BAN the construct rather than to
approximate a preprocessor and hope. Several such bans exist, each
closing a vector that was demonstrated to pass every other check:

- `_check_function_macro_define` — a function-like `#define NAME(...)`
  can wrap any call shape behind a call site that never spells it. A
  regex cannot expand one the way a real C preprocessor would.
- `_check_macro_replacement_shape` — an object-like `#define` whose
  replacement is not a constant or a single identifier. A replacement
  carrying punctuation (`#define LP (`) is pasted back into a real call
  site that the call-shape patterns, which require the parenthesis to
  follow the name directly, never match.
- `_check_line_continuation` — a backslash line-splice, which joins two
  physical lines before any line-oriented pattern here reads them. It
  can split a forbidden identifier in half or carry a `#define`
  replacement onto a line the directive scan never sees. The same ban
  also catches a splice hiding INSIDE a `//` line comment (audit finding
  G4.3): the preprocessor still joins the lines before it recognises
  `//` at all, so `_tokenize` preserves that one backslash instead of
  blanking it, letting this same check catch it too.
- `_check_kernel_includes` — any `#include` beyond the five audited
  kernel headers, at the exact canonical path. A generated project is
  ONE statically-analysed translation unit; a second file would reach
  the compiler unexamined, and a same-NAMED file at a different path
  would shadow the hash-pinned kernel (MQL5 resolves a quoted include
  against the including file's own directory first). Extended (audit
  finding G1.3) to ban a macro-indirected `#include HELPER` outright too
  — a text scanner cannot resolve what `HELPER` will expand to.
- `_normalize_directive_whitespace` (audit finding G1.1, narrowed by
  F2 -- judgment day round 2) — a directive preceded by `\f`/`\v`/a
  BOM/another Unicode space-or-format character is REAL whitespace to a
  C-family preprocessor and was invisible to every anchored
  `^[ \t]*#...` pattern here. Rather than enumerate every character a
  real lexer might treat as insignificant, this pass (run AFTER
  `_tokenize`, restricted to lines whose first real token is a `#`)
  normalizes every such character to a plain space (one-for-one, so no
  offset shifts) and reports having done so as a FAIL finding.
- `_check_unterminated_literal` (audit finding G1.2) — `_tokenize`
  ending the file still inside a string/char literal or a block comment
  blanks everything from the opening delimiter to EOF, hiding the whole
  remainder of the file from every call-shape check; this is reported
  rather than silently accepted.

The last of those is reinforced structurally rather than only textually:
`rtb.flow.authoring.write_project_file()` refuses to author anything but
a `.mq5`, so the second file a smuggled `#include` would need cannot be
written into the workspace in the first place.

`backend/tests/test_flow_staticcheck.py` carries the required
regression proof: this module's own source is scan-clean, AND the
assembled patterns genuinely match the bad MQL5 fixtures under
`backend/tests/fixtures/mql5/` (proving the fragment assembly is
correct, not vacuous).
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from enum import StrEnum

from rtb.flow.models import EvaluationTiming, ParameterType, StrategyDesign
from rtb.flow.validator import RESERVED_INPUT_NAMES
from rtb.tester.attestation import TickAttestationError, parse_mql_dependency_plan

__all__ = [
    "StaticCheckCode",
    "StaticCheckReport",
    "StaticFinding",
    "StaticSeverity",
    "run_static_checks",
]


class StaticCheckCode(StrEnum):
    """Every finding code `run_static_checks()` can produce (design §
    "Static Validator", check-list table)."""

    KERNEL_INCLUDE_MISSING = "KERNEL_INCLUDE_MISSING"
    EXTRA_INCLUDE = "EXTRA_INCLUDE"
    CONDITIONAL_COMPILATION = "CONDITIONAL_COMPILATION"
    LINE_CONTINUATION = "LINE_CONTINUATION"
    MACRO_UNSAFE_REPLACEMENT = "MACRO_UNSAFE_REPLACEMENT"
    RESERVED_INPUT_MISSING = "RESERVED_INPUT_MISSING"
    INPUT_MISSING = "INPUT_MISSING"
    INPUT_TYPE_MISMATCH = "INPUT_TYPE_MISMATCH"
    INPUT_EXTRA = "INPUT_EXTRA"
    TRADE_BYPASS = "TRADE_BYPASS"
    POSITION_BYPASS = "POSITION_BYPASS"
    NEWBAR_GATE_MISSING = "NEWBAR_GATE_MISSING"
    HANDLE_NOT_RELEASED = "HANDLE_NOT_RELEASED"
    HANDLE_RELEASE_UNMATCHED = "HANDLE_RELEASE_UNMATCHED"
    DEPENDENCY_DECLARATION_MISSING = "DEPENDENCY_DECLARATION_MISSING"
    COPYBUFFER_UNCHECKED = "COPYBUFFER_UNCHECKED"
    SECRET_LITERAL = "SECRET_LITERAL"
    BLOCKED_CAPABILITY = "BLOCKED_CAPABILITY"
    PARAM_UNREFERENCED = "PARAM_UNREFERENCED"
    MACRO_FUNCTION_DEFINE = "MACRO_FUNCTION_DEFINE"
    SUSPICIOUS_WHITESPACE = "SUSPICIOUS_WHITESPACE"
    UNTERMINATED_LITERAL = "UNTERMINATED_LITERAL"
    MACRO_INCLUDE = "MACRO_INCLUDE"
    TELEMETRY_FORGERY = "TELEMETRY_FORGERY"
    MALFORMED_INCLUDE_OPERAND = "MALFORMED_INCLUDE_OPERAND"
    JOURNAL_WRITE_BYPASS = "JOURNAL_WRITE_BYPASS"
    TRADE_RESULT_UNCHECKED = "TRADE_RESULT_UNCHECKED"
    ATTESTATION_RESULT_UNCHECKED = "ATTESTATION_RESULT_UNCHECKED"
    # Change `rtb-flow-exit-verification`, design § "Static check":
    # FAIL-severity, mirroring `PARAM_UNREFERENCED`'s presence-not-
    # dataflow spirit -- see `_check_exit_expectation_unreferenced`.
    EXIT_EXPECTATION_UNREFERENCED = "EXIT_EXPECTATION_UNREFERENCED"


class StaticSeverity(StrEnum):
    """A `StaticFinding`'s severity — `passed` iff no `FAIL`-severity
    finding exists in the report (design § "Static Validator")."""

    FAIL = "fail"
    WARN = "warn"


@dataclass(frozen=True, slots=True)
class StaticFinding:
    """One static-check finding: a typed `code`, its `severity`, a
    human-readable `message`, and the 1-based source `line` it applies
    to (`1` for a finding that concerns the ABSENCE of something — a
    missing include/input has no single source location)."""

    code: StaticCheckCode
    severity: StaticSeverity
    message: str
    line: int


@dataclass(frozen=True, slots=True)
class StaticCheckReport:
    """The complete, deterministically-ordered result of one
    `run_static_checks()` call — findings in (line, code) order."""

    findings: tuple[StaticFinding, ...]

    @property
    def passed(self) -> bool:
        return not any(finding.severity is StaticSeverity.FAIL for finding in self.findings)


# ---------------------------------------------------------------------
# Kernel include contract (design § "Workspace Layout" — the generated
# `.mq5` `#include`s each kernel file via a quoted relative path,
# `#include "../Include/RTB/<Name>.mqh"`).
# ---------------------------------------------------------------------

_KERNEL_INCLUDE_FILENAMES: tuple[str, ...] = (
    "StrategyContext.mqh",
    "PositionOwnership.mqh",
    "RiskSizing.mqh",
    "TradeManagement.mqh",
    "SignalLogger.mqh",
)

# The EXACT, canonical quoted path each kernel `#include` must use.
# Matching on the basename alone (the pre-hardening behaviour) let a
# generated project satisfy this contract with an identically-NAMED file
# living anywhere else in its own workspace -- MQL5 resolves a quoted
# `#include` against the including file's OWN directory first, so an
# `Experts/TradeManagement.mqh` would shadow the hash-pinned kernel copy
# under `Include/RTB/` while every check here still read green. The
# kernel-integrity hash pin (`rtb.flow.generation._verify_kernel_
# integrity`) covers only `Include/RTB/`, so it could not see the
# substitution either. Requiring the exact path is what binds the
# generated source to the AUDITED kernel rather than to any file that
# merely shares its name.
_KERNEL_INCLUDE_PATHS: tuple[str, ...] = tuple(
    f"../Include/RTB/{filename}" for filename in _KERNEL_INCLUDE_FILENAMES
)

# Directive spelling (all `#...` patterns below share it): the C/MQL5
# preprocessor allows whitespace BETWEEN the `#` and the directive name
# (`#  include`), and requires none at all between the name and a
# delimiter that cannot start an identifier (`#include"foo.mqh"`,
# `#include<foo.mqh>`). Both spellings compile; both were invisible to
# the stricter `#include\s+` shape these patterns used at first, which
# silently reopened the very hole `_check_kernel_includes` exists to
# close. Only spaces/tabs are allowed in the gap -- never `\s`, which
# would match a newline and let a `#` on one line bind to a directive
# name on the next.
#
# Only the DIRECTIVE HEAD is a compiled pattern now (G4.2/G1.3):
# `_check_kernel_includes` matches this against `code_view` to find each
# `#include`'s POSITION, then reads the operand's first character
# directly to classify it as quoted/angle-bracket/neither -- see that
# function's docstring for why the operand text itself is read back out
# of `comment_free_view` rather than captured by this pattern.
_INCLUDE_DIRECTIVE_HEAD_PATTERN = re.compile(r"#[ \t]*include\b[ \t]*")

# A backslash immediately before a newline is a C/MQL5 line-splice: the
# preprocessor joins the two physical lines BEFORE any of this module's
# line-oriented patterns ever see them. That single mechanism defeats
# text-based analysis in at least two ways -- it can split a forbidden
# identifier across lines, and it can carry a `#define` replacement onto
# a line the directive regex never reads. Generated code has no
# legitimate need for it (the macro forms that traditionally justify it
# are themselves banned here), so the vector is closed the same way
# function-like macros are: banned outright rather than emulated.
#
# `run_static_checks()` normalizes CRLF/CR to LF before tokenizing, so
# this pattern only ever sees LF -- but it stays CRLF-tolerant anyway:
# it is the single check standing between a line-splice and every
# line-oriented pattern in this module, and CRLF is the DEFAULT line
# ending on the platform that produces these files. Depending on a
# caller three functions away having normalized first is not a property
# worth betting this check on.
_LINE_CONTINUATION_PATTERN = re.compile(r"\\[ \t]*\r?\n")

# Conditional compilation splits the file this module reads from the
# file the compiler actually builds. Every check here answers "does this
# TEXT contain X", but the preprocessor answers "is this text ACTIVE",
# and the two diverge the moment an `#if` appears. The concrete failure
# that motivated the ban: wrapping the five kernel `#include`s in
# `#if 0 ... #endif` left `_check_kernel_includes` seeing all five and
# reporting a clean bill, while the compiler saw none of them -- the
# generated strategy was not bound to the audited kernel at all, and
# the check that exists to guarantee that binding said nothing.
#
# The mirror-image failure is just as bad: a real bypass sitting inside
# an inactive branch is reported as a finding it is not, and a repair
# loop can spend its whole budget "fixing" dead code.
#
# Resolving this properly means evaluating preprocessor conditions --
# macro expansion, defined(), arithmetic -- which is writing a
# preprocessor. So the vector is banned outright, the same answer this
# module gives to function-like macros and line-splices: a generated
# strategy is one design compiled one way, and has no need to describe
# two programs in one file.
_CONDITIONAL_COMPILATION_PATTERN = re.compile(
    r"^[ \t]*#[ \t]*(if|ifdef|ifndef|elif|else|endif)\b", re.MULTILINE
)

# G1.4/G4.1: every `input`/`sinput` declaration, wherever it sits on a
# PHYSICAL line -- not just the first one, and not just at column 0.
#
# The original pattern was `^`-anchored under `re.MULTILINE`, so
# `input int A = 1; input double B = 2.0;` on one line only ever yielded
# `A` -- the second declaration was structurally invisible to every
# downstream check keyed on `by_name`/`declared_names`, including
# INPUT_EXTRA (an undeclared axis smuggled in this way never triggered
# it). Dropping the `^` anchor in favour of `\binput\b`/`\bsinput\b` lets
# `finditer` find every occurrence regardless of position on the line;
# `finditer` never needs to consume through to a terminator to keep
# scanning for the next one, so this is a pure widening, not a rewrite of
# what "one declaration" means.
#
# `(?:static|const|extern)` (G4.1): MQL5 permits these modifiers between
# `input`/`sinput` and the type (`input static int X = 5;`). The old
# two-capture-group pattern read the FIRST word after `input` as the
# type unconditionally, so a modifier was mis-read as the type and the
# real type/name pair was missed entirely -- producing a spurious
# INPUT_MISSING for a parameter that really was declared. Zero-or-more
# repetition (`(?:...)*`) accepts any number of modifiers in any of the
# three names, in whatever order/repetition the compiler itself accepts.
#
# The trailing lookahead `(?=[ \t]*(?:\[[^\]\n]*\])?[ \t\n]*(?:=|;))` (not
# a captured/consumed terminator) requires the next non-blank token to be
# `=` or `;` (optionally after one array-size bracket pair) without
# actually consuming it -- this is what makes every form below work:
# `input double InpBackdoor;` (bare `;`, no initializer, previously
# invisible because the old pattern REQUIRED an `=`), `input int X = 10;`
# (initializer), and the array/multi-line forms F3/F4 fixed:
#
# F3 (WARNING, judgment day round 2): the terminator used to be required
# on the SAME physical line as the name (`[ \t]*`, no `\n`), so
# `input double InpSecretAxis\n   = 2.0;` -- a multi-line declaration --
# smuggled an undeclared axis past INPUT_EXTRA entirely: the lookahead
# never found `=`/`;` before running off the end of the line and the
# whole match failed at that position. Adding `\n` to the whitespace
# class the lookahead may skip over (`[ \t\n]*` right before the
# terminator) lets it cross physical lines to find the terminator
# without losing anything: the lookahead is zero-width, so it can never
# consume into (or accidentally match against) a LATER, unrelated
# declaration -- the moment it meets a non-whitespace character that
# is not `=`/`;` (e.g. the `i` starting the next `input` keyword), the
# lookahead fails at that position exactly as it always did, so an
# adjacent declaration can never be swallowed. `match.start()` (what
# `_line_of` keys off) is unaffected either way, since a lookahead never
# extends the match itself.
#
# F4 (WARNING, judgment day round 2): an array-typed input
# (`input double Levels[5];`) never matched at all, because the
# lookahead demanded `=`/`;` immediately after the name but found `[`
# instead -- an undeclared array axis was therefore invisible to both
# INPUT_MISSING and INPUT_EXTRA. The optional `(?:\[[^\]\n]*\])?` group
# accepts one array-size bracket pair (`[5]`, `[InpArraySize]`, or even
# empty `[]`) between the name and the terminator, for both the bare
# (`Levels[5];`) and initialized (`Levels[5] = {...};`) forms; `[^\]\n]*`
# never crosses a line inside the brackets, so this cannot be abused to
# smuggle an unrelated later declaration through the bracket group
# either.
#
# It also naturally SKIPS the `input group "Section Name";` pseudo-
# declaration without any special case: `group` would have to be
# captured as the TYPE, then the pattern demands a second `\w+` NAME
# token, but the next real token is a quoted string (`"Section Name"`),
# which cannot satisfy `\w+` -- so the whole match fails at that
# position and `group` is never mistaken for a type or a name.
#
# Schema/minting hardening round, DEFECT 3 (confirmed by execution): the
# two MANDATORY whitespace runs above -- between `input`/its modifiers
# and the TYPE, and between the TYPE and the NAME -- were still
# `[ \t]+`, excluding `\n`. F3/F4 (above) only ever widened the TRAILING
# terminator LOOKAHEAD to cross a newline; these two runs are CONSUMED,
# not a lookahead, and a real `input` declaration is free to break onto
# a new line at either point:
#     input
#     int InpBackdoor = 1;      // no INPUT_EXTRA before this fix
#     input int
#     InpBackdoor = 1;          // no INPUT_EXTRA before this fix
# Both compile identically to `input int InpBackdoor = 1;` and were
# genuinely invisible to `_parse_input_decls` -- `by_name`/`declared_
# names` never saw `InpBackdoor` at all, so an undeclared axis smuggled
# in this way escaped INPUT_EXTRA exactly as the pre-F3 single-line
# terminator gap did. Both runs are widened from `[ \t]+` to `[ \t\n]+`
# (the modifier-separator run too, for the identical reason: `input
# static\nint X = 1;` must parse the same as `input static int X = 1;`).
#
# This is a pure widening of what counts as "whitespace to skip", so
# every line-number-accurate offset (`match.start()`, what `_line_of`
# keys off) is unaffected, and every existing multi-token-per-line/
# modifier/array/bare-terminator case above keeps working exactly as
# documented -- none of those touch these two runs' character class.
#
# The one NEW risk widening introduces: with `\n` now a skippable
# character here, a MALFORMED/incomplete declaration (bare `input` with
# no type, or `input int` with no name) could otherwise let the run
# cross all the way into the KEYWORD of the next, unrelated `input`/
# `sinput` declaration and mis-capture it as this one's TYPE or NAME --
# something the single-line-only original could never do, since a
# second `input` keyword never shares a physical line with an
# unterminated one in the fixtures/designs this module has ever seen,
# but is not structurally impossible once `\n` is crossable. Each
# capture group is guarded by `(?!(?:input|sinput)\b)` immediately
# before it: a malformed declaration with nothing real to capture simply
# fails to match at that position (this module's usual answer -- ban the
# ambiguous case outright rather than approximate it) instead of
# mis-attributing a neighbour's keyword as its own TYPE/NAME.
_INPUT_DECL_PATTERN = re.compile(
    r"\b(?:input|sinput)\b(?:[ \t\n]+(?:static|const|extern))*[ \t\n]+"
    r"(?!(?:input|sinput)\b)(\w+)[ \t\n]+(?!(?:input|sinput)\b)(\w+)"
    r"(?=[ \t]*(?:\[[^\]\n]*\])?[ \t\n]*(?:=|;))"
)

_MQL5_TYPE_BY_PARAMETER_TYPE = {
    ParameterType.INT: "int",
    ParameterType.DOUBLE: "double",
}

# A5 (cross-agent Judgment Day round 1, tasks.md 1.5): the kernel-
# reserved `Inp*` inputs (`RESERVED_INPUT_NAMES`, `rtb.flow.validator`)
# were validated by NAME only -- `_check_input_contract` below checked
# only that a reserved name existed among the declared `input`s, never
# that its DECLARED MQL5 TYPE matched what the kernel actually expects.
# A generated `input string InpMagicNumber = "1";` (or any other type
# mismatch on a reserved name) satisfied that presence check while
# producing a declaration `Context_Init()`'s typed parameter (or the
# matching design-contract field, for the two names below it does not
# itself take) could never soundly bind to.
#
# `InpMagicNumber`/`InpMaxPositions`/`InpDiagnosticMode` are sourced
# directly from `Context_Init`'s own signature (`backend/mql5/kernel/
# StrategyContext.mqh`: `const long magic`, `const int max_positions`,
# `const bool diagnostic`). `InpRiskPerTrade`/`InpFixedLot` are NOT
# `Context_Init()` parameters -- design.md's proposal named that
# function as the source for all five, but the real kernel signature
# only covers three of them (confirmed by reading `StrategyContext.mqh`
# directly: this design instruction was incomplete). Those two are
# instead sourced from the design-contract field they populate
# (`PositionSizing.risk_per_trade`/`.fixed_lot`, both Python `float` --
# MQL5 `double`), which is what a generated Expert's fixed-cash-risk
# sizing call (`RiskSizing.mqh`'s `Risk_LotForCashRisk()`, `const double
# cash_risk`) or fixed-lot literal actually consumes.
_RESERVED_INPUT_TYPES: dict[str, str] = {
    "InpMagicNumber": "long",
    "InpMaxPositions": "int",
    "InpRiskPerTrade": "double",
    "InpFixedLot": "double",
    "InpDiagnosticMode": "bool",
}

_POSITION_BYPASS_NAMES: tuple[str, ...] = (
    "PositionsTotal",
    "PositionSelectByTicket",
    "PositionSelect",
    "PositionGetInteger",
    "PositionGetDouble",
    "PositionGetString",
    "PositionGetTicket",
    "PositionGetSymbol",
)

_POSITION_BYPASS_PATTERN = re.compile(r"\b(?:" + "|".join(_POSITION_BYPASS_NAMES) + r")\s*\(")

# Bare (no trailing `(...)`) variant, used only by
# `_check_define_alias()` -- the trade-bypass side has had a bare
# counterpart since the alias check was introduced, but the position
# side did not, so `#define COUNT PositionsTotal` + `COUNT()` aliased
# its way past BOTH the alias check (which never compared against these
# names) and the call-shape check (which never sees the real name).
_POSITION_BYPASS_BARE_PATTERN = re.compile(r"\b(?:" + "|".join(_POSITION_BYPASS_NAMES) + r")\b")

# A3 (cross-agent Judgment Day round 1, design.md's proposal / tasks.md
# 1.3): the ORDER/DEAL HISTORY surface is the SAME ownership-integrity
# hole `_POSITION_BYPASS_NAMES` above already closes for OPEN positions
# -- a generated `.mq5` reading closed-deal/history-order state directly
# (rather than through the kernel's Ownership_IsOwn/Ownership_CountOwn
# wrappers) can construct its own view of what it has done that never
# has to agree with the kernel's SIGNAL_EVAL evidence. The pre-hardening
# deny set covered zero of these names. Fired under the SAME
# POSITION_BYPASS code as the position-surface check (both violate the
# identical contract, "own position/order state has exactly one
# definition"), with a message that names the HISTORY surface
# specifically so a finding is never misread as the already-covered
# open-position case.
_HISTORY_BYPASS_NAMES: tuple[str, ...] = (
    "HistorySelect",
    "HistorySelectByPosition",
    # R2-G (SUGGESTION, design-round2.md § R2-G): `HistoryDealSelect`/
    # `HistoryOrderSelect` are real MQL5 natives that select a single
    # deal/order (by ticket) from the already-selected history for
    # further `HistoryDeal*`/`HistoryOrder*` reads, exactly like
    # `HistorySelectByPosition` narrows a range -- `\bHistorySelect\b`
    # matches NEITHER (the trailing `Deal`/`Order` breaks the word
    # boundary), so both were missing from this deny set entirely.
    "HistoryDealSelect",
    "HistoryOrderSelect",
    "HistoryDealsTotal",
    "HistoryOrdersTotal",
    "HistoryDealGetTicket",
    "HistoryDealGetInteger",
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

_HISTORY_BYPASS_PATTERN = re.compile(r"\b(?:" + "|".join(_HISTORY_BYPASS_NAMES) + r")\s*\(")

# Bare (no trailing `(...)`) variant, used only by `_check_define_alias()`
# -- exact parity with `_POSITION_BYPASS_BARE_PATTERN` above, for the
# identical reason: a `#define COUNT HistorySelect` + `COUNT(...)` would
# otherwise alias its way past both the alias check and the call-shape
# check.
_HISTORY_BYPASS_BARE_PATTERN = re.compile(r"\b(?:" + "|".join(_HISTORY_BYPASS_NAMES) + r")\b")

# NEWBAR_GATE_MISSING is a CALL-SHAPE regex, not a bare substring check
# (task 7): a bare `"Context_IsNewBar" in code_view` would false-pass a
# source that merely spells the token inside an unrelated identifier
# (e.g. a variable named `g_Context_IsNewBarFlag`) without ever actually
# calling the gate.
_NEWBAR_GATE_PATTERN = re.compile(r"\bContext_IsNewBar\s*\(")

# ---------------------------------------------------------------------
# A1 / A2 (cross-agent Judgment Day round 1, design.md §§ "A1", "A2"),
# REPLACED by R2-A (CRITICAL, design-round2.md § R2-A) -- a shared "is
# this call's result thrown away" predicate.
#
# Cross-agent audit finding A1: `_check_newbar_gate` (below) fired
# `NEWBAR_GATE_MISSING` only when `_NEWBAR_GATE_PATTERN` found ZERO
# occurrences. Probe-confirmed evasion: `if(false) Context_IsNewBar(
# g_ctx);` -- the call is PRESENT (satisfying the letter of the old
# check) but its boolean return value is discarded (satisfying none of
# its meaning; `evaluate_on == closed_bar`'s contract is that the
# strategy evaluates once per closed bar, which a dead call can never
# enforce). Finding A2: `_check_copybuffer`'s `_COPYBUFFER_STATEMENT_
# PATTERN` was anchored `^[ \\t]*CopyBuffer...`, so a bare, unchecked
# `CopyBuffer(...)` call escaped detection the moment it was not the
# first token on its own physical line -- line layout was never the
# right mechanism for "is the return value checked".
#
# Round 1's fix classified a call by the SINGLE non-whitespace character
# immediately preceding it. R2-A (six-way cross-agent sweep of the
# round-1 delta, CRITICAL, multiply corroborated) found that one
# character carries no syntactic context and FIVE distinct shapes broke
# it: `case 1: CopyBuffer(...);` (`:` also ends a case label, not just a
# ternary -- a STRICT REGRESSION versus the anchored pattern this
# replaced, which caught this exact shape), `switch(0){default:
# Context_IsNewBar(g);}` (same `:` ambiguity), `if(false) !Context_
# IsNewBar(g);` (a unary `!` prefix reads as "value position" no matter
# what -- if anything -- follows it), a comma-operator statement in
# EITHER direction (`,` is both an argument separator and the comma
# operator), plus two FALSE POSITIVES the single-character view could
# never resolve: `return Context_IsNewBar(g);` (preceding char is `n`,
# the tail of the keyword) and `(int)CopyBuffer(...)` (a cast closes
# with `)`, exactly like an `if` condition does).
#
# R2-A's fix classifies the STATEMENT, not the character: "is this call
# the outermost expression of a statement whose value is discarded?".
# Built on the EXISTING `_telemetry_forgery_statement_spans()` primitive
# (below) rather than a second, independently-maintained notion of
# "statement" -- see `_statement_span_start()` and `_call_is_in_
# statement_position()` for the full algorithm.
#
# Implemented ONCE (design.md § A1: "so it is implemented ONCE as a
# shared helper... and used by both checks. One definition of 'the
# result is thrown away', not two that can drift") and used by BOTH
# `_check_newbar_gate` and `_check_copybuffer` below.
#
# Round 3 (design-round3.md, R3-1 through R3-5, one strict regression and
# four false positives, verified against `main` and against this branch)
# closed five further gaps in the SAME statement-level algorithm: a
# parenthesized/`::`/expression case label (`_case_or_default_label_end()`
# below), a keyword-preceded cast (`_is_operand_boundary()`), binary vs.
# unary `+`/`-` (`_strip_trailing_noise()`/`_strip_trailing_simple_
# operand()`), a `for`-header's own clause semicolons splitting the
# statement (`_telemetry_forgery_statement_spans()`), and an initializer-
# list brace read as a block boundary (`_is_block_brace()`). Each fix's
# own docstring carries its rationale; design-round3.md § R3-RESIDUALS
# records the shapes this predicate still, deliberately, does not close.

_CASE_OR_DEFAULT_KEYWORD_PATTERN = re.compile(r"\bcase\b|\bdefault\b")
"""R3-1 (REGRESSION vs `main`, design-round3.md § R3-1): locates the
`case`/`default` KEYWORD itself; `_case_or_default_label_end()` below
then scans FORWARD from the keyword to find the label's own terminating
`:`. This SUPERSEDES round 2's `_CASE_OR_DEFAULT_LABEL_PATTERN`
(`r"\\bcase\\s+[^:;{}()]*:|\\bdefault\\s*:"`), whose character-class
exclusion of `(`/`)` made a parenthesized case expression (`case (1):`)
invisible to it entirely -- a case expression in MQL5 is a constant
expression that may legally contain balanced parentheses and the scope-
resolution operator `::` (`case MyEnum::VALUE:`), neither of which a
fixed exclusion set can admit while still refusing to run past a
genuine `;`/`{`/`}` boundary. This was a STRICT REGRESSION versus
`main`'s own superseded anchored pattern, which matched a bare call at
its line's start regardless of the label above it -- `switch(1){ case
(1):\\n   CopyBuffer(...); }` evaded round 1 and round 2 alike."""


def _case_or_default_label_end(segment: str, keyword_end: int) -> int | None:
    """R3-1: the end offset (exclusive) of the `:` terminating a
    `case <expr>:`/`default:` label whose keyword ends at `keyword_end`,
    or `None` when no such terminator is found before a `;`/`{`/`}` --
    i.e. this was not actually a label. Scans FORWARD at bracket depth
    zero (tracking `(`/`[` .. `)`/`]`), so a balanced-parenthesised
    expression (`case (1):`) or a `::` scope-resolution token
    (`case MyEnum::VALUE:`) is correctly walked over rather than
    misread as the label's own terminator or an excluded character."""
    depth = 0
    index = keyword_end
    length = len(segment)
    while index < length:
        char = segment[index]
        if char in "([":
            depth += 1
        elif char in ")]":
            depth = max(depth - 1, 0)
        elif depth == 0:
            if char in ";{}":
                return None
            if char == ":":
                if segment[index : index + 2] == "::":
                    index += 2
                    continue
                return index + 1
        index += 1
    return None


_GENERAL_LABEL_IDENTIFIER_PATTERN = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
"""JD2-1 (REGRESSION vs `main`, design-round4.md § JD2-1): the identifier
shape `_general_label_end()` below requires at the FRONT of a statement
for an ORDINARY (non-`case`/`default`) statement label, e.g. `lbl:`."""


def _general_label_end(segment: str, index: int) -> int | None:
    """JD2-1: the end offset (exclusive) of the `:` terminating an
    ordinary statement label -- a bare identifier immediately (optionally
    separated only by whitespace) followed by a SINGLE `:` -- when one
    starts exactly at `segment[index]`, or `None` otherwise.

    Callers only ever invoke this at a position `_statement_span_start()`
    has already established as the start of a new statement (nothing but
    whitespace, or a boundary this module already recognises, precedes
    `index` within the statement being scanned) -- that positional
    constraint is what makes this sound: a label can only legally appear
    where a statement may begin, so checking "is this an identifier
    directly followed by `:`" is safe to do ONLY there, never at an
    arbitrary position within the segment. That rules out the two
    over-reaches design-round4.md names explicitly:

    - `x ? a : b;` -- `a`'s own `:` is a ternary's second-branch
      separator, not a label, but `a` never SITS at a statement-start
      position in the first place (it is the operand of `?`, reached only
      from partway through the already-started `x ? ...` expression), so
      this function is simply never asked about `a` at all.
    - `Ns::f(CALL());` -- `Ns` DOES sit at a statement-start position, so
      this function IS asked about it; the scope-resolution operator is
      excluded explicitly (`segment[j:j+2] == "::"` below), which is what
      distinguishes a genuine label's single `:` from a qualified name's
      `::`.
    """
    match = _GENERAL_LABEL_IDENTIFIER_PATTERN.match(segment, index)
    if match is None:
        return None
    j = match.end()
    while j < len(segment) and segment[j] in " \t\n\r":
        j += 1
    if j >= len(segment) or segment[j] != ":":
        return None
    if segment[j : j + 2] == "::":
        return None
    return j + 1


_UNCONDITIONAL_UNARY_PREFIX_CHARS = "!~"
"""R3-3 (FALSE POSITIVE, design-round3.md § R3-3): `!`/`~` are ALWAYS
unary in C-family expression grammar (logical/bitwise NOT never take a
left operand), so these two strip unconditionally. `+`/`-` are NOT in
this set -- see `_strip_trailing_noise()`'s own handling of them, which
replaces round 2's unconditional strip (below is what that comment used
to say, and why it was wrong):

Round 2 stripped `+`/`-` unconditionally here on the theory that "a
single-character lookback cannot soundly tell [unary from binary] apart,
and stripping them unconditionally is the safe direction". That is false
whenever a genuine left operand precedes the operator: `int t = a +
CopyBuffer(...);` unconditionally stripped the `+`, leaving `int t = a`,
which ends in an identifier character and fell through to the fail-
closed "discarded" default -- a FALSE POSITIVE on correct, checked code.
`_is_operand_boundary()` already answers "is there a left operand here"
soundly (it is not a single-character check at all, despite its
originally-narrower purpose); reusing it for the operator's own position
resolves the ambiguity precisely instead of guessing a "safe" direction
that was not actually safe in both directions."""

_CAST_TYPE_NAME_PATTERN = re.compile(r"^[A-Za-z_][A-Za-z_0-9]*(?:\s*\*)*$")
"""R2-A: the shape a parenthesised group's content must have to be
considered for cast-prefix stripping -- a bare identifier (optionally
followed by pointer `*`s). Purely shape-based (this module never knows
real MQL5 type names); `_strip_trailing_noise()` still refuses to treat
`if(false)`/`while(x)`-shaped groups as casts via `_is_operand_boundary()`
below, since a genuine cast is never glued directly onto a preceding
identifier character the way a control-flow keyword's own `(` is."""

_RETURN_KEYWORD_TAIL_PATTERN = re.compile(r"(?:^|[^A-Za-z0-9_])return$")

_CONSUMING_TAIL_CHARS = frozenset("<>&|^*/%?:=")
"""R2-A: characters that, sitting immediately before a call (after
`_strip_trailing_noise()` has removed whitespace/unary-prefix/cast
noise), mean the call's result feeds a binary, comparison, ternary, or
assignment expression -- CONSUMED. `:` here is ONLY a ternary's second
branch (`cond ? a : CALL()`) -- a `case`/`default` label's OWN `:` is
never seen at this point at all, because `_statement_span_start()`
always advances past one before this text is even sliced."""

_CAST_PRECEDING_KEYWORDS = frozenset({"return", "case"})
"""R3-2 (FALSE POSITIVE, design-round3.md § R3-2): statement keywords
that may be followed directly by a cast/value expression -- `return
(int)CALL()`, a `case` label's own constant-expression cast. Deliberately
EXCLUDES control-flow keywords whose own `(` is a condition/argument
list, never a cast or a bare expression -- `if`/`while`/`switch`/`for`
glued directly onto `(` must still be rejected as "an operand precedes",
exactly as before this fix, or `if(true) CopyBuffer(...);`'s own `(`
would be misread as a strippable cast and the bare call would wrongly
read as consumed."""


def _is_operand_boundary(text: str, index: int) -> bool:
    """R2-A, extended by R3-2 (design-round3.md § R3-2): `True` when
    position `index` within `text` sits at a place where a new
    sub-expression may legally begin -- start-of-text, immediately after
    a KEYWORD that itself precedes an expression (`_CAST_PRECEDING_
    KEYWORDS`), immediately after a cast's own closing `)` (a cast is a
    unary prefix, not an operand -- `_is_cast_close_paren()` below,
    needed for a nested cast like `(int)(uint)CALL()`), or immediately
    after anything else that is NOT an identifier/digit character, a
    closing bracket, or a closing quote.

    R3-2's fix: round 2 rejected ANY alphanumeric predecessor outright,
    on the theory that an operand always precedes one -- true for a
    control-flow keyword's own `(` (`if(false)`) or an ordinary call/
    identifier, but false for a statement keyword like `return`, whose
    tail character (`n`) is alphanumeric yet is not an operand at all.
    `return (int)CopyBuffer(...);` was misread as "an operand precedes
    this `(`", so the cast was never stripped, and the untouched tail
    `return (int)` matched none of `_call_is_in_statement_position()`'s
    recognised shapes -- a FALSE POSITIVE on correct code. Extracting
    the word ending at the predecessor and checking it against the
    KEYWORD set (rather than merely its character class) resolves this
    without weakening the `if`/`while`/`foo(x)` rejection at all, since
    none of those words are in the keyword set."""
    i = index - 1
    while i >= 0 and text[i] in " \t\n\r":
        i -= 1
    if i < 0:
        return True
    ch = text[i]
    if ch.isalnum() or ch == "_":
        word_end = i + 1
        word_start = word_end
        while word_start > 0 and (
            text[word_start - 1].isalnum() or text[word_start - 1] == "_"
        ):
            word_start -= 1
        return text[word_start:word_end] in _CAST_PRECEDING_KEYWORDS
    if ch == ")" and _is_cast_close_paren(text, i):
        return True
    return ch not in ")]\"'"


def _find_matching_open_paren(text: str, close_index: int) -> int | None:
    """Scan backward from `text[close_index] == ')'`, tracking depth,
    returning the index of its matching `(`, or `None` if unbalanced."""
    depth = 0
    i = close_index
    while i >= 0:
        if text[i] == ")":
            depth += 1
        elif text[i] == "(":
            depth -= 1
            if depth == 0:
                return i
        i -= 1
    return None


def _find_matching_open_bracket(text: str, close_index: int) -> int | None:
    """JD2-3 (FALSE POSITIVE, design-round4.md § JD2-3): the `[`/`]`
    sibling of `_find_matching_open_paren()` above, reused (not a third
    scanner) so `_strip_trailing_simple_operand()` below can strip a
    balanced trailing `]` group -- an array index/subscript -- the exact
    same way it already strips a balanced `)` group."""
    depth = 0
    i = close_index
    while i >= 0:
        if text[i] == "]":
            depth += 1
        elif text[i] == "[":
            depth -= 1
            if depth == 0:
                return i
        i -= 1
    return None


def _is_cast_close_paren(text: str, close_index: int) -> bool:
    """R3-2: `True` when `text[close_index] == ')'` closes a CAST group
    (a parenthesised bare type name sitting at an operand boundary),
    as opposed to a call/group producing an actual value. A cast is a
    unary prefix, not an operand, so a preceding cast's own closing
    paren must not itself count as "an operand precedes" when deciding
    whether what follows it is a FURTHER cast -- `(int)(uint)CALL()`
    must strip both casts in turn, not stop at the first one because its
    closing `)` superficially looks like the end of a value-producing
    group."""
    open_index = _find_matching_open_paren(text, close_index)
    if open_index is None:
        return False
    if not _CAST_TYPE_NAME_PATTERN.match(text[open_index + 1 : close_index]):
        return False
    return _is_operand_boundary(text, open_index)


_TRAILING_SIMPLE_OPERAND_PATTERN = re.compile(r"[A-Za-z_][A-Za-z0-9_]*$|[0-9][0-9.]*$")
"""R3-3: matches the trailing SIMPLE token (a bare identifier or a plain
numeric literal) at the end of whatever remains once
`_strip_trailing_simple_operand()` (JD2-3, below) has already stripped
away any balanced `]`/`)` groups and `.`/`->` member-access operators
from the true end of the operand. `re.search` against an END-anchored,
uniform character class naturally finds the LONGEST such run at the
string's end (any earlier start position within the run also satisfies
the class up to `$`, and `re.search` tries positions left-to-right), so
this correctly locates the token's own start rather than merely its last
character."""


def _strip_trailing_simple_operand(text: str) -> str | None:
    """R3-3 (FALSE POSITIVE, design-round3.md § R3-3), extended by JD2-3
    (FALSE POSITIVE, design-round4.md § JD2-3): strip ONE trailing
    COMPLETE operand -- not merely a bare identifier/numeric-literal
    token -- so the binary `+`/`-` branch of `_strip_trailing_noise()`
    below can look PAST the ENTIRE left-hand operand, not merely past a
    single trailing token of it. `int t = a + CALL();` must be classified
    by what precedes the WHOLE `a + ` expression (the `=`), because the
    operator alone is indistinguishable from the DISCARDED shape `a +
    CALL();` (there, too, an operand -- `a` -- sits immediately left of
    the `+`; the two shapes differ only in what comes BEFORE `a`).

    JD2-3's root cause: R3-3 only ever recognised a BARE token -- `a`,
    `1` -- as the operand. `ma_buffer[0]`, `MathMax(1,2)`, `(1+2)`, and
    `g_ctx.magic` all end in `]`, `)`, or a member name reached through
    `.`/`->`, none of which the old bare-token pattern alone matched;
    `_strip_trailing_simple_operand()` returned `None`, the strip loop in
    `_strip_trailing_noise()` broke with `+`/`-` still as the tail's last
    character, and `_CONSUMING_TAIL_CHARS` does not include `+`/`-` --
    the correctly-checked code below fell through to the fail-closed
    "discarded" default and produced a FALSE POSITIVE on both FAIL-
    severity checks: `int zz = ma_buffer[0] - CopyBuffer(...);`,
    `int zz = MathMax(1,2) + CopyBuffer(...);`, `int zz = (1+2) -
    CopyBuffer(...);`, `int zz = g_ctx.magic + CopyBuffer(...);`,
    `int zz = ArraySize(buf) + CopyBuffer(...);`.

    The fix walks backward from the end, repeatedly consuming whichever
    of these an operand may legally end in, so a full member/call/index
    chain (`a[0].b(1)[2]`) is stripped as ONE operand:

    - a balanced `]` group (`_find_matching_open_bracket()`, JD2-3's
      bracket sibling of `_find_matching_open_paren()`) -- an array
      index/subscript;
    - a balanced `)` group (`_find_matching_open_paren()`, reused
      unchanged) -- a call's own argument list, however complex
      internally (`MathMax(1,2)`), or a bare grouping paren
      (`(1+2)`/`((1))`);
    - a bare identifier/numeric-literal TOKEN
      (`_TRAILING_SIMPLE_OPERAND_PATTERN`) -- a variable/member name, a
      call's own NAME immediately before its argument list, or a numeric
      literal;
    - immediately after consuming a token, one `.` or `->` member-access
      operator, which re-enters the loop so the chain continues leftward
      (`g_ctx.magic`, `s.m[0]`, `s.f(1)`).

    Returns `None`, leaving the operator itself as the tail (fail-closed
    to DISCARDED, per this function's own module-level design.md §
    A1/A2 discipline), only when NOTHING of this shape is found at all --
    a CONTAINED fix, not a general expression parser (design-round3.md
    § R3-RESIDUALS records that a real parser is what would be needed to
    go further, and that this program deliberately does not build one)."""
    stripped = text.rstrip(" \t\n\r")
    start = len(stripped)
    consumed = False
    while True:
        if start > 0 and stripped[start - 1] == "]":
            open_index = _find_matching_open_bracket(stripped, start - 1)
            if open_index is None:
                break
            start = open_index
            consumed = True
            continue
        if start > 0 and stripped[start - 1] == ")":
            open_index = _find_matching_open_paren(stripped, start - 1)
            if open_index is None:
                break
            start = open_index
            consumed = True
            continue
        match = _TRAILING_SIMPLE_OPERAND_PATTERN.search(stripped[:start])
        if match is None:
            break
        start = match.start()
        consumed = True
        if start >= 1 and stripped[start - 1] == ".":
            start -= 1
            continue
        if start >= 2 and stripped[start - 2 : start] == "->":
            start -= 2
            continue
        break
    if not consumed:
        return None
    return stripped[:start]


def _strip_trailing_noise(text: str) -> str:
    """R2-A step 2 (design-round2.md § R2-A): strip, from the right,
    whitespace, unary prefix operators, and complete cast prefixes --
    repeatedly, until nothing more can be stripped. `code_view` already
    has every comment blanked to spaces by `_tokenize()`, so a separate
    "strip comments" pass is not needed here.

    R3-3 (design-round3.md § R3-3): `!`/`~` still strip unconditionally
    (`_UNCONDITIONAL_UNARY_PREFIX_CHARS`) -- they are never binary. `+`/
    `-` strip as unary ONLY when `_is_operand_boundary()` confirms no
    left operand precedes them; when a left operand IS present, the
    operator is binary and the call is that operand's right-hand side,
    so `_strip_trailing_simple_operand()` removes the operand too,
    letting the loop continue classifying whatever precedes the WHOLE
    binary expression rather than the operator alone."""
    while True:
        stripped = text.rstrip(" \t\n\r")
        if stripped != text:
            text = stripped
            continue
        if text and text[-1] in _UNCONDITIONAL_UNARY_PREFIX_CHARS:
            text = text[:-1]
            continue
        if text and text[-1] in "+-":
            if _is_operand_boundary(text, len(text) - 1):
                text = text[:-1]
                continue
            operand_free = _strip_trailing_simple_operand(text[:-1])
            if operand_free is not None:
                text = operand_free
                continue
            break
        if text.endswith(")"):
            open_index = _find_matching_open_paren(text, len(text) - 1)
            if (
                open_index is not None
                and _CAST_TYPE_NAME_PATTERN.match(text[open_index + 1 : -1])
                and _is_operand_boundary(text, open_index)
            ):
                text = text[:open_index]
                continue
        break
    return text


def _is_block_brace(segment: str, index: int) -> bool:
    """R3-5 (FALSE POSITIVE, design-round3.md § R3-5): `True` when
    `segment[index] == '{'` opens a BLOCK (a statement's own body), as
    opposed to an INITIALIZER-LIST brace. `_statement_span_start()`
    advancing past EVERY `{` unconditionally discarded an initializer's
    own `= {`/`, {` context entirely -- `int c[2] = {0, CopyBuffer(...)};`
    lost the `= {` prefix, leaving `0, ` as the text before the call,
    whose top-level `,` then read as the (unrelated) comma-OPERATOR rule
    instead of an initializer-list separator.

    A block brace is preceded (after whitespace) by `)`/`;`/`{`/`}` or
    the `else`/`do` keyword; an initializer brace is preceded by `=` or
    `,`. Every block-preceding shape ends in a character other than
    `=`/`,`, so checking for those two characters alone is sufficient
    and equivalent to the full enumerated rule -- no keyword lookup is
    needed."""
    i = index - 1
    while i >= 0 and segment[i] in " \t\n\r":
        i -= 1
    if i < 0:
        return True
    return segment[i] not in "=,"


def _statement_span_start(code_view: str, call_start: int) -> int:
    """R2-A step 1 (design-round2.md § R2-A): the start of the smallest
    text `_call_is_in_statement_position()` may safely reason over --
    the enclosing `_telemetry_forgery_statement_spans()` span's own
    start, advanced past the LAST `{`, `}`, or `case <expr>:`/`default:`
    label appearing before `call_start` within that span (statement
    boundaries the spans' plain `;`-split never produces).

    R3-5 (design-round3.md § R3-5): a `{` is advanced past ONLY when
    `_is_block_brace()` confirms it opens a block, not an initializer
    list -- an initializer's own `{` must survive into the returned
    text so `_call_is_in_statement_position()` can see it (that
    function's own depth-tracking now counts an initializer `{` the
    same way it counts an open `(`/`[`). A `}` still advances past
    unconditionally: it always closes SOME block or initializer that
    is irrelevant to a call appearing strictly after it.

    JD2-1 (REGRESSION vs `main`, design-round4.md § JD2-1): an ORDINARY
    `goto` label (`lbl:`) is ALSO a statement boundary, exactly like a
    `case`/`default` label, but was not recognised -- its `:` survived
    into the returned text and `_CONSUMING_TAIL_CHARS` read it as a
    ternary, misclassifying a discarded call as consumed. Unlike the
    `case`/`default` scan above (self-verifying anywhere in `segment`,
    since a genuine `case <expr>:`/`default:` shape can only ever BE a
    label), a bare `identifier:` is syntactically ambiguous almost
    everywhere else (a ternary's `cond ? a : b` also has an identifier
    immediately followed, eventually, by a `:`) -- so it is only ever
    checked AT the position the scans above (and any label already
    consumed by this very loop) have established as the current
    statement-start, via `_general_label_end()`, and looped to advance
    past a chain of such labels (`lbl1: lbl2: CopyBuffer(...);`)."""
    span_start = 0
    for start, end in _telemetry_forgery_statement_spans(code_view):
        if start <= call_start < end:
            span_start = start
            break
    else:
        span_start = call_start
    local_start = span_start
    segment = code_view[span_start:call_start]
    for match in _CASE_OR_DEFAULT_KEYWORD_PATTERN.finditer(segment):
        label_end = _case_or_default_label_end(segment, match.end())
        if label_end is not None:
            local_start = max(local_start, span_start + label_end)
    for index, ch in enumerate(segment):
        if ch == "}" or (ch == "{" and _is_block_brace(segment, index)):
            local_start = max(local_start, span_start + index + 1)
    while True:
        index = local_start - span_start
        while index < len(segment) and segment[index] in " \t\n\r":
            index += 1
        label_end = _general_label_end(segment, index)
        if label_end is None:
            break
        local_start = span_start + label_end
    return local_start


_ARGUMENT_LIST_OPENING_EXCLUDED_KEYWORDS = frozenset(
    {"if", "while", "for", "switch", "return", "case"}
)
"""JD2-2: words that may precede a `(` whose contents are a SINGLE
expression (a control-flow condition, or a `return`/`case`'s own
parenthesised expression) rather than a genuine function-call ARGUMENT
LIST. A top-level comma inside one of these IS the C comma operator; a
top-level comma inside a real call's argument list is merely an argument
SEPARATOR. Deliberately the same shape as `_CAST_PRECEDING_KEYWORDS` plus
the three control-flow keywords a cast can never follow (a cast is never
glued onto `if`/`while`/`for`/`switch`'s own `(`, but THIS check needs
those four kept apart from a real call precisely because their `(` is
never an argument list either)."""


def _is_call_argument_list_open_paren(text: str, open_index: int) -> bool:
    """JD2-2 (EVASION, design-round4.md § JD2-2): `True` when
    `text[open_index] == '('` opens a genuine function-CALL argument
    list -- `f(`, `MathMax(` -- as opposed to a control-flow keyword's
    condition group, a `return`/`case`'s own parenthesised expression, or
    a bare grouping paren. Mirrors `_is_operand_boundary()`'s own word-
    extraction below the position, but answers a different question: not
    "is there an operand here" but "is this SPECIFIC `(` a call's own",
    which is what determines whether a top-level comma inside it
    separates ARGUMENTS (never discards anything) or is the comma
    OPERATOR (discards its left operand) -- see `_call_is_discarded_
    inside_open_group()` for where this distinction is spent."""
    i = open_index - 1
    while i >= 0 and text[i] in " \t\n\r":
        i -= 1
    if i < 0:
        return False
    ch = text[i]
    if not (ch.isalnum() or ch == "_"):
        return False
    word_end = i + 1
    word_start = word_end
    while word_start > 0 and (text[word_start - 1].isalnum() or text[word_start - 1] == "_"):
        word_start -= 1
    return text[word_start:word_end] not in _ARGUMENT_LIST_OPENING_EXCLUDED_KEYWORDS


def _is_keyword_condition_open_paren(text: str, open_index: int) -> bool:
    """`True` when `text[open_index] == '('` opens a keyword's own
    parenthesised group — `if(`, `while(`, `return(`, … — as opposed to a
    BARE grouping paren.

    The distinction decides what happens to a call's value when its
    enclosing group closes with nothing consuming it. A keyword's group
    hands the value to the keyword, so `if(CALL())` CONSUMES it. A bare
    group hands it to whatever encloses the GROUP, so `(CALL());`
    discards it exactly as `CALL();` does — which is the case
    `_call_is_discarded_inside_open_group()` used to get wrong.

    Deliberately the complement of `_is_call_argument_list_open_paren()`
    over a NARROWER question: that helper answers "is this a call's own
    argument list", and returns `False` both for a keyword group and for
    a bare group, lumping together the two cases that must now be told
    apart."""
    i = open_index - 1
    while i >= 0 and text[i] in " \t\n\r":
        i -= 1
    if i < 0:
        return False
    ch = text[i]
    if not (ch.isalnum() or ch == "_"):
        return False
    word_end = i + 1
    word_start = word_end
    while word_start > 0 and (text[word_start - 1].isalnum() or text[word_start - 1] == "_"):
        word_start -= 1
    return text[word_start:word_end] in _ARGUMENT_LIST_OPENING_EXCLUDED_KEYWORDS


def _find_matching_close_paren(text: str, open_index: int) -> int | None:
    """Forward-scanning sibling of `_find_matching_open_paren()`: from
    `text[open_index] == '('`, tracking depth, returns the index of its
    matching `)`, or `None` if unbalanced."""
    depth = 0
    i = open_index
    length = len(text)
    while i < length:
        if text[i] == "(":
            depth += 1
        elif text[i] == ")":
            depth -= 1
            if depth == 0:
                return i
        i += 1
    return None


def _call_own_close_paren(code_view: str, call_start: int) -> int | None:
    """The index of the `)` that closes THIS call's own argument list.
    `call_start` names the call's IDENTIFIER; every call-shape pattern in
    this module matches `name\\s*\\(`, so the call's own opening `(` is
    simply the first `(` at or after `call_start` (no earlier `(` can
    belong to the name itself)."""
    open_index = code_view.find("(", call_start)
    if open_index == -1:
        return None
    return _find_matching_close_paren(code_view, open_index)


def _call_is_discarded_inside_open_group(
    code_view: str, call_start: int, enclosing_open: int
) -> bool:
    """JD2-2 (EVASION, design-round4.md § JD2-2): a call sitting inside an
    unclosed bracket group (`enclosing_open` is that group's own opening
    `(`/`[`/`{`, the innermost one still unclosed at `call_start`) is not
    unconditionally CONSUMED -- a comma OPERATOR inside that SAME group,
    positioned AFTER the call's own closing `)`, discards the call's
    value before the group ever closes: `if(CopyBuffer(...), false)
    return;` evades `NEWBAR_GATE_MISSING`/`COPYBUFFER_UNCHECKED` this
    way. Round 2's comma fix (`tail[-1] == ","` in `_call_is_in_
    statement_position()`) only ever looks BACKWARD from a call for an
    ALREADY-consumed trailing comma; a comma positioned AFTER the call
    was structurally invisible to it.

    SUPERSEDED IN PART: the scan no longer always answers CONSUMED when
    the group closes. Three outcomes now: a consuming operator at depth
    zero before the group's `)` means CONSUMED; a comma operator there
    means DISCARDED; and a group that simply CLOSES defers the question
    outward -- CONSUMED for a keyword's group, and for a bare grouping
    paren a recursion that asks the same question about the group.

    TWO RESIDUALS of that recursion, both disclosed rather than
    rediscovered. A consumer placed AFTER the group -- `(CALL()) ? a :
    b;` -- is still reported DISCARDED, because the recursion looks
    BACKWARD from the group and the consumer is forward; that is the
    module's pre-existing "operator-statement discard" residual, which
    the unparenthesised `CALL() ? a : b;` already had, now reachable
    through one more shape. And the recursion is bounded only by input
    nesting: roughly 500 nested bare groups raise `RecursionError` out of
    `run_static_checks()` rather than returning a report. That direction
    is fail-closed -- every caller aborts on the exception -- and no
    generated Expert comes close, so it is recorded rather than capped
    with a limit that would itself have to choose a number.

    The forward scan below is only attempted when `enclosing_open` is a
    `(` that is NOT a genuine function-call's own argument-list paren
    (`_is_call_argument_list_open_paren()`) -- verified against the base
    (`b0cafefc`): the base misses this evasion too, so closing it here is
    not a regression, but leaving it unswept was itself the gap this
    round closes. An argument list's own top-level commas are ARGUMENT
    SEPARATORS, never the comma operator -- `f(CALL(), x)` must stay
    CONSUMED, not discarded, which is why this scan is skipped entirely
    for a real call's own parens, and, for the identical reason, for a
    `[` index/subscript group or a `{` initializer-list group, whose own
    top-level commas are likewise separators, not the comma operator."""
    if code_view[enclosing_open] != "(" or _is_call_argument_list_open_paren(
        code_view, enclosing_open
    ):
        return False
    close_paren = _call_own_close_paren(code_view, call_start)
    if close_paren is None:
        return False
    depth = 0
    index = close_paren + 1
    length = len(code_view)
    while index < length:
        ch = code_view[index]
        if ch in "([{":
            depth += 1
        elif ch in ")]}":
            if depth == 0:
                # The enclosing group closed with nothing having consumed
                # the call's value, so the GROUP now carries it and the
                # same question applies one level out. Returning False
                # here unconditionally -- which is what this branch used
                # to do -- classified `(CALL());` as CONSUMED although it
                # discards exactly as `CALL();` does, and the miss was
                # shared by all three FAIL checks that lean on this
                # predicate (COPYBUFFER_UNCHECKED, NEWBAR_GATE_MISSING,
                # TRADE_RESULT_UNCHECKED).
                #
                # A KEYWORD's group is the exception and must stay
                # CONSUMED: `if(CALL())` hands the value to the keyword.
                # Only a BARE grouping paren defers the question outward,
                # so only it recurses. `n = (CALL());` therefore stays
                # consumed on the recursion's own `=` tail test, and
                # `((CALL()));` unwinds through both groups.
                if _is_keyword_condition_open_paren(code_view, enclosing_open):
                    return False
                return _call_is_in_statement_position(code_view, enclosing_open)
            depth -= 1
        elif depth == 0 and ch in _CONSUMING_TAIL_CHARS:
            # A consuming operator sitting between the call's own `)` and
            # the group's -- `(CALL() > 0)` -- reads the value before the
            # group ever closes, so the recursion below must not run. The
            # scan used to look only for a comma and would have recursed
            # past this, reporting a genuinely-checked call as discarded.
            return False
        elif depth == 0 and ch == ",":
            return True
        index += 1
    return False


def _call_is_in_statement_position(code_view: str, call_start: int) -> bool:
    """R2-A (CRITICAL, design-round2.md § R2-A) -- REPLACES round 1's
    single-preceding-character classification (see this section's
    module-level comment above for the five broken shapes and two false
    positives that finding reproduced). Shared by `_check_newbar_gate`
    (A1) and `_check_copybuffer` (A2).

    Classifies the STATEMENT, not the character: "is this call the
    outermost expression of a statement whose value is discarded?"

    1. Locate the call's statement span, advanced past a leading
       `{`/`}`/`case`/`default` boundary (`_statement_span_start()`) --
       R3-5: a leading `{` only when it is a BLOCK brace, never an
       initializer-list one.
    2. If the text between that start and `call_start` has a net
       UNCLOSED `(`/`[`/`{`, the call sits inside an open argument list,
       index, condition, or (R3-5) initializer list -- CONSUMED,
       regardless of anything else in the text (this alone covers every
       "the call is an argument/condition/initializer-element operand"
       shape, not merely the LAST character). A `{` can only ever reach
       this count as an INITIALIZER brace: `_statement_span_start()`
       already advanced local_start past every BLOCK brace, so one can
       never survive into `text` in the first place.
    3. Otherwise strip trailing whitespace/unary-prefix/cast noise
       (`_strip_trailing_noise()`) and classify what remains:
       - empty -> the call IS the whole statement -> DISCARDED.
       - ends with a top-level `,` -> comma operator -> DISCARDED (the
         tail of a comma-operator statement is still the statement's
         own discarded value, regardless of what precedes the comma).
       - ends with the keyword `return` -> CONSUMED.
       - ends with `=` or a binary/comparison/ternary operator
         character (`_CONSUMING_TAIL_CHARS`) -> CONSUMED.
       - anything else (an unrecognised shape) -> DISCARDED, fail
         closed: a spurious FAIL finding on a shape this design never
         analysed is safe; silently passing one is what round 1 shipped.

    Returns `True` when the call's result is discarded (dead/statement
    position -- what `NEWBAR_GATE_MISSING`/`COPYBUFFER_UNCHECKED`
    name), `False` when it is consumed.

    AMENDED: step 2's "unclosed bracket -> CONSUMED" is now three
    outcomes, not one, and `_call_is_discarded_inside_open_group()` owns
    all three -- a comma operator discards, a consuming operator inside
    the group consumes, and a BARE grouping paren defers the question one
    level out, so `(CALL());` discards exactly as `CALL();` does. Read
    that function's docstring for the two residuals the deferral carries.

    JD2-2 (EVASION, design-round4.md § JD2-2): step 2's "unclosed bracket
    -> unconditionally CONSUMED" used to be the WHOLE story. But a comma
    OPERATOR positioned AFTER the call, still inside that same unclosed
    group, discards the call's value before the group ever closes --
    `if(CopyBuffer(...), false) return;` -- which step 2's purely
    BACKWARD-looking depth count can never see (round 2's own comma fix,
    `tail[-1] == ","` above, only ever looks backward too). Before
    returning CONSUMED for an unclosed group, `_call_is_discarded_
    inside_open_group()` now scans FORWARD from the call's own closing
    `)`, within that SAME group, for exactly such a comma -- see that
    function's own docstring for why this is skipped entirely for a
    real function call's own argument list (`f(CALL(), x)` must stay
    CONSUMED) and for a `[`/`{` group."""
    local_start = _statement_span_start(code_view, call_start)
    text = code_view[local_start:call_start]

    open_stack: list[int] = []
    for offset, ch in enumerate(text):
        if ch in "([{":
            open_stack.append(local_start + offset)
        elif ch in ")]}" and open_stack:
            open_stack.pop()
    if open_stack:
        return _call_is_discarded_inside_open_group(code_view, call_start, open_stack[-1])

    tail = _strip_trailing_noise(text)
    if not tail:
        return True
    if tail[-1] == ",":
        return True
    if _RETURN_KEYWORD_TAIL_PATTERN.search(tail):
        return False
    if tail[-1] in _CONSUMING_TAIL_CHARS:
        return False
    return True

# HANDLE creation is restricted to the handle-RETURNING indicator
# constructors (task 5) -- deliberately an ALLOWLIST, not a bare
# `\bi[A-Z]\w*\s*\(` shape, which false-positived on every series-access
# native (`iClose`/`iOpen`/`iHigh`/`iLow`/`iTime`/`iVolume`/`iBars`/
# `iBarShift`/`iHighest`/`iLowest`/`iVolumeReal`/...) -- none of those
# ever creates or needs an `IndicatorRelease()`-managed handle.
#
# `IndicatorCreate` (G1.5 hardening): the generic handle-returning
# constructor was missing from this allowlist entirely, so
# `_check_handle_release`'s `creation_count` stayed 0 for a design that
# only ever used `IndicatorCreate(...)`, and the leak passed silently
# (`creation_count == 0` short-circuits the whole check). There is no
# `...OnArray` MQL4-style variant to add alongside it -- MQL5 has no such
# functions at all; a prior audit pass claimed otherwise and was wrong.
_INDICATOR_HANDLE_FUNCTIONS: tuple[str, ...] = (
    "iAC",
    "iAD",
    "iADX",
    "iADXWilder",
    "iAlligator",
    "iAMA",
    "iAO",
    "iATR",
    "iBearsPower",
    "iBands",
    "iBullsPower",
    "iCCI",
    "iChaikin",
    "iCustom",
    "iDEMA",
    "iDeMarker",
    "iEnvelopes",
    "iForce",
    "iFractals",
    "iFrAMA",
    "iGator",
    "iIchimoku",
    "IndicatorCreate",
    "iBWMFI",
    "iMomentum",
    "iMFI",
    "iMA",
    "iOsMA",
    "iMACD",
    "iOBV",
    "iSAR",
    "iRSI",
    "iRVI",
    "iStdDev",
    "iStochastic",
    "iTEMA",
    "iTriX",
    "iVIDyA",
    "iVolumes",
    "iWPR",
)
_INDICATOR_HANDLE_CREATE_PATTERN = re.compile(
    r"\b(?:" + "|".join(_INDICATOR_HANDLE_FUNCTIONS) + r")\s*\("
)
_INDICATOR_HANDLE_ASSIGNMENT_PATTERN = re.compile(
    r"\b([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(?:"
    + "|".join(_INDICATOR_HANDLE_FUNCTIONS)
    + r")\s*\("
)
_INDICATOR_RELEASE_PATTERN = re.compile(r"\bIndicatorRelease\s*\(")

# A2 (design.md § A2) -- SUPERSEDES the old G4.4 line-anchored pattern.
# `^[ \t]*CopyBuffer\s*\((?s:.*?)\)\s*;\s*$` only ever saw a bare call
# when `CopyBuffer` was the FIRST token on its own physical line, which
# is a line-LAYOUT property, not a "was the return value checked"
# property. Two probe-confirmed evasions defeated it:
#     int z = 0; CopyBuffer(h, 0, 0, 3, buf);   // prior statement, same line
#     if(true) CopyBuffer(h, 0, 0, 3, buf);     // wrapper
# Both are bare, unchecked calls; both were invisible to the anchor.
#
# The fix replaces the anchor with `_call_is_in_statement_position`, the
# SAME shared predicate A1 introduces: find every `CopyBuffer(`
# occurrence via this call-shape-only pattern, and classify EACH one by
# reasoning over its ENCLOSING STATEMENT rather than forward at how the
# line happens to be laid out (R3-6, design-round3.md § R3-6, item 9:
# this paragraph used to describe the classification in round 1's
# superseded SINGLE-PRECEDING-CHARACTER terms -- "preceded by `(`"/
# "preceded by `=`"/"preceded by `;`/`)`" -- 60 lines after the R2-A
# module comment above already explains why one character cannot decide
# this soundly; corrected to match the actual statement-level algorithm
# it has used since round 2). `if(CopyBuffer(...) < 3)` sits inside the
# `if`'s own unclosed `(` -- CONSUMED, still no finding;
# `const int n = CopyBuffer(...);` is an assignment's right-hand side --
# CONSUMED; both newly-caught rows above are the WHOLE statement's own
# discarded value -- DISCARDED, FAIL -- see design.md § A2's verification
# table for the full row-by-row proof both directions (that table is
# itself marked superseded by round 3's documentation pass; the ROW
# OUTCOMES it proves are unaffected, only the "preceding character"
# mechanism it describes is not how this predicate decides them).
#
# The G4.4 multi-line-argument tolerance this pattern needed is no
# longer necessary: `_call_is_in_statement_position` looks BACKWARD from
# the call's own start, so a call whose ARGUMENTS wrap onto further
# lines is classified identically regardless of where the call's own
# closing `)`/`;` end up landing. That regression risk is covered by an
# explicit test (design.md § A2).
_COPYBUFFER_CALL_PATTERN = re.compile(r"\bCopyBuffer\s*\(")

# TRADE_RESULT_UNCHECKED -- the same "the return value IS the outcome"
# contract `COPYBUFFER_UNCHECKED` enforces, applied to the mutating kernel
# wrappers that actually mutate position state. This module already
# owned the CONCEPT and applied it to exactly one function: the one
# reporting how many bars were copied. The wrappers below report whether an
# order reached the server at all, and until this check existed nothing
# stopped generated logic from discarding that answer.
#
# The failure mode is not hypothetical and not merely "an order was
# missed". A generated Expert that mirrors an assumed outcome into its
# own local state -- `Trade_CloseAllOwn(ctx); g_dir = 0;` -- desynchronises
# that state from the position that is still open, and every later
# decision reads the wrong one. Measured on a real EURUSD D1 run: three
# positions survived their own exit rule that way, one for 767 days,
# holding 46% of the backtest window and blocking every subsequent entry
# under `max_positions = 1`. The kernel already WARNS about this in
# prose (`TradeManagement.mqh`: "a truthy CTrade call return value alone
# is NOT sufficient", "return value alone does not mean the order was
# filled") -- a documented contract with no enforcement, which is
# precisely the shape of defect this module exists to close.
#
# `Trade_ResultIsSuccess` is deliberately NOT in the set. It is a pure
# predicate over a retcode: discarding it is dead code, not a state
# desynchronisation, and folding it in here would make a
# trade-integrity code fire for a readability problem.
#
# Spelled literally rather than fragment-assembled (contrast
# `_TRADE_BYPASS_PATTERN` above): these are the kernel's SANCTIONED
# wrappers, not forbidden call shapes, so an adjacent literal of the
# name carries none of the risk the deny set's assembly exists to
# avoid -- the allowlist messages in `_check_trade_bypass` already
# enumerate the audited entry points.
# One definition drives checked calls, aliases and direct-OnTick enforcement.
_DIRECT_TRADE_WRAPPERS = (
    "OpenLongPostFillBracket", "TightenOwnStop", "TightenOwnStopByTicket",
    "PlaceOwnStop", "CancelOwnStop", "OwnStopStatus",
)
_CHECKED_TRADE_WRAPPERS = (
    "OpenLong", "OpenShort", "CloseOwn", "CloseAllOwn", *_DIRECT_TRADE_WRAPPERS,
)
_TRADE_RESULT_CALL_PATTERN = re.compile(
    r"\bTrade_(?:" + "|".join(_CHECKED_TRADE_WRAPPERS) + r")\s*\("
)
# A macro alias hides the wrapper name from the statement-position parser.
# Reject object-like aliases, including parenthesized replacement forms,
# rather than approximating macro expansion.
_TRADE_RESULT_ALIAS_PATTERN = re.compile(
    r"^[ \t]*#[ \t]*define[ \t]+[A-Za-z_][A-Za-z0-9_]*[ \t]+"
    r"(?:\([ \t\n]*)*Trade_"
    r"(?:" + "|".join(_CHECKED_TRADE_WRAPPERS) + r")\b",
    re.MULTILINE,
)
_POST_FILL_BRACKET_ONTICK_PATTERN = re.compile(r"\bvoid\s+OnTick\s*\([^)]*\)\s*\{")
_ATTESTATION_RESULT_CALL_PATTERN = re.compile(
    r"\bRTB(?:AttestationEnd|AttestationInit|SegmentFinish)\s*\("
)

_SECRET_LITERAL_PATTERN = re.compile(
    r"(?i)\b\w*(?:password|token|api[_-]?key|secret)\w*\s*=\s*\"[^\"]*\""
)

# G2.1 / F1 (CRITICAL, judgment day round 2): the `RTB|<version>|<event>|
# <payload>` diagnostic marker (`SignalLogger.mqh`'s `Signal_Log`) is
# PRODUCED by the audited kernel alone -- `Signal_Log(ctx, event,
# payload)` takes free-text `event`/`payload` arguments and the kernel
# itself formats the `RTB|...` prefix via `PrintFormat` (kernel text,
# never scanned here). A generated `.mq5` therefore has NO legitimate
# reason to ever spell the marker literally inside its own text: any
# occurrence is definitionally an attempt to fabricate exactly the
# evidence Slice-3 semantic verification trusts (own signal/lot/
# ownership-count/indicator readings) without ever executing the
# declared logic.
#
# F1 fixed a real evasion of the original single-literal-adjacency
# pattern (`"[^"]*RTB\|[^"]*"`): MQL5's `+` string operator concatenates
# at RUNTIME, so `"RTB" + "|1.2.0|..."`, a three-way split
# (`"R" + "T" + "B|..."`), or separate literal ARGUMENTS to
# `StringFormat`/`PrintFormat` all assemble the exact byte sequence
# while no single string literal in the generated text ever spells
# `RTB|` as one adjacent substring. `_check_telemetry_forgery` below
# closes THAT by reasoning over the STATEMENT rather than the literal:
# see `_telemetry_forgery_statement_spans` for how the concatenation
# window is found.
#
# Schema/minting hardening round, DEFECT 1 -- F1's statement-level fix
# is STILL a text scan over string LITERALS, and a `%c`/`CharToString()`-
# style byte-by-byte assembly (`PrintFormat("%c%c%c%c%s", 82,84,66,124,
# "1.2.0|...")`, `CharToString(82)+CharToString(84)+...`) never spells
# `RTB|` as a string literal ANYWHERE in the generated text -- the
# marker exists only in the ASCII values of integer arguments, which no
# literal-text scan can resolve without executing the code. Chasing that
# class with a wider pattern is provably unwinnable (design intent,
# confirmed by execution): there is no marker-shaped substring left to
# widen a regex around. `_check_journal_write_bypass` below is the fix,
# and it does not chase the spelling at all -- it closes the CHANNEL.
# `good.mq5` (and every legitimate generated `.mq5`) has no reason to
# call `Print`/`PrintFormat`/`Comment`/`Alert`/`MessageBox`/`ArrayPrint`
# -- or any other direct MT5 Journal/chart-UI writer -- at all: the one
# sanctioned diagnostic path is `Signal_Log(ctx, event, payload)`, which
# lives in the audited kernel and formats the `RTB|...` prefix itself.
# Banning every direct writer denies an assembled marker string ANY
# destination, regardless of whether it was built by `+`, by a split, by
# separate format arguments, or by `%c`/`CharToString` -- the assembly
# technique stops mattering once nothing generated code calls can ever
# write it anywhere. `TELEMETRY_FORGERY` (this check) stays in place as
# a belt-and-braces literal-marker check; `JOURNAL_WRITE_BYPASS` is now
# the PRIMARY defense for this vector.
#
# Neither check makes the underlying evidence TRUE. Even with the
# channel closed to `Signal_Log` alone, nothing here (or anywhere in
# this module) verifies that a call site's `event`/`payload` VALUES
# describe what the strategy's logic actually did -- a candidate calling
# `Signal_Log(g_ctx, "SIGNAL_EVAL", "own=1;lot=999.0")` with fabricated
# field values compiles clean, passes every static check here, and
# writes a well-formed `RTB|...` line that is simply FALSE. That residual
# is a known, permanent architectural limit of text-based static
# analysis, not something either fix below claims to close -- Slice-3
# semantic verification's own cross-checks against the design (not this
# module) are the actual mitigation for a value-forgery attempt, and even
# those cannot prove a self-reported log line true in general.
_TELEMETRY_MARKER_TOKEN = "RTB|"

# CORRECTED (R3-4, FALSE POSITIVE, design-round3.md § R3-4): this used to
# assert "a ';' that survives into `code_view` is always a genuine
# top-level statement terminator" -- false for a `for` header, whose OWN
# clause semicolons (`for(int i=0; cond; i++)`) sit inside the `for(...)`
# parentheses and are not statement terminators either, even though
# `_tokenize` has nothing to do with them (they are real, un-blanked `;`
# characters, unlike the string-literal-interior case this comment
# correctly described). `_telemetry_forgery_statement_spans()` below is
# now BRACKET-AWARE precisely because of this: it only splits at a `;`
# sitting at paren/bracket depth zero. A ';' that IS a genuine statement
# terminator is still never confused with one INSIDE a string literal,
# for the reason this comment originally gave (`_tokenize` blanks a
# literal's interior content to spaces before this ever runs) -- that
# part was correct and is unchanged.

# One string literal's CONTENT, escape-aware (mirrors the tokenizer's
# own escape handling) so a literal carrying `\"` is read as one piece,
# not split early at the escaped quote.
_STRING_LITERAL_CONTENT_PATTERN = re.compile(r'"((?:[^"\\]|\\.)*)"')

# ---------------------------------------------------------------------
# JOURNAL_WRITE_BYPASS -- schema/minting hardening round, DEFECT 1's
# actual fix (see `_TELEMETRY_MARKER_TOKEN`'s comment above for the full
# "close the channel, not the spelling" rationale). A generated `.mq5`
# has exactly one sanctioned way to emit diagnostic evidence --
# `Signal_Log(ctx, event, payload)`, an audited kernel wrapper -- so it
# has NO legitimate reason to reach the MT5 Journal or chart UI by any
# OTHER path. Every native below is a DIRECT writer to one of those two
# surfaces:
#   - `Print`/`PrintFormat`/`ArrayPrint` -- the Experts/Journal log tab.
#   - `Alert`/`MessageBox` -- a modal popup (`Alert` also writes the
#     Journal).
#   - `Comment` -- the chart's top-left on-screen text overlay.
# None of these is a call-shape a machine-generated trading strategy
# ever legitimately needs; the fixed severity is FAIL, unconditionally,
# regardless of the call's arguments -- this check does not attempt to
# classify a particular call site as "safe" the way `SECRET_LITERAL`
# does for credential-shaped assignments. Matched as a CALL shape
# (`\bName\s*\(`), not a bare substring, for the same reason every other
# native check in this module is: a source that merely SPELLS one of
# these names inside an unrelated identifier (e.g. a variable named
# `g_CommentText`) must not fire.
_JOURNAL_PRINT_PATTERN = re.compile(r"\bPrint\s*\(")
_JOURNAL_PRINTFORMAT_PATTERN = re.compile(r"\bPrintFormat\s*\(")
_JOURNAL_ARRAYPRINT_PATTERN = re.compile(r"\bArrayPrint\s*\(")
_JOURNAL_ALERT_PATTERN = re.compile(r"\bAlert\s*\(")
_JOURNAL_MESSAGEBOX_PATTERN = re.compile(r"\bMessageBox\s*\(")
_JOURNAL_COMMENT_PATTERN = re.compile(r"\bComment\s*\(")

_JOURNAL_WRITE_CALL_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (_JOURNAL_PRINTFORMAT_PATTERN, "PrintFormat"),
    (_JOURNAL_PRINT_PATTERN, "Print"),
    (_JOURNAL_ARRAYPRINT_PATTERN, "ArrayPrint"),
    (_JOURNAL_ALERT_PATTERN, "Alert"),
    (_JOURNAL_MESSAGEBOX_PATTERN, "MessageBox"),
    (_JOURNAL_COMMENT_PATTERN, "Comment"),
)

# Bare (no trailing `(...)`) variant of the same name set -- used only by
# `_check_define_alias()`, for the identical alias-parity reason the
# trade/position/blocked-capability deny sets already have one: a
# `#define SILENT Print` + `SILENT("RTB|...")` would otherwise rename the
# call past every pattern above, which is keyed on the native's own
# spelling at the CALL site.
_JOURNAL_WRITE_BARE_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\bPrintFormat\b"), "PrintFormat"),
    (re.compile(r"\bPrint\b"), "Print"),
    (re.compile(r"\bArrayPrint\b"), "ArrayPrint"),
    (re.compile(r"\bAlert\b"), "Alert"),
    (re.compile(r"\bMessageBox\b"), "MessageBox"),
    (re.compile(r"\bComment\b"), "Comment"),
)

# H2 (Judgment Day fix round, schema/minting hardening -- blind judge A):
# the journal-writer alias arm of `_check_define_alias()` used to
# `.search()` these bare patterns over the WHOLE replacement text
# (`comment_free_view` preserves a string literal's interior content --
# see `_tokenize`'s docstring), including INSIDE a quoted string
# constant that `_SAFE_MACRO_REPLACEMENT_PATTERN` explicitly permits as
# harmless (`#define NOTE "No Comment"`, `#define BANNER "Print run
# summary"`). `Print`/`Comment`/etc. are ordinary English words, so a
# perfectly legal, non-executable string constant failed a clean
# strategy for no security reason. An alias only matters when the
# ENTIRE replacement resolves to a bare IDENTIFIER -- the one shape a
# `#define` can actually rename a call THROUGH -- optionally wrapped in
# the same single balanced-parens pair `_SAFE_MACRO_REPLACEMENT_PATTERN`
# already allows (`#define WRAPPED (Print)`); a quoted string, numeric
# literal, or any other syntax fragment can never be pasted into a call
# position, so it is inert text, not a name, and yields no match here.
# Scoped to ONLY the journal-writer arm for this fix -- the pre-existing
# trade/position/blocked-capability alias arms below run the identical
# unrestricted `.search()` over `replacement` and may share this exact
# false-positive shape (e.g. `#define NOTE "Buy the dip"`); that is a
# separate, pre-existing surface this fix deliberately does not touch.
_ALIAS_BARE_IDENTIFIER_PATTERN = re.compile(r"^\(?\s*([A-Za-z_]\w*)\s*\)?$", re.ASCII)

_BLOCKED_WEBREQUEST_PATTERN = re.compile(r"\bWebRequest\s*\(")
_BLOCKED_SOCKET_PATTERN = re.compile(r"\bSocket\w*\s*\(")
_BLOCKED_FILE_IO_PATTERN = re.compile(r"\bFile\w*\s*\(")
# A4 (cross-agent Judgment Day round 1, tasks.md 1.4): MQL5's folder
# natives (`FolderCreate`/`FolderDelete`/`FolderClean`) are a SEPARATE
# name family from `File*` -- `\bFile\w*\(` never matches a `Folder...`
# identifier at all, so the pre-hardening deny set had zero coverage for
# filesystem-directory manipulation despite banning ordinary file IO. A
# SECOND explicit pattern is used here (rather than widening `_BLOCKED_
# FILE_IO_PATTERN` to something like `\b(?:File|Folder)\w*\(`) so the
# `label` a finding reports stays accurate to which native actually
# fired -- `CopyFile`/`MoveFileEx` are Win32 API functions, reachable
# from MQL5 only via `#import`, which `_IMPORT_DIRECTIVE_PATTERN`
# already bans outright; they do not belong in an MQL5-native deny list.
_BLOCKED_FOLDER_PATTERN = re.compile(r"\bFolder(?:Create|Delete|Clean)\s*\(")
_BLOCKED_SHELL_PATTERN = re.compile(r"\bShellExecute\w*\s*\(")
# Exfiltration-shaped natives (sensitive tier, task 4): each sends data
# out of the terminal process by a channel this codebase never audits.
_BLOCKED_SENDMAIL_PATTERN = re.compile(r"\bSendMail\s*\(")
_BLOCKED_SENDFTP_PATTERN = re.compile(r"\bSendFTP\s*\(")
_BLOCKED_SENDNOTIFICATION_PATTERN = re.compile(r"\bSendNotification\s*\(")

_BLOCKED_CAPABILITY_CALL_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (_BLOCKED_WEBREQUEST_PATTERN, "WebRequest"),
    (_BLOCKED_SOCKET_PATTERN, "Socket*"),
    (_BLOCKED_FILE_IO_PATTERN, "File*"),
    (_BLOCKED_FOLDER_PATTERN, "Folder*"),
    (_BLOCKED_SHELL_PATTERN, "ShellExecute*"),
    (_BLOCKED_SENDMAIL_PATTERN, "SendMail"),
    (_BLOCKED_SENDFTP_PATTERN, "SendFTP"),
    (_BLOCKED_SENDNOTIFICATION_PATTERN, "SendNotification"),
)

# `#import` BLOCKED_CAPABILITY detection now runs on the COMMENT-FREE
# view (task 7): anchored to (non-comment) start-of-line so a commented-
# out `// #import "kernel32.dll"` -- inert code -- never counts.
_IMPORT_DIRECTIVE_PATTERN = re.compile(r"^[ \t]*#[ \t]*import\b", re.MULTILINE)

# ---------------------------------------------------------------------
# TRADE_BYPASS -- fragment-assembled deny patterns (design § "CRITICAL",
# mechanism 2). Every fragment below is individually innocuous; only
# the CONCATENATION at import time ever spells a forbidden call shape,
# and the concatenated result lives only in a runtime string / compiled
# `re.Pattern`, never as an adjacent literal in this file's own source.
# ---------------------------------------------------------------------

_FRAG_B = "B"
_FRAG_UY = "uy"
_FRAG_S = "S"
_FRAG_ELL = "ell"
_FRAG_ORDER = "Order"
_FRAG_SEND = "Send"
_FRAG_CHECK = "Check"
_FRAG_CALC = "Calc"
_FRAG_MARGIN = "Margin"
_FRAG_PROFIT = "Profit"
_FRAG_POSITION = "Position"
_FRAG_CLOSE = "Close"
_FRAG_MODIFY = "Modify"
_FRAG_OPEN = "Open"
_FRAG_LIMIT = "Limit"
_FRAG_STOP = "Stop"
_FRAG_ASYNC = "Async"
_FRAG_PARTIAL = "Partial"
_FRAG_DELETE = "Delete"
_FRAG_BY = "By"

_ASSEMBLED_BUY = _FRAG_B + _FRAG_UY
_ASSEMBLED_SELL = _FRAG_S + _FRAG_ELL
_ASSEMBLED_ORDER_SEND = _FRAG_ORDER + _FRAG_SEND
_ASSEMBLED_ORDER_SEND_ASYNC = _ASSEMBLED_ORDER_SEND + _FRAG_ASYNC
_ASSEMBLED_ORDER_CHECK = _FRAG_ORDER + _FRAG_CHECK
_ASSEMBLED_ORDER_CALC_MARGIN = _FRAG_ORDER + _FRAG_CALC + _FRAG_MARGIN
_ASSEMBLED_ORDER_CALC_PROFIT = _FRAG_ORDER + _FRAG_CALC + _FRAG_PROFIT
_ASSEMBLED_POSITION_CLOSE = _FRAG_POSITION + _FRAG_CLOSE
_ASSEMBLED_POSITION_MODIFY = _FRAG_POSITION + _FRAG_MODIFY
# Pending/position CTrade-family methods (task 2) -- reuses the same
# Buy/Sell/Order/Position fragments above, never spelling a forbidden
# shape as one adjacent literal.
_ASSEMBLED_BUY_LIMIT = _ASSEMBLED_BUY + _FRAG_LIMIT
_ASSEMBLED_BUY_STOP = _ASSEMBLED_BUY + _FRAG_STOP
_ASSEMBLED_SELL_LIMIT = _ASSEMBLED_SELL + _FRAG_LIMIT
_ASSEMBLED_SELL_STOP = _ASSEMBLED_SELL + _FRAG_STOP
_ASSEMBLED_POSITION_OPEN = _FRAG_POSITION + _FRAG_OPEN
_ASSEMBLED_ORDER_OPEN = _FRAG_ORDER + _FRAG_OPEN
_ASSEMBLED_POSITION_CLOSE_PARTIAL = _ASSEMBLED_POSITION_CLOSE + _FRAG_PARTIAL
_ASSEMBLED_ORDER_MODIFY = _FRAG_ORDER + _FRAG_MODIFY
_ASSEMBLED_ORDER_DELETE = _FRAG_ORDER + _FRAG_DELETE
# Remaining CTrade-family members the original deny set omitted: the
# opposing-position close and the two stop-limit pending orders. Each is
# a real trade-mutation entry point, so each belongs here regardless of
# the fact that reaching one still requires a trade object (which
# `_CTRADE_CONSTRUCTION_PATTERN` catches on its own) -- defense in depth
# means neither layer is load-bearing alone.
_ASSEMBLED_POSITION_CLOSE_BY = _ASSEMBLED_POSITION_CLOSE + _FRAG_BY
_ASSEMBLED_BUY_STOP_LIMIT = _ASSEMBLED_BUY_STOP + _FRAG_LIMIT
_ASSEMBLED_SELL_STOP_LIMIT = _ASSEMBLED_SELL_STOP + _FRAG_LIMIT

_TRADE_BYPASS_NAMES: tuple[str, ...] = (
    _ASSEMBLED_BUY,
    _ASSEMBLED_SELL,
    _ASSEMBLED_ORDER_SEND,
    _ASSEMBLED_ORDER_SEND_ASYNC,
    _ASSEMBLED_ORDER_CHECK,
    _ASSEMBLED_ORDER_CALC_MARGIN,
    _ASSEMBLED_ORDER_CALC_PROFIT,
    _ASSEMBLED_POSITION_CLOSE,
    _ASSEMBLED_POSITION_MODIFY,
    _ASSEMBLED_BUY_LIMIT,
    _ASSEMBLED_BUY_STOP,
    _ASSEMBLED_SELL_LIMIT,
    _ASSEMBLED_SELL_STOP,
    _ASSEMBLED_POSITION_OPEN,
    _ASSEMBLED_ORDER_OPEN,
    _ASSEMBLED_POSITION_CLOSE_PARTIAL,
    _ASSEMBLED_ORDER_MODIFY,
    _ASSEMBLED_ORDER_DELETE,
    _ASSEMBLED_POSITION_CLOSE_BY,
    _ASSEMBLED_BUY_STOP_LIMIT,
    _ASSEMBLED_SELL_STOP_LIMIT,
)

_TRADE_BYPASS_PATTERN = re.compile(r"(?:\.|\b)(?:" + "|".join(_TRADE_BYPASS_NAMES) + r")\s*\(")

# Bare (no trailing `(...)`) variant of the same assembled name set --
# used only by `_check_define_alias()`, since a `#define` replacement
# aliases a NAME, not a call site.
_TRADE_BYPASS_BARE_PATTERN = re.compile(r"\b(?:" + "|".join(_TRADE_BYPASS_NAMES) + r")\b")

_BLOCKED_CAPABILITY_BARE_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\bWebRequest\b"), "WebRequest"),
    (re.compile(r"\bSocket\w*\b"), "Socket*"),
    (re.compile(r"\bFile\w*\b"), "File*"),
    (re.compile(r"\bFolder(?:Create|Delete|Clean)\b"), "Folder*"),
    (re.compile(r"\bShellExecute\w*\b"), "ShellExecute*"),
    (re.compile(r"\bSendMail\b"), "SendMail"),
    (re.compile(r"\bSendFTP\b"), "SendFTP"),
    (re.compile(r"\bSendNotification\b"), "SendNotification"),
)

# Broadened beyond the bare `CTrade` std-lib class name (task 2) to
# catch any `C...Trade`-family class (e.g. a custom `CExpertTrade`
# subclass) -- allowlist inversion (the kernel's audited `Trade_*`
# wrappers) stays the PRIMARY defense; this is a secondary, broader net
# over direct trade-object construction.
# Matches a `C...Trade` identifier -- one ENDING in `Trade`, which is
# the std-lib naming shape (`CTrade`, `CExpertTrade`). It deliberately
# does NOT match `CTradeManager`/`CMyTradeHelper`, and that gap is
# accepted rather than closed: widening the tail to `\w*` would also
# flag ordinary generated identifiers like `CurrentTradeCount`, turning
# a secondary net into a source of false FAILs on legitimate
# strategies. The PRIMARY defense does not depend on the class name at
# all -- `_TRADE_BYPASS_PATTERN` matches the trade-mutation METHOD call
# (`.PositionOpen(`, the buy/sell methods, ...) whatever the object is
# called, so a differently-named wrapper class still cannot actually
# touch a position without being caught.
_CTRADE_CONSTRUCTION_PATTERN = re.compile(r"\bC\w*Trade\b")

_DEFINE_DIRECTIVE_PATTERN = re.compile(
    r"^[ \t]*#[ \t]*define[ \t]+(\w+)[ \t]+(.+?)[ \t]*$", re.MULTILINE
)

# A6 (cross-agent Judgment Day round 1, tasks.md 1.6): `_DEFINE_DIRECTIVE_
# PATTERN` above requires a mandatory `[ \t]+` (at least one whitespace
# character) between the macro NAME and a captured REPLACEMENT token --
# `#define BARE` with NOTHING at all after the name (immediate end of
# line) has no whitespace left to satisfy that requirement, so the whole
# pattern fails to match the line at all. That makes a no-replacement
# `#define` invisible to BOTH `_check_macro_replacement_shape` (nothing
# to classify) and `_check_define_alias` (nothing to resolve as a
# potential alias) -- a coverage hole, not a "safe" shape; an empty
# replacement is not one of the documented-safe constant/identifier/
# string forms `_SAFE_MACRO_REPLACEMENT_PATTERN` enumerates, it is
# simply unaccounted for. This companion pattern recognises the
# no-replacement shape directly (`[ \t]*$` after the name -- zero or
# more trailing whitespace, then end of line) rather than restructuring
# `_DEFINE_DIRECTIVE_PATTERN` to make its replacement group optional,
# which would risk the replacement group capturing an empty string in
# places that pattern's other consumers do not expect.
_DEFINE_NO_REPLACEMENT_PATTERN = re.compile(r"^[ \t]*#[ \t]*define[ \t]+(\w+)[ \t]*$", re.MULTILINE)

# Function-like macro obfuscation class (CRITICAL remediation, round 2):
# a `#define NAME(...) replacement` -- the macro NAME immediately
# followed by `(`, no space -- lets a generator wrap ANY call shape
# (e.g. a generic `EXEC(obj,fn)` -> `obj.fn(...)` helper) behind an
# opaque macro invocation that never spells the real call site as an
# adjacent literal anywhere the macro is USED. A regex cannot safely
# expand a function-like macro the way a real C preprocessor would --
# expansion would require full argument-substitution semantics, and
# getting that wrong would either miss real bypasses or false-positive
# on innocent ones. So this module closes the vector a different way:
# it bans the DIRECTIVE itself, unconditionally, rather than attempting
# to expand and re-scan its replacement text. `_DEFINE_DIRECTIVE_PATTERN`
# above (the object-like alias check) requires whitespace between the
# macro name and its replacement, so it never matches a function-like
# `#define` at all -- this pattern is the dedicated catch for that case.
_FUNCTION_MACRO_DEFINE_PATTERN = re.compile(r"^[ \t]*#[ \t]*define[ \t]+\w+\(", re.MULTILINE)

# The ONLY replacement shapes an object-like `#define` may carry: a
# numeric literal, a single bare identifier, or a quoted string.
#
# Banning everything else closes the residual class `_check_define_
# alias` cannot reason about -- a replacement that is not a NAME at all
# but a fragment of SYNTAX. The concrete case that motivated this:
# `#define LP (` turns `<forbidden> LP 1,2)` into a real call after
# preprocessing, while the call-shape patterns (which all require the
# opening parenthesis to follow the name directly) see nothing, and the
# alias check sees a replacement containing no forbidden name. The same
# trick generalises to any punctuation the preprocessor will happily
# paste back into a call site.
#
# An identifier replacement is still permitted because that is the one
# shape `_check_define_alias` CAN resolve and deny; a numeric or string
# constant cannot form a call site at all.
#
# `re.ASCII` matters here: Python's `\d`/`\w` are Unicode-aware by
# default, so an Arabic-Indic digit or a homoglyph identifier would be
# classified "safe" while being no such thing to a C preprocessor. This
# pattern's whole job is to decide what this module is willing to
# reason about, so it must recognise only the tokens MQL5 itself does.
#
# The char-literal branch is deliberate: `#define CSV_SEP ','` is an
# ordinary, harmless constant, and rejecting it would fail a legitimate
# strategy for no security gain. A single character between quotes
# cannot assemble a call site any more than a numeric literal can.
#
# So is the OPTIONAL surrounding pair of parentheses. `#define MAX_LOTS
# (10.0)` is not merely legal, it is the recommended C idiom -- the
# parentheses are what stop the replacement from re-associating at its
# use site. The first version of this rule rejected it, which punished
# precisely the careful spelling and would have failed legitimate
# generated code. One balanced pair around a constant or a single
# identifier cannot form a call: a call needs the parenthesis to FOLLOW
# a name, and here it encloses one.
_SAFE_MACRO_CONSTANT = r"(?:[+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?|\w+|\"[^\"]*\"|'[^']*')"
# Either a bare constant or exactly ONE balanced pair around it -- never
# a stray `(` or `)`, which is the syntax fragment this rule exists to
# refuse in the first place.
_SAFE_MACRO_REPLACEMENT_PATTERN = re.compile(
    rf"^(?:{_SAFE_MACRO_CONSTANT}|\({_SAFE_MACRO_CONSTANT}\))$",
    re.ASCII,
)

# ---------------------------------------------------------------------
# G1.1 -- invisible-whitespace normalization, narrowed to directive
# position (F2, WARNING, judgment day round 2 -- see
# `_normalize_directive_whitespace`'s docstring for the full fix; this
# comment covers what a real preprocessor recognises and why).
#
# Every directive pattern in this module is anchored `^[ \t]*#`, which
# only ever recognises the plain ASCII space and tab as "whitespace
# before the directive". A C-style preprocessor recognises more: `\f`
# (form feed, U+000C) and `\v` (vertical tab, U+000B) are ordinary
# white-space characters to the compiler, and a leading BOM (U+FEFF,
# `verification.py` reads the workspace copy with `encoding="utf-8"`,
# not `utf-8-sig`, so the byte sequence survives into the text this
# module analyses) is likewise skipped by a real preprocessor before the
# first token. None of `^[ \t]*#`, `_CONDITIONAL_COMPILATION_PATTERN`,
# `_IMPORT_DIRECTIVE_PATTERN`, or `_FUNCTION_MACRO_DEFINE_PATTERN` ever
# recognised these -- a directive prefixed by one of them was a REAL
# directive to the compiler and completely invisible to every anchored
# check here (the concrete case that motivated this: `\f#if 0` /
# `\f#endif` wrapping the five kernel includes reported a clean bill
# while the compiler saw none of them).
#
# Resolving this soundly means enumerating every character a real
# preprocessor treats as insignificant whitespace, which this module has
# no authoritative source for beyond the ASCII forms and the BOM -- so,
# consistent with the "ban outright rather than try to resolve"
# discipline used for line continuations and function-like macros, this
# pass NORMALIZES rather than silently accepts: every such character
# (plus, defensively, any other Unicode "space separator" (`Zs`) or
# "format" (`Cf`) character -- categories a real lexer could plausibly
# treat as insignificant even though this module has no proof MQL5's
# does) is replaced with a single plain space, ONE CHARACTER FOR ONE
# CHARACTER so no line number or byte offset downstream ever shifts, and
# a FAIL-severity finding is emitted naming the character and its line
# so the substitution is never silent. `\n`/`\r` are excluded (handled
# by `run_static_checks`'s own CRLF normalization and never whitespace
# THIS pass needs to touch), and the plain ASCII space/tab are excluded
# (they were never the problem -- `"  #define Fire OrderSend"` must
# keep working exactly as it does today).
_BOM = "\N{ZERO WIDTH NO-BREAK SPACE}"  # U+FEFF, the byte-order-mark codepoint
_INVISIBLE_WHITESPACE_LITERALS: frozenset[str] = frozenset({"\x0b", "\x0c", _BOM})


def _is_invisible_whitespace(ch: str) -> bool:
    if ch in (" ", "\t", "\n", "\r"):
        return False
    if ch in _INVISIBLE_WHITESPACE_LITERALS:
        return True
    return unicodedata.category(ch) in ("Zs", "Cf")


def _describe_whitespace_char(ch: str) -> str:
    try:
        name = unicodedata.name(ch)
    except ValueError:
        name = "UNNAMED CONTROL CHARACTER"
    return f"{name} (U+{ord(ch):04X})"


def _normalize_directive_whitespace(
    code_view: str, comment_free_view: str
) -> tuple[str, str, tuple[tuple[int, str], ...]]:
    """Narrowed G1.1 pass (F2, WARNING, judgment day round 2): runs
    AFTER `_tokenize`, not before it, and only ever touches a character
    that is BOTH invisible whitespace AND sits on a line whose first
    real content (as `_tokenize` already resolved it) is a `#`-directive
    prefix -- exactly the vector this normalization exists to defend
    (`\\f#if 0`, `\\v#endif`, a leading BOM immediately before a
    directive). Two problems with the original whole-source, pre-
    tokenize pass this replaces:

    (a) it FAILED a generated EA whose `Print()` text or a `//`/`/* */`
        comment legitimately carried a decorative non-ASCII space (e.g.
        U+00A0) anywhere in the file, with no directive anywhere near
        it -- SUSPICIOUS_WHITESPACE fired on every such occurrence,
        ANYWHERE, not just ones that could hide a directive;
    (b) it ran BEFORE `_tokenize` and rewrote those bytes
        UNCONDITIONALLY, so `_check_secret_literal`/`_check_telemetry_
        forgery` (both keyed off `comment_free_view`, the literal-VALUE
        view) analysed text that already differed from what a real
        compiler saw -- a candidate's own string/comment content was
        silently mutated before any check ever looked at its actual
        value.

    Running after `_tokenize` instead fixes both for free: `code_view`
    already reduces every string-literal INTERIOR and every comment to
    plain ASCII spaces regardless of what character was really there
    (`_tokenize`'s own blanking, unconditional on character identity),
    so an invisible-whitespace character that was inside one of those
    already reads as an ordinary `" "` by the time this pass runs and is
    never found here at all -- there is nothing left to normalize or
    fail on for that case. Only a character genuinely in CODE state
    (never string/comment) can still appear as itself in `code_view`,
    which is exactly the case this pass needs to look at.
    `comment_free_view` is rewritten at the identical offsets (the two
    views stay in lockstep, sharing every non-string/comment character),
    but a string/comment's OWN content in that view is completely
    unaffected -- it is only ever rewritten at a position `code_view`
    has just proven is genuine code.

    Line-scanning (not a single anchored pattern, since the character
    set to recognise is open-ended -- see `_is_invisible_whitespace`):
    for each physical line, skip every leading ASCII space/tab AND
    invisible-whitespace character; if the first character reached this
    way is `#`, the WHOLE line is a directive candidate, and every
    invisible-whitespace character anywhere on it (not just the leading
    run -- `#<char>include`/`#<char>define`'s own internal `[ \\t]*`
    gaps need the identical defense) is replaced with a plain space and
    reported. A line that is NOT a directive candidate is left
    completely untouched, in both views -- matching the "not decorative
    characters inside a string or comment" scope this fix narrows to,
    and it also means an invisible-whitespace character sitting in
    ordinary, non-directive CODE is left alone too: every call-shape
    pattern in this module (`_TRADE_BYPASS_PATTERN` and friends) already
    matches Unicode whitespace via a bare `\\s`, which needs no defense
    at all -- only the directive patterns are anchored on literal
    `[ \\t]` and had a real gap to close."""
    code_chars = list(code_view)
    comment_free_chars = list(comment_free_view)
    hits: list[tuple[int, str]] = []

    n = len(code_view)
    line_start = 0
    line_number = 1
    while line_start <= n:
        newline_pos = code_view.find("\n", line_start)
        line_end = newline_pos if newline_pos != -1 else n

        j = line_start
        while j < line_end and (
            code_view[j] in (" ", "\t") or _is_invisible_whitespace(code_view[j])
        ):
            j += 1

        if j < line_end and code_view[j] == "#":
            for k in range(line_start, line_end):
                if _is_invisible_whitespace(code_view[k]):
                    hits.append((line_number, code_view[k]))
                    code_chars[k] = " "
                    comment_free_chars[k] = " "

        if newline_pos == -1:
            break
        line_start = newline_pos + 1
        line_number += 1

    return "".join(code_chars), "".join(comment_free_chars), tuple(hits)


def _check_suspicious_whitespace(
    whitespace_hits: tuple[tuple[int, str], ...],
) -> list[StaticFinding]:
    return [
        StaticFinding(
            code=StaticCheckCode.SUSPICIOUS_WHITESPACE,
            severity=StaticSeverity.FAIL,
            message=(
                f"invisible whitespace character {_describe_whitespace_char(ch)} was "
                "normalized to a plain space before analysis -- it sits before or inside a "
                "'#'-directive prefix, which is legal preprocessor whitespace invisible to "
                "every anchored check in this module (design § G1.1)"
            ),
            line=line,
        )
        for line, ch in whitespace_hits
    ]


def _tokenize(source: str) -> tuple[str, str, str]:
    """ONE single-pass tokenizer (task 1) walking `source` exactly once,
    tracking exactly one of five states at a time -- `code`,
    `line_comment` (`//`), `block_comment` (`/* */`), `string`
    (`"..."`), `char` (`'...'`) -- and producing BOTH views in lockstep:

    - `code_view`: comments AND string/char-literal CONTENTS blanked
      (quote delimiters kept), everything else preserved byte-for-byte
      (including every newline, so line numbers stay accurate). This is
      what every call/keyword-SHAPE check below runs against.
    - `comment_free_view`: comments blanked, string/char-literal
      CONTENT preserved -- used by checks that need an actual literal's
      VALUE (`_check_secret_literal`) or a directive's quoted/replacement
      text (`_check_kernel_includes`, the `#import` check inside
      `_check_blocked_capability`, `_check_define_alias`).
    - `final_state` (G1.2): the state the tokenizer ended in. `run_static_
      checks()` raises `UNTERMINATED_LITERAL` when this is `"string"`,
      `"char"` or `"block_comment"` -- each means the source ran out
      before a literal/comment closed, and every character from the
      opening delimiter to EOF was blanked into `code_view` as a result,
      making the whole remainder of the file invisible to every
      call-shape check. `"line_comment"` is deliberately NOT one of
      these: a trailing `//` comment with no final newline is ordinary,
      well-formed MQL5 (a line comment is terminated by EOF exactly as
      validly as by a newline), so ending there is not a defect.

    Critically, a `/*` or `//` seen WHILE `state == "string"` or
    `state == "char"` never opens a comment (a string like `"/*"` no
    longer swallows the rest of the file looking for a `*/` that may
    live inside another string entirely), a quote seen while in a
    comment never opens a string, and a BACKSLASH-escaped quote
    (`\\"` inside a string, `\\'` inside a char literal) never closes
    that literal early -- the two bugs the old two-pass
    `_strip_block_comments` + `_strip_line` implementation had, which
    let a generated `.mq5` hide a real trade-bypass call site behind a
    comment-shaped string literal.

    G4.3: a backslash immediately followed by a newline WHILE
    `state == "line_comment"` is preserved literally in both views
    (instead of being blanked like the rest of the comment's content).
    The C/MQL5 preprocessor splices a backslash-terminated physical line
    onto the next one BEFORE it ever recognizes `//` at all, so a line
    comment ending in a trailing backslash does not really end at that
    newline as far as the compiler is concerned -- but emulating true
    splicing would mean treating the NEXT physical line as still-
    commented code, which every other check in this module would then
    need to special-case. Instead (this module's usual answer to a
    construct it cannot soundly resolve) the construct is banned
    outright: preserving the backslash is what lets
    `_LINE_CONTINUATION_PATTERN` -- which already bans the same shape in
    `state == "code"` -- catch this one too, with no new pattern or code
    needed."""
    n = len(source)
    code_out: list[str] = []
    comment_free_out: list[str] = []

    state = "code"
    i = 0
    while i < n:
        ch = source[i]

        if ch == "\n":
            code_out.append("\n")
            comment_free_out.append("\n")
            if state == "line_comment":
                state = "code"
            i += 1
            continue

        two = source[i : i + 2]

        if state == "code":
            if two == "//":
                state = "line_comment"
                code_out.append("  ")
                comment_free_out.append("  ")
                i += 2
                continue
            if two == "/*":
                state = "block_comment"
                code_out.append("  ")
                comment_free_out.append("  ")
                i += 2
                continue
            if ch == '"':
                state = "string"
                code_out.append('"')
                comment_free_out.append('"')
                i += 1
                continue
            if ch == "'":
                state = "char"
                code_out.append("'")
                comment_free_out.append("'")
                i += 1
                continue
            code_out.append(ch)
            comment_free_out.append(ch)
            i += 1
            continue

        if state == "line_comment":
            if ch == "\\" and i + 1 < n and source[i + 1] == "\n":
                # G4.3 -- see this function's docstring: preserve the
                # splice literally so `_LINE_CONTINUATION_PATTERN` sees
                # it, instead of blanking it like the rest of the
                # comment.
                code_out.append("\\")
                comment_free_out.append("\\")
                i += 1
                continue
            code_out.append(" ")
            comment_free_out.append(" ")
            i += 1
            continue

        if state == "block_comment":
            if two == "*/":
                state = "code"
                code_out.append("  ")
                comment_free_out.append("  ")
                i += 2
                continue
            code_out.append(" ")
            comment_free_out.append(" ")
            i += 1
            continue

        if state == "string" or state == "char":
            closing_quote = '"' if state == "string" else "'"
            if ch == "\\" and i + 1 < n:
                escaped = source[i + 1]
                code_out.append(" ")
                code_out.append("\n" if escaped == "\n" else " ")
                comment_free_out.append(ch)
                comment_free_out.append(escaped)
                i += 2
                continue
            if ch == closing_quote:
                state = "code"
                code_out.append(closing_quote)
                comment_free_out.append(closing_quote)
                i += 1
                continue
            code_out.append(" ")
            comment_free_out.append(ch)
            i += 1
            continue

        # Unreachable -- every state above is handled.
        i += 1

    return "".join(code_out), "".join(comment_free_out), state


def _line_of(text: str, position: int) -> int:
    return text.count("\n", 0, position) + 1


# G1.2: which terminal tokenizer states mean "ran off the end of the
# file without closing" -- see `_tokenize`'s docstring for why
# `"line_comment"` is excluded (EOF is a perfectly valid way to end one).
_UNTERMINATED_STATES: frozenset[str] = frozenset({"string", "char", "block_comment"})

_UNTERMINATED_STATE_LABELS: dict[str, str] = {
    "string": 'a string literal (")',
    "char": "a char literal (')",
    "block_comment": "a block comment (/* */)",
}


def _check_unterminated_literal(final_state: str, source: str) -> list[StaticFinding]:
    """G1.2: `_tokenize` entering `state == "string"` (or `"char"`/
    `"block_comment"`) on an opening delimiter and never finding a
    matching close means every character from that delimiter to EOF was
    blanked into `code_view` -- the whole remainder of the generated
    file becomes invisible to every call-shape check this module runs
    (TRADE_BYPASS and POSITION_BYPASS included), letting a trailing
    trade-mutation or position-query call sail through unseen. Reported
    against the LAST line of the (already CRLF-normalized) source, since
    that is where the unterminated construct's absence-of-a-close is
    discovered."""
    if final_state not in _UNTERMINATED_STATES:
        return []
    return [
        StaticFinding(
            code=StaticCheckCode.UNTERMINATED_LITERAL,
            severity=StaticSeverity.FAIL,
            message=(
                f"source ends while still inside {_UNTERMINATED_STATE_LABELS[final_state]} -- "
                "everything from its opening delimiter to end-of-file is invisible to every "
                "other check in this module"
            ),
            line=_line_of(source, len(source)),
        )
    ]


def _check_kernel_includes(code_view: str, comment_free_view: str) -> list[StaticFinding]:
    """The `#include` set is an exact ALLOWLIST, not a presence check.

    Every `#include` DIRECTIVE POSITION is located in `code_view` (task 7,
    reinforced G4.2), never `comment_free_view`: a commented-out
    `// #include "../Include/RTB/SignalLogger.mqh"` is inert code and
    must NOT count as satisfying the kernel-include contract, AND (G4.2)
    two ADJACENT string literals whose CONTENT happens to spell
    `#include "..."` at the seam -- e.g. `Print("#include " "../x.mqh");`
    -- must not be mistaken for a real directive either. `code_view`
    blanks every string/char-literal's INTERIOR content to spaces while
    keeping delimiters, so a `#include` sequence that is really just
    string CONTENT is blanked to spaces there too and this scan's own
    `#[ \\t]*include\\b` head pattern cannot match it at all -- only a
    directive that is genuinely CODE (never string content, never inside
    a comment) keeps its `#include` text intact in `code_view`. The
    actual quoted/angle-bracket OPERAND text is then read back out of
    `comment_free_view` at the identical offsets `_tokenize` guarantees
    both views share.

    Three rules, all required (see `_KERNEL_INCLUDE_PATHS` for why the
    first one compares whole paths rather than basenames):

    1. Every one of the five kernel paths must appear VERBATIM, quoted.
    2. NO other `#include` may appear at all -- quoted or angle-bracket.
       `run_static_checks()` analyses exactly one `.mq5` TEXT, so any
       additional translation unit it pulls in is code that reaches the
       compiler while never passing through a single check in this
       module. Whatever such a file contains -- a trade-mutation call, a
       blocked capability, a shadowing redefinition of a kernel wrapper
       -- would be invisible here. Banning the directive is the only
       sound answer available to a single-file text analyser.
    3. (G1.3) An `#include` whose operand is NEITHER a quoted path NOR
       an angle-bracket path -- `#include HELPER`, where `HELPER` is
       itself `#define`d to a quoted string elsewhere -- is `MACRO_
       INCLUDE`: a text scanner cannot resolve what the preprocessor
       will substitute there (the same "ban outright" answer this module
       gives to function-like macros and line-splices), so the form is
       refused unconditionally rather than partially resolved.
    4. (F5, WARNING, judgment day round 2) An operand that DOES start
       like a quoted or angle-bracket path but never finds its closing
       delimiter is a different defect from rule 3 -- it IS one of the
       two recognised shapes, just malformed -- so it is never `MACRO_
       INCLUDE` (which design-slice2.md defines only for an operand
       matching NEITHER shape). The two malformed cases are not
       symmetric, though:

       - An unterminated QUOTED operand raises no finding of its own
         here at all. `_tokenize` can only fail to find a closing `"`
         for THIS opening quote when no `"` exists anywhere later in
         the file -- which means the tokenizer itself is still in
         `state == "string"` at EOF, and `_check_unterminated_literal`
         already reports that exact condition as `UNTERMINATED_LITERAL`.
         Raising a second finding for the identical underlying defect,
         under a code that misdescribes it, would only add noise.
       - An unterminated ANGLE-BRACKET operand is NOT implied by
         anything else this module checks: `<`/`>` are ordinary code
         characters to `_tokenize` (never a string/comment
         state-transition trigger), so a missing closing `>` is a
         genuinely distinct defect. It gets its own accurate code,
         `MALFORMED_INCLUDE_OPERAND`.
    """
    findings: list[StaticFinding] = []
    quoted: list[tuple[str, int]] = []

    for head in _INCLUDE_DIRECTIVE_HEAD_PATTERN.finditer(code_view):
        line = _line_of(code_view, head.start())
        operand_start = head.end()
        lead_char = code_view[operand_start] if operand_start < len(code_view) else ""

        if lead_char == '"':
            close = code_view.find('"', operand_start + 1)
            if close == -1:
                # F5 -- see this function's docstring, rule 4: no finding
                # here. `_check_unterminated_literal` already reports
                # this exact tokenizer state (`final_state == "string"`)
                # as UNTERMINATED_LITERAL; this include's operand can
                # never fail to find a closing quote any other way.
                continue
            quoted.append((comment_free_view[operand_start + 1 : close], line))
            continue

        if lead_char == "<":
            close = code_view.find(">", operand_start + 1)
            if close == -1:
                findings.append(
                    StaticFinding(
                        code=StaticCheckCode.MALFORMED_INCLUDE_OPERAND,
                        severity=StaticSeverity.FAIL,
                        message=(
                            "#include has an unterminated angle-bracket operand (no closing "
                            "'>' found)"
                        ),
                        line=line,
                    )
                )
                continue
            angle_path = code_view[operand_start + 1 : close]
            findings.append(
                StaticFinding(
                    code=StaticCheckCode.EXTRA_INCLUDE,
                    severity=StaticSeverity.FAIL,
                    message=(
                        f"#include <{angle_path}> resolves outside this workspace entirely "
                        "(the terminal's shared Include tree) and is never permitted in "
                        "generated code"
                    ),
                    line=line,
                )
            )
            continue

        findings.append(
            StaticFinding(
                code=StaticCheckCode.MACRO_INCLUDE,
                severity=StaticSeverity.FAIL,
                message=(
                    "#include operand is neither a quoted path nor an angle-bracket path -- "
                    "a macro-indirected #include cannot be resolved by text analysis and is "
                    "never permitted in generated code"
                ),
                line=line,
            )
        )

    included_paths = {path for path, _line in quoted}

    for canonical_path in _KERNEL_INCLUDE_PATHS:
        if canonical_path not in included_paths:
            findings.append(
                StaticFinding(
                    code=StaticCheckCode.KERNEL_INCLUDE_MISSING,
                    severity=StaticSeverity.FAIL,
                    message=(
                        f"missing required kernel #include {canonical_path!r} -- the exact "
                        "path is required; a same-named file at any other path is not the "
                        "audited kernel"
                    ),
                    line=1,
                )
            )

    for path, line in quoted:
        if path in _KERNEL_INCLUDE_PATHS:
            continue
        findings.append(
            StaticFinding(
                code=StaticCheckCode.EXTRA_INCLUDE,
                severity=StaticSeverity.FAIL,
                message=(
                    f"#include {path!r} is not one of the five audited kernel includes; "
                    "generated code is one single translation unit and may not pull in any "
                    "other file (its contents would never be statically analysed)"
                ),
                line=line,
            )
        )

    return findings


def _check_conditional_compilation(comment_free_view: str) -> list[StaticFinding]:
    """Any preprocessor conditional (see
    `_CONDITIONAL_COMPILATION_PATTERN` for why this is a ban rather than
    an evaluation)."""
    return [
        StaticFinding(
            code=StaticCheckCode.CONDITIONAL_COMPILATION,
            severity=StaticSeverity.FAIL,
            message=(
                f"conditional compilation ({match.group(0).strip()!r}) is never permitted in "
                "generated code: it splits the text this validator reads from the text the "
                "compiler builds, so an inactive branch can satisfy a check it never really "
                "satisfies -- kernel #includes wrapped in '#if 0' being the concrete case"
            ),
            line=_line_of(comment_free_view, match.start()),
        )
        for match in _CONDITIONAL_COMPILATION_PATTERN.finditer(comment_free_view)
    ]


def _check_line_continuation(code_view: str) -> list[StaticFinding]:
    """A backslash line-splice outside a string/comment (see
    `_LINE_CONTINUATION_PATTERN` for the full rationale)."""
    return [
        StaticFinding(
            code=StaticCheckCode.LINE_CONTINUATION,
            severity=StaticSeverity.FAIL,
            message=(
                "backslash line-continuation is never permitted in generated code: the "
                "preprocessor splices the joined lines before any text-based check reads "
                "them, which can split a forbidden identifier across two lines or carry a "
                "#define replacement onto a line the directive scan never sees"
            ),
            line=_line_of(code_view, match.start()),
        )
        for match in _LINE_CONTINUATION_PATTERN.finditer(code_view)
    ]


@dataclass(frozen=True, slots=True)
class _InputDecl:
    mql5_type: str
    name: str
    line: int


def _parse_input_decls(code_view: str) -> tuple[_InputDecl, ...]:
    return tuple(
        _InputDecl(
            mql5_type=match.group(1), name=match.group(2), line=_line_of(code_view, match.start())
        )
        for match in _INPUT_DECL_PATTERN.finditer(code_view)
    )


def _check_input_contract(
    decls: tuple[_InputDecl, ...], design: StrategyDesign
) -> list[StaticFinding]:
    findings: list[StaticFinding] = []
    by_name: dict[str, _InputDecl] = {decl.name: decl for decl in decls}

    for reserved_name in sorted(RESERVED_INPUT_NAMES):
        reserved_decl = by_name.get(reserved_name)
        if reserved_decl is None:
            findings.append(
                StaticFinding(
                    code=StaticCheckCode.RESERVED_INPUT_MISSING,
                    severity=StaticSeverity.FAIL,
                    message=f"missing reserved kernel input {reserved_name!r}",
                    line=1,
                )
            )
            continue
        # A5: presence alone is not enough -- a reserved input declared
        # with the WRONG MQL5 type satisfies RESERVED_INPUT_MISSING's
        # absence check while never actually binding to what the kernel
        # (or the design-contract field it backs) expects.
        expected_reserved_type = _RESERVED_INPUT_TYPES.get(reserved_name)
        if (
            expected_reserved_type is not None
            and reserved_decl.mql5_type != expected_reserved_type
        ):
            findings.append(
                StaticFinding(
                    code=StaticCheckCode.INPUT_TYPE_MISMATCH,
                    severity=StaticSeverity.FAIL,
                    message=(
                        f"reserved kernel input {reserved_name!r} declared as "
                        f"{reserved_decl.mql5_type!r}, expected {expected_reserved_type!r}"
                    ),
                    line=reserved_decl.line,
                )
            )

    for parameter in design.parameters:
        decl = by_name.get(parameter.name)
        if decl is None:
            findings.append(
                StaticFinding(
                    code=StaticCheckCode.INPUT_MISSING,
                    severity=StaticSeverity.FAIL,
                    message=(
                        f"design parameter {parameter.name!r} has no matching input declaration"
                    ),
                    line=1,
                )
            )
            continue
        expected_type = _MQL5_TYPE_BY_PARAMETER_TYPE[parameter.type]
        if decl.mql5_type != expected_type:
            findings.append(
                StaticFinding(
                    code=StaticCheckCode.INPUT_TYPE_MISMATCH,
                    severity=StaticSeverity.FAIL,
                    message=(
                        f"input {parameter.name!r} declared as {decl.mql5_type!r}, "
                        f"expected {expected_type!r} per design parameter type"
                    ),
                    line=decl.line,
                )
            )

    declared_names = {parameter.name for parameter in design.parameters}
    for decl in decls:
        if decl.name in RESERVED_INPUT_NAMES or decl.name in declared_names:
            continue
        findings.append(
            StaticFinding(
                code=StaticCheckCode.INPUT_EXTRA,
                severity=StaticSeverity.FAIL,
                message=(
                    f"input {decl.name!r} is not declared by the design or reserved by the kernel"
                ),
                line=decl.line,
            )
        )

    return findings


def _check_trade_bypass(code_view: str) -> list[StaticFinding]:
    findings: list[StaticFinding] = []
    for match in _TRADE_BYPASS_PATTERN.finditer(code_view):
        findings.append(
            StaticFinding(
                code=StaticCheckCode.TRADE_BYPASS,
                severity=StaticSeverity.FAIL,
                message=(
                    "trade-management call site does not resolve to a kernel "
                    "Trade_* wrapper (Trade_OpenLong/Trade_OpenShort/Trade_OpenLongPostFillBracket/"
                    "Trade_TightenOwnStop/Trade_TightenOwnStopByTicket/"
                    "Trade_PlaceOwnStop/Trade_CancelOwnStop/"
                    "Trade_OwnStopStatus/Trade_CloseOwn/Trade_CloseAllOwn/"
                    f"Trade_ResultIsSuccess): {match.group(0)!r}"
                ),
                line=_line_of(code_view, match.start()),
            )
        )
    # A familiar wrapper name is not kernel authority when selected through an
    # object or a named scope. Only bare/global-scope calls resolve to the API.
    qualified_wrappers = re.compile(
        r"(?:\.\s*|\b[A-Za-z_]\w*\s*::\s*)Trade_(?:"
        + "|".join(_CHECKED_TRADE_WRAPPERS) + r")\s*\("
    )
    for match in qualified_wrappers.finditer(code_view):
        findings.append(
            StaticFinding(
                code=StaticCheckCode.TRADE_BYPASS,
                severity=StaticSeverity.FAIL,
                message="qualified trade wrapper does not resolve to the global kernel API",
                line=_line_of(code_view, match.start()),
            )
        )
    for match in _CTRADE_CONSTRUCTION_PATTERN.finditer(code_view):
        findings.append(
            StaticFinding(
                code=StaticCheckCode.TRADE_BYPASS,
                severity=StaticSeverity.FAIL,
                message="direct trade-object construction bypasses the kernel Trade_* wrappers",
                line=_line_of(code_view, match.start()),
            )
        )
    return findings


def _check_position_bypass(code_view: str) -> list[StaticFinding]:
    return [
        StaticFinding(
            code=StaticCheckCode.POSITION_BYPASS,
            severity=StaticSeverity.FAIL,
            message=(
                f"direct position query {match.group(0)!r} bypasses "
                "Ownership_IsOwn/Ownership_CountOwn (use Trade_CloseAllOwn to close "
                "a position instead of querying it directly)"
            ),
            line=_line_of(code_view, match.start()),
        )
        for match in _POSITION_BYPASS_PATTERN.finditer(code_view)
    ]


def _check_history_bypass(code_view: str) -> list[StaticFinding]:
    """A3 (design.md's proposal / tasks.md 1.3) -- see
    `_HISTORY_BYPASS_NAMES`'s comment for the full rationale. Fired
    under POSITION_BYPASS (the same contract the open-position check
    enforces), with a message naming the history surface so it is never
    misread as the open-position case."""
    return [
        StaticFinding(
            code=StaticCheckCode.POSITION_BYPASS,
            severity=StaticSeverity.FAIL,
            message=(
                f"direct order/deal history query {match.group(0)!r} bypasses "
                "Ownership_IsOwn/Ownership_CountOwn (history surface, distinct from the "
                "open-position surface; use Trade_CloseAllOwn to close a position "
                "instead of querying history directly)"
            ),
            line=_line_of(code_view, match.start()),
        )
        for match in _HISTORY_BYPASS_PATTERN.finditer(code_view)
    ]


def _check_newbar_gate(code_view: str, design: StrategyDesign) -> list[StaticFinding]:
    """A1 (design.md § A1): two rules, both required whenever `design.
    execution.evaluate_on == closed_bar`.

    1. PRESENCE (unchanged): zero `Context_IsNewBar(` occurrences at all
       -> `NEWBAR_GATE_MISSING`.
    2. CONSUMPTION (new): at least ONE occurrence must sit in VALUE
       position (`_call_is_in_statement_position` returns `False`) --
       its boolean result actually feeding a condition, a negation, an
       assignment, or similar. A design where EVERY occurrence is in
       statement position (e.g. the probe-confirmed evasion `if(false)
       Context_IsNewBar(g_ctx);`) has satisfied rule 1 while gating
       nothing, and also fails.

    Residual, stated rather than hidden (design.md § A1 "Residual"): a
    constant-false guard around a CONSUMING call (`if(false) { if(!
    Context_IsNewBar(g)) return; }`) still satisfies rule 2 -- full
    reachability analysis is a compiler's job, not a regex validator's.
    This is bounded by `_check_anti_lookahead` (semantics.py) refuting a
    design whose SIGNAL_EVAL records carry `shift < 1` independently,
    and is deliberately not chased further here (see design.md § A1 for
    the full rationale)."""
    if design.execution.evaluate_on != EvaluationTiming.CLOSED_BAR:
        return []
    matches = list(_NEWBAR_GATE_PATTERN.finditer(code_view))
    if not matches:
        return [
            StaticFinding(
                code=StaticCheckCode.NEWBAR_GATE_MISSING,
                severity=StaticSeverity.FAIL,
                message=(
                    "design.execution.evaluate_on == closed_bar but Context_IsNewBar() is "
                    "never called"
                ),
                line=1,
            )
        ]
    if any(not _call_is_in_statement_position(code_view, match.start()) for match in matches):
        return []
    return [
        StaticFinding(
            code=StaticCheckCode.NEWBAR_GATE_MISSING,
            severity=StaticSeverity.FAIL,
            message=(
                "Context_IsNewBar() is called but its boolean result is never consumed -- "
                "every occurrence discards its return value in statement position (e.g. "
                "'if(false) Context_IsNewBar(g_ctx);'), which gates nothing (design.md § A1)"
            ),
            line=1,
        )
    ]


def _check_handle_release(code_view: str) -> list[StaticFinding]:
    creation_count = len(_INDICATOR_HANDLE_CREATE_PATTERN.findall(code_view))
    release_count = len(_INDICATOR_RELEASE_PATTERN.findall(code_view))
    if creation_count == 0:
        return []

    findings: list[StaticFinding] = []
    if release_count == 0:
        findings.append(
            StaticFinding(
                code=StaticCheckCode.HANDLE_NOT_RELEASED,
                severity=StaticSeverity.FAIL,
                message=(
                    f"{creation_count} indicator handle(s) created but IndicatorRelease() "
                    "is never called"
                ),
                line=1,
            )
        )
    # `release_count > 0` guard (task 6): when NO release call exists at
    # all, HANDLE_NOT_RELEASED above already reports it -- a mismatch
    # finding on top (`0 != creation_count`) would double-fire the same
    # underlying defect under two codes. HANDLE_RELEASE_UNMATCHED (warn)
    # is reserved for the "released SOME, but not all/not matching
    # count" case.
    if release_count > 0 and creation_count != release_count:
        findings.append(
            StaticFinding(
                code=StaticCheckCode.HANDLE_RELEASE_UNMATCHED,
                severity=StaticSeverity.WARN,
                message=(
                    f"indicator handle creation count ({creation_count}) does not match "
                    f"IndicatorRelease() count ({release_count})"
                ),
                line=1,
            )
        )
    return findings


def _check_dependency_declarations(source: str, code_view: str) -> list[StaticFinding]:
    """Require every statically visible indicator handle to be attested.

    Price/time-series natives such as ``iClose`` are deliberately absent
    from the handle-constructor allowlist and therefore need no declaration.
    """
    try:
        probes, _manifest = parse_mql_dependency_plan(source)
    except TickAttestationError:
        return [
            StaticFinding(
                code=StaticCheckCode.DEPENDENCY_DECLARATION_MISSING,
                severity=StaticSeverity.FAIL,
                message="RTB_DEPENDENCY declarations are not canonical",
                line=1,
            )
        ]
    creations = list(_INDICATOR_HANDLE_CREATE_PATTERN.finditer(code_view))
    if not creations:
        return []
    assignments = list(_INDICATOR_HANDLE_ASSIGNMENT_PATTERN.finditer(code_view))
    declared_handles = {probe.handle for probe in probes}
    assigned_handles = {match.group(1) for match in assignments}
    if len(assignments) == len(creations) and assigned_handles <= declared_handles:
        return []
    return [
        StaticFinding(
            code=StaticCheckCode.DEPENDENCY_DECLARATION_MISSING,
            severity=StaticSeverity.FAIL,
            message=(
                "indicator handle creation is not fully covered by canonical "
                "RTB_DEPENDENCY declarations"
            ),
            line=_line_of(code_view, creations[0].start()),
        )
    ]


def _check_copybuffer(code_view: str) -> list[StaticFinding]:
    """A2 (design.md § A2): every `CopyBuffer(` call site is classified
    by `_call_is_in_statement_position` -- the SAME shared predicate A1
    uses -- rather than by where `CopyBuffer` sits on its physical line.
    A call in statement position discards its return value (the count of
    values actually copied), which is exactly what `COPYBUFFER_UNCHECKED`
    names."""
    return [
        StaticFinding(
            code=StaticCheckCode.COPYBUFFER_UNCHECKED,
            severity=StaticSeverity.FAIL,
            message="CopyBuffer() return value is unused (statement-position call)",
            line=_line_of(code_view, match.start()),
        )
        for match in _COPYBUFFER_CALL_PATTERN.finditer(code_view)
        if _call_is_in_statement_position(code_view, match.start())
    ]


def _called_wrapper_name(call_text: str) -> str:
    r"""The bare wrapper name out of a matched `Name\s*(` call shape.
    `\s*` admits a NEWLINE between the name and its paren, which a
    `rstrip("( 	")` would leave embedded in the finding message."""
    return call_text.rstrip("(").strip()


def _is_inside_ontick_function(code_view: str, offset: int) -> bool:
    """The bracket wrapper is a generated OnTick operation, never a forwarding helper.

    This intentionally recognizes only the canonical MQL5 entry-point shape. The
    ordinary wrappers retain their existing general consumption rule; narrowing
    them would weaken the established direct-trade deny contract.
    """
    for match in _POST_FILL_BRACKET_ONTICK_PATTERN.finditer(code_view):
        if match.end() > offset:
            break
        depth = 1
        for index in range(match.end(), len(code_view)):
            if code_view[index] == "{":
                depth += 1
            elif code_view[index] == "}":
                depth -= 1
                if depth == 0:
                    if offset < index:
                        return True
                    break
    return False


def _check_trade_result_unchecked(code_view: str) -> list[StaticFinding]:
    """Require consumed results for position-mutating wrappers.

    Members of `_DIRECT_TRADE_WRAPPERS` require a direct,
    consumed call in the generated `void OnTick()` entry point. A forwarding
    helper could consume that result and later be discarded, hiding the bracket
    failure from the generated execution path. The ordinary wrappers retain the
    established general consumption rule.

    The remaining deliberate residual is that consuming an ordinary wrapper's
    return does not prove the generated code acts on it; closing that requires
    dataflow analysis rather than this source-shape checker."""
    findings = [
        StaticFinding(
            code=StaticCheckCode.TRADE_RESULT_UNCHECKED,
            severity=StaticSeverity.FAIL,
            message=(
                f"{_called_wrapper_name(match.group(0))}() return value is "
                "unused (statement-position call) -- it is the caller's only "
                "in-band answer about what the order actually did"
            ),
            line=_line_of(code_view, match.start()),
        )
        for match in _TRADE_RESULT_CALL_PATTERN.finditer(code_view)
        if _call_is_in_statement_position(code_view, match.start())
    ]
    findings.extend(
        StaticFinding(
            code=StaticCheckCode.TRADE_RESULT_UNCHECKED,
            severity=StaticSeverity.FAIL,
            message="position-mutating kernel wrapper aliases are forbidden",
            line=_line_of(code_view, match.start()),
        )
        for match in _TRADE_RESULT_ALIAS_PATTERN.finditer(code_view)
    )
    findings.extend(
        StaticFinding(
            code=StaticCheckCode.TRADE_RESULT_UNCHECKED,
            severity=StaticSeverity.FAIL,
            message=(
                f"{_called_wrapper_name(match.group(0))}() must be called directly and "
                "consumed in void OnTick()"
            ),
            line=_line_of(code_view, match.start()),
        )
        for match in re.finditer(
            r"\bTrade_(?:" + "|".join(_DIRECT_TRADE_WRAPPERS) + r")\s*\(", code_view
        )
        if not _is_inside_ontick_function(code_view, match.start())
    )
    return findings


def _check_attestation_result_unchecked(code_view: str) -> list[StaticFinding]:
    """Require generated attestation lifecycle calls to retain their boolean result."""
    return [
        StaticFinding(
            code=StaticCheckCode.ATTESTATION_RESULT_UNCHECKED,
            severity=StaticSeverity.FAIL,
            message=(
                f"{_called_wrapper_name(match.group(0))}() return value is unused "
                "(statement-position call)"
            ),
            line=_line_of(code_view, match.start()),
        )
        for match in _ATTESTATION_RESULT_CALL_PATTERN.finditer(code_view)
        if _call_is_in_statement_position(code_view, match.start())
    ]


def _check_secret_literal(comment_free_view: str) -> list[StaticFinding]:
    return [
        StaticFinding(
            code=StaticCheckCode.SECRET_LITERAL,
            severity=StaticSeverity.FAIL,
            message=f"credential-shaped string literal assignment: {match.group(0)!r}",
            line=_line_of(comment_free_view, match.start()),
        )
        for match in _SECRET_LITERAL_PATTERN.finditer(comment_free_view)
    ]


def _telemetry_forgery_statement_spans(code_view: str) -> list[tuple[int, int]]:
    """Split `code_view` into `[start, end)` spans at every genuine
    top-level ';' -- BRACKET-AWARE (R3-4, design-round3.md § R3-4): a ';'
    at nonzero paren/bracket depth is a `for`-header's own clause
    separator (`for(int i=0; cond; i++)`), never a statement terminator,
    so it must not split the span (see the corrected comment above
    `_TELEMETRY_MARKER_TOKEN` for why the previous, un-aware version of
    this docstring's claim was wrong).

    `_check_telemetry_forgery` concatenates every string literal found
    within ONE such span before testing for the marker token -- this is
    what lets it see the marker assembled across a `+`-joined chain, a
    multi-piece split, or separate call arguments (a `StringFormat("%s
    %s%s", "R", "T", "B|...")`-shaped assembly), all the same way,
    without needing to special-case any one assembly technique.
    `_statement_span_start()` shares this SAME primitive to bound the
    text `_call_is_in_statement_position()` reasons over -- before this
    fix, a `for` header's own condition/increment clauses were split
    into spurious spans of their own by the un-aware ';' split, which is
    exactly what let a `CopyBuffer(...)` call inside a `for` condition or
    increment clause see empty preceding text and evade classification
    as an operand (design-round3.md § R3-4). Bracket-awareness only ever
    NARROWS a previously-too-eager split -- a ';' at nonzero depth was
    never a genuine statement boundary for `_check_telemetry_forgery`'s
    purposes either, so this is a strict correction with no loss of
    coverage there; pinned by a dedicated test."""
    spans: list[tuple[int, int]] = []
    start = 0
    depth = 0
    for index, char in enumerate(code_view):
        if char in "([":
            depth += 1
        elif char in ")]":
            depth = max(depth - 1, 0)
        elif char == ";" and depth == 0:
            spans.append((start, index + 1))
            start = index + 1
    spans.append((start, len(code_view)))
    return spans


def _check_telemetry_forgery(code_view: str, comment_free_view: str) -> list[StaticFinding]:
    """F1 (CRITICAL, judgment day round 2) -- see `_TELEMETRY_MARKER_
    TOKEN`'s rationale for why the original single-literal-adjacency
    pattern was defeated by runtime string concatenation, and for the
    schema/minting hardening round, DEFECT 1 fix that supersedes THIS
    check as the primary defense.

    Fixed here (still, only) by reasoning over the STATEMENT, not one
    literal: every string literal within one `_telemetry_forgery_
    statement_spans()` span (a ';'-delimited region of `code_view`,
    mapped onto the identical offsets of `comment_free_view`, the
    literal-VALUE view -- consistent with every other directive/literal-
    VALUE check here) is concatenated in source order with no separator
    -- concatenation is what the runtime does regardless of whether the
    pieces are joined by `+` or passed as separate format-call arguments
    -- and the assembled text is tested for the marker token ONCE. A
    legitimate `Signal_Log(ctx, event, payload)` call's own free-text
    arguments never spell `RTB|` when concatenated this way, so it stays
    clean; a commented-out mention of the marker is not a string literal
    at all (comments are blanked in `comment_free_view` exactly as
    `code_view` blanks them, matching this module's "commented-out code
    is not code" discipline, task 7), so it never reaches this scan
    either.

    HONEST SCOPE (DEFECT 2 fix -- the previous wording overclaimed this):
    this is a scan over string LITERALS. It catches `+`-joined,
    multi-piece-split, and separate-format-argument assembly because
    each of those still spells every character of the marker as literal
    text SOMEWHERE in the statement. It does NOT and structurally CANNOT
    catch a `%c`/`CharToString()`-style byte-by-byte assembly (the marker
    exists only as the ASCII values of integer arguments, never as
    string-literal text at all) -- no widening of this check's pattern
    can close that class, by construction. `JOURNAL_WRITE_BYPASS` is the
    check that actually closes it, by banning the only place an
    assembled string could ever be written rather than by trying to
    recognise every way one could be assembled. This check remains a
    belt-and-braces literal-marker scan, not a complete guarantee against
    marker forgery on its own."""
    findings: list[StaticFinding] = []
    for start, end in _telemetry_forgery_statement_spans(code_view):
        literal_matches = list(
            _STRING_LITERAL_CONTENT_PATTERN.finditer(comment_free_view, start, end)
        )
        if not literal_matches:
            continue
        assembled = "".join(match.group(1) for match in literal_matches)
        if _TELEMETRY_MARKER_TOKEN not in assembled:
            continue
        findings.append(
            StaticFinding(
                code=StaticCheckCode.TELEMETRY_FORGERY,
                severity=StaticSeverity.FAIL,
                message=(
                    "generated code assembles the audited kernel's diagnostic marker "
                    f"({_TELEMETRY_MARKER_TOKEN!r}) from one or more string literals within a "
                    "single statement -- direct '+' concatenation, a multi-piece split, and "
                    "separate StringFormat/PrintFormat literal arguments are all caught this way "
                    "because each still spells the marker as literal TEXT somewhere in the "
                    "statement. This is a literal-text scan, not a complete guarantee: a "
                    "%c/CharToString()-style byte assembly never spells the marker as a string "
                    "literal at all and is outside what any text scan can resolve -- "
                    "JOURNAL_WRITE_BYPASS is the primary defense against that class, closing the "
                    "Journal/UI channel itself rather than chasing the spelling. Neither check "
                    "makes Signal_Log's own free-text payload VALUES truthful: a candidate "
                    "calling Signal_Log() with fabricated field values is a residual no "
                    "text-based static analysis can close, by construction"
                ),
                line=_line_of(comment_free_view, literal_matches[0].start()),
            )
        )
    return findings


def _check_journal_write_bypass(code_view: str) -> list[StaticFinding]:
    """Schema/minting hardening round, DEFECT 1 -- see the block comment
    above `_JOURNAL_WRITE_CALL_PATTERNS` for the full channel-closure
    rationale and `_TELEMETRY_MARKER_TOKEN`'s comment for why chasing
    the marker's SPELLING (widening `TELEMETRY_FORGERY`'s pattern) is
    provably unwinnable against a `%c`/`CharToString()` byte assembly:
    the marker never appears as a string literal anywhere in that form,
    so no text-based literal scan can ever recognise it.

    This check does not try. It matches the CALL SHAPE of every direct
    MT5 Journal/chart-UI writer (`Print`/`PrintFormat`/`ArrayPrint`/
    `Alert`/`MessageBox`/`Comment`) against `code_view` (comments and
    string-literal INTERIORS already blanked, so a call spelled only
    inside a comment or a string's own content is correctly ignored --
    matching every other call-shape check in this module) and fails
    unconditionally on any match: generated code has exactly one
    sanctioned diagnostic path (`Signal_Log(ctx, event, payload)`, an
    audited kernel wrapper never scanned here) and no legitimate reason
    to reach the Journal or chart UI any other way. With every direct
    writer banned, an assembled marker string -- built by `+`, by a
    split, by separate format arguments, or by `%c`/`CharToString` alike
    -- has nowhere left to go, which is what actually closes DEFECT 1's
    evasion matrix rather than merely narrowing it."""
    findings: list[StaticFinding] = []
    for pattern, label in _JOURNAL_WRITE_CALL_PATTERNS:
        for match in pattern.finditer(code_view):
            findings.append(
                StaticFinding(
                    code=StaticCheckCode.JOURNAL_WRITE_BYPASS,
                    severity=StaticSeverity.FAIL,
                    message=(
                        f"{label}() writes directly to the MT5 Journal or chart UI -- generated "
                        "code has no legitimate reason to reach any writer but the audited "
                        "kernel's own Signal_Log(ctx, event, payload) (SignalLogger.mqh, never "
                        "scanned here, which prefixes 'RTB|<version>|<event>|' itself). Banning "
                        "every direct writer closes this channel outright: an assembled "
                        f"{_TELEMETRY_MARKER_TOKEN!r} string has no destination left regardless "
                        "of how it was built, including a %c/CharToString() byte assembly that "
                        "TELEMETRY_FORGERY's literal-text scan cannot see at all"
                    ),
                    line=_line_of(code_view, match.start()),
                )
            )
    return findings


def _check_blocked_capability(comment_free_view: str, code_view: str) -> list[StaticFinding]:
    findings: list[StaticFinding] = []
    # Runs on the COMMENT-FREE view (task 7): a commented-out
    # `// #import "kernel32.dll"` is inert code and must NOT flag
    # BLOCKED_CAPABILITY.
    for match in _IMPORT_DIRECTIVE_PATTERN.finditer(comment_free_view):
        findings.append(
            StaticFinding(
                code=StaticCheckCode.BLOCKED_CAPABILITY,
                severity=StaticSeverity.FAIL,
                message="#import declares a DLL-imported function -- sensitive tier, blocked",
                line=_line_of(comment_free_view, match.start()),
            )
        )
    for pattern, label in _BLOCKED_CAPABILITY_CALL_PATTERNS:
        for match in pattern.finditer(code_view):
            findings.append(
                StaticFinding(
                    code=StaticCheckCode.BLOCKED_CAPABILITY,
                    severity=StaticSeverity.FAIL,
                    message=f"{label} is a blocked, sensitive-tier capability: {match.group(0)!r}",
                    line=_line_of(code_view, match.start()),
                )
            )
    return findings


def _check_define_alias(comment_free_view: str) -> list[StaticFinding]:
    """`#define NAME replacement` -- a macro alias can rename a
    forbidden native so no call-shape check above ever sees the real
    name at its call site (e.g. `#define SafeSend OrderSend` then
    `SafeSend(...)` elsewhere would otherwise sail through every check
    keyed on the native's own spelling). Flags TRADE_BYPASS when the
    replacement text resolves to a trade-mutation native or a
    `C...Trade`-family class name, and BLOCKED_CAPABILITY when it
    resolves to a blocked sensitive-tier native -- matched as a BARE
    identifier (no trailing `(...)` required), since a `#define`
    replacement is a NAME, not a call. Schema/minting hardening round,
    DEFECT 1 parity: also flags JOURNAL_WRITE_BYPASS when the
    replacement resolves to a direct Journal/UI writer (`Print`/
    `PrintFormat`/`ArrayPrint`/`Alert`/`MessageBox`/`Comment`), for the
    identical reason -- `_check_journal_write_bypass` is keyed on the
    native's own spelling at the CALL site, so `#define SILENT Print`
    then `SILENT("RTB|...")` would otherwise hide the write exactly the
    way an alias hides a trade/position/blocked-capability native. The
    journal-writer arm (only) additionally requires the replacement to
    resolve ENTIRELY to a bare identifier before treating it as an alias
    at all (Judgment Day fix round finding H2, see
    `_ALIAS_BARE_IDENTIFIER_PATTERN`'s comment) -- otherwise an ordinary
    English word sitting inertly inside a quoted string constant (e.g.
    `#define NOTE "No Comment"`) false-positived a perfectly legal,
    non-executable strategy.

    See this module's docstring ("Defense-in-depth, not a sandbox") --
    this check narrows one concrete obfuscation gap; it does not make
    text-based static analysis a complete adversarial guarantee."""
    findings: list[StaticFinding] = []
    for match in _DEFINE_DIRECTIVE_PATTERN.finditer(comment_free_view):
        name = match.group(1)
        replacement = match.group(2)
        line = _line_of(comment_free_view, match.start())
        # H2 (extended to EVERY alias arm, Judgment Day fix round): a
        # `#define` can only ALIAS something when its replacement
        # resolves entirely to a bare identifier (optionally
        # single-parens-wrapped) -- that is the only shape a later call
        # site can resolve THROUGH. A quoted string or numeric constant
        # that merely CONTAINS one of these words is inert text: it can
        # never be pasted into a call position, so matching inside it is
        # a pure false positive. That mattered the moment the journal
        # ban added ordinary English words (`Print`, `Comment`) to the
        # deny sets -- `#define NOTE "No Comment"` failed a clean
        # strategy -- but the trade/position/blocked-capability arms
        # below always had the same flaw with words like `Buy`
        # (`#define NOTE "Buy the dip"` -> spurious TRADE_BYPASS), so
        # the gate is applied ONCE here for all of them rather than
        # per-arm. A replacement that is neither a bare identifier nor a
        # plain constant is separately, and unconditionally, FAILed by
        # `_check_macro_replacement_shape` -- so skipping it here loses
        # no coverage.
        identifier_match = _ALIAS_BARE_IDENTIFIER_PATTERN.match(replacement)
        if identifier_match is None:
            continue
        identifier = identifier_match.group(1)
        if _TRADE_BYPASS_BARE_PATTERN.search(identifier) or _CTRADE_CONSTRUCTION_PATTERN.search(
            identifier
        ):
            findings.append(
                StaticFinding(
                    code=StaticCheckCode.TRADE_BYPASS,
                    severity=StaticSeverity.FAIL,
                    message=(
                        f"#define {name!r} aliases a trade-mutation native or CTrade-family "
                        f"class: {replacement!r}"
                    ),
                    line=line,
                )
            )
            continue
        # Position-query aliases (parity with the trade-bypass arm
        # above): `_check_position_bypass` is keyed on the native's own
        # spelling at the CALL site, so an alias hides it exactly the
        # same way it hides a trade native.
        if _POSITION_BYPASS_BARE_PATTERN.search(identifier):
            findings.append(
                StaticFinding(
                    code=StaticCheckCode.POSITION_BYPASS,
                    severity=StaticSeverity.FAIL,
                    message=(
                        f"#define {name!r} aliases a direct position query, bypassing "
                        f"Ownership_IsOwn/Ownership_CountOwn: {replacement!r} "
                        "(use Trade_CloseAllOwn to close a position instead of "
                        "querying it directly)"
                    ),
                    line=line,
                )
            )
            continue
        # A3 (tasks.md 1.3): the history-surface alias arm, exact parity
        # with the position-surface arm just above -- a `#define H
        # HistorySelect` + `H(...)` would otherwise alias its way past
        # `_check_history_bypass`, which is keyed on the native's own
        # spelling at the CALL site.
        if _HISTORY_BYPASS_BARE_PATTERN.search(identifier):
            findings.append(
                StaticFinding(
                    code=StaticCheckCode.POSITION_BYPASS,
                    severity=StaticSeverity.FAIL,
                    message=(
                        f"#define {name!r} aliases a direct order/deal history query, "
                        f"bypassing Ownership_IsOwn/Ownership_CountOwn: {replacement!r} "
                        "(use Trade_CloseAllOwn to close a position instead of "
                        "querying history directly)"
                    ),
                    line=line,
                )
            )
            continue
        for pattern, label in _BLOCKED_CAPABILITY_BARE_PATTERNS:
            if pattern.search(identifier):
                findings.append(
                    StaticFinding(
                        code=StaticCheckCode.BLOCKED_CAPABILITY,
                        severity=StaticSeverity.FAIL,
                        message=(
                            f"#define {name!r} aliases blocked capability {label}: {replacement!r}"
                        ),
                        line=line,
                    )
                )
                break
        # The journal-writer arm. `identifier` was already extracted and
        # gated at the top of the loop (see the H2 comment there), so
        # this arm needs no bare-identifier check of its own.
        for pattern, label in _JOURNAL_WRITE_BARE_PATTERNS:
            if pattern.fullmatch(identifier):
                findings.append(
                    StaticFinding(
                        code=StaticCheckCode.JOURNAL_WRITE_BYPASS,
                        severity=StaticSeverity.FAIL,
                        message=(
                            f"#define {name!r} aliases direct Journal/UI writer {label}, "
                            f"bypassing the channel ban: {replacement!r}"
                        ),
                        line=line,
                    )
                )
                break
    return findings


def _check_macro_replacement_shape(comment_free_view: str) -> list[StaticFinding]:
    """An object-like `#define` whose replacement is not a plain
    constant or a single identifier (see
    `_SAFE_MACRO_REPLACEMENT_PATTERN` for the rationale and the concrete
    syntax-fragment attack this closes)."""
    findings: list[StaticFinding] = []
    for match in _DEFINE_DIRECTIVE_PATTERN.finditer(comment_free_view):
        replacement = match.group(2)
        if _SAFE_MACRO_REPLACEMENT_PATTERN.match(replacement):
            continue
        findings.append(
            StaticFinding(
                code=StaticCheckCode.MACRO_UNSAFE_REPLACEMENT,
                severity=StaticSeverity.FAIL,
                message=(
                    f"#define {match.group(1)!r} replacement {replacement!r} is neither a "
                    "numeric/string constant nor a single identifier: a replacement carrying "
                    "punctuation can be pasted back into a call site that no text-based "
                    "check can resolve"
                ),
                line=_line_of(comment_free_view, match.start()),
            )
        )
    return findings


def _check_define_no_replacement(comment_free_view: str) -> list[StaticFinding]:
    """A6 (tasks.md 1.6) -- see `_DEFINE_NO_REPLACEMENT_PATTERN`'s
    comment for why `#define NAME` with no replacement token at all is
    invisible to `_check_macro_replacement_shape`/`_check_define_alias`.
    Fired under the SAME `MACRO_UNSAFE_REPLACEMENT` code that check
    already uses for every other unsafe replacement shape -- an empty
    replacement is exactly that, not a distinct defect category."""
    return [
        StaticFinding(
            code=StaticCheckCode.MACRO_UNSAFE_REPLACEMENT,
            severity=StaticSeverity.FAIL,
            message=(
                f"#define {match.group(1)!r} has no replacement token at all -- an empty "
                "replacement is not a safe numeric/string constant or single-identifier shape "
                "and is never silently permitted"
            ),
            line=_line_of(comment_free_view, match.start()),
        )
        for match in _DEFINE_NO_REPLACEMENT_PATTERN.finditer(comment_free_view)
    ]


def _check_function_macro_define(comment_free_view: str) -> list[StaticFinding]:
    """`#define NAME(...) replacement` -- a FUNCTION-LIKE macro -- is
    banned outright, unconditionally, regardless of what its
    replacement text contains (see this module's docstring, "Defense-
    in-depth, not a sandbox", and `_FUNCTION_MACRO_DEFINE_PATTERN`
    above for the full rationale). A machine-generated trading strategy
    has no legitimate need for a function-like macro, and allowing one
    at all reopens the exact obfuscation gap `_check_define_alias`
    below closes for object-like aliases: a generic wrapper macro can
    hide any method call -- including a trade-mutation one -- behind a
    call site that never spells the real shape as an adjacent literal.
    This check does not attempt to classify a macro's replacement text
    as "safe" or "unsafe" -- the vector itself is the problem, not any
    one particular misuse of it."""
    return [
        StaticFinding(
            code=StaticCheckCode.MACRO_FUNCTION_DEFINE,
            severity=StaticSeverity.FAIL,
            message=(
                "function-like #define macro is never permitted in generated code: a "
                "machine-generated strategy has no legitimate need for one, and it is an "
                "obfuscation vector that can wrap any call shape -- including a trade-"
                "mutation call -- behind a call site that no text-based check can safely "
                "resolve by expansion"
            ),
            line=_line_of(comment_free_view, match.start()),
        )
        for match in _FUNCTION_MACRO_DEFINE_PATTERN.finditer(comment_free_view)
    ]


def _check_param_unreferenced(
    code_view: str, decls: tuple[_InputDecl, ...], design: StrategyDesign
) -> list[StaticFinding]:
    by_name = {decl.name: decl for decl in decls}
    findings: list[StaticFinding] = []
    for parameter in design.parameters:
        decl = by_name.get(parameter.name)
        if decl is None:
            # Already reported as INPUT_MISSING -- "never read in the
            # body" is meaningless when there is no input to read.
            continue
        occurrences = len(re.findall(rf"\b{re.escape(parameter.name)}\b", code_view))
        if occurrences <= 1:  # only the declaration line itself
            findings.append(
                StaticFinding(
                    code=StaticCheckCode.PARAM_UNREFERENCED,
                    severity=(
                        StaticSeverity.FAIL if parameter.optimizable else StaticSeverity.WARN
                    ),
                    message=f"design parameter {parameter.name!r} is never read in the body",
                    line=decl.line,
                )
            )
    return findings


_EXIT_KEY_REFERENCE_PATTERN = re.compile(r"\bexit\b")


def _check_exit_expectation_unreferenced(
    comment_free_view: str, design: StrategyDesign
) -> list[StaticFinding]:
    """Change `rtb-flow-exit-verification`, design § "Static check":
    FAIL-severity `EXIT_EXPECTATION_UNREFERENCED`, mirroring
    `_check_param_unreferenced`'s presence-not-dataflow spirit (shape,
    not dataflow: this checks whether the literal `exit` key is ever
    REFERENCED at all in the comment-free view, exactly like
    `PARAM_UNREFERENCED` checks whether a parameter NAME is ever
    referenced, never whether the reference is reachable/correct).

    A design that declares ANY `expected_exit` acceptance example but
    whose generated source never references the `exit` key at all
    condemns every one of those examples to `ExampleVerdict.
    EXIT_UNOBSERVED` forever -- nothing in the source could ever emit
    `Signal_Log`'s `exit=...` payload segment, so the declared claim can
    never be verified OR refuted, only silently starved of evidence on
    every future re-verification. FAIL (not WARN, unlike the two
    existing WARNs `HANDLE_RELEASE_UNMATCHED`/non-optimizable `PARAM_
    UNREFERENCED`, which mark degraded-but-honest states): this marks an
    UNFULFILLABLE declaration, the same class `PARAM_UNREFERENCED`
    reserves FAIL for when the parameter is `optimizable`.

    Never fires when no acceptance example declares `expected_exit` --
    a design with no exit claim has nothing this check could ever be
    protecting."""
    if not any(example.expected_exit is not None for example in design.acceptance_examples):
        return []
    if _EXIT_KEY_REFERENCE_PATTERN.search(comment_free_view):
        return []
    return [
        StaticFinding(
            code=StaticCheckCode.EXIT_EXPECTATION_UNREFERENCED,
            severity=StaticSeverity.FAIL,
            message=(
                "design declares an expected_exit acceptance example, but the generated "
                "source never references the 'exit' key -- every such example would remain "
                "EXIT_UNOBSERVED forever, since nothing in the source could ever emit it"
            ),
            line=1,
        )
    ]


def run_static_checks(
    source: str,
    design: StrategyDesign,
    *,
    require_dependency_declarations: bool = False,
) -> StaticCheckReport:
    """Pure, no-IO analysis of one generated `.mq5` `source` against
    `design` — every check row in this module's docstring / design §
    "Static Validator". Deterministic finding order: source line
    ascending, then code (design § "Static Validator", `run_static_
    checks()`).

    `source` is newline-normalized to LF first, THEN `_tokenize`d, and
    ONLY THEN passed through the narrowed G1.1 invisible-whitespace
    normalization pass (F2, WARNING, judgment day round 2 -- see
    `_normalize_directive_whitespace`'s docstring for why this now runs
    AFTER `_tokenize` rather than before it: tokenizing first is what
    lets the normalization tell genuine CODE-state invisible whitespace
    apart from decorative whitespace inside a string literal or a
    comment, which must never be touched or failed on). Every line-
    oriented pattern below is written against LF and plain ASCII
    space/tab, and CRLF is the DEFAULT line ending on the platform that
    produces these files -- `run_generation_loop()` passes the
    generator's in-memory string here directly, with no file round-trip
    to normalize it on the way. Line NUMBERS are unaffected by either
    normalization: each source line still ends in exactly one `\\n`, and
    every character-for-character substitution never shifts a byte
    offset."""
    source = source.replace("\r\n", "\n").replace("\r", "\n")
    code_view, comment_free_view, final_state = _tokenize(source)
    code_view, comment_free_view, whitespace_hits = _normalize_directive_whitespace(
        code_view, comment_free_view
    )
    decls = _parse_input_decls(code_view)

    findings: list[StaticFinding] = []
    findings.extend(_check_suspicious_whitespace(whitespace_hits))
    findings.extend(_check_unterminated_literal(final_state, source))
    findings.extend(_check_kernel_includes(code_view, comment_free_view))
    findings.extend(_check_conditional_compilation(comment_free_view))
    findings.extend(_check_line_continuation(code_view))
    findings.extend(_check_input_contract(decls, design))
    findings.extend(_check_trade_bypass(code_view))
    # Reserve the entire internal namespace, including future helpers/types and
    # bare global writes. Existing macro-shape/token-paste bans prevent assembly
    # of a hidden identifier without spelling it in this lexical view.
    for match in re.finditer(r"\bRtbPending_[A-Za-z0-9_]*\b", code_view):
        findings.append(StaticFinding(
            code=StaticCheckCode.TRADE_BYPASS,
            severity=StaticSeverity.FAIL,
            message="pending journal internals are kernel-only",
            line=_line_of(code_view, match.start()),
        ))
    findings.extend(_check_position_bypass(code_view))
    findings.extend(_check_history_bypass(code_view))
    findings.extend(_check_newbar_gate(code_view, design))
    findings.extend(_check_handle_release(code_view))
    if require_dependency_declarations:
        findings.extend(_check_dependency_declarations(source, code_view))
    findings.extend(_check_copybuffer(code_view))
    findings.extend(_check_trade_result_unchecked(code_view))
    findings.extend(_check_attestation_result_unchecked(code_view))
    findings.extend(_check_secret_literal(comment_free_view))
    findings.extend(_check_telemetry_forgery(code_view, comment_free_view))
    findings.extend(_check_journal_write_bypass(code_view))
    findings.extend(_check_blocked_capability(comment_free_view, code_view))
    findings.extend(_check_define_alias(comment_free_view))
    findings.extend(_check_macro_replacement_shape(comment_free_view))
    findings.extend(_check_define_no_replacement(comment_free_view))
    findings.extend(_check_function_macro_define(comment_free_view))
    findings.extend(_check_param_unreferenced(code_view, decls, design))
    findings.extend(_check_exit_expectation_unreferenced(comment_free_view, design))

    findings.sort(key=lambda finding: (finding.line, finding.code.value))
    return StaticCheckReport(findings=tuple(findings))
