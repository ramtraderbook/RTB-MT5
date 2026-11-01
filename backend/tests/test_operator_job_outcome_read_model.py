"""Behavior coverage for the SELECT-only operator-job outcome batch read model."""
# ruff: noqa: E501

from __future__ import annotations

import sqlite3
from dataclasses import asdict

import pytest

from rtb.operator_jobs.outcome_read_model import OutcomeFilters, read_operator_job_outcomes


def _conn(*, bindings: bool = True, designs: bool = True) -> sqlite3.Connection:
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
          passed INTEGER, metrics_json TEXT);
    """)
    if bindings:
        conn.executescript("""
            CREATE TABLE operator_job_oos_bindings (operator_job_id TEXT, campaign_id INTEGER,
              candidate_id INTEGER, oos_result_id INTEGER);
        """)
    if designs:
        conn.executescript("""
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
    conn.execute("INSERT INTO oos_results VALUES (?,?,?,?,NULL)", (number, number, number, passed))
    conn.execute(
        "INSERT INTO operator_job_oos_bindings VALUES (?,?,?,?)",
        (job_id, number, number, number),
    )
    if fingerprint is not None:
        conn.execute("INSERT INTO strategy_designs VALUES (?,?,?)", (number, number, fingerprint))


def test_positive_inconclusive_is_separate_from_pass_and_fail() -> None:
    conn = _conn()
    for index, (job, passed) in enumerate((("pass", 1), ("fail", 0), ("positive", 0)), 1):
        _job(conn, job, candidate=job)
        conn.execute("INSERT INTO campaigns VALUES (?,?)", (index, "camp"))
        conn.execute("INSERT INTO candidates VALUES (?,?,?)", (index, index, job))
        metrics = '{"oos_promotion":{"verdict":"POSITIVE_INCONCLUSIVE"}}' if job == "positive" else '{}'
        conn.execute("INSERT INTO oos_results VALUES (?,?,?,?,?)", (index, index, index, passed, metrics))
        conn.execute("INSERT INTO operator_job_oos_bindings VALUES (?,?,?,?)", (job, index, index, index))
    page = read_operator_job_outcomes(conn)
    assert {row.job_id: row.research_outcome for row in page.items} == {
        "pass": "oos_passed", "fail": "oos_failed", "positive": "oos_positive_inconclusive",
    }
    assert (page.summary.oos_passed, page.summary.oos_failed, page.summary.oos_positive_inconclusive) == (1, 1, 1)
    assert [row.job_id for row in read_operator_job_outcomes(
        conn, filters=OutcomeFilters(research_outcome="oos_positive_inconclusive")
    ).items] == ["positive"]


def test_bulk_page_limit_summary_and_safe_latest_progress() -> None:
    conn = _conn()
    for number in range(205):
        _job(conn, str(number), state="failed" if number % 2 else "succeeded",
             created=f"2026-01-01T00:{number // 60:02d}:{number % 60:02d}Z")
    conn.executemany(
        "INSERT INTO operator_job_progress VALUES ('204',?,?,?,?,?,?)",
        [(1, "RUN", 0, 2, "units", "old"), (2, "RUN", 2, 2, "units", "new")],
    )
    statements: list[str] = []
    materialized: list[object] = []
    conn.set_trace_callback(statements.append)
    conn.row_factory = lambda _cursor, row: materialized.append(row) or row
    page = read_operator_job_outcomes(conn, limit=2)
    assert len(page.items) == 2 and page.has_more is True
    assert len(statements) == 1
    assert len(materialized) <= 2 + 1 + 1  # page probe, plus one bounded summary row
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


