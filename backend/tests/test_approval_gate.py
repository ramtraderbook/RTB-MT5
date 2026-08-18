"""Tests for `rtb.campaign.approval_gate` (Phase 6 PR4, change
`phase-6-approved-package-freezing`).

Mandatory RED tests: written before `rtb/campaign/approval_gate.py`
existed. At that point every test in this file failed at collection
(`ModuleNotFoundError: No module named 'rtb.campaign.approval_gate'`).
They now pass against the implementation.

Covers spec `approved-package-freezing`: the sole-path/evidence-
completeness guard, write-once package persistence, single-transaction
gate atomicity (ownership before any write, open-transaction fail-loud,
insert-before-update ordering, migration-002 OOS-lock trigger still
firing, mid-write rollback + retry), read-only evidence access, no
reject/campaign-rejection branch, and package identity following
strategy version.
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
import sqlite3
from typing import Any

import pytest

from rtb.campaign.approval_gate import _professional_evidence_if_required, freeze_approved_package
from rtb.campaign.errors import (
    CampaignClosedError,
    CandidateOwnershipError,
    IllegalTransitionError,
    IncompleteApprovalEvidenceError,
)
from rtb.campaign.limits import CampaignUsage
from rtb.campaign.states import CandidateState
from rtb.causality import CausalityPreconditionError
from rtb.storage import db, schema
from rtb.storage.campaigns import (
    ApprovedPackageRepository,
    CampaignRepository,
    CandidateRepository,
    MonteCarloResultRepository,
    SensitivityResultRepository,
    TransitionLogRepository,
    WalkForwardResultRepository,
)
from rtb.storage.repositories import BacktestRepository, Strategy, StrategyRepository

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

_VALID_CODE_SHA256 = "a" * 64

_next_magic = iter(range(500_000, 600_000))


@pytest.fixture
def conn() -> sqlite3.Connection:
    return db.connect(":memory:")


def _connect_v7() -> sqlite3.Connection:
    """A connection pinned at migration 007, NEVER advanced to migration
    008 (change `state-machine-structural-hardening`). Used exclusively
    by `TestMissingEvidenceGuard` (and one sibling test with the same
    shape): those tests' precondition states -- a candidate AT
    `MONTE_CARLO_PASSED` missing one or more upstream `walk_forward_
    results`/`sensitivity_results`/`monte_carlo_results` rows -- are
    UNCONSTRUCTIBLE at v8, since migration 008's own INSERT-origin and
    evidence-required triggers now refuse exactly the raw-SQL shapes
    these tests build. A v7 database is precisely what this gate's own
    defense-in-depth `_validate_approval_evidence()` guard still defends
    against even without migration 008's help -- pinning these tests to
    v7 keeps proving that defense-in-depth layer in isolation, mirroring
    `test_storage_schema_migration_004/005/006.py`'s own
    `target_version=`-pinning precedent for "this state is a fixture of
    an EARLIER migration, not the latest one." Mirrors `db.connect()`'s
    own pragma setup exactly (see that function's docstring)."""
    conn = sqlite3.connect(":memory:", isolation_level=None)
    conn.execute("PRAGMA busy_timeout = 5000")
    conn.execute("PRAGMA journal_mode = WAL")
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA recursive_triggers = ON")
    schema.apply_migrations(conn, target_version=7)
    return conn


def _make_strategy(conn: sqlite3.Connection, *, strategy_id: str, version: int = 1):
    return StrategyRepository(conn).register(
        strategy_id=strategy_id,
        version=version,
        magic_number=next(_next_magic),
        symbol="EURUSD",
        timeframe="M15",
        created_at_utc="2020-01-01T00:00:00Z",
    )


def _make_backtest(conn: sqlite3.Connection, *, strategy: Strategy, run_hash: str):
    """Create a real `backtests` row carrying `strategy`'s exact versioned
    identity -- so an `oos_results` row can be linked to it (F1 tests)."""
    return BacktestRepository(conn).create(
        run_hash=run_hash,
        strategy_id=strategy.strategy_id,
        strategy_version=strategy.version,
        magic_number=strategy.magic_number,
        symbol=strategy.symbol,
        timeframe=strategy.timeframe,
        ingested_at_utc="2020-01-05T00:00:00Z",
        total_net_profit=100.0,
        gross_profit=200.0,
        gross_loss=-100.0,
        total_trades=10,
    )


def _make_campaign(conn: sqlite3.Connection, *, campaign_id: str):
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
    return campaign


def test_post_migration_unbound_campaign_cannot_gain_legacy_authority(
    conn: sqlite3.Connection,
) -> None:
    campaign = CampaignRepository(conn).create(
        campaign_id="post-migration-unbound",
        spec_json="{}",
        limits=_LIMITS,
        train_start_utc="2020-01-01T00:00:00Z",
        train_end_utc="2021-01-01T00:00:00Z",
        validation_start_utc="2021-01-01T00:00:00Z",
        validation_end_utc="2021-06-01T00:00:00Z",
        oos_start_utc="2021-06-01T00:00:00Z",
        oos_end_utc="2022-01-01T00:00:00Z",
        created_at_utc="9999-01-01T00:00:00Z",
    )
    candidate = CandidateRepository(conn).create(
        campaign_id=campaign.id,
        candidate_id="post-migration-candidate",
        params_json="{}",
        generation=1,
        parameter_count=1,
        complexity_score=1.0,
        created_at_utc="2026-08-14T00:00:00Z",
    )
    before = conn.total_changes
    with pytest.raises(IncompleteApprovalEvidenceError, match="without an execution profile"):
        _professional_evidence_if_required(conn, campaign=campaign, candidate=candidate)
    assert conn.total_changes == before


def _make_candidate_at_monte_carlo_passed(
    conn: sqlite3.Connection,
    campaign_row_id: int,
    *,
    candidate_id: str,
    lineage_strategy_id: str | None,
    backtest_id: int | None = None,
):
    """Correctly-staged raw staircase (change
    `state-machine-structural-hardening`): advance a fresh candidate all
    the way to `MONTE_CARLO_PASSED`, inserting each rung's own
    `passed=1` evidence row (via the REAL `WalkForwardResultRepository`/
    `SensitivityResultRepository`/`MonteCarloResultRepository` -- the
    `_seed_walk_forward`/`_seed_sensitivity`/`_seed_monte_carlo` helpers
    below) BEFORE the candidate UPDATE that rung's migration-008
    evidence-required trigger will check for -- mirroring the real
    gates' own insert-before-update ordering exactly. `_seed_all_
    evidence()`/`_seed_walk_forward()`/etc. calls that used to run
    AFTER this constructor (backfilling evidence onto an already-
    MONTE_CARLO_PASSED candidate) are folded in HERE now -- a raw jump
    straight to `MONTE_CARLO_PASSED` with only `oos_results` seeded, the
    way this helper used to work, is no longer constructible once
    migration 008 exists (its own INSERT-origin and evidence-required
    triggers refuse exactly that shape). `TestMissingEvidenceGuard` (and
    one `TestHappyPathAndAtomicity` sibling test with the same shape)
    still needs that OLD, evidence-INCOMPLETE shape -- see
    `_make_candidate_at_monte_carlo_passed_oos_only()` below, used only
    against a `_connect_v7()` connection where migration 008's triggers
    do not yet exist."""
    candidate = CandidateRepository(conn).create(
        campaign_id=campaign_row_id,
        candidate_id=candidate_id,
        params_json="{}",
        generation=1,
        parameter_count=5,
        complexity_score=1.0,
        created_at_utc="2020-01-01T00:00:00Z",
        lineage_strategy_id=lineage_strategy_id,
    )
    if schema.current_version(conn) >= 10:
        conn.execute(
            "UPDATE candidates SET state = 'BACKTESTED' WHERE id = ?", (candidate.id,)
        )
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
        "metrics_json, recorded_at_utc) VALUES (?, ?, ?, 1, '{}', '2020-01-01T00:00:00Z')",
        (campaign_row_id, candidate.id, backtest_id),
    )
    conn.execute(
        "UPDATE candidates SET state = 'OUT_OF_SAMPLE_PASSED' WHERE id = ?", (candidate.id,)
    )
    _seed_walk_forward(conn, candidate.id)
    conn.execute(
        "UPDATE candidates SET state = 'WALK_FORWARD_PASSED' WHERE id = ?", (candidate.id,)
    )
    _seed_sensitivity(conn, candidate.id)
    conn.execute(
        "UPDATE candidates SET state = 'SENSITIVITY_PASSED' WHERE id = ?", (candidate.id,)
    )
    _seed_monte_carlo(conn, candidate.id)
    conn.execute(
        "UPDATE candidates SET state = 'MONTE_CARLO_PASSED' WHERE id = ?", (candidate.id,)
    )
    conn.commit()
    return CandidateRepository(conn).get(candidate_id)


