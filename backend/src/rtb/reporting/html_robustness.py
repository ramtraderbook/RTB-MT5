"""The three self-contained robustness pages.

Walk-forward, sensitivity and Monte Carlo, in one module because they
share the half that matters: a CRITERIA panel built from
`rtb.reporting.criteria`, showing each declared requirement, what was
measured against it, and the margin. Three modules would have meant three
copies of that, and the first one to drift would be the one nobody
noticed.

What they do not share is the chart, and that is the whole reason they
are three pages instead of one generic aggregate. See
`rtb.reporting.robustness` for why: folds are ordered in TIME, a
sensitivity sweep is one curve PER PARAMETER, and a Monte Carlo result is
a DISTRIBUTION with the real run's position in it. A shared scatter plot
answers none of those three questions.

Shares `rtb.reporting.html`'s skeleton machinery -- same two-phase
substitution, same JSON embedding that cannot terminate its own
`<script>`, same injected-clock purity.
"""

from __future__ import annotations

import json
from datetime import datetime

from rtb.reporting.assets import load_page_assets
from rtb.reporting.copy_es import (
    COPY,
    MONTE_CARLO_COST_COPY,
    MONTE_CARLO_DISTRIBUTION_COPY,
    MONTE_CARLO_POLICY_COPY,
)
from rtb.reporting.criteria import Criterion
from rtb.reporting.document import embed_json, escape_html, inject_assets
from rtb.reporting.models import RunIdentity
from rtb.reporting.robustness import (
    MonteCarloView,
    PercentileBand,
    SensitivityView,
    WalkForwardView,
)

__all__ = [
    "build_monte_carlo_payload",
    "build_sensitivity_payload",
    "build_walk_forward_payload",
    "render_monte_carlo_page",
    "render_sensitivity_page",
    "render_walk_forward_page",
]


def _label(key: str) -> str:
    value = COPY.get(key)
    return value if isinstance(value, str) else f"?{key}"


def _identity(identity: RunIdentity) -> dict[str, object]:
    return {
        "symbol": identity.symbol,
        "period": identity.period,
        "campaign_id": identity.campaign_id,
        "candidate_id": identity.candidate_id,
        "design_id": identity.design_id,
        "stage": identity.stage,
    }


def _criteria(criteria: tuple[Criterion, ...]) -> list[dict[str, object]]:
    """The criteria table, with every derived judgement already made.

    `passed`, `margin` and `margin_share` are computed in Python rather
    than in the page script, so a golden file pins the comparison rather
    than an input the page then reinterprets -- and so the AT_MOST sign
    flip lives in exactly one place.
    """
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


# --------------------------------------------------------------------------
# walk-forward
# --------------------------------------------------------------------------


def build_walk_forward_payload(view: WalkForwardView, generated_at: datetime) -> dict[str, object]:
    return {
        "copy": COPY,
        "generated_at": generated_at.isoformat(sep=" ", timespec="seconds"),
        "identity": _identity(view.identity),
        "title_key": "twf_title" if view.identity.stage == "true-walk-forward" else "wf_title",
        "verdict": view.verdict,
        "criteria": _criteria(view.criteria),
        "total_net_profit": view.total_net_profit,
        "profitable_count": view.profitable_count,
        "concentration_fold": (
            view.concentration_fold.index if view.concentration_fold else None
        ),
        "folds": [
            {
                "index": fold.index,
                "from_date": fold.from_date,
                "to_date": fold.to_date,
                "net_profit": fold.net_profit,
                "profit_factor": fold.profit_factor,
                "expected_payoff": fold.expected_payoff,
                "total_trades": fold.total_trades,
                "max_drawdown": fold.max_drawdown,
                "max_drawdown_percent": fold.max_drawdown_percent,
                "share_of_total": fold.share_of_total,
                "profitable": fold.profitable,
            }
            for fold in view.folds
        ],
    }


