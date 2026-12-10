"""The WHOLE production path, walked once with real wiring: authoring
through mint via `python -m rtb.mcp`'s own composition root, then that
SAME minted candidate through `python -m rtb.orchestrator`'s own, to
`APPROVED_FOR_DEMO`.

WHY THIS FILE EXISTS -- the defect CLASS, not two defects. An end-to-end
audit found two severe faults with an identical shape: two halves of the
system, each individually well tested, that were never exercised
TOGETHER on the real production path. 4122 green tests and the gated
real-terminal tests missed both.

1. `python -m rtb.mcp` in research mode opened an MT5 IPC session at
   bootstrap. `mt5.initialize()` cold-starts `terminal64.exe` inside the
   `MetaTrader5` C extension, and the tester launch guard tracks only
   PIDs its own `SubprocessRunner.run()` spawned -- so the server's OWN
   `run_smoke`/`run_semantic`, and therefore `freeze_and_mint`, were
   correctly refused against a foreign already-running terminal. The
   whole authoring -> mint path was dead. Missed because the gated live
   tests build `make_real_smoke_fn` in-process and never start the
   launcher, and `test_mcp_launcher.py` injects a fake MT5 API and never
   drove the surface far enough to notice.
2. `mint_generated_candidate()` wrote `lineage_strategy_id=None` while
   `freeze_approved_package()` refuses NULL, so `APPROVED_FOR_DEMO` was
   structurally unreachable. Missed because `test_flow_minting.py` never
   reached approval and `test_approval_gate.py` built its candidates
   with `CandidateRepository.create(lineage_strategy_id=...)` directly,
   always supplying the value the real writer did not.

Both are fixed. This file is the test that would have caught the CLASS.

## What is real here, and what is faked

REAL: `rtb.mcp.__main__._bootstrap()` (the actual composition root),
`RtbMcpServer.dispatch()` (the actual tool dispatch -- never the
`rtb.flow.*` functions behind it), the real static checker, the real
semantic evaluator, the real `rtb.campaign.usage.make_usage_fn` seam,
the real `rtb.flow.minting` writer, the real SQLite database and its
migrations, `rtb.orchestrator.__main__._drive()`/`main()`, the real
`run_candidate_pipeline()` gate chain, and the real approval gate.

FAKED, and ONLY these -- every one an external process/terminal
boundary:
- the injected `MetaTrader5` module (`FakeMT5`, `conftest.py`);
- the three research verify adapters `_bootstrap()` would otherwise
  build (`make_real_compile_fn`/`make_real_smoke_fn`/
  `make_real_diagnostic_fn`) -- they spawn MetaEditor/`terminal64.exe`;
- `TesterDeps.compile_ea_fn`/`run_backtest_fn`/`parse_report_fn` -- the
  same fake-tester DI seam `test_orchestrator_driver_front.py` and
  `test_orchestrator_integration.py` already use;
- `bootstrap.stage_candidate_artifacts()`, which copies the candidate's
  project directory into a REAL research terminal's own tree under
  `C:/MT5/Research-01/` (see `_fake_stage_candidate_artifacts` for why
  faking the staging rather than the terminal is what keeps this a unit
  test, and how it reproduces the real function's path contract exactly).

The `.mq5` source and the diagnostic log are REALISTIC, not stubs: the
source is `fixtures/mql5/good.mq5` (the fixture built to pass every
static-check row) and the log is two `SIGNAL_EVAL` records on two
distinct bars matching the design's own acceptance example -- so the
real static checker and the real semantic evaluator both pass honestly,
including the two-distinct-bar evidence floor
(`rtb.flow.semantics.MINIMUM_VERIFIED_MATCHING_BARS`).

## The join is the point

Stage 2 consumes the candidate id, the design id and the workspace stage
1 actually produced, out of the SAME database file. A test that minted
one candidate and approved a different, hand-built one would reproduce
exactly the blind spot this file exists to close.

Fixtures and fakes are DUPLICATED locally rather than imported across
test files, per this codebase's own established convention (see
`test_orchestrator_driver_front.py`'s module docstring). No
`@pytest.mark.mt5live`/`@pytest.mark.real_terminal` -- everything here
runs in the default suite, in about a second.
"""

# ruff: noqa: E501

from __future__ import annotations

import base64
import hashlib
import io
import json
import os
import re
import shutil
import sqlite3
import subprocess
import tempfile
import uuid
from contextlib import ExitStack, closing, contextmanager
from dataclasses import replace
from datetime import date, datetime, timedelta
from enum import StrEnum
from pathlib import Path
from types import SimpleNamespace

import pytest

import rtb.m1_capacity as m1_capacity
import rtb.mcp.__main__ as mcp_main
import rtb.orchestrator.__main__ as orchestrator_main
import rtb.orchestrator.autonomous as autonomous
import rtb.orchestrator.producers as orchestrator_producers
from rtb.api.routes.workflow import candidate_readiness
from rtb.campaign.montecarlo_gate import default_monte_carlo_criterion
from rtb.campaign.states import CandidateState
from rtb.campaign_scope import required_evaluation_windows
from rtb.doctor import professional_capture
from rtb.fidelity import ExecutionFidelityPolicy
from rtb.flow.deps import SmokeReport
from rtb.flow.models import (
    AcceptanceExample,
    ConditionScale,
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
    StrategyRequest,
)
from rtb.flow.staticcheck import run_static_checks
from rtb.mcp.server import RtbMcpServer
from rtb.native_report import parse_report_bytes
from rtb.operator_jobs.progress import JOB_ID_ENV, JOB_OWNER_ENV
from rtb.orchestrator.bootstrap import load_pipeline_config_file
from rtb.orchestrator.models import CandidateArtifacts
from rtb.orchestrator.models import TesterDeps as _TesterDeps
from rtb.orchestrator.producers import (
    ExploratoryBoundaryExecution,
    OwnedMt5ProfessionalBoundary,
    ProfessionalBoundaryExecution,
)
from rtb.owned_process import JobAccounting, JobMessage, OwnedProcessLauncher
from rtb.real_tick_admission import require_real_tick_admission
from rtb.registry.loader import TerminalRegistry
from rtb.registry.models import Mode, TerminalConfig
from rtb.robustness.config import MonteCarloConfig
from rtb.robustness.engine import run_monte_carlo
from rtb.robustness.input import extract_pnl_series
from rtb.storage import db
from rtb.storage.campaigns import (
    ApprovedPackageRepository,
    Campaign,
    CampaignRepository,
    CampaignRobustnessConfigRepository,
    CandidateCausalAuthorityRepository,
    CandidateRepository,
    ExecutionProfileRepository,
)
from rtb.storage.evidence import ProfessionalAttemptRepository, StagedOptimizationRepository
from rtb.storage.funnel import ExecutionFidelityRepository
from rtb.storage.generation_attempts import GenerationAttemptRepository
from rtb.storage.strategy_designs import StrategyDesignRepository
from rtb.storage.strategy_library import LIBRARY_CHECK_KINDS, LIBRARY_CHECK_STATES
from rtb.tester.attestation import (
    _MT5_PERIOD_CODES,
    DependencyObservation,
    IndependentTickEvidenceReader,
    TickRecord,
    TickStreamEvidence,
    _parse_owned_tick_segments,
    canonical_attestation_frame,
    canonical_tick_stream,
    decode_owned_journal,
    extract_attestation_frames,
    reconstruct_owned_attestation,
    verify_attestation_frames,
)
from rtb.tester.errors import ProcessLaunchError
from rtb.tester.exploratory import ExploratoryExecutionReceipt, ExploratoryReservation
from rtb.tester.journal import RotatingJournal
from rtb.tester.professional_profile import canonical_symbol_contract_sha256
from rtb.tester.profile_probe import (
    CaptureBlocked,
    capture_evaluation_manifest_owned,
    profile_capture_status,
)
from rtb.tester.receipt import EffectiveRunInputs
from rtb.tester.receipt import TesterExecutionReceipt as _TesterExecutionReceipt
from rtb.tester.report import BacktestMetrics, BacktestReport
from rtb.tester.report import TesterDeal as _TesterDeal
from rtb.tester.tick_divergence import build_tick_segment_evidence, parse_tick_segment_evidence_json
from rtb.tester.tickdata import (
    CoverageChunk,
    CoverageWindow,
    DatasetWindow,
    EvaluationDatasetManifestV3,
    RealTickCoverage,
    canonical_evaluation_manifest_json,
    parse_evaluation_dataset_manifest,
)
from rtb.walkforward.professional import build_forward_windows
from tests.conftest import read_kernel_version
from tests.cost_stress_fixtures import TEST_COST_STRESS, TEST_NATIVE_COST_FACTS
from tests.test_backtest_snapshot import write_native_report
from tests.test_professional_evidence import _profile

_KERNEL_VERSION = read_kernel_version()
_GOOD_SOURCE = (
    Path(__file__).resolve().parent / "fixtures" / "mql5" / "good.mq5"
).read_text(encoding="utf-8")

_SYMBOL = "EURUSD"
_PERIOD = "M15"
_LIVE_SYMBOL = "EURUSD"
_LIVE_PERIOD = "M5"
_LIVE_PARAMETER_NAME = "DisplacementAtrPct"
_LIVE_TRAIN_START = "2019-01-01T00:00:00Z"
_LIVE_TRAIN_END = "2020-07-31T00:00:00Z"
_LIVE_VALIDATION_START = "2020-08-01T00:00:00Z"
_LIVE_VALIDATION_END = "2020-08-28T00:00:00Z"
_LIVE_OOS_START = "2020-08-31T00:00:00Z"
_LIVE_OOS_END = "2020-09-04T00:00:00Z"
_LIVE_TRAIN_DAYS = 578
_LIVE_VALIDATION_DAYS = 28
_TECHNICAL_CONTROL_SOURCE_PATH = (
    Path(__file__).resolve().parent / "fixtures" / "mql5" / "technical_control_m15.mq5"
)
_TECHNICAL_CONTROL_SOURCE_SHA256 = (
    "51a5e0a2806d4623cd91ce7ee9cf44d1ba4a36facb587e187a8dd475b7124cae"
)
_TECHNICAL_TRAIN_START = "2020-01-01T00:00:00Z"
_TECHNICAL_TRAIN_END = "2020-01-20T00:00:00Z"
_TECHNICAL_VALIDATION_START = "2020-01-21T00:00:00Z"
_TECHNICAL_VALIDATION_END = "2020-01-26T00:00:00Z"
_TECHNICAL_OOS_START = "2020-01-27T00:00:00Z"
_TECHNICAL_OOS_END = "2020-01-31T00:00:00Z"
_TREND_PULLBACK_SOURCE_PATH = (
    Path(__file__).resolve().parent / "fixtures" / "mql5" / "trend_pullback_h1.mq5"
)
_TREND_PULLBACK_SOURCE_SHA256 = "fa53a56a370ebf8e1e0240c3d5b9f7113397c7a44439baabd87938bbde8b436d"
_ICT_SILVER_BULLET_SOURCE_PATH = (
    Path(__file__).resolve().parent / "fixtures" / "mql5" / "ict_silver_bullet_m5.mq5"
)
# Frozen only after the RED source-absence threat and before live/OOS.
_ICT_SILVER_BULLET_SOURCE_SHA256 = (
    "2f87ad10e31592d1e405fcd16e1a44988b8b92dea74cc304e0de3a9f8c39b67f"
)
_REPOSITORY_ATTRIBUTES_PATH = Path(__file__).resolve().parents[2] / ".gitattributes"

# The fake research terminal's own tree. Kept identical to
# `test_orchestrator_launcher.py::_RESEARCH_TREE`: `rtb.tester.guard.
# approve()`'s `research_prefix` check is real, never CLI-overridable and
# never monkeypatched here, so every terminal this file registers must
# live under `C:/MT5/Research-`. Nothing is ever WRITTEN there -- see
# `_fake_stage_candidate_artifacts`.
_RESEARCH_TREE = "C:/MT5/Research-01"

_LIMITS = {
    "max_candidates": 1000,
    "max_generations": 1000,
    "max_optimization_passes": 1000,
    "max_campaign_runtime_seconds": 1_000_000,
    "max_parameter_count": 1000,
    "max_strategy_complexity_score": 1000.0,
}

# Both launchers read a wall clock through their own `_now_utc_iso()`.
# Both are pinned here, and the campaign's own `created_at_utc` is placed
# a fixed distance before them, so `elapsed_runtime_seconds` (computed by
# the REAL `rtb.campaign.usage` / `bootstrap.compose_campaign_usage`
# seams, which raise on a negative value and feed the real
# `max_campaign_runtime_seconds` ceiling) is a small, deterministic
# positive number instead of "however long ago 2020 was".
_CAMPAIGN_CREATED_AT = "2020-01-25T00:00:00Z"
_MCP_NOW = "2020-02-02T00:00:00+00:00"  # mint time:  elapsed 691_200 s
_MCP_NOW_CANONICAL = "2020-02-02T00:00:00Z"  # the SAME instant, in the clock's own form
_ORCHESTRATOR_NOW_BASE = "2020-02-03T00:00:00Z"  # drive:  elapsed 777_60x s

# `mint_generated_candidate()` persists `params_json` as
# `{p.name: p.default for p in design.parameters}`, so the optimization
# axis and the sensitivity perturbation below must name THIS parameter --
# the candidate's params come from the design, not from a test literal.
_PARAMETER_NAME = "FastPeriod"

_OPTIMIZATION_GRID_SIZE = 3
"""`2 * n_steps + 1` for the `n_steps: 1` axis `_config_body()` declares."""


# ---------------------------------------------------------------------------
# The design + the two realistic artifacts the real checkers consume
# ---------------------------------------------------------------------------


def _design(
    *,
    strategy_id: str,
    # DEFAULT `(Direction.LONG,)`, and that is a fact about THIS fixture rather
    # than a convenience: it states a LONG-ONLY strategy in its own fields.
    # `signals.entry_description` is "Fast MA crosses above the prior bar's
    # value" (a long ENTRY and nothing else), its single `acceptance_examples`
    # entry reads `expect="opens long"` with `expected_long_signal=True`, and
    # `_verifying_diagnostic_log()` -- the fake authoring-semantic evidence the
    # real verifier is fed here -- reports `signal=long` on both bars. Every
    # request built around this design (`_walk_authoring_to_mint()`,
    # `test_unattended_mission_stdio._bundle()`/`_legacy_bundle()`) declares
    # `directions=frozenset({Direction.LONG})` as well, so the declaration names
    # a direction those fields already state rather than inventing one.
    # `None` stays accepted and builds the undeclared/historical shape for a
    # caller that means to test it; SHORT or BOTH would be explicit overrides.
    declared_directions: tuple[Direction, ...] | None = (Direction.LONG,),
) -> StrategyDesign:
    """A model-valid design whose ONE acceptance example is
    machine-checkable (`conditions` + `expected_long_signal`), so the
    real semantic evaluator has something to verify rather than
    reporting `NOT_APPLICABLE` -- which `freeze_and_mint` rejects
    (audit finding G2.3). Its single parameter is what the candidate's
    `params_json` will be minted from, hence `_PARAMETER_NAME`."""
    return StrategyDesign(
        schema_version=1,
        strategy_id=strategy_id,
        market=MarketSpec(symbol=_SYMBOL, timeframe=_PERIOD),
        declared_directions=declared_directions,
        behavior="Moving-average crossover; the production-path integration fixture.",
        signals=SignalSpec(
            entry_description="Fast MA crosses above the prior bar's value.",
            exit_description="Kernel-managed; no explicit exit signal in this fixture.",
        ),
        risk=PositionSizing(mode=PositionSizingMode.FIXED_LOT, fixed_lot=0.10),
        execution=ExecutionSettings(evaluate_on=EvaluationTiming.CLOSED_BAR, max_positions=1),
        required_capabilities=(),
        parameters=(
            ParameterDefinition(
                name=_PARAMETER_NAME,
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
                example_id="ex-crossover",
                given="fast MA crosses above the prior bar's value",
                expect="opens long",
                conditions={"fast_ma": 1.2345},
                expected_long_signal=True,
            ),
        ),
    )


def _verifying_diagnostic_log() -> str:
    """Two `SIGNAL_EVAL` records on two DISTINCT bars, both matching the
    design's acceptance condition and reporting `signal=long`. Two is
    not decoration: `freeze_and_mint`'s evidence floor
    (`MINIMUM_VERIFIED_MATCHING_BARS`) refuses to mint on a single
    coincidental bar, and the kernel version is read from the real
    kernel because `parse_diagnostic_log()` rejects any mismatch."""
    return "\n".join(
        (
            f"RTB|{_KERNEL_VERSION}|SIGNAL_EVAL|bar_time=2024.01.02 09:45:00;shift=1;"
            "signal=long;own_count=0;max_positions=1;lot=0.10;fast_ma=1.2345;end=1",
            f"RTB|{_KERNEL_VERSION}|SIGNAL_EVAL|bar_time=2024.01.02 10:00:00;shift=1;"
            "signal=long;own_count=0;max_positions=1;lot=0.10;fast_ma=1.2345;end=1",
        )
    )


def _fake_compile_fn(mq5_path: Path) -> Path:
    """Stands in for `make_real_compile_fn()`'s spawned MetaEditor: it
    produces the `.ex5` beside the source, which is all the rest of the
    verify pipeline (the compile receipt, the mint's own re-hash, and
    stage 2's `.ex5` artifact) actually reads."""
    ex5_path = mq5_path.with_suffix(".ex5")
    source_digest = hashlib.sha256(mq5_path.read_bytes()).digest()
    ex5_path.write_bytes(b"fake-compiled-ex5-bytes:" + source_digest)
    return ex5_path


# ---------------------------------------------------------------------------
# Stage 2 fakes: the tester DI seam + the terminal-tree staging boundary
# ---------------------------------------------------------------------------


class FakeCompiler:
    """Fakes `TesterDeps.compile_ea_fn` -- mirrors
    `test_orchestrator_driver_front.py::FakeCompiler`."""

    def __init__(self, script: list[Path | BaseException]) -> None:
        self._script = list(script)
        self.calls: list[SimpleNamespace] = []

    def compile_ea_fn(self, approved, mq5_path, *, cwd=None) -> Path:
        call_number = len(self.calls)
        self.calls.append(SimpleNamespace(approved=approved, mq5_path=mq5_path, cwd=cwd))
        entry = self._script[min(call_number, len(self._script) - 1)]
        if isinstance(entry, BaseException):
            raise entry
        return entry


class FakeTester:
    """Fakes `run_backtest_fn`/`parse_report_fn` at the `TesterDeps`
    seam -- mirrors `test_orchestrator_driver_front.py::FakeTester`
    exactly. `script` is consumed one entry per call, in order; once
    exhausted, the LAST entry repeats forever."""

    def __init__(self, script: list[BacktestReport | BaseException]) -> None:
        self._script = list(script)
        self.calls: list[SimpleNamespace] = []

    def _entry_for(self, call_number: int) -> BacktestReport | BaseException:
        return self._script[min(call_number, len(self._script) - 1)]

    def run_backtest_fn(
        self, approved, ex5_path, *, symbol, period, from_date, to_date, inputs=None, cwd=None,
        **kwargs,
    ) -> Path:
        call_number = len(self.calls)
        self.calls.append(
            SimpleNamespace(
                symbol=symbol, period=period, from_date=from_date, to_date=to_date,
                inputs=dict(inputs or {}), cwd=cwd, model=kwargs.get("model"),
            )
        )
        entry = self._entry_for(call_number)
        if isinstance(entry, BaseException):
            raise entry
        # A REAL file with a FAITHFUL rendering of the scripted report, exactly as
        # every other initial-driver fake now does: the durable extension retains
        # this dispatch's own bytes and refuses a run whose retained bytes do not
        # parse to the report being ingested, so a path to nothing could never be
        # honest under that rule.
        return write_native_report(entry, f"fake-report-{call_number}.htm")

    def parse_report_fn(self, path: Path) -> BacktestReport:
        return parse_report_bytes(Path(path).read_bytes())


def _make_report(
    n_trades: int = 40, max_drawdown: float = 0.0, *, symbol: str = _SYMBOL
) -> BacktestReport:
    """`n_trades` ROUND-TURN trades (each an `in`+`out` deal pair) --
    duplicated from `test_orchestrator_driver_front.py::_make_report()`:
    a one-leg-per-trade report would starve `extract_pnl_series()`'s
    paired-trade extraction, which the Monte-Carlo and sensitivity gates
    both require >= 30 pairs from."""
    profits = [25.0] * n_trades
    if max_drawdown:
        profits[1] = -max_drawdown
        profits[2] += 25.0 + max_drawdown
    deals: list[_TesterDeal] = []
    ticket = 1
    base_time = datetime(2020, 1, 1)
    balance = 10000.0
    for i in range(n_trades):
        deals.append(
            _TesterDeal(
                time=base_time + timedelta(hours=2 * i), deal=ticket, symbol=symbol,
                type="buy", direction="in", volume=1.0, price=1.1000, order=ticket,
                commission=0.0, swap=0.0, profit=0.0, balance=10000.0, comment="",
            )
        )
        ticket += 1
        balance += profits[i]
        deals.append(
            _TesterDeal(
                time=base_time + timedelta(hours=2 * i + 1), deal=ticket, symbol=symbol,
                type="sell", direction="out", volume=1.0, price=1.1025, order=ticket,
                commission=0.0, swap=0.0, profit=profits[i], balance=balance,
                comment="",
            )
        )
        ticket += 1
    gross_profit = sum(value for value in profits if value > 0)
    gross_loss = sum(value for value in profits if value < 0)
    metrics = BacktestMetrics(
        total_net_profit=sum(profits), gross_profit=gross_profit, gross_loss=gross_loss,
        profit_factor=gross_profit / abs(gross_loss) if gross_loss else 999.0,
        expected_payoff=sum(profits) / n_trades, total_trades=n_trades,
        max_drawdown=max_drawdown,
        max_drawdown_percent=max_drawdown / 10025.0 * 100.0,
    )
    # Native shape: the deposit is NOT a deal; the parser records it as the opening pair
    # (TEST-ONLY capital matching the fixture's 10000.0 running balance).
    return BacktestReport(
        metrics=metrics, deals=tuple(deals),
        opening_balance=10000.0, opening_balance_at=base_time - timedelta(hours=1),
    )


def test_report_fixture_deals_reproduce_declared_drawdown() -> None:
    report = _optimization_probe_report()
    persisted = tuple(SimpleNamespace(
        seq=index, type=deal.type, direction=deal.direction, symbol=deal.symbol,
        volume=deal.volume, position_id=None, deal_ticket=deal.deal,
        time_value=deal.time.isoformat(), price=deal.price, commission=deal.commission,
        swap=deal.swap, profit=deal.profit, balance=deal.balance,
    ) for index, deal in enumerate(report.deals))
    config = MonteCarloConfig(n_simulations=100, seed=12345)
    series = extract_pnl_series(persisted, config)
    balance = peak = series.starting_balance
    observed_drawdown = 0.0
    for profit in series.net_pnl:
        balance += profit
        peak = max(peak, balance)
        observed_drawdown = max(observed_drawdown, peak - balance)
    assert sum(series.net_pnl) == report.metrics.total_net_profit
    assert observed_drawdown == report.metrics.max_drawdown == 10.0
    result = run_monte_carlo(series, config)
    assert result.dd_p90 == 10.0
    assert default_monte_carlo_criterion(result, report.metrics.max_drawdown)


def _optimization_probe_report(n_trades: int = 40) -> BacktestReport:
    """A profitable report with a small POSITIVE drawdown, used ONLY for
    the optimization grid's per-point dispatch: the default MAR-like
    objective is non-selectable for `max_drawdown <= 0`."""
    return _make_report(n_trades=n_trades, max_drawdown=10.0)


def _full_chain_tester(
    *, professional: bool = False, symbol: str = _SYMBOL
) -> FakeTester:
    """call 0: smoke; call 1: the SMOKE_TEST_PASSED -> BACKTESTED
    in-sample backtest; calls 2..4: the BACKTESTED -> OPTIMIZED grid;
    everything after: the zero-drawdown report, repeated forever (OOS,
    walk-forward, sensitivity). Same script shape as
    `test_orchestrator_driver_front.py::
    test_full_generated_to_approved_chain_over_fakes`."""
    optimization = [] if professional else [
        _optimization_probe_report()
    ] * _OPTIMIZATION_GRID_SIZE
    return FakeTester(
        [_make_report(symbol=symbol), _make_report(symbol=symbol)]
        + optimization
        + [_make_report(symbol=symbol)]
    )


@contextmanager
def _fake_stage_candidate_artifacts(*, approved, artifacts: CandidateArtifacts):
    """Stands in for `rtb.orchestrator.bootstrap.stage_candidate_
    artifacts()` -- the ONE production step this file cannot run for
    real, and the reason is the terminal, not the code: the real
    function `shutil.copytree()`s the candidate's project directory into
    `<terminal_dir>/MQL5/Experts/rtb-generation/<design_id>/`, and
    `approved.path` is necessarily under `C:/MT5/Research-` because
    `rtb.tester.guard.approve()`'s `research_prefix` is real and has no
    override path. On a developer box that is a genuine MT5
    installation, not a disposable fixture. Faking the STAGING rather
    than the terminal is the same choice `test_orchestrator_launcher.py`
    makes for its own `_fake_stage_candidate_artifacts`.

    Unlike that one, this fake does not yield `artifacts` unchanged: the
    tests here run the REAL `run_candidate_pipeline()`, whose
    `_step_generated()` research-tree confinement guard refuses any
    `mq5_path` that does not resolve under `approved.path`'s own
    directory tree. So this reproduces the real function's PATH
    CONTRACT byte for byte -- `<terminal_dir>/MQL5/Experts/
    rtb-generation/<project_dir_name>/Experts/<name>.{mq5,ex5}`,
    derived exactly as `bootstrap.stage_candidate_artifacts()` derives
    it -- while performing no filesystem I/O at all. Nothing reads those
    files: `compile_ea_fn` and `run_backtest_fn` are both faked, and the
    confinement guard itself is purely lexical (`os.path.realpath`,
    which never requires the path to exist)."""
    assert artifacts.mq5_path is not None
    terminal_dir = Path(approved.path).parent
    project_dir_name = artifacts.mq5_path.parent.parent.name
    staged_mq5_path = (
        terminal_dir
        / "MQL5"
        / "Experts"
        / "rtb-generation"
        / project_dir_name
        / "Experts"
        / artifacts.mq5_path.name
    )
    yield replace(
        artifacts,
        mq5_path=staged_mq5_path,
        ex5_path=staged_mq5_path.with_suffix(".ex5"),
    )


@contextmanager
def _passthrough_candidate_artifacts(*, approved, artifacts: CandidateArtifacts):
    """Keep the real minted bytes visible when testing selected-generation reuse."""
    del approved
    yield artifacts


# ---------------------------------------------------------------------------
# Shared setup
# ---------------------------------------------------------------------------


@pytest.fixture
def rtb_db_path(tmp_path: Path) -> Path:
    """A real, migrated database file -- the ONE artifact both stages
    share. Both launchers open it themselves; nothing here hands either
    of them a connection."""
    path = tmp_path / "rtb.db"
    conn = db.connect(path)
    conn.close()
    return path


def _terminal_config(terminal_id: str = "research_01") -> TerminalConfig:
    return TerminalConfig(
        id=terminal_id, path=f"{_RESEARCH_TREE}/terminal64.exe", mode=Mode.RESEARCH, installed=True
    )


def _registry(*configs: TerminalConfig) -> TerminalRegistry:
    return TerminalRegistry(list(configs))


def _make_campaign(conn: sqlite3.Connection, *, campaign_id: str) -> Campaign:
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
        created_at_utc=_CAMPAIGN_CREATED_AT,
    )


def _seed_campaign(db_path: Path, *, campaign_id: str) -> Campaign:
    conn = db.connect(db_path)
    try:
        return _make_campaign(conn, campaign_id=campaign_id)
    finally:
        conn.close()


class _CapturedProcess:
    ownership_verified = True
    termination_applied = False

    def __init__(self, output: str = "") -> None:
        self.output = output

    def resume(self) -> None: pass

    def poll_tree(self) -> None: pass

    def request_termination(self) -> None:
        self.termination_applied = True

    def communicate_tree(self, **_kwargs) -> tuple[int, str, str]:
        return 0, self.output, ""

    def close(self) -> None: pass


def _window_ticks(start_utc: str) -> tuple[TickRecord, ...]:
    from rtb.tester.mql_tick_reader import MQL_TICK_CHANGED_FIELDS

    instant = datetime.fromisoformat(start_utc.replace("Z", "+00:00"))
    return tuple(TickRecord(
        int(value.timestamp()), int(value.timestamp() * 1000),
        1.0, ask, 0.0, 0, 0.0, MQL_TICK_CHANGED_FIELDS["ask"],
    ) for value, ask in (
        (instant, 1.1), (instant + timedelta(milliseconds=1), 1.2),
        (instant + timedelta(days=1), 1.3),
    ))


def _window_tick_evidence(start_utc: str):
    return canonical_tick_stream(_window_ticks(start_utc))


def _segment_journal(evidence, attempt: str, reservation: str) -> bytes:
    payload = json.loads(evidence.canonical_json())
    common = {"schema": "rtb.tick-segment-frame/v2", "attempt_id": attempt,
              "reservation_sha256": reservation}
    millis = lambda value: int(datetime.fromisoformat(  # noqa: E731
        value.replace("Z", "+00:00")).timestamp() * 1000)
    frames = [{
        **common, "event": "START", "symbol": payload["symbol"], "period": 15,
        "start_msc": millis(payload["start_utc"]), "end_msc": millis(payload["end_utc"]),
    }]
    frames.extend({
        **common, "event": "SEGMENT", "index": index,
        "start_msc": millis(segment.pop("start_utc")),
        "end_msc": millis(segment.pop("end_utc")), **segment,
    } for index, segment in enumerate(payload["segments"]))
    frames.append({**common, "event": "END", "segments": len(payload["segments"])})
    return "\n".join(
        "RTB_TICK_SEGMENT|" + json.dumps(frame, separators=(",", ":"))
        for frame in frames).encode()


class _CaptureLauncher:
    def __init__(self, profile, refusal: str | None = None) -> None:
        self.profile, self.refusal = profile, refusal

    def owner_exists(self, _owner: str) -> bool:
        return False

    def start(self, _owner, argv, **_kwargs) -> _CapturedProcess:
        if "--manifest-child" not in argv:
            return _CapturedProcess()
        request = json.loads(base64.urlsafe_b64decode(argv[-1]).decode())
        windows = tuple(tuple(window) for window in request["windows"])
        identities = {window: _window_tick_evidence(window[0]) for window in windows}
        snapshot = canonical_evaluation_manifest_json(
            EvaluationDatasetManifestV3(
                3,
                "research_01",
                self.profile.terminal_build,
                4,
                request["symbol"].casefold(),
                canonical_symbol_contract_sha256(self.profile),
                request["period"],
                tuple(DatasetWindow(start, end, identities[(start, end)].count,
                                    identities[(start, end)].digest)
                      for start, end in windows),
                RealTickCoverage(
                    1,
                    tuple(
                        CoverageWindow(
                            start,
                            end,
                            1,
                            1,
                            (),
                            (CoverageChunk(start, end, 1, 1, 1,
                                           identities[(start, end)].digest),),
                        )
                        for start, end in windows
                    ),
                ),
            )
        )
        payload = json.loads(snapshot)
        if self.refusal == "legacy-v2":
            payload["manifest_version"] = 2
            payload.pop("real_tick_coverage")
        elif self.refusal == "incomplete":
            coverage = payload["real_tick_coverage"]["windows"][0]
            missing = {"start_utc": coverage["start_utc"], "end_utc":
                       coverage["start_utc"].replace("00:00:00Z", "00:01:00Z")}
            coverage.update(covered_minutes=0, missing_ranges=[missing])
            coverage["chunks"][0]["covered_minutes"] = 0
        elif self.refusal in {"stale", "mismatched"}:
            field, value = ("terminal_id", "research_02") if self.refusal == "stale" else (
                "symbol", "other")
            payload[field] = value
        elif self.refusal == "unbound":
            payload["windows"].pop()
            payload["real_tick_coverage"]["windows"].pop()
        snapshot = json.dumps(payload, sort_keys=True, separators=(",", ":"))
        frames = [
            json.dumps(
                {
                    "kind": "progress",
                    "window_start_utc": start,
                    "window_end_utc": end,
                    "chunk_index": index,
                    "observed_count": 1,
                },
                sort_keys=True,
                separators=(",", ":"),
            )
            for index, (start, end) in enumerate(windows)
        ]
        frames.append(json.dumps(
            {"kind": "result", "manifest": snapshot}, sort_keys=True, separators=(",", ":")
        ))
        return _CapturedProcess("\n".join(frames))


