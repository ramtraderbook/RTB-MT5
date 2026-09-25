"""Tests for the permissions/capability model (PR4, Phase 4).

Covers spec `terminal-permissions` scenarios: factory output matches
mode, `research` declares compile/backtest/optimize with no execution,
`audit_readonly` declares only reads, trade-mutation capability is
structurally absent (not flag-disabled) for every registered terminal,
and an unmapped mode fails closed.

`TestNoTradeCapabilityExists` (task 4.2) is the MANDATORY structural
source-scan acceptance gate. It is a STANDING gate, not a one-time
RED/GREEN pair — it must stay in the suite and fail the build the
moment a trade/order/position-mutation capability, or a literal MT5
trade-mutation call, is introduced anywhere under `backend/src/rtb`.

`TestUnmappedModeFailsClosed` (task 4.7) is the mandatory fail-closed
RED test: an unknown/missing mode raises `ConfigError` immediately —
`build_toolset` never returns a default capability set, permissive or
otherwise.
"""

from __future__ import annotations

import ast
import re
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from rtb.permissions.capabilities import MODE_CAPABILITIES, Capability
from rtb.permissions.factory import CapabilityIntegrityError, ConfigError, ToolSet, build_toolset
from rtb.registry.loader import load_registry
from rtb.registry.models import Mode, TerminalConfig

_REPO_RTB_SRC = Path(__file__).resolve().parents[2] / "backend" / "src" / "rtb"
_REPO_CONFIG_TERMINALS = Path(__file__).resolve().parents[2] / "config" / "terminals.yaml"
_DIVERGENCE_DECISIONS_SOURCE = _REPO_RTB_SRC / "storage" / "divergence_decisions.py"

# Literal MT5 trade-mutation API calls. Spec `terminal-permissions`
# testing strategy + tasks.md task 4.2: these must never be CALLED
# anywhere under backend/src/rtb. Matched as call-sites (identifier
# followed by an opening paren), not as bare substrings, so that
# defensive documentation mentioning these names in prose (e.g. the
# `MT5API` Protocol docstring in mt5client/connection.py, which lists
# them in backtick-quoted prose as intentionally excluded — never as a
# `.name` attribute reference) does not false-positive.
_FORBIDDEN_MT5_CALL_PATTERNS = [
    re.compile(r"\border_send\s*\("),
    re.compile(r"\border_check\s*\("),
    re.compile(r"\border_calc_\w*\s*\("),
    re.compile(r"\bBuy\s*\("),
    re.compile(r"\bSell\s*\("),
    re.compile(r"\bpositions_modify\s*\("),
]

# Attribute REFERENCES to the same trade-mutation symbols — not just
# call-sites. A call-site-only scan would miss aliasing such as
# `f = api.order_send` (bound but not yet called at scan time, still a
# reachable path to a live trade). Matched as `.name` so backtick-quoted
# prose mentions (no leading dot) keep false-positive-proofing intact
# (risk-review finding: source-scan soundness,
# `rtb-mt5/safety-readonly-runtime-enforcement`).
_FORBIDDEN_MT5_ATTRIBUTE_PATTERNS = [
    re.compile(r"\.order_send\b"),
    re.compile(r"\.order_check\b"),
    re.compile(r"\.order_calc_\w*\b"),
    re.compile(r"\.Buy\b"),
    re.compile(r"\.Sell\b"),
    re.compile(r"\.positions_modify\b"),
]

# Dynamic-access REACHES to the same trade-mutation symbols via a
# `getattr(obj, 'order_send')`-style literal. D2 hardening: a call-site
# and attribute-reference scan alone would miss the primary evasion — a
# module reaching a trade method by a string literal fed to `getattr`
# (`getattr(api, 'order_send')(...)`). These flag the literal forms
# without false-positiving on the legitimate `getattr(self.__wrapped,
# name)` in `connection.py` (a NAME variable, not a quoted trade
# literal).
#
# R2-3 hardening: the receiver is `[\w.]+`, not `\w+`, so a DOTTED
# receiver (`getattr(connection.api, 'order_send')`) is also caught, and
# the `Buy`/`Sell` literals are included alongside the order/positions
# ones.
_FORBIDDEN_GETATTR_PATTERNS = [
    re.compile(r"""getattr\(\s*[\w.]+\s*,\s*['"]order_send['"]"""),
    re.compile(r"""getattr\(\s*[\w.]+\s*,\s*['"]order_check['"]"""),
    re.compile(r"""getattr\(\s*[\w.]+\s*,\s*['"]order_calc_\w*['"]"""),
    re.compile(r"""getattr\(\s*[\w.]+\s*,\s*['"]positions_modify['"]"""),
    re.compile(r"""getattr\(\s*[\w.]+\s*,\s*['"]Buy['"]"""),
    re.compile(r"""getattr\(\s*[\w.]+\s*,\s*['"]Sell['"]"""),
]

_FORBIDDEN_MT5_PATTERNS = (
    _FORBIDDEN_MT5_CALL_PATTERNS + _FORBIDDEN_MT5_ATTRIBUTE_PATTERNS + _FORBIDDEN_GETATTR_PATTERNS
)

# D2 hardening: raw `MetaTrader5` module imports must be confined to a
# tiny reviewed set. A module elsewhere importing the raw module could
# reach `order_send` through `getattr` before the value is wrapped in
# `ReadOnlyMT5Proxy`. `rtb.mt5client` itself takes the API by dependency
# injection and imports nothing; the legitimate raw imports are the lazy
# factories in `rtb/api/deps.py` and `rtb/mcp/__main__.py` (change
# `mcp-server-launcher` -- the production MCP stdio composition root
# needs the same dependency-injection seam `rtb/api/deps.py` already
# established, for the same reason: it must hand `MT5Connection` the
# real module without ever calling a trade symbol on it itself). Each
# factory returns the RAW module UNWRAPPED -- the wrap does not happen at
# the factory. The confinement instead relies on every consumer handing
# that raw module straight into `MT5Connection.__init__`
# (`rtb/mt5client/connection.py:203`), which wraps it in `ReadOnlyMT5Proxy`
# before the connection object exposes it via `.api` (never calls a trade
# symbol on the raw module itself, enforced by the forbidden-symbol scan
# above). Those two reviewed files are the documented exceptions below.
_MT5_IMPORT_PATTERN = re.compile(r"^\s*(from|import)\s+MetaTrader5\b", re.MULTILINE)
_MT5_IMPORT_ALLOWED_DIRS = (_REPO_RTB_SRC / "mt5client",)
_MT5_IMPORT_ALLOWED_FILES = (
    _REPO_RTB_SRC / "api" / "deps.py",
    _REPO_RTB_SRC / "mcp" / "__main__.py",
    # Sole ownership-contained raw market-data choke point.  The dynamic
    # import is immediately confined behind the read-only connection wrapper.
    _REPO_RTB_SRC / "tester" / "process.py",
    _REPO_RTB_SRC / "tester" / "profile_probe.py",
)

# Capability/tool NAME pattern that would indicate a trade/order/
# position-mutation capability slipped in (design's testing strategy
# regex, spec `terminal-permissions`).
#
# D1 hardening: the original pattern only caught the `position_(open|
# close|modify)` word order and missed the reversed `(open|close|
# modify)_position` forms plus a bare `execute` — all natural spellings
# for a trade-mutation capability. Broadened to catch both word orders,
# bare `position`, `hedge`, `close_all`, and `execute`. Still
# case-insensitive; still does NOT match any
# legitimate capability value (read_account/read_history/read_market/
# compile/backtest/optimize) or Mode value (research/audit_readonly).
_FORBIDDEN_NAME_PATTERN = re.compile(
    r"order|trade|position|hedge|close_all|execute|buy|sell",
    re.IGNORECASE,
)


# R2-4 hardening (`jd-fix-round-5`, FIX-2): the regex-based
# `_FORBIDDEN_GETATTR_PATTERNS` layer above matches receiver `[\w.]+`,
# which cannot match a SUBSCRIPTED receiver (`getattr(apis[0],
# 'order_send')`), a CALL-expression receiver (`getattr(factory(),
# 'order_send')`), or a string-concatenation target (`getattr(api,
# 'order_' + 'send')`). The runtime `ReadOnlyMT5Proxy` already enforces
# the allowlist unconditionally regardless of source shape -- this is
# NOT a security hole, only a hardening of this SECONDARY static scan.
# An AST-based scan is receiver-shape-agnostic by construction (it walks
# the actual `getattr(...)` call node, whatever its first argument
# expression is) and can constant-fold a `BinOp` string concatenation of
# literals, while still correctly NOT flagging a genuine NAME argument
# (e.g. `getattr(self.__wrapped, name)` in `connection.py`) as anything
# other than what it is: not a constant string at all.
#
# IMPORTANT SCOPE NOTE (`jd-fix-round-6`, R2-3): this AST layer is a
# best-effort SECONDARY tripwire, not the authoritative control. The
# PRIMARY, authoritative enforcement is the RUNTIME `ReadOnlyMT5Proxy`
# allowlist, checked UNCONDITIONALLY regardless of how the attribute
# name or receiver expression was constructed. No static scan -- this
# one included -- can be made Turing-complete-sound: an ALIASED
# `g = getattr; g(api, 'order_send')`, `operator.attrgetter('order_send')
# (api)`, or reaching the symbol via `eval`/`exec` are FUNDAMENTALLY out
# of static reach. This scan closes the CHEAP, worthwhile gaps (exotic
# receivers, string-concatenation targets, keyword-arg dynamic imports,
# placeholder-free f-strings) without chasing full soundness -- no test
# in this file asserts those fundamentally-unreachable forms are caught.
_FORBIDDEN_TRADE_SYMBOLS = frozenset(
    {"order_send", "order_check", "positions_modify", "Buy", "Sell"}
)


