"""The mint-to-approval seam (change `flow-minting-lineage-strategy-id`).

THE SEAM THIS FILE EXISTS TO CLOSE. `mint_generated_candidate()` wrote
`lineage_strategy_id=None` unconditionally, and
`freeze_approved_package()` refuses a NULL lineage -- so
`APPROVED_FOR_DEMO`, System A's terminal state and the entire handoff
point to System B, was structurally unreachable for every candidate the
RTB-Flow production front ever minted. Both suites were green
throughout: `test_flow_minting.py` never drove a minted candidate as far
as the approval gate, and `test_approval_gate.py` never used the
production writer -- it builds its candidates with
`CandidateRepository.create(lineage_strategy_id=...)` directly, always
supplying the value the real writer did not. Neither file could have
caught it alone. This one spans them.

It also carries the WOKEN-GUARD evidence. Migration 014's
`oos_results_backtest_matches_candidate_lineage` provenance trigger is
NULL-safe by construction -- it fires only when BOTH the backtest's
`strategy_id` and the candidate's `lineage_strategy_id` are non-NULL --
so with every production candidate carrying NULL it had never once fired
on a flow-minted candidate. This change wakes it. That is desirable, but
it is a behaviour change on a safety control, so both directions are
pinned here on the PRODUCTION path: the healthy drive still records its
`oos_results` row, and a genuinely mismatched backtest is still refused.
A guard that started refusing healthy input would be an outage, not
caution.

Real hardened `rtb.campaign`/`rtb.storage`/`rtb.flow` code throughout;
the only fake is `GenerationResult`, exactly as `test_flow_minting.py`
does. Caller-supplied `now_utc`/`usage` -- no wall clock.
"""

from __future__ import annotations

import sqlite3
from datetime import datetime
from pathlib import Path

import pytest

from rtb.campaign.approval_gate import freeze_approved_package
from rtb.campaign.errors import BacktestLineageMismatchError, IncompleteApprovalEvidenceError
from rtb.campaign.limits import CampaignUsage
from rtb.campaign.service import record_oos_result
from rtb.campaign.states import CandidateState
from rtb.flow.generation import GenerationOutcomeKind, GenerationResult
from rtb.flow.minting import mint_generated_candidate
from rtb.flow.models import (
    AcceptanceExample,
    CapabilityDefinition,
    CapabilityTier,
    EvaluationTiming,
    ExecutionSettings,
    MarketSpec,
    ParameterDefinition,
    ParameterType,
    PositionSizing,
    PositionSizingMode,
    SignalSpec,
    StrategyDesign,
)
from rtb.storage import db
from rtb.storage.campaigns import (
    ApprovedPackageRepository,
    CampaignRepository,
    CandidateRepository,
    MonteCarloResultRepository,
    OOSResultRepository,
    SensitivityResultRepository,
    WalkForwardResultRepository,
)
from rtb.storage.ingest import StrategyBinding, ingest_report
from rtb.storage.repositories import Strategy, StrategyRepository
from rtb.storage.strategy_designs import StrategyDesignRepository
from rtb.tester.report import BacktestMetrics, BacktestReport
from rtb.tester.report import TesterDeal as _TesterDeal

_SYMBOL = "EURUSD"
_TIMEFRAME = "M15"

_LIMITS = {
    "max_candidates": 1000,
    "max_generations": 1000,
    "max_optimization_passes": 1000,
    "max_campaign_runtime_seconds": 1_000_000,
    "max_parameter_count": 1000,
    "max_strategy_complexity_score": 1000.0,
}

_USAGE = CampaignUsage(
    candidate_count=1,
    generation=1,
    optimization_passes=1,
    elapsed_runtime_seconds=1.0,
    parameter_count=1,
    complexity_score=1.0,
)

_VALID_CODE_SHA256 = "a" * 64

_next_magic = iter(range(700_000, 800_000))


@pytest.fixture
def conn() -> sqlite3.Connection:
    return db.connect(":memory:")


