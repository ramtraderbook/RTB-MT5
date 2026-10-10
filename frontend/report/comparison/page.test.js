/* The comparison page, EXECUTED.
 *
 * `frontend/report/index/page.test.js` records why this file exists at
 * all, and the lesson generalises: a source-text assertion that the page
 * "contains the string X" passes for a page that throws on line one.
 * NAMING A SYMBOL IS NOT RUNNING IT.
 *
 * This page is worth executing more than most, because its whole claim
 * is a rule that lives in the rendering: a delta is coloured by its
 * metric's DECLARED DIRECTION, not by its sign. That rule is one
 * `deltaTone()` away from silently inverting, and a page which paints a
 * deepened drawdown green would still render perfectly.
 *
 * It draws charts, so `charts.js` is loaded too. jsdom has no layout, so
 * the SVG comes out with zero measured size -- which is fine here: every
 * geometry read in that kit happens inside a pointer handler, and
 * nothing in this test moves a pointer. */

import { readFileSync } from "node:fs";
import { join } from "node:path";
import { beforeEach, describe, expect, it } from "vitest";

/* Resolved from the Vitest root (`frontend/`), NOT from
 * `import.meta.url`: under the jsdom environment that is not a `file:`
 * URL and `fileURLToPath` refuses it. */
const REPORT = join(process.cwd(), "report");
const FORMAT_JS = readFileSync(join(REPORT, "shared", "format.js"), "utf-8");
const CHARTS_JS = readFileSync(join(REPORT, "shared", "charts.js"), "utf-8");
const PAGE_JS = readFileSync(join(REPORT, "comparison", "page.js"), "utf-8");

/* The ids `rtb.reporting.html_comparison._SKELETON` actually emits. A
 * literal rather than something parsed out of the Python: if the two
 * drift this fails loudly with a null-node error, which is the right
 * outcome -- the page would be equally broken in a browser. */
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
    <section class="panel" id="panel-table">
      <div class="scroll nocap"><table id="tbl-metrics"></table></div>
      <p class="note tight" id="table-legend"></p>
    </section>
    <section class="panel" id="panel-curves">
      <figure><div class="chart" id="c-curves"></div></figure>
      <div class="legend" id="curves-legend"></div>
    </section>
    <section class="panel" id="panel-edge">
      <div class="grid2" id="edge"></div>
      <p class="note tight" id="edge-note"></p>
    </section>
    <section class="panel" id="panel-dist">
      <header><h2 id="dist-h">Distribución por operación</h2></header>
          <div class="grid2" id="dist"></div>
    </section>
    <section class="panel" id="panel-costs">
      <p class="note tight" id="costs-assumption"></p>
      <div class="scroll nocap"><table id="tbl-costs"></table></div>
    </section>
    <p class="foot"><code id="f-candidate"></code><code id="f-generated"></code></p>
  </div>
  <script id="report-data" type="application/json"></script>