def render_walk_forward_page(view: WalkForwardView, *, generated_at: datetime) -> str:
    assets = load_page_assets("walkforward")
    title_key = "twf_title" if view.identity.stage == "true-walk-forward" else "wf_title"
    document = _WALK_FORWARD.format(
        title=escape_html(" · ".join(
            part for part in (_label(title_key), view.identity.symbol,
                              view.identity.candidate_id) if part
        )),
        sec_timeline=escape_html(_label("sec_wf_timeline")),
        sec_timeline_note=escape_html(_label("sec_wf_timeline_note")),
        sec_criteria=escape_html(_label("sec_criteria")),
        sec_criteria_note=escape_html(_label("sec_criteria_note")),
        sec_table=escape_html(_label("sec_wf_table")),
        sec_table_note=escape_html(_label("sec_wf_table_note")),
        crit_note=escape_html(_label("crit_note")),
        crit_verdict_note=escape_html(_label("crit_verdict_note")),
        concentration_note=escape_html(_label("wf_concentration_note")),
        crumb_all=escape_html(_label("crumb_all_reports")),
        crumb_here=escape_html(_label("crumb_walk_forward")),
        foot_candidate=escape_html(_label("foot_candidate")),
        foot_generated=escape_html(_label("foot_generated")),
        foot_note=escape_html(_label("foot_note")),
    )
    return inject_assets(
        document,
        css=assets.css,
        js=assets.js,
        payload=embed_json(build_walk_forward_payload(view, generated_at)),
    )


# --------------------------------------------------------------------------
# sensitivity
# --------------------------------------------------------------------------


def build_sensitivity_payload(view: SensitivityView, generated_at: datetime) -> dict[str, object]:
    from rtb.reporting.models import profile_evidence_payload

    return {
        **({"profile_evidence": profile_evidence_payload(view.profile_evidence_json)}
           if view.profile_evidence_json is not None else {}),
        "copy": ({**COPY,
                  "sn_c_distribution_available": "Evidencia de distribución disponible",
                  "sn_c_profitable_fraction": "Fracción de vecinos con beneficio",
                  "sn_c_median_retention": "Mediana del beneficio de los vecinos (tipo 7)",
                  "sn_c_p25_profit": "Percentil 25 del beneficio de los vecinos (tipo 7)"}
                 if any(item.key == "sn_c_p25_profit" for item in view.criteria) else COPY),
        "generated_at": generated_at.isoformat(sep=" ", timespec="seconds"),
        "identity": _identity(view.identity),
        "criteria": _criteria(view.criteria),
        "baseline_net_profit": view.baseline_net_profit,
        "measured_count": view.measured_count,
        "curves": [
            {
                "param_name": curve.param_name,
                "points": [
                    {
                        "offset": point.offset,
                        "value": point.value,
                        "net_profit": point.net_profit,
                        "profit_factor": point.profit_factor,
                        "total_trades": point.total_trades,
                        "max_drawdown": point.max_drawdown,
                        "degradation": point.degradation,
                    }
                    for point in curve.points
                ],
            }
            for curve in view.curves
        ],
    }


def render_sensitivity_page(view: SensitivityView, *, generated_at: datetime) -> str:
    assets = load_page_assets("sensitivity")
    document = _SENSITIVITY.format(
        title=escape_html(" · ".join(
            part for part in (_label("sn_title"), view.identity.symbol,
                              view.identity.candidate_id) if part
        )),
        sec_curves=escape_html(_label("sec_sn_curves")),
        sec_curves_note=escape_html(_label("sec_sn_curves_note")),
        sec_criteria=escape_html(_label("sec_criteria")),
        sec_criteria_note=escape_html(_label("sec_criteria_note")),
        sec_table=escape_html(_label("sec_sn_table")),
        sec_table_note=escape_html(_label("sec_sn_table_note")),
        crit_note=escape_html(_label("crit_note")),
        crit_verdict_note=escape_html(_label("crit_verdict_note")),
        degradation_note=escape_html(_label("sn_degradation_note")),
        crumb_all=escape_html(_label("crumb_all_reports")),
        crumb_here=escape_html(_label("crumb_sensitivity")),
        foot_candidate=escape_html(_label("foot_candidate")),
        foot_generated=escape_html(_label("foot_generated")),
        foot_note=escape_html(_label("foot_note")),
    )
    return inject_assets(
        document,
        css=assets.css,
        js=assets.js,
        payload=embed_json(build_sensitivity_payload(view, generated_at)),
    )


# --------------------------------------------------------------------------
# monte carlo
# --------------------------------------------------------------------------


