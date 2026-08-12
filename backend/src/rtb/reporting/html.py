"""The self-contained HTML report for ONE backtest.

`render_backtest_page()` is a PURE function of `(analysis, generated_at)`.
It reads no clock, touches no filesystem beyond loading the static
presentation assets, and returns a string. That is what makes a
golden-file test meaningful: the same analysis and the same stamp produce
byte-identical output, so a diff in the golden file is a real change in
the report rather than a timestamp moving.

## Self-contained is a hard requirement, not a preference

The page is opened from `file://` and may later be published as an
Artifact, where a strict CSP blocks every external stylesheet, script,
font, image and network call -- and blocks them SILENTLY. A page that
linked a stylesheet would render, contain every number, and be
unreadable, with nothing in it explaining why. So the CSS and the JS are
inlined from `frontend/report/` (see `rtb.reporting.assets`), the fonts
are system stacks, and the data is embedded rather than fetched.

## The embedded payload cannot break out of its own tag

Data travels in `<script type="application/json">`. An HTML parser ends
that element at the first literal `</script` in the text, WHATEVER the
surrounding JSON quoting says -- so a deal comment or a rejection reason
containing that sequence would terminate the block early and dump the
rest of the payload into the document as markup. `rtb.reporting.document.embed_json()`
escapes `<`, `>` and `&` into their `\\uXXXX` forms, which JSON treats as
identical to the literal characters while HTML cannot see them at all.
The sequence is therefore unrepresentable rather than merely unlikely.
"""

from __future__ import annotations

from datetime import datetime

from rtb.reporting.assets import load_page_assets
from rtb.reporting.copy_es import COPY
from rtb.reporting.costs import CostModel, adjust_for_costs
from rtb.reporting.document import embed_json, escape_html, inject_assets
from rtb.reporting.models import BacktestAnalysis
from rtb.reporting.payloads import (
    adjustment_payload,
    search_cost_payload,
    significance_payload,
)
from rtb.reporting.search_cost import SearchCostReport, search_cost_of
from rtb.reporting.significance import significance_of

__all__ = ["build_payload", "render_backtest_page"]

_PAGE = "backtest"


def _label(key: str) -> str:
    value = COPY.get(key)
    return value if isinstance(value, str) else f"?{key}"


def _optional(value: object) -> object:
    """`None` passes through; everything else is left alone.

    Exists to make the intent explicit at every call site that could
    otherwise be tempted to substitute a zero. `None` reaches the page as
    JSON `null`, and the JavaScript formatters render it as an em dash --
    the contract stated in `rtb.reporting.models`.
    """
    return value


def _summary_payload(analysis: BacktestAnalysis) -> dict[str, object]:
    summary = analysis.summary
    return {
        "net_profit": summary.net_profit,
        "gross_profit": summary.gross_profit,
        "gross_loss": summary.gross_loss,
        "profit_factor": _optional(summary.profit_factor),
        "return_to_max_drawdown": _optional(summary.return_to_max_drawdown),
        "trade_count": summary.trade_count,
        "deal_count": _optional(summary.deal_count),
        "max_drawdown": summary.max_drawdown,
        "max_drawdown_percent": _optional(summary.max_drawdown_percent),
        "max_stagnation_days": _optional(summary.max_stagnation_days),
        "expected_payoff": summary.expected_payoff,
        "win_rate_percent": _optional(summary.win_rate_percent),
        "average_win": _optional(summary.average_win),
        "average_loss": _optional(summary.average_loss),
        "final_balance": _optional(summary.final_balance),
        "first_trade_at": summary.first_trade_at.isoformat() if summary.first_trade_at else None,
        "last_trade_at": summary.last_trade_at.isoformat() if summary.last_trade_at else None,
        "balance_series_starts_at": (
            summary.balance_series_starts_at.isoformat()
            if summary.balance_series_starts_at
            else None
        ),
        "balance_series_ends_at": (
            summary.balance_series_ends_at.isoformat()
            if summary.balance_series_ends_at
            else None
        ),
    }


