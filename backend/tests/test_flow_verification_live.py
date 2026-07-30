"""ONE genuine real-terminal end-to-end test for the Slice 4b-ii verify/
mint surface (change `rtb-flow-generation-front`, Slice 4b-ii, task
17.7).

Marked `@pytest.mark.real_terminal` (registered in root `pyproject.
toml`) and DESELECTED BY DEFAULT via `addopts = "-m 'not mt5live and
not real_terminal'"` -- mirrors `test_flow_generation_live.py`'s own
marker + runtime `pytest.skip()` guard discipline EXACTLY: every guard
in this file degrades to a clean SKIP, never a spurious failure or a
silent no-op pass, on a machine missing a real research terminal.

## What this proves when actually run

`register_strategy_design()` -> `write_project_file()` (a fixed known-
good `.mq5`) -> `verify_compile()` -> `verify_static()` -> `verify_smoke()`
-> `verify_semantic()` -> `freeze_and_mint()`, all against a REAL
`research`-mode terminal from the real project registry (`config/
terminals.yaml`), using `rtb.flow.adapters.make_real_compile_fn()`/
`make_real_smoke_fn()`/`make_real_diagnostic_fn()` (UNCHANGED adapters)
-- asserts a `GENERATED` candidate is minted and the `strategy_designs`
row is `GENERATED` + `candidate_id` bound.

## Why this stays skipped by default

Same discipline as `test_flow_generation_live.py`: the `real_terminal`
marker is DESELECTED by default, AND this file's own runtime
`RTB_FLOW_E2E_OPT_IN` gate additionally requires `RTB_FLOW_E2E_OPT_IN=1`
before ever touching the terminal -- registry/terminal presence alone is
never sufficient consent."""

from __future__ import annotations

import os
from datetime import date, timedelta
from pathlib import Path

import pytest

from rtb.campaign.limits import CampaignUsage, CampaignUsageInputs
from rtb.flow.adapters import make_real_compile_fn, make_real_diagnostic_fn, make_real_smoke_fn
from rtb.flow.authoring import AuthoringWorkspace, register_strategy_design, write_project_file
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
from rtb.flow.verification import (
    VerificationDeps,
    VerificationWorkspace,
    freeze_and_mint,
    verify_compile,
    verify_semantic,
    verify_smoke,
    verify_static,
)
from rtb.registry.loader import load_registry
from rtb.storage import db
from rtb.storage.campaigns import Campaign, CampaignRepository
from rtb.storage.strategy_designs import StrategyDesignRepository
from rtb.tester.guard import DEFAULT_RESEARCH_PREFIX, approve

_REPO_ROOT = Path(__file__).resolve().parents[2]
_REGISTRY_PATH = _REPO_ROOT / "config" / "terminals.yaml"
_FIXTURES_DIR = Path(__file__).resolve().parent / "fixtures" / "mql5"

_TERMINAL_ID = os.environ.get("RTB_E2E_TERMINAL_ID", "research_01")
_RESEARCH_PREFIX = os.environ.get("RTB_E2E_RESEARCH_PREFIX", DEFAULT_RESEARCH_PREFIX)

_OPT_IN = os.environ.get("RTB_FLOW_E2E_OPT_IN") == "1"

_LIMITS = {
    "max_candidates": 1000,
    "max_generations": 1000,
    "max_optimization_passes": 1000,
    "max_campaign_runtime_seconds": 1_000_000,
    "max_parameter_count": 1000,
    "max_strategy_complexity_score": 1000.0,
}


def _minimal_design() -> StrategyDesign:
    return StrategyDesign(
        # See `test_flow_generation_live._minimal_design()` for why this
        # must be `2` once `condition_scales` is declared.
        schema_version=2,
        strategy_id="flow-slice4b-ii-live-fixture",
        market=MarketSpec(symbol="EURUSD", timeframe="M15"),
        behavior="Minimal moving-average crossover fixture for the gated live E2E test.",
        signals=SignalSpec(
            entry_description="Fast MA crosses above/below the prior bar's value.",
            exit_description="Kernel-managed; no explicit exit signal in this fixture.",
        ),
        risk=PositionSizing(mode=PositionSizingMode.FIXED_LOT, fixed_lot=0.10),
        execution=ExecutionSettings(evaluate_on=EvaluationTiming.CLOSED_BAR, max_positions=1),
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
        # This example used to be PROSE-ONLY (no `conditions`), which
        # made it `UNCHECKED` and the whole evaluation
        # `NOT_APPLICABLE` -- and `freeze_and_mint` rejects
        # `NOT_APPLICABLE` (audit finding F8). So the test's own two
        # assertions were mutually unsatisfiable: it tolerated
        # `NOT_APPLICABLE` at the semantic stage and then demanded
        # `minted` at the mint gate, which that same outcome forbids.
        # A structured example is what makes BOTH reachable, and the
        # semantic assertion below is tightened to `VERIFIED` to keep
        # them from drifting apart again.
        #
        # Mirrors `test_flow_generation_live._minimal_design()`
        # deliberately -- both live tests run the same instrumented
        # fixture, so they must declare the same claim about it. See that
        # function for what `condition_scales` does and does not do here
        # (it drives the `schema_version=2` requirement, NOT the match).
        acceptance_examples=(
            AcceptanceExample(
                example_id="ex-1",
                given="the fast MA rose against the prior closed bar",
                expect="a long signal, and not a short one",
                conditions={"ma_cross_up": 1.0},
                condition_scales={"ma_cross_up": ConditionScale.UNIT_INTERVAL},
                expected_long_signal=True,
                expected_short_signal=False,
            ),
        ),
    )


