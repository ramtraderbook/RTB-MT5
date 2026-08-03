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

import logging
import os
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Protocol

from rtb.flow.diagnostics import SignalEvalRecord
from rtb.reporting.analysis import assemble_analysis
from rtb.reporting.assets import DEFAULT_THEME
from rtb.reporting.cli import format_grid_measurement, format_measurement
from rtb.reporting.html import render_backtest_page
from rtb.reporting.html_grid import render_grid_page
from rtb.reporting.index_page import ReportEntry, render_index_page
from rtb.reporting.integrity import OrphanPolicy, build_integrity_report
from rtb.reporting.models import BacktestAnalysis, GridSummary, RunIdentity
from rtb.reporting.trades import build_balance_curve, build_paired_trades, pair_report_deals
from rtb.reports_root import default_reports_root, parse_report_stem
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
    ) -> ReportOutcome: ...

    def emit_grid(self, summary: GridSummary) -> ReportOutcome: ...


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
    theme: str = DEFAULT_THEME
    """Which look every page this writer emits is rendered in.

    A writer emits ONE theme. To compare two, construct two writers over
    the same root and emit the same run through both -- the reports land
    side by side under the same candidate and the index lists them
    together, which is the whole point of keeping the look separable
    from the content.
    """

    public_base_url: str | None = None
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
        safe_stage = "".join(
            character if character.isalnum() or character in "-_" else "-"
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

    def emit_backtest(
        self,
        report: BacktestReport,
        identity: RunIdentity,
        *,
        signal_evals: Sequence[SignalEvalRecord] | None = None,
        journal_text: str | None = None,
        orphan_policy: OrphanPolicy | None = None,
    ) -> ReportOutcome:
        generated_at = self._stamp()
        analysis = analyze_backtest_report(
            report,
            identity,
            signal_evals=signal_evals,
            journal_text=journal_text,
            orphan_policy=orphan_policy,
        )
        path = self._write(
            self._target(identity, generated_at, "backtest"),
            render_backtest_page(analysis, generated_at=generated_at, theme=self.theme),
        )
        self._refresh_index(generated_at)
        return ReportOutcome(
            page_path=path,
            cli_text=format_measurement(
                analysis, page_path=path, web_url=self._web_url(path)
            ),
            analysis=analysis,
        )

    def emit_grid(self, summary: GridSummary) -> ReportOutcome:
        generated_at = self._stamp()
        path = self._write(
            self._target(summary.identity, generated_at, summary.kind or "grid"),
            render_grid_page(summary, generated_at=generated_at, theme=self.theme),
        )
        self._refresh_index(generated_at)
        return ReportOutcome(
            page_path=path,
            cli_text=format_grid_measurement(
                summary, page_path=path, web_url=self._web_url(path)
            ),
            grid=summary,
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
                theme=self.theme,
            )
            self._write(self.root / "index.html", document, atomic=True)
        except Exception:
            logging.getLogger(__name__).warning(
                "the report index at %s could not be rebuilt; the reports "
                "themselves are unaffected",
                self.root,
                exc_info=True,
            )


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
    depth is ignored rather than guessed at.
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
                )
            )
    # Newest first WITHIN each candidate; the page groups by candidate and
    # relies on this order inside each group.
    entries.sort(key=lambda entry: (entry.slug, entry.name), reverse=True)
    entries.sort(key=lambda entry: entry.slug)
    return tuple(entries)