def _make_candidate_at_monte_carlo_passed_oos_only(
    conn: sqlite3.Connection,
    campaign_row_id: int,
    *,
    candidate_id: str,
    lineage_strategy_id: str | None,
):
    """The ORIGINAL (pre-migration-008) shape of
    `_make_candidate_at_monte_carlo_passed()`, kept VERBATIM: force-
    construct a candidate directly AT `MONTE_CARLO_PASSED` with only a
    REAL same-candidate `passed=1` `oos_results` row -- no walk-forward/
    sensitivity/Monte-Carlo evidence. Used EXCLUSIVELY against a
    `_connect_v7()` connection (change `state-machine-structural-
    hardening`): migration 008's INSERT-origin/evidence-required
    triggers refuse this exact raw jump at v8, so the precondition
    states `TestMissingEvidenceGuard` needs (a candidate AT
    `MONTE_CARLO_PASSED` missing one or more upstream evidence rows) are
    only constructible pre-migration-008."""
    candidate = CandidateRepository(conn).create(
        campaign_id=campaign_row_id,
        candidate_id=candidate_id,
        params_json="{}",
        generation=1,
        parameter_count=5,
        complexity_score=1.0,
        created_at_utc="2020-01-01T00:00:00Z",
        lineage_strategy_id=lineage_strategy_id,
    )
    if schema.current_version(conn) >= 10:
        conn.execute(
            "UPDATE candidates SET state = 'BACKTESTED' WHERE id = ?", (candidate.id,)
        )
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
        (campaign_row_id, candidate.id),
    )
    conn.execute(
        "UPDATE candidates SET state = 'MONTE_CARLO_PASSED' WHERE id = ?", (candidate.id,)
    )
    conn.commit()
    return CandidateRepository(conn).get(candidate_id)


def _seed_walk_forward(conn: sqlite3.Connection, candidate_id: int, *, passed: bool = True):
    return WalkForwardResultRepository(conn).insert(
        candidate_id=candidate_id,
        fold_windows_json="[]",
        fold_metrics_json="[]",
        profitable_fold_fraction=1.0,
        max_fold_profit_share=0.2,
        passed=passed,
        recorded_at_utc="2020-02-01T00:00:00Z",
    )


def _seed_sensitivity(conn: sqlite3.Connection, candidate_id: int, *, passed: bool = True):
    return SensitivityResultRepository(conn).insert(
        candidate_id=candidate_id,
        base_params_json="{}",
        grid_points_json="[]",
        grid_metrics_json="[]",
        robust_point_fraction=1.0,
        baseline_net_profit=10.0,
        evaluation_from_utc="2020-01-01",
        evaluation_to_utc="2020-05-31",
        passed=passed,
        recorded_at_utc="2020-02-02T00:00:00Z",
    )


def _seed_monte_carlo(conn: sqlite3.Connection, candidate_id: int, *, passed: bool = True):
    return MonteCarloResultRepository(conn).insert(
        candidate_id=candidate_id,
        passed=passed,
        real_max_drawdown=10.0,
        result_json="{}",
        recorded_at_utc="2020-02-03T00:00:00Z",
    )


def _seed_all_evidence(conn: sqlite3.Connection, candidate_id: int) -> None:
    _seed_walk_forward(conn, candidate_id)
    _seed_sensitivity(conn, candidate_id)
    _seed_monte_carlo(conn, candidate_id)


def _full_setup(conn: sqlite3.Connection, *, suffix: str):
    """Build a fully evidence-complete candidate ready to freeze:
    registered strategy, campaign, candidate at `MONTE_CARLO_PASSED`
    with a matching `lineage_strategy_id`, and all three non-OOS
    evidence rows seeded (the OOS row, plus every rung's own evidence
    row, is inserted by the correctly-staged staircase inside
    `_make_candidate_at_monte_carlo_passed()` -- change
    `state-machine-structural-hardening`, no separate `_seed_all_
    evidence()` call needed anymore, since a second INSERT against the
    SAME candidate_id would now violate `UNIQUE(candidate_id)`)."""
    strategy = _make_strategy(conn, strategy_id=f"strat_{suffix}")
    campaign = _make_campaign(conn, campaign_id=f"camp_{suffix}")
    candidate = _make_candidate_at_monte_carlo_passed(
        conn,
        campaign.id,
        candidate_id=f"cand_{suffix}",
        lineage_strategy_id=strategy.strategy_id,
    )
    return strategy, campaign, candidate


def test_direct_freeze_bypass_refuses_unauthenticated_profile(
    conn: sqlite3.Connection, monkeypatch: pytest.MonkeyPatch,
) -> None:
    strategy, campaign, candidate = _full_setup(conn, suffix="causal_bypass")
    conn.execute("INSERT INTO tester_execution_profiles VALUES "
                 "(1,1,4,'{}',?,'now')", ("1" * 64,))
    conn.execute("INSERT INTO campaign_execution_profiles VALUES (1,?,1,'now')", (campaign.id,))
    monkeypatch.setattr(
        "rtb.campaign.approval_gate._professional_evidence_if_required",
        lambda *_args, **_kwargs: None,
    )
    with pytest.raises(CausalityPreconditionError, match="authority or runtime profile"):
        freeze_approved_package(
            conn, campaign=campaign, candidate=candidate, strategy=strategy,
            code_sha256=_VALID_CODE_SHA256, usage=_SAFE_USAGE,
            now_utc="2020-06-01T00:00:00Z",
        )
    assert ApprovedPackageRepository(conn).get(candidate.id) is None


class _FailAfterSQLProxy:
    """Duck-typed proxy around a real `sqlite3.Connection` (mirrors
    `test_montecarlo_gate.py`'s helper of the same shape). After the
    first `execute()` call whose SQL text contains
    `fail_after_substring` (that statement is allowed to run for real
    first), raises `RuntimeError`."""

    def __init__(self, real_conn: sqlite3.Connection, *, fail_after_substring: str) -> None:
        self._real = real_conn
        self._fail_after_substring = fail_after_substring
        self._triggered = False

    def execute(self, sql: str, params: tuple[Any, ...] = ()) -> sqlite3.Cursor:
        cursor = self._real.execute(sql, params)
        if not self._triggered and self._fail_after_substring in sql:
            self._triggered = True
            raise RuntimeError(f"simulated failure after: {self._fail_after_substring!r}")
        return cursor

    def __getattr__(self, name: str) -> Any:
        return getattr(self._real, name)