def _make_campaign(conn) -> Campaign:
    return CampaignRepository(conn).create(
        campaign_id="camp_flow_4b_ii_live",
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


def _usage_fn(campaign, design, inputs: CampaignUsageInputs):
    del campaign, design
    return CampaignUsage(
        candidate_count=1,
        generation=inputs.generation,
        optimization_passes=0,
        elapsed_runtime_seconds=1.0,
        parameter_count=1,
        complexity_score=inputs.complexity_score,
    )


@pytest.mark.real_terminal
class TestRealVerifyMintEndToEnd:
    """The one genuinely real compile+smoke+semantic+freeze path for the
    verify/mint surface: zero fakes for `compile_fn`/`smoke_fn`/
    `diagnostic_backtest_fn`."""

    def test_verify_then_freeze_against_a_real_research_terminal(self, tmp_path) -> None:
        if not _OPT_IN:
            pytest.skip(
                "RTB_FLOW_E2E_OPT_IN is not set to '1'; this genuine end-to-end test "
                "requires an explicit opt-in even under -m real_terminal, so a "
                "provisioned research terminal is never touched by an ordinary "
                "marker selection alone."
            )

        if not _REGISTRY_PATH.exists():
            pytest.skip(f"project registry not found at {_REGISTRY_PATH}")

        registry = load_registry(_REGISTRY_PATH)

        try:
            terminal = registry.get(_TERMINAL_ID)
        except KeyError:
            pytest.skip(
                f"terminal {_TERMINAL_ID!r} is not declared in {_REGISTRY_PATH}; "
                "set RTB_E2E_TERMINAL_ID to an existing research-mode terminal id."
            )

        if not terminal.installed:
            pytest.skip(
                f"terminal {_TERMINAL_ID!r} (path {terminal.path!r}) is not installed on "
                "this machine; this genuine end-to-end test requires an actually-installed "
                "research terminal + MetaEditor."
            )

        approved = approve(registry, _TERMINAL_ID, research_prefix=_RESEARCH_PREFIX)

        # `signal_logging.mq5`, not `good.mq5` -- this path runs through
        # SEMANTIC and then MINTS, both of which need real SIGNAL_EVAL
        # evidence (see `_minimal_design()`'s own comment).
        instrumented_source = (_FIXTURES_DIR / "signal_logging.mq5").read_text(encoding="utf-8")

        conn = db.connect(":memory:")
        campaign = _make_campaign(conn)
        design = _minimal_design()
        design_id = "flow-slice4b-ii-live-design"

        authoring_workspace = AuthoringWorkspace(
            conn=conn, workspace_root=tmp_path / "generation", kernel_root=DEFAULT_KERNEL_ROOT
        )
        register_strategy_design(
            authoring_workspace,
            design=design,
            design_id=design_id,
            campaign_id=campaign.id,
            created_at_utc="2020-02-01T00:00:00Z",
        )
        write_project_file(
            authoring_workspace,
            design_id=design_id,
            relpath=f"{design.strategy_id}.mq5",
            content=instrumented_source,
        )

        staging_root = Path(terminal.path).parent
        dedicated_staging_dir = staging_root / "rtb-generation" / design_id
        deps = VerificationDeps(
            compile_fn=make_real_compile_fn(approved, staging_root),
            smoke_fn=make_real_smoke_fn(
                approved,
                symbol="EURUSD",
                period="M15",
                from_date=date.today() - timedelta(days=30),
                to_date=date.today(),
                min_trades=1,
            ),
            diagnostic_backtest_fn=make_real_diagnostic_fn(
                approved,
                symbol="EURUSD",
                period="M15",
                from_date=date.today() - timedelta(days=30),
                to_date=date.today(),
            ),
        )
        verification_workspace = VerificationWorkspace(
            conn=conn, workspace_root=tmp_path / "generation", kernel_root=DEFAULT_KERNEL_ROOT
        )

        compile_result = verify_compile(verification_workspace, deps, design_id=design_id)
        assert compile_result["ok"] is True

        static_result = verify_static(verification_workspace, design_id=design_id)
        assert static_result["passed"] is True

        smoke_result = verify_smoke(verification_workspace, deps, design_id=design_id)
        assert smoke_result["passed"] is True

        semantic_result = verify_semantic(verification_workspace, deps, design_id=design_id)
        # `VERIFIED` exactly -- see `_minimal_design()`. Accepting
        # `NOT_APPLICABLE` here contradicted the `minted` assertion
        # below, because the mint gate rejects that very outcome.
        assert semantic_result["outcome"] == "VERIFIED"

        freeze_result = freeze_and_mint(
            verification_workspace,
            deps,
            design_id=design_id,
            campaign_id=campaign.campaign_id,
            candidate_id="flow-slice4b-ii-live-candidate",
            generation=1,
            complexity_score=1.0,
            now_utc="2020-02-02T00:00:00Z",
            usage_fn=_usage_fn,
        )

        assert freeze_result["status"] == "minted"
        assert freeze_result["candidate_state"] == "GENERATED"

        record = StrategyDesignRepository(conn).get(design_id)
        assert record.status == "GENERATED"
        assert record.candidate_id is not None

        # Task 12 remediation proof (mirrors `test_flow_generation_live.
        # py`): the adapter's dedicated staging copy must never survive
        # past this call.
        assert not dedicated_staging_dir.exists()