def _integrity_payload(analysis: BacktestAnalysis) -> dict[str, object]:
    integrity = analysis.integrity
    reconciliation = integrity.reconciliation
    return {
        "orphans": [
            {
                "trade_number": span.trade_number,
                "entry_time": span.entry_time.isoformat(),
                "exit_time": span.exit_time.isoformat(),
                "hold_days": span.hold_days,
                "net": span.net,
            }
            for span in integrity.orphans
        ],
        "orphan_threshold_days": _optional(integrity.orphan_threshold_days),
        "orphan_threshold_kind": integrity.orphan_threshold_kind,
        "orphan_threshold_median_days": _optional(integrity.orphan_threshold_median_days),
        "orphan_unavailable_kind": _optional(integrity.orphan_unavailable_kind),
        "orphan_robust_multiple": integrity.orphan_robust_multiple,
        "orphan_minimum_trades": integrity.orphan_minimum_trades,
        "orphan_days": integrity.orphan_days,
        "window_days": _optional(integrity.window_days),
        "window_is_declared": integrity.window_is_declared,
        "net_attributed_to_orphans": integrity.net_attributed_to_orphans,
        "net_excluding_orphans": integrity.net_excluding_orphans,
        "trades_excluding_orphans": integrity.trades_excluding_orphans,
        "real_exposure_percent": _optional(integrity.real_exposure_percent),
        "nominal_exposure_percent": _optional(integrity.nominal_exposure_percent),
        "orphan_share_of_window_percent": _optional(integrity.orphan_share_of_window_percent),
        "orphan_share_of_net_percent": _optional(integrity.orphan_share_of_net_percent),
        "reconciliation": (
            None
            if reconciliation is None
            else {
                "entry_decisions": reconciliation.entry_decisions,
                "reported_trades": reconciliation.reported_trades,
                "missing": reconciliation.missing,
                "reconciled": reconciliation.reconciled,
            }
        ),
        "rejected_orders": [
            {
                "when": order.when.isoformat(),
                "operation": order.operation,
                "volume": order.volume,
                "is_exit": order.is_exit,
                "reason": order.reason,
            }
            for order in integrity.rejected_orders
        ],
        "journal_available": integrity.journal_available,
        "fully_analysed": integrity.fully_analysed,
        "pairing_ok": integrity.pairing_ok,
        "ambiguous_deal_count": integrity.ambiguous_deal_count,
        "concurrent_same_side_closes": integrity.concurrent_same_side_closes,
    }


def _buckets(buckets) -> list[dict[str, object]]:
    return [
        {
            "key": bucket.key,
            "label": bucket.label,
            "net": bucket.net,
            "n": bucket.trade_count,
            "wins": bucket.win_count,
            "empty": bucket.is_empty,
        }
        for bucket in buckets
    ]