def _is_forbidden_trade_symbol(value: str) -> bool:
    """`order_calc_*` is a family (e.g. `order_calc_margin`,
    `order_calc_profit`), not one literal -- matched by prefix; every
    other forbidden symbol is matched by exact value."""
    return value in _FORBIDDEN_TRADE_SYMBOLS or value.startswith("order_calc_")


def _fold_constant_string(node: ast.AST) -> str | None:
    """Best-effort constant-folding for a `getattr()`/dynamic-import
    string argument: a plain string literal, a `BinOp` string-
    concatenation chain of string literals (e.g. `'order_' + 'send'`),
    or (`jd-fix-round-6`, R2-3) an f-string (`ast.JoinedStr`) whose parts
    are ALL themselves foldable to a constant string -- e.g. a
    placeholder-free f-string `f"order_send"`, or one whose `{...}`
    placeholder is itself a nested foldable constant. Returns `None` for
    anything else -- in particular a `Name` node (a variable), which is
    the legitimate `getattr(obj, name)` dynamic-dispatch shape this scan
    must never flag, or an f-string with a genuinely dynamic
    (non-constant) placeholder."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        left = _fold_constant_string(node.left)
        right = _fold_constant_string(node.right)
        if left is not None and right is not None:
            return left + right
        return None
    if isinstance(node, ast.JoinedStr):
        parts: list[str] = []
        for value in node.values:
            if isinstance(value, ast.Constant) and isinstance(value.value, str):
                parts.append(value.value)
                continue
            if isinstance(value, ast.FormattedValue):
                folded = _fold_constant_string(value.value)
                if folded is None:
                    return None
                parts.append(folded)
                continue
            return None
        return "".join(parts)
    return None


def _first_positional_or_keyword_string(node: ast.Call, *, keyword_name: str) -> str | None:
    """Constant-folds the call's first POSITIONAL argument, or
    (`jd-fix-round-6`, R2-3 hardening) its `keyword_name=` KEYWORD
    argument when no positional argument was given -- closes
    `__import__(name='MetaTrader5')`/`importlib.import_module(
    name='MetaTrader5')`, which bypassed the original positional-only
    check. (`getattr()`'s name argument is itself positional-only at the
    CPython level -- a keyword form does not exist to check for.)"""
    if node.args:
        return _fold_constant_string(node.args[0])
    for kw in node.keywords:
        if kw.arg == keyword_name:
            return _fold_constant_string(kw.value)
    return None


def _check_getattr_call(node: ast.Call) -> list[str]:
    func = node.func
    if not (isinstance(func, ast.Name) and func.id == "getattr"):
        return []
    if len(node.args) < 2:
        return []
    folded = _fold_constant_string(node.args[1])
    if folded is not None and _is_forbidden_trade_symbol(folded):
        return [f"getattr(..., {folded!r}) at line {node.lineno}"]
    return []


def _check_dynamic_mt5_import_call(node: ast.Call) -> list[str]:
    """Flags `__import__('MetaTrader5')` and
    `importlib.import_module('MetaTrader5')` -- the dynamic-import
    counterparts of the static `import MetaTrader5`/`from MetaTrader5
    import ...` lines `_MT5_IMPORT_PATTERN` already scans for -- INCLUDING
    (`jd-fix-round-6`, R2-3) the `name=`-keyword-argument form of either
    call. Confined to the SAME allowed dirs/files by the caller, exactly
    like the static-import scan."""
    func = node.func
    target: str | None = None
    if isinstance(func, ast.Name) and func.id == "__import__":
        target = _first_positional_or_keyword_string(node, keyword_name="name")
    elif (
        isinstance(func, ast.Attribute)
        and func.attr == "import_module"
        and isinstance(func.value, ast.Name)
        and func.value.id == "importlib"
    ):
        target = _first_positional_or_keyword_string(node, keyword_name="name")
    if target == "MetaTrader5":
        return [f"dynamic import of {target!r} at line {node.lineno}"]
    return []


def _iter_forbidden_ast_findings(source: str, filename: str = "<test>") -> list[str]:
    """Parse `source` with `ast` and return a human-readable description
    of every forbidden `getattr(<any receiver>, <constant-folded trade
    symbol>)` call and every dynamic `MetaTrader5` import found,
    regardless of the receiver expression's shape. Complements (does
    NOT replace) the regex layer above."""
    tree = ast.parse(source, filename=filename)
    findings: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            findings.extend(_check_getattr_call(node))
            findings.extend(_check_dynamic_mt5_import_call(node))
    return findings


def _scan_target_py_files(directory: Path) -> list[Path]:
    """Return every `.py` file under `directory`.

    Vacuous-pass guard (risk-review finding: source-scan soundness,
    `rtb-mt5/safety-readonly-runtime-enforcement`): raises
    `AssertionError` if `directory` is missing/not a directory, or if it
    contains zero `.py` files. A scan over zero files vacuously passes
    and proves nothing — it must fail loudly instead of silently
    green-lighting an empty scan (e.g. if `backend/src/rtb` were ever
    renamed or moved without updating this test).
    """
    assert directory.is_dir(), (
        f"{directory} must exist and be a directory; the structural "
        "source scan cannot prove anything if its target directory is "
        "missing."
    )
    scanned_files = list(directory.rglob("*.py"))
    assert scanned_files, (
        f"Structural source scan found zero .py files under {directory} "
        "— a scan over zero files vacuously passes and proves nothing; "
        "this must fail instead of silently green-lighting an empty scan."
    )
    return scanned_files


def _terminal_config(mode: Mode, terminal_id: str = "some_terminal") -> TerminalConfig:
    return TerminalConfig(
        id=terminal_id, path="C:/MT5/x/terminal64.exe", mode=mode, installed=False
    )


class TestFactoryOutputMatchesMode:
    """Spec scenario: Factory output matches mode — the factory's result
    equals the mode's capability set with no manual override applied."""

    def test_research_toolset_equals_research_capability_set(self) -> None:
        cfg = _terminal_config(Mode.RESEARCH, "research_01")

        toolset = build_toolset(cfg)

        assert toolset.capabilities == MODE_CAPABILITIES[Mode.RESEARCH]
        assert toolset.mode is Mode.RESEARCH
        assert toolset.terminal_id == "research_01"

    def test_audit_readonly_toolset_equals_audit_readonly_capability_set(self) -> None:
        cfg = _terminal_config(Mode.AUDIT_READONLY, "darwinex_demo")

        toolset = build_toolset(cfg)

        assert toolset.capabilities == MODE_CAPABILITIES[Mode.AUDIT_READONLY]
        assert toolset.mode is Mode.AUDIT_READONLY
        assert toolset.terminal_id == "darwinex_demo"


class TestResearchDeclaresAnalysisNoExecution:
    """Spec scenario: research_01 has no trade tool — compile/backtest/
    optimize are registered, no order-placement/trade-execution
    capability exists."""

    def test_research_has_compile_backtest_optimize_and_reads(self) -> None:
        toolset = build_toolset(_terminal_config(Mode.RESEARCH, "research_01"))

        assert toolset.has(Capability.COMPILE)
        assert toolset.has(Capability.BACKTEST)
        assert toolset.has(Capability.OPTIMIZE)
        assert toolset.has(Capability.READ_ACCOUNT)
        assert toolset.has(Capability.READ_HISTORY)
        assert toolset.has(Capability.READ_MARKET)

    def test_research_toolset_has_no_forbidden_capability_name(self) -> None:
        toolset = build_toolset(_terminal_config(Mode.RESEARCH, "research_01"))

        for capability in toolset.capabilities:
            assert not _FORBIDDEN_NAME_PATTERN.search(capability.value), capability

    def test_research_mode_also_cannot_place_live_trades(self) -> None:
        """Spec scenario: research mode also cannot place live trades
        either — no trade-execution capability exists for research,
        even though compile/backtest/optimize remain available."""
        toolset = build_toolset(_terminal_config(Mode.RESEARCH, "research_02"))

        trade_like = {c for c in toolset.capabilities if _FORBIDDEN_NAME_PATTERN.search(c.value)}
        assert trade_like == set()
        assert toolset.has(Capability.COMPILE)
        assert toolset.has(Capability.BACKTEST)
        assert toolset.has(Capability.OPTIMIZE)


class TestAuditReadonlyHasOnlyReads:
    """Spec scenario: darwinex_demo has only read tools — only read-
    backed capabilities appear for `audit_readonly` mode."""

    def test_audit_readonly_capabilities_are_exactly_the_three_reads(self) -> None:
        toolset = build_toolset(_terminal_config(Mode.AUDIT_READONLY, "darwinex_demo"))

        assert toolset.capabilities == {
            Capability.READ_ACCOUNT,
            Capability.READ_HISTORY,
            Capability.READ_MARKET,
        }
        assert not toolset.has(Capability.COMPILE)
        assert not toolset.has(Capability.BACKTEST)
        assert not toolset.has(Capability.OPTIMIZE)

    def test_darwinex_real_also_has_only_reads(self) -> None:
        toolset = build_toolset(_terminal_config(Mode.AUDIT_READONLY, "darwinex_real"))

        assert toolset.capabilities == {
            Capability.READ_ACCOUNT,
            Capability.READ_HISTORY,
            Capability.READ_MARKET,
        }


