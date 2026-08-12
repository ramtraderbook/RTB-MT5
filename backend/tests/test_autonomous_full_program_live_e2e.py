"""Gated real-terminal proof of the complete autonomous System-A path.

This test starts with an absent design, lets the autonomous service register,
generate, verify, mint, stage, and evaluate its candidate, and accepts either
business terminal verdict: ``APPROVED_FOR_DEMO`` or ``CANDIDATE_REJECTED``.
Profitability is deliberately not a test precondition.  An infrastructure or
evidence failure is *not* an acceptable substitute for a business verdict.
"""

from __future__ import annotations

import json
import os
from datetime import UTC, date, datetime
from pathlib import Path

import pytest

from rtb.campaign.states import CANDIDATE_TRANSITIONS, CandidateState
from rtb.campaign.usage import make_usage_fn
from rtb.flow.adapters import make_real_compile_fn, make_real_diagnostic_fn, make_real_smoke_fn
from rtb.flow.deps import GenerationDeps, GenerationLimits
from rtb.flow.generation import DEFAULT_KERNEL_ROOT
from rtb.flow.models import (
    AcceptanceExample,
    ConditionScale,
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
from rtb.flow.verification import VerificationDeps
from rtb.optimization.config import OptimizationAxis, OptimizationConfig
from rtb.orchestrator.autonomous import run_autonomous_design_pipeline
from rtb.orchestrator.models import (
    AutonomousDeps,
    AutonomousOutcomeKind,
    AutonomousRequest,
    CandidateDriveInput,
    PipelineConfigs,
    RetryPolicy,
    SmokeConfig,
)
from rtb.orchestrator.models import (
    TesterDeps as _TesterDeps,
)
from rtb.registry.loader import load_registry
from rtb.reporting import ReportWriter
from rtb.reports_root import read_report_metrics, read_report_search_cost
from rtb.robustness.config import MonteCarloConfig
from rtb.sensitivity.config import ParameterPerturbation, SensitivityConfig
from rtb.storage import db
from rtb.storage.campaigns import CampaignRepository, CandidateRepository
from rtb.storage.strategy_designs import StrategyDesignRepository
from rtb.tester.guard import DEFAULT_RESEARCH_PREFIX, approve
from rtb.walkforward.config import WalkForwardConfig

_REPO_ROOT = Path(__file__).resolve().parents[2]
_REGISTRY_PATH = _REPO_ROOT / "config" / "terminals.yaml"
_SOURCE_PATH = Path(__file__).resolve().parent / "fixtures" / "mql5" / "signal_logging.mq5"
_TERMINAL_ID = os.environ.get("RTB_E2E_TERMINAL_ID", "research_01")
_RESEARCH_PREFIX = os.environ.get("RTB_E2E_RESEARCH_PREFIX", DEFAULT_RESEARCH_PREFIX)
_OPT_IN = os.environ.get("RTB_FULL_PROGRAM_E2E_OPT_IN") == "1"


def _now_utc() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _design() -> StrategyDesign:
    return StrategyDesign(
        schema_version=2,
        strategy_id="autonomous-full-program-live",
        market=MarketSpec(symbol="EURUSD", timeframe="M15"),
        behavior="Moving-average direction fixture for full autonomous live validation.",
        signals=SignalSpec(
            entry_description="Trade in the direction of the closed-bar moving average.",
            exit_description="Kernel-managed position ownership.",
        ),
        risk=PositionSizing(mode=PositionSizingMode.FIXED_LOT, fixed_lot=0.10),
        execution=ExecutionSettings(
            evaluate_on=EvaluationTiming.CLOSED_BAR,
            max_positions=1,
        ),
        required_capabilities=(),
        parameters=(
            ParameterDefinition(
                name="FastPeriod",
                type=ParameterType.INT,
                default=10,
                minimum=2,
                maximum=50,
                step=1,
                optimizable=True,
            ),
        ),
        assumptions=(),
        acceptance_examples=(
            AcceptanceExample(
                example_id="ma-rises",
                given="the closed-bar moving average rose",
                expect="a long signal and no short signal",
                conditions={"ma_cross_up": 1.0},
                condition_scales={"ma_cross_up": ConditionScale.UNIT_INTERVAL},
                expected_long_signal=True,
                expected_short_signal=False,
            ),
        ),
    )


@pytest.mark.real_terminal
def test_absent_design_reaches_an_honest_business_verdict_on_a_real_terminal(
    tmp_path: Path,
) -> None:
    if not _OPT_IN:
        pytest.skip(
            "RTB_FULL_PROGRAM_E2E_OPT_IN=1 is required because this test drives the "
            "complete autonomous pipeline against a real research terminal."
        )

    registry = load_registry(_REGISTRY_PATH)
    try:
        terminal = registry.get(_TERMINAL_ID)
    except KeyError:
        pytest.skip(f"terminal {_TERMINAL_ID!r} is not declared in {_REGISTRY_PATH}")
    if not terminal.installed:
        pytest.skip(f"terminal {_TERMINAL_ID!r} is not installed at {terminal.path!r}")
    approved = approve(registry, terminal.id, research_prefix=_RESEARCH_PREFIX)

    conn = db.connect(tmp_path / "full-program.sqlite3")
    campaign = CampaignRepository(conn).create(
        campaign_id="campaign-autonomous-full-live",
        spec_json="{}",
        limits={
            "max_candidates": 10,
            "max_generations": 10,
            "max_optimization_passes": 100,
            "max_campaign_runtime_seconds": 1_000_000,
            "max_parameter_count": 10,
            "max_strategy_complexity_score": 100.0,
        },
        train_start_utc="2023-01-01T00:00:00Z",
        train_end_utc="2023-06-01T00:00:00Z",
        validation_start_utc="2023-06-01T00:00:00Z",
        validation_end_utc="2023-09-01T00:00:00Z",
        oos_start_utc="2023-09-01T00:00:00Z",
        oos_end_utc="2024-01-01T00:00:00Z",
        created_at_utc=_now_utc(),
    )
    design = _design()
    workspace_root = tmp_path / "generation"
    report_root = tmp_path / "reports"
    terminal_root = Path(terminal.path).parent
    source = _SOURCE_PATH.read_text(encoding="utf-8")

    def _generate(_design: StrategyDesign, _feedback: tuple[object, ...]) -> str:
        return source

    generation_deps = GenerationDeps(
        generate_mq5_fn=_generate,
        compile_fn=make_real_compile_fn(approved, terminal_root),
        smoke_fn=make_real_smoke_fn(
            approved,
            symbol="EURUSD",
            period="M15",
            from_date=date(2023, 1, 1),
            to_date=date(2023, 1, 31),
            min_trades=1,
        ),
        diagnostic_backtest_fn=make_real_diagnostic_fn(
            approved,
            symbol="EURUSD",
            period="M15",
            from_date=date(2023, 1, 1),
            to_date=date(2023, 1, 31),
        ),
    )
    verification_deps = VerificationDeps(
        compile_fn=generation_deps.compile_fn,
        smoke_fn=generation_deps.smoke_fn,
        diagnostic_backtest_fn=generation_deps.diagnostic_backtest_fn,
    )
    configs = PipelineConfigs(
        walk_forward=WalkForwardConfig(
            n_folds=2,
            min_fold_days=30,
            min_trades_per_fold=1,
        ),
        sensitivity=SensitivityConfig(
            perturbations=(
                ParameterPerturbation(
                    name="FastPeriod",
                    step=1,
                    n_steps=1,
                    min_value=2,
                    max_value=50,
                ),
            ),
            min_trades_per_point=1,
        ),
        monte_carlo=MonteCarloConfig(n_simulations=100, min_trades=1, seed=20260812),
        optimization=OptimizationConfig(
            axes=(
                OptimizationAxis(
                    name="FastPeriod",
                    step=1,
                    n_steps=1,
                    min_value=2,
                    max_value=50,
                ),
            ),
            min_trades_per_point=1,
        ),
        smoke=SmokeConfig(window_days=30, min_smoke_trades=1),
    )
    drive = CandidateDriveInput(
        approved=approved,
        campaign=campaign,
        candidate=None,
        design_id="design-autonomous-full-live",
        strategy_id=design.strategy_id,
        workspace_root=workspace_root,
        symbol="EURUSD",
        period="M15",
        configs=configs,
        deps=_TesterDeps(report_sink=ReportWriter(root=report_root)),
        now_fn=_now_utc,
        tick_pin_terminal_dir=terminal_root,
        retry_policy=RetryPolicy(max_attempts=1),
    )
    request = AutonomousRequest(
        design=design,
        design_id=drive.design_id,
        campaign_id=campaign.id,
        campaign_public_id=campaign.campaign_id,
        candidate_id="candidate-autonomous-full-live",
        generation_limits=GenerationLimits(
            max_code_attempts=1,
            max_compile_repairs=0,
            max_static_repairs=0,
            max_smoke_repairs=0,
            max_semantic_repairs=0,
        ),
        workspace_root=workspace_root,
        kernel_root=DEFAULT_KERNEL_ROOT,
        usage_fn=make_usage_fn(conn),
        drive_input=drive,
    )

    outcome = run_autonomous_design_pipeline(
        conn,
        request,
        AutonomousDeps(
            generation=generation_deps,
            verification=verification_deps,
            now_fn=_now_utc,
            claim_owner="pytest-full-program-live",
        ),
    )

    assert outcome.kind in {
        AutonomousOutcomeKind.APPROVED,
        AutonomousOutcomeKind.REJECTED_BY_GATE,
    }, outcome
    expected_terminal = {
        AutonomousOutcomeKind.APPROVED: CandidateState.APPROVED_FOR_DEMO.value,
        AutonomousOutcomeKind.REJECTED_BY_GATE: CandidateState.CANDIDATE_REJECTED.value,
    }[outcome.kind]
    assert outcome.final_state == expected_terminal
    assert outcome.candidate_id == request.candidate_id

    candidate = CandidateRepository(conn).get(request.candidate_id)
    design_record = StrategyDesignRepository(conn).get(request.design_id)
    assert design_record is not None and design_record.status == "GENERATED"
    assert design_record.candidate_id == candidate.id
    assert candidate.state == expected_terminal

    transitions = conn.execute(
        "SELECT from_state, to_state FROM transition_log "
        "WHERE candidate_id = ? ORDER BY id",
        (candidate.id,),
    ).fetchall()
    assert transitions
    assert transitions[0][1] == CandidateState.GENERATED.value
    assert transitions[-1][1] == expected_terminal
    for from_state, to_state in transitions:
        assert CandidateState(to_state) in CANDIDATE_TRANSITIONS[CandidateState(from_state)]

    manifest = workspace_root / request.design_id / "manifest.json"
    traceability = workspace_root / request.design_id / "traceability.json"
    assert manifest.is_file() and traceability.is_file()

    report_pages = sorted(report_root.rglob("*.html"))
    assert report_pages, "the real pipeline produced no operator report"
    metric_sidecars = [read_report_metrics(page) for page in report_pages]
    assert any(sidecar is not None for sidecar in metric_sidecars), (
        "the generated reports have no readable metrics sidecars"
    )
    search_cost_sidecars = [read_report_search_cost(page) for page in report_pages]
    populated_search_costs = [sidecar for sidecar in search_cost_sidecars if sidecar is not None]
    assert populated_search_costs, "the generated reports have no search-cost sidecars"
    for search_cost in populated_search_costs:
        assert "trial_count" in search_cost

    evidence_path = tmp_path / "full-program-evidence.json"
    evidence_path.write_text(
        json.dumps(
            {
                "outcome": outcome.kind.value,
                "final_state": outcome.final_state,
                "generation_attempts": outcome.generation_attempts,
                "transitions": [list(row) for row in transitions],
                "report_pages": [str(path.relative_to(report_root)) for path in report_pages],
            },
            indent=2,
        ),
        encoding="utf-8",
    )
