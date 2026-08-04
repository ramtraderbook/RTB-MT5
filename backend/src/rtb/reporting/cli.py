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

from rtb.reporting.copy_es import COPY
from rtb.reporting.integrity import THRESHOLD_DECLARED
from rtb.reporting.models import AnalysisBucket, BacktestAnalysis, GridSummary

__all__ = ["format_grid_measurement", "format_measurement", "format_report_link"]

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
        lines.append(
            f"  [·] {_label('integrity_no_diagnostic_log')}: "
            f"{_label('cli_reconciliation_unavailable')}"
        )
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
    lines.extend(
        _rows(
            [
                (_label("grid_m_points"), str(summary.measured_count)),
                (_label("grid_m_profitable"), str(summary.profitable_count)),
                (_label("grid_m_best"), _signed(best)),
                (_label("grid_m_worst"), _signed(worst)),
                (
                    _label("grid_m_spread"),
                    _number(None if best is None else best - worst),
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