class _RecordingProxy:
    """Duck-typed proxy that records every `execute()` SQL statement
    verbatim, then delegates to the real connection -- used to prove
    read-only evidence-table access (no INSERT/UPDATE/DELETE against
    `oos_results`/`walk_forward_results`/`sensitivity_results`/
    `monte_carlo_results`)."""

    def __init__(self, real_conn: sqlite3.Connection) -> None:
        self._real = real_conn
        self.statements: list[str] = []

    def execute(self, sql: str, params: tuple[Any, ...] = ()) -> sqlite3.Cursor:
        self.statements.append(sql)
        return self._real.execute(sql, params)

    def __getattr__(self, name: str) -> Any:
        return getattr(self._real, name)


class TestOwnershipGuard:
    """Task 11.1: ownership mismatch rejected before any write."""

    def test_mismatched_campaign_raises_ownership_error_no_mutation(
        self, conn: sqlite3.Connection
    ) -> None:
        strategy, owning_campaign, candidate = _full_setup(conn, suffix="own_a")
        other_campaign = _make_campaign(conn, campaign_id="camp_own_other")

        with pytest.raises(CandidateOwnershipError):
            freeze_approved_package(
                conn,
                campaign=other_campaign,
                candidate=candidate,
                strategy=strategy,
                code_sha256=_VALID_CODE_SHA256,
                usage=_SAFE_USAGE,
                now_utc="2020-06-01T00:00:00Z",
            )

        reloaded = CandidateRepository(conn).get(candidate.candidate_id)
        assert reloaded.state == CandidateState.MONTE_CARLO_PASSED.value
        assert ApprovedPackageRepository(conn).get(candidate.id) is None


class TestInTransactionFailsLoud:
    """Task 11.2: called inside an open transaction fails loudly, before
    any statement."""

    def test_raises_runtime_error_when_conn_already_in_transaction(
        self, conn: sqlite3.Connection
    ) -> None:
        strategy, campaign, candidate = _full_setup(conn, suffix="txn")

        with db.transaction(conn):
            with pytest.raises(RuntimeError, match="must be called OUTSIDE"):
                freeze_approved_package(
                    conn,
                    campaign=campaign,
                    candidate=candidate,
                    strategy=strategy,
                    code_sha256=_VALID_CODE_SHA256,
                    usage=_SAFE_USAGE,
                    now_utc="2020-06-01T00:00:00Z",
                )

        reloaded = CandidateRepository(conn).get(candidate.candidate_id)
        assert reloaded.state == CandidateState.MONTE_CARLO_PASSED.value
        assert ApprovedPackageRepository(conn).get(candidate.id) is None


class TestIdentityGuard:
    """Task 11.3: `candidate.lineage_strategy_id` is `None` or mismatched
    -> `IncompleteApprovalEvidenceError`, no mutation."""

    def test_none_lineage_strategy_id_rejected(self, conn: sqlite3.Connection) -> None:
        strategy = _make_strategy(conn, strategy_id="strat_identity_none")
        campaign = _make_campaign(conn, campaign_id="camp_identity_none")
        candidate = _make_candidate_at_monte_carlo_passed(
            conn, campaign.id, candidate_id="cand_identity_none", lineage_strategy_id=None
        )

        with pytest.raises(IncompleteApprovalEvidenceError):
            freeze_approved_package(
                conn,
                campaign=campaign,
                candidate=candidate,
                strategy=strategy,
                code_sha256=_VALID_CODE_SHA256,
                usage=_SAFE_USAGE,
                now_utc="2020-06-01T00:00:00Z",
            )

        reloaded = CandidateRepository(conn).get(candidate.candidate_id)
        assert reloaded.state == CandidateState.MONTE_CARLO_PASSED.value
        assert ApprovedPackageRepository(conn).get(candidate.id) is None

    def test_mismatched_lineage_strategy_id_rejected(self, conn: sqlite3.Connection) -> None:
        strategy = _make_strategy(conn, strategy_id="strat_identity_mismatch")
        other_strategy = _make_strategy(conn, strategy_id="strat_identity_other")
        campaign = _make_campaign(conn, campaign_id="camp_identity_mismatch")
        candidate = _make_candidate_at_monte_carlo_passed(
            conn,
            campaign.id,
            candidate_id="cand_identity_mismatch",
            lineage_strategy_id=other_strategy.strategy_id,
        )

        with pytest.raises(IncompleteApprovalEvidenceError):
            freeze_approved_package(
                conn,
                campaign=campaign,
                candidate=candidate,
                strategy=strategy,
                code_sha256=_VALID_CODE_SHA256,
                usage=_SAFE_USAGE,
                now_utc="2020-06-01T00:00:00Z",
            )

        reloaded = CandidateRepository(conn).get(candidate.candidate_id)
        assert reloaded.state == CandidateState.MONTE_CARLO_PASSED.value


