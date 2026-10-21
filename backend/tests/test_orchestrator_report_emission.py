"""The operator reports `run_candidate_pipeline()` actually writes.

Drives ONE candidate from `COMPILED` to `APPROVED_FOR_DEMO` with a REAL
`rtb.reporting.ReportWriter` rooted under `tmp_path`, faking only the
external boundaries (the tester and the terminal) through the same
`TesterDeps` DI seam `test_orchestrator_integration.py` and
`test_orchestrator_driver_front.py` already use. Campaign/candidate
setup helpers and the tester fake are DUPLICATED locally rather than
imported across test files, per this suite's own stated convention.

Why it drives the whole pipeline instead of calling `_report_identity()`
with hand-built objects: the defect this file exists to catch was
`_report_identity()` reading four attributes that do not exist on the
objects the driver actually holds (`campaign.public_id`,
`candidate.public_id`, `candidate.strategy_id`,
`candidate.code_sha256`; the real names are `campaign.campaign_id`,
`candidate.candidate_id`, `candidate.lineage_strategy_id` and
`artifacts.code_sha256`). A test built on duck-typed doubles would have
satisfied every one of those spellings and proved nothing. Hand-building
the REAL rows would have caught the four names -- both classes are
`slots=True` dataclasses -- but only for the fields such a test happened
to set, and never that each stage actually EMITS, which is the half the
log-and-continue handler hides.

Why it asserts POSITIVELY that reports exist: `_emit_backtest_report()`
and `_emit_grid_report()` wrap the emission in a bare `except Exception`
that logs and continues -- deliberately, so a rendering error can never
strand a candidate whose write-once out-of-sample look was just spent.
That handler also means a totally broken emitter is INVISIBLE from the
outside: every stage still transitioned, the pipeline still returned
`APPROVED`, and zero reports were produced. Only counting the emissions
and the files on disk turns that back into a failure.
"""

from __future__ import annotations

import hashlib
import inspect
import sqlite3
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

from rtb.campaign import machine
from rtb.campaign.limits import CampaignUsage
from rtb.campaign.pipeline import generate_candidate
from rtb.campaign.states import CandidateState
from rtb.native_report import parse_report_bytes
from rtb.optimization.config import OptimizationAxis, OptimizationConfig
from rtb.orchestrator.driver import required_evaluation_windows, run_candidate_pipeline
from rtb.orchestrator.models import (
    CandidateArtifacts,
    OutcomeKind,
    PipelineConfigs,
    RetryPolicy,
    SmokeConfig,
)
from rtb.orchestrator.models import (
    TesterDeps as _TesterDeps,
)
from rtb.registry.loader import TerminalRegistry
from rtb.registry.models import Mode, TerminalConfig
from rtb.reporting import ReportWriter
from rtb.reporting.recall import STAGES
from rtb.robustness.config import MonteCarloConfig
from rtb.sensitivity.config import ParameterPerturbation, SensitivityConfig
from rtb.storage import db
from rtb.storage.campaigns import Campaign, CampaignRepository, Candidate
from rtb.storage.repositories import Strategy, StrategyRepository
from rtb.storage.strategy_designs import StrategyDesignRepository
from rtb.tester.guard import approve
from rtb.tester.professional_profile import symbol_contract_sha256
from rtb.tester.profile import TesterExecutionProfile
from rtb.tester.report import BacktestMetrics, BacktestReport
from rtb.tester.report import TesterDeal as _TesterDeal
from rtb.tester.tickdata import (
    CoverageChunk,
    CoverageWindow,
    DatasetWindow,
    EvaluationDatasetManifestV3,
    RealTickCoverage,
    canonical_evaluation_manifest_json,
)
from rtb.walkforward.config import WalkForwardConfig
from rtb.walkforward.professional import ProfessionalWalkForwardConfig, WalkForwardMode
from tests.funnel_test_support import (
    SyntheticFunnel,
    bind_profile,
    seed_causal_authority,
    synthetic_design_json,
)
from tests.test_backtest_snapshot import write_native_report

_DECLARED_TICK_SOURCE = Path(__file__).parent / "fixtures" / "tick_terminal"

