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

from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from dataclasses import replace
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest

import rtb.mcp.__main__ as mcp_main
import rtb.orchestrator.__main__ as orchestrator_main
from rtb.campaign.states import CandidateState
from rtb.flow.deps import SmokeReport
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
    StrategyRequest,
)
from rtb.mcp.server import RtbMcpServer
from rtb.orchestrator.models import CandidateArtifacts
from rtb.orchestrator.models import TesterDeps as _TesterDeps
from rtb.registry.loader import TerminalRegistry
from rtb.registry.models import Mode, TerminalConfig
from rtb.storage import db
from rtb.storage.campaigns import (
    ApprovedPackageRepository,
    Campaign,
    CampaignRepository,
    CandidateRepository,
)
from rtb.storage.strategy_designs import StrategyDesignRepository
from rtb.tester.report import BacktestMetrics, BacktestReport
from rtb.tester.report import TesterDeal as _TesterDeal
from tests.conftest import read_kernel_version

_KERNEL_VERSION = read_kernel_version()
_GOOD_SOURCE = (
    Path(__file__).resolve().parent / "fixtures" / "mql5" / "good.mq5"
).read_text(encoding="utf-8")

_SYMBOL = "EURUSD"
_PERIOD = "M15"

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


def _design(*, strategy_id: str) -> StrategyDesign:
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
    ex5_path.write_bytes(b"fake-compiled-ex5-bytes")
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
                inputs=dict(inputs or {}), cwd=cwd,
            )
        )
        entry = self._entry_for(call_number)
        if isinstance(entry, BaseException):
            raise entry
        return Path(f"fake-report-{call_number}.htm")

    def parse_report_fn(self, path: Path) -> BacktestReport:
        call_number = int(path.stem.rsplit("-", 1)[-1])
        entry = self._entry_for(call_number)
        assert isinstance(entry, BacktestReport)
        return entry


def _make_report(n_trades: int = 40, max_drawdown: float = 0.0) -> BacktestReport:
    """`n_trades` ROUND-TURN trades (each an `in`+`out` deal pair) --
    duplicated from `test_orchestrator_driver_front.py::_make_report()`:
    a one-leg-per-trade report would starve `extract_pnl_series()`'s
    paired-trade extraction, which the Monte-Carlo and sensitivity gates
    both require >= 30 pairs from."""
    deals: list[_TesterDeal] = []
    ticket = 1
    base_time = datetime(2020, 1, 1)
    for i in range(n_trades):
        deals.append(
            _TesterDeal(
                time=base_time + timedelta(hours=2 * i), deal=ticket, symbol=_SYMBOL,
                type="buy", direction="in", volume=1.0, price=1.1000, order=ticket,
                commission=0.0, swap=0.0, profit=0.0, balance=10000.0, comment="",
            )
        )
        ticket += 1
        deals.append(
            _TesterDeal(
                time=base_time + timedelta(hours=2 * i + 1), deal=ticket, symbol=_SYMBOL,
                type="sell", direction="out", volume=1.0, price=1.1025, order=ticket,
                commission=0.0, swap=0.0, profit=25.0, balance=10000.0 + 25.0 * (i + 1),
                comment="",
            )
        )
        ticket += 1
    metrics = BacktestMetrics(
        total_net_profit=25.0 * n_trades, gross_profit=25.0 * n_trades, gross_loss=0.0,
        profit_factor=999.0, expected_payoff=25.0, total_trades=n_trades,
        max_drawdown=max_drawdown, max_drawdown_percent=0.1 if max_drawdown else 0.0,
    )
    return BacktestReport(metrics=metrics, deals=tuple(deals))


def _optimization_probe_report(n_trades: int = 40) -> BacktestReport:
    """A profitable report with a small POSITIVE drawdown, used ONLY for
    the optimization grid's per-point dispatch: the default MAR-like
    objective is non-selectable for `max_drawdown <= 0`."""
    return _make_report(n_trades=n_trades, max_drawdown=10.0)


