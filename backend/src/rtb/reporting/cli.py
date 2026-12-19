"""The terminal rendering of a backtest reading.

This is NOT a text mirror of the web page. The two answer different
questions and are sized accordingly:

- the CLI block is the fast read, in the terminal where the run just
  happened. It has to fit on a screen and be scannable without
  scrolling, so it carries the metric table, the derived breakdowns as
  compact columns, the integrity findings, and the `file://` path;
- the page is the rich artefact -- curves, an interactive trade table, a
  monthly matrix, tooltips, the full rejected-order appendix. It carries
  MORE than the CLI, not the same content in a different font.

The CLI block therefore ends by pointing at the page rather than trying
to substitute for it.

## Verdict and measurement stay separate

`format_measurement()` prints numbers. It never prints a PASS/FAIL. The
operator protocol (`CLAUDE.md`, "A gate verdict and a measurement are
separate facts") requires the two to be stated apart, because a stage can
fail its gate on healthy numbers and pass it on terrible ones. A caller
that has a verdict prints it itself, next to this block, not inside it.

Every value here comes from `PerformanceSummary` or from
`rtb.reporting.analysis`. Nothing is recomputed -- the ad-hoc
recomputation this module exists to replace is exactly how a reported
number drifts from the one the gate actually used.
"""

from __future__ import annotations

from pathlib import Path

from rtb.reporting.comparison import ComparisonReport
from rtb.reporting.copy_es import COPY
from rtb.reporting.costs import CostModel, adjust_for_costs
from rtb.reporting.integrity import THRESHOLD_DECLARED
from rtb.reporting.models import AnalysisBucket, BacktestAnalysis, GridSummary
from rtb.reporting.search_cost import (
    SearchCostReport,
    SearchCostVerdict,
    search_cost_of,
)
from rtb.reporting.significance import (
    SignificanceReport,
    SignificanceVerdict,
    significance_of,
)
from rtb.reporting.surface import build_surface

__all__ = [
    "format_approval_measurement",
    "format_comparison_measurement",
    "format_grid_measurement",
    "format_measurement",
    "format_report_link",
    "format_robustness_measurement",
]

_DASH = "—"
_WIDTH = 78

# EVERY CHARACTER THIS MODULE EMITS MUST SURVIVE cp1252.
#
# That is the default console encoding on the Windows hosts this project
# runs on, and `print()` raises `UnicodeEncodeError` on anything outside
# it -- so a box-drawing rule (U+2500), a rightwards arrow (U+2192) or a
# thin space (U+2009) in this block would crash `python -m
# rtb.orchestrator` at the exact moment it tried to report its results,
# turning a successful run into a traceback. Measured rather than
# assumed: the first draft of this module used all three and did
# precisely that.
#
# ASCII for every structural character, therefore. Accented Spanish
# letters, the middle dot, the ellipsis and the em dash are kept: all of
# them are inside cp1252.
_RULE_CHARACTER = "-"
_ARROW = "->"

_COST_LABEL_WIDTH = 42
"""Room for a side name AND a metric name in the cost block's first
column.

The metric tables elsewhere in this module label a row with the metric
alone and fit in thirty. The cost block prefixes each row with which side
it belongs to, and `Optimizada · Expectativa por operación` is
thirty-eight characters -- so a thirty-wide column silently pushed both
value columns out of alignment on exactly the rows the operator reads
this block for.
"""


def _label(key: str) -> str:
    value = COPY.get(key)
    return value if isinstance(value, str) else f"?{key}"


def _number(value: float | None, digits: int = 2) -> str:
    """A number in es-AR notation (`1.234,56`), or an em dash when it is
    not measurable.

    The dash is the whole point and is not cosmetic: `None` here means
    the quantity could not be measured from the run, and printing `0.00`
    would be indistinguishable from a genuine zero. Same discipline the
    page applies -- see `rtb.reporting.models`.
    """
    if value is None:
        return _DASH
    rendered = f"{value:,.{digits}f}"
    # Swapped through a placeholder so the two replacements cannot
    # consume each other's output.
    return rendered.replace(",", "\x00").replace(".", ",").replace("\x00", ".")


def _signed(value: float | None, digits: int = 2) -> str:
    if value is None:
        return _DASH
    return ("+" if value > 0 else "") + _number(value, digits)


def _percent(value: float | None, digits: int = 1) -> str:
    if value is None:
        return _DASH
    return _number(value, digits) + " %"


def _rule(title: str = "") -> str:
    if not title:
        return _RULE_CHARACTER * _WIDTH
    prefix = f"{_RULE_CHARACTER * 2} {title} "
    return prefix + _RULE_CHARACTER * max(0, _WIDTH - len(prefix))


def _rows(pairs: list[tuple[str, str]], columns: int = 2) -> list[str]:
    """Lay `pairs` out in `columns` label/value columns.

    Fixed-width so the values line up vertically; a terminal table whose
    columns wander is harder to scan than a plain list, which defeats the
    reason this block is compact in the first place.
    """
    cell_width = _WIDTH // columns
    available = cell_width - 2
    lines: list[str] = []
    pending: list[str] = []

    def flush() -> None:
        if pending:
            lines.append("".join(cell.ljust(cell_width) for cell in pending).rstrip())
            pending.clear()

    for label, value in pairs:
        text = f"{label}: {value}"
        if len(text) > available:
            # TOO LONG FOR A COLUMN GETS ITS OWN LINE, NEVER AN ELLIPSIS.
            # An earlier revision truncated, which silently ate the end of
            # a traded date range and of the breakeven comparison -- the
            # two values in this block most likely to be long, and the
            # ones an operator is most likely to be reading it for. A
            # report that hides a number is worse than one that wraps.
            flush()
            lines.append(text)
            continue
        pending.append(text)
        if len(pending) == columns:
            flush()
    flush()
    return lines


def _bucket_lines(buckets: tuple[AnalysisBucket, ...], labeller) -> list[str]:
    lines: list[str] = []
    for bucket in buckets:
        name = labeller(bucket).ljust(18)
        if bucket.is_empty:
            lines.append(f"  {name} {_label('chart_empty_bucket')}")
            continue
        lines.append(
            f"  {name} {_signed(bucket.net).rjust(14)}"
            f"   {str(bucket.trade_count).rjust(4)} ops"
            f"   {_percent(bucket.win_rate_percent).rjust(8)}"
        )
    return lines


