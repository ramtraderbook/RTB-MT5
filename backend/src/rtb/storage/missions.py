"""Durable storage for admission-only unattended missions."""
# ruff: noqa: E501
from __future__ import annotations

import json
import sqlite3
from datetime import UTC, datetime
from uuid import uuid4

from rtb.storage.db import transaction
from rtb.storage.schema import mission_write_authority


class MissionRepository:
    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def _record(self, row):
        from rtb.mission import MissionRecord, MissionState

        transition = self._conn.execute(
            "SELECT to_state,readiness,measured_outcome,effect_id FROM unattended_mission_transitions "
            "WHERE mission_id=? ORDER BY ordinal DESC LIMIT 1", (row[0],)
        ).fetchone()
        state, readiness, outcome = (
            (transition[0], transition[1], transition[2]) if transition else (row[2], row[3], row[4])
        )
        pending = self._conn.execute(
            "SELECT effect_id FROM unattended_mission_effects WHERE mission_id=? "
            "AND state='DISPATCHED' ORDER BY rowid DESC LIMIT 1", (row[0],)
        ).fetchone()
        return MissionRecord(
            row[0], MissionState(state), row[1], readiness, outcome,
            pending[0] if pending else None, row[5], row[6],
        )

    def _get(self, where: str, value: str):
        row = self._conn.execute(
            "SELECT mission_id,digest,state,readiness,measured_outcome,authorization_json,expires_at_utc "
            f"FROM unattended_missions WHERE {where}=?", (value,)
        ).fetchone()
        return None if row is None else self._record(row)

    def authorize(self, digest: str, authorization_json: str, expires_at_utc: str):
        with mission_write_authority(self._conn), transaction(self._conn):
            existing = self.get_by_digest(digest)
            if existing is None:
                mission_id = f"mission-{uuid4().hex}"
                self._conn.execute(
                    "INSERT INTO unattended_missions("
                    "mission_id,digest,state,readiness,authorization_json,expires_at_utc"
                    ") VALUES(?,?,?,?,?,?)",
                    (mission_id, digest, "AUTHORIZED", "ready_to_author", authorization_json, expires_at_utc),
                )
                return self.get(mission_id)
            if existing.authorization_json != authorization_json:
                raise ValueError("operation digest was already authorized with different authority")
            return existing

    def get_by_digest(self, digest: str):
        return self._get("digest", digest)

    def get(self, mission_id: str):
        result = self._get("mission_id", mission_id)
        if result is None:
            raise KeyError(mission_id)
        return result

    def _is_exhausted_recovery_replay(
        self, current, state, readiness: str, measured_outcome: str | None,
        effect_id: str | None, expected_pending_action: str | None,
    ) -> bool:
        """Recognize only the committed transition made after recovery budget exhaustion."""
        if (
            state.value != "NEEDS_DECISION"
            or current.state.value != "NEEDS_DECISION"
            or measured_outcome is not None
            or effect_id is None
            or expected_pending_action is None
        ):
            return False
        latest = self._conn.execute(
            "SELECT from_state,to_state,readiness,measured_outcome,effect_id "
            "FROM unattended_mission_transitions WHERE mission_id=? "
            "ORDER BY ordinal DESC LIMIT 1",
            (current.mission_id,),
        ).fetchone()
        if latest != ("ACTIVE", state.value, readiness, measured_outcome, effect_id):
            return False
        pending = self._conn.execute(
            "SELECT kind FROM unattended_mission_effects WHERE mission_id=? AND effect_id=?",
            (current.mission_id, expected_pending_action),
        ).fetchone()
        if pending != ("recovery",):
            return False
        if self._conn.execute(
            "SELECT 1 FROM unattended_mission_effects WHERE mission_id=? AND effect_id=?",
            (current.mission_id, effect_id),
        ).fetchone() is not None:
            return False
        try:
            retry_budget = int(json.loads(current.authorization_json)["retry_budget"])
        except (KeyError, TypeError, ValueError, json.JSONDecodeError):
            return False
        consumed = int(self._conn.execute(
            "SELECT count(*) FROM unattended_mission_effects WHERE mission_id=? AND kind='recovery'",
            (current.mission_id,),
        ).fetchone()[0])
        return consumed >= retry_budget

    def transition(
        self, mission_id: str, state, readiness: str, measured_outcome: str | None,
        effect_id: str | None, *, expected_state: str, expected_readiness: str,
        expected_pending_action: str | None,
    ):
        with mission_write_authority(self._conn), transaction(self._conn):
            current = self.get(mission_id)
            if (current.state.value, current.readiness, current.pending_action) != (
                expected_state, expected_readiness, expected_pending_action
            ):
                if (current.state.value, current.readiness, current.measured_outcome, current.pending_action) == (
                    state.value, readiness, measured_outcome, effect_id
                ) or self._is_exhausted_recovery_replay(
                    current, state, readiness, measured_outcome, effect_id, expected_pending_action
                ):
                    return current
                raise ValueError("stale mission transition conflict")
            ordinal = int(self._conn.execute(
                "SELECT count(*) FROM unattended_mission_transitions WHERE mission_id=?", (mission_id,)
            ).fetchone()[0]) + 1
            self._conn.execute(
                "INSERT INTO unattended_mission_transitions("
                "mission_id,ordinal,from_state,to_state,readiness,measured_outcome,effect_id,recorded_at_utc"
                ") VALUES(?,?,?,?,?,?,?,?)",
                (mission_id, ordinal, current.state.value, state.value, readiness, measured_outcome,
                 effect_id, datetime.now(UTC).isoformat()),
            )
        return self.get(mission_id)

    def dispatch_effect(self, mission_id: str, kind: str, effect_id: str, intent_sha256: str) -> str:
        with mission_write_authority(self._conn), transaction(self._conn):
            row = self._conn.execute(
                "SELECT kind,intent_sha256,state FROM unattended_mission_effects WHERE effect_id=?", (effect_id,)
            ).fetchone()
            if row is not None:
                if row[0] != kind or row[1] != intent_sha256:
                    raise ValueError("effect identity is already bound to different intent")
                if row[2] == "UNCERTAIN":
                    raise ValueError("effect is uncertain; reconciliation decision is required")
                return str(row[2])
            if kind.upper() == "FINAL_OOS" and self._conn.execute(
                "SELECT 1 FROM unattended_mission_effects WHERE mission_id=? AND lower(kind)='final_oos'", (mission_id,)
            ).fetchone() is not None:
                raise ValueError("final OOS was already consumed")
            self._conn.execute(
                "INSERT INTO unattended_mission_effects(mission_id,effect_id,kind,intent_sha256,state) "
                "VALUES(?,?,?,?, 'DISPATCHED')", (mission_id, effect_id, kind, intent_sha256),
            )
        return "DISPATCHED"

    def consume_recovery(self, mission_id: str, effect_id: str, intent_sha256: str, retry_budget: int) -> bool:
        with mission_write_authority(self._conn), transaction(self._conn):
            existing = self._conn.execute(
                "SELECT kind,intent_sha256 FROM unattended_mission_effects WHERE effect_id=?", (effect_id,)
            ).fetchone()
            if existing is not None:
                if existing != ("recovery", intent_sha256):
                    raise ValueError("recovery identity is already bound to different intent")
                return True
            consumed = int(self._conn.execute(
                "SELECT count(*) FROM unattended_mission_effects WHERE mission_id=? AND kind='recovery'", (mission_id,)
            ).fetchone()[0])
            if consumed >= retry_budget:
                return False
            self._conn.execute(
                "INSERT INTO unattended_mission_effects(mission_id,effect_id,kind,intent_sha256,state) "
                "VALUES(?,?,?,?, 'DISPATCHED')", (mission_id, effect_id, "recovery", intent_sha256),
            )
        return True

    def mark_effect_uncertain(self, mission_id: str, effect_id: str) -> None:
        with mission_write_authority(self._conn), transaction(self._conn):
            cursor = self._conn.execute(
                "UPDATE unattended_mission_effects SET state='UNCERTAIN' "
                "WHERE mission_id=? AND effect_id=? AND state IN ('PENDING','DISPATCHED')", (mission_id, effect_id),
            )
            if cursor.rowcount != 1:
                raise ValueError("effect is not dispatchable for uncertainty recording")

    def acknowledge_effect(self, mission_id: str, effect_id: str, result_sha256: str, *, result_kind: str = "accepted") -> None:
        with mission_write_authority(self._conn), transaction(self._conn):
            row = self._conn.execute(
                "SELECT state,result_sha256,result_kind FROM unattended_mission_effects WHERE mission_id=? AND effect_id=?",
                (mission_id, effect_id),
            ).fetchone()
            if row is not None and row[0] == "ACKNOWLEDGED":
                if row[1] == result_sha256 and row[2] == result_kind:
                    return
                raise ValueError("effect acknowledgement is already bound to different evidence")
            cursor = self._conn.execute(
                "UPDATE unattended_mission_effects SET state='ACKNOWLEDGED',result_sha256=?,result_kind=? "
                "WHERE mission_id=? AND effect_id=? AND state='DISPATCHED'",
                (result_sha256, result_kind, mission_id, effect_id),
            )
            if cursor.rowcount != 1:
                raise ValueError("effect acknowledgement is not valid for its durable state")

    def open_effect(self, mission_id: str):
        return self._conn.execute(
            "SELECT effect_id,kind,intent_sha256,state FROM unattended_mission_effects "
            "WHERE mission_id=? AND state IN ('DISPATCHED','UNCERTAIN') ORDER BY rowid LIMIT 1", (mission_id,)
        ).fetchone()

    def action_attempts(self, mission_id: str, action: str) -> int:
        return int(self._conn.execute(
            "SELECT count(*) FROM unattended_mission_effects WHERE mission_id=? AND kind=?", (mission_id, action)
        ).fetchone()[0])

    def require_acknowledged_effect(self, mission_id: str, effect_id: str | None, action: str) -> None:
        if not effect_id:
            raise ValueError("action requires acknowledged bound evidence")
        row = self._conn.execute(
            "SELECT kind,state,result_kind FROM unattended_mission_effects WHERE mission_id=? AND effect_id=?",
            (mission_id, effect_id),
        ).fetchone()
        if row != (action, "ACKNOWLEDGED", "accepted"):
            raise ValueError("action requires acknowledged bound evidence")

    def consume_oos(self, mission_id: str, effect_id: str | None):
        self.require_acknowledged_effect(mission_id, effect_id, "FINAL_OOS")
        return self.get(mission_id)
