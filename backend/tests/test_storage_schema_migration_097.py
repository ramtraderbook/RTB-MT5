"""Migration 097: CANDIDATE_POSITIVE_INCONCLUSIVE widens the candidates CHECK in place.

The candidates table is never rebuilt: it has 38 inbound foreign keys, one of
them ON DELETE CASCADE, so these tests pin that every other schema object, row,
rowid and foreign-key target survives the upgrade byte for byte, and that the
new state is reachable only through a POSITIVE_INCONCLUSIVE OOS result.
"""

from __future__ import annotations

import json
import sqlite3

import pytest

from rtb.storage import db
from rtb.storage.schema import apply_migrations, latest_version

_NEW = "CANDIDATE_POSITIVE_INCONCLUSIVE"


def _campaign_and_candidate(conn: sqlite3.Connection, *, state: str = "OPTIMIZED") -> None:
    conn.execute(
        "INSERT INTO campaigns (id,campaign_id,spec_json,limits_json,train_start_utc,"
        "train_end_utc,validation_start_utc,validation_end_utc,oos_start_utc,oos_end_utc,"
        "created_at_utc) VALUES (1,'campaign','{}','{\"max_candidates\":100}',"
        "'a','b','c','d','e','f','now')"
    )
    conn.execute(
        "INSERT INTO candidates (id,campaign_id,candidate_id,params_json,generation,"
        "parameter_count,complexity_score,created_at_utc) "
        "VALUES (42,1,'candidate','{}',1,1,1.0,'now')"
    )
    if state == "OPTIMIZED":
        conn.execute("UPDATE candidates SET state='BACKTESTED' WHERE id=42")
        conn.execute(
            "INSERT INTO optimization_results (candidate_id, pass_number, base_params_json, "
            "grid_points_json, grid_metrics_json, scores_json, objective_name, best_index, "
            "best_params_json, best_score, evaluation_from_utc, evaluation_to_utc, passed, "
            "recorded_at_utc) VALUES (42, 1, '{}', '[]', '[]', '[]', "
            "'net_profit_over_max_drawdown', 0, '{}', 1.0, '2020-01-01', '2020-06-30', 1, "
            "'2020-01-01T00:00:00Z')"
        )
        conn.execute("UPDATE candidates SET state='OPTIMIZED' WHERE id=42")


_V4_PIN = (
    '{"maximum_drawdown_pct":20.0,"maximum_is_degradation":0.5,'
    '"maximum_profit_concentration":0.5,"minimum_normal_approximation_count":5,'
    '"minimum_profitable_subperiod_fraction":0.6,"minimum_stressed_net_expectancy":0.0,'
    '"version":4}'
)


def _pin(conn: sqlite3.Connection, policy_json: str) -> None:
    import hashlib

    conn.execute(
        "INSERT INTO campaign_oos_promotion_policies "
        "(campaign_id,policy_json,policy_sha256,recorded_at_utc) "
        "VALUES (1,?,?,'2020-01-01T00:00:00Z')",
        (policy_json, hashlib.sha256(policy_json.encode("utf-8")).hexdigest()),
    )


def _oos_row(conn: sqlite3.Connection, *, passed: int, verdict: str) -> None:
    metrics = json.dumps({"oos_promotion": {"verdict": verdict}})
    conn.execute(
        "INSERT INTO oos_results (campaign_id,candidate_id,backtest_id,passed,metrics_json,"
        "recorded_at_utc) VALUES (1,42,NULL,?,?,'now')",
        (passed, metrics),
    )