def format_report_link(path: Path | str) -> str:
    """The `file://` URL for a generated page.

    `Path.as_uri()` rather than string concatenation: on Windows it
    produces `file:///C:/...` with the drive letter and the separators a
    terminal will actually turn into a working link, which manual
    prefixing gets wrong in both respects.
    """
    return Path(path).resolve().as_uri()


def format_measurement(
    analysis: BacktestAnalysis,
    *,
    page_path: Path | str | None = None,
    web_url: str | None = None,
    cost_model: CostModel | None = None,
    trial_count: int | None = None,
    search_cost: SearchCostReport | None = None,
    family_search_cost: dict[str, object] | None = None,
) -> str:
    """The operator's terminal block for one backtest.

    `page_path` prints the `file://` path -- the report as it exists on
    this machine. `web_url` prints the HTTP URL the same file is reachable
    at through a running `rtb.api`, which is the one an operator can
    actually send to someone else. Both are shown when both are known: a
    `file://` link is useless off this host, and an HTTP link is useless
    with no server up.
    """
    summary = analysis.summary
    integrity = analysis.integrity
    extremes = analysis.extremes
    identity = analysis.identity

    lines: list[str] = []
    header = " · ".join(
        part
        for part in (identity.symbol, identity.period, identity.candidate_id, identity.stage)
        if part
    )
    lines.append(_rule(header or "backtest"))

    lines.append("")
    lines.extend(
        _rows(
            [
                (_label("m_net_profit"), _signed(summary.net_profit)),
                (_label("m_profit_factor"), _number(summary.profit_factor)),
                (_label("m_return_dd"), _number(summary.return_to_max_drawdown)),
                (
                    _label("m_trades"),
                    f"{summary.trade_count} "
                    f"({summary.deal_count if summary.deal_count is not None else _DASH}"
                    f" {_label('cli_deals')})",
                ),
                (
                    _label("m_max_dd"),
                    f"{_number(summary.max_drawdown)} "
                    f"({_percent(summary.max_drawdown_percent, 2)})",
                ),
                (
                    _label("m_stagnation"),
                    f"{_number(summary.max_stagnation_days, 1)} {_label('cli_days_unit')}",
                ),
                (_label("m_expectancy"), _signed(summary.expected_payoff)),
                (_label("m_win_rate"), _percent(summary.win_rate_percent, 2)),
                (_label("m_avg_win"), _number(summary.average_win)),
                (_label("m_avg_loss"), _number(summary.average_loss)),
                (_label("m_final_balance"), _number(summary.final_balance)),
                (
                    _label("cli_traded_range"),
                    f"{_stamp(summary.first_trade_at)} {_ARROW} {_stamp(summary.last_trade_at)}",
                ),
            ]
        )
    )

    lines.append("")
    lines.append(_rule(_label("sec_sides")))
    lines.extend(
        _rows(
            [
                (_label("s_payoff"), _number(extremes.payoff_ratio, 3)),
                # Both sides on NET. The breakeven rate is derived from
                # the net payoff, so quoting it against the summary's
                # GROSS win rate compares two bases and understates the
                # gap -- see `TradeExtremes`. The gross rate is still
                # reported, on its own line, under its own name.
                (
                    _label("s_breakeven"),
                    f"{_percent(extremes.breakeven_win_rate_percent)} "
                    f"({_label('cli_achieves')} "
                    f"{_percent(extremes.net_win_rate_percent)})",
                ),
                (_label("s_net_win_rate"), _percent(extremes.net_win_rate_percent, 2)),
                (_label("cli_gross_win_rate"), _percent(summary.win_rate_percent, 2)),
                (_label("s_avg_net_win"), _number(extremes.average_net_win)),
                (_label("s_avg_net_loss"), _number(extremes.average_net_loss)),
                (_label("s_largest_win"), _number(extremes.largest_win)),
                (_label("s_largest_loss"), _number(extremes.largest_loss)),
                (_label("s_win_streak"), str(extremes.max_win_streak)),
                (_label("s_loss_streak"), str(extremes.max_loss_streak)),
                (
                    _label("s_median_hold"),
                    f"{_number(extremes.median_hold_days, 1)} {_label('cli_days_unit')}",
                ),
                (
                    _label("cli_mean_hold"),
                    f"{_number(extremes.average_hold_days, 1)} {_label('cli_days_unit')}",
                ),
            ]
        )
    )

    lines.append("")
    lines.append(_rule(_label("sec_year")))
    lines.extend(_bucket_lines(analysis.by_year, lambda bucket: bucket.label))

    lines.append("")
    lines.append(_rule(_label("sec_weekday")))
    lines.extend(
        _bucket_lines(analysis.by_weekday, lambda bucket: _label("weekday_" + bucket.key))
    )

    lines.append("")
    lines.append(_rule(_label("sec_duration")))
    lines.extend(
        _bucket_lines(analysis.by_duration, lambda bucket: _label("band_" + bucket.key))
    )

    lines.append("")
    lines.append(_rule(_label("cli_sides")))
    lines.extend(_bucket_lines(analysis.by_side, lambda bucket: _label("side_" + bucket.key)))

    lines.extend(_significance_lines(significance_of(analysis)))
    lines.extend(
        _search_cost_lines(
            search_cost or search_cost_of(analysis, trial_count=trial_count)
        )
    )
    lines.extend(_family_search_cost_lines(family_search_cost))

    if cost_model is not None and not cost_model.is_free:
        lines.extend(_cost_lines(analysis, cost_model))

    lines.extend(_integrity_lines(integrity, len(analysis.trades)))

    if page_path is not None or web_url is not None:
        lines.append("")
        lines.append(_rule(_label("cli_web_report")))
        if web_url is not None:
            lines.append(f"  {_label('cli_web_link')}")
            lines.append(f"    {web_url}")
        if page_path is not None:
            lines.append(f"  {format_report_link(page_path)}")

    lines.append("")
    return "\n".join(lines)


def _stamp(value) -> str:
    return value.isoformat(sep=" ", timespec="minutes") if value is not None else _DASH


