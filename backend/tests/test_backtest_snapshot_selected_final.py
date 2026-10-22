"""The ACTUAL selected/revalidated IS and final OOS drives retain their OWN evidence.

These tests run the production `rtb.orchestrator.driver` through the production
funnel producers (`build_revalidation_producer` / `build_final_oos_producer`) and
the real ingestion seams, faking only the MT5 boundary -- and that fake publishes
the exact native bytes its own receipt attests, through the same fresh-only capture
hook the real `OwnedMt5ProfessionalBoundary` uses. A double that attested a
placeholder could not be honest here: the extension refuses bytes that do not match
the receipt, do not name the attempt, or do not parse to the report being ingested,
which is the rule these tests exist to keep.

Exercised end to end: fresh publication, retention inside the ingestion
transaction, a committed replay that reuses the retained extension with the report
file DELETED, a boundary that publishes nothing (the surviving-file recovery path),
an accepted SECOND shortlist position, and the real GET route after a close/reopen.
Asserted separately is the refusal direction: a fresh report that is absent,
replaced or foreign stops the drive before any extension exists and before the
campaign's one out-of-sample look is spent. Absence and context are then kept apart:
no bytes at all stays extension-free, with or without the reservation/post-run fields
in the receipt, while bytes that DO exist still require that context.
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
import re
import sqlite3
import tempfile
from datetime import date, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from rtb.api.app import create_app
from rtb.api.deps import ApiSettings
from rtb.backtest_snapshot_contract import RunContext, RunRole
from rtb.campaign.states import CandidateState
from rtb.causality import CausalObservation, StrategyCausalityMetadata
from rtb.native_report import parse_report_bytes
from rtb.orchestrator import driver
from rtb.orchestrator.errors import InputBindingError
from rtb.orchestrator.models import OutcomeKind
from rtb.orchestrator.producers import (
    ProfessionalBoundaryExecution,
    _report_from_payload,
    _report_payload,
    build_final_oos_producer,
    build_revalidation_producer,
    professional_attempt_report_path,
)
from rtb.owned_process import (
    OwnedProcessMetadata,
    owned_artifact_composite_sha256,
    seal_post_run_artifacts,
    snapshot_spawn_origin,
)
from rtb.robustness.errors import DegradedInputError
from rtb.storage import db
from rtb.storage import final_results_report as report_projection
from rtb.storage.backtest_snapshot_service import (
    FreshProfessionalReportCapture,
    SnapshotEvidenceError,
    read_native_report_bytes,
    verify_retained_report_bytes,
)
from rtb.storage.backtest_snapshots import (
    SnapshotAssociation,
    absent_summary_payload,
    snapshot_identity_rows,
    snapshot_projection,
)
from rtb.storage.campaigns import CandidateBacktestRepository, CandidateRepository
from rtb.storage.errors import StorageError
from rtb.storage.evidence import FinalOosRepository, ProfessionalAttemptRepository
from rtb.storage.funnel import FunnelCalibrationRepository
from rtb.storage.ingest import (
    CandidateStageBinding,
    IngestResult,
    StrategyBinding,
    ingest_report,
    run_hash,
)
from rtb.tester.receipt import (
    DatasetAttestation,
    EffectiveTesterConfiguration,
    PostRunEvidence,
)
from rtb.tester.receipt import TesterExecutionReceipt as ExecutionReceipt
from rtb.tester.report import BacktestMetrics, BacktestReport, TesterDeal
from tests.funnel_test_support import SyntheticFunnel
from tests.test_backtest_snapshot import render_native_report
from tests.test_orchestrator_driver import (
    FakeTester,
    _make_profitable_report,
)
from tests.test_orchestrator_integration import (
    _artifacts,
    _authenticated_deps,
    _bind_professional_profile,
    _configs,
    _make_campaign,
    _make_candidate_at_smoke_test_passed,
    _register_strategy,
    _run,
)

_ATTEMPT_INPUT = "InpAttestationAttemptId="
_SELECTED = "winner-revalidation"
_FINAL = "final-oos"
_OUT_OF_SAMPLE = "out-of-sample"
_IN_SAMPLE = "in-sample"
# The declared stamp every captured artifact is written under. Fixed so a consumer can
# re-emit through the same real writer and compare the two payloads; it is the same
# declared time the reporting boundary already uses for its fixtures.
_CAPTURE_CLOCK = datetime(2026, 8, 3, 12, 0, 0)


@pytest.fixture
def conn() -> sqlite3.Connection:
    connection = db.connect(":memory:")
    try:
        yield connection
    finally:
        connection.close()


def _with_attempt_marker(raw: bytes, attempt_id: str) -> bytes:
    """Insert one `Inputs:` cell naming `attempt_id`, as the kernel's own row does."""
    text = raw.decode("utf-16")
    row = "<tr><td>Inputs:</td><td>" + _ATTEMPT_INPUT + attempt_id + "</td></tr>"
    amended = re.sub(
        r"(<table[^>]*>)", lambda match: match[1] + row, text, count=1, flags=re.I
    )
    return amended.encode("utf-16")


class _PublishingFunnel(SyntheticFunnel):
    """A synthetic MT5 boundary whose receipt attests the bytes it reports.

    `SyntheticFunnel` seals a placeholder report file, so its receipt binds bytes no
    native parse can describe. This subclass keeps the whole authenticated receipt
    contract (`snapshot_spawn_origin` -> `seal_post_run_artifacts` ->
    `TesterExecutionReceipt.create`) and changes exactly one thing: the sealed file
    holds the FAITHFUL native rendering of the report this execution reports, so
    `sha256(raw) == receipt.report_sha256` and `parse_report_bytes(raw) == report`
    are true rather than assumed.

    It also publishes, which is the behaviour under test: the bytes its own dispatch
    produced are written to the program-owned path AND handed to the caller's
    fresh-only capture. `publishes=False` models a boundary that reports no raw
    bytes at all -- the shape the surviving-file recovery path exists for --
    `tamper="absent"` models one whose report file is gone, `tamper="foreign_marker"`
    models one whose own inputs name a different attempt, and `file_only` replaces
    just the file, leaving the receipt attesting the real report.
    """

    def __init__(
        self,
        profile: object,
        reports: dict[str, object],
        *,
        publishes: bool = True,
        tamper: str | None = None,
        file_only: dict[str, bytes] | None = None,
    ) -> None:
        first = reports[_SELECTED]
        super().__init__(profile, parse_report_bytes(render_native_report(first)))
        self._attested = {
            stage: (
                _with_attempt_marker(render_native_report(report), "f" * 64)
                if tamper == "foreign_marker"
                else render_native_report(report)
            )
            for stage, report in reports.items()
        }
        self._file_only = dict(file_only or {})
        self.publishes = publishes
        self.tamper = tamper
        self.published: list[str] = []
        self.work_paths: dict[str, Path] = {}

    def _published_bytes(self, stage: str) -> bytes:
        """What the program-owned file holds, which need not be what was attested."""
        return self._file_only.get(stage, self._attested[stage])

    def _receipt(self, reservation, recorded_at_utc: str) -> ExecutionReceipt:
        """The base construction, with the sealed report holding REAL native bytes."""
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            journal, report = root / "journal.log", root / "report.htm"
            journal.write_bytes(b"before")
            report.write_bytes(self._attested[self._stage])
            origin = snapshot_spawn_origin(
                owner_name="Global\\synthetic-funnel",
                metadata=OwnedProcessMetadata(
                    7, recorded_at_utc, "terminal64.exe", "terminal64.exe /portable"
                ),
                terminal_data_dir=root, lease_sha256="7" * 64,
                journal_path=journal, report_path=report,
            )
            journal.write_bytes(b"before\nsealed")
            owned = seal_post_run_artifacts(
                origin, owner_name="Global\\synthetic-funnel",
                journal_path=journal, report_path=report,
            )
        post = PostRunEvidence(
            reservation_sha256=reservation.canonical_sha256(),
            causal_authority_sha256=reservation.causal_authority_sha256,
            terminal_id=self.profile.terminal_id, terminal_build=self.profile.terminal_build,
            dataset_sha256=self.profile.dataset_sha256, model=4,
            actual_period=reservation.requested_period,
            effective_parameters_json=reservation.requested_parameters_json,
            actual_window_from_utc=reservation.requested_window_from_utc,
            actual_window_to_utc=reservation.requested_window_to_utc,
            report_sha256=owned.report_sha256, delivered_stream_count=1,
            delivered_stream_sha256="a" * 64, frame_sha256="c" * 64,
            spawn_origin_json=origin.canonical_json(),
            artifact_evidence_json=owned.canonical_json(),
            owned_composite_sha256=owned_artifact_composite_sha256(origin, owned),
        )
        return ExecutionReceipt.create(
            requested_profile=self.profile,
            effective=EffectiveTesterConfiguration.from_profile(self.profile, model=4),
            dataset=DatasetAttestation(
                self.profile.dataset_sha256, "a" * 64, "a" * 64, "a" * 64,
                window_from_utc=reservation.requested_window_from_utc,
                window_to_utc=reservation.requested_window_to_utc,
                pinned_window_sha256="a" * 64,
                pinned_count=1,
                pre_run_count=1,
                consumed_count=1,
                post_run_count=1,
            ),
            report_sha256=owned.report_sha256, recorded_at_utc=recorded_at_utc,
            reservation_identity=reservation, post_run_evidence=post,
        )

    def __call__(self, **kwargs: object) -> object:
        self._stage = str(kwargs["stage"])
        # The boundary REPORTS the same parsed report its own bytes describe, so the
        # receipt, the signed payload and the retained bytes all agree.
        self.report = parse_report_bytes(self._attested[self._stage])
        self.calls.append(SimpleNamespace(stage=self._stage, model=4))
        receipt = self._receipt(kwargs["reservation"], str(kwargs["recorded_at_utc"]))
        metadata = StrategyCausalityMetadata(
            1, 2,
            (
                CausalObservation(
                    "trend", "H4", "2020-01-02T16:00:00Z", "2020-01-02T20:00:00Z",
                    "2020-01-02T20:00:00Z", "2020-01-02T20:00:00Z", 2,
                ),
            ),
        )
        diagnostic = json.dumps(
            {
                "schema": "rtb.attested-diagnostic/v1",
                "attempt_id": str(kwargs["attempt_id"]),
                "reservation_sha256": kwargs["reservation"].canonical_sha256(),
                "receipt_sha256": receipt.canonical_sha256(),
                "metadata": json.loads(metadata.canonical_json()),
            },
            sort_keys=True,
            separators=(",", ":"),
        ).encode()
        execution = ProfessionalBoundaryExecution(
            receipt,
            self.report.metrics.total_net_profit,
            self.report.metrics.total_trades,
            diagnostic_log=diagnostic,
            report=self.report,
        )
        path = professional_attempt_report_path(
            getattr(kwargs["artifacts"], "jobs_cwd", None), str(kwargs["attempt_id"])
        )
        self.work_paths[self._stage] = path
        if self.tamper != "absent":
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(self._published_bytes(self._stage))
        capture = kwargs.get("capture_fresh_report_fn")
        if self.publishes and callable(capture):
            self.published.append(self._stage)
            capture(
                attempt_id=str(kwargs["attempt_id"]),
                report_path=path,
                expected_sha256=receipt.report_sha256,
                report=self.report,
            )
        return execution


def _default_reports() -> dict[str, object]:
    return {
        _SELECTED: _make_profitable_report(n_trades=55, max_drawdown=10.0),
        _FINAL: _make_profitable_report(n_trades=61, max_drawdown=10.0),
    }


def _drive(
    conn: sqlite3.Connection,
    *,
    name: str,
    jobs_root: Path,
    reports: dict[str, object] | None = None,
    publishes: bool = True,
    tamper: str | None = None,
    file_only: dict[str, bytes] | None = None,
    funnel_factory=None,
    allowed: tuple[type[Exception], ...] = (),
    sink: object | None = None,
    script: list[object] | None = None,
):
    """One real funnel drive with the publishing boundary, from SMOKE_TEST_PASSED."""
    campaign = _make_campaign(conn, campaign_id=f"camp_{name}")
    strategy = _register_strategy(conn, strategy_id=f"strat_{name}", magic=950_000 + len(name))
    candidate = _make_candidate_at_smoke_test_passed(
        conn, campaign=campaign, candidate_id=f"cand_{name}", strategy=strategy
    )
    configs = _configs()
    artifacts = dataclasses.replace(
        _artifacts(), design_id=f"funnel-{candidate.id}", jobs_cwd=jobs_root
    )
    scripted = reports or _default_reports()
    profile = _bind_professional_profile(conn, campaign, configs)
    deps, _discarded = _authenticated_deps(
        conn, campaign=campaign, candidate=candidate, artifacts=artifacts, configs=configs,
        base=(FakeTester(script) if script is not None else _scripted_tester()).deps(),
        report=scripted[_FINAL],
    )
    build = funnel_factory or _PublishingFunnel
    funnel = build(
        profile, scripted, publishes=publishes, tamper=tamper, file_only=file_only
    )
    deps = dataclasses.replace(
        deps,
        revalidation_producer_fn=build_revalidation_producer(funnel),
        final_oos_fn=build_final_oos_producer(funnel, oos_spend_confirmed=True),
    )
    if sink is not None:
        deps = dataclasses.replace(deps, report_sink=sink)
    try:
        outcome = _run(
            conn, campaign=campaign, candidate=candidate, strategy=strategy, deps=deps,
            artifacts=artifacts, configs=configs,
        )
    except allowed as error:
        # A drive that stops on a refusal this unit does not own still leaves every
        # fact it DID commit readable, which is what the caller asserts.
        outcome = error
    return SimpleNamespace(
        outcome=outcome, campaign=campaign, candidate=candidate, strategy=strategy,
        artifacts=artifacts, configs=configs, funnel=funnel, deps=deps,
    )


def _scripted_tester() -> FakeTester:
    """The Model1 script a happy funnel drive consumes.

    ONE zero-drawdown profitable fixture, repeated for every Model1 dispatch, for
    the reason `test_full_chain_persists_evidence_and_dispatches_models` uses it:
    the pre-OOS robustness stages measure the sensitivity baseline, and the Monte
    Carlo gate compares that baseline's real drawdown against a resampled
    distribution whose p90 is zero when every deal wins. A script whose LATER
    entries carried a positive drawdown would be rejected by that gate before any
    Model4 work -- which is a fixture fact, not a property of this integration.
    """
    return FakeTester([_make_profitable_report(n_trades=40)])


class _ExplodingSink:
    """A reporting sink that fails every way a renderer can."""

    def __getattr__(self, name: str):
        if not name.startswith("emit_"):
            raise AttributeError(name)

        def explode(*_args: object, **_kwargs: object) -> object:
            raise RuntimeError(f"report sink refused {name}")

        return explode


def _binding(artifacts, strategy) -> StrategyBinding:
    return StrategyBinding(
        strategy.strategy_id, strategy.version, strategy.magic_number,
        artifacts.symbol, artifacts.period,
    )


def _rows(conn: sqlite3.Connection) -> list[tuple]:
    return conn.execute(
        "SELECT stage,role,attempt_identity,backtest_id,run_identity,report_sha256,candidate_id "
        "FROM backtest_snapshots ORDER BY id"
    ).fetchall()


def _selected_attempt_id(conn: sqlite3.Connection, candidate_db_id: int) -> str:
    calibration = FunnelCalibrationRepository(conn).outcome(candidate_db_id)
    assert calibration is not None and calibration.selected_shortlist_position in (1, 2)
    decisive = FunnelCalibrationRepository(conn).get_attempt(
        candidate_db_id, calibration.selected_shortlist_position
    )
    assert decisive is not None
    return decisive.professional_attempt_id


def _final_attempt_id(conn: sqlite3.Connection, candidate_db_id: int) -> str:
    campaign_id = conn.execute(
        "SELECT campaign_id FROM candidates WHERE id=?", (candidate_db_id,)
    ).fetchone()[0]
    return FinalOosRepository(conn).active_attempt(
        campaign_id=campaign_id, candidate_id=candidate_db_id
    ).attempt_id


# --------------------------------------------------------------------------- #
# ONE genuine captured chain, reopened, for every surface that presents it
# --------------------------------------------------------------------------- #

# The stage->role association the retained rows persist.
_CAPTURE_ROLES = ("initial_is", "selected_is", "final_oos")
_STAGE_ROLE = {_IN_SAMPLE: "initial_is", _SELECTED: "selected_is", _OUT_OF_SAMPLE: "final_oos"}