def test_filters_are_independent_and_time_bounds_are_half_open() -> None:
    conn = _conn()
    _job(conn, "state", state="failed", candidate="one", created="2026-01-01T00:00:00Z")
    _job(conn, "candidate", candidate="two", created="2026-01-02T00:00:00Z")
    _job(conn, "kind", kind="export", candidate="three", created="2026-01-03T00:00:00Z")
    _job(conn, "research", candidate="four", created="2026-01-04T00:00:00Z")
    _evidence(conn, "research", 4, 0, candidate="four")
    assert [row.job_id for row in read_operator_job_outcomes(
        conn, filters=OutcomeFilters(state="failed")
    ).items] == ["state"]
    assert [row.job_id for row in read_operator_job_outcomes(
        conn, filters=OutcomeFilters(candidate_public_id="two")
    ).items] == ["candidate"]
    assert [row.job_id for row in read_operator_job_outcomes(
        conn, filters=OutcomeFilters(kind="export")
    ).items] == ["kind"]
    assert [row.job_id for row in read_operator_job_outcomes(
        conn, filters=OutcomeFilters(research_outcome="oos_failed")
    ).items] == ["research"]
    assert [row.job_id for row in read_operator_job_outcomes(
        conn, filters=OutcomeFilters(created_from_utc="2026-01-02T00:00:00Z")
    ).items] == ["research", "kind", "candidate"]
    assert [row.job_id for row in read_operator_job_outcomes(
        conn, filters=OutcomeFilters(created_to_utc="2026-01-03T00:00:00Z")
    ).items] == ["candidate", "state"]


def test_native_insufficient_evidence_is_filterable_but_not_an_oos_evaluation() -> None:
    conn = _conn()
    _job(conn, "native", state="failed")
    conn.execute(
        "UPDATE operator_jobs SET exit_code=4,stdout=? WHERE id='native'",
        ('{"kind":"INCONCLUSIVE","exit_code":4,"candidate_id":"cand","campaign_id":"camp","failure":"no real ticks"}',),
    )
    page = read_operator_job_outcomes(
        conn, filters=OutcomeFilters(research_outcome="insufficient_evidence")
    )
    assert page.items[0].research_outcome == "insufficient_evidence"
    assert page.items[0].research_reason == "no real ticks"
    assert page.items[0].execution_outcome == "failed"
    assert page.summary.verified_evaluations_total == 0
    assert page.summary.oos_passed == page.summary.oos_failed == 0


def test_empty_page_keeps_full_filtered_summary() -> None:
    conn = _conn()
    for number in range(205):
        _job(conn, str(number), created=f"2026-01-01T00:{number // 60:02d}:{number % 60:02d}Z")
    page = read_operator_job_outcomes(
        conn, cursor_created_at_utc="2026-01-01T00:00:00Z", cursor_job_id="0", limit=2,
    )
    assert page.items == () and page.has_more is False and page.next_cursor is None
    assert page.summary.execution_jobs_total == 205


def test_fractional_timestamps_use_chronological_bounds_and_cursor() -> None:
    conn = _conn()
    _job(conn, "whole", created="2026-01-01T00:00:00Z")
    _job(conn, "fraction-a", created="2026-01-01T00:00:00.100000Z")
    _job(conn, "fraction-b", created="2026-01-01T00:00:00.100000Z")
    _job(conn, "next", created="2026-01-01T00:00:01Z")
    bounded = read_operator_job_outcomes(
        conn,
        filters=OutcomeFilters(
            created_from_utc="2026-01-01T00:00:00Z",
            created_to_utc="2026-01-01T00:00:01Z",
        ),
        limit=10,
    )
    assert [row.job_id for row in bounded.items] == ["fraction-b", "fraction-a", "whole"]
    first = read_operator_job_outcomes(conn, limit=1)
    assert first.items[0].job_id == "next" and first.next_cursor is not None
    second = read_operator_job_outcomes(
        conn,
        cursor_created_at_utc=first.next_cursor.created_at_utc,
        cursor_job_id=first.next_cursor.job_id,
        limit=1,
    )
    assert second.items[0].job_id == "fraction-b"


def test_cursor_tie_uses_descending_job_id_without_changing_summary() -> None:
    conn = _conn()
    for job_id in ("a", "b", "c"):
        _job(conn, job_id, created="2026-01-01T00:00:00Z")
    first = read_operator_job_outcomes(conn, limit=1)
    assert [row.job_id for row in first.items] == ["c"]
    assert first.next_cursor is not None
    second = read_operator_job_outcomes(
        conn, cursor_created_at_utc=first.next_cursor.created_at_utc,
        cursor_job_id=first.next_cursor.job_id, limit=1,
    )
    assert [row.job_id for row in second.items] == ["b"]
    assert second.summary == first.summary