def _capture_professional_campaign(
    db_path: Path,
    *,
    campaign_id: str,
    config_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    symbol: str = _SYMBOL,
    period: str = _PERIOD,
    scope_year: int = 2020,
    refusal: str | None = None,
) -> Campaign:
    profile = replace(_profile(), symbol=symbol)
    values = json.loads(profile.canonical_json())
    declarations = {
        name: values[name]
        for name in "model deposit tester_agent commission_per_lot slippage_points sessions "
        "timezone dataset_snapshot_json dataset_sha256".split()
    }
    declarations.update(symbol=symbol, base_symbol=symbol)
    observed = {
        name: values[name]
        for name in "currency leverage terminal_build broker data_server account_mode symbol "
        "symbol_suffix symbol_digits point contract_size volume_min volume_max volume_step "
        "stops_level_points freeze_level_points spread_points swap_long swap_short".split()
    }
    # TEST-ONLY observed native cost facts (T3a/T3c) for the synthetic terminal.
    observed.update(TEST_NATIVE_COST_FACTS)
    configs = load_pipeline_config_file(config_path)
    real_available = professional_capture.require_profile_capture_available
    real_capture = professional_capture.capture_profile
    with monkeypatch.context() as external:
        external.setenv("RTB_PROFESSIONAL_EVIDENCE_KEY", "ab" * 32)
        external.setattr(
            professional_capture,
            "require_profile_capture_available",
            lambda conn, terminal, **kwargs: real_available(
                conn, terminal, inventory=lambda: (), **kwargs
            ),
        )
        external.setattr(
            professional_capture,
            "capture_profile",
            lambda conn, terminal, supplied, **kwargs: real_capture(
                conn,
                terminal,
                supplied,
                inventory=lambda: (),
                observer=lambda *_args: observed,
                close_main_window=lambda _pid: True,
                **kwargs,
            ),
        )
        external.setattr(
            professional_capture,
            "datetime",
            SimpleNamespace(
                now=lambda _zone: datetime.fromisoformat(
                    _CAMPAIGN_CREATED_AT.replace("Z", "+00:00")
                )
            ),
        )
        with db.connect(db_path) as conn:
            result = professional_capture.capture_professional_campaign(
                conn,
                _terminal_config(),
                professional_capture.ProfessionalCampaignRequest(
                    campaign_id,
                    {},
                    _LIMITS,
                    f"{scope_year}-01-01T00:00:00Z",
                    f"{scope_year + 1}-01-01T00:00:00Z",
                    f"{scope_year + 1}-01-01T00:00:00Z",
                    f"{scope_year + 1}-06-01T00:00:00Z",
                    f"{scope_year + 1}-06-01T00:00:00Z",
                    f"{scope_year + 2}-01-01T00:00:00Z",
                    symbol,
                    period,
                    "real-ticks-only",
                    5.0,
                ),
                declarations,
                configs,
                launcher=_CaptureLauncher(profile, refusal),
            )

    with db.connect(db_path) as conn:
        campaign = CampaignRepository(conn).get(result.public_campaign_id)
        windows = required_evaluation_windows(campaign, configs)
        profiles = ExecutionProfileRepository(conn)
        projection = profiles.runtime_projection(result.profile_id)
        binding = profiles.project_for_campaign(campaign.id)
        manifest = parse_evaluation_dataset_manifest(
            projection.runtime_profile.dataset_snapshot_json
        )
        assert next(
            item for item in profiles.list_stored() if item.record.id == result.profile_id
        ).readiness == "READY"
        assert manifest.manifest_version == 3
        assert tuple((window.start_utc, window.end_utc) for window in manifest.windows) == windows
        assert len(result.real_tick_coverage) == len(windows)
        assert binding.profile_sha256 == projection.campaign_profile_sha256
        assert projection.runtime_profile_sha256 == projection.runtime_profile.canonical_sha256()
        status = profile_capture_status(conn, result.capture_operation_id)
        started = datetime.fromisoformat(str(status["started_at_utc"]).replace("Z", "+00:00"))
        deadline = datetime.fromisoformat(str(status["deadline_at_utc"]).replace("Z", "+00:00"))
        assert status["budget_seconds"] == 5.0 and deadline == started + timedelta(seconds=5)
        assert status["state"] == "succeeded" and status["progress_records"] == len(windows)
        assert (
            CampaignRobustnessConfigRepository(conn)
            .get(campaign.id)
            .real_tick_admission_policy
            == "real-ticks-only"
        )
        require_real_tick_admission(
            conn,
            campaign.id,
            terminal_id="research_01",
            symbol=symbol,
            period=period,
            windows=windows,
        )
        return campaign


def _live_design(*, strategy_id: str) -> StrategyDesign:
    """Frozen user-authorized EURUSD ICT Silver Bullet authority.

    Declares BOTH directions because both are STATED here -- the behavior says
    "Symmetric ... execution", and its two acceptance examples are the explicit
    pair (`ex-ict-silver-bullet-long` expects a long signal and NO short one,
    `ex-ict-silver-bullet-short` the reverse). This is the one fixture in this
    module that may declare BOTH, and it does so from those examples rather
    than from a general default."""
    return StrategyDesign(
        schema_version=2,
        strategy_id=strategy_id,
        market=MarketSpec(symbol=_LIVE_SYMBOL, timeframe=_LIVE_PERIOD),
        declared_directions=(Direction.LONG, Direction.SHORT),
        behavior=(
            "Symmetric M5 Silver Bullet execution under confirmed H1 fractal/BOS bias, "
            "DST-safe New York killzones, liquidity sweep, displacement, three-candle "
            "FVG, and a closed-bar return to its midpoint."
        ),
        signals=SignalSpec(
            entry_description=(
                "In a pinned New York 02-05, 10-11, or 14-15 window, require H1 "
                "two-swing structure and BOS, a sweep of the prior 12 closed M5 "
                "extremes with close-back, middle-candle displacement at the frozen "
                "ATR multiple, a three-closed-candle FVG, then midpoint return within "
                "12 closed bars."
            ),
            exit_description=(
                "Stop beyond the sweep/FVG boundary plus 0.1 ATR14 and target fixed "
                "at two times initial risk."
            ),
        ),
        risk=PositionSizing(mode=PositionSizingMode.FIXED_LOT, fixed_lot=0.10),
        execution=ExecutionSettings(
            evaluate_on=EvaluationTiming.CLOSED_BAR, max_positions=1,
        ),
        required_capabilities=(),
        parameters=(
            ParameterDefinition(
                name=_LIVE_PARAMETER_NAME,
                type=ParameterType.INT,
                default=150,
                minimum=125,
                maximum=175,
                step=25,
                optimizable=True,
            ),
            ParameterDefinition(
                name="ServerUtcOffsetMinutes",
                type=ParameterType.INT,
                default=0,
                minimum=0,
                maximum=0,
                step=1,
                optimizable=False,
            ),
        ),
        assumptions=(
            "ServerUtcOffsetMinutes must equal the immutable execution-profile "
            "timezone authority; the live proof pins UTC and therefore value zero.",
        ),
        acceptance_examples=(
            AcceptanceExample(
                example_id="ex-ict-silver-bullet-long",
                given="bullish H1 BOS, sell-side sweep, bullish displacement/FVG, midpoint return",
                expect="one kernel-wrapper long signal and no short signal",
                conditions={"silver_bullet_long": 1.0, "silver_bullet_short": 0.0},
                condition_scales={
                    "silver_bullet_long": "unit_interval",
                    "silver_bullet_short": "unit_interval",
                },
                expected_long_signal=True,
                expected_short_signal=False,
            ),
            AcceptanceExample(
                example_id="ex-ict-silver-bullet-short",
                given="bearish H1 BOS, buy-side sweep, bearish displacement/FVG, midpoint return",
                expect="one kernel-wrapper short signal and no long signal",
                conditions={"silver_bullet_long": 0.0, "silver_bullet_short": 1.0},
                condition_scales={
                    "silver_bullet_long": "unit_interval",
                    "silver_bullet_short": "unit_interval",
                },
                expected_long_signal=False,
                expected_short_signal=True,
            ),
        ),
    )


def test_live_ict_silver_bullet_authority_is_static_check_clean() -> None:
    assert _ICT_SILVER_BULLET_SOURCE_PATH.is_file()
    source_bytes = _ICT_SILVER_BULLET_SOURCE_PATH.read_bytes()
    assert hashlib.sha256(source_bytes).hexdigest() == _ICT_SILVER_BULLET_SOURCE_SHA256
    source = source_bytes.decode()
    assert "PERIOD_H1" in source
    assert "ServerUtcOffsetMinutes" in source
    assert "CTrade" not in source
    assert "OrderSend" not in source
    report = run_static_checks(source, _live_design(strategy_id="ict-silver-bullet-authority"))
    assert report.passed, report.findings


def test_frozen_mql_authority_bytes_are_checkout_stable() -> None:
    attributes = _REPOSITORY_ATTRIBUTES_PATH.read_text(encoding="utf-8").splitlines()
    assert "*.mq5 text eol=lf" in attributes
    for source_path in (_ICT_SILVER_BULLET_SOURCE_PATH, _TECHNICAL_CONTROL_SOURCE_PATH):
        assert b"\r\n" not in source_path.read_bytes()


def test_ict_geometry_and_time_authority_are_frozen_before_untouched_oos(
    tmp_path: Path,
) -> None:
    from rtb.flow.validator import validate_strategy_design_for_registration
    from rtb.optimization.grid import generate_optimization_grid
    from rtb.pipeline_config import load_profile

    profile = load_profile(_write_config_file(
        tmp_path,
        professional=True,
        live_minimal=True,
        rare_signal_horizon=True,
        parameter_name=_LIVE_PARAMETER_NAME,
        parameter_step=25,
    ))
    windows = build_forward_windows(
        _LIVE_TRAIN_START, _LIVE_OOS_START, profile.true_walk_forward,
    )

    assert hashlib.sha256(_ICT_SILVER_BULLET_SOURCE_PATH.read_bytes()).hexdigest() == (
        _ICT_SILVER_BULLET_SOURCE_SHA256
    )
    design = _live_design(strategy_id="ict-silver-bullet-authority")
    validate_strategy_design_for_registration(design)
    assert design.market.symbol == "EURUSD"
    assert design.market.timeframe == "M5"
    assert {parameter.name: parameter.default for parameter in design.parameters} == {
        "DisplacementAtrPct": 150,
        "ServerUtcOffsetMinutes": 0,
    }
    fixed_time_authority = next(
        parameter for parameter in design.parameters
        if parameter.name == "ServerUtcOffsetMinutes"
    )
    assert (fixed_time_authority.minimum, fixed_time_authority.maximum) == (0, 0)
    assert fixed_time_authority.step == 1
    assert not fixed_time_authority.optimizable
    assert [axis.name for axis in profile.optimization.axes] == ["DisplacementAtrPct"]
    grid = generate_optimization_grid(
        {parameter.name: parameter.default for parameter in design.parameters},
        profile.optimization,
    )
    assert {point.params["ServerUtcOffsetMinutes"] for point in grid} == {0}
    assert all("ServerUtcOffsetMinutes" not in point.offsets for point in grid)
    assert profile.smoke.window_days == _LIVE_TRAIN_DAYS
    assert [
        (window.train_from, window.train_to, window.validation_from, window.validation_to)
        for window in windows
    ] == [(
        _LIVE_TRAIN_START[:10],
        _LIVE_TRAIN_END[:10],
        _LIVE_VALIDATION_START[:10],
        _LIVE_VALIDATION_END[:10],
    )]


def _technical_control_design(*, strategy_id: str) -> StrategyDesign:
    """Frequent deterministic control for infrastructure, never edge evidence.

    Declares LONG because its own single acceptance example states it: "a long
    control signal and no short control signal", with `expected_long_signal=True`
    and `expected_short_signal=False`; the fake semantic evidence it is verified
    against (`_technical_control_semantic_diagnostic_log()`) reports
    `signal=long` on both bars, and `professional_operational_harness.
    operational_design()` describes the same control as "long/flat"."""
    return StrategyDesign(
        schema_version=2,
        strategy_id=strategy_id,
        market=MarketSpec(symbol=_SYMBOL, timeframe=_PERIOD),
        declared_directions=(Direction.LONG,),
        behavior="Non-edge moving-average direction control for infrastructure proof.",
        signals=SignalSpec(
            entry_description="Compare the two latest closed-bar moving averages.",
            exit_description="Kernel-managed; the control makes no profitability claim.",
        ),
        risk=PositionSizing(mode=PositionSizingMode.FIXED_LOT, fixed_lot=0.10),
        execution=ExecutionSettings(
            evaluate_on=EvaluationTiming.CLOSED_BAR, max_positions=1,
        ),
        required_capabilities=(),
        parameters=(ParameterDefinition(
            name=_PARAMETER_NAME,
            type=ParameterType.INT,
            default=10,
            minimum=9,
            maximum=11,
            step=1,
            optimizable=True,
        ),),
        assumptions=("This fixture proves plumbing, not strategy edge.",),
        acceptance_examples=(AcceptanceExample(
            example_id="technical-control-long",
            given="the latest closed-bar moving average exceeds its predecessor",
            expect="a long control signal and no short control signal",
            conditions={"ma_cross_up": 1.0},
            condition_scales={"ma_cross_up": ConditionScale.UNIT_INTERVAL},
            expected_long_signal=True,
            expected_short_signal=False,
        ),),
    )


def _technical_control_semantic_diagnostic_log() -> str:
    """Deterministic fake authoring-semantic evidence for the control."""
    return "\n".join(
        (
            f"RTB|{_KERNEL_VERSION}|SIGNAL_EVAL|bar_time=2024.01.02 09:45:00;shift=1;"
            "signal=long;own_count=0;max_positions=1;lot=0.10;ma_cross_up=1.0;end=1",
            f"RTB|{_KERNEL_VERSION}|SIGNAL_EVAL|bar_time=2024.01.02 10:00:00;shift=1;"
            "signal=long;own_count=0;max_positions=1;lot=0.10;ma_cross_up=1.0;end=1",
        )
    )


def test_technical_control_fake_semantic_evidence_verifies_and_reaches_mint_floor() -> None:
    """Keep the receipt acceptance fake aligned to its control example."""
    from rtb.flow.diagnostics import extract_signal_evals, parse_diagnostic_log
    from rtb.flow.semantics import (
        MINIMUM_VERIFIED_MATCHING_BARS,
        SemanticOutcome,
        evaluate_semantics,
        reaches_the_evidence_floor,
        verified_example_match_counts,
    )

    design = _technical_control_design(strategy_id="technical-control-semantic-pin")
    records = extract_signal_evals(parse_diagnostic_log(
        _technical_control_semantic_diagnostic_log(),
        expected_kernel_version=_KERNEL_VERSION,
    ))
    evaluation = evaluate_semantics(design, records)

    assert [record.conditions for record in records] == [
        {"ma_cross_up": 1.0}, {"ma_cross_up": 1.0},
    ]
    assert evaluation.outcome is SemanticOutcome.VERIFIED
    assert evaluation.example_verdicts["technical-control-long"].value == "VERIFIED"
    assert (
        verified_example_match_counts(evaluation)["technical-control-long"]
        >= MINIMUM_VERIFIED_MATCHING_BARS
    )
    assert reaches_the_evidence_floor(evaluation)


def test_live_technical_control_is_frozen_and_static_check_clean() -> None:
    from rtb.tester.attestation import parse_mql_dependency_plan

    source = _TECHNICAL_CONTROL_SOURCE_PATH.read_bytes()
    assert hashlib.sha256(source).hexdigest() == _TECHNICAL_CONTROL_SOURCE_SHA256
    design = _technical_control_design(strategy_id="phase5-technical-control")
    assert run_static_checks(source.decode(), design).passed
    probes, manifest = parse_mql_dependency_plan(source.decode())
    assert [(item.indicator, item.timeframe, item.handle, item.buffer, item.shift)
            for item in probes] == [("SMA", "PERIOD_M15", "g_ma_handle", 0, 1)]
    assert manifest == (("SMA", "M15", 10),)
    assert (
        _TECHNICAL_TRAIN_START,
        _TECHNICAL_TRAIN_END,
        _TECHNICAL_VALIDATION_START,
        _TECHNICAL_VALIDATION_END,
        _TECHNICAL_OOS_START,
        _TECHNICAL_OOS_END,
    ) == (
        "2020-01-01T00:00:00Z",
        "2020-01-20T00:00:00Z",
        "2020-01-21T00:00:00Z",
        "2020-01-26T00:00:00Z",
        "2020-01-27T00:00:00Z",
        "2020-01-31T00:00:00Z",
    )


class _OwnedAdapter:
    def __init__(self) -> None:
        self.events: list[str] = []
        self.messages = [JobMessage("new", 190), JobMessage("exit", 190)]
        self.publish = lambda: None

    def create_job(self, _name): return self.events.append("start_attested") or "job"
    def create_completion_port(self): return "port"
    def associate_completion_port(self, *_args): pass
    def create_suspended(self, _argv, **_kwargs):  # noqa: E704
        return "process", "thread", 190, io.BytesIO(), io.BytesIO()
    def assign(self, *_args): self.events.append("assigned")
    def resume(self, _thread): return self.events.append("resume") or self.publish()
    def next_job_message(self, *_args): return self.messages.pop(0) if self.messages else None
    def open_observation_process(self, *_args): return None
    def process_exit_code(self, _handle): return 0
    def job_accounting(self, _job): return JobAccounting(1, 0)
    def close_handle(self, handle): self.events.append(f"close-{handle}")
    def terminate_process(self, *_args): raise AssertionError("natural exit expected")
    def terminate_job(self, *_args): raise AssertionError("natural exit expected")
    def owner_exists(self, _name): return False


def _owned_report_bytes(symbol: str) -> bytes:
    text = (Path(__file__).parent / "fixtures" / "tester_reports" /
            "real_backtest_report.htm").read_text(encoding="utf-16")
    text = text.replace("<b>-5.06</b>", "<b>1000.00</b>").replace(
        "<b>5.06 (0.05%)</b>", "<b>10.00 (0.10%)</b>"
    ).replace("<b>1</b></td>\n      <td nowrap colspan=\"3\">Short Trades",
              "<b>40</b></td>\n      <td nowrap colspan=\"3\">Short Trades")
    rows_start = text.index("</tr>", text.index("<td>balance</td>")) + len("</tr>")
    rows_end = text.index('   <tr align="right">', rows_start)
    rows = "\n".join(
        f'<tr align=right><td>2024.01.{2 + index // 24:02d} {index % 24:02d}:00:00</td><td>{index * 2}</td><td>{symbol}</td><td>buy</td><td>in</td><td>0.1</td><td>1.1</td><td>{index * 2}</td><td>0</td><td>0</td><td>0</td><td>10000</td><td></td></tr>\n'  # noqa: E501
        f'<tr align=right><td>2024.01.{2 + index // 24:02d} {index % 24:02d}:30:00</td><td>{index * 2 + 1}</td><td>{symbol}</td><td>sell</td><td>out</td><td>0.1</td><td>1.2</td><td>{index * 2 + 1}</td><td>0</td><td>0</td><td>25</td><td>{10000 + 25 * index}</td><td></td></tr>'  # noqa: E501
        for index in range(1, 41)
    )
    return (text[:rows_start] + "\n" + rows + "\n" + text[rows_end:]).encode("utf-16")


