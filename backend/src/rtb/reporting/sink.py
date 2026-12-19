"""The seam that turns a finished backtest into an operator report.

## Why a seam and not an unconditional side effect

"Report after every backtest" has a trap, and hooking the wrong function
is how you fall into it. `rtb.tester.backtest.run_backtest()` returns a
PATH, not a parsed report, and an optimization calls it once per grid
point -- hundreds of times. A generator wired there would parse hundreds
of reports and write hundreds of pages, multiplying run time to produce
files nobody opens.

So generation is wired at the points where a HUMAN expects a result, and
it is wired as an INJECTABLE OPTIONAL seam (the same pattern
`rtb.orchestrator.models.TesterDeps` already establishes) rather than as
an unconditional side effect:

- `rtb.tester.pipeline.run_research_pipeline()` -- one full research run;
- the orchestrator driver steps that run ONE complete backtest;
- the MCP smoke and diagnostic adapters;
- a structure of backtests (optimization grid, walk-forward folds,
  sensitivity sweep) emits ONE aggregate report through `emit_grid()`,
  never one per point.

Every wiring passes `report_sink=None` by default, so no existing return
value, signature or caller changes behaviour unless a sink is supplied.

## What is NOT covered, stated rather than silenced

`rtb.optimization.runner.run_optimization()` measures each grid point
through the injected `run_backtest_fn` and keeps only the scored result;
it never holds a parsed `BacktestReport` for a point. So the aggregate
grid report carries each point's METRICS but not its deal-level detail,
and there is no per-point trade list, curve or integrity pass. Closing
that would mean retaining every point's full report in memory for a grid
of arbitrary size, which is the cost the aggregate design exists to
avoid. The grid page says as much rather than implying the detail is
merely elsewhere.
"""

from __future__ import annotations

import json
import logging
import math
import os
import re
import tempfile
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Protocol, cast

from rtb.analytics.family_search_cost import (
    CampaignTrialTotal,
    FamilyKey,
    family_search_cost_payload,
    load_family_sources,
    parse_family_search_cost,
    read_family_search_cost_sidecar,
    summarize_family_trials,
    unavailable_family_search_cost_payload,
)
from rtb.analytics.performance import PerformanceSummary
from rtb.flow.diagnostics import SignalEvalRecord
from rtb.report_archive_binding import encode_binding, make_binding
from rtb.reporting.analysis import assemble_analysis
from rtb.reporting.cli import (
    format_approval_measurement,
    format_comparison_measurement,
    format_grid_measurement,
    format_measurement,
    format_robustness_measurement,
)
from rtb.reporting.comparison import ComparisonReport
from rtb.reporting.costs import CostModel
from rtb.reporting.html import render_backtest_page
from rtb.reporting.html_comparison import render_comparison_page
from rtb.reporting.html_grid import render_grid_page
from rtb.reporting.html_robustness import (
    build_sensitivity_payload,
    build_walk_forward_payload,
    render_monte_carlo_page,
    render_sensitivity_page,
    render_walk_forward_page,
)
from rtb.reporting.index_page import ReportEntry, render_index_page
from rtb.reporting.integrity import OrphanPolicy, build_integrity_report
from rtb.reporting.models import (
    BacktestAnalysis,
    GridSummary,
    RunIdentity,
    is_servable_character,
)
from rtb.reporting.payloads import search_cost_payload, significance_payload
from rtb.reporting.robustness import MonteCarloView, SensitivityView, WalkForwardView
from rtb.reporting.search_cost import (
    SearchCostReport,
    SearchCostVerdict,
    search_cost_of,
)
from rtb.reporting.significance import assess_net_results
from rtb.reporting.trades import (
    build_balance_curve,
    build_paired_trades,
    count_concurrent_same_side,
    pair_report_deals,
)
from rtb.reports_root import (
    MONTE_CARLO_DISTRIBUTION_VERSION,
    PROVENANCE_EXPLORATORY,
    PROVENANCE_KEY,
    PROVENANCE_PIPELINE,
    SEARCH_COST_KEY,
    classify_report,
    default_reports_root,
    metrics_path_for,
    monte_carlo_path_for,
    parse_report_stem,
    read_report_funnel_search_cost,
    read_report_metrics,
    read_report_monte_carlo,
    read_report_provenance,
    read_report_search_cost,
    validate_monte_carlo_distribution,
)
from rtb.tester.performance import summarize_backtest_report
from rtb.tester.report import BacktestReport

__all__ = [
    "DEFAULT_REPORTS_ROOT",
    "scan_reports",
    "ReportOutcome",
    "ReportSink",
    "ReportWriter",
    "analyze_backtest_report",
    "default_reports_root",
]


DEFAULT_REPORTS_ROOT = default_reports_root()
_REPORT_DATA = re.compile(
    r'<script id="report-data" type="application/json">(.*?)</script>', re.DOTALL
)
_APPROVAL_OOS_IDENTITY_FIELDS = (
    "candidate_id",
    "campaign_id",
    "design_id",
    "code_sha256",
    "symbol",
    "period",
    "out_of_sample_from",
    "out_of_sample_to",
)


@dataclass(frozen=True, slots=True)
class ReportOutcome:
    """What one emission produced: the analysis, the page, the terminal
    block.

    All three are returned rather than only the path, because the caller
    decides what to do with each. The driver prints `cli_text` and logs
    `page_path`; a test asserts against `analysis` without reading a
    file; the MCP adapters put the path in a tool payload.
    """

    page_path: Path
    cli_text: str
    analysis: BacktestAnalysis | None = None
    grid: GridSummary | None = None
    comparison: ComparisonReport | None = None
    robustness: object | None = None
    """The walk-forward, sensitivity or Monte Carlo view this emission
    rendered.

    One field for the three rather than three fields, because a caller
    holds exactly one of them and already knows which -- it just called
    the method. Typed `object` for the same reason `TesterDeps.report_sink`
    is: naming the union here would make `rtb.reporting.sink` the place
    every future stage has to be registered.
    """


