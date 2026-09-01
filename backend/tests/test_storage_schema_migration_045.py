from __future__ import annotations

import sqlite3

import pytest

from rtb.storage import schema
from rtb.storage.campaigns import SensitivityResultRepository


def _insert_campaign(conn: sqlite3.Connection, suffix: str) -> tuple[int, int]:
    campaign_id = conn.execute(
        "INSERT INTO campaigns "
        "(campaign_id, spec_json, limits_json, train_start_utc, train_end_utc, "
        "validation_start_utc, validation_end_utc, oos_start_utc, oos_end_utc, "
        "state, created_at_utc) "
        "VALUES (?, '{}', '{\"max_candidates\":10,\"max_generations\":10,"
        "\"max_optimization_passes\":10,\"max_campaign_runtime_seconds\":3600,"
        "\"max_parameter_count\":10,\"max_strategy_complexity_score\":10}', "
        "'2020-01-01', '2020-06-01', '2020-04-01', "
        "'2020-05-01', '2020-06-01', '2020-07-01', 'ACTIVE', 'now') RETURNING id",
        (f"campaign-{suffix}",),
    ).fetchone()[0]
    candidate_id = conn.execute(
        "INSERT INTO candidates "
        "(campaign_id, candidate_id, state, params_json, generation, optimization_passes, "
        "parameter_count, complexity_score, created_at_utc) "
        "VALUES (?, ?, 'IDEA', '{}', 1, 0, 1, 1.0, 'now') RETURNING id",
        (campaign_id, f"candidate-{suffix}"),
    ).fetchone()[0]
    return campaign_id, candidate_id


def _stage_to_optimized(conn: sqlite3.Connection, candidate_id: int) -> None:
    conn.execute("UPDATE candidates SET state = 'BACKTESTED' WHERE id = ?", (candidate_id,))
    conn.execute(
        "INSERT INTO optimization_results "
        "(candidate_id, pass_number, base_params_json, grid_points_json, grid_metrics_json, "
        "scores_json, objective_name, best_index, best_params_json, best_score, "
        "evaluation_from_utc, evaluation_to_utc, passed, recorded_at_utc) "
        "VALUES (?, 1, '{}', '[]', '[]', '[]', 'net_profit_over_max_drawdown', 0, '{}', "
        "1.0, '2020-01-01', '2020-05-31', 1, 'now')",
        (candidate_id,),
    )
    conn.execute("UPDATE candidates SET state = 'OPTIMIZED' WHERE id = ?", (candidate_id,))


def _stage_to_walk_forward_passed(
    conn: sqlite3.Connection, campaign_id: int, candidate_id: int
) -> None:
    _stage_to_optimized(conn, candidate_id)
    conn.execute(
        "INSERT INTO oos_results "
        "(campaign_id, candidate_id, backtest_id, passed, metrics_json, recorded_at_utc) "
        "VALUES (?, ?, NULL, 1, '{}', 'now')",
        (campaign_id, candidate_id),
    )
    conn.execute(
        "UPDATE candidates SET state = 'OUT_OF_SAMPLE_PASSED' WHERE id = ?", (candidate_id,)
    )
    if {"provenance_json", "provenance_sha256"} <= {
        row[1] for row in conn.execute("PRAGMA table_info(walk_forward_results)")
    }:
        conn.execute(
            "INSERT INTO walk_forward_results "
            "(candidate_id, fold_windows_json, fold_metrics_json, profitable_fold_fraction, "
            "max_fold_profit_share, passed, provenance_json, provenance_sha256, recorded_at_utc) "
            "VALUES (?, '[]', '[]', 1.0, 0.2, 1, ?, ?, 'now')",
            (
                candidate_id,
                '{"test":"walk-forward"}',
                "a1d9bcf08edf4a76518f228b987fe8ad0893a064e70ae372acecb8d053779575",
            ),
        )
    else:
        conn.execute(
            "INSERT INTO walk_forward_results "
            "(candidate_id, fold_windows_json, fold_metrics_json, profitable_fold_fraction, "
            "max_fold_profit_share, passed, recorded_at_utc) "
            "VALUES (?, '[]', '[]', 1.0, 0.2, 1, 'now')",
            (candidate_id,),
        )
    conn.execute(
        "UPDATE candidates SET state = 'WALK_FORWARD_PASSED' WHERE id = ?", (candidate_id,)
    )


def _insert_sensitivity(
    conn: sqlite3.Connection, candidate_id: int, *, baseline: float = 10.0
) -> None:
    conn.execute(
        "INSERT INTO sensitivity_results "
        "(candidate_id, base_params_json, grid_points_json, grid_metrics_json, "
        "robust_point_fraction, baseline_net_profit, evaluation_from_utc, evaluation_to_utc, "
        "passed, recorded_at_utc) "
        "VALUES (?, '{\"period\":14}', '[]', '[]', 1.0, ?, '2020-01-01', '2020-05-31', "
        "1, 'now')",
        (candidate_id, baseline),
    )


