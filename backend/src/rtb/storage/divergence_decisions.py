"""Immutable closed-bar market-divergence incidents and operator decisions."""
from __future__ import annotations

import hashlib
import json
import sqlite3
from dataclasses import dataclass

from rtb.causality.storage import CausalityEvidenceRepository
from rtb.storage.db import transaction
from rtb.storage.evidence import (
    EvidenceAuthority,
    FinalOosRepository,
    ProfessionalAttemptRepository,
    load_professional_evidence_authority,
    professional_attempt_snapshot_is_authenticated,
)

__all__ = [
    "DIVERGENCE_CANONICAL_BUDGET_BYTES",
    "DIVERGENCE_MAX_COLLECTION_ITEMS",
    "DIVERGENCE_MAX_NESTING",
    "DIVERGENCE_MAX_NODES",
    "DivergenceDecision",
    "DivergenceIncident",
    "DivergenceDecisionRepository",
    "canonical_divergence_material",
]

_SYSTEM_ACTOR = "system"
_AUTO_RATIONALE = "no potential exposure under conservative closed-bar analysis"
_LEGACY_CLASSIFICATION = "legacy_absent"
_LEGACY_REASON = "pre_migration_065_divergence_evidence_unavailable"
# The attestation boundary admits 2,048 UTC-day envelopes. Each analyzer operation
# projection has a closed representation (numeric ticket, two canonical timestamps,
# three finite price levels, booleans, and fixed vocabulary). Allocate 8 KiB per
# admitted day for the two stream envelopes plus repeated operation projections.
# The ONE limit applies to the complete canonical material, so growth from
# days×operations is charged once rather than allowing three independent budgets.
DIVERGENCE_CANONICAL_BUDGET_BYTES = 2048 * 8 * 1024
DIVERGENCE_MAX_COLLECTION_ITEMS = 16_384
DIVERGENCE_MAX_NODES = 65_536
DIVERGENCE_MAX_NESTING = 12


def _canonical(value: object) -> str:
    try:
        return json.dumps(
            value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False
        )
    except (TypeError, ValueError) as exc:
        raise ValueError("divergence payload must be canonical JSON data") from exc


