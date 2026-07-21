"""Canonical-UTC window-bound parsing, shared by `rtb.audit.runner` and
`rtb.api.models` (change `phase-8a-api-hardening`). Behavior-preserving
extraction: `rtb.audit.runner`'s private parser/error/format constant
moved here verbatim, under public names, so `rtb.api.models` can consume
the SAME implementation directly instead of reaching into
`rtb.audit.runner`'s private surface (spec `web-api`, requirement
"Window-Parsing Refactor Is Behavior-Preserving"). `rtb.audit.runner`
still imports these under its own private aliases so its existing
internal call sites need zero edits."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

__all__ = ["CANONICAL_UTC_FORMAT", "InvalidWindowBoundError", "parse_canonical_utc"]

# The SAME canonical storage format `rtb.audit.adapter._to_iso_utc()`
# always renders (`YYYY-MM-DDTHH:MM:SSZ`) -- window bounds are
# normalized to this exact shape (bugfix, `jd-fix-round-1`, FIX-3)
# before either the membership filter or `compute_audit_hash()` ever
# see them, so two differently-formatted-but-identical instants (e.g.
# `...Z` vs `...+00:00` vs a space-separated variant) always filter
# and hash identically.
CANONICAL_UTC_FORMAT = "%Y-%m-%dT%H:%M:%SZ"


class InvalidWindowBoundError(ValueError):
    """Raised by `parse_canonical_utc()` when a caller-supplied window
    bound is not a valid, exactly-representable UTC instant -- fail
    closed, never a silently mis-filtered window or an uncaught
    exception. This error has TWO distinct consumers (bugfix,
    `jd-fix-round-1` FIX-C: this docstring previously named only the
    first): `rtb.audit.runner.run_audit()` catches it and persists a
    `BLOCKED` `AuditResult` row; `rtb.api.models.AuditRunRequest`'s
    field validator catches it and re-raises as a Pydantic `ValueError`,
    which FastAPI turns into an HTTP 422 response with NO row ever
    persisted. Neither consumer is privileged over the other -- both are
    equally valid, equally fail-closed uses of the same parse failure."""


def parse_canonical_utc(text: str) -> datetime:
    """Parse `text` as a UTC instant, fail-closed (bugfix,
    `jd-fix-round-1`, FIX-3) on anything that is not exactly
    representable in `CANONICAL_UTC_FORMAT` -- a naive (tz-less)
    value, a non-UTC offset, or sub-second precision that format would
    silently truncate. `datetime.fromisoformat()` itself accepts far
    more variants (any offset, a space separator, sub-second
    precision) than this project's canonical storage format can
    represent, which is exactly why raw lexicographic string
    comparison against it (the pre-fix behavior) could silently
    mis-filter window-boundary deals and break hash idempotency."""
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError as exc:
        raise InvalidWindowBoundError(f"{text!r} is not a valid ISO-8601 UTC instant") from exc
    if parsed.tzinfo is None:
        raise InvalidWindowBoundError(
            f"{text!r} has no UTC offset/timezone -- refusing to guess"
        )
    if parsed.utcoffset() != timedelta(0):
        raise InvalidWindowBoundError(f"{text!r} is not a UTC instant (non-zero UTC offset)")
    if parsed.microsecond != 0:
        raise InvalidWindowBoundError(
            f"{text!r} carries sub-second precision that cannot be represented canonically"
        )
    return parsed.astimezone(UTC)
