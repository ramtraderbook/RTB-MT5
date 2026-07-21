"""`rtb.api`-specific exception types.

Kept in their own module (rather than defined inline in `app.py` or
`routes/audits.py`) so both can import the same type without a circular
import between the app factory and its route modules."""

from __future__ import annotations

__all__ = ["TerminalModeRejectedError"]


class TerminalModeRejectedError(Exception):
    """Raised by the audit-execution route (PR2) when the named
    terminal's registry mode is not `audit_readonly` -- refused BEFORE
    any MT5 connection attempt (spec `web-api`, requirement
    "Audit-Execution Endpoint Validates Terminal Mode Before
    Connecting"). An unknown terminal id is a plain `KeyError` from
    `TerminalRegistry.get()` instead (-> 404), per design's "Audit
    Execution Flow" table."""
