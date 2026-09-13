"""Behavior coverage for the SELECT-only operator-job outcome batch read model."""

from __future__ import annotations

import sqlite3

import pytest

from rtb.operator_jobs.outcome_read_model import OutcomeFilters, read_operator_job_outcomes


def _conn(*, optional: bool = True) -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:")
    conn.executescript("""
        CREATE TABLE operator_jobs (id TEXT PRIMARY KEY, kind TEXT, state TEXT,
          campaign_public_id TEXT, candidate_public_id TEXT, created_at_utc TEXT,
          finished_at_utc TEXT, exit_code INTEGER, stdout TEXT, stderr TEXT, error TEXT);
        CREATE TABLE operator_job_progress (job_id TEXT, sequence INTEGER, phase TEXT,
          completed_units INTEGER, total_units INTEGER, unit TEXT, recorded_at_utc TEXT);
        CREATE TABLE campaigns (id INTEGER PRIMARY KEY, campaign_id TEXT);
        CREATE TABLE candidates (id INTEGER PRIMARY KEY, campaign_id INTEGER, candidate_id TEXT);
        CREATE TABLE oos_results (id INTEGER PRIMARY KEY, campaign_id INTEGER, candidate_id INTEGER,
          passed INTEGER);
    """)
    if optional:
        conn.executescript("""
            CREATE TABLE operator_job_oos_bindings (operator_job_id TEXT, campaign_id INTEGER,
              candidate_id INTEGER, oos_result_id INTEGER);
            CREATE TABLE strategy_designs (id INTEGER PRIMARY KEY, candidate_id INTEGER,
              fingerprint TEXT);
        """)
    return conn


def _job(conn: sqlite3.Connection, job_id: str, *, state: str = "succeeded",
         kind: str = "drive", candidate: str = "cand", campaign: str = "camp",
         created: str = "2026-01-01T00:00:00Z") -> None:
    conn.execute(
        "INSERT INTO operator_jobs VALUES (?,?,?,?,?,?,?,?,?,?,?)",
        (job_id, kind, state, campaign, candidate, created, None, 0, "stdout", "stderr", "error"),
    )


def _evidence(
    conn: sqlite3.Connection, job_id: str, number: int, passed: int, *,
    candidate: str = "cand", campaign: str = "camp", fingerprint: str | None = "family",
) -> None:
    conn.execute("INSERT OR IGNORE INTO campaigns VALUES (?,?)", (number, campaign))
    conn.execute("INSERT OR IGNORE INTO candidates VALUES (?,?,?)", (number, number, candidate))
    conn.execute("INSERT INTO oos_results VALUES (?,?,?,?)", (number, number, number, passed))
    conn.execute(
        "INSERT INTO operator_job_oos_bindings VALUES (?,?,?,?)",
        (job_id, number, number, number),
    )
    if fingerprint is not None:
        conn.execute("INSERT INTO strategy_designs VALUES (?,?,?)", (number, number, fingerprint))


def test_bulk_page_limit_summary_and_safe_latest_progress() -> None:
    conn = _conn()
    for number in range(205):
        _job(conn, str(number), state="failed" if number % 2 else "succeeded",
             created=f"2026-01-01T00:00:{number:03d}Z")
    conn.executemany(
        "INSERT INTO operator_job_progress VALUES ('204',?,?,?,?,?,?)",
        [(1, "RUN", 0, 2, "units", "old"), (2, "RUN", 2, 2, "units", "new")],
    )
    page = read_operator_job_outcomes(conn, limit=2)
    assert len(page.items) == 2 and page.has_more is True
    assert page.next_cursor is not None
    assert page.summary.execution_jobs_total == 205
    assert page.items[0].diagnostic_category == "present"
    assert page.items[0].progress_recorded_at_utc == "new"
    assert not hasattr(page.items[0], "stdout")


def test_identity_denominators_candidates_families_and_empty_scope() -> None:
    conn = _conn()
    _job(conn, "pass", created="2026-01-03T00:00:00Z")
    _job(conn, "fail", candidate="other", created="2026-01-02T00:00:00Z")
    _job(conn, "unknown", candidate="unknown")
    _job(conn, "repeat")
    _job(conn, "no-candidate", candidate=None)  # type: ignore[arg-type]
    _evidence(conn, "pass", 1, 1)
    _evidence(conn, "fail", 2, 0, candidate="other", fingerprint="other-family")
    conn.execute("INSERT INTO operator_job_oos_bindings VALUES ('repeat', 1, 1, 1)")
    summary = read_operator_job_outcomes(conn).summary
    assert (summary.verified_evaluations_total, summary.oos_passed, summary.oos_failed) == (2, 1, 1)
    assert (
        summary.unknown_jobs, summary.oos_pass_percent, summary.oos_failed_percent,
    ) == (2, 50.0, 50.0)
    assert (
        summary.distinct_candidates, summary.distinct_families, summary.unknown_family_jobs,
    ) == (3, 2, 2)
    assert summary.evaluation_unit == "database_local_oos_evaluation"
    assert summary.family_is_economic_independence is False
    empty = read_operator_job_outcomes(
        conn, filters=OutcomeFilters(candidate_public_id="none")
    ).summary
    assert (
        empty.execution_jobs_total, empty.verified_evaluations_total, empty.oos_pass_percent,
    ) == (0, 0, None)



def test_select_only_one_query_and_unrelated_error_propagates() -> None:
    conn = _conn()
    _job(conn, "job")
    statements: list[str] = []
    conn.set_trace_callback(statements.append)
    denied = {sqlite3.SQLITE_INSERT, sqlite3.SQLITE_UPDATE, sqlite3.SQLITE_DELETE,
              sqlite3.SQLITE_TRANSACTION, sqlite3.SQLITE_PRAGMA}
    def authorizer(action: int, *_args: object) -> int:
        return sqlite3.SQLITE_DENY if action in denied else sqlite3.SQLITE_OK

    conn.set_authorizer(authorizer)
    read_operator_job_outcomes(conn)
    assert len(statements) == 1 and statements[0].lstrip().upper().startswith("WITH")

    class Locked:
        def execute(self, *_args: object) -> object:
            raise sqlite3.OperationalError("database is locked")

    with pytest.raises(sqlite3.OperationalError, match="database is locked"):
        read_operator_job_outcomes(Locked())  # type: ignore[arg-type]
