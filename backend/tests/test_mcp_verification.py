"""Tests for the `rtb.mcp.verification` adapter + the `rtb.mcp.server`
`verification_context` seam (change `rtb-flow-generation-front`, Slice
4b-ii) -- registration, fail-closed injection, dispatch routing to the
pure `rtb.flow.verification` functions, typed-error-to-TextContent
mapping, and the MT5-connection-untouched proof for the five verify/mint
handlers.

Mirrors `test_mcp_authoring.py`'s own fixture style (`fake_mt5`,
`_connected()`, `_CallCountingMT5Spy`) -- duplicated locally rather than
cross-imported, matching this codebase's established small-per-module-
fixture convention."""

from __future__ import annotations

import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

import rtb.mcp.verification as mcp_verification_module
from rtb.campaign.limits import CampaignUsage, CampaignUsageInputs
from rtb.campaign.usage import make_usage_fn
from rtb.flow.authoring import AuthoringWorkspace, register_strategy_design, write_project_file
from rtb.flow.deps import SmokeReport
from rtb.flow.generation import DEFAULT_KERNEL_ROOT
from rtb.flow.models import (
    AcceptanceExample,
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
    SmokeEvidenceObservation,
    VerificationDeps,
    VerificationWorkspace,
    verify_compile,
)
from rtb.mcp.authoring import AuthoringContext
from rtb.mcp.campaign_binding import BoundCampaign
from rtb.mcp.research_workflow import build_research_workflow_tool_definitions
from rtb.mcp.server import RtbMcpServer, VerificationContextMissingError
from rtb.mcp.strategy_library import StrategyLibraryContext
from rtb.mcp.verification import VerificationContext
from rtb.mission import (
    MissionAuthorization,
    MissionCoordinator,
    MissionExecutionBudgetKind,
    MissionExecutionBudgetLimits,
)
from rtb.mt5client.connection import MT5Connection
from rtb.mt5client.types import TerminalConnectionConfig
from rtb.registry.models import Mode, TerminalConfig
from rtb.storage import db
from rtb.storage.campaigns import Campaign, CampaignRepository
from rtb.storage.errors import StrategyDesignStateError
from rtb.storage.missions import MissionRepository
from rtb.storage.strategy_designs import StrategyDesignRepository
from rtb.storage.strategy_library import LibrarySupportedInput
from rtb.strategy_library import PublicationMetadata
from rtb.strategy_library.materialization import StrategyMagicBindingRefusedError
from rtb.tester.errors import (
    BacktestError,
    BacktestLaunchError,
    CompileLaunchError,
    ConfigError,
)
from tests.conftest import read_kernel_version


@pytest.mark.parametrize("tool", ["run_smoke", "run_semantic", "freeze_and_mint"])
@pytest.mark.parametrize("field,value", [
    ("tester_timeout_seconds", None), ("tester_timeout_seconds", True),
    ("tester_timeout_seconds", "600"), ("tester_timeout_seconds", float("nan")),
    ("tester_timeout_seconds", float("inf")), ("tester_timeout_seconds", 0),
    ("tester_timeout_seconds", 3601), ("diagnostic_capture_limit_bytes", None),
    ("diagnostic_capture_limit_bytes", True), ("diagnostic_capture_limit_bytes", "10"),
    ("diagnostic_capture_limit_bytes", 1.5), ("diagnostic_capture_limit_bytes", 0),
    ("diagnostic_capture_limit_bytes", 134217729),
    ("tester_timeout_seconds", 10**1000), ("tester_timeout_seconds", {}),
    ("tester_timeout_seconds", []), ("diagnostic_capture_limit_bytes", 10**1000),
    ("diagnostic_capture_limit_bytes", {}), ("diagnostic_capture_limit_bytes", []),
])
def test_runtime_limits_refuse_before_workspace(monkeypatch, tool, field, value):
    def forbidden(*args, **kwargs):
        pytest.fail("invalid policy reached workspace or native boundary")

    monkeypatch.setattr(mcp_verification_module, "_require_bound_design", forbidden)
    definitions = (*mcp_verification_module.build_verify_tool_definitions(object()),
                   *mcp_verification_module.build_mint_tool_definitions(object()))
    definition = next(item for item in definitions if item.tool.name == tool)
    result = json.loads(definition.handler(None, {
        "design_id": "x", "campaign_id": "camp-001",
        "candidate_id": "20261017-eurusd-m15-limits-001", field: value,
    })[0].text)
    assert result["ok"] is False
    assert result["error"] == "ValueError"


@pytest.mark.parametrize("tool", ["run_smoke", "run_semantic", "freeze_and_mint"])
def test_runtime_limit_schema(tool):
    definitions = (*mcp_verification_module.build_verify_tool_definitions(object()),
                   *mcp_verification_module.build_mint_tool_definitions(object()))
    schema = next(item.tool.inputSchema for item in definitions if item.tool.name == tool)
    assert schema["required"] == (
        ["design_id", "campaign_id", "candidate_id"] if tool == "freeze_and_mint"
        else ["design_id"]
    )
    assert schema["properties"]["tester_timeout_seconds"] == {
        "type": "number", "exclusiveMinimum": 0, "maximum": 3600,
    }
    assert schema["properties"]["diagnostic_capture_limit_bytes"] == {
        "type": "integer", "minimum": 1, "maximum": 134217728,
    }


@pytest.mark.parametrize("arguments", [
    {}, {"tester_timeout_seconds": 300.0},
    {"diagnostic_capture_limit_bytes": 8388608},
    {"tester_timeout_seconds": 300, "diagnostic_capture_limit_bytes": 8388608},
])
def test_runtime_limit_defaults_preserve_legacy_path(arguments):
    assert mcp_verification_module._validate_run_limits(arguments).timeout_seconds == 300.0


@pytest.mark.parametrize("arguments", [
    {"tester_timeout_seconds": 600}, {"diagnostic_capture_limit_bytes": 1024},
])
def test_runtime_limits_never_silently_ignore_custom_policy(arguments):
    limits = mcp_verification_module._validate_run_limits(arguments)
    assert limits.timeout_seconds == arguments.get("tester_timeout_seconds", 300.0)
    assert limits.capture_limit_bytes == arguments.get("diagnostic_capture_limit_bytes", 8388608)


_LIMITS = {
    "max_candidates": 1000,
    "max_generations": 1000,
    "max_optimization_passes": 1000,
    "max_campaign_runtime_seconds": 1_000_000,
    "max_parameter_count": 1000,
    "max_strategy_complexity_score": 1000.0,
}

_KERNEL_VERSION = read_kernel_version()

_FULL_RESEARCH_TOOL_NAMES = frozenset(
    {
        "grant_post_mint_validation",
        "read_account",
        "read_history",
        "read_market",
        "compile",
        "backtest",
        "optimize",
        "register_strategy_design",
        "list_project_files",
        "read_project_file",
        "write_project_file",
        "check_prior_attempts",
        "compile_project",
        "run_static_checks",
        "run_smoke",
        "run_semantic",
        "freeze_and_mint",
        "submit_research_request",
        "get_research_request",
        "list_research_requests",
        "advance_research_request",
        "get_unattended_mission_progress",
        "preview_unattended_mission",
        "authorize_unattended_mission",
        "pull_unattended_mission_action",
        "submit_unattended_mission_result",
        "reconcile_unattended_mission",
    }
)

_FIXTURES_DIR = Path(__file__).resolve().parent / "fixtures" / "mql5"


def _read_fixture(name: str) -> str:
    return (_FIXTURES_DIR / name).read_text(encoding="utf-8")


_GOOD_SOURCE = _read_fixture("good.mq5")

_DEFAULT_DIAGNOSTIC_LOG = (
    f"RTB|{_KERNEL_VERSION}|SIGNAL_EVAL|bar_time=2024.01.02 09:45:00;shift=1;signal=none;"
    "own_count=0;max_positions=1;lot=0.00;end=1"
)


def _connected(fake_mt5) -> MT5Connection:
    conn = MT5Connection(api=fake_mt5, cfg=TerminalConnectionConfig(path=None, installed=True))
    conn.connect()
    return conn


class _CallCountingMT5Spy:
    """Wraps a `FakeMT5` double and counts every call actually made
    through it -- duplicated from `test_mcp_server.py`'s own fixture of
    the same name/shape."""

    def __init__(self, target: object) -> None:
        self._target = target
        self.call_count = 0

    def __getattr__(self, name: str) -> object:
        attr = getattr(self._target, name)
        if not callable(attr):
            return attr

        def _counted(*args: object, **kwargs: object) -> object:
            self.call_count += 1
            return attr(*args, **kwargs)

        return _counted


def _terminal_config(mode: Mode, terminal_id: str) -> TerminalConfig:
    return TerminalConfig(
        id=terminal_id, path="C:/MT5/x/terminal64.exe", mode=mode, installed=False
    )


@pytest.fixture
def conn() -> sqlite3.Connection:
    return db.connect(":memory:")


def _make_campaign(
    conn: sqlite3.Connection,
    *,
    campaign_id: str = "camp_mcp_verify",
    created_at_utc: str = "2020-01-01T00:00:00Z",
):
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
        created_at_utc=created_at_utc,
    )


# The campaign every context in this module is BOUND to by default
# (change `mcp-campaign-bound-window`): `freeze_and_mint` now refuses a
# `campaign_id` argument that does not name it. Two literals rather than
# a value threaded from `_make_campaign()`, because every test here opens
# a FRESH in-memory database and, when it relies on this default, creates
# the BOUND campaign FIRST -- so its row id is always 1 even if the test
# goes on to create further campaigns afterward (see
# `TestDesignKeyedToolsRefuseAnotherCampaignsDesign._two_campaigns`, which
# creates a second one while still relying on this default). The public
# id is NOT always the default, though: the two tests that override
# `_make_campaign(campaign_id=...)` for the FIRST campaign pass their own
# `campaign=_bind(campaign)`, which is exactly what this default cannot
# cover.
_BOUND_CAMPAIGN = BoundCampaign(row_id=1, public_id="camp_mcp_verify")


def _bind(campaign: Campaign) -> BoundCampaign:
    """The launcher-side binding, rebuilt from a campaign a test
    actually created -- the same two fields
    `rtb.mcp.__main__._bootstrap()` carries into its contexts."""
    return BoundCampaign(row_id=campaign.id, public_id=campaign.campaign_id)


def _authoring_context(
    conn: sqlite3.Connection, tmp_path: Path, *, campaign: BoundCampaign = _BOUND_CAMPAIGN
) -> AuthoringContext:
    workspace = AuthoringWorkspace(
        conn=conn, workspace_root=tmp_path / "generation", kernel_root=DEFAULT_KERNEL_ROOT
    )
    return AuthoringContext(
        workspace=workspace, now_fn=lambda: "2020-02-01T00:00:00Z", campaign=campaign
    )


def _usage_fn(
    campaign: Campaign, design: StrategyDesign, inputs: CampaignUsageInputs
) -> CampaignUsage:
    del campaign, design
    # Echoes `inputs.generation`/`inputs.complexity_score` (change
    # `campaign-usage-computation`) rather than hardcoding them, matching
    # the production `compute_campaign_usage()` contract.
    return CampaignUsage(
        candidate_count=1,
        generation=inputs.generation,
        optimization_passes=0,
        elapsed_runtime_seconds=1.0,
        parameter_count=1,
        complexity_score=inputs.complexity_score,
    )


