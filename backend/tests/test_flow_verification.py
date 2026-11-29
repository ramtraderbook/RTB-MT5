"""Tests for `rtb.flow.verification` (change `rtb-flow-generation-front`,
Slice 4b-ii) -- the four pure verify functions (`verify_compile`/
`verify_static`/`verify_smoke`/`verify_semantic`) and `freeze_and_mint`,
the closing authoritative-revalidate-then-mint gate.

In-memory `sqlite3` connection + `tmp_path` workspace fixtures, mirroring
`test_flow_authoring.py`'s own fixture style. Designs are registered and
authored through `rtb.flow.authoring.register_strategy_design`/
`write_project_file` (the real, already-hardened authoring path) so every
test exercises the SAME workspace shape a real operator would produce;
`VerificationWorkspace`/`VerificationDeps` are constructed separately,
sharing the same `conn`/`workspace_root`/`kernel_root`."""

from __future__ import annotations

import json
import os
import sqlite3
import subprocess
from pathlib import Path

import pytest

import rtb.flow.verification as verification_module
from rtb.campaign.errors import CampaignClosedError, CampaignLimitExceededError
from rtb.campaign.limits import CampaignUsage, CampaignUsageInputs
from rtb.campaign.manifest import hash_ea_source
from rtb.flow.authoring import AuthoringWorkspace, register_strategy_design, write_project_file
from rtb.flow.deps import SmokeReport
from rtb.flow.errors import (
    CampaignNotFoundError,
    CompiledArtifactMissingError,
    DesignNotDraftedError,
    DesignNotFoundError,
    DiagnosticParseError,
    KernelIntegrityError,
    SourceArtifactMissingError,
    StaleCompiledArtifactError,
    VerificationError,
    WorkspacePathError,
)
from rtb.flow.generation import DEFAULT_KERNEL_ROOT, scaffold_project
from rtb.flow.models import (
    AcceptanceExample,
    CapabilityDefinition,
    CapabilityTier,
    Direction,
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
    SmokeEvidenceClaim,
    SmokeEvidenceClaimError,
    SmokeEvidenceObservation,
    VerificationDeps,
    VerificationWorkspace,
    build_authoring_input_map,
    freeze_and_mint,
    verify_compile,
    verify_semantic,
    verify_smoke,
    verify_static,
    with_target_owned_magic,
)
from rtb.storage import db
from rtb.storage.campaigns import Campaign, CampaignRepository, CandidateRepository
from rtb.storage.strategy_designs import StrategyDesignRepository
from rtb.tester.errors import CompileError, CompileLaunchError
from tests.conftest import read_kernel_version

_LIMITS = {
    "max_candidates": 1000,
    "max_generations": 1000,
    "max_optimization_passes": 1000,
    "max_campaign_runtime_seconds": 1_000_000,
    "max_parameter_count": 1000,
    "max_strategy_complexity_score": 1000.0,
}

_KERNEL_VERSION = read_kernel_version()

_FIXTURES_DIR = Path(__file__).resolve().parent / "fixtures" / "mql5"


def _read_fixture(name: str) -> str:
    return (_FIXTURES_DIR / name).read_text(encoding="utf-8")


_GOOD_SOURCE = _read_fixture("good.mq5")
_STATIC_BAD_SOURCE = _read_fixture("bad_newbar_gate.mq5")
# Change `rtb-flow-exit-verification`: `_check_exit_expectation_unreferenced`
# (`rtb.flow.staticcheck`) FAILs whenever a design declares an
# `expected_exit` acceptance example but its source never references the
# literal `exit` key -- `good.mq5` alone never does. A string literal's
# CONTENT survives into `comment_free_view` (unlike a comment), so this
# satisfies `_EXIT_KEY_REFERENCE_PATTERN` (`\bexit\b`) without disturbing
# any other static-check row `good.mq5` already passes.
_GOOD_SOURCE_WITH_EXIT_REFERENCE = _GOOD_SOURCE.replace(
    "input int FastPeriod = 10;",
    'input int FastPeriod = 10;\n\nstring g_exit_note = "exit";',
)

_DEFAULT_DIAGNOSTIC_LOG = (
    f"RTB|{_KERNEL_VERSION}|SIGNAL_EVAL|bar_time=2024.01.02 09:45:00;shift=1;signal=none;"
    "own_count=0;max_positions=1;lot=0.00;end=1"
)

_USAGE = CampaignUsage(
    candidate_count=1,
    generation=1,
    optimization_passes=0,
    elapsed_runtime_seconds=1.0,
    parameter_count=1,
    complexity_score=1.0,
)


def _usage_fn(
    campaign: Campaign, design: StrategyDesign, inputs: CampaignUsageInputs
) -> CampaignUsage:
    del campaign, design
    # Echoes `inputs.generation`/`inputs.complexity_score` (change
    # `campaign-usage-computation`) rather than returning `_USAGE`'s own
    # hardcoded values for those two fields -- matching the production
    # `compute_campaign_usage()` contract and keeping
    # `CampaignUsageMismatchError` reachable for a DIFFERENT, deliberately
    # non-echoing fake.
    return CampaignUsage(
        candidate_count=_USAGE.candidate_count,
        generation=inputs.generation,
        optimization_passes=_USAGE.optimization_passes,
        elapsed_runtime_seconds=_USAGE.elapsed_runtime_seconds,
        parameter_count=_USAGE.parameter_count,
        complexity_score=inputs.complexity_score,
    )


@pytest.fixture
def conn() -> sqlite3.Connection:
    return db.connect(":memory:")


def _make_campaign(conn: sqlite3.Connection, *, campaign_id: str = "camp_verify", limits=None):
    return CampaignRepository(conn).create(
        campaign_id=campaign_id,
        spec_json="{}",
        limits=limits if limits is not None else _LIMITS,
        train_start_utc="2020-01-01T00:00:00Z",
        train_end_utc="2021-01-01T00:00:00Z",
        validation_start_utc="2021-01-01T00:00:00Z",
        validation_end_utc="2021-06-01T00:00:00Z",
        oos_start_utc="2021-06-01T00:00:00Z",
        oos_end_utc="2022-01-01T00:00:00Z",
        created_at_utc="2020-01-01T00:00:00Z",
    )


def _parameter(name: str = "FastPeriod", **overrides: object) -> ParameterDefinition:
    fields: dict[str, object] = dict(
        name=name,
        type=ParameterType.INT,
        default=10,
        minimum=2,
        maximum=50,
        step=1,
        optimizable=True,
    )
    fields.update(overrides)
    return ParameterDefinition(**fields)


def _design(*, strategy_id: str = "verify-design-01") -> StrategyDesign:
    """A prose-only-acceptance-example design (mirrors
    `test_flow_generation.py`'s own `_design()`) -- any parseable
    diagnostic log always yields `SemanticOutcome.NOT_APPLICABLE`, so
    tests that only care about compile/static/smoke never have to craft
    a matching SIGNAL_EVAL log."""
    return StrategyDesign(
        schema_version=1,
        strategy_id=strategy_id,
        market=MarketSpec(symbol="EURUSD", timeframe="M15"),
        # T4b: registration now refuses an undeclared design, so this fixture
        # declares the directions it already states. BOTH is named from this
        # fixture's OWN text -- the entry is a crossover "above/below the prior
        # bar's value", the example expects the direction-agnostic "a market
        # order", and `_GOOD_SOURCE` (the `good.mq5` fixture it is registered
        # against) opens BOTH long and short -- never a universal default.
        declared_directions=(Direction.LONG, Direction.SHORT),
        behavior="Moving-average crossover fixture used only by verification tests.",
        signals=SignalSpec(
            entry_description="Fast MA crosses above/below the prior bar's value.",
            exit_description="Kernel-managed; no explicit exit signal in this fixture.",
        ),
        risk=PositionSizing(mode=PositionSizingMode.FIXED_LOT, fixed_lot=0.10),
        execution=ExecutionSettings(evaluate_on=EvaluationTiming.CLOSED_BAR, max_positions=1),
        required_capabilities=(),
        parameters=(_parameter(),),
        assumptions=(),
        acceptance_examples=(
            AcceptanceExample(
                example_id="ex-1", given="a fast MA crossover", expect="a market order"
            ),
        ),
    )


@pytest.mark.parametrize("operation", [verify_smoke, verify_semantic])
def test_declared_limit_refuses_dispatch_until_runner_is_bound(monkeypatch, operation):
    design = _design().model_copy(update={"required_capabilities": (
        CapabilityDefinition(name="tester_limit_4_observed_bars", tier=CapabilityTier.AUDITED,
                             rationale="requires a bound completion proof"),
    )})
    monkeypatch.setattr(verification_module, "_load_design", lambda *args: (None, design))
    workspace = VerificationWorkspace(
        conn=None, workspace_root=Path("unused"), kernel_root=Path("unused"),
    )
    with pytest.raises(VerificationError, match="LIMIT.*receipt"):
        operation(workspace, None, design_id="design-limit-01")


def _structured_design(*, strategy_id: str = "verify-structured-design-01") -> StrategyDesign:
    """A design carrying one STRUCTURED `acceptance_example` -- mirrors
    `test_flow_generation.py`'s own `_structured_design()` -- so
    semantic-outcome-driving tests can force `VERIFIED`/`REFUTED`/
    `INCONCLUSIVE` deterministically via a crafted diagnostic log."""
    return StrategyDesign(
        schema_version=1,
        strategy_id=strategy_id,
        market=MarketSpec(symbol="EURUSD", timeframe="M15"),
        # T4b: registration now refuses an undeclared design, so this fixture
        # declares the direction it already states. LONG is named from this
        # fixture's OWN structured example -- `expect="opens long"` with
        # `expected_long_signal=True`, driven by diagnostic logs that all report
        # `signal=long` -- never a universal default for every design.
        declared_directions=(Direction.LONG,),
        behavior="Moving-average crossover fixture used only by semantic-outcome tests.",
        signals=SignalSpec(
            entry_description="Fast MA crosses above the prior bar's value.",
            exit_description="Kernel-managed; no explicit exit signal in this fixture.",
        ),
        risk=PositionSizing(mode=PositionSizingMode.FIXED_LOT, fixed_lot=0.10),
        execution=ExecutionSettings(evaluate_on=EvaluationTiming.CLOSED_BAR, max_positions=1),
        required_capabilities=(),
        parameters=(_parameter(),),
        assumptions=(),
        acceptance_examples=(
            AcceptanceExample(
                example_id="ex-structured",
                given="fast MA crosses above the prior bar's value",
                expect="opens long",
                conditions={"fast_ma": 1.2345},
                expected_long_signal=True,
            ),
        ),
    )


def _refuting_diagnostic_log() -> str:
    """A SIGNAL_EVAL record matching `_structured_design()`'s own
    condition (`fast_ma == 1.2345`) but reporting `signal=short` --
    contradicts `expected_long_signal=True` -> `ExampleVerdict.REFUTED`
    -> overall `SemanticOutcome.REFUTED`."""
    return (
        f"RTB|{_KERNEL_VERSION}|SIGNAL_EVAL|bar_time=2024.01.02 09:45:00;shift=1;signal=short;"
        "own_count=0;max_positions=1;lot=0.10;fast_ma=1.2345;end=1"
    )


def _singleton_verifying_diagnostic_log() -> str:
    """A SINGLE SIGNAL_EVAL record matching `_structured_design()`'s
    condition AND reporting `signal=long` -> `ExampleVerdict.VERIFIED`
    -> overall `SemanticOutcome.VERIFIED`, resting on exactly ONE
    matching bar. Change `rtb-flow-earned-ceiling-and-evidence-floor`,
    design.md § "Decision 2 (F2)": `freeze_and_mint`'s new minting
    evidence floor refuses to mint on evidence this thin -- used ONLY by
    `TestFreezeAndMintRequiresNonSingletonEvidence` below, which tests
    that floor directly. Every OTHER test in this file that needs a
    design to reach a successful MINT uses `_verifying_diagnostic_log()`
    below instead, which clears the floor."""
    return (
        f"RTB|{_KERNEL_VERSION}|SIGNAL_EVAL|bar_time=2024.01.02 09:45:00;shift=1;signal=long;"
        "own_count=0;max_positions=1;lot=0.10;fast_ma=1.2345;end=1"
    )


def _verifying_diagnostic_log() -> str:
    """TWO SIGNAL_EVAL records, both matching `_structured_design()`'s
    condition AND reporting `signal=long` -> `ExampleVerdict.VERIFIED`
    -> overall `SemanticOutcome.VERIFIED`, resting on TWO matching bars.

    UPDATED (change `rtb-flow-earned-ceiling-and-evidence-floor`,
    design.md § "Decision 2 (F2)"): this fixture used to emit a SINGLE
    matching record (kept, unchanged, as `_singleton_verifying_
    diagnostic_log()` above) -- `freeze_and_mint`'s new minting evidence
    floor refuses to mint on a single matching bar, and every OTHER test
    in this file that reaches for this fixture to reach a successful
    `status == "minted"` is testing something ELSE entirely (a symlink
    defense, a campaign limit, determinism, a receipt race, ...), never
    evidence quantity -- bumping this shared fixture to two matching
    bars keeps every one of those tests exercising what it actually
    tests, instead of each needing its own two-bar log."""
    return "\n".join(
        (
            f"RTB|{_KERNEL_VERSION}|SIGNAL_EVAL|bar_time=2024.01.02 09:45:00;shift=1;"
            "signal=long;own_count=0;max_positions=1;lot=0.10;fast_ma=1.2345;end=1",
            f"RTB|{_KERNEL_VERSION}|SIGNAL_EVAL|bar_time=2024.01.02 10:00:00;shift=1;"
            "signal=long;own_count=0;max_positions=1;lot=0.10;fast_ma=1.2345;end=1",
        )
    )


def _inconclusive_diagnostic_log() -> str:
    """A SIGNAL_EVAL record that never matches `_structured_design()`'s
    condition -> `ExampleVerdict.NOT_OBSERVED` -> overall
    `SemanticOutcome.INCONCLUSIVE`."""
    return (
        f"RTB|{_KERNEL_VERSION}|SIGNAL_EVAL|bar_time=2024.01.02 09:45:00;shift=1;signal=long;"
        "own_count=0;max_positions=1;lot=0.10;fast_ma=9.9999;end=1"
    )


def _authoring_workspace(
    conn: sqlite3.Connection, tmp_path: Path, *, kernel_root: Path = DEFAULT_KERNEL_ROOT
) -> AuthoringWorkspace:
    return AuthoringWorkspace(
        conn=conn, workspace_root=tmp_path / "generation", kernel_root=kernel_root
    )


def _verification_workspace(
    conn: sqlite3.Connection, tmp_path: Path, *, kernel_root: Path = DEFAULT_KERNEL_ROOT
) -> VerificationWorkspace:
    return VerificationWorkspace(
        conn=conn, workspace_root=tmp_path / "generation", kernel_root=kernel_root
    )


def _register_and_author(
    conn: sqlite3.Connection,
    tmp_path: Path,
    *,
    design: StrategyDesign,
    design_id: str,
    campaign: Campaign | None = None,
    source: str | None = _GOOD_SOURCE,
):
    if campaign is None:
        campaign = _make_campaign(conn)
    workspace = _authoring_workspace(conn, tmp_path)
    register_strategy_design(
        workspace,
        design=design,
        design_id=design_id,
        campaign_id=campaign.id,
        created_at_utc="2020-02-01T00:00:00Z",
    )
    if source is not None:
        write_project_file(
            workspace,
            design_id=design_id,
            relpath=f"{design.strategy_id}.mq5",
            content=source,
        )
    return campaign


def _ex5_path_for(tmp_path: Path, design_id: str, strategy_id: str) -> Path:
    return tmp_path / "generation" / design_id / "Experts" / f"{strategy_id}.ex5"


def _draft_legacy_design_row(
    conn: sqlite3.Connection,
    tmp_path: Path,
    *,
    campaign: Campaign,
    design: StrategyDesign,
    design_id: str,
) -> None:
    """Draft a genuinely PRE-T4a `DRAFTED` row beside its real scaffolded workspace.

    `register_strategy_design()` can only ever write today's canonical
    document, and `strategy_designs.design_json` is write-once once the row
    exists, so a legacy row can neither be produced by it nor produced and
    then edited into that shape. It is produced the way the pre-T4a code
    produced one: the real, idempotent `scaffold_project()` kernel/Include copy
    first, then `StrategyDesignRepository.draft()` with the exact document that
    version wrote -- today's canonical text with the ADDITIVE
    `declared_directions` entry absent entirely. Every later step of the test
    (sandboxed source write, real mint) is the ordinary production one.

    T4a/T4b: the fixture `design` this helper receives is an ordinary ADMITTED
    one, so its declaration is removed HERE rather than expected to be missing
    -- `model_copy(update={"declared_directions": None})` is the explicit
    override that builds the pre-T4a shape, and the draft below is the
    sanctioned repository write rather than a bypass of admission.
    """
    scaffold_project(
        design,
        candidate_id=design_id,
        workspace_root=tmp_path / "generation",
        kernel_root=DEFAULT_KERNEL_ROOT,
    )
    canonical = design.model_copy(update={"declared_directions": None}).model_dump_json()
    legacy = canonical.replace('"declared_directions":null,', "", 1)
    assert legacy != canonical
    assert '"declared_directions"' not in legacy
    StrategyDesignRepository(conn).draft(
        campaign_id=campaign.id,
        design_id=design_id,
        design_json=legacy,
        created_at_utc="2020-02-01T00:00:00Z",
    )


def _write_fake_ex5(
    tmp_path: Path, design_id: str, strategy_id: str, *, content: bytes = b"fake-ex5-bytes"
) -> Path:
    """Write a fake compiled `.ex5` directly (bypassing `verify_compile`),
    AND its matching compiled-source sha256 sidecar computed from
    whatever `.mq5` source is on disk right now -- mirrors what a real
    `verify_compile()` success would have written, so this fixture keeps
    representing "compile_project already succeeded for the CURRENTLY
    authored source" (fix round, WARNING 3: `freeze_and_mint` now refuses
    to mint without a matching sidecar). A test that mutates the source
    AFTER calling this helper and still expects a successful stale-
    artifact check must call this helper again post-mutation."""
    ex5_path = _ex5_path_for(tmp_path, design_id, strategy_id)
    ex5_path.parent.mkdir(parents=True, exist_ok=True)
    ex5_path.write_bytes(content)
    mq5_path = ex5_path.with_suffix(".mq5")
    if mq5_path.is_file():
        verification_module._write_compile_receipt(
            ex5_path.parent.parent,
            design_id,
            strategy_id,
            hash_ea_source(mq5_path),
            verification_module._hash_ex5(ex5_path),
        )
    return ex5_path


def _default_compile_fn(mq5_path: Path) -> Path:
    ex5_path = mq5_path.with_suffix(".ex5")
    ex5_path.write_bytes(b"fake-compiled-ex5-bytes")
    return ex5_path


def _default_smoke_fn(ex5_path: Path, inputs: dict[str, int | float | bool]) -> SmokeReport:
    return SmokeReport(passed=True, trades=5)


def _default_diagnostic_fn(ex5_path: Path, inputs: dict[str, int | float | bool]) -> str:
    return _DEFAULT_DIAGNOSTIC_LOG


def _make_deps(*, compile_fn=None, smoke_fn=None, diagnostic_fn=None) -> VerificationDeps:
    return VerificationDeps(
        compile_fn=compile_fn or _default_compile_fn,
        smoke_fn=smoke_fn or _default_smoke_fn,
        diagnostic_backtest_fn=diagnostic_fn or _default_diagnostic_fn,
    )


def _finalize_generated(conn: sqlite3.Connection, *, campaign: Campaign, design_id: str) -> None:
    """Move a DRAFTED design row to GENERATED WITHOUT going through
    `freeze_and_mint` -- for the forensic-re-verification proof (task
    5.8), which must exercise the verify functions against an already-
    finalized row independent of this file's own freeze tests."""
    candidate = CandidateRepository(conn).create(
        campaign_id=campaign.id,
        candidate_id=f"cand-{design_id}",
        params_json="{}",
        generation=1,
        parameter_count=1,
        complexity_score=1.0,
        created_at_utc="2020-02-02T00:00:00Z",
    )
    # Advance out of IDEA first: the real mint does this before binding
    # the design, and migration 016 refuses a design bound to a
    # still-IDEA candidate.
    conn.execute("UPDATE candidates SET state = 'GENERATED' WHERE id = ?", (candidate.id,))
    conn.commit()
    StrategyDesignRepository(conn).finalize_generated(
        design_id=design_id,
        candidate_id=candidate.id,
        code_sha256="a" * 64,
        finalized_at_utc="2020-02-02T00:00:00Z",
    )


class TestAuthoringInputMap:
    def test_maps_registered_defaults_execution_and_sizing_without_unowned_inputs(self) -> None:
        fixed_lot = _design(strategy_id="input-map-lot-01")
        fixed_cash_risk = fixed_lot.model_copy(
            update={
                "risk": PositionSizing(
                    mode=PositionSizingMode.FIXED_CASH_RISK, risk_per_trade=50.0
                ),
                "execution": ExecutionSettings(
                    evaluate_on=EvaluationTiming.CLOSED_BAR, max_positions=3
                ),
            }
        )

        assert build_authoring_input_map(fixed_lot, diagnostic=False) == {
            "FastPeriod": 10,
            "InpMaxPositions": 1,
            "InpFixedLot": 0.1,
            "InpRiskPerTrade": 0.0,
            "InpDiagnosticMode": False,
        }
        assert build_authoring_input_map(fixed_cash_risk, diagnostic=True) == {
            "FastPeriod": 10,
            "InpMaxPositions": 3,
            "InpFixedLot": 0.0,
            "InpRiskPerTrade": 50.0,
            "InpDiagnosticMode": True,
        }