def build_payload(
    analysis: BacktestAnalysis,
    generated_at: datetime,
    *,
    cost_model: CostModel | None = None,
    trial_count: int | None = None,
    search_cost: SearchCostReport | None = None,
) -> dict[str, object]:
    """The complete data block the page script reads.

    Exposed (rather than private) so a test can assert against the DATA
    without parsing HTML. A payload assertion that fails tells you which
    number is wrong; an HTML assertion that fails tells you the string
    changed.

    `cost_model` is the operator's DECLARED trading cost, and it is
    optional because it is an assumption rather than a measurement: with
    none supplied -- or with one declaring no cost at all -- the `costs`
    block is `null` and the panel is absent, which is the honest
    rendering of "nobody declared one".

    The MODEL ITSELF IS NOT EMITTED SEPARATELY. An earlier revision put
    it in its own payload key that no page script ever read, which is the
    same defect `GridSummary`'s removed `unselectable_detail` field was:
    a field nothing consumes reads as data and is not. The declared
    assumption travels inside the `costs` block, where it is rendered.

    The SIGNIFICANCE block has no such switch -- every number it needs is
    already in the analysis, so a report that omitted it would be
    presenting an estimate as a measurement.
    """
    identity = analysis.identity
    return {
        "copy": COPY,
        "generated_at": generated_at.isoformat(sep=" ", timespec="seconds"),
        "significance": significance_payload(significance_of(analysis)),
        "search_cost": search_cost_payload(
            search_cost or search_cost_of(analysis, trial_count=trial_count)
        ),
        "costs": (
            adjustment_payload(adjust_for_costs(analysis.trades, cost_model))
            if cost_model is not None and not cost_model.is_free
            else None
        ),
        "identity": {
            "symbol": identity.symbol,
            "period": identity.period,
            "campaign_id": identity.campaign_id,
            "candidate_id": identity.candidate_id,
            "design_id": identity.design_id,
            "code_sha256": identity.code_sha256,
            "stage": identity.stage,
            "window_from": identity.window_from,
            "window_to": identity.window_to,
            "in_sample_from": identity.in_sample_from,
            "in_sample_to": identity.in_sample_to,
            "out_of_sample_from": identity.out_of_sample_from,
            "out_of_sample_to": identity.out_of_sample_to,
            "tick_model": identity.tick_model,
            "history_quality": identity.history_quality,
            "deposit": _optional(identity.deposit),
            "currency": identity.currency,
            "leverage": _optional(identity.leverage),
        },
        "summary": _summary_payload(analysis),
        "integrity": _integrity_payload(analysis),
        "trades": [
            {
                "number": trade.number,
                "side": trade.side,
                "entry_time": trade.entry_time.isoformat(),
                "exit_time": trade.exit_time.isoformat(),
                "hold_days": trade.hold_days,
                "volume": trade.volume,
                "entry_price": trade.entry_price,
                "exit_price": trade.exit_price,
                "gross": trade.gross,
                "commission": trade.commission,
                "swap": trade.swap,
                "net": trade.net,
                "balance_after": _optional(trade.balance_after),
                "is_orphan": trade.is_orphan,
            }
            for trade in analysis.trades
        ],
        "curve": [
            [when.isoformat(sep=" "), balance, drawdown]
            for when, balance, drawdown in analysis.balance_curve
        ],
        "by_year": _buckets(analysis.by_year),
        "by_weekday": _buckets(analysis.by_weekday),
        "by_duration": _buckets(analysis.by_duration),
        "by_side": _buckets(analysis.by_side),
        "monthly": {
            f"{cell.year}-{cell.month:02d}": {
                "net": cell.net,
                "n": cell.trade_count,
                "wins": cell.win_count,
            }
            for cell in analysis.monthly
        },
        "years": list(analysis.years_covered),
        "histogram": [
            {"lo": item.low, "hi": item.high, "n": item.count} for item in analysis.histogram
        ],
        "extremes": {
            "largest_win": _optional(analysis.extremes.largest_win),
            "largest_loss": _optional(analysis.extremes.largest_loss),
            "max_win_streak": analysis.extremes.max_win_streak,
            "max_loss_streak": analysis.extremes.max_loss_streak,
            "median_hold_days": _optional(analysis.extremes.median_hold_days),
            "average_hold_days": _optional(analysis.extremes.average_hold_days),
            "average_net_win": _optional(analysis.extremes.average_net_win),
            "average_net_loss": _optional(analysis.extremes.average_net_loss),
            "net_win_rate_percent": _optional(analysis.extremes.net_win_rate_percent),
            "payoff_ratio": _optional(analysis.extremes.payoff_ratio),
            "breakeven_win_rate_percent": _optional(
                analysis.extremes.breakeven_win_rate_percent
            ),
        },
    }


def _document_title(analysis: BacktestAnalysis) -> str:
    identity = analysis.identity
    parts = [part for part in (identity.symbol, identity.period, identity.candidate_id) if part]
    return " · ".join(parts) if parts else _label("page_title")


