"""Tests for `rtb.storage.strategy_designs` (migration 015, change
`rtb-flow-generation-front`, Slice 4a) -- `StrategyDesignRepository.
draft()`/`finalize_generated()`/`finalize_failed()`/`get()`.

Same `conn` fixture (`db.connect(":memory:")`) and campaign/candidate
helper pattern as `test_storage_schema_migration_010.py`/
`test_storage_campaigns.py`.
"""

from __future__ import annotations

import dataclasses
import sqlite3

import pytest

from rtb.storage import db
from rtb.storage.campaigns import CampaignRepository, CandidateRepository
from rtb.storage.errors import StrategyDesignStateError
from rtb.storage.strategy_designs import StrategyDesignRecord, StrategyDesignRepository

_LIMITS = {
    "max_candidates": 10,
    "max_generations": 5,
    "max_optimization_passes": 3,
    "max_campaign_runtime_seconds": 3600,
    "max_parameter_count": 20,
    "max_strategy_complexity_score": 100.0,
}


@pytest.fixture
def conn() -> sqlite3.Connection:
    return db.connect(":memory:")


def _make_campaign(
    conn: sqlite3.Connection, *, campaign_id: str = "camp_sd", state: str = "ACTIVE"
):
    campaign = CampaignRepository(conn).create(
        campaign_id=campaign_id,
        spec_json="{}",
        limits=_LIMITS,
        train_start_utc="2020-01-01T00:00:00Z",
        train_end_utc="2021-01-01T00:00:00Z",
        validation_start_utc="2021-01-01T00:00:00Z",
        validation_end_utc="2021-06-01T00:00:00Z",
        oos_start_utc="2021-06-01T00:00:00Z",
        oos_end_utc="2022-01-01T00:00:00Z",
        created_at_utc="2020-01-01T00:00:00Z",
    )
    if state != "ACTIVE":
        conn.execute("UPDATE campaigns SET state = ? WHERE id = ?", (state, campaign.id))
        conn.commit()
        campaign = CampaignRepository(conn).get(campaign_id)
    return campaign


def _make_candidate(
    conn: sqlite3.Connection, campaign_row_id: int, *, candidate_id: str, state: str = "GENERATED"
):
    """Seed one candidate for the design-binding tests.

    Defaults to `GENERATED` because that is the state a candidate is
    actually in by the time a design binds to it: `rtb.flow.minting.
    mint_generated_candidate()` creates the row as `IDEA`, advances it
    with its own CAS, and only then calls `finalize_generated()`.
    Migration 016's `strategy_designs_candidate_must_be_generated_*`
    triggers refuse a binding to a still-`IDEA` candidate, so seeding
    one here would test a shape the sanctioned writer never produces."""
    candidate = CandidateRepository(conn).create(
        campaign_id=campaign_row_id,
        candidate_id=candidate_id,
        params_json="{}",
        generation=1,
        parameter_count=1,
        complexity_score=1.0,
        created_at_utc="2020-01-01T00:00:00Z",
    )
    if state != "IDEA":
        conn.execute("UPDATE candidates SET state = ? WHERE id = ?", (state, candidate.id))
        conn.commit()
        candidate = dataclasses.replace(candidate, state=state)
    return candidate


class TestDraft:
    def test_draft_inserts_drafted_row_with_nulls(self, conn: sqlite3.Connection) -> None:
        campaign = _make_campaign(conn)
        repo = StrategyDesignRepository(conn)

        record = repo.draft(
            campaign_id=campaign.id,
            design_id="design_draft_1",
            design_json='{"strategy_id": "rsi-cross-01"}',
            created_at_utc="2020-02-01T00:00:00Z",
        )

        assert isinstance(record, StrategyDesignRecord)
        assert record.design_id == "design_draft_1"
        assert record.campaign_id == campaign.id
        assert record.design_json == '{"strategy_id": "rsi-cross-01"}'
        assert record.status == "DRAFTED"
        assert record.candidate_id is None
        assert record.code_sha256 is None
        assert record.failure_stage is None
        assert record.created_at_utc == "2020-02-01T00:00:00Z"
        assert record.finalized_at_utc is None

    def test_draft_round_trips_via_get(self, conn: sqlite3.Connection) -> None:
        campaign = _make_campaign(conn)
        repo = StrategyDesignRepository(conn)

        created = repo.draft(
            campaign_id=campaign.id,
            design_id="design_draft_2",
            design_json="{}",
            created_at_utc="2020-02-01T00:00:00Z",
        )
        fetched = repo.get("design_draft_2")

        assert fetched == created

    def test_draft_post_commit_reload_loss_raises_typed_state_error(
        self, conn: sqlite3.Connection
    ) -> None:
        repo = StrategyDesignRepository(conn)

        with pytest.raises(StrategyDesignStateError, match="post-commit reload"):
            repo._get_by_row_id(2_147_483_647)

    def test_draft_against_non_active_campaign_propagates_integrity_error(
        self, conn: sqlite3.Connection
    ) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_sd_closed", state="CAMPAIGN_REJECTED")
        repo = StrategyDesignRepository(conn)

        with pytest.raises(sqlite3.IntegrityError):
            repo.draft(
                campaign_id=campaign.id,
                design_id="design_draft_closed",
                design_json="{}",
                created_at_utc="2020-02-01T00:00:00Z",
            )


