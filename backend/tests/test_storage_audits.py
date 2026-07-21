"""Tests for `rtb.storage.audits` (change `phase-7-audit-tooling`, PR3).

Covers spec `audit-verdict` requirement "audit_results Persistence Is
Write-Once" from the repository side: `record()` is idempotent via
`get_by_hash()` lookup-first -- an identical re-audit never inserts a
second row; a changed deal history (different `deals_sha256`, hence a
different `audit_hash`) yields a new row."""

from __future__ import annotations

import sqlite3

import pytest

from rtb.campaign.approval_gate import freeze_approved_package
from rtb.campaign.limits import CampaignUsage
from rtb.storage import db
from rtb.storage.audits import AuditResultRepository
from rtb.storage.campaigns import (
    CampaignRepository,
    CandidateRepository,
    MonteCarloResultRepository,
    SensitivityResultRepository,
    WalkForwardResultRepository,
)
from rtb.storage.repositories import StrategyRepository

_LIMITS = {
    "max_candidates": 1000,
    "max_generations": 1000,
    "max_optimization_passes": 1000,
    "max_campaign_runtime_seconds": 1_000_000,
    "max_parameter_count": 1000,
    "max_strategy_complexity_score": 1000.0,
}

_SAFE_USAGE = CampaignUsage(
    candidate_count=1,
    generation=1,
    optimization_passes=1,
    elapsed_runtime_seconds=1.0,
    parameter_count=1,
    complexity_score=1.0,
)

_VALID_CODE_SHA256 = "b" * 64


@pytest.fixture
def conn() -> sqlite3.Connection:
    return db.connect(":memory:")