def _integrity_lines(integrity, trade_count: int) -> list[str]:
    """The integrity findings, or an honest statement of what could not
    be checked.

    THE CLEAN MESSAGE REQUIRES `fully_analysed`, not merely an absence of
    findings. An earlier revision printed "sin hallazgos" whenever
    `has_findings` was false -- which is exactly what a run with no
    diagnostic log and no journal produces, since neither absent check
    can contribute a finding. The reader took that as a clean bill of
    health for two checks that never ran, violating this package's own
    stated contract.

    The two are mutually exclusive by construction: the clean message
    returns early, and every "unavailable" branch below runs INSTEAD of
    it, never alongside it.
    """
    lines = ["", _rule(_label("sec_integrity"))]

    if not integrity.has_findings and integrity.fully_analysed:
        lines.append("  " + _label("cli_no_findings"))
        return lines

    if integrity.orphan_unavailable_kind:
        lines.append(f"  [·] {_label('integrity_orphans_unavailable')}")
        lines.extend(_wrap(_orphan_unavailable(integrity, trade_count), indent=6))
    elif integrity.orphans:
        longest = max(span.hold_days for span in integrity.orphans)
        lines.append(
            "  [!] "
            + _label("cli_orphans_found")
            .replace("{count}", str(len(integrity.orphans)))
            .replace("{total}", str(trade_count))
        )
        lines.append(
            "      "
            + _label("cli_orphan_threshold")
            .replace("{threshold}", _number(integrity.orphan_threshold_days, 1))
            .replace("{basis}", _threshold_basis(integrity))
            .replace("{longest}", _number(longest, 1))
        )
        lines.append(
            "      "
            + _label("cli_orphan_days")
            .replace("{days}", _number(integrity.orphan_days, 0))
            .replace("{window}", _number(integrity.window_days, 0))
            .replace("{share}", _percent(integrity.orphan_share_of_window_percent))
        )
        lines.append(
            "      "
            + _label("cli_orphan_net")
            .replace("{net}", _signed(integrity.net_attributed_to_orphans))
            .replace("{share}", _percent(integrity.orphan_share_of_net_percent, 0))
            .replace("{clean}", _signed(integrity.net_excluding_orphans))
            .replace("{count}", str(integrity.trades_excluding_orphans))
        )
        lines.append(
            "      "
            + _label("cli_orphan_exposure")
            .replace("{real}", _percent(integrity.real_exposure_percent))
            .replace("{nominal}", _percent(integrity.nominal_exposure_percent))
        )
        if not integrity.window_is_declared:
            # Which denominator produced those percentages is not
            # cosmetic: the observed span excludes however long the
            # strategy waited before entering, so exposure against it
            # reads systematically higher.
            lines.extend(_wrap(_label("cli_window_observed"), indent=6))

    if integrity.reconciliation is None:
        # WHICH input was missing, not merely THAT the cotejo could not
        # run. `reconciliation` is None whenever no parsed `signal_evals`
        # arrived, and that is a different fact from "no journal
        # arrived" -- both used to print "sin log diagnóstico", so a
        # report that HAD a journal (and printed its rejected-order
        # appendix a few lines below, harvested from it) denied having
        # one. `journal_available` is the field that tells them apart.
        unavailable_label = (
            "cli_reconciliation_unparsed"
            if integrity.journal_available
            else "cli_reconciliation_unavailable"
        )
        headline_label = (
            "integrity_decisions_not_parsed"
            if integrity.journal_available
            else "integrity_no_diagnostic_log"
        )
        lines.append(f"  [·] {_label(headline_label)}: {_label(unavailable_label)}")
    elif not integrity.reconciliation.reconciled:
        lines.append(
            "  [!] "
            + _label("cli_reconciliation_gap")
            .replace("{decisions}", str(integrity.reconciliation.entry_decisions))
            .replace("{trades}", str(integrity.reconciliation.reported_trades))
            .replace("{missing}", f"{integrity.reconciliation.missing:+d}")
        )
    else:
        lines.append(
            "  [ok] "
            + _label("cli_reconciliation_ok").replace(
                "{decisions}", str(integrity.reconciliation.entry_decisions)
            )
        )

    if not integrity.journal_available:
        # Distinct from "no rejections found": an empty rejection list is
        # what a CLEAN journal also produces, so collapsing the two would
        # let a run whose journal was never supplied read as a run whose
        # broker refused nothing.
        lines.append(f"  [·] {_label('integrity_no_journal')}")
    elif integrity.rejected_orders:
        exits = sum(1 for order in integrity.rejected_orders if order.is_exit)
        reasons = sorted({order.reason for order in integrity.rejected_orders})
        lines.append(
            "  [!] "
            + _label("cli_rejected")
            .replace("{count}", str(len(integrity.rejected_orders)))
            .replace("{entries}", str(len(integrity.rejected_orders) - exits))
            .replace("{exits}", str(exits))
        )
        lines.extend(
            _wrap(_label("cli_rejected_reasons").replace("{reasons}", ", ".join(reasons)), indent=6)
        )

    if integrity.concurrent_same_side_closes:
        # A DIFFERENT finding from a degraded pairing, and printed as its
        # own line for that reason: pairing succeeded on these deals and
        # may have matched the wrong leg, which is not the same as
        # refusing to match at all.
        lines.append(f"  [!] {_label('sec_integrity_overlap')}")
        lines.extend(
            _wrap(
                _label("cli_overlap").replace(
                    "{count}", str(integrity.concurrent_same_side_closes)
                ),
                indent=6,
            )
        )

    if not integrity.pairing_ok:
        lines.append(
            "  [!] "
            + _label("cli_pairing_degraded").replace(
                "{count}", str(integrity.ambiguous_deal_count)
            )
        )
    return lines



def _threshold_basis(integrity) -> str:
    """The threshold's provenance in Spanish, rendered from the KIND the
    analysis layer emits.

    The analysis layer deliberately produces no prose -- see
    `IntegrityReport`. Every user-visible sentence in this package comes
    from `rtb.reporting.copy_es`, including this one.
    """
    if integrity.orphan_threshold_kind == THRESHOLD_DECLARED:
        return _label("orphan_basis_declared").replace(
            "{threshold}", _number(integrity.orphan_threshold_days, 1)
        )
    return (
        _label("orphan_basis_robust_median")
        .replace("{multiple}", _number(integrity.orphan_robust_multiple, 0))
        .replace("{median}", _number(integrity.orphan_threshold_median_days, 1))
    )


