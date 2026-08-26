from __future__ import annotations

import hashlib
import json
import sqlite3
import threading

import pytest

from rtb.storage import schema
from rtb.storage.evidence import StagedOptimizationRepository


def _sha(payload: str) -> str:
    return hashlib.sha256(payload.encode()).hexdigest()


def _candidate(conn: sqlite3.Connection, *, profiled: bool) -> int:
    campaign = conn.execute(
        "INSERT INTO campaigns "
        "(campaign_id,spec_json,limits_json,train_start_utc,train_end_utc,"
        "validation_start_utc,validation_end_utc,oos_start_utc,oos_end_utc,state,created_at_utc) "
        "VALUES (?,?,?,?,?,?,?,?,?,'ACTIVE','now') RETURNING id",
        (
            f"campaign-{profiled}", "{}", '{"max_candidates":10}',
            "2024-01-01", "2024-02-01", "2024-02-01", "2024-03-01",
            "2024-03-01", "2024-04-01",
        ),
    ).fetchone()[0]
    candidate = conn.execute(
        "INSERT INTO candidates "
        "(campaign_id,candidate_id,state,params_json,generation,optimization_passes,"
        "parameter_count,complexity_score,created_at_utc) "
        "VALUES (?,'candidate-'||?, 'IDEA','{}',1,0,1,1.0,'now') RETURNING id",
        (campaign, campaign),
    ).fetchone()[0]
    if profiled:
        profile_json = '{"model":4,"schema_version":2}'
        profile = conn.execute(
            "INSERT INTO tester_execution_profiles "
            "(schema_version,model,profile_json,profile_sha256,recorded_at_utc) "
            "VALUES (2,4,?,?, 'now') RETURNING id",
            (profile_json, _sha(profile_json)),
        ).fetchone()[0]
        conn.execute(
            "INSERT INTO campaign_execution_profiles "
            "(campaign_id,profile_id,recorded_at_utc) VALUES (?,?,'now')",
            (campaign, profile),
        )
    return candidate


def _plan(conn: sqlite3.Connection, candidate: int) -> tuple[str, str]:
    payload = json.dumps({"candidate_id": candidate, "schema_version": 2}, separators=(",", ":"))
    digest = _sha(payload)
    conn.execute(
        "INSERT INTO staged_optimization_plans "
        "(candidate_id,plan_json,plan_sha256,recorded_at_utc) VALUES (?,?,?,'now')",
        (candidate, payload, digest),
    )
    return payload, digest


def test_migration_043_is_additive_and_refuses_legacy_impersonation() -> None:
    conn = sqlite3.connect(":memory:")
    conn.execute("PRAGMA foreign_keys=ON")
    assert schema.apply_migrations(conn, target_version=42) == 42
    legacy = _candidate(conn, profiled=False)
    profiled = _candidate(conn, profiled=True)
    conn.commit()

    assert schema.apply_migrations(conn, target_version=43) == 43
    tables = {
        row[0]
        for row in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name LIKE 'staged_%'"
        )
    }
    assert tables == {
        "staged_optimization_plans", "staged_attempt_dispatches", "staged_attempt_claims",
        "staged_attempt_outcomes", "staged_attempt_recoveries", "staged_promotions",
        "staged_decisive_results",
    }
    payload = json.dumps({"candidate_id": legacy, "schema_version": 2}, separators=(",", ":"))
    with pytest.raises(sqlite3.IntegrityError, match="profile-bound"):
        conn.execute(
            "INSERT INTO staged_optimization_plans "
            "(candidate_id,plan_json,plan_sha256,recorded_at_utc) VALUES (?,?,?,'now')",
            (legacy, payload, _sha(payload)),
        )
    _plan(conn, profiled)