class TestNoTradeCapabilityExists:
    """MANDATORY structural source-scan acceptance gate (task 4.2).

    A STANDING gate: it must remain in the suite and keep failing the
    build the moment a trade/order/position-mutation capability, MCP
    tool symbol, or literal MT5 trade-mutation call is introduced
    anywhere under `backend/src/rtb`.
    """

    def test_capability_enum_has_no_trade_member(self) -> None:
        for member in Capability:
            assert not _FORBIDDEN_NAME_PATTERN.search(member.name), member.name
            assert not _FORBIDDEN_NAME_PATTERN.search(member.value), member.value

    def test_mode_capabilities_contain_no_trade_capability_for_any_mode(self) -> None:
        for mode, capabilities in MODE_CAPABILITIES.items():
            for capability in capabilities:
                assert not _FORBIDDEN_NAME_PATTERN.search(capability.value), (mode, capability)

    def test_no_trade_mutation_call_anywhere_under_rtb_source(self) -> None:
        scanned_files = _scan_target_py_files(_REPO_RTB_SRC)

        offending: list[str] = []
        for py_file in scanned_files:
            text = py_file.read_text(encoding="utf-8")
            for pattern in _FORBIDDEN_MT5_PATTERNS:
                if pattern.search(text):
                    offending.append(f"{py_file}: matches {pattern.pattern!r}")

        assert not offending, "\n".join(offending)

    def test_ast_scan_catches_forbidden_getattr_across_the_whole_rtb_source_tree(self) -> None:
        """R2-4 hardening (`jd-fix-round-5`, FIX-2): AST-based
        complement to the regex scan above -- receiver-shape-agnostic
        (catches a subscripted/called receiver the regex's `[\\w.]+`
        cannot) and constant-folds string-concatenation targets. Also
        flags a dynamic `__import__('MetaTrader5')`/`importlib.
        import_module('MetaTrader5')` outside the same allowed dirs/
        files the static-import scan already confines to. CRITICAL: the
        real codebase is clean, so this stricter scan MUST still pass
        here -- see `TestAstBasedGetattrScanCatchesExoticEvasions` below
        for the synthetic-snippet proof that it is not merely vacuous."""
        scanned_files = _scan_target_py_files(_REPO_RTB_SRC)

        offending: list[str] = []
        for py_file in scanned_files:
            text = py_file.read_text(encoding="utf-8")
            for finding in _iter_forbidden_ast_findings(text, filename=str(py_file)):
                if finding.startswith("dynamic import of"):
                    in_allowed_dir = any(
                        allowed_dir in py_file.parents for allowed_dir in _MT5_IMPORT_ALLOWED_DIRS
                    )
                    is_allowed_file = py_file in _MT5_IMPORT_ALLOWED_FILES
                    if in_allowed_dir or is_allowed_file:
                        continue
                offending.append(f"{py_file}: {finding}")

        assert not offending, "\n".join(offending)

    def test_raw_metatrader5_import_is_confined(self) -> None:
        """D2 hardening: scan every `.py` under `backend/src/rtb` and
        assert a raw `import MetaTrader5` / `from MetaTrader5` appears
        ONLY in the reviewed locations — `rtb.mt5client` (which in fact
        imports nothing, taking the API by injection), the two lazy
        factories in `rtb/api/deps.py` and `rtb/mcp/__main__.py`, and the
        ownership-contained read-only `rtb/tester/profile_probe.py` helper (change
        `mcp-server-launcher`), each of which returns the RAW module
        UNWRAPPED — the wrap happens one seam later, when the caller hands
        that module to `MT5Connection.__init__`
        (`rtb/mt5client/connection.py:203`), which wraps it in
        `ReadOnlyMT5Proxy`. This closes the main evasion: a module
        elsewhere importing the raw module and reaching `order_send` via
        `getattr` before it is ever wrapped."""
        scanned_files = _scan_target_py_files(_REPO_RTB_SRC)

        offending: list[str] = []
        for py_file in scanned_files:
            if not _MT5_IMPORT_PATTERN.search(py_file.read_text(encoding="utf-8")):
                continue
            in_allowed_dir = any(
                allowed_dir in py_file.parents for allowed_dir in _MT5_IMPORT_ALLOWED_DIRS
            )
            is_allowed_file = py_file in _MT5_IMPORT_ALLOWED_FILES
            if not (in_allowed_dir or is_allowed_file):
                offending.append(str(py_file))

        assert not offending, (
            "raw `MetaTrader5` imports must be confined to rtb.mt5client and the "
            "reviewed API/MCP factories and read-only profile probe; found "
            "unexpected import(s) in:\n" + "\n".join(offending)
        )

    @pytest.mark.parametrize(
        "terminal_id", ["research_01", "research_02", "darwinex_demo", "darwinex_real"]
    )
    def test_no_terminal_in_real_config_gets_a_trade_capability(self, terminal_id: str) -> None:
        registry = load_registry(_REPO_CONFIG_TERMINALS)
        cfg = registry.get(terminal_id)

        toolset = build_toolset(cfg)

        for capability in toolset.capabilities:
            assert not _FORBIDDEN_NAME_PATTERN.search(capability.value), (terminal_id, capability)


class TestAuditModuleCoveredByStructuralScan:
    """Task 3.12 (change `phase-7-audit-tooling`): the forbidden-symbol
    structural source-scan's target list already covers the new
    `rtb/audit/` package tree -- `_scan_target_py_files(_REPO_RTB_SRC)`
    recursively globs (`rglob("*.py")`) the WHOLE `backend/src/rtb`
    tree, so no scan-target-list change was needed for `rtb.audit` to
    be included; this test proves that inclusion explicitly rather than
    leaving it merely assumed, and proves `rtb.audit` introduces no
    `Capability`/`MODE_CAPABILITIES` diff."""

    def test_audit_package_files_are_included_in_the_scanned_set(self) -> None:
        audit_dir = _REPO_RTB_SRC / "audit"
        scanned_files = _scan_target_py_files(_REPO_RTB_SRC)
        audit_files = {p for p in scanned_files if audit_dir in p.parents}

        assert audit_files, (
            f"expected the structural scan over {_REPO_RTB_SRC} to include files under "
            f"{audit_dir}, but found none -- the scan target list no longer covers "
            "rtb.audit"
        )
        expected = {
            audit_dir / name
            for name in (
                "__init__.py",
                "errors.py",
                "adapter.py",
                "config.py",
                "criterion.py",
                "identity.py",
                "runner.py",
            )
        }
        assert expected <= audit_files

    def test_rtb_audit_defines_no_forbidden_symbol(self) -> None:
        audit_dir = _REPO_RTB_SRC / "audit"
        offending: list[str] = []
        for py_file in audit_dir.rglob("*.py"):
            text = py_file.read_text(encoding="utf-8")
            for pattern in _FORBIDDEN_MT5_PATTERNS:
                if pattern.search(text):
                    offending.append(f"{py_file}: matches {pattern.pattern!r}")
        assert not offending, "\n".join(offending)

    def test_rtb_audit_introduces_no_capability_enum_member(self) -> None:
        """`rtb.audit` MUST NOT add any `Capability` enum member or
        `MODE_CAPABILITIES` change -- verified here against the SAME
        `MODE_CAPABILITIES`/`Capability` this file's other tests pin,
        after `rtb.audit` has been imported (module-level import above
        already executed by the time this test runs)."""
        for member in Capability:
            assert not _FORBIDDEN_NAME_PATTERN.search(member.name), member.name
        for mode, capabilities in MODE_CAPABILITIES.items():
            for capability in capabilities:
                assert not _FORBIDDEN_NAME_PATTERN.search(capability.value), (mode, capability)

    def test_rtb_audit_never_imports_permissions_or_mcp(self) -> None:
        """Design decision "Module layout": `rtb.audit` depends only on
        `rtb.mt5client`, `rtb.analytics`, and `rtb.storage` -- never
        `rtb.permissions` or `rtb.mcp`."""
        audit_dir = _REPO_RTB_SRC / "audit"
        forbidden_imports = re.compile(
            r"^\s*(from|import)\s+rtb\.(permissions|mcp)\b", re.MULTILINE
        )
        offending: list[str] = []
        for py_file in audit_dir.rglob("*.py"):
            text = py_file.read_text(encoding="utf-8")
            if forbidden_imports.search(text):
                offending.append(str(py_file))
        assert not offending, "\n".join(offending)


class TestStorageSafeProfileAuthorityCallPath:
    """The API's stored-profile projection remains tester-free by structure."""

    def test_profile_projection_authority_has_no_tester_imports(self) -> None:
        campaigns_source = _REPO_RTB_SRC / "storage" / "campaigns.py"
        authority_source = _REPO_RTB_SRC / "storage" / "profile_authority.py"
        dataset_source = _REPO_RTB_SRC / "evaluation_dataset.py"
        api_routes_source = _REPO_RTB_SRC / "api" / "routes" / "campaigns.py"

        def assert_tester_free(path: Path, *, functions: set[str] | None = None) -> None:
            source = path.read_text(encoding="utf-8")
            tree = ast.parse(source, filename=str(path))
            nodes = (
                [
                    node for node in ast.walk(tree)
                    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
                    and node.name in functions
                ]
                if functions is not None else [tree]
            )
            assert nodes, f"expected guarded functions in {path}"
            for root in nodes:
                for node in ast.walk(root):
                    if isinstance(node, ast.Import):
                        assert all(not name.name.startswith("rtb.tester") for name in node.names)
                    elif isinstance(node, ast.ImportFrom):
                        assert node.module is None or not node.module.startswith("rtb.tester")
                    elif isinstance(node, ast.Call):
                        direct = isinstance(node.func, ast.Name) and node.func.id == "__import__"
                        deferred = (
                            isinstance(node.func, ast.Attribute)
                            and node.func.attr == "import_module"
                        )
                        if direct or deferred:
                            values = [*node.args, *(item.value for item in node.keywords)]
                            assert not any(
                                isinstance(value, ast.Constant)
                                and isinstance(value.value, str)
                                and value.value.startswith("rtb.tester")
                                for value in values
                            )

        assert_tester_free(
            campaigns_source,
            functions={
                "_validate_v2_profile_identity",
                "_valid_v2_profile_record",
                "list_stored",
                "project_for_campaign",
            },
        )
        assert_tester_free(authority_source)
        assert_tester_free(dataset_source)
        assert_tester_free(api_routes_source)


