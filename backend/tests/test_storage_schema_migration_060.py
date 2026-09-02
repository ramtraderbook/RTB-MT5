from __future__ import annotations

import hashlib
import sqlite3
from pathlib import Path

import pytest

from rtb.storage import db
from rtb.storage.schema import apply_migrations, current_version


def _campaign(conn: sqlite3.Connection, campaign_id: str) -> None:
    conn.execute(
        "INSERT INTO campaigns (campaign_id,spec_json,limits_json,train_start_utc,train_end_utc,"
        "validation_start_utc,validation_end_utc,oos_start_utc,oos_end_utc,state,created_at_utc,"
        "screening_opt_in) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
        (
            campaign_id,
            "{}",
            (
                '{"max_candidates":1000,"max_generations":1000,"max_optimization_passes":1000,'
                '"max_campaign_runtime_seconds":10000000,"max_parameter_count":1000,'
                '"max_strategy_complexity_score":1000.0}'
            ),
            "2020-01-01T00:00:00Z",
            "2020-02-01T00:00:00Z",
            "2020-02-01T00:00:00Z",
            "2020-03-01T00:00:00Z",
            "2020-03-01T00:00:00Z",
            "2020-04-01T00:00:00Z",
            "ACTIVE",
            "2020-01-01T00:00:00Z",
            1,
        ),
    )


def _eligible_candidate(conn: sqlite3.Connection, campaign_id: int, candidate_id: str) -> int:
    candidate = conn.execute(
        "INSERT INTO candidates (campaign_id,candidate_id,state,params_json,generation,"
        "parameter_count,complexity_score,created_at_utc) VALUES (?,?,'IDEA','{}',1,1,1.0,?)",
        (campaign_id, candidate_id, "2020-01-01T00:00:00Z"),
    )
    candidate_id = candidate.lastrowid
    conn.execute("UPDATE candidates SET state='BACKTESTED' WHERE id=?", (candidate_id,))
    conn.execute(
        "INSERT INTO optimization_results (candidate_id,pass_number,base_params_json,"
        "grid_points_json,grid_metrics_json,scores_json,objective_name,best_index,"
        "best_params_json,best_score,"
        "evaluation_from_utc,evaluation_to_utc,passed,recorded_at_utc) "
        "VALUES (?,1,'{}','[]','[]','[]','score',0,'{}',1.0,'2020-01-01','2020-01-02',1,?)",
        (candidate_id, "2020-01-01T00:00:00Z"),
    )
    conn.execute("UPDATE candidates SET state='OPTIMIZED' WHERE id=?", (candidate_id,))
    conn.execute(
        "INSERT INTO sensitivity_results (candidate_id,base_params_json,grid_points_json,"
        "grid_metrics_json,robust_point_fraction,baseline_net_profit,evaluation_from_utc,"
        "evaluation_to_utc,passed,recorded_at_utc) "
        "VALUES (?, '{}', '[]', '[]', 1.0, 1.0, '2020-01-01', '2020-01-02', 1, ?)",
        (candidate_id, "2020-01-01T00:00:00Z"),
    )
    conn.execute(
        "INSERT INTO walk_forward_results (candidate_id,fold_windows_json,fold_metrics_json,"
        "profitable_fold_fraction,max_fold_profit_share,passed,provenance_json,provenance_sha256,"
        "recorded_at_utc) VALUES (?, '[]', '[]', 1.0, 1.0, 1, '{}', ?, ?)",
        (candidate_id, hashlib.sha256(b"{}").hexdigest(), "2020-01-01T00:00:00Z"),
    )
    conn.execute(
        "INSERT INTO monte_carlo_results (candidate_id,passed,real_max_drawdown,result_json,"
        "recorded_at_utc) "
        "VALUES (?, 1, 0.0, '{}', ?)",
        (candidate_id, "2020-01-01T00:00:00Z"),
    )
    return candidate_id


def test_migration_060_clean_schema_has_immutable_opt_in_and_screening_table() -> None:
    conn = sqlite3.connect(":memory:")
    apply_migrations(conn, target_version=60)

    assert current_version(conn) == 60
    _campaign(conn, "campaign-clean")
    with pytest.raises(sqlite3.IntegrityError, match="screening opt-in is immutable"):
        conn.execute("UPDATE campaigns SET screening_opt_in=0 WHERE campaign_id='campaign-clean'")
    assert conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name='screening_decisions'"
    ).fetchone() == ("screening_decisions",)