@pytest.mark.parametrize("stderr,error", ((None, None), ("", "")))
def test_diagnostic_categories_do_not_expose_raw_values(
    stderr: str | None, error: str | None,
) -> None:
    conn = _conn()
    sentinels = ("STDOUT-SENTINEL", "STDERR-SENTINEL", "ERROR-SENTINEL")
    _job(conn, "reported")
    conn.execute(
        "UPDATE operator_jobs SET stdout=?,stderr=?,error=? WHERE id='reported'", sentinels
    )
    _job(conn, "absent")
    conn.execute("UPDATE operator_jobs SET stderr=?,error=? WHERE id='absent'", (stderr, error))
    rows = {row.job_id: row for row in read_operator_job_outcomes(conn).items}
    reported = rows["reported"]
    assert reported.diagnostic_category == "present"
    assert all(not hasattr(reported, name) for name in ("error", "stderr", "stdout", "message"))
    projected = asdict(reported)
    assert all(sentinel not in repr(reported) for sentinel in sentinels)
    assert all(sentinel not in repr(projected) for sentinel in sentinels)
    assert all(sentinel not in str(tuple(projected.values())) for sentinel in sentinels)
    assert rows["absent"].diagnostic_category == "none"


_MALFORMED_WIRING = (
    ("duplicate_binding", "INSERT INTO operator_job_oos_bindings VALUES ('job', 1, 1, 1)"),
    ("public_campaign", "UPDATE operator_jobs SET campaign_public_id='other'"),
    ("public_candidate", "UPDATE operator_jobs SET candidate_public_id='other'"),
    ("binding_campaign", "UPDATE operator_job_oos_bindings SET campaign_id=9"),
    ("binding_candidate", "UPDATE operator_job_oos_bindings SET candidate_id=9"),
    ("result_campaign", "UPDATE oos_results SET campaign_id=9"),
    ("result_candidate", "UPDATE oos_results SET candidate_id=9"),
    ("candidate_campaign", "UPDATE candidates SET campaign_id=9"),
    ("invalid_passed", "UPDATE oos_results SET passed=2"),
    ("binding_campaign_zero", "UPDATE operator_job_oos_bindings SET campaign_id=0"),
    ("binding_campaign_negative", "UPDATE operator_job_oos_bindings SET campaign_id=-1"),
    ("binding_candidate_zero", "UPDATE operator_job_oos_bindings SET candidate_id=0"),
    ("binding_candidate_negative", "UPDATE operator_job_oos_bindings SET candidate_id=-1"),
)


@pytest.mark.parametrize(("case", "statement"), _MALFORMED_WIRING)
def test_each_malformed_wiring_is_unknown_and_excluded(case: str, statement: str) -> None:
    conn = _conn()
    _job(conn, "job")
    _evidence(conn, "job", 1, 1)
    conn.execute(statement)
    result = read_operator_job_outcomes(conn)
    row = result.items[0]
    assert row.research_outcome == "unknown", case
    assert row.evaluation_identity is None, case
    assert result.summary.verified_evaluations_total == 0, case


@pytest.mark.parametrize("table", ("campaigns", "candidates"))
def test_missing_referenced_subject_is_unknown(table: str) -> None:
    conn = _conn()
    _job(conn, "job")
    _evidence(conn, "job", 1, 1)
    conn.execute(f"DELETE FROM {table} WHERE id=1")
    row = read_operator_job_outcomes(conn).items[0]
    assert row.research_outcome == "unknown"
    assert row.evaluation_identity is None


def test_missing_reference_is_summarized_and_filterable_beyond_page() -> None:
    conn = _conn()
    _job(conn, "valid", created="2026-01-02T00:00:00Z")
    _job(conn, "missing", created="2026-01-01T00:00:00Z")
    _evidence(conn, "valid", 1, 1)
    _evidence(conn, "missing", 2, 0, candidate="other")
    conn.execute("DELETE FROM campaigns WHERE id=2")
    page = read_operator_job_outcomes(conn, limit=1)
    assert [row.job_id for row in page.items] == ["valid"]
    assert (page.summary.verified_evaluations_total, page.summary.unknown_jobs) == (1, 1)
    unknown = read_operator_job_outcomes(
        conn, filters=OutcomeFilters(research_outcome="unknown")
    )
    assert [row.job_id for row in unknown.items] == ["missing"]
    assert unknown.items[0].evaluation_identity is None