class TestDivergenceStorageBoundary:
    """Storage retains only primitive persistence authority, never analyzer types."""

    def test_divergence_storage_has_no_tester_import_or_deferred_import_workaround(self) -> None:
        source = _DIVERGENCE_DECISIONS_SOURCE.read_text(encoding="utf-8")
        tree = ast.parse(source)
        assert "rtb.tester" not in source
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                assert all(not alias.name.startswith("rtb.tester") for alias in node.names)
            if isinstance(node, ast.ImportFrom):
                assert node.module is None or not node.module.startswith("rtb.tester")
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                assert node.func.id != "__import__"


class TestApiModuleCoveredByStructuralScan:
    """Change `phase-8a-web-api`: mirrors
    `TestAuditModuleCoveredByStructuralScan` for the new `rtb/api/`
    package tree (spec `web-api`, requirement "No Trade/Order-Mutation
    Surface Introduced"; spec `terminal-permissions`, requirements
    "Structural Source-Scan Explicitly Covers rtb.api" and "rtb.api
    Never Imports rtb.tester")."""

    def test_api_package_files_are_included_in_the_scanned_set(self) -> None:
        api_dir = _REPO_RTB_SRC / "api"
        scanned_files = _scan_target_py_files(_REPO_RTB_SRC)
        api_files = {p for p in scanned_files if api_dir in p.parents}

        assert api_files, (
            f"expected the structural scan over {_REPO_RTB_SRC} to include files under "
            f"{api_dir}, but found none -- the scan target list no longer covers rtb.api"
        )
        expected = {api_dir / name for name in ("__init__.py", "app.py", "deps.py", "models.py")}
        assert expected <= api_files

    def test_rtb_api_defines_no_forbidden_symbol(self) -> None:
        api_dir = _REPO_RTB_SRC / "api"
        offending: list[str] = []
        for py_file in api_dir.rglob("*.py"):
            text = py_file.read_text(encoding="utf-8")
            for pattern in _FORBIDDEN_MT5_PATTERNS:
                if pattern.search(text):
                    offending.append(f"{py_file}: matches {pattern.pattern!r}")
        assert not offending, "\n".join(offending)

    def test_rtb_api_introduces_no_capability_enum_or_mode_capabilities_change(self) -> None:
        """Imports `rtb.api` first (module-level import above already
        executed by the time this test runs), then re-checks
        `Capability`/`MODE_CAPABILITIES` against the SAME baseline every
        other test in this file pins -- no diff introduced."""
        import rtb.api  # noqa: F401

        for member in Capability:
            assert not _FORBIDDEN_NAME_PATTERN.search(member.name), member.name
            assert not _FORBIDDEN_NAME_PATTERN.search(member.value), member.value
        for mode, capabilities in MODE_CAPABILITIES.items():
            for capability in capabilities:
                assert not _FORBIDDEN_NAME_PATTERN.search(capability.value), (mode, capability)

    def test_rtb_api_never_imports_rtb_tester_mcp_or_permissions(self) -> None:
        api_dir = _REPO_RTB_SRC / "api"
        forbidden_imports = re.compile(
            r"^\s*(from|import)\s+rtb\.(tester|permissions|mcp)\b", re.MULTILINE
        )
        offending: list[str] = []
        for py_file in api_dir.rglob("*.py"):
            text = py_file.read_text(encoding="utf-8")
            if forbidden_imports.search(text):
                offending.append(str(py_file))
        assert not offending, "\n".join(offending)

    def test_importing_rtb_api_app_does_not_load_rtb_tester_at_runtime(self) -> None:
        """Bugfix, `jd-fix-round-1` FIX-7: the previous test above only
        proves `rtb.api`'s own SOURCE contains no direct `import
        rtb.tester` line -- it does NOT prove the runtime module graph is
        actually free of `rtb.tester`. Before the fix, `rtb.api.deps`
        importing `rtb.storage.db` transitively triggered `rtb.storage`'s
        own package `__init__.py`, which EAGERLY re-exported
        `rtb.storage.ingest` (and therefore `rtb.tester.report`) as a
        side effect, loading the whole `rtb.tester` process-launch
        surface into `sys.modules` even though no `rtb.api` file ever
        imports it directly.

        Run in a REAL subprocess (never sharing this test process's own
        already-imported module cache -- pytest itself may have already
        imported `rtb.tester` via other test modules by the time this
        test runs) so a fresh interpreter's `import rtb.api.app` is
        proven to leave `rtb.tester` absent from `sys.modules`."""
        backend_src_dir = _REPO_RTB_SRC.parent
        probe = (
            "import sys\n"
            "import rtb.api.app\n"
            "assert 'rtb.tester' not in sys.modules, sorted(\n"
            "    m for m in sys.modules if m.startswith('rtb.')\n"
            ")\n"
        )
        result = subprocess.run(
            [sys.executable, "-c", probe],
            cwd=str(backend_src_dir),
            capture_output=True,
            text=True,
            timeout=60,
        )
        assert result.returncode == 0, (
            f"fresh `import rtb.api.app` unexpectedly loaded rtb.tester "
            f"(stdout={result.stdout!r}, stderr={result.stderr!r})"
        )

    def test_the_strategy_library_route_defers_its_domain_import(self) -> None:
        """Feature `reusable-strategy-library` (T3): the new route stays tester-free.

        The library route must serve the read-only catalog, dossier and
        compatibility preview WITHOUT pulling the generation/verification graph
        into a plain `import rtb.api.app`. Importing ANY submodule of
        `rtb.strategy_library` executes that package's `__init__`, which
        re-exports the publication service and therefore loads `rtb.flow` and
        `rtb.tester` -- so the domain import has to live INSIDE the handlers.

        This is asserted structurally, not left to the runtime probe above: the
        probe would still pass on a checkout where the route module happened not
        to be imported, and a module-level import added later would only surface
        as a mysterious tester load. Both halves are pinned -- no module-level
        domain import, and the deferred one is really there -- and then the
        module is imported in a FRESH interpreter to prove the property holds.
        """
        route_path = _REPO_RTB_SRC / "api" / "routes" / "strategy_library.py"
        source = route_path.read_text(encoding="utf-8")
        module_level = [
            line
            for line in source.splitlines()
            if line.startswith(("import ", "from "))
        ]
        assert not any(
            line.startswith("from rtb.strategy_library") for line in module_level
        ), "the library route imports the domain package at module level"
        assert any(
            line != line.lstrip()
            and line.strip() == "from rtb.strategy_library import preview as module"
            for line in source.splitlines()
        ), "the library route no longer defers its domain import into the handlers"

        probe = (
            "import sys\n"
            "import rtb.api.routes.strategy_library\n"
            "assert 'rtb.tester' not in sys.modules, sorted(\n"
            "    m for m in sys.modules if m.startswith('rtb.')\n"
            ")\n"
        )
        result = subprocess.run(
            [sys.executable, "-c", probe],
            cwd=str(_REPO_RTB_SRC.parent),
            capture_output=True,
            text=True,
            timeout=60,
        )
        assert result.returncode == 0, (
            "importing the strategy-library route loaded rtb.tester "
            f"(stdout={result.stdout!r}, stderr={result.stderr!r})"
        )

    def test_preflight_resolver_call_does_not_load_tester_or_reporting(
        self, tmp_path: Path
    ) -> None:
        config_path = tmp_path / "config" / "pipeline.json"
        config_path.parent.mkdir()
        config_path.write_text("{}", encoding="utf-8")
        probe = (
            "import sys\n"
            "from rtb.orchestrator.preflight import resolve_pipeline_jobs_root\n"
            f"resolve_pipeline_jobs_root({str(config_path)!r})\n"
            "assert not any(name == 'rtb.tester' or name.startswith('rtb.tester.') "
            "or name == 'rtb.reporting' or name.startswith('rtb.reporting.') "
            "for name in sys.modules), sorted(name for name in sys.modules "
            "if name.startswith('rtb.'))\n"
        )
        result = subprocess.run(
            [sys.executable, "-c", probe],
            cwd=str(_REPO_RTB_SRC.parent),
            capture_output=True,
            text=True,
            timeout=60,
        )
        assert result.returncode == 0, result.stderr