def _orphan_unavailable(integrity, trade_count: int) -> str:
    return (
        _label("orphan_unavailable_" + integrity.orphan_unavailable_kind)
        .replace("{count}", str(trade_count))
        .replace("{minimum}", str(integrity.orphan_minimum_trades))
        .replace("{median}", _number(integrity.orphan_threshold_median_days, 2))
    )


def _wrap(text: str, *, indent: int) -> list[str]:
    """Soft-wrap `text` to the block width, at word boundaries.

    Used only for the long explanatory sentences. Wrapping rather than
    truncating, for the reason `_rows()` states: a terminal report must
    never be the thing that hides a number from the operator reading it.
    """
    room = max(20, _WIDTH - indent)
    pad = " " * indent
    out: list[str] = []
    current = ""
    for word in text.split():
        candidate = word if not current else f"{current} {word}"
        if len(candidate) > room:
            out.append(pad + current)
            current = word
        else:
            current = candidate
    if current:
        out.append(pad + current)
    return out


def _significance_lines(significance: SignificanceReport) -> list[str]:
    """The sampling-error block, or an honest statement that it could not
    be measured.

    UNCONDITIONAL, unlike the cost block below. Every number it needs is
    already in the analysis, so omitting it would leave the operator with
    a hit rate and no sense of how much sample stands behind it -- which
    is presenting an estimate as a measurement.
    """
    lines = ["", _rule(_label("cli_significance"))]
    # Guarded on `verdict`, which is what the block below dereferences.
    # Testing `crosses_breakeven` here and using `verdict` there would be
    # two conditions that happen to agree today; one rule cannot drift.
    if not significance.measurable or significance.verdict is None:
        lines.append("  [·] " + _label("cli_sig_unavailable"))
        return lines
    lines.extend(
        _rows(
            [
                (_label("s_payoff"), _number(significance.payoff_ratio, 3)),
                (
                    _label("sig_breakeven"),
                    _percent(significance.breakeven_win_rate_percent, 2),
                ),
                (
                    _label("sig_observed"),
                    _percent(significance.observed_win_rate_percent, 2),
                ),
                (_label("sig_margin"), _signed(significance.margin_percentage_points, 2)),
                (
                    _label("sig_error"),
                    _number(significance.standard_error_percentage_points, 2),
                ),
                (
                    _label("sig_margin_errors"),
                    _signed(significance.margin_in_standard_errors, 2),
                ),
                (
                    _label("cli_sig_interval"),
                    f"{_percent(significance.confidence_low_percent)} "
                    f"{_ARROW} {_percent(significance.confidence_high_percent)}",
                ),
            ]
        )
    )
    # THREE states, from `SignificanceReport.verdict`. Keying this on
    # `crosses_breakeven` alone gave two sentences for three findings, and
    # since the not-crossing copy asserted a SIDE, an interval sitting
    # entirely BELOW the requirement -- a loss distinguishable from zero --
    # printed "[ok] el intervalo queda por encima del punto de equilibrio".
    # `[ok]` is reserved for ABOVE; the other two are both findings against
    # the strategy, for opposite reasons.
    verdict = significance.verdict
    marker = "[ok]" if verdict is SignificanceVerdict.ABOVE else "[!]"
    lines.append(f"  {marker} {_label(f'cli_sig_{verdict.value}')}")
    if significance.normal_approximation_adequate is False:
        lines.extend(_wrap(_label("sig_approximation_thin"), indent=6))
    return lines


def _family_search_cost_lines(payload: dict[str, object] | None) -> list[str]:
    """Informational family-level search cost beside the campaign-only block."""
    if payload is None:
        return []
    lines = ["", _rule(_label("cli_family_search_cost"))]
    family_trials = payload.get("trial_count")
    campaign_trials = payload.get("campaign_trial_count")
    deflated = payload.get("deflated_confidence")
    pairs = [
        (
            _label("family_trials"),
            _number(family_trials, 0) if isinstance(family_trials, int) else _DASH,
        ),
        (
            _label("family_campaign_trials"),
            _number(campaign_trials, 0) if isinstance(campaign_trials, int) else _DASH,
        ),
        (
            _label("family_deflated"),
            _percent(_as_percent(deflated), 1) if isinstance(deflated, (int, float)) else _DASH,
        ),
    ]
    lines.extend(_rows(pairs))
    if payload.get("status") == "partial":
        lines.extend(_wrap(
            _label("family_partial") + ": " + str(payload.get("reason") or ""), indent=6
        ))
    lines.extend(_wrap(_label("family_caveat"), indent=6))
    return lines


