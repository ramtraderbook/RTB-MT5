"""`rtb.api`-specific exception types.

Kept in their own module (rather than defined inline in `app.py` or
`routes/audits.py`) so both can import the same type without a circular
import between the app factory and its route modules."""

from __future__ import annotations

from fastapi import HTTPException

__all__ = ["TerminalModeRejectedError", "not_found_from_key_error"]


def not_found_from_key_error(exc: KeyError) -> HTTPException:
    """Build the 404 `HTTPException` for a legitimately-unknown id
    (bugfix, `jd-fix-round-1` FIX-3): `app.py` no longer maps EVERY
    builtin `KeyError` to 404 globally -- that blanket handler also
    misdirected a genuine internal `KeyError` raised deep inside a
    handler (e.g. `run_audit()` reading a malformed manifest) into a
    misleading 404 instead of a real 500. Call sites translate ONLY the
    specific, intentional "unknown id" lookups (`TerminalRegistry.get()`,
    `CampaignRepository.get()`, `CandidateRepository.get()`) via their
    own local `except KeyError as exc: raise not_found_from_key_error(exc)
    from exc` -- every OTHER `KeyError` now propagates uncaught and
    surfaces as a real 500."""
    return HTTPException(status_code=404, detail=str(exc))


class TerminalModeRejectedError(Exception):
    """Raised by the audit-execution route (PR2) when the named
    terminal's registry mode is not `audit_readonly` -- refused BEFORE
    any MT5 connection attempt (spec `web-api`, requirement
    "Audit-Execution Endpoint Validates Terminal Mode Before
    Connecting"). An unknown terminal id is a plain `KeyError` from
    `TerminalRegistry.get()` instead (-> 404), per design's "Audit
    Execution Flow" table."""