def _children(conn: sqlite3.Connection) -> list[tuple[str, str]]:
    tables = [row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")]
    return sorted(
        (table, fk[2])
        for table in tables
        for fk in conn.execute(f"PRAGMA foreign_key_list('{table}')")
        if fk[2].startswith("candidates")
    )


def _upgraded_from_96() -> tuple[sqlite3.Connection, dict, list, list]:
    conn = sqlite3.connect(":memory:")
    conn.execute("PRAGMA foreign_keys=ON")
    apply_migrations(conn, target_version=96)
    _campaign_and_candidate(conn)
    conn.commit()
    objects = dict(conn.execute(
        "SELECT type||':'||name, sql FROM sqlite_master WHERE name <> 'candidates'"
    ).fetchall())
    rows = conn.execute("SELECT rowid,* FROM candidates").fetchall()
    children = _children(conn)
    apply_migrations(conn)
    return conn, objects, rows, children


def test_upgrade_widens_only_the_candidates_check() -> None:
    conn, objects_before, rows_before, children_before = _upgraded_from_96()
    assert latest_version() == 97
    assert conn.execute("PRAGMA user_version").fetchone()[0] == 97
    assert conn.execute("SELECT rowid,* FROM candidates").fetchall() == rows_before
    objects_after = dict(conn.execute(
        "SELECT type||':'||name, sql FROM sqlite_master WHERE name <> 'candidates'"
    ).fetchall())
    added = set(objects_after) - set(objects_before)
    assert added == {
        "trigger:candidates_positive_inconclusive_requires_result",
        "trigger:candidates_positive_inconclusive_requires_v4_pin",
        "trigger:candidates_no_reopen_after_positive_inconclusive",
    }
    assert {key: objects_after[key] for key in objects_before} == objects_before
    table_sql = conn.execute("SELECT sql FROM sqlite_master WHERE name='candidates'").fetchone()[0]
    assert f"'CANDIDATE_REJECTED','{_NEW}'))," in table_sql
    assert len(children_before) == 38
    assert _children(conn) == children_before
    assert all(parent == "candidates" for _, parent in _children(conn))
    assert conn.execute("PRAGMA integrity_check").fetchone() == ("ok",)
    assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
    assert conn.execute("PRAGMA writable_schema").fetchone() == (0,)


def test_existing_guards_still_refuse_after_upgrade() -> None:
    conn, *_ = _upgraded_from_96()
    with pytest.raises(sqlite3.IntegrityError, match="append-only"):
        conn.execute("DELETE FROM candidates WHERE id=42")
    with pytest.raises(sqlite3.IntegrityError, match="CHECK constraint failed"):
        conn.execute("UPDATE candidates SET state='NOT_A_STATE' WHERE id=42")
    with pytest.raises(sqlite3.IntegrityError, match="passed=1 oos_results"):
        conn.execute("UPDATE candidates SET state='OUT_OF_SAMPLE_PASSED' WHERE id=42")


@pytest.mark.parametrize("fresh", [True, False])
def test_new_state_requires_a_positive_inconclusive_oos_row(fresh: bool) -> None:
    if fresh:
        conn = db.connect(":memory:")
        _campaign_and_candidate(conn)
    else:
        conn, *_ = _upgraded_from_96()
    _pin(conn, _V4_PIN)
    with pytest.raises(sqlite3.IntegrityError, match="POSITIVE_INCONCLUSIVE oos_results"):
        conn.execute(f"UPDATE candidates SET state='{_NEW}' WHERE id=42")
    _oos_row(conn, passed=0, verdict="POSITIVE_INCONCLUSIVE")
    conn.execute(f"UPDATE candidates SET state='{_NEW}' WHERE id=42")
    assert conn.execute("SELECT state FROM candidates WHERE id=42").fetchone() == (_NEW,)
    for target in ("CANDIDATE_REJECTED", "OPTIMIZED", "APPROVED_FOR_DEMO"):
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(f"UPDATE candidates SET state='{target}' WHERE id=42")


@pytest.mark.parametrize("pin", [None, "v3", "none"])
def test_the_new_state_requires_a_v4_professional_pin(pin) -> None:
    conn = db.connect(":memory:")
    _campaign_and_candidate(conn)
    if pin == "v3":
        _pin(conn, _V4_PIN.replace('"version":4', '"version":3'))
    elif pin == "none":
        _pin(conn, '{"name":"none","version":1}')
    _oos_row(conn, passed=0, verdict="POSITIVE_INCONCLUSIVE")
    with pytest.raises(sqlite3.IntegrityError, match="professional OOS promotion v4"):
        conn.execute(f"UPDATE candidates SET state='{_NEW}' WHERE id=42")


def test_a_fail_verdict_row_does_not_admit_the_new_state() -> None:
    conn = db.connect(":memory:")
    _campaign_and_candidate(conn)
    _pin(conn, _V4_PIN)
    _oos_row(conn, passed=0, verdict="FAIL")
    with pytest.raises(sqlite3.IntegrityError, match="POSITIVE_INCONCLUSIVE oos_results"):
        conn.execute(f"UPDATE candidates SET state='{_NEW}' WHERE id=42")
    conn.execute("UPDATE candidates SET state='CANDIDATE_REJECTED' WHERE id=42")
    assert conn.execute("SELECT state FROM candidates WHERE id=42").fetchone() == (
        "CANDIDATE_REJECTED",
    )
