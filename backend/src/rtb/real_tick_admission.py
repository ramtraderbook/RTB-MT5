"""One authenticated real-tick coverage admission predicate."""

from __future__ import annotations

import sqlite3
from collections.abc import Iterable


class RealTickAdmissionError(ValueError):
    """Sanitized coverage-availability refusal."""


def require_real_tick_admission(
    conn: sqlite3.Connection,
    campaign_id: int,
    *,
    terminal_id: str,
    symbol: str,
    period: str,
    windows: Iterable[tuple[str, str]],
) -> None:
    """Require an explicit policy and current, scope-bound complete v3 evidence."""
    from rtb.storage.campaigns import (
        CampaignRobustnessConfigRepository,
        ExecutionProfileRepository,
    )
    from rtb.tester.errors import TesterError
    from rtb.tester.professional_profile import require_professional_profile
    from rtb.tester.tickdata import require_real_tick_coverage

    pin = CampaignRobustnessConfigRepository(conn).get(campaign_id)
    if pin is None or pin.real_tick_admission_policy != "real-ticks-only":
        raise RealTickAdmissionError(
            "real-tick coverage unavailable: campaign policy is legacy or unspecified"
        )
    profiles = ExecutionProfileRepository(conn)
    bound = profiles.project_for_campaign(campaign_id)
    stored = next(
        (item for item in profiles.list_stored() if item.record.id == bound.profile_id), None
    )
    if stored is None or stored.readiness != "READY":
        raise RealTickAdmissionError(
            "real-tick coverage unavailable: bound profile authority is absent or stale"
        )
    try:
        manifest = require_professional_profile(
            profiles.runtime_projection(stored.record.id).runtime_profile,
            terminal_id=terminal_id,
            symbol=symbol,
            period=period,
            windows=windows,
        )
        coverage = require_real_tick_coverage(manifest)
    except (TypeError, ValueError, TesterError) as exc:
        raise RealTickAdmissionError(
            "real-tick coverage unavailable: bound v3 authority does not match campaign scope"
        ) from exc
    if any(
        item.covered_minutes != item.tradable_minutes or item.missing_ranges
        for item in coverage.windows
    ):
        raise RealTickAdmissionError(
            "real-tick coverage unavailable: bound v3 authority is incomplete"
        )


__all__ = ["RealTickAdmissionError", "require_real_tick_admission"]
