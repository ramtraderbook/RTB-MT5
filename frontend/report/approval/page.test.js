/* The approved-for-demo page, EXECUTED.
 *
 * This is the page an operator reads before putting real money behind an
 * EA, so what it must never do is look complete while being partial. Two
 * of its branches decide exactly that and neither is verifiable by eye:
 *
 *   - a curve drawn from the out-of-sample alone looks IDENTICAL to one
 *     spanning both windows. The only thing telling them apart is a
 *     notice the page is responsible for putting there;
 *   - a gate that could not be re-read must say so, because an omitted
 *     panel reads as a strategy with nothing to say about that gate.
 *
 * The third is the tone rule: a candidate only reaches this page by
 * passing every gate, so an amber panel here means the EVIDENCE could not
 * be re-read, never that the strategy is weak.
 */

import { beforeEach, describe, expect, it } from "vitest";
import { readFileSync } from "node:fs";
import { join } from "node:path";

const REPORT = join(process.cwd(), "report");
const FORMAT_JS = readFileSync(join(REPORT, "shared", "format.js"), "utf-8");
const CHARTS_JS = readFileSync(join(REPORT, "shared", "charts.js"), "utf-8");
const CRITERIA_JS = readFileSync(join(REPORT, "shared", "criteria.js"), "utf-8");
const PAGE_JS = readFileSync(join(REPORT, "approval", "page.js"), "utf-8");

/* Copied from `html_approval._SKELETON`, copy placeholders emptied. Same
 * caveat the robustness fixture states: drift in an `id` the script
 * queries fails here with a null-node error, drift in anything else is
 * invisible. These are execution tests for control flow, not a contract
 * check on the emitted document. */
const SKELETON = `
  <div class="wrap">
    <nav class="crumbs"><a href="../index.html">volver</a></nav>
    <header class="masthead">
      <div class="eyebrow" id="page-eyebrow"></div>
      <h1 id="page-title"></h1>
      <p class="deck" id="page-deck"></p>
      <div class="idstrip" id="idstrip"></div>
    </header>
    <section class="panel verdict" id="outcome">
      <header>
        <span class="flag"><span class="dot" id="outcome-dot"></span
        ><span id="outcome-flag"></span></span>
        <h2 id="outcome-headline"></h2>
      </header>
      <p class="note" id="outcome-body"></p>
      <div class="kpis" id="kpis"></div>
    </section>
    <section class="panel" id="panel-curve">
      <figure><div class="chart" id="c-curve"></div></figure>
      <div class="legend" id="curve-legend"></div>
      <p class="absent" id="curve-absent" hidden></p>
    </section>
    <section class="panel" id="panel-metrics">
      <div class="scroll nocap"><table id="tbl-metrics"></table></div>
    </section>
    <section id="panel-significance"><p id="sig-headline"></p><div id="sig-facts"></div><p id="sig-caveat"></p></section>
    <section id="panel-search-cost"><p id="sc-headline"></p><div id="sc-facts"></div><p id="sc-caveat"></p></section>
    <section class="panel" id="panel-optimization">
      <div class="kpis" id="opt-kpis"></div>
      <p class="absent" id="opt-absent" hidden></p>
      <div class="scroll nocap"><table id="tbl-params"></table></div>
    </section>
    <section class="panel" id="panel-gates">
      <div id="gates"></div>
    </section>
    <p class="foot"><code id="f-candidate"></code><code id="f-generated"></code></p>
  </div>
  <script id="report-data" type="application/json"></script>
`;

const METRIC_FIELDS = [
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
];