def _band(band: PercentileBand) -> dict[str, object]:
    """The ladder's DRAWABLE shape, and nothing else.

    `band.key` and `band.unit` are deliberately NOT emitted. Each band
    already sits under its own section heading (`sec_mc_drawdown` /
    `sec_mc_profit` / `sec_mc_streak`), so a second title would be the
    same words twice, and `unit` never reaches a formatting decision --
    `percentileLadder` scales by `digits` alone. They were emitted for
    one review round and read by nothing, which is how the three
    `mc_band_*` copy keys came to exist without ever reaching a page.
    """
    return {
        "digits": band.digits,
        "points": [list(point) for point in band.points],
        "observed": band.observed,
        "observed_percentile_label": band.observed_percentile_label,
    }


def _monte_carlo_copy(view: MonteCarloView) -> dict[str, object]:
    """COPY itself for a legacy page; under a declared policy, COPY plus the
    policy row labels, with the drawdown note replaced by the policy's own."""
    if not view.policy_declared:
        return COPY
    return {
        **COPY,
        **MONTE_CARLO_POLICY_COPY,
        "sec_mc_drawdown_note": MONTE_CARLO_POLICY_COPY["sec_mc_drawdown_note_policy"],
    }


_CONVERSION_KNOWN = frozenset({"evidence_sha256", "policy", "route", "trades",
                               "converted_trades"})
_ROUTE_LEG_KEYS = frozenset({"symbol", "currency_base", "currency_profit", "side"})
_POLICY_IMPLIED = {
    "version": 1,
    "pay_profit_currency": "ask_for_profit_base_leg_and_one_over_bid_for_inverse_leg",
}


def _summarizable(conversion: object) -> bool:
    """Whether a retained conversion has exactly the shape the compact summary reads."""
    if not isinstance(conversion, dict):
        return False
    route, policy = conversion.get("route"), conversion.get("policy")
    return (
        isinstance(route, list) and bool(route)
        and all(isinstance(leg, dict) and set(leg) == _ROUTE_LEG_KEYS
                and all(isinstance(value, str) for value in leg.values()) for leg in route)
        and isinstance(policy, dict)
        and all(isinstance(policy.get(key), str) for key in ("quote", "forward_fill"))
        and type(policy.get("max_quote_age_seconds")) in (int, float)
        and isinstance(conversion.get("evidence_sha256"), str)
        and type(conversion.get("converted_trades")) is int
        and isinstance(conversion.get("trades"), list)
    )


def _conversion_rows(record: dict[str, object], copy: dict[str, str]) -> list[tuple[str, str]]:
    """FX5: a converted record's conversion as compact labelled rows.

    Read only from the retained metadata: currencies, each route leg with its
    side, the recorded quote policy, the evidence digest and the converted-trade
    count. The per-trade quotes stay in the payload and sidecar, not here; any
    other stored field is still shown as unlabelled, and a conversion whose
    shape is not exactly the expected one is shown whole, as stored.
    """
    if "conversion" not in record:
        return []
    conversion = record["conversion"]
    unlabelled = copy["mc_cost_unlabelled"]
    if not _summarizable(conversion):
        return [(f"{unlabelled} · conversion", json.dumps(conversion, ensure_ascii=False))]
    assert isinstance(conversion, dict)
    instrument = record.get("instrument") if isinstance(record.get("instrument"), dict) else {}
    policy = conversion["policy"]
    legs = " × ".join(
        f"{leg['symbol']} ({leg['currency_base']}/{leg['currency_profit']}, "
        f"{copy.get('mc_cost_conv_side_' + leg['side'], leg['side'])})"
        for leg in conversion["route"]
    )
    template = copy.get(f"mc_cost_conv_quote_{policy['quote']}")
    quote = (policy["quote"] if template is None
             else template.replace("{seconds}", str(policy["max_quote_age_seconds"])))
    fill = copy.get(f"mc_cost_conv_fill_{policy['forward_fill']}", policy["forward_fill"])
    rows = [
        (copy["mc_cost_conv_currencies"],
         f"{instrument.get('currency_profit')} → {instrument.get('account_currency')}"),
        (copy["mc_cost_conv_route"], legs),
        (copy["mc_cost_conv_policy"], f"{quote}; {fill}"),
        (copy["mc_cost_conv_evidence"], conversion["evidence_sha256"]),
        (copy["mc_cost_conv_trades"], str(conversion["converted_trades"])),
    ]
    used = {"quote", "forward_fill"} | ({"max_quote_age_seconds"} if template else set())
    for key in sorted(policy):
        if key in used or (key in _POLICY_IMPLIED and _POLICY_IMPLIED[key] == policy[key]):
            continue
        rows.append((f"{unlabelled} · conversion.policy.{key}",
                     json.dumps(policy[key], ensure_ascii=False)))
    for key in sorted(set(conversion) - _CONVERSION_KNOWN):
        value = conversion[key]
        rows.append((f"{unlabelled} · conversion.{key}",
                     value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)))
    return rows