def _design(*, strategy_id: str) -> StrategyDesign:
    """Same minimal model-valid design `test_flow_minting.py` builds."""
    return StrategyDesign(
        schema_version=1,
        strategy_id=strategy_id,
        market=MarketSpec(symbol=_SYMBOL, timeframe=_TIMEFRAME),
        behavior="Buys on RSI oversold cross.",
        signals=SignalSpec(entry_description="RSI(14) < 30", exit_description="RSI(14) > 70"),
        risk=PositionSizing(
            mode=PositionSizingMode.FIXED_CASH_RISK, risk_per_trade=100.0, max_lot=1.0
        ),
        execution=ExecutionSettings(evaluate_on=EvaluationTiming.CLOSED_BAR, max_positions=1),
        required_capabilities=(
            CapabilityDefinition(name="iRSI", tier=CapabilityTier.NATIVE, rationale="indicator"),
        ),
        parameters=(
            ParameterDefinition(
                name="InpRsiPeriod",
                type=ParameterType.INT,
                default=14,
                minimum=5,
                maximum=30,
                step=1,
                optimizable=True,
            ),
        ),
        assumptions=("spread < 2 pips",),
        acceptance_examples=(
            AcceptanceExample(example_id="ex1", given="RSI drops below 30", expect="opens long"),
        ),
    )


def _generated_result() -> GenerationResult:
    return GenerationResult(
        kind=GenerationOutcomeKind.GENERATED,
        project_dir=Path("workspace/cand"),
        attempts=1,
        repairs={},
        ex5_path=Path("workspace/cand/Experts/design.ex5"),
        failed_stage=None,
        feedback_history=(),
    )


