"""Authored chart-relative dependency contracts; no observed-proof representation.

Literal-only parsing retains its historical lexical behavior. Token-using sources
opt into bounded strict syntax, not arbitrary MQL semantic evaluation. Concrete
RUN resolution and causal-manifest validation remain the caller's responsibility.
"""
from __future__ import annotations

import re

INDICATOR_HANDLE_FUNCTIONS: tuple[str, ...] = (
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

DEPENDENCY_DECLARATION = re.compile(
    r"^// RTB_DEPENDENCY ([A-Za-z_][A-Za-z0-9_]*) "
    r"(PERIOD_[A-Z0-9]+) ([A-Za-z_][A-Za-z0-9_]*) "
    r"([0-9]+) ([1-9][0-9]*) ([1-9][0-9]*)$",
    re.MULTILINE,
)


def mql_code_views(source: str) -> tuple[str, str, str]:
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



def parse_dependency_declarations(source: str) -> tuple[tuple[str, str, str, int, int, int], ...]:
    """Parse canonical authored declarations without inventing a concrete RUN."""
    lines = tuple(line for line in source.splitlines() if line.startswith("// RTB_DEPENDENCY"))
    matches = tuple(DEPENDENCY_DECLARATION.finditer(source))
    if len(matches) != len(lines):
        raise ValueError("professional source requires only canonical RTB_DEPENDENCY declarations")
    parsed = tuple(sorted(
        (m[1], m[2], m[3], int(m[4]), int(m[5]), int(m[6])) for m in matches
    ))
    if any(d[1] == "PERIOD_CURRENT" for d in parsed):
        _require_relative_bindings(source, parsed, matches)
    return parsed


def has_relative_declarations(source: str) -> bool:
    """Detect opt-in without changing literal-only publication/readback."""
    return any(
        line.startswith("// RTB_DEPENDENCY") and "PERIOD_CURRENT" in line.split()
        for line in source.splitlines()
    )


def timeframe_portable(source: str) -> bool:
    """Strict authored syntax only; does NOT grant target qualification."""
    try:
        parsed = parse_dependency_declarations(source)
    except ValueError:
        return False
    if parsed:
        return any(d[1] == "PERIOD_CURRENT" for d in parsed)
    return _indicator_free_portable(source)


def _indicator_free_portable(source: str) -> bool:
    """Conservative lexical proof for a small, indicator-free chart-bound EA dialect."""
    code, uncommented, state = mql_code_views(source)
    if state not in {"code", "line_comment"} or "\\" in code:
        return False
    includes = {
        f'../Include/RTB/{name}.mqh' for name in (
            'StrategyContext', 'PositionOwnership', 'RiskSizing', 'TradeManagement', 'SignalLogger'
        )
    }
    for line in uncommented.splitlines():
        if line.lstrip().startswith('#'):
            match = re.fullmatch(r'\s*#include\s+"([^"\r\n]+)"\s*', line)
            if not (match and match[1] in includes) and not re.fullmatch(
                r'\s*#property\s+strict\s*', line
            ):
                return False
    if re.search(r'\b(?:INVALID_HANDLE|PERIOD_[A-Z0-9_]+)\b', code):
        return False
    # Only these kernel helpers and pure platform operations are understood.
    safe = {
        'Context_Init', 'Context_IsNewBar', 'Trade_ReadOwnBook',
        'Trade_ReadOwnCloseBetween', 'Trade_CloseAllOwn', 'Trade_OpenLong',
        'Trade_OpenShort', 'Risk_LotForCashRisk', 'Signal_Log', 'CopyRates',
        'SymbolInfoTick', 'SymbolInfoDouble', 'PeriodSeconds', 'ArraySetAsSeries', 'TimeCurrent',
        'TimeToStruct', 'StructToTime', 'TimeToString', 'StringFormat',
        'MathIsValidNumber', 'MathMax', 'MathMin', 'NormalizeDouble',
    }
    controls = {'if', 'for', 'while', 'switch', 'int', 'double', 'bool', 'long', 'datetime'}
    lifecycle = {'OnInit', 'OnDeinit', 'OnTick'}
    calls = list(re.finditer(r'\b([A-Za-z_][A-Za-z0-9_]*)\s*\(', code))
    if any(m[1] not in safe | controls | lifecycle for m in calls):
        return False
    if re.search(r'\(\s*\*', code):
        return False
    for name in safe | lifecycle:
        if len(re.findall(rf'\b{re.escape(name)}\b', code)) != sum(
            m[1] == name for m in calls
        ):
            return False
    for name in lifecycle:
        if sum(m[1] == name for m in calls) != 1:
            return False
    # No member/indirect calls or definitions masquerading as approved helpers.
    for m in calls:
        before = code[:m.start()].rstrip()
        if before.endswith(('.', '::', '->')):
            return False
        if m[1] in safe and re.search(
            r'\b(?:void|bool|int|long|double|string|datetime|\w+\s*\*)\s+$',
            code[max(0, m.start()-80):m.start()],
        ):
            return False
    definitions = {}
    for name, signature in (
        ('OnInit', r'int\s+OnInit\s*\(\s*\)'),
        ('OnDeinit', r'void\s+OnDeinit\s*\(\s*const\s+int\s+\w+\s*\)'),
        ('OnTick', r'void\s+OnTick\s*\(\s*\)'),
    ):
        found = list(re.finditer(r'\b' + signature + r'\s*\{', code))
        if len(found) != 1:
            return False
        start = found[0].end()
        depth = 1
        for pos in range(start, len(code)):
            depth += (code[pos] == '{') - (code[pos] == '}')
            if depth == 0:
                definitions[name] = (start, pos)
                break
        else:
            return False
    contexts = [m for m in calls if m[1] == 'Context_Init']
    copies = [m for m in calls if m[1] == 'CopyRates']
    if len(contexts) != 1 or not copies:
        return False
    init = definitions['OnInit']
    ctx = contexts[0]
    if not init[0] <= ctx.start() < init[1]:
        return False
    prefix = code[init[0]:ctx.start()]
    if prefix.count('{') != prefix.count('}') or not re.search(
        r'(?:^|[;{}])\s*if\s*\(\s*!\s*$', prefix
    ):
        return False
    try:
        args = _arguments(code, ctx.end() - 1)
        if len(args) != 6 or args[0] != 'g_ctx' or args[2:4] != ('_Symbol', '_Period'):
            return False
        ctx_end = ctx.end()
        depth = 1
        while depth:
            depth += (code[ctx_end] == '(') - (code[ctx_end] == ')')
            ctx_end += 1
        if not re.match(r'\s*\)\s*return\s+INIT_FAILED\s*;', code[ctx_end:]):
            return False
        if len(re.findall(r'\bSStrategyContext\s+g_ctx\s*;', code)) != 1:
            return False
        kernel_calls = 0
        for m in calls:
            name = m[1]
            if name not in safe:
                continue
            arguments = _arguments(code, m.end() - 1)
            if name == 'CopyRates' and (
                len(arguments) != 5 or arguments[:2] != ('_Symbol', '_Period')
                or not definitions['OnTick'][0] <= m.start() < definitions['OnTick'][1]
            ):
                return False
            if name == 'SymbolInfoTick' and (len(arguments) != 2 or arguments[0] != '_Symbol'):
                return False
            if name == 'SymbolInfoDouble' and arguments != (
                '_Symbol', 'SYMBOL_TRADE_TICK_SIZE'
            ):
                return False
            if name == 'PeriodSeconds' and arguments != ('_Period',):
                return False
            if name.startswith(('Trade_', 'Risk_', 'Signal_', 'Context_')):
                kernel_calls += 1
                if not arguments or arguments[0] != 'g_ctx':
                    return False
            # Approved calls may not be defined by the source itself.
            end = m.end()
            depth = 1
            while depth:
                depth += (code[end] == '(') - (code[end] == ')')
                end += 1
            if re.match(r'\s*\{', code[end:]):
                return False
        if len(re.findall(r'\bg_ctx\b', code)) != kernel_calls + 1:
            return False
        if len(re.findall(r'\b_Symbol\b', code)) != (
            1 + len(copies) + sum(
                m[1] in {'SymbolInfoTick', 'SymbolInfoDouble'} for m in calls
            )
        ) or len(re.findall(r'\b_Period\b', code)) != (
            1 + len(copies) + sum(m[1] == 'PeriodSeconds' for m in calls)
        ):
            return False
        # Binding tokens may occur only in the exact approved call arguments.
        scrub = code
        for m in reversed(calls):
            if m[1] in {
                'Context_Init', 'CopyRates', 'SymbolInfoTick', 'SymbolInfoDouble', 'PeriodSeconds'
            }:
                opening = m.end() - 1
                end = opening + 1
                depth = 1
                while depth:
                    depth += (code[end] == '(') - (code[end] == ')')
                    end += 1
                chunk = scrub[m.start():end]
                chunk = re.sub(r'\b(?:_Symbol|_Period)\b', lambda x: ' ' * len(x[0]), chunk)
                scrub = scrub[:m.start()] + chunk + scrub[end:]
        if re.search(r'\b(?:_Symbol|_Period)\b', scrub):
            return False
    except (ValueError, IndexError):
        return False
    return True


def _arguments(code: str, opening: int) -> tuple[str, ...]:
    """Split a balanced call in the shared lexical view; no expression evaluation."""
    depth = 0
    start = opening + 1
    args = []
    for index in range(opening, len(code)):
        char = code[index]
        if char == "(":
            depth += 1
        elif char == ")":
            depth -= 1
            if depth == 0:
                args.append(code[start:index].strip())
                return tuple(args)
        elif char == "," and depth == 1:
            args.append(code[start:index].strip())
            start = index + 1
        elif char in "{};":
            break
    raise ValueError("relative dependency call syntax is unsupported")


def _require_relative_bindings(source, declarations, matches):
    """Bind each handle once; retain distinct buffer/shift observations of it."""
    code, uncommented, state = mql_code_views(source)
    if state not in {"code", "line_comment"} or "\\" in code:
        raise ValueError("relative dependency source has unsupported lexical syntax")
    # Do not interpret conditional compilation or macros. The observer's one
    # unrelated constant is allowed when reading already instrumented source.
    for line in uncommented.splitlines():
        if line.lstrip().startswith("#") and not re.fullmatch(
            r'\s*#(?:include\s+"[^"\r\n]+"|property\s+[^\r\n]+|'
            r'define RTB_ALLOWED_TICK_FLAG_MASK (?:0x[0-9A-F]+|[0-9]+))\s*', line
        ):
            raise ValueError("relative dependencies do not support preprocessor indirection")
    # A declaration must be an actual standalone line comment, not text inside
    # a block comment or literal. Tokenizing its prefix establishes lexical state.
    for match in matches:
        if mql_code_views(source[:match.start()])[2] != "code":
            raise ValueError("relative dependency declaration is not a source comment")
    by_handle = {}
    observations = set()
    for _indicator, period, handle, buffer, shift, _warmup in declarations:
        observation = (handle, buffer, shift)
        if (handle in by_handle and by_handle[handle] != period) or observation in observations:
            raise ValueError("relative dependency handle declarations are ambiguous")
        by_handle[handle] = period
        observations.add(observation)
    calls = list(re.finditer(
        r"\b(?:" + "|".join(INDICATOR_HANDLE_FUNCTIONS) + r")\s*\(", code
    ))
    assignments = list(re.finditer(
        r"\b([A-Za-z_][A-Za-z0-9_]*)\s*=\s*("
        + "|".join(INDICATOR_HANDLE_FUNCTIONS) + r")\s*\(", code
    ))
    if len(calls) != len(assignments) or len(assignments) != len(by_handle):
        raise ValueError("relative dependency constructors require unique direct assignments")
    # Bind only canonical direct OnInit assignments. Nested/conditional
    # constructor syntax is not interpreted as a portability guarantee.
    initializers = list(re.finditer(r"\bint\s+(?:RTBUser)?OnInit\s*\(\s*\)\s*\{", code))
    if source.startswith("// RTB_GENERATION_INPUT_SHA256="):
        initializers = [m for m in initializers if "RTBUserOnInit" in m[0]]
    if len(initializers) != 1:
        raise ValueError("relative dependencies require one canonical OnInit")
    body_start = initializers[0].end()

    def direct_init(position):
        if position < body_start:
            return False
        depth = 1
        for char in code[body_start:position]:
            if char == "{":
                depth += 1
            elif char == "}":
                depth -= 1
            if depth == 0:
                return False
        return depth == 1

    seen = set()
    for assignment in assignments:
        handle = assignment[1]
        if handle in seen or handle not in by_handle:
            raise ValueError("relative dependency handle binding is ambiguous")
        seen.add(handle)
        prefix = code[body_start:assignment.start()].rstrip()
        # The observer reads the global handle, never a same-named local.
        if not direct_init(assignment.start()) or (prefix and prefix[-1] not in ";}"):
            raise ValueError("relative dependency handle must be a direct OnInit assignment")
        args = _arguments(code, assignment.end() - 1)
        period = by_handle[handle]
        expected = {"_Period", "PERIOD_CURRENT", "0"} if period == "PERIOD_CURRENT" else {period}
        if len(args) < 2 or args[0] != "_Symbol" or args[1] not in expected:
            raise ValueError("relative dependency constructor timeframe does not match declaration")
        # One canonical GLOBAL initialization and one constructor assignment.
        # Restrict all handle occurrences, not just selected write operators:
        # a by-reference helper call is a write without an assignment token.
        escaped = re.escape(handle)
        globals_ = list(re.finditer(
            rf"\bint\s+({escaped})\s*=\s*INVALID_HANDLE\s*;", code
        ))
        if len(globals_) != 1:
            raise ValueError("relative dependency requires one global initialized handle")
        global_ = globals_[0]
        before_global = code[:global_.start()]
        if (global_.start() >= body_start
                or before_global.count("{") != before_global.count("}")):
            raise ValueError("relative dependency handle initialization is not global")
        allowed = {global_.start(1), assignment.start(1)}
        # Canonical read-only uses. Unknown uses (including aliases, local
        # declarations, address-taking and custom helper calls) fail closed.
        read_patterns = (
            rf"\b(?:CopyBuffer|BarsCalculated|IndicatorRelease)\s*\(\s*({escaped})\s*[,)]",
            rf"\b({escaped})\s*(?:==|!=)\s*INVALID_HANDLE\b",
            rf"\bINVALID_HANDLE\s*(?:==|!=)\s*({escaped})\b",
        )
        for pattern in read_patterns:
            allowed.update(m.start(1) for m in re.finditer(pattern, code))
        if any(m.start() not in allowed for m in re.finditer(rf"\b{escaped}\b", code)):
            raise ValueError("relative dependency handle use is unsupported or ambiguous")
        writes = list(re.finditer(rf"\b{escaped}\s*=(?!=)", code))
        if {m.start() for m in writes} != {global_.start(1), assignment.start(1)}:
            raise ValueError("relative dependency handle is reassigned")
        if re.search(
            rf"(?:[&]\s*\b{escaped}\b|(?:\+\+|--)\s*\b{escaped}\b|"
            rf"\b{escaped}\s*(?:\+\+|--|(?:<<|>>|[+*/%&|^-])=))", code
        ):
            raise ValueError("relative dependency handle mutation is unsupported")
    contexts = list(re.finditer(r"\bContext_Init\s*\(", code))
    if len(contexts) != 1:
        raise ValueError("relative dependencies require one Context_Init")
    context = contexts[0]
    if not direct_init(context.start()) or not re.search(
        r"(?:^|[;{}])\s*if\s*\(\s*!\s*$", code[body_start:context.start()]
    ):
        raise ValueError("relative dependency context must be checked directly in OnInit")
    args = _arguments(code, context.end() - 1)
    if len(args) != 6 or args[2] != "_Symbol" or args[3] != "_Period":
        raise ValueError("relative dependency Context_Init timeframe must be _Period")
    # These names must be native/kernel tokens, not caller-defined shadows.
    protected = ("_Period", "PERIOD_CURRENT", "Context_Init", *INDICATOR_HANDLE_FUNCTIONS)
    for name in protected:
        if re.search(rf"\b(?:int|bool|long|double|void|ENUM_TIMEFRAMES)\s+{name}\b", code):
            raise ValueError("relative dependency source shadows a binding token")