const COPY = {
  sig_crosses_headline: "El intervalo cruza el punto de equilibrio",
  sig_unavailable_headline: "No se puede medir el error de muestreo",
  ap_evidence_unavailable: "No se pudo recuperar la evidencia OOS vinculada.",
  ap_search_pair_unavailable: "No están disponibles ambas cifras de confianza.",
  sc_undeflated: "Confianza con una sola mirada",
  sc_deflated: "Confianza descontando la búsqueda",
  ap_eyebrow: "APPROVED_FOR_DEMO",
  ap_title: "Estrategia aprobada para demo",
  ap_deck: "El expediente completo.",
  ap_flag: "Aprobada para demo",
  ap_headline: "pasó las tres etapas de robustez",
  ap_headline_partial: "aprobada, pero no todo su expediente se pudo releer",
  ap_body: "{passed} de {available} etapas se pudieron reconstruir.",
  ap_id_approved: "Aprobada el",
  ap_id_code: "SHA del código",
  id_symbol: "Símbolo",
  id_period: "Timeframe",
  id_campaign: "Campaña",
  id_candidate: "Candidato",
  ap_m_oos_net: "Neto out-of-sample",
  ap_m_oos_net_sub: "sobre la ventana reservada",
  ap_m_oos_pf: "Factor de ganancia OOS",
  ap_m_oos_pf_sub: "bruto / bruto",
  ap_m_oos_rr: "RR/DD out-of-sample",
  ap_m_oos_rr_sub: "retorno sobre drawdown",
  ap_m_oos_trades: "Operaciones OOS",
  ap_m_oos_trades_sub: "cerradas",
  ap_m_gates: "Gates releídos",
  ap_m_gates_sub: "coinciden con lo grabado",
  ap_m_window: "OOS desde",
  ap_m_window_sub: "la ventana reservada",
  ap_series_is: "In-sample",
  ap_series_oos: "Out-of-sample",
  ap_axis_balance: "Balance",
  ap_curve_absent: "No hay deals para dibujar ninguna ventana.",
  ap_is_absent_schema_predates_025: "Falta la mitad IN-SAMPLE: base anterior a la migración 025.",
  ap_is_absent_not_recorded: "Falta la mitad IN-SAMPLE: no hay fila en candidate_backtests.",
  ap_is_absent_no_deals: "Falta la mitad IN-SAMPLE: los deals ya no están.",
  ap_oos_unmeasured: "La ventana out-of-sample dibuja su curva pero no sus métricas.",
  ap_oos_absent: "Falta la ventana out-of-sample entera.",
  ap_col_metric: "Métrica",
  ap_opt_absent: "Sin pasada de optimización aprobada.",
  ap_m_points: "Puntos medidos",
  ap_m_points_sub: "la grilla completa",
  ap_m_profitable: "En positivo",
  ap_m_profitable_sub: "neto > 0",
  ap_m_best: "Mejor puntaje",
  ap_m_best_sub: "el punto elegido",
  ap_m_median: "Puntaje mediano",
  ap_m_median_sub: "el vecindario",
  ap_col_param: "Parámetro",
  ap_col_value: "Valor elegido",
  "ap_gate_walk-forward": "Walk-forward",
  ap_gate_sensitivity: "Sensibilidad",
  "ap_gate_monte-carlo": "Monte Carlo",
  ap_gate_unavailable: "No se pudo releer esta etapa.",
  ap_gate_passed: "cumple · {passed} de {judged}",
  ap_gate_failed: "no cumple · {passed} de {judged}",
  crit_col_name: "Criterio",
  crit_col_measured: "Medido",
  crit_col_threshold: "Umbral",
  crit_col_margin: "Margen",
  crit_col_share: "Sobre el umbral",
  crit_no_threshold: "el gate no lo evalúa",
  crit_passed: "cumple",
  crit_failed: "no cumple",
  crit_unknown: "sin veredicto",
  chart_empty_bucket: "sin operaciones",
  range_arrow: "→",
};
METRIC_FIELDS.forEach((field) => {
  COPY["ap_f_" + field] = field;
});

function metrics(overrides = {}) {
  const base = {};
  METRIC_FIELDS.forEach((field) => {
    base[field] = 1.0;
  });
  return { ...base, net_profit: 3038.87, profit_factor: 1.87, trade_count: 75, ...overrides };
}

function window_(label, count = 4) {
  const points = [];
  for (let i = 0; i < count; i += 1) {
    points.push([`2021-0${i + 1}-01T00:00:00+00:00`, 10000 + i * 100]);
  }
  return { label, points, metrics: metrics() };
}

function criterion(overrides = {}) {
  return {
    key: "crit_col_name",
    measured: 0.8,
    threshold: 0.6,
    direction: "at_least",
    unit: "fraction",
    digits: 2,
    margin: 0.2,
    margin_share: 0.33,
    passed: true,
    ...overrides,
  };
}

function gate(key, overrides = {}) {
  return {
    key,
    available: true,
    passed: true,
    criteria: [criterion()],
    unavailable_reason: null,
    ...overrides,
  };
}