def _search_cost_lines(report: SearchCostReport) -> list[str]:
    """The multiple-testing block, or an honest statement of which half
    is missing.

    UNCONDITIONAL, like `_significance_lines()` above and for a stronger
    reason. The sampling-error block can at least be inferred from a
    trade count a reader can see; nothing else on this page hints that
    the run is one draw out of several, so omitting this block whenever
    the trial count is absent would make "we never counted" and "we
    counted, it was fine" look identical.

    FIVE states, and the THREE that produce no deflated figure are kept
    apart. `UNMEASURABLE` says the return series cannot support a
    Sharpe; `UNCHARGED` says the Sharpe is fine and nobody supplied a
    search context; `IMPOSSIBLE_COUNT` says somebody supplied one below
    1, which cannot describe a search containing this run. Each sends a
    reader somewhere different, and NONE of the three earns an
    affirmative mark.

    They do NOT share a marker, and this paragraph claimed they did for
    one review round. `UNMEASURABLE` returns early with `[·]`, because
    there is no measurement to qualify — the block is a statement that
    the series cannot support a Sharpe, and `[!]` on it would read as a
    finding against a strategy nothing was computed about. The other two
    DO carry a measured Sharpe and take `[!]`, which this file defines
    (below) as a finding against the strategy OR against the evidence:
    an uncounted search and an impossible count are both the second
    kind. The page ranks all three into one `warn` tier
    (`page.js`, `sc-verdict`), so the two surfaces agree on severity and
    deliberately differ on how many marks they spend saying it.

    `[ok]` is reserved for a CLEARS that also reaches
    `CONVENTIONAL_CONFIDENCE`. That is stricter than the verdict, and
    deliberately: clearing the selection bar is arithmetically identical
    to a deflated confidence above 0.5, so marking it affirmative would
    put `[ok]` on a coin flip. The significance block reserves its own
    `[ok]` for an interval entirely above breakeven, and this now
    matches that standard rather than merely claiming to.
    """
    lines = ["", _rule(_label("cli_search_cost"))]
    if report.verdict is SearchCostVerdict.UNMEASURABLE:
        lines.append("  [·] " + _label("sc_unmeasurable_headline"))
        lines.extend(_wrap(_label("sc_unmeasurable_body"), indent=6))
        return lines

    pairs = [
        (_label("sc_sharpe"), _number(report.sharpe_per_trade, 3)),
        (_label("sc_undeflated"), _percent(_as_percent(report.undeflated_confidence), 1)),
    ]
    if report.verdict is SearchCostVerdict.IMPOSSIBLE_COUNT:
        # THE OFFENDING VALUE IS SHOWN, not withheld. This state exists to
        # say the count cannot be true; withholding it would say half of
        # that and leave the reader unable to see what to correct. Under
        # its OWN label, never `sc_trials`: that one reads "diseños
        # registrados con la misma huella estructural", and applying it
        # here would assert as measured provenance the very number this
        # block exists to reject.
        pairs.append((_label("sc_trials_received"), _number(report.trial_count, 0)))
    if report.charged:
        pairs.extend(
            [
                (_label("sc_trials"), _number(report.trial_count, 0)),
                (_label("sc_bar"), _number(report.selection_bar, 3)),
                (
                    _label("sc_deflated"),
                    _percent(_as_percent(report.deflated_confidence), 1),
                ),
            ]
        )
    lines.extend(_rows(pairs))

    # `[ok]` REQUIRES THE CONVENTIONAL THRESHOLD, not merely clearing
    # the bar -- clearing it is exactly `deflated > 0.5`, a coin flip.
    # `CLEARS` below the threshold still gets its own headline; what it
    # does not get is an affirmative mark.
    # THREE markers, not two, so the terminal ranks these states the way
    # the page does. `[ok]` is the affirmative; `[!]` is a finding against
    # the strategy or against the evidence; `[.]` is the near miss -- a
    # run that DID clear the selection bar without reaching the
    # conventional confidence. Collapsing that into `[!]` made a measured
    # near-miss read exactly like a search nobody counted, while the page
    # was already separating them (neutral tier vs amber).
    if report.confident:
        marker = "[ok]"
    elif report.verdict is SearchCostVerdict.CLEARS:
        marker = "[.]"
    else:
        marker = "[!]"
    lines.append(f"  {marker} {_label(f'sc_{report.verdict.value}_headline')}")
    lines.extend(_wrap(_label(f"sc_{report.verdict.value}_body"), indent=6))
    if report.approximate:
        lines.extend(_wrap(_label("sc_caveat"), indent=6))
    return lines


def _as_percent(probability: float | None) -> float | None:
    """A `[0, 1]` probability as a percentage, or `None`.

    `rtb.analytics.sharpe` returns probabilities and every other
    confidence on this page is printed as a percentage; converting at
    the render boundary keeps the analytics module free of a
    presentation convention and stops two surfaces disagreeing about
    whether `0.75` means 75 % or 0.75 %."""
    return None if probability is None else probability * 100.0


def _cost_lines(analysis: BacktestAnalysis, model: CostModel) -> list[str]:
    """The cost-adjusted reading, ALWAYS beside the reported one.

    Every row prints both values. A terminal block that showed only the
    adjusted figure would be stating an assumption in the same typeface
    as a measurement, which is the one thing `rtb.reporting.costs` exists
    to prevent.
    """
    adjustment = adjust_for_costs(analysis.trades, model)
    lines = ["", _rule(_label("cli_costs"))]
    lines.extend(
        _wrap(
            _label("cost_assumption")
            .replace("{slippage}", _number(model.slippage_pips_per_side, 2))
            .replace("{pip}", _number(model.pip_value_per_lot, 2))
            .replace("{commission}", _number(model.commission_per_lot_per_order, 2))
            .replace("{spread}", _number(model.declared_spread_pips, 2)),
            indent=2,
        )
    )
    for label_key, reported, adjusted, digits in (
        ("cost_m_net", adjustment.reported_net_profit, adjustment.adjusted_net_profit, 2),
        (
            "cost_m_expectancy",
            adjustment.reported_expectancy,
            adjustment.adjusted_expectancy,
            3,
        ),
        (
            "cost_m_profit_factor",
            adjustment.reported_profit_factor,
            adjustment.adjusted_profit_factor,
            3,
        ),
    ):
        lines.append(
            f"  {_label(label_key).ljust(34)}"
            f"{_signed(reported, digits).rjust(14)}"
            f"{_signed(adjusted, digits).rjust(16)}"
        )
    lines.append(
        f"  {_label('cost_m_per_trade').ljust(34)}"
        f"{_DASH.rjust(14)}{_number(adjustment.mean_cost_per_trade, 4).rjust(16)}"
    )
    lines.append(
        f"  {_label('cost_m_flipped').ljust(34)}"
        f"{_DASH.rjust(14)}{str(adjustment.trades_flipped_to_loss).rjust(16)}"
    )
    if adjustment.expectancy_cost_share_percent is not None:
        lines.extend(
            _wrap(
                _label("cost_share_headline").replace(
                    "{share}", _percent(adjustment.expectancy_cost_share_percent, 1)
                ),
                indent=2,
            )
        )
    lines.extend(_unchargeable_lines(adjustment, indent=2))
    return lines


def _unchargeable_lines(
    adjustment, *, indent: int, label: str | None = None
) -> list[str]:
    """The uncharged-rows warning, or nothing at all.

    ONLY WHEN THERE IS SOMETHING TO SAY. The check always runs -- it is a
    count over the trades already in hand -- so an absent warning cannot
    be read as a check that did not happen, and printing a standing zero
    would be noise on a block that has to stay scannable.

    `label` NAMES THE SIDE, and is required wherever two runs share one
    block. Every other line in the comparison block prefixes the side it
    belongs to; this one did not, so a base-side shortfall printed
    unattributed directly above the variant's first row -- on the one
    surface whose whole job is telling two runs apart. The page had it
    right and the terminal did not.
    """
    if not adjustment.has_unchargeable_volume:
        return []
    lines = [
        " " * (indent - 2)
        + "  [!] "
        + (f"{label} · " if label else "")
        + _label("cost_unchargeable_headline").replace(
            "{count}", str(adjustment.trades_with_unchargeable_volume)
        )
    ]
    lines.extend(_wrap(_label("cost_unchargeable_body"), indent=indent + 4))
    return lines


