"""Immutable closed-bar market-divergence incidents and operator decisions."""
from __future__ import annotations

import dataclasses
import hashlib
import json
import sqlite3
from dataclasses import dataclass

from rtb.storage.db import transaction
from rtb.storage.evidence import FinalOosRepository

__all__ = ["DivergenceDecision", "DivergenceIncident", "DivergenceDecisionRepository"]

_SYSTEM_ACTOR = "system"
_AUTO_RATIONALE = "no potential exposure under conservative closed-bar analysis"


def _canonical(value: object) -> str:
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        value = dataclasses.asdict(value)
    try:
        encoded = json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)
        parsed = json.loads(encoded)
        return json.dumps(
            parsed, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False
        )
    except (TypeError, ValueError, json.JSONDecodeError) as exc:
        raise ValueError("divergence payload must be canonical JSON data") from exc


def _digest(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


@dataclass(frozen=True, slots=True)
class DivergenceIncident:
    id: int
    candidate_id: int
    professional_attempt_id: str
    stage: str
    ordinal: int
    source_evidence_json: str
    receipt_sha256: str
    divergence_json: str
    exposure_json: str
    is_oos: bool
    status: str
    payload_sha256: str
    recorded_at_utc: str


@dataclass(frozen=True, slots=True)
class DivergenceDecision:
    id: int
    incident_id: int
    decision: str
    actor: str
    justification: str
    request_identity: str
    decision_sha256: str
    recorded_at_utc: str


class DivergenceDecisionRepository:
    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    @staticmethod
    def _incident_columns() -> str:
        return (
            "id,candidate_id,professional_attempt_id,stage,ordinal,source_evidence_json,"
            "receipt_sha256,divergence_json,exposure_json,is_oos,status,payload_sha256,"
            "recorded_at_utc"
        )

    def _incident_from_row(self, row: tuple[object, ...]) -> DivergenceIncident:
        decision = self.decision_for(int(row[0]))
        status = row[10]
        if decision is not None:
            status = "continued" if decision.decision == "continue" else "rejected"
        return DivergenceIncident(*row[:9], bool(row[9]), str(status), *row[11:])

    def get_incident(self, attempt_id: str) -> DivergenceIncident | None:
        row = self._conn.execute(
            f"SELECT {self._incident_columns()} FROM divergence_incidents "
            "WHERE professional_attempt_id=?",
            (attempt_id,),
        ).fetchone()
        return self._incident_from_row(row) if row else None

    def get_incident_by_id(self, incident_id: int) -> DivergenceIncident | None:
        row = self._conn.execute(
            f"SELECT {self._incident_columns()} FROM divergence_incidents WHERE id=?",
            (incident_id,),
        ).fetchone()
        return self._incident_from_row(row) if row else None

    def pending_for_candidate(self, candidate_id: int) -> DivergenceIncident | None:
        row = self._conn.execute(
            f"SELECT {self._incident_columns()} FROM divergence_incidents i "
            "WHERE candidate_id=? AND status='pending' "
            "AND NOT EXISTS(SELECT 1 FROM divergence_decisions d WHERE d.incident_id=i.id) "
            "ORDER BY id LIMIT 1",
            (candidate_id,),
        ).fetchone()
        return self._incident_from_row(row) if row else None

    def latest_for_candidate(self, candidate_id: int) -> DivergenceIncident | None:
        row = self._conn.execute(
            f"SELECT {self._incident_columns()} FROM divergence_incidents "
            "WHERE candidate_id=? ORDER BY id DESC LIMIT 1",
            (candidate_id,),
        ).fetchone()
        return self._incident_from_row(row) if row else None

    def list_for_candidate(self, candidate_id: int) -> tuple[DivergenceIncident, ...]:
        """Return incident history only after immutable bindings revalidate."""
        rows = self._conn.execute(
            f"SELECT {self._incident_columns()} FROM divergence_incidents "
            "WHERE candidate_id=? ORDER BY id",
            (candidate_id,),
        ).fetchall()
        incidents = tuple(self._incident_from_row(row) for row in rows)
        for incident in incidents:
            self._require_projectable(incident)
        return incidents

    def _require_projectable(self, incident: DivergenceIncident) -> None:
        """Refuse projection if canonical incident or authenticated attempt drifted."""
        try:
            source = json.loads(incident.source_evidence_json)
            divergence = json.loads(incident.divergence_json)
            exposure = json.loads(incident.exposure_json)
            if (
                _canonical(source) != incident.source_evidence_json
                or _canonical(divergence) != incident.divergence_json
                or _canonical(exposure) != incident.exposure_json
            ):
                raise ValueError("divergence incident JSON is not canonical")
            expected = _digest(_canonical({
                "attempt_id": incident.professional_attempt_id,
                "candidate_id": incident.candidate_id,
                "divergence": divergence,
                "exposure": exposure,
                "source_evidence": source,
                "stage": incident.stage,
                "ordinal": incident.ordinal,
            }))
            if expected != incident.payload_sha256:
                raise ValueError("divergence incident hash does not match payload")
            from rtb.storage.evidence import ProfessionalAttemptRepository

            attempt = ProfessionalAttemptRepository(self._conn).get(
                incident.professional_attempt_id
            )
            if (
                attempt is None
                or attempt.candidate_id != incident.candidate_id
                or attempt.stage != incident.stage
                or attempt.ordinal != incident.ordinal
                or attempt.receipt_sha256 != incident.receipt_sha256
                or not ProfessionalAttemptRepository(self._conn)._evidence_is_valid(attempt)
            ):
                raise ValueError("divergence incident attempt evidence is not valid")
        except (TypeError, ValueError, json.JSONDecodeError) as exc:
            raise ValueError("divergence incident cannot be safely projected") from exc

    def decision_for(self, incident_id: int) -> DivergenceDecision | None:
        row = self._conn.execute(
            "SELECT id,incident_id,decision,actor,justification,request_identity,"
            "decision_sha256,recorded_at_utc FROM divergence_decisions WHERE incident_id=?",
            (incident_id,),
        ).fetchone()
        return DivergenceDecision(*row) if row else None

    def record_incident(
        self,
        *,
        candidate_id: int,
        attempt_id: str,
        stage: str,
        ordinal: int,
        source_evidence: object,
        divergence: object,
        exposure: object,
        recorded_at_utc: str,
    ) -> DivergenceIncident:
        """Record one authenticated closed-bar incident, idempotently by attempt."""
        source_json, divergence_json, exposure_json = map(
            _canonical, (source_evidence, divergence, exposure)
        )
        exposure_data = json.loads(exposure_json)
        if not isinstance(exposure_data, list) or not exposure_data:
            raise ValueError("divergence exposure must contain closed-bar analyses")
        if not all(isinstance(item, dict) for item in exposure_data):
            raise ValueError("divergence exposure is malformed")
        no_exposure = all(item.get("no_exposure") is True for item in exposure_data)
        payload_json = _canonical(
            {
                "attempt_id": attempt_id,
                "candidate_id": candidate_id,
                "divergence": json.loads(divergence_json),
                "exposure": exposure_data,
                "source_evidence": json.loads(source_json),
                "stage": stage,
                "ordinal": ordinal,
            }
        )
        payload_sha256 = _digest(payload_json)
        with transaction(self._conn):
            attempt = self._conn.execute(
                "SELECT candidate_id,stage,ordinal,receipt_sha256 FROM "
                "professional_stage_attempts WHERE attempt_id=?",
                (attempt_id,),
            ).fetchone()
            if attempt is None or tuple(attempt[:3]) != (candidate_id, stage, ordinal):
                raise ValueError("divergence incident identity does not match professional attempt")
            receipt_sha256 = attempt[3]
            if not isinstance(receipt_sha256, str) or len(receipt_sha256) != 64:
                raise ValueError("divergence incident requires a committed receipt")
            existing = self.get_incident(attempt_id)
            if existing is not None:
                if existing.payload_sha256 != payload_sha256:
                    raise ValueError(
                        "professional attempt already has different divergence evidence"
                    )
                return existing
            status = "auto_continued" if no_exposure else "pending"
            cursor = self._conn.execute(
                "INSERT INTO divergence_incidents (candidate_id,professional_attempt_id,stage,"
                "ordinal,source_evidence_json,receipt_sha256,divergence_json,exposure_json,"
                "is_oos,status,payload_sha256,recorded_at_utc) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    candidate_id,
                    attempt_id,
                    stage,
                    ordinal,
                    source_json,
                    receipt_sha256,
                    divergence_json,
                    exposure_json,
                    int(stage == FinalOosRepository.STAGE),
                    status,
                    payload_sha256,
                    recorded_at_utc,
                ),
            )
            incident = DivergenceIncident(
                int(cursor.lastrowid), candidate_id, attempt_id, stage, ordinal, source_json,
                receipt_sha256, divergence_json, exposure_json,
                stage == FinalOosRepository.STAGE, status, payload_sha256, recorded_at_utc,
            )
            if no_exposure:
                self._append_decision(
                    incident,
                    "continue",
                    _SYSTEM_ACTOR,
                    _AUTO_RATIONALE,
                    "auto:" + payload_sha256,
                    recorded_at_utc,
                )
            return self.get_incident(attempt_id) or incident

    def record_decision(
        self,
        *,
        incident_id: int,
        decision: str,
        actor: str,
        justification: str,
        request_identity: str,
        recorded_at_utc: str,
    ) -> DivergenceDecision:
        if (
            decision not in {"continue", "reject"}
            or not actor.strip()
            or not justification.strip()
            or not request_identity.strip()
        ):
            raise ValueError(
                "divergence decision requires action, actor, justification, and request identity"
            )
        with transaction(self._conn):
            row = self._conn.execute(
                f"SELECT {self._incident_columns()} FROM divergence_incidents WHERE id=?",
                (incident_id,),
            ).fetchone()
            if row is None:
                raise ValueError("divergence incident is absent")
            if row[10] != "pending":
                raise ValueError("only pending divergence incidents accept an operator decision")
            return self._append_decision(
                self._incident_from_row(row),
                decision,
                actor,
                justification,
                request_identity,
                recorded_at_utc,
            )

    decide = record_decision

    def _append_decision(
        self,
        incident: DivergenceIncident,
        decision: str,
        actor: str,
        justification: str,
        request_identity: str,
        recorded_at_utc: str,
    ) -> DivergenceDecision:
        digest = _digest(
            _canonical(
                {
                    "incident_id": incident.id,
                    "decision": decision,
                    "actor": actor,
                    "justification": justification,
                    "request_identity": request_identity,
                }
            )
        )
        existing = self.decision_for(incident.id)
        if existing is not None:
            if existing.decision_sha256 == digest and existing.request_identity == request_identity:
                return existing
            raise ValueError("divergence incident already has a different decision")
        clash = self._conn.execute(
            "SELECT incident_id FROM divergence_decisions WHERE request_identity=?",
            (request_identity,),
        ).fetchone()
        if clash is not None:
            raise ValueError("divergence request identity conflicts with existing decision")
        cursor = self._conn.execute(
            "INSERT INTO divergence_decisions (incident_id,decision,actor,justification,"
            "request_identity,decision_sha256,recorded_at_utc) VALUES (?,?,?,?,?,?,?)",
            (
                incident.id,
                decision,
                actor,
                justification,
                request_identity,
                digest,
                recorded_at_utc,
            ),
        )
        return DivergenceDecision(
            int(cursor.lastrowid), incident.id, decision, actor, justification, request_identity,
            digest, recorded_at_utc,
        )
