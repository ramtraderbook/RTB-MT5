"""Append-only repositories for professional execution and search evidence."""

from __future__ import annotations

import dataclasses
import hashlib
import json
import sqlite3
from dataclasses import dataclass
from typing import Protocol

from rtb.storage.db import transaction

__all__ = [
    "OptimizationTrialRecord", "OptimizationTrialRepository", "OptimizationTrialWrite",
    "ProfessionalApprovalEvidenceRecord", "ProfessionalApprovalEvidenceRepository",
    "TesterReceiptRecord", "TesterReceiptRepository",
]


class ReceiptLike(Protocol):
    requested_profile_sha256: str

    def canonical_json(self) -> str: ...
    def canonical_sha256(self) -> str: ...


@dataclass(frozen=True, slots=True)
class ProfessionalApprovalEvidenceRecord:
    id: int
    candidate_id: int
    policy_json: str
    lineage_json: str
    lineage_sha256: str
    tester_profile_status: str
    statistical_status: str
    causality_status: str
    walk_forward_status: str
    recorded_at_utc: str


class ProfessionalApprovalEvidenceRepository:
    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def append(
        self, *, candidate_id: int, policy_json: str, lineage_json: str,
        tester_profile_status: str, statistical_status: str, causality_status: str,
        walk_forward_status: str, recorded_at_utc: str,
    ) -> ProfessionalApprovalEvidenceRecord:
        statuses = (tester_profile_status, statistical_status, causality_status,
                    walk_forward_status)
        if any(status not in {"PASS", "FAIL", "INCONCLUSIVE", "LEGACY"} for status in statuses):
            raise ValueError("unsupported professional evidence status")
        json.loads(policy_json)
        json.loads(lineage_json)
        digest = hashlib.sha256(lineage_json.encode("utf-8")).hexdigest()
        with transaction(self._conn):
            cursor = self._conn.execute(
                "INSERT INTO professional_approval_evidence "
                "(candidate_id,policy_json,lineage_json,lineage_sha256,tester_profile_status,"
                "statistical_status,causality_status,walk_forward_status,recorded_at_utc) "
                "VALUES (?,?,?,?,?,?,?,?,?)",
                (candidate_id, policy_json, lineage_json, digest, *statuses, recorded_at_utc),
            )
        return self._get(cursor.lastrowid)

    def get(self, candidate_id: int) -> ProfessionalApprovalEvidenceRecord | None:
        row = self._conn.execute(
            "SELECT id,candidate_id,policy_json,lineage_json,lineage_sha256,tester_profile_status,"
            "statistical_status,causality_status,walk_forward_status,recorded_at_utc "
            "FROM professional_approval_evidence WHERE candidate_id=?", (candidate_id,),
        ).fetchone()
        return ProfessionalApprovalEvidenceRecord(*row) if row is not None else None

    def _get(self, row_id: int) -> ProfessionalApprovalEvidenceRecord:
        row = self._conn.execute(
            "SELECT id,candidate_id,policy_json,lineage_json,lineage_sha256,tester_profile_status,"
            "statistical_status,causality_status,walk_forward_status,recorded_at_utc "
            "FROM professional_approval_evidence WHERE id=?", (row_id,),
        ).fetchone()
        if row is None:
            raise KeyError(row_id)
        return ProfessionalApprovalEvidenceRecord(*row)


@dataclass(frozen=True, slots=True)
class TesterReceiptRecord:
    id: int
    candidate_id: int
    stage: str
    attempt: int
    profile_sha256: str
    receipt_json: str
    receipt_sha256: str
    verdict: str
    recorded_at_utc: str


class TesterReceiptRepository:
    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def append(
        self, *, candidate_id: int, stage: str, attempt: int,
        receipt: ReceiptLike, verdict: str, recorded_at_utc: str,
    ) -> TesterReceiptRecord:
        if verdict not in {"PASS", "FAIL", "INCONCLUSIVE"}:
            raise ValueError("unsupported tester receipt verdict")
        receipt_json = receipt.canonical_json()
        receipt_sha256 = receipt.canonical_sha256()
        with transaction(self._conn):
            cursor = self._conn.execute(
                "INSERT INTO tester_execution_receipts "
                "(candidate_id,stage,attempt,profile_sha256,receipt_json,receipt_sha256,"
                "verdict,recorded_at_utc) "
                "VALUES (?,?,?,?,?,?,?,?)",
                (candidate_id, stage, attempt, receipt.requested_profile_sha256, receipt_json,
                 receipt_sha256, verdict, recorded_at_utc),
            )
        return self._get(cursor.lastrowid)

    def list_for_candidate(self, candidate_id: int) -> tuple[TesterReceiptRecord, ...]:
        rows = self._conn.execute(
            "SELECT id,candidate_id,stage,attempt,profile_sha256,receipt_json,"
            "receipt_sha256,verdict,recorded_at_utc "
            "FROM tester_execution_receipts WHERE candidate_id=? ORDER BY id", (candidate_id,),
        ).fetchall()
        return tuple(TesterReceiptRecord(*row) for row in rows)

    def _get(self, row_id: int) -> TesterReceiptRecord:
        row = self._conn.execute(
            "SELECT id,candidate_id,stage,attempt,profile_sha256,receipt_json,"
            "receipt_sha256,verdict,recorded_at_utc "
            "FROM tester_execution_receipts WHERE id=?", (row_id,),
        ).fetchone()
        if row is None:
            raise KeyError(row_id)
        return TesterReceiptRecord(*row)