def _install_owned_mt5_edges(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> tuple[OwnedMt5ProfessionalBoundary, dict[str, object]]:
    adapters: list[_OwnedAdapter] = []
    state: dict[str, object] = {"mode": "match", "ready": False}

    def launcher():
        adapter = _OwnedAdapter()
        adapters.append(adapter)
        return OwnedProcessLauncher(adapter=adapter)

    def run_backtest(_approved, _ex5, **kwargs):
        runner, work = kwargs["runner"], Path(kwargs["cwd"])
        work.mkdir(parents=True, exist_ok=True)
        retained_report = work / "report.htm"
        origin_report = tmp_path / f"owned-{len(adapters)}.htm"
        runner.report_path = origin_report
        journal_ready = runner.journal_ready
        runner.journal_ready = lambda value: (
            state.update(ready=True) or journal_ready(value)
        )
        runner.journal_path.parent.mkdir(parents=True, exist_ok=True)
        runner.journal_path.write_bytes(b"")
        inputs = kwargs["inputs"]
        attempt = inputs["InpAttestationAttemptId"]
        reservation = inputs["InpAttestationReservationSha256"]
        start_utc = kwargs["from_date"].isoformat() + "T00:00:00Z"
        end_utc = kwargs["to_date"].isoformat() + "T00:00:00Z"
        independent_rows = _window_ticks(start_utc)
        owned_rows = (
            tuple(reversed(independent_rows)) if state["mode"] == "order"
            else (replace(independent_rows[0], bid=2.0), *independent_rows[1:])
            if state["mode"] == "content" else tuple(
                replace(row, bid=2.0) if index != 1 else row
                for index, row in enumerate(independent_rows)
            ) if state["mode"] == "distributed" else independent_rows)
        evidence, owned_evidence = (
            canonical_tick_stream(independent_rows), canonical_tick_stream(owned_rows)
        )
        observation = DependencyObservation(
            "EMA", "H1", "2020-01-01T00:00:00", "2020-01-01T01:00:00", True,
            "2020-01-01T01:00:00", 20,
        )
        common = {"attempt_id": attempt, "domain": "rtb.tester.attestation",
                  "reservation_sha256": "0" * 64 if state["mode"] == "authority"
                  else reservation, "schema_version": 2}
        actual_inputs = {key: value for key, value in inputs.items()
                         if not key.startswith("InpAttestation")}
        start = {**common, "event": "START", "actual": {
            "account_margin_mode": 2, "inputs": actual_inputs,
            "period": _MT5_PERIOD_CODES[kwargs["period"]],
            "sessions": [[1, 0, 86400]], "symbol": kwargs["symbol"],
            "terminal_build": 5999 if state["mode"] == "identity" else 6000,
        }}
        end = {**common, "event": "END",
               "count": evidence.count + (state["mode"] == "count"),
               "digest": owned_evidence.digest,
               "observations": [observation.canonical_payload()],
               "daily_bid_extrema": [
                   {"day": item.day, "bid_min": item.bid_min, "bid_max": item.bid_max,
                    "ask_min": item.ask_min, "ask_max": item.ask_max}
                   for item in owned_evidence.daily_bid_extrema
               ]}
        segments = build_tick_segment_evidence(
            owned_rows, symbol=kwargs["symbol"], timeframe=kwargs["period"],
            start_utc=datetime.fromisoformat(start_utc.replace("Z", "+00:00")),
            end_utc=datetime.fromisoformat(end_utc.replace("Z", "+00:00")))
        appended = "\n".join(
            "RTB_ATTEST|" + json.dumps(frame, sort_keys=True, separators=(",", ":"))
            for frame in (start, end)
        ).encode() + b"\n" + _segment_journal(segments, attempt, reservation)
        if state["mode"] == "malformed":
            appended = b"RTB_ATTEST|{"
        elif state["mode"] == "late":
            appended = b""
        if state["mode"] in {"authority", "malformed", "late"}:
            runner.journal_wait_seconds = 0.01
        adapter = adapters[-1]
        def publish():
            capability = "RTB_ATTEST_DIAG|" + json.dumps({
                "schema": "rtb.attest-diag/v1", "event": "CAPABILITY",
                "attempt_id": attempt, "reservation_sha256": reservation,
            }, sort_keys=True, separators=(",", ":"))
            capability += " " * (4000 - len(capability))
            assert len(capability) == 4000
            origin_report.write_bytes(_owned_report_bytes(kwargs["symbol"]))
            runner.journal_path.write_bytes((capability + "\n").encode() + appended)
        adapter.publish = publish
        result = runner.run(("terminal64.exe",), cwd=work, timeout=1.0)
        assert result.exit_code == 0 and result.timed_out is False
        assert state["ready"]
        assert adapter.events[:3] == ["start_attested", "assigned", "resume"]
        assert {"close-thread", "close-process", "close-port", "close-job"} <= set(
            adapter.events
        )
        shutil.copyfile(origin_report, retained_report)
        origin_report.unlink()
        assert runner.artifact_evidence is not None and not origin_report.exists()
        if state["mode"] == "unsealed":
            runner.artifact_evidence = None
        elif state["mode"] == "report_digest":
            retained_report.write_bytes(retained_report.read_bytes() + b"tampered")
        return retained_report

    monkeypatch.setattr("rtb.owned_process.OwnedProcessLauncher", launcher)
    monkeypatch.setattr("rtb.tester.backtest.run_backtest", run_backtest)
    def read_ticks(symbol, start, end, _flags):
        rows = _window_ticks(start.isoformat().replace("+00:00", "Z"))
        return tuple({name: getattr(row, name) for name in TickRecord.__dataclass_fields__}
                     for row in rows)

    return (
        OwnedMt5ProfessionalBoundary(terminal_data_dir=tmp_path, copy_ticks_range=read_ticks),
        state,
    )


def test_owned_professional_boundary_stops_before_ticks_or_tester_on_invalid_early_authority(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The real boundary runs early authority before any external evidence or dispatch."""
    calls = {"ticks": 0, "tester": 0}
    boundary = OwnedMt5ProfessionalBoundary(
        terminal_data_dir=tmp_path,
        copy_ticks_range=lambda *_args: calls.__setitem__("ticks", calls["ticks"] + 1),
    )
    monkeypatch.setattr(
        "rtb.tester.backtest.run_backtest",
        lambda *_args, **_kwargs: calls.__setitem__("tester", calls["tester"] + 1),
    )

    with pytest.raises(ValueError, match="early authority expired"):
        boundary(
            approved=object(), artifacts=object(), reservation=object(),
            stage="winner-revalidation", ordinal=1, attempt_id="attempt",
            professional_profile=SimpleNamespace(require_professional_decisive=lambda: None),
            evaluation_mode="tick",
            before_prepare=lambda: (_ for _ in ()).throw(ValueError("early authority expired")),
        )

    assert calls == {"ticks": 0, "tester": 0}


def test_owned_professional_boundary_rechecks_after_tick_preparation_before_dispatch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A boundary drift after independent ticks prevents the owned MT5 launch."""
    calls = {"ticks": 0, "tester": 0}
    source = tmp_path / "strategy.mq5"
    source.write_text(_GOOD_SOURCE, encoding="utf-8")
    artifacts = CandidateArtifacts(
        ex5_path=tmp_path / "strategy.ex5", mq5_path=source, symbol=_SYMBOL,
        period=_PERIOD, code_sha256="a" * 64, jobs_cwd=tmp_path / "jobs",
    )
    reservation = SimpleNamespace(
        canonical_sha256=lambda: "b" * 64,
        requested_period=_PERIOD,
        requested_parameters_json="{}",
        requested_window_from_utc="2020-01-01T00:00:00Z",
        requested_window_to_utc="2020-01-02T00:00:00Z",
    )
    boundary = OwnedMt5ProfessionalBoundary(
        terminal_data_dir=tmp_path,
        copy_ticks_range=lambda *_args: calls.__setitem__("ticks", calls["ticks"] + 1) or (),
    )

    def execute_after_tick(*_args, **kwargs):
        kwargs["dataset_probe"]("preflight")
        kwargs["tester_runner"](object(), object())
        raise AssertionError("before_dispatch must prevent the tester result")

    monkeypatch.setattr(orchestrator_producers, "execute_attested_diagnostic_backtest", execute_after_tick)
    monkeypatch.setattr(
        orchestrator_producers, "EffectiveTesterConfiguration",
        SimpleNamespace(from_profile=lambda _profile: object()),
    )
    monkeypatch.setattr("rtb.tester.attestation.IndependentRunObserver", lambda *_args, **_kwargs: object())
    monkeypatch.setattr(
        "rtb.tester.backtest.run_backtest",
        lambda *_args, **_kwargs: calls.__setitem__("tester", calls["tester"] + 1),
    )

    with pytest.raises(ValueError, match="authority drift"):
        boundary(
            approved=object(), artifacts=artifacts, reservation=reservation,
            stage="winner-revalidation", ordinal=1, attempt_id="attempt",
            professional_profile=SimpleNamespace(
                symbol=_SYMBOL, model=4, require_professional_decisive=lambda: None
            ),
            evaluation_mode="tick",
            before_prepare=lambda: None,
            before_dispatch=lambda: (_ for _ in ()).throw(ValueError("authority drift")),
        )

    assert calls == {"ticks": 1, "tester": 0}


def _professional_process_boundary(
    tmp_path: Path, calls: list[str], owned_boundary: OwnedMt5ProfessionalBoundary | None = None,
    monkeypatch: pytest.MonkeyPatch | None = None, owned_state: dict[str, object] | None = None,
):
    def execute(**kwargs) -> ProfessionalBoundaryExecution:
        import rtb.tester.backtest as tester_backtest
        from rtb.tester.guard import ApprovedTarget

        assert owned_boundary is not None and monkeypatch is not None and owned_state is not None
        calls.append(kwargs["stage"])
        monkeypatch.setattr(tester_backtest, "_utc_now", lambda: kwargs["recorded_at_utc"])
        fake_terminal = TerminalConfig(
            id="research_01", path=str(tmp_path / "terminal64.exe"),
            mode=Mode.RESEARCH, installed=True,
        )
        request = {**kwargs, "approved": ApprovedTarget(
            fake_terminal, research_prefix=str(tmp_path)
        )}
        if kwargs["stage"] == "causality":
            # Closed-bar market divergence is a sealed, attributable boundary
            # result. The causality producer records it as a pending incident;
            # it must not be mistaken here for a technical gate refusal.
            from rtb.orchestrator.professional import _metadata_from_log

            independent_rows = _window_ticks(
                kwargs["reservation"].requested_window_from_utc
            )
            independent = canonical_tick_stream(independent_rows)
            for mode in ("order", "content", "distributed"):
                owned_state["mode"] = mode
                divergent = owned_boundary(**request)
                assert isinstance(divergent, ProfessionalBoundaryExecution)
                assert divergent.market_divergence is not None
                evidence = divergent.market_divergence.evidence
                owned_rows = (
                    tuple(reversed(independent_rows)) if mode == "order"
                    else (replace(independent_rows[0], bid=2.0), *independent_rows[1:])
                    if mode == "content" else tuple(
                        replace(row, bid=2.0) if index != 1 else row
                        for index, row in enumerate(independent_rows)
                    )
                )
                expected_owned = canonical_tick_stream(owned_rows)
                assert evidence.source.payload is None and evidence.independent.payload is None
                assert (
                    evidence.source.count,
                    evidence.source.digest,
                    evidence.source.daily_bid_extrema,
                ) == (
                    expected_owned.count,
                    expected_owned.digest,
                    expected_owned.daily_bid_extrema,
                )
                assert (
                    evidence.independent.count,
                    evidence.independent.digest,
                    evidence.independent.daily_bid_extrema,
                ) == (
                    independent.count,
                    independent.digest,
                    independent.daily_bid_extrema,
                )
                assert tuple(
                    (
                        item.day, item.source_bid_min, item.source_bid_max,
                        item.independent_bid_min, item.independent_bid_max,
                        item.source_ask_min, item.source_ask_max,
                        item.independent_ask_min, item.independent_ask_max,
                    )
                    for item in evidence.reachability
                ) == tuple(
                    (
                        owned.day, owned.bid_min, owned.bid_max,
                        observed.bid_min, observed.bid_max,
                        owned.ask_min, owned.ask_max,
                        observed.ask_min, observed.ask_max,
                    )
                    for owned, observed in zip(
                        expected_owned.daily_bid_extrema,
                        independent.daily_bid_extrema,
                        strict=True,
                    )
                )
                metadata = _metadata_from_log(
                    divergent.diagnostic_log,
                    attempt_id=kwargs["attempt_id"],
                    reservation=kwargs["reservation"],
                    receipt=divergent.receipt,
                )
                assert metadata.required_warmup_bars == metadata.available_warmup_bars == 20
                assert len(metadata.observations) == 1
            refusals = (
                ("count", r"count_delta=\+1"),
                ("identity", "observed terminal facts differ"),
                ("authority", "required sealed evidence"),
                ("malformed", "required sealed evidence"),
                ("late", "required sealed evidence"),
                ("unsealed", "did not seal professional evidence"),
                ("report_digest", "owned report digest mismatch"),
            )
            for mode, message in refusals:
                owned_state["mode"] = mode
                with pytest.raises((ValueError, ProcessLaunchError), match=message):
                    owned_boundary(**request)
        owned_state["mode"] = "match"
        execution = owned_boundary(**request)
        if kwargs["stage"] == "causality":
            profile = replace(kwargs["professional_profile"], symbol="GBPJPY")
            manifest = json.loads(profile.dataset_snapshot_json)
            manifest["symbol"] = "gbpjpy"
            manifest["symbol_contract_sha256"] = canonical_symbol_contract_sha256(profile)
            snapshot = json.dumps(manifest, sort_keys=True, separators=(",", ":"))
            profile = replace(
                profile, dataset_snapshot_json=snapshot,
                dataset_sha256=hashlib.sha256(snapshot.encode()).hexdigest(),
            )
            reservation = replace(
                kwargs["reservation"], dataset_sha256=profile.dataset_sha256,
                requested_profile_sha256=profile.canonical_sha256(),
            )
            gbp = owned_boundary(**{
                **request, "professional_profile": profile, "reservation": reservation,
                "attempt_id": kwargs["attempt_id"] + "-gbp",
            })
            assert {deal.symbol for deal in gbp.report.deals if deal.symbol} == {"GBPJPY"}
        return execution

    def execute_exploratory(**kwargs) -> ExploratoryBoundaryExecution:
        before_dispatch = kwargs.get("before_dispatch")
        if before_dispatch is not None:
            before_dispatch()
        dispatch = kwargs["dispatch"]
        from_utc = f"{kwargs['from_date'].isoformat()}T00:00:00Z"
        to_utc = f"{kwargs['to_date'].isoformat()}T00:00:00Z"
        reservation = ExploratoryReservation(
            kwargs["candidate"].candidate_id,
            dispatch.dispatch_id,
            dispatch.plan_sha256,
            kwargs["generation"].attempt_id,
            kwargs["artifacts"].code_sha256,
            kwargs["professional_profile"].canonical_sha256(),
            json.dumps(dict(kwargs["parameters"]), sort_keys=True, separators=(",", ":")),
            kwargs["professional_profile"].symbol,
            "M1",
            from_utc,
            to_utc,
            "8" * 64,
        )
        receipt = ExploratoryExecutionReceipt(
            1, reservation, 1, "M1_OHLC", "8" * 64, "8" * 64, "8" * 64,
            "9" * 64, "a" * 64, "b" * 64, kwargs["recorded_at_utc"],
        )
        receipt.require_non_decisive()
        return ExploratoryBoundaryExecution(receipt, _optimization_probe_report())

    execute.execute_exploratory = execute_exploratory  # type: ignore[attr-defined]
    return execute


def _mcp_argv(
    *, db_path: Path, workspace_root: Path, campaign_id: str,
    symbol: str = _SYMBOL, period: str = _PERIOD,
) -> list[str]:
    """The real `python -m rtb.mcp` research invocation, every flag
    supplied exactly as an operator must supply them.

    `--campaign-id` is REQUIRED for `research` since change
    `mcp-campaign-bound-window`, and it is not decoration here: the
    launcher resolves it against `--db`, refuses to serve unless the
    2024-01-01..2024-01-02 evidence window is disjoint from that
    campaign's out-of-sample period (`_make_campaign()` puts the OOS at
    2021-06-01..2022-01-01, so it is), and binds every campaign-carrying
    tool argument to it. These walks therefore also prove the binding
    agrees end-to-end with the `campaign_id` values
    `_walk_authoring_to_mint()` passes to `register_strategy_design`
    (the row id) and `freeze_and_mint` (the public id)."""
    return [
        "--terminal-id", "research_01",
        "--db", str(db_path),
        "--registry", "unused.yaml",
        "--campaign-id", campaign_id,
        "--symbol", symbol,
        "--period", period,
        "--from-date", "2024-01-01",
        "--to-date", "2024-01-02",
        "--min-trades", "1",
        "--staging-root", f"{_RESEARCH_TREE}/staging",
        "--workspace-root", str(workspace_root),
    ]


def _bootstrap_research_server(
    monkeypatch: pytest.MonkeyPatch,
    *,
    db_path: Path,
    workspace_root: Path,
    fake_mt5,
    campaign_id: str,
    smoke_inputs: list[dict[str, object]] | None = None,
    semantic_inputs: list[dict[str, object]] | None = None,
    symbol: str = _SYMBOL,
    period: str = _PERIOD,
):
    """Compose the server through the REAL `_bootstrap()` with test-local
    library storage. Execution substitutions are the three adapter FACTORIES
    (each would spawn MetaEditor or `terminal64.exe`) and the wall clock;
    `usage_fn`, both workspaces, the toolset derivation, publication services
    and MT5 connection construction remain production implementations.

    The pinned clock is the same INSTANT as before, spelled the way production
    spells it: `_now_utc_iso()` returns canonical `...Z` (it replaces the
offset), and an append-only library timestamp is refused in any other form, so
    a fixture clock carrying `+00:00` made the library write path unreachable
    here for a reason no operator could ever hit.
    """
    monkeypatch.setattr(mcp_main, "_load_registry_or_exit", lambda path: _registry(
        _terminal_config()
    ))
    monkeypatch.setattr(mcp_main, "_now_utc_iso", lambda: _MCP_NOW_CANONICAL)
    monkeypatch.setattr(mcp_main, "make_real_compile_fn", lambda *a, **k: _fake_compile_fn)
    def fake_smoke_factory(*_args, **_kwargs):
        def fake_smoke(_ex5_path, inputs):
            if smoke_inputs is not None:
                smoke_inputs.append(dict(inputs))
            return SmokeReport(passed=True, trades=5)
        return fake_smoke

    def fake_semantic_factory(*_args, **_kwargs):
        def fake_semantic(_ex5_path, inputs):
            if semantic_inputs is not None:
                semantic_inputs.append(dict(inputs))
            return _verifying_diagnostic_log()
        return fake_semantic

    monkeypatch.setattr(mcp_main, "make_real_smoke_fn", fake_smoke_factory)
    monkeypatch.setattr(mcp_main, "make_real_diagnostic_fn", fake_semantic_factory)
    real_infrastructure = mcp_main.ResearchSessionInfrastructure

    def confined_infrastructure(**kwargs):
        # Configure the real container before its native services capture it.
        kwargs["library_artifact_root"] = workspace_root.parent / "library-sources"
        return real_infrastructure(**kwargs)

    with monkeypatch.context() as scoped:
        scoped.setattr(mcp_main, "ResearchSessionInfrastructure", confined_infrastructure)
        return mcp_main._bootstrap(
            _mcp_argv(
                db_path=db_path, workspace_root=workspace_root, campaign_id=campaign_id,
                symbol=symbol, period=period,
            ) + ["--prior-sources", str(workspace_root.parent / "absent-prior-sources.json")],
            mt5_api_factory=lambda: fake_mt5,
        )


def _payload(result: list) -> dict[str, object]:
    """Decode a `dispatch()` result the way an MCP client would -- the
    JSON text block, never an in-process return value."""
    return json.loads(" ".join(item.text for item in result))


def _bind_profile_to_campaign(db_path: Path, campaign: Campaign) -> None:
    profile = _profile()
    values = json.loads(profile.canonical_json())
    declared = set(
        "model deposit tester_agent commission_per_lot slippage_points sessions "
        "timezone dataset_snapshot_json dataset_sha256".split()
    )
    envelope = {
        name: {
            "value": value,
            "source_kind": "declared" if name in declared else "observed",
            "source_identity": "operator" if name in declared else "research_01",
            "captured_at": "2020-02-01T00:00:00Z",
            "verification": "verified",
        }
        for name, value in values.items()
    }
    profile_json = json.dumps(envelope, sort_keys=True, separators=(",", ":"))
    conn = db.connect(db_path)
    try:
        conn.execute(
            "INSERT INTO tester_execution_profiles"
            "(schema_version,model,profile_json,profile_sha256,recorded_at_utc) "
            "VALUES (2,4,?,?,?)",
            (profile_json, hashlib.sha256(profile_json.encode()).hexdigest(), _MCP_NOW),
        )
        profile_id = conn.execute("SELECT last_insert_rowid()").fetchone()[0]
        conn.execute(
            "INSERT INTO campaign_execution_profiles(campaign_id,profile_id,recorded_at_utc) "
            "VALUES (?,?,?)",
            (campaign.id, profile_id, _MCP_NOW),
        )
        conn.commit()
    finally:
        conn.close()


def _assert_no_error(name: str, payload: dict[str, object]) -> None:
    assert payload.get("status") != "error", f"tool {name!r} dispatched to an error: {payload}"


# ---------------------------------------------------------------------------
# The reusable-strategy-library surface (feature reusable-strategy-library, T2/T3)
# ---------------------------------------------------------------------------
#
# FIVE tools joined the research toolset after this file was written, and the
# sweep below proves a class of defect rather than a list: a tool can be
# registered, listed and documented while being impossible to complete in
# production. `{}` was never a completion for a WRITE tool whose required inputs
# are native identities, so the library surface is driven with the fixture's own
# design/campaign/candidate and user-confirmed metadata, and then read back.
#
# NO VERDICT IS EVER SUPPLIED, and none is fabricated here: `register_strategy_
# version` accepts no check result at all, so whatever qualification these
# helpers return is what the durable native sources recorded. The confined
# `materialize_strategy_version` (T4b) is a WRITE tool as well, and it is
# dispatched here with the identity this chain actually holds -- see its own
# note below for why this chain's expected outcome is a refusal.

_LIBRARY_INPUT_KINDS_BY_PARAMETER_TYPE = {
    ParameterType.INT: "integer",
    ParameterType.DOUBLE: "float",
}


def _library_metadata_arguments(
    design: StrategyDesign,
    *,
    name: str,
    version_description: str,
    supported_inputs: tuple[dict[str, object], ...] | None = None,
) -> dict[str, object]:
    """User-confirmed publication metadata, derived from the FROZEN DESIGN.

    The supported-input contract is read out of the design's own
    `ParameterDefinition`s rather than restated here: publication refuses a
    contract that disagrees with the design it would describe, so a hand-kept
    copy would fail for the wrong reason the day the fixture's design changes --
    and would look like a library defect instead of a stale literal.
    """
    return {
        "name": name,
        "strategy_description": (
            "Integration fixture published from a real authoring run; retained per exact "
            "source version, not as an approval for any other market."
        ),
        "version_description": version_description,
        "supported_inputs": (
            list(supported_inputs)
            if supported_inputs is not None
            else [
                {
                    "name": parameter.name,
                    "kind": _LIBRARY_INPUT_KINDS_BY_PARAMETER_TYPE[parameter.type],
                    "required": True,
                    "minimum": parameter.minimum,
                    "maximum": parameter.maximum,
                }
                for parameter in design.parameters
            ]
        ),
    }


def _walk_library_projection(
    server: RtbMcpServer,
    *,
    design: StrategyDesign,
    design_id: str,
    campaign: Campaign,
    candidate_id: str,
    name: str,
    version_description: str,
    profile_id: int | None = None,
    evaluation_windows: tuple[tuple[str, str], ...] | None = None,
    supported_inputs: tuple[dict[str, object], ...] | None = None,
) -> dict[str, dict[str, object]]:
    """Register the authorship THIS chain minted, then read it back by dispatch.

    Four dispatches, real identity, no `{}` and no verdict. The preview then
    measures the published version against an evaluation the caller declares:
    with `profile_id` and the campaign's own required window set it reaches a
    real `compatible` profile verdict, and without them it reports the account
    criteria `unknown` -- both are honest outcomes and the callers assert the one
    they set up.
    """
    results: dict[str, dict[str, object]] = {}
    results["register_strategy_version"] = _payload(
        server.dispatch(
            "register_strategy_version",
            {
                "design_id": design_id,
                "campaign_id": campaign.campaign_id,
                "candidate_id": candidate_id,
                **_library_metadata_arguments(
                    design,
                    name=name,
                    version_description=version_description,
                    supported_inputs=supported_inputs,
                ),
            },
        )
    )
    published = results["register_strategy_version"]
    assert published["status"] == "ok", published
    version_id = str(published["version_id"])
    results["list_strategy_versions"] = _payload(
        server.dispatch("list_strategy_versions", {})
    )
    results["get_strategy_version"] = _payload(
        server.dispatch("get_strategy_version", {"version_id": version_id})
    )
    dossier = results["get_strategy_version"]
    assert dossier["status"] == "ok", dossier
    preview_arguments: dict[str, object] = {
        "version_id": version_id,
        "expected_manifest_sha256": dossier["version"]["version"]["manifest_sha256"],
        "symbol": design.market.symbol,
        "timeframe": design.market.timeframe,
        # The inputs a later evaluation would configure, taken from the design's
        # own declared defaults: the published contract declares at least one
        # input REQUIRED, and a preview that supplies none is (correctly) an
        # incomplete evaluation rather than a property of the tool.
        "requested_inputs": {
            parameter.name: parameter.default for parameter in design.parameters
        },
    }
    if profile_id is not None:
        preview_arguments["profile_id"] = profile_id
    if evaluation_windows is not None:
        preview_arguments["evaluation_windows"] = [
            list(window) for window in evaluation_windows
        ]
    results["preview_strategy_reuse"] = _payload(
        server.dispatch("preview_strategy_reuse", preview_arguments)
    )
    # The confined MATERIALIZATION (work unit T4b, part 1), dispatched with this
    # chain's OWN identity. Its outcome here is a REFUSAL, and that is the
    # correct production behavior rather than a gap in the fixture: the target
    # design this chain drove is MINTED by the time the library projection runs,
    # and materialization writes only into a DRAFTED design -- and where this
    # campaign bound no admissible profile, the account declaration cannot be
    # completed either. What matters for the sweep is that the tool REACHES its
    # own handler with real arguments and refuses without writing; the
    # successful path, which needs a freshly DRAFTED target and an executable
    # version, is proved in `test_mcp_strategy_library.py` and
    # `test_strategy_library_materialization.py`.
    results["materialize_strategy_version"] = _payload(
        server.dispatch(
            "materialize_strategy_version",
            {
                **preview_arguments,
                "design_id": design_id,
                "campaign_id": campaign.campaign_id,
                "direction": "LONG",
                "requested_capital": None,
            },
        )
    )
    assert results["materialize_strategy_version"]["status"] == "error", results[
        "materialize_strategy_version"
    ]
    return results


def _assert_qualification_is_derived_from_native_evidence(
    payload: dict[str, object],
) -> dict[str, str]:
    """`qualified` must be DERIVED from the checks this chain actually observed.

    This replaced an assertion that hard-coded "smoke can never pass", which was
    true before work unit T3.1 and is false now: migration 089 persists a
    subject-bound native smoke receipt, so a smoke run that observed EXACTLY the
    source, the binary and the compile receipt this version pins DOES qualify
    the version. Nothing caller-supplied can produce that state -- `run_smoke`
    builds the observation from the `SmokeReport` its own injected seam returned
    and hashes both artifacts on each side of the run, and no tool argument
    carries a verdict, a digest or a path -- so the qualification is a fact
    about a native run rather than a claim.

    What holds in EVERY chain, and is therefore what is asserted here, is the
    derivation: each of the FOUR native check kinds (`LIBRARY_CHECK_KINDS`,
    never a list copied into this test) reports a state drawn from the library's
    closed `LIBRARY_CHECK_STATES` vocabulary, and `qualified` is true exactly
    when all four of them reported `passed`. Whether they DID differs by chain --
    a profile-bound mint rewrites the workspace source with the instrumented
    text, which turns a PRE-mint smoke receipt `stale` -- and each caller asserts
    the outcome its own chain produced instead of assuming one.

    Returns the observed states, so a caller can pin its own chain's reading.
    """
    qualification = payload["technical_qualification"]
    assert isinstance(qualification, dict)
    checks = qualification["checks"]
    assert isinstance(checks, dict)
    assert set(checks) == set(LIBRARY_CHECK_KINDS)
    states = {kind: str(checks[kind]["state"]) for kind in LIBRARY_CHECK_KINDS}
    assert set(states.values()) <= set(LIBRARY_CHECK_STATES), states
    assert qualification["qualified"] is all(
        state == "passed" for state in states.values()
    ), states
    assert qualification["eligible_for_compatibility_execution"] is qualification[
        "qualified"
    ], states
    return states


def _criterion_statuses(payload: dict[str, object]) -> dict[str, str]:
    preview = payload["preview"]
    assert isinstance(preview, dict)
    criteria = preview["criteria"]
    assert isinstance(criteria, list)
    return {str(item["name"]): str(item["status"]) for item in criteria}


# ---------------------------------------------------------------------------
# Stage 1 -- authoring through mint, via the REAL MCP server
# ---------------------------------------------------------------------------


def _walk_authoring_to_mint(
    server: RtbMcpServer,
    *,
    design: StrategyDesign,
    design_id: str,
    campaign: Campaign,
    candidate_id: str,
    source: str = _GOOD_SOURCE,
    expected_error_tools: frozenset[str] = frozenset(),
    mission_id: str | None = None,
) -> dict[str, dict[str, object]]:
    """Drive the production authoring -> verify -> mint sequence through
    `RtbMcpServer.dispatch()` ONLY. Nothing here calls `rtb.flow.*`
    directly: that is the difference between this file and every other
    one covering the same ground, and it is the whole point -- both
    audit findings lived in the wiring, not in the libraries.

    Returns `{tool_name: payload}` for the 10 tools it dispatches (the 5
    authoring, the 4 verify, and `freeze_and_mint`)."""
    results: dict[str, dict[str, object]] = {}

    request = StrategyRequest(
        symbol=design.market.symbol,
        timeframe=design.market.timeframe,
        directions=frozenset({Direction.LONG}),
        reference_capital=10_000,
        position_sizing=design.risk,
        execution=design.execution,
        logic="Use the exact typed design supplied through MCP.",
    )
    results["submit_research_request"] = _payload(
        server.dispatch(
            "submit_research_request",
            {
                "campaign_id": campaign.id,
                "instruction": "Build the supplied deterministic strategy",
                "request": request.model_dump(mode="json"),
                "design": design.model_dump(mode="json"),
                "assumptions": [],
                "ambiguities": [],
                "mode": "AUTOMATIC",
                "idempotency_key": f"submit:{design_id}",
            },
        )
    )
    request_id = str(results["submit_research_request"]["request"]["request_id"])
    results["get_research_request"] = _payload(
        server.dispatch(
            "get_research_request",
            {"campaign_id": campaign.id, "request_id": request_id},
        )
    )
    results["list_research_requests"] = _payload(
        server.dispatch("list_research_requests", {"campaign_id": campaign.id})
    )
    results["advance_research_request"] = _payload(
        server.dispatch(
            "advance_research_request",
            {
                "campaign_id": campaign.id,
                "request_id": request_id,
                "design": design.model_dump(mode="json"),
                "idempotency_key": f"advance:{design_id}",
            },
        )
    )
    results["register_strategy_design"] = _payload(
        server.dispatch(
            "register_strategy_design",
            {
                "design": design.model_dump(mode="json"),
                "design_id": design_id,
                # The INTERNAL campaign row id here; `freeze_and_mint`
                # below takes the PUBLIC business key. Not a slip -- the
                # two tools genuinely differ, and getting it wrong is the
                # kind of wiring fault this file exists to surface.
                "campaign_id": campaign.id,
                "request_id": request_id,
            },
        )
    )
    results["check_prior_attempts"] = _payload(
        server.dispatch("check_prior_attempts", {"design": design.model_dump(mode="json")})
    )
    results["write_project_file"] = _payload(
        server.dispatch(
            "write_project_file",
            {
                "design_id": design_id,
                "relpath": f"{design.strategy_id}.mq5",
                "content": source,
            },
        )
    )
    results["list_project_files"] = _payload(
        server.dispatch("list_project_files", {"design_id": design_id})
    )
    results["read_project_file"] = _payload(
        server.dispatch(
            "read_project_file",
            {"design_id": design_id, "relpath": f"Experts/{design.strategy_id}.mq5"},
        )
    )
    results["compile_project"] = _payload(
        server.dispatch("compile_project", {"design_id": design_id})
    )
    results["run_static_checks"] = _payload(
        server.dispatch("run_static_checks", {"design_id": design_id})
    )
    mission_smoke = (
        {"mission_id": mission_id, "idempotency_key": f"smoke:{design_id}"}
        if mission_id is not None else {}
    )
    results["run_smoke"] = _payload(server.dispatch(
        "run_smoke", {"design_id": design_id, **mission_smoke}))
    results["run_semantic"] = _payload(server.dispatch(
        "run_semantic", {"design_id": design_id, **(
            {"mission_id": mission_id, "idempotency_key": f"semantic:{design_id}"}
            if mission_id is not None else {}
        )}))
    results["freeze_and_mint"] = _payload(
        server.dispatch(
            "freeze_and_mint",
            {
                "design_id": design_id,
                "campaign_id": campaign.campaign_id,
                "candidate_id": candidate_id,
                "generation": 0,
                "complexity_score": 1.0,
                **(
                    {"mission_id": mission_id, "idempotency_key": f"mint:{design_id}"}
                    if mission_id is not None else {}
                ),
            },
        )
    )
    for name, payload in results.items():
        if name not in expected_error_tools:
            _assert_no_error(name, payload)
    return results


class TestStageOneAuthoringThroughMint:
    """`python -m rtb.mcp`'s composition root, driven through its own
    dispatch, mints a candidate."""

    def test_the_real_server_mints_a_candidate_through_dispatch_alone(
        self, fake_mt5, rtb_db_path: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        campaign = _seed_campaign(rtb_db_path, campaign_id="camp_production_path")
        design = _design(strategy_id="production-path-strategy")
        workspace_root = tmp_path / "generation"

        server, connection = _bootstrap_research_server(
            monkeypatch,
            db_path=rtb_db_path,
            workspace_root=workspace_root,
            fake_mt5=fake_mt5,
            campaign_id=campaign.campaign_id,
        )
        try:
            results = _walk_authoring_to_mint(
                server,
                design=design,
                design_id="20260804-design-production-path",
                campaign=campaign,
                candidate_id="20260804-cand-production-path",
            )
        finally:
            connection.disconnect()

        # The real static checker and the real semantic evaluator both
        # passed on their own merits -- neither is stubbed.
        assert results["run_static_checks"]["passed"] is True
        assert results["run_smoke"]["passed"] is True
        assert results["run_semantic"]["outcome"] == "VERIFIED"
        assert results["freeze_and_mint"]["status"] == "minted"
        assert results["freeze_and_mint"]["candidate_id"] == "20260804-cand-production-path"
        assert results["freeze_and_mint"]["candidate_state"] == CandidateState.GENERATED.value

        conn = db.connect(rtb_db_path)
        try:
            candidate = CandidateRepository(conn).get("20260804-cand-production-path")
            assert candidate.state == CandidateState.GENERATED.value
            design_record = StrategyDesignRepository(conn).get_by_candidate(candidate.id)
            assert design_record is not None
            assert design_record.status == "GENERATED"
            assert design_record.code_sha256
        finally:
            conn.close()

    def test_profile_bound_mcp_mint_creates_exact_generation_authority(
        self, fake_mt5, rtb_db_path: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        campaign = _seed_campaign(rtb_db_path, campaign_id="camp_professional_mcp")
        _bind_profile_to_campaign(rtb_db_path, campaign)
        design = _design(strategy_id="professional-mcp-strategy")
        workspace_root = tmp_path / "generation"
        design_id = "20260804-design-professional-mcp"
        candidate_id = "20260804-cand-professional-mcp"
        server, connection = _bootstrap_research_server(
            monkeypatch, db_path=rtb_db_path, workspace_root=workspace_root,
            fake_mt5=fake_mt5, campaign_id=campaign.campaign_id,
        )
        try:
            result = _walk_authoring_to_mint(
                server, design=design, design_id=design_id, campaign=campaign,
                candidate_id=candidate_id,
                source="// RTB_DEPENDENCY EMA PERIOD_H1 g_ma_handle 0 1 20\n" + _GOOD_SOURCE,
            )
        finally:
            connection.disconnect()
        assert result["freeze_and_mint"]["status"] == "minted", result["freeze_and_mint"]
        conn = db.connect(rtb_db_path)
        try:
            selected = GenerationAttemptRepository(conn).selected(candidate_id)
            assert selected.attempt is not None and selected.attempt.design_id == design_id
            assert selected.seed is not None
            source_path = workspace_root / design_id / "Experts" / f"{design.strategy_id}.mq5"
            assert selected.seed.source_sha256 == hashlib.sha256(
                source_path.read_bytes()
            ).hexdigest()
            candidate = CandidateRepository(conn).get(candidate_id)
            record = StrategyDesignRepository(conn).get_by_candidate(candidate.id)
            assert record is not None
            assert (
                GenerationAttemptRepository(conn).code_sha256(selected.attempt_id)
                == record.code_sha256
            )
        finally:
            conn.close()

    def test_profile_bound_mcp_mints_price_series_source_with_empty_dependency_plan(
        self, fake_mt5, rtb_db_path: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        campaign = _seed_campaign(rtb_db_path, campaign_id="camp_price_series_mcp")
        _bind_profile_to_campaign(rtb_db_path, campaign)
        design = _design(strategy_id="price-series-mcp-strategy")
        server, connection = _bootstrap_research_server(
            monkeypatch,
            db_path=rtb_db_path,
            workspace_root=tmp_path / "generation",
            fake_mt5=fake_mt5,
            campaign_id=campaign.campaign_id,
        )
        source_text = (
            Path(__file__).resolve().parent / "fixtures" / "mql5" / "price_series_only.mq5"
        ).read_text(encoding="utf-8")
        try:
            result = _walk_authoring_to_mint(
                server,
                design=design,
                design_id="20260824-design-price-series-mcp",
                campaign=campaign,
                candidate_id="20260824-cand-price-series-mcp",
                source=source_text,
            )
        finally:
            connection.disconnect()

        assert result["run_static_checks"]["passed"] is True
        assert result["freeze_and_mint"]["status"] == "minted"
        conn = db.connect(rtb_db_path)
        try:
            selected = GenerationAttemptRepository(conn).selected(
                "20260824-cand-price-series-mcp"
            )
            assert selected.seed is not None
            assert json.loads(selected.seed.plan_json)["dependencies"] == []
            source_path = (
                tmp_path
                / "generation"
                / "20260824-design-price-series-mcp"
                / "Experts"
                / f"{design.strategy_id}.mq5"
            )
            assert selected.seed.source_sha256 == hashlib.sha256(
                source_path.read_bytes()
            ).hexdigest()
            assert CandidateRepository(conn).get(
                "20260824-cand-price-series-mcp"
            ).state == CandidateState.GENERATED.value
            candidate = CandidateRepository(conn).get("20260824-cand-price-series-mcp")
            record = StrategyDesignRepository(conn).get_by_candidate(candidate.id)
            assert record is not None
            autonomous.bind_generated_authority(
                conn,
                record=record,
                candidate=candidate,
                now_utc="2026-08-24T00:00:00Z",
            )
            autonomous.bind_generated_authority(
                conn,
                record=record,
                candidate=candidate,
                now_utc="2026-08-25T00:00:00Z",
            )
            authority = CandidateCausalAuthorityRepository(conn).require(candidate.id)
            projection = ExecutionProfileRepository(conn).project_for_campaign(campaign.id)
            runtime = ExecutionProfileRepository(conn).runtime_projection(projection.profile_id)
            assert authority.manifest == ()
            assert authority.recorded_at_utc == "2026-08-24T00:00:00Z"
            assert authority.design_sha256 == hashlib.sha256(
                record.design_json.encode()
            ).hexdigest()
            assert authority.code_sha256 == record.code_sha256
            assert authority.campaign_profile_sha256 == projection.profile_sha256
            assert authority.runtime_profile_sha256 == runtime.runtime_profile_sha256
        finally:
            conn.close()

    def test_profile_bound_mcp_refuses_undeclared_indicator_handle(
        self, fake_mt5, rtb_db_path: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        campaign = _seed_campaign(rtb_db_path, campaign_id="camp_undeclared_indicator_mcp")
        _bind_profile_to_campaign(rtb_db_path, campaign)
        design = _design(strategy_id="undeclared-indicator-mcp-strategy")
        server, connection = _bootstrap_research_server(
            monkeypatch,
            db_path=rtb_db_path,
            workspace_root=tmp_path / "generation",
            fake_mt5=fake_mt5,
            campaign_id=campaign.campaign_id,
        )
        try:
            result = _walk_authoring_to_mint(
                server,
                design=design,
                design_id="20260824-design-undeclared-indicator-mcp",
                campaign=campaign,
                candidate_id="20260824-cand-undeclared-indicator-mcp",
                expected_error_tools=frozenset({"freeze_and_mint"}),
            )
        finally:
            connection.disconnect()

        mint = result["freeze_and_mint"]
        assert result["run_static_checks"]["passed"] is False
        assert mint["status"] == "rejected"
        assert mint["stage"] == "static"
        assert mint["findings"][0]["code"] == "DEPENDENCY_DECLARATION_MISSING"


# ---------------------------------------------------------------------------
# Stage 2 -- that SAME candidate through the REAL orchestrator launcher
# ---------------------------------------------------------------------------


def _receipt_acceptance_manifest_callback(
    conn: sqlite3.Connection, terminal: TerminalConfig, *, start_utc: str, end_utc: str,
    launcher: OwnedProcessLauncher,
):
    """Use the production owned V3 worker and the capture's original authority."""
    def scoped_manifest(operation_id: str, deadline_utc: str) -> str:
        snapshot = capture_evaluation_manifest_owned(
            conn, operation_id, deadline_utc,
            terminal, symbol=_SYMBOL, period=_PERIOD, windows=((start_utc, end_utc),),
            launcher=launcher,
        )
        manifest = parse_evaluation_dataset_manifest(snapshot, decisive=True)
        if not isinstance(manifest, EvaluationDatasetManifestV3):
            raise CaptureBlocked("receipt acceptance requires a canonical V3 evaluation manifest")
        return snapshot
    return scoped_manifest


def test_receipt_acceptance_manifest_callback_delegates_to_v3_capture(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The receipt path cannot substitute its own V2 tick observation."""
    window = ("2020-01-02T00:00:00Z", "2020-01-03T00:00:00Z")
    v3_snapshot = canonical_evaluation_manifest_json(EvaluationDatasetManifestV3(
        3, "research_01", 5370, 4, _SYMBOL.casefold(), "a" * 64, _PERIOD,
        (DatasetWindow(*window, 1, "b" * 64),),
        RealTickCoverage(1, (
            CoverageWindow(*window, 1, 1, (), (CoverageChunk(*window, 1, 1, 1, "b" * 64),)),
        )),
    ))
    calls: list[tuple[object, ...]] = []

    def capture(conn, operation, deadline, terminal, *, symbol, period, windows, launcher) -> str:
        calls.append((conn, operation, deadline, terminal, symbol, period, windows, launcher))
        return v3_snapshot

    monkeypatch.setitem(globals(), "capture_evaluation_manifest_owned", capture)
    terminal = _terminal_config()
    conn, launcher = object(), object()
    callback = _receipt_acceptance_manifest_callback(
        conn, terminal, start_utc=window[0], end_utc=window[1], launcher=launcher,
    )
    assert callback("exact-operation", "exact-deadline") == v3_snapshot
    assert calls == [(conn, "exact-operation", "exact-deadline", terminal,
                      _SYMBOL, _PERIOD, (window,), launcher)]

    v2_payload = json.loads(v3_snapshot)
    v2_payload["manifest_version"] = 2
    v2_payload.pop("real_tick_coverage")
    monkeypatch.setitem(
        globals(),
        "capture_evaluation_manifest_owned",
        lambda *_args, **_kwargs: json.dumps(v2_payload, sort_keys=True, separators=(",", ":")),
    )
    with pytest.raises(CaptureBlocked, match="canonical V3"):
        callback("exact-operation", "exact-deadline")


def _professional_receipt_acceptance_dates() -> tuple[date, date]:
    """Read the deliberately fixed, completed Model4 acceptance interval.

    This is intentionally separate from the broad live-E2E switch: no wall
    clock-derived window is ever a valid substitute for an operator-selected
    historical interval.
    """
    names = (
        "RTB_PROFESSIONAL_RECEIPT_FROM_DATE",
        "RTB_PROFESSIONAL_RECEIPT_TO_DATE",
    )
    missing = [name for name in names if not os.environ.get(name)]
    if missing:
        raise ValueError(
            "real receipt acceptance requires " + ", ".join(missing)
            + " as explicit YYYY-MM-DD completed historical weekday dates"
        )
    try:
        from_date, to_date = (date.fromisoformat(os.environ[name]) for name in names)
    except ValueError as exc:
        raise ValueError(
            "real receipt acceptance dates must be explicit YYYY-MM-DD values"
        ) from exc
    if from_date > to_date:
        raise ValueError("real receipt acceptance FROM_DATE must not follow TO_DATE")
    if to_date >= date.today():
        raise ValueError(
            "real receipt acceptance dates must be completed historical dates; "
            "today and future dates are forbidden"
        )
    calendar_days = (to_date - from_date).days + 1
    weekdays = sum(
        day.weekday() < 5
        for day in (from_date + timedelta(days=index) for index in range(calendar_days))
    )
    if (
        not 28 <= calendar_days <= 35
        or weekdays < 20
        or from_date.weekday() >= 5
        or to_date.weekday() >= 5
    ):
        raise ValueError(
            "real receipt acceptance requires a 28-35 calendar-day completed historical "
            "weekday-endpoint interval with at least 20 weekdays "
            "(RTB_PROFESSIONAL_RECEIPT_FROM_DATE..TO_DATE)"
        )
    return from_date, to_date


def _receipt_acceptance_owned_segments(journal_bytes, receipt, *, attempt_id, reservation_sha256,
                                       start_utc, end_utc):
    owned_segments = _parse_owned_tick_segments(
        journal_bytes, attempt_id=attempt_id, reservation_sha256=reservation_sha256,
        symbol=receipt.effective.symbol, timeframe=receipt.post_run_evidence.actual_period,
        start=datetime.fromisoformat(start_utc.replace("Z", "+00:00")),
        end=datetime.fromisoformat(end_utc.replace("Z", "+00:00")),
    )
    assert owned_segments.symbol == receipt.effective.symbol
    assert owned_segments.timeframe == receipt.post_run_evidence.actual_period
    return owned_segments


def test_receipt_acceptance_owned_segments_uses_observed_period() -> None:
    from tests.test_professional_evidence import _receipt

    receipt = _receipt()
    receipt = replace(receipt, post_run_evidence=replace(
        receipt.post_run_evidence, actual_period="M15",
    ))
    start_utc, end_utc = "2020-01-02T00:00:00Z", "2020-01-04T00:00:00Z"
    expected = build_tick_segment_evidence(
        _window_ticks(start_utc), symbol=receipt.effective.symbol, timeframe="M15",
        start_utc=datetime.fromisoformat(start_utc.replace("Z", "+00:00")),
        end_utc=datetime.fromisoformat(end_utc.replace("Z", "+00:00")),
    )
    journal = _segment_journal(expected, "attempt", "a" * 64)
    actual = _receipt_acceptance_owned_segments(
        journal, receipt, attempt_id="attempt", reservation_sha256="a" * 64,
        start_utc=start_utc, end_utc=end_utc,
    )
    assert actual == expected
    # The observed scope, not the requested period, binds the journal frames.
    from rtb.tester.attestation import TickAttestationError

    mismatched = replace(receipt, post_run_evidence=replace(
        receipt.post_run_evidence, actual_period="H1",
    ))
    with pytest.raises(TickAttestationError, match="scope or END differs"):
        _receipt_acceptance_owned_segments(
            journal, mismatched, attempt_id="attempt", reservation_sha256="a" * 64,
            start_utc=start_utc, end_utc=end_utc,
        )


def _verify_receipt_acceptance_tick_tail(
    journal_bytes: bytes, receipt: _TesterExecutionReceipt, *, attempt_id: str,
    independent_reader: IndependentTickEvidenceReader,
) -> TickStreamEvidence:
    """Check a committed receipt's final tail without materializing tick rows.

    The caller authenticates the receipt. Its signed journal/frame hashes bind
    sessions and dependency observations; those are not independently recaptured.
    The explicit reader independently supplies streaming tick evidence in live use.
    """
    receipt.require_decisive()
    reservation = receipt.reservation_identity
    post_run = receipt.post_run_evidence
    assert reservation is not None and post_run is not None
    from rtb.owned_process import PostRunArtifactEvidence

    artifacts = PostRunArtifactEvidence(**json.loads(post_run.artifact_evidence_json))
    assert hashlib.sha256(journal_bytes).hexdigest() == artifacts.journal_append_sha256
    start_utc, end_utc = (reservation.requested_window_from_utc,
                          reservation.requested_window_to_utc)
    owned_segments = _receipt_acceptance_owned_segments(
        journal_bytes, receipt, attempt_id=attempt_id,
        reservation_sha256=reservation.canonical_sha256(),
        start_utc=start_utc, end_utc=end_utc,
    )
    logical_frames = reconstruct_owned_attestation(
        journal_bytes, attempt_id=attempt_id,
        reservation_sha256=reservation.canonical_sha256(),
    )
    logical_start, logical_end = (
        canonical_attestation_frame(frame).payload for frame in logical_frames
    )
    assert (logical_start["event"], logical_end["event"]) == ("START", "END")
    assert logical_end["daily_bid_extrema"]
    assert post_run.frame_sha256 == hashlib.sha256(
        ("\n".join(logical_frames)).encode()
    ).hexdigest()
    actual = logical_start["actual"]
    assert isinstance(actual, dict)
    # These facts have a separate persisted receipt source, unlike sessions and
    # observations (which are authenticated only by the journal/frame hashes).
    assert actual["symbol"] == receipt.effective.symbol
    assert actual["terminal_build"] == post_run.terminal_build
    assert actual["period"] == _MT5_PERIOD_CODES[post_run.actual_period]
    assert actual["inputs"] == json.loads(post_run.effective_parameters_json)
    observations = logical_end["observations"]
    assert isinstance(observations, list)
    verified = verify_attestation_frames(
        logical_frames, attempt_id=attempt_id,
        reservation_sha256=reservation.canonical_sha256(),
        expected_stream=independent_reader,
        expected_inputs=EffectiveRunInputs(
            post_run.actual_period, post_run.effective_parameters_json, start_utc, end_utc,
        ),
        expected_actual=actual, requested_model=reservation.model,
        expected_observations=tuple(
            DependencyObservation(**item) for item in observations
        ),
    )
    assert (verified.count, verified.digest) == (
        post_run.delivered_stream_count, post_run.delivered_stream_sha256,
    )
    assert verified.segment_evidence_json is not None
    assert parse_tick_segment_evidence_json(verified.segment_evidence_json) == owned_segments
    return verified


def _professional_receipt_tester_timeout_seconds(from_date: date, to_date: date) -> float:
    """Use 180 + 20 * inclusive calendar days; 30 days receives 780 seconds."""
    return float(180 + 20 * ((to_date - from_date).days + 1))


@pytest.mark.parametrize(
    ("from_date", "to_date", "message"),
    [
        (None, None, "requires"),
        ("not-a-date", "2020-01-02", "YYYY-MM-DD"),
        ("2020-01-03", "2020-01-02", "must not follow"),
        ("2020-01-02", "2020-01-06", "28-35 calendar-day"),
        ("2020-01-02", "2020-02-07", "28-35 calendar-day"),
        ("2020-01-04", "2020-01-31", "weekday-endpoint"),
        ("2020-01-02", "2020-02-01", "weekday-endpoint"),
        (date.today().isoformat(), (date.today() + timedelta(days=29)).isoformat(), "today and future"),
        ((date.today() + timedelta(days=1)).isoformat(), (date.today() + timedelta(days=30)).isoformat(), "today and future"),
    ],
)
def test_professional_receipt_acceptance_dates_fail_closed(
    monkeypatch: pytest.MonkeyPatch,
    from_date: str | None,
    to_date: str | None,
    message: str,
) -> None:
    for name, value in (
        ("RTB_PROFESSIONAL_RECEIPT_FROM_DATE", from_date),
        ("RTB_PROFESSIONAL_RECEIPT_TO_DATE", to_date),
    ):
        if value is None:
            monkeypatch.delenv(name, raising=False)
        else:
            monkeypatch.setenv(name, value)
    with pytest.raises(ValueError, match=message):
        _professional_receipt_acceptance_dates()


def test_professional_receipt_acceptance_dates_accept_exact_30_day_interval(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("RTB_PROFESSIONAL_RECEIPT_FROM_DATE", "2020-01-02")
    monkeypatch.setenv("RTB_PROFESSIONAL_RECEIPT_TO_DATE", "2020-01-31")
    selected = _professional_receipt_acceptance_dates()
    assert selected == (date(2020, 1, 2), date(2020, 1, 31))
    assert _professional_receipt_tester_timeout_seconds(*selected) == 780.0


def _write_config_file(
    tmp_path: Path, *, professional: bool = False, live_minimal: bool = False,
    rare_signal_horizon: bool = False,
    parameter_name: str = _PARAMETER_NAME, parameter_step: int = 1,
) -> Path:
    """A `--config` file whose grid-building sections name the parameter
    the MINT actually persisted (`params_json` comes from
    `design.parameters`), with INT steps to match its int base value --
    both grid builders refuse an int base paired with a float step."""
    body = {
        "walk_forward": {},
        # New campaigns must declare the distribution sensitivity criterion.
        "sensitivity": {"perturbations": [{
            "name": parameter_name, "step": parameter_step, "n_steps": 2,
        }], "mode": "distribution-oat-v1", "criterion": {"version": "distribution-v1"}},
        "monte_carlo": {
            "n_simulations": 100, "seed": 12345,
            # TEST-ONLY declared risk policy (T2b); never a program default.
            "risk_policy": {
                "version": 1, "max_drawdown_pct": 100.0, "drawdown_percentile": 95,
                "min_profit_p10_pct": -99.0, "ruin_enabled": False,
                "ruin_critical_loss_pct": None, "ruin_max_frequency_pct": None,
            },
            # TEST-ONLY declared cost stress (T3c), shared fixture data.
            "cost_stress": TEST_COST_STRESS,
        },
        "optimization": {"axes": [{
            "name": parameter_name, "step": parameter_step, "n_steps": 1,
        }], "promotion_shortlist_k": 2},
        "smoke": {"window_days": 30},
    }
    if professional:
        body["true_walk_forward"] = {
            "mode": "ANCHORED",
            "n_windows": 1,
            "train_days": 20,
            "validation_days": 5,
            "step_days": 5,
            "max_fold_profit_share": 1.0,
        }
    if live_minimal:
        body["optimization"]["min_trades_per_point"] = 1
        body["walk_forward"].update(
            n_folds=2,
            min_fold_days=1,
            min_trades_per_fold=1,
            min_profitable_fold_fraction=0.5,
            max_fold_profit_share=1.0,
        )
        body["true_walk_forward"].update(
            train_days=13, validation_days=6, step_days=6,
        )
    if rare_signal_horizon:
        body["smoke"]["window_days"] = _LIVE_TRAIN_DAYS
        body["true_walk_forward"].update(
            train_days=_LIVE_TRAIN_DAYS,
            validation_days=_LIVE_VALIDATION_DAYS,
            step_days=_LIVE_VALIDATION_DAYS,
        )
    path = tmp_path / "config" / "pipeline.json"
    path.parent.mkdir()
    path.write_text(json.dumps(body), encoding="utf-8")
    return path


def _orchestrator_argv(
    *,
    candidate_id: str,
    db_path: Path,
    config_path: Path,
    workspace_root: Path,
    oos_spend_confirmed: bool,
) -> list[str]:
    return [
        "--candidate-id", candidate_id,
        "--db", str(db_path),
        "--registry", "unused.yaml",
        "--terminal-id", "research_01",
        "--config", str(config_path),
        "--symbol", _SYMBOL,
        "--period", _PERIOD,
        "--workspace-root", str(workspace_root),
        "--tick-pin-terminal-dir",
        str(Path(__file__).parent / "fixtures" / "tick_terminal"),
        "--oos-spend-confirmed",
        "true" if oos_spend_confirmed else "false",
    ]


def test_artifact_composition_resolves_jobs_root_from_config_not_cwd(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    config_path = _write_config_file(tmp_path)
    workspace_root = tmp_path / "generation"
    experts = workspace_root / "design-1" / "Experts"
    experts.mkdir(parents=True)
    (experts / "strategy-1.mq5").write_text("// source", encoding="utf-8")
    cwd = tmp_path / "backend"
    cwd.mkdir()
    monkeypatch.chdir(cwd)
    args = SimpleNamespace(config=str(config_path), symbol=_SYMBOL, period=_PERIOD)
    design = SimpleNamespace(
        design_id="design-1",
        design_json=json.dumps({"strategy_id": "strategy-1"}),
        code_sha256="abc123",
    )
    candidate = SimpleNamespace(state=CandidateState.GENERATED.value)

    artifacts = orchestrator_main._compose_artifacts(
        args, design, candidate, workspace_root=workspace_root
    )

    assert artifacts.jobs_cwd == (tmp_path / "backend" / "var" / "tester_jobs").resolve()


def _counting_now_fn(start: str = _ORCHESTRATOR_NOW_BASE):
    base = datetime.fromisoformat(start.replace("Z", "+00:00"))
    counter = {"n": 0}

    def _now() -> str:
        counter["n"] += 1
        return (base + timedelta(seconds=counter["n"])).strftime("%Y-%m-%dT%H:%M:%SZ")

    return _now


@pytest.mark.parametrize(("refusal", "expected", "symbol", "scope_year"), [
    ("legacy-v2", "v3 manifest", "GBPJPY", 2023),
    ("incomplete", "incomplete", _SYMBOL, 2020), ("stale", "identity", _SYMBOL, 2020),
    ("mismatched", "identity", _SYMBOL, 2020), ("unbound", "windows", _SYMBOL, 2020),
])
def test_professional_capture_refuses_unusable_coverage_before_execution(
    rtb_db_path: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    refusal: str,
    expected: str,
    symbol: str,
    scope_year: int,
) -> None:
    with pytest.raises((CaptureBlocked, ValueError), match=expected):
        _capture_professional_campaign(
            rtb_db_path,
            campaign_id=f"refuse-{refusal}",
            config_path=_write_config_file(tmp_path, professional=True),
            monkeypatch=monkeypatch,
            symbol=symbol,
            scope_year=scope_year,
            refusal=refusal,
        )
    with db.connect(rtb_db_path) as conn:
        assert not CampaignRepository(conn).list_campaigns() and not ExecutionProfileRepository(
            conn
        ).list_stored()


def _patch_orchestrator_boundaries(
    monkeypatch: pytest.MonkeyPatch,
    *,
    tester: FakeTester,
    compiler: FakeCompiler,
    professional_tmp_path: Path | None = None,
    preserve_runtime_reserver: bool = False,
) -> list[str]:
    """Substitute ONLY the two external boundaries, leaving `_drive()`
    itself, every preflight, `resolve_strategy_identity()`, the whole
    gate chain and the approval gate real.

    `TesterDeps` is injected through the launcher's OWN seam,
    `__main__._build_tester_deps()`, rather than by wrapping
    `run_candidate_pipeline`. An earlier revision wrapped the pipeline
    call and this docstring stated there was no seam to inject through --
    true when it was written, and false since the launcher gained one to
    turn operator reporting on. Patching the seam keeps the production
    call site exactly as production runs it, which is the whole point of
    this module.

    Reporting is off for the ordinary injected deps. The runtime-reservation
    branch retains the real sink and its settings but explicitly confines its
    root to the professional fixture; it never writes application reports."""
    monkeypatch.setattr(orchestrator_main, "_load_registry", lambda path: _registry(
        _terminal_config()
    ))
    monkeypatch.setattr(orchestrator_main, "_now_utc_iso", _counting_now_fn())
    monkeypatch.setattr(
        orchestrator_main,
        "stage_candidate_artifacts",
        _passthrough_candidate_artifacts
        if professional_tmp_path is not None
        else _fake_stage_candidate_artifacts,
    )
    basic = _TesterDeps(
        run_backtest_fn=tester.run_backtest_fn,
        parse_report_fn=tester.parse_report_fn,
        compile_ea_fn=compiler.compile_ea_fn,
    )
    professional_calls: list[str] = []
    original_build_tester_deps = orchestrator_main._build_tester_deps
    if professional_tmp_path is None:
        deps = basic
    else:
        owned_boundary, owned_state = _install_owned_mt5_edges(
            monkeypatch, professional_tmp_path
        )
        professional_boundary = _professional_process_boundary(
            professional_tmp_path, professional_calls, owned_boundary, monkeypatch, owned_state,
        )
        if preserve_runtime_reserver:
            def build_at_drive_time(args, conn=None, **kwargs):
                built = original_build_tester_deps(
                    args, conn, professional_boundary=professional_boundary, **kwargs
                )
                if built.report_sink is not None:
                    built = replace(built, report_sink=replace(
                        built.report_sink, root=professional_tmp_path / "reports",
                    ))
                return replace(
                    built,
                    run_backtest_fn=basic.run_backtest_fn,
                    parse_report_fn=basic.parse_report_fn,
                    compile_ea_fn=basic.compile_ea_fn,
                )
            monkeypatch.setattr(orchestrator_main, "_build_tester_deps", build_at_drive_time)
            return professional_calls
        deps = original_build_tester_deps(
            SimpleNamespace(
                no_report=True, tick_pin_terminal_dir=str(professional_tmp_path),
                oos_spend_confirmed=True,
            ),
            professional_boundary=professional_boundary,
        )
        deps = replace(
            deps,
            run_backtest_fn=basic.run_backtest_fn,
            parse_report_fn=basic.parse_report_fn,
            compile_ea_fn=basic.compile_ea_fn,
        )

    monkeypatch.setattr(orchestrator_main, "_build_tester_deps", lambda args, conn=None, **_kwargs: deps)
    return professional_calls


def _drive_whole_path(
    fake_mt5, rtb_db_path: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
    *, report_root: Path | None = None,
) -> SimpleNamespace:
    """Mint one candidate through the real MCP server and drive it with the real
    `_drive()`, faking only MT5, the compiler and the tester (shared by the
    whole-path tests). `report_root` turns the REAL `ReportWriter` on, confined
    to that directory; `None` keeps reporting off exactly as before."""
    monkeypatch.delenv("RTB_PROFESSIONAL_EVIDENCE_KEY", raising=False)
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    config_path = _write_config_file(tmp_path, professional=True)
    campaign = _capture_professional_campaign(
        rtb_db_path,
        campaign_id="camp_whole_path",
        config_path=config_path,
        monkeypatch=monkeypatch,
    )
    with db.connect(rtb_db_path) as conn:
        require_real_tick_admission(
            conn,
            campaign.id,
            terminal_id="research_01",
            symbol=_SYMBOL,
            period=_PERIOD,
            windows=required_evaluation_windows(
                campaign, load_pipeline_config_file(config_path)
            ),
        )
    design = _design(strategy_id="whole-path-strategy")
    workspace_root = tmp_path / "generation"
    design_id = "20260804-design-whole-path"
    candidate_id = "20260804-cand-whole-path"

    # --- Stage 1: the real MCP server, through dispatch ------------
    server, connection = _bootstrap_research_server(
        monkeypatch,
        db_path=rtb_db_path,
        workspace_root=workspace_root,
        fake_mt5=fake_mt5,
        campaign_id=campaign.campaign_id,
    )
    try:
        mint = _walk_authoring_to_mint(
            server,
            design=design,
            design_id=design_id,
            campaign=campaign,
            candidate_id=candidate_id,
            source="// RTB_DEPENDENCY EMA PERIOD_H1 g_ma_handle 0 1 20\n" + _GOOD_SOURCE,
        )
    finally:
        connection.disconnect()
    assert mint["freeze_and_mint"]["status"] == "minted"
    minted_candidate_id = mint["freeze_and_mint"]["candidate_id"]
    selected_ex5 = workspace_root / design_id / "Experts" / f"{design.strategy_id}.ex5"
    selected_ex5_before = hashlib.sha256(selected_ex5.read_bytes()).hexdigest()

    # --- Stage 2: the real orchestrator launcher -------------------
    # `minted_candidate_id` is read back out of stage 1's own
    # payload, never re-spelled from a literal: driving a
    # hand-built candidate instead of the minted one is exactly the
    # blind spot this file exists to close.
    tester = _full_chain_tester(professional=True)
    compiler = FakeCompiler([Path("fake.ex5")])
    professional_calls = _patch_orchestrator_boundaries(
        monkeypatch,
        tester=tester,
        compiler=compiler,
        professional_tmp_path=tmp_path,
    )
    if report_root is not None:
        from rtb.reporting.sink import ReportWriter

        built_deps = orchestrator_main._build_tester_deps
        monkeypatch.setattr(
            orchestrator_main, "_build_tester_deps",
            lambda args, conn=None, **kwargs: replace(
                built_deps(args, conn, **kwargs), report_sink=ReportWriter(root=report_root)
            ),
        )

    document, exit_code = orchestrator_main._drive(
        _orchestrator_argv(
            candidate_id=str(minted_candidate_id),
            db_path=rtb_db_path,
            config_path=config_path,
            workspace_root=workspace_root,
            oos_spend_confirmed=True,
        )
    )
    return SimpleNamespace(
        document=document, exit_code=exit_code, campaign=campaign,
        candidate_id=candidate_id, config_path=config_path, tester=tester,
        compiler=compiler, professional_calls=professional_calls,
        selected_ex5=selected_ex5, selected_ex5_before=selected_ex5_before,
    )


class TestTheWholeProductionPath:
    """The joined walk. Stage 2 consumes what stage 1 produced -- same
    database file, same workspace, same candidate id."""

    def test_professional_drive_with_corrupt_local_authority_refuses_before_mutation_or_spawn(
        self, fake_mt5, rtb_db_path: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        config_path = _write_config_file(tmp_path, professional=True)
        campaign = _capture_professional_campaign(
            rtb_db_path,
            campaign_id="camp_corrupt_authority",
            config_path=config_path,
            monkeypatch=monkeypatch,
        )
        design = _design(strategy_id="corrupt-authority-strategy")
        workspace_root = tmp_path / "generation"
        candidate_id = "20260820-cand-corrupt-authority"
        server, connection = _bootstrap_research_server(
            monkeypatch,
            db_path=rtb_db_path,
            workspace_root=workspace_root,
            fake_mt5=fake_mt5,
            campaign_id=campaign.campaign_id,
        )
        try:
            mint = _walk_authoring_to_mint(
                server,
                design=design,
                design_id="20260820-design-corrupt-authority",
                campaign=campaign,
                candidate_id=candidate_id,
                source="// RTB_DEPENDENCY EMA PERIOD_H1 g_ma_handle 0 1 20\n" + _GOOD_SOURCE,
            )
        finally:
            connection.disconnect()
        assert mint["freeze_and_mint"]["status"] == "minted"
        minted_candidate_id = str(mint["freeze_and_mint"]["candidate_id"])

        tester = _full_chain_tester(professional=True)
        professional_calls = _patch_orchestrator_boundaries(
            monkeypatch,
            tester=tester,
            compiler=FakeCompiler([Path("fake.ex5")]),
            professional_tmp_path=tmp_path,
        )
        monkeypatch.delenv("RTB_PROFESSIONAL_EVIDENCE_KEY", raising=False)
        monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
        authority_path = (
            tmp_path / "RTB-MT5" / "professional-evidence-authority-v1.json"
        )
        authority_path.parent.mkdir()
        authority_path.write_text("{}", encoding="utf-8")
        observed_queries = {
            "strategies": "SELECT COUNT(*) FROM strategies",
            "transition_log": "SELECT COUNT(*) FROM transition_log",
            "professional_stage_attempts": "SELECT COUNT(*) FROM professional_stage_attempts",
            "candidate_causal_authorities": "SELECT COUNT(*) FROM candidate_causal_authorities",
        }
        with db.connect(rtb_db_path) as conn:
            before = {
                name: conn.execute(query).fetchone()[0]
                for name, query in observed_queries.items()
            }
            before_state = CandidateRepository(conn).get(candidate_id).state

        document, exit_code = orchestrator_main._drive(
            _orchestrator_argv(
                candidate_id=minted_candidate_id,
                db_path=rtb_db_path,
                config_path=config_path,
                workspace_root=workspace_root,
                oos_spend_confirmed=True,
            )
        )

        assert document["kind"] == "REFUSED"
        assert "corrupt or unreadable" in str(document["failure"])
        assert exit_code == 5
        assert tester.calls == []
        assert professional_calls == []
        with db.connect(rtb_db_path) as conn:
            after = {
                name: conn.execute(query).fetchone()[0]
                for name, query in observed_queries.items()
            }
            assert CandidateRepository(conn).get(candidate_id).state == before_state
        assert after == before

    def test_a_minted_candidate_is_driven_to_approved_for_demo(
        self, fake_mt5, rtb_db_path: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Controlled non-edge proof of one identity through all nine transitions."""
        run = _drive_whole_path(fake_mt5, rtb_db_path, tmp_path, monkeypatch)
        document, exit_code, campaign = run.document, run.exit_code, run.campaign
        candidate_id, compiler = run.candidate_id, run.compiler
        professional_calls = run.professional_calls
        selected_ex5, selected_ex5_before = run.selected_ex5, run.selected_ex5_before

        assert document["kind"] == "APPROVED", json.dumps(document, sort_keys=True)
        assert exit_code == 0
        assert (
            tmp_path / "RTB-MT5" / "professional-evidence-authority-v1.json"
        ).is_file()
        assert document["final_state"] == CandidateState.APPROVED_FOR_DEMO.value
        assert document["candidate_id"] == candidate_id
        assert document["campaign_id"] == campaign.campaign_id
        assert compiler.calls == []
        assert hashlib.sha256(selected_ex5.read_bytes()).hexdigest() == selected_ex5_before

        conn = db.connect(rtb_db_path)
        try:
            candidate = CandidateRepository(conn).get(candidate_id)
            assert candidate.state == CandidateState.APPROVED_FOR_DEMO.value
            assert ApprovedPackageRepository(conn).get(candidate.id) is not None
            assert CandidateRepository(conn).get(candidate_id).id == candidate.id
            assert ExecutionProfileRepository(conn).project_for_campaign(campaign.id).profile_id
            from rtb.storage.funnel import ExecutionFidelityRepository
            assert ExecutionFidelityRepository(conn).require(campaign.id).name == "funnel-v1"
            attempts = ProfessionalAttemptRepository(conn).ledger(
                candidate_id=candidate.id, stage="optimization"
            )
            assert attempts.complete is False
            assert attempts.total_search_cost == 0
            transitions = [
                row[0]
                for row in conn.execute(
                    "SELECT to_state FROM transition_log WHERE candidate_id=? "
                    "AND from_state<>'IDEA' ORDER BY id",
                    (candidate.id,),
                )
            ]
            assert transitions == [
                "COMPILED", "SMOKE_TEST_PASSED", "BACKTESTED", "OPTIMIZED",
                "OUT_OF_SAMPLE_PASSED", "WALK_FORWARD_PASSED", "SENSITIVITY_PASSED",
                "MONTE_CARLO_PASSED", "APPROVED_FOR_DEMO",
            ]
        finally:
            conn.close()
        from fastapi.testclient import TestClient

        from rtb.api.app import create_app
        from rtb.api.deps import ApiSettings

        registry = Path(__file__).resolve().parents[2] / "config" / "terminals.yaml"
        dossier = TestClient(
            create_app(ApiSettings(db_path=rtb_db_path, registry_path=registry)),
            base_url="http://127.0.0.1",
        ).get(f"/candidates/{candidate_id}/dossier")
        assert dossier.status_code == 200
        assert dossier.json()["candidate"]["candidate_id"] == candidate_id
        assert dossier.json()["professional_evidence"]["integrity"] == "PASS"

        export_path = os.environ.get("RTB_CONTROLLED_PROOF_DB_PATH")
        if export_path:
            source = sqlite3.connect(rtb_db_path)
            target = sqlite3.connect(export_path)
            try:
                source.backup(target)
            finally:
                target.close()
                source.close()
        assert professional_calls == ["winner-revalidation", "final-oos"]


def _set_clone_max_bars(clone_root: Path) -> None:
    """Set the cloned terminal chart cap without ever opening source Config."""
    common_ini = clone_root / "Config" / "common.ini"
    common_text = common_ini.read_bytes().decode("utf-16")
    matches = tuple(re.finditer(r"(?m)^MaxBars=(.*?)(?=\r?$)", common_text))
    if len(matches) != 1:
        raise ValueError("clone common.ini must contain exactly one MaxBars setting")
    match = matches[0]
    value = match.group(1)
    if re.fullmatch(r"[0-9]+", value) is None:
        raise ValueError("clone MaxBars setting must be a decimal integer")
    if int(value) <= 0:
        raise ValueError("clone MaxBars setting must be positive")
    common_ini.write_bytes(
        (common_text[:match.start()] + "MaxBars=5000000" + common_text[match.end():]).encode("utf-16")
    )


@pytest.mark.parametrize("source_value", ("100000", "5000000", "250000"))
def test_clone_max_bars_override_accepts_positive_source_values(
    tmp_path: Path, source_value: str,
) -> None:
    source_config = tmp_path / "source" / "Config"
    source_config.mkdir(parents=True)
    source_ini = source_config / "common.ini"
    source_ini.write_bytes(
        f"Other=unchanged\r\nMaxBars={source_value}\r\nLast=unchanged\r\n".encode("utf-16")
    )
    source_bytes = source_ini.read_bytes()
    clone_root = tmp_path / "clone"
    shutil.copytree(source_config, clone_root / "Config")
    clone_ini = clone_root / "Config" / "common.ini"
    clone_before = clone_ini.read_bytes()

    _set_clone_max_bars(clone_root)

    assert source_ini.read_bytes() == source_bytes
    assert clone_ini.read_bytes().decode("utf-16") == (
        "Other=unchanged\r\nMaxBars=5000000\r\nLast=unchanged\r\n"
    )
    if source_value == "5000000":
        assert clone_ini.read_bytes() == clone_before
    else:
        assert clone_ini.read_bytes() != clone_before


@pytest.mark.parametrize(
    ("common_text", "message"),
    (
        ("Other=unchanged\n", "exactly one"),
        ("MaxBars=1\nMaxBars=2\n", "exactly one"),
        ("MaxBars=not-a-number\n", "decimal"),
        ("MaxBars=0\n", "positive"),
    ),
)
def test_clone_max_bars_override_refuses_invalid_settings(
    tmp_path: Path, common_text: str, message: str,
) -> None:
    source_config = tmp_path / "source" / "Config"
    source_config.mkdir(parents=True)
    source_ini = source_config / "common.ini"
    source_ini.write_bytes(common_text.encode("utf-16"))
    source_bytes = source_ini.read_bytes()
    clone_root = tmp_path / "clone"
    shutil.copytree(source_config, clone_root / "Config")
    clone_ini = clone_root / "Config" / "common.ini"
    clone_bytes = clone_ini.read_bytes()

    with pytest.raises(ValueError, match=message):
        _set_clone_max_bars(clone_root)

    assert source_ini.read_bytes() == source_bytes
    assert clone_ini.read_bytes() == clone_bytes


def test_preserve_agent_journals_keeps_raw_utf16_logs_and_matching_diagnostics(
    tmp_path: Path,
) -> None:
    clone_root = tmp_path / "Research-Phase5-fixture"
    logs = clone_root / "Tester" / "Agent-127.0.0.1-3000" / "logs"
    logs.mkdir(parents=True)
    matching = (
        'decorated RTB_ATTEST_DIAG|{"attempt_id":"attempt-1",'
        '"reservation_sha256":"' + "a" * 64 + '","event":"END_FAILED"}'
    )
    foreign = (
        'decorated RTB_ATTEST_DIAG|{"attempt_id":"foreign",'
        '"reservation_sha256":"' + "a" * 64 + '","event":"END_FAILED"}'
    )
    raw = (matching + "\r\n" + foreign + "\r\n").encode("utf-16")
    source = logs / "20200131.log"
    source.write_bytes(raw)

    preserved = _preserve_agent_journals(
        clone_root, tmp_path, attempt_id="attempt-1", reservation_sha256="a" * 64,
    )

    copied = preserved / "Tester" / "Agent-127.0.0.1-3000" / "logs" / source.name
    assert copied.read_bytes() == raw
    extracted = (preserved / "RTB_ATTEST_DIAG.log").read_text(encoding="utf-8").splitlines()
    assert extracted == [matching[matching.find("RTB_ATTEST_DIAG|"):]]


def test_stable_database_backup_includes_wal_and_survives_source_root_deletion(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    source_root = tmp_path / "pytest-123"
    source_root.mkdir()
    source = source_root / "rtb.db"
    connection = sqlite3.connect(source)
    connection.execute("PRAGMA journal_mode=WAL")
    connection.execute(
        "CREATE TABLE professional_stage_attempts ("
        "attempt_id TEXT,state TEXT,verdict TEXT,receipt_sha256 TEXT,"
        "committed_at_utc TEXT,outcome_json TEXT,receipt_json TEXT)"
    )
    expected = (
        "attempt-1", "COMMITTED", "PASS", "a" * 64,
        "2026-09-04T16:50:00Z", '{"status":"completed"}', '{"schema_version":6}',
    )
    connection.execute(
        "INSERT INTO professional_stage_attempts VALUES (?,?,?,?,?,?,?)", expected,
    )
    connection.commit()
    stable_root = tmp_path / "stable-evidence"
    monkeypatch.setattr(os, "replace", lambda *_args: pytest.fail("backup must not replace files"))

    preserved = _preserve_sqlite_database(source, stable_root)
    with closing(sqlite3.connect(f"file:{preserved.as_posix()}?mode=ro", uri=True)) as audit:
        assert audit.execute("SELECT * FROM professional_stage_attempts").fetchone() == expected
        assert _preserve_sqlite_database(source, stable_root) == preserved

    connection.close()
    shutil.rmtree(source_root)
    assert preserved == stable_root / "rtb.db"
    with closing(sqlite3.connect(f"file:{preserved.as_posix()}?mode=ro", uri=True)) as audit:
        assert audit.execute("SELECT * FROM professional_stage_attempts").fetchone() == expected


def test_sealed_report_is_captured_then_published_only_for_a_committed_receipt(
    tmp_path: Path,
) -> None:
    jobs_cwd = tmp_path / "tester-jobs"
    source = jobs_cwd / "professional" / "attempt-1" / "report.htm"
    source.parent.mkdir(parents=True)
    raw = b"sealed report"
    source.write_bytes(raw)
    capture_root = tmp_path / "private-capture"
    expected_sha256 = hashlib.sha256(raw).hexdigest()

    captured = _capture_sealed_report(source, capture_root, expected_sha256=expected_sha256)

    assert captured.is_relative_to(capture_root)
    assert not captured.is_relative_to(jobs_cwd)
    assert captured.read_bytes() == raw
    assert not source.exists()
    assert not (jobs_cwd / "report.htm").exists()

    with pytest.raises(ReceiptArtifactPreservationError) as refused:
        _publish_captured_report(
            captured, jobs_cwd, receipt_committed=False, expected_sha256=expected_sha256,
        )
    assert refused.value.check is ReceiptArtifactPreservationCheck.REPORT_PUBLICATION
    assert refused.value.receipt_committed is False
    assert not (jobs_cwd / "report.htm").exists()

    published = _publish_captured_report(
        captured, jobs_cwd, receipt_committed=True, expected_sha256=expected_sha256,
    )
    assert published == jobs_cwd / "report.htm"
    assert published.read_bytes() == raw
    assert not captured.exists()
    assert list(jobs_cwd.glob(".report-*.tmp")) == []


def test_report_capture_and_publication_failures_have_closed_reasons(
    tmp_path: Path,
) -> None:
    expected_sha256 = hashlib.sha256(b"sealed report").hexdigest()
    with pytest.raises(ReceiptArtifactPreservationError) as capture_failure:
        _capture_sealed_report(
            tmp_path / "missing.htm", tmp_path / "capture", expected_sha256=expected_sha256,
        )
    assert capture_failure.value.check is ReceiptArtifactPreservationCheck.REPORT_CAPTURE
    assert capture_failure.value.receipt_committed is False
    assert "missing.htm" not in str(capture_failure.value)

    with pytest.raises(ReceiptArtifactPreservationError) as publication_failure:
        _publish_captured_report(
            tmp_path / "missing.capture",
            tmp_path / "tester-jobs",
            receipt_committed=True,
            expected_sha256=expected_sha256,
        )
    assert publication_failure.value.check is ReceiptArtifactPreservationCheck.REPORT_PUBLICATION
    assert publication_failure.value.receipt_committed is True
    assert "missing.capture" not in str(publication_failure.value)


def test_database_preservation_failure_has_its_own_closed_reason(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        f"{__name__}._preserve_sqlite_database",
        lambda *_args: (_ for _ in ()).throw(sqlite3.OperationalError("private detail")),
    )

    with pytest.raises(
        ReceiptArtifactPreservationError,
        match=(
            r"code=ARTIFACT_PRESERVATION; check=DATABASE_BACKUP; "
            r"receipt_committed=true"
        ),
    ) as failure:
        _preserve_receipt_database(tmp_path / "source.db", tmp_path, receipt_committed=True)

    assert failure.value.check is ReceiptArtifactPreservationCheck.DATABASE_BACKUP
    assert failure.value.receipt_committed is True
    assert "private detail" not in str(failure.value)


def test_stable_journal_preservation_survives_numbered_pytest_source_root_deletion(
    tmp_path: Path,
) -> None:
    source_root = tmp_path / "pytest-123" / "Research-Phase5-fixture"
    logs = source_root / "Tester" / "Agent-127.0.0.1-3000" / "logs"
    logs.mkdir(parents=True)
    raw = b"raw Agent journal"
    source = logs / "20200131.log"
    source.write_bytes(raw)
    stable_destination = tmp_path.parent / "stable-professional-evidence"

    preserved = _preserve_agent_journals(
        source_root, tmp_path, preservation_destination=stable_destination,
    )
    shutil.rmtree(source_root.parent)

    assert not source_root.exists()
    assert preserved.is_relative_to(stable_destination)
    assert (
        preserved / "Tester" / "Agent-127.0.0.1-3000" / "logs" / source.name
    ).read_bytes() == raw


def test_live_receipt_gate_uses_one_os_temp_destination_for_manual_and_finalizer_preservation() -> None:
    import ast

    module = ast.parse(Path(__file__).read_text(encoding="utf-8"))
    gate = next(
        node for node in module.body
        if isinstance(node, ast.FunctionDef)
        and node.name == "test_professional_receipt_acceptance_persists_one_sealed_model4_receipt"
    )
    assignments = [
        node for node in ast.walk(gate)
        if isinstance(node, ast.Assign)
        and any(isinstance(target, ast.Name) and target.id == "stable_evidence_root"
                for target in node.targets)
    ]
    assert len(assignments) == 1
    assignment = assignments[0]
    assert isinstance(assignment.value, ast.Call)
    assert isinstance(assignment.value.func, ast.Name) and assignment.value.func.id == "Path"
    mkdtemp, = assignment.value.args
    assert isinstance(mkdtemp, ast.Call)
    assert isinstance(mkdtemp.func, ast.Attribute)
    assert isinstance(mkdtemp.func.value, ast.Name) and mkdtemp.func.value.id == "tempfile"
    assert mkdtemp.func.attr == "mkdtemp"
    assert all(
        not (isinstance(node, ast.Name) and node.id == "tmp_path")
        for node in ast.walk(assignment.value)
    )
    destinations = [
        keyword.value for call in ast.walk(gate) if isinstance(call, ast.Call)
        for keyword in call.keywords if keyword.arg == "preservation_destination"
    ]
    assert len(destinations) == 2
    assert all(isinstance(value, ast.Name) and value.id == "stable_evidence_root"
               for value in destinations)
    database_copies = [
        call for call in ast.walk(gate)
        if isinstance(call, ast.Call)
        and isinstance(call.func, ast.Name)
        and call.func.id == "_preserve_receipt_database"
    ]
    assert len(database_copies) == 2
    assert all(
        isinstance(call.args[0], ast.Name) and call.args[0].id == "rtb_db_path"
        and isinstance(call.args[1], ast.Name) and call.args[1].id == "stable_evidence_root"
        for call in database_copies
    )
    assert any(
        isinstance(call, ast.Call)
        and isinstance(call.func, ast.Attribute)
        and call.func.attr == "addfinalizer"
        and len(call.args) == 1
        and isinstance(call.args[0], ast.Name)
        and call.args[0].id == "preserve_receipt_database"
        for call in ast.walk(gate)
    )
    committed_assignment = next(
        node for node in ast.walk(gate)
        if isinstance(node, ast.Assign)
        and any(isinstance(target, ast.Name) and target.id == "receipt_committed"
                for target in node.targets)
        and isinstance(node.value, ast.Constant)
        and node.value.value is True
    )
    report_capture = next(
        call for call in ast.walk(gate)
        if isinstance(call, ast.Call)
        and isinstance(call.func, ast.Name)
        and call.func.id == "_capture_sealed_report"
    )
    report_publication = next(
        call for call in ast.walk(gate)
        if isinstance(call, ast.Call)
        and isinstance(call.func, ast.Name)
        and call.func.id == "_publish_captured_report"
    )
    assert report_capture.lineno < committed_assignment.lineno < report_publication.lineno


def test_preserve_agent_journals_copy_failure_leaves_clone_for_evidence(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    clone_root = tmp_path / "Research-Phase5-fixture"
    logs = clone_root / "Tester" / "Agent-127.0.0.1-3000" / "logs"
    logs.mkdir(parents=True)
    source = logs / "20200131.log"
    source.write_bytes(b"raw journal")
    monkeypatch.setattr("shutil.copy2", lambda *_args, **_kwargs: (_ for _ in ()).throw(OSError("copy failed")))

    with pytest.raises(OSError, match="copy failed"):
        _preserve_agent_journals(clone_root, tmp_path)

    assert source.read_bytes() == b"raw journal"


class ReceiptArtifactPreservationCheck(StrEnum):
    REPORT_CAPTURE = "REPORT_CAPTURE"
    REPORT_PUBLICATION = "REPORT_PUBLICATION"
    DATABASE_BACKUP = "DATABASE_BACKUP"


class ReceiptArtifactPreservationError(RuntimeError):
    code = "ARTIFACT_PRESERVATION"

    def __init__(
        self, check: ReceiptArtifactPreservationCheck, *, receipt_committed: bool,
    ) -> None:
        self.check = check
        self.receipt_committed = receipt_committed
        committed = str(receipt_committed).lower()
        super().__init__(
            f"receipt artifact preservation failed: code={self.code}; "
            f"check={check.value}; receipt_committed={committed}"
        )


def _preserve_sqlite_database(source: Path, evidence_root: Path) -> Path:
    """Use SQLite's online backup API directly so committed WAL state is included."""
    evidence_root.mkdir(parents=True, exist_ok=True)
    target = evidence_root / "rtb.db"
    source_uri = f"file:{source.resolve().as_posix()}?mode=ro"
    with closing(sqlite3.connect(source_uri, uri=True)) as source_connection:
        with closing(sqlite3.connect(target)) as target_connection:
            source_connection.backup(target_connection)
    return target


def _preserve_receipt_database(
    source: Path, evidence_root: Path, *, receipt_committed: bool,
) -> Path:
    try:
        return _preserve_sqlite_database(source, evidence_root)
    except (OSError, sqlite3.Error) as exc:
        raise ReceiptArtifactPreservationError(
            ReceiptArtifactPreservationCheck.DATABASE_BACKUP,
            receipt_committed=receipt_committed,
        ) from exc


def _capture_sealed_report(
    source: Path, capture_root: Path, *, expected_sha256: str,
) -> Path:
    target = capture_root / "report.htm.capture"
    try:
        raw = source.read_bytes()
        if hashlib.sha256(raw).hexdigest() != expected_sha256:
            raise OSError("sealed report digest mismatch")
        capture_root.mkdir(parents=True, exist_ok=True)
        target.write_bytes(raw)
        if hashlib.sha256(target.read_bytes()).hexdigest() != expected_sha256:
            raise OSError("captured report digest mismatch")
        source.unlink()
    except OSError as exc:
        try:
            target.unlink(missing_ok=True)
            source.unlink(missing_ok=True)
        except OSError as cleanup_exc:
            raise ReceiptArtifactPreservationError(
                ReceiptArtifactPreservationCheck.REPORT_CAPTURE,
                receipt_committed=False,
            ) from cleanup_exc
        raise ReceiptArtifactPreservationError(
            ReceiptArtifactPreservationCheck.REPORT_CAPTURE,
            receipt_committed=False,
        ) from exc
    return target


def _publish_captured_report(
    captured: Path,
    jobs_cwd: Path,
    *,
    receipt_committed: bool,
    expected_sha256: str,
) -> Path:
    if not receipt_committed:
        raise ReceiptArtifactPreservationError(
            ReceiptArtifactPreservationCheck.REPORT_PUBLICATION,
            receipt_committed=False,
        )
    target = jobs_cwd / "report.htm"
    temporary = jobs_cwd / f".report-{uuid.uuid4().hex}.tmp"
    try:
        raw = captured.read_bytes()
        if hashlib.sha256(raw).hexdigest() != expected_sha256:
            raise OSError("captured report digest mismatch")
        jobs_cwd.mkdir(parents=True, exist_ok=True)
        temporary.write_bytes(raw)
        if hashlib.sha256(temporary.read_bytes()).hexdigest() != expected_sha256:
            raise OSError("published report digest mismatch")
        os.replace(temporary, target)
        captured.unlink()
    except OSError as exc:
        try:
            temporary.unlink(missing_ok=True)
            target.unlink(missing_ok=True)
        except OSError as cleanup_exc:
            raise ReceiptArtifactPreservationError(
                ReceiptArtifactPreservationCheck.REPORT_PUBLICATION,
                receipt_committed=True,
            ) from cleanup_exc
        raise ReceiptArtifactPreservationError(
            ReceiptArtifactPreservationCheck.REPORT_PUBLICATION,
            receipt_committed=True,
        ) from exc
    return target


def _preserve_agent_journals(
    clone_root: Path,
    tmp_path: Path,
    *,
    preservation_destination: Path | None = None,
    attempt_id: str | None = None,
    reservation_sha256: str | None = None,
) -> Path:
    """Copy raw Agent journals before clone cleanup; DIAG extraction is supplementary."""
    evidence_root = preservation_destination or tmp_path
    preserved_root = evidence_root / "preserved-agent-journals" / clone_root.name
    diagnostic_frames: list[str] = []
    for source in clone_root.glob("Tester/Agent-*/logs/*.log"):
        destination = preserved_root / source.relative_to(clone_root)
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, destination)
        if attempt_id is None or reservation_sha256 is None:
            continue
        for line in decode_owned_journal(source.read_bytes()).splitlines():
            index = line.find("RTB_ATTEST_DIAG|")
            if index < 0:
                continue
            frame = line[index:]
            try:
                payload = json.loads(frame.removeprefix("RTB_ATTEST_DIAG|").rstrip())
            except json.JSONDecodeError:
                continue
            if (payload.get("attempt_id"), payload.get("reservation_sha256")) == (
                attempt_id,
                reservation_sha256,
            ):
                diagnostic_frames.append(frame)
    if attempt_id is not None and reservation_sha256 is not None:
        preserved_root.mkdir(parents=True, exist_ok=True)
        (preserved_root / "RTB_ATTEST_DIAG.log").write_text(
            "\n".join(diagnostic_frames) + ("\n" if diagnostic_frames else ""),
            encoding="utf-8",
        )
    return preserved_root


@contextmanager
def _isolated_live_terminal(
    source_root: Path, tmp_path: Path, *, enable_offline_firewall: bool = True,
    preservation_destination: Path | None = None,
):
    """Clone Research-01 with optional offline isolation and immutable caches."""
    clone_root = Path("C:/MT5") / f"Research-Phase5-{os.getpid()}-{uuid.uuid4().hex[:8]}"
    rule_name = f"RTB Phase5 offline {uuid.uuid4().hex}"
    assert clone_root.parent == Path("C:/MT5")
    assert clone_root.name.startswith("Research-Phase5-")
    if enable_offline_firewall:
        subprocess.run(
            [
                "netsh", "advfirewall", "firewall", "add", "rule",
                f"name={rule_name}", "dir=out", "action=block",
                f"program={clone_root / 'terminal64.exe'}", "enable=yes",
            ],
            check=True,
            capture_output=True,
            text=True,
        )
    try:
        clone_root.mkdir()
        for name in ("terminal64.exe", "MetaEditor64.exe", "metatester64.exe"):
            shutil.copy2(source_root / name, clone_root / name)
        for name in ("MQL5", "Profiles"):
            shutil.copytree(source_root / name, clone_root / name)
        shutil.copytree(source_root / "Config", clone_root / "Config")
        # The source terminal's chart cap may already be sufficient; enforce
        # the frozen campaign cap only in this disposable clone.
        _set_clone_max_bars(clone_root)
        server = source_root / "Bases" / "Darwinex-Demo"
        clone_server = clone_root / "Bases" / "Darwinex-Demo"
        (clone_server / "history").mkdir(parents=True)
        (clone_server / "ticks").mkdir()
        clone_history = clone_server / "history" / _LIVE_SYMBOL
        clone_ticks = clone_server / "ticks" / _LIVE_SYMBOL
        clone_history.mkdir()
        clone_ticks.mkdir()
        for year in (2019, 2020):
            shutil.copy2(server / "history" / _LIVE_SYMBOL / f"{year}.hcc", clone_history)
        for cached_tick_file in (server / "ticks" / _LIVE_SYMBOL).iterdir():
            if cached_tick_file.is_file():
                shutil.copy2(cached_tick_file, clone_ticks)
        shutil.copytree(server / "symbols", clone_server / "symbols")
        for metadata in (*server.glob("symbols-*.dat"), *server.glob("selected-*.dat")):
            shutil.copy2(metadata, clone_server / metadata.name)
        default_history = source_root / "Bases" / "Default" / "History" / _LIVE_SYMBOL
        if default_history.is_dir():
            shutil.copytree(
                default_history,
                clone_root / "Bases" / "Default" / "History" / _LIVE_SYMBOL,
            )
        shutil.copytree(source_root / "Tester" / "bases", clone_root / "Tester" / "bases")
        for source_agent in (source_root / "Tester").glob("Agent-*"):
            clone_agent = clone_root / "Tester" / source_agent.name
            shutil.copytree(
                source_agent,
                clone_agent,
                ignore=shutil.ignore_patterns("logs", "temp"),
            )
        # MT5 opens broker indexes for update even during an offline tester
        # run. The campaign pin is therefore enforced by canonical hash
        # readback before and after the run, rather than a filesystem
        # read-only bit that makes the terminal discard the symbol entirely.
        def file_sha256(path: Path) -> str:
            digest = hashlib.sha256()
            with path.open("rb") as handle:
                while chunk := handle.read(1024 * 1024):
                    digest.update(chunk)
            return digest.hexdigest()

        assert file_sha256(clone_root / "terminal64.exe") == file_sha256(
            source_root / "terminal64.exe"
        )
        registry_path = tmp_path / "isolated-terminals.yaml"
        registry_path.write_text(
            "terminals:\n"
            "  - id: research_01\n"
            f'    path: "{(clone_root / "terminal64.exe").as_posix()}"\n'
            "    mode: research\n",
            encoding="utf-8",
        )
        yield clone_root, registry_path
    finally:
        from rtb.process_inventory import list_terminal_processes, same_executable
        from rtb.tester.process import _request_main_window_close

        cleanup_error: Exception | None = None
        try:
            deadline = datetime.now().timestamp() + 15.0
            requested: set[int] = set()
            while datetime.now().timestamp() < deadline:
                running = tuple(
                    item
                    for item in list_terminal_processes()
                    if same_executable(
                        item.executable_path, clone_root / "terminal64.exe"
                    )
                )
                if not running:
                    break
                for item in running:
                    if item.parent_pid != os.getpid():
                        raise RuntimeError(
                            f"isolated terminal PID {item.pid} escaped test ownership"
                        )
                    if item.pid not in requested:
                        if not _request_main_window_close(item.pid):
                            raise RuntimeError(
                                "isolated terminal PID "
                                f"{item.pid} refused graceful cleanup"
                            )
                        requested.add(item.pid)
                __import__("time").sleep(0.1)
            else:
                raise RuntimeError("isolated terminal did not exit during cleanup")
        except Exception as exc:
            cleanup_error = exc
        finally:
            if enable_offline_firewall:
                try:
                    subprocess.run(
                        [
                            "netsh", "advfirewall", "firewall", "delete", "rule",
                            f"name={rule_name}",
                        ],
                        check=True,
                        capture_output=True,
                        text=True,
                    )
                except Exception as exc:
                    if cleanup_error is None:
                        cleanup_error = exc
                    else:
                        cleanup_error = RuntimeError(
                            f"{cleanup_error}; additionally failed to delete "
                            f"offline firewall rule {rule_name}: {exc}"
                        )
        preservation_error: Exception | None = None
        if clone_root.exists():
            try:
                _preserve_agent_journals(
                    clone_root, tmp_path, preservation_destination=preservation_destination,
                )
            except Exception as exc:
                preservation_error = exc
        if cleanup_error is None and preservation_error is None and clone_root.exists():
            for path in clone_root.rglob("*"):
                if path.is_file():
                    path.chmod(path.stat().st_mode | 0o200)
            shutil.rmtree(clone_root)
        if preservation_error is not None:
            if cleanup_error is not None:
                raise preservation_error from cleanup_error
            raise preservation_error
        if cleanup_error is not None:
            raise cleanup_error


def test_live_receipt_gate_forwards_one_orchestrator_now_to_all_evidence_timestamps() -> None:
    import ast

    module = ast.parse(Path(__file__).read_text(encoding="utf-8"))
    gate = next(
        node for node in module.body
        if isinstance(node, ast.FunctionDef)
        and node.name == "test_professional_receipt_acceptance_persists_one_sealed_model4_receipt"
    )
    now_assignments = [
        node for node in ast.walk(gate)
        if isinstance(node, ast.Assign)
        and any(isinstance(target, ast.Name) and target.id == "now" for target in node.targets)
    ]
    assert len(now_assignments) == 1
    now_call = now_assignments[0].value
    assert isinstance(now_call, ast.Call)
    assert isinstance(now_call.func, ast.Attribute)
    assert isinstance(now_call.func.value, ast.Name)
    assert (now_call.func.value.id, now_call.func.attr) == ("orchestrator_main", "_now_utc_iso")
    diagnostic_calls = [
        node for node in ast.walk(gate)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "run_attested_diagnostic"
    ]
    call, = diagnostic_calls
    timestamps = {
        keyword.arg: keyword.value for keyword in call.keywords
        if keyword.arg in {
            "dispatched_at_utc", "claimed_at_utc", "committed_at_utc", "recorded_at_utc",
        }
    }
    assert set(timestamps) == {
        "dispatched_at_utc", "claimed_at_utc", "committed_at_utc", "recorded_at_utc",
    }
    assert all(isinstance(value, ast.Name) and value.id == "now" for value in timestamps.values())
    completed_at_fns = [
        keyword.value for keyword in call.keywords if keyword.arg == "completed_at_fn"
    ]
    completed_at_fn, = completed_at_fns
    assert isinstance(completed_at_fn, ast.Attribute)
    assert isinstance(completed_at_fn.value, ast.Name)
    assert (completed_at_fn.value.id, completed_at_fn.attr) == (
        "orchestrator_main", "_now_utc_iso",
    )
    boundary_times = [
        keyword.value for node in ast.walk(gate) if isinstance(node, ast.Call)
        for keyword in node.keywords if keyword.arg == "recorded_at_utc"
        and isinstance(keyword.value, ast.Name) and keyword.value.id == "now"
    ]
    assert len(boundary_times) >= 2


def test_live_terminal_isolation_firewall_modes_are_explicit() -> None:
    """Compile-only avoids netsh; receipt and infrastructure keep the safe default."""
    import ast

    module = ast.parse(Path(__file__).read_text(encoding="utf-8"))
    functions = {
        node.name: node
        for node in module.body
        if isinstance(node, ast.FunctionDef)
    }
    helper = functions["_isolated_live_terminal"]
    assert [argument.arg for argument in helper.args.kwonlyargs] == [
            "enable_offline_firewall", "preservation_destination",
        ]
    assert isinstance(helper.args.kw_defaults[0], ast.Constant)
    assert helper.args.kw_defaults[0].value is True

    def isolation_calls(function_name: str) -> list[ast.Call]:
        return [
            node
            for node in ast.walk(functions[function_name])
            if isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id == "_isolated_live_terminal"
        ]

    compile_call, = isolation_calls("test_instrumented_attestation_source_compiles_in_real_metaeditor")
    assert [(keyword.arg, getattr(keyword.value, "value", None)) for keyword in compile_call.keywords] == [
        ("enable_offline_firewall", False)
    ]
    for function_name in (
        "test_professional_receipt_acceptance_persists_one_sealed_model4_receipt",
        "test_profile_bound_mcp_candidate_proves_owned_research_infrastructure",
    ):
        call, = isolation_calls(function_name)
        if function_name == "test_professional_receipt_acceptance_persists_one_sealed_model4_receipt":
            assert [keyword.arg for keyword in call.keywords] == ["preservation_destination"]
        else:
            assert not call.keywords

    helper_source = ast.get_source_segment(
        Path(__file__).read_text(encoding="utf-8"), helper
    )
    assert "if enable_offline_firewall:" in helper_source
    assert helper_source.count('"netsh", "advfirewall", "firewall"') == 2
    assert "\"delete\", \"rule\"" in helper_source
    assert "check=True" in helper_source


@pytest.mark.real_terminal
def test_instrumented_attestation_source_compiles_in_real_metaeditor(
    tmp_path: Path,
    request: pytest.FixtureRequest,
) -> None:
    """Compile only: no tester, database, receipt, campaign, or OOS work."""
    if os.environ.get("RTB_PROFESSIONAL_COMPILE_ACCEPTANCE_OPT_IN") != "1":
        pytest.skip("RTB_PROFESSIONAL_COMPILE_ACCEPTANCE_OPT_IN=1 is required")

    from rtb.flow.generation import DEFAULT_KERNEL_ROOT
    from rtb.registry.loader import load_registry
    from rtb.tester.attestation import instrument_mql_lifecycle, parse_mql_dependency_plan
    from rtb.tester.compile import compile_ea
    from rtb.tester.guard import approve

    source_registry = Path(__file__).resolve().parents[2] / "config" / "terminals.yaml"
    source_terminal = load_registry(source_registry).get("research_01")
    source_root = Path(source_terminal.path).parent
    assert source_terminal.installed and source_root == Path("C:/MT5/Research-01")

    cleanup = ExitStack()
    request.addfinalizer(cleanup.close)
    terminal_root, registry_path = cleanup.enter_context(
        _isolated_live_terminal(source_root, tmp_path, enable_offline_firewall=False)
    )
    registry = load_registry(registry_path)
    approved = approve(registry, "research_01")
    authored_source = _TECHNICAL_CONTROL_SOURCE_PATH.read_text(encoding="utf-8")
    probes, _manifest = parse_mql_dependency_plan(authored_source)
    instrumented_source = instrument_mql_lifecycle(
        authored_source,
        generation_input_sha256=hashlib.sha256(authored_source.encode()).hexdigest(),
        inputs={"FastPeriod": "int"},
        dependencies=probes,
    )

    project_root = terminal_root / "MQL5" / "Experts" / "rtb-generation" / "attestation-compile-gate"
    source_path = project_root / "Experts" / "technical_control_m15.mq5"
    source_path.parent.mkdir(parents=True)
    shutil.copytree(DEFAULT_KERNEL_ROOT, project_root / "Include" / "RTB")
    source_path.write_text(instrumented_source, encoding="utf-8", newline="\n")
    ex5_path = source_path.with_suffix(".ex5")
    assert not ex5_path.exists(), "the compile gate requires a fresh output artifact"

    compiled_path = compile_ea(
        approved,
        source_path,
        jobs_root=tmp_path / "compile-jobs",
        cwd=tmp_path / "compile-jobs",
    )

    compile_logs = tuple((tmp_path / "compile-jobs").rglob("compile.log"))
    assert len(compile_logs) == 1
    assert "Result: 0 errors" in compile_logs[0].read_text(encoding="utf-16-le")
    compile_receipt = {
        "source_sha256": hashlib.sha256(source_path.read_bytes()).hexdigest(),
        "ex5_sha256": hashlib.sha256(ex5_path.read_bytes()).hexdigest(),
    }
    assert source_path.read_text(encoding="utf-8") == instrumented_source
    assert compiled_path == ex5_path and ex5_path.is_file() and ex5_path.stat().st_size > 0
    assert compile_receipt == {
        "source_sha256": hashlib.sha256(instrumented_source.encode()).hexdigest(),
        "ex5_sha256": hashlib.sha256(compiled_path.read_bytes()).hexdigest(),
    }


@pytest.mark.real_terminal
def test_professional_receipt_acceptance_persists_one_sealed_model4_receipt(
    rtb_db_path: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    request: pytest.FixtureRequest,
) -> None:
    """One direct, owned Model4 causality run seals a decisive PASS receipt."""
    if os.environ.get("RTB_PROFESSIONAL_RECEIPT_ACCEPTANCE_OPT_IN") != "1":
        pytest.skip("RTB_PROFESSIONAL_RECEIPT_ACCEPTANCE_OPT_IN=1 is required")

    from rtb.causality.storage import CausalityEvidenceRepository
    from rtb.operator_jobs.progress import JOB_ID_ENV, JOB_OWNER_ENV
    from rtb.orchestrator.bootstrap import compose_candidate_artifacts, stage_candidate_artifacts
    from rtb.orchestrator.producers import _reservation
    from rtb.orchestrator.professional import (
        DiagnosticExecution,
        ProfessionalEvidenceCoordinator,
        run_attested_diagnostic,
    )
    from rtb.registry.loader import load_registry
    from rtb.storage.campaigns import OOSResultRepository
    from rtb.storage.evidence import load_professional_evidence_authority
    from rtb.tester.guard import approve
    from rtb.tester.process import copy_ticks_range_chunked
    from rtb.tester.profile_probe import capture_profile
    from rtb.tester.receipt import TesterExecutionReceipt

    from_date, selected_to_date = _professional_receipt_acceptance_dates()
    # Tester reservations use an exclusive UTC endpoint while preserving the
    # operator-selected completed weekday-endpoint interval. Reservations use
    # the following midnight as their exclusive UTC endpoint.
    to_date = selected_to_date + timedelta(days=1)
    tester_timeout_seconds = _professional_receipt_tester_timeout_seconds(
        from_date, selected_to_date,
    )
    date_prefix = from_date.strftime("%Y%m%d")
    source_registry = Path(__file__).resolve().parents[2] / "config" / "terminals.yaml"
    source_terminal = load_registry(source_registry).get("research_01")
    source_root = Path(source_terminal.path).parent
    assert source_terminal.installed and source_root == Path("C:/MT5/Research-01")

    stable_evidence_root = Path(tempfile.mkdtemp(prefix="rtb-professional-receipt-evidence-"))
    print(f"professional receipt evidence root: {stable_evidence_root}")
    receipt_committed = False
    captured_report_path: Path | None = None

    def preserve_receipt_database() -> None:
        _preserve_receipt_database(
            rtb_db_path,
            stable_evidence_root,
            receipt_committed=receipt_committed,
        )

    request.addfinalizer(preserve_receipt_database)

    def discard_unpublished_report_capture() -> None:
        if captured_report_path is None:
            return
        try:
            captured_report_path.unlink(missing_ok=True)
        except OSError as exc:
            raise ReceiptArtifactPreservationError(
                ReceiptArtifactPreservationCheck.REPORT_CAPTURE,
                receipt_committed=receipt_committed,
            ) from exc

    request.addfinalizer(discard_unpublished_report_capture)
    cleanup = ExitStack()
    request.addfinalizer(cleanup.close)
    terminal_root, registry_path = cleanup.enter_context(
        _isolated_live_terminal(
            source_root, tmp_path, preservation_destination=stable_evidence_root,
        )
    )
    terminal = load_registry(registry_path).get("research_01")
    assert terminal.installed and Path(terminal.path).parent == terminal_root
    # This test-only authority signs the receipt. Verifying it later with the
    # machine's default DPAPI authority correctly fails closed as
    # AUTHORITY/SIGNATURE_VERIFICATION; use this same key for an external audit.
    monkeypatch.setenv("RTB_PROFESSIONAL_EVIDENCE_KEY", "ab" * 32)
    # Direct CLI attribution is intentionally absent; the production helper
    # owns that policy and must not receive test-invented identity JSON.
    monkeypatch.delenv(JOB_ID_ENV, raising=False)
    monkeypatch.delenv(JOB_OWNER_ENV, raising=False)

    start_utc = f"{from_date.isoformat()}T00:00:00Z"
    end_utc = f"{to_date.isoformat()}T00:00:00Z"
    campaign_key = f"{date_prefix}-campaign-model4-receipt"
    now = orchestrator_main._now_utc_iso()
    assert re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z", now)
    with db.connect(rtb_db_path) as conn:
        campaign = CampaignRepository(conn).create(
            campaign_id=campaign_key,
            spec_json="{}",
            limits=_LIMITS,
            train_start_utc=start_utc,
            train_end_utc=end_utc,
            validation_start_utc=start_utc,
            validation_end_utc=end_utc,
            oos_start_utc=end_utc,
            oos_end_utc=f"{(to_date + timedelta(days=1)).isoformat()}T00:00:00Z",
            created_at_utc=now,
        )

    snapshot_json = "{}"
    with db.connect(rtb_db_path) as conn:
        profile_launcher = OwnedProcessLauncher()
        scoped_manifest = _receipt_acceptance_manifest_callback(
            conn, terminal, start_utc=start_utc, end_utc=end_utc, launcher=profile_launcher,
        )
        profile_id = capture_profile(
            conn,
            terminal,
            {
                "symbol": _SYMBOL, "base_symbol": _SYMBOL, "model": 4,
                "deposit": 10_000.0, "tester_agent": "local", "commission_per_lot": 0.0,
                "slippage_points": 0.0, "sessions": ["mon-fri:00:00-23:59"], "timezone": "UTC",
                "dataset_snapshot_json": snapshot_json,
                "dataset_sha256": hashlib.sha256(snapshot_json.encode()).hexdigest(),
            },
            launcher=profile_launcher,
            post_observation_dataset_snapshot=scoped_manifest,
            timeout=600.0,
            actor="model4-receipt-acceptance",
        )
        stored_profile = conn.execute(
            "SELECT schema_version,model,profile_json,profile_sha256 "
            "FROM tester_execution_profiles WHERE id=?", (profile_id,),
        ).fetchone()
        assert stored_profile is not None
        from rtb.storage.campaigns import CampaignExecutionProfileInput
        ExecutionProfileRepository(conn).bind_once(
            campaign.id,
            profile=CampaignExecutionProfileInput(*stored_profile),
            recorded_at_utc=now,
        )

    workspace_root = tmp_path / "generation"
    design_id = f"{date_prefix}-{_SYMBOL.lower()}-{_PERIOD.lower()}-model4receipt-001"
    candidate_id = f"{date_prefix}-{_SYMBOL.lower()}-{_PERIOD.lower()}-model4candidate-001"
    design = _technical_control_design(strategy_id=f"{date_prefix}-model4-receipt-control")
    mcp_argv = _mcp_argv(db_path=rtb_db_path, workspace_root=workspace_root, campaign_id=campaign_key)
    mcp_argv[mcp_argv.index("--registry") + 1] = str(registry_path)
    mcp_argv[mcp_argv.index("--staging-root") + 1] = str(terminal_root / "staging")
    mcp_argv[mcp_argv.index("--from-date") + 1] = from_date.isoformat()
    mcp_argv[mcp_argv.index("--to-date") + 1] = selected_to_date.isoformat()
    # This focused sealing gate deliberately fakes authoring smoke/semantic
    # diagnostics: they are deterministic setup, not the semantics under test.
    # Compilation remains the production adapter so the final staged .ex5 is
    # compiled from production-instrumented source.  The sole real tester run
    # is the Model4 owner/journal/reconstruction/sealing dispatch below.
    tester_runs = {"authoring_smoke_fake": 0, "authoring_semantic_fake": 0, "model4_real": 0}

    def fake_authoring_smoke(_ex5_path: Path) -> SmokeReport:
        tester_runs["authoring_smoke_fake"] += 1
        return SmokeReport(passed=True, trades=5)

    def fake_authoring_semantic(_ex5_path: Path) -> str:
        tester_runs["authoring_semantic_fake"] += 1
        return _technical_control_semantic_diagnostic_log()

    monkeypatch.setattr(mcp_main, "make_real_smoke_fn", lambda *_args, **_kwargs: fake_authoring_smoke)
    monkeypatch.setattr(
        mcp_main, "make_real_diagnostic_fn", lambda *_args, **_kwargs: fake_authoring_semantic,
    )
    server, connection = mcp_main._bootstrap(
        mcp_argv, mt5_api_factory=mcp_main._default_mt5_api_factory,
    )
    try:
        mint = _walk_authoring_to_mint(
            server, design=design, design_id=design_id, campaign=campaign,
            candidate_id=candidate_id,
            source=_TECHNICAL_CONTROL_SOURCE_PATH.read_text(encoding="utf-8"),
        )
    finally:
        connection.disconnect()
    assert mint["freeze_and_mint"]["status"] == "minted", mint["freeze_and_mint"]

    with db.connect(rtb_db_path) as conn:
        candidate = CandidateRepository(conn).get(candidate_id)
        record = StrategyDesignRepository(conn).get_by_candidate(candidate.id)
        assert record is not None
        if CandidateCausalAuthorityRepository(conn).get(candidate.id) is None:
            autonomous.bind_generated_authority(conn, record=record, candidate=candidate, now_utc=now)
        authority = CandidateCausalAuthorityRepository(conn).require(candidate.id)
        artifacts = replace(
            compose_candidate_artifacts(
                workspace_root=workspace_root,
                design_id=record.design_id,
                strategy_id=json.loads(record.design_json)["strategy_id"],
                code_sha256=record.code_sha256,
                entry_state=CandidateState(candidate.state),
                symbol=_SYMBOL,
                period=_PERIOD,
            ),
            jobs_cwd=tmp_path / "tester-jobs",
        )
        assert artifacts.mq5_path is not None and artifacts.ex5_path is not None
        # Authoring workspace, jobs root, and SQLite DB are disposable tmp_path state.
        assert all(path.is_relative_to(tmp_path) for path in (
            workspace_root, artifacts.mq5_path, artifacts.ex5_path, artifacts.jobs_cwd, rtb_db_path,
        ))
        assert hashlib.sha256(artifacts.ex5_path.read_bytes()).hexdigest() == artifacts.code_sha256
        reservation = _reservation(
            conn, campaign, candidate, artifacts, json.loads(candidate.params_json),
            stage="causality", ordinal=1, from_date=from_date, to_date=to_date,
        )
        runtime = ExecutionProfileRepository(conn).runtime_projection(
            ExecutionProfileRepository(conn).project_for_campaign(campaign.id).profile_id
        )
        captured_manifest = parse_evaluation_dataset_manifest(
            runtime.runtime_profile.dataset_snapshot_json, decisive=True
        )
        assert captured_manifest.windows and all(window.count > 0 for window in captured_manifest.windows)
        assert isinstance(captured_manifest, EvaluationDatasetManifestV3)
        assert captured_manifest.real_tick_coverage.windows and all(
            coverage.chunks and all(chunk.tick_count > 0 for chunk in coverage.chunks)
            for coverage in captured_manifest.real_tick_coverage.windows
        ), "selected weekdays are not assumed market-open; capture must prove tick coverage"
        evidence_authority = load_professional_evidence_authority(required=True)
        assert evidence_authority is not None
        attempts = ProfessionalAttemptRepository(conn, evidence_authority)
        evidence = CausalityEvidenceRepository(conn, evidence_authority)
        coordinator = ProfessionalEvidenceCoordinator(evidence, evidence_authority)
        calls = {"boundary": 0}
        boundary = OwnedMt5ProfessionalBoundary(
            terminal_data_dir=terminal_root,
            tester_timeout_seconds=tester_timeout_seconds,
        )
        approved = approve(load_registry(registry_path), terminal.id)
        with stage_candidate_artifacts(approved=approved, artifacts=artifacts) as staged:
            assert staged.mq5_path is not None and staged.ex5_path is not None
            # Staged binaries belong only to the disposable terminal clone; jobs remain
            # under tmp_path and are not asserted against the terminal tree.
            assert staged.mq5_path.is_relative_to(terminal_root)
            assert staged.ex5_path.is_relative_to(terminal_root)
            assert staged.jobs_cwd.is_relative_to(tmp_path)

            attempt_identity: dict[str, str] = {}

            def spawn(attempt_id, identity):
                nonlocal captured_report_path
                attempt_identity["attempt_id"] = attempt_id
                attempt_identity["reservation_sha256"] = identity.canonical_sha256()
                calls["boundary"] += 1
                tester_runs["model4_real"] += 1
                execution = boundary(
                    approved=approved, artifacts=staged, reservation=identity, stage="causality",
                    ordinal=1, attempt_id=attempt_id, evaluation_mode="tick",
                    professional_profile=runtime.runtime_profile, recorded_at_utc=now,
                )
                assert execution.report is not None
                captured_report_path = _capture_sealed_report(
                    artifacts.jobs_cwd / "professional" / attempt_id / "report.htm",
                    stable_evidence_root / ".report-capture" / attempt_id,
                    expected_sha256=execution.receipt.report_sha256,
                )
                return DiagnosticExecution(
                    execution.receipt, execution.diagnostic_log, execution.net_profit,
                    execution.total_trades, execution.report.metrics.max_drawdown,
                )

            try:
                result = run_attested_diagnostic(
                    attempts=attempts, coordinator=coordinator, candidate_db_id=candidate.id,
                    campaign_key=campaign.campaign_id, authority=authority, reservation=reservation,
                    ordinal=1, spawn=spawn, dispatched_at_utc=now, claimed_at_utc=now,
                    committed_at_utc=now, recorded_at_utc=now,
                    completed_at_fn=orchestrator_main._now_utc_iso,
                )
            finally:
                if attempt_identity:
                    _preserve_agent_journals(
                        terminal_root,
                        tmp_path,
                        attempt_id=attempt_identity["attempt_id"],
                        reservation_sha256=attempt_identity["reservation_sha256"],
                        preservation_destination=stable_evidence_root,
                    )
        assert calls == {"boundary": 1}
        assert tester_runs == {
            "authoring_smoke_fake": 1, "authoring_semantic_fake": 2, "model4_real": 1,
        }, (
            "run_semantic is advisory; freeze_and_mint independently revalidates the final "
            "authored bytes; only Model4 is real"
        )
        assert result is not None and result.verdict == "PASS"
        ledger = attempts.ledger(candidate_id=candidate.id, stage="causality")
        assert ledger.total_search_cost == 1 and ledger.complete is True
        attempt = ledger.attempts[0]
        assert attempt.state == "COMMITTED" and attempt.verdict == "PASS"
        assert attempt.receipt_json is not None and attempt.receipt_sha256 is not None
        receipt = TesterExecutionReceipt.from_json(attempt.receipt_json)
        assert receipt.canonical_json() == attempt.receipt_json
        assert receipt.canonical_sha256() == attempt.receipt_sha256
        receipt.require_decisive()
        assert receipt.effective.model == reservation.model == 4
        assert receipt.reservation_identity == reservation
        assert receipt.reservation_identity.candidate_id == authority.candidate_key == candidate.candidate_id
        assert receipt.reservation_identity.campaign_id == campaign.campaign_id
        assert receipt.reservation_identity.design_sha256 == authority.design_sha256
        assert receipt.reservation_identity.code_sha256 == authority.code_sha256 == artifacts.code_sha256
        assert receipt.reservation_identity.campaign_profile_sha256 == authority.campaign_profile_sha256
        assert receipt.reservation_identity.requested_profile_sha256 == authority.runtime_profile_sha256
        assert receipt.reservation_identity.dataset_sha256 == runtime.runtime_profile.dataset_sha256
        assert receipt.dataset.pinned_sha256 == runtime.runtime_profile.dataset_sha256
        assert (
            receipt.reservation_identity.requested_window_from_utc,
            receipt.reservation_identity.requested_window_to_utc,
        ) == (start_utc, end_utc)
        assert attempts.require_passing_attempt(
            attempt_id=attempt.attempt_id, candidate_id=candidate.id, stage="causality",
        ) == attempt
        assert evidence.get(candidate.id) == result
        assert CandidateRepository(conn).get(candidate_id).state == CandidateState.GENERATED.value
        assert OOSResultRepository(conn).get(campaign.id) is None
        assert attempts.ledger(candidate_id=candidate.id, stage="final-oos").attempts == ()
        assert StagedOptimizationRepository(conn).list_dispatches(candidate.id) == ()
        receipt_committed = True
        assert captured_report_path is not None
        durable_report_path = _publish_captured_report(
            captured_report_path,
            artifacts.jobs_cwd,
            receipt_committed=receipt_committed,
            expected_sha256=receipt.report_sha256,
        )
        captured_report_path = None
        preserved_db = _preserve_receipt_database(
            rtb_db_path, stable_evidence_root, receipt_committed=receipt_committed,
        )
        print(f"professional receipt database: {preserved_db}")
        with closing(
            sqlite3.connect(f"file:{preserved_db.as_posix()}?mode=ro", uri=True)
        ) as audit:
            preserved_attempt = audit.execute(
                "SELECT attempt_id,state,verdict,receipt_sha256,committed_at_utc,"
                "outcome_json,receipt_json FROM professional_stage_attempts WHERE attempt_id=?",
                (attempt.attempt_id,),
            ).fetchone()
        assert preserved_attempt == (
            attempt.attempt_id, attempt.state, attempt.verdict, attempt.receipt_sha256,
            attempt.committed_at_utc, attempt.outcome_json, attempt.receipt_json,
        )

        post_run = receipt.post_run_evidence
        assert post_run is not None
        from rtb.owned_process import (
            PostRunArtifactEvidence,
            SpawnOriginIdentity,
            owned_artifact_composite_sha256,
        )
        origin = SpawnOriginIdentity(**json.loads(post_run.spawn_origin_json))
        sealed = PostRunArtifactEvidence(**json.loads(post_run.artifact_evidence_json))
        assert all(len(value) == 64 for value in (
            sealed.origin_sha256, sealed.journal_append_sha256, sealed.journal_after_sha256,
            sealed.report_sha256, post_run.owned_composite_sha256,
        ))
        assert sealed.origin_sha256 == origin.canonical_sha256()
        assert owned_artifact_composite_sha256(origin, sealed) == post_run.owned_composite_sha256
        journal_path, report_path = Path(origin.journal_path), Path(origin.report_path)
        assert journal_path.is_relative_to(terminal_root)
        assert report_path.is_relative_to(terminal_root)
        # Re-read through the production-equivalent rotating reader; a real
        # completion may cross the host-local midnight journal boundary.
        journal_reader = RotatingJournal(
            lambda day: journal_path.parent / f"{day:%Y%m%d}.log",
            journal_mode="replace",
        )
        journal_bytes = journal_reader.read_bytes()
        report_bytes = durable_report_path.read_bytes()
        assert hashlib.sha256(journal_bytes).hexdigest() == sealed.journal_append_sha256
        assert hashlib.sha256(journal_bytes).hexdigest() == sealed.journal_after_sha256
        assert hashlib.sha256(report_bytes).hexdigest() == sealed.report_sha256 == receipt.report_sha256
        assert durable_report_path.is_relative_to(artifacts.jobs_cwd)
        assert hashlib.sha256(durable_report_path.read_bytes()).hexdigest() == receipt.report_sha256

        journal_lines = decode_owned_journal(journal_bytes).splitlines()

        def extracted_frames(prefix: str) -> tuple[str, ...]:
            # Match production extraction: prefixes can follow terminal decoration.
            return tuple(line[line.find(prefix):] for line in journal_lines if line.find(prefix) >= 0)

        diagnostic_frames = extracted_frames("RTB_ATTEST_DIAG|")
        diagnostic_payloads = tuple(
            json.loads(frame.removeprefix("RTB_ATTEST_DIAG|").rstrip())
            for frame in diagnostic_frames
        )
        assert diagnostic_payloads and all(
            (payload.get("attempt_id"), payload.get("reservation_sha256")) == (
                attempt.attempt_id, reservation.canonical_sha256(),
            ) for payload in diagnostic_payloads
        )
        raw_frames = tuple(extract_attestation_frames(journal_lines))
        raw_payloads = tuple(canonical_attestation_frame(frame).payload for frame in raw_frames)
        assert all(
            (payload.get("attempt_id"), payload.get("reservation_sha256")) == (
                attempt.attempt_id, reservation.canonical_sha256(),
            ) for payload in raw_payloads
        )
        matching = tuple(
            (frame, payload) for frame, payload in zip(raw_frames, raw_payloads, strict=True)
            if (payload.get("attempt_id"), payload.get("reservation_sha256")) == (
                attempt.attempt_id, reservation.canonical_sha256(),
            )
        )
        assert matching and all(
            (payload.get("attempt_id"), payload.get("reservation_sha256")) == (
                attempt.attempt_id, reservation.canonical_sha256(),
            ) for _frame, payload in matching
        )
        matching_diagnostics = tuple(
            frame for frame in diagnostic_frames
            if (payload := json.loads(frame.removeprefix("RTB_ATTEST_DIAG|").rstrip())).get(
                "attempt_id"
            ) == attempt.attempt_id
            and payload.get("reservation_sha256") == reservation.canonical_sha256()
        )
        assert matching_diagnostics
        capability = next(
            frame for frame in matching_diagnostics
            if json.loads(frame.removeprefix("RTB_ATTEST_DIAG|").rstrip())["event"] == "CAPABILITY"
        )
        assert len(capability) == 4000, "the limit applies to the extracted journal frame only"
        assert sum(payload.get("event") == "DAILY_EXTREMA" for _frame, payload in matching) >= 1
        assert sum(payload.get("event") == "START" for _frame, payload in matching) == 1
        assert sum(payload.get("event") == "END" for _frame, payload in matching) == 1
        segment_frames = extracted_frames("RTB_TICK_SEGMENT|")
        segment_payloads = tuple(
            json.loads(frame.removeprefix("RTB_TICK_SEGMENT|").rstrip()) for frame in segment_frames
        )
        assert len(segment_payloads) >= 3
        assert [payload["event"] for payload in segment_payloads] == [
            "START", *("SEGMENT" for _ in segment_payloads[1:-1]), "END",
        ]
        assert all(
            (payload["attempt_id"], payload["reservation_sha256"]) == (
                attempt.attempt_id,
                reservation.canonical_sha256(),
            )
            for payload in segment_payloads
        )
        mt5 = __import__("MetaTrader5")
        assert mt5.initialize(path=terminal.path, portable=True, timeout=120_000)
        try:
            def raw_copy_ticks(symbol, start, end, flags):
                rows = mt5.copy_ticks_range(symbol, start, end, flags)
                assert rows is not None, mt5.last_error()
                return rows

            _verify_receipt_acceptance_tick_tail(
                journal_bytes, receipt, attempt_id=attempt.attempt_id,
                independent_reader=IndependentTickEvidenceReader(
                    lambda symbol, start, end, flags, period: copy_ticks_range_chunked(
                        raw_copy_ticks, symbol, start, end, flags, timeframe=period,
                    )
                ),
            )
        finally:
            mt5.shutdown()


@pytest.mark.real_terminal
def test_profile_bound_mcp_candidate_proves_owned_research_infrastructure(
    rtb_db_path: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    request: pytest.FixtureRequest,
) -> None:
    """Owned real-terminal proof with a frozen frequent non-edge control."""
    if os.environ.get("RTB_PROFESSIONAL_LIVE_E2E_OPT_IN") != "1":
        pytest.skip(
            "RTB_PROFESSIONAL_LIVE_E2E_OPT_IN=1 is required for the owned "
            "profile-bound same-candidate real-terminal proof"
        )

    from fastapi.testclient import TestClient

    from rtb.api.app import create_app
    from rtb.api.deps import ApiSettings
    from rtb.orchestrator.driver import required_evaluation_windows
    from rtb.owned_process import OwnedProcessLauncher
    from rtb.pipeline_config import load_profile
    from rtb.registry.loader import load_registry
    from rtb.storage.campaigns import CampaignExecutionProfileInput
    from rtb.tester.attestation import IndependentTickEvidenceReader
    from rtb.tester.backtest import run_backtest
    from rtb.tester.guard import approve
    from rtb.tester.process import copy_ticks_range_chunked
    from rtb.tester.profile_probe import capture_profile
    from rtb.tester.tickdata import build_evaluation_dataset_manifest

    source_registry = Path(__file__).resolve().parents[2] / "config" / "terminals.yaml"
    source_registry_model = load_registry(source_registry)
    source_terminal = source_registry_model.get("research_01")
    source_root = Path(source_terminal.path).parent
    assert source_terminal.installed and source_root == Path("C:/MT5/Research-01")
    tester_history_root = (
        source_root / "Tester" / "bases" / "Darwinex-Demo" / "history"
        / _SYMBOL
    )
    tester_histories = tuple(tester_history_root / f"{year}.hcs" for year in (2019, 2020))
    if not all(path.is_file() for path in tester_histories):
        provision_report = run_backtest(
            approve(source_registry_model, "research_01"),
            source_root / "MQL5" / "Experts" / "Examples" / "ChartInChart"
            / "ChartInChart.ex5",
            symbol=_SYMBOL,
            period=_PERIOD,
            from_date=datetime.fromisoformat(_TECHNICAL_TRAIN_START.replace("Z", "+00:00")).date(),
            to_date=datetime.fromisoformat(_TECHNICAL_OOS_END.replace("Z", "+00:00")).date(),
            model=4,
            jobs_root=tmp_path / "provision-jobs",
            timeout=1_200,
        )
        assert provision_report.is_file()
        assert all(path.is_file() for path in tester_histories)
    cleanup = ExitStack()
    request.addfinalizer(cleanup.close)
    terminal_root, registry_path = cleanup.enter_context(
        _isolated_live_terminal(source_root, tmp_path)
    )
    terminal = load_registry(registry_path).get("research_01")
    terminal_root = Path(terminal.path).parent
    assert terminal.installed and terminal_root.name.startswith("Research-Phase5-")
    monkeypatch.setenv("RTB_PROFESSIONAL_EVIDENCE_KEY", "ab" * 32)
    live_conn = db.connect(rtb_db_path)
    campaign = CampaignRepository(live_conn).create(
        campaign_id="camp_phase5_non_edge_technical_control_live",
        spec_json="{}",
        limits=_LIMITS,
        train_start_utc=_TECHNICAL_TRAIN_START,
        train_end_utc=_TECHNICAL_TRAIN_END,
        validation_start_utc=_TECHNICAL_VALIDATION_START,
        validation_end_utc=_TECHNICAL_VALIDATION_END,
        oos_start_utc=_TECHNICAL_OOS_START,
        oos_end_utc=_TECHNICAL_OOS_END,
        created_at_utc=_CAMPAIGN_CREATED_AT,
    )
    live_conn.close()
    config_path = _write_config_file(
        tmp_path, professional=True, live_minimal=True,
        rare_signal_horizon=False,
        parameter_name=_PARAMETER_NAME, parameter_step=1,
    )
    evaluation_windows = required_evaluation_windows(campaign, load_profile(config_path))

    def scoped_manifest(*_args) -> str:
        mt5 = __import__("MetaTrader5")
        if not mt5.initialize(path=terminal.path, portable=True, timeout=120_000):
            raise RuntimeError("owned scoped tick observation could not initialize")
        try:
            terminal_info = mt5.terminal_info()
            contract = mt5.symbol_info(_SYMBOL)
            if terminal_info is None or contract is None:
                raise RuntimeError("owned scoped tick observation is incomplete")
            if not mt5.symbol_select(_SYMBOL, True):
                raise RuntimeError(f"owned scoped symbol selection failed: {mt5.last_error()}")

            def raw_copy_ticks(symbol, start, end, flags):
                for _ in range(20):
                    rows = mt5.copy_ticks_range(symbol, start, end, flags)
                    if rows is not None:
                        return rows
                    __import__("time").sleep(0.25)
                raise RuntimeError(f"owned CopyTicksRange failed: {mt5.last_error()}")
            copy_ticks = IndependentTickEvidenceReader(
                lambda symbol, start, end, flags, timeframe=None: copy_ticks_range_chunked(
                    raw_copy_ticks, symbol, start, end, flags, timeframe=timeframe,
                )
            )
            contract_payload = json.dumps(
                {
                    name: getattr(contract, name)
                    for name in (
                        "name", "digits", "point", "trade_contract_size", "volume_min",
                        "volume_max", "volume_step", "trade_stops_level",
                        "trade_freeze_level",
                    )
                },
                sort_keys=True,
                separators=(",", ":"),
                allow_nan=False,
            )
            manifest = build_evaluation_dataset_manifest(
                copy_ticks,
                terminal_id=terminal.id,
                terminal_build=terminal_info.build,
                model=4,
                symbol=_SYMBOL,
                symbol_contract_sha256=hashlib.sha256(contract_payload.encode()).hexdigest(),
                period=_PERIOD,
                windows=evaluation_windows,
            )
            return canonical_evaluation_manifest_json(manifest)
        finally:
            mt5.shutdown()

    snapshot_json = "{}"
    conn = db.connect(rtb_db_path)
    profile_id = capture_profile(
        conn,
        terminal,
        {
            "symbol": _SYMBOL,
            "base_symbol": _SYMBOL,
            "model": 4,
            "deposit": 10_000.0,
            "tester_agent": "local",
            "commission_per_lot": 0.0,
            "slippage_points": 0.0,
            "sessions": ["mon-fri:00:00-23:59"],
            "timezone": "UTC",
            "dataset_snapshot_json": snapshot_json,
            "dataset_sha256": hashlib.sha256(snapshot_json.encode()).hexdigest(),
        },
        launcher=OwnedProcessLauncher(),
        post_observation_dataset_snapshot=scoped_manifest,
        timeout=600.0,
        actor="phase5-live-proof",
    )
    stored_profile = conn.execute(
        "SELECT schema_version,model,profile_json,profile_sha256 "
        "FROM tester_execution_profiles WHERE id=?",
        (profile_id,),
    ).fetchone()
    conn.close()

    conn = db.connect(rtb_db_path)
    conn.execute(
        "UPDATE campaigns SET created_at_utc=? WHERE id=?",
        ((datetime.now().astimezone() - timedelta(hours=1)).isoformat(), campaign.id),
    )
    ExecutionProfileRepository(conn).bind_once(
        campaign.id,
        profile=CampaignExecutionProfileInput(*stored_profile),
        recorded_at_utc=datetime.now().astimezone().isoformat(),
    )
    conn.close()

    workspace_root = tmp_path / "live-generation"
    design = _technical_control_design(strategy_id="phase5-non-edge-technical-control-v1")
    mcp_argv = _mcp_argv(
        db_path=rtb_db_path,
        workspace_root=workspace_root,
        campaign_id=campaign.campaign_id,
    )
    mcp_argv[mcp_argv.index("--registry") + 1] = str(registry_path)
    mcp_argv[mcp_argv.index("--staging-root") + 1] = str(terminal_root / "staging")
    mcp_argv[mcp_argv.index("--symbol") + 1] = _SYMBOL
    mcp_argv[mcp_argv.index("--period") + 1] = _PERIOD
    # Authoring observes only the already-frozen in-sample interval; validation
    # and OOS remain unavailable while the executable authority is minted.
    mcp_argv[mcp_argv.index("--from-date") + 1] = _TECHNICAL_TRAIN_START[:10]
    mcp_argv[mcp_argv.index("--to-date") + 1] = _TECHNICAL_TRAIN_END[:10]
    server, connection = mcp_main._bootstrap(
        mcp_argv,
        mt5_api_factory=mcp_main._default_mt5_api_factory,
    )
    try:
        mint = _walk_authoring_to_mint(
            server,
            design=design,
            design_id="20260821-design-phase5-technical-control-v1",
            campaign=campaign,
            candidate_id="20260821-cand-phase5-technical-control-v1",
            source=_TECHNICAL_CONTROL_SOURCE_PATH.read_text(encoding="utf-8"),
        )
    finally:
        connection.disconnect()

    mint_result = mint["freeze_and_mint"]
    if mint_result["status"] != "minted":
        # This is an infrastructure proof, not an edge-discovery mandate.
        # A semantic evidence-floor refusal is an honest fail-closed result
        # after owned profile capture and scoped raw-tick pinning; it must not
        # be converted into another strategy/window attempt.
        assert mint_result["status"] == "rejected"
        assert mint_result["stage"] == "semantic"
        conn = db.connect(rtb_db_path)
        try:
            assert ExecutionProfileRepository(conn).project_for_campaign(
                campaign.id
            ).profile_id == profile_id
            assert conn.execute("SELECT COUNT(*) FROM candidates").fetchone()[0] == 0
            assert conn.execute("SELECT COUNT(*) FROM oos_results").fetchone()[0] == 0
            assert conn.execute("SELECT COUNT(*) FROM approved_packages").fetchone()[0] == 0
        finally:
            conn.close()
        print("LIVE_INFRASTRUCTURE_INCONCLUSIVE", json.dumps(mint_result, sort_keys=True))
        return
    candidate_id = str(mint["freeze_and_mint"]["candidate_id"])
    orchestrator_argv = _orchestrator_argv(
        candidate_id=candidate_id,
        db_path=rtb_db_path,
        config_path=config_path,
        workspace_root=workspace_root,
    )
    orchestrator_argv[orchestrator_argv.index("--registry") + 1] = str(registry_path)
    orchestrator_argv[orchestrator_argv.index("--symbol") + 1] = _SYMBOL
    orchestrator_argv[orchestrator_argv.index("--period") + 1] = _PERIOD
    orchestrator_argv[orchestrator_argv.index("--tick-pin-terminal-dir") + 1] = str(
        terminal_root
    )
    monkeypatch.setattr(orchestrator_main, "_RETRY_POLICY", __import__(
        "rtb.orchestrator.models", fromlist=["RetryPolicy"]
    ).RetryPolicy(max_attempts=1))
    document, exit_code = orchestrator_main._drive(orchestrator_argv)
    print("LIVE_DOCUMENT", json.dumps(document, sort_keys=True))
    if document["kind"] != "APPROVED":
        for live_log in terminal_root.rglob("*.log"):
            raw_log = live_log.read_bytes()
            encoding = "utf-16-le" if "RTB_ATTEST|".encode("utf-16-le") in raw_log else "utf-8"
            decoded_log = raw_log.decode(encoding, errors="replace")
            lines = [line for line in decoded_log.splitlines() if "RTB_ATTEST|" in line]
            if lines:
                print("LIVE_ATTESTATION_LOG", live_log, json.dumps(lines[-4:]))
            if "error" in decoded_log.casefold() or "failed" in decoded_log.casefold():
                print("LIVE_TESTER_LOG_TAIL", live_log, json.dumps(decoded_log.splitlines()[-20:]))
    assert document["kind"] in {"APPROVED", "REJECTED_BY_GATE", "INCONCLUSIVE"}, document
    assert exit_code in {0, 3, 4}, document

    conn = db.connect(rtb_db_path)
    candidate = CandidateRepository(conn).get(candidate_id)
    transitions = [
        row[0]
        for row in conn.execute(
            "SELECT to_state FROM transition_log WHERE candidate_id=? "
            "AND from_state<>'IDEA' ORDER BY id",
            (candidate.id,),
        )
    ]
    assert transitions[:3] == ["COMPILED", "SMOKE_TEST_PASSED", "BACKTESTED"]
    assert conn.execute(
        "SELECT COUNT(*) FROM campaign_tick_datasets WHERE campaign_id=?",
        (campaign.id,),
    ).fetchone()[0] == 1
    assert conn.execute(
        "SELECT COUNT(*) FROM staged_attempt_dispatches WHERE candidate_id=?",
        (candidate.id,),
    ).fetchone()[0] > 0
    package = ApprovedPackageRepository(conn).get(candidate.id)
    assert (package is not None) == (document["kind"] == "APPROVED")
    conn.close()

    client = TestClient(
        create_app(ApiSettings(db_path=rtb_db_path, registry_path=registry_path)),
        base_url="http://127.0.0.1",
    )
    dossier = client.get(f"/candidates/{candidate_id}/dossier")
    assert dossier.status_code == 200
    assert dossier.json()["professional_evidence"]["integrity"] in {"PASS", "INCONCLUSIVE"}

def test_main_prints_the_approved_document_and_exits_zero(
    fake_mt5,
    rtb_db_path: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Exercise the process-level JSON and exit-code contract through main()."""
    monkeypatch.delenv("RTB_PROFESSIONAL_EVIDENCE_KEY", raising=False)
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    config_path = _write_config_file(tmp_path, professional=True)
    campaign = _capture_professional_campaign(
        rtb_db_path, campaign_id="camp_main_path", config_path=config_path, monkeypatch=monkeypatch,
    )
    design = _design(strategy_id="main-path-strategy")
    workspace_root = tmp_path / "generation"

    server, connection = _bootstrap_research_server(
        monkeypatch,
        db_path=rtb_db_path,
        workspace_root=workspace_root,
        fake_mt5=fake_mt5,
        campaign_id=campaign.campaign_id,
    )
    try:
        mint = _walk_authoring_to_mint(
            server,
            design=design,
            design_id="20260804-design-main-path",
            campaign=campaign,
            candidate_id="20260804-cand-main-path",
            source="// RTB_DEPENDENCY EMA PERIOD_H1 g_ma_handle 0 1 20\n" + _GOOD_SOURCE,
        )
    finally:
        connection.disconnect()
    assert mint["freeze_and_mint"]["status"] == "minted"

    _patch_orchestrator_boundaries(
        monkeypatch, tester=_full_chain_tester(professional=True),
        compiler=FakeCompiler([Path("fake.ex5")]), professional_tmp_path=tmp_path,
    )
    capsys.readouterr()  # drop the bootstrap's own stderr chatter

    with pytest.raises(SystemExit) as exc_info:
        orchestrator_main.main(
            _orchestrator_argv(
                candidate_id=str(mint["freeze_and_mint"]["candidate_id"]),
                db_path=rtb_db_path,
                config_path=config_path,
                workspace_root=workspace_root,
                oos_spend_confirmed=True,
            )
        )

    assert exc_info.value.code == 0
    stdout_lines = [line for line in capsys.readouterr().out.splitlines() if line.strip()]
    assert len(stdout_lines) == 1
    document = json.loads(stdout_lines[0])
    assert document["kind"] == "APPROVED"
    assert document["final_state"] == CandidateState.APPROVED_FOR_DEMO.value


# ---------------------------------------------------------------------------
# One-session final acceptance: profile creation, same-server bind, durable pause, decision.
@pytest.mark.parametrize("decision", ("continue", "reject"))
def test_one_session_screening_acceptance_dispatches_the_real_server(
    fake_mt5, rtb_db_path: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, decision: str,
) -> None:
    """No flow helper is called: the open server owns every MCP action."""
    from rtb.fidelity import ExecutionFidelityPolicy
    from rtb.storage.screening import ScreeningRepository

    config_path = _write_config_file(tmp_path, professional=True)
    # Loaded from the file the capture path itself reads, BEFORE this test
    # rewrites the exec-evidence keys below: the walk-forward and true
    # walk-forward sections are what the evaluation window set derives from, and
    # they are not what the rewrite touches.
    library_configs = load_pipeline_config_file(config_path)
    seed = _capture_professional_campaign(
        rtb_db_path, campaign_id=f"20180101-seed-{decision}", config_path=config_path,
        monkeypatch=monkeypatch, scope_year=2018,
    )
    monkeypatch.setenv("RTB_PROFESSIONAL_EVIDENCE_KEY", "ab" * 32)
    server, connection = _bootstrap_research_server(
        monkeypatch, db_path=rtb_db_path, workspace_root=tmp_path / "generation",
        fake_mt5=fake_mt5, campaign_id=seed.campaign_id,
    )
    import sys

    import rtb.campaign_creation as campaign_creation
    import rtb.m1_capacity as m1_capacity
    import rtb.operator_jobs.admission as admission
    import rtb.operator_jobs.supervisor as supervisor
    from rtb.process_inventory import ProcessInfo

    class _CampaignClock(datetime):
        @classmethod
        def now(cls, _tz=None):
            return cls.fromisoformat(_CAMPAIGN_CREATED_AT.replace("Z", "+00:00"))
    monkeypatch.setattr(campaign_creation, "datetime", _CampaignClock)
    config = json.loads(config_path.read_text())
    config["execution_fidelity"] = json.loads(ExecutionFidelityPolicy().canonical_json())
    config["oos_promotion_policy"] = "professional"
    config["optimization"]["promotion_shortlist_k"] = 2
    config_path.write_text(json.dumps(config), encoding="utf-8")
    profile = config_path
    # Fail before a detached owner is created if the test's launch seam regresses.
    def refuse_detached_handoff(_self, *_args):
        raise AssertionError("screening test reached the real detached-owner handoff")
    monkeypatch.setattr(supervisor.DetachedOwnerLauncher, "handoff", refuse_detached_handoff)
    context = next(cell.cell_contents for cell in server._tool_definitions["drive_candidate"].handler.__closure__  # type: ignore[attr-defined]
                   if type(cell.cell_contents).__name__ == "ResearchWorkflowContext")
    object.__setattr__(context, "pipeline_profile_root", config_path.parent)
    object.__setattr__(context, "registry_path", tmp_path / "terminals.yaml")
    launch_requests: list[tuple[Path, str, tuple[str, ...]]] = []
    object.__setattr__(context, "launch_fn", lambda db_path, job_id, args: launch_requests.append((db_path, job_id, args)))
    monkeypatch.setattr(admission, "_deadline", lambda _campaign: "2030-01-01T00:00:00Z")
    monkeypatch.setattr(admission, "_validate", lambda _arguments: None)
    # Both host dependencies of admission are OBSERVED, never replaced: the
    # terminal inventory it reads, and the `<terminal>/Config/common.ini` its
    # real M1 capacity policy parses. Each seam records what was asked for, so
    # no refusal below can pass by never consulting it, and neither seam ever
    # opens the host path -- the inventory is test-owned data and the real
    # parser is handed a test-owned file.
    attached_terminal = ProcessInfo(71, _terminal_config().path, "terminal64.exe", "now")
    visible_terminals: list[ProcessInfo] = [attached_terminal]
    inventory_observations: list[tuple[ProcessInfo, ...]] = []

    def observe_terminals() -> tuple[ProcessInfo, ...]:
        inventory_observations.append(tuple(visible_terminals))
        return tuple(visible_terminals)

    fake_config_ini = Path(_terminal_config().path).parent / "Config" / "common.ini"
    owned_common_ini = tmp_path / "owned-terminal" / "Config" / "common.ini"
    owned_common_ini.parent.mkdir(parents=True, exist_ok=True)
    capacity_reads: list[Path] = []
    real_declared_capacity = m1_capacity._declared_capacity

    def declare_owned_max_bars(value: int) -> None:
        """Declare MaxBars in the test-owned UTF-16 file; the REAL parser reads it back."""
        owned_common_ini.write_text(f"[Charts]\nMaxBars={value}\n", encoding="utf-16")
        assert real_declared_capacity(owned_common_ini) == value

    def observed_declared_capacity(common_ini: Path) -> int:
        capacity_reads.append(Path(common_ini))
        return real_declared_capacity(owned_common_ini)

    monkeypatch.setattr(admission, "list_terminal_processes", observe_terminals)
    monkeypatch.setattr(m1_capacity, "_declared_capacity", observed_declared_capacity)
    declare_owned_max_bars(100_000)
    _patch_orchestrator_boundaries(
        monkeypatch, tester=_full_chain_tester(professional=True), compiler=FakeCompiler([Path("fake.ex5")]),
        professional_tmp_path=tmp_path,
    )
    results: dict[str, dict[str, object]] = {}
    try:
        raw = json.loads(config_path.read_text())
        body = {
            "symbol": _SYMBOL, "timeframe": _PERIOD, "limits": _LIMITS,
            "train_start_utc": "2018-01-01T00:00:00Z", "train_end_utc": "2019-01-01T00:00:00Z",
            "validation_start_utc": "2019-01-01T00:00:00Z", "validation_end_utc": "2019-06-01T00:00:00Z",
            "oos_start_utc": "2019-06-01T00:00:00Z", "oos_end_utc": "2020-01-01T00:00:00Z",
            "robustness_config": {key: raw[key] for key in (
                "walk_forward", "sensitivity", "monte_carlo", "optimization", "true_walk_forward")},
        }
        results["list_selectable_execution_profiles"] = _payload(server.dispatch(
            "list_selectable_execution_profiles", body))
        profile_id = results["list_selectable_execution_profiles"][0]["id"]  # type: ignore[index]
        campaign_id = f"20200101-one-session-{decision}"
        results["create_campaign"] = _payload(server.dispatch("create_campaign", {
            **body, "campaign_id": campaign_id, "spec": {"symbol": _SYMBOL, "timeframe": _PERIOD},
            "execution_profile_id": profile_id, "screening_opt_in": True,
            "real_tick_admission_policy": "real-ticks-only",
            "oos_promotion_policy": "professional",
            "execution_fidelity": json.loads(ExecutionFidelityPolicy().canonical_json()),
        }))
        results["bind_campaign"] = _payload(server.dispatch("bind_campaign", {"campaign_id": campaign_id}))
        with db.connect(rtb_db_path) as conn:
            campaign = CampaignRepository(conn).get(campaign_id)
        results.update(_walk_authoring_to_mint(
            server, design=_design(strategy_id=f"one-session-{decision}"),
            design_id=f"20200101-design-{decision}", campaign=campaign,
            candidate_id=f"20200101-candidate-{decision}",
            source="// RTB_DEPENDENCY EMA PERIOD_H1 g_ma_handle 0 1 20\n" + _GOOD_SOURCE,
        ))
        candidate_id = str(results["freeze_and_mint"]["candidate_id"])
        # The library surface, dispatched with THIS chain's identity and user
        # metadata while its minted workspace is still the one the native
        # observations describe. The evaluation windows are the campaign's OWN
        # required set, derived from its configs by the production function the
        # campaign-creation admission uses -- not copied from the stored profile.
        results.update(_walk_library_projection(
            server,
            design=_design(strategy_id=f"one-session-{decision}"),
            design_id=f"20200101-design-{decision}", campaign=campaign,
            candidate_id=candidate_id,
            name=f"One-session acceptance {decision}",
            version_description=(
                "Retained once from the one-session acceptance chain's own minted authoring."
            ),
            profile_id=int(profile_id),
            evaluation_windows=required_evaluation_windows(campaign, library_configs),
        ))
        observed_states = _assert_qualification_is_derived_from_native_evidence(
            results["register_strategy_version"]
        )
        assert observed_states["smoke"] == "stale", observed_states
        assert observed_states["compile"] == "passed", observed_states
        assert observed_states["static"] == "passed", observed_states
        assert observed_states["semantic"] == "passed", observed_states
        assert results["register_strategy_version"]["technical_qualification"][
            "qualified"
        ] is False, observed_states
        library_preview = results["preview_strategy_reuse"]
        library_statuses = _criterion_statuses(library_preview)
        assert library_statuses["selection"] == "compatible", library_statuses
        assert library_statuses["source_integrity"] == "compatible", library_statuses
        assert library_statuses["kernel_dependencies"] == "compatible", library_statuses
        assert library_statuses["supported_inputs"] == "compatible", library_statuses
        # The scope really was admitted: the campaign's own required window set
        # and its bound professional profile are what the criterion compared.
        assert library_statuses["profile"] == "compatible", library_statuses
        assert library_statuses["risk_currency"] == "compatible", library_statuses
        assert library_statuses["capital"] == "compatible", library_statuses
        # T3a inherits an unexposed lot only at the ORIGINAL immutable design's
        # value. This FIXED_LOT design pins 0.10, which is valid on the selected
        # broker grid; absence from the published inputs is not missing evidence.
        volume = next(
            item for item in library_preview["preview"]["criteria"]
            if item["name"] == "volume_prerequisites"
        )
        assert volume["evidence"]["declared_lot_inputs"] == {}
        assert volume["evidence"]["pinned_lot_inputs"] == {"InpFixedLot": 0.10}
        assert {
            name: status
            for name, status in library_statuses.items()
            if status != "compatible"
        } == {}, library_statuses
        assert library_preview["outcome"] == "compatible", library_statuses
        # Retained and compatible, still NOT executable, and the reason is
        # precisely observed rather than assumed: this is a PROFILE-BOUND chain,
        # so the mint instrumented the workspace source and the pre-mint smoke
        # receipt now describes bytes this version no longer pins -- `stale`,
        # asserted above, not `missing`. The qualification gate is the LAST
        # blocker the preview reports.
        assert library_preview["executable"] is False
        assert library_preview["blockers"][-1].startswith("technical_qualification")
        # Three drives through the SAME candidate, terminal, profile and OOS
        # confirmation: two real refusals, then the admitted one. Every answer
        # below comes from the real admission authority; only the two host
        # observations are test-owned.
        same_drive = {
            "candidate_id": candidate_id, "terminal_id": "research_01", "profile": profile.name,
            "oos_spend_confirmed": True,
        }
        # 1. The test-owned common.ini declares 100000 bars. The REAL policy
        # derives required = 516 days x 1440 = 743040 from the campaign's own
        # 2018-01-01 -> 2019-06-01 pre-OOS span, so the real threshold refuses.
        refused_by_capacity = _payload(server.dispatch("drive_candidate", dict(same_drive)))
        assert refused_by_capacity == {
            "status": "error",
            "error": admission.AdmissionInvalidRequestError.__name__,
            "message": (
                "owned terminal M1 capacity is insufficient: "
                "declared=100000, required=743040"
            ),
            "ok": False,
        }, refused_by_capacity
        assert launch_requests == [], launch_requests
        with db.connect(rtb_db_path) as conn:
            assert conn.execute("SELECT COUNT(*) FROM operator_jobs").fetchone()[0] == 0
        assert capacity_reads == [fake_config_ini], capacity_reads
        # Only the DECLARATION changes: the same real policy now passes, so the
        # next attempt reaches the inventory guard instead.
        declare_owned_max_bars(5_000_000)
        # 2. The inventory denies: the exact refusal a host with a running
        # terminal produces, provable without depending on this machine.
        refused_while_attached = _payload(server.dispatch("drive_candidate", dict(same_drive)))
        assert refused_while_attached == {
            "status": "error",
            "error": admission.AdmissionConflictError.__name__,
            "message": "selected terminal is already attached; close it yourself before driving",
            "ok": False,
        }, refused_while_attached
        assert launch_requests == [], launch_requests
        with db.connect(rtb_db_path) as conn:
            assert conn.execute("SELECT COUNT(*) FROM operator_jobs").fetchone()[0] == 0
            assert conn.execute(
                "SELECT COUNT(*) FROM operator_jobs WHERE candidate_public_id=?", (candidate_id,)
            ).fetchone()[0] == 0
        assert capacity_reads == [fake_config_ini, fake_config_ini], capacity_reads
        # 3. Only now is the terminal released for observation.
        visible_terminals.clear()
        results["drive_candidate"] = _payload(server.dispatch("drive_candidate", dict(same_drive)))
        admitted_drive = results["drive_candidate"]
        assert admitted_drive.get("ok") is True, admitted_drive
        assert set(admitted_drive) == {"ok", "job_id", "state", "candidate_id"}, admitted_drive
        assert admitted_drive["state"] == "queued", admitted_drive
        assert admitted_drive["candidate_id"] == candidate_id, admitted_drive
        assert isinstance(admitted_drive["job_id"], str), admitted_drive
        assert admitted_drive["job_id"], admitted_drive
        # Both seams really delivered their observations, in order: without this
        # they could be bypassed and every assertion above would still hold.
        assert inventory_observations, "terminal observation seam was never read"
        assert inventory_observations[0] == (attached_terminal,), inventory_observations
        assert inventory_observations[-1] == (), inventory_observations
        assert capacity_reads == [
            fake_config_ini, fake_config_ini, fake_config_ini
        ], capacity_reads
        assert len(launch_requests) == 1
        launched_db, launched_job_id, launched_args = launch_requests[0]
        assert launched_db == rtb_db_path.resolve() and launched_db.is_relative_to(tmp_path)
        assert launched_job_id == results["drive_candidate"]["job_id"]
        assert launched_args[:5] == (
            str(Path(sys.executable).resolve()), "-m", "rtb.orchestrator", "--candidate-id", candidate_id,
        )
        assert launched_args[launched_args.index("--db") + 1] == str(launched_db)
        assert launched_args[launched_args.index("--terminal-id") + 1] == "research_01"
        assert launched_args[launched_args.index("--config") + 1] == str(config_path)
        assert launched_args[launched_args.index("--oos-spend-confirmed") + 1] == "true"
        document, _ = orchestrator_main._drive(_orchestrator_argv(
            candidate_id=candidate_id, db_path=rtb_db_path, config_path=config_path,
            workspace_root=tmp_path / "generation", oos_spend_confirmed=True,
        ))
        assert document["kind"] == "OPERATOR_DECISION_REQUIRED"
        results["get_operator_job_progress"] = _payload(server.dispatch(
            "get_operator_job_progress", {"job_id": results["drive_candidate"]["job_id"]}))
        with db.connect(rtb_db_path) as conn:
            candidate = CandidateRepository(conn).get(candidate_id)
            evidence = (
                "SELECT COUNT(*) FROM candidate_backtests WHERE candidate_id=? AND stage='in-sample'",
                "SELECT COUNT(*) FROM optimization_results WHERE candidate_id=?",
                "SELECT COUNT(*) FROM sensitivity_results WHERE candidate_id=?",
                "SELECT COUNT(*) FROM walk_forward_results WHERE candidate_id=?",
                "SELECT COUNT(*) FROM monte_carlo_results WHERE candidate_id=?",
            )
            assert all(conn.execute(query, (candidate.id,)).fetchone()[0] > 0 for query in evidence)
            forbidden = (
                "decisive_revalidation_attempts", "final_oos_owners", "final_oos_bindings", "oos_dispatch_owners",
                "oos_results", "funnel_calibration_results",
            )
            before = tuple(conn.execute(f"SELECT COUNT(*) FROM {table} WHERE candidate_id=?", (candidate.id,)).fetchone()[0] for table in forbidden)
            jobs = conn.execute("SELECT COUNT(*) FROM operator_jobs").fetchone()[0]
            assert before == (0,) * len(before)
        results["get_screening_review"] = _payload(server.dispatch("get_screening_review", {"candidate_id": candidate_id}))
        results["record_screening_decision"] = _payload(server.dispatch("record_screening_decision", {
            "candidate_id": candidate_id, "decision": decision, "actor": "human-operator"}))
        with db.connect(rtb_db_path) as conn:
            assert ScreeningRepository(conn).get(candidate.id).decision == decision  # type: ignore[union-attr]
            assert conn.execute("SELECT COUNT(*) FROM operator_jobs").fetchone()[0] == jobs
            assert tuple(conn.execute(f"SELECT COUNT(*) FROM {table} WHERE candidate_id=?", (candidate.id,)).fetchone()[0] for table in forbidden) == before
        results["grant_post_screening_final_oos"] = _payload(server.dispatch(
            "grant_post_screening_final_oos", {
                "mission_id": "missing-mission",
                "candidate_id": candidate_id,
                "actor": "human-operator",
                "idempotency_key": f"post-screening-{decision}",
            },
        ))
        assert results["grant_post_screening_final_oos"]["status"] == "error"
        if decision == "reject":
            later, _ = orchestrator_main._drive(_orchestrator_argv(
                candidate_id=candidate_id, db_path=rtb_db_path, config_path=config_path,
                workspace_root=tmp_path / "generation", oos_spend_confirmed=True,
            ))
            assert later["kind"] == "REJECTED_BY_GATE"
        else:
            assert document["final_state"] == CandidateState.OPTIMIZED.value
        for name in ("compile", "backtest", "optimize"):
            results[name] = _payload(server.dispatch(name, {}))
            assert results[name]["status"] == "not_implemented"
        for name in ("read_account", "read_history", "read_market"):
            results[name] = _payload(server.dispatch(name, {}))
        results["release_professional_attempt_claim"] = _payload(
            server.dispatch("release_professional_attempt_claim", {})
        )
        assert results["release_professional_attempt_claim"]["status"] == "error"
        for name in (
            "preview_unattended_mission",
            "authorize_unattended_mission",
            "reconcile_unattended_mission",
            "get_unattended_mission_progress",
            "pull_unattended_mission_action",
            "submit_unattended_mission_result",
        ):
            results[name] = _payload(server.dispatch(name, {}))
            assert results[name]["status"] == "error"
        results["grant_post_mint_validation"] = _payload(
            server.dispatch("grant_post_mint_validation", {})
        )
        assert results["grant_post_mint_validation"]["ok"] is False
        assert results["grant_post_mint_validation"]["error"] == "MissingArgumentError"
        assert set(results) == server.tool_names
    finally:
        connection.disconnect()


# Stage 3 -- the composition invariants that catch the CLASS
# ---------------------------------------------------------------------------




def _isolate_research_terminal(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Keep drive admission off the machine's real research terminal.

    Inventory reports no attached terminal, so a run another session drives on
    the same machine cannot refuse this test, and the real MaxBars parser reads
    a test-owned common.ini instead of the installed terminal's.
    """
    import rtb.operator_jobs.admission as admission

    owned = tmp_path / "isolated-common.ini"
    owned.write_text("[Charts]\nMaxBars=5000000\n", encoding="utf-16")
    real_declared_capacity = m1_capacity._declared_capacity
    monkeypatch.setattr(admission, "list_terminal_processes", lambda: ())
    monkeypatch.setattr(
        m1_capacity, "_declared_capacity", lambda _path: real_declared_capacity(owned)
    )


def test_mission_persisted_job_drives_real_launcher_and_replays(
    fake_mt5, rtb_db_path: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The public mission protocol persists one exact job consumed by real `_drive()`."""
    import rtb.campaign_creation as campaign_creation
    import rtb.operator_jobs.admission as admission
    from rtb.fidelity import ExecutionFidelityPolicy

    config_path = _write_config_file(tmp_path, professional=True)
    seed = _capture_professional_campaign(
        rtb_db_path, campaign_id="20180101-mission-seed", config_path=config_path,
        monkeypatch=monkeypatch, scope_year=2018,
    )
    monkeypatch.setenv("RTB_PROFESSIONAL_EVIDENCE_KEY", "ab" * 32)
    server, connection = _bootstrap_research_server(
        monkeypatch, db_path=rtb_db_path, workspace_root=tmp_path / "generation",
        fake_mt5=fake_mt5, campaign_id=seed.campaign_id,
    )
    class _Clock(datetime):
        @classmethod
        def now(cls, _tz=None):
            return cls.fromisoformat(_CAMPAIGN_CREATED_AT.replace("Z", "+00:00"))
    monkeypatch.setattr(campaign_creation, "datetime", _Clock)
    raw = json.loads(config_path.read_text())
    raw["execution_fidelity"] = json.loads(ExecutionFidelityPolicy().canonical_json())
    raw["oos_promotion_policy"] = "professional"
    raw["optimization"]["promotion_shortlist_k"] = 2
    config_path.write_text(json.dumps(raw), encoding="utf-8")
    context = next(cell.cell_contents for cell in server._tool_definitions["drive_candidate"].handler.__closure__  # type: ignore[attr-defined]
                   if type(cell.cell_contents).__name__ == "ResearchWorkflowContext")
    object.__setattr__(context, "pipeline_profile_root", config_path.parent)
    object.__setattr__(context, "registry_path", tmp_path / "terminals.yaml")
    launches: list[tuple[object, ...]] = []
    object.__setattr__(context, "launch_fn", lambda *args: launches.append(args))
    monkeypatch.setattr(admission, "_deadline", lambda _campaign: "2030-01-01T00:00:00Z")
    monkeypatch.setattr(admission, "_validate", lambda _arguments: None)
    _isolate_research_terminal(monkeypatch, tmp_path)
    validations: list[str] = []
    original = orchestrator_main._MissionExecutionAuthority.validate_before_prepare
    def validating(self, kind: str, attempt_id: str) -> None:
        validations.append(kind)
        original(self, kind, attempt_id)
    monkeypatch.setattr(orchestrator_main._MissionExecutionAuthority, "validate_before_prepare", validating)
    tester = _full_chain_tester(professional=True)
    professional_calls = _patch_orchestrator_boundaries(
        monkeypatch, tester=tester, compiler=FakeCompiler([Path("fake.ex5")]),
        professional_tmp_path=tmp_path, preserve_runtime_reserver=True,
    )
    try:
        body = {
            "symbol": _SYMBOL, "timeframe": _PERIOD, "limits": _LIMITS,
            "train_start_utc": "2018-01-01T00:00:00Z", "train_end_utc": "2019-01-01T00:00:00Z",
            "validation_start_utc": "2019-01-01T00:00:00Z", "validation_end_utc": "2019-06-01T00:00:00Z",
            "oos_start_utc": "2019-06-01T00:00:00Z", "oos_end_utc": "2020-01-01T00:00:00Z",
            "robustness_config": {k: raw[k] for k in ("walk_forward", "sensitivity", "monte_carlo", "optimization", "true_walk_forward")},
        }
        profile_id = _payload(server.dispatch("list_selectable_execution_profiles", body))[0]["id"]  # type: ignore[index]
        design = _design(strategy_id="mission-persisted-strategy")
        request = StrategyRequest(symbol=_SYMBOL, timeframe=_PERIOD, directions=frozenset({Direction.LONG}), reference_capital=10_000, position_sizing=design.risk, execution=design.execution, logic="Use the supplied design.")
        campaign_id = "20200101-mission-persisted-001"
        bundle = {"campaign": {**body, "campaign_id": campaign_id, "spec": {"symbol": _SYMBOL, "timeframe": _PERIOD}, "execution_profile_id": profile_id, "screening_opt_in": False, "real_tick_admission_policy": "real-ticks-only", "oos_promotion_policy": "professional", "execution_fidelity": json.loads(ExecutionFidelityPolicy().canonical_json())}, "strategy_request": request.model_dump(mode="json"), "strategy_design": design.model_dump(mode="json"), "instruction": "Use the supplied design.", "assumptions": [], "ambiguities": [], "idempotency_key": "mission-persisted-001", "mode": "AUTOMATIC"}
        preview = _payload(server.dispatch("preview_unattended_mission", {"bundle": bundle}))
        authorized = _payload(server.dispatch("authorize_unattended_mission", {"bundle": bundle, "authorization": {"mission_digest": preview["digest"], "expires_at_utc": "2030-01-01T00:00:00Z", "allow_final_oos": True, "execution_budget": {"model1_dispatches": 20, "model4_revalidation_dispatches": 2, "final_oos_dispatches": 1, "drive_admissions": 1, "global_transient_retries": 1, "wall_clock_seconds": 86_400}}}))
        mission_id = str(authorized["mission"]["mission_id"])
        pending = _payload(server.dispatch("pull_unattended_mission_action", {"mission_id": mission_id}))["pending"]
        assert pending["action"] == "AUTHOR_VERIFIED" and pending["readiness"] == "ready_to_author"
        with db.connect(rtb_db_path) as conn:
            assert conn.execute("SELECT state FROM unattended_missions WHERE mission_id=?", (mission_id,)).fetchone()[0] == "AUTHORIZED"
        progress = _payload(server.dispatch("get_unattended_mission_progress", {"mission_id": mission_id}))
        assert progress["state"] == "ACTIVE"
        assert _payload(server.dispatch("bind_campaign", {"campaign_id": campaign_id}))["campaign_id"] == campaign_id
        with db.connect(rtb_db_path) as conn:
            campaign = CampaignRepository(conn).get(campaign_id)
        minted = _walk_authoring_to_mint(server, design=design, design_id="20200101-design-mission-persisted-001", campaign=campaign, candidate_id="20200101-candidate-mission-persisted-001", source="// RTB_DEPENDENCY EMA PERIOD_H1 g_ma_handle 0 1 20\n" + _GOOD_SOURCE, mission_id=mission_id)
        candidate_id = str(minted["freeze_and_mint"]["candidate_id"])
        author = _payload(server.dispatch("submit_unattended_mission_result", {**pending, "result_sha256": "c" * 64, "result_kind": "accepted", "evidence_sha256": "d" * 64, "evidence_kind": "authoring"}))
        assert author["state"] == "ACTIVE"
        assert _payload(server.dispatch("pull_unattended_mission_action", {"mission_id": mission_id}))["pending"]["action"] == "PIPELINE_ADMITTED"
        drive = {"candidate_id": candidate_id, "terminal_id": "research_01", "profile": config_path.name, "oos_spend_confirmed": True, "mission_id": mission_id, "idempotency_key": "mission-drive-persisted-001"}
        admitted = _payload(server.dispatch("drive_candidate", drive))
        assert len(launches) == 1
        with db.connect(rtb_db_path) as conn:
            job_id, arguments_json, state, owner_name = conn.execute("SELECT id,arguments_json,state,owner_name FROM operator_jobs WHERE id=?", (admitted["job_id"],)).fetchone()
            if state == "queued":
                from rtb.storage.operator_jobs import OperatorJobRepository
                OperatorJobRepository(conn).mark_running(
                    job_id, pid=1234, process_started_at_utc=_MCP_NOW,
                    executable="C:/fake/python.exe", fingerprint="mission-owner",
                )
                owner_name = conn.execute("SELECT owner_name FROM operator_jobs WHERE id=?", (job_id,)).fetchone()[0]
            assert owner_name is not None
        argv = json.loads(arguments_json)
        assert argv[-2:] == ["--mission-id", mission_id]
        refused, refused_code = orchestrator_main._drive(argv[3:])
        assert refused["kind"] == "REFUSED" and refused_code == 5
        assert professional_calls == []
        monkeypatch.setenv(JOB_ID_ENV, str(job_id))
        monkeypatch.setenv(JOB_OWNER_ENV, owner_name)
        document, exit_code = orchestrator_main._drive(argv[3:])
        assert document["kind"] in {"APPROVED", "REJECTED_BY_GATE"} and exit_code in {0, 3}
        assert validations and professional_calls, document
        with db.connect(rtb_db_path) as conn:
            assert conn.execute(
                "SELECT COUNT(*) FROM professional_stage_attempts WHERE candidate_id=? AND state='COMMITTED'",
                (CandidateRepository(conn).get(candidate_id).id,),
            ).fetchone()[0] == 2
            assert conn.execute(
                "SELECT COUNT(*) FROM unattended_mission_budget_reservations WHERE mission_id=? AND kind='MODEL4_REVALIDATION'",
                (mission_id,),
            ).fetchone()[0] == 2
        assert _payload(server.dispatch("drive_candidate", drive))["job_id"] == admitted["job_id"]
        with db.connect(rtb_db_path) as conn:
            assert conn.execute("SELECT COUNT(*) FROM operator_jobs").fetchone()[0] == 1
            assert conn.execute("SELECT COUNT(*) FROM unattended_mission_drive_bindings WHERE mission_id=?", (mission_id,)).fetchone()[0] == 1
            assert conn.execute("SELECT COUNT(*) FROM unattended_mission_budget_reservations WHERE mission_id=? AND kind='DRIVE_ADMISSION'", (mission_id,)).fetchone()[0] == 1
        # The captured launch callback runs only for the first admission.
        assert len(launches) == 1
    finally:
        connection.disconnect()


def test_unattended_client_materializes_and_mints_library_version_through_real_dispatch(
    fake_mt5, rtb_db_path: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Qualify first-authored XAUUSD/H1 source, then reuse it on AUDCAD/H1.

    Both the source library version and target candidate travel through real MCP,
    mint/publication and mission handlers. Only external compiler, tester,
    terminal and owned-process boundaries are faked; final OOS is not dispatched.
    """
    import asyncio

    from mcp import types

    import rtb.campaign_creation as campaign_creation
    import rtb.mcp.verification as mcp_verification
    import rtb.operator_jobs.admission as admission
    from rtb.flow.generation import DEFAULT_KERNEL_ROOT
    from rtb.mcp.unattended_client import (
        MissionRunConfig,
        UnattendedMissionClient,
    )
    from rtb.storage.campaigns import CampaignRepository, CandidateRepository
    from tests.test_api_campaign_create import _ROBUSTNESS_CONFIG
    from tests.test_mcp_strategy_library import _RETAINED_EMA_SOURCE
    from tests.test_strategy_library_materialization import (
        _COMPLETE_CONTRACT,
        _target_design,
    )

    source_symbol = "XAUUSD"
    target_symbol = "AUDCAD"
    database_errors: list[str] = []
    database_error_result = mcp_verification._database_error_result
    monkeypatch.setattr(
        mcp_verification,
        "_database_error_result",
        lambda error: database_errors.append(str(error)) or database_error_result(error),
    )
    config_path = _write_config_file(tmp_path, professional=True)
    source_campaign = _capture_professional_campaign(
        rtb_db_path,
        campaign_id="20260925-xauusd-h1-library-source-001",
        config_path=config_path,
        monkeypatch=monkeypatch,
        symbol=source_symbol,
        period="H1",
        scope_year=2020,
    )
    source_design = _target_design(
        strategy_id="xau-library-ema-source",
        symbol=source_symbol,
        timeframe="H1",
    )
    source_design_id = "20260925-xauusd-h1-library-design-001"
    source_candidate_id = "20260925-xauusd-h1-library-candidate-001"
    source_smoke_inputs: list[dict[str, object]] = []
    source_semantic_inputs: list[dict[str, object]] = []
    source_server, source_connection = _bootstrap_research_server(
        monkeypatch,
        db_path=rtb_db_path,
        workspace_root=tmp_path / "generation",
        fake_mt5=fake_mt5,
        campaign_id=source_campaign.campaign_id,
        smoke_inputs=source_smoke_inputs,
        semantic_inputs=source_semantic_inputs,
        symbol=source_symbol,
        period="H1",
    )
    source_bytes = _RETAINED_EMA_SOURCE.encode("utf-8")
    with db.connect(rtb_db_path) as conn:
        source_profile_id = ExecutionProfileRepository(conn).project_for_campaign(
            source_campaign.id
        ).profile_id
    try:
        source_results = _walk_authoring_to_mint(
            source_server,
            design=source_design,
            design_id=source_design_id,
            campaign=source_campaign,
            candidate_id=source_candidate_id,
            source=_RETAINED_EMA_SOURCE,
        )
        assert source_results["run_static_checks"]["passed"] is True
        assert source_results["run_smoke"]["passed"] is True
        assert source_results["run_semantic"]["outcome"] == "VERIFIED"
        assert source_results["freeze_and_mint"]["status"] == "minted"
        assert source_smoke_inputs and source_semantic_inputs
        # Profile-bound mint instruments the source after the first smoke. Re-run
        # the supported native handlers against the committed source/binary so
        # publication qualifies only the current subject, without reminting.
        source_compile = _payload(
            source_server.dispatch("compile_project", {"design_id": source_design_id})
        )
        assert source_compile["status"] == "ok", source_compile
        source_post_mint_smoke = _payload(
            source_server.dispatch("run_smoke", {"design_id": source_design_id})
        )
        assert source_post_mint_smoke["passed"] is True, source_post_mint_smoke
        source_publication = _walk_library_projection(
            source_server,
            design=source_design,
            design_id=source_design_id,
            campaign=source_campaign,
            candidate_id=source_candidate_id,
            name="XAUUSD H1 EMA source",
            version_description="Native XAUUSD/H1 authoring, verification and mint evidence.",
            profile_id=source_profile_id,
            evaluation_windows=required_evaluation_windows(
                source_campaign, load_pipeline_config_file(config_path)
            ),
            supported_inputs=tuple(
                {
                    "name": item.name,
                    "kind": item.kind,
                    "required": item.required,
                    **({"minimum": item.minimum} if item.minimum is not None else {}),
                    **(
                        {
                            "maximum": min(
                                item.maximum,
                                {
                                    "InpFixedLot": source_design.risk.fixed_lot,
                                    "InpRiskPerTrade": source_design.risk.risk_per_trade or 0.0,
                                }.get(item.name, item.maximum),
                            )
                            if item.name in {"InpFixedLot", "InpRiskPerTrade"}
                            and item.maximum is not None
                            else item.maximum
                        }
                        if item.maximum is not None
                        else {}
                    ),
                }
                for item in _COMPLETE_CONTRACT
            ),
        )["register_strategy_version"]
        source_qualification = _assert_qualification_is_derived_from_native_evidence(
            source_publication
        )
        assert source_publication["technical_qualification"]["qualified"] is True
        assert set(source_qualification.values()) == {"passed"}, source_qualification
        version_id = str(source_publication["version_id"])
        assert source_publication["authored_source_sha256"] == hashlib.sha256(
            source_bytes
        ).hexdigest()
        with db.connect(rtb_db_path) as conn:
            assert conn.execute(
                "SELECT COUNT(*) FROM strategy_library_versions "
                "WHERE library_strategy_id = ?",
                (source_publication["library_strategy_id"],),
            ).fetchone() == (1,), "the first source publication must persist exactly one version"
            assert conn.execute(
                "SELECT COUNT(*) FROM strategy_library_versions WHERE version_id = ?",
                (version_id,),
            ).fetchone() == (1,), "the published version identity must be unique in storage"
            assert conn.execute(
                "SELECT COUNT(*) FROM strategies WHERE strategy_id IN (?, ?)",
                (source_design.strategy_id, source_publication["library_strategy_id"]),
            ).fetchone() == (0,), "source publication must not provision a target magic row"

        # Exercise the GET-only operator projections against this exact native
        # registration and temporary database, not the service-level fixture.
        from fastapi.testclient import TestClient

        from rtb.api.app import create_app
        from rtb.api.deps import ApiSettings

        api = TestClient(create_app(ApiSettings(
            db_path=rtb_db_path,
            registry_path=tmp_path / "terminals.yaml",
            generation_root=tmp_path / "generation",
        )), base_url="http://127.0.0.1")
        listed = api.get("/strategy-library")
        assert listed.status_code == 200, listed.text
        native_entry = next(
            entry for entry in listed.json()
            if entry["library_strategy_id"] == source_publication["library_strategy_id"]
        )
        assert any(
            item["version_id"] == version_id
            and item["qualified"] is True
            for item in native_entry["versions"]
        ), native_entry
        detail = api.get(
            f"/strategy-library/{source_publication['library_strategy_id']}"
            f"/versions/{version_id}"
        )
        assert detail.status_code == 200, detail.text
        assert detail.json()["version"]["version_id"] == version_id
        assert detail.json()["version"]["source_sha256"] == source_publication[
            "authored_source_sha256"
        ]
    finally:
        source_connection.disconnect()

    monkeypatch.setenv("RTB_PROFESSIONAL_EVIDENCE_KEY", "ab" * 32)

    mission_robustness = {
        **_ROBUSTNESS_CONFIG,
        "sensitivity": {"perturbations": [{"name": "FastPeriod", "step": 1, "n_steps": 2}], "mode": "distribution-oat-v1", "criterion": {"version": "distribution-v1"}},
        "optimization": {
            "axes": [{"name": "FastPeriod", "step": 1, "n_steps": 3}],
            "promotion_shortlist_k": 2,
        },
    }
    raw = json.loads(config_path.read_text())
    raw["execution_fidelity"] = json.loads(ExecutionFidelityPolicy().canonical_json())
    raw["oos_promotion_policy"] = "professional"
    raw.update(mission_robustness)
    config_path.write_text(json.dumps(raw), encoding="utf-8")

    # Capture a separate READY v3 real-tick profile for the AUDCAD mission's
    # declared windows; the source profile remains bound only to XAUUSD.
    profile_seed = _capture_professional_campaign(
        rtb_db_path,
        campaign_id="20200101-library-mission-profile-seed-001",
        config_path=config_path,
        monkeypatch=monkeypatch,
        symbol=target_symbol,
        period="H1",
        scope_year=2020,
    )
    with db.connect(rtb_db_path) as conn:
        target_profile_id = ExecutionProfileRepository(conn).project_for_campaign(
            profile_seed.id
        ).profile_id

    target_smoke_inputs: list[dict[str, object]] = []
    target_semantic_inputs: list[dict[str, object]] = []
    server, connection = _bootstrap_research_server(
        monkeypatch,
        db_path=rtb_db_path,
        workspace_root=tmp_path / "generation",
        fake_mt5=fake_mt5,
        campaign_id=profile_seed.campaign_id,
        smoke_inputs=target_smoke_inputs,
        semantic_inputs=target_semantic_inputs,
        symbol=target_symbol,
        period="H1",
    )
    class _Clock(datetime):
        @classmethod
        def now(cls, _tz=None):
            return cls.fromisoformat(_CAMPAIGN_CREATED_AT.replace("Z", "+00:00"))
    monkeypatch.setattr(campaign_creation, "datetime", _Clock)

    context = next(
        cell.cell_contents
        for cell in server._tool_definitions["drive_candidate"].handler.__closure__  # type: ignore[attr-defined]
        if type(cell.cell_contents).__name__ == "ResearchWorkflowContext"
    )
    object.__setattr__(context, "pipeline_profile_root", config_path.parent)
    object.__setattr__(context, "registry_path", tmp_path / "terminals.yaml")

    monkeypatch.setattr(admission, "_deadline", lambda _campaign: "2030-01-01T00:00:00Z")
    _isolate_research_terminal(monkeypatch, tmp_path)
    tester = _full_chain_tester(professional=True, symbol=target_symbol)
    professional_calls = _patch_orchestrator_boundaries(
        monkeypatch,
        tester=tester,
        compiler=FakeCompiler([Path("fake.ex5")]),
        professional_tmp_path=tmp_path,
        preserve_runtime_reserver=True,
    )
    import rtb.tester.backtest as tester_backtest

    owned_run_backtest = tester_backtest.run_backtest
    owned_runner_calls: list[dict[str, object]] = []

    def record_owned_runner(*args, **kwargs):
        owned_runner_calls.append({
            "symbol": kwargs["symbol"], "period": kwargs["period"],
            "from_date": kwargs["from_date"], "to_date": kwargs["to_date"],
            "inputs": dict(kwargs["inputs"]),
        })
        return owned_run_backtest(*args, **kwargs)

    monkeypatch.setattr(tester_backtest, "run_backtest", record_owned_runner)
    launches: list[tuple[object, ...]] = []
    object.__setattr__(context, "launch_fn", lambda *args: launches.append(args))

    campaign_body: dict[str, object] = {
        "symbol": target_symbol,
        "timeframe": "H1",
        "limits": _LIMITS,
        "train_start_utc": "2020-01-01T00:00:00Z",
        "train_end_utc": "2021-01-01T00:00:00Z",
        "validation_start_utc": "2021-01-01T00:00:00Z",
        "validation_end_utc": "2021-06-01T00:00:00Z",
        "oos_start_utc": "2021-06-01T00:00:00Z",
        "oos_end_utc": "2022-01-01T00:00:00Z",
        "robustness_config": mission_robustness,
    }
    target_windows = required_evaluation_windows(
        profile_seed, load_pipeline_config_file(config_path)
    )
    with db.connect(rtb_db_path) as conn:
        try:
            ExecutionProfileRepository(conn).get_selectable(
                target_profile_id, symbol=target_symbol, period="H1", windows=target_windows
            )
        except ValueError as exc:
            pytest.fail(f"captured target profile does not match target evaluation scope: {exc}")
    profiles = _payload(server.dispatch("list_selectable_execution_profiles", campaign_body))
    assert any(item["id"] == target_profile_id for item in profiles), {
        "target_profile_id": target_profile_id, "selectable_profiles": profiles,
    }
    target_campaign_id = "20260925-audcad-h1-library-mission-001"
    design_id = "20260925-audcad-h1-library-design-001"
    candidate_id = "20260925-audcad-h1-library-candidate-001"
    design = _target_design(
        strategy_id="audcad-library-target-strategy", symbol=target_symbol,
        timeframe="H1",
    )
    request = StrategyRequest(
        symbol=target_symbol,
        timeframe="H1",
        directions=frozenset({Direction.LONG}),
        reference_capital=10_000,
        position_sizing=design.risk,
        execution=design.execution,
        logic="Use the retained EMA strategy logic without changing its rules.",
    )
    bundle = {
        "campaign": {
            **campaign_body,
            "campaign_id": target_campaign_id,
            "spec": {"symbol": target_symbol, "timeframe": "H1"},
            "execution_profile_id": target_profile_id,
            "screening_opt_in": False,
            "real_tick_admission_policy": "real-ticks-only",
            "oos_promotion_policy": "professional",
            "execution_fidelity": raw["execution_fidelity"],
        },
        "strategy_request": request.model_dump(mode="json"),
        "strategy_design": design.model_dump(mode="json"),
        "instruction": "Reuse the retained strategy unchanged.",
        "assumptions": [],
        "ambiguities": [],
        "idempotency_key": "library-mission-001",
        "mode": "AUTOMATIC",
    }
    from rtb.strategy_library.preview import StrategyLibraryPreviewService

    with db.connect(rtb_db_path) as conn:
        version_record = StrategyLibraryPreviewService(
            conn,
            artifact_root=tmp_path / "library-artifacts",
            kernel_root=DEFAULT_KERNEL_ROOT,
        ).get_version(version_id).version
    assert version_record.source_sha256 == hashlib.sha256(source_bytes).hexdigest()
    declaration = {
        "version_id": version_id,
        "expected_manifest_sha256": version_record.manifest_sha256,
        "symbol": target_symbol,
        "timeframe": "H1",
        "direction": "LONG",
        "profile_id": target_profile_id,
        "requested_capital": 10_000.0,
        "requested_inputs": {
            parameter.name: parameter.default for parameter in design.parameters
        },
        "evaluation_windows": [list(window) for window in target_windows],
    }
    events: list[dict[str, object]] = []
    owner_outcomes: list[tuple[dict[str, object], int]] = []
    target_materialized_source: bytes | None = None

    class DispatchSession:
        completed_job_ids: set[str] = set()

        def _run_owned_job(self, job_id: str) -> None:
            from rtb.operator_jobs.supervisor import _terminal_outcome
            from rtb.storage.operator_jobs import OperatorJobRepository

            with db.connect(rtb_db_path) as conn:
                job_id, arguments_json, state, owner_name = conn.execute(
                    "SELECT id,arguments_json,state,owner_name FROM operator_jobs WHERE id=?",
                    (job_id,),
                ).fetchone()
                if state == "queued":
                    OperatorJobRepository(conn).mark_running(
                        job_id, pid=1234, process_started_at_utc=_MCP_NOW,
                        executable="C:/fake/python.exe", fingerprint="library-mission-owner",
                    )
                    owner_name = conn.execute(
                        "SELECT owner_name FROM operator_jobs WHERE id=?", (job_id,)
                    ).fetchone()[0]
                assert owner_name is not None
            argv = json.loads(arguments_json)
            assert argv[-2] == "--mission-id"
            monkeypatch.setenv(JOB_ID_ENV, str(job_id))
            monkeypatch.setenv(JOB_OWNER_ENV, owner_name)
            document, exit_code = orchestrator_main._drive(argv[3:])
            owner_outcomes.append((document, exit_code))
            owner_stdout = json.dumps({**document, "exit_code": exit_code})
            state, result_path = _terminal_outcome(tuple(argv), exit_code, owner_stdout)
            with db.connect(rtb_db_path) as conn:
                OperatorJobRepository(conn).finish(
                    job_id, state=state, exit_code=exit_code, stdout=owner_stdout,
                    stderr="", result_path=result_path,
                )
            self.completed_job_ids.add(job_id)

        async def call_tool(self, name: str, arguments: dict[str, object]) -> types.CallToolResult:
            nonlocal target_materialized_source
            if name == "get_operator_job_progress":
                self._run_owned_job(str(arguments["job_id"]))
            content = server.dispatch(name, arguments)
            if name == "materialize_strategy_version":
                target_source_path = (
                    tmp_path / "generation" / design_id / "Experts"
                    / f"{design.strategy_id}.mq5"
                )
                target_materialized_source = target_source_path.read_bytes()
            return types.CallToolResult(content=content, isError=False)

    config = MissionRunConfig(
        bundle=bundle,
        authorization={
            "expires_at_utc": "2030-01-01T00:00:00Z",
            "allow_final_oos": False,
            "execution_budget": {
                "model1_dispatches": 100,
                "model4_revalidation_dispatches": 2,
                "final_oos_dispatches": 1,
                "drive_admissions": 1,
                "global_transient_retries": 1,
                "wall_clock_seconds": 86_400,
            },
        },
        design=bundle["strategy_design"],
        source="",
        design_id=design_id,
        candidate_id=candidate_id,
        bind_arguments={"min_trades": 1, "staging_root": f"{_RESEARCH_TREE}/staging"},
        profile=config_path.name,
        drive_arguments={"terminal_id": "research_01", "oos_spend_confirmed": False},
        idempotency_prefix="library-mission-001",
        max_polls=2,
        source_relpath="",
        source_mode="library",
        library_declaration=declaration,
    )
    client = UnattendedMissionClient(
        DispatchSession(), sleep_fn=lambda _seconds: asyncio.sleep(0), evidence_sink=events.append
    )
    try:
        result = asyncio.run(client.run(config))
        assert result["candidate_id"] == candidate_id
        assert result["job_state"] in {"succeeded", "refused", "failed"}
        assert result["mission_state"] == "INSUFFICIENT_EVIDENCE"
        assert len(launches) == 1
        assert professional_calls
        assert len(tester.calls) >= 2
        assert any(
            call.model == 1
            and call.symbol == target_symbol
            and call.period == "H1"
            and call.from_date.isoformat() == "2020-01-01"
            and call.to_date.isoformat() == "2021-01-01"
            for call in tester.calls
        ), tester.calls
        assert len(owned_runner_calls) == 1
        assert owned_runner_calls[0]["period"] == "H1"
        assert owned_runner_calls[0]["symbol"] == target_symbol
        assert owned_runner_calls[0]["from_date"].isoformat() == "2020-01-01"
        assert owned_runner_calls[0]["to_date"].isoformat() == "2021-06-01"
        assert "FastPeriod" in owned_runner_calls[0]["inputs"]
        assert "InpAttestationAttemptId" in owned_runner_calls[0]["inputs"]
        assert "InpAttestationReservationSha256" in owned_runner_calls[0]["inputs"]
        assert professional_calls == ["winner-revalidation"]
        assert owner_outcomes[0][0]["kind"] == "OPERATOR_DECISION_REQUIRED"
        assert owner_outcomes[0][0]["final_state"] == CandidateState.OPTIMIZED.value
        assert any(
            event.get("stage") == "materialize"
            and event.get("event") == "response"
            and isinstance(event.get("payload"), dict)
            and event["payload"].get("outcome") == "materialized"
            for event in events
        )
        materialize_request = next(
            event for event in events
            if event.get("event") == "request"
            and event.get("tool") == "materialize_strategy_version"
        )
        assert materialize_request["arguments"]["profile_id"] == target_profile_id
        assert materialize_request["arguments"]["evaluation_windows"] == [
            list(window) for window in target_windows
        ]
        called_tools = [event["tool"] for event in events if event.get("event") == "request"]
        assert "write_project_file" not in called_tools
        assert called_tools.index("materialize_strategy_version") < called_tools.index("freeze_and_mint")
        with db.connect(rtb_db_path) as conn:
            target_campaign = CampaignRepository(conn).get(target_campaign_id)
            candidate = CandidateRepository(conn).get(candidate_id)
            assert target_campaign is not None
            assert ExecutionProfileRepository(conn).project_for_campaign(
                target_campaign.id
            ).profile_id == target_profile_id
            assert candidate is not None
            assert candidate.state == owner_outcomes[0][0]["final_state"]
            assert candidate.state != CandidateState.APPROVED_FOR_DEMO
            assert candidate.lineage_strategy_id == design.strategy_id
            link = conn.execute(
                "SELECT l.design_id, l.version_id, c.candidate_id, l.effective_inputs_json "
                "FROM strategy_library_evaluation_links AS l "
                "JOIN candidates AS c ON c.id = l.candidate_id "
                "WHERE c.id = ?",
                (candidate.id,),
            ).fetchone()
            assert link[:3] == (design_id, version_id, candidate_id)
            bound_inputs = json.loads(link[3])
            target_magic = bound_inputs["InpMagicNumber"]
            assert type(target_magic) is int and target_magic > 0
            assert design.strategy_id != source_design.strategy_id
            assert candidate.params_json is not None
            candidate_params = json.loads(candidate.params_json)
            optimization_row = conn.execute(
                "SELECT best_params_json, grid_points_json FROM optimization_results "
                "WHERE candidate_id=? ORDER BY pass_number DESC LIMIT 1",
                (candidate.id,),
            ).fetchone()
            assert optimization_row is not None
            best_params = json.loads(optimization_row[0])
            grid_points = json.loads(optimization_row[1])
            declared_parameter_names = {parameter.name for parameter in design.parameters}
            assert set(candidate_params) == declared_parameter_names, candidate_params
            assert set(best_params) == declared_parameter_names, best_params
            assert grid_points
            attempts = conn.execute(
                "SELECT state,identity_json,receipt_json,receipt_sha256 FROM professional_stage_attempts "
                "WHERE candidate_id=? AND stage='winner-revalidation'",
                (candidate.id,),
            ).fetchall()
            assert attempts
            assert conn.execute("SELECT COUNT(*) FROM operator_jobs").fetchone() == (1,)
            assert conn.execute(
                "SELECT COUNT(*) FROM unattended_mission_budget_reservations "
                "WHERE mission_id=? AND kind='DRIVE_ADMISSION'",
                (result["mission_id"],),
            ).fetchone() == (1,)
            assert conn.execute(
                "SELECT COUNT(*) FROM unattended_mission_budget_reservations "
                "WHERE mission_id=? AND kind='FINAL_OOS'",
                (result["mission_id"],),
            ).fetchone() == (0,)
            assert conn.execute(
                "SELECT COUNT(*) FROM unattended_mission_budget_reservations "
                "WHERE mission_id=? AND kind='MODEL1'",
                (result["mission_id"],),
            ).fetchone()[0] >= 1
            assert conn.execute(
                "SELECT COUNT(*) FROM unattended_mission_budget_reservations "
                "WHERE mission_id=? AND kind='MODEL4_REVALIDATION'",
                (result["mission_id"],),
            ).fetchone()[0] >= 1
            assert conn.execute(
                "SELECT COUNT(*) FROM professional_stage_attempts "
                "WHERE candidate_id=? AND stage='final-oos'", (candidate.id,),
            ).fetchone() == (0,)
            assert conn.execute(
                "SELECT COUNT(*) FROM operator_job_oos_bindings",
            ).fetchone() == (0,)
            assert conn.execute(
                "SELECT COUNT(*) FROM final_oos_owners",
            ).fetchone() == (0,)
            assert conn.execute(
                "SELECT COUNT(*) FROM oos_dispatch_owners",
            ).fetchone() == (0,)
            committed = [row for row in attempts if row[0] == "COMMITTED" and row[2] and row[3]]
            assert committed
        def without_attestation(inputs: dict[str, object]) -> dict[str, object]:
            return {
                name: value for name, value in inputs.items()
                if not name.startswith("InpAttestation")
            }

        expected_authoring = {
            name: value for name, value in bound_inputs.items()
            if name != "InpDiagnosticMode"
        }
        assert source_smoke_inputs and source_semantic_inputs
        assert len(target_smoke_inputs) == 1, target_smoke_inputs
        assert target_semantic_inputs
        assert without_attestation(source_smoke_inputs[0]) != without_attestation(
            target_smoke_inputs[0]
        )
        assert without_attestation(target_smoke_inputs[0]) == {
            **expected_authoring, "InpDiagnosticMode": False,
        }
        for semantic_inputs in target_semantic_inputs:
            assert without_attestation(semantic_inputs) == {
                **expected_authoring, "InpDiagnosticMode": True,
            }

        model1_calls = [call for call in tester.calls if call.model == 1]
        assert len(model1_calls) > len(grid_points), tester.calls
        expected_base = dict(bound_inputs)
        parameter_default = next(
            parameter.default for parameter in design.parameters
            if parameter.name == "FastPeriod"
        )
        axis_config = mission_robustness["optimization"]["axes"][0]
        legal_grid_values = {
            parameter_default + offset * axis_config["step"]
            for offset in range(-axis_config["n_steps"], axis_config["n_steps"] + 1)
        }
        assert any(
            call.inputs.get("FastPeriod") != parameter_default for call in model1_calls
        ), "Model1 tester capture must include actual internal grid-point dispatches"
        for call in model1_calls:
            expected_call_inputs = {
                **expected_base, "FastPeriod": call.inputs["FastPeriod"],
            }
            assert call.inputs["FastPeriod"] in legal_grid_values, call.inputs
            assert without_attestation(call.inputs) == expected_call_inputs, call.inputs

        committed_attempt = next(
            row for row in attempts if row[0] == "COMMITTED" and row[2] and row[3]
        )
        reservation = json.loads(committed_attempt[1])
        requested_model4_inputs = json.loads(reservation["requested_parameters_json"])
        sealed_receipt = json.loads(committed_attempt[2])
        receipt_model4_inputs = json.loads(
            sealed_receipt["post_run_evidence"]["effective_parameters_json"]
        )
        observed_model4_inputs = without_attestation(owned_runner_calls[0]["inputs"])
        authenticated_model4_inputs = without_attestation(requested_model4_inputs)
        assert observed_model4_inputs == authenticated_model4_inputs
        assert without_attestation(receipt_model4_inputs) == authenticated_model4_inputs
        assert observed_model4_inputs["FastPeriod"] in legal_grid_values
        assert candidate_params == {
            name: authenticated_model4_inputs[name] for name in declared_parameter_names
        }
        assert set(candidate_params) == declared_parameter_names
        assert set(best_params) == declared_parameter_names
        assert "InpMagicNumber" not in best_params
        assert committed_attempt[3] == hashlib.sha256(
            committed_attempt[2].encode("utf-8")
        ).hexdigest()

        with db.connect(rtb_db_path) as conn:
            (target_seed_source, target_seed_sha256) = conn.execute(
                "SELECT gs.source_text, gs.source_sha256 "
                "FROM candidates AS c "
                "JOIN generation_attempts AS ga "
                "ON ga.candidate_key = c.candidate_id AND ga.design_id = ? "
                "JOIN generation_seeds AS gs ON gs.attempt_id = ga.attempt_id "
                "WHERE c.id = ?",
                (design_id, candidate.id),
            ).fetchone()
        target_seed_bytes = target_seed_source.encode("utf-8")
        assert "RTB_GENERATION_INPUT_SHA256=" in target_seed_source
        assert hashlib.sha256(target_seed_bytes).hexdigest() == target_seed_sha256

        assert target_materialized_source == source_bytes
        assert hashlib.sha256(target_materialized_source).hexdigest() == (
            version_record.source_sha256
        )
        materialized_path = (
            tmp_path / "generation" / design_id / "Experts" / f"{design.strategy_id}.mq5"
        )
        native_source = materialized_path.read_text(encoding="utf-8")
        materialized = next(
            event["payload"]
            for event in events
            if event.get("event") == "response" and event.get("stage") == "materialize"
        )
        assert isinstance(materialized, dict)
        assert materialized["source_sha256"] == version_record.source_sha256
        assert "RTB_GENERATION_INPUT_SHA256=" in native_source
        assert "// RTB_DEPENDENCY EMA PERIOD_H1 g_ma_handle 0 1 20" in native_source
        assert "void OnTick()" in native_source
        assert result["job_id"] in DispatchSession.completed_job_ids
        assert "final-oos" not in professional_calls

        # A valid linked native candidate above is the control. This second
        # target reaches native materialization with a compatible evaluation,
        # but an already-registered conflicting strategy identity blocks its
        # identity binding. No candidate can legitimately exist for this refused
        # materialization, so do not fabricate one or pretend a drive occurred.
        from rtb.orchestrator.errors import IdentityMismatchError
        from rtb.storage.repositories import StrategyRepository
        from rtb.strategy_library.materialization import DEFAULT_STRATEGY_VERSION

        negative_design = _target_design(
            strategy_id="audcad-conflicting-identity-target",
            symbol=target_symbol,
            timeframe="H1",
        )
        negative_design_id = "20260925-audcad-h1-library-negative-001"
        drafted = _payload(server.dispatch("register_strategy_design", {
            "campaign_id": target_campaign.id,
            "design_id": negative_design_id,
            "design": negative_design.model_dump(mode="json"),
        }))
        assert drafted["status"] == "DRAFTED", drafted
        negative_source_path = (
            tmp_path / "generation" / negative_design_id / "Experts"
            / f"{negative_design.strategy_id}.mq5"
        )
        assert not negative_source_path.exists()
        negative_arguments = {
            "version_id": version_id,
            "expected_manifest_sha256": version_record.manifest_sha256,
            "symbol": target_symbol,
            "timeframe": "H1",
            "direction": "LONG",
            "profile_id": target_profile_id,
            "requested_capital": 10_000.0,
            "requested_inputs": {
                parameter.name: parameter.default
                for parameter in negative_design.parameters
            },
            "evaluation_windows": [list(window) for window in target_windows],
        }
        negative_preview = _payload(server.dispatch(
            "preview_strategy_reuse", negative_arguments
        ))
        assert negative_preview["outcome"] == "compatible", negative_preview
        assert negative_preview["executable"] is True, negative_preview
        with db.connect(rtb_db_path) as conn:
            StrategyRepository(conn).register(
                strategy_id=negative_design.strategy_id,
                version=DEFAULT_STRATEGY_VERSION,
                magic_number=9_876_543,
                symbol="XAUUSD",
                timeframe="H1",
                created_at_utc=_MCP_NOW,
            )
        calls_before_refusal = len(tester.calls)
        target_smoke_before_refusal = len(target_smoke_inputs)
        target_semantic_before_refusal = len(target_semantic_inputs)
        owned_runs_before_refusal = len(owned_runner_calls)
        with pytest.raises(IdentityMismatchError, match="symbol"):
            server.dispatch("materialize_strategy_version", {
                **negative_arguments,
                "design_id": negative_design_id,
                "campaign_id": target_campaign.campaign_id,
            })
        assert negative_source_path.read_bytes() == source_bytes
        with db.connect(rtb_db_path) as conn:
            pending_marker = conn.execute(
                "SELECT version_id,manifest_sha256,source_sha256 "
                "FROM strategy_library_pending_reuses WHERE design_id=?",
                (negative_design_id,),
            ).fetchone()
            assert pending_marker == (
                version_id, version_record.manifest_sha256, version_record.source_sha256,
            )
            assert conn.execute(
                "SELECT COUNT(*) FROM strategy_library_evaluation_links WHERE design_id=?",
                (negative_design_id,),
            ).fetchone() == (0,)
            assert conn.execute(
                "SELECT COUNT(*) FROM candidates WHERE candidate_id=?",
                ("20260925-audcad-h1-library-negative-candidate-001",),
            ).fetchone() == (0,)
        # The refusal is terminal for this attempted native authoring sequence:
        # no compile/smoke/semantic/mint/drive dispatch follows it, and the
        # simulated tester and owned pipeline callbacks remain untouched.
        assert len(tester.calls) == calls_before_refusal, tester.calls
        assert len(target_smoke_inputs) == target_smoke_before_refusal
        assert len(target_semantic_inputs) == target_semantic_before_refusal
        assert len(owned_runner_calls) == owned_runs_before_refusal, owned_runner_calls
        assert database_errors == [], database_errors
    except Exception as exc:
        pytest.fail(
            f"{exc}; database_errors={database_errors}; "
            f"events={json.dumps(events, default=str)}"
        )
    finally:
        connection.disconnect()


class TestNoRegisteredToolIsStructurallyUnreachable:
    """Finding 1 generalised: a tool can be registered, listed and
    documented while being impossible to actually complete in
    production. Every tool the research toolset registers is dispatched
    here, end to end, against the real composition root."""

    def test_every_research_tool_dispatches_end_to_end(
        self, fake_mt5, rtb_db_path: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        campaign = _seed_campaign(rtb_db_path, campaign_id="camp_tool_surface")
        design = _design(strategy_id="tool-surface-strategy")
        workspace_root = tmp_path / "generation"

        server, connection = _bootstrap_research_server(
            monkeypatch,
            db_path=rtb_db_path,
            workspace_root=workspace_root,
            fake_mt5=fake_mt5,
            campaign_id=campaign.campaign_id,
        )
        try:
            results = _walk_authoring_to_mint(
                server,
                design=design,
                design_id="20260804-design-tool-surface",
                campaign=campaign,
                candidate_id="20260804-cand-tool-surface",
            )
            # The library surface is driven with THIS chain's own identity and
            # user metadata before the sweep, so the sweep's `{}` is never asked
            # to stand in for a completion it cannot express.
            results.update(
                _walk_library_projection(
                    server,
                    design=design,
                    design_id="20260804-design-tool-surface",
                    campaign=campaign,
                    candidate_id="20260804-cand-tool-surface",
                    name="Tool surface library fixture",
                    version_description=(
                        "Retained once from the structural dispatch sweep's own authoring run."
                    ),
                )
            )
            registered = results["register_strategy_version"]
            observed_states = _assert_qualification_is_derived_from_native_evidence(
                registered
            )
            listed = results["list_strategy_versions"]
            assert listed["strategy_count"] == 1, listed
            (strategy,) = listed["strategies"]
            assert strategy["library_strategy_id"] == registered["library_strategy_id"]
            (version,) = strategy["versions"]
            assert version["version_id"] == registered["version_id"]
            # The listing and the publication report the SAME derivation for the
            # same version: this chain's smoke really did observe the artifacts
            # it pins, so both surfaces read `qualified` from the four native
            # states rather than from an assumed one.
            assert version["qualified"] is all(
                state == "passed" for state in observed_states.values()
            ), observed_states
            dossier = results["get_strategy_version"]
            assert dossier["version"]["version"]["source_sha256"] == (
                registered["authored_source_sha256"]
            )
            # The preview resolved the REAL version and verified its retained
            # bytes. The account criteria stay unknown here because this fixture
            # campaign never bound an admissible schema-v2 profile, and that is
            # an honest verdict rather than a missing check: an evaluation whose
            # account cannot be established is not executable.
            preview = results["preview_strategy_reuse"]
            statuses = _criterion_statuses(preview)
            assert preview["status"] == "ok"
            assert preview["outcome"] == "unknown", statuses
            assert preview["executable"] is False
            assert statuses["selection"] == "compatible"
            assert statuses["source_integrity"] == "compatible"
            assert statuses["kernel_dependencies"] == "compatible"
            assert statuses["profile"] == "unknown"
            assert statuses["capital"] == "unknown"
            assert statuses["risk_currency"] == "unknown"
            assert statuses["volume_prerequisites"] == "unknown"
            # Derive the full sweep from the composed server, never from a
            # copied registration list.  The known read and declaration-only
            # contracts still receive their stronger payload assertions.
            declaration_only = frozenset({"compile", "backtest", "optimize"})
            for tool_name in server.tool_names:
                if tool_name in results:
                    continue
                results[tool_name] = _payload(server.dispatch(tool_name, {}))
                if tool_name in declaration_only:
                    assert results[tool_name]["status"] == "not_implemented"
        finally:
            connection.disconnect()

        for name, payload in results.items():
            if name == "grant_post_mint_validation":
                # This sweep supplies {}, not a human permission declaration.
                # Valid native grant dispatch is exercised by the dedicated
                # temporary publication/session fixture, never skipped there.
                assert payload["ok"] is False
                assert payload["status"] == "error"
                assert payload["error"] == "MissingArgumentError"
                continue
            if name in {
                "list_selectable_execution_profiles",
                "create_campaign",
                "bind_campaign",
                "drive_candidate",
                "get_operator_job_progress",
                "get_screening_review",
                "record_screening_decision",
                "release_professional_attempt_claim",
                "preview_unattended_mission",
                "authorize_unattended_mission",
                "grant_post_screening_final_oos",
                "reconcile_unattended_mission",
                "get_unattended_mission_progress",
                "pull_unattended_mission_action",
                "submit_unattended_mission_result",
                # A MUTATING library tool whose success condition depends on the
                # chain's own state: it writes only into a DRAFTED design, and
                # the sweep's `{}` is not a completion of its declaration. The
                # real dispatch and its asserted refusal happen beside the
                # library projection above.
                "materialize_strategy_version",
            }:
                # Empty arguments must reach each production handler.  Some
                # read projections are valid when empty; mutations refuse via
                # their own required-input contract.  The complete successful
                # workflow dispatch is proved separately above.
                assert payload["ok"] in {True, False}
                if payload["ok"] is False:
                    assert payload["status"] == "error"
            else:
                _assert_no_error(name, payload)
        assert set(results) == server.tool_names


class TestResearchBootstrapPreflightsMt5ThenStaysLazy:
    """Research composition proves IPC usability once, disconnects, and
    leaves the authoring path lazy after the successful preflight."""

    def test_bootstrap_preflights_initialize_and_the_mint_path_still_works(
        self, fake_mt5, rtb_db_path: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        campaign = _seed_campaign(rtb_db_path, campaign_id="camp_no_session")
        design = _design(strategy_id="no-session-strategy")

        server, connection = _bootstrap_research_server(
            monkeypatch,
            db_path=rtb_db_path,
            workspace_root=tmp_path / "generation",
            fake_mt5=fake_mt5,
            campaign_id=campaign.campaign_id,
        )
        try:
            assert len(fake_mt5.initialize_calls) == 1
            assert connection.is_connected is False

            # ... and the whole authoring -> mint path completes with the
            # session disconnected. Authoring does not reconnect MT5.
            results = _walk_authoring_to_mint(
                server,
                design=design,
                design_id="20260804-design-no-session",
                campaign=campaign,
                candidate_id="20260804-cand-no-session",
            )
            assert results["freeze_and_mint"]["status"] == "minted"
            assert len(fake_mt5.initialize_calls) == 1
        finally:
            connection.disconnect()

        assert fake_mt5.shutdown_called is True


class TestMintSatisfiesTheApprovalGatePreconditionAtMintTime:
    """Finding 2's own class: a candidate the production writer mints
    must already satisfy every precondition the approval gate will check
    -- asserted HERE, at mint time, rather than nine states later.

    The gate's candidate-side precondition is exactly one thing
    (`rtb.campaign.approval_gate.freeze_approved_package`, guard 0.5 and
    its in-transaction re-check): `lineage_strategy_id` must be non-NULL
    AND equal to the `strategy.strategy_id` the launcher resolves. It is
    also unrepairable after the fact -- migration 002's
    `candidates_freeze_after_campaign_oos` trigger names that column
    among the ones frozen once the campaign's `oos_results` row exists --
    so mint time is the only moment it can be right.

    The expected value is derived by calling the PRODUCTION function the
    launcher itself uses (`__main__._design_strategy_id()`) against the
    persisted design row, never spelled out as a literal here: a test
    that supplies the value it is checking for is how finding 2 survived
    two suites."""

    def test_the_minted_lineage_matches_what_the_launcher_will_resolve(
        self, fake_mt5, rtb_db_path: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        campaign = _seed_campaign(rtb_db_path, campaign_id="camp_lineage")
        design = _design(strategy_id="lineage-strategy")

        server, connection = _bootstrap_research_server(
            monkeypatch,
            db_path=rtb_db_path,
            workspace_root=tmp_path / "generation",
            fake_mt5=fake_mt5,
            campaign_id=campaign.campaign_id,
        )
        try:
            results = _walk_authoring_to_mint(
                server,
                design=design,
                design_id="20260804-design-lineage",
                campaign=campaign,
                candidate_id="20260804-cand-lineage",
            )
        finally:
            connection.disconnect()
        assert results["freeze_and_mint"]["status"] == "minted"

        conn = db.connect(rtb_db_path)
        try:
            candidate = CandidateRepository(conn).get("20260804-cand-lineage")
            design_record = StrategyDesignRepository(conn).get_by_candidate(candidate.id)
            assert design_record is not None
            launcher_strategy_id = orchestrator_main._design_strategy_id(design_record)

            assert candidate.lineage_strategy_id is not None
            assert candidate.lineage_strategy_id == launcher_strategy_id

            # Read straight off the persisted row too, not only through
            # the repository's own mapping.
            persisted = conn.execute(
                "SELECT lineage_strategy_id FROM candidates WHERE id = ?", (candidate.id,)
            ).fetchone()[0]
            assert persisted == launcher_strategy_id
        finally:
            conn.close()


def test_profile_bound_fixed_plan_authoring_reaches_readiness_without_dispatch(
    fake_mt5, rtb_db_path: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A disposable, fully bound fixed-plan candidate is ready without spending a drive."""
    config_path = _write_config_file(tmp_path, professional=True)
    profile_document = json.loads(config_path.read_text(encoding="utf-8"))
    profile_document["optimization"] = {
        "axes": [],
        "promotion_shortlist_k": 2,
        "promotion_minimum_k": 1,
    }
    profile_document["execution_fidelity"] = json.loads(ExecutionFidelityPolicy().canonical_json())
    profile_document["oos_promotion_policy"] = "professional"
    config_path.write_text(json.dumps(profile_document), encoding="utf-8")

    seed = _capture_professional_campaign(
        rtb_db_path,
        campaign_id="20200101-readiness-profile-seed-001",
        config_path=config_path,
        monkeypatch=monkeypatch,
        scope_year=2017,
    )
    limits = {**_LIMITS, "max_generations": 2, "max_candidates": 1}
    import rtb.campaign_creation as campaign_creation

    class _CampaignClock(datetime):
        @classmethod
        def now(cls, _tz=None):
            return cls.fromisoformat(_CAMPAIGN_CREATED_AT.replace("Z", "+00:00"))

    monkeypatch.setattr(campaign_creation, "datetime", _CampaignClock)
    server, connection = _bootstrap_research_server(
        monkeypatch,
        db_path=rtb_db_path,
        workspace_root=tmp_path / "generation",
        fake_mt5=fake_mt5,
        campaign_id=seed.campaign_id,
    )
    try:
        context = next(
            cell.cell_contents
            for cell in server._tool_definitions["bind_campaign"].handler.__closure__  # type: ignore[attr-defined]
            if type(cell.cell_contents).__name__ == "ResearchWorkflowContext"
        )
        object.__setattr__(context, "binding_path", tmp_path / "active-research.json")
        object.__setattr__(context, "pipeline_profile_root", tmp_path)
        with db.connect(rtb_db_path) as conn:
            profile_id = ExecutionProfileRepository(conn).project_for_campaign(seed.id).profile_id
        assert profile_id is not None
        body = {
            "campaign_id": "20200101-xau-successor-readiness-001",
            "spec": {"symbol": _SYMBOL, "timeframe": _PERIOD},
            "symbol": _SYMBOL,
            "timeframe": _PERIOD,
            "limits": limits,
            "train_start_utc": "2017-01-01T00:00:00Z",
            "train_end_utc": "2018-01-01T00:00:00Z",
            "validation_start_utc": "2018-01-01T00:00:00Z",
            "validation_end_utc": "2018-06-01T00:00:00Z",
            "oos_start_utc": "2018-06-01T00:00:00Z",
            "oos_end_utc": "2019-01-01T00:00:00Z",
            "robustness_config": {
                key: profile_document[key]
                for key in ("walk_forward", "sensitivity", "monte_carlo", "optimization", "true_walk_forward")
            },
            "execution_profile_id": profile_id,
            "screening_opt_in": False,
            "real_tick_admission_policy": "real-ticks-only",
            "oos_promotion_policy": "professional",
            "execution_fidelity": json.loads(ExecutionFidelityPolicy().canonical_json()),
        }
        created = _payload(server.dispatch("create_campaign", body))
        _assert_no_error("create_campaign", created)
        campaign_id = str(created["campaign_id"])
        bound = _payload(server.dispatch("bind_campaign", {"campaign_id": campaign_id}))
        _assert_no_error("bind_campaign", bound)
        with db.connect(rtb_db_path) as conn:
            campaign = CampaignRepository(conn).get(campaign_id)
        typed_design = _design(strategy_id="fixed-plan-readiness-strategy")
        mint = _walk_authoring_to_mint(
            server,
            design=typed_design,
            design_id="20200101-design-fixed-plan-readiness-001",
            campaign=campaign,
            candidate_id="20200101-candidate-fixed-plan-readiness-001",
            source="// RTB_DEPENDENCY EMA PERIOD_H1 g_ma_handle 0 1 20\n" + _GOOD_SOURCE,
        )
    finally:
        connection.disconnect()

    assert mint["freeze_and_mint"]["status"] == "minted", mint["freeze_and_mint"]
    candidate_id = str(mint["freeze_and_mint"]["candidate_id"])
    with db.connect(rtb_db_path) as conn:
        candidate = CandidateRepository(conn).get(candidate_id)
        design_record = StrategyDesignRepository(conn).get_by_candidate(candidate.id)
        selected = GenerationAttemptRepository(conn).selected(candidate_id)
        campaign = CampaignRepository(conn).get(campaign_id)
        robustness = CampaignRobustnessConfigRepository(conn).get(campaign.id)
        profile = ExecutionProfileRepository(conn).project_for_campaign(campaign.id)
        fidelity = ExecutionFidelityRepository(conn).require(campaign.id)
        assert candidate.state == CandidateState.GENERATED.value
        assert campaign.state == "ACTIVE"
        assert design_record is not None and selected.attempt is not None
        assert selected.attempt.design_id == design_record.design_id
        generation_ordinal = StrategyDesignRepository(conn).generation_ordinal(
            campaign_id=campaign.id,
            design_json=typed_design.model_dump_json(),
            design_row_id=design_record.id,
        )
        assert generation_ordinal == 1
        assert campaign.limits["max_generations"] == 2
        assert campaign.limits["max_generations"] - generation_ordinal == 1
        assert campaign.limits["max_candidates"] == 1
        assert CandidateRepository(conn).count_candidates_for_campaign(campaign.id) == 1
        assert conn.execute(
            "SELECT COUNT(*) FROM strategy_designs WHERE campaign_id=?", (campaign.id,)
        ).fetchone()[0] == 1
        assert robustness is not None and json.loads(robustness.optimization_json)["axes"] == []
        assert profile.profile_id == profile_id
        assert fidelity.name == "funnel-v1"
        assert all(
            conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] == 0
            for table in ("backtests", "oos_results", "operator_jobs")
        )

        settings = SimpleNamespace(
            db_path=rtb_db_path,
            registry_path=tmp_path / "terminals.yaml",
            research_binding_path=tmp_path / "active-research.json",
            pipeline_profile_root=tmp_path,
        )
        monkeypatch.setattr("rtb.api.routes.workflow.list_terminal_processes", lambda: ())
        monkeypatch.setattr("rtb.api.routes.workflow.validate_m1_capacity", lambda **_kwargs: None)
        readiness = candidate_readiness(
            candidate_id,
            terminal_id="research_01",
            profile="config/pipeline.json",
            conn=conn,
            registry=_registry(_terminal_config()),
            settings=settings,
        )

    assert readiness["ready"] is True
    assert readiness["binding_campaign_id"] == campaign_id
    assert readiness["binding_matches"] is True
    assert readiness["blockers"] == []
    assert readiness["preview"]["predeclared"]["immutable_robustness_config_pin"] is True
    assert readiness["preview"]["predeclared"]["unattended"]["execution_fidelity"] == {
        "status": "ready",
        "campaign_policy": {"status": "ready", "name": "funnel-v1"},
        "selected_profile": {"status": "ready", "name": "funnel-v1"},
        "reason": None,
    }
    assert readiness["arguments"] is not None
    assert "--candidate-id" in readiness["arguments"]
    assert candidate_id in readiness["arguments"]
    with db.connect(rtb_db_path) as conn:
        assert conn.execute("SELECT COUNT(*) FROM operator_jobs").fetchone()[0] == 0


def test_the_whole_drive_retains_and_reports_the_monte_carlo_distribution(
    fake_mt5, rtb_db_path: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """T5: the REAL driver stage (`_measure_monte_carlo`), not a test copy of it,
    runs before the final out-of-sample look, persists the validated metric
    distribution with the frozen cost record, reloads to the stored bytes, and
    reaches the Monte Carlo page, its sidecar, the generated index and
    `GET /reports` unchanged -- with no extra tester call."""
    from fastapi.testclient import TestClient

    import rtb.orchestrator.driver as driver_module
    from rtb.api.app import create_app
    from rtb.api.deps import ApiSettings
    from rtb.storage.campaigns import MonteCarloResultRepository
    from tests.cost_stress_fixtures import TEST_COST_STRESS

    stage_events: list[dict[str, object]] = []
    measure = driver_module._measure_monte_carlo

    def observed_measure(conn, **kwargs):
        candidate = kwargs["candidate"]
        before = {
            "oos_rows": conn.execute(
                "SELECT COUNT(*) FROM oos_results WHERE candidate_id=?", (candidate.id,)
            ).fetchone()[0],
            "tester_calls": len(kwargs["deps"].run_backtest_fn.__self__.calls),
        }
        result = measure(conn, **kwargs)
        stage_events.append({
            **before,
            "tester_calls_after": len(kwargs["deps"].run_backtest_fn.__self__.calls),
        })
        return result

    monkeypatch.setattr(driver_module, "_measure_monte_carlo", observed_measure)
    report_root = tmp_path / "reports"
    run = _drive_whole_path(
        fake_mt5, rtb_db_path, tmp_path, monkeypatch, report_root=report_root
    )
    assert run.document["kind"] == "APPROVED", json.dumps(run.document, sort_keys=True)
    assert run.exit_code == 0
    # The stage ran once, BEFORE any out-of-sample row existed, without a tester call;
    # the final out-of-sample dispatch followed it.
    assert stage_events == [{"oos_rows": 0, "tester_calls": stage_events[0]["tester_calls"],
                             "tester_calls_after": stage_events[0]["tester_calls"]}]
    assert run.professional_calls == ["winner-revalidation", "final-oos"]

    conn = db.connect(rtb_db_path)
    try:
        candidate = CandidateRepository(conn).get(run.candidate_id)
        stored = MonteCarloResultRepository(conn).get(candidate.id)
        oos_backtest = conn.execute(
            "SELECT backtest_id FROM oos_results WHERE candidate_id=?", (candidate.id,)
        ).fetchone()[0]
        reloaded = driver_module._load_persisted_monte_carlo_result(
            conn, campaign=run.campaign, candidate=candidate,
            configs=load_pipeline_config_file(run.config_path),
        )
    finally:
        conn.close()
    payload = json.loads(stored.result_json)
    # Checked before the new reader is imported, so a build without the retained
    # distribution fails on the missing evidence itself.
    assert "distribution" in payload, sorted(payload)
    from rtb.reports_root import read_report_monte_carlo, validate_monte_carlo_distribution

    validate_monte_carlo_distribution(payload["distribution"])
    assert payload["cost_stress"]["declaration"] == TEST_COST_STRESS
    # The simulated evidence is the pre-OOS sensitivity baseline, never the OOS run.
    assert stored.backtest_id != oos_backtest
    assert reloaded[0].to_json() == stored.result_json
    assert reloaded[0].distribution == payload["distribution"]

    pages = sorted(report_root.rglob("monte-carlo-*.html"))
    assert len(pages) == 1
    sidecar = read_report_monte_carlo(pages[0])
    assert sidecar is not None and sidecar["status"] == "recorded"
    assert sidecar["distribution"] == payload["distribution"]
    assert sidecar["cost_stress"]["declaration"] == TEST_COST_STRESS
    assert "Distribución simulada de métricas" in pages[0].read_text(encoding="utf-8")
    index = (report_root / "index.html").read_text(encoding="utf-8")
    embedded = json.loads(re.search(
        r'<script id="report-data" type="application/json">(.*?)</script>', index, re.S
    ).group(1))["reports"]
    listing = TestClient(
        create_app(ApiSettings(db_path=rtb_db_path, registry_path=tmp_path / "unused.yaml",
                               reports_root=report_root)),
        base_url="http://127.0.0.1",
    ).get("/reports").json()
    for rows in (embedded, listing):
        (row,) = [item for item in rows if item["name"] == pages[0].name]
        assert row["monte_carlo"] == {"status": "recorded", **json.loads(
            pages[0].with_name(pages[0].stem + ".monte-carlo.json").read_text("utf-8"))}