`;

/* Only the keys this page reads. A missing key surfaces as a visible
 * `?key`, which one of the tests below asserts never happens -- so this
 * object doubles as the list of copy the page depends on. */
const COPY = {
  cmp_title: "Original contra optimizada",
  cmp_eyebrow: "Comparación",
  cmp_deck: "Dos backtests completos.",
  cmp_flag: "Sin veredicto",
  cmp_headline: "Las dos mediciones",
  cmp_body: "No se declara ganadora.",
  cmp_id_base: "Base",
  cmp_id_variant: "Variante",
  cmp_id_account: "Cuenta",
  cmp_col_metric: "Métrica",
  cmp_col_delta: "Diferencia",
  cmp_col_relative: "Sobre la base",
  cmp_col_account: "Sobre la cuenta",
  cmp_direction_note: "El color sigue la dirección.",
  cmp_relative_note: "Una diferencia sin tamaño no se lee.",
  cmp_absent_curve: "Sin curva.",
  cmp_source_base: "ver informe de la base",
  cmp_source_variant: "ver informe de la variante",
  id_symbol: "Símbolo",
  id_period: "Timeframe",
  id_campaign: "Campaña",
  id_candidate: "Candidato",
  m_net_profit: "Beneficio neto",
  m_max_dd: "Drawdown máximo",
  m_return_dd: "Retorno / drawdown",
  m_stagnation: "Estancamiento",
  m_trades: "Operaciones",
  m_first_trade: "Primera operación",
  sig_flag_crosses: "Ventaja indistinguible de cero",
  sig_flag_above: "Ventaja fuera del intervalo",
  sig_flag_below: "Pérdida fuera del intervalo",
  sig_flag_unavailable: "Ventaja no medible",
  sig_payoff: "Ratio de pago",
  sig_payoff_sub: "media neta",
  sig_breakeven: "Aciertos para empatar",
  sig_breakeven_sub: "que exige ese ratio",
  sig_observed: "Aciertos observados",
  sig_observed_sub: "{wins} de {total} operaciones",
  sig_margin: "Margen",
  sig_margin_sub: "puntos porcentuales",
  sig_error: "Error estándar",
  sig_error_sub: "raíz de p(1-p)/n",
  sig_margin_errors: "Margen en errores estándar",
  sig_margin_errors_sub: "cuántos errores",
  sig_interval: "Intervalo de confianza 95 %",
  sig_interval_sub: "de {low} a {high}",
  sig_crosses_body: "El intervalo contiene el {breakeven}.",
  sig_above_body: "El intervalo queda por encima del {breakeven}.",
  sig_below_body: "El intervalo queda por DEBAJO del {breakeven} necesario para empatar.",
  sig_unavailable_headline: "No medible",
  sig_unavailable_body: "Hace falta una ganadora y una perdedora.",
  sig_approximation_thin: "Aproximación grosera.",
  sig_independence_note: "Las operaciones no son independientes.",
  hist_caption: "resultado neto por operación",
      range_join: "a",
      trade_one: "operación",
      trade_many: "operaciones",
  cost_assumption_none: "Sin costo declarado.",
  cost_assumption: "{slippage} pips, pip {pip}, comisión {commission}, spread {spread}",
  cost_base_note: "Ambas columnas sobre neto.",
  cost_col_metric: "Métrica",
  cost_col_reported: "Reportado",
  cost_col_adjusted: "Ajustado",
  cost_m_net: "Beneficio neto",
  cost_m_expectancy: "Expectativa",
  cost_m_profit_factor: "Factor de beneficio",
  cost_m_win_rate: "Aciertos",
  cost_m_payoff: "Ratio de pago",
  cost_m_breakeven: "Aciertos para empatar",
  cost_m_total: "Costo total",
  cost_m_per_trade: "Costo por operación",
  cost_m_flipped: "Ganadoras que pasan a perdedoras",
  cost_unchargeable_headline: "A {count} operación(es) no se les pudo cobrar el costo",
  cost_unchargeable_body: "La columna ajustada es un piso, no una estimación.",
};

function significance(overrides = {}) {
  return {
    trade_count: 130,
    win_count: 87,
    observed_win_rate_percent: 66.92,
    payoff_ratio: 0.598,
    breakeven_win_rate_percent: 62.58,
    margin_percentage_points: 4.34,
    standard_error_percentage_points: 4.13,
    margin_in_standard_errors: 1.05,
    confidence_low_percent: 58.8,
    confidence_high_percent: 75.0,
    confidence_level_percent: 95.0,
    normal_approximation_adequate: true,
    crosses_breakeven: true, verdict: "crosses",
    measurable: true,
    ...overrides,
  };
}

function row(field, key, unit, direction, base, variant, improved, digits = 2) {
  const delta = base === null || variant === null ? null : variant - base;
  return {
    key,
    field,
    direction,
    unit,
    digits,
    base,
    variant,
    base_text: unit === "timestamp" ? "2017-10-18 00:04" : null,
    variant_text: unit === "timestamp" ? "2017-10-18 00:04" : null,
    delta,
    relative_to_base_percent: 10.0,
    relative_to_account_percent: 0.09,
    improved,
  };
}

function payload(overrides = {}) {
  return {
    copy: COPY,
    generated_at: "2026-08-04 12:00:00",
    base_page_url: "base-backtest-1.html",
    variant_page_url: "optimizada-backtest-1.html",
    identity: {
      symbol: "EURUSD",
      period: "D1",
      campaign_id: null,
      candidate_id: "cand-001",
      design_id: null,
      stage: "comparison",
      window_from: null,
      window_to: null,
      currency: "USD",
    },
    base_label: "Base",
    variant_label: "Optimizada",
    account_reference: 100000.0,
    rows: [
      row("net_profit", "m_net_profit", "currency", "higher", 62.85, 155.3, true),
      /* LOWER IS BETTER AND THE VALUE ROSE: the delta is positive and
       * `improved` is false. The single most important row in this
       * fixture -- a page that colours by sign paints this green. */
      row("max_drawdown", "m_max_dd", "currency", "lower", 215.1, 280.35, false),
      row("return_to_max_drawdown", "m_return_dd", "ratio", "higher", 0.22, 0.72, true, 3),
      row("max_stagnation_days", "m_stagnation", "days", "lower", 1092, 1770, false, 1),
      row("trade_count", "m_trades", "count", "neutral", 126, 130, null, 0),
      row("first_trade_at", "m_first_trade", "timestamp", "neutral", null, null, null, 0),
    ],
    significance: { base: significance(), variant: significance() },
    histograms: {
      base: [{ lo: -10, hi: 0, n: 3 }, { lo: 0, hi: 10, n: 5 }],
      variant: [{ lo: -10, hi: 0, n: 2 }, { lo: 0, hi: 10, n: 6 }],
    },
    curves: {
      base: [
        { t: "2020-01-01T00:00:00", v: 100000 },
        { t: "2021-01-01T00:00:00", v: 100050 },
      ],
      variant: [
        { t: "2020-01-01T00:00:00", v: 100000 },
        { t: "2021-01-01T00:00:00", v: 100150 },
      ],
    },
    costs: null,
    ...overrides,
  };
}

function render(data) {
  document.body.innerHTML = SKELETON;
  document.getElementById("report-data").textContent = JSON.stringify(data);
  // eslint-disable-next-line no-new-func
  new Function(`${FORMAT_JS}\n${CHARTS_JS}\n${PAGE_JS}`)();
}

function metricRows() {
  return [...document.querySelectorAll("#tbl-metrics tbody tr")];
}

describe("the comparison page", () => {
  beforeEach(() => {
    document.body.innerHTML = "";
  });

  it("renders every row of the paired metric table", () => {
    render(payload());
    expect(metricRows()).toHaveLength(6);
    expect(document.getElementById("page-title").textContent).toBe(
      "Original contra optimizada"
    );
  });

  it("colours a delta by its metric's direction, not by its sign", () => {
    render(payload());
    const [net, drawdown] = metricRows();
    const netDelta = net.children[3];
    const drawdownDelta = drawdown.children[3];

    // Both deltas are POSITIVE numbers.
    expect(netDelta.textContent.startsWith("+")).toBe(true);
    expect(drawdownDelta.textContent.startsWith("+")).toBe(true);
    // And they carry OPPOSITE tones, because drawdown is lower-is-better.
    expect(netDelta.className).toContain("pos");
    expect(drawdownDelta.className).toContain("neg");
  });

  it("shows a numeric count difference without judging whether more trades is better", () => {
    render(payload());
    const trades = metricRows()[4];
    expect(trades.children[1].textContent).toBe("126");
    expect(trades.children[2].textContent).toBe("130");
    expect(trades.children[3].textContent).toBe("+4");
    expect(trades.children[3].className.trim()).toBe("ink");
  });

  it("renders a timestamp row as text with no delta", () => {
    render(payload());
    const stamp = metricRows()[5];
    expect(stamp.children[1].textContent).toBe("2017-10-18 00:04");
    expect(stamp.children[3].textContent).toBe("—");
  });

  it("names both series in the curve legend", () => {
    render(payload());
    const legend = document.getElementById("curves-legend");
    expect(legend.textContent).toContain("Base");
    expect(legend.textContent).toContain("Optimizada");
    // Identity is never colour alone: the base swatch is a dashed rule.
    expect(legend.querySelector(".sw.dash")).not.toBeNull();
  });

  it("exposes both balance series in one ordered keyboard disclosure", () => {
      render(payload());
      const disclosure = document.querySelector("#c-curves details");
      expect(disclosure.querySelectorAll("summary")).toHaveLength(1);
      expect(disclosure.textContent).toContain("Base · 2021-01-01");
      expect(disclosure.textContent).toContain("Optimizada · 2021-01-01");
      expect(disclosure.textContent).toContain("100.150,00");
    });

    it("offers each histogram's values through one keyboard disclosure", () => {
      render(payload());
      const disclosures = document.querySelectorAll("#dist details");
      expect(disclosures).toHaveLength(2);
      expect(disclosures[0].querySelector("summary").textContent).toBe(
        "Base · Distribución por operación"
      );
      expect(disclosures[1].querySelector("summary").textContent).toBe(
        "Optimizada · Distribución por operación"
      );
      expect(disclosures[0].textContent).toContain("-10,00 a 0,00");
      expect(disclosures[1].textContent).toContain("6 operaciones");

    });

    it("links to both source reports", () => {
    render(payload());
    const links = [...document.querySelectorAll("#idstrip a")].map((a) =>
      a.getAttribute("href")
    );
    expect(links).toEqual(["base-backtest-1.html", "optimizada-backtest-1.html"]);
  });

  it("draws one sampling-error card per side", () => {
    render(payload());
    const cards = document.querySelectorAll("#edge .panel-inset");
    expect(cards).toHaveLength(2);
    expect(cards[0].textContent).toContain("Base");
    expect(cards[1].textContent).toContain("Optimizada");
  });

  it("declares an unmeasurable edge instead of drawing empty facts", () => {
    render(
      payload({
        significance: {
          base: significance({ measurable: false, crosses_breakeven: null, verdict: null }),
          variant: significance(),
        },
      })
    );
    const cards = document.querySelectorAll("#edge .panel-inset");
    expect(cards[0].querySelector(".absent")).not.toBeNull();
    expect(cards[0].querySelectorAll(".fact")).toHaveLength(0);
    expect(cards[1].querySelectorAll(".fact").length).toBeGreaterThan(0);
  });

  it("hides the cost panel when no cost was declared", () => {
    render(payload());
    expect(document.getElementById("panel-costs").hidden).toBe(true);
  });

  it("shows reported and adjusted side by side when a cost was declared", () => {
    render(
      payload({
        costs: {
          model: {
            slippage_pips_per_side: 0.5,
            pip_value_per_lot: 10,
            commission_per_lot_per_order: 2.5,
            declared_spread_pips: 0.5,
            is_free: false,
          },
          base: costSide(62.85, 23.85),
          variant: costSide(155.3, 115.2),
        },
      })
    );
    expect(document.getElementById("panel-costs").hidden).toBe(false);
    const header = [...document.querySelectorAll("#tbl-costs thead th")].map(
      (th) => th.textContent
    );
    // One REPORTED column and one ADJUSTED column for each side: the
    // adjusted figure never replaces the reported one.
    expect(header.filter((text) => text.includes("Reportado"))).toHaveLength(2);
    expect(header.filter((text) => text.includes("Ajustado"))).toHaveLength(2);
  });

  it("warns, per side, when a row could not be charged", () => {
    /* An uncharged row makes the adjusted column a FLOOR, and the
     * failure points the flattering way: it moves adjusted toward
     * reported, which reads as "costs make little difference". On the
     * one page whose job is telling two runs apart, a shortfall on one
     * side and not the other has to be visible. */
    const base = costSide(62.85, 23.85);
    base.trades_with_unchargeable_volume = 4;
    base.has_unchargeable_volume = true;
    render(
      payload({
        costs: {
          model: {
            slippage_pips_per_side: 0.5,
            pip_value_per_lot: 10,
            commission_per_lot_per_order: 2.5,
            declared_spread_pips: 0.5,
            is_free: false,
          },
          base,
          variant: costSide(155.3, 115.2),
        },
      })
    );
    const warnings = [...document.querySelectorAll("#panel-costs .unchargeable")];
    expect(warnings).toHaveLength(1);
    expect(warnings[0].textContent).toContain("Base");
    expect(warnings[0].textContent).toContain("4");
    expect(warnings[0].textContent).not.toContain("Optimizada");
  });

  it("stays silent when every row was charged", () => {
    /* The check always runs, so an absent warning cannot be read as a
     * check that did not happen -- and a standing zero would be noise on
     * every healthy report, which is all of them. */
    render(
      payload({
        costs: {
          model: {
            slippage_pips_per_side: 0.5,
            pip_value_per_lot: 10,
            commission_per_lot_per_order: 2.5,
            declared_spread_pips: 0.5,
            is_free: false,
          },
          base: costSide(62.85, 23.85),
          variant: costSide(155.3, 115.2),
        },
      })
    );
    expect(document.querySelectorAll("#panel-costs .unchargeable")).toHaveLength(0);
  });

  it("never renders a missing copy key or an unsubstituted placeholder", () => {
    render(payload());
    const text = document.querySelector(".wrap").textContent;
    expect(text).not.toMatch(/\?[a-z][a-z_]{3,}/);
    expect(text).not.toMatch(/\{[a-z_]+\}/);
  });

  it("declares an absent curve rather than drawing an empty chart", () => {
    render(payload({ curves: { base: [], variant: [] } }));
    expect(document.getElementById("curves-legend").textContent).toBe("Sin curva.");
    expect(document.getElementById("c-curves").textContent).toBe("");
  });

  it("states a significant LOSS as such, not as beating breakeven", () => {
    /* The comparison page had the same two-sentence collapse as the
     * backtest page: `crosses_breakeven` chose the body, and the
     * not-crossing body named only the favourable side. */
    render(
      payload({
        significance: {
          base: significance({
            crosses_breakeven: false,
            verdict: "below",
            margin_percentage_points: -2.85,
            breakeven_win_rate_percent: 29.38,
            confidence_low_percent: 24.6,
            confidence_high_percent: 28.5,
          }),
          variant: significance({ crosses_breakeven: false, verdict: "above" }),
        },
      })
    );
    const text = document.querySelector(".wrap").textContent;
    expect(text).toContain("DEBAJO");
    expect(text).toContain("Pérdida fuera del intervalo");
    expect(text).toContain("Ventaja fuera del intervalo");
  });
});

function costSide(reported, adjusted) {
  return {
    model: {},
    trade_count: 130,
    total_cost: 40.1,
    mean_cost_per_trade: 0.3085,
    reported_net_profit: reported,
    reported_expectancy: reported / 130,
    reported_profit_factor: 1.13,
    reported_win_rate_percent: 65.4,
    reported_payoff_ratio: 0.6,
    reported_breakeven_win_rate_percent: 62.6,
    adjusted_net_profit: adjusted,
    adjusted_expectancy: adjusted / 130,
    adjusted_profit_factor: 1.09,
    adjusted_win_rate_percent: 63.1,
    adjusted_payoff_ratio: 0.57,
    adjusted_breakeven_win_rate_percent: 63.7,
    trades_flipped_to_loss: 3,
    trades_with_unchargeable_volume: 0,
    has_unchargeable_volume: false,
    expectancy_cost_share_percent: 25.8,
    survives: true,
    significance: significance(),
  };
}
