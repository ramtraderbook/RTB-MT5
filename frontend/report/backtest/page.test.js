/* The single-run backtest report, EXECUTED.
 *
 * The last of the three generated pages to get a runtime test, and it
 * arrived the way the other two did: a blind review round pointed out
 * that the biggest page in this directory had new control flow nobody
 * was running. `docs/archive/report-readme-history.md` records the incident that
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

import { existsSync, readFileSync } from "node:fs";
import { join, resolve } from "node:path";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import { evaluateGateReport, provisionGateCapture } from "../../test/u4b-proof-global-setup";

const REPORT = join(process.cwd(), "report");
const FORMAT_JS = readFileSync(join(REPORT, "shared", "format.js"), "utf-8");
const CHARTS_JS = readFileSync(join(REPORT, "shared", "charts.js"), "utf-8");
const SNAPSHOT_JS = readFileSync(
  join(REPORT, "shared", "snapshot-renderer.js"),
  "utf-8"
);
const PAGE_JS = readFileSync(join(REPORT, "backtest", "page.js"), "utf-8");

const SKELETON = `
  <div class="wrap"><nav class="crumbs"><a href="../index.html">volver</a></nav><header class="masthead"><div class="eyebrow" id="page-eyebrow"></div><h1 id="page-title"></h1><p class="deck" id="page-deck"></p><div class="idstrip" id="idstrip"></div></header><section class="panel verdict" id="integrity"><header><span class="flag"><span class="dot" id="integrity-dot"></span><span id="integrity-flag"></span></span><h2 id="integrity-headline"></h2></header><div id="integrity-body"></div><div class="facts" id="integrity-facts"></div></section><section class="panel"><header><h3 id="metrics-h"></h3></header><div class="kpis" id="kpis"></div><p class="note tight"></p></section><section class="panel" id="panel-search-cost"><header><h2 id="search-cost-h"></h2><p class="note"></p></header><div class="verdict" id="sc-verdict"><header><span class="flag"><span class="dot" id="sc-dot"></span><span id="sc-flag"></span></span><h3 id="sc-headline"></h3></header><p class="note" id="sc-body"></p></div><div class="facts" id="sc-facts"></div><p class="note tight" id="sc-caveat"></p></section><section class="panel" id="panel-significance"><header><h2 id="significance-h"></h2><p class="note"></p></header><div class="verdict" id="sig-verdict"><header><span class="flag"><span class="dot" id="sig-dot"></span><span id="sig-flag"></span></span><h3 id="sig-headline"></h3></header><p class="note" id="sig-body"></p></div><div class="facts" id="sig-facts"></div><p class="note tight" id="sig-caveat"></p></section><section class="panel" id="panel-costs" hidden><header><h2 id="costs-h"></h2><p class="note"></p></header><p class="note tight" id="costs-assumption"></p><div class="kpis" id="costs-kpis"></div><div class="scroll nocap"><table id="tbl-costs"></table></div></section><section class="panel" id="panel-equity"><header><h2 id="equity-h">Balance</h2><p class="note"></p></header><figure><div class="chart" id="c-equity"></div><div class="legend"><span><span class="sw"></span></span><span id="legend-orphan"><span class="sw hatch"></span></span><span id="legend-deposit"><span class="sw"></span></span></div></figure></section><section class="panel" id="panel-dd"><header><h2 id="dd-h">Drawdown</h2><p class="note"></p></header><figure><div class="chart" id="c-dd"></div></figure></section><p class="absent" id="absent-curve" hidden></p><div class="grid2"><section class="panel"><header><h2 id="year-h">Resultado por año</h2><p class="note"></p></header><figure><div class="chart" id="c-year"></div></figure></section><section class="panel"><header><h2 id="weekday-h"></h2><p class="note"></p></header><figure><div class="chart" id="c-weekday"></div></figure></section><section class="panel"><header><h2 id="duration-h"></h2><p class="note"></p></header><figure><div class="chart" id="c-duration"></div></figure></section><section class="panel" id="panel-hist"><header><h2 id="hist-h">Distribución del resultado</h2><p class="note"></p></header><figure><div class="chart" id="c-hist"></div></figure></section></div><section class="panel"><header><h2 id="sides-h"></h2></header><div class="kpis wide" id="sidekpis"></div><p class="note" id="payoff-note"></p></section><section class="panel" id="panel-month"><header><h2 id="month-h"></h2><p class="note"></p></header><figure><div class="chart" id="c-month"></div><div class="legend" id="month-legend"></div></figure></section><section class="panel" id="panel-trades"><header><h2 id="trades-h"></h2><p class="note"></p></header><div class="scroll"><table id="tbl-trades"></table></div><p class="note tight" id="trades-count"></p></section><section class="panel" id="panel-rejected"><header><h2 id="rejected-h"></h2><p class="note"></p></header><div class="scroll"><table id="tbl-rejected"></table></div><p class="note tight" id="rejected-count"></p></section><section class="panel" id="panel-role-snapshot" hidden><header><h2 id="role-snapshot-h"></h2><p class="note" id="role-snapshot-note"></p></header><div id="role-snapshot-body"></div></section><p class="foot"><code id="f-candidate"></code><code id="f-design"></code><code id="f-stage"></code><code id="f-sha"></code><code id="f-generated"></code></p></div>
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
    /* The envelope the Python boundary always emits: an entry attached, or
     * WHICH absence this is. The page reads `available` as "an entry is
     * attached" and never as "the extension resolved". */
    role_snapshot: {
      available: false,
      unavailable_reason: "role_snapshot_not_supplied",
      unavailable_detail: null,
      entry: null,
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
  new Function(`${FORMAT_JS}\n${CHARTS_JS}\n${SNAPSHOT_JS}\n${PAGE_JS}`)();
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

  /* ---------- tooltip placement: declared geometry, derived box ---------- */

  /* jsdom performs NO layout: every `getBoundingClientRect()` returns zeros and
   * `offsetWidth`/`offsetHeight` return 0. The clamp is therefore exercised against
   * geometry this test DECLARES, which makes those numbers INPUTS, not browser
   * measurements -- nothing here proves how a real browser paints. What it does prove
   * is the arithmetic and the style contract the kit writes. */

  const TIP_STYLESHEET = readFileSync(join(REPORT, "shared", "base.css"), "utf-8");
  const TIP_RULE = /\.tip\s*\{([^}]*)\}/.exec(TIP_STYLESHEET)?.[1] ?? "";
  const TIP_TRANSFORM = /transform:\s*translate\(\s*(-?[\d.]+)%\s*,\s*(-?[\d.]+)%\s*\)/;

  /* A declared DOM rect, given as its EDGES so the width and height the clamp reads are
   * derived from them instead of asserted separately. */
  const rect = (left, top, right, bottom) => ({
    left, top, right, bottom, width: right - left, height: bottom - top,
  });

  const CHART_W = 900;
  const CHART_H = 330;
  const CHART_M = { t: 16, r: 18, b: 34, l: 64 };
  const CHART_IW = CHART_W - CHART_M.l - CHART_M.r;
  const HOST_LEFT = 42;
  const HOST_TOP = 60;
  const DAY_MS = 86400000;
  const SERIES_T0 = Date.UTC(2024, 0, 5);

  /* Three controlled points, so `nearest()` has a MIDDLE one to choose: with two,
   * every assertion about selecting the right point is decided by the ends. */
  const SERIES = [
    { t: SERIES_T0, v: 120 },
    { t: SERIES_T0 + 2 * DAY_MS, v: 100 },
    { t: SERIES_T0 + 4 * DAY_MS, v: 90 },
  ];

  function chartKit() {
    // eslint-disable-next-line no-new-func
    return new Function(`${FORMAT_JS}\n${CHARTS_JS}; return RTBCharts;`)();
  }

  function chartFormat() {
    // eslint-disable-next-line no-new-func
    return new Function(`${FORMAT_JS}; return RTBFormat;`)();
  }

  /* The viewport this environment reports before any case stubs it: the RESTORE
   * target, so a stub cannot decide the next case's band. */
  const WINDOW_INNER_WIDTH = Object.getOwnPropertyDescriptor(window, "innerWidth");
  const WINDOW_INNER_HEIGHT = Object.getOwnPropertyDescriptor(window, "innerHeight");

  function declareViewport(innerWidth, innerHeight) {
    Object.defineProperty(window, "innerWidth", { configurable: true, value: innerWidth });
    Object.defineProperty(window, "innerHeight", { configurable: true, value: innerHeight });
  }

  function restoreViewport() {
    for (const [name, descriptor] of [
      ["innerWidth", WINDOW_INNER_WIDTH],
      ["innerHeight", WINDOW_INNER_HEIGHT],
    ]) {
      if (descriptor) Object.defineProperty(window, name, descriptor);
      else delete window[name];
    }
  }

  afterEach(restoreViewport);

  /* A time-series chart with DECLARED geometry and a rendered box that models the
   * stylesheet HONESTLY:
   *
   *  - `max-width` bounds the BORDER box, because base.css sets
   *    `* { box-sizing: border-box }` for every element, `.tip` included;
   *  - when the constraint binds, the box is narrower AND taller. jsdom cannot wrap
   *    text, so the taller height is a declared input -- and that is exactly what is
   *    being tested: the placement must RE-MEASURE after applying the constraint, and
   *    a placement that reuses the natural height it read first paints the box
   *    outside the window these cases check against.
   *
   * `scroll` shifts the SVG left inside an unscrolled host exactly as a real scroller
   * does, so `pointer().dx` is exercised without any `scrollLeft` arithmetic being
   * read back. */
  function tooltipFixture(options = {}) {
    const hostTop = options.hostTop ?? HOST_TOP;
    const scroll = options.scroll ?? 0;
    const host = { width: options.hostWidth ?? 600 };
    const scroller = { right: options.scrollerRight ?? null };
    const natural = options.natural ?? { width: 160, height: 40 };
    const wrapped = options.wrapped ?? { width: null, height: 96 };
    const hostBottom = hostTop + CHART_H;
    const innerWidth = options.innerWidth ?? 1024;
    const innerHeight = options.innerHeight ?? 768;
    declareViewport(innerWidth, innerHeight);

    document.body.innerHTML = '<div class="chart" id="c-tip"></div>';
    chartKit().timeSeries("c-tip", SERIES, {
      w: CHART_W, h: CHART_H, m: CHART_M, name: "Balance",
    });
    const element = document.getElementById("c-tip");
    const scrollerNode = element.querySelector(".chart-scroll");
    const svg = element.querySelector("svg");
    const tip = element.querySelector(".tip");
    expect(svg).not.toBeNull();
    /* The tooltip is the host's OWN child and a SIBLING of the scroll region, which is
     * why `left`/`top` are host coordinates rather than scroller coordinates. */
    expect(scrollerNode.parentNode).toBe(element);
    expect(tip.parentNode).toBe(element);

    const svgLeft = HOST_LEFT - scroll;
    const scrollerRight = () => scroller.right ?? HOST_LEFT + host.width;
    element.getBoundingClientRect = () =>
      rect(HOST_LEFT, hostTop, HOST_LEFT + host.width, hostBottom);
    scrollerNode.getBoundingClientRect = () =>
      rect(HOST_LEFT, hostTop, scrollerRight(), hostBottom);
    svg.getBoundingClientRect = () =>
      rect(svgLeft, hostTop, svgLeft + CHART_W, hostTop + CHART_H);

    function dimensions() {
      const limit = Number.parseFloat(tip.style.maxWidth);
      const width = Number.isFinite(limit)
        ? Math.min(natural.width, wrapped.width ?? limit) : natural.width;
      return { width, height: width < natural.width ? wrapped.height : natural.height };
    }

    /* Browser offset dimensions are integers, but the rendered border box is not.
     * Both derive from declared layout inputs, never from a desired clamp result. */
    Object.defineProperty(tip, "offsetWidth", {
      configurable: true,
      get: () => Math.round(dimensions().width),
    });
    Object.defineProperty(tip, "offsetHeight", {
      configurable: true,
      get: () => Math.round(dimensions().height),
    });
    tip.getBoundingClientRect = () => {
      const box = renderedBox();
      return {
        left: HOST_LEFT + box.left, top: hostTop + box.top,
        right: HOST_LEFT + box.right, bottom: hostTop + box.bottom,
        width: box.width, height: box.height,
      };
    };

    /* ONE interactive target: the transparent crosshair rect the chart itself makes
     * hittable. A generic `rect, circle` sweep would also catch the frame and the
     * markers and would report whichever of them answered first. */
    const hits = [...svg.querySelectorAll("rect")]
      .filter((node) => node.style.cursor === "crosshair");
    expect(hits).toHaveLength(1);
    const hit = hits[0];
    expect(hit.getAttribute("fill")).toBe("transparent");
    const cross = [...svg.querySelectorAll("line")]
      .find((node) => node.getAttribute("stroke") === "var(--ink-3)");
    const marker = [...svg.querySelectorAll("circle")]
      .find((node) => node.getAttribute("stroke") === "var(--panel)");
    expect(cross).not.toBeNull();
    expect(marker).not.toBeNull();

    /* The point's own viewBox X, from the mapping the chart uses: the series is evenly
     * spaced over its own ends, which are the default domain. */
    const svgX = (index) => CHART_M.l + (index / (SERIES.length - 1)) * CHART_IW;

    /* The pointer position that SELECTS a given point -- the inverse of the same
     * mapping (`clientX = svg.left + viewBoxX * scale`, scale 1 because the declared
     * SVG rect is exactly CHART_W wide). Deriving it FROM the point makes the event
     * prove selection, instead of an arbitrary `clientX` that looks about right. */
    function hover(index) {
      /* Reach a known HIDDEN state through the chart's own handler first: a class left
       * over from an earlier call would otherwise make a listener that does nothing
       * look like it worked. */
      hit.dispatchEvent(new MouseEvent("pointerleave", { bubbles: true }));
      expect(tip.classList.contains("on")).toBe(false);
      hit.dispatchEvent(new MouseEvent("pointermove", {
        clientX: svgLeft + svgX(index), clientY: hostTop + 40, bubbles: true,
      }));
      expect(tip.classList.contains("on")).toBe(true);
    }

    /* The box a browser would paint: the anchor the code wrote, offset by the
     * STYLESHEET's own `translate(-50%, -115%)` -- read from base.css rather than
     * restated as literals, so the two cannot drift apart -- over the declared
     * fractional layout size, not the rounded offsets. Never a browser measurement:
     * jsdom has none. */
    function renderedBox() {
      const transform = TIP_TRANSFORM.exec(TIP_RULE);
      expect(transform, "base.css still declares the .tip transform").not.toBeNull();
      const shiftX = Math.abs(Number(transform[1])) / 100;
      const shiftY = Math.abs(Number(transform[2])) / 100;
      const anchorX = Number.parseFloat(tip.style.left) || 0;
      const anchorY = Number.parseFloat(tip.style.top) || 0;
      const { width, height } = dimensions();
      return {
        anchorX, anchorY, width, height,
        left: anchorX - width * shiftX,
        right: anchorX + width - width * shiftX,
        top: anchorY - height * shiftY,
        bottom: anchorY - height * (shiftY - 1),
      };
    }

    /* The intersection of the three rectangles, in VIEWPORT coordinates, from the raw
     * inputs above rather than from the implementation's own band: being inside it is
     * the contract, and these numbers are not. */
    const visibleWindow = () => ({
      left: Math.max(HOST_LEFT, 0),
      right: Math.min(HOST_LEFT + host.width, scrollerRight(), innerWidth),
      top: Math.max(hostTop, 0),
      bottom: Math.min(hostBottom, innerHeight),
    });

    return {
      tip, cross, marker, svgX, hover, renderedBox, visibleWindow,
      hostLeft: HOST_LEFT, hostTop,
      widen: (width) => { host.width = width; },
    };
  }

  it("keeps the hidden tooltip in the layout instead of removing it", () => {
    /* A hidden `display: none` tooltip has no offset box to measure at all, so this
     * pinning of the stylesheet is a precondition for every case below. */
    expect(TIP_RULE).toMatch(/opacity:\s*0/);
    expect(TIP_RULE).toMatch(/pointer-events:\s*none/);
    expect(TIP_RULE).not.toMatch(/display:\s*none/);
  });

  it("keeps the tooltip on the selected data point and inside the visible window", () => {
    /* A host wider than the tooltip, scrolled 40px into its own content: the
     * coordinates handed to `show()` already carry that displacement, so the box must
     * land ON the point rather than 40px away from it. */
    const f = tooltipFixture({ hostWidth: 600, scroll: 40 });
    f.hover(1);
    const point = SERIES[1];
    /* The tooltip names the point it selected with its FULL text: date, newline, value
     * -- not a truncated remnant. */
    const format = chartFormat();
    expect(f.tip.textContent).toBe(`${format.isoDate(point.t)}\n${format.nf(point.v)}`);
    /* The marker and the crosshair are that same point: the clamp moves the BOX, never
     * the selection. */
    expect(f.marker.getAttribute("opacity")).toBe("1");
    expect(Number(f.marker.getAttribute("cx"))).toBe(f.svgX(1));
    expect(f.cross.getAttribute("opacity")).toBe("1");
    expect(f.cross.getAttribute("x1")).toBe(f.cross.getAttribute("x2"));
    expect(f.cross.getAttribute("x1")).toBe(f.marker.getAttribute("cx"));
    const box = f.renderedBox();
    /* Unclamped in BOTH axes here, so the anchor IS the plotted point in host
     * coordinates: `x * scale + dx`, scale 1, dx = -40 -- the scroll, added ONCE. */
    expect(box.anchorX).toBe(f.svgX(1) - 40);
    expect(box.anchorY).toBeCloseTo(Number(f.marker.getAttribute("cy")), 6);
    /* And the painted box lies strictly inside the intersection of the host, the
     * scroller and the viewport: all four sides. */
    const window_ = f.visibleWindow();
    expect(box.left + f.hostLeft).toBeGreaterThan(window_.left);
    expect(box.right + f.hostLeft).toBeLessThan(window_.right);
    expect(box.top + f.hostTop).toBeGreaterThan(window_.top);
    expect(box.bottom + f.hostTop).toBeLessThan(window_.bottom);
    /* Nothing was wrapped: the natural box already fits. */
    expect(f.tip.style.maxWidth).toBe("");
  });

  it("clamps to the scroller's visible edge, never the host's width", () => {
    /* The scroller is the visible window of the scrolled content and here it ends
     * 250px before the host does. A clamp written against the host's width would paint
     * the box into the part of the host nobody can see. */
    const f = tooltipFixture({ hostWidth: 600, scrollerRight: HOST_LEFT + 350, scroll: 40 });
    f.hover(2);
    const box = f.renderedBox();
    expect(box.right + f.hostLeft).toBeCloseTo(HOST_LEFT + 350, 6);
    expect(box.left + f.hostLeft).toBeGreaterThan(HOST_LEFT);
    /* 270 is the scroller's edge minus half the box; a host-width clamp would have
     * produced 520, which is the number this assertion exists to exclude. */
    expect(box.anchorX).toBeCloseTo(270, 6);
  });

  it("clamps to the viewport edge when the window is narrower than the chart", () => {
    const f = tooltipFixture({ hostWidth: 600, innerWidth: 300 });
    f.hover(2);
    const box = f.renderedBox();
    expect(box.right + f.hostLeft).toBeCloseTo(300, 6);
    expect(box.left + f.hostLeft).toBeGreaterThan(HOST_LEFT);
  });

  it.each([0, 2])("contains the fractional tooltip box at horizontal boundary %i", (index) => {
    const f = tooltipFixture({
      hostWidth: 600, scrollerRight: HOST_LEFT + 350, scroll: 40,
      natural: { width: 131.40625, height: 64.53125 },
    });
    /* These rounded offsets hid the overflow: using 131 instead of 131.40625
     * puts 0.203125px of the translated box outside either horizontal bound. */
    expect(f.tip.offsetWidth).toBe(131);
    expect(f.tip.offsetHeight).toBe(65);
    expect(f.tip.getBoundingClientRect().width).toBe(131.40625);
    expect(f.tip.getBoundingClientRect().height).toBe(64.53125);
    f.hover(index);
    const box = f.renderedBox();
    const window_ = f.visibleWindow();
    expect(box.left + f.hostLeft).toBeGreaterThanOrEqual(window_.left);
    expect(box.right + f.hostLeft).toBeLessThanOrEqual(window_.right);
    expect(box.top + f.hostTop).toBeGreaterThanOrEqual(window_.top);
    expect(box.bottom + f.hostTop).toBeLessThanOrEqual(window_.bottom);
    const edge = index === 0 ? "left" : "right";
    expect(box[edge] + f.hostLeft).toBe(window_[edge]);
    expect(f.tip.style.maxWidth).toBe("");
    const format = chartFormat();
    expect(f.tip.textContent).toBe(
      `${format.isoDate(SERIES[index].t)}\n${format.nf(SERIES[index].v)}`
    );
    expect(Number(f.marker.getAttribute("cx"))).toBe(f.svgX(index));
    expect(f.cross.getAttribute("x1")).toBe(f.marker.getAttribute("cx"));
    expect(f.cross.getAttribute("x2")).toBe(f.marker.getAttribute("cx"));
  });

  it("re-measures the fractional wrapped box at both vertical boundaries", () => {
    const f = tooltipFixture({
      hostWidth: 131.40625, innerHeight: HOST_TOP + 128,
      natural: { width: 400.40625, height: 40.53125 },
      wrapped: { height: 64.53125 },
    });
    for (const index of [0, 2]) {
      f.hover(index);
      expect(f.tip.style.maxWidth).toBe("131.40625px");
      expect(f.tip.style.whiteSpace).toBe("pre-wrap");
      expect(f.tip.style.overflowWrap).toBe("anywhere");
      expect(f.tip.offsetWidth).toBe(131);
      expect(f.tip.offsetHeight).toBe(65);
      const box = f.renderedBox();
      expect(box.width).toBe(131.40625);
      expect(box.height).toBe(64.53125);
      const window_ = f.visibleWindow();
      expect(box.left + f.hostLeft).toBeGreaterThanOrEqual(window_.left);
      expect(box.right + f.hostLeft).toBeLessThanOrEqual(window_.right);
      expect(box.top + f.hostTop).toBeGreaterThanOrEqual(window_.top);
      expect(box.bottom + f.hostTop).toBeLessThanOrEqual(window_.bottom);
      /* Rounding the wrapped height up to 65 still overflows the BOTTOM by
       * 0.0703125px. Reusing the natural height instead loses the TOP boundary. */
      const edge = index === 0 ? "top" : "bottom";
      expect(box[edge] + f.hostTop).toBe(window_[edge]);
      const format = chartFormat();
      expect(f.tip.textContent).toBe(
        `${format.isoDate(SERIES[index].t)}\n${format.nf(SERIES[index].v)}`
      );
      expect(Number(f.marker.getAttribute("cx"))).toBe(f.svgX(index));
      expect(f.cross.getAttribute("x1")).toBe(f.marker.getAttribute("cx"));
    }
  });

  it("falls back to offsets when the tooltip has no rendered rectangle", () => {
    const f = tooltipFixture({ hostWidth: 600, scroll: 40 });
    f.tip.getBoundingClientRect = () => rect(0, 0, 0, 0);
    f.hover(0);
    const box = f.renderedBox();
    expect(box.width).toBe(160);
    expect(box.height).toBe(40);
    expect(box.left + f.hostLeft).toBe(f.visibleWindow().left);
    expect(f.tip.style.maxWidth).toBe("");
  });

  it("holds the lifted box below the viewport's top edge when the host starts above it", () => {
    /* The page is scrolled so the host's top 300px are above the window: the box can
     * only be lifted within the part of the host the reader can see. */
    const f = tooltipFixture({ hostTop: -300 });
    f.hover(1);
    const box = f.renderedBox();
    /* Not one pixel above the window: the floor is where it stops. The box is taller
     * than the 30px of host that remain visible, so it overflows downward, where it is
     * still readable, rather than being reported as fitting. */
    expect(box.top + f.hostTop).toBeCloseTo(0, 6);
    expect(box.top + f.hostTop).toBeGreaterThanOrEqual(0);
    /* The data anchor really was unreachable, so this is the clamp and not the point. */
    expect(box.anchorY).not.toBeCloseTo(Number(f.marker.getAttribute("cy")), 3);
  });

  it("wraps a box wider than the window and re-measures the wrapped height", () => {
    /* A natural 400x40 box in a 350px window. The wrapped box is 350 wide AND TALLER,
     * and the vertical bounds are a function of that taller height: a placement that
     * kept the pre-wrap height would lift the box above the window. */
    const f = tooltipFixture({
      hostWidth: 350,
      natural: { width: 400, height: 40 },
      wrapped: { height: 96 },
    });
    /* The precondition: the declared box really is wider than the window. */
    expect(f.tip.offsetWidth).toBe(400);
    expect(f.tip.offsetHeight).toBe(40);
    f.hover(0);
    expect(Number.parseFloat(f.tip.style.maxWidth)).toBe(350);
    /* `pre-wrap`, never `normal`: the hard newlines survive. jsdom cannot RENDER the
     * difference, so this style contract is what carries that half of the claim. */
    expect(f.tip.style.whiteSpace).toBe("pre-wrap");
    expect(f.tip.style.overflowWrap).toBe("anywhere");
    const box = f.renderedBox();
    expect(box.height).toBe(96);
    expect(box.width).toBe(350);
    expect(box.top + f.hostTop).toBeCloseTo(HOST_TOP, 6);
    expect(box.top + f.hostTop).toBeGreaterThanOrEqual(HOST_TOP);
    expect(box.bottom + f.hostTop).toBeLessThanOrEqual(HOST_TOP + CHART_H);
    /* The wrap rewrites no text: the full string survives, newlines included. */
    const format = chartFormat();
    expect(f.tip.textContent).toBe(
      `${format.isoDate(SERIES[0].t)}\n${format.nf(SERIES[0].v)}`
    );
    expect(f.tip.textContent.split("\n")).toHaveLength(2);
  });

  it("centres a box that still cannot fit, instead of pinning it to one edge", () => {
    /* The residual the wrap cannot repair: a box the browser refuses to shrink to
     * `max-width`. Centring it overflows the window evenly instead of pushing all of
     * the loss onto one side. */
    const f = tooltipFixture({
      hostWidth: 350,
      natural: { width: 400, height: 40 },
      wrapped: { width: 360, height: 96 },
    });
    f.hover(0);
    const box = f.renderedBox();
    expect(box.width).toBe(360);
    expect(box.anchorX).toBeCloseTo(175, 6);
    expect(-box.left).toBeCloseTo(5, 6);
    expect(box.right - 350).toBeCloseTo(-box.left, 6);
  });

  it("resets its own wrapping constraints before measuring the next show", () => {
    const f = tooltipFixture({
      hostWidth: 350,
      natural: { width: 400, height: 40 },
      wrapped: { height: 96 },
    });
    f.hover(0);
    expect(f.tip.style.maxWidth).toBe("350px");
    expect(f.renderedBox().height).toBe(96);
    /* The host widens after a layout change, and the same tooltip node outlives it.
     * The natural box now fits, so the second show must measure the NATURAL box: a
     * constraint left over from the first show would keep reporting the old band's
     * width and the old wrapped height. */
    f.widen(700);
    f.hover(1);
    expect(f.tip.style.maxWidth).toBe("");
    expect(f.tip.style.whiteSpace).toBe("");
    expect(f.renderedBox().height).toBe(40);
    expect(f.renderedBox().width).toBe(400);
    expect(f.renderedBox().anchorX).toBe(f.svgX(1));
  });

  it("leaves the anchor at the point when there is no window to clamp into", () => {
    /* A zero-width host is what a hidden panel or a zero-width column looks like, and
     * it is also jsdom without stubs. A band with no width is not a window, so the
     * honest fallback is the requested anchor, unwrapped: clamping into it would report
     * a fit nobody can see. */
    const f = tooltipFixture({ hostWidth: 0 });
    f.hover(1);
    const box = f.renderedBox();
    expect(box.anchorX).toBe(f.svgX(1));
    expect(box.anchorY).toBeCloseTo(Number(f.marker.getAttribute("cy")), 6);
    expect(f.tip.style.maxWidth).toBe("");
    expect(f.tip.textContent).toContain("\n");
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

  /* ---------- the mobile tick-scale contract ---------- */

  /* A chart is ONE SVG with a viewBox drawn at `width: 100%`. Above the scroll
   * region's own minimum width the SVG fills the host; BELOW it the minimum wins,
   * so a phone renders the whole drawing scaled by `minimum / viewBox width` and a
   * tick is drawn at its font-size times that ratio. jsdom measures no layout, so
   * the ratio is DERIVED from the declarations that decide it -- the viewBox the kit
   * actually wrote into the document, and the minimum, the tick font size and the
   * root font size the page inlines -- rather than pinned as a rem count that can
   * drift away from the size it was chosen for. */
  const TICK_FLOOR_PX = 9;
  const ROOT_FONT_PX = 16; // CSS initial value; asserted below, not assumed
  /* The largest drawing the two-panel grid hosts. Every chart it renders takes the
   * kit's small default width, and the shared floor above is derived from a 900-unit
   * drawing -- so this is the boundary that makes `.grid2`'s narrower floor safe
   * rather than lucky. */
  const SMALL_DRAWING_MAX_UNITS = 430;
  /* The narrow phone the two-column KPI grid was verified at, and the ceiling the
   * narrow breakpoint must stay under: a query at or above this width would restack a
   * panel that already fitted. */
  const KNOWN_GOOD_PHONE_PX = 390;
  const NARROW_BREAKPOINT_CEILING_PX = 350;
  const BASE_STYLESHEET = readFileSync(join(REPORT, "shared", "base.css"), "utf-8");
  const TOKEN_STYLESHEET = readFileSync(join(REPORT, "shared", "tokens.css"), "utf-8");

  /* Every rule in a stylesheet, as `selector` (comments stripped, whitespace
   * removed) and `body`. Selecting by NORMALISED selector rather than by an escaped
   * regex keeps this readable and keeps a reformat from silently turning a lookup
   * into a no-op; a missing rule THROWS, because a test that derives its inputs must
   * not pass on nothing. */
  function rules(css) {
    return [...css.matchAll(/([^{}]+)\{([^{}]*)\}/g)].map((match) => ({
      selector: match[1].replace(/\/\*[\s\S]*?\*\//g, "").trim().replace(/\s+/g, ""),
      body: match[2],
    }));
  }

  function ruleBody(css, selector) {
    const key = selector.replace(/\s+/g, "");
    const rule = rules(css).find((candidate) => candidate.selector === key);
    if (rule === undefined) throw new Error(`no ${selector} rule`);
    return rule.body;
  }

  function declaration(body, property) {
    const value = new RegExp(`(?:^|;)\\s*${property}\\s*:\\s*([^;]+)`).exec(body)?.[1];
    if (value === undefined) throw new Error(`no ${property} declaration in ${body.trim()}`);
    return value.trim();
  }

  function declaredPx(value) {
    const match = /^(-?[\d.]+)(px|rem)$/.exec(value.trim());
    if (match === null) throw new Error(`unconvertible length: ${value}`);
    return Number(match[1]) * (match[2] === "rem" ? ROOT_FONT_PX : 1);
  }

  function tokenPx(name) {
    return declaredPx(declaration(ruleBody(TOKEN_STYLESHEET, ":root"), name));
  }

  /* A custom property used as a whole value, or a plain length. */
  function resolvedPx(value) {
    const token = /^var\(\s*(--[\w-]+)\s*\)$/.exec(value.trim());
    return token === null ? declaredPx(value) : tokenPx(token[1]);
  }

  /* The HORIZONTAL side of a padding shorthand: one value covers both sides, and
   * two or three keep it second (the vertical always leads). */
  function horizontalPaddingPx(shorthand) {
    const parts = shorthand.trim().split(/\s+/);
    return resolvedPx(parts.length === 1 ? parts[0] : parts[1]);
  }

  /* Which minimum applies to a chart is decided by WHERE the chart sits, because the
   * two-panel grid hosts the small drawings and carries its own narrower floor.
   * Resolving it per chart is what keeps the legibility check honest: measuring every
   * chart against whichever floor happens to come first in the sheet would credit a
   * grid chart with a floor it is not sized by. */
  function chartFloorSelector(svg) {
    return svg.closest(".grid2") === null
      ? ".chart-scroll > svg"
      : ".grid2 .chart-scroll > svg";
  }

  /* What the region's minimum does to ONE chart: it renders at the greater of the
   * host it is given and that minimum. */
  function tickScale(svg) {
    const fields = svg.getAttribute("viewBox").trim().split(/\s+/).map(Number);
    const [, , viewBoxWidth, viewBoxHeight] = fields;
    if (
      fields.length !== 4 ||
      !fields.every(Number.isFinite) ||
      viewBoxWidth <= 0 ||
      viewBoxHeight <= 0
    ) {
      throw new Error(`unusable viewBox: ${svg.getAttribute("viewBox")}`);
    }
    const host = svg.closest(".chart");
    const floorSelector = chartFloorSelector(svg);
    const tickPx = declaredPx(declaration(ruleBody(BASE_STYLESHEET, ".tick"), "font-size"));
    const minWidthPx = declaredPx(
      declaration(ruleBody(BASE_STYLESHEET, floorSelector), "min-width")
    );
    return {
      host: (host && host.id) || "an unnamed chart",
      floorSelector,
      viewBoxWidth,
      tickPx,
      minWidthPx,
      effectivePx: (tickPx * minWidthPx) / viewBoxWidth,
    };
  }

  /* The body of the at-rule that starts at `at`, by brace matching. `rules()` cannot
   * see into a media query, and a rule that exists only inside one is exactly what the
   * narrow-layout contract is about. */
  function mediaBodyAt(css, at) {
    const open = css.indexOf("{", at);
    let depth = 0;
    for (let index = open; index < css.length; index += 1) {
      if (css[index] === "{") depth += 1;
      else if (css[index] === "}") {
        depth -= 1;
        if (depth === 0) return css.slice(open + 1, index);
      }
    }
    throw new Error(`unterminated at-rule at ${at}`);
  }

  /* Every `max-width` query whose body touches `.kpis`, with the width it triggers
   * at. DERIVED from the sheet rather than pinned, so the breakpoint and the rule it
   * carries cannot drift apart -- a test that read a literal would keep passing after
   * the query moved. */
  function narrowKpisBreakpoints() {
    const found = [];
    const pattern = /@media\s*\(max-width:\s*([\d.]+)px\s*\)/g;
    let match;
    while ((match = pattern.exec(BASE_STYLESHEET)) !== null) {
      const body = mediaBodyAt(BASE_STYLESHEET, match.index);
      if (/\.kpis\s*\{/.test(body)) found.push({ px: Number(match[1]), body });
    }
    return found;
  }

  /* The column count `.kpis` is given inside a `min-width` query, found by scanning
   * that width's queries rather than by position: 900px appears several times in the
   * sheet (`.facts`, `.kpis`, `.kpis.wide`), so index order is not the contract. */
  function kpisColumnsInside(widthPx) {
    const pattern = new RegExp(`@media\\s*\\(min-width:\\s*${widthPx}px\\s*\\)`, "g");
    let match;
    while ((match = pattern.exec(BASE_STYLESHEET)) !== null) {
      const body = mediaBodyAt(BASE_STYLESHEET, match.index);
      if (/\.kpis\s*\{/.test(body) && !/\.kpis\.wide/.test(body)) {
        return declaration(ruleBody(body, ".kpis"), "grid-template-columns");
      }
    }
    throw new Error(`no ${widthPx}px query declaring .kpis`);
  }

  /* The content box a FULL-WIDTH chart is given at desktop: the wrap's own max width
   * less its horizontal padding and the panel's. `* { box-sizing: border-box }` is
   * what makes that max width the OUTER box the paddings come off -- the same
   * assumption the tooltip block above spells out and the desktop case asserts. */
  function widestChartHostPx() {
    const wrap = ruleBody(BASE_STYLESHEET, ".wrap");
    const panel = ruleBody(BASE_STYLESHEET, ".panel");
    return (
      declaredPx(declaration(wrap, "max-width")) -
      2 * horizontalPaddingPx(declaration(wrap, "padding")) -
      2 * horizontalPaddingPx(declaration(panel, "padding"))
    );
  }

    it("hosts each chart in a keyboard-reachable local scroll region", () => {
      /* A chart scaled to a phone-width column shrinks its tick text with it, so the
       * host scrolls locally and is reachable by keyboard; the viewBox and the
       * pointer mapping stay exactly as they were. */
      render(payload());
      const scroller = document.querySelector("#c-equity .chart-scroll");
      expect(scroller).not.toBeNull();
      expect(scroller.getAttribute("tabindex")).toBe("0");
      expect(scroller.getAttribute("role")).toBe("group");
      expect(scroller.getAttribute("aria-label")).toBeTruthy();
      expect(scroller.querySelector("svg").getAttribute("viewBox").startsWith("0 0 ")).toBe(true);
      expect(document.querySelector("#c-dd .chart-scroll")).not.toBeNull();
      expect(BASE_STYLESHEET).toMatch(/\.chart-scroll\s*\{[^}]*overflow-x:\s*auto/);
      /* The minimum is a derived quantity with its own contract below; this pins only
       * that the region still declares one, in whichever unit it chose. */
      expect(BASE_STYLESHEET).toMatch(/\.chart-scroll > svg\s*\{[^}]*min-width:\s*[\d.]+(rem|px)/);
    });

    it("keeps every chart tick readable at the width its own region's minimum renders", () => {
      /* The defect this pins: below the region's own minimum the MINIMUM decides the
       * scale, not the host, so a phone renders a 900-unit drawing at `minimum / 900`
       * -- the old 38rem floor drew its 10.5px tick at 7.09px. The floor is the size at
       * which a tabular tick is still legible, and it is checked against EVERY chart
       * because the floors are set per chart, not per page: the widest viewBox binds
       * the full-width floor, `.grid2`'s drawings are measured against their own, and
       * nothing here is measured against a floor it is not sized by. */
      render(payload());
      const scales = [...document.querySelectorAll(".chart-scroll > svg")].map(tickScale);
      expect(scales.length).toBeGreaterThan(0);
      for (const scale of scales) {
        expect(
          scale.effectivePx,
          `${scale.host}: ${scale.tickPx}px tick, ${scale.viewBoxWidth}-unit drawing, ` +
            `${scale.minWidthPx}px minimum from ${scale.floorSelector}`
        ).toBeGreaterThanOrEqual(TICK_FLOOR_PX);
      }
    });

    it("keeps the narrower floor for the small drawings the two-panel grid hosts", () => {
      /* The grid is a SECOND floor, and the reason it exists: the shared 49rem was
       * derived from a 900-unit drawing, and charging it to the 430-unit drawings
       * inside `.grid2` widened every one of them to 784px. 38rem is the floor those
       * charts were sized by before, and it still clears the tick floor with room --
       * so this pins BOTH halves: the grid's own floor is narrower than the
       * full-width one, and it is not narrower than legibility allows. The third
       * assertion is what makes the scope safe rather than lucky: a grid chart is
       * only entitled to the smaller floor while the grid genuinely hosts the small
       * drawings, so a full-width drawing landing in `.grid2` fails here. */
      render(payload());
      const gridFloor = declaredPx(
        declaration(ruleBody(BASE_STYLESHEET, ".grid2 .chart-scroll > svg"), "min-width")
      );
      const fullWidthFloor = declaredPx(
        declaration(ruleBody(BASE_STYLESHEET, ".chart-scroll > svg"), "min-width")
      );
      expect(gridFloor).toBeLessThan(fullWidthFloor);

      const gridScales = [...document.querySelectorAll(".grid2 .chart-scroll > svg")].map(tickScale);
      expect(gridScales.length).toBeGreaterThan(0);
      for (const scale of gridScales) {
        expect(scale.floorSelector).toBe(".grid2 .chart-scroll > svg");
        expect(scale.minWidthPx).toBe(gridFloor);
        expect(
          scale.viewBoxWidth,
          `${scale.host} is hosted by .grid2 and is not a small drawing`
        ).toBeLessThanOrEqual(SMALL_DRAWING_MAX_UNITS);
        expect(
          scale.effectivePx,
          `${scale.host}: ${scale.tickPx}px tick, ${scale.viewBoxWidth}-unit drawing, ` +
            `${scale.minWidthPx}px minimum`
        ).toBeGreaterThanOrEqual(TICK_FLOOR_PX);
      }
    });

    it("stacks the metrics panel into one column below the width two columns fit", () => {
      /* The defect this pins, and it is a DOCUMENT-level one: `.kpis` is
       * `repeat(2, 1fr)`, and `1fr` tracks carry an AUTOMATIC minimum, so two columns
       * of non-wrapping KPI values set a floor wider than the panel holding them --
       * measured at a 320px viewport, 317px of content in a 274px box, which scrolled
       * the page itself. The correction is ONE narrow breakpoint that changes the
       * track count and nothing else, and the contract is that it stays narrow: at
       * 390px the panel keeps the two columns it already had.
       *
       * Everything here is derived, including the breakpoint. The narrow query is
       * FOUND in the sheet rather than named by a literal, so the width and the rule
       * it carries are one fact; and the width is checked against the viewport that
       * already worked rather than against a copied number, so a query moved wider
       * fails instead of quietly restacking a phone that was fine. */
      render(payload());
      const metricsPanel = document.getElementById("kpis");
      expect(metricsPanel).not.toBeNull();
      expect(metricsPanel.classList.contains("kpis")).toBe(true);

      /* The base rule is what every width ABOVE the breakpoint inherits. */
      expect(declaration(ruleBody(BASE_STYLESHEET, ".kpis"), "grid-template-columns")).toBe(
        "repeat(2, 1fr)"
      );

      const narrow = narrowKpisBreakpoints();
      expect(narrow).toHaveLength(1);
      const [breakpoint] = narrow;
      expect(breakpoint.px).toBeLessThanOrEqual(NARROW_BREAKPOINT_CEILING_PX);
      expect(breakpoint.px).toBeLessThan(KNOWN_GOOD_PHONE_PX);

      /* Only the track count moves: not one KPI cell, label or value rule is in the
       * block, so the metrics and their labels are untouched by the stack. */
      const narrowRules = rules(breakpoint.body);
      expect(narrowRules.map((rule) => rule.selector)).toEqual([".kpis"]);
      expect(declaration(narrowRules[0].body, "grid-template-columns")).toBe("1fr");

      /* And the wider steps are all still there, unchanged. */
      expect(kpisColumnsInside(560)).toBe("repeat(3, 1fr)");
      expect(kpisColumnsInside(900)).toBe("repeat(6, 1fr)");
    });

    it("wraps the metrics note's unbreakable code path instead of scrolling the page", () => {
      /* The defect this pins is the one the track-count correction above LEAVES
       * BEHIND, and it is a DOCUMENT-level one: the metrics note embeds a dotted
       * Python path (`sec_metrics_note` in `copy_es.py`), which offers no break
       * opportunity anywhere inside it. Measured on a freshly emitted report at a
       * 320px viewport, ONCE `#kpis` was back inside its box (clientWidth 228 /
       * scrollWidth 228), this note measured clientWidth 230 / scrollWidth 295 with
       * `overflow: visible` -- so the document still scrolled.
       *
       * Three things are pinned, and the third is the one a wrap fix gets wrong.
       * The declaration is `anywhere` rather than `break-word`, because only
       * `anywhere` also shrinks the element's MIN-CONTENT width. The rule carries
       * WRAPPING AND NOTHING ELSE, so the identifier still reads character for
       * character -- a `content`, an ellipsis or a font change landing beside it is
       * a change to the text rather than to where its lines end. And the scope is the
       * note that is `#kpis`'s OWN next sibling rather than `.note.tight` at large,
       * because this is the one note whose prose embeds code. */
      render(payload());

      const metricsNote = document.getElementById("kpis").nextElementSibling;
      expect(metricsNote.tagName).toBe("P");
      expect(metricsNote.classList.contains("note")).toBe(true);
      expect(metricsNote.classList.contains("tight")).toBe(true);

      /* `ruleBody` throws when the selector matches nothing, so a rule deleted or
       * renamed fails here instead of silently passing on an empty body. */
      const wrapRule = ruleBody(BASE_STYLESHEET, "#kpis + .note.tight");
      expect(declaration(wrapRule, "overflow-wrap")).toBe("anywhere");

      /* WRAPPING AND NOTHING ELSE. The list is read off the rule rather than
       * restated, so it cannot drift from what the sheet actually declares; what it
       * refuses is any second property at all, which is what keeps the fix a
       * reflow rather than an edit to the code path it reflows. */
      const wrapDeclarations = wrapRule
        .split(";")
        .map((part) => part.split(":")[0].trim())
        .filter((part) => part.length > 0);
      expect(wrapDeclarations).toEqual(["overflow-wrap"]);

      /* The code path belongs to the emitted HTML, not to the script: `page.js`
       * never writes this note (it has no id and no selector reaches it), so nothing
       * at runtime can substitute or trim the token the stylesheet reflows. */
      expect(metricsNote.textContent).toBe("");

      /* The scope, measured against the document rather than trusted: the selector
       * resolves to exactly this note, and to none of its `.note.tight` siblings. */
      const scoped = [...document.querySelectorAll("#kpis + .note.tight")];
      expect(scoped).toEqual([metricsNote]);

      const otherNotes = [...document.querySelectorAll(".note.tight")].filter(
        (note) => note !== metricsNote
      );
      expect(otherNotes.length).toBeGreaterThan(0);
      for (const note of otherNotes) {
        expect(
          note.matches("#kpis + .note.tight"),
          `${note.id || note.className} must not be reflowed by the metrics-note rule`
        ).toBe(false);
      }
    });

    it("leaves a full-width desktop chart's sizing to its host, not to the minimum", () => {
      /* The other side of the same contract, and the reason the floor stops where it
       * does: a minimum ABOVE the desktop content box would push a full-width chart
       * into horizontal scroll on a desktop, which is a layout change nobody asked
       * for. The two assertions above the bound hold the derivation itself up --
       * border-box is what makes the wrap's max width the OUTER box the paddings come
       * off, and no report stylesheet declaring a root font size is what makes 16px
       * the rem the floor is measured in. */
      render(payload());
      expect(declaration(ruleBody(BASE_STYLESHEET, "*"), "box-sizing")).toBe("border-box");
      const rootRules = [...rules(TOKEN_STYLESHEET), ...rules(BASE_STYLESHEET)].filter(
        (rule) => rule.selector === ":root" || rule.selector === "html"
      );
      expect(rootRules.length).toBeGreaterThan(0);
      expect(rootRules.some((rule) => /(?:^|;)\s*font-size\s*:/.test(rule.body))).toBe(false);

      const host = widestChartHostPx();
      const { minWidthPx, tickPx, viewBoxWidth } = tickScale(
        document.querySelector("#c-equity .chart-scroll > svg")
      );
      expect(host).toBeGreaterThan(minWidthPx);
      expect((tickPx * host) / viewBoxWidth).toBeGreaterThanOrEqual(TICK_FLOOR_PX);
    });

    it("tracks the drawing it is given instead of clearing the floor by construction", () => {
      /* Negative control for the two cases above. The same chart node with a WIDER
       * viewBox must breach the floor and the untouched one must not, so what is
       * being measured is the drawing rather than the fact that some chart rendered.
       * The last two lines hold up the other half of the same claim: a derivation that
       * silently read nothing -- a selector that stopped matching, a unit it cannot
       * convert -- would satisfy every assertion above. */
      render(payload());
      const svg = document.querySelector("#c-equity .chart-scroll > svg");
      const declared = svg.getAttribute("viewBox");
      expect(tickScale(svg).effectivePx).toBeGreaterThanOrEqual(TICK_FLOOR_PX);
      svg.setAttribute("viewBox", `0 0 1200 ${declared.trim().split(/\s+/)[3]}`);
      expect(tickScale(svg).effectivePx).toBeLessThan(TICK_FLOOR_PX);
      svg.setAttribute("viewBox", declared);
      expect(tickScale(svg).effectivePx).toBeGreaterThanOrEqual(TICK_FLOOR_PX);
      expect(() => ruleBody(BASE_STYLESHEET, ".no-such-selector")).toThrow(/no \.no-such-selector rule/);
      expect(() => declaredPx("10.5em")).toThrow(/unconvertible length/);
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

/* ---------------- the retained-extension role panel ---------------- */

/* One published role entry, shaped exactly like the projection's output: the
 * scope the read was resolved for, the identity the retained payload
 * restates on itself, and the payload. Built here rather than fetched,
 * because this page's job is to RENDER an entry -- resolving one is the
 * reader's, and a page that resolved its own would be reading the database
 * from a file that ships with no database at all. */
function metric(overrides = {}) {
  return {
    registry: "native_snapshot", identifier: "native_total_trades",
    meaning: "Total Trades:", unit: "count", source: "native_mt5",
    basis: "native_total_trades", formula_version: "backtest-snapshot-v1",
    curve_basis: "not_applicable", count_basis: "closing_deal_rows",
    window_basis: "full_report_window", value: 57, status: "available",
    reason: "source_evidenced", currency: null, sample_size: 57,
    sample_basis: "source_deal_rows", quality_flags: [],
    native_traces: [
      { source_label: "Total Trades:", raw_value: "57", row_index: 3, cell_index: 1 },
    ],
    ...overrides,
  };
}

const SUMMARY_NUMERIC = [
  ["net_profit", 7.0, "account_currency", "closing_deal_rows", "USD"],
  ["gross_profit", 12.0, "account_currency", "closing_deal_rows", "USD"],
  ["gross_loss", -5.0, "account_currency", "closing_deal_rows", "USD"],
  ["profit_factor", 2.4, "ratio", "closing_deal_rows", null],
  ["return_to_max_drawdown", 1.4, "ratio", "not_applicable", null],
  ["trade_count", 2, "count", "closing_deal_rows", null],
  ["deal_count", 4, "count", "reported_deal_rows", null],
  ["max_drawdown", 5.0, "account_currency", "not_applicable", "USD"],
  ["max_drawdown_percent", 0.05, "percent", "not_applicable", null],
  ["max_stagnation_days", 3.0, "days", "not_applicable", null],
  ["expected_payoff", 3.5, "account_currency", "closing_deal_rows", "USD"],
  ["win_rate_percent", 50.0, "percent", "closing_deal_rows", null],
  ["average_win", 12.0, "account_currency", "winning_closing_deal_rows", "USD"],
  ["average_loss", -5.0, "account_currency", "losing_closing_deal_rows", "USD"],
  ["final_balance", 100007.0, "account_currency", "not_applicable", "USD"],
];

const SUMMARY_TIME = [
  ["first_trade_at", "2024-01-06 00:00:00"],
  ["last_trade_at", "2024-01-14 00:00:00"],
  ["balance_series_starts_at", "2024-01-05 00:00:00"],
  ["balance_series_ends_at", "2024-01-14 00:00:00"],
];

function summary(overrides = {}) {
  return {
    available: true,
    unavailable_reason: null,
    values: SUMMARY_NUMERIC.map(([field, value, unit, population, currency]) => ({
      field, value, status: "available", reason: "reused_rtb_derivation",
      unit, basis: "performance-summary-v1", population, currency,
    })),
    timestamps: SUMMARY_TIME.map(([field, value]) => ({
      field, value, status: "available", reason: "broker_server_naive_clock",
      clock: "broker_server_naive_unknown_offset",
    })),
    time_context: {
      clock: "broker_server_naive_unknown_offset",
      clock_reason: "the_report_carries_naive_broker_server_stamps",
      window_from: "2024-01-01", window_to: "2024-12-31",
      window_status: "available", window_reason: "declared_by_the_caller",
    },
    ...overrides,
  };
}

function roleEntry() {
  return {
    role: "initial_is",
    label: "IS inicial M1",
    stage: "in-sample",
    scoped_candidate_db_id: 12,
    scoped_candidate_id: "cand-001",
    backtest_id: 41,
    run_identity: "run-0001",
    attempt_identity: null,
    scoped_attempt_identity: null,
    availability: "available",
    unavailable_reason: null,
    unavailable_detail: null,
    authentication: { available: false, status: "unavailable", limitation: "recorded_only" },
    snapshot: {
      available: true,
      unavailable_reason: null,
      identity: {
        candidate_id: "cand-001", run_identity: "run-0001", stage: "in-sample",
        role: "initial_is", attempt_identity: null,
        schema_version: 1, calculation_version: "backtest-snapshot-v1",
        rich_calculation_version: "backtest-rich-v1",
      },
      evidence: {
        report_sha256: "a".repeat(64),
        retained_raw_report: true,
        raw_report_byte_length: 4096,
        raw_report_sha256: "b".repeat(64),
        evidence_locator: "C:/MT5/Research-01/report.htm",
        snapshot_content_sha256: "c".repeat(64),
        rich_content_sha256: "d".repeat(64),
        snapshot_created_at_utc: "2026-08-04T10:00:00+00:00",
        recorded_at_utc: "2026-08-04T10:00:05+00:00",
        persisted_generations: 1,
      },
      context: {
        model: { value: 1, status: "available", reason: "source_evidenced", source_ref: "row 4" },
        timeframe: { value: "D1", status: "available", reason: "source_evidenced", source_ref: null },
        configured_start: { value: "2024-01-01", status: "available", reason: "source_evidenced", source_ref: null },
        configured_end: { value: "2024-12-31", status: "available", reason: "source_evidenced", source_ref: null },
        configured_clock: { value: "broker_server_naive_unknown_offset", status: "available", reason: "source_evidenced", source_ref: null },
        report_symbol: { value: "EURUSD", status: "available", reason: "source_evidenced", source_ref: null },
        report_expert: { value: "RtbProbe", status: "available", reason: "source_evidenced", source_ref: null },
        report_period: { value: "D1", status: "available", reason: "source_evidenced", source_ref: null },
        report_timeframe: { value: "D1", status: "available", reason: "source_evidenced", source_ref: null },
        report_window_start: { value: "2024-01-01", status: "available", reason: "source_evidenced", source_ref: null },
        report_window_end: { value: "2024-12-31", status: "available", reason: "source_evidenced", source_ref: null },
        observed_start: { value: "2024-01-06", status: "available", reason: "source_evidenced", source_ref: null },
        observed_end: { value: "2024-01-14", status: "available", reason: "source_evidenced", source_ref: null },
        observed_clock: { value: "broker_server_naive_unknown_offset", status: "available", reason: "source_evidenced", source_ref: null },
        currency: { value: "USD", status: "available", reason: "source_evidenced", source_ref: null },
        code_identity: { value: "sha256:deadbeef", status: "available", reason: "source_evidenced", source_ref: null },
        dataset_identity: { value: "EURUSD-D1-2024", status: "available", reason: "source_evidenced", source_ref: null },
        receipt_reference: { value: "receipt-9", status: "available", reason: "source_evidenced", source_ref: null },
        risk_sizing: { value: "fixed_cash_risk", status: "available", reason: "source_evidenced", source_ref: null },
        authentication: { value: "attempt_attested", status: "available", reason: "source_evidenced", source_ref: null },
        profile_identity: { value: "profile-42", status: "available", reason: "source_evidenced", source_ref: null },
        parameters_json: { value: "{\"fast\": 7}", status: "available", reason: "source_evidenced", source_ref: null },
      },
      groups: [
        { key: "trades", label: "Operaciones, deals y tramos", metrics: [metric()] },
      ],
      panels: [
        {
          key: "year_buckets", label: "Resultado por año", kind: "buckets",
          status: "available", reason: "domain_buckets_including_empty_ones", references: [],
          flags: [{ identifier: "has_empty_bucket", meaning: "Hay tramos vacíos",
            value: true, status: "available", reason: "evidenced_boolean" }],
          rows: [{ key: "2024", label: "2024", is_empty: false,
            measures: [{ name: "net", unit: "account_currency", value: 7.0,
              status: "available", reason: "attributed_paired_net_sum" }] }],
        },
      ],
      summary: summary(),
      notes: ["Extensión escrita por la ejecución inicial."],
    },
  };
}

/* The three roles this contract binds to a stage, each with the stage the page
 * must find and the label the projection publishes for it. A page that renders
 * one role and refuses another is not a page that supports the contract, so
 * every member is rendered rather than the first one twice. */
const ROLE_ENVELOPES = [
  { role: "initial_is", label: "IS inicial M1", stage: "in-sample", attempt: null },
  { role: "selected_is", label: "IS revalidado", stage: "winner-revalidation", attempt: "attempt-7" },
  { role: "final_oos", label: "OOS final", stage: "out-of-sample", attempt: "attempt-9" },
];

/* The SAME fixture entry, re-bound to another role. Every spelling of the
 * identity moves together -- the entry's own role, stage and attempt, the
 * retained identity's, and (through `pageWithRole`) the page's stage -- because
 * a record that moved only some of them is a self-contradicting one, which the
 * identity guard rightly refuses. */
function rebindRole(entry, envelope) {
  entry.role = envelope.role;
  entry.label = envelope.label;
  entry.stage = envelope.stage;
  entry.attempt_identity = envelope.attempt;
  entry.scoped_attempt_identity = envelope.attempt;
  entry.snapshot.identity.role = envelope.role;
  entry.snapshot.identity.stage = envelope.stage;
  entry.snapshot.identity.attempt_identity = envelope.attempt;
  return entry;
}

function attached(entry) {
  return { available: true, unavailable_reason: null, unavailable_detail: null, entry };
}

function pageWithRole(entry, identity = {}, block = null) {
  const base = payload();
  return payload({
    identity: { ...base.identity, ...identity },
    role_snapshot: block || attached(entry),
  });
}

/* The GENUINELY captured chain the backend ODD run published for THIS checkout.
 *
 * One real three-role funnel drive (fake external MT5 ONLY) whose temporary database
 * was closed and reopened, whose two endpoints were read through the real HTTP
 * surface. These tests render THOSE entries rather than an entry invented here, so
 * this page is pinned to the same observation the React dossier and the narrative
 * page are pinned to.
 *
 * WHERE THE ARTIFACT COMES FROM, in this order -- and the order IS the point:
 *   1. `RTB_U4B_REOPEN_PROOF`: an EXPLICIT override naming a full capture. A missing
 *      file here FAILS; it is never silently replaced by the committed core, because
 *      "the artifact named is not the artifact read" is the one thing this boundary
 *      must not absorb.
 *   2. `RTB_U4B_REOPEN_PROOF_CORE`: names the CORE the fallback reads, so a control can
 *      make the fallback unreachable without deleting anything. A missing file FAILS
 *      here for the same reason.
 *   3. Otherwise the vitest global setup PROVISIONS a complete capture through the committed
 *      producer step and hands it to this suite (`frontend/test/u4b-proof-global-setup.ts`),
 *      so gate mode is on: an absent heavy section is REFUSED, never skipped. The committed
 *      core is the OFFLINE path, selected by `RTB_U4B_REOPEN_PROOF_CORE`; there the three
 *      multi-megabyte sections (`lifecycle_cases`, `pages`, `narrative_blocks`) and every
 *      machine-local absolute path are absent, so the labels that read one SKIP -- see
 *      `requireSection`, whose reason names the command that restores them.
 * No third observation enters by either route: every byte of both artifacts came from
 * that one real drive. */
const REOPEN_PROOF_CORE = [
  "backend", "tests", "fixtures", "reopen_proof", "u4b-reopen-proof-core.json",
];
/* ONE command restores the full coverage, and every skip and refusal in this file quotes it:
 * the committed runner produces a COMPLETE capture and runs all four surfaces against it
 * with ZERO skips. A skip here is therefore never the end of the story -- it names this. */
const RUN_REOPEN_PROOF = "./.venv/Scripts/python.exe scripts/reopen_proof_run.py";

function reopenProofCorePath() {
  const declared = process.env.RTB_U4B_REOPEN_PROOF_CORE;
  if (declared) {
    if (!existsSync(declared)) {
      throw new Error(
        `RTB_U4B_REOPEN_PROOF_CORE names ${declared}, which is not a file; a declared path is `
        + "never silently replaced by the committed core.",
      );
    }
    return declared;
  }
  for (const base of [process.cwd(), join(process.cwd(), "..")]) {
    const candidate = join(base, ...REOPEN_PROOF_CORE);
    if (existsSync(candidate)) return candidate;
  }
  return null;
}

function reopenProofPath() {
  const declared = process.env.RTB_U4B_REOPEN_PROOF;
  if (declared) {
    if (!existsSync(declared)) {
      throw new Error(
        `RTB_U4B_REOPEN_PROOF names ${declared}, which is not a file; an explicit override is `
        + "never replaced by the committed core fixture.",
      );
    }
    return declared;
  }
  const core = reopenProofCorePath();
  if (core !== null) return core;
  throw new Error(
    "the after-reopen proof did not resolve: RTB_U4B_REOPEN_PROOF is unset and the committed "
    + `core ${REOPEN_PROOF_CORE.join("/")} was not found from the Vitest root. Run the `
    + `complete capture with: ${RUN_REOPEN_PROOF}`,
  );
}

let capturedProofCache = null;

function capturedProof() {
  if (capturedProofCache) return capturedProofCache;
  capturedProofCache = JSON.parse(readFileSync(reopenProofPath(), "utf8"));
  return capturedProofCache;
}

/* The three multi-megabyte sections the committed core does NOT carry.
 *
 * A label that reads an ABSENT section SKIPS here, naming the command that runs the complete
 * capture, instead of failing on data a checkout deliberately does not ship. The skip is not
 * a silent gap: `scripts/reopen_proof_run.py` runs this whole suite against a complete
 * capture with zero skips, and that is what the reason tells the reader to run.
 *
 * GATE MODE IS THE OPPOSITE ANSWER, on purpose. When the vitest global setup provisioned the
 * capture for this run (`frontend/test/u4b-proof-global-setup.ts`), the artifact was verified
 * COMPLETE before any suite started, so an absent section means the artifact the labels were
 * handed is not the one that was verified -- and a skip there would be the hole `npm test`
 * exists to close. It REFUSES instead: never a skip, never a weakened assertion. */
function gateMode() {
  return process.env.RTB_U4B_REOPEN_PROOF_GATE === "1";
}

function requireSection(context, capture, section) {
  if (capture[section] === undefined) {
    if (gateMode()) {
      throw new Error(
        `the gate's capture omits capture.${section}, which this label requires. In gate `
        + "mode the artifact is verified COMPLETE before the suites run, so a missing section "
        + "here means the artifact the labels were handed is not that capture: "
        + `${process.env.RTB_U4B_REOPEN_PROOF}. A skip on this path is never the answer.`,
      );
    }
    context.skip(
      `the committed core fixture omits capture.${section}; that section is only in the `
      + `complete capture. Run it with: ${RUN_REOPEN_PROOF}`,
    );
  }
}

/* THE GATE'S OWN REFUSALS, PROVED HERE BESIDE THE SUITE THAT DEPENDS ON THEM.
 *
 * `npm test` is the normal applicable gate, and this suite's three captured-entry labels read a
 * heavy section the committed core omits. The gate therefore provisions a complete capture and
 * refuses to skip -- and these are its three refusal branches: an absent required section, a
 * producer step that failed, and a required label reported skipped. Each one injects its own
 * input (a fake context, a fake command result, a fabricated report) and runs in milliseconds.
 * No real producer is spawned per control, and no control stands in for the executed end-to-end
 * refusals recorded in `odd/tasks/model1-is-results.md`. */
describe("the gate handoff that hands this suite its capture", () => {
  it("refuses a section this label requires, and still skips it on the offline core", () => {
    const skipped = [];
    const context = { skip: (why) => skipped.push(why) };
    const previous = process.env.RTB_U4B_REOPEN_PROOF_GATE;
    try {
      process.env.RTB_U4B_REOPEN_PROOF_GATE = "1";
      expect(() => requireSection(context, {}, "pages")).toThrow(/the gate's capture omits/);
      expect(skipped).toEqual([]);
      /* The documented offline tier is unchanged by gate mode being available: a run that
       * deliberately reads the committed core still SKIPS the section it does not carry. */
      process.env.RTB_U4B_REOPEN_PROOF_GATE = "0";
      requireSection(context, {}, "pages");
      expect(skipped).toHaveLength(1);
      expect(skipped[0]).toContain("committed core fixture omits");
      expect(skipped[0]).toContain("pages");
    } finally {
      if (previous === undefined) delete process.env.RTB_U4B_REOPEN_PROOF_GATE;
      else process.env.RTB_U4B_REOPEN_PROOF_GATE = previous;
    }
  });

  it("refuses to hand this suite a capture the producer step did not produce", () => {
    const calls = [];
    const refusing = {
      status: 3,
      stdout: "",
      stderr: "synthetic producer refusal",
    };
    expect(
      () => provisionGateCapture({
        repoRoot: resolve(process.cwd(), ".."),
        gateDir: join(process.cwd(), "..", ".rtb-oos-visual-check", "gate-capture-01"),
        python: "python.exe",
        runner: (argv, cwd) => {
          calls.push({ argv: [...argv], cwd });
          return refusing;
        },
        reuse: null,
      }),
    ).toThrow(/exited 3/);
    expect(calls).toHaveLength(1);
    expect(calls[0].cwd).toBe(resolve(process.cwd(), ".."));
    expect(calls[0].argv.join(" ")).toContain("reopen_proof_run.py --gate-capture");
  });

  it("fails when a label the gate requires was reported skipped", () => {
    /* The verdict is a pure function of the machine-readable report and the derived list, so a
     * skipped required label is refused without running a suite or a producer. */
    const repoRoot = resolve(process.cwd(), "..");
    const suite = "frontend/report/backtest/page.test.js";
    const required = [
      { section: "pages", suite, label: "renders the genuinely captured chain's own entries" },
      { section: "pages", suite, label: "never reads an absence as a zero, and keeps a measured zero a zero" },
    ];
    const report = {
      testResults: [{
        name: join(repoRoot, "frontend", "report", "backtest", "page.test.js"),
        assertionResults: [
          { title: required[0].label, status: "passed" },
          { title: required[1].label, status: "skipped" },
        ],
      }],
    };
    const verdict = evaluateGateReport(report, required, repoRoot);
    expect(verdict.ok).toBe(false);
    expect(verdict.offenders.map((entry) => `${entry.status} ${entry.label}`)).toEqual([
      `skipped ${required[1].label}`,
    ]);
  });
});

/* The CALLER-declared context facts the contract itself enumerates.
 *
 * Read from `RunContext`'s own source rather than from a second hand-kept list, so a
 * fact added upstream has to reach this page instead of quietly losing its coverage. */
function contractContextFields() {
  let source = null;
  for (const base of [process.cwd(), join(process.cwd(), "..")]) {
    const candidate = join(base, "backend", "src", "rtb", "backtest_snapshot_contract.py");
    if (existsSync(candidate)) {
      source = readFileSync(candidate, "utf8");
      break;
    }
  }
  if (source === null) {
    throw new Error("the role contract file was not found from the Vitest root");
  }
  const body = /class RunContext\(_Frozen\):\r?\n([\s\S]*?)\r?\nclass /.exec(source)?.[1] ?? "";
  return [...body.matchAll(/^ {4}([a-z_]+):/gm)].map((match) => match[1]);
}

/* The page's own text for one persisted fact, per `factValueText`: only an
 * `available` fact carries a value, and an unevidenced one is a dash whose own status
 * and reason say why. Never a zero and never another run's number. */
function pageFactValueText(fact) {
  if (!fact || fact.status !== "available") return "—";
  if (fact.value !== null && typeof fact.value === "object") return JSON.stringify(fact.value);
  if (typeof fact.value === "boolean") return fact.value ? "sí" : "no";
  return String(fact.value);
}

/* The visible text of one measured value, with the page's OWN nested labels removed (the
 * unit label and the currency are drawn inside the same cell). Nothing is recomputed. */
function visibleMeasured(cell) {
  const clone = cell.cloneNode(true);
  clone.querySelectorAll("small").forEach((node) => node.remove());
  return clone.textContent ?? "";
}

/* The numeric display grammar this page declares, and the ONLY text a value may be read from.
 *
 * The grammar is evidenced by this file's own fixtures and assertions: a count is printed as
 * its own integer ("57"), a grouped integer keeps "." as the thousands separator (the retained
 * byte length is asserted as "4.096"), decimals use "," (the measured zero of the trade count
 * is asserted as exactly "0"), and every grouped figure is printed in groups of three. The one
 * optional suffix is the metric's OWN currency, appended by this renderer exactly when the
 * payload records one. A cell holding a blank, an em-dash, a word, a malformed separator
 * ("1.2.3", "12,34,56"), a third decimal, a suffix that is not this metric's currency, or any
 * text that merely CONTAINS a digit ("abc0xyz") is refused -- never parsed, and never read as
 * a fabricated zero. Nothing is calculated here: the returned number is the text the page
 * drew, and the caller compares it against the payload's own value. */
function visibleNumber(text, metric) {
  /* The DECLARED grammar of this page's OWN formatter (`RTBFormat.nf`, locale es-AR):
   * a four-digit number is printed UNGROUPED ("1525") while five digits and up are grouped
   * in threes ("12.345,50"), decimals use "," and a count carries none. Both numerals are
   * therefore accepted, and a grouped one is accepted only when EVERY group past the first
   * is exactly three digits. A blank, an em-dash, a word, a malformed separator, a third
   * decimal, a suffix that is not this metric's own currency, or any text that merely
   * CONTAINS a digit ("abc0xyz") is refused rather than parsed. */
  const value = String(text);
  const currency = metric && metric.currency ? ` ${metric.currency}` : "";
  let body = value;
  if (currency && value.endsWith(currency)) {
    body = value.slice(0, value.length - currency.length);
  } else if (/[A-Za-z]/.test(value)) {
    return null;
  }
  const decimals = metric && metric.unit === "count" ? "" : "(?:,\\d{1,2})?";
  const numeral = "(?:\\d+|\\d{1,3}(?:\\.\\d{3})+)";
  if (!new RegExp(`^-?${numeral}${decimals}$`).test(body)) return null;
  return Number(body.replace(/\./g, "").replace(",", "."));
}

function expectVisibleValue(cellText, metric) {
  const text = String(cellText);
  if (metric.status !== "available") {
    expect(text.startsWith("—")).toBe(true);
    expect(text).not.toMatch(/[0-9]/);
    return;
  }
  const visible = visibleNumber(text, metric);
  expect(visible, `no numeric value was displayed for ${text}`).not.toBeNull();
  if (metric.unit === "count") {
    expect(Number.isInteger(metric.value)).toBe(true);
    expect(visible).toBe(metric.value);
    return;
  }
  // Two decimals is what this renderer prints for money, ratio, days and percent.
  expect(Math.abs(visible - metric.value)).toBeLessThanOrEqual(0.005);
}

/* The stand-alone page's OWN number formatter, built from the same source the page inlines.
 *
 * Calling the real formatter here makes the grammar control an assertion about the renderer
 * rather than about literals this test remembered: `RTBFormat.nf` is what draws every value
 * those helpers read back. */
function pageNumberFormatter() {
  // eslint-disable-next-line no-new-func
  return new Function(`${FORMAT_JS}; return RTBFormat;`)().nf;
}

function rolePanel() {
  const panel = document.getElementById("panel-role-snapshot");
  expect(panel.hidden).toBe(false);
  return panel;
}

/* The refusal a payload written under a contract version this view cannot read
 * produces, with the three things that must hold together: the state, the
 * persisted reason token, and the ABSENCE of every value the extension would
 * otherwise have drawn. The absence is the point -- a guard that reports itself
 * and then renders the fields it recognized is not a guard. */
function versionRefusalBlock() {
  const panel = rolePanel();
  const block = panel.querySelector('[data-role-snapshot-state="unsupported"]');
  expect(block).not.toBeNull();
  expect(block.getAttribute("data-role-snapshot-reason"))
    .toBe("retained_extension_version_is_unsupported_by_this_build");
  const text = panel.textContent;
  expect(text).not.toContain("57");
  expect(text).not.toContain("profile-42");
  expect(text).not.toContain("Beneficio neto");
  expect(text).not.toContain("fuente: native_mt5");
  expect(panel.querySelectorAll(".snapshot-summary-values .snapshot-row")).toHaveLength(0);
  return block;
}

/* The nonvacuous precondition every version case needs: on the UNTAMPERED
 * entry this fixture really renders the retained metric, the persisted context
 * fact, the summary rows and the contract versions, so "no value after the
 * tamper" is evidence about the guard rather than about a fixture that never
 * had a value to lose. */
function expectSupportedValuesRendered() {
  const panel = rolePanel();
  expect(
    panel.querySelector('[data-metric="native_total_trades"] .snapshot-metric-value')
      .textContent
  ).toContain("57");
  expect(panel.querySelector('[data-key="profile_identity"] .snapshot-value').textContent)
    .toBe("profile-42");
  expect(panel.querySelectorAll(".snapshot-summary-values .snapshot-row")).toHaveLength(15);
  expect(panel.querySelector('[data-key="contract"]').textContent).toContain("esquema 1");
}

/* ONE fresh, otherwise supported entry with exactly one thing moved, rendered
 * after the untampered fixture has been shown to render its values. */
function renderTampered(mutate) {
  render(pageWithRole(roleEntry()));
  expectSupportedValuesRendered();
  const entry = roleEntry();
  mutate(entry);
  render(pageWithRole(entry));
  return versionRefusalBlock();
}

describe("the retained-extension role panel", () => {
  beforeEach(() => {
    document.body.innerHTML = "";
  });

  it("states the absence of an attached entry instead of showing nothing", () => {
    /* The ordinary historical report. Its absence is a FACT with a reason,
     * not an empty panel and not a silent one. */
    render(payload());
    const panel = rolePanel();
    const block = panel.querySelector("[data-role-snapshot-state]");
    expect(block.getAttribute("data-role-snapshot-state")).toBe("absent");
    expect(block.getAttribute("data-role-snapshot-reason")).toBe("no_entry_attached");
    expect(block.textContent).toContain("no retuvo una extensión");
    expect(block.textContent).toContain("role_snapshot_not_supplied");
  });

  it("renders the role, its scope and the evidenced execution model", () => {
    render(pageWithRole(roleEntry()));
    const panel = rolePanel();
    const block = panel.querySelector('[data-role-snapshot-state="detail"]');
    expect(block).not.toBeNull();
    expect(block.textContent).toContain("IS inicial M1");
    expect(block.textContent).toContain("cand-001");
    expect(block.textContent).toContain("fila interna: 12");
    expect(block.textContent).toContain("run-0001");
    // The MODEL comes from the retained context fact, never from the phase
    // the entry belongs to.
    const model = block.querySelector('[data-key="model"]');
    expect(model.textContent).toContain("Modelo observado");
    expect(model.querySelector(".snapshot-value").textContent).toBe("1");
  });

  ROLE_ENVELOPES.forEach((envelope) => {
    it(`renders the supported ${envelope.role} envelope with its own values`, () => {
      render(pageWithRole(rebindRole(roleEntry(), envelope), { stage: envelope.stage }));
      const block = rolePanel().querySelector('[data-role-snapshot-state="detail"]');
      expect(block).not.toBeNull();
      expect(block.textContent).toContain(envelope.label);
      /* Three values that must survive every role: the retained metric, and the
       * two persisted context facts this page used to withhold. */
      expect(
        block.querySelector('[data-metric="native_total_trades"] .snapshot-metric-value')
          .textContent
      ).toContain("57");
      expect(
        block.querySelector('[data-key="profile_identity"] .snapshot-value').textContent
      ).toBe("profile-42");
      expect(
        block.querySelector('[data-key="parameters_json"] .snapshot-value').textContent
      ).toBe('{"fast": 7}');
    });
  });

  it("never invents a model the retained context does not evidence", () => {
    const entry = roleEntry();
    entry.snapshot.context.model = {
      value: null, status: "unavailable",
      reason: "native_period_not_supported", source_ref: null,
    };
    render(pageWithRole(entry));
    const block = rolePanel().querySelector('[data-key="model"]');
    expect(block.querySelector(".snapshot-value").textContent).toBe("—");
    expect(block.textContent).toContain("native_period_not_supported");
    expect(block.textContent).not.toMatch(/\bM4\b/);
  });

  it("copies each metric's source, population, sample and native traces", () => {
    render(pageWithRole(roleEntry()));
    const card = rolePanel().querySelector('[data-metric="native_total_trades"]');
    expect(card.querySelector(".snapshot-metric-value").textContent).toContain("57");
    expect(card.textContent).toContain("Recuento");
    expect(card.textContent).toContain("fuente: native_mt5");
    expect(card.textContent).toContain("registro: native_snapshot");
    expect(card.textContent).toContain("población: closing_deal_rows");
    expect(card.textContent).toContain("muestra: n = 57");
    expect(card.textContent).toContain("Total Trades: = «57»");
    expect(card.textContent).toContain("fila 3, celda 1");
    expect(card.textContent).toContain("source_evidenced");
  });

  it("renders the whole 19-field summary with the clock it was read on", () => {
    render(pageWithRole(roleEntry()));
    const panel = rolePanel();
    expect(panel.querySelectorAll(".snapshot-summary-values .snapshot-row")).toHaveLength(15);
    expect(panel.querySelectorAll(".snapshot-summary-times .snapshot-row")).toHaveLength(4);
    const net = panel.querySelector('[data-key="net_profit"]');
    expect(net.textContent).toContain("Beneficio neto");
    expect(net.textContent).toContain("USD");
    expect(net.textContent).toContain("performance-summary-v1");
    const first = panel.querySelector('[data-key="first_trade_at"]');
    expect(first.querySelector(".snapshot-value").textContent).toBe("2024-01-06 00:00:00");
    expect(first.textContent).toContain("reloj: broker_server_naive_unknown_offset");
    expect(panel.querySelector(".snapshot-summary-context").textContent)
      .toContain("2024-01-01 → 2024-12-31");
  });

  it("keeps an unmeasured value a dash and a measured zero a zero", () => {
    /* Null is not zero in either direction: a refused measurement must not
     * read as a scratch result, and a real zero must stay a zero. */
    const entry = roleEntry();
    const zero = entry.snapshot.summary.values.find((item) => item.field === "trade_count");
    zero.value = 0;
    zero.status = "available";
    const refused = entry.snapshot.summary.values.find(
      (item) => item.field === "expected_payoff"
    );
    refused.status = "unavailable";
    refused.reason = "no_closing_deal_rows";
    render(pageWithRole(entry));

    const measured = rolePanel().querySelector('[data-key="trade_count"]');
    expect(measured.querySelector(".snapshot-value").textContent).toBe("0");
    const unmeasured = rolePanel().querySelector('[data-key="expected_payoff"]');
    expect(unmeasured.querySelector(".snapshot-value").textContent).toBe("—");
    expect(unmeasured.textContent).toContain("no_closing_deal_rows");
    expect(unmeasured.textContent).not.toContain("3,50");
  });

  /* WHERE THE CONTRACT DECLARES ITS VERSIONS, derived from the canonical
   * projection rather than from this test's convenience. The role IDENTITY is
   * the one level that declares them, and it declares all three
   * (`RoleSnapshotIdentityProjection` in `rtb.api.models` and in
   * `frontend/src/api/types.ts`); the role ENTRY and the extension SNAPSHOT
   * declare none. No fixture here grows a version key on those levels to make a
   * guard look busy. So the cases come in two kinds, and every one of them is
   * INDEPENDENTLY preconditioned -- one fresh, otherwise supported entry with
   * exactly one thing moved -- so no case can pass by riding on another guard:
   *
   *   1. a DECLARED location (the identity) carrying the wrong version, or
   *      none at all;
   *   2. an UNDECLARED location (the entry, or the snapshot's own top level)
   *      carrying a version this contract cannot place, which is refused
   *      rather than read through the identity's supported versions.
   */
  it("refuses a schema version this view cannot read, before drawing a value", () => {
    const block = renderTampered((entry) => { entry.snapshot.identity.schema_version = 2; });
    expect(block.textContent).toContain("esquema 2");
    expect(block.textContent).toContain("identidad retenida");
  });

  it("refuses a calculation version this view cannot read, before drawing a value", () => {
    const block = renderTampered((entry) => {
      entry.snapshot.identity.calculation_version = "backtest-snapshot-v2";
    });
    expect(block.textContent).toContain("cálculo backtest-snapshot-v2");
  });

  it("refuses a rich calculation version this view cannot read, before drawing a value", () => {
    const block = renderTampered((entry) => {
      entry.snapshot.identity.rich_calculation_version = "backtest-rich-v2";
    });
    expect(block.textContent).toContain("cálculo enriquecido backtest-rich-v2");
  });

  it("refuses an identity that omits one declared version key", () => {
    /* The key SOURCE, not its value: an identity that omits the key declares
     * nothing this view can compare, which is an unknown contract rather than
     * a version that agreed with the supported one. */
    const block = renderTampered((entry) => {
      delete entry.snapshot.identity.calculation_version;
    });
    expect(block.textContent).toContain("cálculo sin declarar");
  });

  it("refuses a record that declares no version anywhere, before drawing a value", () => {
    /* `available: true` over NO retained identity declares none of the three.
     * All three are named as undeclared rather than filled from the supported
     * defaults the record happens to resemble. */
    const block = renderTampered((entry) => { delete entry.snapshot.identity; });
    expect(block.textContent).toContain("esquema sin declarar");
    expect(block.textContent).toContain("cálculo sin declarar");
    expect(block.textContent).toContain("cálculo enriquecido sin declarar");
  });

  it("refuses a version carried above the identity, where the contract puts none", () => {
    /* An UNDECLARED location, and the shape this guard would otherwise ignore:
     * the record claims `available: true`, its nested identity declares the
     * supported versions, and a second, unplaceable version sits on the
     * extension's own top level. Reading through the identity alone would
     * render a payload this view cannot interpret as a supported one. */
    const block = renderTampered((entry) => {
      entry.snapshot.calculation_version = "backtest-snapshot-v2";
    });
    expect(block.textContent).toContain("cálculo backtest-snapshot-v2");
    expect(block.textContent).toContain("extensión retenida");
  });

  it("refuses a version carried on the role entry, where the contract puts none", () => {
    const block = renderTampered((entry) => { entry.schema_version = 2; });
    expect(block.textContent).toContain("esquema 2");
    expect(block.textContent).toContain("entrada del rol");
  });

  it("refuses another role's entry and shows none of its values", () => {
    const entry = roleEntry();
    entry.role = "selected_is";
    entry.label = "IS revalidado";
    entry.snapshot.identity.role = "selected_is";
    render(pageWithRole(entry));
    const block = rolePanel().querySelector('[data-role-snapshot-state="refused"]');
    expect(block.getAttribute("data-role-snapshot-reason")).toBe("role_is_not_this_reports");
    // The value that belongs to the other execution is nowhere on the page.
    expect(rolePanel().textContent).not.toContain("57");
  });

  it("refuses a foreign candidate's entry", () => {
    const entry = roleEntry();
    entry.scoped_candidate_id = "cand-999";
    entry.snapshot.identity.candidate_id = "cand-999";
    render(pageWithRole(entry));
    const block = rolePanel().querySelector('[data-role-snapshot-state="refused"]');
    expect(block.getAttribute("data-role-snapshot-reason"))
      .toBe("candidate_is_not_this_reports");
    expect(rolePanel().textContent).not.toContain("run-0001");
  });

  it("refuses an entry that contradicts itself", () => {
    /* Two fields of ONE record disagree, so a reader cannot tell which one
     * is the wrong one -- and neither is shown. */
    const entry = roleEntry();
    entry.snapshot.identity.candidate_id = "cand-999";
    render(pageWithRole(entry));
    const block = rolePanel().querySelector('[data-role-snapshot-state="refused"]');
    expect(block.getAttribute("data-role-snapshot-reason")).toBe("entry_contradicts_itself");

    const nested = roleEntry();
    nested.snapshot.identity.run_identity = "run-someone-else";
    render(pageWithRole(nested));
    expect(
      rolePanel()
        .querySelector('[data-role-snapshot-state="refused"]')
        .getAttribute("data-role-snapshot-reason")
    ).toBe("entry_contradicts_itself");
  });

  it("reports an unreadable extension without substituting a value", () => {
    /* Attached entry, unreadable extension. The SCOPE is real and is shown;
     * the measurement is not, and nothing stands in for it. */
    const entry = roleEntry();
    entry.availability = "unavailable";
    entry.unavailable_reason = "retained_extension_version_is_unsupported_by_this_build";
    entry.snapshot.available = false;
    entry.snapshot.unavailable_reason = "retained_raw_bytes_do_not_match_their_recorded_digest";
    render(pageWithRole(entry));
    const panel = rolePanel();
    const block = panel.querySelector('[data-role-snapshot-state="unavailable"]');
    expect(block).not.toBeNull();
    expect(block.textContent).toContain("cand-001");
    expect(block.textContent)
      .toContain("retained_raw_bytes_do_not_match_their_recorded_digest");
    expect(panel.querySelectorAll(".snapshot-group")).toHaveLength(0);
    expect(panel.textContent).not.toContain("57");
    // Nothing is read out of an unreadable payload -- not even the model it
    // would have declared -- while the entry-level scope stays visible.
    expect(block.querySelector('[data-key="model"] .snapshot-value').textContent).toBe("—");
    expect(block.querySelector('[data-key="contract"] .snapshot-value').textContent).toBe("—");
  });

  it("says what is missing when an extension version carries no summary section", () => {
    /* A legacy extension predates the summary section, and it says so in its
     * own words rather than being recomputed here. */
    const entry = roleEntry();
    entry.snapshot.summary = {
      available: false,
      unavailable_reason: "this_extension_version_predates_the_summary_section",
      values: [],
      timestamps: [],
      time_context: null,
    };
    render(pageWithRole(entry));
    const panel = rolePanel();
    expect(panel.querySelectorAll(".snapshot-summary-values .snapshot-row")).toHaveLength(0);
    expect(panel.textContent)
      .toContain("this_extension_version_predates_the_summary_section");
  });

  it("states an empty inherited section instead of leaving it silent", () => {
    /* An extension that carries no group, panel or note says so: an empty
     * section and a section this page forgot to draw look identical
     * otherwise. */
    const entry = roleEntry();
    entry.snapshot.groups = [];
    entry.snapshot.panels = [];
    entry.snapshot.notes = [];
    render(pageWithRole(entry));
    const panel = rolePanel();
    expect(panel.textContent).toContain("no conserva métricas agrupadas");
    expect(panel.textContent).toContain("no conserva paneles estructurados");
    expect(panel.textContent).not.toContain("Notas de procedencia");
  });

  it("prints the contract version the entry was written under", () => {
    /* The version is COPIED from the entry and displayed beside the values it
     * describes. Whether this view may READ it was decided by the guard above,
     * which refuses the whole entry rather than showing a version it cannot
     * interpret. */
    render(pageWithRole(roleEntry()));
    const contract = rolePanel().querySelector('[data-key="contract"]');
    expect(contract.textContent).toContain("esquema 1");
    expect(contract.textContent).toContain("cálculo backtest-snapshot-v1");
    expect(contract.textContent).toContain("cálculo enriquecido backtest-rich-v1");
  });

  it("falls back to the role token when the entry publishes no label", () => {
    /* No second copy of the Spanish labels lives in the renderer: the
     * projection publishes them, and a missing one shows the contract's own
     * token rather than an invented name. */
    const entry = roleEntry();
    delete entry.label;
    render(pageWithRole(entry));
    const role = rolePanel().querySelector('[data-key="role"]');
    expect(role.textContent).toContain("initial_is");
  });

  it("refuses an attached entry for a stage this contract binds to no role", () => {
    render(pageWithRole(roleEntry(), { stage: "smoke" }));
    const block = rolePanel().querySelector('[data-role-snapshot-state="refused"]');
    expect(block.getAttribute("data-role-snapshot-reason")).toBe("stage_without_role");
    expect(block.textContent).toContain("smoke");
  });

  it("shows every persisted context fact at its own exact value", () => {
    /* The profile identity and the raw parameter document are persisted facts
     * of THIS execution, like every other context fact, so the page shows them
     * as such. Nothing here is a secret the contract withheld: it persists both
     * as `EvidenceFact`s, and the React dossier renders the same values from the
     * same projection. */
    render(pageWithRole(roleEntry()));
    const panel = rolePanel();
    const profile = panel.querySelector('[data-key="profile_identity"]');
    expect(profile.querySelector(".snapshot-value").textContent).toBe("profile-42");
    expect(profile.textContent).toContain("Disponible");
    expect(profile.textContent).toContain("source_evidenced");

    const parameters = panel.querySelector('[data-key="parameters_json"]');
    expect(parameters.querySelector(".snapshot-value").textContent).toBe('{"fast": 7}');
    expect(parameters.textContent).toContain("source_evidenced");

    /* The accidental redaction this test exists to prevent, named so that a
     * regression reads as itself rather than as a missing value. */
    expect(panel.textContent).not.toContain("no publicado en este informe");
  });

  it("keeps the status and the reason of a context fact with no value", () => {
    /* Null is not zero and it is not a default: no currency, capital, clock or
     * execution model is invented for a fact this run did not evidence. */
    const entry = roleEntry();
    entry.snapshot.context.profile_identity = {
      value: null,
      status: "unavailable",
      reason: "current_profile_is_not_this_run_evidence",
      source_ref: null,
    };
    render(pageWithRole(entry));
    const fact = rolePanel().querySelector('[data-key="profile_identity"]');
    expect(fact.querySelector(".snapshot-value").textContent).toBe("—");
    expect(fact.textContent).toContain("No disponible");
    expect(fact.textContent).toContain("current_profile_is_not_this_run_evidence");
    expect(fact.textContent).not.toContain("USD");
    expect(fact.textContent).not.toContain("10000");
  });

  it("prints a structured persisted value as JSON text, never as an object", () => {
    const entry = roleEntry();
    entry.snapshot.context.currency = {
      value: { symbol: "USD", digits: 2 },
      status: "available",
      reason: "source_evidenced",
      source_ref: null,
    };
    render(pageWithRole(entry));
    const currency = rolePanel().querySelector('[data-key="currency"]');
    expect(currency.querySelector(".snapshot-value").textContent)
      .toBe('{"symbol":"USD","digits":2}');
    expect(rolePanel().textContent).not.toContain("[object Object]");
  });

  it("renders markup inside a string or a structured value as text", () => {
    const hostile = "</dd><img src=x onerror=alert(1)>";
    const entry = roleEntry();
    entry.snapshot.context.parameters_json = {
      value: hostile, status: "available", reason: "source_evidenced", source_ref: null,
    };
    entry.snapshot.context.dataset_identity = {
      value: { note: hostile }, status: "available", reason: "source_evidenced",
      source_ref: null,
    };
    render(pageWithRole(entry));
    const panel = rolePanel();
    expect(panel.querySelector("img")).toBeNull();
    expect(panel.querySelector('[data-key="parameters_json"]').textContent).toContain(hostile);
    expect(panel.querySelector('[data-key="dataset_identity"]').textContent).toContain(hostile);
  });

  it("draws only the context facts the extension persisted", () => {
    /* A missing fact is absent rather than invented, and the facts around it
     * still render: one gap must not blank the section. */
    const entry = roleEntry();
    delete entry.snapshot.context.parameters_json;
    render(pageWithRole(entry));
    const panel = rolePanel();
    expect(panel.querySelector('[data-key="parameters_json"]')).toBeNull();
    expect(panel.querySelector('[data-key="profile_identity"]')).not.toBeNull();
    expect(panel.querySelector('[data-key="risk_sizing"] .snapshot-value').textContent)
      .toBe("fixed_cash_risk");
  });

  it("states a missing context section instead of drawing an empty one", () => {
    const entry = roleEntry();
    entry.snapshot.context = null;
    render(pageWithRole(entry));
    const panel = rolePanel();
    expect(panel.textContent).toContain("no conserva contexto de ejecución");
    expect(panel.querySelector('[data-key="profile_identity"]')).toBeNull();
    /* The sections that ARE persisted still render: one absent section is not a
     * reason to withhold the rest. */
    expect(panel.querySelectorAll(".snapshot-summary-values .snapshot-row")).toHaveLength(15);
  });

  it("renders a hostile label as text", () => {
    const entry = roleEntry();
    const hostile = "</script><img src=x onerror=alert(1)>";
    entry.label = hostile;
    entry.snapshot.notes = [hostile];
    render(pageWithRole(entry));
    const panel = rolePanel();
    expect(panel.querySelector("img")).toBeNull();
    expect(panel.textContent).toContain(hostile);
  });

  it("keeps the authenticated attempt apart from the retained one", () => {
    /* A role whose retained extension names no attempt can still have had
     * one authenticated for it, and the two facts are not interchangeable. */
    const entry = roleEntry();
    entry.scoped_attempt_identity = "attempt-9";
    render(pageWithRole(entry));
    const panel = rolePanel();
    expect(panel.querySelector('[data-key="attempt_identity"]').textContent)
      .toContain("no aplica");
    expect(panel.querySelector('[data-key="scoped_attempt_identity"]').textContent)
      .toContain("attempt-9");
  });

  it("shows the retained evidence digests of the entry it rendered", () => {
    render(pageWithRole(roleEntry()));
    const evidence = rolePanel().querySelector(".snapshot-evidence");
    expect(evidence.textContent).toContain("a".repeat(64));
    expect(evidence.textContent).toContain("4.096");
    expect(evidence.textContent).toContain("C:/MT5/Research-01/report.htm");
    expect(evidence.textContent).toContain("Generaciones persistidas del alcance");
  });

  it("renders the genuinely captured chain's own entries", (context) => {
    /* The same ARTFACT the React dossier and the narrative page read, rendered here
     * by this page's own runtime. The entry is never re-invented: its whole contract,
     * its scope, its evidenced model, every declared context fact, its digests and
     * every metric card are compared against the captured payload itself. */
    const capture = capturedProof().capture;
    requireSection(context, capture, "pages");
    expect(capture.source).toBe("real_three_role_driver_capture");
    const declared = contractContextFields();
    expect(declared.length).toBeGreaterThan(0);
    expect(new Set(declared).size).toBe(declared.length);
    // The ARTIFACTS the capture's own writer produced, one per run role, rendered here
    // exactly as the program wrote them -- not an entry re-wrapped under a fixture header.
    const artifacts = Object.entries(capture.pages);
    expect(artifacts.map(([role]) => role).sort()).toEqual([
      "final_oos", "initial_is", "selected_is",
    ]);

    const runIdentities = new Set();
    const contentDigests = new Set();
    for (const [role, artifact] of artifacts) {
      render(artifact.page_data);
      const entry = artifact.page_data.role_snapshot.entry;
      expect(entry).toStrictEqual(artifact.entry);
      expect(entry.role).toBe(role);
      const panel = rolePanel();
      const block = panel.querySelector('[data-role-snapshot-state="detail"]');
      expect(block).not.toBeNull();
      // The scope this page verified against is the ENTRY's own, restated from it.
      expect(block.querySelector('[data-key="role"]').textContent).toContain(entry.role);
      expect(block.querySelector('[data-key="stage"]').textContent).toContain(entry.stage);
      expect(block.querySelector('[data-key="candidate"]').textContent)
        .toContain(entry.scoped_candidate_id);
      expect(block.querySelector('[data-key="candidate"]').textContent)
        .toContain(String(entry.scoped_candidate_db_id));
      expect(block.querySelector('[data-key="run_identity"]').textContent)
        .toContain(String(entry.run_identity));
      // The three contract versions the retained row was written under.
      const retainedIdentity = entry.snapshot.identity;
      const contract = block.querySelector('[data-key="contract"]').textContent;
      expect(contract).toContain(`esquema ${retainedIdentity.schema_version}`);
      expect(contract).toContain(`cálculo ${retainedIdentity.calculation_version}`);
      expect(contract).toContain(
        `cálculo enriquecido ${retainedIdentity.rich_calculation_version}`,
      );
      // EVERY declared context fact travels, rendered from its own value or its own
      // absence -- and the model is the EVIDENCED one, never the phase's heading.
      for (const name of declared) {
        expect(Object.keys(entry.snapshot.context)).toContain(name);
      }
      // The ENTRY's own authenticated-attempt fact, asserted against the entry's OWN field
      // and source basis. `data-key="authentication"` appears TWICE in this panel -- once in
      // the scope block (the entry) and once in the context block (the retained fact) -- and
      // they are different fields with different sources, so each is read from its own
      // container rather than from whichever one the document happens to order first.
      const scopeAuthentication = block.querySelector(
        '.snapshot-scope [data-key="authentication"]',
      );
      expect(scopeAuthentication).not.toBeNull();
      const authenticationText = scopeAuthentication.textContent ?? "";
      expect(authenticationText.length).toBeGreaterThan(0);
      expect(authenticationText).not.toContain("—");
      if (entry.authentication.limitation) {
        expect(authenticationText).toContain(entry.authentication.limitation);
      }
      const contextSection = block.querySelector(".snapshot-context");
      expect(contextSection).not.toBeNull();
      const contextAuthentication = entry.snapshot.context.authentication;
      if (contextAuthentication && typeof contextAuthentication.value === "string") {
        expect(authenticationText).not.toContain(contextAuthentication.value);
      }
      for (const [key, fact] of Object.entries(entry.snapshot.context)) {
        // `model` is deliberately rendered ONCE, in the scope block, from this same fact.
        const node = contextSection.querySelector(`[data-key="${key}"]`)
          ?? block.querySelector(`[data-key="${key}"]`);
        expect(node, `no context row was rendered for ${key}`).not.toBeNull();
        expect(node.querySelector(".snapshot-value").textContent).toBe(pageFactValueText(fact));
        if (fact.status === "available") {
          expect(node.textContent).toContain(String(fact.source_ref));
        } else {
          expect(node.textContent).toContain(fact.reason);
        }
      }
      const model = entry.snapshot.context.model;
      const modelNode = block.querySelector('.snapshot-scope [data-key="model"]');
      expect(modelNode.querySelector(".snapshot-value").textContent).toBe(pageFactValueText(model));
      if (model.status === "available") {
        expect(modelNode.textContent).toContain(String(model.source_ref));
      } else {
        expect(modelNode.textContent).toContain(model.reason);
      }
      // The retained evidence digests and the retained byte length travel with the
      // values they describe, so a reader of the served file can check this page
      // against the row it claims to describe.
      const evidence = block.querySelector(".snapshot-evidence");
      for (const digest of [
        entry.snapshot.evidence.report_sha256,
        entry.snapshot.evidence.snapshot_content_sha256,
        entry.snapshot.evidence.rich_content_sha256,
      ]) {
        expect(evidence.textContent).toContain(digest);
      }
      // Every metric this role retained has its own card, with its own meaning,
      // basis and formula family.
      let cards = 0;
      for (const group of entry.snapshot.groups) {
        for (const metric of group.metrics) {
          const card = block.querySelector(`[data-metric="${metric.identifier}"]`);
          expect(card, `no card was rendered for ${metric.identifier}`).not.toBeNull();
          // The VISIBLE value, at the precision this page declares. A refused value is a
          // dash with its own reason and never a fabricated zero; a measured zero is a
          // zero and never a dash.
          expectVisibleValue(
            visibleMeasured(card.querySelector(".snapshot-metric-value")), metric,
          );
          expect(card.textContent).toContain(metric.meaning);
          expect(card.textContent).toContain(metric.basis);
          if (metric.status !== "available") {
            expect(card.textContent).toContain(metric.reason);
          }
          if (metric.sample_size != null) {
            expect(card.textContent).toContain(String(metric.sample_size));
            expect(card.textContent).toContain(metric.sample_basis);
          }
          if (metric.formula_version) {
            expect(card.textContent).toContain(metric.formula_version);
          }
          cards += 1;
        }
      }
      expect(cards).toBeGreaterThan(0);
      // The performance summary's own fields, with the VISIBLE value and unit this page
      // draws for each one.
      const summary = entry.snapshot.summary;
      expect(summary.available).toBe(true);
      expect(block.querySelectorAll(".snapshot-summary-values .snapshot-row"))
        .toHaveLength(summary.values.length);
      for (const item of summary.values) {
        const node = block.querySelector(`[data-key="${item.field}"]`);
        expect(node, `no summary row was rendered for ${item.field}`).not.toBeNull();
        expectVisibleValue(visibleMeasured(node.querySelector(".snapshot-value")), item);
        if (item.status !== "available") {
          expect(node.textContent).toContain(item.reason);
        }
      }
      runIdentities.add(entry.run_identity);
      contentDigests.add(entry.snapshot.evidence.snapshot_content_sha256);
    }

    // Three roles, three measurements -- and no sibling's evidence on any one page.
    expect(runIdentities.size).toBe(3);
    expect(contentDigests.size).toBe(3);
    const entries = artifacts.map(([, artifact]) => artifact.entry);
    for (const [role, artifact] of artifacts) {
      render(artifact.page_data);
      const text = rolePanel().textContent;
      for (const sibling of entries) {
        if (sibling.role === role) continue;
        expect(text).not.toContain(sibling.snapshot.evidence.snapshot_content_sha256);
        expect(text).not.toContain(String(sibling.run_identity));
      }
    }
  });

  it("renders each captured AC21 population with its own visible counts", (context) => {
    /* The other populations AC21 names, captured through the same real seams: the
     * canonical one-operation partial exit, an opening still exposed at the end, an
     * unattributable closing and a zero-deal run. Each case is rendered from the SAME
     * published entry the dossier serves, and a case whose role the existing gates never
     * promoted is checked as an explicit absence instead of being claimed. */
    const capture = capturedProof().capture;
    requireSection(context, capture, "lifecycle_cases");
    const cases = capture.lifecycle_cases;
    expect(Object.keys(cases).sort()).toEqual([
      "ambiguous", "open_at_end", "partial_exit", "zero_completed",
    ]);
    for (const [name, scenario] of Object.entries(cases)) {
      expect(scenario.case).toBe(name);
      expect(scenario.outcome_error).toBeNull();
      let covered = 0;
      for (const [role, caseRole] of Object.entries(scenario.roles)) {
        if (caseRole.shape === "baseline") {
          expect(caseRole.entry).toBeNull();
          continue;
        }
        expect(caseRole.retained).toBe(true);
        const entry = caseRole.entry;
        expect(entry.role).toBe(role);
        // The CASE's OWN artifact, written by the real writer from that run's report --
        // never a published entry re-wrapped in a synthetic page fixture.
        const artifact = caseRole.page;
        expect(artifact, `${name}/${role} produced no artifact`).toBeTruthy();
        expect(artifact.page_data.role_snapshot.entry).toStrictEqual(entry);
        render(artifact.page_data);
        const block = rolePanel().querySelector('[data-role-snapshot-state="detail"]');
        expect(block).not.toBeNull();
        for (const metric of Object.values(caseRole.counts)) {
          const card = block.querySelector(`[data-metric="${metric.identifier}"]`);
          expect(card, `no card for ${metric.identifier} in ${name}/${role}`).not.toBeNull();
          expectVisibleValue(
            visibleMeasured(card.querySelector(".snapshot-metric-value")), metric,
          );
          if (metric.status !== "available") {
            expect(card.textContent).toContain(metric.reason);
          }
        }
        covered += 1;
      }
      expect(covered).toBeGreaterThan(0);
    }
  });

  it("never reads an absence as a zero, and keeps a measured zero a zero", (context) => {
    /* The two rows the base capture publishes as samples of its own vocabulary: a real
     * measured zero and a value the run could not establish. Both are rendered from the
     * ARTIFACT of the role that owns them, through this page's own runtime, and the
     * false-zero path -- stripping a dash down to an empty string and calling it 0 -- is
     * ruled out directly rather than assumed. */
    const capture = capturedProof().capture;
    requireSection(context, capture, "pages");
    const zero = capture.zero_metric;
    const unavailable = capture.null_metric;
    expect(zero.value).toBe(0);
    expect(unavailable.value).toBeNull();
    expect(visibleNumber("—")).toBeNull();
    expect(visibleNumber("")).toBeNull();
    let checkedZero = 0;
    let checkedAbsence = 0;
    for (const artifact of Object.values(capture.pages)) {
      render(artifact.page_data);
      const block = rolePanel().querySelector('[data-role-snapshot-state="detail"]');
      expect(block).not.toBeNull();
      if (artifact.entry.role === zero.role) {
        const text = visibleMeasured(
          block.querySelector(`[data-metric="${zero.identifier}"]`)
            .querySelector(".snapshot-metric-value"),
        );
        expect(visibleNumber(text)).toBe(0);
        expect(text).toMatch(/^0(?:[,.]0+)?$/);
        checkedZero += 1;
      }
      if (artifact.entry.role === unavailable.role) {
        const text = visibleMeasured(
          block.querySelector(`[data-metric="${unavailable.identifier}"]`)
            .querySelector(".snapshot-metric-value"),
        );
        expect(text.startsWith("—")).toBe(true);
        expect(text).not.toMatch(/[0-9]/);
        expect(visibleNumber(text)).toBeNull();
        checkedAbsence += 1;
      }
    }
    expect(checkedZero).toBe(1);
    expect(checkedAbsence).toBe(1);
  });

  it("reads a measured value only from the declared numeric grammar", () => {
    /* Positive and negative controls for the helper itself, driven by the page's OWN
     * formatter for the shapes that motivated it: a four-digit number is printed ungrouped
     * and a five-digit one grouped, and both must read back as the value the formatter was
     * given. */
    const money = { unit: "account_currency", currency: "USD" };
    const ratio = { unit: "ratio", currency: null };
    const count = { unit: "count", currency: null };
    const nf = pageNumberFormatter();
    expect(visibleNumber(nf(1525, 0), count)).toBe(1525);
    expect(visibleNumber(nf(1234.5, 2), ratio)).toBe(1234.5);
    expect(visibleNumber(nf(12345.5, 2), ratio)).toBe(12345.5);
    expect(visibleNumber(nf(-5, 2), ratio)).toBe(-5);
    expect(visibleNumber(nf(0, 0), count)).toBe(0);
    // ACCEPTED: both numerals the formatter can produce, a real zero and a negative.
    expect(visibleNumber("1525", count)).toBe(1525);
    expect(visibleNumber("1.525", count)).toBe(1525);
    expect(visibleNumber("1234,5", ratio)).toBe(1234.5);
    expect(visibleNumber("12.345", ratio)).toBe(12345);
    expect(visibleNumber("1.234.567,50", ratio)).toBe(1234567.5);
    expect(visibleNumber("0", count)).toBe(0);
    expect(visibleNumber("0,00", ratio)).toBe(0);
    expect(visibleNumber("-5,00", ratio)).toBe(-5);
    expect(visibleNumber("1.234,50 USD", money)).toBe(1234.5);
    expect(visibleNumber("-1.234,50 USD", money)).toBe(-1234.5);
    // REFUSED: no numeric representation at all.
    expect(visibleNumber("", ratio)).toBeNull();
    expect(visibleNumber("—", ratio)).toBeNull();
    // REFUSED: text that merely contains a digit.
    expect(visibleNumber("abc0xyz", ratio)).toBeNull();
    expect(visibleNumber("57 ops", count)).toBeNull();
    // REFUSED: malformed separators, a bad group width and a precision the unit cannot carry.
    expect(visibleNumber("1.2.3", ratio)).toBeNull();
    expect(visibleNumber("12,34,56", ratio)).toBeNull();
    expect(visibleNumber("1.2345", ratio)).toBeNull();
    expect(visibleNumber("1.234,567", ratio)).toBeNull();
    expect(visibleNumber("57,5", count)).toBeNull();
    // REFUSED: a suffix that is not this metric's own currency.
    expect(visibleNumber("1.234,50 EUR", money)).toBeNull();
    expect(visibleNumber("1.234,50USD", money)).toBeNull();
  });
});