class TestPortfolioModuleCoveredByStructuralScan:
    """Change `phase-8d-skfolio-portfolio`: mirrors
    `TestAuditModuleCoveredByStructuralScan`/`TestApiModuleCoveredByStructuralScan`
    for the new `rtb/portfolio/` package tree (spec `portfolio-selection`,
    requirement "No trade surface" -- `rtb.portfolio` never defines,
    imports, or exposes an order/position-mutation method, and introduces
    no `Capability`/`MODE_CAPABILITIES` change)."""

    def test_portfolio_package_files_are_included_in_the_scanned_set(self) -> None:
        portfolio_dir = _REPO_RTB_SRC / "portfolio"
        scanned_files = _scan_target_py_files(_REPO_RTB_SRC)
        portfolio_files = {p for p in scanned_files if portfolio_dir in p.parents}

        assert portfolio_files, (
            f"expected the structural scan over {_REPO_RTB_SRC} to include files under "
            f"{portfolio_dir}, but found none -- the scan target list no longer covers "
            "rtb.portfolio"
        )
        expected = {
            portfolio_dir / name
            for name in ("__init__.py", "models.py", "returns.py", "selector.py")
        }
        assert expected <= portfolio_files

    def test_rtb_portfolio_defines_no_forbidden_symbol(self) -> None:
        portfolio_dir = _REPO_RTB_SRC / "portfolio"
        offending: list[str] = []
        for py_file in portfolio_dir.rglob("*.py"):
            text = py_file.read_text(encoding="utf-8")
            for pattern in _FORBIDDEN_MT5_PATTERNS:
                if pattern.search(text):
                    offending.append(f"{py_file}: matches {pattern.pattern!r}")
        assert not offending, "\n".join(offending)

    def test_rtb_portfolio_introduces_no_capability_enum_or_mode_capabilities_change(
        self,
    ) -> None:
        """Imports `rtb.portfolio` first, then re-checks
        `Capability`/`MODE_CAPABILITIES` against the SAME baseline every
        other test in this file pins -- no diff introduced."""
        import rtb.portfolio  # noqa: F401

        for member in Capability:
            assert not _FORBIDDEN_NAME_PATTERN.search(member.name), member.name
            assert not _FORBIDDEN_NAME_PATTERN.search(member.value), member.value
        for mode, capabilities in MODE_CAPABILITIES.items():
            for capability in capabilities:
                assert not _FORBIDDEN_NAME_PATTERN.search(capability.value), (mode, capability)

    def test_rtb_portfolio_never_imports_engine_or_gate_mutation_modules(self) -> None:
        """`rtb.portfolio` MUST call `rtb.analytics`/`rtb.storage` only as
        read-only dependencies (spec `portfolio-selection`, requirement
        "Non-invasive dependency on analytics and storage") -- never
        `rtb.campaign` (the gates/state machine), `rtb.robustness`,
        `rtb.walkforward`, `rtb.sensitivity`, `rtb.tester` (the engine/
        gate-mutation surfaces), nor `rtb.permissions`/`rtb.mcp`/
        `rtb.mt5client`."""
        portfolio_dir = _REPO_RTB_SRC / "portfolio"
        forbidden_imports = re.compile(
            r"^\s*(from|import)\s+rtb\."
            r"(campaign|robustness|walkforward|sensitivity|tester|permissions|mcp|mt5client)\b",
            re.MULTILINE,
        )
        offending: list[str] = []
        for py_file in portfolio_dir.rglob("*.py"):
            text = py_file.read_text(encoding="utf-8")
            if forbidden_imports.search(text):
                offending.append(str(py_file))
        assert not offending, "\n".join(offending)

    def test_no_order_placement_symbol_anywhere_under_rtb_portfolio(self) -> None:
        """Targeted assertion (task 7.1) that the existing whole-tree
        forbidden-symbol source scan
        (`TestNoTradeCapabilityExists.test_no_trade_mutation_call_anywhere_under_rtb_source`)
        genuinely covers `rtb/portfolio` -- not a duplicate scan, a proof
        that this package's own files are among the ones already scanned
        and clean."""
        portfolio_dir = _REPO_RTB_SRC / "portfolio"
        scanned_files = _scan_target_py_files(_REPO_RTB_SRC)
        portfolio_files = {p for p in scanned_files if portfolio_dir in p.parents}
        assert portfolio_files

        for py_file in portfolio_files:
            text = py_file.read_text(encoding="utf-8")
            for pattern in _FORBIDDEN_MT5_PATTERNS:
                assert not pattern.search(text), f"{py_file}: matches {pattern.pattern!r}"


class TestOrchestratorModuleCoveredByStructuralScan:
    """Change `phase-9a-orchestrator-driver`: mirrors
    `TestAuditModuleCoveredByStructuralScan`/`TestApiModuleCoveredByStructuralScan`/
    `TestPortfolioModuleCoveredByStructuralScan` for the new
    `rtb/orchestrator/` package tree (spec `research-orchestrator-driver`,
    requirement "Safety Invariant -- Guarded Entry Points Only"):
    `rtb.orchestrator` never defines a forbidden trade/order-mutation
    symbol, never imports `subprocess`, introduces no `Capability`/
    `MODE_CAPABILITIES` change, and reaches the tester ONLY through the
    existing guarded entry points."""

    def test_orchestrator_package_files_are_included_in_the_scanned_set(self) -> None:
        orchestrator_dir = _REPO_RTB_SRC / "orchestrator"
        scanned_files = _scan_target_py_files(_REPO_RTB_SRC)
        orchestrator_files = {p for p in scanned_files if orchestrator_dir in p.parents}

        assert orchestrator_files, (
            f"expected the structural scan over {_REPO_RTB_SRC} to include files under "
            f"{orchestrator_dir}, but found none -- the scan target list no longer covers "
            "rtb.orchestrator"
        )
        expected = {
            orchestrator_dir / name
            for name in ("__init__.py", "errors.py", "models.py", "driver.py")
        }
        assert expected <= orchestrator_files

    def test_rtb_orchestrator_defines_no_forbidden_symbol(self) -> None:
        orchestrator_dir = _REPO_RTB_SRC / "orchestrator"
        offending: list[str] = []
        for py_file in orchestrator_dir.rglob("*.py"):
            text = py_file.read_text(encoding="utf-8")
            for pattern in _FORBIDDEN_MT5_PATTERNS:
                if pattern.search(text):
                    offending.append(f"{py_file}: matches {pattern.pattern!r}")
        assert not offending, "\n".join(offending)

    def test_rtb_orchestrator_introduces_no_capability_enum_or_mode_capabilities_change(
        self,
    ) -> None:
        """Imports `rtb.orchestrator` first, then re-checks
        `Capability`/`MODE_CAPABILITIES` against the SAME baseline every
        other test in this file pins -- no diff introduced."""
        import rtb.orchestrator  # noqa: F401

        for member in Capability:
            assert not _FORBIDDEN_NAME_PATTERN.search(member.name), member.name
            assert not _FORBIDDEN_NAME_PATTERN.search(member.value), member.value
        for mode, capabilities in MODE_CAPABILITIES.items():
            for capability in capabilities:
                assert not _FORBIDDEN_NAME_PATTERN.search(capability.value), (mode, capability)

    def test_rtb_orchestrator_never_imports_subprocess(self) -> None:
        """`rtb.orchestrator` never imports `subprocess` -- the ONLY
        module in the entire codebase permitted to do so is
        `rtb.tester.process` (spec `research-orchestrator-driver`,
        requirement "Safety Invariant -- Guarded Entry Points Only")."""
        orchestrator_dir = _REPO_RTB_SRC / "orchestrator"
        forbidden_imports = re.compile(r"^\s*(from|import)\s+subprocess\b", re.MULTILINE)
        offending: list[str] = []
        for py_file in orchestrator_dir.rglob("*.py"):
            text = py_file.read_text(encoding="utf-8")
            if forbidden_imports.search(text):
                offending.append(str(py_file))
        assert not offending, "\n".join(offending)

    def test_rtb_orchestrator_reaches_tester_only_via_guarded_entry_points(self) -> None:
        """`rtb.orchestrator` spawns backtests ONLY via
        `rtb.tester.backtest.run_backtest`, `rtb.walkforward.runner.
        run_walk_forward`, and `rtb.sensitivity.runner.run_sensitivity`
        (each of which, in turn, only ever spawns a process through
        `rtb.tester.process.launch()`) -- it never imports
        `rtb.tester.process` directly, which would be an alternate,
        unguarded spawn path."""
        orchestrator_dir = _REPO_RTB_SRC / "orchestrator"
        forbidden_imports = re.compile(r"^\s*(from|import)\s+rtb\.tester\.process\b", re.MULTILINE)
        offending: list[str] = []
        for py_file in orchestrator_dir.rglob("*.py"):
            text = py_file.read_text(encoding="utf-8")
            if forbidden_imports.search(text):
                offending.append(str(py_file))
        assert not offending, "\n".join(offending)