def format_comparison_measurement(
    report: ComparisonReport,
    *,
    page_path: Path | str | None = None,
    web_url: str | None = None,
) -> str:
    """The operator's terminal block for two backtests read side by side.

    NO WINNER IS DECLARED HERE EITHER. The block prints both columns, the
    delta and each side's sampling error, and stops -- the page's rule
    would be worth nothing if the terminal the operator actually reads
    first announced a winner instead.
    """
    lines: list[str] = []
    header = " · ".join(
        part
        for part in (
            _label("cli_comparison"),
            report.identity.symbol,
            report.identity.candidate_id,
        )
        if part
    )
    lines.append(_rule(header))
    lines.append("")
    lines.append(
        "  "
        + _label("cmp_col_metric").ljust(30)
        + report.base_label[:14].rjust(14)
        + report.variant_label[:14].rjust(16)
        + _label("cli_cmp_delta").rjust(14)
    )
    for row in report.rows:
        if row.unit == "timestamp":
            continue
        # THE DIRECTION MARKER, not the sign. `+` on a drawdown that grew
        # is arithmetically right and reads as an improvement, which is
        # the exact confusion the page's colour rule exists to prevent --
        # a terminal has no colour, so it gets a marker instead.
        marker = ""
        if row.improved is True:
            marker = " +"
        elif row.improved is False:
            marker = " -"
        lines.append(
            f"  {_label(row.key).ljust(30)}"
            f"{_number(row.base, row.digits).rjust(14)}"
            f"{_number(row.variant, row.digits).rjust(16)}"
            f"{(_signed(row.delta, row.digits) + marker).rjust(14)}"
        )

    # THE TIMESTAMP ROWS GET THEIR OWN FULL-WIDTH LINES. A stamp is
    # sixteen characters and the value columns above are fourteen, so
    # putting them in the table truncated every one of them to
    # `2017-10-18 00:` -- which is not a shorter rendering of a date, it
    # is a date with the time cut off. This module's own rule (`_rows()`)
    # already settled that a value too long for a column gets its own
    # line and never an ellipsis.
    timestamps = [row for row in report.rows if row.unit == "timestamp"]
    if timestamps:
        lines.append("")
        for row in timestamps:
            lines.append(
                f"  {_label(row.key)}: {row.base_text or _DASH} "
                f"{_ARROW} {row.variant_text or _DASH}"
            )

    # THE `is_free` GUARD, matching `format_measurement()`'s own. A model
    # declaring zero slippage produces an adjusted column identical to
    # the reported one, and two identical columns read as "costs make no
    # difference" -- a claim nothing here measured. `CostModel.is_free`
    # exists to let a caller say "no cost was declared" instead, and the
    # comparison block was the one surface that had not asked.
    if report.cost_model is not None and report.cost_model.is_free:
        lines.append("")
        lines.append(_rule(_label("cli_costs")))
        lines.append(f"  [·] {_label('cli_cost_none')}")
    elif report.cost_model is not None and report.base_costs and report.variant_costs:
        lines.append("")
        lines.append(_rule(_label("cli_costs")))
        lines.extend(
            _wrap(
                _label("cost_assumption")
                .replace("{slippage}", _number(report.cost_model.slippage_pips_per_side, 2))
                .replace("{pip}", _number(report.cost_model.pip_value_per_lot, 2))
                .replace(
                    "{commission}",
                    _number(report.cost_model.commission_per_lot_per_order, 2),
                )
                .replace("{spread}", _number(report.cost_model.declared_spread_pips, 2)),
                indent=2,
            )
        )
        # A WIDER LABEL COLUMN THAN THE TABLE ABOVE, because these labels
        # carry the side's name as well as the metric's -- and a column
        # too narrow for its content does not shorten it, it pushes every
        # value on that row out of alignment.
        lines.append(
            "  "
            + _label("cost_col_metric").ljust(_COST_LABEL_WIDTH)
            + _label("cli_cost_reported").rjust(16)
            + _label("cli_cost_adjusted").rjust(20)
        )
        for label, adjustment in (
            (report.base_label, report.base_costs),
            (report.variant_label, report.variant_costs),
        ):
            for key, reported, adjusted, digits in (
                (
                    "cost_m_net",
                    adjustment.reported_net_profit,
                    adjustment.adjusted_net_profit,
                    2,
                ),
                (
                    "cost_m_expectancy",
                    adjustment.reported_expectancy,
                    adjustment.adjusted_expectancy,
                    3,
                ),
            ):
                lines.append(
                    f"  {(label + ' · ' + _label(key)).ljust(_COST_LABEL_WIDTH)}"
                    f"{_signed(reported, digits).rjust(16)}"
                    f"{_signed(adjusted, digits).rjust(20)}"
                )
            if adjustment.expectancy_cost_share_percent is not None:
                lines.extend(
                    _wrap(
                        label
                        + ": "
                        + _label("cost_share_headline").replace(
                            "{share}",
                            _percent(adjustment.expectancy_cost_share_percent, 1),
                        ),
                        indent=4,
                    )
                )
            lines.extend(_unchargeable_lines(adjustment, indent=4, label=label))

    for label, significance in (
        (report.base_label, report.base_significance),
        (report.variant_label, report.variant_significance),
    ):
        lines.append("")
        lines.append(_rule(f"{_label('cli_significance')} · {label}"))
        lines.extend(_significance_lines(significance)[2:])

    if page_path is not None or web_url is not None:
        lines.append("")
        lines.append(_rule(_label("cli_web_report")))
        if web_url is not None:
            lines.append(f"  {_label('cli_web_link')}")
            lines.append(f"    {web_url}")
        if page_path is not None:
            lines.append(f"  {format_report_link(page_path)}")

    lines.append("")
    return "\n".join(lines)