def _cost_stress_section(view: MonteCarloView) -> str:
    """Server-rendered, escaped record of a declared cost stress; empty without one."""
    record = view.cost_stress
    if record is None:
        return ""
    copy = MONTE_CARLO_COST_COPY
    declaration = record["declaration"]
    instrument = record["instrument"]
    coverage = record["coverage"]

    def pair(low: str, high: str) -> str:
        return f"{declaration[low]} – {declaration[high]}"

    rows = (
        ("mc_cost_source", declaration["source"]),
        ("mc_cost_observed", declaration["observed_at_utc"]),
        ("mc_cost_valid", f"{declaration['valid_from']} .. {declaration['valid_to']}"),
        ("mc_cost_currency", declaration["account_currency"]),
        ("mc_cost_spread", pair("spread_extra_points_min", "spread_extra_points_max")),
        ("mc_cost_swap", pair("swap_extra_per_lot_night_min", "swap_extra_per_lot_night_max")),
        ("mc_cost_cutoff", declaration["rollover_cutoff"]),
        ("mc_cost_multipliers",
         " / ".join(str(item) for item in declaration["cutoff_weekday_multipliers"])),
        ("mc_cost_trades", f"{coverage['covered_trades']} / {coverage['trades']}"),
        ("mc_cost_charged", coverage["charged_trades"]),
        ("mc_cost_nights", coverage["total_charge_nights"]),
        ("mc_cost_lot_nights", coverage["total_lot_charge_nights"]),
        ("mc_cost_calc_mode", instrument["trade_calc_mode"]),
        ("mc_cost_profit_currency", instrument["currency_profit"]),
        ("mc_cost_profile", instrument["profile_sha256"]),
    )
    newline = "\n"
    labelled = [(copy[key], value) for key, value in rows] + _conversion_rows(record, copy)
    items = "".join(
        f"{newline}      <dt>{escape_html(label)}</dt><dd>{escape_html(str(value))}</dd>"
        for label, value in labelled
    )
    limits = "".join(
        f"{newline}      <li>{escape_html(copy.get('mc_cost_lim_' + str(code), str(code)))}</li>"
        for code in record["limitations"]
    )
    lines = (
        '  <section class="panel" id="panel-cost-stress" aria-labelledby="cost-stress-h">',
        "    <header>",
        f'      <h2 id="cost-stress-h">{escape_html(copy["sec_mc_cost"])}</h2>',
        f'      <p class="note">{escape_html(copy["sec_mc_cost_note"])}</p>',
        "    </header>",
        f"    <dl>{items}",
        "    </dl>",
        f"    <h3>{escape_html(copy['mc_cost_limitations'])}</h3>",
        f"    <ul>{limits}",
        "    </ul>",
        "  </section>",
    )
    return newline + newline.join(lines) + newline


_UNIT_DIGITS = {
    "account_currency": 2,
    "percent_of_initial_capital": 2,
    "ratio": 2,
    "percent_of_kept_trades": 2,
    "kept_trades": 1,
    "account_currency_per_kept_trade": 2,
    "trade_slots": 1,
}


def _es_number(value: object, digits: int) -> str:
    """Spanish grouping (`1.234,56`); a missing value is the explicit word."""
    if isinstance(value, bool) or not isinstance(value, int | float):
        return MONTE_CARLO_DISTRIBUTION_COPY["mc_dist_unavailable"]
    text = f"{value:,.{digits}f}"
    return text.replace(",", "\u0000").replace(".", ",").replace("\u0000", ".")


def _distribution_cell(value: object, unit: str) -> str:
    text = _es_number(value, _UNIT_DIGITS[unit])
    if isinstance(value, int | float) and not isinstance(value, bool) and unit.startswith(
        "percent"
    ):
        text += " %"
    return text


def _metric_head(item: dict[str, object], currency: str | None, *, reference: bool) -> str:
    copy = MONTE_CARLO_DISTRIBUTION_COPY
    key = f"mc_dist_m_{item['name']}"
    if reference and item["unit"] == "percent_of_initial_capital":
        key += "_reference"
    label = copy[key]
    if str(item["unit"]).startswith("account_currency"):
        label += f" ({currency or copy['mc_dist_currency_unknown']})"
    return label