class TestOptimizationModuleCoveredByStructuralScan:
    """Change `phase-9b-candidate-optimization`: mirrors
    `TestOrchestratorModuleCoveredByStructuralScan` for the new
    `rtb/optimization/` package tree (spec `in-sample-optimization`,
    requirement "No Trade Surface, Guarded Entry Points Only"):
    `rtb.optimization` never defines a forbidden trade/order-mutation
    symbol, never imports `subprocess`, introduces no `Capability`/
    `MODE_CAPABILITIES` change, and reaches the tester ONLY through the
    injected `run_backtest_fn` guarded entry point."""

    def test_optimization_package_files_are_included_in_the_scanned_set(self) -> None:
        optimization_dir = _REPO_RTB_SRC / "optimization"
        scanned_files = _scan_target_py_files(_REPO_RTB_SRC)
        optimization_files = {p for p in scanned_files if optimization_dir in p.parents}

        assert optimization_files, (
            f"expected the structural scan over {_REPO_RTB_SRC} to include files under "
            f"{optimization_dir}, but found none -- the scan target list no longer "
            "covers rtb.optimization"
        )
        expected = {
            optimization_dir / name
            for name in (
                "__init__.py",
                "errors.py",
                "config.py",
                "models.py",
                "grid.py",
                "objective.py",
                "runner.py",
            )
        }
        assert expected <= optimization_files

    def test_rtb_optimization_defines_no_forbidden_symbol(self) -> None:
        optimization_dir = _REPO_RTB_SRC / "optimization"
        offending: list[str] = []
        for py_file in optimization_dir.rglob("*.py"):
            text = py_file.read_text(encoding="utf-8")
            for pattern in _FORBIDDEN_MT5_PATTERNS:
                if pattern.search(text):
                    offending.append(f"{py_file}: matches {pattern.pattern!r}")
        assert not offending, "\n".join(offending)

    def test_rtb_optimization_introduces_no_capability_enum_or_mode_capabilities_change(
        self,
    ) -> None:
        """Imports `rtb.optimization` first, then re-checks
        `Capability`/`MODE_CAPABILITIES` against the SAME baseline every
        other test in this file pins -- no diff introduced."""
        import rtb.optimization  # noqa: F401

        for member in Capability:
            assert not _FORBIDDEN_NAME_PATTERN.search(member.name), member.name
            assert not _FORBIDDEN_NAME_PATTERN.search(member.value), member.value
        for mode, capabilities in MODE_CAPABILITIES.items():
            for capability in capabilities:
                assert not _FORBIDDEN_NAME_PATTERN.search(capability.value), (mode, capability)

    def test_rtb_optimization_never_imports_subprocess(self) -> None:
        """`rtb.optimization` never imports `subprocess` -- the ONLY
        module in the entire codebase permitted to do so is
        `rtb.tester.process`."""
        optimization_dir = _REPO_RTB_SRC / "optimization"
        forbidden_imports = re.compile(r"^\s*(from|import)\s+subprocess\b", re.MULTILINE)
        offending: list[str] = []
        for py_file in optimization_dir.rglob("*.py"):
            text = py_file.read_text(encoding="utf-8")
            if forbidden_imports.search(text):
                offending.append(str(py_file))
        assert not offending, "\n".join(offending)

    def test_rtb_optimization_reaches_tester_only_via_guarded_entry_points(self) -> None:
        """`rtb.optimization` spawns backtests ONLY via
        `rtb.tester.backtest.run_backtest` (through the injectable
        `run_backtest_fn` seam) -- it never imports `rtb.tester.process`
        directly, which would be an alternate, unguarded spawn path."""
        optimization_dir = _REPO_RTB_SRC / "optimization"
        forbidden_imports = re.compile(r"^\s*(from|import)\s+rtb\.tester\.process\b", re.MULTILINE)
        offending: list[str] = []
        for py_file in optimization_dir.rglob("*.py"):
            text = py_file.read_text(encoding="utf-8")
            if forbidden_imports.search(text):
                offending.append(str(py_file))
        assert not offending, "\n".join(offending)


class TestParametrizedProofAcrossAllFourTerminals:
    """Spec scenario: Parametrized proof across all registered terminals —
    a pytest suite introspects each constructed tool registry and
    asserts zero trade/order-mutation tool objects exist for every
    terminal, failing the build if one is found."""

    def test_zero_trade_capabilities_for_any_registered_terminal(self) -> None:
        registry = load_registry(_REPO_CONFIG_TERMINALS)
        assert len(registry) == 4

        for cfg in registry:
            toolset = build_toolset(cfg)
            assert toolset.capabilities.issubset(set(Capability))
            for capability in toolset.capabilities:
                assert not _FORBIDDEN_NAME_PATTERN.search(capability.value), (cfg.id, capability)


class TestUnmappedModeFailsClosed:
    """MANDATORY fail-closed RED test (task 4.7): an unknown/missing mode
    raises `ConfigError` immediately. `build_toolset` NEVER returns a
    default capability set — read-only or otherwise — for a mode it
    does not recognize."""

    def test_unmapped_mode_raises_config_error(self) -> None:
        fake_cfg = SimpleNamespace(id="rogue_terminal", mode="live_unmapped_mode")

        with pytest.raises(ConfigError, match="rogue_terminal"):
            build_toolset(fake_cfg)

    def test_unmapped_mode_never_yields_any_capabilities(self) -> None:
        fake_cfg = SimpleNamespace(id="rogue_terminal", mode="live_unmapped_mode")

        try:
            build_toolset(fake_cfg)
        except ConfigError:
            pass
        else:
            pytest.fail(
                "build_toolset must raise ConfigError for an unmapped mode, never return a toolset"
            )

    def test_mode_capabilities_mapping_itself_fails_closed_on_unknown_key(self) -> None:
        """`MODE_CAPABILITIES` must be indexed directly (`mapping[key]`)
        everywhere, never via `.get(key, default)`. A raw unmapped key
        must raise `KeyError`, proving no default is baked into the
        mapping's own access contract."""
        with pytest.raises(KeyError):
            _ = MODE_CAPABILITIES["live_unmapped_mode"]  # type: ignore[index]


class TestScanVacuousPassGuard:
    """PR4.5 safety hardening (FINDING 2, risk-review finding: source-
    scan soundness). The structural scan gate (`TestNoTradeCapabilityExists`)
    must fail loudly, not vacuously pass, if its target directory moves,
    is renamed, or ends up empty — proven here in isolation against
    synthetic missing/empty directories, not just against the real
    (currently-valid) `backend/src/rtb` tree."""

    def test_missing_directory_fails_the_guard(self, tmp_path: Path) -> None:
        missing = tmp_path / "does_not_exist"

        with pytest.raises(AssertionError):
            _scan_target_py_files(missing)

    def test_empty_directory_fails_the_guard(self, tmp_path: Path) -> None:
        empty_dir = tmp_path / "empty"
        empty_dir.mkdir()

        with pytest.raises(AssertionError):
            _scan_target_py_files(empty_dir)

    def test_real_rtb_source_directory_passes_the_guard(self) -> None:
        scanned = _scan_target_py_files(_REPO_RTB_SRC)
        assert len(scanned) > 0


class TestModeCapabilitiesIsImmutable:
    """PR4.5 safety hardening (FINDING 3, defense in depth):
    `MODE_CAPABILITIES` is a `MappingProxyType`, not a plain `dict` — no
    code can mutate it in place."""

    def test_item_assignment_raises_type_error(self) -> None:
        with pytest.raises(TypeError):
            MODE_CAPABILITIES[Mode.AUDIT_READONLY] = frozenset()  # type: ignore[index]


class TestToolSetConstructionValidatesAgainstMode:
    """PR4.5 safety hardening (FINDING 3, defense in depth): direct
    `ToolSet(...)` construction with a `capabilities` set that does not
    equal `MODE_CAPABILITIES[mode]` exactly must raise
    `CapabilityIntegrityError`, not silently accept caller-supplied
    capabilities. `build_toolset` is documented as the single factory
    entry point; this makes a future caller bypassing it (e.g. a PR5
    MCP-wiring mistake) fail loudly instead of silently granting the
    wrong capabilities."""

    def test_narrowed_capabilities_raise(self) -> None:
        narrowed = frozenset({Capability.READ_ACCOUNT})  # missing 2 of the 3 audit_readonly reads

        with pytest.raises(CapabilityIntegrityError):
            ToolSet(terminal_id="rogue_terminal", mode=Mode.AUDIT_READONLY, capabilities=narrowed)

    def test_widened_capabilities_also_raise(self) -> None:
        """A future caller trying to WIDEN audit_readonly's capabilities
        (e.g. sneaking in COMPILE, which only `research` grants) must
        also be rejected, not just a narrowed set."""
        widened = MODE_CAPABILITIES[Mode.AUDIT_READONLY] | {Capability.COMPILE}

        with pytest.raises(CapabilityIntegrityError):
            ToolSet(terminal_id="rogue_terminal", mode=Mode.AUDIT_READONLY, capabilities=widened)

    def test_mode_matched_capabilities_construct_successfully(self) -> None:
        """Sanity: constructing directly WITH the exact mode-matched
        capability set (what `build_toolset` itself does) still
        succeeds — this gate validates mismatches, not direct
        construction as such."""
        toolset = ToolSet(
            terminal_id="research_01",
            mode=Mode.RESEARCH,
            capabilities=MODE_CAPABILITIES[Mode.RESEARCH],
        )
        assert toolset.capabilities == MODE_CAPABILITIES[Mode.RESEARCH]


class TestToolSetCoercesCapabilitiesToFrozenset:
    """D3: `ToolSet` must coerce `capabilities` to a `frozenset` before
    the equality check and before storing. A mutable `set` equal to the
    expected set would otherwise pass the content-equality check and stay
    mutable on `.capabilities`, defeating the "no capability can be added
    after construction" guarantee."""

    def test_mutable_set_is_stored_as_immutable_frozenset(self) -> None:
        mutable_caps = set(MODE_CAPABILITIES[Mode.AUDIT_READONLY])  # a plain, mutable set
        assert isinstance(mutable_caps, set) and not isinstance(mutable_caps, frozenset)

        toolset = ToolSet(
            terminal_id="darwinex_demo",
            mode=Mode.AUDIT_READONLY,
            capabilities=mutable_caps,  # type: ignore[arg-type]
        )

        assert isinstance(toolset.capabilities, frozenset)
        with pytest.raises(AttributeError):
            toolset.capabilities.add(Capability.COMPILE)  # type: ignore[attr-defined]
        # mutating the caller's original set must NOT affect the toolset
        mutable_caps.add(Capability.COMPILE)
        assert toolset.capabilities == MODE_CAPABILITIES[Mode.AUDIT_READONLY]


class TestForbiddenGetattrPatternsCoverEvasions:
    """R2-3: the getattr tripwire must catch a DOTTED receiver
    (`getattr(connection.api, 'order_send')`) and the `Buy`/`Sell`
    literals, not only a bare-identifier receiver with order/positions
    literals. Asserted against the pattern list directly so the coverage
    is explicit even though no source file contains these forms."""

    @pytest.mark.parametrize(
        "snippet",
        [
            "getattr(connection.api, 'order_send')(request)",
            'getattr(connection.api, "order_send")',
            "getattr(api, 'Buy')(symbol)",
            'getattr(self.api, "Sell")',
            "getattr(conn.api, 'order_check')",
            "getattr(mt5.api, 'positions_modify')",
            "getattr(api, 'order_calc_margin')",
        ],
    )
    def test_dotted_receiver_and_buy_sell_are_flagged(self, snippet: str) -> None:
        assert any(pattern.search(snippet) for pattern in _FORBIDDEN_GETATTR_PATTERNS), snippet

    def test_legit_dynamic_getattr_is_not_flagged(self) -> None:
        # The real `getattr(self.__wrapped, name)` in connection.py — a
        # NAME variable, not a quoted trade literal — must NOT match.
        legit = "return getattr(self.__wrapped, name)"
        assert not any(pattern.search(legit) for pattern in _FORBIDDEN_GETATTR_PATTERNS)


