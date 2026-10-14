/* Shared fixture for the three robustness page tests.
 *
 * NOT a `.test.js`, so Vitest does not try to run it. It exists because
 * the three pages share a skeleton head (masthead, verdict panel,
 * criteria table) and a copy vocabulary, and three copies of both would
 * drift the moment one page gained a field.
 *
 * The skeleton fragments below are copied from the ones
 * `rtb.reporting.html_robustness` emits, with copy placeholders emptied.
 * Kept as literals rather than parsed out of the Python.
 *
 * WHAT THAT DOES AND DOES NOT BUY. Drift in an `id` the page script
 * queries fails here with a null-node error, which is the correct
 * outcome — the page would be equally broken in a browser. Drift in
 * anything the script does NOT query is invisible: a class name, an
 * `aria-labelledby`, a wrapper element. The sensitivity skeleton had
 * exactly that drift for one review round (`class="curves"` against an
 * emitted `class="grid2"`) and every test stayed green.
 *
 * So: these are execution tests for the page's control flow, not a
 * contract check on the emitted document. Do not read a green run as
 * proof the two are in sync. */

import { readFileSync } from "node:fs";
import { join } from "node:path";

const REPORT = join(process.cwd(), "report");

const PROFILE_JS = readFileSync(join(REPORT, "shared", "profile-evidence.js"), "utf-8");
export const FORMAT_JS = readFileSync(join(REPORT, "shared", "format.js"), "utf-8");
export const CHARTS_JS = readFileSync(join(REPORT, "shared", "charts.js"), "utf-8");
export const CRITERIA_JS = readFileSync(join(REPORT, "shared", "criteria.js"), "utf-8");

export function pageSource(page) {
  return readFileSync(join(REPORT, page, "page.js"), "utf-8");
}

/* The head every robustness page shares. */
export const HEAD = `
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
    <section class="panel" id="panel-criteria">
      <div class="scroll nocap"><table id="tbl-criteria"></table></div>
    </section>
`;

export const FOOT = `
    <p class="foot"><code id="f-candidate"></code><code id="f-generated"></code></p>
  </div>
  <script id="report-data" type="application/json"></script>
`;

/* Only the keys the three pages read. A missing one surfaces as a
 * visible `?key`, which every page test asserts never happens — so this
 * object doubles as the list of copy they depend on. */