class TestVersionedIdentityGuard:
    """F1: guard 0.5 pins only the `strategy_id` business key. When the
    OOS evidence is backtest-linked, `_validate_approval_evidence()`
    ADDITIONALLY binds the supplied strategy's full versioned identity
    (version/magic_number/symbol/timeframe) to the backtest the evidence
    was produced under -- a same-`strategy_id`-but-wrong-VERSION strategy
    is refused with no mutation; the correct version freezes; a
    backtest-less OOS row still freezes on the strategy_id business key
    alone (documented residual limitation)."""

    def test_wrong_version_backtest_linked_oos_rejected_no_mutation(
        self, conn: sqlite3.Connection
    ) -> None:
        strategy_v1 = StrategyRepository(conn).register(
            strategy_id="strat_ver_guard",
            version=1,
            magic_number=next(_next_magic),
            symbol="EURUSD",
            timeframe="M15",
            created_at_utc="2020-01-01T00:00:00Z",
        )
        # A DIFFERENT version of the SAME strategy_id -- globally-unique
        # new magic_number, same business key, divergent versioned
        # identity. Guard 0.5 (strategy_id-only) passes for this object.
        strategy_v2 = StrategyRepository(conn).register(
            strategy_id="strat_ver_guard",
            version=2,
            magic_number=next(_next_magic),
            symbol="EURUSD",
            timeframe="M15",
            created_at_utc="2020-01-02T00:00:00Z",
        )
        assert strategy_v2.magic_number != strategy_v1.magic_number
        campaign = _make_campaign(conn, campaign_id="camp_ver_guard")
        backtest = _make_backtest(conn, strategy=strategy_v1, run_hash="run_ver_guard")
        candidate = _make_candidate_at_monte_carlo_passed(
            conn,
            campaign.id,
            candidate_id="cand_ver_guard",
            lineage_strategy_id="strat_ver_guard",
            backtest_id=backtest.id,
        )

        with pytest.raises(IncompleteApprovalEvidenceError):
            freeze_approved_package(
                conn,
                campaign=campaign,
                candidate=candidate,
                strategy=strategy_v2,
                code_sha256=_VALID_CODE_SHA256,
                usage=_SAFE_USAGE,
                now_utc="2020-06-01T00:00:00Z",
            )

        reloaded = CandidateRepository(conn).get(candidate.candidate_id)
        assert reloaded.state == CandidateState.MONTE_CARLO_PASSED.value
        assert ApprovedPackageRepository(conn).get(candidate.id) is None

    def test_correct_version_backtest_linked_oos_freezes(
        self, conn: sqlite3.Connection
    ) -> None:
        strategy = StrategyRepository(conn).register(
            strategy_id="strat_ver_ok",
            version=1,
            magic_number=next(_next_magic),
            symbol="EURUSD",
            timeframe="M15",
            created_at_utc="2020-01-01T00:00:00Z",
        )
        campaign = _make_campaign(conn, campaign_id="camp_ver_ok")
        backtest = _make_backtest(conn, strategy=strategy, run_hash="run_ver_ok")
        candidate = _make_candidate_at_monte_carlo_passed(
            conn,
            campaign.id,
            candidate_id="cand_ver_ok",
            lineage_strategy_id="strat_ver_ok",
            backtest_id=backtest.id,
        )

        updated, package = freeze_approved_package(
            conn,
            campaign=campaign,
            candidate=candidate,
            strategy=strategy,
            code_sha256=_VALID_CODE_SHA256,
            usage=_SAFE_USAGE,
            now_utc="2020-06-01T00:00:00Z",
        )

        assert updated.state == CandidateState.APPROVED_FOR_DEMO.value
        assert ApprovedPackageRepository(conn).get(candidate.id) is not None

    def test_backtest_less_oos_still_freezes_documented_residual(
        self, conn: sqlite3.Connection
    ) -> None:
        # `_full_setup`'s candidate carries a backtest-less (NULL
        # backtest_id) OOS row, so the versioned-identity binding does not
        # apply -- only the strategy_id business key is verified, and the
        # freeze succeeds (documented residual limitation).
        strategy, campaign, candidate = _full_setup(conn, suffix="ver_none")

        updated, _package = freeze_approved_package(
            conn,
            campaign=campaign,
            candidate=candidate,
            strategy=strategy,
            code_sha256=_VALID_CODE_SHA256,
            usage=_SAFE_USAGE,
            now_utc="2020-06-01T00:00:00Z",
        )

        assert updated.state == CandidateState.APPROVED_FOR_DEMO.value
        assert ApprovedPackageRepository(conn).get(candidate.id) is not None

    def test_only_timeframe_divergent_rejected_isolates_field(
        self, conn: sqlite3.Connection
    ) -> None:
        # Field-isolation: build a `strategy` object that matches the
        # backtest on EVERY identity field EXCEPT `timeframe` (same
        # strategy_id -> guard 0.5 passes; same magic_number/version/symbol
        # -> those three do not trip F1), so the rejection is attributable
        # to `timeframe` ALONE. A regression that dropped only the timeframe
        # comparison would let this freeze succeed.
        registered = StrategyRepository(conn).register(
            strategy_id="strat_iso_tf",
            version=1,
            magic_number=next(_next_magic),
            symbol="EURUSD",
            timeframe="M15",
            created_at_utc="2020-01-01T00:00:00Z",
        )
        campaign = _make_campaign(conn, campaign_id="camp_iso_tf")
        backtest = _make_backtest(conn, strategy=registered, run_hash="run_iso_tf")
        candidate = _make_candidate_at_monte_carlo_passed(
            conn,
            campaign.id,
            candidate_id="cand_iso_tf",
            lineage_strategy_id="strat_iso_tf",
            backtest_id=backtest.id,
        )
        divergent = Strategy(
            id=registered.id,
            strategy_id=registered.strategy_id,
            version=registered.version,
            magic_number=registered.magic_number,
            symbol=registered.symbol,
            timeframe="H1",  # the ONE divergent field
            created_at_utc=registered.created_at_utc,
        )

        with pytest.raises(IncompleteApprovalEvidenceError) as excinfo:
            freeze_approved_package(
                conn,
                campaign=campaign,
                candidate=candidate,
                strategy=divergent,
                code_sha256=_VALID_CODE_SHA256,
                usage=_SAFE_USAGE,
                now_utc="2020-06-01T00:00:00Z",
            )
        message = str(excinfo.value)
        assert "timeframe" in message
        for other in ("version", "magic_number", "symbol"):
            assert f"{other} (strategy=" not in message
        assert ApprovedPackageRepository(conn).get(candidate.id) is None

    def test_only_symbol_divergent_rejected_isolates_field(
        self, conn: sqlite3.Connection
    ) -> None:
        # Same field-isolation shape as above, for `symbol` alone.
        registered = StrategyRepository(conn).register(
            strategy_id="strat_iso_sym",
            version=1,
            magic_number=next(_next_magic),
            symbol="EURUSD",
            timeframe="M15",
            created_at_utc="2020-01-01T00:00:00Z",
        )
        campaign = _make_campaign(conn, campaign_id="camp_iso_sym")
        backtest = _make_backtest(conn, strategy=registered, run_hash="run_iso_sym")
        candidate = _make_candidate_at_monte_carlo_passed(
            conn,
            campaign.id,
            candidate_id="cand_iso_sym",
            lineage_strategy_id="strat_iso_sym",
            backtest_id=backtest.id,
        )
        divergent = Strategy(
            id=registered.id,
            strategy_id=registered.strategy_id,
            version=registered.version,
            magic_number=registered.magic_number,
            symbol="GBPUSD",  # the ONE divergent field
            timeframe=registered.timeframe,
            created_at_utc=registered.created_at_utc,
        )

        with pytest.raises(IncompleteApprovalEvidenceError) as excinfo:
            freeze_approved_package(
                conn,
                campaign=campaign,
                candidate=candidate,
                strategy=divergent,
                code_sha256=_VALID_CODE_SHA256,
                usage=_SAFE_USAGE,
                now_utc="2020-06-01T00:00:00Z",
            )
        message = str(excinfo.value)
        assert "symbol" in message
        for other in ("version", "magic_number", "timeframe"):
            assert f"{other} (strategy=" not in message
        assert ApprovedPackageRepository(conn).get(candidate.id) is None


class TestCodeSha256FormatGuard:
    def test_malformed_code_sha256_raises_value_error_no_mutation(
        self, conn: sqlite3.Connection
    ) -> None:
        strategy, campaign, candidate = _full_setup(conn, suffix="badsha")

        with pytest.raises(ValueError):
            freeze_approved_package(
                conn,
                campaign=campaign,
                candidate=candidate,
                strategy=strategy,
                code_sha256="not-a-valid-digest",
                usage=_SAFE_USAGE,
                now_utc="2020-06-01T00:00:00Z",
            )

        reloaded = CandidateRepository(conn).get(candidate.candidate_id)
        assert reloaded.state == CandidateState.MONTE_CARLO_PASSED.value
        assert ApprovedPackageRepository(conn).get(candidate.id) is None