_LIMIT_LIFECYCLE = """
SStrategyContext ctx;
int OnInit() { if(!MQLInfoInteger(MQL_TESTER)) return INIT_FAILED; return INIT_SUCCEEDED; }
void OnTick() {
    if(!Trade_ServiceOwnLimits(ctx)) return;
    if(!Trade_PlaceOwnLimit(ctx, side, entry, sl, tp, lots, intent, cash)) return;
}
double OnTester() { return Trade_FinalizeOwnLimits(ctx) ? 1.0 : 0.0; }
"""


def test_limit_v2_bound_adapter_selection_and_substitution(conn, tmp_path):
    from rtb.flow.adapters import _LimitedAdapter
    from rtb.flow.limit_requirements import TESTER_LIMIT_CAPABILITY

    design = _design(strategy_id="limit-selection-01").model_copy(update={
        "required_capabilities": (CapabilityDefinition(
            name=TESTER_LIMIT_CAPABILITY, tier=CapabilityTier.AUDITED, rationale="test",
        ),),
    })
    design_id = "design-limit-selection-01"
    _register_and_author(conn, tmp_path, design=design, design_id=design_id,
                         source=_LIMIT_LIFECYCLE)
    workspace = _verification_workspace(conn, tmp_path)
    result = verify_compile(workspace, _make_deps(), design_id=design_id)
    binary = Path(result["ex5_path"])
    source_path = binary.with_suffix(".mq5")
    root = binary.parent.parent
    calls = []
    adapter = _LimitedAdapter(
        lambda *args, **kwargs: calls.append(kwargs), _pending_custody_recheck=lambda: None,
    )

    def select(*, candidate=design, candidate_adapter=adapter):
        return verification_module._select_limit_adapter(
            root, design_id, candidate, source_path, binary, candidate_adapter
        )

    selected, _receipt, _raw_source = select()
    selected(binary, {})
    assert calls == [{
        "require_limit_completion": True,
        "expected_ex5_sha256": verification_module._hash_ex5(binary),
    }]
    assert adapter._requires_limit_completion is False
    with pytest.raises(VerificationError):
        select(candidate_adapter=lambda *a: None)
    with pytest.raises(VerificationError):
        select(candidate_adapter=_LimitedAdapter(lambda *a: None))
    changed_design = design.model_copy(update={"behavior": "different"})
    with pytest.raises(VerificationError):
        select(candidate=changed_design)
    receipt_path = verification_module._receipt_path(root)
    receipt_bytes = receipt_path.read_bytes()
    receipt_path.write_text('{}', encoding='utf-8')
    with pytest.raises(VerificationError):
        select()
    receipt_path.write_bytes(receipt_bytes)
    original_source = source_path.read_bytes()
    source_path.write_bytes(original_source + b'\n')
    with pytest.raises(VerificationError):
        select()
    source_path.write_bytes(original_source)
    binary.write_bytes(b"different binary")
    with pytest.raises(VerificationError):
        select()
    source_path.write_text(_LIMIT_LIFECYCLE.replace("void OnTick() {", "void OnTick() { log();"),
                           encoding="utf-8")
    verify_compile(workspace, _make_deps(), design_id=design_id)
    with pytest.raises(VerificationError, match="lifecycle"):
        select()
    assert len(calls) == 1


@pytest.mark.parametrize("stage", ("smoke", "semantic"))
@pytest.mark.parametrize(
    "receipt_state", ("missing", "v1", "stale", "bad-static", "stale-custody", "current"),
)
def test_premint_limit_verification_requires_an_armed_exact_build(
    conn, tmp_path, monkeypatch, stage, receipt_state,
):
    from types import SimpleNamespace

    from rtb.flow.adapters import _LimitedAdapter
    from rtb.flow.limit_requirements import TESTER_LIMIT_CAPABILITY
    from rtb.mcp import verification as mcp_verification
    from rtb.tester.pending_registry import PendingRegistryRefusal

    design = StrategyDesign.model_validate({
        "schema_version": 1,
        "assumptions": [],
        "strategy_id": "ea08-setforget-r1",
        "market": {"symbol": "EURUSD", "timeframe": "M15"},
        "declared_directions": ["long", "short"],
        "behavior": "Closed-bar rejection at a confirmed swing.",
        "signals": {"entry_description": "Pin or engulfing", "exit_description": "Stop or 2R"},
        "risk": {"mode": "fixed_cash_risk", "risk_per_trade": 50.0, "min_lot": 0.01},
        "execution": {"evaluate_on": "closed_bar", "max_positions": 1},
        "required_capabilities": [
            {"name": TESTER_LIMIT_CAPABILITY, "tier": "audited", "rationale": "Tester only"},
        ],
        "parameters": [{"name": "AtrPeriod", "type": "int", "default": 14,
                        "minimum": 12, "maximum": 16, "step": 2, "optimizable": True}],
        "acceptance_examples": [{"example_id": "ex-1", "given": "Confirmed pin",
                                 "expect": "Protected midpoint LIMIT"}],
    })
    source = (Path(__file__).resolve().parents[1] /
              "mql5/strategies/ea08_setforget/ea08_setforget.mq5").read_text(encoding="utf-8")
    if receipt_state == "bad-static":
        source = source.replace(
            "if(Context_IsNewBar(ctx))",
            "RtbPending_service_ready = true;\n   if(Context_IsNewBar(ctx))",
        )
    design_id = "design-ea08-premint-01"
    _register_and_author(conn, tmp_path, design=design, design_id=design_id, source=source)
    workspace = _verification_workspace(conn, tmp_path)
    calls = []

    def run(expert, inputs, limits, **kwargs):
        calls.append((expert, kwargs))
        if stage == "smoke":
            return _default_smoke_fn(expert, inputs)
        return _default_diagnostic_fn(expert, inputs)

    def recheck_custody():
        if receipt_state == "stale-custody":
            raise PendingRegistryRefusal("stale fixture custody")

    adapter = _LimitedAdapter(run, _pending_custody_recheck=recheck_custody)
    deps = _make_deps(smoke_fn=adapter, diagnostic_fn=adapter)
    reservations = []
    monkeypatch.setattr(mcp_verification, "_reserve_mission_model1_dispatch",
                        lambda *_args, **kwargs: reservations.append(kwargs["operation"]))
    operation = f"run_{stage}"
    deps = mcp_verification._with_mission_model1_reservation(
        SimpleNamespace(deps=deps), {"design_id": design_id}, operation=operation,
    )
    compiled = verify_compile(workspace, deps, design_id=design_id)
    expert = Path(compiled["ex5_path"])
    receipt_path = verification_module._receipt_path(expert.parent.parent)
    if receipt_state == "missing":
        receipt_path.unlink()
    elif receipt_state == "v1":
        document = json.loads(receipt_path.read_text(encoding="utf-8"))
        document["schema_version"] = 1
        document.pop("limit_design_sha256")
        receipt_path.write_text(json.dumps(document), encoding="utf-8")
    elif receipt_state == "stale":
        expert.write_bytes(b"substituted after the compile receipt")
    verify = verify_smoke if stage == "smoke" else verify_semantic
    if receipt_state != "current":
        def no_claim(*_args, **_kwargs):
            pytest.fail("a refused LIMIT verification must not persist a claim")

        options = {"evidence_sink": no_claim} if stage == "smoke" else {}
        reason = {"bad-static": "static checks", "stale-custody": "custody"}.get(
            receipt_state, "receipt",
        )
        with pytest.raises(VerificationError, match=reason):
            verify(workspace, deps, design_id=design_id, **options)
        assert calls == reservations == []
        return

    assert verify(workspace, deps, design_id=design_id)["status"] == "ok"
    assert reservations == [operation]
    assert calls == [(expert, {
        "require_limit_completion": True,
        "expected_ex5_sha256": verification_module._hash_ex5(expert),
    })]
    assert verify_static(workspace, design_id=design_id)["passed"] is False


def test_limit_generation_bakes_from_retained_authored_v2_without_reusing_its_receipt(
    conn, tmp_path,
):
    from rtb.flow.adapters import _LimitedAdapter
    from rtb.storage.generation_attempts import GenerationAttemptRepository
    from tests.test_tester_limit_requirements import _ea08_baked_case

    design, authored, _baked = _ea08_baked_case("H1")
    design_id = "design-ea08-bake-01"
    _register_and_author(conn, tmp_path, design=design, design_id=design_id,
                         source=authored.decode("utf-8"))
    workspace = _verification_workspace(conn, tmp_path)
    tester = _LimitedAdapter(lambda *_args, **_kwargs: pytest.fail("no testing in the bake"),
                             _pending_custody_recheck=lambda: None)
    deps = _make_deps(diagnostic_fn=tester)
    result = verify_compile(workspace, deps, design_id=design_id)
    expert = Path(result["ex5_path"])
    source = expert.with_suffix(".mq5")
    project = expert.parent.parent
    raw = source.read_bytes()
    v2 = verification_module._read_compile_receipt(
        project, design_id, design.strategy_id, require_limit=True,
    )
    attempt, _ = verification_module._ensure_mcp_generation_authority(
        workspace, deps, design_id=design_id, candidate_id="candidate-ea08-bake-01",
        design=design, mq5_path=source, ex5_path=expert, design_root=project,
        now_utc="2026-11-29T00:00:00Z",
    )
    repo = GenerationAttemptRepository(conn)
    assert repo.get(attempt).state == "SUCCEEDED"
    seed = repo.seed(attempt)
    plan = json.loads(seed.plan_json)
    assert plan["limit_authored_receipt"] == v2
    assert plan["limit_authored_raw"].encode("utf-8") == raw
    assert source.read_bytes() == seed.source_text.encode("utf-8")
    assert repo.code_sha256_for_seed(attempt) == verification_module._hash_ex5(expert)
    assert not verification_module._receipt_path(project).exists()
    verified = verification_module._verify_baked_limit_generation(
        repo, design, design_id=design_id, candidate_id="candidate-ea08-bake-01",
        attempt_id=attempt, mq5_path=source, ex5_path=expert, design_root=project,
    )
    assert verified == (plan["authored_source"], seed.source_sha256,
                        verification_module._hash_ex5(expert))
    expert.write_bytes(b"different binary")
    with pytest.raises(VerificationError, match="baked LIMIT"):
        verification_module._verify_baked_limit_generation(
            repo, design, design_id=design_id, candidate_id="candidate-ea08-bake-01",
            attempt_id=attempt, mq5_path=source, ex5_path=expert, design_root=project,
        )


@pytest.mark.parametrize("sealed", (False, True))
def test_limit_mint_requires_sealed_diagnostic_of_the_baked_build(
    conn, tmp_path, monkeypatch, sealed,
):
    from hashlib import sha256
    from types import SimpleNamespace

    from rtb.flow.adapters import _LimitedAdapter
    from rtb.storage.generation_attempts import GenerationAttemptRepository
    from rtb.tester.pending_registry import PendingRegistryRefusal
    from tests.test_tester_limit_requirements import _ea08_baked_case

    blueprint, authored, _ = _ea08_baked_case("H1")
    data = blueprint.model_dump(mode="json")
    data["acceptance_examples"] = [{
        "example_id": "ex-pin", "given": "Eligible bullish pin", "expect": "Long signal",
        "conditions": {"pin": 1.0}, "expected_long_signal": True,
    }]
    design = StrategyDesign.model_validate(data)
    design_id = "design-ea08-mint-01"
    candidate_id = "candidate-ea08-mint-01"
    campaign = _register_and_author(conn, tmp_path, design=design, design_id=design_id,
                                    source=authored.decode("utf-8"))
    monkeypatch.setattr(verification_module.ExecutionProfileRepository, "project_for_campaign",
                        lambda *_args: SimpleNamespace(profile_id=1))
    workspace = _verification_workspace(conn, tmp_path)
    tested = []

    def compile_fn(source):
        binary = source.with_suffix(".ex5")
        binary.write_bytes(b"compiled:" + sha256(source.read_bytes()).digest())
        return binary

    def execute(expert, inputs, limits, **policy):
        assert b"RTBUserOnTick" in expert.with_suffix(".mq5").read_bytes()
        assert policy == {"require_limit_completion": True,
                          "expected_ex5_sha256": sha256(expert.read_bytes()).hexdigest()}
        tested.append(policy)
        if not sealed:
            raise PendingRegistryRefusal("LIMIT completion proof missing")
        return _verifying_diagnostic_log().replace("fast_ma=1.2345;", "pin=1;")

    deps = _make_deps(compile_fn=compile_fn, diagnostic_fn=_LimitedAdapter(
        execute, _pending_custody_recheck=lambda: None,
    ))
    first = verify_compile(workspace, deps, design_id=design_id)
    authored_digest = sha256(Path(first["ex5_path"]).read_bytes()).hexdigest()
    service, sink = _limit_publication_sink(conn, tmp_path, workspace)
    kwargs = dict(design_id=design_id, campaign_id=campaign.campaign_id,
                  candidate_id=candidate_id, generation=1, complexity_score=1.0,
                  now_utc="2020-02-02T00:00:00Z", usage_fn=_usage_fn, publication_sink=sink)
    if not sealed:
        with pytest.raises(PendingRegistryRefusal, match="completion proof"):
            freeze_and_mint(workspace, deps, **kwargs)
        assert StrategyDesignRepository(conn).get(design_id).status == "DRAFTED"
        with pytest.raises(ValueError, match="no selected"):
            GenerationAttemptRepository(conn).selected(candidate_id)
        # A newly compiled authored revision is not the rejected baked build.
        source = Path(first["ex5_path"]).with_suffix(".mq5")
        source.write_bytes(authored + b"\n// Revised authored draft\n")
        verify_compile(workspace, deps, design_id=design_id)
        sealed = True
        expected_calls = 2
    else:
        expected_calls = 1
    result = freeze_and_mint(workspace, deps, **kwargs)
    assert result["status"] == "minted"
    assert result["code_sha256"] != authored_digest
    repo = GenerationAttemptRepository(conn)
    selected = repo.selected(candidate_id)
    assert repo.code_sha256_for_seed(selected.attempt_id) == result["code_sha256"]
    assert len(tested) == expected_calls
    publication = result["publication"]
    assert publication["status"] == "published"
    qualification = publication["technical_qualification"]
    assert "selected generation" in qualification["checks"]["compile"]["detail"]["basis"]
    assert qualification["checks"]["static"]["state"] == "passed"
    assert qualification["checks"]["semantic"]["state"] == "passed"
    assert qualification["checks"]["smoke"]["state"] == "missing"
    assert qualification["qualified"] is False
    _check_post_mint_limit_smoke(service, workspace, deps, design_id, result)
    _check_limit_publication_provenance(service, workspace, kwargs, result)


def _check_post_mint_limit_smoke(service, workspace, deps, design_id, minted):
    """Post-mint smoke authenticates and arms the selected bake, never authored proof."""
    from dataclasses import replace
    from hashlib import sha256

    from rtb.flow.adapters import _LimitedAdapter
    from rtb.flow.deps import SmokeReport

    baked = Path(workspace.workspace_root) / design_id / "Experts"
    ex5 = next(baked.glob("*.ex5"))
    calls = []

    def smoke(expert, inputs, limits, **policy):
        calls.append(policy)
        assert policy == {"require_limit_completion": True,
                          "expected_ex5_sha256": minted["code_sha256"]}
        assert inputs["InpDiagnosticMode"] is False
        return SmokeReport(passed=True, trades=3, messages=())

    recorded = []

    def sink(request):
        recorded.append(request)
        return service.record_native_smoke_evidence(request, now_utc="2020-02-03T00:00:00Z")

    adapter = _LimitedAdapter(smoke, _pending_custody_recheck=lambda: None)
    outcome = verify_smoke(workspace, replace(deps, smoke_fn=adapter), design_id=design_id,
                           evidence_sink=sink, diagnostic=False)
    assert outcome["passed"] is True and len(calls) == 1
    claim = recorded[0].evidence
    assert claim.subject_ex5_sha256 == claim.receipt_ex5_sha256 == minted["code_sha256"]
    assert claim.subject_source_sha256 == claim.receipt_source_sha256
    assert claim.generation_attempt_id is not None
    assert outcome["smoke_evidence"]["status"] == "recorded"
    version_id = minted["publication"]["version_id"]
    qualification = service.qualification_for_version(version_id)
    assert {kind: qualification.state_of(kind)
            for kind in ("compile", "static", "semantic", "smoke")} == dict.fromkeys(
        ("compile", "static", "semantic", "smoke"), "passed")
    assert qualification.qualified is True
    # A tampered bake is never smoked or recorded.
    ex5.write_bytes(ex5.read_bytes() + b"x")
    with pytest.raises(StaleCompiledArtifactError):
        verify_smoke(workspace, replace(deps, smoke_fn=adapter), design_id=design_id,
                     evidence_sink=sink, diagnostic=False)
    assert len(calls) == 1 and len(recorded) == 2
    assert sha256(ex5.read_bytes()).hexdigest() != minted["code_sha256"]
    ex5.write_bytes(ex5.read_bytes()[:-1])
    assert sha256(ex5.read_bytes()).hexdigest() == minted["code_sha256"]


def _limit_publication_sink(conn, tmp_path, workspace):
    from rtb.storage.strategy_library import LibrarySupportedInput, StrategyLibraryArtifactStore
    from rtb.strategy_library.service import PublicationMetadata, StrategyLibraryPublicationService

    service = StrategyLibraryPublicationService(
        conn=conn, artifacts=StrategyLibraryArtifactStore(tmp_path / "library"),
        workspace_root=workspace.workspace_root, kernel_root=workspace.kernel_root,
    )
    metadata = PublicationMetadata(
        name="EA08 setforget", strategy_description="Tester-only pin and engulfing strategies",
        version_description="Controlled library fixture for baked LIMIT proof",
        supported_inputs=(LibrarySupportedInput(name="AtrPeriod", kind="integer", required=True,
                                                minimum=12, maximum=16),),
    )
    return service, service.mint_publication_sink(metadata=metadata)


def _check_limit_publication_provenance(service, workspace, keys, minted):
    from rtb.strategy_library.service import ProvenanceUnavailableError

    ids = {key: keys[key] for key in ("design_id", "campaign_id", "candidate_id")}
    provenance = service.resolve_provenance(**ids)
    assert provenance.ex5_sha256 == provenance.receipt_ex5_sha256 == minted["code_sha256"]
    assert provenance.instrumented_source_sha256 == provenance.receipt_source_sha256
    observed = service._static_observation(
        provenance=provenance, timestamp=keys["now_utc"], design_id=keys["design_id"],
    )
    assert observed.state == "passed"
    artifact = Path(workspace.workspace_root) / keys["design_id"] / "Experts"
    expert = next(artifact.glob("*.ex5"))
    expert.write_bytes(b"different ex5")
    with pytest.raises(ProvenanceUnavailableError, match="baked LIMIT"):
        service.resolve_provenance(**ids)


def test_tester_limit_capability_is_registered_as_audited_execution():
    from rtb.flow.limit_requirements import TESTER_LIMIT_CAPABILITY
    from rtb.mission.catalog import resolve_capability

    capability = resolve_capability(TESTER_LIMIT_CAPABILITY)
    assert capability.kind == "execution"
    assert {"static", "semantic"}.issubset(capability.required_evidence)


def test_limit_static_tool_requires_exact_v2_and_captured_profile(conn, tmp_path, monkeypatch):
    from types import SimpleNamespace

    from rtb.flow.staticcheck import run_static_checks
    from rtb.tester.pending_registry import PendingRegistryAuthority
    from tests.test_tester_limit_requirements import _ea08_baked_case

    design, authored, _ = _ea08_baked_case("H1")
    design_id = "design-ea08-static-01"
    _register_and_author(conn, tmp_path, design=design, design_id=design_id,
                         source=authored.decode("utf-8"))
    workspace = _verification_workspace(conn, tmp_path)
    receipt = verify_compile(workspace, _make_deps(), design_id=design_id)
    assert not verify_static(workspace, design_id=design_id)["passed"]
    profiles = verification_module.ExecutionProfileRepository
    monkeypatch.setattr(profiles, "project_for_campaign", lambda *_: SimpleNamespace(profile_id=17))
    profile = SimpleNamespace(symbol="EURUSD", require_professional_decisive=lambda: None)
    monkeypatch.setattr(profiles, "runtime_projection",
                        lambda *_: SimpleNamespace(runtime_profile=profile))
    monkeypatch.setattr(PendingRegistryAuthority, "from_profile", lambda _: None)
    with pytest.raises(VerificationError, match="captured pending custody"):
        verify_static(workspace, design_id=design_id)
    monkeypatch.setattr(PendingRegistryAuthority, "from_profile",
                        lambda _: SimpleNamespace(recheck=lambda: None))
    assert verify_static(workspace, design_id=design_id)["passed"]
    assert not run_static_checks(authored.decode("utf-8"), design).passed
    source = Path(receipt["ex5_path"]).with_suffix(".mq5")
    source.write_bytes(source.read_bytes() + b"\n")
    with pytest.raises(VerificationError, match="receipt"):
        verify_static(workspace, design_id=design_id)