class ReportSink(Protocol):
    """What a call site needs from a report generator.

    A Protocol rather than a base class so a test can inject a plain
    recording double with no import of this module's concrete writer, and
    so a call site that wants to route reports somewhere else (a
    different root, a memory buffer) is not forced to subclass.
    """

    def emit_backtest(
        self,
        report: BacktestReport,
        identity: RunIdentity,
        *,
        signal_evals: Sequence[SignalEvalRecord] | None = ...,
        journal_text: str | None = ...,
        orphan_policy: OrphanPolicy | None = ...,
        cost_model: CostModel | None = ...,
        trial_count: int | None = ...,
        funnel_search_cost: dict[str, object] | None = ...,
        family_key: FamilyKey | None = ...,
        family_campaign_trials: CampaignTrialTotal | None = ...,
        family_identity_resolved: bool = ...,
        role_snapshot: dict[str, Any] | None = ...,
    ) -> ReportOutcome: ...

    def emit_grid(self, summary: GridSummary) -> ReportOutcome: ...

    def emit_comparison(
        self,
        report: ComparisonReport,
        *,
        base_page: Path | None = ...,
        variant_page: Path | None = ...,
    ) -> ReportOutcome: ...

    def emit_walk_forward(self, view: WalkForwardView) -> ReportOutcome: ...

    def emit_true_walk_forward(self, view: WalkForwardView) -> ReportOutcome: ...

    def emit_sensitivity(self, view: SensitivityView) -> ReportOutcome: ...

    def emit_monte_carlo(self, view: MonteCarloView) -> ReportOutcome: ...

    def emit_approval(self, view: object) -> ReportOutcome: ...


def analyze_backtest_report(
    report: BacktestReport,
    identity: RunIdentity,
    *,
    signal_evals: Sequence[SignalEvalRecord] | None = None,
    journal_text: str | None = None,
    orphan_policy: OrphanPolicy | None = None,
) -> BacktestAnalysis:
    """The complete derived reading of one parsed tester report.

    PURE: no clock, no filesystem, no I/O. Exposed on its own because
    everything downstream (the page, the terminal block, a test) is a
    function of this value, and a caller that only wants the numbers
    should not have to write a file to get them.

    `signal_evals` and `journal_text` are OPTIONAL. Without them the
    decision cross-check and the rejected-order appendix are reported as
    UNAVAILABLE by name, never omitted -- a run with no diagnostic log
    must not look like a run whose decisions all reconciled.
    """
    summary = summarize_backtest_report(report)
    pairing = pair_report_deals(report)
    trades = build_paired_trades(report, pairing)
    integrity, marked = build_integrity_report(
        trades,
        pairing_ok=pairing.pairing_ok,
        ambiguous_deal_count=pairing.ambiguous_deal_count,
        concurrent_same_side_closes=count_concurrent_same_side(report),
        policy=orphan_policy,
        # The window THIS backtest ran over -- never the campaign's
        # in-sample span, which is only the same thing for the in-sample
        # stage. Using the declared train window for a smoke or an
        # out-of-sample run divided the time in market by a denominator
        # up to an order of magnitude too large. `in_sample_*` remains
        # the fallback for a caller that declared no measured window at
        # all.
        window_from=_parse_bound(identity.window_from or identity.in_sample_from),
        window_to=_parse_bound(identity.window_to or identity.in_sample_to),
        signal_evals=signal_evals,
        journal_text=journal_text,
        reported_trade_count=summary.trade_count,
    )
    return assemble_analysis(
        identity=identity,
        summary=summary,
        trades=marked,
        balance_curve=build_balance_curve(report),
        integrity=integrity,
    )


def _parse_bound(value: str | None) -> datetime | None:
    """A window bound, or `None` when it is absent or unparseable.

    Unparseable degrades to `None` rather than raising: the bound is used
    only to pick the exposure denominator, and refusing to produce a
    whole report because an identity string was malformed would be a far
    worse outcome than falling back to the observed traded span -- which
    `rtb.reporting.integrity` already labels as the fallback it is.
    """
    if not value:
        return None
    try:
        return datetime.fromisoformat(value)
    except ValueError:
        return None