# --------------------------------------------------------------------------- #
# The AC21 populations, the opening boundary and the REAL artifact
# --------------------------------------------------------------------------- #
#
# Two facts about the SHARED fixtures this capture must not inherit:
#
#   * `_make_profitable_report()` leaves `opening_balance`/`opening_balance_at` unset,
#     so the native bytes it renders open with no balance deposit row. An extension
#     built from those bytes reports EVERY lifecycle count unavailable with
#     `missing_opening_boundary` -- honest about that fixture and useless for AC21. A
#     real tester report always opens with that row, so this capture's reports carry it
#     and the populations become derivable from each run's own retained bytes.
#   * the standard fixture is one full round trip per closing deal. AC21 has more
#     shapes than that, so the same production seams are also driven with a genuine
#     partial exit, an opening still exposed at the end, an unattributable closing and
#     a zero-deal run.
#
# NOTHING here changes `_make_profitable_report` or any existing test's fixture.


def _with_opening(report: BacktestReport, *, balance: float = 10_000.0) -> BacktestReport:
    """The same report, opened by the leading balance deposit a real report carries.

    The stamp is one hour before the first deal, so the document order the lifecycle
    derivation checks is preserved, and it round-trips through the rendered
    `%Y.%m.%d %H:%M:%S` spelling with no sub-second remainder.
    """
    first = report.deals[0].time if report.deals else datetime(2020, 1, 1)
    return dataclasses.replace(
        report, opening_balance=balance, opening_balance_at=first - timedelta(hours=1),
    )


def _capture_deal(ticket: int, direction: str, volume: float, profit: float, hour: int):
    return TesterDeal(
        time=datetime(2020, 1, 1) + timedelta(hours=hour), deal=ticket, symbol="EURUSD",
        type="buy" if direction == "in" else "sell", direction=direction, volume=volume,
        price=1.1000, order=ticket, commission=0.0, swap=0.0, profit=profit,
        balance=10_000.0, comment="",
    )


def _case_deals(shape: str, operations: int) -> tuple:
    """The deal rows ONE AC21 population shape is made of."""
    deals: list = []
    ticket, hour = 1, 0
    for _ in range(operations):
        deals.append(_capture_deal(ticket, "in", 1.0, 0.0, hour))
        ticket, hour = ticket + 1, hour + 1
        if shape == "partial_exit":
            # ONE opening closed by TWO partial exits: two slices, one operation.
            deals.append(_capture_deal(ticket, "out", 0.4, 12.0, hour))
            ticket, hour = ticket + 1, hour + 1
            deals.append(_capture_deal(ticket, "out", 0.6, 13.0, hour))
            ticket, hour = ticket + 1, hour + 1
        else:
            deals.append(_capture_deal(ticket, "out", 1.0, 25.0, hour))
            ticket, hour = ticket + 1, hour + 1
    if shape == "open_at_end":
        deals.append(_capture_deal(ticket, "in", 1.0, 0.0, hour))
    elif shape == "ambiguous":
        deals.append(_capture_deal(ticket, "out", 1.0, 25.0, hour))
    return tuple(deals)


def _case_report(shape: str, *, operations: int, max_drawdown: float) -> BacktestReport:
    """A report whose DEAL ROWS (and nothing else) carry `shape`."""
    deals = () if shape == "zero_completed" else _case_deals(shape, operations)
    closing = [deal.profit for deal in deals if deal.direction == "out"]
    gross_profit = sum(item for item in closing if item > 0.0)
    gross_loss = sum(item for item in closing if item < 0.0)
    return _with_opening(BacktestReport(
        metrics=BacktestMetrics(
            total_net_profit=gross_profit + gross_loss, gross_profit=gross_profit,
            gross_loss=gross_loss,
            profit_factor=(gross_profit / abs(gross_loss)) if gross_loss else 999.0,
            expected_payoff=((gross_profit + gross_loss) / len(closing)) if closing else 0.0,
            total_trades=len(closing), max_drawdown=max_drawdown,
            max_drawdown_percent=0.1 if max_drawdown else 0.0,
        ),
        deals=deals,
    ))


_LIFECYCLE_CASES = ("partial_exit", "open_at_end", "ambiguous", "zero_completed")
# Operations per role: the in-sample Model1 report is the CANONICAL one-operation
# example, and the decisive reports keep the trade profile the accepted fixtures already
# clear their gates with.
#
# EVERY mapping here is keyed by the CANDIDATE stage ("in-sample", "winner-revalidation",
# "out-of-sample") -- the names the retained rows, the state machine and the API use. The
# producer's own stage name for the final role is `_FINAL = "final-oos"` (that is the
# professional ATTEMPT stage, which is a different vocabulary), and `_PRODUCER_STAGE` is the
# one place the two are related rather than conflated.
_CASE_OPERATIONS = {_IN_SAMPLE: 1, _SELECTED: 27, _OUT_OF_SAMPLE: 31}
_PRODUCER_STAGE = {_SELECTED: _SELECTED, _OUT_OF_SAMPLE: _FINAL}
_CASE_SHAPE_BY_ROLE = {
    "partial_exit": {
        _IN_SAMPLE: "partial_exit", _SELECTED: "partial_exit", _OUT_OF_SAMPLE: "partial_exit",
    },
    "open_at_end": {
        _IN_SAMPLE: "open_at_end", _SELECTED: "open_at_end", _OUT_OF_SAMPLE: "open_at_end",
    },
    # An unattributable closing degrades the pairer's attribution, and a zero-deal run
    # cannot post the positive net a decisive gate requires. Those two shapes are
    # therefore captured on the Model1 in-sample role -- whose extension commits inside
    # the ingestion transaction, before any profitability gate -- while the decisive
    # roles keep the baseline shape instead of a forced or fabricated decisive run.
    "ambiguous": {
        _IN_SAMPLE: "ambiguous", _SELECTED: "baseline", _OUT_OF_SAMPLE: "baseline",
    },
    "zero_completed": {
        _IN_SAMPLE: "zero_completed", _SELECTED: "baseline", _OUT_OF_SAMPLE: "baseline",
    },
}


def _capture_funnel_reports() -> dict[str, object]:
    return {
        _SELECTED: _with_opening(_make_profitable_report(n_trades=55, max_drawdown=10.0)),
        _FINAL: _with_opening(_make_profitable_report(n_trades=61, max_drawdown=10.0)),
    }


def _capture_script() -> list[object]:
    return [_with_opening(_make_profitable_report(n_trades=40))]


def _case_funnel_reports(case: str) -> dict[str, object]:
    shapes = _CASE_SHAPE_BY_ROLE[case]
    reports: dict[str, object] = {}
    for stage, baseline in ((_SELECTED, 55), (_OUT_OF_SAMPLE, 61)):
        shape = shapes[stage]
        reports[_PRODUCER_STAGE[stage]] = (
            _with_opening(_make_profitable_report(n_trades=baseline, max_drawdown=10.0))
            if shape == "baseline" else
            _case_report(shape, operations=_CASE_OPERATIONS[stage], max_drawdown=10.0)
        )
    return reports


def _case_script(case: str) -> list[object]:
    shape = _CASE_SHAPE_BY_ROLE[case][_IN_SAMPLE]
    in_sample = (
        _with_opening(_make_profitable_report(n_trades=40))
        if shape == "baseline" else
        _case_report(shape, operations=_CASE_OPERATIONS[_IN_SAMPLE], max_drawdown=0.0)
    )
    # The case report is the FIRST dispatch (the full-window in-sample run) and the
    # standard fixture repeats for every later Model1 stage, so the gates that measure
    # those stages see exactly the profile the accepted fixtures already clear.
    return [in_sample, _with_opening(_make_profitable_report(n_trades=40))]


def _captured_page_data(html_utf8: str) -> dict:
    """Parse the producer's complete document, never reconstruct it from a payload."""
    assert isinstance(html_utf8, str) and html_utf8, "captured HTML is missing"
    assert html_utf8.lstrip().lower().startswith("<!doctype html>"), "malformed HTML"
    assert re.search(
        r"<html\b[^>]*>.*<body\b[^>]*>.*</body>\s*</html>\s*$", html_utf8, re.S,
    ), "incomplete HTML document"
    blocks = re.findall(
        r'<script id="report-data" type="application/json">(.*?)</script>',
        html_utf8, re.S,
    )
    assert len(blocks) == 1, "the generated page must carry exactly one report-data block"
    payload = json.loads(blocks[0])
    assert isinstance(payload, dict), "report-data must be an object"
    return payload


def _read_captured_page(page_path: str | Path) -> dict:
    """Read the literal writer outcome once, retaining its unmodified UTF-8 bytes."""
    assert isinstance(page_path, (str, Path)) and str(page_path), "page_path is missing"
    path = Path(page_path)
    assert path.is_file(), f"captured page is not a regular file: {page_path}"
    raw = path.read_bytes()
    html_utf8 = raw.decode("utf-8", errors="strict")
    assert html_utf8.encode("utf-8") == raw, "captured HTML did not round-trip"
    return {
        "page_path": str(page_path),
        "page_name": path.name,
        "html_utf8": html_utf8,
        "html_sha256": hashlib.sha256(raw).hexdigest(),
        "html_bytes": len(raw),
        "page_data": _captured_page_data(html_utf8),
    }


class _ArtifactCapturingSink:
    """A report sink that writes the REAL page and keeps what it wrote.

    The driver emits through this object exactly as it emits through the production
    `ReportWriter`, so what a consumer reads is the artifact this program would have
    written for that run: that run's own report, its own identity, its own committed
    role entry and its own declared stamp. Every other emission is accepted and
    dropped -- this capture is about the backtest page of each run role.
    """

    def __init__(self, root: Path, clock: object) -> None:
        self.root = root
        self.clock = clock
        self.artifacts: dict[str, dict] = {}

    def emit_backtest(self, report, identity, *, trial_count=None, role_snapshot=None):
        from rtb.reporting import ReportWriter

        if role_snapshot is None:
            return SimpleNamespace(page_path=None)
        outcome = ReportWriter(root=self.root, clock=self.clock).emit_backtest(
            report, identity, trial_count=trial_count, role_snapshot=role_snapshot,
        )
        page = _read_captured_page(outcome.page_path)
        payload = page["page_data"]
        stage = str(getattr(identity, "stage", None))
        assert stage not in self.artifacts, f"two pages were emitted for stage {stage}"
        self.artifacts[stage] = {
            "stage": stage,
            **page,
            "generated_at": payload.get("generated_at"),
            "clock_iso": self.clock().isoformat(),
            "identity": dataclasses.asdict(identity),
            "trial_count": trial_count,
            "report_payload": _report_payload(report),
            "entry": role_snapshot,
        }
        return SimpleNamespace(page_path=outcome.page_path)

    def __getattr__(self, name: str):
        if not name.startswith("emit_"):
            raise AttributeError(name)

        def dropped(*_args: object, **_kwargs: object) -> object:
            return SimpleNamespace(page_path=None)

        return dropped


def _lifecycle_metrics(projection: dict) -> dict[str, dict]:
    """The four AC21 counts of one retained projection, with their own declarations."""
    return {
        identifier: _projected_metric(projection, identifier)
        for identifier in (
            "native_total_deals", "completed_trade_count", "incomplete_trade_count",
            "paired_slice_count",
        )
    }


def _lifecycle_counts(projection: dict) -> dict[str, object]:
    return {
        identifier: metric["value"]
        for identifier, metric in _lifecycle_metrics(projection).items()
    }


def _captured_professional_authority(
    conn: sqlite3.Connection, drive: SimpleNamespace
) -> dict[str, dict]:
    """The configured/observed facts each professional role's OWN receipt carries.

    Read from the COMMITTED attempt rows this drive wrote, never from the role
    label, the current candidate parameters or the currently bound profile: these
    are the authority a decisive run's context has to trace back to.
    """
    candidate_db_id = drive.candidate.id
    located = {
        "selected_is": (_SELECTED, _selected_attempt_id(conn, candidate_db_id)),
        "final_oos": (FinalOosRepository.STAGE, _final_attempt_id(conn, candidate_db_id)),
    }
    captured: dict[str, dict] = {}
    for role, (stage, attempt_id) in located.items():
        attempt = ProfessionalAttemptRepository(conn).require_passing_attempt(
            attempt_id=attempt_id, candidate_id=candidate_db_id, stage=stage,
        )
        receipt = ExecutionReceipt.from_json(attempt.receipt_json)
        reservation, observed = receipt.reservation_identity, receipt.post_run_evidence
        assert reservation is not None and observed is not None
        digest = receipt.canonical_sha256()
        captured[role] = {
            "attempt_id": attempt_id,
            "receipt_sha256": digest,
            "source_ref_prefix": f"receipt:{digest}#",
            "code_sha256": reservation.code_sha256,
            "profile_sha256": reservation.requested_profile_sha256,
            "window_from_utc": reservation.requested_window_from_utc,
            "window_to_utc": reservation.requested_window_to_utc,
            "effective_parameters_json": observed.effective_parameters_json,
            "dataset_sha256": observed.dataset_sha256,
            "model": int(observed.model),
            "period": observed.actual_period,
        }
    return captured


def drive_real_three_role_capture(work: Path) -> SimpleNamespace:
    """Drive ONE real three-role run and reopen it as the shared captured fixture.

    Fake external MT5 ONLY: `_PublishingFunnel` is the boundary, and its receipt
    attests the exact native bytes it reports, so every seam AFTER that boundary is
    production -- `build_revalidation_producer`, `build_final_oos_producer`, the real
    ingestion transaction, the retained-extension service and the write-once
    snapshot rows. The database is a temporary FILE, so the close below is a real
    close and the reopen a real reopen.

    Returned here is the CAPTURE: the persisted association rows, each role's own
    retained projection as the storage read model answers it after the reopen, and
    the configured/observed authority each professional role's context must trace
    to. It performs no API read and renders nothing; the API surface and the three
    renderers that consume this fixture read THAT reopened database rather than a
    second fixture pipeline.
    """
    root = Path(work)
    root.mkdir(parents=True, exist_ok=True)
    database = root / "u4b4-real-capture.db"
    jobs_root = root / "u4b4-real-capture-jobs"
    sink = _ArtifactCapturingSink(
        root / "u4b4-real-capture-pages", clock=lambda: _CAPTURE_CLOCK
    )
    connection = db.connect(database)
    try:
        drive = _drive(
            connection, name="u4b4capture", jobs_root=jobs_root, sink=sink,
            reports=_capture_funnel_reports(), script=_capture_script(),
        )
        assert getattr(drive.outcome, "kind", None) is OutcomeKind.APPROVED, drive.outcome
        rows = _rows(connection)
        assert [row[1] for row in rows] == list(_CAPTURE_ROLES)
        authority = _captured_professional_authority(connection, drive)
    finally:
        connection.close()
    # The REAL writer's own artifacts, keyed by the role each one belongs to.
    artifacts = {
        _STAGE_ROLE[stage]: artifact for stage, artifact in sink.artifacts.items()
    }
    assert set(artifacts) == set(_CAPTURE_ROLES), sorted(artifacts)

    reopened = db.connect(database)
    try:
        assert _rows(reopened) == rows
        persisted = [
            {
                "stage": str(row[0]),
                "role": str(row[1]),
                # The documented no-attempt sentinel is the empty string; the storage
                # decoder maps it back to `None`, which is the shape readers serve.
                "attempt_identity": row[2] or None,
                "backtest_id": row[3],
                "run_identity": str(row[4]),
                "report_sha256": str(row[5]),
                "candidate_id": str(row[6]),
            }
            for row in rows
        ]
        projections = {
            str(row[1]): snapshot_projection(
                reopened, row[3],
                association=SnapshotAssociation(
                    role=RunRole(str(row[1])), stage=str(row[0]),
                    attempt_identity=row[2] or None,
                    candidate_id=str(row[6]), run_identity=str(row[4]),
                ),
            )
            for row in rows
        }
    finally:
        reopened.close()
    assert set(projections) == set(_CAPTURE_ROLES)
    assert all(item["available"] is True for item in projections.values())
    return SimpleNamespace(
        database=database, jobs_root=jobs_root,
        candidate_id=drive.candidate.candidate_id, candidate_db_id=drive.candidate.id,
        campaign=drive.campaign, artifacts=drive.artifacts, configs=drive.configs,
        rows=rows, persisted=persisted, projections=projections, authority=authority,
        pages=artifacts,
    )


