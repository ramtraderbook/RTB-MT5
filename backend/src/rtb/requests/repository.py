"""Durable request, checkpoint, and idempotent action persistence."""

from __future__ import annotations

import json
import sqlite3
from dataclasses import replace
from uuid import uuid4

from rtb.requests.models import (
    ResearchExecutionMode,
    ResearchRequestAction,
    ResearchRequestRecord,
    ResearchRequestStage,
)
from rtb.storage.db import transaction


class ResearchRequestRepository:
    def __init__(self, conn: sqlite3.Connection) -> None:
        self.conn = conn

    def get(self, request_id: str) -> ResearchRequestRecord:
        row = self.conn.execute(
            "SELECT id, request_id, campaign_id, original_instruction, instruction_sha256, "
            "normalized_request_json, design_json, assumptions_json, ambiguities_json, "
            "provider_metadata_json, execution_mode, stage, design_id, created_at_utc, "
            "updated_at_utc FROM research_requests WHERE request_id=?",
            (request_id,),
        ).fetchone()
        if row is None:
            raise KeyError(request_id)
        return ResearchRequestRecord(
            id=int(row[0]),
            request_id=str(row[1]),
            campaign_id=int(row[2]),
            original_instruction=str(row[3]),
            instruction_sha256=str(row[4]),
            normalized_request_json=str(row[5]),
            design_json=str(row[6]) if row[6] is not None else None,
            assumptions=tuple(json.loads(row[7])),
            ambiguities=tuple(json.loads(row[8])),
            provider_metadata=dict(json.loads(row[9])),
            mode=ResearchExecutionMode(str(row[10])),
            stage=ResearchRequestStage(str(row[11])),
            design_id=str(row[12]) if row[12] is not None else None,
            created_at_utc=str(row[13]),
            updated_at_utc=str(row[14]),
        )

    def get_for_campaign(self, campaign_id: int, request_id: str) -> ResearchRequestRecord:
        """Return one request only when it belongs to the supplied campaign."""
        row = self.conn.execute(
            "SELECT request_id FROM research_requests WHERE campaign_id=? AND request_id=?",
            (campaign_id, request_id),
        ).fetchone()
        if row is None:
            raise KeyError(request_id)
        return self.get(str(row[0]))

    def list_for_campaign(self, campaign_id: int) -> tuple[ResearchRequestRecord, ...]:
        rows = self.conn.execute(
            "SELECT request_id FROM research_requests WHERE campaign_id=? ORDER BY id",
            (campaign_id,),
        ).fetchall()
        return tuple(self.get(str(row[0])) for row in rows)

    def find_action(self, idempotency_key: str) -> ResearchRequestAction | None:
        row = self.conn.execute(
            "SELECT a.job_id, a.idempotency_key, a.action, r.request_id, a.campaign_id, "
            "a.intent_sha256, a.outcome_stage, a.created_at_utc "
            "FROM research_request_actions a JOIN research_requests r ON r.id=a.request_id "
            "WHERE a.idempotency_key=?",
            (idempotency_key,),
        ).fetchone()
        if row is None:
            return None
        return ResearchRequestAction(
            job_id=str(row[0]),
            idempotency_key=str(row[1]),
            action=str(row[2]),
            request_id=str(row[3]),
            campaign_id=int(row[4]),
            intent_sha256=str(row[5]),
            outcome_stage=ResearchRequestStage(str(row[6])),
            created_at_utc=str(row[7]),
        )

    def latest_action(self, request_id: str) -> ResearchRequestAction:
        row = self.conn.execute(
            "SELECT a.idempotency_key FROM research_request_actions a "
            "JOIN research_requests r ON r.id=a.request_id WHERE r.request_id=? "
            "ORDER BY a.id DESC LIMIT 1",
            (request_id,),
        ).fetchone()
        if row is None:
            raise KeyError(request_id)
        action = self.find_action(str(row[0]))
        assert action is not None
        return action

    def record_for_action(self, idempotency_key: str) -> ResearchRequestRecord:
        """Rebuild the immutable request projection committed by one action.

        ``research_requests`` is the current projection, while actions and
        checkpoints are append-only.  Replays must therefore take their stage
        and timestamp from the action rather than leak later progression or
        strategy-design attribution.
        """
        action = self.find_action(idempotency_key)
        if action is None:
            raise KeyError(idempotency_key)
        return replace(
            self.get(action.request_id),
            stage=action.outcome_stage,
            design_id=None,
            updated_at_utc=action.created_at_utc,
        )

    def checkpoints_for_action(
        self, idempotency_key: str
    ) -> tuple[ResearchRequestStage, ...]:
        """Return only checkpoints visible when the named action committed."""
        rows = self.conn.execute(
            "SELECT c.stage FROM research_request_checkpoints c "
            "JOIN research_request_actions a ON a.idempotency_key=? "
            "WHERE c.request_id=a.request_id AND c.ordinal <= ("
            "SELECT COUNT(*) FROM research_request_actions prior "
            "WHERE prior.request_id=a.request_id AND prior.id<=a.id"
            ") ORDER BY c.ordinal",
            (idempotency_key,),
        ).fetchall()
        if not rows:
            raise KeyError(idempotency_key)
        return tuple(ResearchRequestStage(str(row[0])) for row in rows)

    def insert_request(
        self,
        *,
        campaign_id: int,
        instruction: str,
        instruction_sha256: str,
        normalized_request_json: str,
        design_json: str | None,
        assumptions_json: str,
        ambiguities_json: str,
        provider_metadata_json: str,
        mode: ResearchExecutionMode,
        stage: ResearchRequestStage,
        design_id: str | None,
        idempotency_key: str,
        intent_sha256: str,
        now_utc: str,
    ) -> ResearchRequestRecord:
        request_id = uuid4().hex
        cursor = self.conn.execute(
            "INSERT INTO research_requests (request_id, campaign_id, original_instruction, "
            "instruction_sha256, normalized_request_json, design_json, assumptions_json, "
            "ambiguities_json, provider_metadata_json, execution_mode, stage, design_id, "
            "created_at_utc, updated_at_utc) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                request_id, campaign_id, instruction, instruction_sha256,
                normalized_request_json, design_json, assumptions_json, ambiguities_json,
                provider_metadata_json, mode.value, stage.value, design_id, now_utc, now_utc,
            ),
        )
        row_id = int(cursor.lastrowid)
        self._insert_checkpoint(row_id, 1, stage, normalized_request_json, now_utc)
        self._insert_action(
            row_id, campaign_id, "CREATE", idempotency_key, intent_sha256, stage, now_utc
        )
        return self.get(request_id)

    def advance(
        self,
        record: ResearchRequestRecord,
        *,
        stage: ResearchRequestStage,
        design_id: str | None,
        idempotency_key: str,
        intent_sha256: str,
        artifact_json: str,
        now_utc: str,
    ) -> ResearchRequestRecord:
        ordinal = int(
            self.conn.execute(
                "SELECT COUNT(*) FROM research_request_checkpoints WHERE request_id=?",
                (record.id,),
            ).fetchone()[0]
        ) + 1
        cursor = self.conn.execute(
            "UPDATE research_requests SET stage=?, design_id=?, updated_at_utc=? "
            "WHERE id=? AND stage=?",
            (stage.value, design_id, now_utc, record.id, record.stage.value),
        )
        if cursor.rowcount != 1:
            raise sqlite3.IntegrityError("research request checkpoint changed concurrently")
        self._insert_checkpoint(record.id, ordinal, stage, artifact_json, now_utc)
        self._insert_action(
            record.id, record.campaign_id, "ADVANCE", idempotency_key,
            intent_sha256, stage, now_utc,
        )
        return self.get(record.request_id)

    def checkpoints(self, request_id: str) -> tuple[ResearchRequestStage, ...]:
        record = self.get(request_id)
        rows = self.conn.execute(
            "SELECT stage FROM research_request_checkpoints WHERE request_id=? ORDER BY ordinal",
            (record.id,),
        ).fetchall()
        return tuple(ResearchRequestStage(str(row[0])) for row in rows)

    def bind_design_attribution(self, request_id: str, design_id: str) -> ResearchRequestRecord:
        """Persist real pipeline attribution; never mint an action/job identity."""
        with transaction(self.conn):
            cursor = self.conn.execute(
                "UPDATE research_requests SET design_id=? WHERE request_id=? "
                "AND design_id IS NULL",
                (design_id, request_id),
            )
            if cursor.rowcount != 1:
                record = self.get(request_id)
                if record.design_id != design_id:
                    raise sqlite3.IntegrityError(
                        "research request already attributes a different strategy design"
                    )
        return self.get(request_id)

    def _insert_checkpoint(
        self, request_id: int, ordinal: int, stage: ResearchRequestStage,
        artifact_json: str, now_utc: str,
    ) -> None:
        import hashlib

        digest = hashlib.sha256(artifact_json.encode("utf-8")).hexdigest()
        self.conn.execute(
            "INSERT INTO research_request_checkpoints "
            "(request_id, ordinal, stage, artifact_json, artifact_sha256, recorded_at_utc) "
            "VALUES (?,?,?,?,?,?)",
            (request_id, ordinal, stage.value, artifact_json, digest, now_utc),
        )

    def _insert_action(
        self, request_id: int, campaign_id: int, action: str,
        idempotency_key: str, intent_sha256: str, stage: ResearchRequestStage,
        now_utc: str,
    ) -> None:
        self.conn.execute(
            "INSERT INTO research_request_actions (job_id, idempotency_key, action, request_id, "
            "campaign_id, intent_sha256, outcome_stage, created_at_utc) VALUES (?,?,?,?,?,?,?,?)",
            (uuid4().hex, idempotency_key, action, request_id, campaign_id,
             intent_sha256, stage.value, now_utc),
        )


__all__ = ["ResearchRequestRepository"]