def _digest(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


class _BoundedCanonicalWriter:
    """Validate strict primitive JSON while charging canonical bytes as they are emitted."""

    def __init__(self, *, byte_budget: int | None) -> None:
        self._byte_budget = byte_budget
        self._bytes = 0
        self._nodes = 0
        self._chunks: list[str] = []

    def canonicalize(self, value: object) -> str:
        self._write(value, depth=0)
        return "".join(self._chunks)

    def _emit(self, value: str) -> None:
        self._bytes += len(value.encode("utf-8"))
        if self._byte_budget is not None and self._bytes > self._byte_budget:
            raise ValueError("divergence material exceeds the total canonical byte budget")
        self._chunks.append(value)

    def _write(self, value: object, *, depth: int) -> None:
        if depth > DIVERGENCE_MAX_NESTING:
            raise ValueError("divergence payload nesting exceeds the production limit")
        self._nodes += 1
        if self._nodes > DIVERGENCE_MAX_NODES:
            raise ValueError("divergence payload node count exceeds the production limit")
        if value is None or type(value) in {str, bool, int, float}:
            try:
                encoded = json.dumps(value, ensure_ascii=False, allow_nan=False)
            except (TypeError, ValueError) as exc:
                raise ValueError("divergence payload must be canonical JSON data") from exc
            self._emit(encoded)
            return
        if isinstance(value, list):
            if len(value) > DIVERGENCE_MAX_COLLECTION_ITEMS:
                raise ValueError("divergence payload collection exceeds the production limit")
            self._emit("[")
            for index, item in enumerate(value):
                if index:
                    self._emit(",")
                self._write(item, depth=depth + 1)
            self._emit("]")
            return
        if type(value) is dict:
            if len(value) > DIVERGENCE_MAX_COLLECTION_ITEMS or not all(
                type(key) is str for key in value
            ):
                raise ValueError("divergence payload contains unsupported JSON data")
            self._emit("{")
            for index, key in enumerate(sorted(value)):
                if index:
                    self._emit(",")
                self._emit(json.dumps(key, ensure_ascii=False, allow_nan=False))
                self._emit(":")
                self._write(value[key], depth=depth + 1)
            self._emit("}")
            return
        raise ValueError("divergence payload contains unsupported JSON data")


def _strict_canonical(value: object) -> str:
    return _BoundedCanonicalWriter(
        byte_budget=DIVERGENCE_CANONICAL_BUDGET_BYTES
    ).canonicalize(value)


def canonical_divergence_material(value: object) -> dict[str, object]:
    """Validate and canonically normalize strict primitive incident material incrementally."""
    if type(value) is not dict or set(value) != {"source_evidence", "divergence", "exposure"}:
        raise ValueError("professional attempt divergence material is malformed")
    canonical = _BoundedCanonicalWriter(
        byte_budget=DIVERGENCE_CANONICAL_BUDGET_BYTES
    ).canonicalize(value)
    try:
        material = json.loads(canonical)
    except json.JSONDecodeError as exc:  # Defensive: the writer emits JSON only.
        raise ValueError("divergence payload must be canonical JSON data") from exc
    exposure = material["exposure"]
    if type(exposure) is not list or not exposure:
        raise ValueError("divergence exposure must contain closed-bar analyses")
    if not all(type(item) is dict for item in exposure):
        raise ValueError("divergence exposure is malformed")
    return material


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
    def __init__(
        self, conn: sqlite3.Connection, authority: EvidenceAuthority | None = None,
    ) -> None:
        self._conn = conn
        self._authority = (
            authority if authority is not None else load_professional_evidence_authority()
        )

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
        """Refuse projection unless one complete authority check accepts the incident."""
        try:
            self._require_authenticated_attempt_material(incident)
        except (TypeError, ValueError, json.JSONDecodeError) as exc:
            raise ValueError("divergence incident cannot be safely projected") from exc

    def decision_for(self, incident_id: int) -> DivergenceDecision | None:
        row = self._conn.execute(
            "SELECT id,incident_id,decision,actor,justification,request_identity,"
            "decision_sha256,recorded_at_utc FROM divergence_decisions WHERE incident_id=?",
            (incident_id,),
        ).fetchone()
        if row is None:
            return None
        decision = DivergenceDecision(*row)
        expected = _digest(_canonical({
            "incident_id": decision.incident_id,
            "decision": decision.decision,
            "actor": decision.actor,
            "justification": decision.justification,
            "request_identity": decision.request_identity,
        }))
        if (
            decision.decision not in {"continue", "reject"}
            or not decision.actor.strip()
            or not decision.justification.strip()
            or not decision.request_identity.strip()
            or decision.decision_sha256 != expected
        ):
            raise ValueError("divergence decision cannot be safely projected")
        return decision

    def _require_authenticated_attempt_material(self, incident: DivergenceIncident) -> None:
        """Authenticate one exact PASS snapshot and its normal or legacy incident payload."""
        attempts = ProfessionalAttemptRepository(self._conn, self._authority)
        attempt = attempts.get(incident.professional_attempt_id)
        if (
            attempt is None
            or attempt.candidate_id != incident.candidate_id
            or attempt.stage != incident.stage
            or attempt.ordinal != incident.ordinal
            or attempt.receipt_sha256 != incident.receipt_sha256
            or not professional_attempt_snapshot_is_authenticated(attempt, attempts._authority)
        ):
            raise ValueError(
                "divergence incident identity does not match authenticated attempt material"
            )
        try:
            material = canonical_divergence_material(
                {
                    "source_evidence": json.loads(incident.source_evidence_json),
                    "divergence": json.loads(incident.divergence_json),
                    "exposure": json.loads(incident.exposure_json),
                }
            )
            outcome = json.loads(attempt.outcome_json or "")
            if self._is_legacy_absent_material(material):
                if "market_divergence" in outcome or "causal_envelope" in outcome:
                    raise ValueError("legacy divergence classification is not admissible")
                envelope = CausalityEvidenceRepository(
                    self._conn, self._authority
                ).require_legacy_attempt_envelope(attempt=attempt)
                if material["source_evidence"]["causal_evidence_sha256"] != _digest(
                    envelope.canonical_json()
                ):
                    raise ValueError("legacy divergence causal evidence digest differs")
            else:
                marker = canonical_divergence_material(outcome["market_divergence"])
                if _strict_canonical(marker) != _strict_canonical(material):
                    raise ValueError(
                        "divergence incident differs from authenticated attempt material"
                    )
        except (TypeError, KeyError, ValueError, json.JSONDecodeError) as exc:
            raise ValueError("divergence incident lacks authenticated attempt material") from exc
        expected_payload_sha256 = _digest(
            _canonical(
                {
                    "attempt_id": incident.professional_attempt_id,
                    "candidate_id": incident.candidate_id,
                    "divergence": material["divergence"],
                    "exposure": material["exposure"],
                    "source_evidence": material["source_evidence"],
                    "stage": incident.stage,
                    "ordinal": incident.ordinal,
                }
            )
        )
        if incident.payload_sha256 != expected_payload_sha256:
            raise ValueError("divergence incident payload does not match authenticated material")

    @staticmethod
    def _is_legacy_absent_material(material: dict[str, object]) -> bool:
        source = material.get("source_evidence")
        divergence = material.get("divergence")
        exposure = material.get("exposure")
        return (
            type(source) is dict
            and set(source) == {
                "causal_evidence_sha256", "classification", "reason", "status"
            }
            and source.get("classification") == _LEGACY_CLASSIFICATION
            and source.get("reason") == _LEGACY_REASON
            and source.get("status") == "unverifiable"
            and isinstance(source.get("causal_evidence_sha256"), str)
            and len(source["causal_evidence_sha256"]) == 64
            and divergence == {
                "classification": _LEGACY_CLASSIFICATION, "status": "unverifiable"
            }
            and exposure == [{
                "classification": _LEGACY_CLASSIFICATION,
                "no_exposure": False,
                "status": "unverifiable",
            }]
        )

    def record_legacy_absent_incident(
        self, *, candidate_id: int, attempt_id: str, stage: str, ordinal: int,
        recorded_at_utc: str,
    ) -> DivergenceIncident:
        """Pause one authentic pre-065 attempt without inventing divergence measurement."""
        existing = self.get_incident(attempt_id)
        if existing is not None:
            self._require_authenticated_attempt_material(existing)
            material = canonical_divergence_material({
                "source_evidence": json.loads(existing.source_evidence_json),
                "divergence": json.loads(existing.divergence_json),
                "exposure": json.loads(existing.exposure_json),
            })
            if not self._is_legacy_absent_material(material):
                raise ValueError("professional attempt already has non-legacy divergence evidence")
            return existing
        attempt = ProfessionalAttemptRepository(self._conn, self._authority).get(attempt_id)
        if (
            attempt is None
            or attempt.candidate_id != candidate_id
            or attempt.stage != stage
            or attempt.ordinal != ordinal
            or self._conn.execute(
                "SELECT 1 FROM professional_attempt_causal_evidence WHERE attempt_id=?",
                (attempt_id,),
            ).fetchone() is not None
        ):
            raise ValueError("legacy divergence sentinel is not admissible for this attempt")
        try:
            outcome = json.loads(attempt.outcome_json or "")
        except (TypeError, ValueError, json.JSONDecodeError) as exc:
            raise ValueError("legacy divergence sentinel requires canonical outcome") from exc
        if "market_divergence" in outcome or "causal_envelope" in outcome:
            raise ValueError(
                "legacy divergence sentinel is not admissible for new attempt material"
            )
        envelope = CausalityEvidenceRepository(
            self._conn, self._authority
        ).require_legacy_attempt_envelope(attempt=attempt)
        source = {
            "causal_evidence_sha256": _digest(envelope.canonical_json()),
            "classification": _LEGACY_CLASSIFICATION,
            "reason": _LEGACY_REASON,
            "status": "unverifiable",
        }
        divergence = {"classification": _LEGACY_CLASSIFICATION, "status": "unverifiable"}
        exposure = [{
            "classification": _LEGACY_CLASSIFICATION,
            "no_exposure": False,
            "status": "unverifiable",
        }]
        return self._record_bound_incident(
            candidate_id=candidate_id, attempt_id=attempt_id, stage=stage, ordinal=ordinal,
            source_evidence=source, divergence=divergence, exposure=exposure,
            recorded_at_utc=recorded_at_utc,
        )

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
        material = canonical_divergence_material({
            "source_evidence": source_evidence,
            "divergence": divergence,
            "exposure": exposure,
        })
        attempt = self._conn.execute(
            "SELECT outcome_json FROM professional_stage_attempts WHERE attempt_id=?",
            (attempt_id,),
        ).fetchone()
        if attempt is None:
            raise ValueError("divergence incident identity does not match professional attempt")
        try:
            marker = canonical_divergence_material(json.loads(attempt[0])["market_divergence"])
        except (TypeError, KeyError, ValueError, json.JSONDecodeError) as exc:
            raise ValueError("divergence incident lacks authenticated attempt material") from exc
        if _strict_canonical(marker) != _strict_canonical(material):
            raise ValueError("divergence incident differs from authenticated attempt material")
        return self._record_bound_incident(
            candidate_id=candidate_id, attempt_id=attempt_id, stage=stage, ordinal=ordinal,
            source_evidence=material["source_evidence"], divergence=material["divergence"],
            exposure=material["exposure"], recorded_at_utc=recorded_at_utc,
        )

    def _record_bound_incident(
        self, *, candidate_id: int, attempt_id: str, stage: str, ordinal: int,
        source_evidence: object, divergence: object, exposure: object,
        recorded_at_utc: str,
    ) -> DivergenceIncident:
        material = canonical_divergence_material({
            "source_evidence": source_evidence,
            "divergence": divergence,
            "exposure": exposure,
        })
        source_json, divergence_json, exposure_json = (
            _strict_canonical(material[name])
            for name in ("source_evidence", "divergence", "exposure")
        )
        exposure_data = material["exposure"]
        assert isinstance(exposure_data, list)
        no_exposure = all(item.get("no_exposure") is True for item in exposure_data)
        payload_sha256 = _digest(_canonical({
            "attempt_id": attempt_id,
            "candidate_id": candidate_id,
            "divergence": material["divergence"],
            "exposure": exposure_data,
            "source_evidence": material["source_evidence"],
            "stage": stage,
            "ordinal": ordinal,
        }))
        with transaction(self._conn):
            attempt = self._conn.execute(
                "SELECT candidate_id,stage,ordinal,receipt_sha256,state FROM "
                "professional_stage_attempts WHERE attempt_id=?", (attempt_id,),
            ).fetchone()
            if (
                attempt is None
                or tuple(attempt[:3]) != (candidate_id, stage, ordinal)
                or attempt[4] != "COMMITTED"
                or not isinstance(attempt[3], str)
                or len(attempt[3]) != 64
            ):
                raise ValueError("divergence incident identity does not match professional attempt")
            receipt_sha256 = attempt[3]
            existing = self.get_incident(attempt_id)
            if existing is not None:
                self._require_authenticated_attempt_material(existing)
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
                    candidate_id, attempt_id, stage, ordinal, source_json,
                    receipt_sha256, divergence_json, exposure_json,
                    int(stage == FinalOosRepository.STAGE), status, payload_sha256,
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
                    incident, "continue", _SYSTEM_ACTOR, _AUTO_RATIONALE,
                    "auto:" + payload_sha256, recorded_at_utc,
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
        self._require_authenticated_attempt_material(incident)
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
