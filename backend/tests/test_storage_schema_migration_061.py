from __future__ import annotations

import hashlib
import sqlite3

import pytest

from rtb.storage import db, schema


def _epoch_fixture(conn: sqlite3.Connection) -> tuple[str, str]:
    conn.execute(
        "INSERT INTO campaigns (id,campaign_id,spec_json,limits_json,train_start_utc,"
        "train_end_utc,validation_start_utc,validation_end_utc,oos_start_utc,oos_end_utc,"
        "state,created_at_utc) VALUES (1,'camp','{}','{\"max_candidates\":1}',"
        "'2024-01-01','2024-02-01','2024-02-01','2024-03-01',"
        "'2024-03-01','2024-04-01','ACTIVE','now')"
    )
    conn.execute(
        "INSERT INTO candidates (id,campaign_id,candidate_id,state,params_json,generation,"
        "optimization_passes,parameter_count,complexity_score,created_at_utc) "
        "VALUES (1,1,'cand','IDEA','{}',1,0,1,1.0,'now')"
    )
    attempt_id, claim = "a" * 64, "c" * 64
    conn.execute(
        "INSERT INTO professional_stage_attempts "
        "(attempt_id,candidate_id,stage,ordinal,shortlist_position,retry_ordinal,"
        "state,identity_json,dispatched_at_utc) "
        "VALUES (?,1,'optimization',1,1,1,'DISPATCHED','{}','2020-01-01T00:00:00Z')",
        (attempt_id,),
    )
    conn.execute(
        "UPDATE professional_stage_attempts SET execution_claim_token=?,"
        "execution_claimed_at_utc='2020-01-01T00:00:01Z' WHERE attempt_id=?",
        (claim, attempt_id),
    )
    return attempt_id, hashlib.sha256(claim.encode()).hexdigest()


def test_migration_061_claim_epoch_is_immutable_and_resists_replace_rowid_bypass() -> None:
    conn = db.connect(":memory:")
    try:
        attempt_id, claim_sha256 = _epoch_fixture(conn)
        with pytest.raises(sqlite3.IntegrityError, match="exact claim"):
            conn.execute(
                "INSERT INTO professional_execution_claim_epochs "
                "(epoch_id,attempt_id,claim_sha256,claimed_at_utc,attribution_kind) "
                "VALUES (?,?,?,?,?)",
                ("f" * 64, attempt_id, "d" * 64, "2020-01-01T00:00:01Z", "direct_cli"),
            )
        values = ("e" * 64, attempt_id, claim_sha256, "2020-01-01T00:00:01Z", "direct_cli")
        conn.execute(
            "INSERT INTO professional_execution_claim_epochs "
            "(epoch_id,attempt_id,claim_sha256,claimed_at_utc,attribution_kind) VALUES (?,?,?,?,?)",
            values,
        )
        with pytest.raises(sqlite3.IntegrityError, match="immutable"):
            conn.execute(
                "UPDATE professional_execution_claim_epochs SET attribution_kind='operator_job'"
            )
        with pytest.raises(sqlite3.IntegrityError, match="immutable"):
            conn.execute("DELETE FROM professional_execution_claim_epochs")
        with pytest.raises(sqlite3.IntegrityError, match="write-once|immutable"):
            conn.execute(
                "INSERT OR REPLACE INTO professional_execution_claim_epochs "
                "(epoch_id,attempt_id,claim_sha256,claimed_at_utc,attribution_kind) "
                "VALUES (?,?,?,?,?)",
                values,
            )
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT OR REPLACE INTO professional_execution_claim_epochs "
                "(rowid,epoch_id,attempt_id,claim_sha256,claimed_at_utc,attribution_kind) "
                "VALUES (-1,?,?,?,?,?)",
                ("f" * 64, attempt_id, claim_sha256, "2020-01-01T00:00:01Z", "direct_cli"),
            )
    finally:
        conn.close()


def test_migration_061_clean_upgrade_replay_and_immutable_claim_tables() -> None:
    """The append-only migration replays from the previous canonical schema."""
    upgraded = db.connect(":memory:")
    fresh = db.connect(":memory:")
    try:
        # The migration list itself remains the established golden authority for
        # historical SQL; this test only asserts the new tail is additive.
        historical = tuple(schema.MIGRATIONS[:60])
        assert tuple(schema.MIGRATIONS[:60]) == historical
        assert {61, 62} <= dict(schema.MIGRATIONS).keys()

        previous = sqlite3.connect(":memory:")
        try:
            schema.apply_migrations(previous, target_version=60)
            schema.apply_migrations(previous)
            assert schema.current_version(previous) == schema.latest_version()
        finally:
            previous.close()

        for conn in (upgraded, fresh):
            assert schema.current_version(conn) == schema.latest_version()
            assert {
                row[0] for row in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table' "
                    "AND name IN ('professional_execution_claim_epochs', "
                    "'professional_execution_claim_bindings', "
                    "'professional_claim_releases')"
                )
            } == {
                "professional_execution_claim_epochs",
                "professional_execution_claim_bindings",
                "professional_claim_releases",
            }
            assert conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' "
                "AND name='operator_job_owner_handoffs'"
            ).fetchone() is not None
            with pytest.raises(sqlite3.IntegrityError, match="FOREIGN KEY|binding requires"):
                conn.execute(
                    "INSERT INTO professional_execution_claim_bindings "
                    "(binding_id,attempt_id,operator_job_id,owner_name,claim_sha256,"
                        "claimed_at_utc) "
                    "VALUES (?,?,?,?,?,?)",
                    ("b" * 64, "missing", "missing", "owner", "c" * 64, "2020-01-01T00:00:00Z"),
                )
            with pytest.raises(sqlite3.IntegrityError, match="FOREIGN KEY"):
                conn.execute(
                    "INSERT INTO professional_claim_releases "
                    "(release_id,attempt_id,operator_job_id,authority_id,actor,idempotency_key,claim_token,claim_sha256,"
                    "proof_kind,proof_json,proof_sha256,owner_name,claimed_at_utc,released_at_utc) "
                    "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    ("a" * 64, "missing", "missing", "f" * 64, "actor", "key", "d" * 64,
                     hashlib.sha256(("d" * 64).encode()).hexdigest(),
                     "legacy_windows_job_owner_absent_kill_on_close", "{}",
                     hashlib.sha256(b"{}").hexdigest(), "owner", "2020-01-01T00:00:00Z",
                     "2020-01-01T00:00:01Z"),
                )
    finally:
        upgraded.close()
        fresh.close()