def _make_campaign(conn: sqlite3.Connection, *, campaign_id: str):
    return CampaignRepository(conn).create(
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


def _mint(conn: sqlite3.Connection, *, campaign, design: StrategyDesign, suffix: str):
    """Mint through the ONE sanctioned production writer -- the whole
    point of this file. Nothing here supplies `lineage_strategy_id`; it
    comes from `design.strategy_id` inside the writer."""
    StrategyDesignRepository(conn).draft(
        campaign_id=campaign.id,
        design_id=f"design_{suffix}",
        design_json=design.model_dump_json(),
        created_at_utc="2020-02-01T00:00:00Z",
    )
    candidate, _record = mint_generated_candidate(
        conn,
        campaign=campaign,
        design=design,
        design_id=f"design_{suffix}",
        candidate_id=f"cand_{suffix}",
        generation=1,
        complexity_score=1.0,
        code_sha256=_VALID_CODE_SHA256,
        usage=CampaignUsage(
            candidate_count=1,
            generation=1,
            optimization_passes=0,
            elapsed_runtime_seconds=1.0,
            parameter_count=1,
            complexity_score=1.0,
        ),
        now_utc="2020-02-02T00:00:00Z",
        generation_result=_generated_result(),
    )
    return candidate


def _register_strategy(conn: sqlite3.Connection, *, strategy_id: str) -> Strategy:
    """Exactly what `rtb.orchestrator.bootstrap.resolve_strategy_identity()`
    does on a first drive, with the `strategy_id` the launcher derives --
    `_design_strategy_id(design)`, i.e. `design_json["strategy_id"]`
    (design decision D4). This is why the minted lineage and the
    registered strategy agree: one source, read twice."""
    return StrategyRepository(conn).register(
        strategy_id=strategy_id,
        version=1,
        magic_number=next(_next_magic),
        symbol=_SYMBOL,
        timeframe=_TIMEFRAME,
        created_at_utc="2020-02-03T00:00:00Z",
    )


def _report() -> BacktestReport:
    metrics = BacktestMetrics(
        total_net_profit=120.0,
        gross_profit=200.0,
        gross_loss=-80.0,
        profit_factor=2.5,
        expected_payoff=12.0,
        total_trades=2,
        max_drawdown=-10.0,
        max_drawdown_percent=-1.0,
    )
    deals = tuple(
        _TesterDeal(
            time=datetime(2021, 6, 1, 10, seq, 0),
            deal=9000 + seq,
            symbol=_SYMBOL,
            type="buy" if seq % 2 == 0 else "sell",
            direction="in" if seq % 2 == 0 else "out",
            volume=0.1,
            price=1.1000 + seq * 0.0001,
            order=8000 + seq,
            commission=-0.5,
            swap=0.0,
            profit=60.0,
            balance=10_060.0 + seq,
            comment=f"deal-{seq}",
        )
        for seq in range(2)
    )
    return BacktestReport(metrics=metrics, deals=deals)


def _ingest_backtest(conn: sqlite3.Connection, strategy: Strategy) -> int:
    """Ingest through the REAL `ingest_report()` with the REAL
    `StrategyBinding` the driver builds
    (`driver.run_candidate_pipeline()`: `StrategyBinding(strategy_id=
    strategy.strategy_id, ...)`), so the `backtests.strategy_id` this
    test compares against is the one production actually persists
    (`ingest.py` passes `strategy_id=binding.strategy_id` straight into
    `BacktestRepository.create()`) -- never a value this test picked."""
    binding = StrategyBinding(
        strategy_id=strategy.strategy_id,
        version=strategy.version,
        magic_number=strategy.magic_number,
        symbol=_SYMBOL,
        timeframe=_TIMEFRAME,
    )
    result = ingest_report(conn, _report(), binding, ingested_at_utc="2021-07-01T00:00:00Z")
    return result.backtest_id


def _advance_to_optimized(conn: sqlite3.Connection, candidate_row_id: int) -> None:
    """`oos_results_insert_requires_optimized_candidate` (migrations
    010/011) wants an OPTIMIZED candidate carrying its own
    `optimization_results` row. Raw SQL for the rungs this change is not
    about, mirroring `test_approval_gate.py`'s own staircase helper --
    the two rungs that matter here (the OOS record and the freeze) both
    go through their real sanctioned writers."""
    conn.execute("UPDATE candidates SET state = 'BACKTESTED' WHERE id = ?", (candidate_row_id,))
    conn.execute(
        "INSERT INTO optimization_results (candidate_id, pass_number, base_params_json, "
        "grid_points_json, grid_metrics_json, scores_json, objective_name, best_index, "
        "best_params_json, best_score, evaluation_from_utc, evaluation_to_utc, passed, "
        "recorded_at_utc) VALUES (?, 1, '{}', '[]', '[]', '[]', "
        "'net_profit_over_max_drawdown', 0, '{}', 1.0, '2020-01-01', '2020-06-30', 1, "
        "'2020-01-01T00:00:00Z')",
        (candidate_row_id,),
    )
    conn.execute("UPDATE candidates SET state = 'OPTIMIZED' WHERE id = ?", (candidate_row_id,))
    conn.commit()


def _advance_to_monte_carlo_passed(conn: sqlite3.Connection, candidate_row_id: int) -> None:
    """Insert each rung's own `passed=1` evidence row BEFORE the UPDATE
    migration 008's evidence-required trigger checks for it -- the same
    insert-before-update ordering the real gates use."""
    WalkForwardResultRepository(conn).insert(
        candidate_id=candidate_row_id,
        fold_windows_json="[]",
        fold_metrics_json="[]",
        profitable_fold_fraction=1.0,
        max_fold_profit_share=0.2,
        passed=True,
        recorded_at_utc="2021-07-02T00:00:00Z",
    )
    conn.execute(
        "UPDATE candidates SET state = 'WALK_FORWARD_PASSED' WHERE id = ?", (candidate_row_id,)
    )
    SensitivityResultRepository(conn).insert(
        candidate_id=candidate_row_id,
        base_params_json="{}",
        grid_points_json="[]",
        grid_metrics_json="[]",
        robust_point_fraction=1.0,
        baseline_net_profit=10.0,
        evaluation_from_utc="2020-01-01",
        evaluation_to_utc="2020-05-31",
        passed=True,
        recorded_at_utc="2021-07-03T00:00:00Z",
    )
    conn.execute(
        "UPDATE candidates SET state = 'SENSITIVITY_PASSED' WHERE id = ?", (candidate_row_id,)
    )
    MonteCarloResultRepository(conn).insert(
        candidate_id=candidate_row_id,
        passed=True,
        real_max_drawdown=10.0,
        result_json="{}",
        recorded_at_utc="2021-07-04T00:00:00Z",
    )
    conn.execute(
        "UPDATE candidates SET state = 'MONTE_CARLO_PASSED' WHERE id = ?", (candidate_row_id,)
    )
    conn.commit()


class TestMintedCandidateReachesApprovedForDemo:
    """The regression this whole change exists for: a candidate minted by
    the production front, driven the same way the orchestrator drives it,
    now reaches `APPROVED_FOR_DEMO` instead of dying at the last gate
    with `IncompleteApprovalEvidenceError`."""

    def test_flow_minted_candidate_can_be_frozen(self, conn: sqlite3.Connection) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_seam_ok")
        design = _design(strategy_id="seam-strategy")
        candidate = _mint(conn, campaign=campaign, design=design, suffix="seam_ok")
        strategy = _register_strategy(conn, strategy_id=design.strategy_id)
        backtest_id = _ingest_backtest(conn, strategy)

        _advance_to_optimized(conn, candidate.id)
        record_oos_result(
            conn,
            campaign=campaign,
            candidate=CandidateRepository(conn).get(candidate.candidate_id),
            usage=_USAGE,
            passed=True,
            backtest_id=backtest_id,
            metrics_json="{}",
            now_utc="2021-07-01T12:00:00Z",
        )
        _advance_to_monte_carlo_passed(conn, candidate.id)

        frozen, package = freeze_approved_package(
            conn,
            campaign=campaign,
            candidate=CandidateRepository(conn).get(candidate.candidate_id),
            strategy=strategy,
            code_sha256=_VALID_CODE_SHA256,
            usage=_USAGE,
            now_utc="2021-07-05T00:00:00Z",
        )

        assert frozen.state == CandidateState.APPROVED_FOR_DEMO.value
        assert package.candidate_id == candidate.id
        reloaded = CandidateRepository(conn).get(candidate.candidate_id)
        assert reloaded.state == CandidateState.APPROVED_FOR_DEMO.value
        assert ApprovedPackageRepository(conn).get(candidate.id) is not None

    def test_a_null_lineage_would_still_be_refused(self, conn: sqlite3.Connection) -> None:
        """The discrimination half. Without it, the test above could pass
        for reasons unrelated to the fix -- e.g. if someone had 'fixed'
        this by letting the gate accept NULL (the alternative
        design.md rejects). Same drive, but the candidate is created
        directly with the NULL the old writer produced: the gate must
        still refuse it, so the guard that made the defect visible is
        proven intact rather than deleted."""
        campaign = _make_campaign(conn, campaign_id="camp_seam_null")
        strategy = _register_strategy(conn, strategy_id="seam-null-strategy")
        candidate = CandidateRepository(conn).create(
            campaign_id=campaign.id,
            candidate_id="cand_seam_null",
            params_json="{}",
            generation=1,
            parameter_count=1,
            complexity_score=1.0,
            created_at_utc="2020-02-02T00:00:00Z",
            lineage_strategy_id=None,
        )
        backtest_id = _ingest_backtest(conn, strategy)
        _advance_to_optimized(conn, candidate.id)
        record_oos_result(
            conn,
            campaign=campaign,
            candidate=CandidateRepository(conn).get("cand_seam_null"),
            usage=_USAGE,
            passed=True,
            backtest_id=backtest_id,
            metrics_json="{}",
            now_utc="2021-07-01T12:00:00Z",
        )
        _advance_to_monte_carlo_passed(conn, candidate.id)

        with pytest.raises(IncompleteApprovalEvidenceError):
            freeze_approved_package(
                conn,
                campaign=campaign,
                candidate=CandidateRepository(conn).get("cand_seam_null"),
                strategy=strategy,
                code_sha256=_VALID_CODE_SHA256,
                usage=_USAGE,
                now_utc="2021-07-05T00:00:00Z",
            )

        assert (
            CandidateRepository(conn).get("cand_seam_null").state
            == CandidateState.MONTE_CARLO_PASSED.value
        )
        assert ApprovedPackageRepository(conn).get(candidate.id) is None


class TestWokenProvenanceGuard:
    """Migration 014's `oos_results_backtest_matches_candidate_lineage`
    trigger has never fired on a production candidate: it is NULL-safe,
    and every flow-minted candidate carried a NULL lineage. This change
    wakes it. Both directions are pinned, on the production path.

    The equality it now enforces is not a coincidence and is worth
    stating: `backtests.strategy_id` is `binding.strategy_id`
    (`ingest.py`), the binding is built from `strategy.strategy_id`
    (`driver.run_candidate_pipeline()`), and that strategy is resolved
    from `design_json["strategy_id"]`
    (`__main__._design_strategy_id()`, design D4) -- which is exactly
    what the writer now persists as the lineage. One value, three
    readers."""

    def test_healthy_drive_still_records_its_oos_row(self, conn: sqlite3.Connection) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_guard_ok")
        design = _design(strategy_id="guard-ok-strategy")
        candidate = _mint(conn, campaign=campaign, design=design, suffix="guard_ok")
        strategy = _register_strategy(conn, strategy_id=design.strategy_id)
        backtest_id = _ingest_backtest(conn, strategy)
        _advance_to_optimized(conn, candidate.id)

        updated, oos = record_oos_result(
            conn,
            campaign=campaign,
            candidate=CandidateRepository(conn).get(candidate.candidate_id),
            usage=_USAGE,
            passed=True,
            backtest_id=backtest_id,
            metrics_json="{}",
            now_utc="2021-07-01T12:00:00Z",
        )

        assert updated.state == CandidateState.OUT_OF_SAMPLE_PASSED.value
        assert oos.backtest_id == backtest_id
        assert OOSResultRepository(conn).locked(campaign.id) is True

    def test_the_ingested_backtest_carries_the_designs_strategy_id(
        self, conn: sqlite3.Connection
    ) -> None:
        """The claim the healthy path rests on, asserted directly rather
        than inferred: what `ingest_report()` persists into
        `backtests.strategy_id` equals the candidate's minted lineage.
        If this ever stopped holding, the test above would start failing
        for a reason nothing else in the suite would explain."""
        campaign = _make_campaign(conn, campaign_id="camp_guard_ids")
        design = _design(strategy_id="guard-ids-strategy")
        candidate = _mint(conn, campaign=campaign, design=design, suffix="guard_ids")
        strategy = _register_strategy(conn, strategy_id=design.strategy_id)
        backtest_id = _ingest_backtest(conn, strategy)

        persisted_backtest_strategy_id = conn.execute(
            "SELECT strategy_id FROM backtests WHERE id = ?", (backtest_id,)
        ).fetchone()[0]
        persisted_lineage = conn.execute(
            "SELECT lineage_strategy_id FROM candidates WHERE id = ?", (candidate.id,)
        ).fetchone()[0]

        assert persisted_backtest_strategy_id == persisted_lineage == design.strategy_id

    def test_mismatched_backtest_is_refused_so_waking_it_is_not_inert(
        self, conn: sqlite3.Connection
    ) -> None:
        """The other direction: with the lineage now non-NULL, a backtest
        produced under a DIFFERENT strategy is refused. Without this, the
        guard could be 'awake' and still permit everything, and the
        healthy-path test above would not distinguish the two."""
        campaign = _make_campaign(conn, campaign_id="camp_guard_bad")
        design = _design(strategy_id="guard-bad-strategy")
        candidate = _mint(conn, campaign=campaign, design=design, suffix="guard_bad")
        _register_strategy(conn, strategy_id=design.strategy_id)
        other = _register_strategy(conn, strategy_id="some-other-strategy")
        foreign_backtest_id = _ingest_backtest(conn, other)
        _advance_to_optimized(conn, candidate.id)

        with pytest.raises(BacktestLineageMismatchError):
            record_oos_result(
                conn,
                campaign=campaign,
                candidate=CandidateRepository(conn).get(candidate.candidate_id),
                usage=_USAGE,
                passed=True,
                backtest_id=foreign_backtest_id,
                metrics_json="{}",
                now_utc="2021-07-01T12:00:00Z",
            )

        # No mutation: the campaign's one write-once OOS look is unspent.
        assert OOSResultRepository(conn).locked(campaign.id) is False
        assert (
            CandidateRepository(conn).get(candidate.candidate_id).state
            == CandidateState.OPTIMIZED.value
        )

    def test_the_same_mismatch_was_silently_admitted_before_this_change(
        self, conn: sqlite3.Connection
    ) -> None:
        """States what 'dormant' meant, so the behaviour change is
        recorded rather than assumed: the identical foreign backtest is
        ACCEPTED against a NULL-lineage candidate, because the trigger's
        `WHEN` clause requires both sides non-NULL. That is the shape
        every production candidate had until this change."""
        campaign = _make_campaign(conn, campaign_id="camp_guard_dormant")
        candidate = CandidateRepository(conn).create(
            campaign_id=campaign.id,
            candidate_id="cand_guard_dormant",
            params_json="{}",
            generation=1,
            parameter_count=1,
            complexity_score=1.0,
            created_at_utc="2020-02-02T00:00:00Z",
            lineage_strategy_id=None,
        )
        other = _register_strategy(conn, strategy_id="dormant-other-strategy")
        foreign_backtest_id = _ingest_backtest(conn, other)
        _advance_to_optimized(conn, candidate.id)

        _updated, oos = record_oos_result(
            conn,
            campaign=campaign,
            candidate=CandidateRepository(conn).get("cand_guard_dormant"),
            usage=_USAGE,
            passed=True,
            backtest_id=foreign_backtest_id,
            metrics_json="{}",
            now_utc="2021-07-01T12:00:00Z",
        )

        assert oos.backtest_id == foreign_backtest_id