_GENEROUS_LIMITS = {
    "max_candidates": 1000,
    "max_generations": 1000,
    "max_optimization_passes": 1000,
    "max_campaign_runtime_seconds": 10_000_000,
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

_CODE_SHA256 = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()

_OPTIMIZATION_GRID_SIZE = 3
"""The number of grid points `_configs()`'s own `optimization` axis
generates (`2*n_steps+1 = 3`)."""

_BACKTEST_REPORT_STAGES = ("smoke", "in-sample", "winner-revalidation", "out-of-sample")
"""Every stage that runs ONE complete backtest and therefore emits ONE
backtest report -- the four `_emit_backtest_report()` call sites in
`rtb.orchestrator.driver`, in the order the driver reaches them.

Pinned as a set rather than a count so a stage that stops emitting is
named by the failure rather than showing up as an off-by-one."""

_GRID_REPORT_STAGES = ("optimization",)
"""Every structure of backtests that emits ONE aggregate report -- the
`_emit_grid_report()` call sites reached on the happy path. The
optimization grid is the one this file's motivating defect also broke,
because `_emit_optimization_grid()` builds its identity through the same
`_report_identity()` helper.

It used to also list walk-forward and sensitivity. Those two now emit
their own dedicated pages instead (see `_ROBUSTNESS_REPORT_STAGES`): the
aggregate page draws a structure of backtests as an undifferentiated
point cloud, which is the wrong reading for a fold set ordered in TIME
and for a sweep measured by DISTANCE FROM THE CENTRE. Emitting both would
have put two rows on the index for one measurement."""

_APPROVAL_REPORT_STAGE = "approved-for-demo"
"""The TERMINAL page: the operator's whole expediente, written the moment
a candidate reaches `APPROVED_FOR_DEMO`.

Its own constant rather than a fourth entry in the robustness tuple,
because it is not a measurement -- it summarises the seven that are, and
it is emitted after the freeze rather than before a gate."""

_ROBUSTNESS_REPORT_STAGES = STAGES
"""Every stage emitting a dedicated robustness page -- the
`_emit_robustness_page()` call sites, in driver order.

Monte Carlo is the one worth noting: it emitted NOTHING before, so this
file's guarantee ("every reporting stage really writes a page") did not
previously extend to it. It runs through the same `_report_identity()`
helper as the rest, so it is exposed to the same defect this module
exists to pin."""


def _make_campaign(conn: sqlite3.Connection, *, campaign_id: str) -> Campaign:
    campaign = CampaignRepository(conn).create(
        campaign_id=campaign_id,
        spec_json="{}",
        limits=_GENEROUS_LIMITS,
        train_start_utc="2020-01-01T00:00:00Z",
        train_end_utc="2021-01-01T00:00:00Z",
        validation_start_utc="2021-01-01T00:00:00Z",
        validation_end_utc="2021-06-01T00:00:00Z",
        oos_start_utc="2021-06-01T00:00:00Z",
        oos_end_utc="2022-01-01T00:00:00Z",
        created_at_utc="2020-01-01T00:00:00Z",
    )
    return campaign


def _register_strategy(conn: sqlite3.Connection, *, strategy_id: str, magic: int) -> Strategy:
    return StrategyRepository(conn).register(
        strategy_id=strategy_id,
        version=1,
        magic_number=magic,
        symbol="EURUSD",
        timeframe="M15",
        created_at_utc="2020-01-01T00:00:00Z",
    )


def _bind_professional_profile(
    conn: sqlite3.Connection, campaign: Campaign, configs: PipelineConfigs
) -> TesterExecutionProfile:
    windows = required_evaluation_windows(campaign, configs)
    contract_sha256 = symbol_contract_sha256(
        name="EURUSD",
        digits=5,
        point=0.00001,
        trade_contract_size=100_000.0,
        volume_min=0.01,
        volume_max=100.0,
        volume_step=0.01,
        trade_stops_level=0,
        trade_freeze_level=0,
    )
    manifest = EvaluationDatasetManifestV3(
        3,
        "research_01",
        5370,
        4,
        "eurusd",
        contract_sha256,
        "M15",
        tuple(DatasetWindow(start, end, 1, "a" * 64) for start, end in windows),
        RealTickCoverage(
            1,
            tuple(
                CoverageWindow(
                    start,
                    end,
                    1,
                    1,
                    (),
                    (CoverageChunk(start, end, 1, 1, 1, "a" * 64),),
                )
                for start, end in windows
            ),
        ),
    )
    snapshot = canonical_evaluation_manifest_json(manifest)
    profile = TesterExecutionProfile(
        1, 4, 10_000.0, "USD", 100, "research_01", 5370, "local", "Broker", "Demo",
        "hedging", "EURUSD", "", 5, 0.00001, 100_000.0, 0.01, 100.0, 0.01, 0, 0,
        10.0, 0.0, 0.0, 0.0, 0.0, ("mon-fri:00:00-23:59",), "UTC", snapshot,
        hashlib.sha256(snapshot.encode("utf-8")).hexdigest(),
    )
    bind_profile(conn, campaign_id=campaign.id, profile=profile)
    return profile


def _authenticated_deps(
    conn: sqlite3.Connection,
    *,
    campaign: Campaign,
    candidate: Candidate,
    artifacts: CandidateArtifacts,
    configs: PipelineConfigs,
    base: _TesterDeps,
) -> tuple[_TesterDeps, SyntheticFunnel]:
    profile = _bind_professional_profile(conn, campaign, configs)
    assert configs.execution_fidelity is not None
    from rtb.storage.funnel import ExecutionFidelityRepository

    ExecutionFidelityRepository(conn).pin(
        campaign_id=campaign.id,
        policy=configs.execution_fidelity,
        recorded_at_utc="2020-01-04T00:00:00Z",
    )
    seed_causal_authority(
        conn, campaign_id=campaign.id, candidate=candidate, artifacts=artifacts, profile=profile
    )
    from rtb.storage.generation_attempts import GenerationAttemptRepository

    generations = GenerationAttemptRepository(conn)
    attempt = generations.allocate(
        design_id=f"funnel-{candidate.id}",
        candidate_key=candidate.candidate_id,
        generation_input_sha256="d" * 64,
        recorded_at_utc="2020-01-04T00:00:00Z",
    )
    seed = generations.append_seed(
        attempt_id=attempt.attempt_id,
        source_text="synthetic source",
        plan_json="{}",
        recorded_at_utc="2020-01-04T00:00:00Z",
    )
    generations.append_code_authority(
        attempt_id=attempt.attempt_id,
        seed_sha256=seed.seed_sha256,
        ex5_sha256=artifacts.code_sha256,
        recorded_at_utc="2020-01-04T00:00:00Z",
    )
    generations.finish_success(
        attempt_id=attempt.attempt_id,
        ex5_path=artifacts.ex5_path,
        recorded_at_utc="2020-01-04T00:00:00Z",
    )
    generations.select_success(
        candidate_key=candidate.candidate_id,
        attempt_id=attempt.attempt_id,
        recorded_at_utc="2020-01-04T00:00:00Z",
    )
    funnel = SyntheticFunnel(profile, _optimization_probe_report())
    return funnel.deps(base), funnel


def _make_candidate_at_compiled(
    conn: sqlite3.Connection, *, campaign: Campaign, candidate_id: str, strategy: Strategy
) -> Candidate:
    """A candidate parked at `COMPILED`, so ONE drive crosses every
    reporting stage: smoke, in-sample, the optimization grid, and the
    out-of-sample look."""
    candidate = generate_candidate(
        conn,
        campaign=campaign,
        usage=_SAFE_USAGE,
        candidate_id=candidate_id,
        params_json='{"period": 14}',
        generation=1,
        parameter_count=1,
        complexity_score=1.0,
        created_at_utc="2020-01-02T00:00:00Z",
        lineage_strategy_id=strategy.strategy_id,
    )
    candidate = machine.transition(
        conn,
        campaign=campaign,
        candidate=candidate,
        target_state=CandidateState.GENERATED,
        now_utc="2020-01-03T00:00:00Z",
        usage=_SAFE_USAGE,
    )
    design_id = f"funnel-{candidate.id}"
    designs = StrategyDesignRepository(conn)
    designs.draft(
        campaign_id=campaign.id,
        design_id=design_id,
        design_json=synthetic_design_json(strategy_id=strategy.strategy_id),
        created_at_utc="2020-01-03T00:00:00Z",
    )
    designs.finalize_generated(
        design_id=design_id,
        candidate_id=candidate.id,
        code_sha256=_CODE_SHA256,
        finalized_at_utc="2020-01-03T00:00:00Z",
    )
    return machine.transition(
        conn,
        campaign=campaign,
        candidate=candidate,
        target_state=CandidateState.COMPILED,
        now_utc="2020-01-03T00:00:00Z",
        usage=_SAFE_USAGE,
    )


def _now_fn_factory(start: str = "2020-03-01T00:00:00Z"):
    base = datetime.fromisoformat(start.replace("Z", "+00:00"))
    counter = {"n": 0}

    def _now() -> str:
        counter["n"] += 1
        return (base + timedelta(seconds=counter["n"])).strftime("%Y-%m-%dT%H:%M:%SZ")

    return _now


def _clock_factory(start: datetime = datetime(2020, 3, 1, 12, 0, 0)):
    """A monotonic stand-in for `ReportWriter`'s injected `datetime.now`.

    One second per emission, so every page lands on its own stamped
    filename instead of relying on the writer's collision suffix -- which
    exists for exactly this case, but makes an on-disk assertion read
    like an accident rather than a contract."""
    counter = {"n": 0}

    def _clock() -> datetime:
        counter["n"] += 1
        return start + timedelta(seconds=counter["n"])

    return _clock


def _approved_target():
    terminal = TerminalConfig(
        id="research_01",
        path="C:/MT5/Research-01/terminal64.exe",
        mode=Mode.RESEARCH,
        installed=True,
    )
    return approve(TerminalRegistry([terminal]), "research_01")


_DESIGN_ID = "20260804-design-report-emission-001"


def _artifacts(**overrides: object) -> CandidateArtifacts:
    kwargs: dict[str, object] = {
        "ex5_path": Path(__file__),
        "symbol": "EURUSD",
        "period": "M15",
        "code_sha256": _CODE_SHA256,
        # Deliberadamente != strategy_id: para un candidato minteado son dos
        # strings distintos, y nombrar el equivocado en el reporte fue
        # exactamente lo que una ronda de revision cazo.
        "design_id": _DESIGN_ID,
    }
    kwargs.update(overrides)
    return CandidateArtifacts(**kwargs)  # type: ignore[arg-type]


def _configs(**overrides: object) -> PipelineConfigs:
    kwargs: dict[str, object] = {
        "walk_forward": WalkForwardConfig(),
        "sensitivity": SensitivityConfig(
            perturbations=(ParameterPerturbation(name="period", step=1, n_steps=2),)
        ),
        "monte_carlo": MonteCarloConfig(n_simulations=100, seed=None),
        "optimization": OptimizationConfig(
            axes=(OptimizationAxis(name="period", step=1, n_steps=1),),
            promotion_shortlist_k=2,
        ),
        "smoke": SmokeConfig(window_days=30),
        "true_walk_forward": ProfessionalWalkForwardConfig(
            WalkForwardMode.ANCHORED, 1, 20, 5, 5, max_fold_profit_share=1.0
        ),
    }
    kwargs.update(overrides)
    return PipelineConfigs(**kwargs)  # type: ignore[arg-type]


def _make_profitable_report(n_trades: int = 40, max_drawdown: float = 0.0) -> BacktestReport:
    """Round-turn trades at +25.0 net each, zero drawdown by default --
    passes every default robustness criterion deterministically."""
    deals: list[_TesterDeal] = []
    ticket = 1
    base_time = datetime(2020, 1, 1)
    profits = [25.0] * n_trades
    if max_drawdown:
        profits[1] = -max_drawdown
        profits[2] += 25.0 + max_drawdown
    balance = 10000.0
    for i in range(n_trades):
        deals.append(
            _TesterDeal(
                time=base_time + timedelta(hours=2 * i), deal=ticket, symbol="EURUSD",
                type="buy", direction="in", volume=1.0, price=1.1000, order=ticket,
                commission=0.0, swap=0.0, profit=0.0, balance=10000.0, comment="",
            )
        )
        ticket += 1
        deals.append(
            _TesterDeal(
                time=base_time + timedelta(hours=2 * i + 1), deal=ticket, symbol="EURUSD",
                type="sell", direction="out", volume=1.0, price=1.1025, order=ticket,
                commission=0.0, swap=0.0, profit=profits[i], balance=balance + profits[i],
                comment="",
            )
        )
        balance += profits[i]
        ticket += 1
    metrics = BacktestMetrics(
        total_net_profit=sum(profits), gross_profit=sum(value for value in profits if value > 0),
        gross_loss=sum(value for value in profits if value < 0),
        profit_factor=999.0, expected_payoff=sum(profits) / n_trades, total_trades=n_trades,
        max_drawdown=max_drawdown, max_drawdown_percent=0.1 if max_drawdown else 0.0,
    )
    return BacktestReport(metrics=metrics, deals=tuple(deals))


def _optimization_probe_report(n_trades: int = 40) -> BacktestReport:
    """A profitable report with a small POSITIVE drawdown, for the
    optimization grid's own per-point dispatch only: the default MAR-like
    objective is non-selectable for `max_drawdown <= 0`."""
    return _make_profitable_report(n_trades=n_trades, max_drawdown=10.0)


class FakeTester:
    """Fakes `run_backtest_fn`/`parse_report_fn` at the `TesterDeps`
    seam. `script` is consumed one entry per call, in order; once
    exhausted, the LAST entry repeats forever."""

    def __init__(self, script: list[BacktestReport]) -> None:
        self._script = list(script)
        self.calls: list[SimpleNamespace] = []

    def _entry_for(self, call_number: int) -> BacktestReport:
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
        # A REAL file with a FAITHFUL rendering of the scripted report: the retained
        # extension refuses a run whose bytes do not parse to the report ingested.
        return write_native_report(entry, f"fake-report-{call_number}.htm")

    def parse_report_fn(self, path: Path) -> BacktestReport:
        return parse_report_bytes(Path(path).read_bytes())


def _happy_fake() -> FakeTester:
    """Smoke, in-sample, the 3-point optimization grid, then the OOS
    report repeated forever (the walk-forward folds and the sensitivity
    sweep reuse it) -- drives a candidate to `APPROVED_FOR_DEMO`."""
    return FakeTester(
        [_make_profitable_report(n_trades=30), _make_profitable_report(n_trades=40)]
        + [_optimization_probe_report()] * _OPTIMIZATION_GRID_SIZE
        + [_make_profitable_report(n_trades=55)]
    )


_NOT_PASSED = object()
"""Sentinel for `trial_count` absent from the call entirely."""


class TappedReportWriter:
    """A REAL `ReportWriter` with a tap on the two emit methods.

    Deliberately a delegating wrapper rather than a recording double: the
    pages, the metric sidecars and the index are genuinely rendered and
    genuinely written under `tmp_path`, so the whole emission path is
    exercised, while the tap keeps each `RunIdentity` addressable without
    re-parsing HTML.

    Recording happens BEFORE delegating, on purpose. The identity is
    built by the caller as an ARGUMENT to `emit_backtest()`, so an
    emitter that raises while composing it never reaches this object at
    all -- which is exactly the shape of the defect this file pins. The
    on-disk assertions cover the other direction (a recorded call whose
    writer then failed)."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self._writer = ReportWriter(root=root, clock=_clock_factory())
        self.backtest_identities: list[object] = []
        self.backtest_trial_counts: list[object] = []
        self.backtest_role_snapshots: list[object] = []
        self.grid_identities: list[object] = []
        self.robustness_identities: list[object] = []
        self.approval_identities: list[object] = []

    def emit_backtest(self, report, identity, **kwargs):
        self.backtest_identities.append(identity)
        # `trial_count` is recorded as a SENTINEL-defaulted lookup rather
        # than `kwargs.get("trial_count")`, so "the driver passed None"
        # and "the driver passed nothing at all" stay distinguishable.
        # They are the same thing downstream -- both render "search
        # context unknown" -- which is exactly why a test must be able to
        # tell them apart.
        self.backtest_trial_counts.append(kwargs.get("trial_count", _NOT_PASSED))
        # The SAME sentinel treatment as `trial_count`, for the same reason and one
        # more: "the driver passed `None`" and "the driver passed nothing at all"
        # are different statements. Stages outside the initial/selected IS roles
        # retain the latter shape -- a legacy sink that never
        # accepted the keyword has to keep working.
        self.backtest_role_snapshots.append(kwargs.get("role_snapshot", _NOT_PASSED))
        return self._writer.emit_backtest(report, identity, **kwargs)

    def emit_grid(self, summary):
        self.grid_identities.append(summary.identity)
        return self._writer.emit_grid(summary)

    def emit_comparison(self, report, **kwargs):
        return self._writer.emit_comparison(report, **kwargs)

    # THE THREE ROBUSTNESS EMITTERS. A method missing from this tap does
    # NOT surface as an obvious failure: `_emit_robustness_page()` catches
    # everything it raises, so the drive still reports APPROVED and the
    # only trace is a log line -- the exact silence this whole module was
    # written about. The stage assertion below is what turns that back
    # into a test failure.
    def emit_walk_forward(self, view):
        self.robustness_identities.append(view.identity)
        return self._writer.emit_walk_forward(view)

    def emit_sensitivity(self, view):
        self.robustness_identities.append(view.identity)
        return self._writer.emit_sensitivity(view)

    def emit_monte_carlo(self, view):
        self.robustness_identities.append(view.identity)
        return self._writer.emit_monte_carlo(view)

    def emit_approval(self, view):
        self.approval_identities.append(view.identity)
        return self._writer.emit_approval(view)


class _LegacySink:
    """A sink written BEFORE `role_snapshot` existed.

    Its `emit_backtest` accepts exactly the two positional arguments and
    `trial_count`, and that signature is the whole test: the call shape is chosen from
    it BEFORE anything is invoked, so the initial in-sample call is made the way this
    sink was written to be called instead of being handed a keyword it refuses --
    which used to raise `TypeError` before the body ran and cost the stage its page.
    Every stage therefore reaches this sink, in the legacy shape, exactly once.
    """

    def __init__(self, root: Path) -> None:
        self._writer = ReportWriter(root=root, clock=_clock_factory())
        self.stages: list[str] = []

    def emit_backtest(self, report, identity, *, trial_count=None):
        self.stages.append(identity.stage)
        return self._writer.emit_backtest(report, identity, trial_count=trial_count)


class _PositionalOnlyRoleSink:
    """A normal sink that declares `role_snapshot` POSITIONAL-ONLY.

    The NAME is right and the KIND is not, which is the whole distinction: a
    positional-only parameter of that name cannot be bound by `role_snapshot=`, so
    handing it the keyword raises `TypeError` before the body runs -- the same lost
    page a legacy signature produces, and the case a name-only probe reads as
    acceptance. The parameter is OPTIONAL (`default=None`, with the `/` AFTER it),
    so the legacy two-positional-argument call with `trial_count=` still binds:
    this is a hole in the PROBE's compatibility test, not a change to the call
    protocol.
    """

    def __init__(self, root: Path) -> None:
        self._writer = ReportWriter(root=root, clock=_clock_factory())
        self.stages: list[str] = []
        self.role_snapshots: list[object] = []

    def emit_backtest(self, report, identity, role_snapshot=None, /, *, trial_count=None):
        self.stages.append(identity.stage)
        self.role_snapshots.append(role_snapshot)
        return self._writer.emit_backtest(report, identity, trial_count=trial_count)


def _pages_for(root: Path, *, slug: str, stage: str) -> list[Path]:
    """The HTML pages written for one stage under one candidate's slug.

    `ReportWriter._target()` names a page `<stage>-<stamp>.html`, so the
    stage prefix is the only handle a caller has on which page is which
    without reading the file."""
    directory = root / slug
    if not directory.is_dir():
        return []
    return sorted(directory.glob(f"{stage}-*.html"))


class TestEveryReportingStageWritesItsReport:
    """`_report_identity()` built its `RunIdentity` from four attributes
    that do not exist -- `campaign.public_id`, `candidate.public_id`,
    `candidate.strategy_id`, `candidate.code_sha256` -- so every one of
    the driver's report-emitting stages raised `AttributeError` before it
    ever reached the sink.

    Nothing failed. `_emit_backtest_report()`/`_emit_grid_report()` log
    and continue by design, so a full pipeline run reached
    `APPROVED_FOR_DEMO` while producing ZERO reports, and no test in the
    suite touched the path -- the function had never once executed
    successfully.

    This pins the outcome rather than the function: with a real
    `ReportWriter` under `tmp_path`, every stage must produce a page on
    disk, and every page's identity must carry the campaign's public id,
    the candidate's public id and the code digest -- the exact values
    that were wrong."""

    def test_a_full_drive_carries_the_search_trial_count_into_every_report(
        self, tmp_path: Path
    ) -> None:
        """The multiple-testing count REACHES the report, on the real path.

        `_search_trial_count()` reads the design row, takes its structural
        fingerprint and counts how many designs share it, then hands the
        number to `emit_backtest()`. Every failure on that path is
        swallowed by a bare `except Exception` and degrades to `None`,
        deliberately: a report may never strand a candidate whose
        write-once out-of-sample look was just spent.

        That is the right call and it is also why this test exists. A
        broken lookup and a genuinely-new family produce the SAME
        rendered output -- "búsqueda sin contabilizar" -- so the operator
        would read a silent breakage as good news and never learn that
        the deflated Sharpe stopped arriving. Nothing else in the suite
        exercises this seam: `_search_trial_count` appears in production
        code and in no test at all.

        THE FAMILY HERE HAS THREE DESIGNS, not one, so the assertion
        cannot be satisfied by a stub returning a constant: a count of 1
        is what an empty family or a half-broken query would produce.
        """
        conn = db.connect(":memory:")
        campaign = _make_campaign(conn, campaign_id="camp_trial_count")
        strategy = _register_strategy(conn, strategy_id="strat_trial_count", magic=970003)
        candidate = _make_candidate_at_compiled(
            conn,
            campaign=campaign,
            candidate_id="cand_trial_count",
            strategy=strategy,
        )
        # The design this candidate was minted from, plus two earlier
        # attempts on the same structure. Written through the repository
        # the driver reads, not by hand.
        fingerprint = "f" * 64
        designs = StrategyDesignRepository(conn)
        for index, design_id in enumerate((_DESIGN_ID, "older-a", "older-b")):
            designs.draft(
                campaign_id=campaign.id,
                design_id=design_id,
                design_json="{}",
                created_at_utc=f"2020-01-0{index + 1}T00:00:00Z",
                fingerprint=fingerprint,
            )
        sink = TappedReportWriter(tmp_path / "reports")

        configs = _configs()
        artifacts = _artifacts()
        deps, funnel = _authenticated_deps(
            conn, campaign=campaign, candidate=candidate, artifacts=artifacts, configs=configs,
            base=_TesterDeps(
                run_backtest_fn=(fake := _happy_fake()).run_backtest_fn,
                parse_report_fn=fake.parse_report_fn, report_sink=sink,
            ),
        )

        outcome = run_candidate_pipeline(
            conn,
            approved=_approved_target(),
            campaign=campaign,
            candidate=candidate,
            strategy=strategy,
            artifacts=artifacts,
            configs=configs,
            usage=_SAFE_USAGE,
            now_fn=_now_fn_factory(),
            tick_pin_terminal_dir=_DECLARED_TICK_SOURCE,
            deps=deps,
            retry_policy=RetryPolicy(),
            oos_spend_confirmed=True,
        )

        # Precondition, never the assertion.
        assert outcome.kind is OutcomeKind.APPROVED
        assert any(call.stage == "SCREENING_MODEL1_M1_OHLC" for call in funnel.calls)
        assert all(
            call.model == 1
            for call in funnel.calls
            if call.stage == "SCREENING_MODEL1_M1_OHLC"
        )
        assert {
            call.stage for call in funnel.calls if call.model == 4
        } == {"winner-revalidation", "final-oos"}
        assert sink.backtest_trial_counts, "no backtest reached the sink at all"

        # EVERY emission carries the count -- not merely the first. The
        # three call sites (smoke, in-sample, out-of-sample) pass it
        # independently, so one of them regressing would otherwise hide
        # behind the other two.
        assert all(
            count == 3 for count in sink.backtest_trial_counts
        ), sink.backtest_trial_counts

    def test_a_design_with_no_fingerprint_degrades_without_raising(
        self, tmp_path: Path
    ) -> None:
        """The honest `None`, told apart from the broken one.

        A pre-migration-017 design carries no fingerprint and genuinely
        cannot be counted. That path must yield `None` -- rendered as
        "search context unknown" -- and must not raise, because raising
        inside `_emit_backtest_report()` at the out-of-sample stage would
        strand a candidate whose holdout look was already spent.

        Asserted together with the test above, the pair is what makes the
        seam observable: one proves the count ARRIVES when the data
        supports it, the other proves its absence is a data fact rather
        than a swallowed exception."""
        conn = db.connect(":memory:")
        campaign = _make_campaign(conn, campaign_id="camp_no_fingerprint")
        strategy = _register_strategy(
            conn, strategy_id="strat_no_fingerprint", magic=970004
        )
        candidate = _make_candidate_at_compiled(
            conn,
            campaign=campaign,
            candidate_id="cand_no_fingerprint",
            strategy=strategy,
        )
        StrategyDesignRepository(conn).draft(
            campaign_id=campaign.id,
            design_id=_DESIGN_ID,
            design_json="{}",
            created_at_utc="2020-01-01T00:00:00Z",
            fingerprint=None,
        )
        sink = TappedReportWriter(tmp_path / "reports")

        configs = _configs()
        artifacts = _artifacts()
        deps, funnel = _authenticated_deps(
            conn, campaign=campaign, candidate=candidate, artifacts=artifacts, configs=configs,
            base=_TesterDeps(
                run_backtest_fn=(fake := _happy_fake()).run_backtest_fn,
                parse_report_fn=fake.parse_report_fn, report_sink=sink,
            ),
        )

        outcome = run_candidate_pipeline(
            conn,
            approved=_approved_target(),
            campaign=campaign,
            candidate=candidate,
            strategy=strategy,
            artifacts=artifacts,
            configs=configs,
            usage=_SAFE_USAGE,
            now_fn=_now_fn_factory(),
            tick_pin_terminal_dir=_DECLARED_TICK_SOURCE,
            deps=deps,
            retry_policy=RetryPolicy(),
            oos_spend_confirmed=True,
        )

        assert outcome.kind is OutcomeKind.APPROVED
        assert sink.backtest_trial_counts
        # `None`, and PASSED -- never omitted from the call.
        assert all(count is None for count in sink.backtest_trial_counts)

    def test_a_full_drive_writes_a_page_for_every_reporting_stage(
        self, tmp_path: Path
    ) -> None:
        conn = db.connect(":memory:")
        campaign = _make_campaign(conn, campaign_id="camp_report_emission")
        strategy = _register_strategy(
            conn, strategy_id="strat_report_emission", magic=970001
        )
        candidate = _make_candidate_at_compiled(
            conn,
            campaign=campaign,
            candidate_id="cand_report_emission",
            strategy=strategy,
        )
        reports_root = tmp_path / "reports"
        sink = TappedReportWriter(reports_root)
        fake = _happy_fake()

        configs = _configs()
        artifacts = _artifacts()
        deps, _ = _authenticated_deps(
            conn,
            campaign=campaign,
            candidate=candidate,
            artifacts=artifacts,
            configs=configs,
            base=_TesterDeps(
                run_backtest_fn=fake.run_backtest_fn,
                parse_report_fn=fake.parse_report_fn,
                report_sink=sink,
            ),
        )

        outcome = run_candidate_pipeline(
            conn,
            approved=_approved_target(),
            campaign=campaign,
            candidate=candidate,
            strategy=strategy,
            artifacts=artifacts,
            configs=configs,
            usage=_SAFE_USAGE,
            now_fn=_now_fn_factory(),
            tick_pin_terminal_dir=_DECLARED_TICK_SOURCE,
            deps=deps,
            retry_policy=RetryPolicy(),
            oos_spend_confirmed=True,
        )

        # The pipeline itself succeeding is the PRECONDITION, never the
        # assertion: it succeeded just as happily while emitting nothing.
        assert outcome.kind is OutcomeKind.APPROVED
        assert outcome.final_state == CandidateState.APPROVED_FOR_DEMO.value

        # Every stage that runs one complete backtest reached the sink,
        # exactly once each, and no other stage did.
        assert [
            identity.stage for identity in sink.backtest_identities
        ] == list(_BACKTEST_REPORT_STAGES)
        # ... and every structure of backtests emitted its one aggregate.
        assert [
            identity.stage for identity in sink.grid_identities
        ] == list(_GRID_REPORT_STAGES)
        # ... and each robustness stage emitted its own dedicated page. The
        # sensitivity page now precedes its pre-OOS gate, so report timing
        # differs from the canonical stage ordering; sorting retains the
        # one-for-one cardinality check without duplicating that enumeration.
        assert sorted(
            identity.stage for identity in sink.robustness_identities
        ) == sorted(_ROBUSTNESS_REPORT_STAGES)
        # ... and the approval wrote the expediente, exactly once. This is
        # the LAST thing the pipeline does, so a failure here is a drive
        # that reported APPROVED and left the operator nothing to read.
        assert [
            identity.stage for identity in sink.approval_identities
        ] == [_APPROVAL_REPORT_STAGE]

        # The identity is built from the REAL persisted rows. These four
        # fields are the ones the defect read off attributes that do not
        # exist; every emission carries them, backtest and grid alike.
        for identity in (
            sink.backtest_identities
            + sink.grid_identities
            + sink.robustness_identities
            + sink.approval_identities
        ):
            assert identity.campaign_id == "camp_report_emission"
            assert identity.candidate_id == "cand_report_emission"
            assert identity.code_sha256 == _CODE_SHA256
            # El id del DISEÑO, no el de la estrategia. Que difieran es el
            # punto: `lineage_strategy_id` seria "strat_report_emission".
            assert identity.design_id == _DESIGN_ID
            assert identity.symbol == "EURUSD"
            assert identity.period == "M15"

        # And the pages are really on disk, under the candidate's own
        # slug. This is the half a recording double cannot give: the
        # emission was not merely attempted, it rendered and was written.
        for stage in (
            _BACKTEST_REPORT_STAGES
            + _GRID_REPORT_STAGES
            + _ROBUSTNESS_REPORT_STAGES
            + (_APPROVAL_REPORT_STAGE,)
        ):
            pages = _pages_for(reports_root, slug="cand_report_emission", stage=stage)
            assert len(pages) == 1, f"no page written for stage {stage!r}"
            assert pages[0].read_text(encoding="utf-8").strip() != ""

        # The window each backtest report declares is the window THAT
        # stage ran over, never the campaign's train span -- the smoke
        # prefix (`train_start + smoke.window_days`), the in-sample span
        # clamped to `min(train_end, oos_start - 1 day)`, and the OOS span
        # are three different ranges, and reporting one for another is
        # what the `window_from`/`window_to` fields exist to prevent.
        by_stage = {identity.stage: identity for identity in sink.backtest_identities}
        assert by_stage["smoke"].window_from == "2020-01-01"
        assert by_stage["smoke"].window_to == "2020-01-31"
        assert by_stage["in-sample"].window_from == "2020-01-01"
        assert by_stage["in-sample"].window_to == "2021-01-01"
        assert by_stage["out-of-sample"].window_from == "2021-06-01"
        assert by_stage["out-of-sample"].window_to == "2022-01-01"

    def test_no_sink_writes_nothing_and_still_approves(self, tmp_path: Path) -> None:
        """The seam's OFF default, pinned alongside the ON path so the
        assertion above cannot be satisfied by an emitter that fires
        unconditionally: with `report_sink` left at `None` the same drive
        reaches `APPROVED_FOR_DEMO` and the reports root is never even
        created."""
        conn = db.connect(":memory:")
        campaign = _make_campaign(conn, campaign_id="camp_report_off")
        strategy = _register_strategy(conn, strategy_id="strat_report_off", magic=970002)
        candidate = _make_candidate_at_compiled(
            conn, campaign=campaign, candidate_id="cand_report_off", strategy=strategy
        )
        fake = _happy_fake()

        configs = _configs()
        artifacts = _artifacts()
        deps, _ = _authenticated_deps(
            conn,
            campaign=campaign,
            candidate=candidate,
            artifacts=artifacts,
            configs=configs,
            base=_TesterDeps(
                run_backtest_fn=fake.run_backtest_fn,
                parse_report_fn=fake.parse_report_fn,
            ),
        )

        outcome = run_candidate_pipeline(
            conn,
            approved=_approved_target(),
            campaign=campaign,
            candidate=candidate,
            strategy=strategy,
            artifacts=artifacts,
            configs=configs,
            usage=_SAFE_USAGE,
            now_fn=_now_fn_factory(),
            tick_pin_terminal_dir=_DECLARED_TICK_SOURCE,
            deps=deps,
            retry_policy=RetryPolicy(),
            oos_spend_confirmed=True,
        )

        assert outcome.kind is OutcomeKind.APPROVED
        # NOT `assert not reports_root.exists()`: that path is never handed
        # to anything under test, so a regression that fell back to a default
        # `ReportWriter` would write under `default_reports_root()` and the
        # assertion would still pass. What this control genuinely establishes
        # is that the drive reaches APPROVED with no sink at all -- so the
        # sibling test's stage list is evidence of emission, not a side effect
        # of the pipeline running.


class TestTheInitialIsReportCarriesItsOwnCommittedExtension:
    """The INITIAL full-window in-sample page is emitted FROM the run it committed.

    `_step_smoke_test_passed()` used to emit its page BEFORE `ingest_report()`, so the
    page described a run whose ingestion had not been attempted yet: a refused
    extension or a rolled-back ingest then left an operator page behind for a run that
    was never persisted. The emission now happens after the run, its candidate-stage
    association and the sanctioned result record are committed, and it carries THAT
    run's own retained extension -- read back from the committed rows through the
    public `role_snapshots()` projection, so the page can never be headed with a
    foreign measurement, with another role, or with a first/latest PASS.
    """

    def _drive_with(
        self, conn: sqlite3.Connection, *, campaign: Campaign, candidate: Candidate,
        strategy: Strategy, sink: object,
    ) -> object:
        """ONE funnel drive with the supplied sink, real rendering included."""
        fake = _happy_fake()
        configs = _configs()
        artifacts = _artifacts()
        deps, _ = _authenticated_deps(
            conn,
            campaign=campaign,
            candidate=candidate,
            artifacts=artifacts,
            configs=configs,
            base=_TesterDeps(
                run_backtest_fn=fake.run_backtest_fn,
                parse_report_fn=fake.parse_report_fn,
                report_sink=sink,
            ),
        )
        return run_candidate_pipeline(
            conn,
            approved=_approved_target(),
            campaign=campaign,
            candidate=candidate,
            strategy=strategy,
            artifacts=artifacts,
            configs=configs,
            usage=_SAFE_USAGE,
            now_fn=_now_fn_factory(),
            tick_pin_terminal_dir=_DECLARED_TICK_SOURCE,
            deps=deps,
            retry_policy=RetryPolicy(),
            oos_spend_confirmed=True,
        )

    def test_the_initial_page_carries_the_run_the_step_committed(
        self, tmp_path: Path
    ) -> None:
        conn = db.connect(":memory:")
        campaign = _make_campaign(conn, campaign_id="camp_initial_role")
        strategy = _register_strategy(conn, strategy_id="strat_initial_role", magic=970005)
        candidate = _make_candidate_at_compiled(
            conn, campaign=campaign, candidate_id="cand_initial_role", strategy=strategy
        )
        reports_root = tmp_path / "reports"
        sink = TappedReportWriter(reports_root)

        outcome = self._drive_with(
            conn, campaign=campaign, candidate=candidate, strategy=strategy, sink=sink
        )

        # The pipeline succeeding is the PRECONDITION, never the assertion.
        assert outcome.kind is OutcomeKind.APPROVED

        # What the page must name is read from the COMMITTED rows rather than
        # assumed: `candidate_backtests` says which backtest this candidate's
        # in-sample run was, and that row's immutable `run_hash` is the identity.
        evidence = conn.execute(
            "SELECT backtest_id FROM candidate_backtests "
            "WHERE candidate_id=? AND stage='in-sample'",
            (candidate.id,),
        ).fetchone()
        assert evidence is not None, "the in-sample run is not bound to its candidate"
        backtest_id = int(evidence[0])
        stored = conn.execute(
            "SELECT run_hash FROM backtests WHERE id=?", (backtest_id,)
        ).fetchone()
        assert stored is not None
        run_identity = str(stored[0])

        pairs = list(
            zip(sink.backtest_identities, sink.backtest_role_snapshots, strict=True)
        )
        initial = [
            (identity, entry) for identity, entry in pairs if identity.stage == "in-sample"
        ]
        assert len(initial) == 1, [identity.stage for identity, _ in pairs]
        identity, entry = initial[0]
        # THE MEASURED WINDOW IS UNCHANGED by this unit: still the full in-sample
        # span, clamped exactly as before.
        assert identity.window_from == "2020-01-01"
        assert identity.window_to == "2021-01-01"

        assert isinstance(entry, dict)
        assert entry["role"] == "initial_is"
        assert entry["stage"] == "in-sample"
        assert entry["availability"] == "available"
        assert entry["scoped_candidate_id"] == "cand_initial_role"
        assert entry["scoped_candidate_db_id"] == candidate.id
        assert entry["backtest_id"] == backtest_id
        assert entry["run_identity"] == run_identity
        assert entry["attempt_identity"] is None
        assert entry["scoped_attempt_identity"] is None
        assert entry["snapshot"]["available"] is True
        assert entry["snapshot"]["identity"]["role"] == "initial_is"
        assert entry["snapshot"]["identity"]["attempt_identity"] is None

        # The selected and final runs each carry their OWN scoped entry, never the
        # initial one. `/smoke` keeps the legacy call shape: no extension is committed
        # for it at all.
        for other, payload in pairs:
            if other.stage == "winner-revalidation":
                assert isinstance(payload, dict)
                assert payload["role"] == "selected_is"
                assert payload["scoped_candidate_id"] == candidate.candidate_id
                assert payload["scoped_attempt_identity"] is not None
                assert payload["backtest_id"] != backtest_id
            elif other.stage == "out-of-sample":
                assert isinstance(payload, dict)
                assert payload["role"] == "final_oos"
                assert payload["stage"] == "out-of-sample"
                assert payload["scoped_candidate_db_id"] == candidate.id
                assert payload["scoped_candidate_id"] == candidate.candidate_id
                assert payload["scoped_attempt_identity"] is not None
                assert payload["backtest_id"] not in (backtest_id, None)
            elif other.stage != "in-sample":
                assert payload is _NOT_PASSED, (other.stage, payload)

        # AND THE PAGE REALLY CARRIES IT. The committed run identity appears nowhere
        # else on a backtest page, so finding it there is evidence the entry was
        # embedded rather than merely passed along.
        pages = _pages_for(reports_root, slug="cand_initial_role", stage="in-sample")
        assert len(pages) == 1, pages
        text = pages[0].read_text(encoding="utf-8")
        assert run_identity in text
        assert "initial_is" in text

    def test_a_legacy_sink_without_the_keyword_still_runs_and_still_reports(
        self, tmp_path: Path
    ) -> None:
        conn = db.connect(":memory:")
        campaign = _make_campaign(conn, campaign_id="camp_legacy_sink")
        strategy = _register_strategy(conn, strategy_id="strat_legacy_sink", magic=970006)
        candidate = _make_candidate_at_compiled(
            conn, campaign=campaign, candidate_id="cand_legacy_sink", strategy=strategy
        )
        reports_root = tmp_path / "reports"
        sink = _LegacySink(reports_root)

        outcome = self._drive_with(
            conn, campaign=campaign, candidate=candidate, strategy=strategy, sink=sink
        )

        # The added parameter may not break a sink that predates it, and it may not
        # cost the initial in-sample stage its page either. The call shape is chosen
        # from THIS signature BEFORE the call, so the extension is simply not
        # forwarded: every stage is reported exactly once, in the legacy shape.
        assert outcome.kind is OutcomeKind.APPROVED
        assert outcome.final_state == CandidateState.APPROVED_FOR_DEMO.value
        assert sink.stages == list(_BACKTEST_REPORT_STAGES), sink.stages
        for stage in _BACKTEST_REPORT_STAGES:
            assert sink.stages.count(stage) == 1, sink.stages
            assert _pages_for(reports_root, slug="cand_legacy_sink", stage=stage), stage

    def test_a_positional_only_role_snapshot_keeps_the_legacy_call_shape(
        self, tmp_path: Path
    ) -> None:
        """The probe reads the KIND of the parameter, not only its NAME.

        A sink whose `role_snapshot` is positional-only refuses `role_snapshot=`
        exactly as a legacy sink does, so the keyword must not be forwarded: every
        stage is reported once, in the legacy shape, and the initial in-sample stage
        keeps its page instead of losing it to a swallowed `TypeError`.
        """
        conn = db.connect(":memory:")
        campaign = _make_campaign(conn, campaign_id="camp_positional_only_sink")
        strategy = _register_strategy(
            conn, strategy_id="strat_positional_only_sink", magic=970008
        )
        candidate = _make_candidate_at_compiled(
            conn,
            campaign=campaign,
            candidate_id="cand_positional_only_sink",
            strategy=strategy,
        )
        reports_root = tmp_path / "reports"
        sink = _PositionalOnlyRoleSink(reports_root)

        # PRECONDITION, read from the signature itself: the parameter really is
        # positional-only, and it really is OPTIONAL. Without the second half the test
        # could pass on a signature that refuses the legacy call for an unrelated
        # reason -- a required third positional argument -- which would be a different
        # contract change and not what this test pins.
        parameter = inspect.signature(sink.emit_backtest).parameters["role_snapshot"]
        assert parameter.kind is inspect.Parameter.POSITIONAL_ONLY, parameter.kind
        assert parameter.default is None, parameter.default

        outcome = self._drive_with(
            conn, campaign=campaign, candidate=candidate, strategy=strategy, sink=sink
        )

        assert outcome.kind is OutcomeKind.APPROVED
        assert outcome.final_state == CandidateState.APPROVED_FOR_DEMO.value
        assert sink.stages == list(_BACKTEST_REPORT_STAGES), sink.stages
        for stage in sink.stages:
            assert sink.stages.count(stage) == 1, sink.stages
            assert _pages_for(
                reports_root, slug="cand_positional_only_sink", stage=stage
            ), stage
        # THE PAYLOAD WAS NOT DELIVERED, positionally or by keyword: the keyword is not
        # forwarded to this sink at all, so the parameter keeps its own default.
        assert sink.role_snapshots == [None] * len(_BACKTEST_REPORT_STAGES), sink.role_snapshots

    def test_a_type_error_raised_inside_a_sink_is_never_retried(
        self, tmp_path: Path
    ) -> None:
        """Accepting the keyword and failing inside the body is a DIFFERENT fact.

        The probe reads the SIGNATURE, so this sink is handed the extension and its own
        `TypeError` -- raised after the call shape was already chosen -- cannot be
        mistaken for a legacy-signature refusal. Nothing retries: each stage is
        recorded exactly once, the drive still reaches `APPROVED_FOR_DEMO`, and the run
        the in-sample stage committed is the run its entry names.
        """
        conn = db.connect(":memory:")
        campaign = _make_campaign(conn, campaign_id="camp_type_error_sink")
        strategy = _register_strategy(
            conn, strategy_id="strat_type_error_sink", magic=970007
        )
        candidate = _make_candidate_at_compiled(
            conn, campaign=campaign, candidate_id="cand_type_error_sink", strategy=strategy
        )
        sink = _TypeErrorInsideSink()

        outcome = self._drive_with(
            conn, campaign=campaign, candidate=candidate, strategy=strategy, sink=sink
        )

        assert outcome.kind is OutcomeKind.APPROVED
        assert outcome.final_state == CandidateState.APPROVED_FOR_DEMO.value
        # ONE CALL PER STAGE. A call-and-retry implementation would have recorded the
        # in-sample stage twice, and the second call could not have carried the same
        # committed entry.
        assert sink.stages == list(_BACKTEST_REPORT_STAGES), sink.stages
        for stage in sink.stages:
            assert sink.stages.count(stage) == 1, sink.stages

        pairs = dict(zip(sink.stages, sink.role_snapshots, strict=True))
        entry = pairs["in-sample"]
        assert isinstance(entry, dict) and entry["role"] == "initial_is"
        selected = pairs["winner-revalidation"]
        assert isinstance(selected, dict) and selected["role"] == "selected_is"
        final = pairs["out-of-sample"]
        assert isinstance(final, dict) and final["role"] == "final_oos"
        assert pairs["smoke"] is None

        # THE EVIDENCE IS UNCHANGED by the sink failing: the committed in-sample run is
        # still bound to this candidate, and it is the run the entry names.
        committed = conn.execute(
            "SELECT b.run_hash FROM candidate_backtests c JOIN backtests b ON b.id=c.backtest_id "
            "WHERE c.candidate_id=? AND c.stage='in-sample'",
            (candidate.id,),
        ).fetchone()
        assert committed is not None
        assert entry["run_identity"] == committed[0]


class _TypeErrorInsideSink:
    """A sink that ACCEPTS `role_snapshot` and then raises `TypeError` from its body.

    The call-shape decision must be a SIGNATURE read, never a call-and-retry: a
    `TypeError` raised after the keyword was accepted is indistinguishable from the one
    a legacy signature raises, so a retry would either emit the stage twice or lose the
    page the first call had already written. This sink is what makes the distinction
    observable -- every stage recorded exactly once, and no repeated call.
    """

    def __init__(self) -> None:
        self.stages: list[str] = []
        self.role_snapshots: list[object] = []

    def emit_backtest(self, report, identity, *, trial_count=None, role_snapshot=None):
        self.stages.append(identity.stage)
        self.role_snapshots.append(role_snapshot)
        raise TypeError("this sink accepts the keyword and refuses inside its body")

    def __getattr__(self, name: str):
        if not name.startswith("emit_"):
            raise AttributeError(name)

        def explode(*_args: object, **_kwargs: object) -> object:
            raise TypeError("this sink accepts the keyword and refuses inside its body")

        return explode


class TestSelectedIsPostcommitReports:
    """The selected page describes exactly one committed native-attempt association."""

    def test_selected_page_uses_held_report_and_reopened_snapshot_without_replay_emission(
        self, tmp_path: Path, monkeypatch,
    ) -> None:
        import json
        import re

        from rtb.orchestrator import driver
        from rtb.storage import final_results_report
        from tests.test_backtest_snapshot_selected_final import _drive

        database = tmp_path / "selected-page.db"
        connection = db.connect(database)
        reports_root = tmp_path / "reports"
        original_ingest = driver.ingest_report
        original_selected = driver._selected_revalidation_backtest_id
        ingestions = []
        selected_calls = []
        presentations = []

        def ingest(connection, report, binding, **kwargs):
            result = original_ingest(connection, report, binding, **kwargs)
            stage = kwargs.get("candidate_stage")
            if stage is not None and stage.stage == "winner-revalidation":
                ingestions.append((report, result, stage))
            return result

        def selected(connection, **kwargs):
            selected_calls.append(dict(kwargs))
            return original_selected(connection, **kwargs)

        class CommittedWriter(TappedReportWriter):
            def emit_backtest(self, report, identity, **kwargs):
                if identity.stage == "winner-revalidation":
                    held_report, ingested, stage = ingestions[-1]
                    assert report is held_report
                    assert not connection.in_transaction
                    entry = kwargs["role_snapshot"]
                    assert entry["backtest_id"] == ingested.backtest_id
                    assert entry["run_identity"] == ingested.run_hash
                    assert entry["role"] == "selected_is"
                    assert entry["availability"] == "available"
                    assert entry["attempt_identity"] == entry["scoped_attempt_identity"]
                    assert identity.window_from == driver._parse_date(
                        stage.evaluation_from_utc
                    ).isoformat()
                    assert identity.window_to == driver._parse_date(
                        stage.evaluation_to_utc
                    ).isoformat()
                    assert connection.execute(
                        "SELECT backtest_id FROM candidate_backtests "
                        "WHERE candidate_id=? AND stage='winner-revalidation'",
                        (stage.candidate_id,),
                    ).fetchone() == (ingested.backtest_id,)
                    presentations.append(entry)
                return super().emit_backtest(report, identity, **kwargs)

        monkeypatch.setattr(driver, "ingest_report", ingest)
        monkeypatch.setattr(driver, "_selected_revalidation_backtest_id", selected)
        try:
            sink = CommittedWriter(reports_root)
            drive = _drive(
                connection, name="selected_page", jobs_root=tmp_path / "jobs", sink=sink,
            )
            assert drive.outcome.kind is OutcomeKind.APPROVED
            assert len(presentations) == len(selected_calls) == 1
            entry = presentations[0]
            pages = _pages_for(
                reports_root, slug=drive.candidate.candidate_id, stage="winner-revalidation"
            )
            assert len(pages) == 1
            page = pages[0]
            match = re.search(
                r'<script\b[^>]*\bid=["\']report-data["\'][^>]*>(.*?)</script>',
                page.read_text(encoding="utf-8"), re.S,
            )
            assert match is not None
            payload = json.loads(match.group(1))
            assert payload["role_snapshot"]["entry"] == entry

            # Deleting only this test-owned output cannot authorize regeneration
            # or another native call. Retained bytes already support a replay.
            page.unlink()
            drive.funnel.work_paths["winner-revalidation"].unlink()
            native_calls = tuple(drive.funnel.calls)
            result = original_selected(connection, **selected_calls[0])
            assert result == (entry["backtest_id"], entry["attempt_identity"])
            assert tuple(drive.funnel.calls) == native_calls
            assert presentations == [entry]
            assert not page.exists()
            candidate = drive.candidate
        finally:
            connection.close()

        reopened = db.connect(database)
        try:
            block = final_results_report.role_snapshots(
                reopened, candidate_db_id=candidate.id,
                candidate_public_id=candidate.candidate_id,
            )
            selected_entry = next(item for item in block["roles"] if item["role"] == "selected_is")
            assert selected_entry == entry
        finally:
            reopened.close()

    def _assert_selected_sink(self, tmp_path: Path, sink: object) -> None:
        from tests.test_backtest_snapshot_selected_final import _drive

        connection = db.connect(":memory:")
        try:
            drive = _drive(
                connection, name="selected_sink", jobs_root=tmp_path / "jobs", sink=sink,
            )
            assert drive.outcome.kind is OutcomeKind.APPROVED
            assert sink.stages.count("winner-revalidation") == 1
            assert [call.stage for call in drive.funnel.calls].count("winner-revalidation") == 1
            committed = connection.execute(
                "SELECT b.run_hash FROM candidate_backtests c "
                "JOIN backtests b ON b.id=c.backtest_id "
                "WHERE c.candidate_id=? AND c.stage='winner-revalidation'",
                (drive.candidate.id,),
            ).fetchone()
            assert committed is not None
            if isinstance(sink, _TypeErrorInsideSink):
                position = sink.stages.index("winner-revalidation")
                entry = sink.role_snapshots[position]
                assert entry["role"] == "selected_is"
                assert entry["run_identity"] == committed[0]
            else:
                assert _pages_for(
                    tmp_path / "reports", slug=drive.candidate.candidate_id,
                    stage="winner-revalidation",
                )
        finally:
            connection.close()

    def test_selected_legacy_sink_still_emits_once(self, tmp_path: Path) -> None:
        self._assert_selected_sink(tmp_path, _LegacySink(tmp_path / "reports"))

    def test_selected_positional_only_sink_still_emits_once(self, tmp_path: Path) -> None:
        self._assert_selected_sink(tmp_path, _PositionalOnlyRoleSink(tmp_path / "reports"))

    def test_selected_sink_body_type_error_is_not_retried(self, tmp_path: Path) -> None:
        self._assert_selected_sink(tmp_path, _TypeErrorInsideSink())


class TestFinalOosPostcommitReports:
    """The final OOS page describes exactly one committed native-attempt association.

    The profile-bound emission used to run BEFORE `_persist_profiled_final_oos_
    projection()`, so an operator page could exist for a run whose projection had not
    been committed -- or had rolled back. It now runs from the owning commit, carrying
    the already-held report, the exact committed `IngestResult`, the authenticated
    final attempt and the OBSERVED receipt window, and it never re-parses, re-ingests,
    re-derives or spends another look. These tests assert the presentation itself, and
    the sink-compatibility contract every other stage already has.

    The primary replay proof is the CALLER one, in
    `test_final_oos_page_uses_the_held_report_and_the_committed_evidence`: after the
    database is closed and reopened and both TEST-owned presentation artifacts are
    deleted, the ACTUAL driver caller that owns the persisted-final arm
    (`driver._step_optimized`) is invoked with the drive's own campaign, binding,
    artifacts, configs, usage, approved target and effective parameters, plus a
    configured report sink. It must return the SAME persisted final OOS backtest, and
    the arm is witnessed by the guard ONLY that arm calls
    (`_require_profiled_final_oos_binding`, spied). It is neither a producer
    substitute (the driver's final OOS producer is replaced by a raising guard) nor a
    completed-state short circuit (the arm is chosen by the committed
    `(candidate, "out-of-sample")` association, and the candidate is never
    re-transitioned or state-forged). The narrower direct-producer replay is kept
    beside it as a second observation, not as the primary proof.
    """

    def test_final_oos_page_uses_the_held_report_and_the_committed_evidence(
        self, tmp_path: Path, monkeypatch,
    ) -> None:
        import json
        import re

        from rtb.orchestrator import driver
        from rtb.storage import final_results_report
        from rtb.storage.evidence import FinalOosRepository, ProfessionalAttemptRepository
        from rtb.tester.receipt import TesterExecutionReceipt
        from tests.test_backtest_snapshot_selected_final import _drive

        database = tmp_path / "final-oos-page.db"
        connection = db.connect(database)
        reports_root = tmp_path / "reports"
        original_ingest = driver.ingest_report
        original_persist = driver._persist_profiled_final_oos_projection
        ingestions: list[object] = []
        persistions: list[object] = []
        presentations: list[object] = []

        def ingest(connection, report, binding, **kwargs):
            result = original_ingest(connection, report, binding, **kwargs)
            stage = kwargs.get("candidate_stage")
            if stage is not None and stage.stage == "out-of-sample":
                ingestions.append((report, result, stage))
            return result

        def persist(connection, **kwargs):
            result = original_persist(connection, **kwargs)
            persistions.append(result)
            return result

        class CommittedWriter(TappedReportWriter):
            def emit_backtest(self, report, identity, **kwargs):
                if identity.stage == "out-of-sample":
                    # THE OWNING COMMIT IS ALREADY DURABLE, and this is the very report
                    # that transaction ingested -- never a presentation re-parse.
                    assert not connection.in_transaction
                    held_report, ingested, stage = ingestions[-1]
                    assert report is held_report
                    campaign_db_id = connection.execute(
                        "SELECT campaign_id FROM candidates WHERE id=?",
                        (stage.candidate_id,),
                    ).fetchone()[0]
                    attempt = FinalOosRepository(connection).active_attempt(
                        campaign_id=campaign_db_id, candidate_id=stage.candidate_id
                    )
                    authenticated = ProfessionalAttemptRepository(
                        connection
                    ).require_passing_attempt(
                        attempt_id=attempt.attempt_id, candidate_id=stage.candidate_id,
                        stage=FinalOosRepository.STAGE,
                    )
                    receipt = TesterExecutionReceipt.from_json(
                        authenticated.receipt_json or ""
                    )
                    observed = receipt.post_run_evidence
                    assert observed is not None
                    entry = kwargs["role_snapshot"]
                    assert entry["role"] == "final_oos"
                    assert entry["stage"] == "out-of-sample"
                    assert entry["availability"] == "available"
                    assert entry["scoped_candidate_db_id"] == stage.candidate_id
                    assert entry["backtest_id"] == ingested.backtest_id
                    assert entry["run_identity"] == ingested.run_hash
                    assert entry["attempt_identity"] == attempt.attempt_id
                    assert entry["attempt_identity"] == entry["scoped_attempt_identity"]
                    # THE OBSERVED WINDOW, read from the authenticated receipt rather
                    # than assumed from the campaign's declared bounds.
                    assert identity.window_from == driver._parse_date(
                        observed.actual_window_from_utc
                    ).isoformat()
                    assert identity.window_to == driver._parse_date(
                        observed.actual_window_to_utc
                    ).isoformat()
                    assert connection.execute(
                        "SELECT backtest_id FROM candidate_backtests "
                        "WHERE candidate_id=? AND stage='out-of-sample'",
                        (stage.candidate_id,),
                    ).fetchone() == (ingested.backtest_id,)
                    assert connection.execute(
                        "SELECT COUNT(*) FROM oos_results WHERE backtest_id=?",
                        (ingested.backtest_id,),
                    ).fetchone() == (1,)
                    presentations.append(entry)
                return super().emit_backtest(report, identity, **kwargs)

        monkeypatch.setattr(driver, "ingest_report", ingest)
        monkeypatch.setattr(driver, "_persist_profiled_final_oos_projection", persist)
        try:
            sink = CommittedWriter(reports_root)
            drive = _drive(
                connection, name="final_page", jobs_root=tmp_path / "jobs", sink=sink,
            )
            assert drive.outcome.kind is OutcomeKind.APPROVED
            assert len(presentations) == len(ingestions) == len(persistions) == 1
            entry = presentations[0]
            # The INT ABI is preserved: ONE int backtest id, and it is the one the
            # page names.
            assert type(persistions[0]) is int
            assert persistions == [entry["backtest_id"]]
            pages = _pages_for(
                reports_root, slug=drive.candidate.candidate_id, stage="out-of-sample"
            )
            assert len(pages) == 1
            page = pages[0]
            match = re.search(
                r'<script\b[^>]*\bid=["\']report-data["\'][^>]*>(.*?)</script>',
                page.read_text(encoding="utf-8"), re.S,
            )
            assert match is not None
            payload = json.loads(match.group(1))
            assert payload["role_snapshot"]["entry"] == entry

            # THE CALLER REPLAY -- the proof this intervention exists for. Both
            # TEST-owned presentation artifacts are deleted first, the database is
            # closed and REOPENED, and the ACTUAL driver caller that owns the
            # persisted-final branch (`_step_optimized`) is then invoked on that
            # reopened connection with the SAME campaign, candidate, binding,
            # artifacts, configs and usage the drive itself used, WITH a report sink
            # configured. It must return the SAME persisted final OOS backtest.
            #
            # Why it is neither a producer substitute nor a completed-state short
            # circuit: the arm is selected by the candidate's COMMITTED
            # `(candidate, "out-of-sample")` association -- never by the candidate's
            # terminal state -- and the guard that ONLY that arm calls
            # (`_require_profiled_final_oos_binding`) is spied to witness it. The
            # driver's own final OOS producer is replaced by a raising guard, so a real
            # producer dispatch would FAIL this test instead of passing it.
            #
            # The retained-replay mechanism this mirrors is
            # `test_a_boundary_that_publishes_nothing_recovers_both_roles_from_their_report`,
            # which deletes every `report.htm` and re-invokes
            # `driver._selected_revalidation_backtest_id(...)` for the selected role.
            raw_report_path = drive.funnel.work_paths["final-oos"]
            page.unlink()
            raw_report_path.unlink()
            native_calls = tuple(drive.funnel.calls)
            candidate = drive.candidate
            parameters = json.loads(connection.execute(
                "SELECT selected_parameters_json FROM funnel_calibration_results "
                "WHERE candidate_id=?",
                (candidate.id,),
            ).fetchone()[0])
        finally:
            connection.close()

        def _table_counts(connection: sqlite3.Connection) -> dict[str, int]:
            """Row counts of the tables a persisted replay must not add to."""

            return {
                table: int(
                    connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
                )
                for table in (
                    "backtests", "deals", "candidate_backtests", "oos_results",
                    "backtest_snapshots", "professional_stage_attempts",
                    "funnel_calibration_results", "transition_log",
                )
            }

        reopened = db.connect(database)
        try:
            import dataclasses

            from rtb.storage.backtest_snapshots import snapshot_identity_rows
            from rtb.storage.campaigns import (
                CandidateBacktestRepository,
                CandidateRepository,
            )
            from tests.test_backtest_snapshot_selected_final import _binding
            from tests.test_orchestrator_integration import (
                _SAFE_USAGE as _drive_usage,
            )
            from tests.test_orchestrator_integration import (
                _approved_target as _drive_approved_target,
            )

            retained_before = snapshot_identity_rows(reopened, entry["backtest_id"])
            assert not page.exists() and not raw_report_path.exists()
            # FIXTURE VALIDITY, read back from the reopened database instead of assumed.
            # The caller reads the candidate's CURRENT effective parameters and
            # rebuilds the walk-forward provenance digest from them, so those
            # parameters must be the ones the pre-OOS robustness was measured with --
            # which the sensitivity aggregate's own base params, written by that same
            # measurement, must show. If that ever stops holding, this test reports the
            # fixture gap instead of an obscure provenance refusal.
            current = CandidateRepository(reopened).get(candidate.candidate_id)
            assert reopened.execute(
                "SELECT state FROM campaigns WHERE id=?", (drive.campaign.id,)
            ).fetchone() == ("ACTIVE",)
            assert CandidateBacktestRepository(reopened).get(
                current.id, "out-of-sample"
            ) == entry["backtest_id"]
            assert reopened.execute(
                "SELECT backtest_id FROM oos_results WHERE campaign_id=?",
                (drive.campaign.id,),
            ).fetchone() == (entry["backtest_id"],)
            effective_params = driver._resolve_effective_params(reopened, current)
            sensitivity_base = reopened.execute(
                "SELECT base_params_json FROM sensitivity_results WHERE candidate_id=?",
                (current.id,),
            ).fetchone()
            assert sensitivity_base is not None
            assert json.loads(sensitivity_base[0]) == effective_params
            # The approved target must be the one the drive itself was given, or the
            # provenance digest the caller recomputes would differ from the stored one.
            approved = _drive_approved_target()
            local_approved = _approved_target()
            assert (
                approved.terminal_id, approved.path, approved.mode, approved.research_prefix
            ) == (
                local_approved.terminal_id, local_approved.path, local_approved.mode,
                local_approved.research_prefix,
            )

            binding_guard_calls: list[int] = []
            final_producer_calls: list[int] = []
            revalidation_producer_calls: list[int] = []
            forbidden_parse_calls: list[str] = []
            forbidden_dispatch_calls: list[str] = []
            replay_emissions: list[str] = []
            original_binding_guard = driver._require_profiled_final_oos_binding

            def _spy_binding_guard(connection, *, campaign, candidate, binding):
                binding_guard_calls.append(1)
                return original_binding_guard(
                    connection, campaign=campaign, candidate=candidate, binding=binding
                )

            def _forbidden_parse(path):
                forbidden_parse_calls.append(str(path))
                raise AssertionError("a persisted replay must not parse a native report")

            def _forbidden_dispatch(*args, **kwargs):
                forbidden_dispatch_calls.append("run_backtest_fn")
                raise AssertionError("a persisted replay must not dispatch a backtest")

            def _forbidden_final_producer(**kwargs):
                final_producer_calls.append(1)
                raise AssertionError(
                    "the persisted-final arm must not invoke the final OOS producer"
                )

            def _counting_revalidation(**kwargs):
                revalidation_producer_calls.append(1)
                return drive.deps.revalidation_producer_fn(**kwargs)

            class _ReplaySink:
                """A configured sink a persisted replay must never reach."""

                def emit_backtest(self, report, identity, **kwargs):
                    replay_emissions.append(identity.stage)
                    raise AssertionError("a persisted replay must not emit a page")

            monkeypatch.setattr(
                driver, "_require_profiled_final_oos_binding", _spy_binding_guard
            )
            rows_before = _table_counts(reopened)
            # A filesystem-level guard that covers EVERY emitter, not only the backtest
            # one: the candidate's report directory must gain no page at all.
            pages_before = sorted(
                item.name for item in (reports_root / candidate.candidate_id).glob("*.html")
            )
            replayed_backtest_id = driver._step_optimized(
                reopened,
                approved=approved,
                campaign=drive.campaign,
                candidate=current,
                binding=_binding(drive.artifacts, drive.strategy),
                params=effective_params,
                artifacts=drive.artifacts,
                configs=drive.configs,
                usage=_drive_usage,
                now_fn=_now_fn_factory(),
                deps=dataclasses.replace(
                    drive.deps,
                    parse_report_fn=_forbidden_parse,
                    run_backtest_fn=_forbidden_dispatch,
                    final_oos_fn=_forbidden_final_producer,
                    revalidation_producer_fn=_counting_revalidation,
                    report_sink=_ReplaySink(),
                ),
                oos_spend_confirmed=True,
            )
            # THE PERSISTED-FINAL ARM, witnessed by the guard only that arm calls,
            # returned the SAME persisted final OOS backtest as a plain int.
            assert binding_guard_calls == [1]
            assert type(replayed_backtest_id) is int
            assert replayed_backtest_id == entry["backtest_id"]
            # ZERO new native work, native parse, producer dispatch, ingestion,
            # persistence or emission.
            assert forbidden_parse_calls == [] and forbidden_dispatch_calls == []
            assert final_producer_calls == []
            assert tuple(drive.funnel.calls) == native_calls
            assert revalidation_producer_calls == [1]
            assert len(ingestions) == 1 and len(persistions) == 1
            assert replay_emissions == []
            assert sorted(
                item.name for item in (reports_root / candidate.candidate_id).glob("*.html")
            ) == pages_before
            assert presentations == [entry]
            assert _pages_for(
                reports_root, slug=candidate.candidate_id, stage="out-of-sample"
            ) == []
            assert not page.exists() and not raw_report_path.exists()
            # NOTHING durable changed, and the committed evidence still reads back.
            assert _table_counts(reopened) == rows_before
            assert snapshot_identity_rows(reopened, entry["backtest_id"]) == retained_before
            assert reopened.execute(
                "SELECT state FROM campaigns WHERE id=?", (drive.campaign.id,)
            ).fetchone() == ("ACTIVE",)

            # The NARROWER retained producer replay is kept beside the caller proof: the
            # driver's own final OOS producer re-authenticates the stored receipt and
            # answers from the database (its committed-attempt branch) without dispatch.
            # It is deliberately NOT the primary proof -- it never touches the
            # orchestration the caller proof exercises.
            replayed = drive.deps.final_oos_fn(
                conn=reopened,
                approved=_approved_target(),
                campaign=drive.campaign,
                candidate=candidate,
                artifacts=drive.artifacts,
                parameters=parameters,
                now_fn=_now_fn_factory(),
                capture_fresh_report_fn=None,
            )
            # ZERO new native work and ZERO new ingestion, and the replayed measurement
            # is the one this candidate committed.
            assert tuple(drive.funnel.calls) == native_calls
            assert len(ingestions) == 1
            held_report = ingestions[0][0]
            assert replayed.metrics.total_trades == held_report.metrics.total_trades
            assert replayed.metrics.total_net_profit == held_report.metrics.total_net_profit
            assert len(replayed.deals) == len(held_report.deals)
            # NOTHING was re-emitted: no second presentation, no regenerated page, and
            # the report file is still gone.
            assert presentations == [entry]
            assert _pages_for(
                reports_root, slug=candidate.candidate_id, stage="out-of-sample"
            ) == []
            assert not page.exists() and not raw_report_path.exists()
            # The original evidence bindings are intact.
            assert snapshot_identity_rows(reopened, entry["backtest_id"]) == retained_before
            block = final_results_report.role_snapshots(
                reopened, candidate_db_id=candidate.id,
                candidate_public_id=candidate.candidate_id,
            )
            final_entry = next(
                item for item in block["roles"] if item["role"] == "final_oos"
            )
            assert final_entry == entry
        finally:
            reopened.close()

    def test_the_final_page_declares_the_observed_receipt_window(self, tmp_path: Path) -> None:
        """Declared and measured are two different facts.

        The emission binding is built from the receipt's OWN post-run evidence, so a run
        whose executed window differs from the campaign's declared OOS span is reported
        over what it actually measured. The persisted association keeps its migration-025
        shape untouched; only the page's window travels.
        """
        from rtb.orchestrator import driver
        from rtb.storage.ingest import CandidateStageBinding, IngestResult

        connection = db.connect(":memory:")
        try:
            campaign = _make_campaign(connection, campaign_id="camp_final_window")
            strategy = _register_strategy(
                connection, strategy_id="strat_final_window", magic=970009
            )
            candidate = _make_candidate_at_compiled(
                connection, campaign=campaign, candidate_id="cand_final_window",
                strategy=strategy,
            )
            sink = TappedReportWriter(tmp_path / "reports")
            driver._emit_committed_final_oos_report(
                _make_profitable_report(n_trades=10),
                IngestResult(41, False, "run"),
                "attempt",
                CandidateStageBinding(
                    candidate_id=candidate.id,
                    stage="out-of-sample",
                    recorded_at_utc="2020-03-01T00:00:00Z",
                    evaluation_from_utc="2021-06-15T00:00:00Z",
                    evaluation_to_utc="2021-12-20T00:00:00Z",
                ),
                deps=_TesterDeps(report_sink=sink),
                conn=connection,
                campaign=campaign,
                candidate=candidate,
                artifacts=_artifacts(),
            )
            identity = sink.backtest_identities[-1]
            assert identity.stage == "out-of-sample"
            assert identity.window_from == "2021-06-15"
            assert identity.window_to == "2021-12-20"
            # The campaign's own declared OOS span is a DIFFERENT range.
            assert campaign.oos_start_utc.startswith("2021-06-01")
            assert identity.window_from != campaign.oos_start_utc[:10]
            # The committed scope has no final association here, so the entry is
            # REFUSED rather than substituted: the page keeps the legacy call shape and
            # states the extension's absence instead of receiving another role's row.
            assert sink.backtest_role_snapshots[-1] is _NOT_PASSED
        finally:
            connection.close()

    def test_final_without_sink_skips_the_optional_projection(
        self, tmp_path: Path, monkeypatch,
    ) -> None:
        """No sink means NO final-OOS presentation work at all."""
        from rtb.orchestrator import driver
        from tests.test_backtest_snapshot_selected_final import _drive

        reads: list[object] = []

        def unexpected(*args, **kwargs):
            reads.append((args, kwargs))
            raise AssertionError("no sink must not request final-OOS presentation")

        monkeypatch.setattr(driver, "_committed_final_oos_role_snapshot", unexpected)
        monkeypatch.setattr(driver, "_emit_committed_final_oos_report", unexpected)
        connection = db.connect(":memory:")
        try:
            drive = _drive(connection, name="final_no_sink", jobs_root=tmp_path / "jobs")
            assert drive.outcome.kind is OutcomeKind.APPROVED
            assert not reads
            # The retained evidence itself is unaffected by the seam's OFF default.
            assert connection.execute(
                "SELECT COUNT(*) FROM backtest_snapshots WHERE role='final_oos'"
            ).fetchone() == (1,)
        finally:
            connection.close()

    def _assert_final_sink(self, tmp_path: Path, sink: object) -> None:
        from tests.test_backtest_snapshot_selected_final import _drive

        connection = db.connect(":memory:")
        try:
            drive = _drive(
                connection, name="final_sink", jobs_root=tmp_path / "jobs", sink=sink,
            )
            assert drive.outcome.kind is OutcomeKind.APPROVED
            assert sink.stages.count("out-of-sample") == 1
            assert [call.stage for call in drive.funnel.calls].count("final-oos") == 1
            committed = connection.execute(
                "SELECT b.run_hash FROM candidate_backtests c "
                "JOIN backtests b ON b.id=c.backtest_id "
                "WHERE c.candidate_id=? AND c.stage='out-of-sample'",
                (drive.candidate.id,),
            ).fetchone()
            assert committed is not None
            if isinstance(sink, _TypeErrorInsideSink):
                position = sink.stages.index("out-of-sample")
                entry = sink.role_snapshots[position]
                assert entry["role"] == "final_oos"
                assert entry["run_identity"] == committed[0]
            else:
                assert _pages_for(
                    tmp_path / "reports", slug=drive.candidate.candidate_id,
                    stage="out-of-sample",
                )
        finally:
            connection.close()

    def test_final_legacy_sink_still_emits_once(self, tmp_path: Path) -> None:
        self._assert_final_sink(tmp_path, _LegacySink(tmp_path / "reports"))

    def test_final_positional_only_sink_still_emits_once(self, tmp_path: Path) -> None:
        self._assert_final_sink(tmp_path, _PositionalOnlyRoleSink(tmp_path / "reports"))

    def test_final_sink_body_type_error_is_not_retried(self, tmp_path: Path) -> None:
        self._assert_final_sink(tmp_path, _TypeErrorInsideSink())


def _assert_optional_profile_grid(tmp_path, monkeypatch, *, binder_failure):
    """Real synthetic funnel receipts and aggregate writer; only the binder can fail."""
    from rtb.orchestrator import profile_evidence_binding

    summaries = []
    binding_calls = []
    real_bind = profile_evidence_binding.bind_staged_profile_evidence

    def bind(*args, **kwargs):
        binding_calls.append(kwargs['result'])
        if binder_failure:
            raise ValueError('synthetic optional profile binding refusal')
        return real_bind(*args, **kwargs)

    class Sink(TappedReportWriter):
        def emit_grid(self, summary):
            summaries.append(summary)
            return super().emit_grid(summary)

    monkeypatch.setattr(profile_evidence_binding, 'bind_staged_profile_evidence', bind)
    conn = db.connect(':memory:')
    try:
        campaign = _make_campaign(conn, campaign_id='camp_optional_profile_grid')
        strategy = _register_strategy(conn, strategy_id='strat_optional_profile_grid', magic=970002)
        candidate = _make_candidate_at_compiled(
            conn, campaign=campaign, candidate_id='cand_optional_profile_grid', strategy=strategy,
        )
        sink = Sink(tmp_path / 'reports')
        fake = _happy_fake()
        configs, artifacts = _configs(), _artifacts()
        deps, _ = _authenticated_deps(
            conn, campaign=campaign, candidate=candidate, artifacts=artifacts, configs=configs,
            base=_TesterDeps(run_backtest_fn=fake.run_backtest_fn,
                            parse_report_fn=fake.parse_report_fn, report_sink=sink),
        )
        outcome = run_candidate_pipeline(
            conn, approved=_approved_target(), campaign=campaign, candidate=candidate,
            strategy=strategy, artifacts=artifacts, configs=configs, usage=_SAFE_USAGE,
            now_fn=_now_fn_factory(), tick_pin_terminal_dir=_DECLARED_TICK_SOURCE,
            deps=deps, retry_policy=RetryPolicy(), oos_spend_confirmed=True,
        )
        assert outcome.kind is OutcomeKind.APPROVED
        assert len(binding_calls) == 1
        assert len(summaries) == 1
        summary = summaries[0]
        assert summary.identity.stage == 'optimization'
        assert summary.points
        metrics = _optimization_probe_report().metrics
        assert all(point.net_profit == metrics.total_net_profit for point in summary.points)
        assert all(point.trade_count == metrics.total_trades for point in summary.points)
        assert sum(point.selected for point in summary.points) == 1
        if binder_failure:
            assert summary.profile_evidence_json is None
        assert len(list(sink.root.rglob('optimization-*.html'))) == 1
        # Optional fallback must not turn failed native reconstruction into a grid.
        from dataclasses import replace
        from unittest import TestCase

        from rtb.orchestrator import driver

        invalid = replace(binding_calls[0], plan_sha256='0' * 64)
        with TestCase().assertRaisesRegex(ValueError, 'plan identity'):
            driver.reconstruct_funnel_selection(conn, candidate.id, invalid)
        before = conn.total_changes
        with TestCase().assertLogs('rtb.orchestrator.driver', level='ERROR'):
            driver._emit_staged_optimization_grid(
                conn, deps, invalid, campaign=campaign, candidate=candidate, artifacts=artifacts,
            )
        assert conn.total_changes == before
        assert len(binding_calls) == 1
        assert len(summaries) == 1
        assert len(list(sink.root.rglob('optimization-*.html'))) == 1
    finally:
        conn.close()


def test_optional_profile_binder_failure_preserves_authentic_grid(tmp_path, monkeypatch):
    _assert_optional_profile_grid(tmp_path, monkeypatch, binder_failure=True)


def test_optional_profile_real_binder_control_emits_one_grid(tmp_path, monkeypatch):
    _assert_optional_profile_grid(tmp_path, monkeypatch, binder_failure=False)