class TestVerifyCompile:
    def test_limit_compile_receipt_binds_authored_source_and_exact_binary(self, conn, tmp_path):
        from hashlib import sha256

        from rtb.flow.limit_requirements import TESTER_LIMIT_CAPABILITY, bind_limit_requirement

        design = _design(strategy_id="limit-compile-01").model_copy(update={
            "required_capabilities": (CapabilityDefinition(
                name=TESTER_LIMIT_CAPABILITY, tier=CapabilityTier.AUDITED, rationale="test",
            ),),
        })
        design_id = "design-limit-compile-01"
        source = (
            "void OnTick() { Trade_ServiceOwnLimits(ctx); Trade_PlaceOwnLimit(ctx); }\n"
            "double OnTester() { Trade_FinalizeOwnLimits(ctx); return 0.0; }\n"
        )
        _register_and_author(conn, tmp_path, design=design, design_id=design_id, source=source)
        result = verify_compile(_verification_workspace(conn, tmp_path), _make_deps(),
                                design_id=design_id)
        assert result["ok"] is True and result["diagnostics"] == []
        binary = Path(result["ex5_path"])
        raw = binary.with_suffix(".mq5").read_bytes()
        expected = bind_limit_requirement(design, raw)
        assert expected is not None
        root = binary.parent.parent
        with pytest.raises(StaleCompiledArtifactError, match="required schema"):
            verification_module._read_compile_receipt(root, design_id, design.strategy_id)
        receipt = verification_module._read_compile_receipt(
            root, design_id, design.strategy_id, require_limit=True,
        )
        assert receipt["schema_version"] == 2
        assert receipt["limit_design_sha256"] == expected.design_sha256
        assert receipt["source_sha256"] == expected.source_sha256
        assert receipt["ex5_sha256"] == sha256(binary.read_bytes()).hexdigest()

    @pytest.mark.parametrize("baked", (False, True))
    def test_limit_compile_refuses_missing_or_baked_lifecycle_before_compiler(
        self, conn, tmp_path, baked,
    ):
        from rtb.flow.limit_requirements import TESTER_LIMIT_CAPABILITY

        design = _design(strategy_id="limit-missing-role-01").model_copy(update={
            "required_capabilities": (CapabilityDefinition(
                name=TESTER_LIMIT_CAPABILITY, tier=CapabilityTier.AUDITED, rationale="test",
            ),),
        })
        design_id = "design-limit-missing-role-01"
        source = _GOOD_SOURCE
        if baked:
            source += (
                '\ninput string InpAttestationAttemptId = "";\n'
                "void LimitRoles() { Trade_ServiceOwnLimits(ctx); "
                "Trade_PlaceOwnLimit(ctx); Trade_FinalizeOwnLimits(ctx); }\n"
            )
        _register_and_author(conn, tmp_path, design=design, design_id=design_id, source=source)
        workspace = _verification_workspace(conn, tmp_path)
        reason = "authored source, not baked" if baked else "needs all lifecycle identifiers"
        with pytest.raises(VerificationError, match=reason):
            verify_compile(workspace, None, design_id=design_id)
        root = workspace.workspace_root / design_id
        assert not list(root.rglob("*.ex5"))
        assert not verification_module._receipt_path(root).exists()

    def test_fake_compile_writes_ex5_and_returns_ok_true(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        design = _design(strategy_id="vc-happy-01")
        _register_and_author(conn, tmp_path, design=design, design_id="design-vc-happy-01")
        workspace = _verification_workspace(conn, tmp_path)
        deps = _make_deps()

        result = verify_compile(workspace, deps, design_id="design-vc-happy-01")

        assert result["ok"] is True
        assert result["status"] == "ok"
        assert result["diagnostics"] == []
        binary = Path(result["ex5_path"])
        assert binary.is_file()
        receipt = verification_module._read_compile_receipt(
            binary.parent.parent, "design-vc-happy-01", design.strategy_id,
        )
        assert receipt["schema_version"] == 1 and "limit_design_sha256" not in receipt

    def test_compile_error_yields_ok_false_with_diagnostics(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        design = _design(strategy_id="vc-fail-01")
        _register_and_author(conn, tmp_path, design=design, design_id="design-vc-fail-01")
        workspace = _verification_workspace(conn, tmp_path)

        def _failing_compile(mq5_path: Path) -> Path:
            raise CompileError("bad EA")

        deps = _make_deps(compile_fn=_failing_compile)

        result = verify_compile(workspace, deps, design_id="design-vc-fail-01")

        assert result["ok"] is False
        assert result["status"] == "ok_false"
        assert result["diagnostics"] == ["bad EA"]

    def test_compile_launch_error_is_re_raised_unchanged(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        design = _design(strategy_id="vc-launch-01")
        _register_and_author(conn, tmp_path, design=design, design_id="design-vc-launch-01")
        workspace = _verification_workspace(conn, tmp_path)

        def _launch_failing_compile(mq5_path: Path) -> Path:
            raise CompileLaunchError("environment fault")

        deps = _make_deps(compile_fn=_launch_failing_compile)

        with pytest.raises(CompileLaunchError):
            verify_compile(workspace, deps, design_id="design-vc-launch-01")

    def test_missing_source_raises_source_artifact_missing_error(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        design = _design(strategy_id="vc-nosrc-01")
        _register_and_author(
            conn, tmp_path, design=design, design_id="design-vc-nosrc-01", source=None
        )
        workspace = _verification_workspace(conn, tmp_path)
        deps = _make_deps()

        with pytest.raises(SourceArtifactMissingError):
            verify_compile(workspace, deps, design_id="design-vc-nosrc-01")

    def test_missing_design_row_raises_design_not_found_error(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        workspace = _verification_workspace(conn, tmp_path)
        deps = _make_deps()

        with pytest.raises(DesignNotFoundError):
            verify_compile(workspace, deps, design_id="design-never-registered")


class TestVerifyStatic:
    def test_green_source_passes(self, conn: sqlite3.Connection, tmp_path: Path) -> None:
        design = _design(strategy_id="vs-green-01")
        _register_and_author(conn, tmp_path, design=design, design_id="design-vs-green-01")
        workspace = _verification_workspace(conn, tmp_path)

        result = verify_static(workspace, design_id="design-vs-green-01")

        assert result["passed"] is True
        assert result["findings"] == []

    def test_bad_source_fails_with_expected_findings(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        design = _design(strategy_id="vs-bad-01")
        _register_and_author(
            conn, tmp_path, design=design, design_id="design-vs-bad-01", source=_STATIC_BAD_SOURCE
        )
        workspace = _verification_workspace(conn, tmp_path)

        result = verify_static(workspace, design_id="design-vs-bad-01")

        assert result["passed"] is False
        codes = {finding["code"] for finding in result["findings"]}
        assert "NEWBAR_GATE_MISSING" in codes

    def test_missing_design_row_raises_design_not_found_error(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        workspace = _verification_workspace(conn, tmp_path)

        with pytest.raises(DesignNotFoundError):
            verify_static(workspace, design_id="design-never-registered")

    def test_missing_source_raises_source_artifact_missing_error(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        design = _design(strategy_id="vs-nosrc-01")
        _register_and_author(
            conn, tmp_path, design=design, design_id="design-vs-nosrc-01", source=None
        )
        workspace = _verification_workspace(conn, tmp_path)

        with pytest.raises(SourceArtifactMissingError):
            verify_static(workspace, design_id="design-vs-nosrc-01")


class TestVerifySmoke:
    @pytest.mark.parametrize("diagnostic", [False, True])
    def test_diagnostic_input_is_explicit(
        self, conn: sqlite3.Connection, tmp_path: Path, diagnostic: bool
    ) -> None:
        design = _design(strategy_id="vsm-flag-01")
        _register_and_author(conn, tmp_path, design=design, design_id="design-vsm-flag-01")
        _write_fake_ex5(tmp_path, "design-vsm-flag-01", design.strategy_id)
        captured = []

        def smoke(_path, inputs):
            captured.append(inputs["InpDiagnosticMode"])
            return SmokeReport(passed=False, trades=0,
                               diagnostics={"status": "captured", "record_count": 2})

        result = verify_smoke(
            _verification_workspace(conn, tmp_path), _make_deps(smoke_fn=smoke),
            design_id="design-vsm-flag-01", diagnostic=diagnostic,
        )
        assert captured == [diagnostic]
        assert result["passed"] is False
        if diagnostic:
            assert result["diagnostics"] == {"status": "captured", "record_count": 2}
        else:
            assert "diagnostics" not in result

    @pytest.mark.parametrize("diagnostic", [None, 0, 1, "true"])
    def test_diagnostic_refuses_non_boolean(self, conn, tmp_path, diagnostic) -> None:
        with pytest.raises(ValueError, match="diagnostic must be a boolean"):
            verify_smoke(
                _verification_workspace(conn, tmp_path), _make_deps(),
                design_id="absent", diagnostic=diagnostic,
            )

    def test_ex5_present_returns_smoke_data(self, conn: sqlite3.Connection, tmp_path: Path) -> None:
        design = _design(strategy_id="vsm-happy-01")
        _register_and_author(conn, tmp_path, design=design, design_id="design-vsm-happy-01")
        _write_fake_ex5(tmp_path, "design-vsm-happy-01", design.strategy_id)
        workspace = _verification_workspace(conn, tmp_path)
        captured: list[dict[str, int | float | bool]] = []

        def _smoke(_ex5_path: Path, inputs: dict[str, int | float | bool]) -> SmokeReport:
            captured.append(inputs)
            return SmokeReport(passed=True, trades=7)

        result = verify_smoke(
            workspace, _make_deps(smoke_fn=_smoke), design_id="design-vsm-happy-01"
        )

        assert result["passed"] is True
        assert result["trades"] == 7
        assert result["messages"] == []
        assert captured == [
            {
                "FastPeriod": 10,
                "InpMaxPositions": 1,
                "InpFixedLot": 0.1,
                "InpRiskPerTrade": 0.0,
                "InpDiagnosticMode": False,
            }
        ]

    def test_missing_ex5_raises_compiled_artifact_missing_error(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        design = _design(strategy_id="vsm-noex5-01")
        _register_and_author(conn, tmp_path, design=design, design_id="design-vsm-noex5-01")
        workspace = _verification_workspace(conn, tmp_path)
        deps = _make_deps()

        with pytest.raises(CompiledArtifactMissingError):
            verify_smoke(workspace, deps, design_id="design-vsm-noex5-01")

    def test_missing_design_row_raises_design_not_found_error(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        workspace = _verification_workspace(conn, tmp_path)
        deps = _make_deps()

        with pytest.raises(DesignNotFoundError):
            verify_smoke(workspace, deps, design_id="design-never-registered")


class TestVerifySemantic:
    def test_ex5_present_returns_evaluation_verdict(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        design = _structured_design(strategy_id="vsem-happy-01")
        _register_and_author(conn, tmp_path, design=design, design_id="design-vsem-happy-01")
        _write_fake_ex5(tmp_path, "design-vsem-happy-01", design.strategy_id)
        workspace = _verification_workspace(conn, tmp_path)
        captured: list[dict[str, int | float | bool]] = []

        def _diagnostic(_ex5_path: Path, inputs: dict[str, int | float | bool]) -> str:
            captured.append(inputs)
            return _verifying_diagnostic_log()

        result = verify_semantic(
            workspace, _make_deps(diagnostic_fn=_diagnostic), design_id="design-vsem-happy-01"
        )

        assert result["outcome"] == "VERIFIED"
        assert result["example_verdicts"] == {"ex-structured": "VERIFIED"}
        assert result["structural_violations"] == []
        # `_verifying_diagnostic_log()` emits TWO matching SIGNAL_EVAL
        # records (change `rtb-flow-earned-ceiling-and-evidence-floor`,
        # design.md § "Decision 2 (F2)": bumped from one so every
        # `freeze_and_mint` test sharing this fixture clears the new
        # minting evidence floor).
        assert result["records_observed"] == 2
        assert result["example_match_counts"] == {"ex-structured": 2}
        assert captured == [
            {
                "FastPeriod": 10,
                "InpMaxPositions": 1,
                "InpFixedLot": 0.1,
                "InpRiskPerTrade": 0.0,
                "InpDiagnosticMode": True,
            }
        ]

    def test_malformed_log_raises_diagnostic_parse_error(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        design = _design(strategy_id="vsem-malformed-01")
        _register_and_author(conn, tmp_path, design=design, design_id="design-vsem-malformed-01")
        _write_fake_ex5(tmp_path, "design-vsem-malformed-01", design.strategy_id)
        workspace = _verification_workspace(conn, tmp_path)
        deps = _make_deps(
            diagnostic_fn=lambda ex5_path, inputs: (
                f"RTB|{_KERNEL_VERSION}|SIGNAL_EVAL|not_a_valid_payload"
            )
        )

        with pytest.raises(DiagnosticParseError):
            verify_semantic(workspace, deps, design_id="design-vsem-malformed-01")

    def test_missing_ex5_raises_compiled_artifact_missing_error(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        design = _design(strategy_id="vsem-noex5-01")
        _register_and_author(conn, tmp_path, design=design, design_id="design-vsem-noex5-01")
        workspace = _verification_workspace(conn, tmp_path)
        deps = _make_deps()

        with pytest.raises(CompiledArtifactMissingError):
            verify_semantic(workspace, deps, design_id="design-vsem-noex5-01")

    def test_missing_design_row_raises_design_not_found_error(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        workspace = _verification_workspace(conn, tmp_path)
        deps = _make_deps()

        with pytest.raises(DesignNotFoundError):
            verify_semantic(workspace, deps, design_id="design-never-registered")


class TestVerifyToolsReceiptGated:
    """D3 (design.md § "close the channel: receipt-gate the verify
    tools", scope extension): `verify_smoke`/`verify_semantic` used to
    gate only on the `.ex5` artifact's presence and symlink-ness, with NO
    compile-receipt check -- unlike `freeze_and_mint`, which is already
    receipt-bound. A `.ex5` with no receipt binding it to the `.mq5`
    beside it is not verifiable evidence, whatever produced it (this is
    the SAME channel C2's `generation.py` ghost-`.ex5` quarantine closes
    at the loop's own exit paths -- D3 closes it at the verify-tool
    boundary too, "close the channel, not the spelling")."""

    def test_verify_smoke_refuses_an_ex5_with_no_compile_receipt(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        design = _design(strategy_id="vsm-noreceipt-01")
        _register_and_author(conn, tmp_path, design=design, design_id="design-vsm-noreceipt-01")
        # Write the `.ex5` DIRECTLY -- bypassing `_write_fake_ex5()`'s own
        # matching-receipt write, and bypassing `verify_compile` too --
        # simulating exactly the shape of a C2 ghost artifact (or any
        # other out-of-band `.ex5` never bound to a receipted compile).
        ex5_path = _ex5_path_for(tmp_path, "design-vsm-noreceipt-01", design.strategy_id)
        ex5_path.parent.mkdir(parents=True, exist_ok=True)
        ex5_path.write_bytes(b"never-compiled-through-verify_compile")
        workspace = _verification_workspace(conn, tmp_path)
        deps = _make_deps()

        with pytest.raises(StaleCompiledArtifactError):
            verify_smoke(workspace, deps, design_id="design-vsm-noreceipt-01")

    def test_verify_semantic_refuses_an_ex5_with_no_compile_receipt(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        design = _design(strategy_id="vsem-noreceipt-01")
        _register_and_author(conn, tmp_path, design=design, design_id="design-vsem-noreceipt-01")
        ex5_path = _ex5_path_for(tmp_path, "design-vsem-noreceipt-01", design.strategy_id)
        ex5_path.parent.mkdir(parents=True, exist_ok=True)
        ex5_path.write_bytes(b"never-compiled-through-verify_compile")
        workspace = _verification_workspace(conn, tmp_path)
        deps = _make_deps()

        with pytest.raises(StaleCompiledArtifactError):
            verify_semantic(workspace, deps, design_id="design-vsem-noreceipt-01")

    def test_verify_smoke_refuses_a_receipt_stale_after_source_edit(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        design = _design(strategy_id="vsm-stalereceipt-01")
        _register_and_author(conn, tmp_path, design=design, design_id="design-vsm-stalereceipt-01")
        # A genuine matching receipt exists at first (mirrors a real
        # `verify_compile()` success)...
        _write_fake_ex5(tmp_path, "design-vsm-stalereceipt-01", design.strategy_id)
        # ...but the source is edited AFTERWARD, without recompiling --
        # the receipt now binds a source digest that no longer matches
        # what is on disk.
        mq5_path = (
            tmp_path
            / "generation"
            / "design-vsm-stalereceipt-01"
            / "Experts"
            / f"{design.strategy_id}.mq5"
        )
        mq5_path.write_text(
            _GOOD_SOURCE + "\n// edited after compile, never recompiled\n", encoding="utf-8"
        )
        workspace = _verification_workspace(conn, tmp_path)
        deps = _make_deps()

        with pytest.raises(StaleCompiledArtifactError):
            verify_smoke(workspace, deps, design_id="design-vsm-stalereceipt-01")

    def test_verify_smoke_and_semantic_succeed_with_a_genuine_matching_receipt(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        """Control: the ordinary case (a `.ex5` produced by, or faked as,
        a receipted `compile_project` run) keeps working unchanged."""
        design = _design(strategy_id="vsm-goodreceipt-01")
        _register_and_author(conn, tmp_path, design=design, design_id="design-vsm-goodreceipt-01")
        _write_fake_ex5(tmp_path, "design-vsm-goodreceipt-01", design.strategy_id)
        workspace = _verification_workspace(conn, tmp_path)
        deps = _make_deps()

        smoke_result = verify_smoke(workspace, deps, design_id="design-vsm-goodreceipt-01")
        semantic_result = verify_semantic(workspace, deps, design_id="design-vsm-goodreceipt-01")

        assert smoke_result["status"] == "ok"
        assert semantic_result["status"] == "ok"


class TestForensicReVerificationOnFinalizedDesign:
    """Task 5.8: verify tools are NOT coupled to `DRAFTED` -- a
    `GENERATED` design row still succeeds through all four verify
    functions (non-mutating forensic re-inspection)."""

    def test_all_four_verify_functions_succeed_against_a_generated_design(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        design = _design(strategy_id="forensic-01")
        campaign = _register_and_author(
            conn, tmp_path, design=design, design_id="design-forensic-01"
        )
        _write_fake_ex5(tmp_path, "design-forensic-01", design.strategy_id)
        _finalize_generated(conn, campaign=campaign, design_id="design-forensic-01")
        workspace = _verification_workspace(conn, tmp_path)
        deps = _make_deps()

        assert verify_compile(workspace, deps, design_id="design-forensic-01")["ok"] is True
        assert verify_static(workspace, design_id="design-forensic-01")["passed"] is True
        assert verify_smoke(workspace, deps, design_id="design-forensic-01")["passed"] is True
        assert (
            verify_semantic(workspace, deps, design_id="design-forensic-01")["outcome"]
            == "NOT_APPLICABLE"
        )


class TestFreezeAndMintSuccess:
    def test_success_mints_generated_candidate_and_finalizes_design(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        # G2.3: `freeze_and_mint` now REJECTS `SemanticOutcome.
        # NOT_APPLICABLE` (a prose-only design has zero behavioral
        # evidence), so a genuine minting-success test must use a
        # STRUCTURED design plus a diagnostic log that actually VERIFIES
        # it -- a prose-only `_design()` + the default log can no longer
        # reach `status == "minted"`.
        design = _structured_design(strategy_id="freeze-success-01")
        campaign = _register_and_author(
            conn, tmp_path, design=design, design_id="design-freeze-success-01"
        )
        _write_fake_ex5(tmp_path, "design-freeze-success-01", design.strategy_id)
        workspace = _verification_workspace(conn, tmp_path)
        captured: list[dict[str, int | float | bool]] = []

        def _diagnostic(_ex5_path: Path, inputs: dict[str, int | float | bool]) -> str:
            captured.append(inputs)
            return _verifying_diagnostic_log()

        result = freeze_and_mint(
            workspace,
            _make_deps(diagnostic_fn=_diagnostic),
            design_id="design-freeze-success-01",
            campaign_id=campaign.campaign_id,
            candidate_id="cand-freeze-success-01",
            generation=1,
            complexity_score=1.0,
            now_utc="2020-02-02T00:00:00Z",
            usage_fn=_usage_fn,
        )

        assert result["status"] == "minted"
        assert result["candidate_id"] == "cand-freeze-success-01"
        assert result["candidate_state"] == "GENERATED"
        assert len(result["code_sha256"]) == 64
        # Change `rtb-flow-earned-ceiling-and-evidence-floor`, design.md §
        # "2.4 Payload": ADDITIVE, present even on the success payload.
        assert result["example_match_counts"] == {"ex-structured": 2}
        assert captured == [
            {
                "FastPeriod": 10,
                "InpMaxPositions": 1,
                "InpFixedLot": 0.1,
                "InpRiskPerTrade": 0.0,
                "InpDiagnosticMode": True,
            }
        ]

        record = StrategyDesignRepository(conn).get("design-freeze-success-01")
        assert record.status == "GENERATED"
        assert record.candidate_id is not None
        assert record.code_sha256 == result["code_sha256"]

        log_rows = conn.execute(
            "SELECT from_state, to_state FROM transition_log WHERE candidate_id = ?",
            (record.candidate_id,),
        ).fetchall()
        assert log_rows == [("IDEA", "GENERATED")]


class TestFreezeAndMintLegacyDeclaredDirections:
    """Feature `reusable-strategy-library`, work unit T4a -- `freeze_and_mint`
    must still mint a `DRAFTED` row written before `declared_directions` existed.

    This is the surface where the regression was reachable in production:
    `freeze_and_mint()` re-reads the row, reconstructs the design from the
    row's own text, and hands both to `mint_generated_candidate()`, whose guard
    byte-compares a fresh `design.model_dump_json()` against that text. The
    reconstructed design emits `"declared_directions":null` while the legacy
    row has no such key at all, so plain byte equality refused every pre-T4a
    `DRAFTED` design. These tests drive the whole path -- real scaffold, real
    draft, real mint -- with only the native boundaries faked, exactly as every
    other test in this file does.
    """

    def test_a_pre_t4a_drafted_row_reaches_minted(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        design = _structured_design(strategy_id="freeze-legacy-directions-01")
        campaign = _make_campaign(conn)
        design_id = "design-freeze-legacy-directions-01"
        _draft_legacy_design_row(
            conn, tmp_path, campaign=campaign, design=design, design_id=design_id
        )
        write_project_file(
            _authoring_workspace(conn, tmp_path),
            design_id=design_id,
            relpath=f"{design.strategy_id}.mq5",
            content=_GOOD_SOURCE,
        )
        _write_fake_ex5(tmp_path, design_id, design.strategy_id)

        result = freeze_and_mint(
            _verification_workspace(conn, tmp_path),
            _make_deps(diagnostic_fn=lambda ex5_path, inputs: _verifying_diagnostic_log()),
            design_id=design_id,
            campaign_id=campaign.campaign_id,
            candidate_id="cand-freeze-legacy-directions-01",
            generation=1,
            complexity_score=1.0,
            now_utc="2020-02-02T00:00:00Z",
            usage_fn=_usage_fn,
        )

        assert result["status"] == "minted"
        assert result["candidate_state"] == "GENERATED"
        record = StrategyDesignRepository(conn).get(design_id)
        assert record.status == "GENERATED"
        # The row still holds the ORIGINAL pre-T4a text, verbatim: the
        # accommodation read the legacy shape, it never rewrote it.
        assert '"declared_directions"' not in record.design_json

    def test_a_new_declared_design_still_reaches_minted(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        """The non-legacy half of the same guard: a design that DOES declare
        its directions still mints, and its declaration is persisted verbatim."""
        design = _structured_design(strategy_id="freeze-declared-directions-01").model_copy(
            update={"declared_directions": (Direction.LONG,)}
        )
        campaign = _register_and_author(
            conn,
            tmp_path,
            design=design,
            design_id="design-freeze-declared-directions-01",
        )
        _write_fake_ex5(tmp_path, "design-freeze-declared-directions-01", design.strategy_id)

        result = freeze_and_mint(
            _verification_workspace(conn, tmp_path),
            _make_deps(diagnostic_fn=lambda ex5_path, inputs: _verifying_diagnostic_log()),
            design_id="design-freeze-declared-directions-01",
            campaign_id=campaign.campaign_id,
            candidate_id="cand-freeze-declared-directions-01",
            generation=1,
            complexity_score=1.0,
            now_utc="2020-02-02T00:00:00Z",
            usage_fn=_usage_fn,
        )

        assert result["status"] == "minted"
        record = StrategyDesignRepository(conn).get("design-freeze-declared-directions-01")
        assert json.loads(record.design_json)["declared_directions"] == ["long"]


class TestFreezeAndMintFailPathsMintNothing:
    def test_static_fail_rejects_and_mints_nothing(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        design = _design(strategy_id="freeze-static-fail-01")
        campaign = _register_and_author(
            conn,
            tmp_path,
            design=design,
            design_id="design-freeze-static-fail-01",
            source=_STATIC_BAD_SOURCE,
        )
        _write_fake_ex5(tmp_path, "design-freeze-static-fail-01", design.strategy_id)
        workspace = _verification_workspace(conn, tmp_path)
        deps = _make_deps()
        before_candidates = conn.execute("SELECT COUNT(*) FROM candidates").fetchone()[0]

        result = freeze_and_mint(
            workspace,
            deps,
            design_id="design-freeze-static-fail-01",
            campaign_id=campaign.campaign_id,
            candidate_id="cand-freeze-static-fail-01",
            generation=1,
            complexity_score=1.0,
            now_utc="2020-02-02T00:00:00Z",
            usage_fn=_usage_fn,
        )

        assert result["status"] == "rejected"
        assert result["stage"] == "static"
        record = StrategyDesignRepository(conn).get("design-freeze-static-fail-01")
        assert record.status == "DRAFTED"
        after_candidates = conn.execute("SELECT COUNT(*) FROM candidates").fetchone()[0]
        assert after_candidates == before_candidates

    def test_semantic_refuted_rejects_and_mints_nothing(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        design = _structured_design(strategy_id="freeze-semantic-refuted-01")
        campaign = _register_and_author(
            conn, tmp_path, design=design, design_id="design-freeze-semantic-refuted-01"
        )
        _write_fake_ex5(tmp_path, "design-freeze-semantic-refuted-01", design.strategy_id)
        workspace = _verification_workspace(conn, tmp_path)
        deps = _make_deps(diagnostic_fn=lambda ex5_path, inputs: _refuting_diagnostic_log())
        before_candidates = conn.execute("SELECT COUNT(*) FROM candidates").fetchone()[0]

        result = freeze_and_mint(
            workspace,
            deps,
            design_id="design-freeze-semantic-refuted-01",
            campaign_id=campaign.campaign_id,
            candidate_id="cand-freeze-semantic-refuted-01",
            generation=1,
            complexity_score=1.0,
            now_utc="2020-02-02T00:00:00Z",
            usage_fn=_usage_fn,
        )

        assert result["status"] == "rejected"
        assert result["stage"] == "semantic"
        assert result["outcome"] == "REFUTED"
        record = StrategyDesignRepository(conn).get("design-freeze-semantic-refuted-01")
        assert record.status == "DRAFTED"
        after_candidates = conn.execute("SELECT COUNT(*) FROM candidates").fetchone()[0]
        assert after_candidates == before_candidates

    def test_semantic_inconclusive_rejects_and_mints_nothing(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        design = _structured_design(strategy_id="freeze-semantic-inconclusive-01")
        campaign = _register_and_author(
            conn, tmp_path, design=design, design_id="design-freeze-semantic-inconclusive-01"
        )
        _write_fake_ex5(tmp_path, "design-freeze-semantic-inconclusive-01", design.strategy_id)
        workspace = _verification_workspace(conn, tmp_path)
        deps = _make_deps(diagnostic_fn=lambda ex5_path, inputs: _inconclusive_diagnostic_log())

        result = freeze_and_mint(
            workspace,
            deps,
            design_id="design-freeze-semantic-inconclusive-01",
            campaign_id=campaign.campaign_id,
            candidate_id="cand-freeze-semantic-inconclusive-01",
            generation=1,
            complexity_score=1.0,
            now_utc="2020-02-02T00:00:00Z",
            usage_fn=_usage_fn,
        )

        assert result["status"] == "rejected"
        assert result["stage"] == "semantic"
        assert result["outcome"] == "INCONCLUSIVE"
        record = StrategyDesignRepository(conn).get("design-freeze-semantic-inconclusive-01")
        assert record.status == "DRAFTED"

    def test_diagnostic_parse_error_propagates_and_mints_nothing(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        design = _design(strategy_id="freeze-parse-error-01")
        campaign = _register_and_author(
            conn, tmp_path, design=design, design_id="design-freeze-parse-error-01"
        )
        _write_fake_ex5(tmp_path, "design-freeze-parse-error-01", design.strategy_id)
        workspace = _verification_workspace(conn, tmp_path)
        deps = _make_deps(
            diagnostic_fn=lambda ex5_path, inputs: (
                f"RTB|{_KERNEL_VERSION}|SIGNAL_EVAL|not_a_valid_payload"
            )
        )

        with pytest.raises(DiagnosticParseError):
            freeze_and_mint(
                workspace,
                deps,
                design_id="design-freeze-parse-error-01",
                campaign_id=campaign.campaign_id,
                candidate_id="cand-freeze-parse-error-01",
                generation=1,
                complexity_score=1.0,
                now_utc="2020-02-02T00:00:00Z",
                usage_fn=_usage_fn,
            )

        record = StrategyDesignRepository(conn).get("design-freeze-parse-error-01")
        assert record.status == "DRAFTED"

    def test_missing_ex5_raises_compiled_artifact_missing_error(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        design = _design(strategy_id="freeze-noex5-01")
        campaign = _register_and_author(
            conn, tmp_path, design=design, design_id="design-freeze-noex5-01"
        )
        workspace = _verification_workspace(conn, tmp_path)
        deps = _make_deps()

        with pytest.raises(CompiledArtifactMissingError):
            freeze_and_mint(
                workspace,
                deps,
                design_id="design-freeze-noex5-01",
                campaign_id=campaign.campaign_id,
                candidate_id="cand-freeze-noex5-01",
                generation=1,
                complexity_score=1.0,
                now_utc="2020-02-02T00:00:00Z",
                usage_fn=_usage_fn,
            )

        record = StrategyDesignRepository(conn).get("design-freeze-noex5-01")
        assert record.status == "DRAFTED"

    def test_missing_source_raises_source_artifact_missing_error(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        design = _design(strategy_id="freeze-nosrc-01")
        campaign = _register_and_author(
            conn, tmp_path, design=design, design_id="design-freeze-nosrc-01", source=None
        )
        workspace = _verification_workspace(conn, tmp_path)
        deps = _make_deps()

        with pytest.raises(SourceArtifactMissingError):
            freeze_and_mint(
                workspace,
                deps,
                design_id="design-freeze-nosrc-01",
                campaign_id=campaign.campaign_id,
                candidate_id="cand-freeze-nosrc-01",
                generation=1,
                complexity_score=1.0,
                now_utc="2020-02-02T00:00:00Z",
                usage_fn=_usage_fn,
            )

        record = StrategyDesignRepository(conn).get("design-freeze-nosrc-01")
        assert record.status == "DRAFTED"

    def test_generated_design_raises_design_not_drafted_error(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        design = _design(strategy_id="freeze-already-generated-01")
        campaign = _register_and_author(
            conn, tmp_path, design=design, design_id="design-freeze-already-generated-01"
        )
        _write_fake_ex5(tmp_path, "design-freeze-already-generated-01", design.strategy_id)
        _finalize_generated(conn, campaign=campaign, design_id="design-freeze-already-generated-01")
        workspace = _verification_workspace(conn, tmp_path)
        deps = _make_deps()

        with pytest.raises(DesignNotDraftedError):
            freeze_and_mint(
                workspace,
                deps,
                design_id="design-freeze-already-generated-01",
                campaign_id=campaign.campaign_id,
                candidate_id="cand-freeze-already-generated-again-01",
                generation=1,
                complexity_score=1.0,
                now_utc="2020-02-02T00:00:00Z",
                usage_fn=_usage_fn,
            )

    def test_generation_failed_design_raises_design_not_drafted_error(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        design = _design(strategy_id="freeze-already-failed-01")
        campaign = _register_and_author(
            conn, tmp_path, design=design, design_id="design-freeze-already-failed-01"
        )
        StrategyDesignRepository(conn).finalize_failed(
            design_id="design-freeze-already-failed-01",
            failure_stage="compile",
            finalized_at_utc="2020-02-02T00:00:00Z",
        )
        workspace = _verification_workspace(conn, tmp_path)
        deps = _make_deps()

        with pytest.raises(DesignNotDraftedError):
            freeze_and_mint(
                workspace,
                deps,
                design_id="design-freeze-already-failed-01",
                campaign_id=campaign.campaign_id,
                candidate_id="cand-freeze-already-failed-01",
                generation=1,
                complexity_score=1.0,
                now_utc="2020-02-02T00:00:00Z",
                usage_fn=_usage_fn,
            )

    def test_absent_design_raises_design_not_drafted_error(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        campaign = _make_campaign(conn, campaign_id="camp-freeze-absent")
        workspace = _verification_workspace(conn, tmp_path)
        deps = _make_deps()

        with pytest.raises(DesignNotDraftedError):
            freeze_and_mint(
                workspace,
                deps,
                design_id="design-never-registered",
                campaign_id=campaign.campaign_id,
                candidate_id="cand-freeze-absent-01",
                generation=1,
                complexity_score=1.0,
                now_utc="2020-02-02T00:00:00Z",
                usage_fn=_usage_fn,
            )

    def test_campaign_not_active_raises_campaign_closed_error(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        # G2.3: the semantic gate now runs (and must PASS, via a
        # structured/verifying design+log) before `freeze_and_mint` ever
        # reaches the campaign-state check this test exercises -- a
        # prose-only design's `NOT_APPLICABLE` result would otherwise be
        # rejected at the semantic stage first, never reaching here.
        design = _structured_design(strategy_id="freeze-campaign-closed-01")
        campaign = _register_and_author(
            conn, tmp_path, design=design, design_id="design-freeze-campaign-closed-01"
        )
        _write_fake_ex5(tmp_path, "design-freeze-campaign-closed-01", design.strategy_id)
        conn.execute(
            "UPDATE campaigns SET state = 'CAMPAIGN_REJECTED' WHERE id = ?", (campaign.id,)
        )
        conn.commit()
        workspace = _verification_workspace(conn, tmp_path)
        deps = _make_deps(diagnostic_fn=lambda ex5_path, inputs: _verifying_diagnostic_log())

        with pytest.raises(CampaignClosedError):
            freeze_and_mint(
                workspace,
                deps,
                design_id="design-freeze-campaign-closed-01",
                campaign_id=campaign.campaign_id,
                candidate_id="cand-freeze-campaign-closed-01",
                generation=1,
                complexity_score=1.0,
                now_utc="2020-02-02T00:00:00Z",
                usage_fn=_usage_fn,
            )

        record = StrategyDesignRepository(conn).get("design-freeze-campaign-closed-01")
        assert record.status == "DRAFTED"

    def test_limit_exceeded_raises_campaign_limit_exceeded_error(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        # G2.3: same reasoning as `test_campaign_not_active_raises_
        # campaign_closed_error` above -- the semantic gate must PASS
        # (structured design + verifying log) to reach the usage/limit
        # check this test exercises.
        design = _structured_design(strategy_id="freeze-limit-exceeded-01")
        campaign = _register_and_author(
            conn, tmp_path, design=design, design_id="design-freeze-limit-exceeded-01"
        )
        _write_fake_ex5(tmp_path, "design-freeze-limit-exceeded-01", design.strategy_id)
        workspace = _verification_workspace(conn, tmp_path)
        deps = _make_deps(diagnostic_fn=lambda ex5_path, inputs: _verifying_diagnostic_log())

        def _over_limit_usage_fn(
            campaign: Campaign, design: StrategyDesign, inputs: CampaignUsageInputs
        ) -> CampaignUsage:
            del campaign, design
            return CampaignUsage(
                candidate_count=1,
                generation=inputs.generation,
                optimization_passes=0,
                elapsed_runtime_seconds=1.0,
                parameter_count=1,
                complexity_score=inputs.complexity_score,
            )

        # `generation` matches the usage the fake reports: an
        # over-limit mint is a legitimate rejection, and the usage must
        # describe the candidate it is rejecting. Passing a compliant
        # `generation=1` alongside an over-limit usage would instead be
        # a wiring bug, which `mint_generated_candidate` now refuses
        # BEFORE the limit check so a bogus usage can never reject a
        # campaign.
        with pytest.raises(CampaignLimitExceededError):
            freeze_and_mint(
                workspace,
                deps,
                design_id="design-freeze-limit-exceeded-01",
                campaign_id=campaign.campaign_id,
                candidate_id="cand-freeze-limit-exceeded-01",
                generation=99_999,
                complexity_score=1.0,
                now_utc="2020-02-02T00:00:00Z",
                usage_fn=_over_limit_usage_fn,
            )

        record = StrategyDesignRepository(conn).get("design-freeze-limit-exceeded-01")
        assert record.status == "DRAFTED"


class TestFreezeAuthoritativeRevalidation:
    """Proves `freeze_and_mint` never trusts a prior verify tool call --
    it re-derives both the static and semantic verdicts itself."""

    def test_static_revalidation_catches_a_source_mutated_after_verify_static(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        design = _design(strategy_id="freeze-static-revalidate-01")
        campaign = _register_and_author(
            conn, tmp_path, design=design, design_id="design-freeze-static-revalidate-01"
        )
        _write_fake_ex5(tmp_path, "design-freeze-static-revalidate-01", design.strategy_id)
        workspace = _verification_workspace(conn, tmp_path)
        deps = _make_deps()

        # `verify_static` reports green against the currently-authored
        # (good) source.
        assert (
            verify_static(workspace, design_id="design-freeze-static-revalidate-01")["passed"]
            is True
        )

        # Mutate the authored source to a failing one, exactly as
        # `write_project_file` would, WITHOUT calling `verify_static`
        # again.
        authoring_workspace = _authoring_workspace(conn, tmp_path)
        write_project_file(
            authoring_workspace,
            design_id="design-freeze-static-revalidate-01",
            relpath=f"{design.strategy_id}.mq5",
            content=_STATIC_BAD_SOURCE,
        )
        # Simulate a fresh `compile_project` of the mutated (bad) source
        # -- this test isolates "freeze never trusts a prior
        # verify_static PASS", not the separate WARNING 3 stale-artifact
        # guard (covered by its own dedicated test below).
        _write_fake_ex5(tmp_path, "design-freeze-static-revalidate-01", design.strategy_id)

        result = freeze_and_mint(
            workspace,
            deps,
            design_id="design-freeze-static-revalidate-01",
            campaign_id=campaign.campaign_id,
            candidate_id="cand-freeze-static-revalidate-01",
            generation=1,
            complexity_score=1.0,
            now_utc="2020-02-02T00:00:00Z",
            usage_fn=_usage_fn,
        )

        assert result["status"] == "rejected"
        assert result["stage"] == "static"
        record = StrategyDesignRepository(conn).get("design-freeze-static-revalidate-01")
        assert record.status == "DRAFTED"

    def test_semantic_revalidation_ignores_a_prior_verify_semantic_result(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        design = _structured_design(strategy_id="freeze-semantic-revalidate-01")
        campaign = _register_and_author(
            conn, tmp_path, design=design, design_id="design-freeze-semantic-revalidate-01"
        )
        _write_fake_ex5(tmp_path, "design-freeze-semantic-revalidate-01", design.strategy_id)
        workspace = _verification_workspace(conn, tmp_path)

        verify_deps = _make_deps(diagnostic_fn=lambda ex5_path, inputs: _verifying_diagnostic_log())
        verify_result = verify_semantic(
            workspace, verify_deps, design_id="design-freeze-semantic-revalidate-01"
        )
        assert verify_result["outcome"] == "VERIFIED"

        # `freeze_and_mint` is handed a DIFFERENT deps object whose
        # diagnostic log now REFUTES the design -- proving freeze
        # re-derives the verdict itself rather than trusting the
        # `verify_semantic` call above.
        freeze_deps = _make_deps(diagnostic_fn=lambda ex5_path, inputs: _refuting_diagnostic_log())

        result = freeze_and_mint(
            workspace,
            freeze_deps,
            design_id="design-freeze-semantic-revalidate-01",
            campaign_id=campaign.campaign_id,
            candidate_id="cand-freeze-semantic-revalidate-01",
            generation=1,
            complexity_score=1.0,
            now_utc="2020-02-02T00:00:00Z",
            usage_fn=_usage_fn,
        )

        assert result["status"] == "rejected"
        assert result["stage"] == "semantic"
        assert result["outcome"] == "REFUTED"
        record = StrategyDesignRepository(conn).get("design-freeze-semantic-revalidate-01")
        assert record.status == "DRAFTED"


class TestFreezeAndMintDeterminism:
    def test_identical_ex5_bytes_yield_identical_code_sha256(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        # G2.3: both designs must reach `status == "minted"`, which now
        # requires a structured design plus a verifying diagnostic log.
        campaign = _make_campaign(conn, campaign_id="camp-determinism")

        design_a = _structured_design(strategy_id="determinism-a")
        _register_and_author(
            conn, tmp_path, design=design_a, design_id="design-determinism-a", campaign=campaign
        )
        _write_fake_ex5(
            tmp_path, "design-determinism-a", design_a.strategy_id, content=b"fixed-bytes-123"
        )

        design_b = _structured_design(strategy_id="determinism-b")
        _register_and_author(
            conn, tmp_path, design=design_b, design_id="design-determinism-b", campaign=campaign
        )
        _write_fake_ex5(
            tmp_path, "design-determinism-b", design_b.strategy_id, content=b"fixed-bytes-123"
        )

        workspace = _verification_workspace(conn, tmp_path)
        deps = _make_deps(diagnostic_fn=lambda ex5_path, inputs: _verifying_diagnostic_log())

        result_a = freeze_and_mint(
            workspace,
            deps,
            design_id="design-determinism-a",
            campaign_id=campaign.campaign_id,
            candidate_id="cand-determinism-a",
            generation=1,
            complexity_score=1.0,
            now_utc="2020-02-02T00:00:00Z",
            usage_fn=_usage_fn,
        )
        result_b = freeze_and_mint(
            workspace,
            deps,
            design_id="design-determinism-b",
            campaign_id=campaign.campaign_id,
            candidate_id="cand-determinism-b",
            generation=1,
            complexity_score=1.0,
            now_utc="2020-02-02T00:00:00Z",
            usage_fn=_usage_fn,
        )

        assert result_a["status"] == result_b["status"] == "minted"
        assert result_a["code_sha256"] == result_b["code_sha256"]


class TestHashEx5BoundAndToctouGuard:
    """Task 14.6: `_hash_ex5`'s stat-before-open size bound and its
    cumulative-byte TOCTOU guard, mirroring `test_approval_manifest.py`'s
    own proof for `hash_ea_source`."""

    def test_oversize_file_fails_closed_before_read(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        path = tmp_path / "huge.ex5"
        path.write_bytes(b"x")

        monkeypatch.setattr(verification_module, "_MAX_EX5_SIZE_BYTES", 0)

        with pytest.raises(ValueError, match="exceeding"):
            verification_module._hash_ex5(path)

    def test_file_growing_past_bound_during_read_fails_closed(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        import io
        from pathlib import Path as PathlibPath

        path = tmp_path / "growing.ex5"
        path.write_bytes(b"z" * 10)  # stat() observes only 10 bytes -- within bound

        monkeypatch.setattr(verification_module, "_MAX_EX5_SIZE_BYTES", 20)

        real_open = PathlibPath.open

        def fake_open(self: PathlibPath, *args: object, **kwargs: object) -> object:
            if self == path:
                return io.BytesIO(b"z" * 100)
            return real_open(self, *args, **kwargs)

        monkeypatch.setattr(PathlibPath, "open", fake_open)

        with pytest.raises(ValueError, match="grew past"):
            verification_module._hash_ex5(path)

    def test_empty_file_fails_closed(self, tmp_path: Path) -> None:
        path = tmp_path / "empty.ex5"
        path.write_bytes(b"")

        with pytest.raises(ValueError, match="empty"):
            verification_module._hash_ex5(path)

    def test_file_truncated_to_zero_between_stat_and_read_fails_closed(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """D1 (cross-agent Judgment Day round 1, tasks.md 3.2):
        `_hash_ex5` used to validate only what `stat()` reported BEFORE
        the read loop ran -- a file truncated to zero bytes between that
        `stat()` call and the actual read produced `hashlib.sha256().
        hexdigest()` (the well-defined empty-input digest) with no
        signal the hashed bytes disagreed with what `stat()` promised.
        Simulated by monkeypatching `Path.open` so the returned handle's
        `read()` yields nothing at all, despite `stat()` observing a
        non-zero size."""
        import io
        from pathlib import Path as PathlibPath

        path = tmp_path / "truncated.ex5"
        path.write_bytes(b"z" * 10)  # stat() observes 10 bytes

        real_open = PathlibPath.open

        def fake_open(self: PathlibPath, *args: object, **kwargs: object) -> object:
            if self == path:
                return io.BytesIO(b"")
            return real_open(self, *args, **kwargs)

        monkeypatch.setattr(PathlibPath, "open", fake_open)

        with pytest.raises(ValueError, match="produced zero bytes"):
            verification_module._hash_ex5(path)

    def test_file_shrinking_between_stat_and_read_fails_closed(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """D1: the non-zero, non-matching case -- a file that shrinks
        (but not all the way to zero) between `stat()` and the read must
        also be refused, not silently hashed as if the shorter length
        were what `stat()` reported."""
        import io
        from pathlib import Path as PathlibPath

        path = tmp_path / "shrunk.ex5"
        path.write_bytes(b"z" * 10)  # stat() observes 10 bytes

        real_open = PathlibPath.open

        def fake_open(self: PathlibPath, *args: object, **kwargs: object) -> object:
            if self == path:
                return io.BytesIO(b"z" * 5)  # only 5 bytes actually read
            return real_open(self, *args, **kwargs)

        monkeypatch.setattr(PathlibPath, "open", fake_open)

        with pytest.raises(ValueError, match=r"but stat\(\) reported"):
            verification_module._hash_ex5(path)


class TestFreezeAndMintUnknownCampaign:
    """WARNING 2 (fix round): an unknown `campaign_id` must map to a
    typed `CampaignNotFoundError`, never the bare `KeyError`
    `CampaignRepository.get()` itself raises (which the MCP adapter would
    otherwise mislabel a "missing argument" even though `campaign_id` WAS
    supplied)."""

    def test_unknown_campaign_id_raises_campaign_not_found_error(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        # G2.3: the semantic gate must PASS to reach the campaign-lookup
        # this test exercises -- structured design + verifying log.
        design = _structured_design(strategy_id="freeze-unknown-campaign-01")
        _register_and_author(
            conn, tmp_path, design=design, design_id="design-freeze-unknown-campaign-01"
        )
        _write_fake_ex5(tmp_path, "design-freeze-unknown-campaign-01", design.strategy_id)
        workspace = _verification_workspace(conn, tmp_path)
        deps = _make_deps(diagnostic_fn=lambda ex5_path, inputs: _verifying_diagnostic_log())
        before_candidates = conn.execute("SELECT COUNT(*) FROM candidates").fetchone()[0]

        with pytest.raises(CampaignNotFoundError):
            freeze_and_mint(
                workspace,
                deps,
                design_id="design-freeze-unknown-campaign-01",
                campaign_id="camp-never-registered",
                candidate_id="cand-freeze-unknown-campaign-01",
                generation=1,
                complexity_score=1.0,
                now_utc="2020-02-02T00:00:00Z",
                usage_fn=_usage_fn,
            )

        record = StrategyDesignRepository(conn).get("design-freeze-unknown-campaign-01")
        assert record.status == "DRAFTED"
        after_candidates = conn.execute("SELECT COUNT(*) FROM candidates").fetchone()[0]
        assert after_candidates == before_candidates


class TestFreezeAndMintStaleCompiledArtifact:
    """WARNING 3 (fix round): `freeze_and_mint` must refuse to mint a
    `.ex5` whose compiled-source sha256 sidecar (written by
    `verify_compile()` on success) is missing or no longer matches the
    CURRENT `.mq5` source."""

    def test_compile_then_freeze_succeeds(self, conn: sqlite3.Connection, tmp_path: Path) -> None:
        # G2.3: `status == "minted"` now requires a structured design
        # plus a verifying diagnostic log.
        design = _structured_design(strategy_id="freeze-stale-happy-01")
        campaign = _register_and_author(
            conn, tmp_path, design=design, design_id="design-freeze-stale-happy-01"
        )
        workspace = _verification_workspace(conn, tmp_path)
        deps = _make_deps(diagnostic_fn=lambda ex5_path, inputs: _verifying_diagnostic_log())

        compile_result = verify_compile(workspace, deps, design_id="design-freeze-stale-happy-01")
        assert compile_result["ok"] is True

        result = freeze_and_mint(
            workspace,
            deps,
            design_id="design-freeze-stale-happy-01",
            campaign_id=campaign.campaign_id,
            candidate_id="cand-freeze-stale-happy-01",
            generation=1,
            complexity_score=1.0,
            now_utc="2020-02-02T00:00:00Z",
            usage_fn=_usage_fn,
        )

        assert result["status"] == "minted"

    def test_compile_then_edit_source_then_freeze_rejects_stale_artifact(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        design = _design(strategy_id="freeze-stale-edited-01")
        campaign = _register_and_author(
            conn, tmp_path, design=design, design_id="design-freeze-stale-edited-01"
        )
        workspace = _verification_workspace(conn, tmp_path)
        deps = _make_deps()

        compile_result = verify_compile(workspace, deps, design_id="design-freeze-stale-edited-01")
        assert compile_result["ok"] is True

        # Edit the authored source AFTER compiling, WITHOUT recompiling --
        # still static-passing (a harmless trailing comment), but the
        # `.ex5` sidecar written above no longer matches this new source.
        authoring_workspace = _authoring_workspace(conn, tmp_path)
        write_project_file(
            authoring_workspace,
            design_id="design-freeze-stale-edited-01",
            relpath=f"{design.strategy_id}.mq5",
            content=_GOOD_SOURCE + "\n// a harmless trailing comment\n",
        )
        before_candidates = conn.execute("SELECT COUNT(*) FROM candidates").fetchone()[0]

        with pytest.raises(StaleCompiledArtifactError):
            freeze_and_mint(
                workspace,
                deps,
                design_id="design-freeze-stale-edited-01",
                campaign_id=campaign.campaign_id,
                candidate_id="cand-freeze-stale-edited-01",
                generation=1,
                complexity_score=1.0,
                now_utc="2020-02-02T00:00:00Z",
                usage_fn=_usage_fn,
            )

        record = StrategyDesignRepository(conn).get("design-freeze-stale-edited-01")
        assert record.status == "DRAFTED"
        after_candidates = conn.execute("SELECT COUNT(*) FROM candidates").fetchone()[0]
        assert after_candidates == before_candidates

    def test_missing_sidecar_rejects_stale_artifact(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        design = _design(strategy_id="freeze-stale-nosidecar-01")
        campaign = _register_and_author(
            conn, tmp_path, design=design, design_id="design-freeze-stale-nosidecar-01"
        )
        # A `.ex5` present with NO sidecar at all (e.g. written by a
        # process outside `verify_compile()`, or from before this guard
        # existed) -- write the ex5 directly, bypassing `_write_fake_ex5`'s
        # own sidecar-writing step.
        ex5_path = _ex5_path_for(tmp_path, "design-freeze-stale-nosidecar-01", design.strategy_id)
        ex5_path.parent.mkdir(parents=True, exist_ok=True)
        ex5_path.write_bytes(b"fake-ex5-bytes-no-sidecar")
        workspace = _verification_workspace(conn, tmp_path)
        deps = _make_deps()
        before_candidates = conn.execute("SELECT COUNT(*) FROM candidates").fetchone()[0]

        with pytest.raises(StaleCompiledArtifactError):
            freeze_and_mint(
                workspace,
                deps,
                design_id="design-freeze-stale-nosidecar-01",
                campaign_id=campaign.campaign_id,
                candidate_id="cand-freeze-stale-nosidecar-01",
                generation=1,
                complexity_score=1.0,
                now_utc="2020-02-02T00:00:00Z",
                usage_fn=_usage_fn,
            )

        record = StrategyDesignRepository(conn).get("design-freeze-stale-nosidecar-01")
        assert record.status == "DRAFTED"
        after_candidates = conn.execute("SELECT COUNT(*) FROM candidates").fetchone()[0]
        assert after_candidates == before_candidates


class TestTrustedCompileReceipt:
    def test_compile_writes_receipt_outside_experts_and_freeze_rejects_forged_sidecar(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        design = _design(strategy_id="receipt-bind-01")
        design_id = "design-receipt-bind-01"
        campaign = _register_and_author(conn, tmp_path, design=design, design_id=design_id)
        workspace = _verification_workspace(conn, tmp_path)
        assert verify_compile(workspace, _make_deps(), design_id=design_id)["ok"] is True
        ex5_path = _ex5_path_for(tmp_path, design_id, design.strategy_id)
        receipt = tmp_path / "generation" / design_id / ".rtb-verification" / "compile-receipt.json"
        assert receipt.is_file() and not receipt.is_relative_to(ex5_path.parent)
        ex5_path.write_bytes(b"forged binary")
        ex5_path.with_name(ex5_path.name + ".srcsha256").write_text(
            hash_ea_source(ex5_path.with_suffix(".mq5")), encoding="utf-8"
        )
        with pytest.raises(StaleCompiledArtifactError):
            freeze_and_mint(
                workspace,
                _make_deps(),
                design_id=design_id,
                campaign_id=campaign.campaign_id,
                candidate_id="cand-receipt-bind-01",
                generation=1,
                complexity_score=1.0,
                now_utc="2020-02-02T00:00:00Z",
                usage_fn=_usage_fn,
            )
        assert CandidateRepository(conn).list_candidates_for_campaign(campaign.id) == ()

    def test_receipt_directory_replacement_after_lstat_refuses_publication(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        root = tmp_path / "design-receipt-race-01"
        root.mkdir()
        receipt_directory = root / ".rtb-verification"
        original_lstat = verification_module.os.lstat
        replaced = False

        def replace_after_lstat(path: str | Path, *args: object, **kwargs: object):
            nonlocal replaced
            result = original_lstat(path, *args, **kwargs)
            if Path(path) == receipt_directory and not replaced:
                replaced = True
                os.rmdir(str(receipt_directory))
                with open(receipt_directory, "x", encoding="utf-8") as replacement:
                    replacement.write("replaced")
            return result

        monkeypatch.setattr(verification_module.os, "lstat", replace_after_lstat)
        with pytest.raises(OSError, match="receipt directory"):
            verification_module._write_compile_receipt(
                root,
                "design-receipt-race-01",
                "receipt-race-01",
                "a" * 64,
                "b" * 64,
            )
        assert not (receipt_directory / "compile-receipt.json").exists()

    def test_receipt_directory_junction_is_refused(self, tmp_path: Path) -> None:
        """JD2-5 (MINOR, design-round4.md § JD2-5): `_receipt_directory_
        identity()` now routes through the shared `_is_symlink_or_
        junction()` helper, exactly like R2-D's five other leaf checks in
        this module -- a Windows junction sitting AT the receipt
        directory itself must be refused the same way a symlink already
        was, not silently accepted because `stat.S_ISLNK` alone is blind
        to it. Deliberately NOT skipped on Windows (the project's actual
        deployment platform); only skipped where junction creation
        genuinely fails."""
        if os.name != "nt":
            pytest.skip("directory junctions are a Windows-only construct")

        root = tmp_path / "design-receipt-junction-01"
        root.mkdir()
        receipt_directory = root / ".rtb-verification"
        outside_dir = tmp_path / "outside_receipt_junction_target"
        outside_dir.mkdir()

        completed = subprocess.run(
            ["cmd", "/c", "mklink", "/J", str(receipt_directory), str(outside_dir)],
            capture_output=True,
            text=True,
            check=False,
        )
        if completed.returncode != 0:
            pytest.skip(f"junction creation unavailable: {completed.stderr or completed.stdout}")

        with pytest.raises(OSError, match="receipt directory"):
            verification_module._write_compile_receipt(
                root,
                "design-receipt-junction-01",
                "receipt-junction-01",
                "a" * 64,
                "b" * 64,
            )
        assert not (outside_dir / "compile-receipt.json").exists()


class TestReceiptSchemaRegression:
    @pytest.mark.parametrize(
        "payload",
        ["not-json", "{}", '{"schema_version":2}', '{"schema_version":1,"extra":true}'],
    )
    def test_malformed_or_noncanonical_receipt_is_stale(self, tmp_path: Path, payload: str) -> None:
        root = tmp_path / "design-receipt-schema-01"
        receipt = root / ".rtb-verification" / "compile-receipt.json"
        receipt.parent.mkdir(parents=True)
        receipt.write_text(payload, encoding="utf-8")
        with pytest.raises(StaleCompiledArtifactError):
            verification_module._read_compile_receipt(
                root, "design-receipt-schema-01", "receipt-schema-01"
            )


class TestVerificationLexicalSymlinkRegression:
    def test_resolver_refuses_in_tree_design_root_symlink(self, tmp_path: Path) -> None:
        workspace = tmp_path / "workspace"
        target = workspace / "real-verify-link-01"
        target.mkdir(parents=True)
        link = workspace / "verify-link-01"
        try:
            link.symlink_to(target, target_is_directory=True)
        except OSError as exc:
            pytest.skip(f"symlink unavailable: {exc}")
        with pytest.raises(WorkspacePathError):
            verification_module._resolve_design_root(workspace, "verify-link-01")


class TestArtifactsAreRehashedAtEveryBoundary:
    """Round-3 findings: the digests that end up bound to a candidate
    must describe the bytes that were actually compiled and actually
    verified, not bytes that merely used to be there. Both windows below
    span an external, long-running process (the compiler, the diagnostic
    backtest), which is exactly when a file has time to move."""

    def test_source_edited_during_compile_is_refused(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        """`verify_compile` hashed the source only AFTER the compiler
        returned, so a source edited mid-compile produced a receipt
        pairing the NEW digest with a binary built from the OLD text --
        and `freeze_and_mint`, which only checks receipt-matches-current,
        accepted that pairing as sound."""
        design = _design(strategy_id="compile-race-01")
        _register_and_author(
            conn, tmp_path, design=design, design_id="design-compile-race-01"
        )
        workspace = _verification_workspace(conn, tmp_path)
        mq5_path = (
            tmp_path / "generation" / "design-compile-race-01" / "Experts"
            / f"{design.strategy_id}.mq5"
        )

        def _compile_that_edits_the_source(path: Path) -> Path:
            ex5_path = path.with_suffix(".ex5")
            ex5_path.write_bytes(b"fake-compiled-ex5-bytes")
            # The compiler "takes a while", and the source moves under it.
            path.write_text(
                path.read_text(encoding="utf-8") + "\n// edited mid-compile\n",
                encoding="utf-8",
            )
            return ex5_path

        with pytest.raises(StaleCompiledArtifactError, match="while it was being compiled"):
            verify_compile(
                workspace,
                _make_deps(compile_fn=_compile_that_edits_the_source),
                design_id="design-compile-race-01",
            )

        assert not _receipt_exists(mq5_path)

    def test_binary_replaced_during_the_diagnostic_backtest_is_refused(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        """`freeze_and_mint` hashed the artifacts once, then ran a full
        diagnostic backtest, then minted the digest captured BEFORE that
        backtest -- so the value bound to the candidate forever could
        describe bytes that no longer existed.

        G2.3: uses a STRUCTURED design + a genuinely VERIFYING log so the
        semantic gate passes and this race is reached at all -- a
        prose-only design's `NOT_APPLICABLE` result would otherwise be
        rejected at the semantic stage, before ever reaching the final
        rehash check this test is actually about."""
        design = _structured_design(strategy_id="mint-race-01")
        campaign = _register_and_author(
            conn, tmp_path, design=design, design_id="design-mint-race-01"
        )
        workspace = _verification_workspace(conn, tmp_path)
        ex5_path = (
            tmp_path / "generation" / "design-mint-race-01" / "Experts"
            / f"{design.strategy_id}.ex5"
        )

        assert verify_compile(workspace, _make_deps(), design_id="design-mint-race-01")["ok"]

        def _backtest_that_swaps_the_binary(
            path: Path, inputs: dict[str, int | float | bool]
        ) -> str:
            path.write_bytes(b"different-bytes-entirely")
            return _verifying_diagnostic_log()

        before_candidates = conn.execute("SELECT COUNT(*) FROM candidates").fetchone()[0]

        with pytest.raises(StaleCompiledArtifactError):
            freeze_and_mint(
                workspace,
                _make_deps(diagnostic_fn=_backtest_that_swaps_the_binary),
                design_id="design-mint-race-01",
                campaign_id=campaign.campaign_id,
                candidate_id="cand-mint-race-01",
                generation=1,
                complexity_score=1.0,
                now_utc="2020-02-02T00:00:00Z",
                usage_fn=_usage_fn,
            )

        assert conn.execute("SELECT COUNT(*) FROM candidates").fetchone()[0] == before_candidates
        assert ex5_path.read_bytes() == b"different-bytes-entirely"


def _receipt_exists(mq5_path: Path) -> bool:
    return (mq5_path.parent.parent / ".rtb-verification" / "compile-receipt.json").is_file()


class TestFreezeAndMintRejectsNotApplicable:
    """Audit finding G2.3: `freeze_and_mint` used to reject only
    `REFUTED`/`INCONCLUSIVE`, so a design whose acceptance examples were
    ALL prose-only (`SemanticOutcome.NOT_APPLICABLE` -- zero structured
    examples, hence zero behavioral evidence ever observed) minted
    freely. The lattice in `rtb.flow.semantics` and `verify_semantic`'s
    own advisory reporting are BOTH unchanged -- only this mint gate now
    additionally refuses."""

    def test_prose_only_design_with_zero_records_is_rejected_at_the_mint_gate(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        design = _design(strategy_id="freeze-not-applicable-01")
        campaign = _register_and_author(
            conn, tmp_path, design=design, design_id="design-freeze-not-applicable-01"
        )
        _write_fake_ex5(tmp_path, "design-freeze-not-applicable-01", design.strategy_id)
        workspace = _verification_workspace(conn, tmp_path)
        deps = _make_deps()
        before_candidates = conn.execute("SELECT COUNT(*) FROM candidates").fetchone()[0]

        result = freeze_and_mint(
            workspace,
            deps,
            design_id="design-freeze-not-applicable-01",
            campaign_id=campaign.campaign_id,
            candidate_id="cand-freeze-not-applicable-01",
            generation=1,
            complexity_score=1.0,
            now_utc="2020-02-02T00:00:00Z",
            usage_fn=_usage_fn,
        )

        assert result["status"] == "rejected"
        assert result["stage"] == "semantic"
        assert result["outcome"] == "NOT_APPLICABLE"
        assert "message" in result
        assert "machine-checkable acceptance example" in result["message"]
        record = StrategyDesignRepository(conn).get("design-freeze-not-applicable-01")
        assert record.status == "DRAFTED"
        after_candidates = conn.execute("SELECT COUNT(*) FROM candidates").fetchone()[0]
        assert after_candidates == before_candidates

    def test_verify_semantic_still_reports_not_applicable_honestly(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        """Control: `verify_semantic`, called on its own as the ADVISORY
        tool, keeps reporting `NOT_APPLICABLE` unchanged -- the lattice
        in `rtb.flow.semantics` was NOT touched by this fix; only the
        mint gate above was."""
        design = _design(strategy_id="verify-semantic-not-applicable-01")
        _register_and_author(
            conn, tmp_path, design=design, design_id="design-verify-semantic-not-applicable-01"
        )
        _write_fake_ex5(
            tmp_path, "design-verify-semantic-not-applicable-01", design.strategy_id
        )
        workspace = _verification_workspace(conn, tmp_path)
        deps = _make_deps()

        result = verify_semantic(
            workspace, deps, design_id="design-verify-semantic-not-applicable-01"
        )

        assert result["outcome"] == "NOT_APPLICABLE"

    def test_structured_design_that_verifies_still_mints(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        """Control: a structured design with at least one VERIFIED
        example still mints -- this fix rejects `NOT_APPLICABLE`
        specifically, never a genuine `VERIFIED` outcome."""
        design = _structured_design(strategy_id="freeze-not-applicable-control-01")
        campaign = _register_and_author(
            conn,
            tmp_path,
            design=design,
            design_id="design-freeze-not-applicable-control-01",
        )
        _write_fake_ex5(
            tmp_path, "design-freeze-not-applicable-control-01", design.strategy_id
        )
        workspace = _verification_workspace(conn, tmp_path)
        deps = _make_deps(diagnostic_fn=lambda ex5_path, inputs: _verifying_diagnostic_log())

        result = freeze_and_mint(
            workspace,
            deps,
            design_id="design-freeze-not-applicable-control-01",
            campaign_id=campaign.campaign_id,
            candidate_id="cand-freeze-not-applicable-control-01",
            generation=1,
            complexity_score=1.0,
            now_utc="2020-02-02T00:00:00Z",
            usage_fn=_usage_fn,
        )

        assert result["status"] == "minted"


def _structured_design_two_examples(
    *, strategy_id: str = "verify-two-example-design-01"
) -> StrategyDesign:
    """A design carrying TWO structured `acceptance_example`s over
    DISJOINT condition keys (`fast_ma`/`slow_ma`), so a diagnostic log can
    independently control how many bars match each one -- used by
    `TestFreezeAndMintRequiresNonSingletonEvidence` below (change
    `rtb-flow-earned-ceiling-and-evidence-floor`, design.md § "Decision 2
    (F2)") to construct "one singleton-verified example alongside one
    2-bar-verified example"."""
    return StrategyDesign(
        schema_version=1,
        strategy_id=strategy_id,
        market=MarketSpec(symbol="EURUSD", timeframe="M15"),
        # T4b: registration now refuses an undeclared design, so this fixture
        # declares the direction it already states. LONG is named from BOTH of
        # this fixture's OWN structured examples -- each reads `expect="opens
        # long"` with `expected_long_signal=True` -- never a universal default.
        declared_directions=(Direction.LONG,),
        behavior="Two-signal fixture used only by evidence-floor tests.",
        signals=SignalSpec(
            entry_description="Fast MA or slow MA crosses the prior bar's value.",
            exit_description="Kernel-managed; no explicit exit signal in this fixture.",
        ),
        risk=PositionSizing(mode=PositionSizingMode.FIXED_LOT, fixed_lot=0.10),
        execution=ExecutionSettings(evaluate_on=EvaluationTiming.CLOSED_BAR, max_positions=1),
        required_capabilities=(),
        parameters=(_parameter(),),
        assumptions=(),
        acceptance_examples=(
            AcceptanceExample(
                example_id="ex-fast",
                given="fast MA crosses above the prior bar's value",
                expect="opens long",
                conditions={"fast_ma": 1.2345},
                expected_long_signal=True,
            ),
            AcceptanceExample(
                example_id="ex-slow",
                given="slow MA crosses above the prior bar's value",
                expect="opens long",
                conditions={"slow_ma": 9.9999},
                expected_long_signal=True,
            ),
        ),
    )


def _one_singleton_one_repeated_diagnostic_log() -> str:
    """Three SIGNAL_EVAL records for `_structured_design_two_examples()`:
    ONE matches `ex-fast` (`fast_ma=1.2345`, `signal=long`) and no other
    record shares that key, so `ex-fast` rests on exactly ONE matching
    bar; TWO match `ex-slow` (`slow_ma=9.9999`, `signal=long`), so
    `ex-slow` rests on TWO matching bars. Change `rtb-flow-earned-
    ceiling-and-evidence-floor`, design.md § "Decision 2 (F2)"."""
    return "\n".join(
        (
            f"RTB|{_KERNEL_VERSION}|SIGNAL_EVAL|bar_time=2024.01.02 09:00:00;shift=1;"
            "signal=long;own_count=0;max_positions=1;lot=0.10;fast_ma=1.2345;end=1",
            f"RTB|{_KERNEL_VERSION}|SIGNAL_EVAL|bar_time=2024.01.02 09:15:00;shift=1;"
            "signal=long;own_count=0;max_positions=1;lot=0.10;slow_ma=9.9999;end=1",
            f"RTB|{_KERNEL_VERSION}|SIGNAL_EVAL|bar_time=2024.01.02 09:30:00;shift=1;"
            "signal=long;own_count=0;max_positions=1;lot=0.10;slow_ma=9.9999;end=1",
        )
    )


class TestFreezeAndMintRequiresNonSingletonEvidence:
    """Change `rtb-flow-earned-ceiling-and-evidence-floor` (design.md §
    "Decision 2 (F2)"): `freeze_and_mint` additionally refuses to mint a
    `VERIFIED` design whose only positive evidence is a SINGLE matching
    bar. Tasks.md 5.5, 5.6. Mint-gate ONLY -- `verify_semantic` keeps
    reporting the honest advisory outcome unchanged (see
    `TestFreezeAndMintRejectsNotApplicable`'s own sibling control for the
    identical G2.3 precedent this rule mirrors)."""

    def test_singleton_verified_evidence_is_rejected_at_the_mint_gate(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        design = _structured_design(strategy_id="freeze-singleton-01")
        campaign = _register_and_author(
            conn, tmp_path, design=design, design_id="design-freeze-singleton-01"
        )
        _write_fake_ex5(tmp_path, "design-freeze-singleton-01", design.strategy_id)
        workspace = _verification_workspace(conn, tmp_path)
        deps = _make_deps(
            diagnostic_fn=lambda ex5_path, inputs: _singleton_verifying_diagnostic_log()
        )
        before_candidates = conn.execute("SELECT COUNT(*) FROM candidates").fetchone()[0]

        result = freeze_and_mint(
            workspace,
            deps,
            design_id="design-freeze-singleton-01",
            campaign_id=campaign.campaign_id,
            candidate_id="cand-freeze-singleton-01",
            generation=1,
            complexity_score=1.0,
            now_utc="2020-02-02T00:00:00Z",
            usage_fn=_usage_fn,
        )

        assert result["status"] == "rejected"
        assert result["stage"] == "semantic"
        assert result["outcome"] == "VERIFIED"
        assert "message" in result
        # Message wording updated (fix round 1, Judgment Day FIX 1): the
        # floor counts DISTINCT bars, not raw matched records -- the
        # message now says so explicitly.
        assert "2 or more distinct matching bars" in result["message"]
        assert result["verified_example_match_counts"] == {"ex-structured": 1}
        assert result["example_match_counts"] == {"ex-structured": 1}
        record = StrategyDesignRepository(conn).get("design-freeze-singleton-01")
        assert record.status == "DRAFTED"
        after_candidates = conn.execute("SELECT COUNT(*) FROM candidates").fetchone()[0]
        assert after_candidates == before_candidates

    def test_two_matching_bars_clears_the_floor_and_mints(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        """Control: the SAME design, with a diagnostic log resting on
        TWO matching bars instead of one, mints successfully -- `2` is
        the floor, not an unreachable one."""
        design = _structured_design(strategy_id="freeze-two-bars-01")
        campaign = _register_and_author(
            conn, tmp_path, design=design, design_id="design-freeze-two-bars-01"
        )
        _write_fake_ex5(tmp_path, "design-freeze-two-bars-01", design.strategy_id)
        workspace = _verification_workspace(conn, tmp_path)
        deps = _make_deps(diagnostic_fn=lambda ex5_path, inputs: _verifying_diagnostic_log())

        result = freeze_and_mint(
            workspace,
            deps,
            design_id="design-freeze-two-bars-01",
            campaign_id=campaign.campaign_id,
            candidate_id="cand-freeze-two-bars-01",
            generation=1,
            complexity_score=1.0,
            now_utc="2020-02-02T00:00:00Z",
            usage_fn=_usage_fn,
        )

        assert result["status"] == "minted"
        assert result["example_match_counts"] == {"ex-structured": 2}

    def test_one_singleton_example_alongside_one_repeated_example_still_mints(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        """Spec scenario "One repeated example carries a singleton
        example": a design with one `VERIFIED` example resting on a
        single matching bar AND another `VERIFIED` example resting on
        two clears the floor -- the rule is "at least one", not "every
        example"."""
        design = _structured_design_two_examples(strategy_id="freeze-mixed-evidence-01")
        campaign = _register_and_author(
            conn, tmp_path, design=design, design_id="design-freeze-mixed-evidence-01"
        )
        _write_fake_ex5(tmp_path, "design-freeze-mixed-evidence-01", design.strategy_id)
        workspace = _verification_workspace(conn, tmp_path)
        deps = _make_deps(
            diagnostic_fn=lambda ex5_path, inputs: _one_singleton_one_repeated_diagnostic_log()
        )

        result = freeze_and_mint(
            workspace,
            deps,
            design_id="design-freeze-mixed-evidence-01",
            campaign_id=campaign.campaign_id,
            candidate_id="cand-freeze-mixed-evidence-01",
            generation=1,
            complexity_score=1.0,
            now_utc="2020-02-02T00:00:00Z",
            usage_fn=_usage_fn,
        )

        assert result["status"] == "minted"
        assert result["example_match_counts"] == {"ex-fast": 1, "ex-slow": 2}

    def test_the_floor_never_fires_before_the_outcome_rejection(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        """Spec scenario "The floor never pre-empts an outcome
        rejection": a `REFUTED` design resting on a SINGLE (contradicting)
        bar reports the OUTCOME rejection, never the evidence floor --
        `_reaches_the_evidence_floor()` is only reached AFTER that
        rejection returns."""
        design = _structured_design(strategy_id="freeze-refuted-singleton-01")
        campaign = _register_and_author(
            conn, tmp_path, design=design, design_id="design-freeze-refuted-singleton-01"
        )
        _write_fake_ex5(tmp_path, "design-freeze-refuted-singleton-01", design.strategy_id)
        workspace = _verification_workspace(conn, tmp_path)
        deps = _make_deps(diagnostic_fn=lambda ex5_path, inputs: _refuting_diagnostic_log())

        result = freeze_and_mint(
            workspace,
            deps,
            design_id="design-freeze-refuted-singleton-01",
            campaign_id=campaign.campaign_id,
            candidate_id="cand-freeze-refuted-singleton-01",
            generation=1,
            complexity_score=1.0,
            now_utc="2020-02-02T00:00:00Z",
            usage_fn=_usage_fn,
        )

        assert result["status"] == "rejected"
        assert result["stage"] == "semantic"
        assert result["outcome"] == "REFUTED"
        # The outcome-rejection branch never adds `verified_example_
        # match_counts` -- only the evidence-floor branch does. Its
        # absence here pins that this design was rejected for BEING
        # REFUTED, never for thin evidence.
        assert "verified_example_match_counts" not in result
        assert result["example_match_counts"] == {"ex-structured": 1}


def _structured_design_tick(*, strategy_id: str = "verify-tick-design-01") -> StrategyDesign:
    """A design with `execution.evaluate_on == EvaluationTiming.TICK`
    (fix round 1, Judgment Day FIX 1): `_check_anti_lookahead` is an
    explicit no-op for `TICK`, so an honest tick design can legitimately
    emit MULTIPLE `SIGNAL_EVAL` records for the SAME bar -- used to prove
    the evidence floor counts DISTINCT `bar_time`s, never raw matched-
    record counts."""
    return StrategyDesign(
        schema_version=1,
        strategy_id=strategy_id,
        market=MarketSpec(symbol="EURUSD", timeframe="M15"),
        # T4b: registration now refuses an undeclared design, so this fixture
        # declares the direction it already states. LONG is named from this
        # fixture's OWN structured example -- `expect="opens long"` with
        # `expected_long_signal=True`, driven by logs that all report
        # `signal=long` -- never a universal default for every design.
        declared_directions=(Direction.LONG,),
        behavior="Tick-mode fixture used only by the distinct-bar evidence-floor tests.",
        signals=SignalSpec(
            entry_description="Fast MA crosses above the prior bar's value.",
            exit_description="Kernel-managed; no explicit exit signal in this fixture.",
        ),
        risk=PositionSizing(mode=PositionSizingMode.FIXED_LOT, fixed_lot=0.10),
        execution=ExecutionSettings(evaluate_on=EvaluationTiming.TICK, max_positions=1),
        required_capabilities=(),
        parameters=(_parameter(),),
        assumptions=(),
        acceptance_examples=(
            AcceptanceExample(
                example_id="ex-structured",
                given="fast MA crosses above the prior bar's value",
                expect="opens long",
                conditions={"fast_ma": 1.2345},
                expected_long_signal=True,
            ),
        ),
    )


def _two_tick_records_same_bar_diagnostic_log() -> str:
    """TWO `SIGNAL_EVAL` records, both matching `_structured_design_tick()`'s
    condition AND both sharing the SAME `bar_time` -- two ticks of ONE
    bar, never two bars. The evidence floor must NOT clear on this."""
    return "\n".join(
        (
            f"RTB|{_KERNEL_VERSION}|SIGNAL_EVAL|bar_time=2024.01.02 09:45:00;shift=0;"
            "signal=long;own_count=0;max_positions=1;lot=0.10;fast_ma=1.2345;end=1",
            f"RTB|{_KERNEL_VERSION}|SIGNAL_EVAL|bar_time=2024.01.02 09:45:00;shift=0;"
            "signal=long;own_count=0;max_positions=1;lot=0.10;fast_ma=1.2345;end=1",
        )
    )


def _two_tick_records_different_bars_diagnostic_log() -> str:
    """Control: the SAME two matching records, but on two DIFFERENT
    `bar_time`s -- the evidence floor clears on this."""
    return "\n".join(
        (
            f"RTB|{_KERNEL_VERSION}|SIGNAL_EVAL|bar_time=2024.01.02 09:45:00;shift=0;"
            "signal=long;own_count=0;max_positions=1;lot=0.10;fast_ma=1.2345;end=1",
            f"RTB|{_KERNEL_VERSION}|SIGNAL_EVAL|bar_time=2024.01.02 10:00:00;shift=0;"
            "signal=long;own_count=0;max_positions=1;lot=0.10;fast_ma=1.2345;end=1",
        )
    )


class TestEvidenceFloorCountsDistinctBarsNotRecords:
    """Change `rtb-flow-earned-ceiling-and-evidence-floor` (fix round 1,
    Judgment Day FIX 1): `evaluation.example_matched_sequences` holds one
    entry per matched RECORD, not per matched BAR. `EvaluationTiming.
    TICK` is a legal `evaluate_on` value whose anti-lookahead check is an
    explicit no-op, so an honest tick design can emit multiple
    `SIGNAL_EVAL` records for the SAME bar -- the floor must count
    DISTINCT `bar_time`s, never raw records, or it clears on two ticks of
    one bar."""

    def test_two_records_sharing_one_bar_time_is_rejected_by_the_floor(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        design = _structured_design_tick(strategy_id="freeze-tick-same-bar-01")
        campaign = _register_and_author(
            conn, tmp_path, design=design, design_id="design-freeze-tick-same-bar-01"
        )
        _write_fake_ex5(tmp_path, "design-freeze-tick-same-bar-01", design.strategy_id)
        workspace = _verification_workspace(conn, tmp_path)
        deps = _make_deps(
            diagnostic_fn=lambda ex5_path, inputs: _two_tick_records_same_bar_diagnostic_log()
        )

        result = freeze_and_mint(
            workspace,
            deps,
            design_id="design-freeze-tick-same-bar-01",
            campaign_id=campaign.campaign_id,
            candidate_id="cand-freeze-tick-same-bar-01",
            generation=1,
            complexity_score=1.0,
            now_utc="2020-02-02T00:00:00Z",
            usage_fn=_usage_fn,
        )

        assert result["status"] == "rejected"
        assert result["stage"] == "semantic"
        assert result["outcome"] == "VERIFIED"
        # TWO matched records, but only ONE distinct bar -- the floor
        # counts bars, not records.
        assert result["verified_example_match_counts"] == {"ex-structured": 1}

    def test_two_records_on_two_different_bar_times_clears_the_floor(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        """Control: the SAME tick design, with the two matching records
        on two DIFFERENT `bar_time`s, mints successfully."""
        design = _structured_design_tick(strategy_id="freeze-tick-different-bars-01")
        campaign = _register_and_author(
            conn, tmp_path, design=design, design_id="design-freeze-tick-different-bars-01"
        )
        _write_fake_ex5(tmp_path, "design-freeze-tick-different-bars-01", design.strategy_id)
        workspace = _verification_workspace(conn, tmp_path)
        deps = _make_deps(
            diagnostic_fn=lambda ex5_path, inputs: _two_tick_records_different_bars_diagnostic_log()
        )

        result = freeze_and_mint(
            workspace,
            deps,
            design_id="design-freeze-tick-different-bars-01",
            campaign_id=campaign.campaign_id,
            candidate_id="cand-freeze-tick-different-bars-01",
            generation=1,
            complexity_score=1.0,
            now_utc="2020-02-02T00:00:00Z",
            usage_fn=_usage_fn,
        )

        assert result["status"] == "minted"
        assert result["example_match_counts"] == {"ex-structured": 2}


def _exit_structured_design(
    *, strategy_id: str = "verify-exit-structured-design-01"
) -> StrategyDesign:
    """A design carrying one structured `acceptance_example` that ALSO
    declares `expected_exit=True` (change `rtb-flow-exit-verification`)
    -- used by `TestExampleExitEvidenceCountsSurfacedAtEveryPayloadSite`
    below to prove `example_exit_evidence_counts()` (`rtb.flow.semantics`)
    is wired into every operator-facing payload site (`verify_semantic`;
    `freeze_and_mint`'s outcome-rejection branch, its evidence-floor-
    rejection branch, and its minted-success branch), which shipped with
    ZERO coverage at any of them (bounded fix round, item 4)."""
    return StrategyDesign(
        schema_version=1,
        strategy_id=strategy_id,
        market=MarketSpec(symbol="EURUSD", timeframe="M15"),
        # T4b: registration now refuses an undeclared design, so this fixture
        # declares the direction it already states. LONG is named from this
        # fixture's OWN structured example -- `expect="opens long, and later
        # reports an exit"` with `expected_long_signal=True`; its
        # `expected_exit=True` is an EXIT claim and names no direction -- never
        # a universal default for every design.
        declared_directions=(Direction.LONG,),
        behavior="Moving-average crossover fixture used only by exit-evidence-count tests.",
        signals=SignalSpec(
            entry_description="Fast MA crosses above the prior bar's value.",
            exit_description="Fast MA crosses back below the prior bar's value.",
        ),
        risk=PositionSizing(mode=PositionSizingMode.FIXED_LOT, fixed_lot=0.10),
        execution=ExecutionSettings(evaluate_on=EvaluationTiming.CLOSED_BAR, max_positions=1),
        required_capabilities=(),
        parameters=(_parameter(),),
        assumptions=(),
        acceptance_examples=(
            AcceptanceExample(
                example_id="ex-structured",
                given="fast MA crosses above the prior bar's value",
                expect="opens long, and later reports an exit",
                conditions={"fast_ma": 1.2345},
                expected_long_signal=True,
                expected_exit=True,
            ),
        ),
    )


def _exit_mixed_evidence_diagnostic_log() -> str:
    """TWO matching records: one exit-bearing (agreeing), one condition-
    matching but never carrying the `exit` key at all -- proves
    `example_match_counts` (raw, UNRESTRICTED) and `example_exit_evidence_
    counts` (restricted to exit-bearing bars only) diverge for the SAME
    example (bounded fix round, item 3 -- the two used to be value-
    identical because the restriction leaked into the raw helper)."""
    return "\n".join(
        (
            f"RTB|{_KERNEL_VERSION}|SIGNAL_EVAL|bar_time=2024.01.02 09:45:00;shift=1;"
            "signal=long;own_count=0;max_positions=1;lot=0.10;fast_ma=1.2345;exit=1;end=1",
            f"RTB|{_KERNEL_VERSION}|SIGNAL_EVAL|bar_time=2024.01.02 10:00:00;shift=1;"
            "signal=long;own_count=0;max_positions=1;lot=0.10;fast_ma=1.2345;end=1",
        )
    )


def _exit_refuted_diagnostic_log() -> str:
    """ONE matching record whose `exit` reading CONTRADICTS
    `expected_exit=True` -> `ExampleVerdict.REFUTED` -> overall
    `SemanticOutcome.REFUTED`."""
    return (
        f"RTB|{_KERNEL_VERSION}|SIGNAL_EVAL|bar_time=2024.01.02 09:45:00;shift=1;signal=long;"
        "own_count=0;max_positions=1;lot=0.10;fast_ma=1.2345;exit=0;end=1"
    )


def _exit_singleton_verifying_diagnostic_log() -> str:
    """ONE matching, agreeing, exit-bearing record -> `ExampleVerdict.
    VERIFIED`, but resting on a SINGLE exit-bearing bar -- clears the
    verdict but not `MINIMUM_VERIFIED_MATCHING_BARS`."""
    return (
        f"RTB|{_KERNEL_VERSION}|SIGNAL_EVAL|bar_time=2024.01.02 09:45:00;shift=1;signal=long;"
        "own_count=0;max_positions=1;lot=0.10;fast_ma=1.2345;exit=1;end=1"
    )


def _exit_two_bar_verifying_diagnostic_log() -> str:
    """TWO matching, agreeing, exit-bearing records on two distinct bars
    -> `VERIFIED`, clearing the evidence floor."""
    return "\n".join(
        (
            f"RTB|{_KERNEL_VERSION}|SIGNAL_EVAL|bar_time=2024.01.02 09:45:00;shift=1;"
            "signal=long;own_count=0;max_positions=1;lot=0.10;fast_ma=1.2345;exit=1;end=1",
            f"RTB|{_KERNEL_VERSION}|SIGNAL_EVAL|bar_time=2024.01.02 10:00:00;shift=1;"
            "signal=long;own_count=0;max_positions=1;lot=0.10;fast_ma=1.2345;exit=1;end=1",
        )
    )


class TestExampleExitEvidenceCountsSurfacedAtEveryPayloadSite:
    """Bounded fix round, item 4: `example_exit_evidence_counts()` is
    exported and wired into four operator-facing payload sites with ZERO
    tests. One test per site."""

    def test_verify_semantic_surfaces_it_and_distinguishes_it_from_the_raw_count(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        design = _exit_structured_design(strategy_id="exit-verify-semantic-01")
        _register_and_author(
            conn, tmp_path, design=design, design_id="design-exit-verify-semantic-01"
        )
        _write_fake_ex5(tmp_path, "design-exit-verify-semantic-01", design.strategy_id)
        workspace = _verification_workspace(conn, tmp_path)
        deps = _make_deps(
            diagnostic_fn=lambda ex5_path, inputs: _exit_mixed_evidence_diagnostic_log()
        )

        result = verify_semantic(workspace, deps, design_id="design-exit-verify-semantic-01")

        assert result["outcome"] == "VERIFIED"
        # Raw, unrestricted count: BOTH matching bars, exit-bearing or not.
        assert result["example_match_counts"] == {"ex-structured": 2}
        # Restricted to exit-bearing bars only: ONE of the two.
        assert result["example_exit_evidence_counts"] == {"ex-structured": 1}

    def test_freeze_and_mint_outcome_rejection_branch_surfaces_it(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        design = _exit_structured_design(strategy_id="exit-outcome-reject-01")
        campaign = _register_and_author(
            conn,
            tmp_path,
            design=design,
            design_id="design-exit-outcome-reject-01",
            source=_GOOD_SOURCE_WITH_EXIT_REFERENCE,
        )
        _write_fake_ex5(tmp_path, "design-exit-outcome-reject-01", design.strategy_id)
        workspace = _verification_workspace(conn, tmp_path)
        deps = _make_deps(diagnostic_fn=lambda ex5_path, inputs: _exit_refuted_diagnostic_log())

        result = freeze_and_mint(
            workspace,
            deps,
            design_id="design-exit-outcome-reject-01",
            campaign_id=campaign.campaign_id,
            candidate_id="cand-exit-outcome-reject-01",
            generation=1,
            complexity_score=1.0,
            now_utc="2020-02-02T00:00:00Z",
            usage_fn=_usage_fn,
        )

        assert result["status"] == "rejected"
        assert result["outcome"] == "REFUTED"
        assert result["example_exit_evidence_counts"] == {"ex-structured": 1}

    def test_freeze_and_mint_evidence_floor_rejection_branch_surfaces_it(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        design = _exit_structured_design(strategy_id="exit-floor-reject-01")
        campaign = _register_and_author(
            conn,
            tmp_path,
            design=design,
            design_id="design-exit-floor-reject-01",
            source=_GOOD_SOURCE_WITH_EXIT_REFERENCE,
        )
        _write_fake_ex5(tmp_path, "design-exit-floor-reject-01", design.strategy_id)
        workspace = _verification_workspace(conn, tmp_path)
        deps = _make_deps(
            diagnostic_fn=lambda ex5_path, inputs: _exit_singleton_verifying_diagnostic_log()
        )

        result = freeze_and_mint(
            workspace,
            deps,
            design_id="design-exit-floor-reject-01",
            campaign_id=campaign.campaign_id,
            candidate_id="cand-exit-floor-reject-01",
            generation=1,
            complexity_score=1.0,
            now_utc="2020-02-02T00:00:00Z",
            usage_fn=_usage_fn,
        )

        assert result["status"] == "rejected"
        assert result["outcome"] == "VERIFIED"
        assert result["verified_example_match_counts"] == {"ex-structured": 1}
        assert result["example_exit_evidence_counts"] == {"ex-structured": 1}

    def test_freeze_and_mint_minted_success_branch_surfaces_it(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        design = _exit_structured_design(strategy_id="exit-minted-01")
        campaign = _register_and_author(
            conn,
            tmp_path,
            design=design,
            design_id="design-exit-minted-01",
            source=_GOOD_SOURCE_WITH_EXIT_REFERENCE,
        )
        _write_fake_ex5(tmp_path, "design-exit-minted-01", design.strategy_id)
        workspace = _verification_workspace(conn, tmp_path)
        deps = _make_deps(
            diagnostic_fn=lambda ex5_path, inputs: _exit_two_bar_verifying_diagnostic_log()
        )

        result = freeze_and_mint(
            workspace,
            deps,
            design_id="design-exit-minted-01",
            campaign_id=campaign.campaign_id,
            candidate_id="cand-exit-minted-01",
            generation=1,
            complexity_score=1.0,
            now_utc="2020-02-02T00:00:00Z",
            usage_fn=_usage_fn,
        )

        assert result["status"] == "minted"
        assert result["example_match_counts"] == {"ex-structured": 2}
        assert result["example_exit_evidence_counts"] == {"ex-structured": 2}


def _exit_and_entry_design(
    *, strategy_id: str = "verify-exit-and-entry-design-01", expected_exit: bool = True
) -> StrategyDesign:
    """A design carrying TWO structured examples over DISJOINT condition
    keys: `ex-entry` (an ordinary long-signal example, no exit claim) and
    `ex-exit` (an exit-ONLY example, `expected_exit=True` and no
    direction claim). Used by `TestMintDespiteAnUnobservedExitExpectation`
    (bounded fix round, item 9's disclosed residual)."""
    return StrategyDesign(
        schema_version=1,
        strategy_id=strategy_id,
        market=MarketSpec(symbol="EURUSD", timeframe="M15"),
        # T4b: registration now refuses an undeclared design, so this fixture
        # declares the direction it already states. LONG is named from its
        # OWN direction-bearing example alone (`ex-entry`: `expect="opens
        # long"` with `expected_long_signal=True`); `ex-exit` is exit-ONLY and
        # carries no direction claim, so it names nothing here -- never a
        # universal default for every design.
        declared_directions=(Direction.LONG,),
        behavior="Two-example fixture: one ordinary entry example, one exit-only example.",
        signals=SignalSpec(
            entry_description="Fast MA crosses above the prior bar's value.",
            exit_description="Slow MA crosses back below the prior bar's value.",
        ),
        risk=PositionSizing(mode=PositionSizingMode.FIXED_LOT, fixed_lot=0.10),
        execution=ExecutionSettings(evaluate_on=EvaluationTiming.CLOSED_BAR, max_positions=1),
        required_capabilities=(),
        parameters=(_parameter(),),
        assumptions=(),
        acceptance_examples=(
            AcceptanceExample(
                example_id="ex-entry",
                given="fast MA crosses above the prior bar's value",
                expect="opens long",
                conditions={"fast_ma": 1.2345},
                expected_long_signal=True,
            ),
            AcceptanceExample(
                example_id="ex-exit",
                given="slow MA crosses back below the prior bar's value",
                expect="the position is closed",
                conditions={"slow_ma": 9.9999},
                expected_exit=expected_exit,
            ),
        ),
    )


def _exit_unobserved_alongside_verified_entry_diagnostic_log() -> str:
    """TWO records matching `ex-entry`'s condition (clears the floor for
    THAT example alone) plus ONE record matching `ex-exit`'s condition
    whose `exit` key is entirely absent -- `ex-exit` lands at
    `EXIT_UNOBSERVED`, never `VERIFIED`/`REFUTED`."""
    return "\n".join(
        (
            f"RTB|{_KERNEL_VERSION}|SIGNAL_EVAL|bar_time=2024.01.02 09:45:00;shift=1;"
            "signal=long;own_count=0;max_positions=1;lot=0.10;fast_ma=1.2345;end=1",
            f"RTB|{_KERNEL_VERSION}|SIGNAL_EVAL|bar_time=2024.01.02 10:00:00;shift=1;"
            "signal=long;own_count=0;max_positions=1;lot=0.10;fast_ma=1.2345;end=1",
            f"RTB|{_KERNEL_VERSION}|SIGNAL_EVAL|bar_time=2024.01.02 10:15:00;shift=1;"
            "signal=none;own_count=0;max_positions=1;lot=0.10;slow_ma=9.9999;end=1",
        )
    )


def _declared_exit_zero_match_diagnostic_log() -> str:
    """JD-002's ZERO-MATCH shape, one step past
    `_exit_unobserved_alongside_verified_entry_diagnostic_log()`: TWO records
    matching `ex-entry`'s condition (clearing THAT example's floor) and NO
    record carrying `ex-exit`'s `slow_ma` key AT ALL -- so the declared exit
    claim is never exercised, and its verdict can only be
    `ExampleVerdict.NOT_OBSERVED`, never the `EXIT_UNOBSERVED` the sibling
    log produces."""
    return "\n".join(
        (
            f"RTB|{_KERNEL_VERSION}|SIGNAL_EVAL|bar_time=2024.01.02 09:45:00;shift=1;"
            "signal=long;own_count=0;max_positions=1;lot=0.10;fast_ma=1.2345;end=1",
            f"RTB|{_KERNEL_VERSION}|SIGNAL_EVAL|bar_time=2024.01.02 10:00:00;shift=1;"
            "signal=long;own_count=0;max_positions=1;lot=0.10;fast_ma=1.2345;end=1",
        )
    )


class TestMintBlocksAnUnobservedExitExpectation:
    """Every declared exit claim is mandatory evidence at the closing gate."""

    def test_design_is_refused_while_its_only_exit_example_stays_exit_unobserved(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        design = _exit_and_entry_design(strategy_id="exit-unobserved-still-mints-01")
        campaign = _register_and_author(
            conn,
            tmp_path,
            design=design,
            design_id="design-exit-unobserved-still-mints-01",
            source=_GOOD_SOURCE_WITH_EXIT_REFERENCE,
        )
        _write_fake_ex5(
            tmp_path, "design-exit-unobserved-still-mints-01", design.strategy_id
        )
        workspace = _verification_workspace(conn, tmp_path)
        deps = _make_deps(
            diagnostic_fn=lambda ex5_path, inputs: (
                _exit_unobserved_alongside_verified_entry_diagnostic_log()
            )
        )

        result = freeze_and_mint(
            workspace,
            deps,
            design_id="design-exit-unobserved-still-mints-01",
            campaign_id=campaign.campaign_id,
            candidate_id="cand-exit-unobserved-still-mints-01",
            generation=1,
            complexity_score=1.0,
            now_utc="2020-02-02T00:00:00Z",
            usage_fn=_usage_fn,
        )

        assert result["status"] == "rejected"
        assert result["unobserved_exit_example_ids"] == ["ex-exit"]
        assert result["example_match_counts"] == {"ex-entry": 2, "ex-exit": 1}
        assert result["example_exit_evidence_counts"] == {"ex-exit": 0}

    @pytest.mark.parametrize("expected_exit", [True, False])
    def test_declared_exit_zero_match_is_refused_before_any_candidate_row(
        self, conn: sqlite3.Connection, tmp_path: Path, expected_exit: bool
    ) -> None:
        """JD-002: the same refusal, for a declared exit claim that no
        observed bar ever MATCHED.

        The diagnostic evaluation here is `VERIFIED` (the entry example is
        genuinely satisfied on two distinct bars), so this rejection cannot
        come from the outcome branch, the evidence floor or a structural
        violation -- the only fact standing between this design and a minted
        candidate is the missing exit proof. `expected_exit` is parametrized
        because `False` is a declaration too.
        """
        token = f"declared-exit-zero-match-{str(expected_exit).lower()}"
        design_id = f"design-{token}"
        design = _exit_and_entry_design(
            strategy_id=f"verify-{token}", expected_exit=expected_exit
        )
        campaign = _register_and_author(
            conn,
            tmp_path,
            design=design,
            design_id=design_id,
            source=_GOOD_SOURCE_WITH_EXIT_REFERENCE,
        )
        _write_fake_ex5(tmp_path, design_id, design.strategy_id)
        workspace = _verification_workspace(conn, tmp_path)
        deps = _make_deps(
            diagnostic_fn=lambda ex5_path, inputs: (
                _declared_exit_zero_match_diagnostic_log()
            )
        )
        before_candidates = conn.execute("SELECT COUNT(*) FROM candidates").fetchone()[0]

        result = freeze_and_mint(
            workspace,
            deps,
            design_id=design_id,
            campaign_id=campaign.campaign_id,
            candidate_id=f"cand-{token}",
            generation=1,
            complexity_score=1.0,
            now_utc="2020-02-02T00:00:00Z",
            usage_fn=_usage_fn,
        )

        assert result["status"] == "rejected"
        assert result["stage"] == "semantic"
        assert result["outcome"] == "VERIFIED"
        assert result["unobserved_exit_example_ids"] == ["ex-exit"]
        assert result["example_match_counts"] == {"ex-entry": 2, "ex-exit": 0}
        assert result["example_exit_evidence_counts"] == {"ex-exit": 0}
        after_candidates = conn.execute("SELECT COUNT(*) FROM candidates").fetchone()[0]
        assert after_candidates == before_candidates


class TestKernelIntegrityReVerifiedByEveryVerifyFunction:
    """Audit finding G3.1: `verify_semantic` read `RTB_KERNEL_VERSION`
    from the workspace's own copied `Include/RTB/StrategyContext.mqh`
    and evaluated SIGNAL_EVAL evidence against it WITHOUT ever proving
    that copy matched `kernel_root`'s source of truth -- only
    `verify_compile`/`freeze_and_mint` called `_verify_kernel_integrity`.
    Every verify function must now re-verify BEFORE doing its own work."""

    def _tamper_with_copied_kernel_file(
        self, tmp_path: Path, design_id: str, *, filename: str = "RiskSizing.mqh"
    ) -> None:
        copied_path = tmp_path / "generation" / design_id / "Include" / "RTB" / filename
        copied_path.write_text(
            copied_path.read_text(encoding="utf-8") + "\n// tampered\n", encoding="utf-8"
        )

    def test_verify_semantic_raises_on_a_tampered_kernel_copy(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        design = _design(strategy_id="vsem-kernel-tamper-01")
        _register_and_author(
            conn, tmp_path, design=design, design_id="design-vsem-kernel-tamper-01"
        )
        _write_fake_ex5(tmp_path, "design-vsem-kernel-tamper-01", design.strategy_id)
        self._tamper_with_copied_kernel_file(tmp_path, "design-vsem-kernel-tamper-01")
        workspace = _verification_workspace(conn, tmp_path)
        deps = _make_deps()

        with pytest.raises(KernelIntegrityError):
            verify_semantic(workspace, deps, design_id="design-vsem-kernel-tamper-01")

    def test_verify_static_raises_on_a_tampered_kernel_copy(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        design = _design(strategy_id="vs-kernel-tamper-01")
        _register_and_author(conn, tmp_path, design=design, design_id="design-vs-kernel-tamper-01")
        self._tamper_with_copied_kernel_file(tmp_path, "design-vs-kernel-tamper-01")
        workspace = _verification_workspace(conn, tmp_path)

        with pytest.raises(KernelIntegrityError):
            verify_static(workspace, design_id="design-vs-kernel-tamper-01")

    def test_verify_smoke_raises_on_a_tampered_kernel_copy(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        design = _design(strategy_id="vsm-kernel-tamper-01")
        _register_and_author(conn, tmp_path, design=design, design_id="design-vsm-kernel-tamper-01")
        _write_fake_ex5(tmp_path, "design-vsm-kernel-tamper-01", design.strategy_id)
        self._tamper_with_copied_kernel_file(tmp_path, "design-vsm-kernel-tamper-01")
        workspace = _verification_workspace(conn, tmp_path)
        deps = _make_deps()

        with pytest.raises(KernelIntegrityError):
            verify_smoke(workspace, deps, design_id="design-vsm-kernel-tamper-01")

    def test_untampered_kernel_copy_still_lets_every_verify_function_succeed(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        """Control: an untampered kernel copy (the ordinary case every
        other test in this file exercises) must keep every verify
        function working unchanged."""
        design = _structured_design(strategy_id="kernel-untampered-01")
        _register_and_author(
            conn, tmp_path, design=design, design_id="design-kernel-untampered-01"
        )
        _write_fake_ex5(tmp_path, "design-kernel-untampered-01", design.strategy_id)
        workspace = _verification_workspace(conn, tmp_path)
        deps = _make_deps(diagnostic_fn=lambda ex5_path, inputs: _verifying_diagnostic_log())

        static_result = verify_static(workspace, design_id="design-kernel-untampered-01")
        smoke_result = verify_smoke(workspace, deps, design_id="design-kernel-untampered-01")
        assert static_result["passed"] is True
        assert smoke_result["passed"] is True
        assert (
            verify_semantic(workspace, deps, design_id="design-kernel-untampered-01")["outcome"]
            == "VERIFIED"
        )


class TestSourceSymlinkRefusedByStaticAndFreeze:
    """Audit finding G5.2: `verify_compile` already refuses a symlinked
    `.ex5`, but `verify_static`/`freeze_and_mint` only called `is_file()`
    on the `.mq5`, which FOLLOWS a symlink -- so the statically analysed
    text and the receipt-bound source digest could come from outside the
    containment boundary this module's docstring claims to enforce."""

    def _replace_source_with_symlink(
        self, tmp_path: Path, design_id: str, strategy_id: str
    ) -> Path:
        mq5_path = tmp_path / "generation" / design_id / "Experts" / f"{strategy_id}.mq5"
        target = tmp_path / "outside-containment.mq5"
        target.write_text(_GOOD_SOURCE, encoding="utf-8")
        mq5_path.unlink()
        try:
            mq5_path.symlink_to(target)
        except OSError as exc:
            pytest.skip(f"symlink unavailable: {exc}")
        return mq5_path

    def test_verify_static_refuses_a_symlinked_mq5(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        design = _design(strategy_id="vs-symlink-01")
        _register_and_author(conn, tmp_path, design=design, design_id="design-vs-symlink-01")
        self._replace_source_with_symlink(tmp_path, "design-vs-symlink-01", design.strategy_id)
        workspace = _verification_workspace(conn, tmp_path)

        with pytest.raises(SourceArtifactMissingError):
            verify_static(workspace, design_id="design-vs-symlink-01")

    def test_freeze_and_mint_refuses_a_symlinked_mq5(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        design = _design(strategy_id="freeze-symlink-01")
        campaign = _register_and_author(
            conn, tmp_path, design=design, design_id="design-freeze-symlink-01"
        )
        _write_fake_ex5(tmp_path, "design-freeze-symlink-01", design.strategy_id)
        self._replace_source_with_symlink(tmp_path, "design-freeze-symlink-01", design.strategy_id)
        workspace = _verification_workspace(conn, tmp_path)
        deps = _make_deps()

        with pytest.raises(SourceArtifactMissingError):
            freeze_and_mint(
                workspace,
                deps,
                design_id="design-freeze-symlink-01",
                campaign_id=campaign.campaign_id,
                candidate_id="cand-freeze-symlink-01",
                generation=1,
                complexity_score=1.0,
                now_utc="2020-02-02T00:00:00Z",
                usage_fn=_usage_fn,
            )


class TestSymlinkRefusedByCompileSmokeAndSemantic:
    """Audit finding F7 (Judgment Day round 2): `verify_static`/
    `freeze_and_mint` already refused a symlinked `.mq5` (audit finding
    G5.2), and `verify_compile` already refused a symlinked `.ex5`
    OUTPUT -- but `verify_compile`'s own `.mq5` INPUT check, and
    `verify_smoke`/`verify_semantic`'s `.ex5` INPUT checks, were all a
    bare `is_file()`, which FOLLOWS a symlink. This closes all three."""

    def _replace_source_with_symlink(
        self, tmp_path: Path, design_id: str, strategy_id: str
    ) -> Path:
        mq5_path = tmp_path / "generation" / design_id / "Experts" / f"{strategy_id}.mq5"
        target = tmp_path / "outside-containment-compile.mq5"
        target.write_text(_GOOD_SOURCE, encoding="utf-8")
        mq5_path.unlink()
        try:
            mq5_path.symlink_to(target)
        except OSError as exc:
            pytest.skip(f"symlink unavailable: {exc}")
        return mq5_path

    def _replace_ex5_with_symlink(self, tmp_path: Path, design_id: str, strategy_id: str) -> Path:
        ex5_path = _ex5_path_for(tmp_path, design_id, strategy_id)
        target = tmp_path / "outside-containment.ex5"
        target.write_bytes(b"outside-containment-ex5-bytes")
        if ex5_path.is_file():
            ex5_path.unlink()
        try:
            ex5_path.symlink_to(target)
        except OSError as exc:
            pytest.skip(f"symlink unavailable: {exc}")
        return ex5_path

    def test_verify_compile_refuses_a_symlinked_mq5(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        design = _design(strategy_id="vc-symlink-01")
        _register_and_author(conn, tmp_path, design=design, design_id="design-vc-symlink-01")
        self._replace_source_with_symlink(tmp_path, "design-vc-symlink-01", design.strategy_id)
        workspace = _verification_workspace(conn, tmp_path)
        deps = _make_deps()

        with pytest.raises(SourceArtifactMissingError):
            verify_compile(workspace, deps, design_id="design-vc-symlink-01")

    def test_verify_smoke_refuses_a_symlinked_ex5(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        design = _design(strategy_id="vsmoke-symlink-01")
        _register_and_author(conn, tmp_path, design=design, design_id="design-vsmoke-symlink-01")
        self._replace_ex5_with_symlink(tmp_path, "design-vsmoke-symlink-01", design.strategy_id)
        workspace = _verification_workspace(conn, tmp_path)
        deps = _make_deps()

        with pytest.raises(CompiledArtifactMissingError):
            verify_smoke(workspace, deps, design_id="design-vsmoke-symlink-01")

    def test_verify_semantic_refuses_a_symlinked_ex5(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        design = _design(strategy_id="vsem-symlink-01")
        _register_and_author(conn, tmp_path, design=design, design_id="design-vsem-symlink-01")
        self._replace_ex5_with_symlink(tmp_path, "design-vsem-symlink-01", design.strategy_id)
        workspace = _verification_workspace(conn, tmp_path)
        deps = _make_deps()

        with pytest.raises(CompiledArtifactMissingError):
            verify_semantic(workspace, deps, design_id="design-vsem-symlink-01")


class TestSymlinkedAncestorDirectoryRefused:
    """D2 (cross-agent Judgment Day round 1, tasks.md 3.3): every
    `is_symlink()` check above (and every one this module had BEFORE
    this round) only ever inspects the LEAF path itself
    (`mq5_path`/`ex5_path`) -- an intermediate directory component
    between `design_root` and that leaf (`Experts/`) being a symlink was
    never checked at all. A swapped `Experts/` directory can redirect
    every read below to arbitrary content outside the containment
    boundary this module's docstring claims to enforce, with every
    leaf-only `is_symlink()` check still reading green (the leaf's own
    NAME resolves to an ordinary file, not a symlink). `_check_no_
    symlink_ancestor()` (reused from `rtb.flow.authoring`) closes this
    by walking every directory component from `design_root` down to the
    leaf's own parent."""

    def _replace_experts_dir_with_symlink(
        self, tmp_path: Path, design_id: str, strategy_id: str, *, with_ex5: bool = False
    ) -> None:
        import shutil

        design_root = tmp_path / "generation" / design_id
        experts_dir = design_root / "Experts"
        outside_dir = tmp_path / "outside-containment-experts"
        outside_dir.mkdir()
        (outside_dir / f"{strategy_id}.mq5").write_text(_GOOD_SOURCE, encoding="utf-8")
        if with_ex5:
            (outside_dir / f"{strategy_id}.ex5").write_bytes(b"outside-containment-ex5-bytes")
        shutil.rmtree(experts_dir)
        try:
            experts_dir.symlink_to(outside_dir, target_is_directory=True)
        except OSError as exc:
            pytest.skip(f"symlink unavailable: {exc}")

    def test_verify_static_refuses_a_symlinked_experts_directory(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        design = _design(strategy_id="vs-ancestor-symlink-01")
        _register_and_author(
            conn, tmp_path, design=design, design_id="design-vs-ancestor-symlink-01"
        )
        self._replace_experts_dir_with_symlink(
            tmp_path, "design-vs-ancestor-symlink-01", design.strategy_id
        )
        # The LEAF itself is an ordinary file, not a symlink -- proves
        # this is genuinely exercising the ANCESTOR check, not the
        # pre-existing leaf-only one.
        mq5_path = (
            tmp_path
            / "generation"
            / "design-vs-ancestor-symlink-01"
            / "Experts"
            / f"{design.strategy_id}.mq5"
        )
        assert not mq5_path.is_symlink()
        workspace = _verification_workspace(conn, tmp_path)

        with pytest.raises(WorkspacePathError):
            verify_static(workspace, design_id="design-vs-ancestor-symlink-01")

    def test_verify_compile_refuses_a_symlinked_experts_directory(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        design = _design(strategy_id="vc-ancestor-symlink-01")
        _register_and_author(
            conn, tmp_path, design=design, design_id="design-vc-ancestor-symlink-01"
        )
        self._replace_experts_dir_with_symlink(
            tmp_path, "design-vc-ancestor-symlink-01", design.strategy_id
        )
        workspace = _verification_workspace(conn, tmp_path)
        deps = _make_deps()

        with pytest.raises(WorkspacePathError):
            verify_compile(workspace, deps, design_id="design-vc-ancestor-symlink-01")

    def test_verify_smoke_refuses_a_symlinked_experts_directory(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        design = _design(strategy_id="vsmoke-ancestor-symlink-01")
        _register_and_author(
            conn, tmp_path, design=design, design_id="design-vsmoke-ancestor-symlink-01"
        )
        self._replace_experts_dir_with_symlink(
            tmp_path, "design-vsmoke-ancestor-symlink-01", design.strategy_id, with_ex5=True
        )
        workspace = _verification_workspace(conn, tmp_path)
        deps = _make_deps()

        with pytest.raises(WorkspacePathError):
            verify_smoke(workspace, deps, design_id="design-vsmoke-ancestor-symlink-01")

    def test_verify_semantic_refuses_a_symlinked_experts_directory(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        design = _design(strategy_id="vsem-ancestor-symlink-01")
        _register_and_author(
            conn, tmp_path, design=design, design_id="design-vsem-ancestor-symlink-01"
        )
        self._replace_experts_dir_with_symlink(
            tmp_path, "design-vsem-ancestor-symlink-01", design.strategy_id, with_ex5=True
        )
        workspace = _verification_workspace(conn, tmp_path)
        deps = _make_deps()

        with pytest.raises(WorkspacePathError):
            verify_semantic(workspace, deps, design_id="design-vsem-ancestor-symlink-01")

    def test_freeze_and_mint_refuses_a_symlinked_experts_directory(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        design = _design(strategy_id="freeze-ancestor-symlink-01")
        _register_and_author(
            conn, tmp_path, design=design, design_id="design-freeze-ancestor-symlink-01"
        )
        self._replace_experts_dir_with_symlink(
            tmp_path, "design-freeze-ancestor-symlink-01", design.strategy_id, with_ex5=True
        )
        workspace = _verification_workspace(conn, tmp_path)
        deps = _make_deps()

        with pytest.raises(WorkspacePathError):
            freeze_and_mint(
                workspace,
                deps,
                design_id="design-freeze-ancestor-symlink-01",
                campaign_id="camp-does-not-matter",
                candidate_id="cand-freeze-ancestor-symlink-01",
                generation=1,
                complexity_score=1.0,
                now_utc="2020-02-02T00:00:00Z",
                usage_fn=_usage_fn,
            )


class TestVerifySmokeEvidenceSeam:
    """Work unit T3.1 at the PURE layer: the seam `verify_smoke()` calls.

    What this class pins is the boundary rather than the library: the sink
    receives the run's pre-run CLAIM and then its OBSERVED result -- both under
    one run identity the run itself minted -- together with the digests of the
    exact artifacts the run executed against. The two phases fail DIFFERENTLY and
    that is the correction: a claim that cannot be made durable stops the run
    before a backtest is spent, while an observation fault is still isolated
    because by then the measurement is already taken. A run whose artifacts
    changed underneath it is REFUSED: it leaves its claim and NO observation,
    because a verdict that belongs to neither state is never persisted. Nothing
    here touches MT5 or a production database -- the smoke seam is the default
    fake.
    """

    def _sink(self, captured: list[object]):
        def _record(request: object) -> dict[str, object]:
            captured.append(request)
            return {"status": "recorded", "smoke_receipt_id": "smoke-test"}

        return _record

    def test_the_seam_receives_the_observed_result_and_both_subject_digests(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        design = _design(strategy_id="vsm-seam-01")
        campaign = _register_and_author(
            conn, tmp_path, design=design, design_id="design-vsm-seam-01"
        )
        ex5_path = _write_fake_ex5(tmp_path, "design-vsm-seam-01", design.strategy_id)
        mq5_path = ex5_path.with_suffix(".mq5")
        workspace = _verification_workspace(conn, tmp_path)
        captured: list[object] = []

        result = verify_smoke(
            workspace,
            _make_deps(smoke_fn=lambda ex5_path, inputs: SmokeReport(passed=False, trades=3)),
            design_id="design-vsm-seam-01",
            evidence_sink=self._sink(captured),
        )

        assert result["passed"] is False
        assert result["trades"] == 3
        assert result["smoke_evidence"] == {
            "status": "recorded",
            "smoke_receipt_id": "smoke-test",
        }
        # TWO phases, in causal order: the claim before the run and the
        # observation after it, both under the SAME run identity.
        assert len(captured) == 2
        claim_request, request = captured
        assert isinstance(claim_request.evidence, SmokeEvidenceClaim)
        assert isinstance(request.evidence, SmokeEvidenceObservation)
        assert claim_request.run_identity == request.run_identity
        assert len(request.run_identity) == 32
        assert result["smoke_evidence_claim"] == {
            "status": "recorded",
            "smoke_receipt_id": "smoke-test",
        }
        assert request.design_id == "design-vsm-seam-01"
        assert request.campaign_id == campaign.campaign_id
        assert request.campaign_row_id == campaign.id
        assert request.strategy_id == design.strategy_id
        claim = claim_request.evidence
        assert claim.subject_source_sha256 == hash_ea_source(mq5_path)
        assert claim.subject_ex5_sha256 == verification_module._hash_ex5(ex5_path)
        assert claim.symbol == "EURUSD"
        assert claim.timeframe == "M15"
        assert claim.kernel_version == _KERNEL_VERSION
        observation = request.evidence
        assert observation.passed is False
        assert observation.trades == 3
        assert observation.subject_source_sha256 == hash_ea_source(mq5_path)
        assert observation.subject_ex5_sha256 == verification_module._hash_ex5(ex5_path)
        assert observation.receipt_source_sha256 == observation.subject_source_sha256
        assert observation.receipt_ex5_sha256 == observation.subject_ex5_sha256
        assert observation.generation_attempt_id is None
        assert observation.symbol == "EURUSD"
        assert observation.timeframe == "M15"
        assert observation.kernel_version == _KERNEL_VERSION

    def test_an_absent_seam_leaves_the_payload_unchanged(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        design = _design(strategy_id="vsm-noseam-01")
        _register_and_author(conn, tmp_path, design=design, design_id="design-vsm-noseam-01")
        _write_fake_ex5(tmp_path, "design-vsm-noseam-01", design.strategy_id)
        workspace = _verification_workspace(conn, tmp_path)

        result = verify_smoke(workspace, _make_deps(), design_id="design-vsm-noseam-01")

        assert result == {
            "status": "ok",
            "passed": True,
            "trades": 5,
            "messages": [],
        }

    def test_a_claim_that_cannot_be_persisted_stops_the_run_before_it_starts(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        """THE ONE SEAM FAULT THAT MAY NOT BE ISOLATED (T3.1 correction).

        The claim is what keeps a lost result from being read as an older
        verdict. Isolating a failed claim let the run proceed anyway, so a result
        that never reached storage left the PREVIOUS reading at the head of the
        durable history -- the exact state the claim exists to rule out. So the
        refusal happens BEFORE the terminal backtest is dispatched: the seam is
        never reached, and no measurement is spent on a run whose outcome could
        not be made visible.
        """
        design = _design(strategy_id="vsm-claimfail-01")
        _register_and_author(
            conn, tmp_path, design=design, design_id="design-vsm-claimfail-01"
        )
        _write_fake_ex5(tmp_path, "design-vsm-claimfail-01", design.strategy_id)
        workspace = _verification_workspace(conn, tmp_path)
        dispatched: list[Path] = []

        def _broken(_request: object) -> dict[str, object]:
            raise RuntimeError("C:/a/path/that must never travel into a tool result")

        def _smoke(ex5_path: Path, inputs: dict[str, int | float | bool]) -> SmokeReport:
            dispatched.append(ex5_path)
            return SmokeReport(passed=True, trades=5)

        with pytest.raises(SmokeEvidenceClaimError) as refusal:
            verify_smoke(
                workspace,
                _make_deps(smoke_fn=_smoke),
                design_id="design-vsm-claimfail-01",
                evidence_sink=_broken,
            )

        # No backtest, no verdict, no claim: the run never started.
        assert dispatched == []
        assert "RuntimeError" in str(refusal.value)
        assert "C:/a/path" not in str(refusal.value)

    def test_a_non_mapping_claim_return_stops_the_run_before_it_starts(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        """A sink that returns no mapping states no outcome, so it is no claim.

        "The store probably took it" is not a durable claim. A non-mapping return
        reports nothing at all, so the seam must treat it exactly like a raised
        fault rather than assume persistence. The bounded error name travels; the
        run does not.
        """
        design = _design(strategy_id="vsm-claimshape-01")
        _register_and_author(
            conn, tmp_path, design=design, design_id="design-vsm-claimshape-01"
        )
        _write_fake_ex5(tmp_path, "design-vsm-claimshape-01", design.strategy_id)
        workspace = _verification_workspace(conn, tmp_path)
        dispatched: list[Path] = []

        def _smoke(ex5_path: Path, inputs: dict[str, int | float | bool]) -> SmokeReport:
            dispatched.append(ex5_path)
            return SmokeReport(passed=True, trades=5)

        with pytest.raises(SmokeEvidenceClaimError) as refusal:
            verify_smoke(
                workspace,
                _make_deps(smoke_fn=_smoke),
                design_id="design-vsm-claimshape-01",
                evidence_sink=lambda _request: "not-a-mapping",
            )

        assert dispatched == []
        assert "SmokeEvidencePayloadError" in str(refusal.value)

    def test_an_observation_fault_after_the_run_is_still_isolated(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        """The OTHER phase keeps its isolation, and the asymmetry is the point.

        By the time the observation is projected the backtest has been spent and
        its verdict is real, so failing the call could not un-take the
        measurement -- it would only destroy the one fact the run produced. The
        claim is still durable, so the outstanding run stays nameable.
        """
        design = _design(strategy_id="vsm-obsfault-01")
        _register_and_author(
            conn, tmp_path, design=design, design_id="design-vsm-obsfault-01"
        )
        _write_fake_ex5(tmp_path, "design-vsm-obsfault-01", design.strategy_id)
        workspace = _verification_workspace(conn, tmp_path)
        captured: list[object] = []

        def _sink(request: object) -> dict[str, object]:
            captured.append(request)
            if isinstance(request.evidence, SmokeEvidenceObservation):
                raise RuntimeError("C:/a/path/that must never travel into a tool result")
            return {"status": "recorded", "smoke_receipt_id": "smoke-test"}

        result = verify_smoke(
            workspace,
            _make_deps(),
            design_id="design-vsm-obsfault-01",
            evidence_sink=_sink,
        )

        assert result["status"] == "ok"
        assert result["passed"] is True
        assert result["trades"] == 5
        evidence = result["smoke_evidence"]
        assert evidence["status"] == "failed"
        assert evidence["error"] == "RuntimeError"
        assert "C:/a/path" not in evidence["message"]
        # The CLAIM was made durable first, and both phases were attempted.
        assert result["smoke_evidence_claim"] == {
            "status": "recorded",
            "smoke_receipt_id": "smoke-test",
        }
        assert len(captured) == 2
        assert isinstance(captured[0].evidence, SmokeEvidenceClaim)
        assert captured[0].run_identity == captured[1].run_identity

    def test_a_binary_replaced_during_the_run_is_refused_and_observes_nothing(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        design = _design(strategy_id="vsm-swap-01")
        _register_and_author(conn, tmp_path, design=design, design_id="design-vsm-swap-01")
        ex5_path = _write_fake_ex5(tmp_path, "design-vsm-swap-01", design.strategy_id)
        workspace = _verification_workspace(conn, tmp_path)
        captured: list[object] = []

        def _smoke(_ex5_path: Path, inputs: dict[str, int | float | bool]) -> SmokeReport:
            ex5_path.write_bytes(b"a-different-binary")
            return SmokeReport(passed=True, trades=5)

        with pytest.raises(StaleCompiledArtifactError):
            verify_smoke(
                workspace,
                _make_deps(smoke_fn=_smoke),
                design_id="design-vsm-swap-01",
                evidence_sink=self._sink(captured),
            )

        # The claim is recorded BEFORE the run -- that is the write-ahead half --
        # and NO observation follows it. A verdict that belongs to neither state
        # is never persisted, so the run stays visibly unresolved rather than
        # disappearing and leaving an older reading at the head of the history.
        assert len(captured) == 1
        assert isinstance(captured[0].evidence, SmokeEvidenceClaim)

    def test_a_receipt_swapped_during_the_run_is_refused(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        design = _design(strategy_id="vsm-receiptswap-01")
        _register_and_author(
            conn, tmp_path, design=design, design_id="design-vsm-receiptswap-01"
        )
        ex5_path = _write_fake_ex5(tmp_path, "design-vsm-receiptswap-01", design.strategy_id)
        workspace = _verification_workspace(conn, tmp_path)
        captured: list[object] = []

        def _smoke(_ex5_path: Path, inputs: dict[str, int | float | bool]) -> SmokeReport:
            verification_module._write_compile_receipt(
                ex5_path.parent.parent,
                "design-vsm-receiptswap-01",
                design.strategy_id,
                "b" * 64,
                "c" * 64,
            )
            return SmokeReport(passed=True, trades=5)

        with pytest.raises(StaleCompiledArtifactError):
            verify_smoke(
                workspace,
                _make_deps(smoke_fn=_smoke),
                design_id="design-vsm-receiptswap-01",
                evidence_sink=self._sink(captured),
            )

        # Same shape as the binary-swap case: the claim, and no observation.
        assert len(captured) == 1
        assert isinstance(captured[0].evidence, SmokeEvidenceClaim)


# --- the target-owned magic input (work unit T4b, part 2) -----------------


class TestTheTargetOwnedMagicInput:
    """`InpMagicNumber` is the TARGET's identity, supplied and never inferred.

    A reused library version's target design owns a native `strategies` row, and
    the magic that row allocates is what every dispatch of that candidate must
    run under. The design's own declaration cannot derive it (it is per TARGET),
    so it is ADDED to the input map by one documented rule -- used both by the
    map builder and by the adapter seam that carries the identity into an
    already-built map -- and a value that is not a positive integer is refused
    rather than passed through.
    """

    def test_an_explicitly_resolved_magic_joins_the_input_map(self) -> None:
        design = _design(strategy_id="magic-map-01")

        inputs = build_authoring_input_map(design, diagnostic=False, magic_number=4242)

        assert inputs["InpMagicNumber"] == 4242
        assert "InpMagicNumber" not in build_authoring_input_map(design, diagnostic=False)
        assert "InpMagicNumber" in build_authoring_input_map(
            design, diagnostic=True, magic_number=4242
        )

    @pytest.mark.parametrize("value", [0, -1, True, "4242", 4242.0])
    def test_a_magic_that_is_not_a_positive_integer_is_refused(self, value: object) -> None:
        design = _design(strategy_id="magic-map-bad-01")

        with pytest.raises(VerificationError):
            build_authoring_input_map(
                design, diagnostic=True, magic_number=value  # type: ignore[arg-type]
            )

    def test_the_adapter_facing_rule_adds_the_identity_to_a_built_map(self) -> None:
        """The map the tester receives is the flow's map PLUS the identity."""
        built = build_authoring_input_map(_design(strategy_id="magic-map-02"), diagnostic=False)

        effective = with_target_owned_magic(built, 4242)

        assert effective == {**built, "InpMagicNumber": 4242}
        assert "InpMagicNumber" not in built

    @pytest.mark.parametrize("value", [0, -1, True, "4242", 4242.0])
    def test_the_adapter_facing_rule_refuses_a_non_magic_value(self, value: object) -> None:
        built = build_authoring_input_map(_design(strategy_id="magic-map-bad-02"), diagnostic=False)

        with pytest.raises(VerificationError):
            with_target_owned_magic(built, value)  # type: ignore[arg-type]

    def test_an_authored_designs_map_is_unchanged_without_a_magic(self) -> None:
        design = _design(strategy_id="magic-map-03")

        assert build_authoring_input_map(design, diagnostic=False) == {
            "FastPeriod": 10,
            "InpMaxPositions": 1,
            "InpFixedLot": 0.1,
            "InpRiskPerTrade": 0.0,
            "InpDiagnosticMode": False,
        }
