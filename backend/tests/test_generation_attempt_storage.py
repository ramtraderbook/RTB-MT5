from __future__ import annotations

import hashlib
import sqlite3

import pytest

from rtb.storage.campaigns import CampaignRepository
from rtb.storage.generation_attempts import GenerationAttemptRepository
from rtb.storage.schema import apply_migrations


def _subject(tmp_path):
    conn = sqlite3.connect(":memory:")
    apply_migrations(conn)
    campaign = CampaignRepository(conn).create(
        campaign_id="campaign", spec_json="{}",
        limits={"max_candidates": 2, "max_generations": 3,
                "max_optimization_passes": 2, "max_campaign_runtime_seconds": 60,
                "max_parameter_count": 3, "max_strategy_complexity_score": 3.0},
        train_start_utc="2025-01-01T00:00:00Z", train_end_utc="2025-02-01T00:00:00Z",
        validation_start_utc="2025-02-02T00:00:00Z",
        validation_end_utc="2025-02-10T00:00:00Z",
        oos_start_utc="2025-03-01T00:00:00Z", oos_end_utc="2025-04-01T00:00:00Z",
        created_at_utc="2025-01-01T00:00:00Z",
    )
    conn.execute(
        "INSERT INTO strategy_designs "
        "(design_id,campaign_id,design_json,created_at_utc) "
        "VALUES ('design',?,'{}','2025-01-01T00:00:00Z')",
        (campaign.id,),
    )
    ex5 = tmp_path / "candidate.ex5"
    ex5.write_bytes(b"compiled")
    return conn, "candidate", ex5, GenerationAttemptRepository(conn)


def _seed(repo, candidate_key, ex5):
    attempt = repo.allocate(
        design_id="design", candidate_key=candidate_key, generation_input_sha256="1" * 64,
        recorded_at_utc="2026-08-18T00:00:00Z",
    )
    seed = repo.append_seed(
        attempt_id=attempt.attempt_id, source_text="// instrumented",
        plan_json='{"dependencies":[]}', recorded_at_utc="2026-08-18T00:00:01Z",
    )
    repo.append_code_authority(
        attempt_id=attempt.attempt_id, seed_sha256=seed.seed_sha256,
        ex5_sha256=hashlib.sha256(ex5.read_bytes()).hexdigest(),
        recorded_at_utc="2026-08-18T00:00:02Z",
    )
    return attempt, seed


def test_success_and_selection_require_exact_seed_code_and_ex5(tmp_path) -> None:
    _conn, candidate, ex5, repo = _subject(tmp_path)
    attempt, _seed_row = _seed(repo, candidate, ex5)
    succeeded = repo.finish_success(
        attempt_id=attempt.attempt_id, ex5_path=ex5,
        recorded_at_utc="2026-08-18T00:00:03Z",
    )
    selected = repo.select_success(
        candidate_key=candidate, attempt_id=attempt.attempt_id,
        recorded_at_utc="2026-08-18T00:00:04Z",
    )
    assert succeeded.state == "SUCCEEDED"
    assert selected.attempt_id == attempt.attempt_id
    assert repo.selected(candidate).seed is not None


def test_missing_foreign_or_drifted_authority_never_succeeds(tmp_path) -> None:
    _conn, candidate, ex5, repo = _subject(tmp_path)
    attempt = repo.allocate(
        design_id="design", candidate_key=candidate, generation_input_sha256="1" * 64,
        recorded_at_utc="2026-08-18T00:00:00Z",
    )
    with pytest.raises(ValueError, match="seed"):
        repo.finish_success(attempt_id=attempt.attempt_id, ex5_path=ex5,
                            recorded_at_utc="2026-08-18T00:00:03Z")
    attempt, _seed_row = _seed(repo, candidate, ex5)
    ex5.write_bytes(b"drifted")
    with pytest.raises(ValueError, match="EX5"):
        repo.finish_success(attempt_id=attempt.attempt_id, ex5_path=ex5,
                            recorded_at_utc="2026-08-18T00:00:03Z")


@pytest.mark.parametrize("state", ["FAILED", "ABORTED"])
def test_non_success_attempt_cannot_be_selected(tmp_path, state) -> None:
    _conn, candidate, _ex5, repo = _subject(tmp_path)
    attempt = repo.allocate(design_id="design", candidate_key=candidate,
                            generation_input_sha256="1" * 64,
                            recorded_at_utc="2026-08-18T00:00:00Z")
    repo.finish_non_success(attempt_id=attempt.attempt_id, state=state,
                            recorded_at_utc="2026-08-18T00:00:01Z")
    with pytest.raises(ValueError, match="SUCCEEDED"):
        repo.select_success(candidate_key=candidate, attempt_id=attempt.attempt_id,
                            recorded_at_utc="2026-08-18T00:00:02Z")


def test_code_before_status_crash_resumes_without_recompile(tmp_path) -> None:
    _conn, candidate, ex5, repo = _subject(tmp_path)
    attempt, _seed_row = _seed(repo, candidate, ex5)
    assert repo.get(attempt.attempt_id).state == "SEEDED"
    assert repo.finish_success(attempt_id=attempt.attempt_id, ex5_path=ex5,
                               recorded_at_utc="2026-08-18T00:00:03Z").state == "SUCCEEDED"
    assert repo.finish_success(attempt_id=attempt.attempt_id, ex5_path=ex5,
                               recorded_at_utc="2026-08-18T00:00:03Z").state == "SUCCEEDED"