function payload(overrides = {}) {
  return {
    copy: COPY,
    generated_at: "2026-08-05 12:00:00",
    identity: {
      symbol: "XAUUSD",
      period: "H4",
      campaign_id: "camp-001",
      candidate_id: "cand-001",
      design_id: null,
      stage: "approved-for-demo",
      in_sample_from: "2020-01-01T00:00:00Z",
      in_sample_to: "2021-01-01T00:00:00Z",
      out_of_sample_from: "2021-06-01T00:00:00Z",
      out_of_sample_to: "2022-01-01T00:00:00Z",
    },
    approved_at: "2026-08-05T11:03:07+00:00",
    code_sha256: "04c199b29fffd18a0000",
    metric_fields: METRIC_FIELDS,
    in_sample: window_("in-sample"),
    out_of_sample: window_("out-of-sample"),
    in_sample_absent_reason: null,
    out_of_sample_measured: true,
    optimization: {
      available: true,
      point_count: 9,
      profitable_count: 9,
      best_score: 2.615,
      median_score: 1.5004,
      selected_params: { period: 14, tp: 7 },
      unavailable_reason: null,
    },
    gates: [gate("walk-forward"), gate("sensitivity"), gate("monte-carlo")],
    gates_passed: 3,
    gates_available: 3,
    ...overrides,
  };
}

function render(data) {
  document.body.innerHTML = SKELETON;
  document.getElementById("report-data").textContent = JSON.stringify(data);
  // eslint-disable-next-line no-new-func
  new Function(`${FORMAT_JS}\n${CHARTS_JS}\n${CRITERIA_JS}\n${PAGE_JS}`)();
}

const gateBlocks = () =>
  [...document.querySelectorAll("#gates .blockhead")].map((node) => [
    node.querySelector("h3").textContent,
    node.querySelector("p").textContent,
  ]);