def _full_chain_tester() -> FakeTester:
    """call 0: smoke; call 1: the SMOKE_TEST_PASSED -> BACKTESTED
    in-sample backtest; calls 2..4: the BACKTESTED -> OPTIMIZED grid;
    everything after: the zero-drawdown report, repeated forever (OOS,
    walk-forward, sensitivity). Same script shape as
    `test_orchestrator_driver_front.py::
    test_full_generated_to_approved_chain_over_fakes`."""
    return FakeTester(
        [_make_report(), _make_report()]
        + [_optimization_probe_report()] * _OPTIMIZATION_GRID_SIZE
        + [_make_report()]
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


def _mcp_argv(*, db_path: Path, workspace_root: Path, campaign_id: str) -> list[str]:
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
        "--symbol", _SYMBOL,
        "--period", _PERIOD,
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
):
    """Compose the server through the REAL `_bootstrap()`. The only
    substitutions are the three adapter FACTORIES (each of which would
    otherwise spawn MetaEditor or `terminal64.exe`) and the wall clock;
    `usage_fn`, both workspaces, the toolset derivation and the MT5
    connection construction are all the production ones."""
    monkeypatch.setattr(mcp_main, "_load_registry_or_exit", lambda path: _registry(
        _terminal_config()
    ))
    monkeypatch.setattr(mcp_main, "_now_utc_iso", lambda: _MCP_NOW)
    monkeypatch.setattr(mcp_main, "make_real_compile_fn", lambda *a, **k: _fake_compile_fn)
    monkeypatch.setattr(
        mcp_main,
        "make_real_smoke_fn",
        lambda *a, **k: (lambda ex5_path: SmokeReport(passed=True, trades=5)),
    )
    monkeypatch.setattr(
        mcp_main,
        "make_real_diagnostic_fn",
        lambda *a, **k: (lambda ex5_path: _verifying_diagnostic_log()),
    )
    return mcp_main._bootstrap(
        _mcp_argv(db_path=db_path, workspace_root=workspace_root, campaign_id=campaign_id),
        mt5_api_factory=lambda: fake_mt5,
    )


def _payload(result: list) -> dict[str, object]:
    """Decode a `dispatch()` result the way an MCP client would -- the
    JSON text block, never an in-process return value."""
    return json.loads(" ".join(item.text for item in result))


def _assert_no_error(name: str, payload: dict[str, object]) -> None:
    assert payload.get("status") != "error", f"tool {name!r} dispatched to an error: {payload}"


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
                "content": _GOOD_SOURCE,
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
    results["run_smoke"] = _payload(server.dispatch("run_smoke", {"design_id": design_id}))
    results["run_semantic"] = _payload(server.dispatch("run_semantic", {"design_id": design_id}))
    results["freeze_and_mint"] = _payload(
        server.dispatch(
            "freeze_and_mint",
            {
                "design_id": design_id,
                "campaign_id": campaign.campaign_id,
                "candidate_id": candidate_id,
                "generation": 0,
                "complexity_score": 1.0,
            },
        )
    )
    for name, payload in results.items():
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


# ---------------------------------------------------------------------------
# Stage 2 -- that SAME candidate through the REAL orchestrator launcher
# ---------------------------------------------------------------------------


def _write_config_file(tmp_path: Path) -> Path:
    """A `--config` file whose grid-building sections name the parameter
    the MINT actually persisted (`params_json` comes from
    `design.parameters`), with INT steps to match its int base value --
    both grid builders refuse an int base paired with a float step."""
    body = {
        "walk_forward": {},
        "sensitivity": {"perturbations": [{"name": _PARAMETER_NAME, "step": 1, "n_steps": 2}]},
        "monte_carlo": {"n_simulations": 100, "seed": 12345},
        "optimization": {"axes": [{"name": _PARAMETER_NAME, "step": 1, "n_steps": 1}]},
        "smoke": {"window_days": 30},
    }
    path = tmp_path / "config.json"
    path.write_text(json.dumps(body), encoding="utf-8")
    return path


def _orchestrator_argv(
    *, candidate_id: str, db_path: Path, config_path: Path, workspace_root: Path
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
    ]


def _counting_now_fn(start: str = _ORCHESTRATOR_NOW_BASE):
    base = datetime.fromisoformat(start.replace("Z", "+00:00"))
    counter = {"n": 0}

    def _now() -> str:
        counter["n"] += 1
        return (base + timedelta(seconds=counter["n"])).strftime("%Y-%m-%dT%H:%M:%SZ")

    return _now