@pytest.mark.parametrize("result_id", (0, -1))
def test_nonpositive_oos_result_id_is_observable_then_unknown(result_id: int) -> None:
    """Both linked IDs change solely to retain the SQL join for this invalid identity."""
    conn = _conn()
    _job(conn, "job")
    _evidence(conn, "job", 1, 1)
    conn.execute("UPDATE oos_results SET id=?", (result_id,))
    conn.execute("UPDATE operator_job_oos_bindings SET oos_result_id=?", (result_id,))
    result = read_operator_job_outcomes(conn)
    row = result.items[0]
    assert row.research_outcome == "unknown" and row.evaluation_identity is None
    assert result.summary.verified_evaluations_total == 0


@pytest.mark.parametrize(
    "missing",
    (
        "operator_job_oos_bindings", "oos_results", "campaigns", "candidates", "strategy_designs",
    ),
)
def test_optional_oos_tables_fall_back_without_hiding_core_schema_errors(missing: str) -> None:
    conn = _conn(
        bindings=missing != "operator_job_oos_bindings", designs=missing != "strategy_designs"
    )
    if missing in {"oos_results", "campaigns", "candidates"}:
        conn.execute(f"DROP TABLE {missing}")
    _job(conn, "legacy")
    page = read_operator_job_outcomes(conn)
    assert page.items[0].research_outcome == "unknown"
    assert page.summary.execution_jobs_total == 1


@pytest.mark.parametrize(
    ("table", "column"),
    (
        ("operator_job_oos_bindings", "oos_result_id"), ("oos_results", "passed"),
        ("campaigns", "campaign_id"), ("candidates", "candidate_id"),
        ("strategy_designs", "candidate_id"), ("strategy_designs", "fingerprint"),
    ),
)
def test_optional_oos_columns_fall_back(table: str, column: str) -> None:
    conn = _conn()
    _job(conn, "legacy")
    conn.execute(f"ALTER TABLE {table} DROP COLUMN {column}")
    page = read_operator_job_outcomes(conn)
    assert page.items[0].research_outcome == "unknown"
    assert page.summary.execution_jobs_total == 1


@pytest.mark.parametrize("table", ("operator_jobs", "operator_job_progress"))
def test_missing_core_schema_propagates(table: str) -> None:
    conn = _conn()
    _job(conn, "job")
    conn.execute(f"DROP TABLE {table}")
    with pytest.raises(sqlite3.OperationalError, match=f"no such table: {table}"):
        read_operator_job_outcomes(conn)


@pytest.mark.parametrize("bindings,designs", ((False, True), (True, False), (False, False)))
def test_legacy_optional_schema_fallback_is_select_only_and_unknown(
    bindings: bool, designs: bool,
) -> None:
    conn = _conn(bindings=bindings, designs=designs)
    _job(conn, "legacy")
    statements: list[str] = []
    conn.set_trace_callback(statements.append)
    denied = {sqlite3.SQLITE_INSERT, sqlite3.SQLITE_UPDATE, sqlite3.SQLITE_DELETE,
              sqlite3.SQLITE_TRANSACTION, sqlite3.SQLITE_PRAGMA}

    def authorizer(action: int, *_args: object) -> int:
        return sqlite3.SQLITE_DENY if action in denied else sqlite3.SQLITE_OK

    conn.set_authorizer(authorizer)
    page = read_operator_job_outcomes(conn)
    row = page.items[0]
    assert row.research_outcome == "unknown"
    assert row.research_stage is None and row.evaluation_identity is None
    assert row.research_reason == "oos_binding_unavailable_legacy_schema"
    assert page.summary.execution_jobs_total == 1
    assert page.summary.execution_state_counts["succeeded"] == 1
    assert page.summary.execution_outcome_counts["completed"] == 1
    assert page.summary.unknown_jobs == 1 and page.summary.verified_evaluations_total == 0
    assert page.summary.oos_passed == page.summary.oos_failed == 0
    assert page.summary.oos_pass_percent is None and page.summary.oos_failed_percent is None
    assert page.summary.distinct_candidates == 1
    assert page.summary.distinct_families == 0 and page.summary.unknown_family_jobs == 1
    assert len(statements) == 1 and statements[0].lstrip().upper().startswith("WITH")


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
