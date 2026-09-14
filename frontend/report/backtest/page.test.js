/* The single-run backtest report, EXECUTED.
 *
 * The last of the three generated pages to get a runtime test, and it
 * arrived the way the other two did: a blind review round pointed out
 * that the biggest page in this directory had new control flow nobody
 * was running. `frontend/report/README.md` records the incident that
 * made this the standard — a source-text assertion passed while the page
 * threw on line one. NAMING A SYMBOL IS NOT RUNNING IT.
 *
 * The skeleton below is the one `rtb.reporting.html._SKELETON` emits,
 * with its copy placeholders emptied. Kept as a literal rather than
 * parsed out of the Python: if the two drift, this fails with a
 * null-node error, which is the correct outcome — the page would be
 * equally broken in a browser.
 *
 * The page is one IIFE, so there is no way to execute part of it. The
 * fixture is therefore a whole run, and the assertions concentrate on
 * the two panels that carry branching: the sampling error and the costs.
 */

import { readFileSync } from "node:fs";
import { join } from "node:path";
import { beforeEach, describe, expect, it } from "vitest";

const REPORT = join(process.cwd(), "report");
const FORMAT_JS = readFileSync(join(REPORT, "shared", "format.js"), "utf-8");
const CHARTS_JS = readFileSync(join(REPORT, "shared", "charts.js"), "utf-8");
const PAGE_JS = readFileSync(join(REPORT, "backtest", "page.js"), "utf-8");

const SKELETON = `
  <div class="wrap"><nav class="crumbs"><a href="../index.html">volver</a></nav><header class="masthead"><div class="eyebrow" id="page-eyebrow"></div><h1 id="page-title"></h1><p class="deck" id="page-deck"></p><div class="idstrip" id="idstrip"></div></header><section class="panel verdict" id="integrity"><header><span class="flag"><span class="dot" id="integrity-dot"></span><span id="integrity-flag"></span></span><h2 id="integrity-headline"></h2></header><div id="integrity-body"></div><div class="facts" id="integrity-facts"></div></section><section class="panel"><header><h3 id="metrics-h"></h3></header><div class="kpis" id="kpis"></div><p class="note tight"></p></section><section class="panel" id="panel-search-cost"><header><h2 id="search-cost-h"></h2><p class="note"></p></header><div class="verdict" id="sc-verdict"><header><span class="flag"><span class="dot" id="sc-dot"></span><span id="sc-flag"></span></span><h3 id="sc-headline"></h3></header><p class="note" id="sc-body"></p></div><div class="facts" id="sc-facts"></div><p class="note tight" id="sc-caveat"></p></section><section class="panel" id="panel-significance"><header><h2 id="significance-h"></h2><p class="note"></p></header><div class="verdict" id="sig-verdict"><header><span class="flag"><span class="dot" id="sig-dot"></span><span id="sig-flag"></span></span><h3 id="sig-headline"></h3></header><p class="note" id="sig-body"></p></div><div class="facts" id="sig-facts"></div><p class="note tight" id="sig-caveat"></p></section><section class="panel" id="panel-costs" hidden><header><h2 id="costs-h"></h2><p class="note"></p></header><p class="note tight" id="costs-assumption"></p><div class="kpis" id="costs-kpis"></div><div class="scroll nocap"><table id="tbl-costs"></table></div></section><section class="panel" id="panel-equity"><header><h2 id="equity-h">Balance</h2><p class="note"></p></header><figure><div class="chart" id="c-equity"></div><div class="legend"><span><span class="sw"></span></span><span id="legend-orphan"><span class="sw hatch"></span></span><span id="legend-deposit"><span class="sw"></span></span></div></figure></section><section class="panel" id="panel-dd"><header><h2 id="dd-h">Drawdown</h2><p class="note"></p></header><figure><div class="chart" id="c-dd"></div></figure></section><p class="absent" id="absent-curve" hidden></p><div class="grid2"><section class="panel"><header><h2 id="year-h">Resultado por año</h2><p class="note"></p></header><figure><div class="chart" id="c-year"></div></figure></section><section class="panel"><header><h2 id="weekday-h"></h2><p class="note"></p></header><figure><div class="chart" id="c-weekday"></div></figure></section><section class="panel"><header><h2 id="duration-h"></h2><p class="note"></p></header><figure><div class="chart" id="c-duration"></div></figure></section><section class="panel" id="panel-hist"><header><h2 id="hist-h">Distribución del resultado</h2><p class="note"></p></header><figure><div class="chart" id="c-hist"></div></figure></section></div><section class="panel"><header><h2 id="sides-h"></h2></header><div class="kpis wide" id="sidekpis"></div><p class="note" id="payoff-note"></p></section><section class="panel" id="panel-month"><header><h2 id="month-h"></h2><p class="note"></p></header><figure><div class="chart" id="c-month"></div><div class="legend" id="month-legend"></div></figure></section><section class="panel" id="panel-trades"><header><h2 id="trades-h"></h2><p class="note"></p></header><div class="scroll"><table id="tbl-trades"></table></div><p class="note tight" id="trades-count"></p></section><section class="panel" id="panel-rejected"><header><h2 id="rejected-h"></h2><p class="note"></p></header><div class="scroll"><table id="tbl-rejected"></table></div><p class="note tight" id="rejected-count"></p></section><p class="foot"><code id="f-candidate"></code><code id="f-design"></code><code id="f-stage"></code><code id="f-sha"></code><code id="f-generated"></code></p></div>
  <script id="report-data" type="application/json"></script>
`;

