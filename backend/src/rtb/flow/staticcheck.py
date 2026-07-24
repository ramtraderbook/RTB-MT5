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

1. **Allowlist inversion first.** The kernel's own four trade-management
   entry points (`Trade_OpenLong`/`Trade_OpenShort`/`Trade_CloseOwn`/
   `Trade_ResultIsSuccess`, `backend/mql5/kernel/TradeManagement.mqh`)
   are the ONLY sanctioned way generated logic may touch a position.
   `_TRADE_BYPASS_PATTERN` below never mentions any of those four names
   as something to ALLOW — it only ever matches the OTHER (bypass)
   shapes, so a generated `.mq5` that never calls anything outside the
   four kernel wrappers produces zero `TRADE_BYPASS` findings without
   this module needing any positive allowlist regex at all.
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
generator might attempt (see `_check_define_alias` for the concrete
`#define`-alias case this module DOES catch). A regex cannot safely
EXPAND a function-like macro (`#define NAME(...) ...`) the way a real
C preprocessor would, so that whole obfuscation class is closed a
different way: `_check_function_macro_define` BANS the vector outright
-- any function-like `#define` is an unconditional FAIL finding, never
expanded and re-scanned for a bypass hiding inside its replacement
text. It is one layer among
several: MetaEditor compile, THIS static check, the smoke backtest, and
— the actual structural backstop — the fact that generated code only
ever runs against a `research`-mode terminal (never `audit_readonly` or
a real account), per this codebase's root safety invariant. None of
those other layers is optional just because this one exists.

`backend/tests/test_flow_staticcheck.py` carries the required
regression proof: this module's own source is scan-clean, AND the
assembled patterns genuinely match the bad MQL5 fixtures under
`backend/tests/fixtures/mql5/` (proving the fragment assembly is
correct, not vacuous).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from enum import StrEnum

from rtb.flow.models import EvaluationTiming, ParameterType, StrategyDesign
from rtb.flow.validator import RESERVED_INPUT_NAMES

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
    RESERVED_INPUT_MISSING = "RESERVED_INPUT_MISSING"
    INPUT_MISSING = "INPUT_MISSING"
    INPUT_TYPE_MISMATCH = "INPUT_TYPE_MISMATCH"
    INPUT_EXTRA = "INPUT_EXTRA"
    TRADE_BYPASS = "TRADE_BYPASS"
    POSITION_BYPASS = "POSITION_BYPASS"
    NEWBAR_GATE_MISSING = "NEWBAR_GATE_MISSING"
    HANDLE_NOT_RELEASED = "HANDLE_NOT_RELEASED"
    HANDLE_RELEASE_UNMATCHED = "HANDLE_RELEASE_UNMATCHED"
    COPYBUFFER_UNCHECKED = "COPYBUFFER_UNCHECKED"
    SECRET_LITERAL = "SECRET_LITERAL"
    BLOCKED_CAPABILITY = "BLOCKED_CAPABILITY"
    PARAM_UNREFERENCED = "PARAM_UNREFERENCED"
    MACRO_FUNCTION_DEFINE = "MACRO_FUNCTION_DEFINE"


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

_INCLUDE_DIRECTIVE_PATTERN = re.compile(r'#include\s+"([^"]+)"')

_INPUT_DECL_PATTERN = re.compile(r"^[ \t]*input\s+(\w+)\s+(\w+)\s*=", re.MULTILINE)

_MQL5_TYPE_BY_PARAMETER_TYPE = {
    ParameterType.INT: "int",
    ParameterType.DOUBLE: "double",
}

_POSITION_BYPASS_PATTERN = re.compile(
    r"\b(PositionsTotal|PositionSelectByTicket|PositionSelect|PositionGetInteger|"
    r"PositionGetDouble|PositionGetString|PositionGetTicket|PositionGetSymbol)\s*\("
)

# NEWBAR_GATE_MISSING is a CALL-SHAPE regex, not a bare substring check
# (task 7): a bare `"Context_IsNewBar" in code_view` would false-pass a
# source that merely spells the token inside an unrelated identifier
# (e.g. a variable named `g_Context_IsNewBarFlag`) without ever actually
# calling the gate.
_NEWBAR_GATE_PATTERN = re.compile(r"\bContext_IsNewBar\s*\(")

# HANDLE creation is restricted to the handle-RETURNING indicator
# constructors (task 5) -- deliberately an ALLOWLIST, not a bare
# `\bi[A-Z]\w*\s*\(` shape, which false-positived on every series-access
# native (`iClose`/`iOpen`/`iHigh`/`iLow`/`iTime`/`iVolume`/`iBars`/
# `iBarShift`/`iHighest`/`iLowest`/`iVolumeReal`/...) -- none of those
# ever creates or needs an `IndicatorRelease()`-managed handle.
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
_INDICATOR_RELEASE_PATTERN = re.compile(r"\bIndicatorRelease\s*\(")

