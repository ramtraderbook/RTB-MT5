"""Source evidence for the declared tester LIMIT capability, not dispatch authority.

This lexical preflight records exact UTF-8 source bytes and the complete typed
design. It does not prove call placement, a compiled binary, or a completed
LIMIT lifecycle. The separate lifecycle binder checks the authored handler
layout, but remains preflight only. Ordinary static source refusal is unchanged.
"""
from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass

from rtb.dependency_timeframes import mql_code_views
from rtb.flow.models import CapabilityTier, StrategyDesign

TESTER_LIMIT_CAPABILITY = "tester_limit_4_observed_bars"
_ROLES = frozenset({
    "Trade_PlaceOwnLimit", "Trade_ServiceOwnLimits", "Trade_FinalizeOwnLimits",
})
_PROGRAM_INPUT = "InpRTBRequireLimitCompletion"
_IDENTIFIERS = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")


def _design_digest(design: StrategyDesign) -> str:
    payload = json.dumps(
        design.model_dump(mode="json"), sort_keys=True, separators=(",", ":"),
        ensure_ascii=False, allow_nan=False,
    ).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


@dataclass(frozen=True, slots=True)
class LimitSourceEvidence:
    """Untrusted preflight evidence; never a built receipt or execution grant."""

    design_sha256: str
    source_sha256: str

    def matches(self, design: StrategyDesign, source: bytes) -> bool:
        try:
            return bind_limit_requirement(design, source) == self
        except (TypeError, ValueError):
            return False


def bind_limit_requirement(
    design: StrategyDesign, source: bytes | None,
) -> LimitSourceEvidence | None:
    """Bind a declared requirement to source and design, or refuse inconsistent input.

    Identifiers are lexical evidence only. In particular, their presence does not
    establish direct calls, handler ordering, static validity or safe execution.
    """
    if not isinstance(design, StrategyDesign):
        raise TypeError("design must be a StrategyDesign")
    declarations = [cap for cap in design.required_capabilities
                    if cap.name == TESTER_LIMIT_CAPABILITY]
    if len(declarations) > 1:
        raise ValueError("duplicate tester LIMIT requirement")
    if declarations and declarations[0].tier is not CapabilityTier.AUDITED:
        raise ValueError("tester LIMIT requirement must use the audited capability tier")
    if source is None:
        if declarations:
            raise ValueError("tester LIMIT requirement needs source bytes")
        return None
    if not isinstance(source, bytes):
        raise TypeError("source must be UTF-8 bytes")
    try:
        text = source.decode("utf-8", errors="strict")
    except UnicodeDecodeError as exc:
        raise ValueError("source must be UTF-8") from exc
    # Match static-check semantics without normalizing the bound source bytes.
    code, _, state = mql_code_views(text.replace("\r\n", "\n").replace("\r", "\n"))
    if state in {"string", "char", "block_comment"}:
        raise ValueError("unterminated source literal or comment")
    identifiers = set(_IDENTIFIERS.findall(code))
    if _PROGRAM_INPUT in identifiers:
        raise ValueError("program-owned LIMIT input cannot appear in authored source")
    roles = identifiers & _ROLES
    if not declarations:
        if roles:
            raise ValueError("LIMIT lifecycle requires explicit capability")
        return None
    if any(name.startswith(("InpAttestation", "RTBAttestation", "RTBUserOn"))
           for name in identifiers):
        raise ValueError("tester LIMIT compile requires authored source, not baked source")
    if roles != _ROLES:
        raise ValueError("tester LIMIT requirement needs all lifecycle identifiers")
    return LimitSourceEvidence(_design_digest(design), hashlib.sha256(source).hexdigest())


def bind_baked_limit_source(
    design: StrategyDesign, authored_source: bytes, baked_source: bytes, *,
    generation_input_sha256: str,
) -> LimitSourceEvidence:
    """Reproduce the observer build, without granting build or execution authority.

    Authored identity hashes raw bytes. As with universal-newline file reads,
    CRLF and bare CR become LF before instrumentation; baked UTF-8 bytes must
    match the resulting output exactly, without further newline normalization.
    """
    from rtb.flow.generation import _observer_input_kinds
    from rtb.flow.staticcheck import _run_limit_verification_static_checks
    from rtb.tester.attestation import instrument_mql_lifecycle, parse_mql_dependency_plan

    evidence = bind_limit_lifecycle(design, authored_source)
    report = _run_limit_verification_static_checks(authored_source, design)
    if not report.passed:
        raise ValueError("LIMIT authored source fails private static checks")
    if not isinstance(baked_source, bytes):
        raise TypeError("baked source must be UTF-8 bytes")
    source = authored_source.decode("utf-8").replace("\r\n", "\n").replace("\r", "\n")
    probes, _ = parse_mql_dependency_plan(source, run_timeframe=design.market.timeframe)
    expected = instrument_mql_lifecycle(
        source, generation_input_sha256=generation_input_sha256,
        inputs=_observer_input_kinds(design, static_passed=True), dependencies=probes,
        run_timeframe=design.market.timeframe,
    ).encode("utf-8")
    if baked_source != expected:
        raise ValueError("LIMIT baked source differs from canonical instrumentation")
    return evidence