/* Only the keys this page reads. A missing one surfaces as a visible
 * `?key`, which the last test asserts never happens — so this object
 * doubles as the list of copy the page depends on. */
const COPY = {
  page_title: "Resultado del backtest",
  page_eyebrow: "Informe de backtest",
  page_deck: "Este informe separa dos cosas.",
  truncated_suffix: "…",
  unknown_bound: "?",
  chart_empty_bucket: "sin operaciones",
  range_arrow: "→",
  range_join: "a",
  trade_one: "operación",
  trade_many: "operaciones",
  trade_abbrev: "ops",
  won_abbrev: "ganadas",
  months_short: ["Ene", "Feb", "Mar", "Abr", "May", "Jun", "Jul", "Ago", "Sep", "Oct", "Nov", "Dic"],
  weekday_0: "Lunes", weekday_1: "Martes", weekday_2: "Miércoles", weekday_3: "Jueves",
  weekday_4: "Viernes", weekday_5: "Sábado", weekday_6: "Domingo",
  "band_<=1d": "hasta 1 día", "band_1-2d": "1 a 2 días", "band_2-3d": "2 a 3 días",
  "band_3-5d": "3 a 5 días", "band_5-10d": "5 a 10 días", "band_10-30d": "10 a 30 días",
  "band_>30d": "más de 30 días",
  side_long: "largo", side_short: "corto",
  s_long: "Largos · neto", s_short: "Cortos · neto", s_no_trades: "sin operaciones",
  s_payoff: "Ratio de pago", s_payoff_sub: "media neta",
  s_breakeven: "Aciertos necesarios", s_breakeven_sub: "logra {actual} neto",
  s_avg_net_win: "Ganancia media neta", s_avg_net_win_sub: "con comisión",
  s_avg_net_loss: "Pérdida media neta", s_avg_net_loss_sub: "con comisión",
  s_net_win_rate: "Aciertos sobre neto", s_net_win_rate_sub: "sobre bruto: {gross}",
  s_largest_win: "Mayor ganancia", s_largest_win_sub: "una sola",
  s_largest_loss: "Mayor pérdida", s_largest_loss_sub: "una sola",
  s_win_streak: "Racha ganadora", s_loss_streak: "Racha perdedora", s_streak_sub: "seguidas",
  s_median_hold: "Duración mediana", s_median_hold_sub: "frente a {mean} d",
  payoff_note: "Ratio {payoff}, empata en {breakeven}, logra {actual} (bruto {gross}).",
  payoff_note_unavailable: "No medible.",
  integrity_clean_flag: "Sin hallazgos",
  integrity_clean_headline: "Nada que invalide la lectura",
  integrity_clean_body: "Los números miden lo que la estrategia declara.",
  integrity_partial_flag: "Verificación parcial",
  integrity_partial_headline: "No se encontró nada, pero no todo pudo correr",
  integrity_no_journal: "Sin journal del tester",
  integrity_no_journal_body: "No se entregó el journal.",
  integrity_no_diagnostic_log: "Sin log diagnóstico",
  integrity_no_diagnostic_log_body: "No se entregó log diagnóstico.",
  integrity_decisions_not_parsed: "Decisiones del log sin interpretar",
  integrity_decisions_not_parsed_body: "El log llegó; sus decisiones no vinieron interpretadas.",
  integrity_flag_critical: "Crítico", integrity_flag_warning: "Advertencia",
  /* The integrity facts strip. Omitted from a first draft of this
   * fixture, and the last test in this file caught it immediately by
   * finding eight `?key` markers in the rendered body — which is
   * precisely what that assertion is for. */
  fact_orphan_days: "Días con huérfana", fact_of_window: "de {window} · el {share}",
  fact_orphan_count: "Posiciones afectadas", fact_of_trades: "de {total} operaciones",
  fact_orphan_net: "Resultado atribuible", fact_share_of_net: "el {share} del neto",
  fact_net_excluding: "Neto sin huérfanas", fact_trades_excluding: "{count} operaciones",
  fact_rejected: "Órdenes rechazadas",
  fact_rejected_split: "{entries} entrada · {exits} salida",
  fact_real_exposure: "Exposición real", fact_nominal_exposure: "frente a {nominal}",
  m_net_profit: "Beneficio neto", m_net_profit_sub: "resultado de la ventana",
  m_profit_factor: "Factor de beneficio", m_profit_factor_sub: "bruto / bruto",
  m_return_dd: "Retorno / drawdown", m_return_dd_sub: "factor de recuperación",
  m_trades: "Operaciones", m_trades_sub: "{deals} deals",
  m_max_dd: "Drawdown máximo", m_max_dd_sub: "{pct} de la cuenta",
  m_stagnation: "Estancamiento", m_stagnation_sub: "días sin nuevo máximo",
  m_expectancy: "Expectativa", m_expectancy_sub: "por operación",
  m_win_rate: "Aciertos", m_win_rate_sub: "sobre cerradas",
  m_avg_win: "Ganancia media", m_avg_win_sub: "por ganadora",
  m_avg_loss: "Pérdida media", m_avg_loss_sub: "por perdedora",
  m_final_balance: "Balance final", m_final_balance_sub: "último punto",
  m_traded_range: "Primera operación", m_traded_range_sub: "última: {last}",
  m_gross_profit: "Bruto ganado", m_gross_profit_sub: "suma de ganadoras",
  m_gross_loss: "Bruto perdido", m_gross_loss_sub: "suma de perdedoras",
  m_balance_range: "Serie de balance", m_balance_range_sub: "hasta {end}",
  sig_flag_crosses: "Ventaja indistinguible de cero",
  sig_flag_above: "Ventaja fuera del intervalo",
  sig_flag_below: "Pérdida fuera del intervalo",
  sig_flag_unavailable: "Ventaja no medible",
  sig_payoff: "Ratio de pago", sig_payoff_sub: "media neta ganada / perdida",
  sig_breakeven: "Aciertos para empatar", sig_breakeven_sub: "que exige ese ratio",
  sig_observed: "Aciertos observados", sig_observed_sub: "{wins} de {total} operaciones",
  sig_margin: "Margen", sig_margin_sub: "puntos porcentuales de ventaja",
  sig_error: "Error estándar", sig_error_sub: "raíz de p(1−p)/n",
  sig_margin_errors: "Margen en errores estándar", sig_margin_errors_sub: "cuántos errores",
  sig_interval: "Intervalo de confianza 95 %", sig_interval_sub: "de {low} a {high}",
  sig_crosses_headline: "El intervalo cruza el punto de equilibrio",
  sig_crosses_body: "El intervalo contiene el {breakeven} necesario para empatar.",
  sig_above_headline: "El intervalo queda por encima del punto de equilibrio",
  sig_below_headline: "El intervalo queda por DEBAJO del punto de equilibrio",
  sig_above_body: "El intervalo supera el {breakeven} necesario para empatar.",
  sig_below_body: "El intervalo queda por DEBAJO del {breakeven} necesario para empatar.",
  sig_approximation_thin: "La aproximación normal es grosera acá.",
  sig_unavailable_headline: "No se puede medir el error de muestreo",
  sig_unavailable_body: "Hace falta una ganadora y una perdedora.",
  sig_independence_note: "Las operaciones no son independientes.",
  cost_assumption: "{slippage} pips, pip {pip}, comisión {commission}, spread {spread}",
  cost_base_note: "Ambas columnas sobre neto.",
  cost_col_metric: "Métrica", cost_col_reported: "Reportado", cost_col_adjusted: "Ajustado",
  cost_m_net: "Beneficio neto", cost_m_expectancy: "Expectativa por operación",
  cost_m_profit_factor: "Factor de beneficio", cost_m_win_rate: "Aciertos",
  cost_m_payoff: "Ratio de pago", cost_m_breakeven: "Aciertos para empatar",
  cost_m_total: "Costo total", cost_m_per_trade: "Costo medio por operación",
  cost_m_flipped: "Ganadoras que pasan a perdedoras",
  cost_flipped_sub: "menores que su costo",
  cost_share_headline: "El costo se come el {share} de la expectativa",
  cost_share_body: "Ésa es la parte de la ventaja que el costo consume.",
  cost_survives_headline: "Sigue en positivo con el costo cobrado",
  cost_fails_headline: "Pasa a negativo con el costo cobrado",
  cost_unknown_headline: "No se puede decir si sobrevive al costo",
  cost_unknown_sub: "no hay operaciones que medir",
  cost_unchargeable_headline: "A {count} operación(es) no se les pudo cobrar el costo",
  cost_unchargeable_body: "La columna ajustada es un PISO, no una estimación.",
  hist_caption: "resultado neto por operación",
  legend_balance: "Balance", legend_orphan: "Huérfana abierta", legend_deposit: "Depósito",
  legend_loss_large: "pérdida mayor", legend_loss_small: "pérdida menor",
  legend_gain_small: "ganancia menor", legend_gain_large: "ganancia mayor",
  legend_no_trades: "sin operaciones",
  absent_curve: "No hay suficientes operaciones para dibujar una curva.",
  tip_balance: "Balance", tip_drawdown: "Drawdown", tip_orphan_open: "huérfana #{n}",
  trades_count: "{n} operaciones cerradas",
  col_side: "Lado", col_open: "Apertura", col_close: "Cierre", col_days: "Días",
  col_volume: "Vol.", col_entry_price: "P. entrada", col_exit_price: "P. salida",
  col_gross: "Bruto", col_commission: "Comisión", col_swap: "Swap", col_net: "Neto",
  col_balance: "Balance", col_when: "Fecha y hora", col_operation: "Operación",
  col_kind: "Tipo", col_reason: "Motivo",
  tag_orphan: "huérfana", tag_exit: "salida",
  op_buy: "compra", op_sell: "venta", kind_entry: "entrada", kind_exit: "salida",
  rejected_count: "{n} rechazos · {entries} de entrada · {exits} de salida",
  id_symbol: "Símbolo", id_period: "Timeframe", id_campaign: "Campaña",
  id_candidate: "Candidato", id_in_sample: "Ventana in-sample",
  id_out_of_sample: "Out-of-sample reservado", id_tick_model: "Modelo de ticks",
  id_history_quality: "Calidad de historia", id_deposit: "Depósito",
  id_leverage: "Apalancamiento",
  sec_search_cost: "Costo de la búsqueda", sec_search_cost_note: "nota",
  sc_sharpe: "Sharpe por operación", sc_sharpe_sub: "sin anualizar",
  sc_trials: "Intentos", sc_trials_sub: "misma huella",
  sc_trials_received: "Conteo recibido", sc_trials_received_sub: "valor informado",
  sc_undeflated: "Una sola mirada", sc_undeflated_sub: "sin contar la búsqueda",
  sc_bar: "Barra de selección", sc_bar_sub: "lo que alcanza la suerte",
  sc_deflated: "Descontando la búsqueda", sc_deflated_sub: "cobrada",
  sc_flag_clears: "Supera el azar", sc_flag_below: "El azar lo explica",
  sc_flag_uncharged: "Búsqueda sin contabilizar", sc_flag_unmeasurable: "Sharpe no medible",
  sc_flag_impossible_count: "Conteo inválido",
  sc_impossible_count_headline: "El conteo recibido no es posible",
  sc_impossible_count_body: "cuerpo impossible",
  sc_clears_headline: "Supera la barra", sc_clears_body: "cuerpo clears",
  sc_below_headline: "El azar ya lo explica", sc_below_body: "cuerpo below",
  sc_uncharged_headline: "No sabemos cuántas veces miramos", sc_uncharged_body: "cuerpo uncharged",
  sc_unmeasurable_headline: "La serie no sostiene un Sharpe", sc_unmeasurable_body: "cuerpo unmeasurable",
  sc_caveat: "Aproximación, no el estadístico canónico",
};