class TestAstBasedGetattrScanCatchesExoticEvasions:
    """R2-4 hardening (`jd-fix-round-5`, FIX-2): proves the AST-based
    scan (`_iter_forbidden_ast_findings`) catches exactly the three
    evasions the regex-based `_FORBIDDEN_GETATTR_PATTERNS` layer cannot
    -- a subscripted receiver, a call-expression receiver, and a
    string-concatenation target -- while still NOT flagging the
    legitimate `getattr(self.__wrapped, name)` dynamic-dispatch pattern,
    because `name` there is a `Name` node, not a foldable constant
    string. NOT a claim the codebase is currently unsafe: the runtime
    `ReadOnlyMT5Proxy` allowlist already enforces this unconditionally
    regardless of source shape -- this is a hardening of the SECONDARY
    static scan only."""

    @pytest.mark.parametrize(
        "snippet",
        [
            "getattr(apis[0], 'order_send')",
            "getattr(factory(), 'order_send')",
            "getattr(api, 'order_' + 'send')",
            "getattr(api, 'order_' + 'calc_margin')",
            "getattr(registry.get('t'), 'positions_modify')",
        ],
    )
    def test_regex_layer_misses_but_ast_layer_catches(self, snippet: str) -> None:
        regex_catches = any(pattern.search(snippet) for pattern in _FORBIDDEN_GETATTR_PATTERNS)
        assert not regex_catches, (
            f"{snippet!r} was expected to be a REGEX-LAYER MISS (that is the whole "
            "point of this evasion) -- if this now fails, the regex patterns "
            "widened and this test's premise needs updating"
        )
        assert _iter_forbidden_ast_findings(snippet), snippet

    def test_ast_layer_does_not_flag_legit_dynamic_getattr(self) -> None:
        legit = "return getattr(self.__wrapped, name)"
        assert _iter_forbidden_ast_findings(legit) == []

    def test_ast_layer_does_not_flag_non_string_field_name_getattr(self) -> None:
        # campaign/errors.py's real shape: getattr(a, field.name) —
        # field.name is an ATTRIBUTE access, not a constant string.
        legit = "getattr(a, field.name)"
        assert _iter_forbidden_ast_findings(legit) == []

    @pytest.mark.parametrize(
        "snippet",
        [
            "__import__('MetaTrader5')",
            "importlib.import_module('MetaTrader5')",
        ],
    )
    def test_ast_layer_catches_dynamic_mt5_import(self, snippet: str) -> None:
        assert _iter_forbidden_ast_findings(snippet), snippet

    @pytest.mark.parametrize(
        "snippet",
        [
            "__import__(name='MetaTrader5')",
            "importlib.import_module(name='MetaTrader5')",
        ],
    )
    def test_ast_layer_catches_dynamic_mt5_import_via_keyword_argument(self, snippet: str) -> None:
        """`jd-fix-round-6`, R2-3: the original dynamic-import check only
        inspected `node.args`, missing the `name=`-keyword-argument
        form of either call entirely."""
        assert _iter_forbidden_ast_findings(snippet), snippet

    def test_ast_layer_catches_placeholder_free_fstring_getattr_target(self) -> None:
        """`jd-fix-round-6`, R2-3: `f"order_send"` (zero placeholders)
        parses as `ast.JoinedStr`, which the original
        `_fold_constant_string()` always returned `None` for -- silently
        missing this trivial evasion."""
        snippet = 'getattr(api, f"order_send")'
        assert _iter_forbidden_ast_findings(snippet), snippet

    def test_ast_layer_does_not_flag_fstring_with_a_real_placeholder(self) -> None:
        """An f-string with a genuinely dynamic placeholder (a `Name`,
        not a constant) must still fold to `None` -- this is the
        legitimate dynamic-dispatch shape, not a forbidden literal."""
        snippet = 'getattr(api, f"{some_variable}")'
        assert _iter_forbidden_ast_findings(snippet) == []


class TestAuthorStrategyCapabilityGrantedResearchOnly:
    """Change `rtb-flow-generation-front`, Slice 4b-i, task 1.3-1.5:
    `Capability.AUTHOR_STRATEGY` is granted to `research` only;
    `audit_readonly` stays exactly the three reads (unchanged); the
    whole-tree structural source scan already covers `rtb.flow.authoring`
    and `rtb.mcp.authoring` (via `rglob`, no new exclusion needed)."""

    def test_author_strategy_in_research_capabilities(self) -> None:
        assert Capability.AUTHOR_STRATEGY in MODE_CAPABILITIES[Mode.RESEARCH]

    def test_author_strategy_not_in_audit_readonly_capabilities(self) -> None:
        assert Capability.AUTHOR_STRATEGY not in MODE_CAPABILITIES[Mode.AUDIT_READONLY]

    def test_audit_readonly_still_equals_exactly_the_three_reads(self) -> None:
        assert MODE_CAPABILITIES[Mode.AUDIT_READONLY] == {
            Capability.READ_ACCOUNT,
            Capability.READ_HISTORY,
            Capability.READ_MARKET,
        }

    def test_research_toolset_has_author_strategy(self) -> None:
        toolset = build_toolset(_terminal_config(Mode.RESEARCH, "research_01"))
        assert toolset.has(Capability.AUTHOR_STRATEGY) is True

    def test_audit_readonly_toolset_does_not_have_author_strategy(self) -> None:
        toolset = build_toolset(_terminal_config(Mode.AUDIT_READONLY, "darwinex_demo"))
        assert toolset.has(Capability.AUTHOR_STRATEGY) is False

    def test_toolset_integrity_check_still_passes_both_modes(self) -> None:
        research_toolset = ToolSet(
            terminal_id="research_01",
            mode=Mode.RESEARCH,
            capabilities=MODE_CAPABILITIES[Mode.RESEARCH],
        )
        assert research_toolset.has(Capability.AUTHOR_STRATEGY)

        audit_toolset = ToolSet(
            terminal_id="darwinex_demo",
            mode=Mode.AUDIT_READONLY,
            capabilities=MODE_CAPABILITIES[Mode.AUDIT_READONLY],
        )
        assert not audit_toolset.has(Capability.AUTHOR_STRATEGY)


class TestFlowAuthoringModuleCoveredByStructuralScan:
    """Change `rtb-flow-generation-front`, Slice 4b-i, task 1.5: mirrors
    `TestApiModuleCoveredByStructuralScan`/`TestPortfolioModuleCoveredByStructuralScan`
    for the new `rtb.flow.authoring` + `rtb.mcp.authoring` modules --
    proves the whole-tree scan's existing `rglob("*.py")` target list
    already includes them (no exclusion list to update) and that both
    define no forbidden trade/order-mutation symbol."""

    def test_flow_authoring_and_mcp_authoring_are_included_in_the_scanned_set(self) -> None:
        scanned_files = _scan_target_py_files(_REPO_RTB_SRC)
        scanned_set = set(scanned_files)

        assert (_REPO_RTB_SRC / "flow" / "authoring.py") in scanned_set
        assert (_REPO_RTB_SRC / "mcp" / "authoring.py") in scanned_set

    def test_flow_authoring_and_mcp_authoring_define_no_forbidden_symbol(self) -> None:
        offending: list[str] = []
        for relative in ("flow/authoring.py", "mcp/authoring.py"):
            py_file = _REPO_RTB_SRC / relative
            if not py_file.is_file():
                continue
            text = py_file.read_text(encoding="utf-8")
            for pattern in _FORBIDDEN_MT5_PATTERNS:
                if pattern.search(text):
                    offending.append(f"{py_file}: matches {pattern.pattern!r}")
        assert not offending, "\n".join(offending)

    def test_author_strategy_capability_name_and_value_are_not_forbidden(self) -> None:
        assert not _FORBIDDEN_NAME_PATTERN.search(Capability.AUTHOR_STRATEGY.name)
        assert not _FORBIDDEN_NAME_PATTERN.search(Capability.AUTHOR_STRATEGY.value)


class TestForbiddenNamePatternCoversTradeSpellings:
    """D1: the capability-name deny regex must catch the reversed
    `(open|close|modify)_position` word order and a bare `execute`, on
    top of the original `order|trade|position_*|buy|sell` forms — while
    still NOT matching any legitimate capability value name."""

    @pytest.mark.parametrize(
        "forbidden_name",
        [
            "CLOSE_POSITION",
            "OPEN_POSITION",
            "MODIFY_POSITION",
            "EXECUTE_ORDER",
            "ORDER_SEND",
            "position_close",
            "place_trade",
            "position",
            "delete_position",
            "place_position",
            "hedge",
            "close_all",
            "BUY",
            "sell_market",
        ],
    )
    def test_pattern_matches_forbidden_names(self, forbidden_name: str) -> None:
        assert _FORBIDDEN_NAME_PATTERN.search(forbidden_name), forbidden_name

    def test_pattern_does_not_match_legit_capability_values(self) -> None:
        for capability in Capability:
            assert not _FORBIDDEN_NAME_PATTERN.search(capability.value), capability
            assert not _FORBIDDEN_NAME_PATTERN.search(capability.name), capability