def _coverage_cell(item: dict[str, object]) -> str:
    copy = MONTE_CARLO_DISTRIBUTION_COPY
    text = f"{item['defined']} / {item['evaluated']}"
    reasons = item["unavailable_reasons"]
    if isinstance(reasons, dict) and reasons:
        text += " (" + ", ".join(
            f"{count} {copy.get('mc_dist_reason_' + str(reason), str(reason))}"
            for reason, count in reasons.items()
        ) + ")"
    return text


def _distribution_table(
    distribution: dict[str, object], currency: str | None, *, reference: bool
) -> list[str]:
    copy = MONTE_CARLO_DISTRIBUTION_COPY
    metrics = distribution["metrics"]
    assert isinstance(metrics, list)
    heads = "".join(
        f"<th scope=\"col\">{escape_html(_metric_head(item, currency, reference=reference))}"
        "</th>"
        for item in metrics
    )
    rows: list[tuple[str, list[str]]] = [
        (copy["mc_dist_row_original"], [
            _distribution_cell(item["original"], str(item["unit"])) for item in metrics
        ]),
    ]
    for index, level in enumerate(distribution["levels"]):  # type: ignore[arg-type]
        rows.append((f"{level} %", [
            _distribution_cell(item["quantiles"][index], str(item["unit"])) for item in metrics
        ]))
    rows.append((copy["mc_dist_row_worst"], [
        _distribution_cell(item["worst_observed"], str(item["unit"])) for item in metrics
    ]))
    rows.append((copy["mc_dist_row_coverage"], [_coverage_cell(item) for item in metrics]))
    body = "".join(
        f"<tr><th scope=\"row\" class=\"l\">{escape_html(label)}</th>"
        + "".join(f"<td>{escape_html(cell)}</td>" for cell in cells)
        + "</tr>"
        for label, cells in rows
    )
    return [
        '    <div class="scroll">',
        '      <table class="mc-distribution">',
        f'        <thead><tr><th scope="col" class="l">{escape_html(copy["mc_dist_level"])}'
        f"</th>{heads}</tr></thead>",
        f"        <tbody>{body}</tbody>",
        "      </table>",
        "    </div>",
    ]


def _policy_items(policy: dict[str, object] | None) -> str:
    copy = MONTE_CARLO_DISTRIBUTION_COPY
    if policy is None:
        return f"<dd>{escape_html(copy['mc_dist_policy_none'])}</dd>"
    items = []
    for name in ("max_drawdown_pct", "drawdown_percentile", "min_profit_p10_pct",
                 "ruin_enabled", "ruin_critical_loss_pct", "ruin_max_frequency_pct"):
        value = policy.get(name)
        if name == "ruin_enabled":
            text = copy["mc_dist_yes"] if value is True else copy["mc_dist_no"]
        elif value is None:
            text = copy["mc_dist_unavailable"]
        else:
            text = _es_number(value, 0 if name == "drawdown_percentile" else 2)
        items.append(f"<dt>{escape_html(copy['mc_dist_policy_' + name])}</dt>"
                     f"<dd>{escape_html(text)}</dd>")
    return "".join(items)