function significance(overrides = {}) {
  return {
    trade_count: 130, win_count: 87, observed_win_rate_percent: 66.92,
    payoff_ratio: 0.598, breakeven_win_rate_percent: 62.58,
    margin_percentage_points: 4.34, standard_error_percentage_points: 4.13,
    margin_in_standard_errors: 1.05, confidence_low_percent: 58.8,
    confidence_high_percent: 75.0, confidence_level_percent: 95.0,
    normal_approximation_adequate: true, crosses_breakeven: true, verdict: "crosses", measurable: true,
    ...overrides,
  };
}

function searchCost(overrides = {}) {
  return {
    verdict: "below", trade_count: 5, trial_count: 5,
    sharpe_per_trade: 0.335, undeflated_confidence: 0.7514,
    selection_bar: 0.5963, deflated_confidence: 0.2983,
    approximate: true, measurable: true, charged: true, confident: false,
    ...overrides,
  };
}

function costs(overrides = {}) {
  return {
    model: {
      slippage_pips_per_side: 0.5, pip_value_per_lot: 10,
      commission_per_lot_per_order: 2.5, declared_spread_pips: 0.5, is_free: false,
    },
    trade_count: 2, total_cost: 0.6, mean_cost_per_trade: 0.3,
    reported_net_profit: 7.0, reported_expectancy: 3.5,
    reported_profit_factor: 2.4, reported_win_rate_percent: 50.0,
    reported_payoff_ratio: 2.4, reported_breakeven_win_rate_percent: 29.4,
    adjusted_net_profit: 6.4, adjusted_expectancy: 3.2,
    adjusted_profit_factor: 2.2, adjusted_win_rate_percent: 50.0,
    adjusted_payoff_ratio: 2.2, adjusted_breakeven_win_rate_percent: 31.2,
    trades_flipped_to_loss: 0, expectancy_cost_share_percent: 8.6,
    survives: true, trades_with_unchargeable_volume: 0,
    has_unchargeable_volume: false, significance: significance(),
    ...overrides,
  };
}

