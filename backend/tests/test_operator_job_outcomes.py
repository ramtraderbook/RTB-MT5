"""Behavioral coverage for the narrow persisted operator-job outcome projection."""

from __future__ import annotations

import json
import sqlite3

from rtb.operator_jobs.projections import operator_job_progress_projection


def _conn() -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:")
    conn.executescript(
        """
        CREATE TABLE operator_jobs (
            id TEXT PRIMARY KEY, kind TEXT, state TEXT, campaign_public_id TEXT,
            candidate_public_id TEXT, created_at_utc TEXT, finished_at_utc TEXT,
            exit_code INTEGER, stdout TEXT, stderr TEXT, error TEXT
        );
        CREATE TABLE operator_job_progress (
            job_id TEXT, sequence INTEGER, phase TEXT, completed_units INTEGER,
            total_units INTEGER, unit TEXT, recorded_at_utc TEXT
        );
        """
    )
    return conn


def _job(
    conn: sqlite3.Connection, *, job_id: str, state: str = "succeeded", job_kind: str = "drive",
    campaign: str | None = "campaign", launcher_kind: object = "APPROVED",
) -> None:
    stdout = json.dumps({"kind": launcher_kind, "exit_code": 0, "candidate_id": "candidate"})
    conn.execute(
        "INSERT INTO operator_jobs VALUES (?,?,?,?,?,?,?,?,?,?,?)",
        (job_id, job_kind, state, campaign, "candidate", "created", "finished", 0, stdout,
         "", None),
    )


def _outcome(conn: sqlite3.Connection, job_id: str) -> dict[str, object]:
    return operator_job_progress_projection(conn, job_id)["outcome"]  # type: ignore[return-value]


def test_drive_research_remains_unknown_for_every_launcher_claim() -> None:
    conn = _conn()
    for job_id, launcher_kind in (
        ("approval", "APPROVED"), ("inconclusive", "INCONCLUSIVE"),
        ("refusal", "REFUSED"), ("failure", "FAILED"),
        ("rejection", "REJECTED_BY_GATE"), ("pause", "OPERATOR_DECISION_REQUIRED"),
        ("list", []), ("integer", 7),
    ):
        _job(conn, job_id=job_id, launcher_kind=launcher_kind)
    _job(conn, job_id="missing-campaign", campaign=None)

    for job_id in (
        "approval", "inconclusive", "refusal", "failure", "rejection", "pause", "list",
        "integer", "missing-campaign",
    ):
        assert _outcome(conn, job_id) == {
            "execution": "completed", "research": "unknown", "stage": None,
            "reason": "research_evidence_unavailable",
        }


def test_non_drive_jobs_remain_explicitly_outside_research_interpretation() -> None:
    conn = _conn()
    _job(conn, job_id="export", job_kind="export", state="failed", launcher_kind=[])

    assert _outcome(conn, "export") == {
        "execution": "failed", "research": "unknown", "stage": None,
        "reason": "not_a_drive_job",
    }
