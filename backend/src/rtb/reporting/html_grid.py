"""The self-contained HTML report for a STRUCTURE of backtests.

One page for a whole optimization grid, a whole set of walk-forward
folds, or a whole sensitivity sweep. NEVER one page per point: a grid
runs a backtest per point, so a page per point would multiply run time
and produce hundreds of files, and the question the structure exists to
answer is not answerable from any single one of them anyway.

That question is whether the selected point is a peak its neighbours
support or a spike surrounded by losses -- which is why the page leads
with the scatter over every measured point and puts the ranked table
last. A table sorted by result puts the spike on top and makes it look
like the obvious winner.

Shares `rtb.reporting.html`'s skeleton machinery: same two-phase
substitution (copy placeholders first, brace-heavy CSS/JS/payload after),
same JSON embedding that cannot terminate its own `<script>`, same
injected-clock purity. See that module's docstring for why each of those
is the way it is.
"""

from __future__ import annotations

from datetime import datetime

from rtb.reporting.assets import load_page_assets
from rtb.reporting.copy_es import COPY
from rtb.reporting.document import embed_json, escape_html, inject_assets
from rtb.reporting.models import GridSummary
from rtb.reporting.surface import MAXIMUM_PANELS, GridSurface, build_surface

__all__ = ["build_grid_payload", "render_grid_page"]

_PAGE = "grid"

KNOWN_KINDS: tuple[str, ...] = ("optimization", "walk_forward", "sensitivity", "generic")
"""The structure kinds the copy dictionary has a title and deck for.

An unknown kind falls back to `generic` rather than rendering `?grid_
title_whatever` into the masthead. The fallback is deliberate here and
NOT elsewhere: a missing metric label should be loud, because it means a
number is mislabelled; a missing structure title only means the deck is
less specific, and refusing to render a whole report over it would be
the worse trade.
"""


def _label(key: str) -> str:
    value = COPY.get(key)
    return value if isinstance(value, str) else f"?{key}"


def _resolved_kind(kind: str) -> str:
    return kind if kind in KNOWN_KINDS else "generic"


def build_grid_payload(summary: GridSummary, generated_at: datetime) -> dict[str, object]:
    """The data block the grid page script reads.

    `has_windows` is precomputed rather than derived in JavaScript so the
    table's column count is decided in one place. A fold carries a window
    and no parameters; an optimization point carries parameters and no
    window; a sensitivity step can carry both.
    """
    from rtb.reporting.models import profile_evidence_payload

    identity = summary.identity
    return {
        **({"profile_evidence": profile_evidence_payload(summary.profile_evidence_json)}
           if summary.profile_evidence_json is not None else {}),
        "copy": COPY,
        # THE SURFACE IS DERIVED IN PYTHON, not in the page script. It is
        # the one section of this report that answers the question the
        # grid exists for -- ridge or spike -- and a layout the script
        # computed for itself would be a layout no golden file pins.
        "surface": _surface(build_surface(summary)),
        "generated_at": generated_at.isoformat(sep=" ", timespec="seconds"),
        "kind": _resolved_kind(summary.kind),
        "identity": {
            "symbol": identity.symbol,
            "period": identity.period,
            "campaign_id": identity.campaign_id,
            "candidate_id": identity.candidate_id,
            "design_id": identity.design_id,
            "stage": identity.stage,
        },
        "axis_names": list(summary.axis_names),
        "selected_label": summary.selected_label,
        "unselectable_reason": summary.unselectable_reason,
        "has_windows": any(point.window_from or point.window_to for point in summary.points),
        # Whether ANY point kept detail. The columns are dropped entirely
        # rather than drawn full of dashes when a structure does not
        # supply them, because five empty columns would read as five
        # measurements that came back blank.
        #
        # ALL-OR-NOTHING ACROSS THE FIVE, and that is why it cannot just
        # be widened to cover walk-forward and sensitivity: their
        # per-fold/per-point results do carry `expected_payoff`, but not
        # the other four, so mapping what they have would light four
        # columns of dashes -- the exact failure this flag prevents.
        # Closing that needs a per-column gate; see `docs/DEFERRED_WORK.md`, U7.
        "has_detail": any(
            point.expected_payoff is not None or point.win_rate_percent is not None
            for point in summary.points
        ),
        "points": [
            {
                "label": point.label,
                "parameters": [list(pair) for pair in point.parameters],
                "net_profit": point.net_profit,
                "profit_factor": point.profit_factor,
                "trade_count": point.trade_count,
                "max_drawdown": point.max_drawdown,
                "return_to_max_drawdown": point.return_to_max_drawdown,
                "score": point.score,
                "expected_payoff": point.expected_payoff,
                "win_rate_percent": point.win_rate_percent,
                "max_stagnation_days": point.max_stagnation_days,
                "gross_profit": point.gross_profit,
                "gross_loss": point.gross_loss,
                "selected": point.selected,
                "window_from": point.window_from,
                "window_to": point.window_to,
            }
            for point in summary.points
        ],
    }