def test_migration_060_requires_json_valid_hash_bound_walk_forward_provenance() -> None:
    conn = sqlite3.connect(":memory:")
    apply_migrations(conn, target_version=60)
    with pytest.raises(sqlite3.IntegrityError, match="walk-forward provenance"):
        conn.execute(
            "INSERT INTO walk_forward_results (candidate_id,fold_windows_json,fold_metrics_json,"
            "profitable_fold_fraction,max_fold_profit_share,passed,recorded_at_utc) "
            "VALUES (1,'[]','[]',1.0,1.0,1,'2020-01-01T00:00:00Z')"
        )
    with pytest.raises(sqlite3.IntegrityError, match="walk-forward provenance"):
        conn.execute(
            "INSERT INTO walk_forward_results (candidate_id,fold_windows_json,fold_metrics_json,"
            "profitable_fold_fraction,max_fold_profit_share,passed,provenance_json,provenance_sha256,"
            "recorded_at_utc) VALUES (1,'[]','[]',1.0,1.0,1,'not-json',?,'2020-01-01T00:00:00Z')",
            (hashlib.sha256(b"not-json").hexdigest(),),
        )
    with pytest.raises(sqlite3.IntegrityError, match="walk-forward provenance"):
        conn.execute(
            "INSERT INTO walk_forward_results (candidate_id,fold_windows_json,fold_metrics_json,"
            "profitable_fold_fraction,max_fold_profit_share,passed,provenance_json,provenance_sha256,"
            "recorded_at_utc) VALUES (1,'[]','[]',1.0,1.0,1,'{}',?,'2020-01-01T00:00:00Z')",
            ("0" * 64,),
        )


def test_migration_060_unregistered_external_connection_fails_closed(tmp_path: Path) -> None:
    database = tmp_path / "screening.sqlite"
    db.connect(database).close()
    external = sqlite3.connect(database)
    try:
        with pytest.raises(sqlite3.OperationalError, match="no such function: rtb_sha256"):
            external.execute(
                "INSERT INTO walk_forward_results "
                "(candidate_id,fold_windows_json,fold_metrics_json,"
                "profitable_fold_fraction,max_fold_profit_share,passed,provenance_json,"
                "provenance_sha256,recorded_at_utc) "
                "VALUES (1,'[]','[]',1.0,1.0,1,'{}',?,'2020-01-01T00:00:00Z')",
                ("0" * 64,),
            )
    finally:
        external.close()


def test_migration_060_screening_ids_are_positive_and_replace_resistant() -> None:
    conn = sqlite3.connect(":memory:")
    apply_migrations(conn, target_version=60)
    _campaign(conn, "campaign-screening-ids")
    campaign_id = conn.execute(
        "SELECT id FROM campaigns WHERE campaign_id='campaign-screening-ids'"
    ).fetchone()[0]
    first = _eligible_candidate(conn, campaign_id, "candidate-screening-first")
    second = _eligible_candidate(conn, campaign_id, "candidate-screening-second")

    conn.execute(
        "INSERT INTO screening_decisions (candidate_id,campaign_id,decision,actor,recorded_at_utc) "
        "VALUES (?,?,'continue','operator','2020-01-01T00:00:00Z')",
        (first, campaign_id),
    )
    decision_id = conn.execute("SELECT id FROM screening_decisions").fetchone()[0]
    assert decision_id > 0
    for bad_id in (0, -1):
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT INTO screening_decisions (id,candidate_id,campaign_id,decision,actor,"
                "recorded_at_utc) "
                "VALUES (?,? ,?,'reject','operator','2020-01-01T00:00:00Z')",
                (bad_id, second, campaign_id),
            )
    with pytest.raises(sqlite3.IntegrityError, match="screening decision identity is write-once"):
        conn.execute(
            "INSERT OR REPLACE INTO screening_decisions "
            "(id,candidate_id,campaign_id,decision,actor,recorded_at_utc) "
            "VALUES (?,?,?,'reject','operator','2020-01-01T00:00:00Z')",
            (decision_id, second, campaign_id),
        )
    assert conn.execute("SELECT candidate_id,decision FROM screening_decisions").fetchall() == [
        (first, "continue")
    ]


def test_migration_060_upgrades_v59_with_default_opt_out_and_write_once_guards() -> None:
    conn = sqlite3.connect(":memory:")
    apply_migrations(conn, target_version=59)
    conn.execute(
        "INSERT INTO campaigns (campaign_id,spec_json,limits_json,train_start_utc,train_end_utc,"
        "validation_start_utc,validation_end_utc,oos_start_utc,oos_end_utc,state,created_at_utc) "
        "VALUES ('campaign-v59','{}','{}','2020-01-01T00:00:00Z','2020-02-01T00:00:00Z',"
        "'2020-02-01T00:00:00Z','2020-03-01T00:00:00Z','2020-03-01T00:00:00Z',"
        "'2020-04-01T00:00:00Z','ACTIVE','2020-01-01T00:00:00Z')"
    )
    conn.commit()
    apply_migrations(conn, target_version=60)

    assert current_version(conn) == 60
    assert conn.execute(
        "SELECT screening_opt_in FROM campaigns WHERE campaign_id='campaign-v59'"
    ).fetchone() == (0,)
    with pytest.raises(sqlite3.IntegrityError, match="screening opt-in is immutable"):
        conn.execute("UPDATE campaigns SET screening_opt_in=1 WHERE campaign_id='campaign-v59'")
    with pytest.raises(sqlite3.IntegrityError, match="screening decision requires"):
        conn.execute(
            "INSERT INTO screening_decisions "
            "(candidate_id,campaign_id,decision,actor,recorded_at_utc) "
            "VALUES (1,1,'continue','operator','2020-01-01T00:00:00Z')"
        )