def format_grid_measurement(
    summary: GridSummary,
    *,
    page_path: Path | str | None = None,
    web_url: str | None = None,
) -> str:
    """The operator's terminal block for a whole structure of backtests."""
    lines: list[str] = []
    header = " · ".join(
        part
        for part in (
            _label("grid_title_" + summary.kind)
            if ("grid_title_" + summary.kind) in COPY
            else _label("grid_title_generic"),
            summary.identity.symbol,
            summary.identity.candidate_id,
        )
        if part
    )
    lines.append(_rule(header))
    lines.append("")

    nets = [point.net_profit for point in summary.points]
    best = max(nets) if nets else None
    worst = min(nets) if nets else None
    # THE MEDIAN AND THE SEARCH COUNT SIT WITH THE MAXIMUM. A best point
    # is a maximum over a sample and rises with the number of draws, so a
    # block reporting only the best states the flattering half of the
    # measurement. `build_surface()` owns both, so the terminal and the
    # page cannot report different medians for one grid.
    surface = build_surface(summary)
    lines.extend(
        _rows(
            [
                (_label("cli_grid_search"), str(surface.search_cost)),
                (_label("grid_m_profitable"), str(summary.profitable_count)),
                (_label("cli_grid_median"), _number(surface.median_score, 4)),
                (_label("grid_m_median_net"), _signed(surface.median_net_profit)),
                (_label("grid_m_best"), _signed(best)),
                (_label("grid_m_worst"), _signed(worst)),
                (
                    _label("grid_m_spread"),
                    _number(None if best is None else best - worst),
                ),
                # `excluded_count`, NOT the raw `discarded_count`. The raw
                # field counts points with no score, which for a
                # NON-SCORING structure is every point -- so the terminal
                # printed "descartados: 5" for a healthy five-fold run
                # while the page, which already used the property,
                # correctly rendered an absence. `None` prints as a dash.
                (
                    _label("cli_grid_discarded"),
                    _DASH if surface.excluded_count is None else str(surface.excluded_count),
                ),
                (_label("grid_m_selected"), summary.selected_label or _DASH),
            ]
        )
    )

    if summary.unselectable_reason:
        lines.append("")
        lines.append(f"  [!] {_label('grid_unselectable_headline')}")
        lines.extend(_wrap(_label("grid_unselectable_" + summary.unselectable_reason), indent=6))

    lines.append("")
    lines.append(_rule(_label("sec_grid_table")))
    lines.append(
        "  "
        + _label("cli_grid_point").ljust(28)
        + _label("cli_grid_net").rjust(14)
        + _label("cli_grid_pf").rjust(9)
        + _label("cli_grid_ops").rjust(7)
        + "  "
        + _label("cli_grid_score")
    )
    for point in summary.points:
        marker = "*" if point.selected else " "
        lines.append(
            f"  {marker}{point.label[:27].ljust(27)}"
            f"{_signed(point.net_profit).rjust(14)}"
            f"{_number(point.profit_factor).rjust(9)}"
            f"{str(point.trade_count).rjust(7)}"
            f"  {_number(point.score, 4)}"
        )

    if page_path is not None or web_url is not None:
        lines.append("")
        lines.append(_rule(_label("cli_web_report")))
        if web_url is not None:
            lines.append(f"  {_label('cli_web_link')}")
            lines.append(f"    {web_url}")
        if page_path is not None:
            lines.append(f"  {format_report_link(page_path)}")

    lines.append("")
    return "\n".join(lines)

def format_robustness_measurement(
    view: object,
    stage: str,
    *,
    page_path: Path | str | None = None,
    web_url: str | None = None,
) -> str:
    """The operator's terminal block for one robustness stage.

    ONE BLOCK FOR THE THREE, because what they share is the part a
    terminal can carry: the criteria, each with its measurement, the
    threshold the campaign declared, and the margin. The charts are what
    differ between them, and a chart is exactly what a terminal cannot
    show -- so the block reports the comparison and points at the page
    for the shape.

    NO VERDICT IS PRINTED. Each row says whether it cleared its own
    threshold, and nothing aggregates that into PASS/FAIL: the gate owns
    the verdict and prints it itself, next to this block. `CLAUDE.md`'s
    "a gate verdict and a measurement are separate facts" applies here
    exactly as it does to `format_measurement()`.
    """
    identity = getattr(view, "identity", None)
    lines: list[str] = []
    header = " · ".join(
        part
        for part in (
            _label(_STAGE_TITLES.get(stage, "sec_criteria")),
            getattr(identity, "symbol", None),
            getattr(identity, "candidate_id", None),
        )
        if part
    )
    lines.append(_rule(header))
    lines.append("")
    lines.append(
        "  "
        + _label("crit_col_name").ljust(38)
        + _label("crit_col_measured").rjust(14)
        + _label("crit_col_threshold").rjust(12)
        + _label("crit_col_margin").rjust(14)
    )
    for item in getattr(view, "criteria", ()):
        # THE MARKER, NOT THE SIGN. A terminal has no colour, and the
        # margin is already normalised so that positive means cleared --
        # so the marker restates the verdict rather than re-deriving it.
        marker = " " if item.passed is None else ("*" if item.passed else "!")
        label = _label(item.key)
        values = (
            f"{_criterion_value(item.measured, item).rjust(14)}"
            f"{_criterion_value(item.threshold, item).rjust(12)}"
            f"{_criterion_margin(item.margin, item).rjust(14)}"
        )
        # A LABEL TOO LONG FOR ITS COLUMN GETS ITS OWN LINE, NEVER AN
        # ELLIPSIS -- `_rows()` states that rule for this module and this
        # block broke it, slicing at [:36]. That ate four labels mid-word
        # and left an unbalanced open parenthesis, and since a context
        # row's threshold column is only an em dash, the terminal lost
        # every in-band explanation of why the row was unscored.
        if len(label) > _CRITERION_LABEL_WIDTH:
            lines.append(f"  {marker}{label}")
            lines.append(" " * (3 + _CRITERION_LABEL_WIDTH) + values)
        else:
            lines.append(f"  {marker}{label.ljust(_CRITERION_LABEL_WIDTH + 1)}{values}")
    lines.extend(_wrap(_label("crit_note"), indent=2))
    lines.extend(_wrap(_label("crit_context_note"), indent=2))

    if page_path is not None or web_url is not None:
        lines.append("")
        lines.append(_rule(_label("cli_web_report")))
        if web_url is not None:
            lines.append(f"  {_label('cli_web_link')}")
            lines.append(f"    {web_url}")
        if page_path is not None:
            lines.append(f"  {format_report_link(page_path)}")

    lines.append("")
    return "\n".join(lines)