class TestVerificationAndMintCapabilitiesGrantedResearchOnly:
    """Change `rtb-flow-generation-front`, Slice 4b-ii, tasks 1.3-1.5 +
    10.3-10.5: `Capability.VERIFY_STRATEGY`/`Capability.MINT_CANDIDATE`
    are granted to `research` only; `audit_readonly` stays exactly the
    three reads (unchanged); the whole-tree structural source scan
    already covers `rtb.flow.verification` and `rtb.mcp.verification`
    (via `rglob`, no new file exclusion needed)."""

    def test_verify_strategy_in_research_capabilities(self) -> None:
        assert Capability.VERIFY_STRATEGY in MODE_CAPABILITIES[Mode.RESEARCH]

    def test_verify_strategy_not_in_audit_readonly_capabilities(self) -> None:
        assert Capability.VERIFY_STRATEGY not in MODE_CAPABILITIES[Mode.AUDIT_READONLY]

    def test_mint_candidate_in_research_capabilities(self) -> None:
        assert Capability.MINT_CANDIDATE in MODE_CAPABILITIES[Mode.RESEARCH]

    def test_mint_candidate_not_in_audit_readonly_capabilities(self) -> None:
        assert Capability.MINT_CANDIDATE not in MODE_CAPABILITIES[Mode.AUDIT_READONLY]

    def test_audit_readonly_still_equals_exactly_the_three_reads(self) -> None:
        assert MODE_CAPABILITIES[Mode.AUDIT_READONLY] == {
            Capability.READ_ACCOUNT,
            Capability.READ_HISTORY,
            Capability.READ_MARKET,
        }

    def test_research_toolset_has_both_verify_and_mint(self) -> None:
        toolset = build_toolset(_terminal_config(Mode.RESEARCH, "research_01"))
        assert toolset.has(Capability.VERIFY_STRATEGY) is True
        assert toolset.has(Capability.MINT_CANDIDATE) is True

    def test_audit_readonly_toolset_does_not_have_verify_or_mint(self) -> None:
        toolset = build_toolset(_terminal_config(Mode.AUDIT_READONLY, "darwinex_demo"))
        assert toolset.has(Capability.VERIFY_STRATEGY) is False
        assert toolset.has(Capability.MINT_CANDIDATE) is False

    def test_toolset_integrity_check_still_passes_both_modes(self) -> None:
        research_toolset = ToolSet(
            terminal_id="research_01",
            mode=Mode.RESEARCH,
            capabilities=MODE_CAPABILITIES[Mode.RESEARCH],
        )
        assert research_toolset.has(Capability.VERIFY_STRATEGY)
        assert research_toolset.has(Capability.MINT_CANDIDATE)

        audit_toolset = ToolSet(
            terminal_id="darwinex_demo",
            mode=Mode.AUDIT_READONLY,
            capabilities=MODE_CAPABILITIES[Mode.AUDIT_READONLY],
        )
        assert not audit_toolset.has(Capability.VERIFY_STRATEGY)
        assert not audit_toolset.has(Capability.MINT_CANDIDATE)

    def test_verify_strategy_and_mint_candidate_names_are_not_forbidden(self) -> None:
        assert not _FORBIDDEN_NAME_PATTERN.search(Capability.VERIFY_STRATEGY.name)
        assert not _FORBIDDEN_NAME_PATTERN.search(Capability.VERIFY_STRATEGY.value)
        assert not _FORBIDDEN_NAME_PATTERN.search(Capability.MINT_CANDIDATE.name)
        assert not _FORBIDDEN_NAME_PATTERN.search(Capability.MINT_CANDIDATE.value)


class TestFlowVerificationModuleCoveredByStructuralScan:
    """Change `rtb-flow-generation-front`, Slice 4b-ii, task 1.5: mirrors
    `TestFlowAuthoringModuleCoveredByStructuralScan` for the new
    `rtb.flow.verification` + `rtb.mcp.verification` modules -- proves
    the whole-tree scan's existing `rglob("*.py")` target list already
    includes them (no exclusion list to update) and that both define no
    forbidden trade/order-mutation symbol."""

    def test_flow_verification_and_mcp_verification_are_included_in_the_scanned_set(
        self,
    ) -> None:
        scanned_files = _scan_target_py_files(_REPO_RTB_SRC)
        scanned_set = set(scanned_files)

        assert (_REPO_RTB_SRC / "flow" / "verification.py") in scanned_set
        assert (_REPO_RTB_SRC / "mcp" / "verification.py") in scanned_set

    def test_flow_verification_and_mcp_verification_define_no_forbidden_symbol(self) -> None:
        offending: list[str] = []
        for relative in ("flow/verification.py", "mcp/verification.py"):
            py_file = _REPO_RTB_SRC / relative
            if not py_file.is_file():
                continue
            text = py_file.read_text(encoding="utf-8")
            for pattern in _FORBIDDEN_MT5_PATTERNS:
                if pattern.search(text):
                    offending.append(f"{py_file}: matches {pattern.pattern!r}")
        assert not offending, "\n".join(offending)



def test_api_imported_divergence_repository_verifies_signed_snapshot_without_tester(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The API projection path must not dynamically execute tester receipt validation."""
    import builtins
    import dataclasses
    import hashlib
    import json
    import sqlite3

    from rtb.api.routes.campaigns import DivergenceDecisionRepository as ApiRepository
    from rtb.storage.divergence_decisions import DivergenceIncident
    from rtb.storage.evidence import (
        HmacEvidenceAuthority,
        ProfessionalAttemptRecord,
        _professional_attempt_pass_basis,
    )

    identity_json = "{}"
    attempt_id = hashlib.sha256(json.dumps(
        {"candidate_id": 7, "identity": {}, "ordinal": 1, "stage": "winner-revalidation"},
        sort_keys=True, separators=(",", ":"),
    ).encode()).hexdigest()
    receipt_json = '{"recorded_at_utc":"2026-08-27T00:00:00Z"}'
    receipt_sha256 = hashlib.sha256(receipt_json.encode()).hexdigest()
    unsigned = ProfessionalAttemptRecord(
        attempt_id, 7, "winner-revalidation", 1, 1, 1, "COMMITTED", identity_json,
        None, receipt_json, receipt_sha256, "PASS", "2026-08-27T00:00:00Z",
        "2026-08-27T00:00:01Z", "a" * 64, "2026-08-27T00:00:00Z",
    )
    authority = HmacEvidenceAuthority(bytes.fromhex("ab" * 32))
    outcome = {
        "status": "completed",
        "market_divergence": {
            "source_evidence": {"source": "a"},
            "divergence": {"kind": "FIELD_VALUE"},
            "exposure": [{"no_exposure": False}],
        },
    }
    outcome["_pass_authority"] = authority.sign(
        _professional_attempt_pass_basis(unsigned, outcome, "2026-08-27T00:00:00Z")
    )
    attempt = dataclasses.replace(
        unsigned, outcome_json=json.dumps(outcome, sort_keys=True, separators=(",", ":"))
    )
    conn = sqlite3.connect(":memory:")
    conn.execute("""CREATE TABLE professional_stage_attempts (
        attempt_id TEXT, candidate_id INTEGER, stage TEXT, ordinal INTEGER,
        shortlist_position INTEGER, retry_ordinal INTEGER, state TEXT, identity_json TEXT,
        outcome_json TEXT, receipt_json TEXT, receipt_sha256 TEXT, verdict TEXT,
        dispatched_at_utc TEXT, committed_at_utc TEXT, execution_claim_token TEXT,
        execution_claimed_at_utc TEXT)""")
    fields = tuple(field.name for field in dataclasses.fields(ProfessionalAttemptRecord))
    conn.execute(
        "INSERT INTO professional_stage_attempts VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        tuple(getattr(attempt, field) for field in fields if field != "evidence_valid"),
    )
    material = {
        "source_evidence": {"source": "a"},
        "divergence": {"kind": "FIELD_VALUE"},
        "exposure": [{"no_exposure": False}],
    }
    payload = {
        "attempt_id": attempt_id, "candidate_id": 7, "divergence": material["divergence"],
        "exposure": material["exposure"], "source_evidence": material["source_evidence"],
        "stage": "winner-revalidation", "ordinal": 1,
    }
    incident = DivergenceIncident(
        1, 7, attempt_id, "winner-revalidation", 1,
        json.dumps(material["source_evidence"], sort_keys=True, separators=(",", ":")),
        receipt_sha256,
        json.dumps(material["divergence"], sort_keys=True, separators=(",", ":")),
        json.dumps(material["exposure"], sort_keys=True, separators=(",", ":")),
        False, "pending", hashlib.sha256(
            json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
        ).hexdigest(), "2026-08-27T00:00:00Z",
    )
    original_import = builtins.__import__

    def deny_tester(name: str, *args: object, **kwargs: object):
        if name.startswith("rtb.tester"):
            raise AssertionError("API divergence projection imported tester code")
        return original_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", deny_tester)
    monkeypatch.setenv("RTB_PROFESSIONAL_EVIDENCE_KEY", "ab" * 32)
    with pytest.raises(ValueError, match="cannot be safely projected"):
        ApiRepository(conn)._require_projectable(incident)
    conn.execute("UPDATE professional_stage_attempts SET outcome_json=?", ("{}",))
    with pytest.raises(ValueError, match="cannot be safely projected"):
        ApiRepository(conn)._require_projectable(incident)



def test_storage_snapshot_authenticator_has_only_stdlib_and_storage_call_graph() -> None:
    source = (_REPO_RTB_SRC / "storage" / "evidence.py").read_text(encoding="utf-8")
    start = source.index("def professional_attempt_snapshot_is_authenticated(")
    end = source.index("\ndef _is_storage_canonical_utc", start)
    helper_source = source[start:end]
    assert "rtb.tester" not in helper_source
    assert "rtb.audit" not in helper_source
    assert "__import__" not in helper_source
    assert "import_module" not in helper_source