def _distribution_section(view: MonteCarloView) -> str:
    """Server-rendered, escaped T4.2 table and its frozen context.

    An older result shows "not recorded" -- nothing is recomputed on render.
    """
    copy = MONTE_CARLO_DISTRIBUTION_COPY
    newline = "\n"
    lines = [
        '  <section class="panel" id="panel-mc-distribution" aria-labelledby="mc-dist-h">',
        "    <header>",
        f'      <h2 id="mc-dist-h">{escape_html(copy["mc_dist_title"])}</h2>',
    ]
    distribution = view.distribution
    if distribution is None:
        lines += [
            f'      <p class="note">{escape_html(copy["mc_dist_not_recorded"])}</p>',
            "    </header>",
            "  </section>",
        ]
        return newline + newline.join(lines) + newline
    capital = distribution["capital"]
    amount = capital["amount"] if isinstance(capital, dict) else None
    currency = view.currency or copy["mc_dist_currency_unknown"]
    # Only a declared policy refuses every capital but the recorded opening deposit
    # (`robustness/input.py`); a legacy result may have used the configured reference.
    reference = view.risk_policy is None
    suffix = "_reference" if reference else ""
    context = (
        (copy["mc_dist_simulations"], str(view.n_simulations)),
        (copy["mc_dist_capital" + suffix], f"{_es_number(amount, 2)} {currency}"),
        (copy["mc_dist_ruin"], f"{_es_number(100.0 * view.risk_of_ruin, 2)} %"),
        (copy["mc_dist_prob_negative"], f"{_es_number(100.0 * view.prob_end_negative, 2)} %"),
    )
    lines += [
        f'      <p class="note">{escape_html(copy["mc_dist_note"])}</p>',
        f'      <p class="note">{escape_html(copy["mc_dist_basis_note" + suffix])}</p>',
        f'      <p class="note">{escape_html(copy["mc_dist_original_note"])}</p>',
        "    </header>",
        *_distribution_table(distribution, view.currency, reference=reference),
        f"    <h3>{escape_html(copy['mc_dist_context'])}</h3>",
        "    <dl>" + "".join(
            f"<dt>{escape_html(label)}</dt><dd>{escape_html(value)}</dd>"
            for label, value in context
        ) + "</dl>",
        f"    <h3>{escape_html(copy['mc_dist_policy'])}</h3>",
        f"    <dl>{_policy_items(view.risk_policy)}</dl>",
        "  </section>",
    ]
    return newline + newline.join(lines) + newline


def build_monte_carlo_payload(view: MonteCarloView, generated_at: datetime) -> dict[str, object]:
    payload = _monte_carlo_payload(view, generated_at)
    if view.cost_stress is not None:
        # Additive key: a page without a declared stress embeds the same payload.
        payload["cost_stress"] = view.cost_stress
    if view.distribution is not None:
        # Additive keys (T4.2): an older result embeds exactly its old payload.
        payload["distribution"] = view.distribution
        payload["risk_policy"] = view.risk_policy
        payload["currency"] = view.currency
    return payload


def _monte_carlo_payload(view: MonteCarloView, generated_at: datetime) -> dict[str, object]:
    return {
        "copy": _monte_carlo_copy(view),
        "generated_at": generated_at.isoformat(sep=" ", timespec="seconds"),
        "identity": _identity(view.identity),
        "criteria": _criteria(view.criteria),
        "n_simulations": view.n_simulations,
        "seed": view.seed,
        "methods": list(view.methods),
        "starting_balance": view.starting_balance,
        "ruin_threshold_pct": view.ruin_threshold_pct,
        "risk_of_ruin": view.risk_of_ruin,
        "prob_end_negative": view.prob_end_negative,
        "drawdown": _band(view.drawdown),
        "profit": _band(view.profit),
        "losing_streak": _band(view.losing_streak),
        "expectancy_low": view.expectancy_low,
        "expectancy_mid": view.expectancy_mid,
        "expectancy_high": view.expectancy_high,
        "expectancy_verdict": view.expectancy_verdict,
        "drawdown_verdict": view.drawdown_verdict,
    }


def render_monte_carlo_page(view: MonteCarloView, *, generated_at: datetime) -> str:
    assets = load_page_assets("montecarlo")
    document = _MONTE_CARLO.format(
        title=escape_html(" · ".join(
            part for part in (_label("mc_title"), view.identity.symbol,
                              view.identity.candidate_id) if part
        )),
        sec_drawdown=escape_html(_label("sec_mc_drawdown")),
        sec_drawdown_note=escape_html(str(_monte_carlo_copy(view)["sec_mc_drawdown_note"])),
        sec_profit=escape_html(_label("sec_mc_profit")),
        sec_profit_note=escape_html(_label("sec_mc_profit_note")),
        sec_streak=escape_html(_label("sec_mc_streak")),
        sec_streak_note=escape_html(_label("sec_mc_streak_note")),
        sec_expectancy=escape_html(_label("sec_mc_expectancy")),
        sec_expectancy_note=escape_html(_label("sec_mc_expectancy_note")),
        sec_criteria=escape_html(_label("sec_criteria")),
        sec_criteria_note=escape_html(_label("sec_criteria_note")),
        crit_note=escape_html(_label("crit_note")),
        crit_verdict_note=escape_html(_label("crit_verdict_note")),
        no_curve_note=escape_html(_label("mc_no_curve_note")),
        cost_stress_section=_cost_stress_section(view),
        distribution_section=_distribution_section(view),
        crumb_all=escape_html(_label("crumb_all_reports")),
        crumb_here=escape_html(_label("crumb_monte_carlo")),
        foot_candidate=escape_html(_label("foot_candidate")),
        foot_generated=escape_html(_label("foot_generated")),
        foot_note=escape_html(_label("foot_note")),
    )
    return inject_assets(
        document,
        css=assets.css,
        js=assets.js,
        payload=embed_json(build_monte_carlo_payload(view, generated_at)),
    )