_COPYBUFFER_STATEMENT_PATTERN = re.compile(r"^[ \t]*CopyBuffer\s*\(.*\)\s*;\s*$", re.MULTILINE)

_SECRET_LITERAL_PATTERN = re.compile(
    r"(?i)\b\w*(?:password|token|api[_-]?key|secret)\w*\s*=\s*\"[^\"]*\""
)

_BLOCKED_WEBREQUEST_PATTERN = re.compile(r"\bWebRequest\s*\(")
_BLOCKED_SOCKET_PATTERN = re.compile(r"\bSocket\w*\s*\(")
_BLOCKED_FILE_IO_PATTERN = re.compile(r"\bFile\w*\s*\(")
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
    (_BLOCKED_SHELL_PATTERN, "ShellExecute*"),
    (_BLOCKED_SENDMAIL_PATTERN, "SendMail"),
    (_BLOCKED_SENDFTP_PATTERN, "SendFTP"),
    (_BLOCKED_SENDNOTIFICATION_PATTERN, "SendNotification"),
)

# `#import` BLOCKED_CAPABILITY detection now runs on the COMMENT-FREE
# view (task 7): anchored to (non-comment) start-of-line so a commented-
# out `// #import "kernel32.dll"` -- inert code -- never counts.
_IMPORT_DIRECTIVE_PATTERN = re.compile(r"^[ \t]*#import\b", re.MULTILINE)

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
)

_TRADE_BYPASS_PATTERN = re.compile(
    r"(?:\.|\b)(?:" + "|".join(_TRADE_BYPASS_NAMES) + r")\s*\("
)

# Bare (no trailing `(...)`) variant of the same assembled name set --
# used only by `_check_define_alias()`, since a `#define` replacement
# aliases a NAME, not a call site.
_TRADE_BYPASS_BARE_PATTERN = re.compile(r"\b(?:" + "|".join(_TRADE_BYPASS_NAMES) + r")\b")

_BLOCKED_CAPABILITY_BARE_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\bWebRequest\b"), "WebRequest"),
    (re.compile(r"\bSocket\w*\b"), "Socket*"),
    (re.compile(r"\bFile\w*\b"), "File*"),
    (re.compile(r"\bShellExecute\w*\b"), "ShellExecute*"),
    (re.compile(r"\bSendMail\b"), "SendMail"),
    (re.compile(r"\bSendFTP\b"), "SendFTP"),
    (re.compile(r"\bSendNotification\b"), "SendNotification"),
)

# Broadened beyond the bare `CTrade` std-lib class name (task 2) to
# catch any `C...Trade`-family class (e.g. a custom `CExpertTrade`
# subclass) -- allowlist inversion (the kernel's four `Trade_*`
# wrappers) stays the PRIMARY defense; this is a secondary, broader net
# over direct trade-object construction.
_CTRADE_CONSTRUCTION_PATTERN = re.compile(r"\bC\w*Trade\b")

_DEFINE_DIRECTIVE_PATTERN = re.compile(r"^[ \t]*#define\s+(\w+)\s+(.+?)\s*$", re.MULTILINE)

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
_FUNCTION_MACRO_DEFINE_PATTERN = re.compile(r"^[ \t]*#define\s+\w+\(", re.MULTILINE)


