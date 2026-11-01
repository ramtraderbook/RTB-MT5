"""Read-only in-sample evidence for the pre-OOS sample advisory.

One extraction shared by the driver, the API and the pipeline closure, so every
surface shows the same advisory. It prefers the SELECTED Model1 configuration
(the sensitivity baseline, stage 'sensitivity:0'), which is what the final OOS
runs; before sensitivity exists it falls back to the initial in-sample run and
says so in the caveat. Per-trade NET results use the exact pairing
basis the professional OOS gate uses (`rtb.analytics.pairing.pair_deals`,
profit + commission + swap per paired slice). SELECT-only; incomplete pairing or
missing evidence yields None (unavailable), never zero. No `rtb.tester` or
`rtb.reporting` import, so `rtb.api` may use it.
"""

from __future__ import annotations

import dataclasses
import math
import sqlite3
from datetime import date, timedelta

from rtb.analytics.pairing import pair_deals
from rtb.oos_sample_advisory import OOSSampleAdvisory, advise_oos_sample
from rtb.storage.repositories import DealRepository

__all__ = ["in_sample_net_results", "oos_sample_advisory_for_candidate"]


def _calendar_date(text: str | None) -> date | None:
    if not isinstance(text, str) or len(text) < 10:
        return None
    try:
        return date.fromisoformat(text[:10])
    except ValueError:
        return None


SELECTED_STAGE = "sensitivity:0"
INITIAL_STAGE = "in-sample"
INITIAL_CAVEAT = (
    "Estimate from the initial (pre-optimization) in-sample run; the selected parameters "
    "may trade differently, and in-sample edges are usually optimistic. Advisory only; "
    "it never changes a verdict."
)


def _evidence_stage(conn: sqlite3.Connection, candidate_row_id: int) -> tuple[str, int] | None:
    for stage in (SELECTED_STAGE, INITIAL_STAGE):
        row = conn.execute(
            "SELECT backtest_id FROM candidate_backtests WHERE candidate_id=? AND stage=?",
            (candidate_row_id, stage),
        ).fetchone()
        if row is not None:
            return stage, int(row[0])
    return None


def in_sample_net_results(
    conn: sqlite3.Connection, candidate_row_id: int
) -> tuple[float, ...] | None:
    """Per-trade NET results of the selected (else initial) in-sample run, or None."""
    found = _evidence_stage(conn, candidate_row_id)
    if found is None:
        return None
    row = (found[1],)
    try:
        pairing = pair_deals(DealRepository(conn).list_for_backtest(int(row[0])))
    except (ArithmeticError, TypeError, ValueError, LookupError):
        return None
    except Exception:  # analytics raises its own typed errors; any is "unavailable"
        return None
    if not pairing.pairing_ok or not pairing.trades:
        return None
    nets = tuple(float(t.profit + t.commission + t.swap) for t in pairing.trades)
    return nets if all(math.isfinite(net) for net in nets) else None


def oos_sample_advisory_for_candidate(
    conn: sqlite3.Connection, candidate_row_id: int
) -> OOSSampleAdvisory | None:
    """The advisory for a candidate from persisted rows only, or None without IS evidence.

    The in-sample window is the campaign's training period with its upper bound
    clamped to min(train end, OOS start - 1 day), the convention the driver uses.
    """
    nets = in_sample_net_results(conn, candidate_row_id)
    if nets is None:
        return None
    selected = _evidence_stage(conn, candidate_row_id)[0] == SELECTED_STAGE
    campaign = conn.execute(
        "SELECT c.train_start_utc, c.train_end_utc, c.oos_start_utc, c.oos_end_utc "
        "FROM candidates k JOIN campaigns c ON c.id = k.campaign_id WHERE k.id = ?",
        (candidate_row_id,),
    ).fetchone()
    if campaign is None:
        return None
    train_start, train_end, oos_start, oos_end = (_calendar_date(value) for value in campaign)
    in_sample_end = train_end
    if train_end is not None and oos_start is not None:
        in_sample_end = min(train_end, oos_start - timedelta(days=1))
    advisory = advise_oos_sample(
        nets,
        in_sample_start=train_start,
        in_sample_end=in_sample_end,
        oos_start=oos_start,
        oos_end=oos_end,
    )
    return advisory if selected else dataclasses.replace(advisory, caveat=INITIAL_CAVEAT)