def render_backtest_page(
    analysis: BacktestAnalysis,
    *,
    generated_at: datetime,
    cost_model: CostModel | None = None,
    trial_count: int | None = None,
    search_cost: SearchCostReport | None = None,
) -> str:
    """The whole self-contained page, as a string.

    `generated_at` is REQUIRED and injected. There is no default and no
    internal `datetime.now()`, deliberately: a clock read inside this
    function would make the output non-reproducible and quietly defeat
    every golden-file test written against it.

    """
    assets = load_page_assets(_PAGE)
    payload = embed_json(
        build_payload(
            analysis,
            generated_at,
            cost_model=cost_model,
            trial_count=trial_count,
            search_cost=search_cost,
        )
    )
    document = _SKELETON.format(
        title=escape_html(_document_title(analysis)),
        sec_metrics=escape_html(_label("sec_metrics")),
        sec_metrics_note=escape_html(_label("sec_metrics_note")),
        sec_equity=escape_html(_label("sec_equity")),
        sec_equity_note=escape_html(_label("sec_equity_note")),
        sec_dd=escape_html(_label("sec_dd")),
        sec_dd_note=escape_html(_label("sec_dd_note")),
        sec_year=escape_html(_label("sec_year")),
        sec_year_note=escape_html(_label("sec_year_note")),
        sec_weekday=escape_html(_label("sec_weekday")),
        sec_weekday_note=escape_html(_label("sec_weekday_note")),
        sec_duration=escape_html(_label("sec_duration")),
        sec_duration_note=escape_html(_label("sec_duration_note")),
        sec_hist=escape_html(_label("sec_hist")),
        sec_hist_note=escape_html(_label("sec_hist_note")),
        sec_sides=escape_html(_label("sec_sides")),
        sec_month=escape_html(_label("sec_month")),
        sec_month_note=escape_html(_label("sec_month_note")),
        sec_trades=escape_html(_label("sec_trades")),
        sec_trades_note=escape_html(_label("sec_trades_note")),
        sec_rejected=escape_html(_label("sec_rejected")),
        sec_rejected_note=escape_html(_label("sec_rejected_note")),
        legend_balance=escape_html(_label("legend_balance")),
        legend_orphan=escape_html(_label("legend_orphan")),
        legend_deposit=escape_html(_label("legend_deposit")),
        absent_curve=escape_html(_label("absent_curve")),
        foot_candidate=escape_html(_label("foot_candidate")),
        foot_design=escape_html(_label("foot_design")),
        foot_stage=escape_html(_label("foot_stage")),
        foot_generated=escape_html(_label("foot_generated")),
        foot_note=escape_html(_label("foot_note")),
        crumb_aria=escape_html(_label("crumb_all_reports")),
        crumb_all=escape_html(_label("crumb_all_reports")),
        sec_significance=escape_html(_label("sec_significance")),
        sec_significance_note=escape_html(_label("sec_significance_note")),
        sec_search_cost=escape_html(_label("sec_search_cost")),
        sec_search_cost_note=escape_html(_label("sec_search_cost_note")),
        sec_costs=escape_html(_label("sec_costs")),
        sec_costs_note=escape_html(_label("sec_costs_note")),
        crumb_here=escape_html(_label("crumb_backtest")),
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

  <section class="panel verdict" id="integrity" aria-labelledby="integrity-headline">
    <header>
      <span class="flag"><span class="dot" id="integrity-dot" aria-hidden="true"></span
      ><span id="integrity-flag"></span></span>
      <h2 id="integrity-headline"></h2>
    </header>
    <div id="integrity-body"></div>
    <div class="facts" id="integrity-facts"></div>
  </section>

  <section class="panel" aria-labelledby="metrics-h">
    <header><h3 id="metrics-h">{sec_metrics}</h3></header>
    <div class="kpis" id="kpis"></div>
    <p class="note tight">{sec_metrics_note}</p>
  </section>

  <section class="panel" id="panel-search-cost" aria-labelledby="search-cost-h">
    <header>
      <h2 id="search-cost-h">{sec_search_cost}</h2>
      <p class="note">{sec_search_cost_note}</p>
    </header>
    <div class="verdict" id="sc-verdict">
      <header>
        <span class="flag"><span class="dot" id="sc-dot" aria-hidden="true"></span
        ><span id="sc-flag"></span></span>
        <h3 id="sc-headline"></h3>
      </header>
      <p class="note" id="sc-body"></p>
    </div>
    <div class="facts" id="sc-facts"></div>
    <p class="note tight" id="sc-caveat"></p>
  </section>

  <section class="panel" id="panel-significance" aria-labelledby="significance-h">
    <header>
      <h2 id="significance-h">{sec_significance}</h2>
      <p class="note">{sec_significance_note}</p>
    </header>
    <div class="verdict" id="sig-verdict">
      <header>
        <span class="flag"><span class="dot" id="sig-dot" aria-hidden="true"></span
        ><span id="sig-flag"></span></span>
        <h3 id="sig-headline"></h3>
      </header>
      <p class="note" id="sig-body"></p>
    </div>
    <div class="facts" id="sig-facts"></div>
    <p class="note tight" id="sig-caveat"></p>
  </section>

  <section class="panel" id="panel-costs" aria-labelledby="costs-h" hidden>
    <header>
      <h2 id="costs-h">{sec_costs}</h2>
      <p class="note">{sec_costs_note}</p>
    </header>
    <p class="note tight" id="costs-assumption"></p>
    <div class="kpis" id="costs-kpis"></div>
    <div class="scroll nocap"><table id="tbl-costs"></table></div>
  </section>

  <section class="panel" id="panel-equity" aria-labelledby="equity-h">
    <header>
      <h2 id="equity-h">{sec_equity}</h2>
      <p class="note">{sec_equity_note}</p>
    </header>
    <figure>
      <div class="chart" id="c-equity"></div>
      <div class="legend">
        <span><span class="sw" style="background:var(--blue)"></span>{legend_balance}</span>
        <span id="legend-orphan"><span class="sw hatch"></span>{legend_orphan}</span>
        <span id="legend-deposit"><span class="sw" style="background:var(--ink-3)"
        ></span>{legend_deposit}</span>
      </div>
    </figure>
  </section>

  <section class="panel" id="panel-dd" aria-labelledby="dd-h">
    <header>
      <h2 id="dd-h">{sec_dd}</h2>
      <p class="note">{sec_dd_note}</p>
    </header>
    <figure><div class="chart" id="c-dd"></div></figure>
  </section>

  <p class="absent" id="absent-curve" hidden>{absent_curve}</p>

  <div class="grid2">
    <section class="panel" aria-labelledby="year-h">
      <header>
        <h2 id="year-h">{sec_year}</h2>
        <p class="note">{sec_year_note}</p>
      </header>
      <figure><div class="chart" id="c-year"></div></figure>
    </section>

    <section class="panel" aria-labelledby="weekday-h">
      <header>
        <h2 id="weekday-h">{sec_weekday}</h2>
        <p class="note">{sec_weekday_note}</p>
      </header>
      <figure><div class="chart" id="c-weekday"></div></figure>
    </section>

    <section class="panel" aria-labelledby="duration-h">
      <header>
        <h2 id="duration-h">{sec_duration}</h2>
        <p class="note">{sec_duration_note}</p>
      </header>
      <figure><div class="chart" id="c-duration"></div></figure>
    </section>

    <section class="panel" id="panel-hist" aria-labelledby="hist-h">
      <header>
        <h2 id="hist-h">{sec_hist}</h2>
        <p class="note">{sec_hist_note}</p>
      </header>
      <figure><div class="chart" id="c-hist"></div></figure>
    </section>
  </div>

  <section class="panel" aria-labelledby="sides-h">
    <header><h2 id="sides-h">{sec_sides}</h2></header>
    <div class="kpis wide" id="sidekpis"></div>
    <p class="note" id="payoff-note"></p>
  </section>

  <section class="panel" id="panel-month" aria-labelledby="month-h">
    <header>
      <h2 id="month-h">{sec_month}</h2>
      <p class="note">{sec_month_note}</p>
    </header>
    <figure>
      <div class="chart" id="c-month"></div>
      <div class="legend" id="month-legend"></div>
    </figure>
  </section>

  <section class="panel" id="panel-trades" aria-labelledby="trades-h">
    <header>
      <h2 id="trades-h">{sec_trades}</h2>
      <p class="note">{sec_trades_note}</p>
    </header>
    <div class="scroll"><table id="tbl-trades"></table></div>
    <p class="note tight" id="trades-count"></p>
  </section>

  <section class="panel" id="panel-rejected" aria-labelledby="rejected-h">
    <header>
      <h2 id="rejected-h">{sec_rejected}</h2>
      <p class="note">{sec_rejected_note}</p>
    </header>
    <div class="scroll" style="max-height:340px"><table id="tbl-rejected"></table></div>
    <p class="note tight" id="rejected-count"></p>
  </section>

  <p class="foot">
    {foot_candidate} <code id="f-candidate"></code> ·
    {foot_design} <code id="f-design"></code> ·
    {foot_stage} <code id="f-stage"></code> ·
    <code id="f-sha"></code><br>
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