function payload(overrides = {}) {
  return {
    copy: COPY,
    generated_at: "2026-08-04 12:00:00",
    significance: significance(),
    search_cost: searchCost(),
    costs: null,
    identity: {
      symbol: "EURUSD", period: "D1", campaign_id: null, candidate_id: "cand-001",
      design_id: null, code_sha256: null, stage: "in-sample",
      window_from: "2024-01-01", window_to: "2024-12-31",
      in_sample_from: null, in_sample_to: null,
      out_of_sample_from: null, out_of_sample_to: null,
      tick_model: null, history_quality: null, deposit: null,
      currency: "USD", leverage: null,
    },
    summary: {
      net_profit: 7.0, gross_profit: 12.0, gross_loss: -5.0, profit_factor: 2.4,
      return_to_max_drawdown: 1.4, trade_count: 2, deal_count: 4,
      max_drawdown: 5.0, max_drawdown_percent: 0.05, max_stagnation_days: 3.0,
      expected_payoff: 3.5, win_rate_percent: 50.0, average_win: 12.0,
      average_loss: -5.0, final_balance: 100007.0,
      first_trade_at: "2024-01-06T00:00:00", last_trade_at: "2024-01-14T00:00:00",
      balance_series_starts_at: "2024-01-05T00:00:00",
      balance_series_ends_at: "2024-01-14T00:00:00",
    },
    integrity: {
      orphans: [], orphan_threshold_days: 10.0, orphan_threshold_kind: "declared",
      orphan_threshold_median_days: 3.0, orphan_unavailable_kind: null,
      orphan_robust_multiple: 3.0, orphan_minimum_trades: 8, orphan_days: 0.0,
      window_days: 360.0, window_is_declared: true,
      net_attributed_to_orphans: 0.0, net_excluding_orphans: 7.0,
      trades_excluding_orphans: 2, real_exposure_percent: 2.0,
      nominal_exposure_percent: 2.0, orphan_share_of_window_percent: 0.0,
      orphan_share_of_net_percent: 0.0, reconciliation: null,
      rejected_orders: [], journal_available: false, fully_analysed: false,
      pairing_ok: true, ambiguous_deal_count: 0, concurrent_same_side_closes: 0,
    },
    trades: [
      {
        number: 1, side: "long", entry_time: "2024-01-06T00:00:00",
        exit_time: "2024-01-09T00:00:00", hold_days: 3.0, volume: 0.03,
        entry_price: 1.1, exit_price: 1.11, gross: 12.0, commission: 0.0,
        swap: 0.0, net: 12.0, balance_after: 100012.0, is_orphan: false,
      },
      {
        number: 2, side: "long", entry_time: "2024-01-11T00:00:00",
        exit_time: "2024-01-14T00:00:00", hold_days: 3.0, volume: 0.03,
        entry_price: 1.11, exit_price: 1.1, gross: -5.0, commission: 0.0,
        swap: 0.0, net: -5.0, balance_after: 100007.0, is_orphan: false,
      },
    ],
    curve: [
      ["2024-01-09 00:00:00", 100012.0, 0.0],
      ["2024-01-14 00:00:00", 100007.0, -5.0],
    ],
    by_year: [{ key: "2024", label: "2024", net: 7.0, n: 2, wins: 1, empty: false }],
    by_weekday: [{ key: "0", label: "0", net: 7.0, n: 2, wins: 1, empty: false }],
    by_duration: [{ key: "2-3d", label: "2-3d", net: 7.0, n: 2, wins: 1, empty: false }],
    by_side: [
      { key: "long", label: "long", net: 7.0, n: 2, wins: 1, empty: false },
      { key: "short", label: "short", net: 0.0, n: 0, wins: 0, empty: true },
    ],
    monthly: { "2024-01": { net: 7.0, n: 2, wins: 1 } },
    years: [2024],
    histogram: [{ lo: -5.0, hi: 12.0, n: 2 }],
    extremes: {
      largest_win: 12.0, largest_loss: -5.0, max_win_streak: 1, max_loss_streak: 1,
      median_hold_days: 3.0, average_hold_days: 3.0, average_net_win: 12.0,
      average_net_loss: -5.0, net_win_rate_percent: 50.0, payoff_ratio: 2.4,
      breakeven_win_rate_percent: 29.4,
    },
    ...overrides,
  };
}

