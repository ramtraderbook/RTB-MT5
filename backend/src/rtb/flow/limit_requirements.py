"""Source evidence for the declared tester LIMIT capability, not dispatch authority.

This lexical preflight records exact UTF-8 source bytes and the complete typed
design. It does not prove call placement, a compiled binary, or a completed
LIMIT lifecycle. The independent static source refusal remains in force.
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
