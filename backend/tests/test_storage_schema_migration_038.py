from __future__ import annotations

import hashlib
import sqlite3

import pytest

from rtb.storage import schema
from rtb.storage.attestation import verify_migration_attestation
from rtb.storage.evidence import ProfessionalAttemptRepository
from rtb.tester.receipt import ReservationIdentity


def _seed_candidate(conn: sqlite3.Connection) -> None:
    conn.execute(
        "INSERT INTO campaigns (id,campaign_id,spec_json,limits_json,train_start_utc,"
        "train_end_utc,validation_start_utc,validation_end_utc,oos_start_utc,oos_end_utc,"
        "state,created_at_utc) VALUES (1,'c-1','{}','{\"max_candidates\":10}',"
        "'2024-01-01','2024-02-01','2024-02-01','2024-03-01',"
        "'2024-03-01','2024-04-01','ACTIVE','now')"
    )
    conn.execute(
        "INSERT INTO candidates (id,campaign_id,candidate_id,state,params_json,generation,"
        "optimization_passes,parameter_count,complexity_score,created_at_utc) "
        "VALUES (1,1,'cand-1','IDEA','{}',1,0,1,1.0,'now')"
    )


def test_migration_038_is_additive_and_attested() -> None:
    conn = sqlite3.connect(":memory:", isolation_level=None)
    conn.execute("PRAGMA foreign_keys=ON")
    schema.apply_migrations(conn, target_version=37)
    before = {
        row[0]
        for row in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
        )
    }

    schema.apply_migrations(conn, target_version=38)

    after = {
        row[0]
        for row in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
        )
    }
    assert schema.current_version(conn) == 38
    assert after == before | {"professional_stage_attempts"}
    assert verify_migration_attestation(conn).verdict == "verified"


def test_negative_rowid_history_does_not_wedge_ordinary_attempt_insert() -> None:
    conn = sqlite3.connect(":memory:", isolation_level=None)
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("PRAGMA recursive_triggers=ON")
    schema.apply_migrations(conn)
    _seed_candidate(conn)
    conn.execute(
        "INSERT INTO professional_stage_attempts "
        "(rowid,attempt_id,candidate_id,stage,ordinal,shortlist_position,retry_ordinal,"
        "state,identity_json,dispatched_at_utc) "
        "VALUES (-1,?,1,'optimization',1,1,1,'DISPATCHED','{}','t1')",
        ("a" * 64,),
    )

    conn.execute(
        "INSERT INTO professional_stage_attempts "
        "(attempt_id,candidate_id,stage,ordinal,shortlist_position,retry_ordinal,"
        "state,identity_json,dispatched_at_utc) "
        "VALUES (?,1,'optimization',2,2,1,'DISPATCHED','{}','t2')",
        ("b" * 64,),
    )

    assert conn.execute("SELECT COUNT(*) FROM professional_stage_attempts").fetchone()[0] == 2
    with pytest.raises(sqlite3.IntegrityError, match="identity is write-once"):
        conn.execute(
            "INSERT OR REPLACE INTO professional_stage_attempts "
            "(attempt_id,candidate_id,stage,ordinal,shortlist_position,retry_ordinal,"
            "state,identity_json,dispatched_at_utc) "
            "VALUES (?,1,'optimization',3,3,1,'DISPATCHED','{}','t3')",
            ("a" * 64,),
        )


def test_insert_or_replace_cannot_reassign_a_claimed_receipt() -> None:
    conn = sqlite3.connect(":memory:", isolation_level=None)
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("PRAGMA recursive_triggers=ON")
    schema.apply_migrations(conn)
    _seed_candidate(conn)
    conn.execute(
        "INSERT INTO professional_stage_attempts "
        "(attempt_id,candidate_id,stage,ordinal,shortlist_position,retry_ordinal,"
        "state,identity_json,dispatched_at_utc) "
        "VALUES (?,1,'optimization',1,1,1,'DISPATCHED','{}','t1')",
        ("a" * 64,),
    )
    conn.execute(
        "UPDATE professional_stage_attempts SET execution_claim_token=?,"
        "execution_claimed_at_utc='t1.5' WHERE attempt_id=?",
        ("e" * 64, "a" * 64),
    )
    conn.execute(
        "UPDATE professional_stage_attempts SET state='COMMITTED',outcome_json='{}',"
        "receipt_json='{}',receipt_sha256=?,verdict='PASS',committed_at_utc='t2' "
        "WHERE attempt_id=?",
        ("c" * 64, "a" * 64),
    )

    with pytest.raises(sqlite3.IntegrityError, match="identity is write-once"):
        conn.execute(
            "INSERT OR REPLACE INTO professional_stage_attempts "
            "(attempt_id,candidate_id,stage,ordinal,shortlist_position,retry_ordinal,"
            "state,identity_json,outcome_json,receipt_json,receipt_sha256,verdict,"
            "dispatched_at_utc,committed_at_utc) "
            "VALUES (?,1,'optimization',2,2,1,'COMMITTED','{}','{}','{}',?,'PASS','t3','t4')",
            ("b" * 64, "c" * 64),
        )

    assert conn.execute(
        "SELECT attempt_id FROM professional_stage_attempts WHERE receipt_sha256=?",
        ("c" * 64,),
    ).fetchone()[0] == "a" * 64