def _verification_context(
    conn: sqlite3.Connection,
    tmp_path: Path,
    *,
    compile_fn=None,
    smoke_fn=None,
    diagnostic_fn=None,
    usage_fn=None,
    campaign: BoundCampaign = _BOUND_CAMPAIGN,
    publication_sink=None,
    smoke_evidence_sink=None,
) -> VerificationContext:
    workspace = VerificationWorkspace(
        conn=conn, workspace_root=tmp_path / "generation", kernel_root=DEFAULT_KERNEL_ROOT
    )

    def _default_compile_fn(mq5_path: Path) -> Path:
        ex5_path = mq5_path.with_suffix(".ex5")
        ex5_path.write_bytes(b"fake-compiled-ex5-bytes")
        return ex5_path

    deps = VerificationDeps(
        compile_fn=compile_fn or _default_compile_fn,
        smoke_fn=smoke_fn or (lambda ex5_path, inputs: SmokeReport(passed=True, trades=5)),
        diagnostic_backtest_fn=diagnostic_fn or (lambda ex5_path, inputs: _DEFAULT_DIAGNOSTIC_LOG),
    )
    return VerificationContext(
        workspace=workspace,
        deps=deps,
        now_fn=lambda: "2020-02-02T00:00:00Z",
        usage_fn=usage_fn or _usage_fn,
        campaign=campaign,
        publication_sink=publication_sink,
        smoke_evidence_sink=smoke_evidence_sink,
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


def _design(*, strategy_id: str = "mcp-verify-design-01") -> StrategyDesign:
    return StrategyDesign(
        schema_version=1,
        strategy_id=strategy_id,
        market=MarketSpec(symbol="EURUSD", timeframe="M15"),
        # T4b: the new-registration direction gate refuses an undeclared
        # design, so this fixture declares the direction it already states.
        # BOTH is named from this fixture's OWN text -- its entry is a
        # crossover "above/below the prior bar's value" and its example expects
        # the direction-agnostic "a market order", matching the both-way
        # `good.mq5` source this fixture is registered against -- never as a
        # universal default for every design.
        declared_directions=(Direction.LONG, Direction.SHORT),
        behavior="Moving-average crossover fixture used only by MCP verification tests.",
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


def _structured_design(*, strategy_id: str = "mcp-verify-structured-01") -> StrategyDesign:
    """A design carrying one STRUCTURED `acceptance_example` -- mirrors
    `test_flow_verification.py`'s own `_structured_design()` -- needed
    now that `freeze_and_mint` rejects `SemanticOutcome.NOT_APPLICABLE`
    (audit finding G2.3): a prose-only design's diagnostic evidence can
    never reach `status == "minted"` or any check gated behind a
    successful semantic pass."""
    return StrategyDesign(
        schema_version=1,
        strategy_id=strategy_id,
        market=MarketSpec(symbol="EURUSD", timeframe="M15"),
        # T4b: the new-registration direction gate refuses an undeclared
        # design, so this fixture declares the direction it already states.
        # LONG is named from this fixture's OWN structured example --
        # `expect="opens long"` with `expected_long_signal=True` -- never as a
        # universal default for every design.
        declared_directions=(Direction.LONG,),
        behavior="Moving-average crossover fixture used only by MCP verification tests.",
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


def _verifying_diagnostic_log() -> str:
    """TWO SIGNAL_EVAL records, both matching `_structured_design()`'s
    own condition (`fast_ma == 1.2345`) AND reporting `signal=long` ->
    `SemanticOutcome.VERIFIED`, resting on TWO matching bars.

    UPDATED (change `rtb-flow-earned-ceiling-and-evidence-floor`,
    design.md § "Decision 2 (F2)"): this fixture used to emit a SINGLE
    matching record, which `freeze_and_mint`'s new minting evidence
    floor correctly refuses to mint on. This file keeps its OWN copy of
    this fixture rather than importing `test_flow_verification.py`'s
    (which was bumped to two bars by the same change), so it had to be
    bumped here too -- the drift is pre-existing and deliberate (these
    are MCP-dispatch tests, not flow-verification tests), but it means
    an evidence-floor change touches both copies.

    Every test in this file reaching for this fixture is exercising MCP
    DISPATCH -- that `freeze_and_mint` routes and that campaign
    closed/limit errors map to structured payloads -- never evidence
    quantity, so two matching bars keeps each of them testing what it
    actually tests. The singleton case is covered where it belongs, in
    `test_flow_verification.py`'s own
    `TestFreezeAndMintRequiresNonSingletonEvidence`."""
    return "\n".join(
        (
            f"RTB|{_KERNEL_VERSION}|SIGNAL_EVAL|bar_time=2024.01.02 09:45:00;shift=1;"
            "signal=long;own_count=0;max_positions=1;lot=0.10;fast_ma=1.2345;end=1",
            f"RTB|{_KERNEL_VERSION}|SIGNAL_EVAL|bar_time=2024.01.02 10:00:00;shift=1;"
            "signal=long;own_count=0;max_positions=1;lot=0.10;fast_ma=1.2345;end=1",
        )
    )


def _register_and_author(
    conn: sqlite3.Connection,
    tmp_path: Path,
    *,
    design: StrategyDesign,
    design_id: str,
    campaign: Campaign | None = None,
) -> Campaign:
    if campaign is None:
        campaign = _make_campaign(conn)
    workspace = AuthoringWorkspace(
        conn=conn, workspace_root=tmp_path / "generation", kernel_root=DEFAULT_KERNEL_ROOT
    )
    register_strategy_design(
        workspace,
        design=design,
        design_id=design_id,
        campaign_id=campaign.id,
        created_at_utc="2020-02-01T00:00:00Z",
    )
    write_project_file(
        workspace, design_id=design_id, relpath=f"{design.strategy_id}.mq5", content=_GOOD_SOURCE
    )
    return campaign


def _result_payload(result: list) -> dict[str, object]:
    combined_text = " ".join(item.text for item in result)
    return json.loads(combined_text)


def _research_server(
    fake_mt5, conn: sqlite3.Connection, tmp_path: Path, *, terminal_id: str
) -> RtbMcpServer:
    return RtbMcpServer(
        _terminal_config(Mode.RESEARCH, terminal_id),
        _connected(fake_mt5),
        authoring_context=_authoring_context(conn, tmp_path),
        verification_context=_verification_context(conn, tmp_path),
    )


@pytest.mark.parametrize("tool", ["run_smoke", "run_semantic", "freeze_and_mint"])
@pytest.mark.parametrize("policy", [{}, {"tester_timeout_seconds": 300,
    "diagnostic_capture_limit_bytes": 8388608},
    {"tester_timeout_seconds": 900, "diagnostic_capture_limit_bytes": 134217728},
    {"diagnostic_capture_limit_bytes": 1024}])
def test_configured_runtime_adapter_is_local_and_reserved(
    monkeypatch, conn, tmp_path, tool, policy,
):
    calls = []
    configured = []

    class Adapter:
        def __call__(self, path, inputs):
            calls.append(("original", path, dict(inputs)))
            return "observed"

        def with_limits(self, limits):
            configured.append(limits)

            def run(path, inputs):
                calls.append(("configured", path, dict(inputs)))
                return "observed"
            return run

    adapter = Adapter()
    context = _verification_context(conn, tmp_path, smoke_fn=adapter, diagnostic_fn=adapter)
    monkeypatch.setattr(mcp_verification_module, "_require_bound_design", lambda *_: None)
    monkeypatch.setattr(
        mcp_verification_module, "_require_no_pending_library_reuse", lambda *_: None,
    )
    monkeypatch.setattr(
        mcp_verification_module, "_with_target_owned_magic", lambda ctx, deps, _: deps,
    )
    reservations = []
    monkeypatch.setattr(mcp_verification_module, "_reserve_mission_model1_dispatch",
                        lambda *args, **kwargs: reservations.append(kwargs))
    inputs = {"InpDiagnosticMode": True, "InpPeriod": 12}

    def verify(workspace, deps, **kwargs):
        fn = deps.smoke_fn if tool == "run_smoke" else deps.diagnostic_backtest_fn
        assert fn("fake.ex5", inputs) == "observed"
        return {"status": "ok", "passed": False}

    monkeypatch.setattr(mcp_verification_module,
                        {"run_smoke": "verify_smoke", "run_semantic": "verify_semantic",
                         "freeze_and_mint": "freeze_and_mint"}[tool], verify)
    handler = next(d.handler for d in (
        *mcp_verification_module.build_verify_tool_definitions(context),
        *mcp_verification_module.build_mint_tool_definitions(context),
    ) if d.tool.name == tool)
    result = _result_payload(handler(None, {
        "design_id": "x", **policy,
        **({"campaign_id": context.campaign.public_id,
            "candidate_id": "20261017-eurusd-m15-limits-001"}
           if tool == "freeze_and_mint" else {}),
    }))
    assert result["ok"] is True and result["passed"] is False
    custom = policy.get("tester_timeout_seconds", 300) != 300 or policy.get(
        "diagnostic_capture_limit_bytes", 8388608) != 8388608
    assert calls == [("configured" if custom else "original", "fake.ex5", inputs)]
    assert len(configured) == int(custom)
    if custom:
        assert configured[0].timeout_seconds == policy.get("tester_timeout_seconds", 300.0)
        assert configured[0].capture_limit_bytes == policy.get(
            "diagnostic_capture_limit_bytes", 8388608,
        )
    assert len(reservations) == 1
    assert reservations[0]["limits"].timeout_seconds == policy.get("tester_timeout_seconds", 300)
    assert reservations[0]["limits"].capture_limit_bytes == policy.get(
        "diagnostic_capture_limit_bytes", 8388608,
    )
    assert context.deps.smoke_fn is context.deps.diagnostic_backtest_fn is adapter
    assert inputs == {"InpDiagnosticMode": True, "InpPeriod": 12}


@pytest.mark.parametrize("tool", ["run_smoke", "run_semantic", "freeze_and_mint"])
@pytest.mark.parametrize("capability", ["missing", "not_callable", "bad_return"])
def test_unsupported_runtime_policy_has_no_effects(monkeypatch, conn, tmp_path, tool, capability):
    def adapter(*args):
        pytest.fail("native seam reached")

    if capability != "missing":
        adapter.with_limits = 42 if capability == "not_callable" else lambda limits: None
    context = _verification_context(conn, tmp_path, smoke_fn=adapter, diagnostic_fn=adapter)

    def forbidden(*args, **kwargs):
        pytest.fail("unsupported adapter reached workspace/reservation")

    monkeypatch.setattr(mcp_verification_module, "_require_bound_design", forbidden)
    monkeypatch.setattr(mcp_verification_module, "_reserve_mission_model1_dispatch", forbidden)
    handler = next(d.handler for d in (
        *mcp_verification_module.build_verify_tool_definitions(context),
        *mcp_verification_module.build_mint_tool_definitions(context),
    ) if d.tool.name == tool)
    result = _result_payload(handler(None, {
        "design_id": "x", "tester_timeout_seconds": 600,
        "campaign_id": context.campaign.public_id,
        "candidate_id": "20261017-eurusd-m15-limits-001",
    }))
    assert result["ok"] is False and result["error"] == "ValueError"


@pytest.mark.parametrize("duration", [None, 45.0])
def test_coordinator_forwards_optional_duration_without_changing_clock(conn, duration):
    now = datetime(2098, 1, 1, tzinfo=UTC)
    clocks = []
    calls = []
    coordinator = MissionCoordinator(conn, now_fn=lambda: clocks.append(now) or now)

    class LegacyRepo:
        def reserve_execution_budget(self, mission_id, *, reservation_id, kind,
                                     logical_subject, intent_sha256, now):
            calls.append((mission_id, now))
            return "reserved"

    class DurationRepo:
        def reserve_execution_budget(self, mission_id, **kwargs):
            assert kwargs["minimum_remaining_seconds"] == duration
            calls.append((mission_id, kwargs["now"]))
            return "reserved"

    coordinator._repo = LegacyRepo() if duration is None else DurationRepo()
    kwargs = {} if duration is None else {"minimum_remaining_seconds": duration}
    result = coordinator.reserve_execution_budget(
        "mission", reservation_id="reservation", kind=MissionExecutionBudgetKind.MODEL1,
        logical_subject="subject", intent_sha256="a" * 64, **kwargs,
    )
    assert result.reserved
    assert clocks == [now] and calls == [("mission", now)]
    coordinator.reserve_execution_budget(
        "mission", reservation_id="explicit-now", kind=MissionExecutionBudgetKind.MODEL1,
        logical_subject="subject", intent_sha256="a" * 64, now=now, **kwargs,
    )
    assert clocks == [now]


class TestMissionRuntimeAdmission:
    @staticmethod
    def setup(monkeypatch, conn, tmp_path, tool, *, wall_clock_seconds=60):
        import rtb.mission as mission_module

        design_id = "20260804-eurusd-m15-duration-001"
        campaign = _register_and_author(
            conn, tmp_path, design=_design(strategy_id="duration"), design_id=design_id,
        )
        calls = []

        class Adapter:
            def __call__(self, path, inputs):
                calls.append(dict(inputs))
                return SmokeReport(False, 0) if tool == "run_smoke" else _DEFAULT_DIAGNOSTIC_LOG

            def with_limits(self, limits):
                return self

        adapter = Adapter()
        context = _verification_context(
            conn, tmp_path, campaign=_bind(campaign), smoke_fn=adapter, diagnostic_fn=adapter,
        )
        verify_compile(context.workspace, context.deps, design_id=design_id)
        mission_id = TestMissionBoundAuthoringBudgetContract()._bind_active_mission(
            conn, campaign, model1_dispatches=4, wall_clock_seconds=wall_clock_seconds,
        )
        clock = [datetime(2098, 1, 1, tzinfo=UTC)]
        monkeypatch.setattr(mission_module, "MissionCoordinator",
                            lambda db: MissionCoordinator(db, now_fn=lambda: clock[0]))
        if tool == "freeze_and_mint":
            def mint(workspace, deps, **kwargs):
                deps.diagnostic_backtest_fn("fake.ex5", {})
                return {"status": "ok"}

            monkeypatch.setattr(mcp_verification_module, "freeze_and_mint", mint)
        handler = next(
            d.handler for d in (
                *mcp_verification_module.build_verify_tool_definitions(context),
                *mcp_verification_module.build_mint_tool_definitions(context),
            ) if d.tool.name == tool
        )
        arguments = {"design_id": design_id, "mission_id": mission_id, "idempotency_key": "same"}
        if tool == "freeze_and_mint":
            arguments.update(campaign_id=campaign.campaign_id,
                             candidate_id="20261017-eurusd-m15-limits-001")
        return handler, arguments, calls, clock

    @pytest.mark.parametrize("tool", ["run_smoke", "run_semantic", "freeze_and_mint"])
    @pytest.mark.parametrize("policy", [{}, {"tester_timeout_seconds": 300},
        {"diagnostic_capture_limit_bytes": 1024}, {"tester_timeout_seconds": 60},
        {"tester_timeout_seconds": 900, "diagnostic_capture_limit_bytes": 134217728}])
    def test_duration_forwarded_only_for_changed_timeout(
        self, monkeypatch, conn, tmp_path, tool, policy,
    ):
        handler, arguments, calls, clock = self.setup(
            monkeypatch, conn, tmp_path, tool, wall_clock_seconds=1200,
        )
        observed = []
        original = MissionRepository.reserve_execution_budget

        def reserve(repo, *args, **kwargs):
            observed.append(dict(kwargs))
            return original(repo, *args, **kwargs)

        monkeypatch.setattr(MissionRepository, "reserve_execution_budget", reserve)
        result = _result_payload(handler(None, {**arguments, **policy}))
        assert result["ok"] is True
        assert len(calls) == len(observed) == 1
        if policy.get("tester_timeout_seconds", 300) != 300:
            assert type(observed[0]["minimum_remaining_seconds"]) is float
            assert observed[0]["minimum_remaining_seconds"] == float(
                policy["tester_timeout_seconds"],
            )
        else:
            assert "minimum_remaining_seconds" not in observed[0]
        assert all("tester_timeout_seconds" not in inputs and
                   "diagnostic_capture_limit_bytes" not in inputs for inputs in calls)
        assert conn.execute(
            "SELECT count(*) FROM unattended_mission_budget_reservations"
        ).fetchone() == (1,)

    @pytest.mark.parametrize("tool", ["run_smoke", "run_semantic", "freeze_and_mint"])
    @pytest.mark.parametrize("case", ["wall", "expiry", "legacy_expiry", "elapsed_wall"])
    def test_insufficient_duration_refuses_without_new_capacity(
        self, monkeypatch, conn, tmp_path, tool, case,
    ):
        handler, arguments, calls, clock = self.setup(monkeypatch, conn, tmp_path, tool)
        if case == "legacy_expiry":
            # A separate isolated legacy mission is authorized without execution budgets.
            repository = MissionRepository(conn)
            authorization = MissionAuthorization(
                mission_digest="e" * 64, expires_at_utc="2099-01-01T00:00:00Z",
            )
            legacy = repository.authorize(authorization.mission_digest,
                authorization.model_dump_json(exclude_none=True), authorization.expires_at_utc)
            MissionCoordinator(conn)._create(legacy.mission_id)
            # Exercise the same real coordinator/repository boundary, without rebinding authority.
            with pytest.raises(ValueError, match="expiry"):
                MissionCoordinator(
                    conn, now_fn=lambda: datetime(2098, 12, 31, 23, 59, 50, tzinfo=UTC),
                ).reserve_execution_budget(legacy.mission_id, reservation_id="legacy-duration",
                    kind=MissionExecutionBudgetKind.MODEL1, logical_subject="legacy",
                    intent_sha256="a" * 64, minimum_remaining_seconds=20.0)
            assert conn.execute(
                "SELECT count(*) FROM unattended_mission_budget_reservations"
            ).fetchone() == (0,)
        else:
            if case == "expiry":
                clock[0] = datetime(2098, 12, 31, 23, 59, 50, tzinfo=UTC)
            if case == "elapsed_wall":
                first = _result_payload(handler(None, arguments))
                assert first["ok"] is True
                clock[0] += timedelta(seconds=50)
                arguments = {**arguments, "idempotency_key": "second"}
            before = conn.execute(
                "SELECT * FROM unattended_mission_budget_reservations"
            ).fetchall()
            count = len(calls)
            timeout = 20 if case == "elapsed_wall" else 61
            result = _result_payload(handler(None, {
                **arguments, "tester_timeout_seconds": timeout,
            }))
            assert result["ok"] is False and result["error"] == "ValueError"
            assert len(calls) == count
            assert conn.execute(
                "SELECT * FROM unattended_mission_budget_reservations"
            ).fetchall() == before
        assert len(calls) == (1 if case == "elapsed_wall" else 0)

    @pytest.mark.parametrize("tool", ["run_smoke", "run_semantic", "freeze_and_mint"])
    @pytest.mark.parametrize("first,second", [({}, {"tester_timeout_seconds": 50}),
        ({"tester_timeout_seconds": 50}, {}),
        ({"tester_timeout_seconds": 50}, {"tester_timeout_seconds": 40})])
    def test_changed_limits_never_replay_external_dispatch(
        self, monkeypatch, conn, tmp_path, tool, first, second,
    ):
        handler, arguments, calls, clock = self.setup(monkeypatch, conn, tmp_path, tool)
        assert _result_payload(handler(None, {**arguments, **first}))["ok"] is True
        rows = conn.execute("SELECT * FROM unattended_mission_budget_reservations").fetchall()
        assert len(rows) == len(calls) == 1
        replay = _result_payload(handler(None, {**arguments, **second}))
        # A durable semantic cache may answer without entering the reservation seam.
        assert replay["ok"] is True or replay["error"] == "ValueError"
        assert len(calls) == 1
        assert conn.execute(
            "SELECT * FROM unattended_mission_budget_reservations"
        ).fetchall() == rows
        assert "tester_timeout_seconds" not in replay
        assert "diagnostic_capture_limit_bytes" not in replay


class TestMissionBoundAuthoringBudgetContract:
    def _bind_active_mission(
        self, conn: sqlite3.Connection, campaign: Campaign, *, model1_dispatches: int,
        wall_clock_seconds: int = 60,
    ) -> str:
        authorization = MissionAuthorization(
            mission_digest="f" * 64,
            expires_at_utc="2099-01-01T00:00:00Z",
            execution_budget=MissionExecutionBudgetLimits(
                model1_dispatches=model1_dispatches, wall_clock_seconds=wall_clock_seconds
            ),
        )
        repository = MissionRepository(conn)
        mission = repository.authorize(
            authorization.mission_digest,
            authorization.model_dump_json(exclude_none=True),
            authorization.expires_at_utc,
        )
        MissionCoordinator(conn)._create(mission.mission_id)
        cursor = conn.execute(
            "INSERT INTO research_requests("
            "request_id,campaign_id,original_instruction,instruction_sha256,normalized_request_json,"
            "assumptions_json,ambiguities_json,provider_metadata_json,execution_mode,stage,"
            "created_at_utc,updated_at_utc) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                f"request-{campaign.id}", campaign.id, "test", "a" * 64, "{}", "[]", "[]", "{}",
                "AUTOMATIC", "READY_FOR_AUTHORING", "2020-01-01T00:00:00Z", "2020-01-01T00:00:00Z",
            ),
        )
        repository.bind_authorization(mission.mission_id, campaign.id, cursor.lastrowid)
        return mission.mission_id

    def test_tester_backtest_tools_accept_mission_reservation_identity(self) -> None:
        tools = {
            definition.tool.name: definition.tool
            for definition in (
                *mcp_verification_module.build_verify_tool_definitions(
                    lambda: pytest.fail("handler must not be invoked")
                ),
                *mcp_verification_module.build_mint_tool_definitions(
                    lambda: pytest.fail("handler must not be invoked")
                ),
            )
        }
        for name in ("run_smoke", "run_semantic", "freeze_and_mint"):
            properties = tools[name].inputSchema["properties"]
            assert "mission_id" in properties
            assert "idempotency_key" in properties

    @pytest.mark.parametrize("diagnostic", [False, True])
    def test_smoke_exact_reservation_replay_refuses_before_a_second_dispatch(
        self, conn: sqlite3.Connection, tmp_path: Path, diagnostic: bool
    ) -> None:
        design_id = "20260804-eurusd-m15-mission-smoke-001"
        campaign = _register_and_author(
            conn, tmp_path, design=_design(strategy_id="mission-smoke"), design_id=design_id
        )
        calls: list[str] = []

        def smoke(_path, inputs):
            assert inputs["InpDiagnosticMode"] is diagnostic
            calls.append("smoke")
            return SmokeReport(passed=False, trades=0,
                               diagnostics={"status": "captured", "record_count": 2})

        context = _verification_context(
            conn, tmp_path, campaign=_bind(campaign), smoke_fn=smoke,
        )
        mcp_verification_module.verify_compile(context.workspace, context.deps, design_id=design_id)
        mission_id = self._bind_active_mission(conn, campaign, model1_dispatches=1)
        handler = dict(
            (item.tool.name, item.handler)
            for item in mcp_verification_module.build_verify_tool_definitions(context)
        )["run_smoke"]
        arguments = {"design_id": design_id, "mission_id": mission_id, "idempotency_key": "smoke-1"}
        for invalid in (None, 0, 1, "true"):
            refused = _result_payload(handler(None, {**arguments, "smoke_diagnostics": invalid}))
            assert refused["error"] == "ValueError"
        assert calls == []
        arguments["smoke_diagnostics"] = diagnostic
        first = _result_payload(handler(None, arguments))
        assert first["ok"] is True and first["passed"] is False and first["trades"] == 0
        if diagnostic:
            assert first["diagnostics"]["record_count"] == 2
        else:
            assert "diagnostics" not in first
        arguments["smoke_diagnostics"] = not diagnostic
        replay = _result_payload(handler(None, arguments))
        assert replay["status"] == "error"
        assert replay["error"] == "ValueError"
        assert calls == ["smoke"]
        assert conn.execute(
            "SELECT count(*) FROM unattended_mission_budget_reservations"
        ).fetchone() == (1,)

    def test_bound_campaign_refuses_missing_or_mismatched_identity_before_dispatch(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        design_id = "20260804-eurusd-m15-mission-refusal-001"
        campaign = _register_and_author(
            conn, tmp_path, design=_design(strategy_id="mission-refusal"), design_id=design_id
        )
        calls: list[str] = []
        context = _verification_context(
            conn,
            tmp_path,
            campaign=_bind(campaign),
            diagnostic_fn=lambda *_args: calls.append("semantic") or _DEFAULT_DIAGNOSTIC_LOG,
        )
        mcp_verification_module.verify_compile(context.workspace, context.deps, design_id=design_id)
        self._bind_active_mission(conn, campaign, model1_dispatches=1)
        handler = dict(
            (item.tool.name, item.handler)
            for item in mcp_verification_module.build_verify_tool_definitions(context)
        )["run_semantic"]
        missing = _result_payload(handler(None, {"design_id": design_id}))
        mismatch = _result_payload(handler(None, {
            "design_id": design_id, "mission_id": "mission-other", "idempotency_key": "semantic-1"
        }))
        assert missing["status"] == mismatch["status"] == "error"
        assert calls == []
        assert conn.execute(
            "SELECT count(*) FROM unattended_mission_budget_reservations"
        ).fetchone() == (0,)

    @pytest.mark.parametrize("tool", ["run_smoke", "run_semantic"])
    def test_compiled_artifact_preflight_refusal_spends_no_model1_budget(
        self, conn: sqlite3.Connection, tmp_path: Path, tool: str
    ) -> None:
        design_id = "20260804-eurusd-m15-mission-preflight-001"
        campaign = _register_and_author(
            conn, tmp_path, design=_design(strategy_id="mission-preflight"), design_id=design_id
        )
        external_calls: list[str] = []
        context = _verification_context(
            conn,
            tmp_path,
            campaign=_bind(campaign),
            smoke_fn=(lambda *_args: external_calls.append("smoke") or SmokeReport(True, 1)),
            diagnostic_fn=(
                lambda *_args: external_calls.append("diagnostic") or _DEFAULT_DIAGNOSTIC_LOG
            ),
        )
        mission_id = self._bind_active_mission(conn, campaign, model1_dispatches=1)
        handler = dict(
            (item.tool.name, item.handler)
            for item in mcp_verification_module.build_verify_tool_definitions(context)
        )[tool]

        payload = _result_payload(handler(None, {
            "design_id": design_id,
            "mission_id": mission_id,
            "idempotency_key": f"{tool}-preflight",
        }))

        assert payload["status"] == "error"
        assert external_calls == []
        assert conn.execute(
            "SELECT count(*) FROM unattended_mission_budget_reservations"
        ).fetchone() == (0,)

    def test_semantic_reserves_before_its_diagnostic_backtest_seam(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        design_id = "20260804-eurusd-m15-mission-semantic-001"
        campaign = _register_and_author(
            conn, tmp_path, design=_design(strategy_id="mission-semantic"), design_id=design_id
        )
        diagnostic_calls: list[str] = []
        context = _verification_context(
            conn,
            tmp_path,
            campaign=_bind(campaign),
            diagnostic_fn=(
                lambda *_args: diagnostic_calls.append("diagnostic") or _DEFAULT_DIAGNOSTIC_LOG
            ),
        )
        verify_compile(context.workspace, context.deps, design_id=design_id)
        mission_id = self._bind_active_mission(conn, campaign, model1_dispatches=1)
        handler = dict(
            (item.tool.name, item.handler)
            for item in mcp_verification_module.build_verify_tool_definitions(context)
        )["run_semantic"]

        payload = _result_payload(handler(None, {
            "design_id": design_id, "mission_id": mission_id, "idempotency_key": "semantic-1"
        }))

        assert payload["ok"] is True
        assert diagnostic_calls == ["diagnostic"]
        assert conn.execute(
            "SELECT kind FROM unattended_mission_budget_reservations"
        ).fetchone() == ("MODEL1",)

    def test_freeze_and_mint_reserves_before_its_diagnostic_backtest_seam(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        design_id = "20260804-eurusd-m15-mission-freeze-001"
        campaign = _register_and_author(
            conn,
            tmp_path,
            design=_structured_design(strategy_id="mission-freeze"),
            design_id=design_id,
        )
        diagnostic_calls: list[str] = []
        context = _verification_context(
            conn,
            tmp_path,
            campaign=_bind(campaign),
            diagnostic_fn=(
                lambda *_args: diagnostic_calls.append("diagnostic") or _verifying_diagnostic_log()
            ),
        )
        verify_compile(context.workspace, context.deps, design_id=design_id)
        mission_id = self._bind_active_mission(conn, campaign, model1_dispatches=1)
        handler = dict(
            (item.tool.name, item.handler)
            for item in mcp_verification_module.build_mint_tool_definitions(context)
        )["freeze_and_mint"]

        payload = _result_payload(handler(None, {
            "design_id": design_id,
            "campaign_id": campaign.campaign_id,
            "candidate_id": "20260804-eurusd-m15-mission-freeze-001",
            "mission_id": mission_id,
            "idempotency_key": "freeze-1",
            "generation": 1,
            "complexity_score": 1.0,
        }))

        assert payload["status"] == "minted"
        assert diagnostic_calls == ["diagnostic"]
        assert conn.execute(
            "SELECT kind FROM unattended_mission_budget_reservations"
        ).fetchone() == ("MODEL1",)

    def test_driver_and_distinct_authoring_tools_share_one_model1_ledger(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        design_id = "20260804-eurusd-m15-mission-shared-ledger-001"
        campaign = _register_and_author(
            conn, tmp_path, design=_design(strategy_id="mission-shared-ledger"), design_id=design_id
        )
        smoke_calls: list[str] = []
        diagnostic_calls: list[str] = []
        context = _verification_context(
            conn,
            tmp_path,
            campaign=_bind(campaign),
            smoke_fn=(
                lambda *_args: smoke_calls.append("smoke") or SmokeReport(passed=True, trades=5)
            ),
            diagnostic_fn=(
                lambda *_args: diagnostic_calls.append("semantic") or _DEFAULT_DIAGNOSTIC_LOG
            ),
        )
        verify_compile(context.workspace, context.deps, design_id=design_id)
        mission_id = self._bind_active_mission(conn, campaign, model1_dispatches=3)
        MissionCoordinator(conn).reserve_execution_budget(
            mission_id,
            reservation_id="driver-model1-1",
            kind=MissionExecutionBudgetKind.MODEL1,
            logical_subject="driver smoke",
            intent_sha256="b" * 64,
        )
        handlers = {
            item.tool.name: item.handler
            for item in mcp_verification_module.build_verify_tool_definitions(context)
        }

        assert _result_payload(handlers["run_smoke"](None, {
            "design_id": design_id,
            "mission_id": mission_id,
            "idempotency_key": "smoke-1",
        }))["ok"] is True
        assert _result_payload(handlers["run_semantic"](None, {
            "design_id": design_id,
            "mission_id": mission_id,
            "idempotency_key": "semantic-1",
        }))["ok"] is True
        exhausted = _result_payload(handlers["run_smoke"](None, {
            "design_id": design_id,
            "mission_id": mission_id,
            "idempotency_key": "smoke-2",
        }))

        assert exhausted["error"] == "ValueError"
        assert smoke_calls == ["smoke"]
        assert diagnostic_calls == ["semantic"]
        assert conn.execute(
            "SELECT count(*) FROM unattended_mission_budget_reservations WHERE kind='MODEL1'"
        ).fetchone() == (3,)

    def test_mcp_handler_reservation_survives_restart(
        self, tmp_path: Path
    ) -> None:
        path = tmp_path / "mission-mcp-restart.db"
        first = db.connect(path)
        design_id = "20260804-eurusd-m15-mission-restart-001"
        campaign = _register_and_author(
            first, tmp_path, design=_design(strategy_id="mission-restart"), design_id=design_id
        )
        first_context = _verification_context(first, tmp_path, campaign=_bind(campaign))
        verify_compile(first_context.workspace, first_context.deps, design_id=design_id)
        mission_id = self._bind_active_mission(first, campaign, model1_dispatches=1)
        first_handler = dict(
            (item.tool.name, item.handler)
            for item in mcp_verification_module.build_verify_tool_definitions(first_context)
        )["run_smoke"]
        assert _result_payload(first_handler(None, {
            "design_id": design_id,
            "mission_id": mission_id,
            "idempotency_key": "before-restart",
        }))["ok"] is True
        first.close()

        reopened = db.connect(path)
        try:
            restored_campaign = CampaignRepository(reopened).get(campaign.campaign_id)
            restored_context = _verification_context(
                reopened, tmp_path, campaign=_bind(restored_campaign)
            )
            restored_handler = dict(
                (item.tool.name, item.handler)
                for item in mcp_verification_module.build_verify_tool_definitions(restored_context)
            )["run_smoke"]
            payload = _result_payload(restored_handler(None, {
                "design_id": design_id,
                "mission_id": mission_id,
                "idempotency_key": "after-restart",
            }))
            assert payload["error"] == "ValueError"
            assert reopened.execute(
                "SELECT count(*) FROM unattended_mission_budget_reservations"
            ).fetchone() == (1,)
        finally:
            reopened.close()

    def test_concurrent_handlers_admit_only_available_reservations_before_dispatch(
        self, tmp_path: Path
    ) -> None:
        path = tmp_path / "mission-mcp-concurrency.db"
        setup = db.connect(path)
        design_id = "20260804-eurusd-m15-mission-concurrency-001"
        campaign = _register_and_author(
            setup, tmp_path, design=_design(strategy_id="mission-concurrency"), design_id=design_id
        )
        context = _verification_context(setup, tmp_path, campaign=_bind(campaign))
        verify_compile(context.workspace, context.deps, design_id=design_id)
        mission_id = self._bind_active_mission(setup, campaign, model1_dispatches=1)
        setup.close()

        def invoke(idempotency_key: str) -> tuple[bool, int]:
            worker = db.connect(path)
            try:
                restored = CampaignRepository(worker).get(campaign.campaign_id)
                calls: list[str] = []
                worker_context = _verification_context(
                    worker,
                    tmp_path,
                    campaign=_bind(restored),
                    smoke_fn=(
                        lambda *_args: calls.append(idempotency_key)
                        or SmokeReport(passed=True, trades=5)
                    ),
                )
                handler = dict(
                    (item.tool.name, item.handler)
                    for item in mcp_verification_module.build_verify_tool_definitions(
                        worker_context
                    )
                )["run_smoke"]
                payload = _result_payload(handler(None, {
                    "design_id": design_id,
                    "mission_id": mission_id,
                    "idempotency_key": idempotency_key,
                }))
                return payload["ok"] is True, len(calls)
            finally:
                worker.close()

        with ThreadPoolExecutor(max_workers=2) as pool:
            outcomes = list(pool.map(invoke, ("concurrent-1", "concurrent-2")))

        assert sum(admitted for admitted, _calls in outcomes) == 1
        assert sum(calls for _admitted, calls in outcomes) == 1

    def test_changed_artifact_identity_conflicts_for_reused_idempotency_before_dispatch(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        design_id = "20260804-eurusd-m15-mission-identity-001"
        campaign = _register_and_author(
            conn, tmp_path, design=_design(strategy_id="mission-identity"), design_id=design_id
        )
        smoke_calls: list[str] = []
        context = _verification_context(
            conn,
            tmp_path,
            campaign=_bind(campaign),
            smoke_fn=(
                lambda *_args: smoke_calls.append("smoke") or SmokeReport(passed=True, trades=5)
            ),
        )
        verify_compile(context.workspace, context.deps, design_id=design_id)
        mission_id = self._bind_active_mission(conn, campaign, model1_dispatches=2)
        handler = dict(
            (item.tool.name, item.handler)
            for item in mcp_verification_module.build_verify_tool_definitions(context)
        )["run_smoke"]
        arguments = {
            "design_id": design_id,
            "mission_id": mission_id,
            "idempotency_key": "same-key",
        }
        assert _result_payload(handler(None, arguments))["ok"] is True

        authoring = _authoring_context(conn, tmp_path, campaign=_bind(campaign)).workspace
        write_project_file(
            authoring,
            design_id=design_id,
            relpath="mission-identity.mq5",
            content=_GOOD_SOURCE + "\n// changed\n",
        )
        verify_compile(context.workspace, context.deps, design_id=design_id)
        payload = _result_payload(handler(None, arguments))

        assert payload["error"] == "ValueError"
        assert smoke_calls == ["smoke"]
        assert conn.execute(
            "SELECT count(*) FROM unattended_mission_budget_reservations"
        ).fetchone() == (1,)


class TestResearchServerRegistersVerifyAndMintTools:
    def test_research_server_with_both_contexts_registers_exactly_the_full_tool_set(
        self, fake_mt5, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        cfg = _terminal_config(Mode.RESEARCH, "research_verify_01")
        actx = _authoring_context(conn, tmp_path)
        vctx = _verification_context(conn, tmp_path)

        server = RtbMcpServer(
            cfg, _connected(fake_mt5), authoring_context=actx, verification_context=vctx
        )

        workflow_tool_names = frozenset(
            definition.tool.name for definition in build_research_workflow_tool_definitions(None)
        )
        assert server.tool_names == _FULL_RESEARCH_TOOL_NAMES | workflow_tool_names


class TestFailClosedWithoutVerificationContext:
    def test_research_server_granted_verify_strategy_without_verification_context_raises(
        self, fake_mt5, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        cfg = _terminal_config(Mode.RESEARCH, "research_verify_02")
        actx = _authoring_context(conn, tmp_path)

        with pytest.raises(VerificationContextMissingError, match="research_verify_02"):
            RtbMcpServer(cfg, _connected(fake_mt5), authoring_context=actx)


class TestAuditReadonlyNeverRegistersVerifyOrMintTools:
    def test_audit_readonly_server_without_any_context_has_no_verify_or_mint_tool(
        self, fake_mt5
    ) -> None:
        cfg = _terminal_config(Mode.AUDIT_READONLY, "darwinex_demo")

        server = RtbMcpServer(cfg, _connected(fake_mt5))

        assert server.tool_names == {"read_account", "read_history", "read_market"}

    def test_audit_readonly_server_with_verification_context_still_has_no_verify_or_mint_tool(
        self, fake_mt5, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        cfg = _terminal_config(Mode.AUDIT_READONLY, "darwinex_real")
        vctx = _verification_context(conn, tmp_path)

        server = RtbMcpServer(cfg, _connected(fake_mt5), verification_context=vctx)

        assert server.tool_names == {"read_account", "read_history", "read_market"}
        for verify_tool_name in (
            "compile_project",
            "run_static_checks",
            "run_smoke",
            "run_semantic",
            "freeze_and_mint",
        ):
            assert verify_tool_name not in server.tool_names


class TestDispatchRoutesToFlowVerification:
    def test_run_static_checks_routes_to_flow_verification_and_returns_pass(
        self, fake_mt5, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        design = _design(strategy_id="mcp-static-happy-01")
        _register_and_author(conn, tmp_path, design=design,
            design_id="20260804-design-mcp-static-happy-01")
        cfg = _terminal_config(Mode.RESEARCH, "research_verify_03")
        actx = _authoring_context(conn, tmp_path)
        vctx = _verification_context(conn, tmp_path)
        server = RtbMcpServer(
            cfg, _connected(fake_mt5), authoring_context=actx, verification_context=vctx
        )

        result = _result_payload(
            server.dispatch("run_static_checks",
                {"design_id": "20260804-design-mcp-static-happy-01"})
        )

        assert result["passed"] is True

    def test_compile_project_then_run_smoke_round_trip(
        self, fake_mt5, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        design = _design(strategy_id="mcp-compile-smoke-01")
        _register_and_author(conn, tmp_path, design=design,
            design_id="20260804-design-mcp-compile-smoke-01")
        cfg = _terminal_config(Mode.RESEARCH, "research_verify_04")
        actx = _authoring_context(conn, tmp_path)
        vctx = _verification_context(conn, tmp_path)
        server = RtbMcpServer(
            cfg, _connected(fake_mt5), authoring_context=actx, verification_context=vctx
        )

        compile_result = _result_payload(
            server.dispatch("compile_project",
                {"design_id": "20260804-design-mcp-compile-smoke-01"})
        )
        assert compile_result["ok"] is True

        smoke_result = _result_payload(
            server.dispatch("run_smoke", {"design_id": "20260804-design-mcp-compile-smoke-01"})
        )
        assert smoke_result["passed"] is True

    def test_missing_design_id_yields_mapped_error_result_not_a_raw_exception(
        self, fake_mt5, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        cfg = _terminal_config(Mode.RESEARCH, "research_verify_05")
        actx = _authoring_context(conn, tmp_path)
        vctx = _verification_context(conn, tmp_path)
        server = RtbMcpServer(
            cfg, _connected(fake_mt5), authoring_context=actx, verification_context=vctx
        )

        result = server.dispatch("run_static_checks",
            {"design_id": "20260804-design-never-registered"})

        payload = _result_payload(result)
        assert payload["status"] == "error"
        assert payload["error"] == "DesignNotFoundError"

    def test_dispatch_freeze_and_mint_success_yields_minted_status(
        self, fake_mt5, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        # G2.3: `freeze_and_mint` now REJECTS `SemanticOutcome.
        # NOT_APPLICABLE`, so a genuine minting-success test needs a
        # STRUCTURED design plus a diagnostic log that actually VERIFIES
        # it.
        design = _structured_design(strategy_id="mcp-freeze-success-01")
        campaign = _register_and_author(
            conn, tmp_path, design=design, design_id="20260804-design-mcp-freeze-success-01"
        )
        cfg = _terminal_config(Mode.RESEARCH, "research_verify_06")
        actx = _authoring_context(conn, tmp_path)
        vctx = _verification_context(
            conn, tmp_path, diagnostic_fn=lambda ex5_path, inputs: _verifying_diagnostic_log()
        )
        server = RtbMcpServer(
            cfg, _connected(fake_mt5), authoring_context=actx, verification_context=vctx
        )

        compile_result = _result_payload(
            server.dispatch("compile_project",
                {"design_id": "20260804-design-mcp-freeze-success-01"})
        )
        assert compile_result["ok"] is True

        freeze_result = _result_payload(
            server.dispatch(
                "freeze_and_mint",
                {
                    "design_id": "20260804-design-mcp-freeze-success-01",
                    "campaign_id": campaign.campaign_id,
                    "candidate_id": "20260804-cand-mcp-freeze-success-01",
                    "generation": 1,
                    "complexity_score": 1.0,
                },
            )
        )

        assert freeze_result["status"] == "minted"
        assert freeze_result["candidate_state"] == "GENERATED"
        # `ok` (change `outcome-and-payload-ergonomics`): "minted" is an
        # affirmative status -- a candidate now exists. Pinned on a REAL
        # dispatched payload, alongside `compile_project`'s own
        # pre-existing `ok` above, which `with_ok()` leaves untouched.
        assert freeze_result["ok"] is True

    def test_dispatch_freeze_and_mint_rejection_yields_structured_result_not_raw_exception(
        self, fake_mt5, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        design = _design(strategy_id="mcp-freeze-reject-01")
        campaign = _register_and_author(
            conn, tmp_path, design=design, design_id="20260804-design-mcp-freeze-reject-01"
        )
        cfg = _terminal_config(Mode.RESEARCH, "research_verify_07")
        actx = _authoring_context(conn, tmp_path)
        vctx = _verification_context(conn, tmp_path)
        server = RtbMcpServer(
            cfg, _connected(fake_mt5), authoring_context=actx, verification_context=vctx
        )

        # No compile_project call yet -- the compiled artifact is
        # missing, mapped to a structured error result, never a raw
        # exception crossing the tool boundary.
        result = server.dispatch(
            "freeze_and_mint",
            {
                "design_id": "20260804-design-mcp-freeze-reject-01",
                "campaign_id": campaign.campaign_id,
                "candidate_id": "20260804-cand-mcp-freeze-reject-01",
                "generation": 1,
                "complexity_score": 1.0,
            },
        )

        payload = _result_payload(result)
        assert payload["status"] == "error"
        assert payload["error"] == "CompiledArtifactMissingError"


class TestDispatchFreezeAndMintMapsCampaignAndStorageErrors:
    """CRITICAL 1 (fix round): `freeze_and_mint` -> `mint_generated_
    candidate` (Slice 4a) can raise `rtb.campaign.errors.CampaignError`/
    `rtb.storage.errors.StorageError` subclasses -- none of which subclass
    `FlowError` -- on a reachable path (a closed/rejected campaign, or one
    already at its limits). The MCP handler must map these to a
    structured `{"status":"error", ...}` result, never let a raw
    exception cross the tool boundary."""

    def test_freeze_against_closed_campaign_yields_structured_campaign_closed_error(
        self, fake_mt5, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        # G2.3: the semantic gate must PASS (structured design +
        # verifying log) to reach the campaign-state check under test --
        # a prose-only design's `NOT_APPLICABLE` result is now rejected
        # at the semantic stage first.
        design = _structured_design(strategy_id="mcp-freeze-campaign-closed-01")
        campaign = _register_and_author(
            conn, tmp_path, design=design, design_id="20260804-design-mcp-freeze-campaign-closed-01"
        )
        cfg = _terminal_config(Mode.RESEARCH, "research_verify_09")
        actx = _authoring_context(conn, tmp_path)
        vctx = _verification_context(
            conn, tmp_path, diagnostic_fn=lambda ex5_path, inputs: _verifying_diagnostic_log()
        )
        server = RtbMcpServer(
            cfg, _connected(fake_mt5), authoring_context=actx, verification_context=vctx
        )

        compile_result = _result_payload(
            server.dispatch(
                "compile_project", {"design_id": "20260804-design-mcp-freeze-campaign-closed-01"}
            )
        )
        assert compile_result["ok"] is True

        conn.execute(
            "UPDATE campaigns SET state = 'CAMPAIGN_REJECTED' WHERE id = ?", (campaign.id,)
        )
        conn.commit()
        before_candidates = conn.execute("SELECT COUNT(*) FROM candidates").fetchone()[0]

        result = server.dispatch(
            "freeze_and_mint",
            {
                "design_id": "20260804-design-mcp-freeze-campaign-closed-01",
                "campaign_id": campaign.campaign_id,
                "candidate_id": "20260804-cand-mcp-freeze-campaign-closed-01",
                "generation": 1,
                "complexity_score": 1.0,
            },
        )

        payload = _result_payload(result)
        assert payload["status"] == "error"
        assert payload["error"] == "CampaignClosedError"

        design_record = StrategyDesignRepository(conn).get(
            "20260804-design-mcp-freeze-campaign-closed-01"
        )
        assert design_record.status == "DRAFTED"
        after_candidates = conn.execute("SELECT COUNT(*) FROM candidates").fetchone()[0]
        assert after_candidates == before_candidates

    def test_freeze_over_limit_campaign_yields_structured_campaign_limit_exceeded_error(
        self, fake_mt5, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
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

        # G2.3: same reasoning as `test_freeze_against_closed_campaign_
        # yields_structured_campaign_closed_error` above -- the semantic
        # gate must PASS to reach the usage/limit check under test.
        design = _structured_design(strategy_id="mcp-freeze-limit-exceeded-01")
        campaign = _register_and_author(
            conn, tmp_path, design=design, design_id="20260804-design-mcp-freeze-limit-exceeded-01"
        )
        cfg = _terminal_config(Mode.RESEARCH, "research_verify_10")
        actx = _authoring_context(conn, tmp_path)
        vctx = _verification_context(
            conn,
            tmp_path,
            usage_fn=_over_limit_usage_fn,
            diagnostic_fn=lambda ex5_path, inputs: _verifying_diagnostic_log(),
        )
        server = RtbMcpServer(
            cfg, _connected(fake_mt5), authoring_context=actx, verification_context=vctx
        )

        compile_result = _result_payload(
            server.dispatch("compile_project",
                {"design_id": "20260804-design-mcp-freeze-limit-exceeded-01"})
        )
        assert compile_result["ok"] is True

        before_candidates = conn.execute("SELECT COUNT(*) FROM candidates").fetchone()[0]

        result = server.dispatch(
            "freeze_and_mint",
            {
                "design_id": "20260804-design-mcp-freeze-limit-exceeded-01",
                "campaign_id": campaign.campaign_id,
                "candidate_id": "20260804-cand-mcp-freeze-limit-exceeded-01",
                # Matches the over-limit usage the fake reports: the mint
                # now refuses a usage that does not describe the
                # candidate BEFORE the limit check, so an inconsistent
                # pair would surface as CampaignUsageMismatchError
                # instead of the limit rejection under test here.
                "generation": 99_999,
                "complexity_score": 1.0,
            },
        )

        payload = _result_payload(result)
        assert payload["status"] == "error"
        assert payload["error"] == "CampaignLimitExceededError"

        design_record = StrategyDesignRepository(conn).get(
            "20260804-design-mcp-freeze-limit-exceeded-01"
        )
        assert design_record.status == "DRAFTED"
        after_candidates = conn.execute("SELECT COUNT(*) FROM candidates").fetchone()[0]
        assert after_candidates == before_candidates

    def test_freeze_with_now_utc_before_created_at_utc_yields_structured_ordering_error(
        self, fake_mt5, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        """Change `campaign-usage-computation`, task 8.1: dispatches
        `freeze_and_mint` through the REAL `mcp/verification.py` handler
        -- not by calling `rtb.campaign.usage` directly -- against a
        campaign whose `created_at_utc` is AFTER the injected `now_utc`
        (`_verification_context`'s fixed `now_fn`), forcing
        `CampaignRuntimeOrderingError`. Asserts the structured envelope
        rides the existing `except (CampaignError, StorageError)` clause
        inside `rtb.mcp.verification._make_freeze_and_mint_handler` and
        that no bare `ValueError`/`KeyError` traceback escapes the
        dispatch call."""
        design = _structured_design(strategy_id="mcp-freeze-runtime-ordering-01")
        # `_verification_context`'s now_fn is fixed "2020-02-02T00:00:00Z"
        # -- a campaign created_at_utc strictly AFTER that forces a
        # negative elapsed_runtime_seconds.
        campaign = _make_campaign(
            conn, campaign_id="camp_runtime_ordering", created_at_utc="2030-01-01T00:00:00Z"
        )
        campaign = _register_and_author(
            conn,
            tmp_path,
            design=design,
            design_id="20260804-design-mcp-freeze-runtime-ordering-01",
            campaign=campaign,
        )
        cfg = _terminal_config(Mode.RESEARCH, "research_verify_runtime_ordering")
        actx = _authoring_context(conn, tmp_path)
        vctx = _verification_context(
            conn,
            tmp_path,
            usage_fn=make_usage_fn(conn),
            diagnostic_fn=lambda ex5_path, inputs: _verifying_diagnostic_log(),
            # This test overrides `_make_campaign(campaign_id=...)`, so
            # `_BOUND_CAMPAIGN`'s default public id would not match.
            campaign=_bind(campaign),
        )
        server = RtbMcpServer(
            cfg, _connected(fake_mt5), authoring_context=actx, verification_context=vctx
        )

        compile_result = _result_payload(
            server.dispatch(
                "compile_project", {"design_id": "20260804-design-mcp-freeze-runtime-ordering-01"}
            )
        )
        assert compile_result["ok"] is True

        result = server.dispatch(
            "freeze_and_mint",
            {
                "design_id": "20260804-design-mcp-freeze-runtime-ordering-01",
                "campaign_id": campaign.campaign_id,
                "candidate_id": "20260804-cand-mcp-freeze-runtime-ordering-01",
                "generation": 1,
                "complexity_score": 1.0,
            },
        )

        payload = _result_payload(result)
        assert payload["status"] == "error"
        assert payload["error"] == "CampaignRuntimeOrderingError"

    def test_freeze_with_unparseable_created_at_utc_yields_structured_computation_error(
        self, fake_mt5, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        """Change `campaign-usage-computation`, task 8.2: an unparseable
        stored `created_at_utc` surfaces through the SAME envelope shape
        as the ordering error, with `error ==
        "CampaignUsageComputationError"`, never mislabelled by
        `_missing_argument_result` as a missing-argument `KeyError`."""
        design = _structured_design(strategy_id="mcp-freeze-unparseable-created-01")
        campaign = _make_campaign(
            conn, campaign_id="camp_unparseable_created", created_at_utc="not-a-timestamp"
        )
        campaign = _register_and_author(
            conn,
            tmp_path,
            design=design,
            design_id="20260804-design-mcp-freeze-unparseable-created-01",
            campaign=campaign,
        )
        cfg = _terminal_config(Mode.RESEARCH, "research_verify_unparseable_created")
        actx = _authoring_context(conn, tmp_path)
        vctx = _verification_context(
            conn,
            tmp_path,
            usage_fn=make_usage_fn(conn),
            diagnostic_fn=lambda ex5_path, inputs: _verifying_diagnostic_log(),
            # This test overrides `_make_campaign(campaign_id=...)`, so
            # `_BOUND_CAMPAIGN`'s default public id would not match.
            campaign=_bind(campaign),
        )
        server = RtbMcpServer(
            cfg, _connected(fake_mt5), authoring_context=actx, verification_context=vctx
        )

        compile_result = _result_payload(
            server.dispatch(
                "compile_project",
                    {"design_id": "20260804-design-mcp-freeze-unparseable-created-01"}
            )
        )
        assert compile_result["ok"] is True

        result = server.dispatch(
            "freeze_and_mint",
            {
                "design_id": "20260804-design-mcp-freeze-unparseable-created-01",
                "campaign_id": campaign.campaign_id,
                "candidate_id": "20260804-cand-mcp-freeze-unparseable-created-01",
                "generation": 1,
                "complexity_score": 1.0,
            },
        )

        payload = _result_payload(result)
        assert payload["status"] == "error"
        assert payload["error"] == "CampaignUsageComputationError"

    def test_post_commit_reload_loss_yields_structured_storage_error_not_missing_argument(
        self,
        fake_mt5,
        conn: sqlite3.Connection,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        def raise_reload_loss(*args: object, **kwargs: object) -> object:
            raise StrategyDesignStateError("post-commit reload lost strategy design row")

        monkeypatch.setattr(mcp_verification_module, "freeze_and_mint", raise_reload_loss)
        payload = _result_payload(
            _research_server(fake_mt5, conn, tmp_path, terminal_id="reload-loss").dispatch(
                "freeze_and_mint",
                {
                    "design_id": "20260804-design-reload-lost",
                    # The bound campaign, not an arbitrary id: this
                    # test is about a StorageError from the delegated
                    # call being normalized rather than mislabelled a
                    # missing argument, which it can only reach once
                    # the binding check has passed.
                    "campaign_id": _BOUND_CAMPAIGN.public_id,
                    "candidate_id": "20260804-candidate-reload-lost",
                    "generation": 1,
                    "complexity_score": 1.0,
                },
            )
        )
        assert payload == {
            # `ok` (change `outcome-and-payload-ergonomics`): the uniform
            # success discriminator `_text_result()` stamps on EVERY payload
            # this surface emits. Asserted as part of the exact envelope shape
            # here, so an error envelope that ever stopped carrying `ok: False`
            # -- or started carrying `ok: True` -- fails this test.
            "ok": False,
            "status": "error",
            "error": "StrategyDesignStateError",
            "message": "post-commit reload lost strategy design row",
        }


class TestVerifyMintHandlersNeverTouchMT5Connection:
    def test_verify_and_mint_dispatch_make_zero_calls_on_the_underlying_mt5_double(
        self, fake_mt5, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        design = _design(strategy_id="mcp-spy-verify-01")
        campaign = _register_and_author(
            conn, tmp_path, design=design, design_id="20260804-design-mcp-spy-verify-01"
        )
        cfg = _terminal_config(Mode.RESEARCH, "research_verify_08")
        actx = _authoring_context(conn, tmp_path)
        vctx = _verification_context(conn, tmp_path)
        spy = _CallCountingMT5Spy(fake_mt5)
        server = RtbMcpServer(
            cfg, _connected(spy), authoring_context=actx, verification_context=vctx
        )

        calls_after_connect = spy.call_count

        server.dispatch("compile_project", {"design_id": "20260804-design-mcp-spy-verify-01"})
        server.dispatch("run_static_checks", {"design_id": "20260804-design-mcp-spy-verify-01"})
        server.dispatch("run_smoke", {"design_id": "20260804-design-mcp-spy-verify-01"})
        server.dispatch("run_semantic", {"design_id": "20260804-design-mcp-spy-verify-01"})
        server.dispatch(
            "freeze_and_mint",
            {
                "design_id": "20260804-design-mcp-spy-verify-01",
                "campaign_id": campaign.campaign_id,
                "candidate_id": "20260804-cand-mcp-spy-verify-01",
                "generation": 1,
                "complexity_score": 1.0,
            },
        )

        assert spy.call_count == calls_after_connect


class TestDispatchPublishesToTheStrategyLibrary:
    """The REAL server, the REAL mint handler, a REAL library service.

    These are the wiring tests, not the library's own unit tests: they dispatch
    `freeze_and_mint` through `RtbMcpServer` and prove that a committed mint is
    projected into the library, that a projection FAULT cannot turn it into a
    failed mint, and that the retry completes the registration WITHOUT minting
    again -- carrying no caller-declared verdict, because the tool surface has
    none to carry.
    """

    def test_a_successful_mint_publishes_beside_its_native_result(
        self, fake_mt5, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        design = _structured_design(strategy_id="mcp-library-publish-01")
        campaign = _register_and_author(
            conn, tmp_path, design=design, design_id="20260804-design-mcp-library-publish-01"
        )
        library = _library_service(conn, tmp_path)
        cfg = _terminal_config(Mode.RESEARCH, "research_verify_library_01")
        server = RtbMcpServer(
            cfg,
            _connected(fake_mt5),
            authoring_context=_authoring_context(
                conn, tmp_path, campaign=_bind(campaign)
            ),
            verification_context=_verification_context(
                conn,
                tmp_path,
                campaign=_bind(campaign),
                diagnostic_fn=lambda ex5_path, inputs: _verifying_diagnostic_log(),
                publication_sink=library.mint_publication_sink(metadata=_library_metadata()),
            ),
        )

        assert _result_payload(
            server.dispatch("compile_project", {"design_id": design_id_of(design)})
        )["ok"] is True
        freeze = _result_payload(
            server.dispatch(
                "freeze_and_mint",
                {
                    "design_id": design_id_of(design),
                    "campaign_id": campaign.campaign_id,
                    "candidate_id": "20260804-cand-mcp-library-publish-01",
                    "generation": 1,
                    "complexity_score": 1.0,
                },
            )
        )

        assert freeze["status"] == "minted"
        assert freeze["candidate_state"] == "GENERATED"
        publication = freeze["publication"]
        assert publication["status"] == "published"
        assert publication["design_id"] == design_id_of(design)
        # The MINT's own semantic verdict is the observation: minting does not
        # gate on smoke, so the smoke row is honestly `missing` and the version
        # is retained WITHOUT being eligible for reuse.
        checks = publication["technical_qualification"]["checks"]
        assert checks["semantic"]["state"] == "passed"
        assert checks["smoke"]["state"] == "missing"
        assert publication["technical_qualification"]["qualified"] is False
        assert conn.execute("SELECT count(*) FROM strategy_library_versions").fetchone() == (1,)

    def test_a_publication_fault_leaves_the_mint_successful_and_retryable(
        self, fake_mt5, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        design = _structured_design(strategy_id="mcp-library-retry-01")
        campaign = _register_and_author(
            conn, tmp_path, design=design, design_id="20260804-design-mcp-library-retry-01"
        )
        library = _library_service(conn, tmp_path)
        binding = _bind(campaign)
        broken = PublicationMetadata(
            name="broken",
            strategy_description="broken",
            version_description="broken",
            supported_inputs=(
                LibrarySupportedInput(name="NotAParameter", kind="float", required=False),
            ),
        )
        cfg = _terminal_config(Mode.RESEARCH, "research_verify_library_02")
        server = RtbMcpServer(
            cfg,
            _connected(fake_mt5),
            authoring_context=_authoring_context(conn, tmp_path, campaign=binding),
            verification_context=_verification_context(
                conn,
                tmp_path,
                campaign=binding,
                diagnostic_fn=lambda ex5_path, inputs: _verifying_diagnostic_log(),
                publication_sink=library.mint_publication_sink(metadata=broken),
            ),
            strategy_library_context=StrategyLibraryContext(
                conn=conn,
                service=library,
                now_fn=lambda: "2020-02-02T00:00:00Z",
                campaign=binding,
            ),
        )
        assert _result_payload(
            server.dispatch("compile_project", {"design_id": design_id_of(design)})
        )["ok"] is True

        freeze = _result_payload(
            server.dispatch(
                "freeze_and_mint",
                {
                    "design_id": design_id_of(design),
                    "campaign_id": campaign.campaign_id,
                    "candidate_id": "20260804-cand-mcp-library-retry-01",
                    "generation": 1,
                    "complexity_score": 1.0,
                },
            )
        )

        # The NATIVE outcome is reported as what it is, and the catalog fault
        # travels beside it rather than replacing it. The bare error KIND is what
        # travels -- the sink's own message never does, because an arbitrary
        # exception can carry a path or a credential into a tool result.
        assert freeze["status"] == "minted"
        assert freeze["candidate_state"] == "GENERATED"
        assert freeze["publication"]["status"] == "failed"
        assert freeze["publication"]["error"] == "PublicationContractError"
        assert "not declared by design" not in freeze["publication"]["message"]
        assert conn.execute("SELECT count(*) FROM strategy_library_versions").fetchone() == (0,)
        # The mint's OWN semantic verdict survived the catalog fault, because the
        # projection persists the attestation before it validates any metadata.
        assert conn.execute(
            "SELECT count(*) FROM strategy_library_native_semantic_attestations"
        ).fetchone() == (1,)
        candidates = conn.execute("SELECT count(*) FROM candidates").fetchone()[0]
        attempts = conn.execute("SELECT count(*) FROM generation_attempts").fetchone()[0]

        # The retry is publication ALONE -- one dispatch, no mint, no backtest,
        # and no caller-declared verdict of any kind.
        registered = _result_payload(
            server.dispatch(
                "register_strategy_version",
                {
                    "design_id": design_id_of(design),
                    "campaign_id": campaign.campaign_id,
                    "candidate_id": "20260804-cand-mcp-library-retry-01",
                    "name": "Retried version",
                    "strategy_description": "Retried after a catalog fault.",
                    "version_description": "Retry of the failed projection.",
                    "supported_inputs": [],
                },
            )
        )
        assert registered["status"] == "ok"
        assert registered["authored_source_sha256"]
        assert registered["created"] is True
        # The semantic verdict is REPLAYED from the durable attestation the
        # native mint wrote; nothing in this dispatch carried one.
        assert registered["attested_evidence"] == ["semantic"]
        checks = registered["technical_qualification"]["checks"]
        assert checks["semantic"]["state"] == "passed"
        assert checks["smoke"]["state"] == "missing"
        assert registered["technical_qualification"]["qualified"] is False
        assert conn.execute("SELECT count(*) FROM candidates").fetchone()[0] == candidates
        assert conn.execute("SELECT count(*) FROM generation_attempts").fetchone()[0] == attempts
        assert conn.execute("SELECT count(*) FROM strategy_library_versions").fetchone() == (1,)

    def test_a_smoke_pass_returned_by_the_tool_is_not_evidence_on_its_own(
        self, fake_mt5, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        """The verdict a TOOL returns is data; only the RUN's receipt is evidence.

        `run_smoke` really runs here and really reports `passed: true`, and this
        composition wires NO smoke-evidence producer -- which is what a server
        without a library context is. The version published afterwards is still
        `smoke: missing`, and that is the finding-1 contract stated directly: a
        caller holding a genuine PASS has no way to deposit it, because nothing
        on the tool surface accepts one. The verdict becomes evidence only when
        the RUN itself records it, which is what
        `test_a_native_smoke_run_through_dispatch_qualifies_the_version` proves.
        """
        design = _structured_design(strategy_id="mcp-library-smoke-01")
        campaign = _register_and_author(
            conn, tmp_path, design=design, design_id="20260804-design-mcp-library-smoke-01"
        )
        library = _library_service(conn, tmp_path)
        binding = _bind(campaign)
        server = RtbMcpServer(
            _terminal_config(Mode.RESEARCH, "research_verify_library_04"),
            _connected(fake_mt5),
            authoring_context=_authoring_context(conn, tmp_path, campaign=binding),
            verification_context=_verification_context(
                conn,
                tmp_path,
                campaign=binding,
                diagnostic_fn=lambda ex5_path, inputs: _verifying_diagnostic_log(),
                publication_sink=library.mint_publication_sink(metadata=_library_metadata()),
            ),
            strategy_library_context=StrategyLibraryContext(
                conn=conn,
                service=library,
                now_fn=lambda: "2020-02-02T00:00:00Z",
                campaign=binding,
            ),
        )

        assert _result_payload(
            server.dispatch("compile_project", {"design_id": design_id_of(design)})
        )["ok"] is True
        smoke = _result_payload(
            server.dispatch("run_smoke", {"design_id": design_id_of(design)})
        )
        assert smoke["passed"] is True
        assert smoke["trades"] == 5
        assert "smoke_evidence" not in smoke

        freeze = _result_payload(
            server.dispatch(
                "freeze_and_mint",
                {
                    "design_id": design_id_of(design),
                    "campaign_id": campaign.campaign_id,
                    "candidate_id": "20260804-cand-mcp-library-smoke-01",
                    "generation": 1,
                    "complexity_score": 1.0,
                },
            )
        )

        assert freeze["status"] == "minted"
        publication = freeze["publication"]
        assert publication["status"] == "published"
        checks = publication["technical_qualification"]["checks"]
        assert checks["smoke"]["state"] == "missing"
        assert publication["technical_qualification"]["qualified"] is False
        assert conn.execute(
            "SELECT count(*) FROM strategy_library_native_smoke_receipts"
        ).fetchone() == (0,)

    def test_a_sink_is_absent_by_default_and_nothing_is_published(
        self, fake_mt5, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        """A non-live composition keeps the pre-hook payload exactly."""
        design = _structured_design(strategy_id="mcp-library-absent-01")
        campaign = _register_and_author(
            conn, tmp_path, design=design, design_id="20260804-design-mcp-library-absent-01"
        )
        cfg = _terminal_config(Mode.RESEARCH, "research_verify_library_03")
        server = RtbMcpServer(
            cfg,
            _connected(fake_mt5),
            authoring_context=_authoring_context(conn, tmp_path, campaign=_bind(campaign)),
            verification_context=_verification_context(
                conn,
                tmp_path,
                campaign=_bind(campaign),
                diagnostic_fn=lambda ex5_path, inputs: _verifying_diagnostic_log(),
            ),
        )
        assert _result_payload(
            server.dispatch("compile_project", {"design_id": design_id_of(design)})
        )["ok"] is True

        freeze = _result_payload(
            server.dispatch(
                "freeze_and_mint",
                {
                    "design_id": design_id_of(design),
                    "campaign_id": campaign.campaign_id,
                    "candidate_id": "20260804-cand-mcp-library-absent-01",
                    "generation": 1,
                    "complexity_score": 1.0,
                },
            )
        )

        assert freeze["status"] == "minted"
        assert "publication" not in freeze
        assert conn.execute("SELECT count(*) FROM strategy_library_versions").fetchone() == (0,)


def _advancing_now_fn(*, start_second: int = 0):
    """A clock that MOVES on every read, for the run-order tests.

    The production sink stamps each phase with whatever its clock says, so a
    frozen clock would collapse distinct runs onto one moment and hide the
    ordering this test exists to assert.
    """
    state = {"second": start_second}

    def _now() -> str:
        state["second"] += 1
        return (
            datetime(2020, 2, 2, tzinfo=UTC) + timedelta(seconds=state["second"])
        ).strftime("%Y-%m-%dT%H:%M:%SZ")

    return _now


def _library_server(
    fake_mt5,
    conn: sqlite3.Connection,
    tmp_path: Path,
    *,
    campaign: Campaign,
    library,
    terminal_id: str,
    smoke_fn=None,
    smoke_sink: bool = True,
    smoke_sink_callable=None,
    smoke_now_fn=None,
    publication_sink: bool = True,
) -> RtbMcpServer:
    """A REAL research server wired the way the live session wires one.

The smoke-evidence producer is the SAME service as the publication sink,
    exactly as `rtb.mcp.session.build_live_research_session()` builds both --
    so this is the production wiring under test, not a parallel one.
    """
    binding = _bind(campaign)
    smoke_clock = smoke_now_fn or (lambda: "2020-02-02T00:00:00Z")
    return RtbMcpServer(
        _terminal_config(Mode.RESEARCH, terminal_id),
        _connected(fake_mt5),
        authoring_context=_authoring_context(conn, tmp_path, campaign=binding),
        verification_context=_verification_context(
            conn,
            tmp_path,
            campaign=binding,
            smoke_fn=smoke_fn,
            diagnostic_fn=lambda ex5_path, inputs: _verifying_diagnostic_log(),
            publication_sink=(
                library.mint_publication_sink(metadata=_library_metadata())
                if publication_sink
                else None
            ),
            smoke_evidence_sink=(
                (
                    smoke_sink_callable
                    or (
                        lambda request: library.record_native_smoke_evidence(
                            request, now_utc=smoke_clock()
                        )
                    )
                )
                if smoke_sink
                else None
            ),
        ),
        strategy_library_context=StrategyLibraryContext(
            conn=conn,
            service=library,
            now_fn=lambda: "2020-02-02T00:00:00Z",
            campaign=binding,
        ),
    )


class TestDispatchRecordsSubjectBoundSmokeEvidence:
    """Work unit T3.1 through the REAL MCP adapter, on the REAL dispatch path.

    These are wiring tests: `run_smoke` is dispatched through `RtbMcpServer`, the
    producer is the production service method, and the version projection is the
    one the mint boundary writes. Only the terminal backtest is faked.
    """

    def test_a_native_smoke_run_through_dispatch_qualifies_the_version(
        self, fake_mt5, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        design = _structured_design(strategy_id="mcp-t31-qualify-01")
        campaign = _register_and_author(
            conn, tmp_path, design=design, design_id="20260804-design-mcp-t31-qualify-01"
        )
        library = _library_service(conn, tmp_path)
        server = _library_server(
            fake_mt5, conn, tmp_path, campaign=campaign, library=library,
            terminal_id="research_t31_qualify_01",
        )

        assert _result_payload(
            server.dispatch("compile_project", {"design_id": design_id_of(design)})
        )["ok"] is True
        smoke = _result_payload(
            server.dispatch("run_smoke", {"design_id": design_id_of(design)})
        )
        assert smoke["passed"] is True
        assert smoke["smoke_evidence"]["status"] == "recorded"
        assert smoke["smoke_evidence"]["created"] is True
        assert smoke["smoke_evidence"]["passed"] is True

        freeze = _result_payload(
            server.dispatch(
                "freeze_and_mint",
                {
                    "design_id": design_id_of(design),
                    "campaign_id": campaign.campaign_id,
                    "candidate_id": "20260804-cand-mcp-t31-qualify-01",
                    "generation": 1,
                    "complexity_score": 1.0,
                },
            )
        )

        assert freeze["status"] == "minted"
        publication = freeze["publication"]
        assert publication["status"] == "published"
        qualification = publication["technical_qualification"]
        assert {
            kind: check["state"] for kind, check in qualification["checks"].items()
        } == {"compile": "passed", "static": "passed", "smoke": "passed", "semantic": "passed"}
        assert qualification["qualified"] is True
        assert qualification["eligible_for_compatibility_execution"] is True

        receipt = conn.execute(
            "SELECT subject_source_sha256, subject_ex5_sha256, observed_at_utc "
            "FROM strategy_library_native_smoke_receipts WHERE phase='observed'"
        ).fetchone()
        smoke_evidence = publication["technical_qualification"]["checks"]["smoke"]
        assert smoke_evidence["detail"]["trades"] == 5
        assert smoke_evidence["observed_at_utc"] == receipt[2]
        subject = conn.execute(
            "SELECT subject_source_sha256, subject_ex5_sha256 FROM "
            "strategy_library_technical_evidence WHERE check_kind='smoke'"
        ).fetchone()
        assert subject == (receipt[0], receipt[1])

    def test_a_client_supplied_verdict_or_digest_is_refused_by_name(
        self, fake_mt5, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        design = _structured_design(strategy_id="mcp-t31-forged-01")
        campaign = _register_and_author(
            conn, tmp_path, design=design, design_id="20260804-design-mcp-t31-forged-01"
        )
        library = _library_service(conn, tmp_path)
        server = _library_server(
            fake_mt5, conn, tmp_path, campaign=campaign, library=library,
            terminal_id="research_t31_forged_01",
        )
        assert _result_payload(
            server.dispatch("compile_project", {"design_id": design_id_of(design)})
        )["ok"] is True

        for name, value in (
            ("passed", True),
            ("subject_ex5_sha256", "a" * 64),
            ("smoke_receipt_id", "smoke-forged"),
            ("source_sha256", "b" * 64),
            ("ex5_path", "C:/somewhere/else.ex5"),
        ):
            payload = _result_payload(
                server.dispatch(
                    "run_smoke", {"design_id": design_id_of(design), name: value}
                )
            )
            assert payload["status"] == "error"
            assert payload["error"] == "UnexpectedArgumentError"
            assert name in payload["message"]
        assert conn.execute(
            "SELECT count(*) FROM strategy_library_native_smoke_receipts"
        ).fetchone() == (0,)

        # The same tool still runs when it is called honestly.
        assert _result_payload(
            server.dispatch("run_smoke", {"design_id": design_id_of(design)})
        )["passed"] is True
        assert conn.execute(
            "SELECT count(*) FROM strategy_library_native_smoke_receipts"
        ).fetchone() == (2,)

    def test_a_failed_smoke_run_through_dispatch_is_recorded_and_not_qualified(
        self, fake_mt5, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        design = _structured_design(strategy_id="mcp-t31-failed-01")
        campaign = _register_and_author(
            conn, tmp_path, design=design, design_id="20260804-design-mcp-t31-failed-01"
        )
        library = _library_service(conn, tmp_path)
        server = _library_server(
            fake_mt5, conn, tmp_path, campaign=campaign, library=library,
            terminal_id="research_t31_failed_01",
            smoke_fn=lambda ex5_path, inputs: SmokeReport(passed=False, trades=0),
        )
        assert _result_payload(
            server.dispatch("compile_project", {"design_id": design_id_of(design)})
        )["ok"] is True
        smoke = _result_payload(
            server.dispatch("run_smoke", {"design_id": design_id_of(design)})
        )
        assert smoke["passed"] is False
        assert smoke["smoke_evidence"]["status"] == "recorded"

        freeze = _result_payload(
            server.dispatch(
                "freeze_and_mint",
                {
                    "design_id": design_id_of(design),
                    "campaign_id": campaign.campaign_id,
                    "candidate_id": "20260804-cand-mcp-t31-failed-01",
                    "generation": 1,
                    "complexity_score": 1.0,
                },
            )
        )

        assert freeze["status"] == "minted"
        checks = freeze["publication"]["technical_qualification"]["checks"]
        assert checks["smoke"]["state"] == "failed"
        assert freeze["publication"]["technical_qualification"]["qualified"] is False
        assert conn.execute(
            "SELECT passed, trades FROM strategy_library_native_smoke_receipts "
            "WHERE phase='observed'"
        ).fetchone() == (0, 0)

    def test_a_source_changed_after_the_smoke_run_leaves_the_receipt_stale(
        self, fake_mt5, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        from rtb.flow.authoring import AuthoringWorkspace, write_project_file

        design = _structured_design(strategy_id="mcp-t31-restale-01")
        campaign = _register_and_author(
            conn, tmp_path, design=design, design_id="20260804-design-mcp-t31-restale-01"
        )
        library = _library_service(conn, tmp_path)
        server = _library_server(
            fake_mt5, conn, tmp_path, campaign=campaign, library=library,
            terminal_id="research_t31_restale_01",
        )
        assert _result_payload(
            server.dispatch("compile_project", {"design_id": design_id_of(design)})
        )["ok"] is True
        assert _result_payload(
            server.dispatch("run_smoke", {"design_id": design_id_of(design)})
        )["smoke_evidence"]["created"] is True

        # The source is edited and recompiled AFTER the observation, so the
        # receipt names bytes this version no longer has.
        write_project_file(
            AuthoringWorkspace(
                conn=conn,
                workspace_root=tmp_path / "generation",
                kernel_root=DEFAULT_KERNEL_ROOT,
            ),
            design_id=design_id_of(design),
            relpath=f"{design.strategy_id}.mq5",
            content=_GOOD_SOURCE + "\n// recompiled after the smoke observation\n",
        )
        assert _result_payload(
            server.dispatch("compile_project", {"design_id": design_id_of(design)})
        )["ok"] is True

        freeze = _result_payload(
            server.dispatch(
                "freeze_and_mint",
                {
                    "design_id": design_id_of(design),
                    "campaign_id": campaign.campaign_id,
                    "candidate_id": "20260804-cand-mcp-t31-restale-01",
                    "generation": 1,
                    "complexity_score": 1.0,
                },
            )
        )

        assert freeze["status"] == "minted"
        checks = freeze["publication"]["technical_qualification"]["checks"]
        assert checks["smoke"]["state"] == "stale"
        assert freeze["publication"]["technical_qualification"]["qualified"] is False

    def test_the_retry_links_a_matching_receipt_without_re_running_anything(
        self, fake_mt5, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        design = _structured_design(strategy_id="mcp-t31-later-01")
        campaign = _register_and_author(
            conn, tmp_path, design=design, design_id="20260804-design-mcp-t31-later-01"
        )
        library = _library_service(conn, tmp_path)
        server = _library_server(
            fake_mt5, conn, tmp_path, campaign=campaign, library=library,
            terminal_id="research_t31_later_01",
        )
        assert _result_payload(
            server.dispatch("compile_project", {"design_id": design_id_of(design)})
        )["ok"] is True

        freeze = _result_payload(
            server.dispatch(
                "freeze_and_mint",
                {
                    "design_id": design_id_of(design),
                    "campaign_id": campaign.campaign_id,
                    "candidate_id": "20260804-cand-mcp-t31-later-01",
                    "generation": 1,
                    "complexity_score": 1.0,
                },
            )
        )
        assert freeze["status"] == "minted"
        assert (
            freeze["publication"]["technical_qualification"]["checks"]["smoke"]["state"]
            == "missing"
        )
        candidates = conn.execute("SELECT count(*) FROM candidates").fetchone()[0]

        # The qualifying observation arrives after the mint, and the RETRY links
        # it: no second mint, no second backtest.
        assert _result_payload(
            server.dispatch("run_smoke", {"design_id": design_id_of(design)})
        )["smoke_evidence"]["created"] is True
        registered = _result_payload(
            server.dispatch(
                "register_strategy_version",
                {
                    "design_id": design_id_of(design),
                    "campaign_id": campaign.campaign_id,
                    "candidate_id": "20260804-cand-mcp-t31-later-01",
                    "name": "Linked after a later smoke run",
                    "strategy_description": "Same authorship, observed once more.",
                    "version_description": "First retained version for this authorship.",
                    "supported_inputs": [],
                },
            )
        )

        assert registered["status"] == "ok"
        assert registered["created"] is False
        assert registered["technical_qualification"]["checks"]["smoke"]["state"] == "passed"
        assert registered["technical_qualification"]["qualified"] is True
        assert conn.execute("SELECT count(*) FROM candidates").fetchone()[0] == candidates
        assert conn.execute(
            "SELECT count(*) FROM strategy_library_versions"
        ).fetchone() == (1,)


def design_id_of(design: StrategyDesign) -> str:
    return f"20260804-design-{design.strategy_id}"


def _library_service(conn: sqlite3.Connection, tmp_path: Path):
    from rtb.storage.strategy_library import StrategyLibraryArtifactStore
    from rtb.strategy_library import StrategyLibraryPublicationService

    return StrategyLibraryPublicationService(
        conn=conn,
        artifacts=StrategyLibraryArtifactStore(tmp_path / "library-artifacts"),
        workspace_root=tmp_path / "generation",
        kernel_root=DEFAULT_KERNEL_ROOT,
    )


def _library_metadata() -> PublicationMetadata:
    return PublicationMetadata(
        name="MCP dispatched version",
        strategy_description="Published through the real mint handler.",
        version_description="First retained version for this authorship.",
        supported_inputs=(),
    )


class TestDatabaseErrorBoundary:
    def test_database_error_is_sanitized_at_the_mcp_boundary(
        self, fake_mt5, conn: sqlite3.Connection, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        actx = _authoring_context(conn, tmp_path)
        vctx = _verification_context(conn, tmp_path)
        server = RtbMcpServer(
            _terminal_config(Mode.RESEARCH, "research_verify_database_error"),
            _connected(fake_mt5),
            authoring_context=actx,
            verification_context=vctx,
        )

        def raise_database_error(*args: object, **kwargs: object) -> object:
            raise sqlite3.DatabaseError("internal database detail")

        monkeypatch.setattr(mcp_verification_module, "verify_static", raise_database_error)
        payload = _result_payload(server.dispatch("run_static_checks",
            {"design_id": "20260804-any"}))
        assert payload == {
            # `ok` (change `outcome-and-payload-ergonomics`): the uniform
            # success discriminator `_text_result()` stamps on EVERY payload
            # this surface emits. Asserted as part of the exact envelope shape
            # here, so an error envelope that ever stopped carrying `ok: False`
            # -- or started carrying `ok: True` -- fails this test.
            "ok": False,
            "status": "error",
            "error": "DatabaseError",
            "message": "database operation failed",
        }


class TestVerificationBoundaryFailureNormalization:
    @pytest.mark.parametrize(
        ("function_name", "tool_name", "arguments"),
        [
            ("verify_compile", "compile_project", {"design_id": "20260804-x"}),
            ("verify_static", "run_static_checks", {"design_id": "20260804-x"}),
            ("verify_smoke", "run_smoke", {"design_id": "20260804-x"}),
            ("verify_semantic", "run_semantic", {"design_id": "20260804-x"}),
            (
                "freeze_and_mint",
                "freeze_and_mint",
                {
                    "design_id": "20260804-x",
                    # Must name `_BOUND_CAMPAIGN` (change
                    # `mcp-campaign-bound-window`); it used to be an
                    # arbitrary "20260804-x". This case normalizes a failure
                    # raised by the DELEGATED call, so it has to get
                    # past the binding check first -- otherwise it
                    # would quietly start testing the binding refusal.
                    "campaign_id": _BOUND_CAMPAIGN.public_id,
                    "candidate_id": "20260804-x",
                    "generation": 1,
                    "complexity_score": 1.0,
                },
            ),
        ],
    )
    @pytest.mark.parametrize("error_type", [TypeError, AttributeError])
    def test_malformed_direct_dispatch_failures_are_structured_for_every_handler(
        self,
        fake_mt5,
        conn: sqlite3.Connection,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        function_name: str,
        tool_name: str,
        arguments: dict[str, object],
        error_type: type[Exception],
    ) -> None:
        def raise_malformed(*args: object, **kwargs: object) -> object:
            raise error_type("malformed nested value")

        monkeypatch.setattr(mcp_verification_module, function_name, raise_malformed)
        payload = _result_payload(
            _research_server(
                fake_mt5, conn, tmp_path, terminal_id="verification-malformed"
            ).dispatch(tool_name, arguments)
        )
        assert payload == {
            # `ok` (change `outcome-and-payload-ergonomics`): the uniform
            # success discriminator `_text_result()` stamps on EVERY payload
            # this surface emits. Asserted as part of the exact envelope shape
            # here, so an error envelope that ever stopped carrying `ok: False`
            # -- or started carrying `ok: True` -- fails this test.
            "ok": False,
            "status": "error",
            "error": error_type.__name__,
            "message": "malformed nested value",
        }

    @pytest.mark.parametrize(
        "error", [AssertionError("assertion"), RuntimeError("runtime"), ConfigError("tester")]
    )
    def test_unlisted_failures_propagate(
        self,
        fake_mt5,
        conn: sqlite3.Connection,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        error: Exception,
    ) -> None:
        def raise_unlisted(*args: object, **kwargs: object) -> object:
            raise error

        monkeypatch.setattr(mcp_verification_module, "verify_static", raise_unlisted)
        with pytest.raises(type(error), match=str(error)):
            _research_server(
                fake_mt5, conn, tmp_path, terminal_id="verification-unlisted"
            ).dispatch("run_static_checks", {"design_id": "20260804-x"})

    def test_documented_compile_launch_error_is_structured(
        self,
        fake_mt5,
        conn: sqlite3.Connection,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        documentation = mcp_verification_module.__doc__
        assert documentation is not None
        assert "CompileLaunchError" in documentation
        assert "structured MCP error envelope" in documentation

        def raise_compile_launch(*args: object, **kwargs: object) -> object:
            raise CompileLaunchError("compiler unavailable")

        monkeypatch.setattr(mcp_verification_module, "verify_compile", raise_compile_launch)
        payload = _result_payload(
            _research_server(
                fake_mt5, conn, tmp_path, terminal_id="verification-compile-launch"
            ).dispatch("compile_project", {"design_id": "20260804-x"})
        )
        assert payload == {
            # `ok` (change `outcome-and-payload-ergonomics`): the uniform
            # success discriminator `_text_result()` stamps on EVERY payload
            # this surface emits. Asserted as part of the exact envelope shape
            # here, so an error envelope that ever stopped carrying `ok: False`
            # -- or started carrying `ok: True` -- fails this test.
            "ok": False,
            "status": "error",
            "error": "CompileLaunchError",
            "message": "compiler unavailable",
        }


class TestBacktestEnvironmentFaultsReachTheOperatorAsTheirOwnType:
    """`BacktestLaunchError` only earns its keep if the narrower type
    survives the MCP boundary into what the operator actually reads. It
    does, with no edit to that boundary: `_map_database_error` already
    catches `BacktestError`, the new type is a subclass, and
    `_error_result` reports `type(exc).__name__` -- so an environment
    fault arrives as `"error": "BacktestLaunchError"` while a genuine
    backtest failure still arrives as `"error": "BacktestError"`.

    Scope, stated so these are not mistaken for end-to-end proof: both
    tests inject at the `smoke_fn` seam, so they pin the BOUNDARY's
    behaviour only. That `run_backtest()` actually RAISES the narrower
    type for a launch fault, and deliberately does not for a no-report
    run, is pinned separately in `test_tester_backtest.py::
    TestLaunchFaultsAreDistinguishableFromGenuineFailures`. Neither file
    proves the other's half.

    That distinction is the entire point: `run_smoke` failing because the
    terminal never launched cleanly is not the same event as `run_smoke`
    failing because the candidate is broken, and before this type the
    operator could not tell them apart from the envelope."""

    def test_a_launch_fault_is_named_as_such_in_the_error_envelope(
        self, fake_mt5, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        design = _design(strategy_id="mcp-launch-fault-01")
        _register_and_author(conn, tmp_path, design=design,
            design_id="20260804-design-mcp-launch-fault-01")

        def _smoke_fn_hits_an_environment_fault(ex5_path, inputs):
            del ex5_path
            raise BacktestLaunchError("terminal64.exe launch timed out")

        cfg = _terminal_config(Mode.RESEARCH, "research_verify_launch_fault")
        actx = _authoring_context(conn, tmp_path)
        vctx = _verification_context(
            conn, tmp_path, smoke_fn=_smoke_fn_hits_an_environment_fault
        )
        server = RtbMcpServer(
            cfg, _connected(fake_mt5), authoring_context=actx, verification_context=vctx
        )
        # `verify_smoke` needs the compiled artifact to exist before it
        # ever reaches `smoke_fn`; without this the handler fails earlier
        # with `CompiledArtifactMissingError` and the test would prove
        # nothing about backtest error typing.
        server.dispatch("compile_project", {"design_id": "20260804-design-mcp-launch-fault-01"})

        payload = _result_payload(
            server.dispatch("run_smoke", {"design_id": "20260804-design-mcp-launch-fault-01"})
        )

        assert payload["status"] == "error"
        assert payload["error"] == "BacktestLaunchError"

    def test_a_genuine_backtest_failure_is_still_the_base_type(
        self, fake_mt5, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        """The other half of the discrimination -- without this, the test
        above would pass just as well if EVERY backtest failure had been
        renamed."""
        design = _design(strategy_id="mcp-genuine-failure-01")
        _register_and_author(
            conn, tmp_path, design=design, design_id="20260804-design-mcp-genuine-failure-01"
        )

        def _smoke_fn_fails_genuinely(ex5_path, inputs):
            del ex5_path
            raise BacktestError("completed but produced no report")

        cfg = _terminal_config(Mode.RESEARCH, "research_verify_genuine_failure")
        actx = _authoring_context(conn, tmp_path)
        vctx = _verification_context(conn, tmp_path, smoke_fn=_smoke_fn_fails_genuinely)
        server = RtbMcpServer(
            cfg, _connected(fake_mt5), authoring_context=actx, verification_context=vctx
        )
        server.dispatch("compile_project", {"design_id": "20260804-design-mcp-genuine-failure-01"})

        payload = _result_payload(
            server.dispatch("run_smoke", {"design_id": "20260804-design-mcp-genuine-failure-01"})
        )

        assert payload["status"] == "error"
        assert payload["error"] == "BacktestError"


class TestFreezeAndMintCampaignBinding:
    """Change `mcp-campaign-bound-window`: `freeze_and_mint` refuses a
    `campaign_id` that does not name the campaign the server was launched
    with, BEFORE the delegated call spends a diagnostic backtest."""

    def test_wrong_public_campaign_id_is_refused_without_calling_the_delegate(
        self,
        fake_mt5,
        conn: sqlite3.Connection,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        def _must_not_run(*args: object, **kwargs: object) -> object:
            raise AssertionError("freeze_and_mint must not be reached on a binding mismatch")

        monkeypatch.setattr(mcp_verification_module, "freeze_and_mint", _must_not_run)
        server = _research_server(fake_mt5, conn, tmp_path, terminal_id="binding-wrong-campaign")

        payload = _result_payload(
            server.dispatch(
                "freeze_and_mint",
                {
                    "design_id": "20260804-x",
                    "campaign_id": "some-other-campaign",
                    "candidate_id": "20260804-x",
                    "generation": 1,
                    "complexity_score": 1.0,
                },
            )
        )

        assert payload["status"] == "error"
        assert payload["error"] == "CampaignBindingError"
        assert _BOUND_CAMPAIGN.public_id in payload["message"]

    def test_non_string_campaign_id_is_refused_not_stringified(
        self,
        fake_mt5,
        conn: sqlite3.Connection,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        def _must_not_run(*args: object, **kwargs: object) -> object:
            raise AssertionError("freeze_and_mint must not be reached on a binding mismatch")

        monkeypatch.setattr(mcp_verification_module, "freeze_and_mint", _must_not_run)
        server = _research_server(fake_mt5, conn, tmp_path, terminal_id="binding-nonstring")

        payload = _result_payload(
            server.dispatch(
                "freeze_and_mint",
                {
                    "design_id": "20260804-x",
                    "campaign_id": 1,
                    "candidate_id": "20260804-x",
                    "generation": 1,
                    "complexity_score": 1.0,
                },
            )
        )

        assert payload["status"] == "error"
        assert payload["error"] == "CampaignBindingError"
        assert "int" in payload["message"]

    def test_absent_campaign_id_is_still_a_missing_argument_not_a_binding_refusal(
        self, fake_mt5, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        server = _research_server(fake_mt5, conn, tmp_path, terminal_id="binding-absent-freeze")

        payload = _result_payload(
            server.dispatch(
                "freeze_and_mint",
                {
                    "design_id": "20260804-x",
                    "candidate_id": "20260804-x",
                    "generation": 1,
                    "complexity_score": 1.0,
                },
            )
        )

        assert payload["error"] == "MissingArgumentError"
        assert "campaign_id" in payload["message"]

    @pytest.mark.parametrize("omitted", ["design_id", "candidate_id"])
    def test_a_missing_argument_is_reported_even_when_the_campaign_is_also_wrong(
        self,
        fake_mt5,
        conn: sqlite3.Connection,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        omitted: str,
    ) -> None:
        """A call that is BOTH missing a required argument AND naming the
        wrong campaign must report the MISSING ARGUMENT -- the same
        ordering guarantee pinned for `register_strategy_design` in
        `test_mcp_authoring.py`, restated here because the two handlers
        share no code, only a convention.

        Before the binding check existed, every required argument was read
        inside the delegated `freeze_and_mint(...)` call's own kwargs, so
        Python's left-to-right argument evaluation reported the first
        missing one. The binding check has to run BEFORE that call (it
        saves a diagnostic backtest and a possible mint into the wrong
        campaign), and reading `arguments["campaign_id"]` there moved that
        ONE key ahead of the other four -- so this combination began
        answering `CampaignBindingError` and hiding the omission.

        The delegate is still asserted unreachable: reporting the better
        diagnostic must not come at the cost of running a backtest for a
        call that cannot succeed either way."""

        def _must_not_run(*args: object, **kwargs: object) -> object:
            raise AssertionError("freeze_and_mint must not be reached on a malformed call")

        monkeypatch.setattr(mcp_verification_module, "freeze_and_mint", _must_not_run)
        server = _research_server(fake_mt5, conn, tmp_path, terminal_id="binding-both-wrong")

        arguments: dict[str, object] = {
            "design_id": "20260804-x",
            "campaign_id": "some-other-campaign",
            "candidate_id": "20260804-x",
            "generation": 1,
            "complexity_score": 1.0,
        }
        del arguments[omitted]

        payload = _result_payload(server.dispatch("freeze_and_mint", arguments))

        assert payload["error"] == "MissingArgumentError"
        assert omitted in payload["message"]


def _never_called(*args: object, **kwargs: object) -> object:
    """A `VerificationDeps` seam that must never run. Raises
    `AssertionError`, deliberately: it is NOT in any `except` clause of
    `rtb.mcp.verification`, so if a refusal ever landed AFTER the
    delegated call it would surface as a loud test failure rather than
    being folded into a structured error payload that looks like the
    refusal working."""
    raise AssertionError(
        "a compile/backtest seam ran despite a campaign-binding refusal -- "
        "the refusal must precede the side effect"
    )


class TestDesignKeyedToolsRefuseAnotherCampaignsDesign:
    """Change `mcp-bind-iteration-tools`: the four VERIFY tools take no
    `campaign_id` argument at all, so they resolve the DESIGN's own
    stored campaign server-side and refuse when it is not the bound one.
    `freeze_and_mint` gets the same check on top of its existing
    argument check.

    The residual this closes (`rtb.mcp.__main__` Decision 9): the
    launcher validates `--from-date`/`--to-date` against the BOUND
    campaign's out-of-sample period ONLY, so an A-bound server reaching a
    B-registered design runs `run_smoke`/`run_semantic` over a window
    nothing has checked against B's OOS -- and shows B's out-of-sample
    behaviour to the iteration loop. No persisted metric is falsified,
    which is exactly why nothing downstream could detect it.

    Note on `freeze_and_mint` specifically: `rtb.flow.minting.
    mint_generated_candidate()` ALREADY refuses a cross-campaign design,
    but only after `freeze_and_mint()` has spent a fresh diagnostic
    backtest. The refusal here is therefore not redundant with it -- the
    leak is the backtest, not the mint."""

    def _two_campaigns(self, conn: sqlite3.Connection) -> Campaign:
        """The bound campaign first (row id 1, matching
        `_BOUND_CAMPAIGN`), then a second one, which is returned.
        Asserts the two differ so a future change to id allocation
        cannot make these tests pass vacuously."""
        _make_campaign(conn)
        other = _make_campaign(conn, campaign_id="camp_other")
        assert other.id != _BOUND_CAMPAIGN.row_id
        return other

    def _server_with_dead_seams(
        self, fake_mt5, conn: sqlite3.Connection, tmp_path: Path, *, terminal_id: str
    ) -> RtbMcpServer:
        return RtbMcpServer(
            _terminal_config(Mode.RESEARCH, terminal_id),
            _connected(fake_mt5),
            authoring_context=_authoring_context(conn, tmp_path),
            verification_context=_verification_context(
                conn,
                tmp_path,
                compile_fn=_never_called,
                smoke_fn=_never_called,
                diagnostic_fn=_never_called,
            ),
        )

    def _compile_directly(self, conn: sqlite3.Connection, tmp_path: Path, design_id: str) -> None:
        """Compile through the PURE `rtb.flow.verification.verify_compile`,
        bypassing the MCP tool -- which now refuses this design.

        Load-bearing, not scaffolding. Without it a cross-campaign
        `run_smoke`/`run_semantic`/`freeze_and_mint` stops at
        `CompiledArtifactMissingError` LONG before reaching
        `deps.smoke_fn`/`deps.diagnostic_backtest_fn`, so a
        `_never_called` seam would sit un-reached and the test would
        report "no backtest was spent" while proving only that the
        design was never compiled. Measured: with the binding check
        temporarily disabled, the un-compiled version of these tests
        failed with `CompiledArtifactMissingError` rather than running a
        backtest -- i.e. it was not testing the leak it claims to."""
        workspace = VerificationWorkspace(
            conn=conn, workspace_root=tmp_path / "generation", kernel_root=DEFAULT_KERNEL_ROOT
        )

        def _compile_fn(mq5_path: Path) -> Path:
            ex5_path = mq5_path.with_suffix(".ex5")
            ex5_path.write_bytes(b"fake-compiled-ex5-bytes")
            return ex5_path

        deps = VerificationDeps(
            compile_fn=_compile_fn, smoke_fn=_never_called, diagnostic_backtest_fn=_never_called
        )
        assert verify_compile(workspace, deps, design_id=design_id)["ok"] is True

    @pytest.mark.parametrize("tool", ["run_static_checks", "run_smoke", "run_semantic"])
    def test_a_verify_tool_refuses_a_design_registered_under_another_campaign(
        self, fake_mt5, conn: sqlite3.Connection, tmp_path: Path, tool: str
    ) -> None:
        """The design is registered under the OTHER campaign and already
        COMPILED, so every stage each tool would otherwise run is
        genuinely reachable -- `deps.smoke_fn`/`deps.diagnostic_backtest_
        fn` are one refused check away. Both are `_never_called`, so the
        proof that no backtest is spent over the bound server's evidence
        window is a real one rather than an artefact of stopping earlier.

        `compile_project` has its own test below: it is the one tool
        whose side effect is an artifact rather than a run, so it is
        proven by the artifact's ABSENCE, which requires the design NOT
        be pre-compiled."""
        other = self._two_campaigns(conn)
        design_id = f"bind-{tool.replace('_', '-')}"
        design = _structured_design(strategy_id=design_id)
        _register_and_author(conn, tmp_path, design=design, design_id=design_id, campaign=other)
        self._compile_directly(conn, tmp_path, design_id)
        server = self._server_with_dead_seams(
            fake_mt5, conn, tmp_path, terminal_id=f"bind-{tool}"
        )

        payload = _result_payload(server.dispatch(tool, {"design_id": design_id}))

        assert payload["ok"] is False
        assert payload["error"] == "CampaignBindingError"
        assert design_id in payload["message"]
        assert _BOUND_CAMPAIGN.public_id in payload["message"]

    def test_compile_project_refuses_before_any_artifact_is_produced(
        self, fake_mt5, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        """`compile_project`'s side effect is an `.ex5` written into the
        design's workspace, so the "refuse before the side effect"
        property is proven by that file never appearing -- on top of the
        `_never_called` compile seam."""
        other = self._two_campaigns(conn)
        design = _structured_design(strategy_id="bind-compile")
        _register_and_author(
            conn, tmp_path, design=design, design_id="20260804-bind-compile", campaign=other
        )
        server = self._server_with_dead_seams(fake_mt5, conn, tmp_path, terminal_id="bind-compile")

        payload = _result_payload(server.dispatch("compile_project",
            {"design_id": "20260804-bind-compile"}))

        assert payload["ok"] is False
        assert payload["error"] == "CampaignBindingError"
        assert not list((tmp_path / "generation" / "20260804-bind-compile").rglob("*.ex5"))

    def test_freeze_and_mint_refuses_an_honestly_named_campaign_with_another_campaigns_design(
        self, fake_mt5, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        """The `campaign_id` ARGUMENT is the bound campaign -- perfectly
        honest, and the pre-existing argument check passes it. The design
        is the one that belongs elsewhere. Without the design-side check
        this call would run a fresh diagnostic backtest over the bound
        server's evidence window and only then be refused by
        `mint_generated_candidate()`; `_never_called` proves the backtest
        no longer happens, and the candidate count proves nothing was
        minted.

        Pre-COMPILED for the reason `_compile_directly()` spells out: an
        un-compiled design stops at `CompiledArtifactMissingError` before
        the diagnostic backtest is ever reached, which would make the
        `_never_called` seam prove nothing."""
        other = self._two_campaigns(conn)
        design = _structured_design(strategy_id="bind-freeze")
        _register_and_author(
            conn, tmp_path, design=design, design_id="20260804-bind-freeze", campaign=other
        )
        self._compile_directly(conn, tmp_path, "20260804-bind-freeze")
        server = self._server_with_dead_seams(fake_mt5, conn, tmp_path, terminal_id="bind-freeze")

        payload = _result_payload(
            server.dispatch(
                "freeze_and_mint",
                {
                    "design_id": "20260804-bind-freeze",
                    "campaign_id": _BOUND_CAMPAIGN.public_id,
                    "candidate_id": "20260804-cand-bind-freeze",
                    "generation": 0,
                    "complexity_score": 1.0,
                },
            )
        )

        assert payload["ok"] is False
        assert payload["error"] == "CampaignBindingError"
        assert conn.execute("SELECT COUNT(*) FROM candidates").fetchone()[0] == 0

    @pytest.mark.parametrize(
        "tool", ["compile_project", "run_static_checks", "run_smoke", "run_semantic"]
    )
    def test_a_design_under_the_bound_campaign_is_unaffected(
        self, fake_mt5, conn: sqlite3.Connection, tmp_path: Path, tool: str
    ) -> None:
        """OVER-STRICTNESS WOULD BE THE REGRESSION HERE: a check that
        also fired on the correctly-bound design would take the whole
        verify loop offline. Real (fake-backed) dep seams this time, and
        `compile_project` runs first because `run_smoke`/`run_semantic`
        require a compiled artifact."""
        self._two_campaigns(conn)
        design_id = f"ok-{tool.replace('_', '-')}"
        design = _structured_design(strategy_id=design_id)
        _register_and_author(
            conn,
            tmp_path,
            design=design,
            design_id=design_id,
            campaign=CampaignRepository(conn).get(_BOUND_CAMPAIGN.public_id),
        )
        server = _research_server(fake_mt5, conn, tmp_path, terminal_id=f"ok-{tool}")
        assert _result_payload(server.dispatch("compile_project", {"design_id": design_id}))["ok"]

        payload = _result_payload(server.dispatch(tool, {"design_id": design_id}))

        assert payload["ok"] is True, payload

    @pytest.mark.parametrize(
        ("tool", "expected_error"),
        [
            ("compile_project", "DesignNotFoundError"),
            ("run_static_checks", "DesignNotFoundError"),
            ("run_smoke", "DesignNotFoundError"),
            ("run_semantic", "DesignNotFoundError"),
        ],
    )
    def test_a_design_that_does_not_exist_still_reports_its_own_not_found_error(
        self, fake_mt5, conn: sqlite3.Connection, tmp_path: Path, tool: str, expected_error: str
    ) -> None:
        """A `design_id` with no `strategy_designs` row has no stored
        campaign to disagree with, so the new check falls THROUGH and
        leaves each tool's own not-found refusal exactly as it was.
        Relabelling it a binding failure would report a campaign
        disagreement that does not exist and hide the real problem."""
        self._two_campaigns(conn)
        server = self._server_with_dead_seams(
            fake_mt5, conn, tmp_path, terminal_id=f"absent-{tool}"
        )

        payload = _result_payload(server.dispatch(tool, {"design_id": "20260804-never-registered"}))

        assert payload["error"] == expected_error

    def test_freeze_and_mint_reports_a_missing_design_exactly_as_before(
        self, fake_mt5, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        self._two_campaigns(conn)
        server = self._server_with_dead_seams(
            fake_mt5, conn, tmp_path, terminal_id="absent-freeze"
        )

        payload = _result_payload(
            server.dispatch(
                "freeze_and_mint",
                {
                    "design_id": "20260804-never-registered",
                    "campaign_id": _BOUND_CAMPAIGN.public_id,
                    "candidate_id": "20260804-cand-absent",
                    "generation": 0,
                    "complexity_score": 1.0,
                },
            )
        )

        assert payload["error"] == "DesignNotDraftedError"

    def test_a_missing_argument_is_reported_even_when_the_design_is_another_campaigns(
        self, fake_mt5, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        """Presence of every required key is established BEFORE the
        binding refusal, so a call that is both malformed and
        cross-campaign reports the more basic problem."""
        other = self._two_campaigns(conn)
        design = _structured_design(strategy_id="bind-missing-arg")
        _register_and_author(
            conn, tmp_path, design=design, design_id="20260804-bind-missing-arg", campaign=other
        )
        server = self._server_with_dead_seams(fake_mt5, conn, tmp_path, terminal_id="bind-marg")

        payload = _result_payload(
            server.dispatch(
                "freeze_and_mint",
                {
                    "design_id": "20260804-bind-missing-arg",
                    "campaign_id": _BOUND_CAMPAIGN.public_id,
                    "candidate_id": "20260804-cand-x",
                    "generation": 0,
                },
            )
        )

        assert payload["error"] == "CampaignBindingError"


class TestTheCandidateIdMustSortChronologically:
    """`freeze_and_mint` MINTS a candidate, so it is where that id's
    shape is decided -- the same relation `register_strategy_design` has
    to `design_id` and `POST /campaigns` has to `campaign_id`.

    Only `candidate_id` is checked here. `design_id` names a row that
    ALREADY EXISTS and was gated when it was registered; re-validating it
    on this read path would refuse every design created before that gate
    landed, which is a read refusing data legitimately on disk.
    """

    def _server(self, fake_mt5, conn, tmp_path, terminal_id):
        cfg = _terminal_config(Mode.RESEARCH, terminal_id)
        return RtbMcpServer(
            cfg,
            _connected(fake_mt5),
            authoring_context=_authoring_context(conn, tmp_path),
            verification_context=_verification_context(conn, tmp_path),
        )

    def test_an_undated_candidate_id_is_refused(
        self, fake_mt5, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        design = _design(strategy_id="cand-id-shape-01")
        campaign = _register_and_author(
            conn, tmp_path, design=design, design_id="20260804-design-cand-id-shape-01"
        )
        server = self._server(fake_mt5, conn, tmp_path, "research_cand_id_01")

        payload = _result_payload(
            server.dispatch(
                "freeze_and_mint",
                {
                    "design_id": "20260804-design-cand-id-shape-01",
                    "campaign_id": campaign.campaign_id,
                    "candidate_id": "cand-001",
                    "generation": 1,
                    "complexity_score": 1.0,
                },
            )
        )

        assert payload["ok"] is False
        assert payload["error"] == "InvalidIdentifierError"
        assert "candidate_id" in payload["message"]

    def test_no_diagnostic_backtest_runs_when_the_id_is_refused(
        self, fake_mt5, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        # THE REASON THE CHECK IS ORDERED FIRST. `freeze_and_mint` runs a
        # FRESH diagnostic backtest before it reaches any writer, so a
        # refusal placed after it would have spent a real tester run to
        # reject a name. Counted rather than assumed.
        design = _design(strategy_id="cand-id-shape-02")
        campaign = _register_and_author(
            conn, tmp_path, design=design, design_id="20260804-design-cand-id-shape-02"
        )
        calls: list[object] = []

        def _counting_diagnostic(ex5_path, inputs):
            calls.append((ex5_path, inputs))
            return ""

        cfg = _terminal_config(Mode.RESEARCH, "research_cand_id_02")
        server = RtbMcpServer(
            cfg,
            _connected(fake_mt5),
            authoring_context=_authoring_context(conn, tmp_path),
            verification_context=_verification_context(
                conn, tmp_path, diagnostic_fn=_counting_diagnostic
            ),
        )

        server.dispatch(
            "freeze_and_mint",
            {
                "design_id": "20260804-design-cand-id-shape-02",
                "campaign_id": campaign.campaign_id,
                "candidate_id": "cand-002",
                "generation": 1,
                "complexity_score": 1.0,
            },
        )

        assert calls == []

    def test_a_missing_argument_still_outranks_the_shape_check(
        self, fake_mt5, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        # Presence first, exactly as this handler already guaranteed. The
        # shape check slots in after it, never in front.
        design = _design(strategy_id="cand-id-shape-03")
        campaign = _register_and_author(
            conn, tmp_path, design=design, design_id="20260804-design-cand-id-shape-03"
        )
        server = self._server(fake_mt5, conn, tmp_path, "research_cand_id_03")

        payload = _result_payload(
            server.dispatch(
                "freeze_and_mint",
                {
                    "design_id": "20260804-design-cand-id-shape-03",
                    "campaign_id": campaign.campaign_id,
                    "candidate_id": "cand-003",
                    "generation": 1,
                },
            )
        )

        assert payload["error"] == "InvalidIdentifierError"


class TestDispatchSmokeRunCausality:
    """The T3.1 correction through the REAL adapter, on the REAL dispatch path.

    The smoke producer is the production service, wired exactly as the live
    session wires it, and the clock ADVANCES because the order of the runs is
    part of what is asserted. Only the terminal backtest is faked.
    """

    def test_the_latest_actual_run_through_dispatch_decides(
        self, fake_mt5, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        """FAIL -> PASS -> FAIL over UNCHANGED artifacts, one `run_smoke` each.

        The third run repeats the FIRST run's verdict. Deriving the row identity
        from the subject and the verdict alone made that a conflict against the
        first row, so the third result never became durable and the PASS in the
        middle stayed the current reading -- qualifying the version on a
        measurement the factory had already replaced. Every actual run now
        carries its own identity, so all three persist and the newest decides.
        """
        design = _structured_design(strategy_id="mcp-t31-causality-01")
        campaign = _register_and_author(
            conn,
            tmp_path,
            design=design,
            design_id="20260804-design-mcp-t31-causality-01",
        )
        library = _library_service(conn, tmp_path)
        measurements = [(False, 2), (True, 5), (False, 7)]

        def _next_smoke(ex5_path, inputs):
            del ex5_path, inputs
            passed, trades = measurements.pop(0)
            return SmokeReport(passed=passed, trades=trades)

        server = _library_server(
            fake_mt5,
            conn,
            tmp_path,
            campaign=campaign,
            library=library,
            terminal_id="research_t31_causality_01",
            smoke_fn=_next_smoke,
            smoke_now_fn=_advancing_now_fn(),
        )
        assert _result_payload(
            server.dispatch("compile_project", {"design_id": design_id_of(design)})
        )["ok"] is True

        runs = [
            _result_payload(server.dispatch("run_smoke", {"design_id": design_id_of(design)}))
            for _ in range(3)
        ]

        assert [run["passed"] for run in runs] == [False, True, False]
        assert [run["smoke_evidence"]["created"] for run in runs] == [True, True, True]
        assert len({run["smoke_evidence"]["run_identity"] for run in runs}) == 3
        assert conn.execute(
            "SELECT count(*) FROM strategy_library_native_smoke_receipts WHERE phase='observed'"
        ).fetchone() == (3,)

        freeze = _result_payload(
            server.dispatch(
                "freeze_and_mint",
                {
                    "design_id": design_id_of(design),
                    "campaign_id": campaign.campaign_id,
                    "candidate_id": "20260804-cand-mcp-t31-causality-01",
                    "generation": 1,
                    "complexity_score": 1.0,
                },
            )
        )

        assert freeze["status"] == "minted"
        qualification = freeze["publication"]["technical_qualification"]
        assert qualification["checks"]["smoke"]["state"] == "failed"
        assert qualification["checks"]["smoke"]["detail"]["trades"] == 7
        assert qualification["qualified"] is False


class TestDispatchRefusesASmokeItCannotClaim:
    """The claim/observation asymmetry, through the REAL adapter (T3.1).

    `run_smoke` is dispatched through `RtbMcpServer`, the sink is the seam the
    live session wires, and only the terminal backtest is faked. What the two
    tests here separate is which seam fault stops the tool and which one does
    not: a claim that cannot be persisted must cost NO backtest, while an
    observation fault must not destroy a measurement already taken.
    """

    def test_a_claim_fault_is_reported_and_no_backtest_is_dispatched(
        self, fake_mt5, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        design = _structured_design(strategy_id="mcp-t31-claimfail-01")
        campaign = _register_and_author(
            conn,
            tmp_path,
            design=design,
            design_id="20260804-design-mcp-t31-claimfail-01",
        )
        library = _library_service(conn, tmp_path)
        dispatched: list[Path] = []

        def _smoke(ex5_path: Path, inputs: dict[str, int | float | bool]) -> SmokeReport:
            dispatched.append(ex5_path)
            return SmokeReport(passed=True, trades=5)

        def _broken(_request: object) -> dict[str, object]:
            raise RuntimeError("C:/a/path/that must never travel into a tool result")

        server = _library_server(
            fake_mt5,
            conn,
            tmp_path,
            campaign=campaign,
            library=library,
            terminal_id="research_t31_claimfail_01",
            smoke_fn=_smoke,
            smoke_sink_callable=_broken,
        )
        assert _result_payload(
            server.dispatch("compile_project", {"design_id": design_id_of(design)})
        )["ok"] is True

        payload = _result_payload(
            server.dispatch("run_smoke", {"design_id": design_id_of(design)})
        )

        # The refusal is its own typed error, the operator is told, and the run
        # never reached the terminal: no backtest was spent on an unfilable run.
        assert payload["status"] == "error"
        assert payload["error"] == "SmokeEvidenceClaimError"
        assert "C:/a/path" not in payload["message"]
        assert dispatched == []
        assert conn.execute(
            "SELECT count(*) FROM strategy_library_native_smoke_receipts"
        ).fetchone() == (0,)

    def test_an_observation_fault_is_isolated_and_the_claim_stays_durable(
        self, fake_mt5, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        design = _structured_design(strategy_id="mcp-t31-obsfault-01")
        campaign = _register_and_author(
            conn,
            tmp_path,
            design=design,
            design_id="20260804-design-mcp-t31-obsfault-01",
        )
        library = _library_service(conn, tmp_path)

        def _failing_smoke(ex5_path, inputs):
            del ex5_path, inputs
            return SmokeReport(passed=False, trades=3)

        def _sink(request: object) -> dict[str, object]:
            if isinstance(request.evidence, SmokeEvidenceObservation):
                raise RuntimeError("the durable store refused the run's result")
            # The CLAIM goes to the production writer, so the durable half of the
            # run exists and the outstanding run is nameable afterwards.
            return library.record_native_smoke_evidence(
                request, now_utc="2020-02-02T00:00:00Z"
            )

        server = _library_server(
            fake_mt5,
            conn,
            tmp_path,
            campaign=campaign,
            library=library,
            terminal_id="research_t31_obsfault_01",
            smoke_fn=_failing_smoke,
            smoke_sink_callable=_sink,
        )
        assert _result_payload(
            server.dispatch("compile_project", {"design_id": design_id_of(design)})
        )["ok"] is True

        payload = _result_payload(
            server.dispatch("run_smoke", {"design_id": design_id_of(design)})
        )

        # The measurement is real and is reported; only the RESULT could not be
        # filed, which is exactly what the durable claim makes visible.
        assert payload["passed"] is False
        assert payload["trades"] == 3
        assert payload["smoke_evidence_claim"]["created"] is True
        assert payload["smoke_evidence"]["status"] == "failed"
        assert payload["smoke_evidence"]["error"] == "RuntimeError"
        assert conn.execute(
            "SELECT count(*) FROM strategy_library_native_smoke_receipts "
            "WHERE phase='claimed'"
        ).fetchone() == (1,)
        assert conn.execute(
            "SELECT count(*) FROM strategy_library_native_smoke_receipts "
            "WHERE phase='observed'"
        ).fetchone() == (0,)


class TestTheAuthoringDispatchesCarryTheTargetOwnedMagic:
    """Every authoring dispatch asks the TARGET's own identity what to run under.

    The adapter's half of work unit T4b, part 2 is the WIRING: it builds the
    target-owned magic authority from the SESSION's own database and hands it to
    `run_smoke`, `run_semantic` and `freeze_and_mint`, where a design that is not
    a provisioned reuse answers `None` and the dispatch stays exactly what it
    was. The authority's own criteria are covered where it lives
    (`test_strategy_library_materialization.py`); asserted here is that the
    adapter really installs it, on the session's connection, and that a refusal
    becomes an error envelope with NO dispatch.
    """

    @staticmethod
    def _spy(
        monkeypatch: pytest.MonkeyPatch, answers: dict[str, object]
    ) -> list[object]:
        """Replace the authority with a recorder answering from `answers`."""
        connections: list[object] = []

        class _Spy:
            def __init__(self, conn: sqlite3.Connection) -> None:
                connections.append(conn)

            def __call__(self, design_id: str) -> int | None:
                answer = answers[design_id]
                if isinstance(answer, Exception):
                    raise answer
                return answer  # type: ignore[return-value]

        monkeypatch.setattr(
            mcp_verification_module, "StrategyReuseMagicAuthority", _Spy
        )
        return connections

    def test_run_smoke_carries_the_magic_the_authority_answers(
        self, fake_mt5, conn: sqlite3.Connection, tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        design_id = "20260804-design-mcp-magic-smoke-01"
        design = _design(strategy_id="mcp-magic-smoke-01")
        _register_and_author(conn, tmp_path, design=design, design_id=design_id)
        captured: list[dict[str, object]] = []
        connections = self._spy(monkeypatch, {design_id: 4242})
        vctx = _verification_context(
            conn,
            tmp_path,
            smoke_fn=lambda ex5_path, inputs: (
                captured.append(dict(inputs)) or SmokeReport(passed=True, trades=5)
            ),
        )
        cfg = _terminal_config(Mode.RESEARCH, "research_verify_magic_01")
        server = RtbMcpServer(
            cfg,
            _connected(fake_mt5),
            authoring_context=_authoring_context(conn, tmp_path),
            verification_context=vctx,
        )

        assert _result_payload(
            server.dispatch("compile_project", {"design_id": design_id})
        )["ok"] is True
        smoke_result = _result_payload(server.dispatch("run_smoke", {"design_id": design_id}))

        assert smoke_result["passed"] is True
        assert connections == [conn]
        assert captured[0]["InpMagicNumber"] == 4242

    def test_run_semantic_carries_the_magic_the_authority_answers(
        self, fake_mt5, conn: sqlite3.Connection, tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        design_id = "20260804-design-mcp-magic-sem-01"
        design = _structured_design(strategy_id="mcp-magic-sem-01")
        _register_and_author(conn, tmp_path, design=design, design_id=design_id)
        captured: list[dict[str, object]] = []
        self._spy(monkeypatch, {design_id: 4242})
        vctx = _verification_context(
            conn,
            tmp_path,
            diagnostic_fn=lambda ex5_path, inputs: (
                captured.append(dict(inputs)) or _verifying_diagnostic_log()
            ),
        )
        cfg = _terminal_config(Mode.RESEARCH, "research_verify_magic_02")
        server = RtbMcpServer(
            cfg,
            _connected(fake_mt5),
            authoring_context=_authoring_context(conn, tmp_path),
            verification_context=vctx,
        )

        assert _result_payload(
            server.dispatch("compile_project", {"design_id": design_id})
        )["ok"] is True
        semantic = _result_payload(
            server.dispatch("run_semantic", {"design_id": design_id})
        )

        assert semantic["outcome"] == "VERIFIED"
        assert captured[0]["InpMagicNumber"] == 4242

    def test_a_refused_binding_dispatches_no_smoke_run(
        self, fake_mt5, conn: sqlite3.Connection, tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        design_id = "20260804-design-mcp-magic-refused-01"
        design = _design(strategy_id="mcp-magic-refused-01")
        _register_and_author(conn, tmp_path, design=design, design_id=design_id)
        dispatched: list[object] = []
        self._spy(
            monkeypatch,
            {
                design_id: StrategyMagicBindingRefusedError(
                    "the reuse link records no InpMagicNumber"
                )
            },
        )
        vctx = _verification_context(
            conn,
            tmp_path,
            smoke_fn=lambda ex5_path, inputs: (
                dispatched.append(ex5_path) or SmokeReport(passed=True, trades=5)
            ),
        )
        cfg = _terminal_config(Mode.RESEARCH, "research_verify_magic_03")
        server = RtbMcpServer(
            cfg,
            _connected(fake_mt5),
            authoring_context=_authoring_context(conn, tmp_path),
            verification_context=vctx,
        )

        assert _result_payload(
            server.dispatch("compile_project", {"design_id": design_id})
        )["ok"] is True
        payload = _result_payload(server.dispatch("run_smoke", {"design_id": design_id}))

        assert payload["status"] == "error"
        assert payload["error"] == "StrategyMagicBindingRefusedError"
        assert "records no InpMagicNumber" in payload["message"]
        assert dispatched == []

    def test_the_mint_re_run_carries_the_same_target_owned_magic(
        self, fake_mt5, conn: sqlite3.Connection, tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        design_id = "20260804-design-mcp-magic-mint-01"
        design = _structured_design(strategy_id="mcp-magic-mint-01")
        campaign = _register_and_author(conn, tmp_path, design=design, design_id=design_id)
        captured: list[dict[str, object]] = []
        self._spy(monkeypatch, {design_id: 4242})
        vctx = _verification_context(
            conn,
            tmp_path,
            diagnostic_fn=lambda ex5_path, inputs: (
                captured.append(dict(inputs)) or _verifying_diagnostic_log()
            ),
        )
        cfg = _terminal_config(Mode.RESEARCH, "research_verify_magic_04")
        server = RtbMcpServer(
            cfg,
            _connected(fake_mt5),
            authoring_context=_authoring_context(conn, tmp_path),
            verification_context=vctx,
        )

        assert _result_payload(
            server.dispatch("compile_project", {"design_id": design_id})
        )["ok"] is True
        minted = _result_payload(
            server.dispatch(
                "freeze_and_mint",
                {
                    "design_id": design_id,
                    "campaign_id": campaign.campaign_id,
                    "candidate_id": "20260804-cand-mcp-magic-mint-01",
                    "generation": 1,
                    "complexity_score": 1.0,
                },
            )
        )

        assert minted["status"] == "minted"
        assert captured[0]["InpMagicNumber"] == 4242

    def test_a_refused_binding_mints_nothing(
        self, fake_mt5, conn: sqlite3.Connection, tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        design_id = "20260804-design-mcp-magic-nomint-01"
        design = _structured_design(strategy_id="mcp-magic-nomint-01")
        campaign = _register_and_author(conn, tmp_path, design=design, design_id=design_id)
        dispatched: list[object] = []
        self._spy(
            monkeypatch,
            {design_id: StrategyMagicBindingRefusedError("the strategy row owns another magic")},
        )
        vctx = _verification_context(
            conn,
            tmp_path,
            diagnostic_fn=lambda ex5_path, inputs: (
                dispatched.append(ex5_path) or _verifying_diagnostic_log()
            ),
        )
        cfg = _terminal_config(Mode.RESEARCH, "research_verify_magic_05")
        server = RtbMcpServer(
            cfg,
            _connected(fake_mt5),
            authoring_context=_authoring_context(conn, tmp_path),
            verification_context=vctx,
        )

        assert _result_payload(
            server.dispatch("compile_project", {"design_id": design_id})
        )["ok"] is True
        payload = _result_payload(
            server.dispatch(
                "freeze_and_mint",
                {
                    "design_id": design_id,
                    "campaign_id": campaign.campaign_id,
                    "candidate_id": "20260804-cand-mcp-magic-nomint-01",
                    "generation": 1,
                    "complexity_score": 1.0,
                },
            )
        )

        assert payload["status"] == "error"
        assert payload["error"] == "StrategyMagicBindingRefusedError"
        assert dispatched == []
        assert conn.execute("SELECT count(*) FROM candidates").fetchone() == (0,)


class TestPendingLibraryReuseBlocksNativeMcpDispatch:
    def test_pending_marker_blocks_authoring_and_every_verify_or_mint_dispatch(
        self, fake_mt5, tmp_path: Path
    ) -> None:
        from tests.test_strategy_library_materialization import (
            _TARGET_DESIGN_ID,
            _library_repository,
            _prepare,
        )
        env = _prepare(tmp_path)
        version = _library_repository(env).get_version(env.version_id)
        assert version is not None
        _library_repository(env).register_pending_reuse_marker(
            design_id=_TARGET_DESIGN_ID,
            version_id=version.version_id,
            manifest_sha256=version.manifest_sha256,
            source_sha256=version.source_sha256,
            created_at_utc="2026-09-24T00:00:00Z",
        )
        external: list[str] = []
        context = _verification_context(
            env.conn,
            tmp_path,
            campaign=_bind(env.campaign),
            compile_fn=lambda _path: external.append("compile") or pytest.fail(
                "pending reuse must refuse before compiler callback"
            ),
            smoke_fn=lambda *_args: external.append("smoke") or pytest.fail(
                "pending reuse must refuse before smoke callback"
            ),
            diagnostic_fn=lambda *_args: external.append("semantic") or pytest.fail(
                "pending reuse must refuse before semantic callback"
            ),
        )
        server = RtbMcpServer(
            _terminal_config(Mode.RESEARCH, "research_pending_library_reuse"),
            _connected(fake_mt5),
            authoring_context=_authoring_context(
                env.conn, tmp_path, campaign=_bind(env.campaign)
            ),
            verification_context=context,
        )
        design_key = _TARGET_DESIGN_ID
        for tool in ("compile_project", "run_static_checks", "run_smoke", "run_semantic"):
            payload = _result_payload(server.dispatch(tool, {"design_id": design_key}))
            assert payload["ok"] is False, (tool, payload)
            assert payload["error"] == "StrategyMagicBindingRefusedError", (tool, payload)
        minted = _result_payload(server.dispatch("freeze_and_mint", {
            "design_id": design_key,
            "campaign_id": env.campaign.campaign_id,
            "candidate_id": "20260924-eurusd-m15-pending-reuse-001",
            "generation": 1,
            "complexity_score": 1.0,
        }))
        assert minted["ok"] is False
        assert minted["error"] == "StrategyMagicBindingRefusedError"
        authored = _result_payload(server.dispatch("write_project_file", {
            "design_id": design_key,
            "relpath": "reuse-target-h1.mq5",
            "content": "// ordinary authoring must remain blocked\\n",
        }))
        assert authored["ok"] is False
        assert "DesignRegistrationError" in authored["error"]
        assert external == []
        assert not (
            tmp_path / "generation" / design_key / "Experts" / "reuse-target-h1.mq5"
        ).exists()
        assert env.conn.execute(
            "SELECT COUNT(*) FROM strategy_library_pending_reuses WHERE design_id=?",
            (design_key,),
        ).fetchone() == (1,)
        assert env.conn.execute("SELECT COUNT(*) FROM candidates").fetchone() == (0,)