@dataclass(frozen=True, slots=True)
class OptimizationTrialWrite:
    candidate_id: int
    pass_number: int
    ordinal: int
    parameters_json: str
    window_from_utc: str
    window_to_utc: str
    metrics_json: str
    tester_receipt_json: str
    tester_receipt_sha256: str
    verdict: str
    recorded_at_utc: str


@dataclass(frozen=True, slots=True)
class OptimizationTrialRecord(OptimizationTrialWrite):
    id: int


class OptimizationTrialRepository:
    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def append(self, trial: OptimizationTrialWrite) -> OptimizationTrialRecord:
        if trial.verdict not in {"PASS", "FAIL", "INCONCLUSIVE", "SELECTED"}:
            raise ValueError("unsupported optimization trial verdict")
        for label, raw in (("parameters", trial.parameters_json), ("metrics", trial.metrics_json)):
            if not isinstance(json.loads(raw), dict):
                raise ValueError(f"trial {label} must be a JSON object")
        try:
            json.loads(trial.tester_receipt_json)
        except json.JSONDecodeError as exc:
            raise ValueError("tester receipt must be valid JSON") from exc
        actual_receipt_hash = hashlib.sha256(
            trial.tester_receipt_json.encode("utf-8")
        ).hexdigest()
        if actual_receipt_hash != trial.tester_receipt_sha256:
            raise ValueError("tester receipt digest mismatch")
        with transaction(self._conn):
            cursor = self._conn.execute(
                "INSERT INTO optimization_trials "
                "(candidate_id,pass_number,ordinal,parameters_json,window_from_utc,window_to_utc,"
                "metrics_json,tester_receipt_json,tester_receipt_sha256,verdict,recorded_at_utc) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?)", dataclasses.astuple(trial),
            )
        return self._get(cursor.lastrowid)

    def list_for_pass(
        self, candidate_id: int, pass_number: int
    ) -> tuple[OptimizationTrialRecord, ...]:
        rows = self._conn.execute(
            "SELECT id,candidate_id,pass_number,ordinal,parameters_json,window_from_utc,"
            "window_to_utc,"
            "metrics_json,tester_receipt_json,tester_receipt_sha256,verdict,recorded_at_utc "
            "FROM optimization_trials WHERE candidate_id=? AND pass_number=? ORDER BY ordinal",
            (candidate_id, pass_number),
        ).fetchall()
        return tuple(self._row(row) for row in rows)

    def list_for_candidate(self, candidate_id: int) -> tuple[OptimizationTrialRecord, ...]:
        rows = self._conn.execute(
            "SELECT id,candidate_id,pass_number,ordinal,parameters_json,window_from_utc,"
            "window_to_utc,"
            "metrics_json,tester_receipt_json,tester_receipt_sha256,verdict,recorded_at_utc "
            "FROM optimization_trials WHERE candidate_id=? ORDER BY pass_number,ordinal",
            (candidate_id,),
        ).fetchall()
        return tuple(self._row(row) for row in rows)

    def _get(self, row_id: int) -> OptimizationTrialRecord:
        row = self._conn.execute(
            "SELECT id,candidate_id,pass_number,ordinal,parameters_json,window_from_utc,"
            "window_to_utc,"
            "metrics_json,tester_receipt_json,tester_receipt_sha256,verdict,recorded_at_utc "
            "FROM optimization_trials WHERE id=?", (row_id,),
        ).fetchone()
        if row is None:
            raise KeyError(row_id)
        return self._row(row)

    @staticmethod
    def _row(row: tuple[object, ...]) -> OptimizationTrialRecord:
        row_id, *values = row
        return OptimizationTrialRecord(*values, id=row_id)
