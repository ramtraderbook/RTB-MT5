"""Behavior tests for supervised-job OOS evidence bindings (migration 066)."""
# ruff: noqa: E501

from __future__ import annotations

import sqlite3

import pytest

from rtb.campaign.service import record_oos_result
from rtb.operator_jobs.progress import JOB_ID_ENV, JOB_OWNER_ENV
from rtb.storage import db
from rtb.storage.operator_jobs import OperatorJobRepository
from tests.test_campaign_service import _SAFE_USAGE, _make_campaign, _make_optimized_candidate


@pytest.fixture
def conn() -> sqlite3.Connection:
    return db.connect(":memory:")


def _job(conn: sqlite3.Connection, campaign: str, candidate: str, *, kind: str = "drive"):
    job = OperatorJobRepository(conn).create(
        kind=kind, candidate_public_id=candidate, campaign_public_id=campaign,
        terminal_id="research", arguments=(), deadline_at_utc="2099-01-01T00:00:00Z",
    )
    OperatorJobRepository(conn).mark_running(
        job.id, pid=1, process_started_at_utc="2026-01-01T00:00:00Z",
        executable="python", fingerprint="a" * 64,
    )
    return OperatorJobRepository(conn).get(job.id)


def _record(conn: sqlite3.Connection, campaign, candidate):
    return record_oos_result(
        conn, campaign=campaign, candidate=candidate, usage=_SAFE_USAGE, passed=True,
        backtest_id=None, metrics_json="{}", now_utc="2026-01-01T00:00:00Z",
    )


def _binding(conn: sqlite3.Connection):
    return conn.execute(
        "SELECT operator_job_id,campaign_id,candidate_id,oos_result_id FROM operator_job_oos_bindings"
    ).fetchall()


def test_authenticated_drive_binds_exact_oos_identity(monkeypatch, conn) -> None:
    campaign = _make_campaign(conn, campaign_id="campaign")
    candidate = _make_optimized_candidate(conn, campaign.id, candidate_id="candidate")
    job = _job(conn, campaign.campaign_id, candidate.candidate_id)
    monkeypatch.setenv(JOB_ID_ENV, job.id)
    monkeypatch.setenv(JOB_OWNER_ENV, job.owner_name)
    updated, result = _record(conn, campaign, candidate)
    assert updated.state == "OUT_OF_SAMPLE_PASSED"
    assert _binding(conn) == [(job.id, campaign.id, candidate.id, result.id)]


def test_direct_cli_leaves_oos_unbound(monkeypatch, conn) -> None:
    monkeypatch.delenv(JOB_ID_ENV, raising=False)
    monkeypatch.delenv(JOB_OWNER_ENV, raising=False)
    campaign = _make_campaign(conn, campaign_id="direct")
    candidate = _make_optimized_candidate(conn, campaign.id, candidate_id="direct-candidate")
    _record(conn, campaign, candidate)
    assert _binding(conn) == []


@pytest.mark.parametrize("kind,owner,campaign_id,candidate_id,state", [
    ("drive", "wrong", None, None, None), ("export", None, None, None, None),
    ("drive", None, "other", None, None), ("drive", None, None, "other", None),
    ("drive", None, None, None, "queued"),
])
def test_invalid_supervised_subject_or_owner_rolls_back(
    monkeypatch, conn, kind: str, owner: str | None, campaign_id: str | None,
    candidate_id: str | None, state: str | None,
) -> None:
    campaign = _make_campaign(conn, campaign_id="campaign")
    candidate = _make_optimized_candidate(conn, campaign.id, candidate_id="candidate")
    job = _job(conn, campaign_id or campaign.campaign_id, candidate_id or candidate.candidate_id, kind=kind)
    if state is not None:
        conn.execute("UPDATE operator_jobs SET state=? WHERE id=?", (state, job.id))
    monkeypatch.setenv(JOB_ID_ENV, job.id)
    monkeypatch.setenv(JOB_OWNER_ENV, owner or job.owner_name)
    with pytest.raises(RuntimeError, match="operator job OOS binding"):
        _record(conn, campaign, candidate)
    assert _binding(conn) == []
    assert conn.execute("SELECT count(*) FROM oos_results").fetchone() == (0,)
    assert conn.execute("SELECT state FROM candidates WHERE id=?", (candidate.id,)).fetchone() == ("OPTIMIZED",)


def test_incomplete_attribution_rolls_back(monkeypatch, conn) -> None:
    campaign = _make_campaign(conn, campaign_id="partial")
    candidate = _make_optimized_candidate(conn, campaign.id, candidate_id="partial-candidate")
    monkeypatch.setenv(JOB_ID_ENV, "job")
    monkeypatch.delenv(JOB_OWNER_ENV, raising=False)
    with pytest.raises(RuntimeError, match="incomplete"):
        _record(conn, campaign, candidate)
    assert _binding(conn) == []
    assert conn.execute("SELECT count(*) FROM oos_results").fetchone() == (0,)


def test_binding_replay_is_idempotent_and_conflict_refused(monkeypatch, conn) -> None:
    from rtb.storage.operator_job_oos import bind_current_operator_job_oos

    campaign = _make_campaign(conn, campaign_id="replay")
    candidate = _make_optimized_candidate(conn, campaign.id, candidate_id="replay-candidate")
    job = _job(conn, campaign.campaign_id, candidate.candidate_id)
    monkeypatch.setenv(JOB_ID_ENV, job.id)
    monkeypatch.setenv(JOB_OWNER_ENV, job.owner_name)
    _, result = _record(conn, campaign, candidate)
    assert bind_current_operator_job_oos(conn, campaign, candidate, result.id, "later") is True
    with pytest.raises(RuntimeError, match="conflicts"):
        bind_current_operator_job_oos(conn, campaign, candidate, result.id + 1, "later")
    assert _binding(conn) == [(job.id, campaign.id, candidate.id, result.id)]


def test_later_failure_rolls_back_binding_with_oos(monkeypatch, conn) -> None:
    campaign = _make_campaign(conn, campaign_id="atomic")
    candidate = _make_optimized_candidate(conn, campaign.id, candidate_id="atomic-candidate")
    job = _job(conn, campaign.campaign_id, candidate.candidate_id)
    monkeypatch.setenv(JOB_ID_ENV, job.id)
    monkeypatch.setenv(JOB_OWNER_ENV, job.owner_name)
    conn.execute("CREATE TRIGGER fail_oos_update BEFORE UPDATE OF state ON candidates BEGIN SELECT RAISE(ABORT,'later failure'); END")
    with pytest.raises(sqlite3.IntegrityError, match="later failure"):
        _record(conn, campaign, candidate)
    assert _binding(conn) == []
    assert conn.execute("SELECT count(*) FROM oos_results").fetchone() == (0,)
    assert conn.execute("SELECT count(*) FROM transition_log").fetchone() == (0,)
