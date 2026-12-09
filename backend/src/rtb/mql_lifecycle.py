"""Shared lexical lifecycle signature contract for generated MQL source."""

from __future__ import annotations

import re

LIFECYCLE_PATTERNS = (
    re.compile(r"\bint\s+OnInit\s*\(\s*\)"),
    re.compile(r"\bvoid\s+OnTick\s*\(\s*\)"),
    re.compile(r"\bvoid\s+OnDeinit\s*\(\s*const\s+int\s+\w+\s*\)"),
)


def has_complete_lifecycle(source: str, *, code_view: str | None = None) -> bool:
    """Apply freeze's raw counts and, when supplied, require code definitions."""
    if not all(len(pattern.findall(source)) == 1 for pattern in LIFECYCLE_PATTERNS):
        return False
    if code_view is None:
        return True
    for pattern in LIFECYCLE_PATTERNS:
        matches = list(pattern.finditer(code_view))
        if len(matches) != 1 or not code_view[matches[0].end():].lstrip().startswith("{"):
            return False
    return True
