"""The self-contained HTML page comparing two complete backtests.

One page, two columns, no verdict. See `rtb.reporting.comparison` for the
three rules the layout enforces -- direction-aware deltas, deltas sized
against the account, and no declaration of a winner.

## Why this is its own page rather than a mode of the backtest page

A backtest page answers "what did this run do". This one answers "what
changed", and the two want opposite layouts: the first leads with a
curve and ends in a trade list, while this one leads with the paired
metric table because the delta column IS the content. Folding both into
one renderer behind a flag would give every section of the existing page
a second shape to maintain for no reader's benefit.

Shares `rtb.reporting.html`'s skeleton machinery -- same two-phase
substitution (copy placeholders first, brace-heavy CSS/JS/payload
after), same JSON embedding that cannot terminate its own `<script>`,
same injected-clock purity.
"""

from __future__ import annotations

from datetime import datetime

from rtb.reporting.assets import load_page_assets
from rtb.reporting.comparison import ComparisonReport
from rtb.reporting.copy_es import COPY
from rtb.reporting.costs import CostAdjustment, CostModel
from rtb.reporting.document import embed_json, escape_html, inject_assets
from rtb.reporting.models import BacktestAnalysis, HistogramBin
from rtb.reporting.payloads import (
    adjustment_payload,
    cost_model_payload,
    significance_payload,
)

__all__ = ["build_comparison_payload", "render_comparison_page"]

_PAGE = "comparison"


def _label(key: str) -> str:
    value = COPY.get(key)
    return value if isinstance(value, str) else f"?{key}"


def build_comparison_payload(
    report: ComparisonReport,
    generated_at: datetime,
    *,
    base_page_url: str | None = None,
    variant_page_url: str | None = None,
) -> dict[str, object]:
    """The data block the comparison page script reads.

    Every derived quantity is computed on the PYTHON side and handed over
    as data -- `improved`, the shared histogram bins, the balance series.
    The script positions and colours; it derives nothing. That is what
    makes a golden file on this payload a pin on what the page actually
    shows rather than on an input the page then reinterprets.

    `base_page_url`/`variant_page_url` are RELATIVE links to each side's
    own full backtest report, and they are the reason this page is not a
    dead end. A reader who sees a drawdown move from 280 to 215 will want
    the trade list behind it, and without these the only route there is
    the index and a guess at which filename is which. They are computed
    by `ReportWriter.emit_comparison()` -- the only layer that knows
    where all three files landed -- and passed in as data, so this
    renderer stays a pure function of its arguments.
    """
    identity = report.identity
    return {
        "base_page_url": base_page_url,
        "variant_page_url": variant_page_url,
        "copy": COPY,
        "generated_at": generated_at.isoformat(sep=" ", timespec="seconds"),
        "identity": {
            "symbol": identity.symbol,
            "period": identity.period,
            "campaign_id": identity.campaign_id,
            "candidate_id": identity.candidate_id,
            "design_id": identity.design_id,
            "stage": identity.stage,
            "window_from": identity.window_from,
            "window_to": identity.window_to,
            "currency": identity.currency,
        },
        "base_label": report.base_label,
        "variant_label": report.variant_label,
        "account_reference": report.account_reference,
        "rows": [
            {
                "key": row.key,
                "field": row.field,
                "direction": row.direction,
                "unit": row.unit,
                "digits": row.digits,
                "base": row.base,
                "variant": row.variant,
                "base_text": row.base_text,
                "variant_text": row.variant_text,
                "delta": row.delta,
                "relative_to_base_percent": row.relative_to_base_percent,
                "relative_to_account_percent": row.relative_to_account_percent,
                "improved": row.improved,
            }
            for row in report.rows
        ],
        "significance": {
            "base": significance_payload(report.base_significance),
            "variant": significance_payload(report.variant_significance),
        },
        "histograms": {
            "base": _bins(report.base_histogram),
            "variant": _bins(report.variant_histogram),
        },
        "curves": {
            "base": _curve(report.base),
            "variant": _curve(report.variant),
        },
        "costs": _costs(report.cost_model, report.base_costs, report.variant_costs),
    }


def _bins(bins: tuple[HistogramBin, ...]) -> list[dict[str, float | int]]:
    return [{"lo": item.low, "hi": item.high, "n": item.count} for item in bins]


def _curve(analysis: BacktestAnalysis) -> list[dict[str, object]]:
    """The balance series as `{t, v}`, ISO stamps and account units.

    The DRAWDOWN third of each tuple is dropped: this page overlays the
    two balance curves on one scale, and an under-water series belongs to
    each run's own page where it has an axis pinned at zero. Carrying it
    here would double the payload for a chart this page does not draw.
    """
    return [
        {"t": stamp.isoformat(), "v": balance}
        for stamp, balance, _drawdown in analysis.balance_curve
    ]


def _costs(
    model: CostModel | None,
    base: CostAdjustment | None,
    variant: CostAdjustment | None,
) -> dict[str, object] | None:
    if model is None or base is None or variant is None:
        return None
    return {
        "model": cost_model_payload(model),
        "base": adjustment_payload(base),
        "variant": adjustment_payload(variant),
    }


