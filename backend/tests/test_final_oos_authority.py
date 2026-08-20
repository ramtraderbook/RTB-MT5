from __future__ import annotations

import dataclasses
import json
import threading
from concurrent.futures import ThreadPoolExecutor

import pytest

from rtb.storage.db import connect
from rtb.storage.evidence import FinalOosRepository, ProfessionalAttemptRepository
from rtb.storage.schema import apply_migrations
from tests.test_professional_evidence import _DEFAULT_RESERVATION


@pytest.fixture(autouse=True)
def _professional_evidence_authority(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("RTB_PROFESSIONAL_EVIDENCE_KEY", "ab" * 32)


def _database(path: str):
    conn = connect(path)
    apply_migrations(conn)
    conn.execute(
        "INSERT INTO campaigns (id,campaign_id,spec_json,limits_json,train_start_utc,"
        "train_end_utc,validation_start_utc,validation_end_utc,oos_start_utc,oos_end_utc,"
        "state,created_at_utc) VALUES (1,'c-1','{}','{\"max_candidates\":10}',"
        "'2024-01-01','2024-02-01','2024-02-01','2024-03-01','2024-03-01',"
        "'2024-04-01','ACTIVE','now')"
    )
    for row_id in (1, 2):
        conn.execute(
            "INSERT INTO candidates (id,campaign_id,candidate_id,state,params_json,generation,"
            "optimization_passes,parameter_count,complexity_score,created_at_utc) "
            "VALUES (?,1,?,'IDEA','{}',1,0,1,1.0,'now')",
            (row_id, f"cand-{row_id}"),
        )
    return conn


def _identity(candidate: int, ordinal: int = 1):
    return dataclasses.replace(
        _DEFAULT_RESERVATION,
        candidate_id=f"cand-{candidate}",
        campaign_id="c-1",
        attempt_nonce=f"{ordinal}" * 32,
    )


def test_campaign_final_oos_owner_is_atomic_across_candidate_race(tmp_path) -> None:
    database = str(tmp_path / "race.sqlite")
    _database(database).close()
    barrier = threading.Barrier(2)
    spawns: list[int] = []

    def reserve(candidate: int) -> str:
        conn = connect(database)
        barrier.wait()
        try:
            row = FinalOosRepository(conn).reserve_campaign_attempt(
                campaign_id=1,
                candidate_id=candidate,
                ordinal=1,
                identity=_identity(candidate),
                dispatched_at_utc="2026-08-19T00:00:00Z",
            )
            ProfessionalAttemptRepository(conn).claim_execution_durable(
                row.attempt_id,
                claim_token=f"{candidate}" * 64,
                claimed_at_utc="2026-08-19T00:00:01Z",
            )
            spawns.append(candidate)
            return row.attempt_id
        finally:
            conn.close()

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = [future for future in (pool.submit(reserve, 1), pool.submit(reserve, 2))]
        outcomes = []
        for future in results:
            try:
                outcomes.append(future.result())
            except ValueError:
                outcomes.append("REFUSED")

    conn = connect(database)
    assert outcomes.count("REFUSED") == 1
    assert len(spawns) == 1
    assert conn.execute("SELECT COUNT(*) FROM final_oos_owners").fetchone()[0] == 1
    assert conn.execute(
        "SELECT COUNT(*) FROM professional_stage_attempts WHERE execution_claim_token IS NOT NULL"
    ).fetchone()[0] == 1


def test_claimed_attempt_recovery_is_append_only_and_mints_linked_replacement(tmp_path) -> None:
    conn = _database(str(tmp_path / "recovery.sqlite"))
    repository = FinalOosRepository(conn)
    first = repository.reserve_campaign_attempt(
        campaign_id=1,
        candidate_id=1,
        ordinal=1,
        identity=_identity(1),
        dispatched_at_utc="2026-08-19T00:00:00Z",
    )
    ProfessionalAttemptRepository(conn).claim_execution_durable(
        first.attempt_id,
        claim_token="1" * 64,
        claimed_at_utc="2026-08-19T00:00:01Z",
    )
    replacement = repository.abandon_and_replace(
        campaign_id=1,
        candidate_id=1,
        attempt_id=first.attempt_id,
        proof_json=json.dumps(
            {"attempt_id": first.attempt_id, "no_report": True, "process_tree_dead": True},
            sort_keys=True,
            separators=(",", ":"),
        ),
        replacement_identity=_identity(1, 2),
        recorded_at_utc="2026-08-19T00:00:02Z",
    )

    assert replacement.attempt_id != first.attempt_id
    assert repository.active_attempt(campaign_id=1, candidate_id=1).attempt_id == (
        replacement.attempt_id
    )
    with pytest.raises(ValueError, match="already recovered"):
        repository.abandon_and_replace(
            campaign_id=1,
            candidate_id=1,
            attempt_id=first.attempt_id,
            proof_json=json.dumps(
                {
                    "attempt_id": first.attempt_id,
                    "no_report": True,
                    "process_tree_dead": True,
                },
                sort_keys=True,
                separators=(",", ":"),
            ),
            replacement_identity=_identity(1, 3),
            recorded_at_utc="2026-08-19T00:00:03Z",
        )