def format_approval_measurement(
    view: object,
    *,
    page_path: Path | str | None = None,
    web_url: str | None = None,
) -> str:
    """The terminal block for an approved-for-demo summary.

    The operator sees this at the moment the pipeline says APPROVED, so
    it leads with the OUT-OF-SAMPLE numbers -- the ones the decision
    actually turns on -- and states the gate tally beside them. It prints
    no verdict of its own: the approval is the gates', and this reports
    what they measured.
    """
    identity = getattr(view, "identity", None)
    lines: list[str] = ["", _rule(_label("ap_flag"))]
    lines.append("")
    lines.extend(
        _rows(
            [
                (_label("id_symbol"), getattr(identity, "symbol", None) or _DASH),
                (_label("id_period"), getattr(identity, "period", None) or _DASH),
                (
                    _label("id_candidate"),
                    getattr(identity, "candidate_id", None) or _DASH,
                ),
                (_label("ap_id_approved"), getattr(view, "approved_at", None) or _DASH),
            ]
        )
    )

    oos = getattr(view, "out_of_sample", None)
    summary = getattr(oos, "summary", None) if oos is not None else None
    lines.append("")
    lines.append(_rule(_label("ap_series_oos")))
    lines.append("")
    if summary is None:
        # THE WINDOW, NOT THE SUMMARY. Branching on the summary printed
        # "no persisted deals" for a run whose deals exist and whose page
        # draws their curve -- the terminal and the page contradicting
        # each other about one run.
        #
        # THREE STATES, the same three the page names, because narrowing
        # the contradiction is not closing it: an earlier version of this
        # branch still printed "ninguna de las dos ventanas" whenever the
        # out-of-sample half was gone, which is false for every candidate
        # whose in-sample half IS drawn beside it.
        points = getattr(oos, "points", ()) if oos is not None else ()
        if points:
            key = "ap_oos_unmeasured"
        elif getattr(view, "in_sample", None) is not None:
            key = "ap_oos_absent"
        else:
            key = "ap_curve_absent"
        lines.extend(_wrap(_label(key), indent=2))
    else:
        lines.extend(
            _rows(
                [
                    (_label("ap_f_net_profit"), _signed(summary.net_profit)),
                    (_label("ap_f_profit_factor"), _number(summary.profit_factor)),
                    (
                        _label("ap_f_return_to_max_drawdown"),
                        _number(summary.return_to_max_drawdown),
                    ),
                    (_label("ap_f_trade_count"), str(summary.trade_count)),
                    (
                        _label("ap_f_max_drawdown_percent"),
                        _percent(summary.max_drawdown_percent),
                    ),
                    (
                        _label("ap_f_max_stagnation_days"),
                        _number(summary.max_stagnation_days, 1),
                    ),
                ]
            )
        )

    lines.append("")
    for gate in getattr(view, "gates", ()):
        marker = "*" if getattr(gate, "passed", None) else ("!" if gate.available else " ")
        label = _label(f"ap_gate_{gate.key}")
        lines.append(f"  {marker}{label}")
    lines.extend(_wrap(_label("ap_body")
                       .replace("{passed}", str(getattr(view, "gates_passed", 0)))
                       .replace("{available}", str(getattr(view, "gates_available", 0))),
                       indent=2))

    if page_path is not None or web_url is not None:
        lines.append("")
        lines.append(_rule(_label("cli_web_report")))
        if web_url is not None:
            lines.append(f"  {_label('cli_web_link')}")
            lines.append(f"    {web_url}")
        if page_path is not None:
            lines.append(f"  {format_report_link(page_path)}")
    lines.append("")
    return "\n".join(lines)


_CRITERION_LABEL_WIDTH = 36
"""Width of the criterion-name column in the terminal block.

A label longer than this takes its own line rather than being cut; see
`format_robustness_measurement`. Named rather than inlined because the
value appears in three places in that function and they must agree, which
they did not when it was a bare `[:36]` beside a `.ljust(37)`.
"""


_STAGE_TITLES = {
    "walk-forward": "wf_title",
    "true-walk-forward": "twf_title",
    "sensitivity": "sn_title",
    "monte-carlo": "mc_title",
}
"""Stage key to its page title's copy key.

An unknown stage falls back to the criteria heading rather than
rendering `?wf_title_whatever` into the terminal -- the same deliberate
fallback `html_grid.KNOWN_KINDS` makes, and for the same reason: a
missing structure title costs specificity, while a missing metric label
would mean a number is mislabelled.
"""


def _criterion_value(value: float | None, item: object) -> str:
    """A criterion's value in its declared unit.

    A `fraction` arrives as 0..1 and prints as a percentage: the campaign
    declares "60% of folds", and reading `0,60` against that costs the
    operator a conversion on every row. Mirrors `RTBCriteria.value()` on
    the page side, which is the same decision for the same reason.
    """
    if value is None:
        return _DASH
    unit = getattr(item, "unit", "")
    if unit == "fraction":
        return _percent(value * 100.0, 1)
    if unit == "percent":
        return _percent(value, getattr(item, "digits", 2))
    if unit == "count":
        return _number(value, 0)
    return _number(value, getattr(item, "digits", 2))


def _criterion_margin(value: float | None, item: object) -> str:
    """A criterion's MARGIN, in the same unit, with an explicit sign.

    Same reason as `_criterion_value` and the same reason its page-side
    twin `RTBCriteria.signedValue()` exists: a margin is a difference in
    the criterion's own unit, so printing it raw beside two scaled values
    puts three numbers on two scales in one row. A `fraction` row read
    "Medido 72,7 % / Umbral 65,0 % / Margen -0,08" for a visible gap of
    7,7 points.
    """
    if value is None:
        return _DASH
    unit = getattr(item, "unit", "")
    sign = "+" if value > 0 else ""
    if unit == "fraction":
        return sign + _percent(value * 100.0, 1)
    if unit == "percent":
        return sign + _percent(value, getattr(item, "digits", 2))
    if unit == "count":
        return _signed(value, 0)
    return _signed(value, getattr(item, "digits", 2))