_LIMIT_DIRECTIVE = re.compile(
    r'[ \t]*#[ \t]*(?:property[ \t]+strict'
    r'|include[ \t]+"\.\./Include/RTB/[A-Za-z_][A-Za-z_0-9]*\.mqh")[ \t]*'
)
_BRACES = re.compile(r"[{}]")


def _at_file_scope(code: str, index: int) -> bool:
    return code.count("{", 0, index) == code.count("}", 0, index)


def _handler_body(code: str, kind: str, name: str) -> str:
    matches = list(re.finditer(rf"\b{kind}\s+{name}\s*\(\s*\)\s*\{{", code))
    if len(matches) != 1 or not _at_file_scope(code, matches[0].start()):
        raise ValueError(f"LIMIT requires one file-scope {name} handler")
    start = matches[0].end()
    depth = 1
    for brace in _BRACES.finditer(code, start):
        depth += 1 if brace[0] == "{" else -1
        if not depth:
            return code[start:brace.start()]
    raise ValueError(f"LIMIT handler {name} has no closing brace")


def bind_limit_lifecycle(design: StrategyDesign, source: bytes) -> LimitSourceEvidence:
    """Bind the closed authored LIMIT layout, without admitting any execution.

    This deliberately accepts direct call sites only. The separate ordinary
    static rules (including audited includes) and the compiler must still hold.
    """
    evidence = bind_limit_requirement(design, source)
    if evidence is None:
        raise ValueError("LIMIT lifecycle needs an explicit audited declaration")
    text = source.decode("utf-8").replace("\r\n", "\n").replace("\r", "\n")
    code, comment_free, _ = mql_code_views(text)
    if re.search(r"\\[ \t]*\n", code) or any(
        "#" in line and _LIMIT_DIRECTIVE.fullmatch(directive) is None
        for line, directive in zip(code.split("\n"), comment_free.split("\n"), strict=True)
    ):
        raise ValueError("LIMIT lifecycle refuses source preprocessing other than audited includes")
    identifiers = _IDENTIFIERS.findall(code)
    if any(identifiers.count(role) != 1 for role in _ROLES):
        raise ValueError("LIMIT lifecycle requires exactly one direct use of every role")
    if any(identifiers.count(handler) != 1 for handler in ("OnInit", "OnTick", "OnTester")):
        raise ValueError("LIMIT lifecycle handlers may only be invoked by the tester")
    context = re.search(r"\bSStrategyContext\s+([A-Za-z_][A-Za-z_0-9]*)\s*;", code)
    if (
        identifiers.count("SStrategyContext") != 1 or context is None
        or not _at_file_scope(code, context.start())
    ):
        raise ValueError("LIMIT lifecycle requires a single file-scope context")
    ctx = re.escape(context[1])
    on_init = _handler_body(code, "int", "OnInit").lstrip()
    if not re.match(r"if\s*\(\s*!\s*MQLInfoInteger\s*\(\s*MQL_TESTER\s*\)\s*\)"
                    r"\s*return\s+INIT_FAILED\s*;", on_init):
        raise ValueError("LIMIT tester-only refusal must be the first OnInit statement")
    on_tick = _handler_body(code, "void", "OnTick").lstrip()
    if not re.match(rf"if\s*\(\s*!\s*Trade_ServiceOwnLimits\s*\(\s*{ctx}\s*\)\s*\)"
                    r"\s*return\s*;", on_tick):
        raise ValueError("LIMIT checked service must be the first OnTick statement")
    # side, entry, stop, target, volume, intent and cash ceiling follow context.
    args = r"(?:\s*,\s*[A-Za-z_][A-Za-z_0-9]*){7}"
    if not re.search(rf"\bif\s*\(\s*!\s*Trade_PlaceOwnLimit\s*\(\s*{ctx}{args}\s*\)\s*\)"
                     r"\s*return\s*;", on_tick):
        raise ValueError("LIMIT placement requires a direct checked OnTick call")
    on_tester = _handler_body(code, "double", "OnTester").strip()
    if not re.fullmatch(rf"return\s+Trade_FinalizeOwnLimits\s*\(\s*{ctx}\s*\)"
                        r"\s*\?\s*1\.0\s*:\s*0\.0\s*;", on_tester):
        raise ValueError("LIMIT must finalize the same context directly from OnTester")
    return evidence