@dataclass(frozen=True, slots=True)
class ReportWriter:
    """The production sink: analyse, render, write, return the paths.

    `clock` is injected and defaults to `datetime.now`. The RENDERERS
    stay pure -- they take an explicit `generated_at` -- and this class is
    the single place a clock is read, which is why a golden-file test can
    exercise the whole rendering path by passing a fixed clock here.
    """

    root: Path = field(default_factory=default_reports_root)
    clock: object = datetime.now
    public_base_url: str | None = None
    repo_root: Path | None = None
    """Repository root used to resolve the default family source registry.

    `None` resolves from this module's own location, matching the way
    `default_reports_root()` avoids depending on the working directory.
    """
    family_registry_path: str | Path | None = None
    """Optional explicit read-only source registry for family search cost.

    `None` uses `config/final-results-sources.json` under `repo_root`. The
    family block is computed only for a DRIVEN pipeline report that names a
    campaign, so hand-driven runs and loose backtests keep the exact payload
    they always had.
    """
    """Base URL of a running `rtb.api`, for the CLI's web link.

    `None` prints only the `file://` path. Supplied, the terminal block
    ALSO prints `<base>/reports/<slug>/<name>`, which is what an operator
    sends to someone else -- a `file://` path is useless off this
    machine. The writer never checks whether anything is listening: it
    composes a URL, and a link to a server that is not up is a far better
    failure than no link at all.
    """

    def _stamp(self) -> datetime:
        return self.clock()  # type: ignore[operator]

    def _target(self, identity: RunIdentity, generated_at: datetime, suffix: str) -> Path:
        """`<root>/<identity slug>/<stage>-<stamp>.html`.

        Determined by the injected clock and the directory's existing
        contents: a given stage reported at a given instant lands on a
        predictable name, and a name already taken gets a numeric suffix
        instead of overwriting. The stamp exists so an operator comparing
        two attempts of the same candidate still has both -- which a
        stage name alone, or a stamp that silently collided, would not
        deliver.
        """
        stage = (identity.stage or suffix).strip().replace(" ", "-") or suffix
        # THE SAME RULE AS THE DIRECTORY, and it used to be a different
        # one. `character.isalnum()` is UNICODE-AWARE, so a `--stage`
        # carrying an accent minted `senal-<stamp>.html` (with the
        # tilde): a file `GET /reports` lists -- `_listable` filters on
        # the `.html` suffix alone -- and `get_report` then 404s, because
        # it gates the NAME with the same ASCII predicate it gates the
        # slug with. Exactly the listed-then-404 the directory half was
        # fixed for, surviving in the filename half.
        safe_stage = "".join(
            character if is_servable_character(character) else "-"
            for character in stage
        ).strip("-") or suffix
        stem = f"{safe_stage}-{generated_at.strftime('%Y%m%d-%H%M%S')}"
        directory = self.root / identity.slug
        candidate = directory / f"{stem}.html"
        # SECOND RESOLUTION IS NOT ENOUGH ON ITS OWN. Two emissions for
        # the same stage inside one wall-clock second -- an optimization
        # grid followed immediately by its gate, a retry, a test -- would
        # otherwise land on one path and the first report would vanish
        # with no error. That is precisely the loss the stamp exists to
        # prevent, so a taken name gets a suffix rather than being
        # overwritten.
        suffix = 2
        while candidate.exists():
            candidate = directory / f"{stem}-{suffix}.html"
            suffix += 1
        return candidate

    def _write(self, path: Path, document: str, *, atomic: bool = False) -> Path:
        """Write `document` to `path`.

        `atomic` writes to a temporary sibling and `os.replace`s it into
        position, so a reader never observes a partial file. Used for the
        INDEX, which is rewritten in place on every emission: truncating
        it directly meant a process killed mid-write left a truncated
        page behind, and a concurrent `GET /reports/index.html` could
        read the file mid-truncation. A report is written once to a fresh
        name and needs no such protection.
        """
        path.parent.mkdir(parents=True, exist_ok=True)
        if atomic:
            temporary = path.with_name(f".{path.name}.{os.getpid()}.tmp")
            with temporary.open("w", encoding="utf-8", newline="") as handle:
                handle.write(document)
            os.replace(temporary, path)
            return path
        # newline="" so the exact bytes rendered are the bytes written:
        # Python's default text mode would translate every "\n" to
        # "\r\n" on Windows, which changes the file's digest without
        # changing its content and makes a golden-file comparison
        # platform-dependent.
        with path.open("w", encoding="utf-8", newline="") as handle:
            handle.write(document)
        return path

    def _write_new_backtest(self, path: Path, document: str) -> Path:
        """Publish a complete new page atomically without replacing a collision."""
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary: Path | None = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="wb", prefix=".report-", suffix=".tmp", dir=path.parent, delete=False
            ) as handle:
                temporary = Path(handle.name)
                handle.write(document.encode("utf-8"))
            os.link(temporary, path)  # Atomic no-replace publication on the same volume.
            return path
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)

    def _publish_identity(
        self, path: Path, document: str, identity: RunIdentity,
        role_snapshot: dict[str, Any] | None,
    ) -> None:
        """Optional local byte binding; failure never reverses a measured run."""
        try:
            block = _REPORT_DATA.search(document)
            if block is None:
                raise ValueError("report-data block absent")
            payload = json.loads(block.group(1))
            producer_identity = {key: getattr(identity, key) for key in (
                "candidate_id", "campaign_id", "design_id", "code_sha256", "symbol",
                "period", "stage", "window_from", "window_to", "in_sample_from",
                "in_sample_to", "out_of_sample_from", "out_of_sample_to",
            )}
            if any(
                payload["identity"].get(key) != value
                for key, value in producer_identity.items()
            ):
                raise ValueError("rendered report disagrees with producer identity")
            role = payload.get("role_snapshot")
            entry = role_snapshot if isinstance(role, dict) and role.get("available") else None
            binding = make_binding(
                self.root, path, path.read_bytes(), producer_identity, entry
            )
            self._write(path.with_suffix(".identity.json"), encode_binding(binding), atomic=True)
        except (OSError, ValueError, KeyError, TypeError):
            logging.getLogger(__name__).warning(
                "report identity binding unavailable for %s", path, exc_info=True
            )

    def emit_backtest(
        self,
        report: BacktestReport,
        identity: RunIdentity,
        *,
        signal_evals: Sequence[SignalEvalRecord] | None = None,
        journal_text: str | None = None,
        orphan_policy: OrphanPolicy | None = None,
        cost_model: CostModel | None = None,
        trial_count: int | None = None,
        funnel_search_cost: dict[str, object] | None = None,
        family_key: FamilyKey | None = None,
        family_campaign_trials: CampaignTrialTotal | None = None,
        family_identity_resolved: bool = False,
        role_snapshot: dict[str, Any] | None = None,
    ) -> ReportOutcome:
        """`trial_count` is how many designs sharing this candidate's
        structural fingerprint were already registered when the report
        was written, INCLUDING this one -- the search the result is a
        maximum over.

        It arrives as DATA and is never looked up here. This package
        does not import `rtb.storage` (see `rtb.reporting.search_cost`
        for the layering and the correctness argument), and the count is
        evidence stamped at a moment rather than a live query: the same
        run re-reported next month must not silently claim a different
        selection bar.

        `None` is a real state, not an error -- `python -m rtb.reporting`
        parses reports that belong to no campaign. The page and the
        terminal both then say the search context is unknown rather than
        assuming one look, which would be the flattering assumption.

        `role_snapshot` is ONE retained-extension role entry for this
        exact execution, or `None`. It is DATA and stays data: this class
        does not query `rtb.storage`, does not regenerate an extension and
        does not recalculate a single figure inside it. It is verified
        against this run's own stage and public candidate and then copied
        into the page's payload verbatim; a `None` renders the ordinary
        page with the extension declared absent, which is what every
        pre-existing caller keeps getting. A supplied entry that is not
        this run's own role raises `rtb.reporting.html.
        RoleSnapshotScopeError` rather than being rendered, so a foreign
        measurement can never be attributed to this candidate.
        """
        generated_at = self._stamp()
        analysis = analyze_backtest_report(
            report,
            identity,
            signal_evals=signal_evals,
            journal_text=journal_text,
            orphan_policy=orphan_policy,
        )
        search_cost = search_cost_of(analysis, trial_count=trial_count)
        funnel_payload = None
        if funnel_search_cost is not None:
            count = funnel_search_cost.get("trial_count")
            if (funnel_search_cost.get("status") != "complete"
                    or type(count) is not int or count < 1):
                count = None
            funnel_report = search_cost_of(analysis, trial_count=count)
            funnel_payload = {**funnel_search_cost, **search_cost_payload(funnel_report)}
        family_payload = self._family_search_cost(
            identity, analysis, family_key=family_key,
            family_campaign_trials=family_campaign_trials,
            family_identity_resolved=family_identity_resolved,
        )
        document = render_backtest_page(
            analysis,
            generated_at=generated_at,
            cost_model=cost_model,
            trial_count=trial_count,
            search_cost=search_cost,
            funnel_search_cost=funnel_payload,
            family_search_cost=family_payload,
            role_snapshot=role_snapshot,
        )
        path = self._write_new_backtest(
            self._target(identity, generated_at, "backtest"), document
        )
        self._publish_identity(path, document, identity, role_snapshot)
        self._write_metrics(
            path,
            analysis.summary,
            driven=bool(identity.driven),
            search_cost=search_cost,
            funnel_search_cost=funnel_payload,
            family_search_cost=family_payload,
        )
        self._refresh_index(generated_at)
        return ReportOutcome(
            page_path=path,
            cli_text=format_measurement(
                analysis,
                page_path=path,
                web_url=self._web_url(path),
                cost_model=cost_model,
                trial_count=trial_count,
                search_cost=search_cost,
                family_search_cost=family_payload,
            ),
            analysis=analysis,
        )

    def _family_search_cost(
        self,
        identity: RunIdentity,
        analysis: BacktestAnalysis,
        *,
        family_key: FamilyKey | None = None,
        family_campaign_trials: CampaignTrialTotal | None = None,
        family_identity_resolved: bool = False,
    ) -> dict[str, object] | None:
        """Informational family deflated Sharpe, computed read-only at report time.

        `None` for every report that is not a driven pipeline emission naming a
        campaign: loose, smoke and test reports keep their exact prior payload.
        Failures degrade to an explicit unavailable payload rather than failing
        the measured run or silently omitting the block.
        """
        if not identity.driven or not identity.campaign_id:
            return None
        try:
            from rtb.final_results_sources import default_final_results_sources_path

            repo_root = (
                Path(self.repo_root) if self.repo_root is not None
                else Path(__file__).resolve().parents[4]
            )
            registry = (
                Path(self.family_registry_path)
                if self.family_registry_path is not None
                else default_final_results_sources_path(repo_root)
            )
            sources, unverified = load_family_sources(registry, repo_root=repo_root)
            campaign_trial_count: int | None = None
            campaign_trial_reason: str | None = None
            if family_campaign_trials is not None:
                campaign_trial_count = family_campaign_trials.trial_count
                campaign_trial_reason = family_campaign_trials.reason
            resolved = family_identity_resolved or family_campaign_trials is not None
            if resolved:
                summary = summarize_family_trials(
                    sources,
                    current_campaign_id=identity.campaign_id,
                    current_key=family_key,
                    current_trial_count=campaign_trial_count,
                    current_trial_reason=campaign_trial_reason,
                    current_resolved=True,
                    unverified_sources=unverified,
                )
            else:
                summary = summarize_family_trials(
                    sources,
                    current_campaign_id=identity.campaign_id,
                    unverified_sources=unverified,
                )
            return family_search_cost_payload(
                summary, [trade.net for trade in analysis.trades]
            )
        except Exception:
            logging.getLogger(__name__).warning(
                "family search-cost evidence is unavailable for %s",
                identity.campaign_id, exc_info=True,
            )
            return unavailable_family_search_cost_payload(
                "family search-cost evidence is unavailable"
            )

    def emit_comparison(
        self,
        report: ComparisonReport,
        *,
        base_page: Path | None = None,
        variant_page: Path | None = None,
    ) -> ReportOutcome:
        """Write the paired reading of two backtests.

        `base_page`/`variant_page` are the already-written reports of the
        two sides. They are turned into RELATIVE links so the comparison
        is not a dead end: a reader who sees the drawdown move wants the
        trade list behind it, and the only other route is the index and a
        guess at which filename is which side. Relative because the same
        file is opened both from disk and through `rtb.api`, and an
        absolute path works in exactly one of those.

        NO METRIC SIDECAR, deliberately, for the same reason a grid page
        writes none: a comparison has TWO profit factors and picking one
        would put a fabricated number on the index -- the surface the
        operator judges strategies from.
        """
        generated_at = self._stamp()
        path = self._target(report.identity, generated_at, "comparison")
        document = render_comparison_page(
            report,
            generated_at=generated_at,
            base_page_url=self._relative_url(path, base_page),
            variant_page_url=self._relative_url(path, variant_page),
        )
        self._write(path, document)
        self._refresh_index(generated_at)
        return ReportOutcome(
            page_path=path,
            cli_text=format_comparison_measurement(
                report, page_path=path, web_url=self._web_url(path)
            ),
            comparison=report,
        )

    def emit_walk_forward(self, view: WalkForwardView) -> ReportOutcome:
        """Write the walk-forward page."""
        return self._emit_robustness(view, "walk-forward", render_walk_forward_page)

    def emit_true_walk_forward(self, view: WalkForwardView) -> ReportOutcome:
        """Write or reuse the professional forward-window evidence page."""
        return self._emit_robustness(
            view,
            "true-walk-forward",
            render_walk_forward_page,
            reuse_existing=True,
            payload_builder=build_walk_forward_payload,
        )

    def emit_sensitivity(self, view: SensitivityView) -> ReportOutcome:
        """Write or reuse the durable sensitivity evidence page."""
        return self._emit_robustness(
            view,
            "sensitivity",
            render_sensitivity_page,
            reuse_existing=True,
            payload_builder=build_sensitivity_payload,
        )

    def emit_approval(self, view: object) -> ReportOutcome:
        """The approved-for-demo summary.

        A SIDECAR FROM ITS OUT-OF-SAMPLE WINDOW, and the first version of
        this method wrote none. The reasoning was the robustness pages':
        "this summarises SEVERAL measured runs and has no profit factor of
        its own." That is the same over-application the operator already
        corrected once, on the grid page -- and they caught it again here,
        looking at a row of five dashes on the one page a demo decision is
        made from.

        The first clause is true and the conclusion skips a step. This
        page HAS a single measurement that stands for it: the
        out-of-sample run, one real measured backtest, the one the
        approval rests on and the number an operator judges by. What
        makes a number fabricated is standing for something it did not
        measure, not being one of many.

        A view with no out-of-sample window writes none, and now for the
        reason rather than by convention -- there is no measured run for
        the numbers to be about.
        """
        from rtb.reporting.html_approval import render_approval_page

        generated_at = self._stamp()
        identity = getattr(view, "identity", RunIdentity())
        significance, search_cost, family_cost = self._approval_oos_evidence(identity)
        path = self._write(
            self._target(identity, generated_at, "approved-for-demo"),
            render_approval_page(  # type: ignore[arg-type]
                view,
                generated_at=generated_at,
                significance=significance,
                search_cost=search_cost,
                family_search_cost=family_cost,
            ),
        )
        window = getattr(view, "out_of_sample", None)
        summary = getattr(window, "summary", None) if window is not None else None
        if summary is not None:
            # FROM THE IDENTITY, like every other call site, rather than a
            # hardcoded True. `approval_view` sets `driven` itself and a
            # literal here would agree with it by luck: two ways of
            # saying one thing is how they come apart.
            self._write_metrics(
                path,
                summary,
                driven=bool(identity.driven),
                search_cost=search_cost,
                family_search_cost=family_cost,
            )
        self._refresh_index(generated_at)
        return ReportOutcome(
            page_path=path,
            cli_text=format_approval_measurement(view, page_path=path, web_url=self._web_url(path)),
        )

    def _approval_oos_evidence(
        self,
        identity: RunIdentity,
    ) -> tuple[dict[str, object] | None, SearchCostReport | None, dict[str, object] | None]:
        """Reuse the newest bound pipeline OOS evidence, never gross summary proxies.

        The pipeline OOS backtest writer already computed and persisted this
        evidence. Its own paired net trades validate the retained significance;
        damaged data remains unavailable, never repaired by recalculation.
        Search cost retains the original trial count, not today's count.
        A borrowed stage name or mismatched identity is not evidence.
        """
        directory = self.root / identity.slug
        for report_path in sorted(directory.glob("*.html"), reverse=True):
            stage, _ = parse_report_stem(report_path.stem)
            if stage != "out-of-sample":
                continue
            if read_report_provenance(report_path) != PROVENANCE_PIPELINE:
                continue
            try:
                match = _REPORT_DATA.search(report_path.read_text(encoding="utf-8"))
                data = json.loads(match[1]) if match else None
                recorded = data["identity"]
                if recorded.get("stage") != "out-of-sample" or any(
                    recorded.get(key) != getattr(identity, key)
                    for key in _APPROVAL_OOS_IDENTITY_FIELDS
                ):
                    return None, None, None
                # The native OOS report records date-only tester bounds, while
                # the campaign stores UTC timestamps. Compare their dates, as
                # driver._report_identity does; do not shift the inclusive ToDate
                # or compare the approval page's deliberately absent window.
                for side in ("from", "to"):
                    measured = _parse_bound(recorded.get(f"window_{side}"))
                    expected = _parse_bound(getattr(identity, f"out_of_sample_{side}"))
                    if measured is None or expected is None or measured.date() != expected.date():
                        return None, None, None
            except OSError, ValueError, TypeError, KeyError, AttributeError:
                return None, None, None
            search_cost = _search_cost_report(read_report_search_cost(report_path))
            if (
                search_cost is not None
                and search_cost_payload(search_cost) != data.get("search_cost")
            ):
                search_cost = None
            family_cost = parse_family_search_cost(data.get("family_search_cost"))
            if (
                family_cost is not None
                and family_cost != read_family_search_cost_sidecar(report_path)
            ):
                family_cost = None
            # Validate the retained significance against its own paired NET trades
            # using the existing assessor. Do not replace damaged evidence with a
            # fresh result, or silently use StageWindow's gross closing profits.
            significance = None
            try:
                nets = [trade["net"] for trade in data["trades"]]
                if any(type(value) not in (float, int) for value in nets):
                    raise ValueError("invalid net trade result")
                expected = significance_payload(assess_net_results(nets))
                if data["significance"] == expected:
                    significance = data["significance"]
            except ValueError, TypeError, KeyError, OverflowError:
                pass
            return significance, search_cost, family_cost
        return None, None, None

    def emit_monte_carlo(self, view: MonteCarloView) -> ReportOutcome:
        """Write the Monte Carlo page and, for a T4.2 result, its distribution sidecar."""
        return self._emit_robustness(
            view, "monte-carlo", render_monte_carlo_page, sidecar=self._write_monte_carlo
        )

    def _write_monte_carlo(self, report_path: Path, view: MonteCarloView) -> None:
        """Write the `.monte-carlo.json` sidecar the index reads, if there is data.

        COPIED FROM THE STORED RESULT AND THE FROZEN PIN, NEVER RECOMPUTED:
        the distribution, ruin context, frozen risk policy, retained cost
        record and evidenced currency travel to the catalogue so it can show
        them in place. A result recorded before T4.2 writes nothing and the
        index reads it as "not recorded". Separate from `.metrics.json` on
        purpose: simulated quantiles never enter the backtest scalar columns.
        Like the metric sidecar, a failure here never costs the report.
        """
        if view.distribution is None:
            return
        try:
            payload = {
                "version": MONTE_CARLO_DISTRIBUTION_VERSION,
                "n_simulations": view.n_simulations,
                "currency": view.currency,
                "risk_of_ruin": view.risk_of_ruin,
                "prob_end_negative": view.prob_end_negative,
                "risk_policy": view.risk_policy,
                "cost_stress": view.cost_stress,
                "distribution": validate_monte_carlo_distribution(view.distribution),
            }
            self._write(
                monte_carlo_path_for(report_path),
                json.dumps(payload, indent=2, sort_keys=True, allow_nan=False) + chr(10),
                atomic=True,
            )
        except Exception:
            logging.getLogger(__name__).warning(
                "the Monte Carlo sidecar for %s could not be written; the report itself "
                "is unaffected and the index will show its distribution as not recorded",
                report_path,
                exc_info=True,
            )

    def _existing_durable_report(
        self, identity: RunIdentity, stage: str, *, expected_payload: dict[str, object]
    ) -> Path | None:
        """Return a page only when its own recorded payload proves the binding.

        The report's `report-data` payload is the established metadata record:
        it already contains the identity, measurements, criteria/configuration,
        and true-WFO verdict.  Reusing that record avoids inventing a second
        filename-based identity rule.  Legacy or damaged pages lack a complete
        bound payload and are historical files, not current authority.
        """
        directory = self.root / identity.slug
        if not directory.is_dir():
            return None
        reports = [
            path
            for path in directory.glob(f"{stage}-*.html")
            if parse_report_stem(path.stem)[0] == stage
        ]
        for path in sorted(
            reports,
            key=lambda path: (parse_report_stem(path.stem)[1] or "", path.name),
            reverse=True,
        ):
            try:
                match = _REPORT_DATA.search(path.read_text(encoding="utf-8"))
                if match is None:
                    continue
                payload = json.loads(match.group(1))
                if not isinstance(payload, dict):
                    continue
                payload.pop("copy", None)
                payload.pop("generated_at", None)
                if payload == expected_payload:
                    return path
            except (OSError, UnicodeDecodeError, json.JSONDecodeError):
                continue
        return None

    def _emit_robustness(
        self,
        view: object,
        stage: str,
        render,
        *,
        reuse_existing: bool = False,
        payload_builder=None,
        sidecar=None,
    ) -> ReportOutcome:
        """One path for every robustness page.

        NO METRIC SIDECAR, and for the same reason a grid that selected
        nothing writes none: a robustness stage does not produce a run
        with a profit factor and a drawdown of its own. Walk-forward has
        five folds, sensitivity has a sweep, Monte Carlo has a
        distribution, and the pre-OOS true walk-forward has one
        train/select/freeze/forward cycle per window -- there is no
        single measured backtest for the five headline numbers to be
        about, and picking one would be the fabrication the sidecar
        contract exists to prevent.

        The index therefore shows these rows with dashes in the metric
        columns, which is the honest reading: the report is there, and it
        is not the kind of report those columns describe.
        """
        identity = getattr(view, "identity", RunIdentity())
        expected_payload = None
        if reuse_existing and payload_builder is not None:
            expected_payload = payload_builder(view, self._stamp())
            expected_payload.pop("copy", None)
            expected_payload.pop("generated_at", None)
        path = (
            self._existing_durable_report(identity, stage, expected_payload=expected_payload)
            if expected_payload is not None
            else None
        )
        if path is None:
            generated_at = self._stamp()
            path = self._write(
                self._target(identity, generated_at, stage),
                render(view, generated_at=generated_at),
            )
            if sidecar is not None:
                # Before the index refresh, so the listing that announces the
                # page already carries what the page's sidecar records.
                sidecar(path, view)
            self._refresh_index(generated_at)
        elif reuse_existing:
            # A page from before keyed reuse may predate the current index.
            # Rebuild the listing without changing the immutable page bytes.
            self._refresh_index(self._stamp())
        return ReportOutcome(
            page_path=path,
            cli_text=format_robustness_measurement(
                view, stage, page_path=path, web_url=self._web_url(path)
            ),
            robustness=view,
        )

    @staticmethod
    def _relative_url(page: Path, target: Path | None) -> str | None:
        """`target` as a URL relative to `page`'s own directory.

        `None` when there is no target or when the two live on different
        Windows drives, which `os.path.relpath` refuses -- a case that
        costs one link rather than the whole page. Separators are
        normalised to `/`: a Windows backslash is a legal CHARACTER in a
        URL path segment rather than a separator, so a relative path
        spelled with backslashes resolves to one nonexistent segment.
        """
        if target is None:
            return None
        try:
            relative = os.path.relpath(target, page.parent)
        except ValueError:
            return None
        return relative.replace("\\", "/")

    def emit_grid(self, summary: GridSummary) -> ReportOutcome:
        generated_at = self._stamp()
        path = self._write(
            self._target(summary.identity, generated_at, summary.kind or "grid"),
            render_grid_page(summary, generated_at=generated_at),
        )
        self._write_grid_metrics(path, summary)
        self._refresh_index(generated_at)
        return ReportOutcome(
            page_path=path,
            cli_text=format_grid_measurement(
                summary, page_path=path, web_url=self._web_url(path)
            ),
            grid=summary,
        )

    def _write_grid_metrics(self, report_path: Path, summary: GridSummary) -> None:
        """Write the sidecar for a STRUCTURE, from the point it selected.

        A grid has twenty-five profit factors and none of its own, which
        used to be the whole argument for writing nothing. That skipped a
        step: the grid also has exactly ONE selected point, that point is
        a real measured backtest, and it is what advances to every later
        stage of the pipeline. An index row showing five dashes for an
        optimization hid the only outcome of that stage an operator needs.

        A structure that selected NOTHING still writes no sidecar, and now
        for the reason rather than by convention -- there is no chosen
        point for the numbers to be about, so dashes are the honest
        answer.

        WHICHEVER OF THE FIVE THE POINT KEPT, and no more. An optimization
        whose caller kept no per-point summary carries the trade count and
        the return ratio and genuinely never measured the rest, so those
        arrive as `null` and the index renders them as dashes -- the same
        field-at-a-time rule it already applies to a backtest sidecar.
        Filling them from anywhere else is the fabrication this seam is
        careful about.
        """
        point = summary.selected_point
        if point is None:
            return
        self._write_metric_payload(
            report_path,
            driven=bool(getattr(summary.identity, "driven", False)),
            profit_factor=point.profit_factor,
            return_to_max_drawdown=point.return_to_max_drawdown,
            max_drawdown_percent=point.max_drawdown_percent,
            max_stagnation_days=point.max_stagnation_days,
            trade_count=point.trade_count,
        )

    def _write_metrics(
        self,
        report_path: Path,
        summary: PerformanceSummary,
        *,
        driven: bool,
        search_cost: SearchCostReport | None,
        funnel_search_cost: dict[str, object] | None = None,
        family_search_cost: dict[str, object] | None = None,
    ) -> None:
        """Write the headline-metric sidecar beside a written report.

        COPIED FROM THE SUMMARY, NEVER RECOMPUTED. `CLAUDE.md` is explicit
        that hand-deriving any of these bypasses the extraction rules
        `rtb.tester.performance` owns and drifts between runs; this
        method's entire job is to move four already-measured numbers to a
        file the index can read cheaply.

        NON-FINITE IS WRITTEN AS `null`. `json.dumps` emits the bare
        tokens `NaN` and `Infinity`, which no other JSON reader accepts,
        so `allow_nan=False` would raise here and cost the sidecar
        instead. An undefined ratio is exactly what `None` already means
        on every one of these fields, so the degenerate case joins the
        absent case rather than inventing a third rendering.

        NEVER FAILS THE EMISSION, for the same reason `_refresh_index`
        does not: the report itself is already on disk by the time this
        runs, and losing a whole run's output because a decoration could
        not be written would be a strictly worse trade.
        """
        self._write_metric_payload(
            report_path,
            driven=driven,
            profit_factor=summary.profit_factor,
            return_to_max_drawdown=summary.return_to_max_drawdown,
            max_drawdown_percent=summary.max_drawdown_percent,
            max_stagnation_days=summary.max_stagnation_days,
            trade_count=summary.trade_count,
            search_cost=search_cost,
            funnel_search_cost=funnel_search_cost,
            family_search_cost=family_search_cost,
        )

    def _write_metric_payload(
        self,
        report_path: Path,
        *,
        driven: bool,
        profit_factor: float | None,
        return_to_max_drawdown: float | None,
        max_drawdown_percent: float | None,
        max_stagnation_days: float | None,
        trade_count: int | None,
        search_cost: SearchCostReport | None = None,
        funnel_search_cost: dict[str, object] | None = None,
        family_search_cost: dict[str, object] | None = None,
    ) -> None:
        """Serialise the five headline numbers beside a written report.

        ONE WRITER FOR BOTH SOURCES. A backtest supplies them from its
        `PerformanceSummary` and a structure from its selected point, and
        the two have to produce the same file shape --
        `read_report_metrics()` is one reader and the index one renderer,
        so a second spelling here would be a second contract nothing
        enforces.
        """
        try:
            payload = {
                # WHO EMITTED IT, beside the numbers rather than in a file
                # of its own: the sidecar is already read once per report
                # by both scanners, and a second file would be a second
                # thing to keep in step.
                PROVENANCE_KEY: (
                    PROVENANCE_PIPELINE if driven else PROVENANCE_EXPLORATORY
                ),
                "profit_factor": _finite(profit_factor),
                "return_to_max_drawdown": _finite(return_to_max_drawdown),
                "max_drawdown_percent": _finite(max_drawdown_percent),
                "max_stagnation_days": _finite(max_stagnation_days),
                "trade_count": trade_count,
            }
            if search_cost is not None:
                payload[SEARCH_COST_KEY] = search_cost_payload(search_cost)
            if funnel_search_cost is not None:
                payload["funnel_search_cost"] = funnel_search_cost
            if family_search_cost is not None:
                payload["family_search_cost"] = family_search_cost
            self._write(
                metrics_path_for(report_path),
                json.dumps(payload, indent=2, sort_keys=True) + "\n",
            )
        except Exception:
            logging.getLogger(__name__).warning(
                "the metric sidecar for %s could not be written; the report "
                "itself is unaffected and the index will show no metrics for it",
                report_path,
                exc_info=True,
            )

    def _web_url(self, path: Path) -> str | None:
        """`<base>/reports/<slug>/<name>` for a written report."""
        if not self.public_base_url:
            return None
        try:
            relative = path.relative_to(self.root)
        except ValueError:
            # The report was written outside this writer's own root, so
            # the API could not serve it under `/reports` either. No URL
            # is the honest answer; a composed one would 404.
            return None
        return (
            self.public_base_url.rstrip("/")
            + "/reports/"
            + "/".join(relative.parts)
        )

    def _refresh_index(self, generated_at: datetime) -> None:
        """Rewrite `<root>/index.html` after every emission.

        Regenerated rather than appended to, because the directory is the
        source of truth: a report deleted by hand disappears from the
        next index, and an index built by accumulating writes would keep
        claiming it forever.

        NEVER FAILS THE EMISSION. The report itself is already on disk by
        the time this runs, and losing the whole run's output because a
        listing could not be rebuilt would be a strictly worse trade.
        """
        try:
            entries = scan_reports(self.root)
            document = render_index_page(
                entries,
                generated_at=generated_at,
                # The DIRECTORY NAME, never the absolute path. This page
                # is served over HTTP, and it was the one body on that
                # surface carrying the server's install path -- against
                # the grain of every other route, which keeps filesystem
                # detail out of a response entirely.
                root_label=self.root.name,
            )
            self._write(self.root / "index.html", document, atomic=True)
        except Exception:
            logging.getLogger(__name__).warning(
                "the report index at %s could not be rebuilt; the reports "
                "themselves are unaffected",
                self.root,
                exc_info=True,
            )


