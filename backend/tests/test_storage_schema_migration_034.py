from __future__ import annotations

import sqlite3

import pytest

from rtb.storage import schema


def test_v33_upgrades_additively_to_professional_evidence_tables() -> None:
    conn = sqlite3.connect(":memory:")
    schema.apply_migrations(conn, target_version=33)
    before = {
        row[0] for row in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
        )
    }
    schema.apply_migrations(conn, target_version=34)
    after = {
        row[0] for row in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
        )
    }
    assert schema.current_version(conn) == 34
    assert after - before == {
        "tester_execution_receipts",
        "optimization_trials",
        "professional_approval_evidence",
    }


def test_professional_evidence_tables_are_append_only() -> None:
    conn = sqlite3.connect(":memory:")
    conn.execute("PRAGMA foreign_keys=ON")
    schema.apply_migrations(conn)
    limits = (
        '{"max_candidates":2,"max_generations":2,"max_optimization_passes":2,'
        '"max_campaign_runtime_seconds":100,"max_parameter_count":2,'
        '"max_strategy_complexity_score":2}'
    )
    conn.execute(
        "INSERT INTO campaigns (id,campaign_id,spec_json,limits_json,train_start_utc,train_end_utc,"
        "validation_start_utc,validation_end_utc,oos_start_utc,oos_end_utc,created_at_utc) "
        "VALUES (1,'c','{}',?,'1','2','2','3','3','4','now')", (limits,),
    )
    conn.execute(
        "INSERT INTO candidates (id,campaign_id,candidate_id,params_json,generation,"
        "parameter_count,complexity_score,created_at_utc) VALUES (1,1,'x','{}',1,1,1.0,'now')"
    )
    conn.execute(
        "INSERT INTO optimization_trials (candidate_id,pass_number,ordinal,parameters_json,"
        "window_from_utc,window_to_utc,metrics_json,tester_receipt_json,"
        "tester_receipt_sha256,verdict,recorded_at_utc) VALUES (1,1,1,'{}','1','2','{}','{}',"
        "?,'PASS','now')", ("a" * 64,),
    )
    with pytest.raises(sqlite3.IntegrityError, match="write-once"):
        conn.execute("UPDATE optimization_trials SET verdict='FAIL' WHERE id=1")
    with pytest.raises(sqlite3.IntegrityError, match="write-once"):
        conn.execute("DELETE FROM optimization_trials WHERE id=1")