def _make_approved_package(conn: sqlite3.Connection, *, suffix: str):
    strategy = StrategyRepository(conn).register(
        strategy_id=f"strat_{suffix}",
        version=1,
        magic_number=hash(suffix) % 100_000 + 600_000,
        symbol="EURUSD",
        timeframe="M15",
        created_at_utc="2020-01-01T00:00:00Z",
    )
    campaign = CampaignRepository(conn).create(
        campaign_id=f"camp_{suffix}",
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
    candidate = CandidateRepository(conn).create(
        campaign_id=campaign.id,
        candidate_id=f"cand_{suffix}",
        params_json="{}",
        generation=1,
        parameter_count=5,
        complexity_score=1.0,
        created_at_utc="2020-01-01T00:00:00Z",
        lineage_strategy_id=strategy.strategy_id,
    )
    conn.execute("UPDATE candidates SET state = 'BACKTESTED' WHERE id = ?", (candidate.id,))
    conn.execute(
        "INSERT INTO optimization_results (candidate_id, pass_number, base_params_json, "
        "grid_points_json, grid_metrics_json, scores_json, objective_name, best_index, "
        "best_params_json, best_score, evaluation_from_utc, evaluation_to_utc, passed, "
        "recorded_at_utc) VALUES (?, 1, '{}', '[]', '[]', '[]', "
        "'net_profit_over_max_drawdown', 0, '{}', 1.0, '2020-01-01', '2020-06-30', 1, "
        "'2020-01-01T00:00:00Z')",
        (candidate.id,),
    )
    conn.execute("UPDATE candidates SET state = 'OPTIMIZED' WHERE id = ?", (candidate.id,))
    conn.execute(
        "INSERT INTO oos_results (campaign_id, candidate_id, backtest_id, passed, "
        "metrics_json, recorded_at_utc) VALUES (?, ?, NULL, 1, '{}', '2020-01-01T00:00:00Z')",
        (campaign.id, candidate.id),
    )
    conn.execute(
        "UPDATE candidates SET state = 'OUT_OF_SAMPLE_PASSED' WHERE id = ?", (candidate.id,)
    )
    WalkForwardResultRepository(conn).insert(
        candidate_id=candidate.id,
        fold_windows_json="[]",
        fold_metrics_json="[]",
        profitable_fold_fraction=1.0,
        max_fold_profit_share=0.2,
        passed=True,
        recorded_at_utc="2020-01-02T00:00:00Z",
    )
    conn.execute(
        "UPDATE candidates SET state = 'WALK_FORWARD_PASSED' WHERE id = ?", (candidate.id,)
    )
    SensitivityResultRepository(conn).insert(
        candidate_id=candidate.id,
        base_params_json="{}",
        grid_points_json="[]",
        grid_metrics_json="[]",
        robust_point_fraction=1.0,
        baseline_net_profit=10.0,
        evaluation_from_utc="2020-01-01",
        evaluation_to_utc="2020-05-31",
        passed=True,
        recorded_at_utc="2020-01-03T00:00:00Z",
    )
    conn.execute(
        "UPDATE candidates SET state = 'SENSITIVITY_PASSED' WHERE id = ?", (candidate.id,)
    )
    MonteCarloResultRepository(conn).insert(
        candidate_id=candidate.id,
        passed=True,
        real_max_drawdown=10.0,
        result_json="{}",
        recorded_at_utc="2020-01-04T00:00:00Z",
    )
    conn.execute(
        "UPDATE candidates SET state = 'MONTE_CARLO_PASSED' WHERE id = ?", (candidate.id,)
    )
    conn.commit()
    candidate = CandidateRepository(conn).get(candidate.candidate_id)

    _, package = freeze_approved_package(
        conn,
        campaign=campaign,
        candidate=candidate,
        strategy=strategy,
        code_sha256=_VALID_CODE_SHA256,
        usage=_SAFE_USAGE,
        now_utc="2020-01-05T00:00:00Z",
    )
    return package


def _record(repo: AuditResultRepository, *, approved_package_id: int, audit_hash: str):
    return repo.record(
        approved_package_id=approved_package_id,
        audit_hash=audit_hash,
        deals_sha256=f"deals_{audit_hash}",
        terminal_id="darwinex_demo",
        account_login=12345,
        account_kind="demo",
        window_start_utc="2020-01-01T00:00:00Z",
        window_end_utc="2020-02-01T00:00:00Z",
        verdict="PASS",
        blocked_reason=None,
        comparison_json='{"deviations":[]}',
        threshold_config_json="{}",
        deal_count=3,
        recorded_at_utc="2020-01-06T00:00:00Z",
    )


class TestRecordIsIdempotent:
    def test_first_record_inserts_one_row(self, conn: sqlite3.Connection) -> None:
        package = _make_approved_package(conn, suffix="rec_first")
        repo = AuditResultRepository(conn)

        result = _record(repo, approved_package_id=package.id, audit_hash="hash_a")

        assert result.audit_hash == "hash_a"
        assert len(repo.list_for_package(package.id)) == 1

    def test_second_record_with_identical_hash_returns_existing_row(
        self, conn: sqlite3.Connection
    ) -> None:
        package = _make_approved_package(conn, suffix="rec_dup")
        repo = AuditResultRepository(conn)

        first = _record(repo, approved_package_id=package.id, audit_hash="hash_b")
        second = _record(repo, approved_package_id=package.id, audit_hash="hash_b")

        assert first.id == second.id
        assert len(repo.list_for_package(package.id)) == 1

    def test_changed_history_different_hash_yields_new_row(
        self, conn: sqlite3.Connection
    ) -> None:
        package = _make_approved_package(conn, suffix="rec_changed")
        repo = AuditResultRepository(conn)

        first = _record(repo, approved_package_id=package.id, audit_hash="hash_c1")
        second = _record(repo, approved_package_id=package.id, audit_hash="hash_c2")

        assert first.id != second.id
        assert len(repo.list_for_package(package.id)) == 2

    def test_get_by_hash_returns_none_for_unknown_hash(self, conn: sqlite3.Connection) -> None:
        repo = AuditResultRepository(conn)
        assert repo.get_by_hash("no_such_hash") is None