def test_staged_authorities_are_append_only_and_recovery_is_explicit() -> None:
    conn = sqlite3.connect(":memory:")
    conn.execute("PRAGMA foreign_keys=ON")
    schema.apply_migrations(conn)
    candidate = _candidate(conn, profiled=True)
    _, plan_sha = _plan(conn, candidate)
    dispatch_id = "d" * 64
    identity = '{"point":0}'
    conn.execute(
        "INSERT INTO staged_attempt_dispatches "
        "(dispatch_id,candidate_id,plan_sha256,stage,point_ordinal,attempt_ordinal,"
        "identity_json,identity_sha256,search_cost_charge,dispatched_at_utc) "
        "VALUES (?,?,?,'SCREENING_MODEL1_M1_OHLC',0,1,?,?,1,'now')",
        (dispatch_id, candidate, plan_sha, identity, _sha(identity)),
    )
    with pytest.raises(sqlite3.IntegrityError, match="claim"):
        conn.execute(
            "INSERT INTO staged_attempt_outcomes "
            "(dispatch_id,status,outcome_json,outcome_sha256,recorded_at_utc) "
            "VALUES (?,'PASS','{}',?,'now')",
            (dispatch_id, _sha("{}")),
        )
    claim = "c" * 64
    conn.execute(
        "INSERT INTO staged_attempt_claims "
        "(dispatch_id,claim_token,owner_json,claimed_at_utc) VALUES (?,?, '{}','now')",
        (dispatch_id, claim),
    )
    with pytest.raises(sqlite3.IntegrityError, match="append-only"):
        conn.execute(
            "UPDATE staged_attempt_claims SET owner_json='[]' WHERE dispatch_id=?",
            (dispatch_id,),
        )
    with pytest.raises(sqlite3.IntegrityError, match="replacement"):
        conn.execute(
            "INSERT INTO staged_attempt_recoveries "
            "(dispatch_id,ordinal,kind,payload_json,payload_sha256,recorded_at_utc) "
            "VALUES (?,1,'ABANDONED','{}',?,'now')",
            (dispatch_id, _sha("{}")),
        )
    conn.execute(
        "INSERT INTO staged_attempt_recoveries "
        "(dispatch_id,ordinal,kind,payload_json,payload_sha256,recorded_at_utc) "
        "VALUES (?,1,'SEALED','{}',?,'now')",
        (dispatch_id, _sha("{}")),
    )
    conn.execute(
        "INSERT INTO staged_attempt_outcomes "
        "(dispatch_id,status,outcome_json,outcome_sha256,receipt_json,receipt_sha256,"
        "recorded_at_utc) VALUES (?,'PASS','{}',?,'{}',?,'now')",
        (dispatch_id, _sha("{}"), _sha("{}")),
    )
    for table in ("staged_attempt_dispatches", "staged_attempt_outcomes"):
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            conn.execute(f"DELETE FROM {table}")


def test_migration_043_reopens_and_concurrent_migrators_converge(tmp_path) -> None:
    path = tmp_path / "staged.db"
    conn = sqlite3.connect(path)
    schema.apply_migrations(conn, target_version=42)
    conn.close()
    versions: list[int] = []

    def migrate() -> None:
        local = sqlite3.connect(path, timeout=30)
        versions.append(schema.apply_migrations(local))
        local.close()

    threads = [threading.Thread(target=migrate) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    reopened = sqlite3.connect(path)
    assert versions == [schema.latest_version(), schema.latest_version()]
    assert reopened.execute("PRAGMA user_version").fetchone()[0] == schema.latest_version()
    assert reopened.execute(
        "SELECT count(*) FROM schema_migrations WHERE version=43"
    ).fetchone()[0] == 1


def test_staged_repository_rehashes_authorities_and_exposes_ambiguous_claim() -> None:
    conn = sqlite3.connect(":memory:")
    conn.execute("PRAGMA foreign_keys=ON")
    schema.apply_migrations(conn)
    candidate = _candidate(conn, profiled=True)
    repository = StagedOptimizationRepository(conn)
    plan = repository.append_plan(
        candidate,
        '{"points":["{\\"p\\":1}"],"promotion_policy":{},"schema_version":2}',
        "now",
    )
    assert repository.append_plan(candidate, plan.plan_json, "later") == plan
    with pytest.raises(ValueError, match="immutable"):
        repository.append_plan(candidate, '{"schema_version":3}', "later")
    dispatch = repository.dispatch(
        candidate, plan.plan_sha256, "SCREENING_MODEL1_M1_OHLC", 0, 1,
        '{"parameters":{"p":1}}', "now",
    )
    repository.claim(dispatch.dispatch_id, "c" * 64, '{"pid":1}', "now")
    assert repository.claimed_uncommitted(dispatch.dispatch_id)
    repository.commit_outcome(
        dispatch.dispatch_id, "INCONCLUSIVE", '{"reason":"failed"}', "now"
    )
    assert not repository.claimed_uncommitted(dispatch.dispatch_id)
    assert repository.list_dispatches(candidate) == (dispatch,)
