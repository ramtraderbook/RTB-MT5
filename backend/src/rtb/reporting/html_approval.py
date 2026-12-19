"""The approved-for-demo summary, as a self-contained page.

Same skeleton machinery as `rtb.reporting.html_robustness` -- two-phase
substitution, JSON embedding that cannot terminate its own `<script>`,
injected clock -- because this page is the same kind of artefact and a
second set of those rules would be a second thing to keep right.

What it does NOT share is the shape. The robustness pages each answer one
question; this one answers "should this go on demo", which is a reading
across seven runs. So it leads with the two measurements side by side and
the curve that spans them, and puts each gate's criteria below as the
supporting evidence they are.
"""

from __future__ import annotations

from datetime import datetime

from rtb.reporting.approval import ApprovalView
from rtb.reporting.assets import load_page_assets
from rtb.reporting.copy_es import COPY
from rtb.reporting.criteria import Criterion
from rtb.reporting.document import embed_json, escape_html, inject_assets
from rtb.reporting.payloads import search_cost_payload
from rtb.reporting.search_cost import SearchCostReport

__all__ = ["build_approval_payload", "render_approval_page"]


def _label(key: str) -> str:
    value = COPY.get(key)
    return value if isinstance(value, str) else f"?{key}"


def _criteria(criteria: tuple[Criterion, ...]) -> list[dict[str, object]]:
    return [
        {
            "key": item.key,
            "measured": item.measured,
            "threshold": item.threshold,
            "direction": item.direction,
            "unit": item.unit,
            "digits": item.digits,
            "margin": item.margin,
            "margin_share": item.margin_share,
            "passed": item.passed,
        }
        for item in criteria
    ]


_SUMMARY_FIELDS = (
    "net_profit",
    "profit_factor",
    "return_to_max_drawdown",
    "trade_count",
    "deal_count",
    "max_drawdown",
    "max_drawdown_percent",
    "max_stagnation_days",
    "expected_payoff",
    "win_rate_percent",
    "average_win",
    "average_loss",
    "final_balance",
)
"""The metric rows this page compares between the two windows.

A SUBSET of `PerformanceSummary`, and deliberately so: the comparison
page exists to show all nineteen fields, and repeating them here would
make this a worse copy of it. These are the ones an approval decision
turns on. The page links to each window's own full report for the rest.
"""


def _window(window: object | None) -> dict[str, object] | None:
    if window is None:
        return None
    summary = getattr(window, "summary", None)
    return {
        "label": getattr(window, "label", None),
        "points": [list(point) for point in getattr(window, "points", ())],
        "metrics": (
            {field: getattr(summary, field, None) for field in _SUMMARY_FIELDS}
            if summary is not None
            else None
        ),
    }


def build_approval_payload(
    view: ApprovalView,
    generated_at: datetime,
    *,
    significance: dict[str, object] | None = None,
    search_cost: SearchCostReport | None = None,
    family_search_cost: dict[str, object] | None = None,
    oos_outcome: dict[str, object] | None = None,
) -> dict[str, object]:
    identity = view.identity
    return {
        "copy": COPY,
        **({"oos_outcome": oos_outcome} if oos_outcome is not None else {}),
        "generated_at": generated_at.isoformat(sep=" ", timespec="seconds"),
        "identity": {
            "symbol": identity.symbol,
            "period": identity.period,
            "campaign_id": identity.campaign_id,
            "candidate_id": identity.candidate_id,
            "design_id": identity.design_id,
            "stage": identity.stage,
            "in_sample_from": identity.in_sample_from,
            "in_sample_to": identity.in_sample_to,
            "out_of_sample_from": identity.out_of_sample_from,
            "out_of_sample_to": identity.out_of_sample_to,
        },
        "approved_at": view.approved_at,
        "significance": significance,
        "search_cost": search_cost_payload(search_cost) if search_cost else None,
        **({"family_search_cost": family_search_cost} if family_search_cost is not None else {}),
        "code_sha256": view.code_sha256,
        "metric_fields": list(_SUMMARY_FIELDS),
        "in_sample": _window(view.in_sample),
        "out_of_sample": _window(view.out_of_sample),
        "in_sample_absent_reason": view.in_sample_absent_reason,
        "out_of_sample_measured": view.out_of_sample_measured,
        "optimization": {
            "available": view.optimization.available,
            "point_count": view.optimization.point_count,
            "profitable_count": view.optimization.profitable_count,
            "best_score": view.optimization.best_score,
            "median_score": view.optimization.median_score,
            "selected_params": view.optimization.selected_params,
            "unavailable_reason": view.optimization.unavailable_reason,
        },
        "gates": [
            {
                "key": gate.key,
                "available": gate.available,
                "passed": gate.passed,
                "criteria": _criteria(gate.criteria),
                "unavailable_reason": gate.unavailable_reason,
            }
            for gate in view.gates
        ],
        "gates_passed": view.gates_passed,
        "gates_available": view.gates_available,
    }