@pytest.mark.parametrize(
    ("state", "column", "value"),
    [
        ("COMMITTED", None, None),
        ("DISPATCHED", "outcome_json", "{}"),
        ("DISPATCHED", "verdict", "FAIL"),
        ("DISPATCHED", "receipt_json", "{}"),
        ("DISPATCHED", "receipt_sha256", "d" * 64),
        ("DISPATCHED", "committed_at_utc", "t2"),
        ("DISPATCHED", "execution_claim_token", "e" * 64),
        ("DISPATCHED", "execution_claimed_at_utc", "t2"),
    ],
)
def test_initial_insert_cannot_forge_result_fields(
    state: str, column: str | None, value: str | None,
) -> None:
    conn = sqlite3.connect(":memory:", isolation_level=None)
    conn.execute("PRAGMA foreign_keys=ON")
    schema.apply_migrations(conn)
    _seed_candidate(conn)

    with pytest.raises(sqlite3.IntegrityError, match="initial state"):
        extra_column = f",{column}" if column is not None else ""
        extra_placeholder = ",?" if column is not None else ""
        values = ("d" * 64, value) if column is not None else ("d" * 64,)
        conn.execute(
            "INSERT INTO professional_stage_attempts "
            f"(attempt_id,candidate_id,stage,ordinal,shortlist_position,retry_ordinal,"
            f"state,identity_json,dispatched_at_utc{extra_column}) "
            f"VALUES (?,1,'optimization',1,1,1,'{state}','{{}}','t1'{extra_placeholder})",
            values,
        )

    assert conn.execute("SELECT COUNT(*) FROM professional_stage_attempts").fetchone()[0] == 0


def test_repository_uses_dispatch_insert_then_guarded_commit_update() -> None:
    conn = sqlite3.connect(":memory:", isolation_level=None)
    conn.execute("PRAGMA foreign_keys=ON")
    schema.apply_migrations(conn)
    _seed_candidate(conn)
    repository = ProfessionalAttemptRepository(conn)
    identity = ReservationIdentity(
        candidate_id="cand-1", campaign_id="c-1", design_sha256="d" * 64,
        code_sha256="a" * 64, campaign_profile_sha256="e" * 64,
        requested_profile_sha256="b" * 64, terminal_id="research_01",
        causal_authority_sha256="f" * 64,
        terminal_build=6000, dataset_sha256="c" * 64, model=4,
        requested_period="H1", requested_parameters_json="{}",
        requested_window_from_utc="2026-01-01T00:00:00Z",
        requested_window_to_utc="2026-01-02T00:00:00Z",
    )

    dispatched = repository.reserve(
        candidate_id=1, stage="optimization", ordinal=1,
        identity=identity, dispatched_at_utc="2026-08-17T00:00:00Z",
    )
    repository.claim_execution_durable(
        dispatched.attempt_id, claim_token="e" * 64,
        claimed_at_utc="2026-08-17T00:00:01Z",
    )
    committed = repository.commit(
        dispatched.attempt_id, outcome_json='{"error":"tester refused"}',
        verdict="INCONCLUSIVE", receipt=None,
        committed_at_utc="2026-08-17T00:00:02Z",
        execution_claim_token="e" * 64,
    )

    assert dispatched.state == "DISPATCHED"
    assert committed.state == "COMMITTED"
    assert committed.verdict == "INCONCLUSIVE"


def test_ledger_never_trusts_a_raw_sql_forged_passing_receipt() -> None:
    conn = sqlite3.connect(":memory:", isolation_level=None)
    conn.execute("PRAGMA foreign_keys=ON")
    schema.apply_migrations(conn)
    _seed_candidate(conn)
    repository = ProfessionalAttemptRepository(conn)
    identity = ReservationIdentity(
        candidate_id="cand-1", campaign_id="c-1", design_sha256="d" * 64,
        code_sha256="a" * 64, campaign_profile_sha256="e" * 64,
        requested_profile_sha256="b" * 64, terminal_id="research_01",
        causal_authority_sha256="f" * 64,
        terminal_build=6000, dataset_sha256="c" * 64, model=4,
        requested_period="H1", requested_parameters_json="{}",
        requested_window_from_utc="2026-01-01T00:00:00Z",
        requested_window_to_utc="2026-01-02T00:00:00Z",
    )
    dispatched = repository.reserve(
        candidate_id=1, stage="oos", ordinal=1, identity=identity,
        dispatched_at_utc="2026-08-17T00:00:00Z",
    )
    receipt_json = "{}"
    conn.execute(
        "UPDATE professional_stage_attempts SET execution_claim_token=?,"
        "execution_claimed_at_utc=? WHERE attempt_id=?",
        ("e" * 64, "2026-08-17T00:00:01Z", dispatched.attempt_id),
    )
    conn.execute(
        "UPDATE professional_stage_attempts SET state='COMMITTED',outcome_json='{}',"
        "receipt_json=?,receipt_sha256=?,verdict='PASS',committed_at_utc=? "
        "WHERE attempt_id=?",
        (receipt_json, hashlib.sha256(receipt_json.encode()).hexdigest(),
            "2026-08-17T00:00:02Z", dispatched.attempt_id,
        ),
    )

    ledger = repository.ledger(candidate_id=1, stage="oos")
    assert not ledger.complete
    assert not ledger.attempts[0].evidence_valid
    assert ledger.attempts[0].verdict == "INCONCLUSIVE"