function render(data) {
  document.body.innerHTML = SKELETON;
  document.getElementById("report-data").textContent = JSON.stringify(data);
  // eslint-disable-next-line no-new-func
  new Function(`${FORMAT_JS}\n${CHARTS_JS}\n${PAGE_JS}`)();
}

describe("the search-cost panel", () => {
  beforeEach(() => {
    document.body.innerHTML = "";
  });

  /* The panel exists because nothing else on the page hints that the run
   * is one draw out of several. Every test here is about a state being
   * DISTINGUISHABLE from its neighbour, because the failure mode is a
   * silence that looks like an all-clear. */

  it("renders the charged rows when a trial count is known", () => {
    render(payload());
    const facts = document.getElementById("sc-facts").textContent;
    expect(facts).toContain("Intentos");
    expect(facts).toContain("Barra de selección");
    expect(facts).toContain("Descontando la búsqueda");
  });

  it("shows both confidences, never one alone", () => {
    /* The gap between them IS the search cost. Printing one hides it in
     * whichever direction flatters the run. */
    render(payload());
    const facts = document.getElementById("sc-facts").textContent;
    expect(facts).toContain("Una sola mirada");
    expect(facts).toContain("Descontando la búsqueda");
  });

  it("converts probabilities to percentages at the render boundary", () => {
    /* The payload carries 0.7514 and 0.2983; a page showing "0,8 %"
     * would be off by two orders of magnitude and still look plausible. */
    render(payload());
    const facts = document.getElementById("sc-facts").textContent;
    expect(facts).toContain("75,1 %");
    expect(facts).toContain("29,8 %");
  });

  it("marks a result the search already explains as NOT good", () => {
    render(payload({ search_cost: searchCost({ verdict: "below" }) }));
    expect(document.getElementById("sc-verdict").className).toBe("verdict");
    expect(document.getElementById("sc-dot").className).toBe("dot");
  });

  it("marks a confident clear as good", () => {
    render(
      payload({ search_cost: searchCost({ verdict: "clears", confident: true }) })
    );
    expect(document.getElementById("sc-verdict").className).toBe("verdict good");
    expect(document.getElementById("sc-dot").className).toBe("dot g");
  });

  it("refuses the green tier for a clear that is only a coin flip", () => {
    /* Clearing the selection bar is arithmetically identical to a
     * deflated confidence above 0.5. Painting that green would put an
     * affirmative colour on 50,1 %. */
    render(
      payload({ search_cost: searchCost({ verdict: "clears", confident: false }) })
    );
    expect(document.getElementById("sc-verdict").className).toBe("verdict info");
    expect(document.getElementById("sc-headline").textContent).toBe("Supera la barra");
  });

  it("does not paint an unconfident clear worse than an uncounted search", () => {
    /* The bare `verdict` class is the CRITICAL wash. A run that beat the
     * bar at 90% must not look more severe than one whose search was
     * never counted, which takes the amber `warn` tier. */
    render(
      payload({ search_cost: searchCost({ verdict: "clears", confident: false }) })
    );
    expect(document.getElementById("sc-verdict").className).not.toBe("verdict");
  });

  it("gives the unconfident clear a neutral DOT, not just a neutral panel", () => {
    /* The bare `dot` class is the critical colour exactly as the bare
     * `verdict` class is. A first correction moved the panel to `info`
     * and passed an empty string for the dot, so the panel went neutral
     * and the dot stayed red -- the same defect one level down, inside
     * the fix for it. */
    render(
      payload({ search_cost: searchCost({ verdict: "clears", confident: false }) })
    );
    expect(document.getElementById("sc-dot").className).toBe("dot i");
  });

  it("keeps an unknown search context visible instead of hiding the panel", () => {
    /* The whole point: "we never counted" must not look like "we counted
     * and it was fine". */
    render(
      payload({
        search_cost: searchCost({
          verdict: "uncharged", trial_count: null, charged: false,
          selection_bar: null, deflated_confidence: null, approximate: false,
        }),
      })
    );
    expect(document.getElementById("sc-headline").textContent).toBe(
      "No sabemos cuántas veces miramos"
    );
    const facts = document.getElementById("sc-facts").textContent;
    expect(facts).toContain("Sharpe por operación");
    expect(facts).not.toContain("Barra de selección");
    expect(document.getElementById("sc-caveat").textContent).toBe("");
  });

  it("separates an impossible count from an uncounted search", () => {
    /* Both produce no deflated figure. Collapsing them told the operator
     * "nobody said how many attempts there were" when the caller HAD
     * said, with a number that is a bug. */
    render(
      payload({
        search_cost: searchCost({
          verdict: "impossible_count", trial_count: 0, charged: false,
          selection_bar: null, deflated_confidence: null, approximate: false,
        }),
      })
    );
    expect(document.getElementById("sc-headline").textContent).toBe(
      "El conteo recibido no es posible"
    );
    expect(document.getElementById("sc-verdict").className).toBe("verdict warn");

    /* The offending value reaches the page, and NOT under the label
     * that claims measured provenance. This assertion is the whole
     * reason the row is safe to keep: without it, deleting line
     * `rows.push([... sc_trials_received ...])` left the suite green,
     * and rendering it under `sc_trials` -- "diseños registrados con la
     * misma huella estructural" -- stated as a measured fact the very
     * number the block exists to reject. */
    const facts = document.getElementById("sc-facts").textContent;
    expect(facts).toContain("Conteo recibido");
    expect(facts).toContain("0");
    expect(facts).not.toContain("Intentos");
  });

  it("separates an unmeasurable series from an uncounted search", () => {
    /* Two no-figure states that send a reader to opposite places. */
    render(
      payload({
        search_cost: searchCost({
          verdict: "unmeasurable", measurable: false, charged: false,
          sharpe_per_trade: null, undeflated_confidence: null,
          selection_bar: null, deflated_confidence: null, approximate: false,
        }),
      })
    );
    expect(document.getElementById("sc-headline").textContent).toBe(
      "La serie no sostiene un Sharpe"
    );
    expect(document.getElementById("sc-facts").textContent).toBe("");
  });

  it("shows the approximation caveat wherever a deflated figure is shown", () => {
    render(payload());
    expect(document.getElementById("sc-caveat").textContent).toContain("Aproximación");
  });

  it("falls back to the unfavourable tier on an unknown verdict", () => {
    /* A bare map lookup would return undefined and throw, aborting every
     * top-level block after this one and blanking the page. */
    render(payload({ search_cost: searchCost({ verdict: "something-new" }) }));
    expect(document.getElementById("sc-verdict").className).toBe("verdict");
    expect(document.getElementById("page-title").textContent).not.toBe("");
  });
});