def _finite(value: float | None) -> float | None:
    """`value`, or `None` when it is absent or not a finite number.

    The sidecar's single normalisation point. `PerformanceSummary`
    already refuses to invent a number for a degenerate run -- a zero
    drawdown yields `None` rather than `inf` -- so in practice this only
    ever forwards. It stands because `json.dumps` would happily write the
    bare token `Infinity` if one ever did arrive, producing a file no
    conforming JSON reader accepts, and because "no measurement" already
    has a rendering here: the same `None` every absent field uses.
    """
    if value is None or not math.isfinite(value):
        return None
    return value


def _search_cost_report(payload: dict[str, object] | None) -> SearchCostReport | None:
    """Restore a complete writer-produced payload as its typed value.

    `read_report_search_cost()` is deliberately fail-soft and may return a
    partial mapping for damaged sidecars.  Approval reuse is stricter: the
    fields needed by `SearchCostReport` must retain their validated types or
    the evidence is unavailable.
    """
    if payload is None:
        return None
    verdict = payload.get("verdict")
    trade_count = payload.get("trade_count")
    approximate = payload.get("approximate")
    if (
        not isinstance(verdict, str)
        or not isinstance(trade_count, int)
        or isinstance(trade_count, bool)
        or type(approximate) is not bool
    ):
        return None
    try:
        return SearchCostReport(
            verdict=SearchCostVerdict(verdict),
            trade_count=trade_count,
            trial_count=cast(int | None, payload.get("trial_count")),
            sharpe_per_trade=cast(float | None, payload.get("sharpe_per_trade")),
            undeflated_confidence=cast(
                float | None, payload.get("undeflated_confidence")
            ),
            selection_bar=cast(float | None, payload.get("selection_bar")),
            deflated_confidence=cast(
                float | None, payload.get("deflated_confidence")
            ),
            approximate=approximate,
        )
    except ValueError:
        return None