def _patch_orchestrator_boundaries(
    monkeypatch: pytest.MonkeyPatch, *, tester: FakeTester, compiler: FakeCompiler
) -> None:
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

    Reporting is switched OFF here (`TesterDeps(...)` with no
    `report_sink`) so the test asserts the pipeline's own behaviour and
    writes no files; `test_reporting.py` covers the reporting path."""
    monkeypatch.setattr(orchestrator_main, "_load_registry", lambda path: _registry(
        _terminal_config()
    ))
    monkeypatch.setattr(orchestrator_main, "_now_utc_iso", _counting_now_fn())
    monkeypatch.setattr(
        orchestrator_main, "stage_candidate_artifacts", _fake_stage_candidate_artifacts
    )
    deps = _TesterDeps(
        run_backtest_fn=tester.run_backtest_fn,
        parse_report_fn=tester.parse_report_fn,
        compile_ea_fn=compiler.compile_ea_fn,
    )

    monkeypatch.setattr(orchestrator_main, "_build_tester_deps", lambda args: deps)


class TestTheWholeProductionPath:
    """The joined walk. Stage 2 consumes what stage 1 produced -- same
    database file, same workspace, same candidate id."""

    def test_a_minted_candidate_is_driven_to_approved_for_demo(
        self, fake_mt5, rtb_db_path: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        campaign = _seed_campaign(rtb_db_path, campaign_id="camp_whole_path")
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
            )
        finally:
            connection.disconnect()
        assert mint["freeze_and_mint"]["status"] == "minted"
        minted_candidate_id = mint["freeze_and_mint"]["candidate_id"]

        # --- Stage 2: the real orchestrator launcher -------------------
        # `minted_candidate_id` is read back out of stage 1's own
        # payload, never re-spelled from a literal: driving a
        # hand-built candidate instead of the minted one is exactly the
        # blind spot this file exists to close.
        tester = _full_chain_tester()
        compiler = FakeCompiler([Path("fake.ex5")])
        _patch_orchestrator_boundaries(monkeypatch, tester=tester, compiler=compiler)

        document, exit_code = orchestrator_main._drive(
            _orchestrator_argv(
                candidate_id=str(minted_candidate_id),
                db_path=rtb_db_path,
                config_path=_write_config_file(tmp_path),
                workspace_root=workspace_root,
            )
        )

        assert document["kind"] == "APPROVED", document
        assert exit_code == 0
        assert document["final_state"] == CandidateState.APPROVED_FOR_DEMO.value
        assert document["candidate_id"] == candidate_id
        assert document["campaign_id"] == campaign.campaign_id

        conn = db.connect(rtb_db_path)
        try:
            candidate = CandidateRepository(conn).get(candidate_id)
            assert candidate.state == CandidateState.APPROVED_FOR_DEMO.value
            assert ApprovedPackageRepository(conn).get(candidate.id) is not None
        finally:
            conn.close()

    def test_main_prints_the_approved_document_and_exits_zero(
        self,
        fake_mt5,
        rtb_db_path: Path,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        """The same walk through `main()` rather than `_drive()`, so the
        process-level contract is covered too: EXACTLY one JSON document
        on stdout, and the exit code carried by `SystemExit`. `_drive()`
        alone proves neither."""
        campaign = _seed_campaign(rtb_db_path, campaign_id="camp_main_path")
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
            )
        finally:
            connection.disconnect()
        assert mint["freeze_and_mint"]["status"] == "minted"

        _patch_orchestrator_boundaries(
            monkeypatch, tester=_full_chain_tester(), compiler=FakeCompiler([Path("fake.ex5")])
        )
        capsys.readouterr()  # drop the bootstrap's own stderr chatter

        with pytest.raises(SystemExit) as exc_info:
            orchestrator_main.main(
                _orchestrator_argv(
                    candidate_id=str(mint["freeze_and_mint"]["candidate_id"]),
                    db_path=rtb_db_path,
                    config_path=_write_config_file(tmp_path),
                    workspace_root=workspace_root,
                )
            )

        assert exc_info.value.code == 0
        stdout_lines = [line for line in capsys.readouterr().out.splitlines() if line.strip()]
        assert len(stdout_lines) == 1
        document = json.loads(stdout_lines[0])
        assert document["kind"] == "APPROVED"
        assert document["final_state"] == CandidateState.APPROVED_FOR_DEMO.value


# ---------------------------------------------------------------------------
# Stage 3 -- the composition invariants that catch the CLASS
# ---------------------------------------------------------------------------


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
            # The 3 read tools. These are what ATTACH the IPC session in
            # research mode (`_handle_read_*` -> `ensure_connected()`),
            # which is the residual `rtb/mcp/__main__.py`'s Decision 8
            # discloses rather than eliminates -- so they are dispatched
            # here, in the reachability test, and deliberately NOT in the
            # mint walk above.
            for read_tool in ("read_account", "read_history", "read_market"):
                results[read_tool] = _payload(server.dispatch(read_tool, {}))
            # The 3 declaration-only tools. `rtb.mcp.server.
            # _declaration_only_handler`'s own docstring records this as a
            # STANDING architectural decision, not unfinished wiring:
            # research compile/backtest/optimize execution belongs to
            # `rtb.orchestrator.driver`, and spec `terminal-permissions`
            # (requirement "`research` Mode Declares Compile/Backtest/
            # Optimize, No Execution") REQUIRES them registered. They are
            # asserted to return their documented payload rather than
            # excluded from the reachability sweep in silence.
            for declared in ("compile", "backtest", "optimize"):
                results[declared] = _payload(server.dispatch(declared, {}))
                assert results[declared]["status"] == "not_implemented"
        finally:
            connection.disconnect()

        for name, payload in results.items():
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