describe("the backtest page", () => {
  beforeEach(() => {
    document.body.innerHTML = "";
  });

  it("renders end to end without throwing", () => {
    render(payload());
    expect(document.getElementById("page-title").textContent).toBe(
      "Resultado del backtest"
    );
    expect(document.querySelectorAll("#tbl-trades tbody tr")).toHaveLength(2);
  });

  it("always reports the sampling error, with no switch to turn it off", () => {
    /* A report that leads with a hit rate and no sampling error presents
     * an estimate as a measurement. */
    render(payload());
    expect(document.getElementById("sig-flag").textContent).toBe(
      "Ventaja indistinguible de cero"
    );
    expect(document.querySelectorAll("#sig-facts .fact").length).toBeGreaterThan(0);
  });

  it("paints a statistically significant LOSS as critical, never good", () => {
    /* THE DEFECT THIS PINS: the page branched on `crosses_breakeven`,
     * which is direction-free, while the not-crossing copy asserted a
     * side. An interval sitting entirely BELOW the requirement -- a loss
     * distinguishable from zero -- was announced as beating it, in green. */
    render(
      payload({
        significance: significance({
          crosses_breakeven: false, verdict: "below",
          margin_percentage_points: -2.85, margin_in_standard_errors: -2.81,
          breakeven_win_rate_percent: 29.38, observed_win_rate_percent: 26.54,
          confidence_low_percent: 24.6, confidence_high_percent: 28.5,
        }),
      })
    );
    const verdict = document.getElementById("sig-verdict");
    expect(verdict.className).not.toContain("good");
    expect(document.getElementById("sig-dot").className).not.toContain("g");
    expect(document.getElementById("sig-flag").textContent).toBe(
      "Pérdida fuera del intervalo"
    );
    expect(document.getElementById("sig-headline").textContent).toContain("DEBAJO");
  });

  it("keeps the good tier for an interval that really is above breakeven", () => {
    render(
      payload({
        significance: significance({
          crosses_breakeven: false, verdict: "above",
          margin_percentage_points: 2.05, margin_in_standard_errors: 2.19,
        }),
      })
    );
    expect(document.getElementById("sig-verdict").className).toContain("good");
    expect(document.getElementById("sig-dot").className).toContain("g");
    expect(document.getElementById("sig-flag").textContent).toBe(
      "Ventaja fuera del intervalo"
    );
  });

  it("declares an unmeasurable edge instead of drawing empty facts", () => {
    render(
      payload({
        significance: significance({
          measurable: false, crosses_breakeven: null, verdict: null,
        }),
      })
    );
    expect(document.getElementById("sig-flag").textContent).toBe("Ventaja no medible");
    expect(document.querySelectorAll("#sig-facts .fact")).toHaveLength(0);
  });

  it("hides the cost panel when no cost was declared", () => {
    render(payload());
    expect(document.getElementById("panel-costs").hidden).toBe(true);
  });

  it("shows reported beside adjusted when a cost was declared", () => {
    render(payload({ costs: costs() }));
    const panel = document.getElementById("panel-costs");
    expect(panel.hidden).toBe(false);
    const heads = [...panel.querySelectorAll("thead th")].map((th) => th.textContent);
    expect(heads).toContain("Reportado");
    expect(heads).toContain("Ajustado");
  });

  it("never turns an unmeasurable cost verdict into a failure", () => {
    /* `survives` is null for a run with no trades, and a truthiness test
     * collapsed that into the FAILURE headline with a red tone — turning
     * "there was nothing to measure" into "the costs killed it". */
    render(payload({ costs: costs({ survives: null }) }));
    const text = document.getElementById("costs-kpis").textContent;
    expect(text).toContain("No se puede decir si sobrevive al costo");
    expect(text).not.toContain("Pasa a negativo");
  });

  it("warns, above the table, when a row could not be charged", () => {
    /* The warning has to precede the numbers it qualifies: it says the
     * adjusted column is a FLOOR, and a caveat read after the figure has
     * been taken at face value arrived late. */
    render(
      payload({
        costs: costs({
          trades_with_unchargeable_volume: 3,
          has_unchargeable_volume: true,
        }),
      })
    );
    const warning = document.getElementById("costs-unchargeable");
    expect(warning).not.toBeNull();
    expect(warning.textContent).toContain("3");
    expect(warning.textContent).toContain("PISO");

    const panel = document.getElementById("panel-costs");
    const kids = [...panel.children];
    expect(kids.indexOf(warning)).toBeLessThan(
      kids.indexOf(document.getElementById("costs-kpis"))
    );
  });

  it("stays silent when every row was charged", () => {
    render(payload({ costs: costs() }));
    expect(document.getElementById("costs-unchargeable")).toBeNull();
  });

  it("offers time-series and drawdown values through one keyboard disclosure each", () => {
      render(payload());
      const equity = document.querySelector("#c-equity details");
      const drawdown = document.querySelector("#c-dd details");
      expect(equity.querySelectorAll("summary")).toHaveLength(1);
      expect(equity.textContent).toContain("Balance  100.012,00");
      expect(drawdown.querySelectorAll("summary")).toHaveLength(1);
      expect(drawdown.textContent).toContain("Drawdown -5,00");
    });

    it("offers each simple chart's values through one keyboard disclosure", () => {
      render(payload());
      const year = document.querySelector("#c-year details");
      const histogram = document.querySelector("#c-hist details");
      expect(year.querySelector("summary").textContent).toBe("Resultado por año");
      expect(year.textContent).toContain("2024");
      expect(year.textContent).toContain("7,00");
      expect(histogram.querySelectorAll("summary")).toHaveLength(1);
      expect(histogram.textContent).toContain("-5,00 a 12,00");
      expect(histogram.textContent).toContain("2 operaciones");
    });

    it("links back to the index", () => {
    render(payload());
    expect(document.querySelector(".crumbs a").getAttribute("href")).toBe(
      "../index.html"
    );
  });

  it("never renders a missing copy key or an unsubstituted placeholder", () => {
    render(payload({ costs: costs() }));
    const text = document.querySelector(".wrap").textContent;
    expect(text).not.toMatch(/\?[a-z][a-z_]{3,}/);
    expect(text).not.toMatch(/\{[a-z_]+\}/);
  });

  // `reconciliation: null` has TWO causes -- no journal at all, and a
  // journal whose decision records were never parsed -- and they used to
  // share one message. A page that HAD a journal denied having one,
  // while the rejected-order panel a few lines below was harvested from
  // that same journal.
  it("says the log is missing only when it really is", () => {
    const base = payload();
    render({
      ...base,
      integrity: { ...base.integrity, reconciliation: null, journal_available: false },
    });
    const text = document.querySelector(".wrap").textContent;
    expect(text).toContain("Sin log diagnóstico");
    expect(text).not.toContain("Decisiones del log sin interpretar");
  });

  it("blames the parse, not the log, when the journal did arrive", () => {
    const base = payload();
    render({
      ...base,
      integrity: { ...base.integrity, reconciliation: null, journal_available: true },
    });
    const text = document.querySelector(".wrap").textContent;
    expect(text).toContain("Decisiones del log sin interpretar");
    // The claim that would be FALSE on this page -- the journal is right there.
    expect(text).not.toContain("Sin log diagnóstico");
  });
});