def scan_reports(root: Path) -> tuple[ReportEntry, ...]:
    """Every report under `root`, newest first.

    Shared with `rtb.api.routes.reports`, which answers `GET /reports`
    with the same scan so the live listing and the embedded snapshot
    cannot disagree about what a report IS.

    A MISSING ROOT IS EMPTY, NOT AN ERROR: before the first report is
    written the directory does not exist, and that is a legitimate state
    rather than a misconfiguration. Nothing here creates it -- only the
    writer does, so a reader can never leave an empty tree behind.

    Only `<slug>/<name>.html` is listed. `index.html` sits at the root
    and is excluded by the shape itself, and a stray file at any other
    depth is ignored rather than guessed at. The `.metrics.json` sidecar
    beside each report falls out of the same glob -- it is READ for the
    entry it belongs to and never listed as an entry of its own.
    """
    if not root.is_dir():
        return ()
    entries: list[ReportEntry] = []
    for directory in sorted(path for path in root.iterdir() if path.is_dir()):
        for report in sorted(directory.glob("*.html")):
            try:
                size = report.stat().st_size
            except OSError:
                # `stat()` can fail on a file being written right now.
                # Skipping one entry beats failing the whole listing.
                continue
            stage, generated_at = parse_report_stem(report.stem)
            entries.append(
                ReportEntry(
                    slug=directory.name,
                    name=report.name,
                    stage=stage,
                    generated_at=generated_at,
                    size_bytes=size,
                    url=f"{directory.name}/{report.name}",
                    metrics=read_report_metrics(report),
                    search_cost=read_report_search_cost(report),
                    funnel_search_cost=read_report_funnel_search_cost(report),
                    family_search_cost=read_family_search_cost_sidecar(report),
                    monte_carlo=read_report_monte_carlo(report),
                    kind=classify_report(stage, read_report_provenance(report)),
                )
            )
    # Newest first WITHIN each candidate; the page groups by candidate and
    # relies on this order inside each group.
    entries.sort(key=lambda entry: (entry.slug, entry.name), reverse=True)
    entries.sort(key=lambda entry: entry.slug)
    return tuple(entries)