def _tokenize(source: str) -> tuple[str, str]:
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

    Critically, a `/*` or `//` seen WHILE `state == "string"` or
    `state == "char"` never opens a comment (a string like `"/*"` no
    longer swallows the rest of the file looking for a `*/` that may
    live inside another string entirely), a quote seen while in a
    comment never opens a string, and a BACKSLASH-escaped quote
    (`\\"` inside a string, `\\'` inside a char literal) never closes
    that literal early -- the two bugs the old two-pass
    `_strip_block_comments` + `_strip_line` implementation had, which
    let a generated `.mq5` hide a real trade-bypass call site behind a
    comment-shaped string literal."""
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

    return "".join(code_out), "".join(comment_free_out)


def _line_of(text: str, position: int) -> int:
    return text.count("\n", 0, position) + 1


def _check_kernel_includes(comment_free_view: str) -> list[StaticFinding]:
    """Runs against the COMMENT-FREE view (task 7): a commented-out
    `// #include "../Include/RTB/SignalLogger.mqh"` is inert code and
    must NOT count as satisfying the kernel-include contract."""
    included = {
        match.group(1).rsplit("/", 1)[-1].rsplit("\\", 1)[-1]
        for match in _INCLUDE_DIRECTIVE_PATTERN.finditer(comment_free_view)
    }
    findings: list[StaticFinding] = []
    for filename in _KERNEL_INCLUDE_FILENAMES:
        if filename not in included:
            findings.append(
                StaticFinding(
                    code=StaticCheckCode.KERNEL_INCLUDE_MISSING,
                    severity=StaticSeverity.FAIL,
                    message=f"missing required kernel #include for {filename!r}",
                    line=1,
                )
            )
    return findings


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
        if reserved_name not in by_name:
            findings.append(
                StaticFinding(
                    code=StaticCheckCode.RESERVED_INPUT_MISSING,
                    severity=StaticSeverity.FAIL,
                    message=f"missing reserved kernel input {reserved_name!r}",
                    line=1,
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
                    "Trade_* wrapper (Trade_OpenLong/Trade_OpenShort/Trade_CloseOwn/"
                    f"Trade_ResultIsSuccess): {match.group(0)!r}"
                ),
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
                "Ownership_IsOwn/Ownership_CountOwn"
            ),
            line=_line_of(code_view, match.start()),
        )
        for match in _POSITION_BYPASS_PATTERN.finditer(code_view)
    ]


def _check_newbar_gate(code_view: str, design: StrategyDesign) -> list[StaticFinding]:
    if design.execution.evaluate_on != EvaluationTiming.CLOSED_BAR:
        return []
    if _NEWBAR_GATE_PATTERN.search(code_view) is not None:
        return []
    return [
        StaticFinding(
            code=StaticCheckCode.NEWBAR_GATE_MISSING,
            severity=StaticSeverity.FAIL,
            message=(
                "design.execution.evaluate_on == closed_bar but Context_IsNewBar() "
                "is never called"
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


def _check_copybuffer(code_view: str) -> list[StaticFinding]:
    return [
        StaticFinding(
            code=StaticCheckCode.COPYBUFFER_UNCHECKED,
            severity=StaticSeverity.FAIL,
            message="CopyBuffer() return value is unused (bare statement-position call)",
            line=_line_of(code_view, match.start()),
        )
        for match in _COPYBUFFER_STATEMENT_PATTERN.finditer(code_view)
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
    replacement is a NAME, not a call.

    See this module's docstring ("Defense-in-depth, not a sandbox") --
    this check narrows one concrete obfuscation gap; it does not make
    text-based static analysis a complete adversarial guarantee."""
    findings: list[StaticFinding] = []
    for match in _DEFINE_DIRECTIVE_PATTERN.finditer(comment_free_view):
        name = match.group(1)
        replacement = match.group(2)
        line = _line_of(comment_free_view, match.start())
        if _TRADE_BYPASS_BARE_PATTERN.search(replacement) or _CTRADE_CONSTRUCTION_PATTERN.search(
            replacement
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
        for pattern, label in _BLOCKED_CAPABILITY_BARE_PATTERNS:
            if pattern.search(replacement):
                findings.append(
                    StaticFinding(
                        code=StaticCheckCode.BLOCKED_CAPABILITY,
                        severity=StaticSeverity.FAIL,
                        message=(
                            f"#define {name!r} aliases blocked capability {label}: "
                            f"{replacement!r}"
                        ),
                        line=line,
                    )
                )
                break
    return findings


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


def run_static_checks(source: str, design: StrategyDesign) -> StaticCheckReport:
    """Pure, no-IO analysis of one generated `.mq5` `source` against
    `design` — every check row in this module's docstring / design §
    "Static Validator". Deterministic finding order: source line
    ascending, then code (design § "Static Validator", `run_static_
    checks()`)."""
    code_view, comment_free_view = _tokenize(source)
    decls = _parse_input_decls(code_view)

    findings: list[StaticFinding] = []
    findings.extend(_check_kernel_includes(comment_free_view))
    findings.extend(_check_input_contract(decls, design))
    findings.extend(_check_trade_bypass(code_view))
    findings.extend(_check_position_bypass(code_view))
    findings.extend(_check_newbar_gate(code_view, design))
    findings.extend(_check_handle_release(code_view))
    findings.extend(_check_copybuffer(code_view))
    findings.extend(_check_secret_literal(comment_free_view))
    findings.extend(_check_blocked_capability(comment_free_view, code_view))
    findings.extend(_check_define_alias(comment_free_view))
    findings.extend(_check_function_macro_define(comment_free_view))
    findings.extend(_check_param_unreferenced(code_view, decls, design))

    findings.sort(key=lambda finding: (finding.line, finding.code.value))
    return StaticCheckReport(findings=tuple(findings))
