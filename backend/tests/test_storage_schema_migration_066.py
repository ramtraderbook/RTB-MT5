"""Migration 066 adds no inferred bindings to legacy OOS evidence."""
# ruff: noqa: E501

from __future__ import annotations

import sqlite3

from rtb.storage.schema import apply_migrations


def test_migration_066_clean_upgrade_and_no_backfill() -> None:
    upgraded, clean = sqlite3.connect(":memory:"), sqlite3.connect(":memory:")
    apply_migrations(upgraded, target_version=65)
    limits = '{"max_candidates":2,"max_generations":2,"max_optimization_passes":2,"max_campaign_runtime_seconds":2,"max_parameter_count":2,"max_strategy_complexity_score":2}'
    upgraded.execute("INSERT INTO campaigns (id,campaign_id,spec_json,limits_json,train_start_utc,train_end_utc,validation_start_utc,validation_end_utc,oos_start_utc,oos_end_utc,state,created_at_utc) VALUES (1,'c','{}',?,'a','b','c','d','e','f','ACTIVE','now')", (limits,))
    upgraded.execute("INSERT INTO candidates (id,campaign_id,candidate_id,state,params_json,generation,optimization_passes,parameter_count,complexity_score,created_at_utc) VALUES (1,1,'cand','IDEA','{}',1,0,1,1.0,'now')")
    upgraded.execute("UPDATE candidates SET state='BACKTESTED' WHERE id=1")
    upgraded.execute("INSERT INTO optimization_results (candidate_id,pass_number,base_params_json,grid_points_json,grid_metrics_json,scores_json,objective_name,best_index,best_params_json,best_score,evaluation_from_utc,evaluation_to_utc,passed,recorded_at_utc) VALUES (1,1,'{}','[]','[]','[]','x',0,'{}',1,'a','b',1,'now')")
    upgraded.execute("UPDATE candidates SET state='OPTIMIZED' WHERE id=1")
    upgraded.execute("INSERT INTO oos_results (campaign_id,candidate_id,backtest_id,passed,metrics_json,recorded_at_utc) VALUES (1,1,NULL,0,'{}','now')")
    upgraded.commit()
    apply_migrations(upgraded)
    apply_migrations(clean)
    assert upgraded.execute("SELECT count(*) FROM operator_job_oos_bindings").fetchone() == (0,)
    assert upgraded.execute("SELECT script_sha256,schema_sha256 FROM schema_migrations WHERE version=66").fetchone() == clean.execute("SELECT script_sha256,schema_sha256 FROM schema_migrations WHERE version=66").fetchone()
