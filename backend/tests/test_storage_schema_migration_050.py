"""Migration 050 scopes staged promotion content to its candidate lineage."""

from __future__ import annotations

import json
import sqlite3

import pytest

from rtb.storage import schema
from rtb.storage.evidence import StagedOptimizationRepository


def _seed_candidate(conn: sqlite3.Connection, *, campaign: str, candidate: str, symbol: str) -> int:
    limits = json.dumps(
        {
            "max_candidates": 10,
            "max_generations": 10,
            "max_optimization_passes": 10,
            "max_campaign_runtime_seconds": 1000,
            "max_parameter_count": 10,
            "max_strategy_complexity_score": 10,
        },
        separators=(",", ":"),
    )
    campaign_id = conn.execute(
        "INSERT INTO campaigns (campaign_id,spec_json,limits_json,train_start_utc,"
        "train_end_utc,validation_start_utc,validation_end_utc,oos_start_utc,"
        "oos_end_utc,state,created_at_utc) VALUES (?,?,?,'2025-01-01','2025-01-02',"
        "'2025-01-02','2025-01-03','2025-01-03','2025-01-04','ACTIVE','now') RETURNING id",
        (campaign, json.dumps({"symbol": symbol}), limits),
    ).fetchone()[0]
    profile = conn.execute(
        "INSERT INTO tester_execution_profiles "
        "(schema_version,model,profile_json,profile_sha256,recorded_at_utc) "
        "VALUES (2,4,'{}',?,'now') RETURNING id",
        (symbol.lower().ljust(64, "0")[:64],),
    ).fetchone()[0]
    conn.execute(
        "INSERT INTO campaign_execution_profiles (campaign_id,profile_id,recorded_at_utc) "
        "VALUES (?,?,'now')",
        (campaign_id, profile),
    )
    return conn.execute(
        "INSERT INTO candidates (campaign_id,candidate_id,state,params_json,generation,"
        "optimization_passes,parameter_count,complexity_score,created_at_utc) "
        "VALUES (?,?,'IDEA','{}',1,0,1,1,'now') RETURNING id",
        (campaign_id, candidate),
    ).fetchone()[0]


def _plan(candidate_id: int) -> str:
    return json.dumps({"candidate_id": candidate_id, "points": []}, separators=(",", ":"))


def test_v50_scopes_identical_promotion_content_and_preserves_authority() -> None:
    conn = sqlite3.connect(":memory:")
    conn.execute("PRAGMA foreign_keys = ON")
    schema.apply_migrations(conn, target_version=49)
    first = _seed_candidate(conn, campaign="campaign-a", candidate="candidate-a", symbol="EURUSD")
    second = _seed_candidate(conn, campaign="campaign-b", candidate="candidate-b", symbol="XAUUSD")
    repository = StagedOptimizationRepository(conn)
    first_plan = repository.append_plan(first, _plan(first), "before")
    shared_root, shared_promotion = "a" * 64, "b" * 64
    repository.append_promotion(
        first,
        first_plan.plan_sha256,
        shared_root,
        "{}",
        '{"shortlist":[]}',
        shared_promotion,
        "before",
    )
    conn.execute(
        "INSERT INTO staged_attempt_dispatches VALUES (?,?,?,?,?,?,?,?,?,?)",
        (
            "c" * 64,
            first,
            first_plan.plan_sha256,
            "SCREENING_MODEL1_M1_OHLC",
            0,
            1,
            "{}",
            "d" * 64,
            1,
            "before",
        ),
    )
    conn.execute(
        "INSERT INTO staged_attempt_claims VALUES (?,?,?,?)",
        ("c" * 64, "e" * 64, "{}", "before"),
    )
    conn.execute(
        "INSERT INTO staged_attempt_outcomes VALUES (?,?,?,?,?,?,?)",
        ("c" * 64, "PASS", "{}", "f" * 64, "{}", "g" * 64, "before"),
    )
    conn.execute(
        "INSERT INTO staged_decisive_results VALUES (?,?,?,?,?,?)",
        (first, shared_promotion, "h" * 64, "{}", "i" * 64, "before"),
    )
    conn.commit()

    assert schema.apply_migrations(conn) == schema.latest_version()
    assert conn.execute(
        "SELECT plan_sha256,screening_root_sha256,promotion_sha256 FROM staged_promotions"
    ).fetchone() == (first_plan.plan_sha256, shared_root, shared_promotion)
    assert conn.execute("SELECT receipt_sha256 FROM staged_attempt_outcomes").fetchone() == (
        "g" * 64,
    )
    assert conn.execute("SELECT promotion_sha256 FROM staged_decisive_results").fetchone() == (
        shared_promotion,
    )

    second_plan = repository.append_plan(second, _plan(second), "after")
    repository.append_promotion(
        second,
        second_plan.plan_sha256,
        shared_root,
        "{}",
        '{"shortlist":[]}',
        shared_promotion,
        "after",
    )
    repository.append_promotion(
        second,
        second_plan.plan_sha256,
        shared_root,
        "{}",
        '{"shortlist":[]}',
        shared_promotion,
        "replay",
    )
    assert conn.execute("SELECT COUNT(*) FROM staged_promotions").fetchone() == (2,)
    with pytest.raises(ValueError, match="immutable"):
        repository.append_promotion(
            second,
            second_plan.plan_sha256,
            "j" * 64,
            "{}",
            '{"shortlist":[]}',
            shared_promotion,
            "conflict",
        )
    with pytest.raises(sqlite3.IntegrityError, match="append-only"):
        conn.execute("UPDATE staged_promotions SET policy_json='{}' WHERE candidate_id=?", (first,))
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            "INSERT INTO staged_decisive_results VALUES (?,?,?,?,?,?)",
            (second, "k" * 64, "l" * 64, "{}", "m" * 64, "after"),
        )
    assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
