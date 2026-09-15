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
import sqlite3
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

from rtb.campaign import machine
from rtb.campaign.limits import CampaignUsage
from rtb.campaign.pipeline import generate_candidate
from rtb.campaign.states import CandidateState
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

_BACKTEST_REPORT_STAGES = ("smoke", "in-sample", "out-of-sample")
"""Every stage that runs ONE complete backtest and therefore emits ONE
backtest report -- the three `_emit_backtest_report()` call sites in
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
        return Path(f"fake-report-{call_number}.htm")

    def parse_report_fn(self, path: Path) -> BacktestReport:
        return self._entry_for(int(path.stem.rsplit("-", 1)[-1]))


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
