"""Migration 027 persists canonical sensitivity execution context."""

from __future__ import annotations

import hashlib
import json
import sqlite3

import pytest

from rtb.storage import schema
from rtb.storage.attestation import verify_migration_attestation

_GOLDEN_SHA256 = "ed01e37c952c8f27396f03f3810c84878d5f9203c6314d4d803d1997318cf23b"


def _seed_candidate_and_backtest(conn: sqlite3.Connection) -> None:
    limits = json.dumps(
        {
            "max_candidates": 10,
            "max_generations": 10,
            "max_optimization_passes": 10,
            "max_campaign_runtime_seconds": 1000,
            "max_parameter_count": 10,
            "max_strategy_complexity_score": 10.0,
        }
    )
    conn.execute(
        "INSERT INTO strategies (strategy_id, version, magic_number, symbol, "
        "timeframe, created_at_utc) VALUES ('s', 1, 1, 'EURUSD', 'H1', 'x')"
    )
    conn.execute(
        "INSERT INTO campaigns (campaign_id, spec_json, state, limits_json, "
        "train_start_utc, train_end_utc, validation_start_utc, validation_end_utc, "
        "oos_start_utc, oos_end_utc, created_at_utc) VALUES "
        "('c', '{}', 'ACTIVE', ?, '2020-01-01', '2020-06-01', '2020-06-01', "
        "'2020-07-01', '2020-07-01', '2020-08-01', 'x')",
        (limits,),
    )
    conn.execute(
        "INSERT INTO candidates (campaign_id, candidate_id, state, params_json, "
        "generation, parameter_count, complexity_score, created_at_utc) "
        "VALUES (1, 'cand', 'IDEA', '{}', 1, 1, 1.0, 'x')"
    )
    conn.execute(
        "INSERT INTO backtests (run_hash, strategy_id, strategy_version, magic_number, "
        "symbol, timeframe, ingested_at_utc, total_net_profit, gross_profit, "
        "gross_loss, total_trades) VALUES "
        "('h', 's', 1, 1, 'EURUSD', 'H1', 'x', 1, 1, 0, 1)"
    )
    conn.commit()


def test_migration_027_hash_and_membership_are_pinned() -> None:
    assert [version for version, _ in schema.MIGRATIONS] == list(
        range(1, schema.latest_version() + 1)
    )
    assert (27, schema._MIGRATION_027_CANDIDATE_BACKTEST_CONTEXT) in schema.MIGRATIONS
    assert hashlib.sha256(dict(schema.MIGRATIONS)[27].encode()).hexdigest() == _GOLDEN_SHA256


def test_v49_requires_deadline_for_new_drives_but_preserves_legacy_rows() -> None:
    conn = sqlite3.connect(":memory:")
    schema.apply_migrations(conn, target_version=48)
    conn.execute(
        "INSERT INTO operator_jobs (id,kind,state,candidate_public_id,campaign_public_id,"
        "terminal_id,arguments_json,created_at_utc,owner_kind,owner_name) VALUES "
        "('legacy','drive','failed','cand','camp','term','[]','now','windows-job','owner')"
    )
    conn.commit()

    schema.apply_migrations(conn)

    assert conn.execute(
        "SELECT deadline_at_utc FROM operator_jobs WHERE id='legacy'"
    ).fetchone() == (None,)
    with pytest.raises(sqlite3.IntegrityError, match="drive execution requires a durable deadline"):
        conn.execute(
            "INSERT INTO operator_jobs (id,kind,state,candidate_public_id,campaign_public_id,"
            "terminal_id,arguments_json,created_at_utc,owner_kind,owner_name) VALUES "
            "('new','drive','failed','cand','camp','term','[]','now','windows-job','owner')"
        )


def test_v26_upgrade_preserves_existing_contextless_stage() -> None:
    conn = sqlite3.connect(":memory:")
    schema.apply_migrations(conn, target_version=26)
    _seed_candidate_and_backtest(conn)
    conn.execute(
        "INSERT INTO candidate_backtests "
        "(candidate_id, stage, backtest_id, recorded_at_utc) VALUES "
        "(1, 'in-sample', 1, 'x')"
    )
    conn.commit()

    schema.apply_migrations(conn, target_version=27)

    row = conn.execute(
        "SELECT inputs_json, evaluation_from_utc, evaluation_to_utc "
        "FROM candidate_backtests WHERE stage = 'in-sample'"
    ).fetchone()
    assert row == (None, None, None)
    assert verify_migration_attestation(conn).verdict == "verified"


def test_sensitivity_stage_requires_complete_valid_context() -> None:
    conn = sqlite3.connect(":memory:")
    schema.apply_migrations(conn, target_version=27)
    _seed_candidate_and_backtest(conn)

    with pytest.raises(sqlite3.IntegrityError, match="require inputs"):
        conn.execute(
            "INSERT INTO candidate_backtests "
            "(candidate_id, stage, backtest_id, recorded_at_utc) VALUES "
            "(1, 'sensitivity:0', 1, 'x')"
        )

    conn.execute(
        "INSERT INTO candidate_backtests "
        "(candidate_id, stage, backtest_id, recorded_at_utc, inputs_json, "
        "evaluation_from_utc, evaluation_to_utc) VALUES "
        "(1, 'sensitivity:0', 1, 'x', '{\"period\":14}', "
        "'2020-01-01', '2020-06-01')"
    )
    conn.commit()
    assert conn.execute(
        "SELECT inputs_json FROM candidate_backtests WHERE stage = 'sensitivity:0'"
    ).fetchone()[0] == '{"period":14}'