class TestMissingEvidenceGuard:
    """Tasks 11.4-11.8: each of the four evidence rows, missing, failed,
    or mis-bound, is refused with no mutation and no approved_packages
    row.

    Change `state-machine-structural-hardening`: every test in this
    class needs a candidate AT `MONTE_CARLO_PASSED` missing (or holding
    a `passed=0`) one or more upstream evidence rows -- a precondition
    state migration 008's own INSERT-origin/evidence-required triggers
    make UNCONSTRUCTIBLE at v8. This class therefore overrides the
    module-level `conn` fixture with a `_connect_v7()`-pinned connection
    (migration 008 never applied) and uses the OLD, verbatim raw-jump
    constructor `_make_candidate_at_monte_carlo_passed_oos_only()`
    instead of the new correctly-staged staircase -- keeping this
    defense-in-depth layer (`_validate_approval_evidence()`, evaluated
    entirely independently of migration 008) proven in isolation, the
    same way `test_storage_schema_migration_004/005/006.py` pin their
    own `target_version=` for fixtures tied to an earlier migration."""

    @pytest.fixture
    def conn(self) -> sqlite3.Connection:
        return _connect_v7()

    def test_missing_oos_evidence_rejected(self, conn: sqlite3.Connection) -> None:
        """A candidate that never reached a same-candidate passed=1
        oos_results row (impossible to construct AT MONTE_CARLO_PASSED
        via the legitimate DB path -- migration 002 already blocks it),
        so this is exercised via the gate's evidence guard directly
        against a candidate belonging to the SAME campaign as one that
        legitimately holds the campaign's one-per-campaign OOS row: the
        oos_results row exists but is bound to a DIFFERENT candidate_id
        (spec: OOS bound to candidate.id, not just campaign)."""
        strategy = _make_strategy(conn, strategy_id="strat_missing_oos")
        campaign = _make_campaign(conn, campaign_id="camp_missing_oos")
        # A second candidate in the SAME campaign, created BEFORE the
        # campaign's OOS is touched (candidate generation is refused
        # once a campaign has an oos_results row) -- left at IDEA.
        other = CandidateRepository(conn).create(
            campaign_id=campaign.id,
            candidate_id="cand_missing_oos_other",
            params_json="{}",
            generation=1,
            parameter_count=5,
            complexity_score=1.0,
            created_at_utc="2020-01-01T00:00:00Z",
            lineage_strategy_id=strategy.strategy_id,
        )
        owner = _make_candidate_at_monte_carlo_passed_oos_only(
            conn, campaign.id, candidate_id="cand_missing_oos_owner",
            lineage_strategy_id=strategy.strategy_id,
        )
        _seed_all_evidence(conn, owner.id)
        # The campaign's OOS row belongs to `owner`, not `other`.

        with pytest.raises(IncompleteApprovalEvidenceError):
            freeze_approved_package(
                conn,
                campaign=campaign,
                candidate=other,
                strategy=strategy,
                code_sha256=_VALID_CODE_SHA256,
                usage=_SAFE_USAGE,
                now_utc="2020-06-01T00:00:00Z",
            )

        assert ApprovedPackageRepository(conn).get(other.id) is None
        reloaded = CandidateRepository(conn).get("cand_missing_oos_other")
        assert reloaded.state == "IDEA"

    def test_missing_walk_forward_evidence_rejected(self, conn: sqlite3.Connection) -> None:
        strategy = _make_strategy(conn, strategy_id="strat_missing_wf")
        campaign = _make_campaign(conn, campaign_id="camp_missing_wf")
        candidate = _make_candidate_at_monte_carlo_passed_oos_only(
            conn, campaign.id, candidate_id="cand_missing_wf",
            lineage_strategy_id=strategy.strategy_id,
        )
        _seed_sensitivity(conn, candidate.id)
        _seed_monte_carlo(conn, candidate.id)

        with pytest.raises(IncompleteApprovalEvidenceError):
            freeze_approved_package(
                conn,
                campaign=campaign,
                candidate=candidate,
                strategy=strategy,
                code_sha256=_VALID_CODE_SHA256,
                usage=_SAFE_USAGE,
                now_utc="2020-06-01T00:00:00Z",
            )

        reloaded = CandidateRepository(conn).get(candidate.candidate_id)
        assert reloaded.state == CandidateState.MONTE_CARLO_PASSED.value
        assert ApprovedPackageRepository(conn).get(candidate.id) is None

    def test_missing_sensitivity_evidence_rejected(self, conn: sqlite3.Connection) -> None:
        strategy = _make_strategy(conn, strategy_id="strat_missing_sens")
        campaign = _make_campaign(conn, campaign_id="camp_missing_sens")
        candidate = _make_candidate_at_monte_carlo_passed_oos_only(
            conn, campaign.id, candidate_id="cand_missing_sens",
            lineage_strategy_id=strategy.strategy_id,
        )
        _seed_walk_forward(conn, candidate.id)
        _seed_monte_carlo(conn, candidate.id)

        with pytest.raises(IncompleteApprovalEvidenceError):
            freeze_approved_package(
                conn,
                campaign=campaign,
                candidate=candidate,
                strategy=strategy,
                code_sha256=_VALID_CODE_SHA256,
                usage=_SAFE_USAGE,
                now_utc="2020-06-01T00:00:00Z",
            )

        reloaded = CandidateRepository(conn).get(candidate.candidate_id)
        assert reloaded.state == CandidateState.MONTE_CARLO_PASSED.value
        assert ApprovedPackageRepository(conn).get(candidate.id) is None

    def test_missing_monte_carlo_evidence_rejected(self, conn: sqlite3.Connection) -> None:
        strategy = _make_strategy(conn, strategy_id="strat_missing_mc")
        campaign = _make_campaign(conn, campaign_id="camp_missing_mc")
        candidate = _make_candidate_at_monte_carlo_passed_oos_only(
            conn, campaign.id, candidate_id="cand_missing_mc",
            lineage_strategy_id=strategy.strategy_id,
        )
        _seed_walk_forward(conn, candidate.id)
        _seed_sensitivity(conn, candidate.id)

        with pytest.raises(IncompleteApprovalEvidenceError):
            freeze_approved_package(
                conn,
                campaign=campaign,
                candidate=candidate,
                strategy=strategy,
                code_sha256=_VALID_CODE_SHA256,
                usage=_SAFE_USAGE,
                now_utc="2020-06-01T00:00:00Z",
            )

        reloaded = CandidateRepository(conn).get(candidate.candidate_id)
        assert reloaded.state == CandidateState.MONTE_CARLO_PASSED.value
        assert ApprovedPackageRepository(conn).get(candidate.id) is None

    @pytest.mark.parametrize("which", ["walk_forward", "sensitivity", "monte_carlo"])
    def test_failed_evidence_row_present_but_not_passed_rejected(
        self, conn: sqlite3.Connection, which: str
    ) -> None:
        strategy = _make_strategy(conn, strategy_id=f"strat_failed_{which}")
        campaign = _make_campaign(conn, campaign_id=f"camp_failed_{which}")
        candidate = _make_candidate_at_monte_carlo_passed_oos_only(
            conn, campaign.id, candidate_id=f"cand_failed_{which}",
            lineage_strategy_id=strategy.strategy_id,
        )
        _seed_walk_forward(conn, candidate.id, passed=(which != "walk_forward"))
        _seed_sensitivity(conn, candidate.id, passed=(which != "sensitivity"))
        _seed_monte_carlo(conn, candidate.id, passed=(which != "monte_carlo"))

        with pytest.raises(IncompleteApprovalEvidenceError):
            freeze_approved_package(
                conn,
                campaign=campaign,
                candidate=candidate,
                strategy=strategy,
                code_sha256=_VALID_CODE_SHA256,
                usage=_SAFE_USAGE,
                now_utc="2020-06-01T00:00:00Z",
            )

        reloaded = CandidateRepository(conn).get(candidate.candidate_id)
        assert reloaded.state == CandidateState.MONTE_CARLO_PASSED.value
        assert ApprovedPackageRepository(conn).get(candidate.id) is None