describe("the approved-for-demo page", () => {
  it("renders OOS significance without turning it into an approval gate", () => {
    render(payload({significance: {
      measurable: true, verdict: "crosses", trade_count: 38, win_count: 10,
      observed_win_rate_percent: 26.3158, breakeven_win_rate_percent: 25.0448,
      confidence_low_percent: 12.3150, confidence_high_percent: 40.3166,
      margin_in_standard_errors: 0.17793,
    }}));
    expect(document.getElementById("sig-headline").textContent).toContain("cruza");
    expect(document.getElementById("sig-facts").textContent).toContain("26,32");
    expect(document.getElementById("sig-facts").textContent).toContain("12,32");
    expect(document.getElementById("outcome-flag").textContent).toBe(COPY.ap_flag);
  });

  it("names unavailable evidence rather than borrowing gross summary statistics", () => {
    render(payload());
    expect(document.getElementById("sig-headline").textContent).toContain("No se puede");
    expect(document.getElementById("sig-facts").textContent).toBe("");
  });

  it.each(["undeflated_confidence", "deflated_confidence"])(
    "shows both confidence figures or neither when %s is absent", (missing) => {
      const cost = {undeflated_confidence: 0.569392, deflated_confidence: 0.244884,
        verdict: "below", trial_count: 3, approximate: true};
      render(payload({search_cost: cost}));
      expect(document.getElementById("sc-facts").textContent).toContain("56,94");
      expect(document.getElementById("sc-facts").textContent).toContain("24,49");
      render(payload({search_cost: {...cost, [missing]: null}}));
      expect(document.getElementById("sc-facts").textContent).toBe("");
      expect(document.getElementById("sc-headline").textContent).toContain("ambas cifras");
    },
  );
  beforeEach(() => {
    document.body.innerHTML = "";
  });

  it("actually DRAWS the curve, with finite coordinates", () => {
    /* THE DEFECT THIS CAUGHT, reported by the operator from a real page.
     *
     * The payload carries each point's time as an ISO STRING and the
     * chart's x-scale is arithmetic — `(t - t0) / (t1 - t0)` on two
     * strings is NaN. Every path command came out `MNaN 257.3`, so the
     * figure rendered its grid, its five axis labels and NO LINE.
     *
     * The old assertion here was `#c-curve svg` having length 1. It did.
     * An SVG existed, was the right size, and was empty — the same
     * mistake `naming-a-symbol-is-not-running-it` records one level up:
     * producing the element is not drawing the thing. What has to be
     * asserted is the geometry.
     */
    render(payload());
    const paths = [...document.querySelectorAll("#c-curve svg path")];
    expect(paths.length).toBeGreaterThan(0);
    for (const path of paths) {
      const d = path.getAttribute("d") || "";
      expect(d).not.toContain("NaN");
      expect(d.length).toBeGreaterThan(10);
    }
    // One command per point, per series — a path that silently dropped
    // points would still be NaN-free.
    const commands = (paths[0].getAttribute("d").match(/[ML]/g) || []).length;
    expect(commands).toBe(payload().in_sample.points.length);
  });

  it("gives two series a legend, and one series none", () => {
    /* Identity never rests on colour alone. And this figure's whole point
     * is seeing WHERE the in-sample half ends and the reserved window
     * begins, which a reader cannot do if both strokes are unnamed. */
    render(payload());
    expect(
      [...document.querySelectorAll("#curve-legend span")].map((n) => n.textContent),
    ).toEqual(["In-sample", "Out-of-sample"]);

    render(payload({ in_sample: null, in_sample_absent_reason: "not_recorded" }));
    expect(document.querySelectorAll("#curve-legend span")).toHaveLength(0);
  });

  it("renders end to end without throwing", () => {
    render(payload());
    expect(document.getElementById("page-title").textContent).toBe(
      "Estrategia aprobada para demo",
    );
    expect(document.querySelectorAll("#c-curve svg")).toHaveLength(1);
    expect(document.querySelectorAll("#tbl-metrics tbody tr")).toHaveLength(
      METRIC_FIELDS.length,
    );
  });

  it("draws one curve column per window that exists", () => {
    render(payload());
    // Metric column per window, plus the label column.
    expect(document.querySelectorAll("#tbl-metrics thead th")).toHaveLength(3);
  });

  it("NAMES the missing in-sample half instead of drawing a half curve", () => {
    /* THE ONE THAT MATTERS MOST. An out-of-sample-only curve looks
     * exactly like a complete one; the notice is the only thing telling
     * a reader which they are looking at. */
    render(
      payload({ in_sample: null, in_sample_absent_reason: "schema_predates_025" }),
    );
    const notice = document.getElementById("curve-absent");
    expect(notice.hidden).toBe(false);
    expect(notice.textContent).toContain("migración 025");
    // and the curve is still drawn from the half that does exist
    expect(document.querySelectorAll("#c-curve svg")).toHaveLength(1);
    expect(document.querySelectorAll("#tbl-metrics thead th")).toHaveLength(2);
  });

  it("distinguishes the three reasons the in-sample half can be missing", () => {
    /* "I could not look" and "there is nothing there" are different
     * statements, and a single message would collapse them. */
    const seen = new Set();
    for (const reason of ["schema_predates_025", "not_recorded", "no_deals"]) {
      render(payload({ in_sample: null, in_sample_absent_reason: reason }));
      seen.add(document.getElementById("curve-absent").textContent);
    }
    expect(seen.size).toBe(3);
  });

  it("declares an absent curve rather than drawing an empty axis", () => {
    render(payload({ in_sample: null, out_of_sample: null }));
    const notice = document.getElementById("curve-absent");
    expect(notice.hidden).toBe(false);
    expect(notice.textContent).toBe("No hay deals para dibujar ninguna ventana.");
    expect(document.querySelectorAll("#c-curve svg")).toHaveLength(0);
  });

  it("names an out-of-sample half whose numbers could not be computed", () => {
    /* THE CURVE CAN DRAW WHILE THE TABLE CANNOT. `summarize_performance`
     * refuses a degenerate series and the window keeps its points, so the
     * page showed four dashed KPIs under a green panel with nothing said.
     * The half the whole approval rests on is the last one allowed to go
     * missing quietly. */
    render(
      payload({
        out_of_sample: { ...window_("out-of-sample"), metrics: null },
        out_of_sample_measured: false,
      }),
    );
    const notice = document.getElementById("curve-absent");
    expect(notice.hidden).toBe(false);
    expect(notice.textContent).toContain("out-of-sample");
    expect(document.getElementById("outcome").className).toContain("warn");
  });

  it("states BOTH absences when both halves are compromised at once", () => {
    /* THE DEFECT THIS CAUGHT. The two notices were an `if / else if`
     * writing one element, so a candidate approved before migration 025
     * whose out-of-sample summary was ALSO refused named the in-sample
     * absence and said nothing at all about the window the approval
     * actually rests on. They are independent facts and this pair is
     * reachable — `test_the_window_keeps_its_curve_when_the_summary_is_
     * refused` builds exactly it. */
    render(
      payload({
        in_sample: null,
        in_sample_absent_reason: "not_recorded",
        out_of_sample: { ...window_("out-of-sample"), metrics: null },
        out_of_sample_measured: false,
      }),
    );
    const notice = document.getElementById("curve-absent").textContent;
    expect(notice).toContain("IN-SAMPLE");
    expect(notice).toContain("out-of-sample");
  });

  it("says something different when that half is missing entirely", () => {
    /* An absent window and an unmeasurable one are different facts, and
     * the unmeasured message asserts the curve IS drawn -- which would be
     * a false statement about the evidence for a window with no points. */
    render(payload({ out_of_sample: null, out_of_sample_measured: false }));
    const absent = document.getElementById("curve-absent").textContent;

    render(
      payload({
        out_of_sample: { ...window_("out-of-sample"), metrics: null },
        out_of_sample_measured: false,
      }),
    );
    expect(document.getElementById("curve-absent").textContent).not.toBe(absent);
  });

  it("keeps the tone on the GATES, not on the profit", () => {
    /* A candidate reaches this page only by passing every gate, so amber
     * here means a gate could not be RE-READ. A losing out-of-sample with
     * three readable gates is still a green panel -- the page reports the
     * evidence, it does not re-judge the strategy.
     *
     * The second half caught a real defect: `gates_passed ===
     * gates_available` is 2 === 2 when one of three gates is unreadable,
     * so the panel went green over an expediente with a hole in it. The
     * comparison has to be against the TOTAL. */
    render(
      payload({
        out_of_sample: { ...window_("out-of-sample"), metrics: metrics({ net_profit: -900 }) },
      }),
    );
    expect(document.getElementById("outcome").className).toContain("good");

    render(
      payload({
        gates: [gate("walk-forward"), gate("sensitivity", { available: false, passed: null, criteria: [] }), gate("monte-carlo")],
        gates_passed: 2,
        gates_available: 2,
      }),
    );
    expect(document.getElementById("outcome").className).toContain("warn");
  });

  it("says why a gate could not be re-read instead of omitting it", () => {
    /* An omitted panel reads as a strategy with nothing to say about
     * that gate. */
    render(
      payload({
        gates: [
          gate("walk-forward"),
          gate("sensitivity", { available: false, passed: null, criteria: [] }),
          gate("monte-carlo"),
        ],
        gates_passed: 2,
        gates_available: 2,
      }),
    );
    const blocks = gateBlocks();
    expect(blocks).toHaveLength(3);
    expect(blocks[1][0]).toBe("Sensibilidad");
    expect(blocks[1][1]).toBe("No se pudo releer esta etapa.");
    // ...and it draws no criteria table for it
    expect(document.querySelectorAll("#gates table")).toHaveLength(2);
  });

  it("states the median and the count beside the winning point", () => {
    /* A best point is a maximum over N draws and rises with N alone. The
     * grid page already reports this pair; a summary showing only the
     * winner would be the one surface in this program that does not. */
    render(payload());
    const kpis = document.getElementById("opt-kpis").textContent;
    expect(kpis).toContain("2,6150");
    expect(kpis).toContain("1,5004");
    expect(kpis).toContain("9");
  });

  it("declares an absent optimization rather than an empty block", () => {
    render(
      payload({
        optimization: { available: false, unavailable_reason: "no_optimization_row" },
      }),
    );
    expect(document.getElementById("opt-absent").hidden).toBe(false);
    expect(document.querySelectorAll("#tbl-params tbody tr")).toHaveLength(0);
  });

  it("lists the selected parameters in a stable order", () => {
    /* Sorted, so two runs of the same grid produce the same page. */
    render(payload());
    const names = [...document.querySelectorAll("#tbl-params tbody tr")].map(
      (row) => row.children[0].textContent,
    );
    expect(names).toEqual(["period", "tp"]);
  });

  it("never renders a missing copy key or an unsubstituted placeholder", () => {
    render(payload());
    const text = document.querySelector(".wrap").textContent;
    expect(text).not.toMatch(/\?[a-z][a-z0-9_]{3,}/);
    expect(text).not.toMatch(/\{[a-z_]+\}/);
  });
});