# --------------------------------------------------------------------------
# skeletons
# --------------------------------------------------------------------------

_HEAD = """<!doctype html>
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

  <section class="panel" id="panel-criteria" aria-labelledby="criteria-h">
    <header>
      <h2 id="criteria-h">{sec_criteria}</h2>
      <p class="note">{sec_criteria_note}</p>
    </header>
    <div class="scroll nocap"><table id="tbl-criteria"></table></div>
    <p class="note tight">{crit_note}</p>
    <p class="note tight">{crit_verdict_note}</p>
  </section>
"""

_FOOT = """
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

_WALK_FORWARD = _HEAD + """
  <section class="panel" id="panel-timeline" aria-labelledby="timeline-h">
    <header>
      <h2 id="timeline-h">{sec_timeline}</h2>
      <p class="note">{sec_timeline_note}</p>
    </header>
    <figure><div class="chart" id="c-timeline"></div></figure>
    <p class="absent" id="timeline-absent" hidden></p>
    <p class="note tight">{concentration_note}</p>
  </section>

  <section class="panel" id="panel-table" aria-labelledby="table-h">
    <header>
      <h2 id="table-h">{sec_table}</h2>
      <p class="note">{sec_table_note}</p>
    </header>
    <div class="scroll nocap"><table id="tbl-folds"></table></div>
  </section>
""" + _FOOT

_SENSITIVITY = _HEAD + """
  <section class="panel" id="panel-profile" aria-labelledby="profile-h"></section>
  <section class="panel" id="panel-curves" aria-labelledby="curves-h">
    <header>
      <h2 id="curves-h">{sec_curves}</h2>
      <p class="note">{sec_curves_note}</p>
    </header>
    <div class="grid2" id="curves"></div>
    <p class="absent" id="curves-absent" hidden></p>
    <p class="note tight">{degradation_note}</p>
  </section>

  <section class="panel" id="panel-table" aria-labelledby="table-h">
    <header>
      <h2 id="table-h">{sec_table}</h2>
      <p class="note">{sec_table_note}</p>
    </header>
    <div class="scroll nocap"><table id="tbl-points"></table></div>
  </section>
""" + _FOOT

_MONTE_CARLO = _HEAD + """
  <section class="panel" id="panel-drawdown" aria-labelledby="drawdown-h">
    <header>
      <h2 id="drawdown-h">{sec_drawdown}</h2>
      <p class="note">{sec_drawdown_note}</p>
    </header>
    <figure><div class="chart" id="c-drawdown"></div></figure>
    <p class="note tight" id="drawdown-verdict"></p>
  </section>

  <section class="panel" id="panel-expectancy" aria-labelledby="expectancy-h">
    <header>
      <h2 id="expectancy-h">{sec_expectancy}</h2>
      <p class="note">{sec_expectancy_note}</p>
    </header>
    <div class="verdict" id="exp-verdict">
      <header>
        <span class="flag"><span class="dot" id="exp-dot" aria-hidden="true"></span
        ><span id="exp-flag"></span></span>
        <h3 id="exp-headline"></h3>
      </header>
      <p class="note" id="exp-body"></p>
    </div>
    <figure><div class="chart" id="c-expectancy"></div></figure>
  </section>

  <div class="grid2">
    <section class="panel" id="panel-profit" aria-labelledby="profit-h">
      <header>
        <h2 id="profit-h">{sec_profit}</h2>
        <p class="note">{sec_profit_note}</p>
      </header>
      <figure><div class="chart" id="c-profit"></div></figure>
    </section>

    <section class="panel" id="panel-streak" aria-labelledby="streak-h">
      <header>
        <h2 id="streak-h">{sec_streak}</h2>
        <p class="note">{sec_streak_note}</p>
      </header>
      <figure><div class="chart" id="c-streak"></div></figure>
    </section>
  </div>

  <p class="note tight">{no_curve_note}</p>
{distribution_section}{cost_stress_section}""" + _FOOT