def _document_title(report: ComparisonReport) -> str:
    identity = report.identity
    parts = [
        part
        for part in (
            _label("cmp_title"),
            identity.symbol,
            identity.candidate_id,
        )
        if part
    ]
    return " · ".join(parts)


def render_comparison_page(
    report: ComparisonReport,
    *,
    generated_at: datetime,
    base_page_url: str | None = None,
    variant_page_url: str | None = None,
) -> str:
    """The whole self-contained comparison page, as a string.

    `generated_at` is REQUIRED and injected, for the same reason every
    other renderer in this package states: a clock read inside the
    renderer makes the output non-reproducible and defeats golden-file
    testing.
    """
    assets = load_page_assets(_PAGE)
    payload = embed_json(
        build_comparison_payload(
            report,
            generated_at,
            base_page_url=base_page_url,
            variant_page_url=variant_page_url,
        )
    )
    document = _SKELETON.format(
        title=escape_html(_document_title(report)),
        sec_table=escape_html(_label("sec_cmp_table")),
        sec_table_note=escape_html(_label("sec_cmp_table_note")),
        sec_curves=escape_html(_label("sec_cmp_curves")),
        sec_curves_note=escape_html(_label("sec_cmp_curves_note")),
        sec_dist=escape_html(_label("sec_cmp_dist")),
        sec_dist_note=escape_html(_label("sec_cmp_dist_note")),
        sec_edge=escape_html(_label("sec_cmp_edge")),
        sec_edge_note=escape_html(_label("sec_cmp_edge_note")),
        sec_costs=escape_html(_label("sec_cmp_costs")),
        sec_costs_note=escape_html(_label("sec_cmp_costs_note")),
        crumb_aria=escape_html(_label("crumb_all_reports")),
        crumb_all=escape_html(_label("crumb_all_reports")),
        crumb_here=escape_html(_label("crumb_comparison")),
        foot_candidate=escape_html(_label("foot_candidate")),
        foot_generated=escape_html(_label("foot_generated")),
        foot_note=escape_html(_label("foot_note")),
    )
    return inject_assets(document, css=assets.css, js=assets.js, payload=payload)


_SKELETON = """<!doctype html>
<html lang="es">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title}</title>
<style>
@@RTB_CSS@@
</style>
</head>
<body>
<div class="wrap">

  <nav class="crumbs" aria-label="{crumb_aria}">
    <a href="../index.html">&#8592; {crumb_all}</a>
    <span class="sep">/</span>
    <span>{crumb_here}</span>
  </nav>

  <header class="masthead">
    <div class="eyebrow" id="page-eyebrow"></div>
    <h1 id="page-title"></h1>
    <p class="deck" id="page-deck"></p>
    <div class="idstrip" id="idstrip"></div>
  </header>

  <section class="panel verdict" id="outcome" aria-labelledby="outcome-headline">
    <header>
      <span class="flag"><span class="dot" id="outcome-dot" aria-hidden="true"></span
      ><span id="outcome-flag"></span></span>
      <h2 id="outcome-headline"></h2>
    </header>
    <p class="note" id="outcome-body"></p>
    <div class="kpis" id="kpis"></div>
  </section>

  <section class="panel" id="panel-table" aria-labelledby="table-h">
    <header>
      <h2 id="table-h">{sec_table}</h2>
      <p class="note">{sec_table_note}</p>
    </header>
    <div class="scroll nocap"><table id="tbl-metrics"></table></div>
    <p class="note tight" id="table-legend"></p>
  </section>

  <section class="panel" id="panel-curves" aria-labelledby="curves-h">
    <header>
      <h2 id="curves-h">{sec_curves}</h2>
      <p class="note">{sec_curves_note}</p>
    </header>
    <figure><div class="chart" id="c-curves"></div></figure>
    <div class="legend" id="curves-legend"></div>
  </section>

  <section class="panel" id="panel-edge" aria-labelledby="edge-h">
    <header>
      <h2 id="edge-h">{sec_edge}</h2>
      <p class="note">{sec_edge_note}</p>
    </header>
    <div class="grid2" id="edge"></div>
    <p class="note tight" id="edge-note"></p>
  </section>

  <section class="panel" id="panel-dist" aria-labelledby="dist-h">
    <header>
      <h2 id="dist-h">{sec_dist}</h2>
      <p class="note">{sec_dist_note}</p>
    </header>
    <div class="grid2" id="dist"></div>
  </section>

  <section class="panel" id="panel-costs" aria-labelledby="costs-h">
    <header>
      <h2 id="costs-h">{sec_costs}</h2>
      <p class="note">{sec_costs_note}</p>
    </header>
    <p class="note tight" id="costs-assumption"></p>
    <div class="scroll nocap"><table id="tbl-costs"></table></div>
  </section>

  <p class="foot">
    {foot_candidate} <code id="f-candidate"></code> ·
    {foot_generated} <code id="f-generated"></code>. {foot_note}
  </p>

</div>

<script id="report-data" type="application/json">@@RTB_PAYLOAD@@</script>
<script>
@@RTB_JS@@
</script>
</body>
</html>
"""