class TestHappyPathAndAtomicity:
    """Tasks 12.1-12.7: evidence-complete freeze succeeds; insert-before-
    update ordering; migration-002 OOS-lock trigger still fires;
    mid-write rollback + retry; read-only evidence access; no reject
    branch; package identity follows version."""

    def test_evidence_complete_candidate_freezes_no_numeric_criterion(
        self, conn: sqlite3.Connection
    ) -> None:
        strategy, campaign, candidate = _full_setup(conn, suffix="happy")

        updated, package = freeze_approved_package(
            conn,
            campaign=campaign,
            candidate=candidate,
            strategy=strategy,
            code_sha256=_VALID_CODE_SHA256,
            usage=_SAFE_USAGE,
            now_utc="2020-06-01T00:00:00Z",
        )

        assert updated.state == CandidateState.APPROVED_FOR_DEMO.value
        reloaded = CandidateRepository(conn).get(candidate.candidate_id)
        assert reloaded.state == CandidateState.APPROVED_FOR_DEMO.value

        stored = ApprovedPackageRepository(conn).get(candidate.id)
        assert stored is not None
        assert stored.id == package.id
        assert stored.code_sha256 == _VALID_CODE_SHA256
        assert len(stored.package_sha256) == 64

        logs = TransitionLogRepository(conn).list_for_campaign(campaign.id)
        candidate_logs = [log for log in logs if log.candidate_id == candidate.id]
        assert len(candidate_logs) == 1
        assert candidate_logs[0].from_state == CandidateState.MONTE_CARLO_PASSED.value
        assert candidate_logs[0].to_state == CandidateState.APPROVED_FOR_DEMO.value

        # Campaign untouched (no reject branch exists in this gate).
        reloaded_campaign = CampaignRepository(conn).get(campaign.campaign_id)
        assert reloaded_campaign.state == "ACTIVE"

    def test_stored_package_self_verifies_against_the_persisted_manifest(
        self, conn: sqlite3.Connection
    ) -> None:
        """Judgment Day Fix 3: behavior-first self-verification against
        the STORED row, not just the pure builder -- proves the central
        "re-hashes forever" property (`rtb.campaign.manifest`'s own
        module docstring) holds for what actually landed in the
        database, end to end through the freeze gate."""
        strategy, campaign, candidate = _full_setup(conn, suffix="selfverify")

        freeze_approved_package(
            conn,
            campaign=campaign,
            candidate=candidate,
            strategy=strategy,
            code_sha256=_VALID_CODE_SHA256,
            usage=_SAFE_USAGE,
            now_utc="2020-06-01T00:00:00Z",
        )

        stored = ApprovedPackageRepository(conn).get(candidate.id)
        assert stored is not None
        assert (
            hashlib.sha256(stored.manifest_json.encode("utf-8")).hexdigest()
            == stored.package_sha256
        )

        manifest = json.loads(stored.manifest_json)
        frozen_candidate = CandidateRepository(conn).get(candidate.candidate_id)
        assert manifest["identity"]["strategy_id"] == strategy.strategy_id
        assert manifest["identity"]["version"] == strategy.version
        assert manifest["identity"]["magic_number"] == strategy.magic_number
        assert manifest["identity"]["symbol"] == strategy.symbol
        assert manifest["identity"]["timeframe"] == strategy.timeframe
        assert manifest["candidate"]["candidate_id"] == frozen_candidate.candidate_id
        assert manifest["candidate"]["campaign_id"] == campaign.campaign_id
        assert manifest["candidate"]["params_json"] == frozen_candidate.params_json
        assert manifest["candidate"]["generation"] == frozen_candidate.generation
        assert manifest["candidate"]["parameter_count"] == frozen_candidate.parameter_count
        assert manifest["candidate"]["complexity_score"] == repr(
            frozen_candidate.complexity_score
        )
        assert manifest["code_sha256"] == _VALID_CODE_SHA256
        assert manifest["evidence"]["oos"]["passed"] == 1
        assert manifest["evidence"]["walk_forward"]["passed"] == 1
        assert manifest["evidence"]["sensitivity"]["passed"] == 1
        assert manifest["evidence"]["monte_carlo"]["passed"] == 1

    def test_insert_before_update_ordering_backed_by_structural_lock(
        self, conn: sqlite3.Connection
    ) -> None:
        """A successful freeze is itself proof of insert-before-update
        ordering: migration 007's `candidates_approved_for_demo_requires_
        package` trigger would abort the candidate UPDATE if the
        `approved_packages` row were not already present at that exact
        moment -- see `test_storage_schema_migration_007.py` for the
        trigger's own dedicated, lower-level coverage."""
        strategy, campaign, candidate = _full_setup(conn, suffix="order")

        freeze_approved_package(
            conn,
            campaign=campaign,
            candidate=candidate,
            strategy=strategy,
            code_sha256=_VALID_CODE_SHA256,
            usage=_SAFE_USAGE,
            now_utc="2020-06-01T00:00:00Z",
        )

        assert ApprovedPackageRepository(conn).get(candidate.id) is not None
        reloaded = CandidateRepository(conn).get(candidate.candidate_id)
        assert reloaded.state == CandidateState.APPROVED_FOR_DEMO.value

    def test_approved_packages_insert_side_evidence_guard_gates_the_same_bypass_shape(
        self, conn: sqlite3.Connection
    ) -> None:
        """Judgment Day Fix 1, exercised from this module's own fixtures:
        the raw 2-statement bypass -- INSERT an `approved_packages` row
        for a candidate lacking the evidence chain, then UPDATE that
        candidate's state to `APPROVED_FOR_DEMO` -- is now refused at the
        FIRST statement, by `approved_packages_insert_requires_full_
        evidence`. This supersedes the pre-Fix-1 version of this test
        (which seeded no evidence at all and asserted migration 002's
        `candidates_oos_passed_requires_passed_result` UPDATE trigger
        alone blocked the second statement): with the insert-side guard
        in place, a candidate can never legally acquire an
        `approved_packages` row without a same-candidate passed=1
        `oos_results` row in the first place, so that UPDATE-side
        trigger can no longer be exercised via this bypass shape at all
        -- see `test_storage_schema_migration_007.py`'s own dedicated,
        lower-level coverage of both triggers."""
        campaign = _make_campaign(conn, campaign_id="camp_oos_still_fires")
        candidate = CandidateRepository(conn).create(
            campaign_id=campaign.id,
            candidate_id="cand_oos_still_fires",
            params_json="{}",
            generation=1,
            parameter_count=5,
            complexity_score=1.0,
            created_at_utc="2020-01-01T00:00:00Z",
        )

        with pytest.raises(sqlite3.IntegrityError):
            ApprovedPackageRepository(conn).insert(
                candidate_id=candidate.id,
                manifest_json="{}",
                code_sha256=_VALID_CODE_SHA256,
                package_sha256="b" * 64,
                recorded_at_utc="2020-01-01T00:00:00Z",
            )
        assert ApprovedPackageRepository(conn).get(candidate.id) is None

        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "UPDATE candidates SET state = 'APPROVED_FOR_DEMO' WHERE id = ?",
                (candidate.id,),
            )

    def test_mid_write_failure_after_candidate_update_rolls_back_and_retry_succeeds(
        self, conn: sqlite3.Connection
    ) -> None:
        strategy, campaign, candidate = _full_setup(conn, suffix="atomic1")
        proxy = _FailAfterSQLProxy(conn, fail_after_substring="UPDATE candidates SET state")

        with pytest.raises(RuntimeError, match="simulated failure after"):
            freeze_approved_package(
                proxy,
                campaign=campaign,
                candidate=candidate,
                strategy=strategy,
                code_sha256=_VALID_CODE_SHA256,
                usage=_SAFE_USAGE,
                now_utc="2020-06-01T00:00:00Z",
            )

        assert conn.in_transaction is False
        reloaded = CandidateRepository(conn).get(candidate.candidate_id)
        assert reloaded.state == CandidateState.MONTE_CARLO_PASSED.value
        assert ApprovedPackageRepository(conn).get(candidate.id) is None
        logs = TransitionLogRepository(conn).list_for_campaign(campaign.id)
        assert len(logs) == 0

        updated, package = freeze_approved_package(
            conn,
            campaign=campaign,
            candidate=reloaded,
            strategy=strategy,
            code_sha256=_VALID_CODE_SHA256,
            usage=_SAFE_USAGE,
            now_utc="2020-06-01T00:00:01Z",
        )
        assert updated.state == CandidateState.APPROVED_FOR_DEMO.value
        assert ApprovedPackageRepository(conn).get(candidate.id) is not None
        assert ApprovedPackageRepository(conn).get(candidate.id).id == package.id

    def test_mid_write_failure_after_transition_log_append_rolls_back_and_retry_succeeds(
        self, conn: sqlite3.Connection
    ) -> None:
        strategy, campaign, candidate = _full_setup(conn, suffix="atomic2")
        proxy = _FailAfterSQLProxy(conn, fail_after_substring="INSERT INTO transition_log")

        with pytest.raises(RuntimeError, match="simulated failure after"):
            freeze_approved_package(
                proxy,
                campaign=campaign,
                candidate=candidate,
                strategy=strategy,
                code_sha256=_VALID_CODE_SHA256,
                usage=_SAFE_USAGE,
                now_utc="2020-06-01T00:00:00Z",
            )

        assert conn.in_transaction is False
        reloaded = CandidateRepository(conn).get(candidate.candidate_id)
        assert reloaded.state == CandidateState.MONTE_CARLO_PASSED.value
        assert ApprovedPackageRepository(conn).get(candidate.id) is None

        updated, package = freeze_approved_package(
            conn,
            campaign=campaign,
            candidate=reloaded,
            strategy=strategy,
            code_sha256=_VALID_CODE_SHA256,
            usage=_SAFE_USAGE,
            now_utc="2020-06-01T00:00:01Z",
        )
        assert updated.state == CandidateState.APPROVED_FOR_DEMO.value
        assert package is not None

    def test_gate_issues_zero_writes_against_evidence_tables(
        self, conn: sqlite3.Connection
    ) -> None:
        strategy, campaign, candidate = _full_setup(conn, suffix="readonly")
        proxy = _RecordingProxy(conn)

        freeze_approved_package(
            proxy,
            campaign=campaign,
            candidate=candidate,
            strategy=strategy,
            code_sha256=_VALID_CODE_SHA256,
            usage=_SAFE_USAGE,
            now_utc="2020-06-01T00:00:00Z",
        )

        evidence_tables = (
            "oos_results",
            "walk_forward_results",
            "sensitivity_results",
            "monte_carlo_results",
        )
        for sql in proxy.statements:
            upper = sql.upper()
            if any(table in sql for table in evidence_tables):
                assert not upper.startswith("INSERT"), sql
                assert not upper.startswith("UPDATE"), sql
                assert not upper.startswith("DELETE"), sql

    def test_missing_evidence_failure_never_touches_campaign_state(
        self, conn: sqlite3.Connection
    ) -> None:
        """Change `state-machine-structural-hardening`: this precondition
        (a candidate AT `MONTE_CARLO_PASSED` with no evidence beyond the
        `oos_results` row) is UNCONSTRUCTIBLE at v8 -- same reasoning as
        `TestMissingEvidenceGuard` above -- so this test builds its own
        `_connect_v7()` connection instead of using the module-level
        (v8) `conn` fixture parameter."""
        conn = _connect_v7()
        strategy = _make_strategy(conn, strategy_id="strat_no_reject")
        campaign = _make_campaign(conn, campaign_id="camp_no_reject")
        candidate = _make_candidate_at_monte_carlo_passed_oos_only(
            conn, campaign.id, candidate_id="cand_no_reject",
            lineage_strategy_id=strategy.strategy_id,
        )
        # No evidence seeded at all beyond the OOS row.

        with pytest.raises(IncompleteApprovalEvidenceError):
            freeze_approved_package(
                conn,
                campaign=campaign,
                candidate=candidate,
                strategy=strategy,
                code_sha256=_VALID_CODE_SHA256,
                usage=_SAFE_USAGE,
                now_utc="2020-06-01T00:00:00Z",
            )

        reloaded_campaign = CampaignRepository(conn).get(campaign.campaign_id)
        assert reloaded_campaign.state == "ACTIVE"
        logs = TransitionLogRepository(conn).list_for_campaign(campaign.id)
        assert len(logs) == 0

    def test_package_identity_follows_version_two_candidates_two_packages(
        self, conn: sqlite3.Connection
    ) -> None:
        strategy_a, campaign_a, candidate_a = _full_setup(conn, suffix="ver_a")
        strategy_b, campaign_b, candidate_b = _full_setup(conn, suffix="ver_b")

        _, package_a = freeze_approved_package(
            conn,
            campaign=campaign_a,
            candidate=candidate_a,
            strategy=strategy_a,
            code_sha256=_VALID_CODE_SHA256,
            usage=_SAFE_USAGE,
            now_utc="2020-06-01T00:00:00Z",
        )
        before_b = ApprovedPackageRepository(conn).get(candidate_a.id)

        _, package_b = freeze_approved_package(
            conn,
            campaign=campaign_b,
            candidate=candidate_b,
            strategy=strategy_b,
            code_sha256="c" * 64,
            usage=_SAFE_USAGE,
            now_utc="2020-06-01T00:00:01Z",
        )

        assert package_a.id != package_b.id
        after_b = ApprovedPackageRepository(conn).get(candidate_a.id)
        assert after_b == before_b  # candidate A's own row is untouched

        all_ids = {
            ApprovedPackageRepository(conn).get(candidate_a.id).id,
            ApprovedPackageRepository(conn).get(candidate_b.id).id,
        }
        assert len(all_ids) == 2