def drive_lifecycle_case_capture(work: Path, case: str) -> SimpleNamespace:
    """Drive ONE genuine capture whose Model1 in-sample report carries an AC21 shape.

    Same real seams as `drive_real_three_role_capture` (`fake external MT5 ONLY`, real
    producers, real ingestion, retained bytes from each run's own dispatch) with the
    in-sample report replaced by the case's own deal rows. Only the phase the case can
    legitimately reach is asserted by the caller; what each role actually retained, and
    which shape its report really was, is recorded here rather than assumed.
    """
    assert case in _LIFECYCLE_CASES, case
    root = Path(work) / f"u4b4-case-{case}"
    root.mkdir(parents=True, exist_ok=True)
    database = root / "u4b4-lifecycle-case.db"
    # The SAME real writer as the main capture: every case that reaches a role also
    # produces that role's own page artifact, so the standalone surface renders the
    # artifact this program wrote instead of a wrapper built around a published entry.
    case_sink = _ArtifactCapturingSink(
        root / "u4b4-case-pages", clock=lambda: _CAPTURE_CLOCK
    )
    connection = db.connect(database)
    try:
        drive = _drive(
            connection, name=f"u4b4{case.replace('_', '')}", jobs_root=root / "jobs",
            reports=_case_funnel_reports(case), script=_case_script(case),
            allowed=(InputBindingError,), sink=case_sink,
        )
        rows = _rows(connection)
        persisted = [
            {
                "role": str(row[1]), "stage": str(row[0]),
                "attempt_identity": row[2] or None, "backtest_id": row[3],
                "run_identity": str(row[4]), "report_sha256": str(row[5]),
                "candidate_id": str(row[6]),
            }
            for row in rows
        ]
        projections = {
            str(row[1]): snapshot_projection(
                connection, row[3],
                association=SnapshotAssociation(
                    role=RunRole(str(row[1])), stage=str(row[0]),
                    attempt_identity=row[2] or None,
                    candidate_id=str(row[6]), run_identity=str(row[4]),
                ),
            )
            for row in rows
        }
    finally:
        connection.close()
    outcome = drive.outcome
    pages = {_STAGE_ROLE[stage]: artifact for stage, artifact in case_sink.artifacts.items()}
    return SimpleNamespace(
        case=case, database=database, candidate_id=drive.candidate.candidate_id,
        candidate_db_id=drive.candidate.id,
        outcome_kind=getattr(outcome, "kind", None),
        outcome_state=getattr(outcome, "final_state", None),
        outcome_error=(type(outcome).__name__ if isinstance(outcome, BaseException) else None),
        persisted=persisted, projections=projections, pages=pages,
        shapes={role: _CASE_SHAPE_BY_ROLE[case][stage] for stage, role in _STAGE_ROLE.items()},
    )


def _projected_metric(projection: dict, identifier: str) -> dict:
    """The ONE metric `identifier` inside a retained projection's groups."""
    for group in projection["groups"]:
        for metric in group["metrics"]:
            if metric["identifier"] == identifier:
                return metric
    raise AssertionError(f"no {identifier!r} metric in the retained projection")


# --------------------------------------------------------------------------- #
# Fresh publication: the real producers feed the real ingestion
# --------------------------------------------------------------------------- #


