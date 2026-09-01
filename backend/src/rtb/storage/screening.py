"""Immutable operator screening decisions for the opt-in pre-Model4 checkpoint."""
from __future__ import annotations

import sqlite3
from dataclasses import dataclass

from rtb.storage.db import transaction

__all__ = ["ScreeningDecision", "ScreeningRepository"]


@dataclass(frozen=True, slots=True)
class ScreeningDecision:
    candidate_id: int
    campaign_id: int
    decision: str
    actor: str
    recorded_at_utc: str


class ScreeningRepository:
    """Append-only, candidate-scoped decisions; repeated identical requests are no-ops."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def get(self, candidate_id: int) -> ScreeningDecision | None:
        row = self._conn.execute(
            "SELECT candidate_id,campaign_id,decision,actor,recorded_at_utc "
            "FROM screening_decisions WHERE candidate_id=?", (candidate_id,)
        ).fetchone()
        return None if row is None else ScreeningDecision(*row)

    def record(
        self,
        *,
        candidate_id: int,
        campaign_id: int,
        decision: str,
        actor: str,
        recorded_at_utc: str,
    ) -> ScreeningDecision:
        if decision not in {"continue", "reject"} or not actor.strip():
            raise ValueError("screening decision or actor is invalid")
        proposed = ScreeningDecision(candidate_id, campaign_id, decision, actor, recorded_at_utc)
        with transaction(self._conn):
            # Re-read after acquiring SQLite's write lock: an identical concurrent
            # request must replay the immutable row, not race its UNIQUE constraint.
            existing = self.get(candidate_id)
            if existing is not None:
                if (existing.campaign_id, existing.decision, existing.actor) != (
                    proposed.campaign_id, proposed.decision, proposed.actor
                ):
                    raise ValueError("screening decision is immutable")
                return existing
            opt_in = self._conn.execute(
                "SELECT screening_opt_in FROM campaigns WHERE id=?", (campaign_id,)
            ).fetchone()
            if opt_in is None or not bool(opt_in[0]):
                raise ValueError("campaign did not opt into screening")
            owned = self._conn.execute(
                "SELECT 1 FROM candidates WHERE id=? AND campaign_id=?", (candidate_id, campaign_id)
            ).fetchone()
            if owned is None:
                raise ValueError("candidate does not belong to campaign")
            self._conn.execute(
                "INSERT INTO screening_decisions "
                "(candidate_id,campaign_id,decision,actor,recorded_at_utc) VALUES (?,?,?,?,?)",
                (candidate_id, campaign_id, decision, actor, recorded_at_utc),
            )
        return proposed