export const COPY = {
  rb_eyebrow: "Robustez",
  rb_tally_body: "{passed} de {judged} criterios que el gate evalúa se cumplieron.",
  crit_col_name: "Criterio",
  crit_col_measured: "Medido",
  crit_col_threshold: "Umbral",
  crit_col_margin: "Margen",
  crit_col_share: "Sobre el umbral",
  crit_no_threshold: "el gate no lo evalúa",
  crit_passed: "cumple",
  crit_failed: "no cumple",
  crit_unknown: "sin veredicto",
  id_symbol: "Símbolo",
  id_period: "Timeframe",
  id_campaign: "Campaña",
  id_candidate: "Candidato",
  col_net: "Neto",
  range_arrow: "→",
  m_profit_factor: "Factor de beneficio",
  m_expectancy: "Expectativa",
  m_trades: "Operaciones",
  m_max_dd: "Drawdown máximo",
  m_max_dd_percent: "Drawdown máximo %",
  chart_empty_bucket: "sin operaciones",
  // walk-forward
  wf_title: "Walk-forward",
  wf_deck: "Se sostiene a lo largo del tiempo.",
  wf_absent: "Sin folds que dibujar.",
  wf_m_folds: "Folds medidos",
  wf_m_folds_sub: "ventanas consecutivas",
  wf_m_profitable: "En positivo",
  wf_m_profitable_sub: "el {share} de los folds",
  wf_m_total: "Neto total",
  wf_m_total_sub: "suma de todos los folds",
  wf_m_worst: "Peor fold",
  wf_m_worst_sub: "la ventana que más perdió",
  wf_m_concentration: "Mayor aporte",
  wf_m_concentration_sub: "del fold {fold}",
  wf_col_fold: "Fold",
  wf_col_window: "Ventana",
  wf_col_share: "Aporte",
  wf_tip: "fold {index}\n{from} → {to}\nneto {net} · {trades} ops\naporte {share}",
  wf_c_total_net: "Neto total de la corrida",
  wf_c_profitable_fraction: "Fracción de folds en positivo",
  wf_c_profit_share: "Concentración",
  wf_c_min_trades: "Operaciones mínimas",
  wf_c_worst_fold: "Peor fold",
  // sensitivity
  sn_title: "Sensibilidad",
  sn_deck: "Sobrevive a mover un parámetro.",
  sn_absent: "Sin puntos perturbados.",
  sn_m_points: "Puntos medidos",
  sn_m_points_sub: "un parámetro por vez",
  sn_m_params: "Parámetros barridos",
  sn_m_params_sub: "una curva cada uno",
  sn_m_baseline: "Línea base",
  sn_m_baseline_sub: "el punto sin perturbar",
  sn_m_worst: "Peor punto",
  sn_m_worst_sub: "de todo el barrido",
  sn_curve_caption: "parámetro {param}",
  sn_col_param: "Parámetro",
  sn_col_offset: "Offset",
  sn_col_value: "Valor",
  sn_col_degradation: "Caída",
  sn_tip: "offset {offset}\nvalor {value}\nneto {net}\ncaída {degradation}",
  sn_c_baseline_profit: "Neto de la línea base",
  sn_c_robust_fraction: "Fracción de puntos robustos",
  sn_c_degradation: "Peor caída",
  sn_c_min_trades: "Operaciones mínimas",
  sn_c_worst_point: "Peor punto",
  // monte carlo
  mc_title: "Monte Carlo",
  mc_deck: "Qué habrían producido las mismas operaciones en otro orden.",
  mc_m_simulations: "Simulaciones",
  mc_m_simulations_sub: "sobre las mismas operaciones",
  mc_m_ruin: "Riesgo de ruina",
  mc_m_ruin_sub: "tocar el {pct} del balance inicial",
  mc_m_negative: "Terminan en negativo",
  mc_m_negative_sub: "de todas las simulaciones",
  mc_m_balance: "Balance inicial",
  mc_m_balance_sub: "declarado por la campaña",
  mc_m_seed: "Semilla",
  mc_m_seed_sub: "la corrida es reproducible",
  mc_m_methods: "Métodos",
  mc_m_methods_sub: "cómo se reordenaron",
  mc_observed_beyond: "el drawdown real supera el {label} simulado",
  mc_observed_within: "el drawdown real queda dentro de lo corriente",
  mc_observed_absent: "no se informó el drawdown real de la corrida",
  mc_observed_absent_body: "Nadie pasó el drawdown medido, así que no se comparó.",
  mc_expectancy_crosses: "El intervalo contiene el cero",
  mc_expectancy_crosses_body: "Podía no dejar ninguna ventaja.",
  mc_expectancy_clear: "El intervalo queda por encima del cero",
  mc_expectancy_below: "El intervalo queda por debajo del cero",
  mc_expectancy_below_body: "La simulación no encontró ninguna ordenación con ventaja.",
  mc_expectancy_clear_body: "Ninguna reordenación dejó la expectativa en cero.",
  sec_mc_drawdown: "El drawdown real contra el simulado",
  sec_mc_drawdown_note: "La escalera es contexto.",
  sec_mc_expectancy: "¿La ventaja se distingue de cero?",
  mc_c_risk_of_ruin: "Riesgo de ruina",
  mc_c_real_vs_p90: "Drawdown real contra el p90",
  mc_c_prob_negative: "Probabilidad de terminar en negativo",
  mc_c_simulations: "Simulaciones corridas",
};

export function criterion(overrides = {}) {
  return {
    key: "wf_c_profitable_fraction",
    measured: 0.8,
    threshold: 0.6,
    direction: "at_least",
    unit: "fraction",
    digits: 2,
    margin: 0.2,
    margin_share: 0.3333,
    passed: true,
    ...overrides,
  };
}

export function identity() {
  return {
    symbol: "EURUSD",
    period: "D1",
    campaign_id: null,
    candidate_id: "cand-001",
    design_id: null,
    stage: "walk-forward",
  };
}

/* Build a document, run the shared kit and the page, return nothing —
 * the caller queries the live DOM. Every test file uses this, so a page
 * that throws fails there rather than silently rendering half a page. */
export function renderPage(skeleton, page, payload) {
  document.body.innerHTML = skeleton;
  document.getElementById("report-data").textContent = JSON.stringify(payload);
  // eslint-disable-next-line no-new-func
  new Function(
    `${FORMAT_JS}\n${CHARTS_JS}\n${CRITERIA_JS}\n${PROFILE_JS}\n${pageSource(page)}`
  )();
}

/* The assertion every page test ends with. `?key` is `RTBFormat.label`'s
 * documented fallback and reaches the operator verbatim; an
 * unsubstituted `{name}` is a placeholder the renderer forgot. */
export function assertCopyIsComplete(expect) {
  const text = document.querySelector(".wrap").textContent;
  expect(text).not.toMatch(/\?[a-z][a-z_]{3,}/);
  expect(text).not.toMatch(/\{[a-z_]+\}/);
}

// Profile labels come from the production dictionary, not a third hand-maintained copy.
Object.assign(COPY, Object.fromEntries([
  ...readFileSync(join(REPORT, "..", "..", "backend", "src", "rtb", "reporting", "copy_es.py"), "utf8")
    .matchAll(/"(pe_[a-zA-Z_]+)":\s*(\((?:\s*"(?:[^"\\]|\\.)*"\s*)+\)|"(?:[^"\\]|\\.)*"),/g),
].map((entry) => [entry[1], [...entry[2].matchAll(/"(?:[^"\\]|\\.)*"/g)]
  .map((part) => JSON.parse(part[0])).join("")])));
