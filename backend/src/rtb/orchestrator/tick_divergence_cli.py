"""Preflight primitives for the unfinished tick-divergence CLI.

The caller must authenticate inventory completeness before invoking this module.
This module does not yet expose an operator command or authorize terminal access.
"""

from collections.abc import Iterable
from datetime import datetime, timedelta


def require_disjoint_oos_inventory(
    start: datetime, end: datetime, inventory: Iterable[tuple[datetime, datetime]],
) -> None:
    """Reject invalid or overlapping half-open windows in a supplied inventory."""
    def valid(value: object) -> bool:
        return (isinstance(value, datetime) and value.tzinfo is not None
                and value.utcoffset() == timedelta(0))

    if not valid(start) or not valid(end) or start >= end:
        raise ValueError("diagnostic window is invalid")
    seen = False
    try:
        for left, right in inventory:
            seen = True
            if not valid(left) or not valid(right) or left >= right:
                raise ValueError("OOS inventory is malformed")
            if start < right and left < end:
                raise ValueError("diagnostic window overlaps OOS")
    except (TypeError, OverflowError) as exc:
        raise ValueError("OOS inventory is malformed") from exc
    if not seen:
        raise ValueError("OOS inventory is missing")