def test_migration_045_upgrades_populated_v44_without_weakening_invariants() -> None:
    conn = sqlite3.connect(":memory:")
    conn.execute("PRAGMA foreign_keys=ON")
    assert schema.apply_migrations(conn, target_version=44) == 44
    existing_campaign, existing_candidate = _insert_campaign(conn, "existing")
    _stage_to_walk_forward_passed(conn, existing_campaign, existing_candidate)
    _insert_sensitivity(conn, existing_candidate)
    optimized_campaign, optimized_candidate = _insert_campaign(conn, "optimized")
    _stage_to_optimized(conn, optimized_candidate)
    walk_forward_campaign, walk_forward_candidate = _insert_campaign(conn, "walk-forward")
    _stage_to_walk_forward_passed(conn, walk_forward_campaign, walk_forward_candidate)
    conn.commit()
    existing_oos = conn.execute(
        "SELECT * FROM oos_results WHERE campaign_id = ?", (existing_campaign,)
    ).fetchone()
    existing_sensitivity = conn.execute(
        "SELECT * FROM sensitivity_results WHERE candidate_id = ?", (existing_candidate,)
    ).fetchone()
    assert schema.apply_migrations(conn, target_version=45) == 45
    assert conn.execute(
        "SELECT * FROM oos_results WHERE campaign_id = ?", (existing_campaign,)
    ).fetchone() == existing_oos
    assert conn.execute(
        "SELECT * FROM sensitivity_results WHERE candidate_id = ?", (existing_candidate,)
    ).fetchone() == existing_sensitivity
    _insert_sensitivity(conn, optimized_candidate)
    _insert_sensitivity(conn, walk_forward_candidate)
    with pytest.raises(sqlite3.IntegrityError):
        _insert_sensitivity(conn, optimized_candidate)
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            "INSERT INTO oos_results "
            "(campaign_id, candidate_id, backtest_id, passed, metrics_json, recorded_at_utc) "
            "VALUES (?, ?, NULL, 1, '{}', 'later')",
            (existing_campaign, existing_candidate),
        )
    with pytest.raises(sqlite3.IntegrityError, match="UPDATE forbidden"):
        conn.execute(
            "UPDATE sensitivity_results SET passed = 0 WHERE candidate_id = ?",
            (existing_candidate,),
        )
    with pytest.raises(sqlite3.IntegrityError, match="DELETE forbidden"):
        conn.execute(
            "DELETE FROM sensitivity_results WHERE candidate_id = ?",
            (existing_candidate,),
        )
    foreign_keys = conn.execute("PRAGMA foreign_key_list(sensitivity_results)").fetchall()
    assert any(row[2:5] == ("candidates", "candidate_id", "id") for row in foreign_keys)
    with pytest.raises(sqlite3.IntegrityError):
        _insert_sensitivity(conn, 999999)
    conn.rollback()
    assert schema.apply_migrations(conn) == schema.latest_version()
    assert conn.execute(
        "SELECT candidate_id FROM oos_dispatch_owners WHERE campaign_id=?", (existing_campaign,)
    ).fetchone() == (existing_candidate,)
def test_sensitivity_repository_returns_existing_identical_row_and_rejects_conflict() -> None:
    conn = sqlite3.connect(":memory:")
    conn.execute("PRAGMA foreign_keys=ON")
    schema.apply_migrations(conn)
    campaign_id, candidate_id = _insert_campaign(conn, "conflict-safe")
    _stage_to_walk_forward_passed(conn, campaign_id, candidate_id)
    repository = SensitivityResultRepository(conn)
    kwargs = {
        "candidate_id": candidate_id,
        "base_params_json": '{"period":14}',
        "grid_points_json": "[]",
        "grid_metrics_json": "[]",
        "robust_point_fraction": 1.0,
        "baseline_net_profit": 10.0,
        "evaluation_from_utc": "2020-01-01",
        "evaluation_to_utc": "2020-05-31",
        "passed": True,
        "recorded_at_utc": "now",
    }
    inserted = repository.insert_or_get_identical(**kwargs)
    assert repository.insert_or_get_identical(**kwargs) == inserted
    with pytest.raises(ValueError, match="write-once"):
        repository.insert_or_get_identical(**(kwargs | {"baseline_net_profit": 11.0}))
    assert repository.get(candidate_id) == inserted


def test_migration_046_prefers_canonical_oos_winner_over_orphan_backtest() -> None:
    conn = sqlite3.connect(":memory:")
    conn.execute("PRAGMA foreign_keys=ON")
    schema.apply_migrations(conn, target_version=45)
    campaign_id, winner_id = _insert_campaign(conn, "historical-race")
    loser_id = conn.execute(
        "INSERT INTO candidates (campaign_id,candidate_id,state,params_json,generation,"
        "optimization_passes,parameter_count,complexity_score,created_at_utc) "
        "VALUES (?,'loser','IDEA','{}',1,0,1,1.0,'now') RETURNING id",
        (campaign_id,),
    ).fetchone()[0]
    _stage_to_optimized(conn, winner_id)
    _stage_to_optimized(conn, loser_id)
    conn.execute(
        "INSERT INTO oos_results (campaign_id,candidate_id,backtest_id,passed,metrics_json,"
        "recorded_at_utc) VALUES (?,?,NULL,1,'{}','winner-time')",
        (campaign_id, winner_id),
    )
    conn.execute(
        "INSERT INTO strategies (strategy_id,version,magic_number,symbol,timeframe,created_at_utc) "
        "VALUES ('orphan',1,44,'EURUSD','H1','now')"
    )
    backtest_id = conn.execute(
        "INSERT INTO backtests (run_hash,strategy_id,strategy_version,magic_number,symbol,"
        "timeframe,ingested_at_utc,total_net_profit,gross_profit,gross_loss,total_trades) "
        "VALUES ('orphan','orphan',1,44,'EURUSD','H1','now',1,1,0,1) RETURNING id"
    ).fetchone()[0]
    conn.execute(
        "INSERT INTO candidate_backtests (candidate_id,stage,backtest_id,recorded_at_utc) "
        "VALUES (?,'out-of-sample',?,'earlier-orphan-time')",
        (loser_id, backtest_id),
    )
    conn.commit()

    assert schema.apply_migrations(conn, target_version=46) == 46
    assert conn.execute(
        "SELECT candidate_id,recorded_at_utc FROM oos_dispatch_owners WHERE campaign_id=?",
        (campaign_id,),
    ).fetchone() == (winner_id, "winner-time")