class TestCampaignAndCandidateStateGuardsInsideTransaction:
    """Fresh-state guards re-checked inside the atomic block."""

    def test_campaign_not_active_refused(self, conn: sqlite3.Connection) -> None:
        strategy, campaign, candidate = _full_setup(conn, suffix="closed")
        conn.execute(
            "UPDATE campaigns SET state = 'CAMPAIGN_REJECTED' WHERE id = ?", (campaign.id,)
        )
        conn.commit()
        reloaded_campaign = CampaignRepository(conn).get(campaign.campaign_id)

        with pytest.raises(CampaignClosedError):
            freeze_approved_package(
                conn,
                campaign=reloaded_campaign,
                candidate=candidate,
                strategy=strategy,
                code_sha256=_VALID_CODE_SHA256,
                usage=_SAFE_USAGE,
                now_utc="2020-06-01T00:00:00Z",
            )

        assert ApprovedPackageRepository(conn).get(candidate.id) is None

    def test_candidate_not_monte_carlo_passed_refused(self, conn: sqlite3.Connection) -> None:
        strategy = _make_strategy(conn, strategy_id="strat_wrong_state")
        campaign = _make_campaign(conn, campaign_id="camp_wrong_state")
        candidate = CandidateRepository(conn).create(
            campaign_id=campaign.id,
            candidate_id="cand_wrong_state",
            params_json="{}",
            generation=1,
            parameter_count=5,
            complexity_score=1.0,
            created_at_utc="2020-01-01T00:00:00Z",
            lineage_strategy_id=strategy.strategy_id,
        )

        with pytest.raises(IncompleteApprovalEvidenceError):
            freeze_approved_package(
                conn,
                campaign=campaign,
                candidate=candidate,
                strategy=strategy,
                code_sha256=_VALID_CODE_SHA256,
                usage=_SAFE_USAGE,
                now_utc="2020-06-01T00:00:00Z",
            )

        reloaded = CandidateRepository(conn).get("cand_wrong_state")
        assert reloaded.state == "IDEA"


