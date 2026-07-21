"""Tests for the additive read-only `list_*` repository methods (change
`phase-8a-web-api`, PR1, spec `storage-list-queries`).

Each `list_*` method is SELECT-only and additive: it coexists with every
existing repository method unchanged (task 1.9 asserts this both by
source inspection here, and implicitly by the rest of the suite -- e.g.
`test_audit_runner.py`, `test_repositories*.py` -- still passing
unmodified)."""

from __future__ import annotations

import inspect
import itertools
import re
import sqlite3

import pytest

from rtb.campaign.approval_gate import freeze_approved_package
from rtb.campaign.limits import CampaignUsage
from rtb.storage import db
from rtb.storage.audits import AuditResult, AuditResultRepository
from rtb.storage.campaigns import (
    ApprovedPackageRecord,
    ApprovedPackageRepository,
    Campaign,
    CampaignRepository,
    Candidate,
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

_VALID_CODE_SHA256 = "c" * 64

# Bugfix, `jd-fix-round-1` FIX-9: a monotonic counter, never
# `hash(suffix)` -- Python's string hash is PYTHONHASHSEED-randomized
# per process, so `hash(suffix) % 100_000 + 800_000` could (rarely, but
# non-deterministically) collide across two different `suffix` values
# within the SAME run, raising a flaky `sqlite3.IntegrityError` on
# `StrategyRepository.register()`'s unique `magic_number` constraint.
# `itertools.count()` guarantees every call across the whole test
# session gets a distinct value, deterministically, every run.
_MAGIC_NUMBER_COUNTER = itertools.count(800_000)


@pytest.fixture
def conn() -> sqlite3.Connection:
    return db.connect(":memory:")


def _create_campaign(conn: sqlite3.Connection, suffix: str) -> Campaign:
    return CampaignRepository(conn).create(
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


def _create_candidate(
    conn: sqlite3.Connection,
    campaign_id: int,
    suffix: str,
    *,
    lineage_strategy_id: str | None = None,
) -> Candidate:
    return CandidateRepository(conn).create(
        campaign_id=campaign_id,
        candidate_id=f"cand_{suffix}",
        params_json="{}",
        generation=1,
        parameter_count=5,
        complexity_score=1.0,
        created_at_utc="2020-01-01T00:00:00Z",
        lineage_strategy_id=lineage_strategy_id,
    )


def _setup_approved_package(conn: sqlite3.Connection, *, suffix: str) -> ApprovedPackageRecord:
    """Register a strategy, stage a candidate all the way through the
    four evidence gates, then freeze it into an `approved_packages` row
    -- the minimal chain migration 007's
    `approved_packages_insert_requires_full_evidence` trigger requires.
    Mirrors `test_audit_runner.py`'s own `_setup_approved_package()`
    helper (baseline setup omitted here -- unrelated to this trigger)."""
    strategy = StrategyRepository(conn).register(
        strategy_id=f"strat_{suffix}",
        version=1,
        magic_number=next(_MAGIC_NUMBER_COUNTER),
        symbol="EURUSD",
        timeframe="M15",
        created_at_utc="2020-01-01T00:00:00Z",
    )
    campaign = _create_campaign(conn, suffix)
    candidate = _create_candidate(
        conn, campaign.id, suffix, lineage_strategy_id=strategy.strategy_id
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


class TestCampaignRepositoryListCampaigns:
    """Spec scenario: Returns all persisted campaigns."""

    def test_returns_all_persisted_campaigns(self, conn: sqlite3.Connection) -> None:
        created = [_create_campaign(conn, str(i)) for i in range(3)]

        listed = CampaignRepository(conn).list_campaigns()

        assert len(listed) == 3
        assert [c.id for c in listed] == sorted(c.id for c in created)
        assert {c.campaign_id for c in listed} == {c.campaign_id for c in created}
        assert all(isinstance(c, Campaign) for c in listed)


class TestCandidateRepositoryListCandidatesForCampaign:
    """Spec scenario: Returns only the named campaign's candidates."""

    def test_returns_only_the_named_campaigns_candidates(self, conn: sqlite3.Connection) -> None:
        campaign_a = _create_campaign(conn, "a")
        campaign_b = _create_campaign(conn, "b")
        candidate_a1 = _create_candidate(conn, campaign_a.id, "a1")
        candidate_a2 = _create_candidate(conn, campaign_a.id, "a2")
        _create_candidate(conn, campaign_b.id, "b1")

        listed = CandidateRepository(conn).list_candidates_for_campaign(campaign_a.id)

        assert {c.candidate_id for c in listed} == {
            candidate_a1.candidate_id,
            candidate_a2.candidate_id,
        }
        assert all(c.campaign_id == campaign_a.id for c in listed)


class TestApprovedPackageRepositoryListApprovedPackages:
    """Spec scenario: Returns all approved packages."""

    def test_returns_all_approved_packages(self, conn: sqlite3.Connection) -> None:
        package_x = _setup_approved_package(conn, suffix="pkg_x")
        package_y = _setup_approved_package(conn, suffix="pkg_y")

        listed = ApprovedPackageRepository(conn).list_approved_packages()

        assert {p.id for p in listed} == {package_x.id, package_y.id}
        assert all(isinstance(p, ApprovedPackageRecord) for p in listed)


class TestAuditResultRepositoryListAuditResults:
    """Spec scenario: Returns all audit results across packages,
    unfiltered, independent of `list_for_package()`."""

    def test_returns_results_for_both_packages_unfiltered(self, conn: sqlite3.Connection) -> None:
        package_1 = _setup_approved_package(conn, suffix="audit1")
        package_2 = _setup_approved_package(conn, suffix="audit2")
        repo = AuditResultRepository(conn)

        result_1 = repo.record(
            approved_package_id=package_1.id,
            audit_hash="hash_1",
            deals_sha256="deals_1",
            terminal_id="darwinex_demo",
            account_login=1,
            account_kind="demo",
            window_start_utc="2020-01-01T00:00:00Z",
            window_end_utc="2020-01-02T00:00:00Z",
            verdict="PASS",
            blocked_reason=None,
            comparison_json="{}",
            threshold_config_json="{}",
            deal_count=1,
            recorded_at_utc="2020-01-05T00:00:00Z",
        )
        result_2 = repo.record(
            approved_package_id=package_2.id,
            audit_hash="hash_2",
            deals_sha256="deals_2",
            terminal_id="darwinex_demo",
            account_login=1,
            account_kind="demo",
            window_start_utc="2020-01-01T00:00:00Z",
            window_end_utc="2020-01-02T00:00:00Z",
            verdict="PASS",
            blocked_reason=None,
            comparison_json="{}",
            threshold_config_json="{}",
            deal_count=1,
            recorded_at_utc="2020-01-05T00:00:00Z",
        )

        listed = repo.list_audit_results()

        assert {r.id for r in listed} == {result_1.id, result_2.id}
        assert all(isinstance(r, AuditResult) for r in listed)
        # Independent of the existing filtered method.
        assert repo.list_for_package(package_1.id) == (result_1,)
        assert repo.list_for_package(package_2.id) == (result_2,)


class TestListMethodsAreReadOnly:
    """Spec scenario: list_* issues no write statement."""

    def test_list_methods_source_contains_no_write_statement(self) -> None:
        write_pattern = re.compile(r"\b(INSERT|UPDATE|DELETE)\b", re.IGNORECASE)
        methods = (
            CampaignRepository.list_campaigns,
            CandidateRepository.list_candidates_for_campaign,
            ApprovedPackageRepository.list_approved_packages,
            AuditResultRepository.list_audit_results,
        )
        for method in methods:
            source = inspect.getsource(method)
            assert not write_pattern.search(source), f"{method.__qualname__} issues a write"