def test_selected_first_association_emits_for_an_existing_canonical_run(
    conn: sqlite3.Connection, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    original_selected = driver._selected_revalidation_backtest_id
    original_emit = driver._emit_committed_selected_is_report
    original_register = _register_strategy
    registered = []
    canonical = []
    emitted = []

    def register(*args, **kwargs):
        strategy = original_register(*args, **kwargs)
        registered.append(strategy)
        return strategy

    def seed_before_selected(connection, **kwargs):
        candidate = kwargs["candidate"]
        attempt_id = _selected_attempt_id(connection, candidate.id)
        attempt = ProfessionalAttemptRepository(connection).require_passing_attempt(
            attempt_id=attempt_id, candidate_id=candidate.id, stage=_SELECTED,
        )
        receipt = ExecutionReceipt.from_json(attempt.receipt_json)
        reservation, observed = receipt.reservation_identity, receipt.post_run_evidence
        assert reservation is not None and observed is not None
        report = _report_from_payload(json.loads(attempt.outcome_json)["report"])
        context = json.dumps(
            {
                "attempt_id": attempt_id,
                "parameters_json": kwargs["selected_parameters_json"],
                "receipt_sha256": receipt.canonical_sha256(),
                "report_sha256": receipt.report_sha256,
                "requested_window_from_utc": reservation.requested_window_from_utc,
                "requested_window_to_utc": reservation.requested_window_to_utc,
                "observed_window_from_utc": observed.actual_window_from_utc,
                "observed_window_to_utc": observed.actual_window_to_utc,
            },
            sort_keys=True, separators=(",", ":"), allow_nan=False,
        )
        # This sibling association is only a storage fixture, not authenticated
        # native evidence for that sibling. Canonical hashes deliberately exclude
        # the candidate id while retaining the complete execution context.
        sibling = _make_candidate_at_smoke_test_passed(
            connection, campaign=kwargs["campaign"], candidate_id="canonical_sibling",
            strategy=registered[-1],
        )
        stage = CandidateStageBinding(
            candidate_id=sibling.id, stage=_SELECTED,
            recorded_at_utc="2024-03-01T00:00:00Z", inputs_json=context,
            evaluation_from_utc=observed.actual_window_from_utc,
            evaluation_to_utc=observed.actual_window_to_utc,
        )
        stored = ingest_report(
            connection, report, kwargs["binding"],
            ingested_at_utc=stage.recorded_at_utc, candidate_stage=stage,
        )
        assert stored.created and not connection.in_transaction
        assert CandidateBacktestRepository(connection).get(candidate.id, _SELECTED) is None
        assert run_hash(report, kwargs["binding"], stage) == run_hash(
            report, kwargs["binding"], dataclasses.replace(stage, candidate_id=candidate.id)
        )
        canonical.append(stored)
        return original_selected(connection, **kwargs)

    def observe(report, ingested, attempt_id, stage_binding, **kwargs):
        assert not kwargs["conn"].in_transaction
        emitted.append(ingested)
        return original_emit(report, ingested, attempt_id, stage_binding, **kwargs)

    monkeypatch.setattr(driver, "_selected_revalidation_backtest_id", seed_before_selected)
    monkeypatch.setattr(driver, "_emit_committed_selected_is_report", observe)
    monkeypatch.setattr(f"{__name__}._register_strategy", register)
    drive = _drive(
        conn, name="selected_reused", jobs_root=tmp_path / "jobs", sink=_ExplodingSink(),
    )
    assert drive.outcome.kind is OutcomeKind.APPROVED
    assert len(canonical) == len(emitted) == 1
    assert emitted[0].created is False
    assert emitted[0].backtest_id == canonical[0].backtest_id
    assert emitted[0].run_hash == canonical[0].run_hash
    assert CandidateBacktestRepository(conn).get(
        drive.candidate.id, _SELECTED
    ) == canonical[0].backtest_id


@pytest.mark.parametrize("failure_boundary", ["after_ingest", "outer_transaction"])
def test_selected_rollback_never_emits_uncommitted_evidence(
    conn: sqlite3.Connection, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
    failure_boundary: str,
) -> None:
    original_ingest = driver.ingest_report
    original_selected = driver._selected_revalidation_backtest_id
    emitted = []
    injected = []

    def fail_after_ingest(connection, report, binding, **kwargs):
        result = original_ingest(connection, report, binding, **kwargs)
        stage = kwargs.get("candidate_stage")
        if stage is not None and stage.stage == _SELECTED:
            assert connection.in_transaction
            injected.append(result.backtest_id)
            raise RuntimeError("selected transaction rollback fixture")
        return result

    def fail_outer_transaction(connection, **kwargs):
        with db.transaction(connection):
            result = original_selected(connection, **kwargs)
            assert result is not None
            injected.append(result[0])
            assert not emitted
            raise RuntimeError("selected outer rollback fixture")

    monkeypatch.setattr(
        driver, "_emit_committed_selected_is_report", lambda *args, **kwargs: emitted.append(args)
    )
    if failure_boundary == "after_ingest":
        monkeypatch.setattr(driver, "ingest_report", fail_after_ingest)
    else:
        monkeypatch.setattr(driver, "_selected_revalidation_backtest_id", fail_outer_transaction)
    drive = _drive(
        conn, name=f"selected_{failure_boundary}", jobs_root=tmp_path / "jobs",
        sink=_ExplodingSink(), allowed=(RuntimeError,),
    )
    assert injected and not emitted
    assert CandidateBacktestRepository(conn).get(drive.candidate.id, _SELECTED) is None
    assert all(row[0] != _SELECTED for row in _rows(conn))
    assert getattr(drive.outcome, "kind", None) is not OutcomeKind.APPROVED


def test_selected_postcommit_observer_failure_preserves_the_measurement(
    conn: sqlite3.Connection, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    attempts = []

    def fail_observer(report, ingested, attempt_id, stage_binding, **kwargs):
        assert not kwargs["conn"].in_transaction
        attempts.append((ingested.backtest_id, attempt_id))
        raise RuntimeError("optional observer failure")

    monkeypatch.setattr(driver, "_emit_committed_selected_is_report", fail_observer)
    drive = _drive(
        conn, name="selected_observer_failure", jobs_root=tmp_path / "jobs",
        sink=_ExplodingSink(),
    )
    assert drive.outcome.kind is OutcomeKind.APPROVED
    assert attempts == [(
        CandidateBacktestRepository(conn).get(drive.candidate.id, _SELECTED),
        _selected_attempt_id(conn, drive.candidate.id),
    )]


def test_selected_integrity_failure_cannot_be_reused_as_a_partial_race_winner(
    conn: sqlite3.Connection, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    import rtb.storage.ingest as ingestion

    original_ingest = driver.ingest_report
    original_deals = ingestion.DealRepository.create_many
    active = False
    partial_rows = []
    emitted = []

    def selected_ingest(connection, report, binding, **kwargs):
        nonlocal active
        stage = kwargs.get("candidate_stage")
        active = stage is not None and stage.stage == _SELECTED
        try:
            return original_ingest(connection, report, binding, **kwargs)
        finally:
            active = False

    def partial_deals(repository, backtest_id, rows):
        if active:
            original_deals(repository, backtest_id, rows[:1])
            partial_rows.append(backtest_id)
            raise sqlite3.IntegrityError("selected partial-deal fixture")
        return original_deals(repository, backtest_id, rows)

    monkeypatch.setattr(driver, "ingest_report", selected_ingest)
    monkeypatch.setattr(ingestion.DealRepository, "create_many", partial_deals)
    monkeypatch.setattr(
        driver, "_emit_committed_selected_is_report", lambda *args, **kwargs: emitted.append(args)
    )
    drive = _drive(
        conn, name="selected_partial_deals", jobs_root=tmp_path / "jobs",
        sink=_ExplodingSink(), allowed=(sqlite3.IntegrityError,),
    )
    assert partial_rows and not emitted
    assert CandidateBacktestRepository(conn).get(drive.candidate.id, _SELECTED) is None
    for backtest_id in partial_rows:
        assert conn.execute(
            "SELECT id FROM backtests WHERE id=?", (backtest_id,)
        ).fetchone() is None
        assert conn.execute(
            "SELECT COUNT(*) FROM deals WHERE backtest_id=?", (backtest_id,)
        ).fetchone() == (0,)


def test_selected_missing_extension_keeps_the_shared_stage_and_absence_reason(
    conn: sqlite3.Connection, tmp_path: Path,
) -> None:
    entries = []

    class CaptureSink(_ExplodingSink):
        def emit_backtest(self, report, identity, *, trial_count=None, role_snapshot=None):
            if identity.stage == _SELECTED:
                entries.append(role_snapshot)
            return SimpleNamespace(page_path="synthetic-capture-only")

    drive = _drive(
        conn, name="selected_missing_extension", jobs_root=tmp_path / "jobs",
        publishes=False, tamper="absent", sink=CaptureSink(),
    )
    assert drive.outcome.kind is OutcomeKind.APPROVED
    block = report_projection.role_snapshots(
        conn, candidate_db_id=drive.candidate.id,
        candidate_public_id=drive.candidate.candidate_id,
    )
    entry = next(item for item in block["roles"] if item["role"] == "selected_is")
    assert entry["stage"] == _SELECTED
    assert entry["availability"] == "unavailable"
    assert entry["unavailable_reason"] is not None
    assert entry["run_identity"] is None and entry["attempt_identity"] is None
    assert entry["scoped_attempt_identity"] == _selected_attempt_id(conn, drive.candidate.id)
    assert entries == [entry]


def test_selected_stage_is_not_invented_without_a_persisted_association(
    conn: sqlite3.Connection,
) -> None:
    campaign = _make_campaign(conn, campaign_id="selected_unresolved_campaign")
    strategy = _register_strategy(conn, strategy_id="selected_unresolved", magic=960071)
    candidate = _make_candidate_at_smoke_test_passed(
        conn, campaign=campaign, candidate_id="selected_unresolved_candidate", strategy=strategy,
    )
    block = report_projection.role_snapshots(
        conn, candidate_db_id=candidate.id, candidate_public_id=candidate.candidate_id,
    )
    entry = next(item for item in block["roles"] if item["role"] == "selected_is")
    assert entry["stage"] is None
    assert entry["backtest_id"] is None
    assert entry["scoped_attempt_identity"] is None
    assert entry["availability"] == "unavailable"


def test_selected_without_sink_skips_optional_projection(
    conn: sqlite3.Connection, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    reads = []

    def unexpected(*args, **kwargs):
        reads.append((args, kwargs))
        raise AssertionError("no sink must not request selected presentation")

    monkeypatch.setattr(driver, "_committed_selected_is_role_snapshot", unexpected)
    monkeypatch.setattr(driver, "_emit_committed_selected_is_report", unexpected)
    drive = _drive(conn, name="selected_no_sink", jobs_root=tmp_path / "jobs")
    assert drive.outcome.kind is OutcomeKind.APPROVED
    assert not reads
    assert any(row[0] == _SELECTED for row in _rows(conn))


def _selected_entry_for_scope_test():
    return {
        "role": "selected_is", "stage": _SELECTED,
        "scoped_candidate_db_id": 17, "scoped_candidate_id": "selected_candidate",
        "backtest_id": 41, "run_identity": "selected-run", "attempt_identity": "accepted",
        "scoped_attempt_identity": "accepted", "availability": "available",
        "unavailable_reason": None, "unavailable_detail": None,
        "snapshot": {"available": True},
    }


@pytest.mark.parametrize(
    ("field", "foreign"),
    [
        ("role", "initial_is"), ("role", "final_oos"), ("stage", "in-sample"),
        ("scoped_candidate_db_id", 18), ("scoped_candidate_id", "other_candidate"),
        ("backtest_id", 42), ("run_identity", "other-run"), ("run_identity", None),
        ("attempt_identity", "other-attempt"), ("attempt_identity", None),
        ("scoped_attempt_identity", "other-attempt"), ("scoped_attempt_identity", None),
    ],
)
def test_selected_entry_refuses_foreign_or_missing_available_identity(
    conn: sqlite3.Connection, monkeypatch: pytest.MonkeyPatch, field: str, foreign: object,
) -> None:
    entry = _selected_entry_for_scope_test()
    entry[field] = foreign
    monkeypatch.setattr(report_projection, "role_snapshots", lambda *args, **kwargs: {
        "roles": [entry],
    })
    assert driver._committed_selected_is_role_snapshot(
        conn, candidate=SimpleNamespace(id=17, candidate_id="selected_candidate"),
        ingested=IngestResult(41, False, "selected-run"), attempt_id="accepted",
    ) is None


@pytest.mark.parametrize("scoped_attempt", ["accepted", "other-attempt", None])
@pytest.mark.parametrize("persisted_run", ["selected-run", "other-run", None])
def test_selected_unavailable_entry_keeps_reason_only_for_its_exact_committed_scope(
    conn: sqlite3.Connection, monkeypatch: pytest.MonkeyPatch,
    scoped_attempt: str | None, persisted_run: str | None,
) -> None:
    entry = _selected_entry_for_scope_test()
    entry.update(
        availability="unavailable", run_identity=None, attempt_identity=None,
        scoped_attempt_identity=scoped_attempt, unavailable_reason="retained_evidence_missing",
        unavailable_detail="The authenticated run has no retained report bytes.",
        snapshot={"available": False},
    )
    before = json.dumps(entry, sort_keys=True)
    monkeypatch.setattr(report_projection, "role_snapshots", lambda *args, **kwargs: {
        "roles": [entry],
    })
    monkeypatch.setattr(driver, "_persisted_committed_run_hash", lambda *args: persisted_run)
    actual = driver._committed_selected_is_role_snapshot(
        conn, candidate=SimpleNamespace(id=17, candidate_id="selected_candidate"),
        ingested=IngestResult(41, False, "selected-run"), attempt_id="accepted",
    )
    if scoped_attempt == "accepted" and persisted_run == "selected-run":
        assert actual is entry
        assert actual["availability"] == "unavailable"
    else:
        assert actual is None
    assert json.dumps(entry, sort_keys=True) == before


def test_selected_optional_reader_failure_is_nonfatal(
    conn: sqlite3.Connection, monkeypatch: pytest.MonkeyPatch,
) -> None:
    def failed_read(*args, **kwargs):
        raise sqlite3.OperationalError("optional projection fixture")

    monkeypatch.setattr(report_projection, "role_snapshots", failed_read)
    assert driver._committed_selected_is_role_snapshot(
        conn, candidate=SimpleNamespace(id=17, candidate_id="selected_candidate"),
        ingested=IngestResult(41, False, "selected-run"), attempt_id="accepted",
    ) is None


def test_the_fresh_selected_and_final_runs_retain_their_own_extension(
    conn: sqlite3.Connection, tmp_path: Path,
) -> None:
    drive = _drive(conn, name="u3fresh", jobs_root=tmp_path / "jobs")
    candidate = drive.candidate
    assert drive.funnel.published == [_SELECTED, _FINAL]
    rows = _rows(conn)
    assert [row[0] for row in rows] == ["in-sample", _SELECTED, _OUT_OF_SAMPLE]
    assert [row[1] for row in rows] == ["initial_is", "selected_is", "final_oos"]
    selected, final = rows[1], rows[2]
    # The attempt identity is the AUTHENTICATED one, each role's bytes are the bytes
    # its own execution produced, and the three roles are three measurements.
    assert selected[2] == _selected_attempt_id(conn, candidate.id)
    assert final[2] == _final_attempt_id(conn, candidate.id)
    assert len({row[5] for row in rows}) == 3
    for row in rows:
        stored = conn.execute(
            "SELECT raw_report FROM backtest_snapshots WHERE backtest_id=?", (row[3],)
        ).fetchone()
        assert hashlib.sha256(stored[0]).hexdigest() == row[5]
        assert conn.execute(
            "SELECT run_hash FROM backtests WHERE id=?", (row[3],)
        ).fetchone() == (row[4],)
        assert row[6] == candidate.candidate_id

    selected_projection = snapshot_projection(
        conn, selected[3],
        association=SnapshotAssociation(
            role=RunRole.SELECTED_IS, stage=_SELECTED, attempt_identity=selected[2],
            candidate_id=candidate.candidate_id, run_identity=selected[4],
        ),
    )
    assert selected_projection["available"] is True
    assert selected_projection["identity"]["role"] == "selected_is"
    assert selected_projection["identity"]["stage"] == _SELECTED
    assert selected_projection["summary"]["available"] is True
    assert len(selected_projection["summary"]["values"]) == 15
    assert len(selected_projection["summary"]["timestamps"]) == 4
    # The context is the RECEIPT's own evidence, never the role label or a default.
    context = selected_projection["context"]
    assert (context["model"]["value"], context["model"]["status"]) == (4, "available")
    assert context["authentication"]["status"] == "available"
    # The parameters are the ones this attempt's own signed reservation carried, which
    # the ingest already proved equal to the frozen shortlist entry it accepted.
    accepted_parameters = conn.execute(
        "SELECT selected_parameters_json FROM funnel_calibration_results WHERE candidate_id=?",
        (candidate.id,),
    ).fetchone()[0]
    assert context["parameters_json"]["value"] == accepted_parameters
    assert context["configured_clock"]["value"] == "reservation_requested_utc_window"
    assert context["configured_start"]["value"].endswith("Z")
    assert context["observed_clock"]["value"] == "broker_server_naive_unknown_offset"
    assert context["risk_sizing"]["status"] == "unavailable"
    final_projection = snapshot_projection(
        conn, final[3],
        association=SnapshotAssociation(
            role=RunRole.FINAL_OOS, stage=_OUT_OF_SAMPLE, attempt_identity=final[2],
            candidate_id=candidate.candidate_id, run_identity=final[4],
        ),
    )
    assert final_projection["available"] is True
    assert final_projection["identity"]["role"] == "final_oos"
    # Retention changed no decision: the drive still approved on its own evidence.
    assert drive.outcome.kind is OutcomeKind.APPROVED
    assert drive.outcome.final_state == CandidateState.APPROVED_FOR_DEMO.value


def test_a_close_and_reopen_serves_this_evidence_through_the_real_get_route(
    tmp_path: Path,
) -> None:
    database = tmp_path / "selected-final.db"
    connection = db.connect(database)
    try:
        drive = _drive(connection, name="u3reopen", jobs_root=tmp_path / "jobs")
        candidate_key = drive.candidate.candidate_id
        rows = _rows(connection)
        assert len(rows) == 3
    finally:
        connection.close()

    reopened = db.connect(database)
    try:
        assert _rows(reopened) == rows
        for row in rows:
            assert snapshot_identity_rows(reopened, row[3])[0].report_sha256 == row[5]
    finally:
        reopened.close()

    app = create_app(ApiSettings(db_path=database, registry_path=tmp_path / "terminals.yaml"))
    client = TestClient(app, base_url="http://127.0.0.1")
    response = client.get(f"/final-results-report/{candidate_key}")
    assert response.status_code == 200
    payload = response.json()
    exploratory = payload["exploratory_is"]["snapshot"]
    selected = payload["selected_model4_is"]["snapshot"]
    final = payload["final_oos"]["snapshot"]
    assert selected["available"] is True and final["available"] is True
    assert exploratory["available"] is True
    assert selected["identity"]["role"] == "selected_is"
    assert final["identity"]["role"] == "final_oos"
    assert exploratory["identity"]["role"] == "initial_is"
    assert selected["identity"]["attempt_identity"] == rows[1][2]
    assert final["identity"]["attempt_identity"] == rows[2][2]
    # Three distinct measurements, and each role answers with its OWN row.
    digests = {
        selected["evidence"]["report_sha256"], final["evidence"]["report_sha256"],
        exploratory["evidence"]["report_sha256"],
    }
    assert len(digests) == 3
    assert selected["evidence"]["report_sha256"] == rows[1][5]
    assert final["evidence"]["report_sha256"] == rows[2][5]
    # The initial reader is unchanged: its own association, and no attempt at all.
    assert exploratory["identity"]["attempt_identity"] is None
    assert payload["selected_is"]["snapshot"]["identity"]["role"] == "selected_is"


def test_archive_selected_report_keeps_invalid_drawdown_raw_and_ratio_unavailable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    capture = drive_real_three_role_capture(tmp_path / "archive-invalid-dd")
    conn = db.connect(capture.database)
    try:
        unavailable = {
            "label": "IS revalidado", "available": False,
            "unavailable_reason": "bound backtest is unavailable",
            "metrics": {"total_net_profit": 0.0, "total_trades": 0},
            "balance": {"kind": "realized_balance", "samples": [], "available": False},
            "attempt": None,
        }
        monkeypatch.setattr(report_projection, "_run", lambda *args, **kwargs: unavailable.copy())
        monkeypatch.setattr(
            report_projection,
            "archived_selected_report",
            lambda *args, **kwargs: _case_report("zero_completed", operations=0, max_drawdown=-5.0),
        )

        selected = report_projection._selected_revalidation(
            conn, capture.candidate_db_id, capture.jobs_root,
        )
    finally:
        conn.close()

    assert selected["available"] is True
    assert selected["metrics"]["max_drawdown"] == -5.0
    assert selected["metrics"]["return_to_max_drawdown"] is None


# ---------------------------------------------------------------------------
# F2 -- the REAL authenticated archive reader on the selected-revalidation path
#
# The unit above reaches the archive branch through a PATCHED `_run` and a PATCHED
# `archived_selected_report`, because the retained capture's archived report carries
# neither the `Symbol:`/`Period:` settings nor the kernel's own
# `InpAttestationAttemptId=<id>` input cell. The fixture below closes that gap on the
# FIXTURE side instead of the reader side: it renders the same native report WITH
# those settings, binds them by a REAL receipt over those exact bytes, and lets
# `_selected_revalidation` reach `archived_selected_report` unpatched.
#
# The persisted `winner-revalidation` association is deliberately ABSENT -- the only
# reachable form of "the persisted run is missing", since `candidate_backtests.
# backtest_id` is `NOT NULL` and FK-enforced while both sides are write-once. With no
# association `_run` resolves no run, so the selected curve comes from the archive.
# ---------------------------------------------------------------------------

_F2_DISPATCHED_AT = "2026-08-03T09:00:00Z"
_F2_CLAIMED_AT = "2026-08-03T09:30:00Z"
_F2_RECEIPT_AT = "2026-08-03T10:00:00Z"
_F2_COMMITTED_AT = "2026-08-03T11:00:00Z"
_F2_CLAIM_TOKEN = "b" * 64
_F2_PARAMETERS = {"period": 14}


def _f2_archived_report_bytes(
    report: BacktestReport, *, reservation: object, attempt_id: str,
    symbol: str = "EURUSD", window_shift_days: int = 0,
) -> bytes:
    """One native rendering carrying the settings the REAL archive reader verifies.

    `render_native_report` reproduces the summary and deal tables, which is all the
    typed parse needs. The archive reader additionally requires the `Symbol:` and
    `Period:` settings rows, a cell literally reading
    `InpAttestationAttemptId=<attempt_id>`, and one `<key>=<value>` cell per effective
    parameter -- the rows a real MT5 report leaves behind.

    `window_shift_days` is the strict-boundary control. The receipt still attests
    these exact bytes, so only the reader's own window comparison can refuse them.
    """
    window_from = datetime.fromisoformat(reservation.requested_window_from_utc.removesuffix("Z"))
    window_to = datetime.fromisoformat(reservation.requested_window_to_utc.removesuffix("Z"))
    start = (window_from + timedelta(days=window_shift_days)).strftime("%Y.%m.%d")
    end = (window_to + timedelta(days=window_shift_days)).strftime("%Y.%m.%d")
    settings = "".join(
        f"<tr><td>{label}</td><td>{value}</td></tr>"
        for label, value in (
            ("Symbol:", symbol),
            ("Period:", f"{reservation.requested_period} ({start} - {end})"),
        )
    )
    inputs = "".join(
        f"<tr><td>{cell}</td></tr>"
        for cell in (
            f"{_ATTEMPT_INPUT}{attempt_id}",
            *(
                f"{key}={value}"
                for key, value in json.loads(reservation.requested_parameters_json).items()
            ),
        )
    )
    text = render_native_report(report).decode("utf-16")
    return re.sub(
        r"(<table[^>]*>)", lambda match: match[1] + settings + inputs, text, count=1, flags=re.I
    ).encode("utf-16")


def _f2_archived_selected_capture(
    root: Path, *, drawdown: float, symbol: str = "EURUSD",
    window_shift_days: int = 0, calibrate: bool = True,
) -> SimpleNamespace:
    """One controlled capture whose only selected measurement is the archived report."""
    root.mkdir(parents=True, exist_ok=True)
    # Production shape: the reader confines `<artifact_root>/tester_jobs/professional/`,
    # and the producers write into `<jobs_cwd>/professional/<attempt_id>`, so the jobs
    # root IS `<artifact_root>/tester_jobs`.
    jobs_cwd = root / "tester_jobs"
    connection = db.connect(root / "f2-archive.db")
    campaign = _make_campaign(connection, campaign_id="camp_f2_archive")
    strategy = _register_strategy(connection, strategy_id="strat_f2_archive", magic=951_001)
    candidate = _make_candidate_at_smoke_test_passed(
        connection, campaign=campaign, candidate_id="cand_f2_archive", strategy=strategy
    )
    configs = _configs()
    artifacts = dataclasses.replace(
        _artifacts(), design_id=f"funnel-{candidate.id}", jobs_cwd=jobs_cwd
    )
    profile = _bind_professional_profile(connection, campaign, configs)
    report = _with_opening(_make_profitable_report(n_trades=40, max_drawdown=drawdown))
    _authenticated_deps(
        connection, campaign=campaign, candidate=candidate, artifacts=artifacts,
        configs=configs, base=FakeTester([report]).deps(), report=report,
    )
    from rtb.orchestrator.driver import required_evaluation_windows
    from rtb.orchestrator.producers import _reservation
    from rtb.storage.evidence import _attempt_material

    # `_reservation` binds a request the tick-data authority will accept, so the window
    # is one the bound profile's manifest actually pins rather than an invented range.
    window_from_utc, window_to_utc = required_evaluation_windows(campaign, configs)[0]
    reservation = _reservation(
        connection, campaign, candidate, artifacts, dict(_F2_PARAMETERS),
        stage=_SELECTED, ordinal=1,
        from_date=date.fromisoformat(window_from_utc[:10]),
        to_date=date.fromisoformat(window_to_utc[:10]),
    )
    # The attempt id is a pure function of the reservation, so the archived bytes can
    # name the attempt the receipt is about BEFORE the attempt row exists.
    attempt_id = _attempt_material(
        candidate_id=candidate.id, stage=_SELECTED, ordinal=1, identity=reservation
    )[0]
    attested = _f2_archived_report_bytes(
        report, reservation=reservation, attempt_id=attempt_id,
        symbol=symbol, window_shift_days=window_shift_days,
    )
    # The SAME receipt construction the real boundary uses, over THESE bytes.
    funnel = _PublishingFunnel(profile, {_SELECTED: report})
    funnel._stage = _SELECTED
    funnel._attested[_SELECTED] = attested
    receipt = funnel._receipt(reservation, _F2_RECEIPT_AT)
    report_sha256 = hashlib.sha256(attested).hexdigest()
    assert receipt.report_sha256 == report_sha256
    report_path = jobs_cwd / "professional" / attempt_id / "report.htm"
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_bytes(attested)

    outcome_json = json.dumps(
        {
            "accepted": True,
            "max_drawdown": report.metrics.max_drawdown,
            "net_profit": report.metrics.total_net_profit,
            "report_sha256": report_sha256,
            "status": "completed",
            "total_trades": report.metrics.total_trades,
        },
        sort_keys=True, separators=(",", ":"),
    )
    attempts = ProfessionalAttemptRepository(connection)
    assert attempts.reserve(
        candidate_id=candidate.id, stage=_SELECTED, ordinal=1, identity=reservation,
        dispatched_at_utc=_F2_DISPATCHED_AT, shortlist_position=1, retry_ordinal=1,
    ).attempt_id == attempt_id
    attempts.claim_execution_durable(
        attempt_id, claim_token=_F2_CLAIM_TOKEN, claimed_at_utc=_F2_CLAIMED_AT
    )
    attempts.commit(
        attempt_id, outcome_json=outcome_json, verdict="PASS", receipt=receipt,
        committed_at_utc=_F2_COMMITTED_AT, execution_claim_token=_F2_CLAIM_TOKEN,
    )
    FunnelCalibrationRepository(connection).append_attempt(
        candidate_id=candidate.id, shortlist_position=1, model1_ordinal=1,
        parameters_json=reservation.requested_parameters_json, model1_objective=1.0,
        professional_attempt_id=attempt_id, model4_objective=1.0, verdict="PASS",
        receipt=receipt, recorded_at_utc=_F2_COMMITTED_AT,
    )
    if calibrate:
        # ONE trigger is dropped for THIS seeded row, and only this one. Its other
        # clauses are satisfied by real writes -- the pinned campaign fidelity policy
        # and the committed decisive attempt -- but its `staged_promotions` clause
        # would drag the whole staged-optimization plan, screening root and promotion
        # authority into a unit that is about the ARCHIVE READER. No reader,
        # projection, receipt or repository under test is patched or bypassed.
        connection.execute(
            "DROP TRIGGER IF EXISTS funnel_calibration_requires_complete_attempts"
        )
        policy_sha256 = connection.execute(
            "SELECT policy_sha256 FROM campaign_execution_fidelity_policies "
            "WHERE campaign_id=?", (campaign.id,)
        ).fetchone()[0]
        connection.execute(
            "INSERT INTO funnel_calibration_results "
            "(candidate_id,campaign_id,outcome,selected_shortlist_position,"
            "selected_parameters_json,model1_winner_model4_rank,first_choice_relative_loss,"
            "policy_sha256,recorded_at_utc) VALUES (?,?,'FIRST_PASS',1,?,1,0.0,?,?)",
            (candidate.id, campaign.id, reservation.requested_parameters_json,
             policy_sha256, _F2_COMMITTED_AT),
        )
    return SimpleNamespace(
        connection=connection, artifact_root=root, report_path=report_path,
        report_sha256=report_sha256, attempt_id=attempt_id,
        candidate_db_id=candidate.id, campaign=campaign, report=report,
        requested_parameters=dict(_F2_PARAMETERS),
    )


def _f2_selected(capture: SimpleNamespace) -> dict:
    """The projection under test, with NO patched reader and NO patched `_run`."""
    try:
        return report_projection._selected_revalidation(
            capture.connection, capture.candidate_db_id, capture.artifact_root
        )
    finally:
        capture.connection.close()


def test_the_real_archive_reader_serves_the_selected_ratio_path_when_the_persisted_run_is_missing(
    tmp_path: Path,
) -> None:
    capture = _f2_archived_selected_capture(tmp_path, drawdown=-5.0)
    before = hashlib.sha256(capture.report_path.read_bytes()).hexdigest()
    selected = _f2_selected(capture)
    after = hashlib.sha256(capture.report_path.read_bytes()).hexdigest()

    # The reader's own input is untouched by the read, and it is the attested bytes.
    assert before == after == capture.report_sha256
    assert selected["available"] is True
    # Served from the receipt-bound archive, not from a persisted backtest row, and the
    # absent association is reported as absent rather than invented.
    assert selected["backtest_id"] is None
    assert selected["stage"] is None
    # The invalid drawdown stays RAW; only the DERIVED ratio is withheld.
    assert selected["metrics"]["max_drawdown"] == -5.0
    assert selected["metrics"]["return_to_max_drawdown"] is None
    assert selected["artifact_provenance"] == {
        "kind": "receipt_hash_bound_native_archive", "sha256": capture.report_sha256,
    }
    # Exact attribution: the same attempt, its own effective parameters, Model4.
    assert selected["receipt_context"]["available"] is True
    assert selected["attempt"]["attempt_id"] == capture.attempt_id
    assert selected["model"] == "M4"
    assert selected["parameters"]["values"] == capture.requested_parameters
    assert selected["parameters"]["source"] == "authenticated_effective_parameters"
    assert selected["curve_attempt_binding_available"] is True
    assert selected["curve_authentication"]["status"] == "authenticated"


def test_authenticated_archive_detail_keeps_retained_extension_absent(tmp_path: Path) -> None:
    capture = _f2_archived_selected_capture(tmp_path, drawdown=100.0)
    conn = capture.connection
    try:
        before = conn.total_changes
        selected = report_projection._selected_revalidation(
            conn, capture.candidate_db_id, capture.artifact_root,
        )
        report_projection._attach_role_snapshots(
            conn, candidate_db_id=capture.candidate_db_id,
            exploratory_is={}, selected=selected, final={},
        )
        detail = selected["archive_detail"]
        assert detail["available"] is True
        assert detail["role"] == "selected_is"
        assert detail["attempt_id"] == capture.attempt_id
        assert detail["report_sha256"] == capture.report_sha256
        values = {item["field"]: item for item in detail["summary"]["values"]}
        assert values["net_profit"]["value"] == selected["metrics"]["total_net_profit"]
        assert values["return_to_max_drawdown"]["value"] == 10.0
        assert values["native_total_trades"]["value"] == selected["metrics"]["total_trades"]
        assert values["native_total_trades"]["count_basis"] == "native_mt5_trades"
        assert values["trade_count"]["value"] == selected["metrics"]["total_trades"]
        assert values["trade_count"]["count_basis"] == "closing_deal_rows"
        assert "completed_trade_count" not in values
        assert values["max_stagnation_days"]["status"] == "available"
        assert selected["snapshot"]["available"] is False
        assert selected["snapshot"]["identity"] is None
        assert conn.total_changes == before
        assert hashlib.sha256(capture.report_path.read_bytes()).hexdigest() == capture.report_sha256
    finally:
        conn.close()


@pytest.mark.parametrize("tamper", ["missing", "hash", "calibration", "window", "symbol"])
def test_archive_detail_is_not_admitted_without_its_authenticated_source(
    tmp_path: Path, tamper: str,
) -> None:
    capture = _f2_archived_selected_capture(
        tmp_path, drawdown=100.0, calibrate=tamper != "calibration",
        **({"window_shift_days": 7} if tamper == "window"
           else {"symbol": "XAUUSD"} if tamper == "symbol" else {}),
    )
    if tamper == "missing":
        capture.report_path.unlink()
    elif tamper == "hash":
        capture.report_path.write_bytes(capture.report_path.read_bytes() + b"tampered")
    selected = _f2_selected(capture)
    assert not selected.get("archive_detail", {}).get("available", False)
    assert selected["available"] is False


@pytest.mark.parametrize(("drawdown", "ratio"), [(100.0, 10.0), (0.0, None)])
def test_the_real_archive_reader_keeps_the_ratio_truthful_for_positive_and_zero_drawdown(
    tmp_path: Path, drawdown: float, ratio: float | None,
) -> None:
    """The strict boundary on both sides: a real ratio, and a genuinely undefined one."""
    capture = _f2_archived_selected_capture(tmp_path, drawdown=drawdown)
    selected = _f2_selected(capture)

    assert selected["available"] is True
    assert selected["metrics"]["max_drawdown"] == drawdown
    assert selected["metrics"]["return_to_max_drawdown"] == ratio


@pytest.mark.parametrize(
    "knobs",
    [{"window_shift_days": 7}, {"symbol": "XAUUSD"}],
    ids=["window", "symbol"],
)
def test_the_real_archive_reader_refuses_an_attested_report_whose_attribution_differs(
    tmp_path: Path, knobs: dict,
) -> None:
    """Mismatch controls: the hash still matches, so only the reader's own checks refuse."""
    capture = _f2_archived_selected_capture(tmp_path, drawdown=-5.0, **knobs)
    selected = _f2_selected(capture)

    # The receipt attests THESE bytes, so the digest cannot be what refuses them.
    assert hashlib.sha256(capture.report_path.read_bytes()).hexdigest() == capture.report_sha256
    assert selected["receipt_context"]["available"] is True
    # The reader refuses the measurement; the authenticated context is still reported.
    assert selected["available"] is False
    assert selected["unavailable_reason"] == "bound backtest is unavailable"
    assert selected["curve_attempt_binding_available"] is False
    assert selected["attempt"]["attempt_id"] == capture.attempt_id


def test_the_selected_projection_stays_recorded_only_without_a_persisted_calibration(
    tmp_path: Path,
) -> None:
    """Unknown context: an archived report alone grants no attribution and no curve."""
    capture = _f2_archived_selected_capture(tmp_path, drawdown=-5.0, calibrate=False)
    selected = _f2_selected(capture)

    assert selected["receipt_context"]["available"] is False
    assert selected["authentication"]["status"] == "recorded_only"
    assert selected["available"] is False
    # Nothing was measured here, so no curve and no artifact claim is served either.
    assert "metrics" not in selected


def test_a_role_never_answers_with_another_roles_extension(
    conn: sqlite3.Connection, tmp_path: Path,
) -> None:
    drive = _drive(conn, name="u3roles", jobs_root=tmp_path / "jobs")
    candidate = drive.candidate
    initial, selected, final = _rows(conn)
    assert snapshot_projection(
        conn, selected[3],
        association=SnapshotAssociation(
            role=RunRole.INITIAL_IS, stage="in-sample", candidate_id=candidate.candidate_id,
            run_identity=selected[4],
        ),
    )["available"] is False
    for attempt in (None, final[2]):
        assert snapshot_projection(
            conn, final[3],
            association=SnapshotAssociation(
                role=RunRole.SELECTED_IS, stage=_SELECTED, attempt_identity=attempt,
                candidate_id=candidate.candidate_id, run_identity=final[4],
            ),
        )["available"] is False
    # No role answers for another candidate, even on a run it shares.
    for row, role, stage in ((selected, RunRole.SELECTED_IS, _SELECTED),
                             (final, RunRole.FINAL_OOS, _OUT_OF_SAMPLE)):
        assert snapshot_projection(
            conn, row[3],
            association=SnapshotAssociation(
                role=role, stage=stage, attempt_identity=row[2],
                candidate_id="candidate-somebody-else", run_identity=row[4],
            ),
        )["available"] is False
    # And the role the reader was NOT asked about is still the initial one.
    assert initial[1] == "initial_is"
    assert [row[1] for row in _rows(conn)] == [
        "initial_is", "selected_is", "final_oos"
    ]
    # An UNRESOLVED professional source is an explicit absence, never a professional
    # extension: the reader refuses to answer rather than falling back to some other
    # run, some other role's row, or the exploratory baseline.
    for role, stage in ((RunRole.SELECTED_IS, _SELECTED), (RunRole.FINAL_OOS, _OUT_OF_SAMPLE)):
        unresolved = report_projection._professional_role_snapshot_detail(
            conn, report_projection.get_report_detail(conn, candidate.candidate_id)[
                "selected_model4_is" if role is RunRole.SELECTED_IS else "final_oos"
            ],
            candidate_db_id=candidate.id, role=role, stage=stage, attempt_id=None,
        )
        assert unresolved["available"] is False
        assert unresolved["unavailable_detail"] == (
            "authenticated_professional_source_is_unresolved"
        )
        assert unresolved["summary"] == absent_summary_payload()


# --------------------------------------------------------------------------- #
# Recovery and replay: the same evidence, found again without a rerun
# --------------------------------------------------------------------------- #


def test_a_boundary_that_publishes_nothing_recovers_both_roles_from_their_report(
    conn: sqlite3.Connection, tmp_path: Path,
) -> None:
    drive = _drive(conn, name="u3recover", jobs_root=tmp_path / "jobs", publishes=False)
    # Zero fresh publications, and exactly the two Model4 executions the pipeline
    # always performs: recovering the bytes costs NO extra native work.
    assert drive.funnel.published == []
    assert [call.stage for call in drive.funnel.calls] == [_SELECTED, _FINAL]
    rows = _rows(conn)
    assert [row[1] for row in rows] == ["initial_is", "selected_is", "final_oos"]
    for stage, role in ((_SELECTED, "selected_is"), (_OUT_OF_SAMPLE, "final_oos")):
        row = next(item for item in rows if item[0] == stage)
        assert row[1] == role
        path = professional_attempt_report_path(drive.artifacts.jobs_cwd, row[2])
        assert hashlib.sha256(path.read_bytes()).hexdigest() == row[5]

    # A COMMITTED replay reuses the RETAINED extension. The report files this drive
    # wrote are deleted first, so the database -- not the filesystem -- answers, and
    # the first creation timestamp survives untouched.
    selected = next(item for item in rows if item[0] == _SELECTED)
    before = snapshot_identity_rows(conn, selected[3])
    for path in (tmp_path / "jobs").rglob("report.htm"):
        path.unlink()
    parameters = conn.execute(
        "SELECT selected_parameters_json FROM funnel_calibration_results WHERE candidate_id=?",
        (drive.candidate.id,),
    ).fetchone()[0]
    replayed = driver._selected_revalidation_backtest_id(
        conn, candidate=drive.candidate, binding=_binding(drive.artifacts, drive.strategy),
        selected_parameters_json=parameters, now_fn=lambda: "2024-03-01T00:00:00Z",
        require_report=False, campaign=drive.campaign, artifacts=drive.artifacts, capture=None,
    )
    assert replayed == (selected[3], selected[2])
    after = snapshot_identity_rows(conn, selected[3])
    assert after == before
    assert len(after) == 1
    assert after[0].snapshot_created_at_utc == before[0].snapshot_created_at_utc
    assert CandidateBacktestRepository(conn).get(drive.candidate.id, _SELECTED) == selected[3]


def test_a_sealed_recovery_rebuilds_the_same_extension_without_a_rerun(
    conn: sqlite3.Connection, tmp_path: Path,
) -> None:
    """The final role's recovery read is deterministic and idempotent.

    The sealed-recovery path never calls the boundary, so those bytes have to be
    found again from the program-owned report. This asserts the finding itself: the
    same authenticated facts rebuild byte-identical payloads, and recording them
    again against the already-ingested run is a zero-write no-op that keeps the
    first creation timestamp.
    """
    drive = _drive(conn, name="u3sealed", jobs_root=tmp_path / "jobs")
    final = next(row for row in _rows(conn) if row[0] == _OUT_OF_SAMPLE)
    attempt = FinalOosRepository(conn).active_attempt(
        campaign_id=drive.campaign.id, candidate_id=drive.candidate.id
    )
    authenticated = ProfessionalAttemptRepository(conn).require_passing_attempt(
        attempt_id=attempt.attempt_id, candidate_id=drive.candidate.id,
        stage=FinalOosRepository.STAGE,
    )
    report = _report_from_payload(
        json.loads(authenticated.outcome_json or "{}")["report"]
    )
    receipt = ExecutionReceipt.from_json(authenticated.receipt_json or "")
    binding = _binding(drive.artifacts, drive.strategy)
    stage_binding = CandidateStageBinding(
        candidate_id=drive.candidate.id, stage=_OUT_OF_SAMPLE,
        recorded_at_utc="2024-03-01T00:00:00Z",
    )

    def rebuild():
        return driver._professional_snapshot_write(
            conn, capture=None, role=RunRole.FINAL_OOS, stage=_OUT_OF_SAMPLE,
            attempt_id=attempt.attempt_id, report=report, binding=binding,
            stage_binding=stage_binding, receipt=receipt, campaign=drive.campaign,
            candidate=drive.candidate, artifacts=drive.artifacts,
            recorded_at_utc="2024-03-01T00:00:00Z",
        )

    first = rebuild()
    assert first is not None
    before = snapshot_identity_rows(conn, final[3])
    second = rebuild()
    assert second is not None
    assert first.snapshot_json == second.snapshot_json
    assert first.rich_json == second.rich_json
    assert first.raw_report == second.raw_report
    ingested = ingest_report(
        conn, report, binding, ingested_at_utc="2024-03-01T00:00:00Z",
        candidate_stage=stage_binding, snapshot=second,
    )
    assert ingested.created is False
    assert ingested.backtest_id == final[3]
    assert snapshot_identity_rows(conn, final[3]) == before
    assert run_hash(report, binding, stage_binding) == final[4]
    # No extra out-of-sample reservation: the campaign still holds exactly one.
    assert conn.execute(
        "SELECT COUNT(*) FROM oos_results WHERE campaign_id=?", (drive.campaign.id,)
    ).fetchone() == (1,)


def test_a_raising_report_sink_cannot_change_the_professional_evidence(
    conn: sqlite3.Connection, tmp_path: Path,
) -> None:
    """Reporting is presentation: the retained evidence does not depend on it."""
    drive = _drive(
        conn, name="u3sink", jobs_root=tmp_path / "jobs", sink=_ExplodingSink()
    )
    assert drive.outcome.kind is OutcomeKind.APPROVED
    rows = _rows(conn)
    assert [row[1] for row in rows] == ["initial_is", "selected_is", "final_oos"]
    for row in rows:
        assert snapshot_projection(
            conn, row[3],
            association=SnapshotAssociation(
                role=RunRole(row[1]), stage=row[0], attempt_identity=row[2] or None,
                candidate_id=drive.candidate.candidate_id, run_identity=row[4],
            ),
        )["available"] is True


def test_a_fault_inside_the_professional_ingest_rolls_back_and_the_retry_retains(
    conn: sqlite3.Connection, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The extension commits WITH its run, so an injected failure in that transaction
    leaves no partial extension, no stage binding and no spent out-of-sample look --
    and the retry then completes without re-dispatching a single Model4 run."""
    observed: dict[str, int] = {}
    from rtb.storage import ingest as ingest_module

    record_snapshot = ingest_module.record_snapshot

    def explode(
        connection: sqlite3.Connection,
        *,
        expected_stage: str | None = None,
        **kwargs: object,
    ) -> object:
        # ONLY the selected role's association is injected; the initial full-window
        # run's own extension must still commit, or the premise would be about a
        # drive that never reached the professional seam at all.
        if expected_stage != _SELECTED:
            return record_snapshot(connection, expected_stage=expected_stage, **kwargs)
        observed["in_transaction"] = int(connection.in_transaction)
        observed["backtests"] = connection.execute("SELECT COUNT(*) FROM backtests").fetchone()[0]
        raise StorageError("injected failure inside the professional ingestion transaction")

    monkeypatch.setattr(ingest_module, "record_snapshot", explode)
    drive = _drive(
        conn, name="u3atomic", jobs_root=tmp_path / "jobs", allowed=(StorageError,)
    )
    assert isinstance(drive.outcome, StorageError)
    assert observed["in_transaction"] == 1 and observed["backtests"] >= 1, observed
    assert [row[1] for row in _rows(conn)] == ["initial_is"]
    assert CandidateBacktestRepository(conn).get(drive.candidate.id, _SELECTED) is None
    assert conn.execute("SELECT COUNT(*) FROM oos_results").fetchone() == (0,)
    assert CandidateRepository(conn).get(drive.candidate.candidate_id).state != (
        CandidateState.APPROVED_FOR_DEMO.value
    )

    # The retry converges: the failed transaction left no half-written run behind,
    # the already-committed revalidation attempt is REPLAYED rather than re-executed,
    # and the final OOS -- which the failed drive never reached -- runs exactly once.
    dispatched = list(drive.funnel.calls)
    monkeypatch.undo()
    retry = _run(
        conn, campaign=drive.campaign, candidate=drive.candidate, strategy=drive.strategy,
        deps=drive.deps, artifacts=drive.artifacts, configs=drive.configs,
    )
    assert retry.kind is OutcomeKind.APPROVED
    assert [call.stage for call in dispatched] == [_SELECTED]
    stages = [call.stage for call in drive.funnel.calls]
    assert stages.count(_SELECTED) == 1 and stages.count(_FINAL) == 1, stages
    assert [row[1] for row in _rows(conn)] == ["initial_is", "selected_is", "final_oos"]


def test_a_historical_run_without_any_bytes_keeps_its_extension_free_behaviour(
    conn: sqlite3.Connection, tmp_path: Path,
) -> None:
    drive = _drive(
        conn, name="u3legacy", jobs_root=tmp_path / "jobs", publishes=False, tamper="absent"
    )
    assert drive.funnel.published == []
    # Exactly the initial role: no fresh capture, no retained row and no surviving
    # file is an explicit absence, never a manufactured metric or a GET backfill.
    assert [row[1] for row in _rows(conn)] == ["initial_is"]
    assert CandidateRepository(conn).get(drive.candidate.candidate_id).state == (
        CandidateState.APPROVED_FOR_DEMO.value
    )


def test_a_legacy_receipt_without_reservation_evidence_keeps_absence_as_absence(
    conn: sqlite3.Connection, tmp_path: Path,
) -> None:
    """The OTHER half of absence: a receipt that never had the new fields.

    A committed attempt whose receipt row predates the reservation/post-run fields
    has no observed window to head a report identity with, and this attempt kept no
    raw bytes either -- no fresh capture, no retained row, no report file. Those two
    facts are one shape, so absence is decided before that context is read and the
    legacy attempt stays extension-free rather than failing the run that already
    measured it. Nothing is invented here: the receipt keeps exactly the fields its
    own committed row holds.
    """
    drive = _drive(
        conn, name="u3legacyreceipt", jobs_root=tmp_path / "jobs",
        publishes=False, tamper="absent",
    )
    attempt_id = _final_attempt_id(conn, drive.candidate.id)
    authenticated = ProfessionalAttemptRepository(conn).require_passing_attempt(
        attempt_id=attempt_id, candidate_id=drive.candidate.id,
        stage=FinalOosRepository.STAGE,
    )
    report = _report_from_payload(
        json.loads(authenticated.outcome_json or "{}")["report"]
    )
    receipt = ExecutionReceipt.from_json(authenticated.receipt_json or "")
    assert receipt.reservation_identity is not None and receipt.post_run_evidence is not None
    legacy = ExecutionReceipt.from_json(
        json.dumps(
            {
                **json.loads(receipt.canonical_json()),
                "schema_version": 1,
                "reservation_identity": None,
                "post_run_evidence": None,
            },
            sort_keys=True,
            separators=(",", ":"),
        )
    )
    assert legacy.reservation_identity is None and legacy.post_run_evidence is None
    assert not professional_attempt_report_path(drive.artifacts.jobs_cwd, attempt_id).is_file()

    before = _rows(conn)
    assert driver._professional_snapshot_write(
        conn, capture=None, role=RunRole.FINAL_OOS, stage=_OUT_OF_SAMPLE,
        attempt_id=attempt_id, report=report,
        binding=_binding(drive.artifacts, drive.strategy),
        stage_binding=CandidateStageBinding(
            candidate_id=drive.candidate.id, stage=_OUT_OF_SAMPLE,
            recorded_at_utc="2024-03-01T00:00:00Z",
        ),
        receipt=legacy, campaign=drive.campaign, candidate=drive.candidate,
        artifacts=drive.artifacts, recorded_at_utc="2024-03-01T00:00:00Z",
    ) is None
    assert _rows(conn) == before


# --------------------------------------------------------------------------- #
# Refusals: a fresh report that is not this run stops the drive
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize("tamper", ["absent", "foreign_marker"])
def test_a_fresh_report_that_is_absent_or_foreign_refuses_before_any_commit(
    conn: sqlite3.Connection, tmp_path: Path, tamper: str,
) -> None:
    """The selected role is the first professional execution, and it refuses.

    A boundary whose report is gone, or whose own inputs name another attempt,
    cannot publish what the driver would retain. The whole drive stops: no
    professional extension, no candidate-stage binding, and the campaign's single
    out-of-sample look is NOT spent.
    """
    drive = _drive(
        conn, name=f"u3{tamper}", jobs_root=tmp_path / "jobs", tamper=tamper
    )
    assert drive.outcome.kind is not OutcomeKind.APPROVED
    assert drive.outcome.final_state != CandidateState.APPROVED_FOR_DEMO.value
    assert [row[1] for row in _rows(conn)] == ["initial_is"]
    assert CandidateBacktestRepository(conn).get(drive.candidate.id, _SELECTED) is None
    assert conn.execute("SELECT COUNT(*) FROM oos_results").fetchone() == (0,)
    # The refusal is the ATTEMPT's own recorded technical failure, so the run's
    # state stays honest rather than silently extension-free.
    assert conn.execute(
        "SELECT COUNT(*) FROM professional_stage_attempts WHERE candidate_id=? "
        "AND stage='winner-revalidation' AND verdict='INCONCLUSIVE'",
        (drive.candidate.id,),
    ).fetchone()[0] >= 1


def test_the_final_role_refuses_a_replaced_report_after_the_selected_role_succeeds(
    conn: sqlite3.Connection, tmp_path: Path,
) -> None:
    """A tampered FINAL report refuses even though the selected run retained fine."""
    reports = _default_reports()
    file_only = {_FINAL: render_native_report(_make_profitable_report(n_trades=9))}
    with pytest.raises(SnapshotEvidenceError, match="digest"):
        _drive(
            conn, name="u3finalrefuse", jobs_root=tmp_path / "jobs", reports=reports,
            file_only=file_only,
        )
    # The selected extension is legitimate evidence and stays; the final role has
    # none, and the campaign's look was never recorded.
    assert [row[1] for row in _rows(conn)] == ["initial_is", "selected_is"]
    assert conn.execute("SELECT COUNT(*) FROM oos_results").fetchone() == (0,)


def test_a_receipt_without_post_run_evidence_refuses_once_bytes_exist(
    conn: sqlite3.Connection, tmp_path: Path,
) -> None:
    """Same attempt, same report, same association -- only the context is gone.

    Absence is not available as an answer here: the retained row and the report file
    are both present, so the run refuses rather than heading retained bytes with an
    invented window. The receipt's own context is then supplied again and the very
    same call retains, which is what makes this a statement about the missing
    metadata instead of about unusable bytes.
    """
    drive = _drive(conn, name="u3missingcontext", jobs_root=tmp_path / "jobs")
    attempt_id = _final_attempt_id(conn, drive.candidate.id)
    authenticated = ProfessionalAttemptRepository(conn).require_passing_attempt(
        attempt_id=attempt_id, candidate_id=drive.candidate.id,
        stage=FinalOosRepository.STAGE,
    )
    report = _report_from_payload(
        json.loads(authenticated.outcome_json or "{}")["report"]
    )
    receipt = ExecutionReceipt.from_json(authenticated.receipt_json or "")
    binding = _binding(drive.artifacts, drive.strategy)

    def write(value: ExecutionReceipt) -> object:
        return driver._professional_snapshot_write(
            conn, capture=None, role=RunRole.FINAL_OOS, stage=_OUT_OF_SAMPLE,
            attempt_id=attempt_id, report=report, binding=binding,
            stage_binding=CandidateStageBinding(
                candidate_id=drive.candidate.id, stage=_OUT_OF_SAMPLE,
                recorded_at_utc="2024-03-01T00:00:00Z",
            ),
            receipt=value, campaign=drive.campaign, candidate=drive.candidate,
            artifacts=drive.artifacts, recorded_at_utc="2024-03-01T00:00:00Z",
        )

    assert professional_attempt_report_path(drive.artifacts.jobs_cwd, attempt_id).is_file()
    before = _rows(conn)
    with pytest.raises(DegradedInputError, match="post-run evidence"):
        write(dataclasses.replace(receipt, post_run_evidence=None))
    assert _rows(conn) == before
    assert write(receipt) is not None


def test_the_capture_channel_and_the_recovery_read_refuse_unusable_bytes(
    tmp_path: Path,
) -> None:
    report = _make_profitable_report(n_trades=55, max_drawdown=10.0)
    raw = render_native_report(report)
    parsed = parse_report_bytes(raw)
    digest = hashlib.sha256(raw).hexdigest()
    attempt_id = "d" * 64
    path = tmp_path / "report.htm"
    path.write_bytes(raw)

    # The real bytes are accepted, and publishing them twice is a no-op.
    capture = FreshProfessionalReportCapture()
    assert capture.capture(
        attempt_id=attempt_id, report_path=path, expected_sha256=digest, report=parsed
    ).raw == raw
    assert capture.capture(
        attempt_id=attempt_id, report_path=path, expected_sha256=digest, report=parsed
    ).raw == raw
    assert capture.take(attempt_id) is not None
    assert capture.take("e" * 64) is None

    # ABSENT is a refusal for a fresh publication: the execution already happened,
    # so its bytes cannot simply be declared missing.
    with pytest.raises(SnapshotEvidenceError, match="absent"):
        FreshProfessionalReportCapture().capture(
            attempt_id=attempt_id, report_path=tmp_path / "never-written.htm",
            expected_sha256=digest, report=parsed,
        )
    # A DIFFERENT measurement fails the digest...
    other = render_native_report(_make_profitable_report(n_trades=7))
    path.write_bytes(other)
    with pytest.raises(SnapshotEvidenceError, match="digest"):
        FreshProfessionalReportCapture().capture(
            attempt_id=attempt_id, report_path=path, expected_sha256=digest, report=parsed
        )
    # ...a report whose OWN inputs name another attempt is refused even when the run
    # attests exactly those bytes...
    foreign = _with_attempt_marker(raw, "f" * 64)
    path.write_bytes(foreign)
    with pytest.raises(SnapshotEvidenceError, match="attestation attempt"):
        FreshProfessionalReportCapture().capture(
            attempt_id=attempt_id, report_path=path,
            expected_sha256=hashlib.sha256(foreign).hexdigest(),
            report=parse_report_bytes(foreign),
        )
    # ...a run that attests no digest at all cannot authorize retention...
    path.write_bytes(raw)
    with pytest.raises(SnapshotEvidenceError, match="attests no report digest"):
        FreshProfessionalReportCapture().capture(
            attempt_id=attempt_id, report_path=path, expected_sha256=None, report=parsed
        )
    # ...and the same facts published for one attempt cannot be replaced later.
    channel = FreshProfessionalReportCapture()
    channel.capture(
        attempt_id=attempt_id, report_path=path, expected_sha256=digest, report=parsed
    )
    path.write_bytes(other)
    with pytest.raises(SnapshotEvidenceError, match="different report bytes"):
        channel.capture(
            attempt_id=attempt_id, report_path=path,
            expected_sha256=hashlib.sha256(other).hexdigest(),
            report=parse_report_bytes(other),
        )

    # The RECOVERY read distinguishes absence from corruption: `None` means only
    # "no such file", and every other defect refuses.
    assert read_native_report_bytes(
        tmp_path / "gone.htm", report=parsed, expected_sha256=digest, attempt_id=attempt_id
    ) is None
    path.write_bytes(other)
    with pytest.raises(SnapshotEvidenceError):
        read_native_report_bytes(
            path, report=parsed, expected_sha256=digest, attempt_id=attempt_id
        )
    assert verify_retained_report_bytes(
        raw, report=parsed, expected_sha256=digest, attempt_id=attempt_id, locator="fixture"
    ).raw == raw


# --------------------------------------------------------------------------- #
# The accepted SHORTLIST POSITION, not the first attempt that looks passing
# --------------------------------------------------------------------------- #


def test_the_selected_role_uses_the_accepted_second_shortlist_position(
    conn: sqlite3.Connection, tmp_path: Path,
) -> None:
    """A point-one failure promotes point two, and point two is what is retained."""
    refused_point = _make_profitable_report(n_trades=40)
    accepted_point = _make_profitable_report(n_trades=57, max_drawdown=10.0)
    reports = {_SELECTED: accepted_point, _FINAL: _default_reports()[_FINAL]}
    seen = {"selected": 0}

    class _TwoPointFunnel(_PublishingFunnel):
        def __call__(self, **kwargs: object) -> object:
            if str(kwargs["stage"]) == _SELECTED:
                seen["selected"] += 1
                chosen = refused_point if seen["selected"] == 1 else accepted_point
                self._attested = {**self._attested, _SELECTED: render_native_report(chosen)}
            return super().__call__(**kwargs)

    drive = _drive(
        conn, name="u3point2", jobs_root=tmp_path / "jobs", reports=reports,
        funnel_factory=_TwoPointFunnel, allowed=(InputBindingError,),
    )
    # A PRE-EXISTING, UNRELATED finding this unit does not own and does not fix:
    # accepting the SECOND shortlist position rewrites the candidate's effective
    # parameters to that point, and the post-OOS replay then re-validates the frozen
    # sensitivity aggregate against the NEW parameters and refuses. Everything this
    # test is about -- the calibration pointer, the Model4 executions, the accepted
    # attempt's own bytes -- is committed before that later step runs.
    if isinstance(drive.outcome, BaseException):
        assert "persisted sensitivity evidence" in str(drive.outcome)
    assert seen["selected"] == 2
    position = conn.execute(
        "SELECT selected_shortlist_position FROM funnel_calibration_results WHERE candidate_id=?",
        (drive.candidate.id,),
    ).fetchone()[0]
    assert position == 2
    first_attempt = conn.execute(
        "SELECT attempt_id FROM professional_stage_attempts WHERE candidate_id=? "
        "AND stage='winner-revalidation' ORDER BY ordinal LIMIT 1",
        (drive.candidate.id,),
    ).fetchone()[0]
    accepted_attempt = _selected_attempt_id(conn, drive.candidate.id)
    assert accepted_attempt != first_attempt
    row = next(item for item in _rows(conn) if item[1] == "selected_is")
    # The retained attempt is the SECOND one, and its bytes are the ones that
    # attempt's own execution published -- not the refused first point's.
    assert row[2] == accepted_attempt
    path = professional_attempt_report_path(drive.artifacts.jobs_cwd, row[2])
    assert path.read_bytes() == render_native_report(accepted_point)
    assert hashlib.sha256(path.read_bytes()).hexdigest() == row[5]
    refused_path = professional_attempt_report_path(drive.artifacts.jobs_cwd, first_attempt)
    assert refused_path.read_bytes() == render_native_report(refused_point)
    assert hashlib.sha256(refused_path.read_bytes()).hexdigest() != row[5]


# --------------------------------------------------------------------------- #
# The FINAL OOS role's own postcommit presentation
# --------------------------------------------------------------------------- #
#
# `_measure...`'s profile-bound leg used to emit the out-of-sample page BEFORE
# `_persist_profiled_final_oos_projection()`. It now emits from the owning commit --
# the same discipline the initial-IS and selected-IS roles already follow -- carrying
# the already-held report and the exact committed `IngestResult`. The assertion in
# this section is the POSTCOMMIT one: the observer fires exactly once, only when the
# association is genuinely new, and never while an outer transaction still owns the
# commit.


def test_final_first_association_emits_for_an_existing_canonical_run(
    conn: sqlite3.Connection, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A final-OOS run that reuses an already-persisted canonical backtest row.

    Canonical hashes deliberately exclude the candidate id, so a sibling candidate can
    already own the identical run. This candidate's stage association is still its
    FIRST, and the observer must report the very row that was reused (`created=False`)
    rather than skipping a run whose bytes already existed.
    """
    original_persist = driver._persist_profiled_final_oos_projection
    original_emit = driver._emit_committed_final_oos_report
    original_register = _register_strategy
    registered = []
    canonical = []
    emitted = []

    def register(*args, **kwargs):
        strategy = original_register(*args, **kwargs)
        registered.append(strategy)
        return strategy

    def seed_before_final(connection, **kwargs):
        candidate = kwargs["candidate"]
        attempt_id = _final_attempt_id(connection, candidate.id)
        attempt = ProfessionalAttemptRepository(connection).require_passing_attempt(
            attempt_id=attempt_id, candidate_id=candidate.id, stage=_FINAL,
        )
        report = _report_from_payload(json.loads(attempt.outcome_json)["report"])
        # This sibling association is only a storage fixture, not authenticated native
        # evidence for that sibling. The profiled out-of-sample association is
        # CONTEXT-FREE, and migration 027 requires the context triple to be all-NULL or
        # all-present -- declaring no inputs therefore means declaring no evaluation
        # bounds either. Canonical hashes exclude the candidate id precisely because no
        # execution context is declared, which is what makes the reuse real.
        sibling = _make_candidate_at_smoke_test_passed(
            connection, campaign=kwargs["campaign"],
            candidate_id="canonical_sibling_final", strategy=registered[-1],
        )
        stage = CandidateStageBinding(
            candidate_id=sibling.id, stage=_OUT_OF_SAMPLE,
            recorded_at_utc="2024-03-01T00:00:00Z",
        )
        stored = ingest_report(
            connection, report, kwargs["binding"],
            ingested_at_utc=stage.recorded_at_utc, candidate_stage=stage,
        )
        assert stored.created and not connection.in_transaction
        assert CandidateBacktestRepository(connection).get(candidate.id, _OUT_OF_SAMPLE) is None
        canonical.append(stored)
        return original_persist(connection, **kwargs)

    def observe(report, ingested, attempt_id, stage_binding, **kwargs):
        assert not kwargs["conn"].in_transaction
        emitted.append(ingested)
        return original_emit(report, ingested, attempt_id, stage_binding, **kwargs)

    monkeypatch.setattr(driver, "_persist_profiled_final_oos_projection", seed_before_final)
    monkeypatch.setattr(driver, "_emit_committed_final_oos_report", observe)
    monkeypatch.setattr(f"{__name__}._register_strategy", register)
    drive = _drive(
        conn, name="final_reused", jobs_root=tmp_path / "jobs", sink=_ExplodingSink(),
    )
    assert drive.outcome.kind is OutcomeKind.APPROVED
    assert len(canonical) == len(emitted) == 1
    assert emitted[0].created is False
    assert emitted[0].backtest_id == canonical[0].backtest_id
    assert emitted[0].run_hash == canonical[0].run_hash
    assert CandidateBacktestRepository(conn).get(
        drive.candidate.id, _OUT_OF_SAMPLE
    ) == canonical[0].backtest_id


@pytest.mark.parametrize("failure_boundary", ["after_ingest", "outer_transaction"])
def test_final_rollback_never_emits_uncommitted_evidence(
    conn: sqlite3.Connection, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
    failure_boundary: str,
) -> None:
    """Neither an inner fault nor an outer owner may produce a page."""
    original_ingest = driver.ingest_report
    original_persist = driver._persist_profiled_final_oos_projection
    emitted = []
    injected = []

    def fail_after_ingest(connection, report, binding, **kwargs):
        result = original_ingest(connection, report, binding, **kwargs)
        stage = kwargs.get("candidate_stage")
        if stage is not None and stage.stage == _OUT_OF_SAMPLE:
            assert connection.in_transaction
            injected.append(result.backtest_id)
            raise RuntimeError("final OOS transaction rollback fixture")
        return result

    def fail_outer_transaction(connection, **kwargs):
        with db.transaction(connection):
            result = original_persist(connection, **kwargs)
            injected.append(result)
            assert not emitted
            raise RuntimeError("final OOS outer rollback fixture")

    monkeypatch.setattr(
        driver, "_emit_committed_final_oos_report",
        lambda *args, **kwargs: emitted.append(args),
    )
    if failure_boundary == "after_ingest":
        monkeypatch.setattr(driver, "ingest_report", fail_after_ingest)
    else:
        monkeypatch.setattr(
            driver, "_persist_profiled_final_oos_projection", fail_outer_transaction
        )
    drive = _drive(
        conn, name=f"final_{failure_boundary}", jobs_root=tmp_path / "jobs",
        sink=_ExplodingSink(), allowed=(RuntimeError,),
    )
    assert injected and not emitted
    assert CandidateBacktestRepository(conn).get(drive.candidate.id, _OUT_OF_SAMPLE) is None
    assert all(row[0] != _OUT_OF_SAMPLE for row in _rows(conn))
    assert getattr(drive.outcome, "kind", None) is not OutcomeKind.APPROVED


def test_final_postcommit_observer_failure_preserves_the_measurement(
    conn: sqlite3.Connection, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Presentation may never change a measurement that is already committed."""
    attempts = []

    def fail_observer(report, ingested, attempt_id, stage_binding, **kwargs):
        assert not kwargs["conn"].in_transaction
        attempts.append((ingested.backtest_id, attempt_id))
        raise RuntimeError("optional final OOS observer failure")

    monkeypatch.setattr(driver, "_emit_committed_final_oos_report", fail_observer)
    drive = _drive(
        conn, name="final_observer_failure", jobs_root=tmp_path / "jobs",
        sink=_ExplodingSink(),
    )
    assert drive.outcome.kind is OutcomeKind.APPROVED
    assert attempts == [(
        CandidateBacktestRepository(conn).get(drive.candidate.id, _OUT_OF_SAMPLE),
        _final_attempt_id(conn, drive.candidate.id),
    )]


def test_final_missing_extension_keeps_the_shared_stage_and_absence_reason(
    conn: sqlite3.Connection, tmp_path: Path,
) -> None:
    """Absence is reported as THIS run's absence, never as another role's entry."""
    entries = []

    class CaptureSink(_ExplodingSink):
        def emit_backtest(self, report, identity, *, trial_count=None, role_snapshot=None):
            if identity.stage == _OUT_OF_SAMPLE:
                entries.append(role_snapshot)
            return SimpleNamespace(page_path="synthetic-capture-only")

    drive = _drive(
        conn, name="final_missing_extension", jobs_root=tmp_path / "jobs",
        publishes=False, tamper="absent", sink=CaptureSink(),
    )
    assert drive.outcome.kind is OutcomeKind.APPROVED
    block = report_projection.role_snapshots(
        conn, candidate_db_id=drive.candidate.id,
        candidate_public_id=drive.candidate.candidate_id,
    )
    entry = next(item for item in block["roles"] if item["role"] == "final_oos")
    assert entry["stage"] == _OUT_OF_SAMPLE
    assert entry["availability"] == "unavailable"
    assert entry["unavailable_reason"] is not None
    assert entry["run_identity"] is None and entry["attempt_identity"] is None
    # The scoped attempt and the committed run still authenticate the absence.
    assert entry["scoped_attempt_identity"] == _final_attempt_id(conn, drive.candidate.id)
    assert entry["backtest_id"] == CandidateBacktestRepository(conn).get(
        drive.candidate.id, _OUT_OF_SAMPLE
    )
    assert entries == [entry]

    # BEFORE the recorded evaluation and AFTER it, the SAME role answers with the SAME
    # persisted facts: the stage is resolved by the COMMON final resolver in both
    # paths, so the page and the persisted read cannot disagree about which stage this
    # run was, why its extension is absent, or which attempt it belongs to. Before the
    # fix the fallback path labelled the stage and the evaluation path did not, so
    # these two reads of one committed run answered differently.
    carried = entries[0]
    assert carried["stage"] == _OUT_OF_SAMPLE
    assert carried["availability"] == "unavailable"
    for key in (
        "role", "stage", "availability", "unavailable_reason", "unavailable_detail",
        "backtest_id", "run_identity", "attempt_identity", "scoped_attempt_identity",
    ):
        assert entry[key] == carried[key], key


def test_final_detached_attempt_is_refused_rather_than_presented(
    conn: sqlite3.Connection, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A retained extension scoped to ANOTHER attempt is not this commit's evidence.

    A campaign can own a replacement (retry) attempt, and the FIRST attempt's retained
    extension must then never be presented as the committed run's evidence. The refusal
    is non-fatal and leaves the page without an extension rather than with a foreign one.
    """
    entries = []
    original_block = report_projection.role_snapshots

    class CaptureSink(_ExplodingSink):
        def emit_backtest(self, report, identity, *, trial_count=None, role_snapshot=None):
            if identity.stage == _OUT_OF_SAMPLE:
                entries.append(role_snapshot)
            return SimpleNamespace(page_path="synthetic-capture-only")

    def detached(connection, **kwargs):
        block = original_block(connection, **kwargs)
        return {
            **block,
            "roles": [
                {**item, "scoped_attempt_identity": "f" * 64}
                if item["role"] == "final_oos" else item
                for item in block["roles"]
            ],
        }

    monkeypatch.setattr(report_projection, "role_snapshots", detached)
    drive = _drive(
        conn, name="final_detached", jobs_root=tmp_path / "jobs", sink=CaptureSink(),
    )
    assert drive.outcome.kind is OutcomeKind.APPROVED
    assert entries == [None]
    assert CandidateBacktestRepository(conn).get(
        drive.candidate.id, _OUT_OF_SAMPLE
    ) is not None


def _final_entry_for_scope_test():
    return {
        "role": "final_oos", "stage": _OUT_OF_SAMPLE,
        "scoped_candidate_db_id": 17, "scoped_candidate_id": "final_candidate",
        "backtest_id": 41, "run_identity": "final-run", "attempt_identity": "accepted",
        "scoped_attempt_identity": "accepted", "availability": "available",
        "unavailable_reason": None, "unavailable_detail": None,
        "snapshot": {"available": True},
    }


@pytest.mark.parametrize(
    ("field", "foreign"),
    [
        ("role", "initial_is"), ("role", "selected_is"), ("stage", _SELECTED),
        ("stage", "in-sample"),
        ("scoped_candidate_db_id", 18), ("scoped_candidate_id", "other_candidate"),
        ("backtest_id", 42), ("run_identity", "other-run"), ("run_identity", None),
        ("attempt_identity", "other-attempt"), ("attempt_identity", None),
        ("scoped_attempt_identity", "other-attempt"), ("scoped_attempt_identity", None),
    ],
)
def test_final_entry_refuses_foreign_or_missing_available_identity(
    conn: sqlite3.Connection, monkeypatch: pytest.MonkeyPatch, field: str, foreign: object,
) -> None:
    entry = _final_entry_for_scope_test()
    entry[field] = foreign
    monkeypatch.setattr(report_projection, "role_snapshots", lambda *args, **kwargs: {
        "roles": [entry],
    })
    assert driver._committed_final_oos_role_snapshot(
        conn, candidate=SimpleNamespace(id=17, candidate_id="final_candidate"),
        ingested=IngestResult(41, False, "final-run"), attempt_id="accepted",
    ) is None


@pytest.mark.parametrize("scoped_attempt", ["accepted", "other-attempt", None])
@pytest.mark.parametrize("persisted_run", ["final-run", "other-run", None])
def test_final_unavailable_entry_keeps_reason_only_for_its_exact_committed_scope(
    conn: sqlite3.Connection, monkeypatch: pytest.MonkeyPatch,
    scoped_attempt: str | None, persisted_run: str | None,
) -> None:
    entry = _final_entry_for_scope_test()
    entry.update(
        availability="unavailable", run_identity=None, attempt_identity=None,
        scoped_attempt_identity=scoped_attempt, unavailable_reason="retained_evidence_missing",
        unavailable_detail="The authenticated run has no retained report bytes.",
        snapshot={"available": False},
    )
    before = json.dumps(entry, sort_keys=True)
    monkeypatch.setattr(report_projection, "role_snapshots", lambda *args, **kwargs: {
        "roles": [entry],
    })
    monkeypatch.setattr(driver, "_persisted_committed_run_hash", lambda *args: persisted_run)
    actual = driver._committed_final_oos_role_snapshot(
        conn, candidate=SimpleNamespace(id=17, candidate_id="final_candidate"),
        ingested=IngestResult(41, False, "final-run"), attempt_id="accepted",
    )
    if scoped_attempt == "accepted" and persisted_run == "final-run":
        assert actual is entry
        assert actual["availability"] == "unavailable"
        assert actual["unavailable_reason"] == "retained_evidence_missing"
    else:
        assert actual is None
    assert json.dumps(entry, sort_keys=True) == before


def test_final_optional_reader_failure_is_nonfatal(
    conn: sqlite3.Connection, monkeypatch: pytest.MonkeyPatch,
) -> None:
    def failed_read(*args, **kwargs):
        raise sqlite3.OperationalError("optional final extension projection fixture")

    monkeypatch.setattr(report_projection, "role_snapshots", failed_read)
    assert driver._committed_final_oos_role_snapshot(
        conn, candidate=SimpleNamespace(id=17, candidate_id="final_candidate"),
        ingested=IngestResult(41, False, "final-run"), attempt_id="accepted",
    ) is None


def test_final_role_stays_distinct_from_the_selected_role(
    conn: sqlite3.Connection, tmp_path: Path,
) -> None:
    """The two professional roles answer with their OWN committed rows."""
    drive = _drive(conn, name="final_distinct", jobs_root=tmp_path / "jobs")
    candidate = drive.candidate
    block = report_projection.role_snapshots(
        conn, candidate_db_id=candidate.id, candidate_public_id=candidate.candidate_id,
    )
    selected = next(item for item in block["roles"] if item["role"] == "selected_is")
    final = next(item for item in block["roles"] if item["role"] == "final_oos")
    assert selected["stage"] == _SELECTED and final["stage"] == _OUT_OF_SAMPLE
    assert selected["scoped_attempt_identity"] == _selected_attempt_id(conn, candidate.id)
    assert final["scoped_attempt_identity"] == _final_attempt_id(conn, candidate.id)
    assert selected["backtest_id"] != final["backtest_id"]
    assert selected["run_identity"] != final["run_identity"]
    assert final["availability"] == "available"


def test_final_stage_is_unknown_without_a_matching_out_of_sample_association(
    conn: sqlite3.Connection,
) -> None:
    """The persisted stage is the candidate's OWN association, never a default.

    Two negatives, both REAL persisted states rather than fabricated payloads: a
    candidate with NO out-of-sample association at all, and a candidate whose
    out-of-sample association exists but names no recorded OOS backtest (its run was
    never recorded). Neither may be labelled `out-of-sample`: the native attempt stage
    is not this label, and an unmatched association stays UNKNOWN. The first candidate
    is also the scope negative -- a SIBLING holds an out-of-sample association in the
    same campaign, and it must never label this candidate's role.
    """
    campaign = _make_campaign(conn, campaign_id="camp_stage_unknown")
    strategy = _register_strategy(conn, strategy_id="strat_stage_unknown", magic=960072)
    unassociated = _make_candidate_at_smoke_test_passed(
        conn, campaign=campaign, candidate_id="cand_stage_unassociated", strategy=strategy,
    )
    unmatched = _make_candidate_at_smoke_test_passed(
        conn, campaign=campaign, candidate_id="cand_stage_unmatched", strategy=strategy,
    )
    stage = CandidateStageBinding(
        candidate_id=unmatched.id, stage=_OUT_OF_SAMPLE,
        recorded_at_utc="2024-03-01T00:00:00Z",
    )
    stored = ingest_report(
        conn, _make_profitable_report(n_trades=41), _binding(_artifacts(), strategy),
        ingested_at_utc=stage.recorded_at_utc, candidate_stage=stage,
    )
    assert stored.created
    assert CandidateBacktestRepository(conn).get(unmatched.id, _OUT_OF_SAMPLE) == (
        stored.backtest_id
    )
    # No OOS look was ever recorded, so `unmatched`'s association cannot match one.
    assert conn.execute("SELECT COUNT(*) FROM oos_results").fetchone() == (0,)

    for candidate in (unassociated, unmatched):
        block = report_projection.role_snapshots(
            conn, candidate_db_id=candidate.id,
            candidate_public_id=candidate.candidate_id,
        )
        entry = next(item for item in block["roles"] if item["role"] == "final_oos")
        assert entry["stage"] is None, candidate.candidate_id
        assert entry["availability"] == "unavailable"
        assert entry["backtest_id"] is None


# --------------------------------------------------------------------------- #
# The captured chain's declared context, distinct roles and lifecycle denominators
# --------------------------------------------------------------------------- #


def test_the_capture_traces_each_roles_context_to_its_own_authority(
    tmp_path: Path,
) -> None:
    """The declared context arrives from each dispatch's OWN authority.

    Not from the role label, and not from whatever the profile or the candidate holds
    NOW: the SAME field is evidenced for a decisive run and explicitly unavailable for
    the initial exploratory one, every available fact names the authority it came
    from -- the campaign's declared window for the initial full-window run, the
    attempt's own authenticated receipt for the two professional roles -- and the
    one fact no receipt evidences stays absent for both.
    """
    capture = drive_real_three_role_capture(tmp_path / "capture")
    campaign_ref = f"campaign:{capture.campaign.campaign_id}#declared_train_window"
    initial = capture.projections["initial_is"]
    assert initial["identity"]["role"] == "initial_is"
    assert initial["identity"]["attempt_identity"] is None
    context = initial["context"]
    assert (context["timeframe"]["value"], context["timeframe"]["status"]) == (
        capture.artifacts.period, "available",
    )
    assert context["timeframe"]["source_ref"] == "orchestrator:in-sample-dispatch-period"
    assert context["configured_start"]["value"] == capture.campaign.train_start_utc
    assert context["configured_end"]["value"] == capture.campaign.train_end_utc
    assert context["configured_clock"]["value"] == "declared_campaign_window_utc"
    for name in ("configured_start", "configured_end", "configured_clock"):
        assert context[name]["source_ref"] == campaign_ref
    for name in RunContext.model_fields:
        fact = context[name]
        if fact["status"] == "available":
            assert name in {
                "timeframe", "configured_start", "configured_end", "configured_clock",
            }, name
            assert not str(fact["source_ref"]).startswith("receipt:"), name
        else:
            assert fact["value"] is None and fact["reason"], name
    assert context["model"]["reason"] == "execution_model_is_not_evidenced_by_this_run"
    assert context["parameters_json"]["reason"] == (
        "current_candidate_parameters_are_not_this_run_evidence"
    )

    for role in ("selected_is", "final_oos"):
        authority = capture.authority[role]
        projection = capture.projections[role]
        assert projection["identity"]["attempt_identity"] == authority["attempt_id"]
        decisive = projection["context"]
        assert (decisive["model"]["value"], decisive["model"]["status"]) == (
            authority["model"], "available",
        )
        assert decisive["model"]["value"] == 4
        assert decisive["timeframe"]["value"] == authority["period"]
        assert decisive["configured_start"]["value"] == authority["window_from_utc"]
        assert decisive["configured_end"]["value"] == authority["window_to_utc"]
        assert decisive["configured_clock"]["value"] == "reservation_requested_utc_window"
        assert decisive["parameters_json"]["value"] == authority["effective_parameters_json"]
        assert decisive["code_identity"]["value"] == authority["code_sha256"]
        assert decisive["profile_identity"]["value"] == authority["profile_sha256"]
        assert decisive["dataset_identity"]["value"] == authority["dataset_sha256"]
        assert decisive["receipt_reference"]["value"] == authority["receipt_sha256"]
        assert decisive["authentication"]["value"] == "authenticated_professional_receipt"
        # The sizing rule is NEVER read back out of the design or the profile.
        assert (decisive["risk_sizing"]["value"], decisive["risk_sizing"]["status"]) == (
            None, "unavailable",
        )
        assert decisive["risk_sizing"]["reason"]
        for name in RunContext.model_fields:
            fact = decisive[name]
            if fact["status"] == "available":
                assert str(fact["source_ref"]).startswith(authority["source_ref_prefix"]), name
            else:
                assert fact["value"] is None and fact["reason"], name


def test_the_capture_reopens_as_three_distinct_roles(tmp_path: Path) -> None:
    """The three roles stay three measurements across the real reopen."""
    capture = drive_real_three_role_capture(tmp_path / "capture")
    projections = capture.projections
    assert sorted(projections) == sorted(_CAPTURE_ROLES)
    assert {role: projections[role]["identity"]["role"] for role in projections} == {
        role: role for role in _CAPTURE_ROLES
    }
    assert {role: projections[role]["identity"]["stage"] for role in projections} == {
        "initial_is": "in-sample",
        "selected_is": _SELECTED,
        "final_oos": _OUT_OF_SAMPLE,
    }
    runs = {role: projections[role]["identity"]["run_identity"] for role in projections}
    digests = {role: projections[role]["evidence"]["report_sha256"] for role in projections}
    contents = {
        role: projections[role]["evidence"]["snapshot_content_sha256"] for role in projections
    }
    sentinels = {
        role: _projected_metric(projections[role], "native_total_trades")["value"]
        for role in projections
    }
    assert len(set(runs.values())) == 3
    assert len(set(digests.values())) == 3
    assert len(set(contents.values())) == 3
    assert len(set(sentinels.values())) == 3
    assert all(isinstance(value, int) and value > 0 for value in sentinels.values())
    attempts = {role: projections[role]["identity"]["attempt_identity"] for role in projections}
    assert attempts["initial_is"] is None
    assert attempts["selected_is"] and attempts["final_oos"]
    assert attempts["selected_is"] != attempts["final_oos"]
    # Each role answers with the row ITS OWN association persists.
    rows = {str(row[1]): row for row in capture.rows}
    for role in _CAPTURE_ROLES:
        assert runs[role] == rows[role][4]
        assert digests[role] == rows[role][5]
        assert contents[role]
    # A role never answers with another role's association, even on this candidate's
    # own rows: the declared scope is honoured EXACTLY.
    reopened = db.connect(capture.database)
    try:
        selected_row, final_row = rows["selected_is"], rows["final_oos"]
        mismatched = snapshot_projection(
            reopened, selected_row[3],
            association=SnapshotAssociation(
                role=RunRole.FINAL_OOS, stage=_OUT_OF_SAMPLE,
                attempt_identity=final_row[2], candidate_id=str(selected_row[6]),
                run_identity=str(final_row[4]),
            ),
        )
    finally:
        reopened.close()
    assert mismatched["available"] is False


def test_the_capture_keeps_deals_operations_and_slices_distinct(tmp_path: Path) -> None:
    """Native deals, completed operations and paired slices stay three counts.

    Every fixture operation is one complete round trip, so one opening and one closing
    deal row, one completed operation and one attributed closing slice -- and the four
    declared denominators stay distinct, so the completed count never silently rebases
    the native counts or the gross-based closing-deal columns.
    """
    capture = drive_real_three_role_capture(tmp_path / "capture")
    for role in _CAPTURE_ROLES:
        projection = capture.projections[role]
        summary = {item["field"]: item for item in projection["summary"]["values"]}
        deals = _projected_metric(projection, "native_total_deals")
        completed = _projected_metric(projection, "completed_trade_count")
        incomplete = _projected_metric(projection, "incomplete_trade_count")
        slices = _projected_metric(projection, "paired_slice_count")
        for metric in (deals, completed, incomplete, slices):
            assert metric["status"] == "available", (
                role, metric["identifier"], metric["reason"],
            )
        assert completed["value"] == slices["value"] == summary["trade_count"]["value"]
        assert deals["value"] == 2 * completed["value"]
        assert incomplete["value"] == 0
        bases = {metric["identifier"]: metric["count_basis"] for metric in (
            deals, completed, incomplete, slices,
        )}
        assert bases == {
            "native_total_deals": "native_total_deals",
            "completed_trade_count": "completed_round_trip",
            "incomplete_trade_count": "incomplete_opening_lifecycle",
            "paired_slice_count": "paired_slice",
        }
        assert len(set(bases.values())) == 4
        # The gross-based closing-deal columns keep THEIR population, so the new
        # headline count did not rebase a win rate onto itself.
        assert summary["trade_count"]["population"] == "closing_deal_rows"
        assert summary["net_profit"]["population"] == "closing_deal_rows"
        assert summary["win_rate_percent"]["population"] == "closing_deal_rows"
        assert summary["gross_profit"]["population"] == "closing_deal_rows"
        assert summary["gross_loss"]["population"] == "closing_deal_rows"
        assert completed["count_basis"] != summary["trade_count"]["population"]
        assert slices["count_basis"] != summary["trade_count"]["population"]


def test_the_capture_writes_the_real_page_for_every_role(tmp_path: Path) -> None:
    """The artifact is the file the REAL writer produced for THAT run.

    Its payload carries this run's own report, its own identity (declared symbol,
    period and windows -- not a detached header fixture) and the SAME committed role
    entry the dossier publishes, so a consumer never renders one extension under
    another run's header.
    """
    capture = drive_real_three_role_capture(tmp_path / "capture")
    assert set(capture.pages) == set(_CAPTURE_ROLES)
    symbols = set()
    for role, page in capture.pages.items():
        path = Path(page["page_path"])
        assert path.is_file()
        raw = path.read_bytes()
        assert page["page_name"] == path.name
        assert page["html_utf8"].encode("utf-8") == raw
        assert page["html_sha256"] == hashlib.sha256(raw).hexdigest()
        assert page["html_bytes"] == len(raw) > 0
        assert _captured_page_data(page["html_utf8"]) == page["page_data"]
        row = next(item for item in capture.persisted if item["role"] == role)
        assert page["stage"] == row["stage"]
        assert page["identity"]["stage"] == row["stage"]
        assert page["identity"]["candidate_id"] == capture.candidate_id
        assert page["identity"]["window_from"]
        assert page["identity"]["window_to"] or page["identity"]["in_sample_from"]
        assert page["clock_iso"] and page["generated_at"]
        assert page["report_payload"]["metrics"]
        assert page["report_payload"]["deals"] is not None
        # The page's OWN header is the captured identity, and its extension is the very
        # entry the reopened dossier serves.
        for key in ("symbol", "period", "candidate_id", "stage", "window_from"):
            assert page["page_data"]["identity"].get(key) == page["identity"][key], key
        assert page["page_data"]["role_snapshot"]["available"] is True
        assert page["page_data"]["role_snapshot"]["entry"] == page["entry"]
        assert page["entry"]["role"] == role
        assert page["entry"]["run_identity"] == row["run_identity"]
        assert page["entry"]["snapshot"]["evidence"]["report_sha256"] == row["report_sha256"]
        symbols.add(page["identity"]["symbol"])
    # One run per role, three identities, and never a substituted header.
    assert len(symbols) == 1
    assert len({page["identity"]["stage"] for page in capture.pages.values()}) == 3


def test_the_page_capture_preserves_utf8_and_reads_bytes_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A helper-only fixture detects newline normalization and duplicate file reads."""
    path = tmp_path / "literal-name.html"
    html = (
        '<!doctype html>\r\n<html><body>caf\u00e9\r\n'
        '<script id="report-data" type="application/json">{"sample": 0}</script>'
        '</body></html>\r\n'
    )
    raw = html.encode("utf-8")
    path.write_bytes(raw)
    original_read = Path.read_bytes
    reads = []

    def read_once(source: Path) -> bytes:
        reads.append(source)
        return original_read(source)

    monkeypatch.setattr(Path, "read_bytes", read_once)
    captured = _read_captured_page(str(path))
    assert reads == [path]
    assert captured == {
        "page_path": str(path), "page_name": path.name,
        "html_utf8": html, "html_sha256": hashlib.sha256(raw).hexdigest(),
        "html_bytes": len(raw), "page_data": {"sample": 0},
    }


@pytest.mark.parametrize("raw", [
    b"",
    b"\xff",
    b'<script id="report-data" type="application/json">{}</script>',
    b"<!doctype html><html><body></body></html>",
    (b'<!doctype html><html><body><script id="report-data" '
     b'type="application/json">{broken}</script></body></html>'),
    (b'<!doctype html><html><body><script id="report-data" '
     b'type="application/json">[]</script></body></html>'),
    (b'<!doctype html><html><body><script id="report-data" '
     b'type="application/json">{}</script>'),
    (b'<!doctype html><html><body>' +
     b'<script id="report-data" type="application/json">{}</script>' * 2 +
     b'</body></html>'),
], ids=["empty", "invalid-utf8", "fragment", "missing-data", "malformed-data",
        "non-object-data", "truncated", "duplicate-data"])
def test_the_page_capture_refuses_invalid_html(tmp_path: Path, raw: bytes) -> None:
    path = tmp_path / "invalid.html"
    path.write_bytes(raw)
    with pytest.raises((AssertionError, ValueError)):
        _read_captured_page(path)


def test_the_page_capture_refuses_absent_nonfile_and_unreadable_paths(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    for path in (None, "", tmp_path / "absent.html", tmp_path):
        with pytest.raises(AssertionError):
            _read_captured_page(path)
    unreadable = tmp_path / "unreadable.html"
    unreadable.write_bytes(b"not read")
    bystander = tmp_path / "bystander.html"
    bystander.write_bytes(b"true bystander bytes")

    # Two couplings are deliberately avoided here, because either one turns this
    # test green into an ERROR at teardown on a machine where the operator has a
    # real `config/active-research.json`:
    #   * the shared function-scoped `monkeypatch` fixture is NOT used for this
    #     patch. The autouse `_no_machine_wide_research_binding` fixture (conftest)
    #     DEPENDS on `monkeypatch`, so it tears down BEFORE `monkeypatch` undoes its
    #     patches; its binding guard ends in `snapshot_binding_file()` ->
    #     `path.read_bytes()` on `config/active-research.json` (conftest.py:48).
    #     A class-wide patch installed through `monkeypatch` would therefore still
    #     be live during that unrelated teardown read.
    #   * `refused_read` delegates every path but the controlled one to the real
    #     reader instead of asserting path equality, so no read outside this
    #     test's own controlled capture can ever trip it.
    # The patch is scoped to a local context that exits INSIDE this test body.
    original_read_bytes = Path.read_bytes

    def refused_read(path: Path) -> bytes:
        if path != unreadable:
            return original_read_bytes(path)
        raise PermissionError("controlled unreadable capture")

    with monkeypatch.context() as controlled:
        controlled.setattr(Path, "read_bytes", refused_read)
        # (a) while the controlled patch is in scope, an UNRELATED real existing
        # path still returns its true bytes -- the patch delegates rather than
        # merely avoiding an assertion.
        assert Path.read_bytes is refused_read
        assert bystander.read_bytes() == b"true bystander bytes"
        with pytest.raises(PermissionError, match="controlled unreadable capture"):
            _read_captured_page(unreadable)

    # (b) the patch is gone before the body returns, so nothing leaks into the
    # autouse fixture's teardown read of the real binding file.
    assert Path.read_bytes is original_read_bytes


def test_the_capture_keeps_partial_open_ambiguous_and_zero_populations_honest(
    tmp_path: Path,
) -> None:
    """AC21's other populations, captured through the same real seams.

    `partial_exit` and `open_at_end` reach all three roles; the in-sample Model1 report
    of each is the canonical one-operation example, so the captured counts are the
    documented `1 completed / 2 slices / 3 deal rows` and `1 completed / 1 slice /
    1 still open / 3 deal rows`. `ambiguous` and `zero_completed` are captured where the
    existing gates allow them -- the Model1 in-sample role, whose extension commits
    inside the ingestion transaction before any profitability gate -- and nowhere else:
    an unattributable closing and a zero-net run are NOT presented as decisive results.
    """
    partial = drive_lifecycle_case_capture(tmp_path, "partial_exit")
    assert "initial_is" in partial.projections, partial.outcome_error
    assert _lifecycle_counts(partial.projections["initial_is"]) == {
        "native_total_deals": 3, "completed_trade_count": 1,
        "incomplete_trade_count": 0, "paired_slice_count": 2,
    }, partial.outcome_state
    for role in ("selected_is", "final_oos"):
        assert role in partial.projections, (role, partial.outcome_error, partial.outcome_state)
        counts = _lifecycle_counts(partial.projections[role])
        assert counts["paired_slice_count"] == 2 * counts["completed_trade_count"]
        assert counts["native_total_deals"] == 3 * counts["completed_trade_count"]
        assert counts["incomplete_trade_count"] == 0

    opened = drive_lifecycle_case_capture(tmp_path, "open_at_end")
    assert "initial_is" in opened.projections, opened.outcome_error
    assert _lifecycle_counts(opened.projections["initial_is"]) == {
        "native_total_deals": 3, "completed_trade_count": 1,
        "incomplete_trade_count": 1, "paired_slice_count": 1,
    }, opened.outcome_state
    for role in ("selected_is", "final_oos"):
        assert role in opened.projections, (role, opened.outcome_error, opened.outcome_state)
        counts = _lifecycle_counts(opened.projections[role])
        assert counts["incomplete_trade_count"] == 1
        assert counts["completed_trade_count"] == counts["paired_slice_count"]
        assert counts["native_total_deals"] == 2 * counts["completed_trade_count"] + 1

    ambiguous = drive_lifecycle_case_capture(tmp_path, "ambiguous")
    assert "initial_is" in ambiguous.projections, ambiguous.outcome_error
    metrics = _lifecycle_metrics(ambiguous.projections["initial_is"])
    # The RAW native count is retained; the three DERIVED counts refuse to invent a
    # lifecycle out of an unattributable closing, with their own reason.
    assert metrics["native_total_deals"]["status"] == "available"
    for identifier in ("completed_trade_count", "incomplete_trade_count", "paired_slice_count"):
        assert metrics[identifier]["status"] != "available", identifier
        assert metrics[identifier]["value"] is None, identifier
        assert metrics[identifier]["reason"], identifier
    assert ambiguous.shapes["initial_is"] == "ambiguous"
    assert ambiguous.shapes["final_oos"] == "baseline"

    zero = drive_lifecycle_case_capture(tmp_path, "zero_completed")
    assert "initial_is" in zero.projections, zero.outcome_error
    assert _lifecycle_counts(zero.projections["initial_is"]) == {
        "native_total_deals": 0, "completed_trade_count": 0,
        "incomplete_trade_count": 0, "paired_slice_count": 0,
    }, zero.outcome_state
    for identifier, metric in _lifecycle_metrics(zero.projections["initial_is"]).items():
        assert metric["status"] == "available", identifier
        assert metric["value"] == 0, identifier