class TestManifestBuiltFromFreshCandidateRead:
    """Judgment Day Fix 2: the manifest is built from a FRESH in-
    transaction read of the candidate row, not from the caller-supplied
    `Candidate` object -- a stale/divergent caller-supplied candidate
    does not change the frozen manifest; the persisted row wins."""

    def test_stale_caller_supplied_candidate_does_not_change_frozen_manifest(
        self, conn: sqlite3.Connection
    ) -> None:
        strategy, campaign, candidate = _full_setup(conn, suffix="stale")

        # A caller-supplied `Candidate` object that diverges from what is
        # actually persisted -- simulating a stale in-memory read from
        # before some other event updated bookkeeping fields. Only the
        # fields `build_manifest()` embeds are perturbed; ownership/state/
        # identity binding stay valid so every guard before the manifest
        # build still passes.
        stale_candidate = dataclasses.replace(
            candidate,
            params_json='{"period": 999, "stale": true}',
            generation=999,
            optimization_passes=999,
            parameter_count=999,
            complexity_score=12345.6789,
        )
        assert stale_candidate.params_json != candidate.params_json
        assert stale_candidate.generation != candidate.generation
        assert stale_candidate.complexity_score != candidate.complexity_score

        freeze_approved_package(
            conn,
            campaign=campaign,
            candidate=stale_candidate,
            strategy=strategy,
            code_sha256=_VALID_CODE_SHA256,
            usage=_SAFE_USAGE,
            now_utc="2020-06-01T00:00:00Z",
        )

        stored = ApprovedPackageRepository(conn).get(candidate.id)
        assert stored is not None
        manifest = json.loads(stored.manifest_json)

        # The frozen manifest reflects the PERSISTED row (`candidate`,
        # unchanged in the database), never the stale caller-supplied
        # object's divergent field values.
        assert manifest["candidate"]["params_json"] == candidate.params_json
        assert manifest["candidate"]["generation"] == candidate.generation
        assert (
            manifest["candidate"]["optimization_passes"] == candidate.optimization_passes
        )
        assert manifest["candidate"]["parameter_count"] == candidate.parameter_count
        assert manifest["candidate"]["complexity_score"] == repr(candidate.complexity_score)
        assert manifest["candidate"]["params_json"] != stale_candidate.params_json
        assert manifest["candidate"]["generation"] != stale_candidate.generation
        assert manifest["candidate"]["complexity_score"] != repr(
            stale_candidate.complexity_score
        )

        # Self-verification still holds against the persisted-row-derived
        # manifest.
        assert (
            hashlib.sha256(stored.manifest_json.encode("utf-8")).hexdigest()
            == stored.package_sha256
        )

    def test_stale_caller_candidate_with_divergent_lineage_is_rejected_by_fresh_recheck(
        self, conn: sqlite3.Connection
    ) -> None:
        """Judgment Day round-2 Fix 2: guard 0.5 (step 0.5, on the
        caller-supplied `candidate` argument) is only a fail-fast
        pre-check -- it is NOT authoritative. A stale caller-supplied
        candidate whose `lineage_strategy_id` happens to match `strategy`
        must still be refused if the PERSISTED row's own
        `lineage_strategy_id` diverges from `strategy`: the fresh
        in-transaction re-check (step b.5) is what actually gates the
        freeze, and it is evaluated against the same fresh row the
        manifest is built from."""
        strategy = _make_strategy(conn, strategy_id="strat_fresh_identity")
        other_strategy = _make_strategy(conn, strategy_id="strat_fresh_identity_other")
        campaign = _make_campaign(conn, campaign_id="camp_fresh_identity")
        # The row actually persisted in `candidates` is bound to
        # `other_strategy`, NOT `strategy`.
        candidate = _make_candidate_at_monte_carlo_passed(
            conn,
            campaign.id,
            candidate_id="cand_fresh_identity",
            lineage_strategy_id=other_strategy.strategy_id,
        )

        # The caller's own in-memory copy is stale: it claims a
        # `lineage_strategy_id` that matches `strategy`, so guard 0.5
        # (evaluated on this object) passes -- but the persisted row
        # never actually matched `strategy`.
        stale_candidate = dataclasses.replace(
            candidate, lineage_strategy_id=strategy.strategy_id
        )
        assert stale_candidate.lineage_strategy_id != candidate.lineage_strategy_id

        with pytest.raises(IncompleteApprovalEvidenceError):
            freeze_approved_package(
                conn,
                campaign=campaign,
                candidate=stale_candidate,
                strategy=strategy,
                code_sha256=_VALID_CODE_SHA256,
                usage=_SAFE_USAGE,
                now_utc="2020-06-01T00:00:00Z",
            )

        reloaded = CandidateRepository(conn).get(candidate.candidate_id)
        assert reloaded.state == CandidateState.MONTE_CARLO_PASSED.value
        assert reloaded.lineage_strategy_id == other_strategy.strategy_id
        assert ApprovedPackageRepository(conn).get(candidate.id) is None


class TestFCManifestSealsPersistedCampaignId:
    """F-C (change `phase-6-backtests-immutability`): the frozen manifest
    seals the PERSISTED `campaign_id` string, never a forged/divergent
    caller `campaign.campaign_id`. The gate re-reads `campaign_id` fresh
    inside its transaction and builds the manifest from that value (the
    persisted `campaign_id` is immutable via migration 012), so a caller
    cannot launder a different `campaign_id` string into the immutable,
    checksummed package -- same spirit as JD-R2's fresh-candidate fix for
    the rest of the manifest's identity fields."""

    def test_forged_caller_campaign_id_is_not_sealed_into_manifest(
        self, conn: sqlite3.Connection
    ) -> None:
        strategy, campaign, candidate = _full_setup(conn, suffix="fc_seal")
        # The persisted campaigns row's campaign_id is "camp_fc_seal". A
        # forged caller object keeps the SAME row `id` (so ownership/state
        # guards, which key on `.id`, all still pass) but carries a
        # divergent `campaign_id` STRING.
        forged_campaign = dataclasses.replace(campaign, campaign_id="FORGED_camp_id")
        assert forged_campaign.id == campaign.id
        assert forged_campaign.campaign_id != campaign.campaign_id

        freeze_approved_package(
            conn,
            campaign=forged_campaign,
            candidate=candidate,
            strategy=strategy,
            code_sha256=_VALID_CODE_SHA256,
            usage=_SAFE_USAGE,
            now_utc="2020-06-01T00:00:00Z",
        )

        stored = ApprovedPackageRepository(conn).get(candidate.id)
        assert stored is not None
        manifest = json.loads(stored.manifest_json)
        # The sealed campaign_id is the PERSISTED value, never the forged
        # caller string.
        assert manifest["candidate"]["campaign_id"] == campaign.campaign_id
        assert manifest["candidate"]["campaign_id"] != forged_campaign.campaign_id
        # Self-verification still holds against the persisted-row-derived
        # manifest.
        assert (
            hashlib.sha256(stored.manifest_json.encode("utf-8")).hexdigest()
            == stored.package_sha256
        )


class TestDoubleFreeze:
    """Judgment Day Fix 5: after a successful freeze, a second
    `freeze_approved_package()` call for the SAME candidate hits the
    in-transaction fresh-state guard (`IllegalTransitionError`, candidate
    not `MONTE_CARLO_PASSED`) before any package insert is attempted --
    covering the retry-after-success branch, leaving exactly one package
    row."""

    def test_second_freeze_after_success_is_refused_no_second_package(
        self, conn: sqlite3.Connection
    ) -> None:
        strategy, campaign, candidate = _full_setup(conn, suffix="double")

        updated, package = freeze_approved_package(
            conn,
            campaign=campaign,
            candidate=candidate,
            strategy=strategy,
            code_sha256=_VALID_CODE_SHA256,
            usage=_SAFE_USAGE,
            now_utc="2020-06-01T00:00:00Z",
        )
        assert updated.state == CandidateState.APPROVED_FOR_DEMO.value

        with pytest.raises(IllegalTransitionError):
            freeze_approved_package(
                conn,
                campaign=campaign,
                candidate=updated,
                strategy=strategy,
                code_sha256=_VALID_CODE_SHA256,
                usage=_SAFE_USAGE,
                now_utc="2020-06-01T00:00:01Z",
            )

        stored = ApprovedPackageRepository(conn).get(candidate.id)
        assert stored is not None
        assert stored.id == package.id
        reloaded = CandidateRepository(conn).get(candidate.candidate_id)
        assert reloaded.state == CandidateState.APPROVED_FOR_DEMO.value

        logs = TransitionLogRepository(conn).list_for_campaign(campaign.id)
        candidate_logs = [log for log in logs if log.candidate_id == candidate.id]
        assert len(candidate_logs) == 1