class TestFinalizeGenerated:
    def test_finalize_generated_sets_exact_fields(self, conn: sqlite3.Connection) -> None:
        campaign = _make_campaign(conn)
        candidate = _make_candidate(conn, campaign.id, candidate_id="cand_finalize_gen")
        repo = StrategyDesignRepository(conn)
        repo.draft(
            campaign_id=campaign.id,
            design_id="design_finalize_gen",
            design_json="{}",
            created_at_utc="2020-02-01T00:00:00Z",
        )

        finalized = repo.finalize_generated(
            design_id="design_finalize_gen",
            candidate_id=candidate.id,
            code_sha256="a" * 64,
            finalized_at_utc="2020-02-02T00:00:00Z",
        )

        assert finalized.status == "GENERATED"
        assert finalized.candidate_id == candidate.id
        assert finalized.code_sha256 == "a" * 64
        assert finalized.finalized_at_utc == "2020-02-02T00:00:00Z"

    def test_second_finalize_generated_call_raises_typed_error(
        self, conn: sqlite3.Connection
    ) -> None:
        campaign = _make_campaign(conn)
        candidate = _make_candidate(conn, campaign.id, candidate_id="cand_finalize_gen_twice")
        repo = StrategyDesignRepository(conn)
        repo.draft(
            campaign_id=campaign.id,
            design_id="design_finalize_gen_twice",
            design_json="{}",
            created_at_utc="2020-02-01T00:00:00Z",
        )
        repo.finalize_generated(
            design_id="design_finalize_gen_twice",
            candidate_id=candidate.id,
            code_sha256="b" * 64,
            finalized_at_utc="2020-02-02T00:00:00Z",
        )

        with pytest.raises(StrategyDesignStateError):
            repo.finalize_generated(
                design_id="design_finalize_gen_twice",
                candidate_id=candidate.id,
                code_sha256="b" * 64,
                finalized_at_utc="2020-02-03T00:00:00Z",
            )

    def test_finalize_generated_unknown_design_id_raises_typed_error(
        self, conn: sqlite3.Connection
    ) -> None:
        campaign = _make_campaign(conn)
        candidate = _make_candidate(conn, campaign.id, candidate_id="cand_finalize_unknown")
        repo = StrategyDesignRepository(conn)

        with pytest.raises(StrategyDesignStateError):
            repo.finalize_generated(
                design_id="design_never_drafted",
                candidate_id=candidate.id,
                code_sha256="c" * 64,
                finalized_at_utc="2020-02-02T00:00:00Z",
            )

    def test_post_commit_reload_loss_raises_typed_state_error(
        self, conn: sqlite3.Connection, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        campaign = _make_campaign(conn)
        candidate = _make_candidate(conn, campaign.id, candidate_id="cand_reload_lost")
        repo = StrategyDesignRepository(conn)
        repo.draft(
            campaign_id=campaign.id,
            design_id="design_reload_lost",
            design_json="{}",
            created_at_utc="2020-02-01T00:00:00Z",
        )
        monkeypatch.setattr(repo, "get", lambda design_id: None)

        with pytest.raises(StrategyDesignStateError, match="post-commit reload"):
            repo.finalize_generated(
                design_id="design_reload_lost",
                candidate_id=candidate.id,
                code_sha256="d" * 64,
                finalized_at_utc="2020-02-02T00:00:00Z",
            )


class TestFinalizeFailed:
    def test_finalize_failed_sets_exact_fields_and_leaves_candidate_fields_null(
        self, conn: sqlite3.Connection
    ) -> None:
        campaign = _make_campaign(conn)
        repo = StrategyDesignRepository(conn)
        repo.draft(
            campaign_id=campaign.id,
            design_id="design_finalize_failed",
            design_json="{}",
            created_at_utc="2020-02-01T00:00:00Z",
        )

        finalized = repo.finalize_failed(
            design_id="design_finalize_failed",
            failure_stage="compile",
            finalized_at_utc="2020-02-02T00:00:00Z",
        )

        assert finalized.status == "GENERATION_FAILED"
        assert finalized.failure_stage == "compile"
        assert finalized.finalized_at_utc == "2020-02-02T00:00:00Z"
        assert finalized.candidate_id is None
        assert finalized.code_sha256 is None

    def test_second_finalize_failed_call_raises_typed_error(self, conn: sqlite3.Connection) -> None:
        campaign = _make_campaign(conn)
        repo = StrategyDesignRepository(conn)
        repo.draft(
            campaign_id=campaign.id,
            design_id="design_finalize_failed_twice",
            design_json="{}",
            created_at_utc="2020-02-01T00:00:00Z",
        )
        repo.finalize_failed(
            design_id="design_finalize_failed_twice",
            failure_stage="compile",
            finalized_at_utc="2020-02-02T00:00:00Z",
        )

        with pytest.raises(StrategyDesignStateError):
            repo.finalize_failed(
                design_id="design_finalize_failed_twice",
                failure_stage="static",
                finalized_at_utc="2020-02-03T00:00:00Z",
            )

    def test_finalize_failed_unknown_design_id_raises_typed_error(
        self, conn: sqlite3.Connection
    ) -> None:
        repo = StrategyDesignRepository(conn)

        with pytest.raises(StrategyDesignStateError):
            repo.finalize_failed(
                design_id="design_never_drafted_2",
                failure_stage="compile",
                finalized_at_utc="2020-02-02T00:00:00Z",
            )

    def test_post_commit_reload_loss_raises_typed_state_error(
        self, conn: sqlite3.Connection, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        campaign = _make_campaign(conn)
        repo = StrategyDesignRepository(conn)
        repo.draft(
            campaign_id=campaign.id,
            design_id="design_failed_reload_lost",
            design_json="{}",
            created_at_utc="2020-02-01T00:00:00Z",
        )
        monkeypatch.setattr(repo, "get", lambda design_id: None)

        with pytest.raises(StrategyDesignStateError, match="post-commit reload"):
            repo.finalize_failed(
                design_id="design_failed_reload_lost",
                failure_stage="compile",
                finalized_at_utc="2020-02-02T00:00:00Z",
            )


class TestGet:
    def test_get_unknown_design_id_returns_none(self, conn: sqlite3.Connection) -> None:
        repo = StrategyDesignRepository(conn)
        assert repo.get("does_not_exist") is None


class _TwoRowFakeCursor:
    """Cursor stand-in returning a fixed row set -- see
    `_FakeConnDuplicateCandidateBinding`'s own docstring for why this
    exists."""

    def __init__(self, rows: list[tuple[object, ...]]) -> None:
        self._rows = rows

    def fetchall(self) -> list[tuple[object, ...]]:
        return self._rows


class _FakeConnDuplicateCandidateBinding:
    """Wraps a REAL `sqlite3.Connection`, faking only the exact SELECT
    `get_by_candidate()` issues to return two rows; every other call is
    forwarded unchanged to the real connection.

    `strategy_designs_candidate_id_unique` (migration 016) is a real
    partial UNIQUE INDEX on `candidate_id` -- SQLite refuses a second
    committed row sharing a `candidate_id`, even via raw SQL that
    bypasses this repository entirely. `get_by_candidate()`'s own
    ambiguity guard (design D2, change `system-a-driver-cli`) is
    therefore unreachable through any real write today; this fake is the
    only way to exercise that guard's OWN code path directly rather than
    leaving it untested dead code."""

    def __init__(self, real_conn: sqlite3.Connection, fake_rows: list[tuple[object, ...]]) -> None:
        self._real_conn = real_conn
        self._fake_rows = fake_rows

    def execute(self, sql: str, params: tuple[object, ...] = ()) -> object:
        if "FROM strategy_designs WHERE candidate_id = ?" in sql:
            return _TwoRowFakeCursor(self._fake_rows)
        return self._real_conn.execute(sql, params)


class TestGetByCandidate:
    """`StrategyDesignRepository.get_by_candidate()` (design D2, change
    `system-a-driver-cli`): reads the design bound to a candidate's
    INTERNAL row id -- the launcher's own design lookup, replacing a
    redundant `--design-id` flag."""

    def test_found_returns_the_bound_design(self, conn: sqlite3.Connection) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_gbc_found")
        candidate = _make_candidate(conn, campaign.id, candidate_id="cand_gbc_found")
        repo = StrategyDesignRepository(conn)
        repo.draft(
            campaign_id=campaign.id,
            design_id="design_gbc_found",
            design_json="{}",
            created_at_utc="2020-02-01T00:00:00Z",
        )
        finalized = repo.finalize_generated(
            design_id="design_gbc_found",
            candidate_id=candidate.id,
            code_sha256="a" * 64,
            finalized_at_utc="2020-02-02T00:00:00Z",
        )

        fetched = repo.get_by_candidate(candidate.id)

        assert fetched == finalized

    def test_no_bound_design_returns_none(self, conn: sqlite3.Connection) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_gbc_none")
        candidate = _make_candidate(conn, campaign.id, candidate_id="cand_gbc_none")
        repo = StrategyDesignRepository(conn)

        assert repo.get_by_candidate(candidate.id) is None

    def test_more_than_one_match_raises_typed_state_error(
        self, conn: sqlite3.Connection
    ) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_gbc_dup")
        candidate = _make_candidate(conn, campaign.id, candidate_id="cand_gbc_dup")
        repo = StrategyDesignRepository(conn)
        repo.draft(
            campaign_id=campaign.id,
            design_id="design_gbc_dup",
            design_json="{}",
            created_at_utc="2020-02-01T00:00:00Z",
        )
        bound = repo.finalize_generated(
            design_id="design_gbc_dup",
            candidate_id=candidate.id,
            code_sha256="a" * 64,
            finalized_at_utc="2020-02-02T00:00:00Z",
        )
        fake_row = dataclasses.astuple(bound)
        fake_conn = _FakeConnDuplicateCandidateBinding(conn, [fake_row, fake_row])
        dup_repo = StrategyDesignRepository(fake_conn)

        with pytest.raises(StrategyDesignStateError, match="expected at most one"):
            dup_repo.get_by_candidate(candidate.id)


class TestDraftFingerprint:
    """`draft(fingerprint=...)` (migration 017, change
    `rtb-flow-generation-front`, Slice 5) -- round-trips via `get()`;
    omitting it stores `NULL`, byte-for-byte the same row a pre-017
    `draft()` call produced (backward-compat)."""

    def test_draft_with_fingerprint_round_trips_via_get(self, conn: sqlite3.Connection) -> None:
        campaign = _make_campaign(conn)
        repo = StrategyDesignRepository(conn)

        created = repo.draft(
            campaign_id=campaign.id,
            design_id="design_fp_1",
            design_json="{}",
            created_at_utc="2020-02-01T00:00:00Z",
            fingerprint="a" * 64,
        )
        fetched = repo.get("design_fp_1")

        assert created.fingerprint == "a" * 64
        assert fetched == created

    def test_draft_without_fingerprint_stores_null(self, conn: sqlite3.Connection) -> None:
        campaign = _make_campaign(conn)
        repo = StrategyDesignRepository(conn)

        record = repo.draft(
            campaign_id=campaign.id,
            design_id="design_fp_null",
            design_json="{}",
            created_at_utc="2020-02-01T00:00:00Z",
        )

        assert record.fingerprint is None
        assert repo.get("design_fp_null").fingerprint is None


class TestPriorAttemptsFor:
    """`prior_attempts_for()` (migration 017, design-slice5.md § 5.3) --
    read-only, NULL-safe, global (not campaign-scoped), `ORDER BY sd.id`."""

    def test_none_fingerprint_returns_empty_list_without_querying(
        self, conn: sqlite3.Connection
    ) -> None:
        repo = StrategyDesignRepository(conn)
        assert repo.prior_attempts_for(None) == []

    def test_non_matching_fingerprint_returns_empty_list(self, conn: sqlite3.Connection) -> None:
        campaign = _make_campaign(conn)
        repo = StrategyDesignRepository(conn)
        repo.draft(
            campaign_id=campaign.id,
            design_id="design_fp_other",
            design_json="{}",
            created_at_utc="2020-02-01T00:00:00Z",
            fingerprint="b" * 64,
        )

        assert repo.prior_attempts_for("c" * 64) == []

    def test_stored_null_fingerprint_row_never_matches(self, conn: sqlite3.Connection) -> None:
        campaign = _make_campaign(conn)
        repo = StrategyDesignRepository(conn)
        repo.draft(
            campaign_id=campaign.id,
            design_id="design_fp_stored_null",
            design_json="{}",
            created_at_utc="2020-02-01T00:00:00Z",
        )

        assert repo.prior_attempts_for(None) == []

    def test_drafted_row_surfaces_null_candidate_fields(self, conn: sqlite3.Connection) -> None:
        campaign = _make_campaign(conn)
        repo = StrategyDesignRepository(conn)
        fingerprint = "d" * 64
        repo.draft(
            campaign_id=campaign.id,
            design_id="design_fp_drafted",
            design_json="{}",
            created_at_utc="2020-02-01T00:00:00Z",
            fingerprint=fingerprint,
        )

        results = repo.prior_attempts_for(fingerprint)

        assert len(results) == 1
        result = results[0]
        assert result.design_id == "design_fp_drafted"
        assert result.generation_outcome == "DRAFTED"
        assert result.failure_stage is None
        assert result.candidate_id is None
        assert result.candidate_state is None
        assert result.recorded_at == "2020-02-01T00:00:00Z"

    def test_generation_failed_row_surfaces_failure_stage_and_null_candidate(
        self, conn: sqlite3.Connection
    ) -> None:
        campaign = _make_campaign(conn)
        repo = StrategyDesignRepository(conn)
        fingerprint = "e" * 64
        repo.draft(
            campaign_id=campaign.id,
            design_id="design_fp_failed",
            design_json="{}",
            created_at_utc="2020-02-01T00:00:00Z",
            fingerprint=fingerprint,
        )
        repo.finalize_failed(
            design_id="design_fp_failed",
            failure_stage="compile",
            finalized_at_utc="2020-02-02T00:00:00Z",
        )

        results = repo.prior_attempts_for(fingerprint)

        assert len(results) == 1
        assert results[0].generation_outcome == "GENERATION_FAILED"
        assert results[0].failure_stage == "compile"
        assert results[0].candidate_id is None
        assert results[0].candidate_state is None

    def test_generated_row_surfaces_public_candidate_id_and_state_via_join(
        self, conn: sqlite3.Connection
    ) -> None:
        campaign = _make_campaign(conn)
        candidate = _make_candidate(conn, campaign.id, candidate_id="cand_fp_generated")
        repo = StrategyDesignRepository(conn)
        fingerprint = "f" * 64
        repo.draft(
            campaign_id=campaign.id,
            design_id="design_fp_generated",
            design_json="{}",
            created_at_utc="2020-02-01T00:00:00Z",
            fingerprint=fingerprint,
        )
        repo.finalize_generated(
            design_id="design_fp_generated",
            candidate_id=candidate.id,
            code_sha256="a" * 64,
            finalized_at_utc="2020-02-02T00:00:00Z",
        )

        results = repo.prior_attempts_for(fingerprint)

        assert len(results) == 1
        assert results[0].generation_outcome == "GENERATED"
        assert results[0].candidate_id == "cand_fp_generated"
        assert results[0].candidate_state == "GENERATED"

    def test_matches_are_ordered_by_id_and_span_multiple_campaigns(
        self, conn: sqlite3.Connection
    ) -> None:
        campaign_a = _make_campaign(conn, campaign_id="camp_fp_a")
        campaign_b = _make_campaign(conn, campaign_id="camp_fp_b")
        repo = StrategyDesignRepository(conn)
        fingerprint = "1" * 64
        repo.draft(
            campaign_id=campaign_a.id,
            design_id="design_fp_order_1",
            design_json="{}",
            created_at_utc="2020-02-01T00:00:00Z",
            fingerprint=fingerprint,
        )
        repo.draft(
            campaign_id=campaign_b.id,
            design_id="design_fp_order_2",
            design_json="{}",
            created_at_utc="2020-02-02T00:00:00Z",
            fingerprint=fingerprint,
        )

        results = repo.prior_attempts_for(fingerprint)

        assert [r.design_id for r in results] == ["design_fp_order_1", "design_fp_order_2"]