def _surface(surface: GridSurface) -> dict[str, object]:
    """The laid-out grid, flattened for the page script.

    Cells carry their ROW AND COLUMN INDICES rather than their values, so
    the script positions by arithmetic instead of by looking a label up
    in an array -- a lookup that silently mis-places every cell the
    moment two axis values render to the same string.
    """
    row_index = {value: index for index, value in enumerate(surface.row_values)}
    column_index = {value: index for index, value in enumerate(surface.column_values)}
    return {
        "layout": surface.layout,
        "row_axis": surface.row_axis,
        "column_axis": surface.column_axis,
        "panel_axes": list(surface.panel_axes),
        "row_values": list(surface.row_values),
        "column_values": list(surface.column_values),
        "maximum_panels": MAXIMUM_PANELS,
        "required_panel_count": surface.required_panel_count,
        # `scoring` decides whether the SELECTION reading applies at all.
        # `selectable_count` and `excluded_count` are null for a
        # structure with no objective, and the page renders an absence
        # rather than a zero -- "not applicable" is not "none survived".
        "scoring": surface.scoring,
        "selectable_count": surface.selectable_count,
        "excluded_count": surface.excluded_count,
        "unavailable_reason": surface.unavailable_reason,
        "unplaced_count": surface.unplaced_count,
        "measured_count": surface.measured_count,
        "profitable_count": surface.profitable_count,
        "discarded_count": surface.discarded_count,
        "profitable_share_percent": surface.profitable_share_percent,
        "median_score": surface.median_score,
        "median_net_profit": surface.median_net_profit,
        "search_cost": surface.search_cost,
        "panels": [
            {
                "coordinates": [list(pair) for pair in panel.coordinates],
                "cells": [
                    {
                        "row": row_index.get(cell.row_value or "", 0),
                        "col": column_index.get(cell.column_value or "", 0),
                        "row_value": cell.row_value,
                        "column_value": cell.column_value,
                        "label": cell.point_label,
                        "score": cell.score,
                        "net_profit": cell.net_profit,
                        "trade_count": cell.trade_count,
                        "selected": cell.selected,
                        "measured": cell.measured,
                        "discarded": cell.discarded,
                    }
                    for cell in panel.cells
                ],
            }
            for panel in surface.panels
        ],
        "axis_aggregates": [
            {
                "axis": aggregate.axis,
                "value": aggregate.value,
                "point_count": aggregate.point_count,
                "positive_count": aggregate.positive_count,
                "mean_net_profit": aggregate.mean_net_profit,
                "median_net_profit": aggregate.median_net_profit,
                "mean_score": aggregate.mean_score,
            }
            for aggregate in surface.axis_aggregates
        ],
    }


def _document_title(summary: GridSummary) -> str:
    identity = summary.identity
    parts = [
        part
        for part in (
            _label("grid_title_" + _resolved_kind(summary.kind)),
            identity.symbol,
            identity.candidate_id,
        )
        if part
    ]
    return " · ".join(parts)


def render_grid_page(summary: GridSummary, *, generated_at: datetime) -> str:
    """The whole self-contained aggregate page, as a string.

    `generated_at` is REQUIRED and injected, for the same reason
    `render_backtest_page()` states: a clock read inside the renderer
    makes the output non-reproducible and defeats golden-file testing.
    """
    assets = load_page_assets(_PAGE)
    payload = embed_json(build_grid_payload(summary, generated_at))
    document = _SKELETON.format(
        title=escape_html(_document_title(summary)),
        sec_points=escape_html(_label("sec_grid_points")),
        sec_points_note=escape_html(_label("sec_grid_points_note")),
        sec_axes=escape_html(_label("sec_grid_axes")),
        sec_axes_note=escape_html(_label("sec_grid_axes_note")),
        sec_table=escape_html(_label("sec_grid_table")),
        sec_table_note=escape_html(_label("sec_grid_table_note")),
        grid_detail_note=escape_html(_label("grid_detail_note")),
        crumb_aria=escape_html(_label("crumb_all_reports")),
        crumb_all=escape_html(_label("crumb_all_reports")),
        grid_search_note=escape_html(_label("grid_search_note")),
        sec_surface=escape_html(_label("sec_grid_surface")),
        sec_surface_note=escape_html(_label("sec_grid_surface_note")),
        crumb_here=escape_html(_label("crumb_grid")),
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
    <p class="note tight">{grid_search_note}</p>
  </section>

  <section class="panel" id="panel-profile" aria-labelledby="profile-h"></section>
  <section class="panel" id="panel-surface" aria-labelledby="surface-h">
    <header>
      <h2 id="surface-h">{sec_surface}</h2>
      <p class="note">{sec_surface_note}</p>
    </header>
    <div id="surface"></div>
    <div class="legend" id="surface-legend"></div>
    <p class="note tight" id="surface-note"></p>
  </section>

  <section class="panel" id="panel-points" aria-labelledby="points-h">
    <header>
      <h2 id="points-h">{sec_points}</h2>
      <p class="note">{sec_points_note}</p>
    </header>
    <figure><div class="chart" id="c-points"></div></figure>
  </section>

  <section class="panel" id="panel-axes" aria-labelledby="axes-h">
    <header>
      <h2 id="axes-h">{sec_axes}</h2>
      <p class="note" id="axes-note">{sec_axes_note}</p>
    </header>
    <div class="grid2" id="axes"></div>
  </section>

  <section class="panel" id="panel-table" aria-labelledby="table-h">
    <header>
      <h2 id="table-h">{sec_table}</h2>
      <p class="note">{sec_table_note}</p>
    </header>
    <div class="scroll"><table id="tbl-points"></table></div>
    <p class="note tight">{grid_detail_note}</p>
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