def render_approval_page(
    view: ApprovalView,
    *,
    generated_at: datetime,
    significance: dict[str, object] | None = None,
    search_cost: SearchCostReport | None = None,
    family_search_cost: dict[str, object] | None = None,
    oos_outcome: dict[str, object] | None = None,
) -> str:
    assets = load_page_assets("approval")
    document = _SKELETON.format(
        title=escape_html(
            " · ".join(
                part
                for part in (
                    _label("ap_title"),
                    view.identity.symbol,
                    view.identity.candidate_id,
                )
                if part
            )
        ),
        crumb_all=escape_html(_label("crumb_all_reports")),
        crumb_here=escape_html(_label("crumb_approval")),
        sec_curve=escape_html(_label("sec_ap_curve")),
        sec_curve_note=escape_html(_label("sec_ap_curve_note")),
        sec_metrics=escape_html(_label("sec_ap_metrics")),
        sec_metrics_note=escape_html(_label("sec_ap_metrics_note")),
        sec_significance=escape_html(_label("sec_significance")),
        sec_significance_note=escape_html(_label("sec_significance_note")),
        sec_search_cost=escape_html(_label("sec_search_cost")),
        sec_search_cost_note=escape_html(_label("sec_search_cost_note")),
        sec_optimization=escape_html(_label("sec_ap_optimization")),
        sec_optimization_note=escape_html(_label("sec_ap_optimization_note")),
        sec_gates=escape_html(_label("sec_ap_gates")),
        sec_gates_note=escape_html(_label("sec_ap_gates_note")),
        crit_note=escape_html(_label("crit_note")),
        crit_context_note=escape_html(_label("crit_context_note")),
        foot_candidate=escape_html(_label("foot_candidate")),
        foot_generated=escape_html(_label("foot_generated")),
        foot_note=escape_html(_label("foot_note")),
    )
    if family_search_cost is not None:
        from rtb.reporting.html import family_search_cost_text

        document = document.replace(
            '<p class="note" id="sc-caveat"></p>',
            '<p class="note" id="sc-caveat"></p>\n    <p id="family-search-cost">'
            + escape_html(family_search_cost_text(family_search_cost)) + '</p>',
            1,
        )
    return inject_assets(
        document,
        css=assets.css,
        js=assets.js,
        payload=embed_json(
            build_approval_payload(
                view,
                generated_at,
                significance=significance,
                search_cost=search_cost,
                family_search_cost=family_search_cost,
                oos_outcome=oos_outcome,
            )
        ),
    )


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

  <nav class="crumbs" aria-label="{crumb_all}">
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

  <section class="panel" id="panel-curve" aria-labelledby="curve-h">
    <header>
      <h2 id="curve-h">{sec_curve}</h2>
      <p class="note">{sec_curve_note}</p>
    </header>
    <figure><div class="chart" id="c-curve"></div></figure>
    <div class="legend" id="curve-legend"></div>
    <p class="absent" id="curve-absent" hidden></p>
  </section>

  <section class="panel" id="panel-metrics" aria-labelledby="metrics-h">
    <header>
      <h2 id="metrics-h">{sec_metrics}</h2>
      <p class="note">{sec_metrics_note}</p>
    </header>
    <div class="scroll nocap"><table id="tbl-metrics"></table></div>
  </section>

  <section class="panel" id="panel-significance" aria-labelledby="significance-h">
    <header><h2 id="significance-h">{sec_significance}</h2>
      <p class="note">{sec_significance_note}</p></header>
    <h3 id="sig-headline"></h3>
    <div class="facts" id="sig-facts"></div>
    <p class="note" id="sig-caveat"></p>
  </section>

  <section class="panel" id="panel-search-cost" aria-labelledby="search-cost-h">
    <header><h2 id="search-cost-h">{sec_search_cost}</h2>
      <p class="note">{sec_search_cost_note}</p></header>
    <h3 id="sc-headline"></h3>
    <div class="facts" id="sc-facts"></div>
    <p class="note" id="sc-caveat"></p>
  </section>

  <section class="panel" id="panel-optimization" aria-labelledby="opt-h">
    <header>
      <h2 id="opt-h">{sec_optimization}</h2>
      <p class="note">{sec_optimization_note}</p>
    </header>
    <div class="kpis" id="opt-kpis"></div>
    <p class="absent" id="opt-absent" hidden></p>
    <div class="scroll nocap"><table id="tbl-params"></table></div>
  </section>

  <section class="panel" id="panel-gates" aria-labelledby="gates-h">
    <header>
      <h2 id="gates-h">{sec_gates}</h2>
      <p class="note">{sec_gates_note}</p>
    </header>
    <div id="gates"></div>
    <p class="note tight">{crit_note}</p>
    <p class="note tight">{crit_context_note}</p>
  </section>

  <p class="foot">
    <code id="f-candidate" title="{foot_candidate}"></code>
    <code id="f-generated" title="{foot_generated}"></code>
    <span>{foot_note}</span>
  </p>
</div>
<script id="report-data" type="application/json">@@RTB_PAYLOAD@@</script>
<script>
@@RTB_JS@@
</script>
</body>
</html>
"""
