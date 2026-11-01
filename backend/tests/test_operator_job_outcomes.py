"""Behavioral coverage for the narrow persisted operator-job outcome projection."""
# ruff: noqa: E501

from __future__ import annotations

import json
import sqlite3
from dataclasses import replace

from rtb.operator_jobs.outcomes import (
    ExecutionOutcome,
    JoinedOosEvidence,
    OperatorJobOutcome,
    ResearchOutcome,
    interpret_joined_operator_job_outcome,
    interpret_operator_job_outcome,
)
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
        CREATE TABLE campaigns (id INTEGER PRIMARY KEY, campaign_id TEXT);
        CREATE TABLE candidates (
            id INTEGER PRIMARY KEY, campaign_id INTEGER, candidate_id TEXT, state TEXT
        );
        CREATE TABLE oos_results (
            id INTEGER PRIMARY KEY, campaign_id INTEGER, candidate_id INTEGER, passed INTEGER,
            metrics_json TEXT
        );
        CREATE TABLE operator_job_oos_bindings (
            operator_job_id TEXT PRIMARY KEY, campaign_id INTEGER, candidate_id INTEGER,
            oos_result_id INTEGER UNIQUE
        );
        """
    )
    return conn


def _job(
    conn: sqlite3.Connection, *, job_id: str, state: str = "succeeded", job_kind: str = "drive",
    campaign: str | None = "campaign", candidate: str | None = "candidate",
    launcher_kind: object = "APPROVED",
) -> None:
    stdout = json.dumps({"kind": launcher_kind, "exit_code": 0, "candidate_id": "candidate"})
    conn.execute(
        "INSERT INTO operator_jobs VALUES (?,?,?,?,?,?,?,?,?,?,?)",
        (job_id, job_kind, state, campaign, candidate, "created", "finished", 0, stdout,
         "", None),
    )


def _outcome(conn: sqlite3.Connection, job_id: str) -> dict[str, object]:
    return operator_job_progress_projection(conn, job_id)["outcome"]  # type: ignore[return-value]


def _bind_oos(conn: sqlite3.Connection, job_id: str, *, passed: int) -> None:
    conn.execute("INSERT INTO campaigns VALUES (1, 'campaign')")
    conn.execute("INSERT INTO candidates VALUES (2, 1, 'candidate', 'OPTIMIZED')")
    conn.execute("INSERT INTO oos_results VALUES (3, 1, 2, ?, NULL)", (passed,))
    conn.execute("INSERT INTO operator_job_oos_bindings VALUES (?, 1, 2, 3)", (job_id,))


def test_bound_oos_result_maps_pass_and_fail_without_execution_inference() -> None:
    for job_id, passed, expected in (
        ("passed", 1, "oos_passed"), ("failed", 0, "oos_failed"),
    ):
        conn = _conn()
        _job(conn, job_id=job_id, state="lost")
        _bind_oos(conn, job_id, passed=passed)

        assert _outcome(conn, job_id) == {
            "execution": "lost", "research": expected, "stage": "out_of_sample",
            "reason": "bound_oos_result", "evaluation_identity": {"kind": "oos_result", "id": 3},
        }


def test_bound_oos_outcomes_expose_stable_database_local_evaluation_identity() -> None:
    conn = _conn()
    _job(conn, job_id="passed")
    _bind_oos(conn, "passed", passed=1)
    _job(conn, job_id="failed", campaign="campaign-2", candidate="candidate-2")
    conn.execute("INSERT INTO campaigns VALUES (4, 'campaign-2')")
    conn.execute("INSERT INTO candidates VALUES (5, 4, 'candidate-2', 'OPTIMIZED')")
    conn.execute("INSERT INTO oos_results VALUES (6, 4, 5, 0, NULL)")
    conn.execute("INSERT INTO operator_job_oos_bindings VALUES ('failed', 4, 5, 6)")
    _job(conn, job_id="historical")

    passed = _outcome(conn, "passed")
    failed = _outcome(conn, "failed")

    assert passed["evaluation_identity"] == {"kind": "oos_result", "id": 3}
    assert _outcome(conn, "passed")["evaluation_identity"] == passed["evaluation_identity"]
    assert failed["evaluation_identity"] == {"kind": "oos_result", "id": 6}
    assert failed["evaluation_identity"] != passed["evaluation_identity"]
    assert _outcome(conn, "historical")["evaluation_identity"] is None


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
        "integer",
    ):
        assert _outcome(conn, job_id) == {
            "execution": "completed", "research": "unknown", "stage": None,
            "reason": "no_supervised_oos_binding", "evaluation_identity": None,
        }
    assert _outcome(conn, "missing-campaign") == {
        "execution": "completed", "research": "unknown", "stage": None,
        "reason": "missing_job_subject", "evaluation_identity": None,
    }


def test_candidate_terminal_state_does_not_reinterpret_bound_oos_decision() -> None:
    conn = _conn()
    _job(conn, job_id="passed")
    _bind_oos(conn, "passed", passed=1)
    conn.execute("UPDATE candidates SET state='APPROVED_FOR_DEMO' WHERE id=2")

    assert _outcome(conn, "passed")["research"] == "oos_passed"
    assert _outcome(conn, "passed")["stage"] == "out_of_sample"
    assert _outcome(conn, "passed")["evaluation_identity"] == {"kind": "oos_result", "id": 3}


def test_stdout_exit_and_timestamp_do_not_change_bound_research_classification() -> None:
    conn = _conn()
    _job(conn, job_id="bound", state="queued")
    _bind_oos(conn, "bound", passed=0)
    before = _outcome(conn, "bound")
    conn.execute(
        "UPDATE operator_jobs SET state=?, stdout=?, exit_code=?, "
        "created_at_utc=?, finished_at_utc=? WHERE id='bound'",
        ("lost", '{"kind":"APPROVED"}', 99, "other-created", "other-finished"),
    )
    after = _outcome(conn, "bound")

    assert before["research"] == after["research"] == "oos_failed"
    assert before["stage"] == after["stage"] == "out_of_sample"
    assert before["reason"] == after["reason"] == "bound_oos_result"
    assert before["evaluation_identity"] == after["evaluation_identity"] == {
        "kind": "oos_result", "id": 3,
    }


def test_non_drive_jobs_remain_explicitly_outside_research_interpretation() -> None:
    conn = _conn()
    _job(conn, job_id="export", job_kind="export", state="failed", launcher_kind=[])

    assert _outcome(conn, "export") == {
        "execution": "failed", "research": "unknown", "stage": None,
        "reason": "not_a_drive_job", "evaluation_identity": None,
    }


def test_malformed_oos_evidence_schema_stays_explicitly_unknown() -> None:
    conn = _conn()
    _job(conn, job_id="malformed")
    conn.execute("DROP TABLE operator_job_oos_bindings")
    conn.execute(
        "CREATE TABLE operator_job_oos_bindings (operator_job_id TEXT PRIMARY KEY, "
        "campaign_id INTEGER, oos_result_id INTEGER UNIQUE)"
    )

    assert _outcome(conn, "malformed") == {
        "execution": "completed", "research": "unknown", "stage": None,
        "reason": "oos_binding_schema_unavailable", "evaluation_identity": None,
    }


def test_unrelated_operational_error_still_propagates() -> None:
    class LockedConnection:
        def execute(self, *_args: object) -> object:
            raise sqlite3.OperationalError("database is locked")

    try:
        interpret_operator_job_outcome(
            LockedConnection(),  # type: ignore[arg-type]
            job_id="job", kind="drive", state="succeeded", exit_code=0, stdout="",
            candidate_id="candidate", campaign_id="campaign",
        )
    except sqlite3.OperationalError as error:
        assert str(error) == "database is locked"
    else:
        raise AssertionError("unrelated OperationalError was swallowed")


def test_legacy_schema_and_unbound_direct_cli_stay_unknown() -> None:
    legacy = sqlite3.connect(":memory:")
    legacy.executescript(
        "CREATE TABLE operator_jobs (id TEXT, kind TEXT, state TEXT, campaign_public_id TEXT, "
        "candidate_public_id TEXT, created_at_utc TEXT, finished_at_utc TEXT, exit_code INTEGER); "
        "CREATE TABLE operator_job_progress (job_id TEXT, sequence INTEGER, phase TEXT, "
        "completed_units INTEGER, total_units INTEGER, unit TEXT, recorded_at_utc TEXT);"
    )
    legacy.execute(
        "INSERT INTO operator_jobs VALUES ('legacy','drive','succeeded','c','d','now',NULL,0)"
    )
    direct = _conn()
    _job(direct, job_id="direct")

    assert _outcome(legacy, "legacy")["reason"] == "oos_binding_unavailable_legacy_schema"
    assert _outcome(legacy, "legacy")["evaluation_identity"] is None
    assert _outcome(direct, "direct")["reason"] == "no_supervised_oos_binding"
    assert _outcome(direct, "direct")["evaluation_identity"] is None


def test_tampered_binding_subject_result_and_multiplicity_fail_closed() -> None:
    cases = (
        ("missing", "DELETE FROM oos_results", "oos_result_missing"),
        ("subject", "UPDATE candidates SET campaign_id=9", "oos_binding_subject_mismatch"),
        ("invalid", "UPDATE oos_results SET passed='yes'", "oos_result_invalid"),
    )
    for job_id, tamper, reason in cases:
        conn = _conn()
        _job(conn, job_id=job_id)
        _bind_oos(conn, job_id, passed=1)
        conn.execute(tamper)
        assert _outcome(conn, job_id) == {
            "execution": "completed", "research": "unknown", "stage": None, "reason": reason,
            "evaluation_identity": None,
        }

    conn = _conn()
    _job(conn, job_id="conflict")
    _bind_oos(conn, "conflict", passed=1)
    conn.execute("DROP TABLE operator_job_oos_bindings")
    conn.execute(
        "CREATE TABLE operator_job_oos_bindings (operator_job_id TEXT, campaign_id INTEGER, "
        "candidate_id INTEGER, oos_result_id INTEGER)"
    )
    conn.executemany(
        "INSERT INTO operator_job_oos_bindings VALUES ('conflict', 1, 2, 3)", [(), ()]
    )
    assert _outcome(conn, "conflict")["reason"] == "conflicting_oos_bindings"


def test_positive_inconclusive_bound_result_is_distinct_from_rejection() -> None:
    evidence = JoinedOosEvidence(
        binding_campaign_id=1, binding_candidate_id=2, binding_oos_result_id=3,
        oos_result_id=3, oos_campaign_id=1, oos_candidate_id=2, passed=0,
        public_campaign_id="campaign", public_candidate_id="candidate", candidate_campaign_id=1,
        metrics_json='{"oos_promotion":{"verdict":"POSITIVE_INCONCLUSIVE"}}',
    )
    result = interpret_joined_operator_job_outcome(
        kind="drive", state="failed", candidate_id="candidate", campaign_id="campaign",
        evidence_rows=(evidence,),
    )
    assert result.research == "oos_positive_inconclusive"
    assert result.evaluation_identity.id == 3


def test_bound_oos_projection_is_select_only() -> None:
    conn = _conn()
    _job(conn, job_id="bound")
    _bind_oos(conn, "bound", passed=1)
    writes: list[int] = []

    def authorizer(action: int, *_args: object) -> int:
        writes.append(action)
        return sqlite3.SQLITE_DENY if action in {
            sqlite3.SQLITE_INSERT, sqlite3.SQLITE_UPDATE, sqlite3.SQLITE_DELETE,
            sqlite3.SQLITE_TRANSACTION, sqlite3.SQLITE_PRAGMA,
        } else sqlite3.SQLITE_OK

    conn.set_authorizer(authorizer)
    assert _outcome(conn, "bound")["research"] == "oos_passed"
    assert not set(writes) & {
        sqlite3.SQLITE_INSERT, sqlite3.SQLITE_UPDATE, sqlite3.SQLITE_DELETE,
        sqlite3.SQLITE_TRANSACTION, sqlite3.SQLITE_PRAGMA,
    }


def test_typed_joined_evidence_interpreter_is_pure_and_fails_closed() -> None:
    evidence = JoinedOosEvidence(
        binding_campaign_id=1, binding_candidate_id=2, binding_oos_result_id=3,
        oos_result_id=3, oos_campaign_id=1, oos_candidate_id=2, passed=1,
        public_campaign_id="campaign", public_candidate_id="candidate", candidate_campaign_id=1,
    )
    def interpret(rows, reason=None):
        return interpret_joined_operator_job_outcome(
            kind="drive", state="succeeded", candidate_id="candidate", campaign_id="campaign",
            evidence_rows=rows, schema_reason=reason,
        )
    passed = interpret((evidence,))
    assert passed.to_dict() == {
        "execution": "completed", "research": "oos_passed", "stage": "out_of_sample",
        "reason": "bound_oos_result", "evaluation_identity": {"kind": "oos_result", "id": 3},
    }
    assert interpret(()).reason == "no_supervised_oos_binding"
    assert interpret((evidence, evidence)).reason == "conflicting_oos_bindings"
    for mismatch in (
        {"binding_campaign_id": 9}, {"binding_candidate_id": 9},
        {"binding_oos_result_id": 9}, {"oos_campaign_id": 9},
        {"oos_candidate_id": 9}, {"public_campaign_id": "other"},
        {"public_candidate_id": "other"}, {"candidate_campaign_id": 9},
    ):
        assert interpret((replace(evidence, **mismatch),)).reason == "oos_binding_subject_mismatch"
    for invalid in (
        {"binding_oos_result_id": 0, "oos_result_id": 0}, {"passed": 2},
    ):
        assert interpret((replace(evidence, **invalid),)).reason == "oos_result_invalid"
    assert interpret((evidence,), "oos_binding_unavailable_legacy_schema").reason == (
        "oos_binding_unavailable_legacy_schema"
    )


def test_native_inconclusive_requires_exact_terminal_document_and_subject() -> None:
    conn = _conn()
    document = json.dumps({
        "kind": "INCONCLUSIVE", "exit_code": 4, "candidate_id": "candidate",
        "campaign_id": "campaign", "failure": "insufficient_real_tick_history",
    })
    conn.execute(
        "INSERT INTO operator_jobs VALUES (?,?,?,?,?,?,?,?,?,?,?)",
        ("native", "drive", "failed", "campaign", "candidate", "created", "finished", 4,
         document, "", None),
    )
    expected = {
        "execution": "failed", "research": "insufficient_evidence", "stage": "native_pipeline",
        "reason": "insufficient_real_tick_history", "evaluation_identity": None,
    }
    assert _outcome(conn, "native") == expected
    for field, value in (
        ("stdout", "not-json"), ("exit_code", 1), ("state", "succeeded"),
        ("campaign_public_id", "other"), ("candidate_public_id", "other"),
    ):
        conn.execute(f"UPDATE operator_jobs SET {field}=? WHERE id='native'", (value,))
        assert _outcome(conn, "native")["research"] == "unknown"
        conn.execute(
            f"UPDATE operator_jobs SET {field}=? WHERE id='native'",
            (document if field == "stdout" else 4 if field == "exit_code" else "failed" if field == "state" else "campaign" if field == "campaign_public_id" else "candidate",),
        )
    for invalid in (
        {"kind": "FAILED", "exit_code": 4, "candidate_id": "candidate", "campaign_id": "campaign", "failure": "x"},
        {"kind": "INCONCLUSIVE", "exit_code": 3, "candidate_id": "candidate", "campaign_id": "campaign", "failure": "x"},
        {"kind": "INCONCLUSIVE", "exit_code": 4, "candidate_id": "other", "campaign_id": "campaign", "failure": "x"},
        {"kind": "INCONCLUSIVE", "exit_code": 4, "candidate_id": "candidate", "campaign_id": "campaign", "failure": ""},
        {"kind": "INCONCLUSIVE", "exit_code": 4, "candidate_id": "candidate", "campaign_id": "campaign", "detail": "not canonical"},
    ):
        conn.execute("UPDATE operator_jobs SET stdout=? WHERE id='native'", (json.dumps(invalid),))
        assert _outcome(conn, "native")["research"] == "unknown"


def test_execution_mapping_and_outcome_dict_shape_remain_stable() -> None:
    conn = _conn()
    for job_id, state, execution in (
        ("active", "queued", "active"), ("complete", "refused", "completed"),
        ("failed", "failed", "failed"), ("lost", "lost", "lost"), ("unknown", "other", "unknown"),
    ):
        _job(conn, job_id=job_id, state=state)
        assert _outcome(conn, job_id)["execution"] == execution

    assert OperatorJobOutcome(
        ExecutionOutcome.COMPLETED, ResearchOutcome.OOS_PASSED, "out_of_sample", "bound_oos_result"
    ).to_dict() == {
        "execution": "completed", "research": "oos_passed", "stage": "out_of_sample",
        "reason": "bound_oos_result", "evaluation_identity": None,
    }
