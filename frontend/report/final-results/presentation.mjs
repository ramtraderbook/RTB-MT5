import { translatedRules } from "./narrative.mjs";
import { renderOptimizationGrid } from "./optimization-grid.mjs";
import { formatSpanishDate, formatDisplayNumber, formatParameterNumber, parseUtcTime } from "./format.mjs";
import { maxOf, minOf } from "./helpers.mjs";

export const escapeHtml = (value) => String(value == null ? "No disponible" : value).replaceAll("&", "&amp;").replaceAll("<", "&lt;").replaceAll(">", "&gt;").replaceAll('"', "&quot;").replaceAll("'", "&#39;");
const e = escapeHtml;
const n = (value, suffix = "") => Number.isFinite(value) ? `${formatDisplayNumber(value, suffix === " %" ? "percent" : "number")}${suffix}` : "No disponible";
const percentage = (value) => Number.isFinite(value) ? n(value * 100, " %") : "No disponible";
const money = (value, currency) => Number.isFinite(value) ? `${formatDisplayNumber(value, "money")}${currency ? ` ${currency}` : ""}` : "No disponible";
// Shared table idiom (T1). A sortable column keeps the EXACT underlying value in
// `data-sort-value` (the number as the payload carries it, never the formatted text), so a
// sort cannot re-round or re-parse a displayed figure. A cell without the attribute is
// missing data: it sorts last and is never read as zero.
const sortAttr = (raw) => (typeof raw === "number" ? Number.isFinite(raw) : typeof raw === "string" && raw !== "") ? ` data-sort-value="${e(String(raw))}"` : "";
const numericCell = (raw) => `class="num${Number.isFinite(raw) ? "" : " cell-null"}"${sortAttr(raw)}`;
export const sortHead = (label, attributes = "") => `<th scope="col" aria-sort="none"${attributes}><button type="button" class="sort-button">${label}</button>`;
const SORT_BOUND = new WeakSet();
// A cell is numeric when its stored value reads as a finite number; anything else present is
// text (booleans and JSON strings as the tables store them). Decided per cell, never per column.
const isNumericRaw = (raw) => raw.trim() !== "" && Number.isFinite(Number(raw));
function sortTable(table, head) {
  const body = table.tBodies[0];
  if (!body) return;
  const rows = [...body.rows];
  rows.forEach((row, index) => { if (row.dataset.sortOrigin === undefined) row.dataset.sortOrigin = String(index); });
  const previous = head.getAttribute("aria-sort");
  const next = previous === "ascending" ? "descending" : previous === "descending" ? "none" : "ascending";
  table.querySelectorAll("thead th[aria-sort]").forEach((other) => other.setAttribute("aria-sort", "none"));
  head.setAttribute("aria-sort", next);
  const origin = (row) => Number(row.dataset.sortOrigin);
  if (next === "none") { body.append(...rows.sort((a, b) => origin(a) - origin(b))); return; }
  const column = head.cellIndex, direction = next === "ascending" ? 1 : -1;
  const cells = rows.map((row) => ({ row, raw: row.cells[column]?.dataset.sortValue }));
  const kind = (raw) => raw === undefined ? 2 : isNumericRaw(raw) ? 0 : 1;
  const compare = (a, b) => {
    const rank = kind(a.raw) - kind(b.raw);
    if (rank) return rank;
    const order = a.raw === undefined ? 0 : kind(a.raw) === 0 ? Number(a.raw) - Number(b.raw) : a.raw.localeCompare(b.raw, "es", { numeric: true });
    return order * direction || origin(a.row) - origin(b.row);
  };
  body.append(...cells.sort(compare).map(({ row }) => row));
}
/** One delegated click listener per root: header buttons of any `table[data-sortable]`
 * inside it sort that table in place (ascending, descending, then the default order). */
export function bindSortableTables(root) {
  if (!root || SORT_BOUND.has(root)) return;
  SORT_BOUND.add(root);
  root.addEventListener("click", (event) => {
    const button = event.target?.closest?.("button.sort-button");
    const table = button?.closest("table[data-sortable]");
    if (!button || !table || !root.contains(table)) return;
    sortTable(table, button.closest("th"));
  });
}
// T8. The account currency retained with the bound profile's cost facts, read exactly
// as the backend's `reporting.robustness._evidenced_currency` reads it: a non-blank
// string or null. Never a default, a symbol guess or the profit currency.
export function evidencedAccountCurrency(resultJson) {
  const currency = fieldValue(resultJson)?.cost_stress?.instrument?.account_currency;
  return typeof currency === "string" && currency.trim() ? currency : null;
}
export function fieldValue(field) {
  if (field?.available === false) return null;
  const value = field?.value ?? field;
  if (typeof value !== "string") return value;
  try { return JSON.parse(value); } catch { return value; }
}
export function rawDisclosure(label, value) {
  return `<details class="raw-evidence"><summary>${e(label)}</summary><pre tabindex="0" role="region" aria-label="${e(label)}">${e(typeof value === "string" ? value : JSON.stringify(value, null, 2))}</pre></details>`;
}
export function humanize(value) {
  return String(value || "No disponible").replace(/^Inp/, "").replace(/([a-z])([A-Z])/g, "$1 $2").replace(/[-_]+/g, " ");
}
export function sourceLabel(source) {
  if (!source) return "Fuente registrada";
  if (source.id === "operational" || source.source_id === "operational") return "Base operativa";
  if ((source.id || source.source_id || "").startsWith("pilot-")) return `Piloto ${source.campaign_id?.match(/\d+$/)?.[0] || source.label?.match(/\d+$/)?.[0] || "registrado"}`;
  return source.label?.replace(/\bcorrected mission\b/gi, "Misión corregida") || humanize(source.id || source.source_id);
}
export function strategyTitle(identity) {
  const name = identity.display_name || identity.strategy_id || "Estrategia registrada";
  if (!/[-_]/.test(name)) return name;
  const abbreviations = new Set(["rsi", "rsi2", "macd", "ema", "sma", "atr"]);
  const words = name.split(/[-_]+/).filter((word) => word && !/^\d{3,}$/.test(word) && !/^\d{8}$/.test(word) && !/^(design|candidate|strategy)$/i.test(word) && word.toUpperCase() !== identity.symbol && word.toUpperCase() !== identity.timeframe);
  return words.map((word) => abbreviations.has(word.toLowerCase()) ? word.toUpperCase() : word[0].toUpperCase() + word.slice(1)).join(" / ") || name;
}
export const assetName = (symbol) => ({ XAUUSD: "Oro / dólar", EURUSD: "Euro / dólar", GBPJPY: "Libra / yen" }[symbol] || symbol);
const PARAMETER_LABELS = { InpMacdFast: "MACD · período rápido", InpMacdSlow: "MACD · período lento", InpMacdSignal: "MACD · señal", InpRsiMidline: "RSI · nivel medio", InpRsiPeriod: "RSI · período", InpRsiBuyLevel: "RSI · umbral de compra", InpRsiSellLevel: "RSI · umbral de venta", InpTrendPeriod: "Filtro de tendencia · período", InpEntryPeriod: "Entrada · período", InpExitPeriod: "Salida · período", InpEntryChannelBars: "Canal de entrada · velas", InpExitChannelBars: "Canal de salida · velas", InpSmaPeriod: "Media SMA · período", InpAtrPeriod: "ATR · período", InpStopAtrMultiple: "Stop · múltiplo de ATR", InpMaPeriod: "Media SMA · período", InpSLAtrMult: "Stop · múltiplo de ATR", InpTPAtrMult: "Objetivo · múltiplo de ATR", InpStopLookbackBars: "Stop · velas anteriores", InpRewardRisk: "Objetivo / riesgo", InpCommissionGBPPerLotRoundTrip: "Comisión GBP · lote completo" };
export const parameterLabel = (key) => PARAMETER_LABELS[key] || humanize(key);
export function parameterTable(values) {
  if (!values || typeof values !== "object") return '<p class="unavailable">Parámetros no disponibles.</p>';
  return `<dl class="parameter-map">${Object.entries(values).map(([key, value]) => `<div data-parameter="${e(key)}"><dt>${e(parameterLabel(key))}<small>${e(key)}</small></dt><dd>${e(typeof value === "object" ? JSON.stringify(value) : typeof value === "number" ? formatParameterNumber(value) : value)}</dd></div>`).join("")}</dl>`;
}
export function parameterDisclosure(run) {
  const context = run?.receipt_context;
  const content = context?.available ? `<div class="parameter-columns"><section><h4>Solicitados</h4>${parameterTable(context.requested_parameters)}</section><section><h4>Efectivos</h4>${parameterTable(context.effective_parameters)}</section></div>` : run?.parameters?.available ? parameterTable(run.parameters.values) : '<p class="unavailable">Parámetros de esta ejecución no disponibles.</p>';
  return `<details><summary>Parámetros completos de la ejecución</summary>${content}</details>`;
}
function facts(rows) { return `<dl class="compact-facts">${rows.map(([key, value]) => `<div><dt>${e(key)}</dt><dd>${e(value)}</dd></div>`).join("")}</dl>`; }
// T5. Two-column key/value table in the shared idiom. Labels are the caller's, verbatim.
function factsTable(rows, caption, headers, numeric = false) {
  const cls = numeric ? ' class="num"' : "";
  return `<div class="data-table-wrap" role="region" aria-label="${e(caption)}" tabindex="0"><table class="data-table mc-facts-table"><caption class="visually-hidden">${e(caption)}</caption><thead><tr><th scope="col">${e(headers[0])}</th><th scope="col"${cls}>${e(headers[1])}</th></tr></thead><tbody>${rows.map(([label, value]) => `<tr><th scope="row">${e(label)}</th><td${cls}>${caption === "Estrés de costos congelado" && label === "Fuente" ? `<details><summary>Fuente</summary>${e(value)}</details>` : e(value)}</td></tr>`).join("")}</tbody></table></div>`;
}
function array(field) { const value = fieldValue(field); return Array.isArray(value) ? value : []; }
const net = (point) => point?.net_profit ?? point?.total_net_profit ?? point?.net;
function pointIndex(row) {
  const id = row?.index ?? row?.ordinal;
  return Number.isSafeInteger(id) && id >= 0 && !(row?.index != null && row?.ordinal != null && row.index !== row.ordinal) ? id : null;
}
function pointEvidence(points, metrics) {
  const group = (rows) => {
    const map = new Map();
    rows.forEach((row) => { const id = pointIndex(row); if (id !== null) map.set(id, [...(map.get(id) || []), row]); });
    return map;
  };
  const p = group(points), m = group(metrics);
  return [...new Set([...p.keys(), ...m.keys()])].sort((a, b) => a - b).map((id) => {
    const ambiguous = (p.get(id)?.length || 0) > 1 || (m.get(id)?.length || 0) > 1;
    return { id, ambiguous, point: !ambiguous ? p.get(id)?.[0] : null, metric: !ambiguous ? m.get(id)?.[0] : null };
  });
}
export const result = (passed) => passed == null ? "No evaluado" : passed ? "Criterio superado" : "Criterio no superado";
function windowText(window) {
  const from = window?.from_utc || window?.from_date;
  const to = window?.to_utc || window?.to_date;
  return Number.isFinite(parseUtcTime(from)) && Number.isFinite(parseUtcTime(to)) ? `${formatSpanishDate(from)} → ${formatSpanishDate(to)}` : "Fechas no disponibles";
}
// T6. Evidence bars. Every entry keeps its slot: a missing or non-finite metric is a "sin dato"
// slot, never a zero-length bar and never dropped. Geometry is a drawing transform over ONE
// shared domain (the finite values, the baseline and zero); the printed values are the
// persisted ones. Bars diverge from an explicit zero line and are coloured by sign.
const barSign = (value) => !Number.isFinite(value) ? "none" : value > 0 ? "positive" : value < 0 ? "negative" : "zero";
const round2 = (value) => Number(value.toFixed(2));
function bars(entries, label, currency, { baseline = null, headline = null } = {}) {
  if (!entries.length) return '<p class="unavailable">No hay valores comparables persistidos.</p>';
  const finite = entries.map((row) => row.value).filter(Number.isFinite);
  const marker = Number.isFinite(baseline) ? baseline : null;
  const domain = [...finite, 0, ...(marker === null ? [] : [marker])];
  const low = minOf(domain), span = maxOf(domain) - low;
  const at = (value) => round2(span === 0 ? 50 : (value - low) / span * 100);
  const track = (row) => {
    const sign = barSign(row.value);
    const fill = sign === "none" ? "" : `<rect class="bar-fill ${sign}" x="${Math.min(at(0), at(row.value))}" y="0" width="${span === 0 ? 0 : round2(Math.abs(row.value) / span * 100)}" height="10"/>`;
    return `<rect x="0" y="0" width="100" height="10" class="bar-ground"/>${fill}<line class="bar-zero-line" x1="${at(0)}" x2="${at(0)}" y1="0" y2="10"/>${marker === null ? "" : `<line class="bar-baseline" x1="${at(marker)}" x2="${at(marker)}" y1="0" y2="10"/>`}`;
  };
  const valueText = (row) => Number.isFinite(row.value) ? money(row.value, currency) : "sin dato";
  const aria = `${label}: ${entries.map((row) => `${row.label}${row.note ? ` (${row.note})` : ""} ${valueText(row)}`).join("; ")}`;
  const rows = entries.map((row) => `<div class="evidence-bar" data-sign="${barSign(row.value)}"${Number.isFinite(row.value) ? "" : ' data-state="no-data"'}${row.baseline ? ' data-baseline="true"' : ""}><div class="bar-axis"><strong>${e(row.label)}</strong>${row.note ? `<small class="bar-axis-label">${e(row.note)}</small>` : ""}</div><svg class="bar-track" aria-hidden="true" viewBox="0 0 100 10" preserveAspectRatio="none">${track(row)}</svg><b class="bar-value${Number.isFinite(row.value) ? "" : " no-data"}">${e(valueText(row))}</b></div>`).join("");
  const head = headline ? `<div class="bars-headline" data-headline="${e(headline.key)}"><strong class="${Number.isFinite(headline.value) ? "" : "cell-null"}">${e(percentage(headline.value))}</strong><span>${e(headline.label)}</span></div>` : "";
  return `<div class="evidence-chart">${head}<div class="evidence-bars" role="img" aria-label="${e(aria)}">${rows}</div></div>`;
}
function optimization(row, currency) {
  const cost = row.funnel_search_cost;
  const count = Number.isSafeInteger(cost?.trial_count) && cost.trial_count > 0 ? cost.trial_count : null;
  const entries = (counts) => counts && typeof counts === "object" && !Array.isArray(counts)
    ? Object.entries(counts).filter(([, value]) => Number.isSafeInteger(value) && value >= 0) : [];
  const selection = entries(cost?.selection_counts), validation = entries(cost?.validation_counts);
  const selectionLabels = { screening_model1_m1_ohlc: value => `${n(value)} en Model1`, winner_revalidation_model4: value => `${n(value)} revalidación${value === 1 ? "" : "es"} en Model4` };
  const validationLabels = { wfo_validation_model4: "walk-forward", final_oos_model4: "OOS final" };
  const selectionText = selection.map(([key, value]) => selectionLabels[key]?.(value) || `${n(value)} ${humanize(key)}`);
  const validationText = validation.map(([key, value]) => `${validationLabels[key] || humanize(key)} ${n(value)}`);
  const incomplete = count !== null && (!selection.length || selection.reduce((sum, [, value]) => sum + value, 0) !== count || selection.length !== Object.keys(cost?.selection_counts || {}).length);
  const status = cost?.status && cost.status !== "complete" ? ` · estado: ${{incomplete: "incompleto", unavailable: "no disponible"}[cost.status] || humanize(cost.status)}` : "";
  const validationIncomplete = cost?.validation_counts && typeof cost.validation_counts === "object" && !Array.isArray(cost.validation_counts) && validation.length !== Object.keys(cost.validation_counts).length;
  const trialText = count === null ? "Coste de búsqueda no disponible para esta etapa" : `${n(count)} ensayos de selección${selectionText.length ? " · " + selectionText.join(" · ") : ""}${incomplete ? " · desglose de selección incompleto" : ""}`;
  const sharpe = Number.isFinite(cost?.undeflated_confidence) && Number.isFinite(cost?.deflated_confidence)
    ? `sin ajustar ${n(cost.undeflated_confidence)} · ajustada ${n(cost.deflated_confidence)} · ${count === null ? "recuento de ensayos no disponible" : n(count) + " ensayos de selección"}`
    : "no disponible";
  const family = row.family_search_cost;
  const positiveCount = (value) => Number.isSafeInteger(value) && value > 0 ? value : null;
  const familyCount = positiveCount(family?.trial_count);
  const familyCampaignCount = positiveCount(family?.campaign_trial_count);
  const familyDeflated = familyCount !== null && Number.isFinite(family?.deflated_confidence)
    ? n(family.deflated_confidence) : "no disponible";
  const campaignDeflated = familyCampaignCount !== null && Number.isFinite(family?.campaign_deflated_confidence)
    ? n(family.campaign_deflated_confidence) : "no disponible";
  const familyReason = typeof family?.reason === "string" && family.reason ? ": " + family.reason : "";
  const familyState = family?.status === "partial" ? " · parcial" + familyReason
    : family?.status === "unavailable" ? " · no disponible" + familyReason : "";
  const familyText = family
    ? `Familia ${family.library_strategy_id || "sin identificar"}: ${familyCount === null ? "intentos no disponibles" : n(familyCount) + " intentos en " + n(positiveCount(family.measured_campaigns) || 0) + " campaña(s)"} · confianza deflactada por familia ${familyDeflated} · campaña sola ${familyCampaignCount === null ? "sin recuento" : n(familyCampaignCount) + " intentos / " + campaignDeflated}${familyState} · evidencia aproximada del coste de búsqueda, no un criterio de aprobación.`
    : "";
  const familyCost = familyText ? `<p class="optimization-family-cost">${e(familyText)}</p>` : "";
  const searchCost = `<section class="optimization-search-cost"><h4>Coste de búsqueda</h4><p>${e(trialText + status)}</p><p>Validación fuera del recuento: ${e(validationText.length ? validationText.join(" · ") + (validationIncomplete ? " · desglose de validación incompleto" : "") : "no disponible")}</p><p>Confianza de Sharpe ajustada por búsqueda: ${e(sharpe)} · es una estimación del coste de búsqueda, no un criterio de aprobación.</p>${familyCost}</section>`;
  const screening = searchCost + (Object.hasOwn(row, "screening") ? renderOptimizationGrid(row.screening, currency) : "");
  if (screening && !(row.passes || []).length) return screening;
  return screening + ((row.passes || []).map((pass) => {
    const points = array(pass.grid_points_json), metrics = array(pass.grid_metrics_json), scores = array(pass.scores_json);
    const evidence = pointEvidence(points, metrics);
    const objectiveOnly = !metrics.some((m) => m && ["net_profit", "total_net_profit", "net", "max_drawdown", "total_trades"].some((key) => Object.hasOwn(m, key))) && (scores.some(Number.isFinite) || metrics.some((m) => Number.isFinite(m?.objective)));
    const indexed = points.map((point, position) => {
      const linked = evidence.find((row) => row.id === pointIndex(point));
      const metric = linked?.metric;
      // scores_json is explicitly parallel to grid_points_json; metric rows are not.
      const score = linked && !linked.ambiguous ? (position < scores.length ? scores[position] : metric?.objective) : null;
      const measured = Number.isFinite(net(metric)) || Number.isFinite(score);
      const state = Number.isFinite(score) ? "scored" : measured && net(metric) <= 0 && pass.objective_name === "net_profit_over_max_drawdown" ? "excluded" : measured ? "unscored" : "unmeasured";
      return { point, position, metric, score, state, selected: position === pass.best_index };
    });
    const surfaceAxes = Array.isArray(row.screening?.plan?.axes) ? row.screening.plan.axes.filter(axis => axis && typeof axis.name === "string") : [];
    const surfaceAvailable = row.screening && row.screening.available !== false && surfaceAxes.length === 2 && surfaceAxes.every(axis => Array.isArray(axis.values) && axis.values.length > 0);
    if (surfaceAvailable) {
      return `<details class="optimization-selection-record"><summary>Registro de selección · ${points.length} ${points.length === 1 ? "configuración" : "configuraciones"}</summary><p>Este registro puede ser una selección y no describe la grilla completa.</p>${facts([["Objetivo", pass.objective_name === "net_profit_over_max_drawdown" ? "Beneficio / DD monetario máx." : humanize(pass.objective_name)], ["Mejor puntuación", n(pass.best_score)], ["Resultado", result(pass.passed)]])}<div class="optimization-points">${indexed.map(item => `<section><h4>Configuración ${e(item.position + 1)}${item.selected ? " · seleccionada" : ""}</h4><p>Puntuación: ${e(n(item.score))} · ${e(item.state === "scored" ? "Puntuada" : item.state === "excluded" ? "Excluida de la selección" : item.state === "unscored" ? "Medida sin puntuación" : "Medición no disponible")}</p><p>${e(objectiveOnly ? "Desglose financiero no conservado para este punto." : `Neto ${money(net(item.metric), currency)} · DD ${money(item.metric?.max_drawdown, currency)} · ${n(item.metric?.total_trades)} operaciones según MT5`)}</p>${parameterTable(item.point.params)}</section>`).join("")}</div></details>`;
    }
    const keys = [...new Set(points.flatMap((point) => Object.keys(point.params || {})))];
    const dimensions = keys.map((key) => ({ key, values: [...new Set(points.map((point) => point.params?.[key]))].sort((a, b) => typeof a === "number" && typeof b === "number" ? a - b : String(a).localeCompare(String(b))) })).filter((axis) => axis.values.length > 1);
    const measured = indexed.filter((item) => item.state !== "unmeasured").length;
    const excluded = indexed.filter((item) => item.state === "excluded").length;
    const scored = indexed.filter((item) => item.state === "scored").length;
    const status = (item) => ({ scored: "Puntuación", excluded: "Excluida: beneficio no positivo", unscored: "Medida sin puntuación", unmeasured: "Medición no disponible" }[item.state]);
    const metricText = (item) => objectiveOnly ? "Desglose financiero no conservado para este punto." : `Neto ${money(net(item.metric), currency)} · DD ${money(item.metric?.max_drawdown, currency)} · ${n(item.metric?.total_trades)} operaciones según MT5`;
    // Roving tabindex: one tab stop per grid (the selected cell, else the first rendered one).
    const scoredValues = indexed.filter((item) => item.state === "scored").map((item) => item.score);
    const scoreLow = minOf(scoredValues), scoreHigh = maxOf(scoredValues);
    // Data, not a style attribute: the page CSP (style-src 'self') drops inline styles;
    // bindHeatmapNavigation() applies it through CSSOM.
    const magnitudeStyle = (item) => item.state === "scored" ? ` data-magnitude="${scoreHigh === scoreLow ? 1 : Number(((item.score - scoreLow) / (scoreHigh - scoreLow)).toFixed(2))}"` : "";
    const fmtScore = (value) => n(value, pass.objective_name === "net_profit_over_max_drawdown" ? " ×" : "");
    // The legend extremes are the existing cell scores (same formatter), not new statistics.
    const scale = scoredValues.length ? `<div class="heatmap-scale" role="group" aria-label="Escala de puntuación"><span data-scale-min>${e(fmtScore(scoreLow))}</span><span class="scale-bar" aria-hidden="true"></span><span data-scale-max>${e(fmtScore(scoreHigh))}</span></div>` : "";
    const stateKey = `<ul class="heatmap-key" aria-label="Leyenda de estados">${[["scored", "Puntuada"], ["excluded", "Excluida de la selección"], ["unscored", "Medida sin puntuación"], ["unmeasured", "Sin medición"]].map(([state, text]) => `<li data-key-state="${state}"><span class="key-swatch" aria-hidden="true"></span>${text}</li>`).join("")}<li class="key-selected"><span class="key-swatch" aria-hidden="true"></span>★ Seleccionada</li></ul>`;
    const figures = (item) => Number.isFinite(net(item.metric)) && !objectiveOnly ? `Neto ${money(net(item.metric), currency)}` : "";
    const hasSelected = indexed.some((item) => item.selected);
    let tabStopTaken = hasSelected;
    const cell = (item) => { const tabStop = item.selected || (!tabStopTaken && (tabStopTaken = true)); return `<div class="heatmap-cell${item.selected ? " is-selected" : ""}" data-grid-cell="${item.position}" data-state="${item.state}" data-selected="${item.selected}"${magnitudeStyle(item)} tabindex="${tabStop ? 0 : -1}" aria-label="${e(Object.entries(item.point.params || {}).map(([k,v]) => `${parameterLabel(k)} ${typeof v === "number" && Number.isFinite(v) ? formatParameterNumber(v) : v}`).join(', '))}; ${e(status(item))}${item.selected ? '; seleccionada' : ''}; ${e(metricText(item))}${Number.isFinite(item.score) ? `; ${e(`Puntuación ${fmtScore(item.score)}`)}` : ""}"><strong>${Number.isFinite(item.score) ? n(item.score, pass.objective_name === "net_profit_over_max_drawdown" ? " ×" : "") : Number.isFinite(net(item.metric)) ? money(net(item.metric), currency) : "—"}</strong><small>${item.selected ? "★ Seleccionada" : item.state === "excluded" ? "Excluida" : item.state === "scored" ? "Puntuación" : "Sin puntuación"}</small>${figures(item) ? `<span class="cell-figures"><span>${e(figures(item))}</span></span>` : ""}<span class="cell-evidence">${e(metricText(item))}</span></div>`; };
    let visual;
    if (dimensions.length === 2) {
      const [x, y] = dimensions;
      visual = `<div class="heatmap-wrap" role="region" aria-label="Mapa de configuraciones medidas" tabindex="0"><p class="heatmap-axis" data-axis="x">Eje horizontal: <strong>${e(parameterLabel(x.key))}</strong></p><p class="heatmap-axis" data-axis="y">Eje vertical: <strong>${e(parameterLabel(y.key))}</strong></p><table class="optimization-heatmap"><caption>Mapa de configuraciones medidas</caption><thead><tr><td></td>${x.values.map((value) => `<th scope="col"><span class="heatmap-axis-value">${e(typeof value === "number" && Number.isFinite(value) ? formatParameterNumber(value) : value)}</span></th>`).join("")}</tr></thead><tbody>${y.values.map((yv) => `<tr><th scope="row"><span class="heatmap-axis-value">${e(typeof yv === "number" && Number.isFinite(yv) ? formatParameterNumber(yv) : yv)}</span></th>${x.values.map((xv) => { const matches = indexed.filter((item) => item.point.params?.[x.key] === xv && item.point.params?.[y.key] === yv); return `<td>${matches.length ? matches.map(cell).join("") : '<span class="muted">Sin punto</span>'}</td>`; }).join("")}</tr>`).join("")}</tbody></table></div><div class="heatmap-footer">${scale}${stateKey}<details><summary>Cómo leer y navegar el mapa</summary><p class="heatmap-legend">★ Seleccionada: configuración elegida por el objetivo · puntuada: objetivo disponible · excluida: fuera de selección. Las celdas excluidas muestran el beneficio neto en ${e(currency || "divisa no documentada")}; no equivalen a pruebas fallidas. Teclado: use las flechas para moverse entre configuraciones, Inicio y Fin para ir a los extremos de la fila.</p></details></div>`;
    } else {
      visual = `<div class="optimization-list"><div class="optimization-points" role="group" aria-label="Puntos de optimización">${indexed.map((item) => `<div class="optimization-point ${item.selected ? "selected is-selected" : ""}" data-selected="${item.selected}" data-state="${item.state}"${magnitudeStyle(item)}><span>Punto ${e(item.position + 1)}${item.selected ? " · seleccionado" : ""}</span><strong>${e(n(item.score))}</strong><small>${e(status(item))}</small><p>${e(metricText(item))}</p>${parameterTable(item.point.params)} </div>`).join("") || '<p class="unavailable">Puntos no disponibles.</p>'}</div>${indexed.length ? `${scale}${stateKey}` : ""}</div>`;
    }
    return `<div class="journey-visual optimization-visual"><div><h4>${points.length === 1 ? "Una configuración registrada" : `${points.length} configuraciones ${objectiveOnly ? "registradas" : "comparadas"}`}</h4><p>${objectiveOnly && points.length === 1 ? "No hay una grilla multidimensional que comparar. " : ""}${objectiveOnly ? "Solo se conservan puntuaciones y parámetros en este registro. La lista puede ser una selección: no describe la grilla completa ni permite reconstruir beneficio, drawdown u operaciones. La puntuación no sustituye ese desglose financiero." : points.length === 1 ? "No hay una grilla multidimensional que comparar: se conserva el único punto registrado." : `${measured} registros con beneficio o puntuación · ${scored} puntuados · ${excluded} excluidos de selección.`}</p>${facts([["Objetivo", pass.objective_name === "net_profit_over_max_drawdown" ? "Beneficio / DD monetario máx." : humanize(pass.objective_name)], ["Mejor puntuación", n(pass.best_score)], ["Resultado", result(pass.passed)]])}</div>${visual}</div>`;
  }).join("") || '<p class="unavailable">No hay pasadas persistidas.</p>');
}
// Display-only comparisons preserve JSON types; absence never equals zero.
function sameSensitivityValue(a, b) {
  if (a === undefined || b === undefined || typeof a !== typeof b) return false;
  if (typeof a === "number" && (!Number.isFinite(a) || !Number.isFinite(b))) return false;
  if (Object.is(a, b)) return true;
  if (!a || !b || typeof a !== "object" || Array.isArray(a) !== Array.isArray(b)) return false;
  const keys = Object.keys(a);
  return keys.length === Object.keys(b).length
    && keys.every((key) => Object.hasOwn(b, key) && sameSensitivityValue(a[key], b[key]));
}
const sensitivityParams = (point) => point?.params && typeof point.params === "object" && !Array.isArray(point.params) ? point.params : null;
const sensitivityNumber = (value) => Math.abs(value) >= 1000 ? new Intl.NumberFormat('es-AR', { useGrouping: 'always', maximumFractionDigits: 12 }).format(Number(value.toPrecision(12))) : formatParameterNumber(value);
const sensitivityValue = (value) => typeof value === "number" ? (Number.isFinite(value) ? sensitivityNumber(value) : "No disponible") : value == null ? "No disponible" : JSON.stringify(value);
function sensitivityColumns(evidence, points) {
  const keys = [...new Set(evidence.flatMap(({ point }) => Object.keys(sensitivityParams(point) || {})))];
  const complete = evidence.length === points.length && evidence.every(({ point }) => sensitivityParams(point));
  const first = sensitivityParams(evidence[0]?.point);
  const common = keys.filter((key) => complete && evidence.every(({ point }) =>
    Object.hasOwn(point.params, key) && sameSensitivityValue(first[key], point.params[key])));
  const bases = evidence.filter(({ point }) => point?.offset === 0 && sensitivityParams(point));
  const base = bases.length === 1 && points.filter((point) => point?.offset === 0).length === 1 ? bases[0] : null;
  return { common: Object.fromEntries(common.map((key) => [key, first[key]])),
    varying: keys.filter((key) => !common.includes(key)), base };
}
function sensitivityParameterCell(point, key, base) {
  const params = sensitivityParams(point), original = sensitivityParams(base?.point);
  const present = params && Object.hasOwn(params, key) && params[key] !== undefined;
  const comparable = present && original && Object.hasOwn(original, key) && original[key] !== undefined;
  const changed = Boolean(comparable && !sameSensitivityValue(params[key], original[key]));
  const raw = present ? (typeof params[key] === "number" || typeof params[key] === "string" ? params[key] : sensitivityValue(params[key])) : undefined;
  return `<td ${present ? "data-parameter" : "data-missing-parameter"}="${e(key)}" data-parameter-change="${changed}"${typeof params?.[key] === "number" ? ' class="num"' : !present ? ' class="cell-null"' : ""}${sortAttr(raw)}><span class="sensitivity-parameter-value">${present ? e(sensitivityValue(params[key])) : "No disponible"}</span>${changed ? `<small class="sensitivity-change">≠ Base: ${e(sensitivityValue(original[key]))}</small>` : ""}</td>`;
}
function sensitivityMatrix(row, evidence, columns, fields, currency) {
  const base = columns.base;
  const variants = evidence.filter((item) => item.id !== base?.id && item.point && item.metric && !item.ambiguous && Number.isFinite(net(item.metric)));
  const ordered = [...variants].sort((a, b) => net(a.metric) - net(b.metric));
  const ratio = (value, original) => {
    if (!Number.isFinite(value) || !Number.isFinite(original) || original === 0) return null;
    const result = value / original * 100;
    return Number.isFinite(result) ? result : null;
  };
  const pct = (value) => n(value, " %");
  const extreme = (item) => item ? `${money(net(item.metric), currency)}<small>${pct(ratio(net(item.metric), row.baseline_net_profit))} de la base</small>` : 'No disponible';
  const kpis = `<div class="sensitivity-kpis"><div><span>Fracción robusta</span><strong>${e(percentage(row.robust_point_fraction))}</strong><small>Umbral: no declarado</small></div><div><span>Beneficio base</span><strong>${e(money(row.baseline_net_profit, currency))}</strong><small>${e(currency || 'Divisa no documentada')}</small></div><div><span>${ordered.length ? `Menor variante · punto ${ordered[0].id}` : 'Menor variante'}</span><strong>${extreme(ordered[0])}</strong></div><div><span>${ordered.length ? `Mayor variante · punto ${ordered.at(-1).id}` : 'Mayor variante'}</span><strong>${extreme(ordered.at(-1))}</strong></div></div>`;
  const metricValue = (item, key) => key === 'net_profit' ? net(item?.metric) : item?.metric?.[key];
  const rawValue = (value, key) => !Number.isFinite(value) ? 'No disponible' : key === 'total_trades' ? n(value) : `${formatDisplayNumber(value, 'money')}${key === 'max_drawdown_percent' ? ' %' : ''}`;
  const headerValue = (value) => typeof value === 'number' && Number.isFinite(value) ? (Math.abs(value) >= 1000 ? sensitivityNumber(value) : Number.isInteger(Number(value.toPrecision(12))) ? sensitivityNumber(value) : formatDisplayNumber(value, 'number').includes(',') ? formatDisplayNumber(value, 'money') : formatParameterNumber(value)) : sensitivityValue(value);
  const compare = (item, key) => {
    const value = metricValue(item, key), original = metricValue(base, key), percent = ratio(value, original);
    if (percent === null) return { value, percent: null, status: 'unavailable', label: 'No disponible' };
    const delta = value - original;
    const direction = key === 'total_trades' || delta === 0 || item.id === base.id ? 0 : (key === 'max_drawdown' || key === 'max_drawdown_percent' ? -1 : 1);
    const status = direction === 0 ? 'neutral' : delta * direction > 0 ? 'good' : 'bad';
    const distance = Number((Math.abs(delta) / Math.abs(original) * 100).toFixed(10));
    const level = distance < 5 ? 1 : distance < 15 ? 2 : 3;
    return { value, percent, status, level, label: status === 'good' ? '✓ Favorable' : status === 'bad' ? '! Adverso' : item.id === base.id ? '— Base' : '— Neutral' };
  };
  const parameter = (item) => {
    if (item.id === base?.id) return { text: 'Configuración base' };
    const name = item.point?.param_name, original = sensitivityParams(base?.point), params = sensitivityParams(item.point);
    const valid = (value) => value != null && (typeof value !== 'number' || Number.isFinite(value));
    if (!name || !original || !params || !Object.hasOwn(original, name) || !Object.hasOwn(params, name) || !valid(original[name]) || !valid(params[name])) return { text: 'Cambio no disponible' };
    return { text: `${parameterLabel(name)} ${headerValue(original[name])} → ${headerValue(params[name])}`, title: `Valores exactos: ${String(original[name])} → ${String(params[name])}` };
  };
  const headers = evidence.map((item) => { const p = parameter(item); return `<th scope="col">P${item.id} · ${item.id === base?.id ? 'base' : 'variante'}<small${p.title ? ` title="${e(p.title)}"` : ''}>${e(p.text)}</small></th>`; }).join('');
  const rows = fields.map(([key, label]) => `<tr data-matrix-field="${key}"><th scope="row">${e(label)}<small>${key === 'total_trades' ? 'recuento' : key === 'max_drawdown_percent' ? '%' : ['net_profit', 'expected_payoff', 'max_drawdown'].includes(key) ? e(currency || 'divisa no documentada') : 'ratio'}</small></th>${evidence.map((item) => { const c = compare(item, key); return `<td data-matrix-point="${item.id}" class="matrix-${c.status}${c.status === 'good' || c.status === 'bad' ? ` level-${c.level}` : ''}"><strong>${e(pct(c.percent))}</strong><small>${e(c.label)} · ${e(rawValue(c.value, key))}</small></td>`; }).join('')}</tr>`).join('');
  const balance = evidence.map((item) => { const comparisons = fields.filter(([key]) => key !== 'total_trades').map(([key]) => compare(item, key)); const available = comparisons.filter((c) => c.percent !== null); const good = available.filter((c) => c.status === 'good').length, bad = available.filter((c) => c.status === 'bad').length; return `<td data-matrix-balance="${item.id}"${item.id !== base?.id && available.length ? ` aria-label="${good} favorables, ${bad} adversas; ${available.length} métricas comparables"` : ''}>${item.id === base?.id ? '— Base' : !available.length ? 'No disponible' : `✓ ${good} · ! ${bad}<small>${available.length} comparables</small>`}</td>`; }).join('');
  const example = evidence.filter((item) => item.id !== base?.id).flatMap((item) => fields.map(([key, label]) => ({ item, key, label, c: compare(item, key) }))).find(({ c }) => c.percent !== null);
  const worked = example ? `Ejemplo · P${example.item.id}: ${example.label} ${rawValue(example.c.value, example.key)} frente a ${rawValue(metricValue(base, example.key), example.key)} de la base = ${pct(example.c.percent)} · ${example.c.label}.` : 'Ejemplo no disponible: no hay una celda comparable con la base.';
  return `<div class="sensitivity-overview"><span class="sensitivity-verdict">${row.passed === true ? '✓ ' : row.passed === false ? '! ' : '— '}${e(result(row.passed))}</span>${kpis}<p>La fracción robusta y el resultado son los persistidos. El beneficio por sí solo no reproduce el criterio.</p></div><section class="sensitivity-matrix-section"><p class="sensitivity-eyebrow">01 / Comparación por punto</p><h4>Matriz de estabilidad</h4><p class="sensitivity-subtitle">Cada celda = valor del punto / valor base × 100 · no es un criterio de robustez</p><div class="sensitivity-matrix-reading"><h5>Cómo leer la matriz</h5><p>Filas: métricas. Columnas: base y variantes. Cada celda es valor del punto ÷ valor base × 100; 100 % equivale a la base. ✓ favorable y ! adverso respetan la dirección de la métrica; operaciones es neutral.</p><p>${e(worked)}</p><p>La matriz es descriptiva y no reemplaza el criterio de robustez persistido.</p></div><p class="sensitivity-scroll-cue">Deslice para ver todos los puntos&nbsp;→</p><div class="data-table-wrap" role="region" tabindex="0" aria-label="Matriz de estabilidad"><table class="data-table sensitivity-matrix"><thead><tr><th scope="col">Métrica / unidad</th>${headers}</tr></thead><tbody>${rows}<tr class="matrix-balance"><th scope="row">Balance de métricas<small>Sin contar operaciones</small></th>${balance}</tr></tbody></table></div><div class="sensitivity-matrix-legend"><strong>Intensidad del cambio frente al 100 %</strong><p>La intensidad mide la distancia absoluta al 100 %; la valoración favorable o adversa depende de la dirección de cada métrica.</p><p>! Adverso / ✓ Favorable: &lt;5 · 5–&lt;15 · ≥15 puntos porcentuales. — Base / neutral. Operaciones no se gradúa.</p><div class="matrix-swatches">${['bad', 'good'].flatMap((state) => [1, 2, 3].map((level) => `<span class="matrix-${state} level-${level}">${state === 'bad' ? '!' : '✓'} ${['&lt;5', '5–&lt;15', '≥15'][level - 1]}</span>`)).join('')}</div></div></section>`;
}
function sensitivity(row, currency) {
  const metrics = array(row.grid_metrics_json), points = array(row.grid_points_json);
  const evidence = pointEvidence(points, metrics);
  const fields = [["net_profit", "Beneficio neto"], ["profit_factor", "Factor de beneficio"], ["expected_payoff", "Esperanza matemática"], ["max_drawdown", "DD monetario máximo"], ["max_drawdown_percent", "DD asociado (%)"], ["total_trades", "Operaciones según MT5"]];
  const columns = sensitivityColumns(evidence, points);
  const common = Object.keys(columns.common).length
    ? `<details class="sensitivity-common"><summary>Configuración común · todos los puntos</summary><p>Estos parámetros conservan el mismo valor en todos los puntos de la tabla.</p>${parameterTable(columns.common)}</details>`
    : '<p class="sensitivity-common-note">No hay parámetros comunes demostrados para todos los puntos; los valores disponibles se conservan en sus columnas.</p>';
  const legend = '<p class="sensitivity-evidence-legend"><strong>Base</strong>: Configuración base con offset cero · <strong>Vinculado</strong>: Registro vinculado por índice · <strong>Sin parámetros</strong>: Parámetros no disponibles · <strong>Sin métricas</strong>: Métricas no disponibles · <strong>Duplicado</strong>: Identidad duplicada; vínculo no disponible.</p>';
  const table = `${common}<details class="sensitivity-point-details"><summary>Detalle de puntos de sensibilidad</summary><div class="sensitivity-table-region data-table-wrap${evidence.length > 8 ? " sensitivity-table-scroll" : ""}" role="region" aria-label="Detalle de puntos de sensibilidad" tabindex="0"><table class="sensitivity-point-table data-table" data-sortable><caption>Sensibilidad · valores conservados por punto. Importes: ${e(currency || "divisa no documentada")}. Desplazamiento: offset declarado, no porcentaje inferido. ${columns.base ? "Base identificada por su offset cero; ≠ señala un valor distinto de esa base." : "Sin una base única con parámetros: no se infieren diferencias."}</caption><thead><tr>${sortHead("Índice y vínculo")}</th>${columns.varying.map((key) => `${sortHead(e(parameterLabel(key)), ` data-parameter-column="${e(key)}"`)}<small>${e(key)}</small></th>`).join("")}${sortHead("Desplazamiento", ' class="num"')}</th>${fields.map(([, label]) => `${sortHead(label, ' class="num"')}</th>`).join("")}</tr></thead><tbody>${evidence.map(({ id, point, metric, ambiguous }) => `<tr data-point-index="${id}" data-sensitivity-base="${id === columns.base?.id}"><th scope="row"${sortAttr(id)}>${id}${id === columns.base?.id ? '<strong class="sensitivity-base-label">Base</strong>' : ""}<small class="sensitivity-link-status">${ambiguous ? "Duplicado" : !point ? "Sin parámetros" : !metric ? "Sin métricas" : "Vinculado"}</small></th>${columns.varying.map((key) => sensitivityParameterCell(point, key, columns.base)).join("")}<td data-field="offset" ${numericCell(point?.offset ?? metric?.offset)}>${e(n(point?.offset ?? metric?.offset))}</td>${fields.map(([key]) => `<td data-field="${key}" ${numericCell(key === "net_profit" ? net(metric) : metric?.[key])}>${e(key === "max_drawdown_percent" ? n(metric?.[key], " %") : n(key === "net_profit" ? net(metric) : metric?.[key]))}</td>`).join("")}</tr>`).join("")}</tbody></table></div></details><details class="sensitivity-technical"><summary>Detalle técnico</summary><p>La identidad de punto debe ser única para vincular parámetros y métricas; no se asocian por posición. Los registros sin índice válido se conservan solo en la evidencia original. Un dato ausente o no finito no equivale a cero.</p>${legend}</details>`;
  return `${sensitivityMatrix(row, evidence, columns, fields, currency)}<p class="muted sensitivity-interpretation-limit">Un dato ausente o no finito no equivale a cero.</p>${table}`;
}
// Fold dates are inclusive at both ends, as in FoldWindow's persisted contract.
function foldDays(window) {
  const from = window?.from_date, to = window?.to_date;
  if (!/^\d{4}-\d{2}-\d{2}$/.test(from || "") || !/^\d{4}-\d{2}-\d{2}$/.test(to || "")) return null;
  const a = Date.parse(`${from}T00:00:00Z`), b = Date.parse(`${to}T00:00:00Z`);
  if (!Number.isFinite(a) || !Number.isFinite(b) || new Date(a).toISOString().slice(0, 10) !== from || new Date(b).toISOString().slice(0, 10) !== to || b < a) return null;
  return (b - a) / 86400000 + 1;
}
function foldSummary(folds) {
  const profits = folds.map(({ metric }) => net(metric)), trades = folds.map(({ metric }) => metric?.total_trades);
  const complete = profits.length > 0 && profits.every(Number.isFinite);
  const total = complete ? profits.reduce((a, b) => a + b, 0) : null;
  const mean = complete ? total / profits.length : null;
  const cv = mean > 0 && profits.length >= 2 ? Math.sqrt(profits.reduce((sum, value) => sum + (value - mean) ** 2, 0) / profits.length) / mean : null;
  let cumulative = 0;
  const series = profits.map((value) => {
    if (cumulative === null || !Number.isFinite(value)) return cumulative = null;
    cumulative += value;
    return Number.isFinite(cumulative) ? cumulative : (cumulative = null);
  });
  return { total: Number.isFinite(total) ? total : null, worst: complete ? Math.min(...profits) : null, best: complete ? Math.max(...profits) : null, cv: Number.isFinite(cv) ? cv : null, trades: trades.length && trades.every(Number.isFinite) ? trades.reduce((a, b) => a + b, 0) : null, series };
}
function cumulativePlot(series, currency, folds) {
  const finite = series.filter(Number.isFinite);
  if (!finite.length) return '<p class="unavailable">Beneficio acumulado no disponible.</p>';
  const low = Math.min(0, ...finite), high = Math.max(0, ...finite), span = high - low;
  // Fixed viewBox lanes keep every label bounded as the chart scales to its container.
  const width = Math.max(360, 85 + series.length * 95), left = 70, right = width - 18;
  const y = (value) => span ? 100 - (value - low) / span * 55 : 72;
  const coords = series.map((value, i) => Number.isFinite(value) ? { x: 115 + i * 95, y: y(value), value, i } : null).filter(Boolean);
  const label = series.map((value, i) => `Ventana ${folds[i].id + 1}: ${money(value, currency)}`).join('; ');
  const fit = (text, max) => `textLength="${Math.min(max, Math.max(1, text.length * 7))}" lengthAdjust="spacingAndGlyphs"`;
  // Avoid a near-zero extreme colliding with the mandatory zero tick.
  const ticks = [0, ...[low, high].filter((value) => value !== 0 && Math.abs(y(value) - y(0)) >= 14)];
  return `<svg class="wf-cumulative" viewBox="0 0 ${width} 140" role="img" aria-label="Beneficio neto acumulado: ${e(label)}"><line class="wf-axis" x1="${left}" x2="${left}" y1="45" y2="100"/><line class="wf-zero" x1="${left}" x2="${right}" y1="${y(0)}" y2="${y(0)}"/>${ticks.map((value) => { const text = value === 0 ? '0' : money(value); return `<text class="wf-tick" x="65" y="${y(value) + 3}" text-anchor="end" ${fit(text, 60)}>${e(text)}</text>`; }).join('')}<polyline points="${coords.map(({ x, y }) => `${x},${y}`).join(' ')}"/>${coords.map(({ x, y, value, i }) => { const text = money(value, currency); return `<circle cx="${x}" cy="${y}" r="3"><title>Ventana ${folds[i].id + 1}: ${e(text)}</title></circle><text class="wf-value-label" x="${x}" y="19" text-anchor="middle" ${fit(text, 88)}>${e(text)}</text><text class="wf-point-label" x="${x}" y="127" text-anchor="middle" ${fit(`V${folds[i].id + 1}`, 88)}>V${folds[i].id + 1}</text>`; }).join('')}</svg>`;
}
function walkForward(row, currency) {
  const metrics = array(row.fold_metrics_json), windows = array(row.fold_windows_json);
  const evidence = pointEvidence(windows, metrics).map((item) => ({ ...item, conflict: Boolean(item.point && item.metric && ['from_date', 'to_date'].some((key) => item.point[key] != null && item.metric[key] != null && item.point[key] !== item.metric[key])) }));
  const unlinked = (rows) => rows.filter((item) => pointIndex(item) === null || evidence.some(({ id, ambiguous }) => ambiguous && id === pointIndex(item)));
  const unlinkedWindows = [...unlinked(windows), ...evidence.filter(({ ambiguous, point, metric, conflict }) => !ambiguous && point && (!metric || conflict)).map(({ point }) => point)];
  const folds = [
    ...evidence.filter(({ ambiguous, metric }) => !ambiguous && metric).map(({ id, point, metric, conflict }) => ({ id: conflict ? null : id, conflict, window: conflict ? metric : point || metric, metric })),
    ...unlinked(metrics).map((metric) => ({ id: null, window: metric, metric })),
  ];
  const incompleteIdentity = unlinkedWindows.length > 0 || folds.some(({ id }) => id === null) || evidence.some(({ ambiguous, point, metric }) => ambiguous || !point || !metric);
  const foldWindowText = (window) => window?.from_date != null || window?.to_date != null ? (foldDays(window) === null ? 'Fechas no disponibles' : windowText(window)) : windowText(window);
  const entries = folds.map(({ id, window, metric, conflict }) => ({ label: conflict ? 'Conflicto de fechas' : id === null ? 'Sin vínculo' : `Ventana ${id + 1}`, note: foldWindowText(window), value: net(metric) }));
  const summary = incompleteIdentity ? { total: null, worst: null, best: null, cv: null, trades: null, series: [] } : foldSummary(folds);
  const stats = [["total_net_profit", "Beneficio neto total", money(summary.total, currency)], ["worst", "Peor ventana", money(summary.worst, currency)], ["best", "Mejor ventana", money(summary.best, currency)], ["cv", "Dispersión (CV poblacional)", percentage(summary.cv)], ["total_trades", "Operaciones totales", n(summary.trades)]];
  const fields = [["total_trades", "Ops.", "Operaciones"], ["net_profit", "Beneficio neto", "Beneficio neto"], ["profit_factor", "PF", "Factor de beneficio"], ["expected_payoff", "Expectativa", "Expectativa"], ["max_drawdown", "DD máx.", "DD monetario máximo"], ["max_drawdown_percent", "DD % (en DD máx.)", "DD % (en DD monetario máx.)"]];
  const caption = `Ventanas · días inclusivos; importes: ${currency || 'divisa no documentada'}`;
  const table = `<p class="wf-table-caption">${e(caption)}</p><div class="data-table-wrap" role="region" aria-label="Ventanas walk-forward" tabindex="0"><table class="data-table wf-table"><caption class="visually-hidden">${e(caption)}</caption><thead><tr><th title="Número de ventana">N.º</th><th title="Desde → hasta">Desde → hasta</th><th class="num" title="Días en ventana">Días</th>${fields.map(([, label, full]) => `<th class="num" title="${e(full)}">${e(label)}</th>`).join('')}</tr></thead><tbody>${folds.map(({ id, window, metric, conflict }) => `<tr><th scope="row">${conflict ? 'Conflicto de fechas' : id === null ? 'Sin vínculo' : id + 1}</th><td>${e(foldWindowText(window))}</td><td data-field="days" ${numericCell(foldDays(window))}>${e(n(foldDays(window)))}</td>${fields.map(([key]) => { const value = key === 'net_profit' ? net(metric) : metric?.[key]; return `<td data-field="${key}" ${numericCell(value)}>${e(key === 'net_profit' || key === 'max_drawdown' ? money(value, currency) : n(value, key === 'max_drawdown_percent' ? ' %' : ''))}</td>`; }).join('')}</tr>`).join('')}</tbody></table></div>`;
  const stat = ([key, label, value]) => `<div data-wf-stat="${key}"><dt>${e(label)}</dt><dd>${e(value)}</dd></div>`;
  return `<div class="wf-overview"><h4>Ventanas sucesivas dentro de muestra</h4><p>Walk-forward con parámetros fijos, sin reoptimización por ventana; no hay pares IS/OOS ni estabilidad de parámetros por ventana. Model1 es evidencia de selección, no aprobación.</p><dl class="compact-facts wf-stats"><div><dt>Resultado</dt><dd>${e(result(row.passed))}</dd></div><div data-headline="profitable_fold_fraction"><dt>Fracción rentable</dt><dd>${e(percentage(row.profitable_fold_fraction))}</dd></div><div><dt>Mayor aporte de una ventana</dt><dd>${e(percentage(row.max_fold_profit_share))}</dd></div>${[stats[0], stats[4], stats[3]].map(stat).join('')}</dl><p class="muted wf-explanation">El mayor aporte se calcula sobre la suma de las ventanas rentables, no sobre el beneficio neto total. El CV usa la desviación estándar poblacional dividida por la media positiva. Importes: ${e(currency || 'divisa no documentada')}.</p></div><div class="wf-comparison"><section><h4>Beneficio neto por ventana</h4><p class="muted">Escala común con referencia en cero · ${e(currency || 'divisa no documentada')}</p>${bars(entries, "Beneficio por ventana walk-forward", currency)}<dl class="compact-facts wf-extremes">${[stats[1], stats[2]].map(stat).join('')}</dl></section><section><h4>Resultado acumulado</h4><p class="muted wf-explanation">Suma de ventanas en orden, no curva de capital; deja de estar disponible ante un beneficio ausente.</p>${cumulativePlot(summary.series, currency, folds)}</section></div><h4>Detalle de ventanas</h4>${table}${unlinkedWindows.map((window) => `<p class="unavailable">Ventana declarada sin vínculo: ${e(foldWindowText(window))} · días: ${e(n(foldDays(window)))}</p>`).join('')}`;
}
// T5. A ladder is one row on its own axis: a dot per persisted level, a distinct marker for
// the original sequence and an end marker for the worst observed value. Position is only a
// drawing transform (the row's own min..max); every printed value is the persisted one and
// nothing is interpolated. A level without a value has no dot -- it is listed as unavailable.
// A lane is one label line: the phone rule draws labels at 17px, so lanes are 18 units apart and
// the first baseline sits 22 units under the top edge. Measured in Chromium, the 17px ascent
// reaches ~19 viewBox units above the baseline at 320px, so 14 clipped it; 22 leaves margin.
const LADDER_LEFT = 16, LADDER_RIGHT = 344, LADDER_LANE = 18, LADDER_TOP = 22;
const ladderAnchor = (x) => x < 80 ? "start" : x > 280 ? "end" : "middle";
function ladderSvg({ measure, ariaLabel, dots, original = null, worst = null, keyed = false }) {
  const drawn = dots.filter((dot) => Number.isFinite(dot.value));
  const values = [...drawn.map((dot) => dot.value), original, worst].filter(Number.isFinite);
  if (!values.length) return "";
  const low = minOf(values), high = maxOf(values);
  const x = (value) => Number((LADDER_LEFT + (high === low ? 0.5 : (value - low) / (high - low)) * (LADDER_RIGHT - LADDER_LEFT)).toFixed(2));
  const trackY = LADDER_TOP + Math.max(keyed ? drawn.length : 1, 1) * LADDER_LANE;
  const height = keyed ? trackY + 10 : trackY + 34;
  const dotMarks = keyed
    ? drawn.map((dot, index) => {
      const at = x(dot.value), laneY = LADDER_TOP + index * LADDER_LANE;
      return `<g data-quantile="${e(dot.key)}"><title>${e(dot.key)}: ${e(money(dot.value))}</title><line class="ladder-stem" x1="${at}" x2="${at}" y1="${laneY + 3}" y2="${trackY}"/><text class="ladder-label" x="${at}" y="${laneY}" text-anchor="${ladderAnchor(at)}">${e(dot.key)}</text><circle cx="${at}" cy="${trackY}" r="4"/></g>`;
    }).join("")
    : drawn.map((dot) => `<circle data-level="${e(dot.key)}" cx="${x(dot.value)}" cy="${trackY}" r="3.5"/>`).join("");
  const originalMark = Number.isFinite(original)
    ? `<rect class="ladder-original" data-marker="original" data-x="${x(original)}" x="${x(original) - 4}" y="${trackY - 4}" width="8" height="8" transform="rotate(45 ${x(original)} ${trackY})"/><text class="ladder-label" x="${x(original)}" y="${LADDER_TOP}" text-anchor="${ladderAnchor(x(original))}">Original</text>` : "";
  const worstMark = Number.isFinite(worst)
    ? `<rect class="ladder-worst" data-marker="worst_observed" data-x="${x(worst)}" x="${x(worst) - 1.5}" y="${trackY - 9}" width="3" height="18"/><text class="ladder-label" x="${x(worst)}" y="${trackY + 24}" text-anchor="${ladderAnchor(x(worst))}">Peor observado</text>` : "";
  return `<svg class="ladder-plot" data-measure="${measure}" viewBox="0 0 360 ${height}" role="img" aria-label="${e(ariaLabel)}"><line class="ladder-range" x1="${x(low)}" x2="${x(high)}" y1="${trackY}" y2="${trackY}"/>${dotMarks}${originalMark}${worstMark}</svg>`;
}
function monteCarlo(row, currency, runLabel) {
  const data = fieldValue(row.result_json) || {};
  const profitLevels = [["P10", data.profit_p10], ["P50", data.profit_p50], ["P90", data.profit_p90]];
  const drawdownLevels = [["P50", data.dd_p50], ["P80", data.dd_p80], ["P90", data.dd_p90], ["P95", data.dd_p95]];
  const quantilePlot = (entries, label, measure = "balance") => {
    const svg = ladderSvg({ measure, ariaLabel: `${label}: ${entries.map(([key, value]) => `${key} ${money(value, currency)}`).join("; ")}`,
      dots: entries.map(([key, value]) => ({ key, value })), keyed: true });
    return svg || '<p class="unavailable">Percentiles no disponibles.</p>';
  };
  // A level the payload lacks is an explicit unavailable slot, never a zero.
  const percentileRow = (entries, measure) => `<div class="percentile-row"${measure ? ` data-measure="${measure}"` : ""}>${entries.some(([, value]) => Number.isFinite(value))
    ? entries.map(([label, value]) => Number.isFinite(value) ? `<div><span>${label}</span><strong>${money(value)}</strong></div>` : `<div class="cell-null"><span>${label}</span><strong>No disponible</strong></div>`).join("")
    : '<p class="unavailable">Percentiles no disponibles.</p>'}</div>`;
  return `<div class="journey-visual mc-opening"><div><h4>Otra secuencia, otro resultado</h4><p>${runLabel ? `Simulación sobre ${e(runLabel)}` : 'Ejecución de referencia no identificada'}${Number.isSafeInteger(row.backtest_id) && row.backtest_id > 0 ? ` (backtest n.º ${e(row.backtest_id)})` : ''}. La divisa se documenta por separado para esta simulación.</p><p>${Number.isFinite(data.n_simulations) ? `${n(data.n_simulations)} simulaciones registradas.` : "Número de simulaciones no disponible."} Percentiles persistidos, no una distribución reconstruida.</p>${facts([["DD observado", money(row.real_max_drawdown, currency)], ["Probabilidad de cierre negativo", percentage(data.prob_end_negative)], ["Resultado", result(row.passed)]])}</div><div class="percentile-summary"><div><h4>Beneficio · ${e(currency || "divisa no documentada")}</h4>${quantilePlot(profitLevels, `Cuantiles del beneficio en ${currency || "divisa no documentada"}`)}${percentileRow(profitLevels)}</div><div><h4>Drawdown · ${e(currency || "divisa no documentada")}</h4>${quantilePlot(drawdownLevels, `Cuantiles del drawdown en ${currency || "divisa no documentada"}`, "drawdown")}${percentileRow(drawdownLevels, "drawdown")}</div></div></div>${monteCarloTradeSummary(row, data, currency)}${monteCarloDistribution(row, data, currency)}`;
}
// T4.2. The stored per-simulation metric distribution, read as the backend projected
// it (`recorded`, `not_recorded`, `malformed`) and never recomputed. Rows are levels,
// columns are metrics; each column is its own marginal distribution.
const MC_METRIC_LABELS = {
  net_profit: "Beneficio neto", net_profit_pct: "Beneficio neto (% capital inicial)",
  max_drawdown: "Drawdown máximo", max_drawdown_pct: "Drawdown máximo (% capital inicial)",
  profit_factor: "Factor de beneficio", win_rate_pct: "Aciertos (% operaciones conservadas)",
  return_to_drawdown: "Retorno / drawdown", max_losing_streak: "Racha máxima de pérdidas (operaciones)",
  expectancy: "Expectativa por operación", stagnation: "Estancamiento (posiciones de operación)",
};
const MC_REASONS = { no_kept_trades: "sin operaciones conservadas", no_losing_trades: "sin operaciones perdedoras", zero_drawdown: "drawdown cero" };
const MC_POLICY_LABELS = [
  ["max_drawdown_pct", "Drawdown máximo permitido (% capital inicial)"],
  ["drawdown_percentile", "Percentil de drawdown evaluado"],
  ["min_profit_p10_pct", "Beneficio neto P10 mínimo (% capital inicial)"],
  ["ruin_enabled", "Límite de ruina"],
  ["ruin_critical_loss_pct", "Pérdida crítica (% capital inicial)"],
  ["ruin_max_frequency_pct", "Frecuencia máxima de ruina (% simulaciones)"],
];
const mcValue = (value, unit) => Number.isFinite(value) ? n(value, unit.startsWith("percent") ? " %" : "") : "No disponible";
// T8. Only a declared policy refuses every capital but the recorded opening deposit
// (`robustness/input.py`); otherwise the percentages are of a reference amount. The storage
// projection calls any retained dictionary "declared", so only a structurally complete
// version-1 declaration counts as evidence; a partial or mistyped one is unreadable.
function declaredPolicy(row) {
  const policy = row.risk_policy;
  const value = policy?.status === "declared" ? policy.value : null;
  if (!value || typeof value !== "object" || Array.isArray(value) || value.version !== 1) return null;
  const limits = ["max_drawdown_pct", "drawdown_percentile", "min_profit_p10_pct"];
  if (value.ruin_enabled === true) limits.push("ruin_critical_loss_pct", "ruin_max_frequency_pct");
  else if (value.ruin_enabled !== false) return null;
  return limits.every((key) => typeof value[key] === "number" && Number.isFinite(value[key])) ? value : null;
}
const capitalBasis = (row) => declaredPolicy(row) ? "recorded" : row.risk_policy?.status === "not_declared" ? "reference" : "unverified";
// Same wording as `copy_es.MONTE_CARLO_DISTRIBUTION_COPY` `mc_dist_m_*_reference`.
const MC_REFERENCE_LABELS = { net_profit_pct: "Beneficio neto (% capital de referencia)", max_drawdown_pct: "Drawdown máximo (% capital de referencia)" };
function mcHead(metric, currency, basis = "recorded") {
  const reference = basis !== "recorded" && metric.unit === "percent_of_initial_capital";
  const label = (reference && MC_REFERENCE_LABELS[metric.name]) || MC_METRIC_LABELS[metric.name] || metric.name;
  return metric.unit.startsWith("account_currency") ? `${label} (${currency || "divisa no documentada"})` : label;
}
function mcCoverage(metric) {
  const reasons = Object.entries(metric.unavailable_reasons || {});
  return `${metric.defined} / ${metric.evaluated}${reasons.length ? ` (${reasons.map(([reason, count]) => `${count} ${MC_REASONS[reason] || reason}`).join(", ")})` : ""}`;
}
function monteCarloPolicy(row) {
  const policy = row.risk_policy;
  const declared = declaredPolicy(row);
  if (declared) return factsTable(MC_POLICY_LABELS.map(([key, label]) => [label, key === "ruin_enabled" ? (declared[key] === true ? "sí" : "no") : n(declared[key])]), "Política de riesgo congelada", ["Criterio", "Valor"], true);
  if (!policy || policy.status === "not_recorded") return '<p class="muted">Política de riesgo congelada no registrada.</p>';
  if (policy.status === "not_declared") return '<p class="muted">Sin política de riesgo declarada: rige el criterio heredado.</p>';
  return '<p class="unavailable" role="alert">La política de riesgo registrada no cumple su formato.</p>';
}
// T4.4. The retained cost record as labelled evidence, with the same wording as the
// Monte Carlo page and the report index (`copy_es.MONTE_CARLO_COST_COPY`; a backend
// test keeps the texts identical). Values are shown as stored and never recomputed;
// a field or limitation code without a label is still shown, named as unlabelled.
const MC_COST_LABELS = {
  source: "Fuente", observed: "Observado (UTC)", valid: "Vigencia (fechas del servidor)",
  currency: "Moneda de la cuenta", spread: "Puntos de spread adicionales por operación (mín.–máx.)",
  swap: "Swap adicional por lote y noche de cargo (mín.–máx.)", cutoff: "Corte de rollover (hora del servidor)",
  clock: "Base horaria del corte", multipliers: "Multiplicadores por día del corte (lunes a domingo)",
  version: "Versión del formato de costos", trades: "Operaciones cubiertas",
  charged: "Operaciones con noches de cargo", nights: "Noches de cargo ponderadas",
  lot_nights: "Lotes × noches de cargo", calc_mode: "Modo de cálculo del símbolo (observación actual)",
  profit_currency: "Moneda de beneficio (observación actual)", profile: "Perfil de ejecución vinculado",
  profile_currency: "Moneda de la cuenta (perfil vinculado)", symbol: "Símbolo (perfil vinculado)",
  symbol_suffix: "Sufijo del símbolo (perfil vinculado)", point: "Punto del símbolo (perfil vinculado)",
  contract_size: "Tamaño de contrato (perfil vinculado)", clock_reference: "Reloj del bróker (perfil vinculado)",
  model: "Modelo de costo", limitations: "Límites del modelo", unlabelled: "Dato registrado sin etiqueta",
};
const MC_COST_UNIT_POINTS = "puntos por operación";
const MC_COST_UNIT_SWAP = "por lote y noche de cargo";
const MC_COST_WEEKDAYS = "lunes,martes,miércoles,jueves,viernes,sábado,domingo".split(",");
const MC_COST_LIMITATIONS = {
  historical_swap_kept_in_net_pnl: "El swap histórico queda dentro del resultado neto original.",
  additional_adverse_cost_only: "Solo se resta costo adicional: nunca mejora ni acredita una operación.",
  spread_charged_once_per_trade: "El spread adicional se cobra una vez por operación.",
  cutoff_in_broker_server_time: "El corte se evalúa en la hora del servidor del bróker.",
  broker_holidays_and_exceptions_not_modelled: "No se modelan feriados ni excepciones del bróker más allá del calendario declarado.",
  current_instrument_facts_not_historical: "Los datos del símbolo son observaciones actuales: convierten unidades, no prueban el historial.",
  not_a_historical_reconstruction: "No es una reconstrucción del historial de spread ni de swap.",
  no_additional_tester_runs: "No ejecuta pruebas adicionales en el tester.",
  extra_spread_converted_at_close_quote_only: "Solo se convierte el spread adicional, con la cotización vigente al cierre de cada operación.",
  quote_freshness_limit_not_tick_completeness: "El límite de antigüedad de la cotización no prueba que se hayan observado todos los ticks.",
  net_pnl_and_account_currency_swap_not_converted: "El resultado neto y el swap en moneda de la cuenta no se convierten.",
};
const mcCostNumber = (value) => typeof value === "number" && Number.isFinite(value)
  ? value.toLocaleString("es-ES", { maximumFractionDigits: 10 })
  : value == null ? "No disponible" : String(value);
// FX5. A converted (v2) record's conversion as compact labelled rows, read from the
// retained metadata only (same wording as `copy_es.MONTE_CARLO_COST_COPY`). The per-trade
// quotes stay in the stored record, not in this list; any other stored field is still
// shown as unlabelled.
const MC_CONVERSION_LABELS = {
  currencies: "Conversión del costo (beneficio → cuenta)",
  route: "Ruta de conversión (tramo y precio usado)",
  policy: "Cotización aplicada en cada cierre",
  evidence: "Evidencia de conversión (sha256)",
  trades: "Operaciones convertidas",
};
const MC_CONVERSION_SIDES = { ask: "ask", bid_inverse: "1/bid" };
const MC_CONVERSION_QUOTES = {
  latest_at_or_before_close: "última registrada al cierre o antes, como máximo {seconds} s antes",
  latest_at_or_before_close_or_session_gap: "última registrada al cierre o antes, como máximo {seconds} s antes; en cierres registrados sin cotización reciente (mercado cerrado o pausa de cotizaciones que se reanuda dentro de 60 s), la vigente hasta 96 h antes",
};
const MC_CONVERSION_FILLS = { none_outside_evidence_window: "sin relleno fuera de la ventana de evidencia" };
const MC_CONVERSION_KNOWN = ["evidence_sha256", "policy", "route", "trades", "converted_trades"];
const MC_ROUTE_LEG_KEYS = ["currency_base", "currency_profit", "side", "symbol"];
const MC_POLICY_IMPLIED = { version: 1,
  pay_profit_currency: "ask_for_profit_base_leg_and_one_over_bid_for_inverse_leg" };
const isPlainObject = (value) => value !== null && typeof value === "object" && !Array.isArray(value);
// Whether a retained conversion has exactly the shape the compact summary reads.
const isSummarizable = (conversion) => isPlainObject(conversion) && Array.isArray(conversion.route)
  && conversion.route.length > 0
  && conversion.route.every((leg) => isPlainObject(leg) && Object.keys(leg).sort().join() === MC_ROUTE_LEG_KEYS.join()
    && MC_ROUTE_LEG_KEYS.every((key) => typeof leg[key] === "string"))
  && isPlainObject(conversion.policy) && typeof conversion.policy.quote === "string"
  && typeof conversion.policy.forward_fill === "string" && typeof conversion.policy.max_quote_age_seconds === "number"
  && typeof conversion.evidence_sha256 === "string" && Number.isInteger(conversion.converted_trades)
  && Array.isArray(conversion.trades);
function mcConversionRows(record) {
  if (!Object.hasOwn(record, "conversion")) return [];
  const conversion = record.conversion;
  const unlabelled = MC_COST_LABELS.unlabelled;
  if (!isSummarizable(conversion)) return [[`${unlabelled} · conversion`, JSON.stringify(conversion)]];
  const instrument = record.instrument || {};
  const policy = conversion.policy;
  const known = (table, key, fallback) => (Object.hasOwn(table, key) ? table[key] : fallback);
  const template = known(MC_CONVERSION_QUOTES, policy.quote, null);
  const quote = template ? template.replace("{seconds}", String(policy.max_quote_age_seconds)) : policy.quote;
  const rows = [
    [MC_CONVERSION_LABELS.currencies, `${instrument.currency_profit} → ${instrument.account_currency}`],
    [MC_CONVERSION_LABELS.route, conversion.route.map((leg) =>
      `${leg.symbol} (${leg.currency_base}/${leg.currency_profit}, ${known(MC_CONVERSION_SIDES, leg.side, leg.side)})`).join(" × ")],
    [MC_CONVERSION_LABELS.policy, `${quote}; ${known(MC_CONVERSION_FILLS, policy.forward_fill, policy.forward_fill)}`],
    [MC_CONVERSION_LABELS.evidence, conversion.evidence_sha256],
    [MC_CONVERSION_LABELS.trades, mcCostNumber(conversion.converted_trades)],
  ];
  const used = new Set(["quote", "forward_fill", ...(template ? ["max_quote_age_seconds"] : [])]);
  for (const key of Object.keys(policy).sort()) {
    if (used.has(key) || (Object.hasOwn(MC_POLICY_IMPLIED, key) && MC_POLICY_IMPLIED[key] === policy[key])) continue;
    rows.push([`${unlabelled} · conversion.policy.${key}`, JSON.stringify(policy[key])]);
  }
  for (const key of Object.keys(conversion).sort()) {
    if (MC_CONVERSION_KNOWN.includes(key)) continue;
    const raw = conversion[key];
    rows.push([`${unlabelled} · conversion.${key}`, typeof raw === "string" ? raw : JSON.stringify(raw)]);
  }
  return rows;
}
function mcCostRows(record) {
  const sections = { declaration: record.declaration || {}, coverage: record.coverage || {}, instrument: record.instrument || {} };
  const used = { declaration: new Set(), coverage: new Set(), instrument: new Set() };
  const rows = [];
  const add = (label, section, keys, text) => {
    if (!keys.some((key) => Object.hasOwn(sections[section], key))) return;
    keys.forEach((key) => used[section].add(key));
    rows.push([MC_COST_LABELS[label], text(keys.map((key) => sections[section][key]))]);
  };
  const currency = sections.declaration.account_currency || sections.instrument.account_currency || "divisa no documentada";
  add("source", "declaration", ["source"], ([v]) => String(v));
  add("observed", "declaration", ["observed_at_utc"], ([v]) => String(v));
  add("valid", "declaration", ["valid_from", "valid_to"], ([a, b]) => `${mcCostNumber(a)} .. ${mcCostNumber(b)}`);
  add("currency", "declaration", ["account_currency"], ([v]) => String(v));
  add("spread", "declaration", ["spread_extra_points_min", "spread_extra_points_max"], ([a, b]) => `${mcCostNumber(a)} – ${mcCostNumber(b)} ${MC_COST_UNIT_POINTS}`);
  add("swap", "declaration", ["swap_extra_per_lot_night_min", "swap_extra_per_lot_night_max"], ([a, b]) => `${mcCostNumber(a)} – ${mcCostNumber(b)} ${currency} ${MC_COST_UNIT_SWAP}`);
  add("cutoff", "declaration", ["rollover_cutoff"], ([v]) => String(v));
  add("clock", "declaration", ["clock_basis"], ([v]) => String(v));
  add("multipliers", "declaration", ["cutoff_weekday_multipliers"], ([weights]) => Array.isArray(weights) && weights.length === MC_COST_WEEKDAYS.length
    ? weights.map((weight, index) => `${MC_COST_WEEKDAYS[index]} ×${mcCostNumber(weight)}`).join(" · ")
    : Array.isArray(weights) ? weights.join(" / ") : String(weights));
  add("version", "declaration", ["version"], ([v]) => mcCostNumber(v));
  add("trades", "coverage", ["covered_trades", "trades"], ([a, b]) => `${mcCostNumber(a)} / ${mcCostNumber(b)}`);
  for (const [label, key] of [["charged", "charged_trades"], ["nights", "total_charge_nights"], ["lot_nights", "total_lot_charge_nights"]]) add(label, "coverage", [key], ([v]) => mcCostNumber(v));
  for (const [label, key] of [["calc_mode", "trade_calc_mode"], ["profit_currency", "currency_profit"], ["profile", "profile_sha256"], ["profile_currency", "account_currency"], ["symbol", "symbol"], ["symbol_suffix", "symbol_suffix"], ["point", "point"], ["contract_size", "contract_size"], ["clock_reference", "clock_reference"]]) add(label, "instrument", [key], ([v]) => mcCostNumber(v));
  rows.push(...mcConversionRows(record));
  if (record.model !== undefined) rows.push([MC_COST_LABELS.model, String(record.model)]);
  for (const section of ["declaration", "coverage", "instrument"]) {
    for (const key of Object.keys(sections[section]).sort()) {
      if (used[section].has(key)) continue;
      const raw = sections[section][key];
      rows.push([`${MC_COST_LABELS.unlabelled} · ${section === "declaration" ? key : `${section}.${key}`}`, Array.isArray(raw) ? raw.join(" / ") : raw !== null && typeof raw === "object" ? JSON.stringify(raw) : mcCostNumber(raw)]);
    }
  }
  for (const key of Object.keys(record).sort()) {
    if (key === "conversion") continue;
    if (!["model", "declaration", "coverage", "instrument", "limitations"].includes(key)) rows.push([`${MC_COST_LABELS.unlabelled} · ${key}`, JSON.stringify(record[key])]);
  }
  return rows;
}
function monteCarloCostContext(data) {
  const cost = data.cost_stress;
  const declaration = cost?.declaration;
  if (!declaration) return '<p class="muted">Sin estrés de costos declarado.</p>';
  const limits = Array.isArray(cost.limitations) && cost.limitations.length
    ? `<h5>${e(MC_COST_LABELS.limitations)}</h5><ul class="muted">${cost.limitations.map((code) => `<li>${e(Object.hasOwn(MC_COST_LIMITATIONS, code) ? MC_COST_LIMITATIONS[code] : code)}</li>`).join("")}</ul>`
    : "";
  return `<div class="mc-cost-context">${factsTable(mcCostRows(cost), "Estrés de costos congelado", ["Concepto", "Valor"])}${limits}</div>`;
}
// One ladder per stored metric: the levels as dots, the original sequence and the worst
// observed value as their own markers. Values come from the same formatter as the table.
function mcLadder(metric, levels, currency, basis, sharedCoverage) {
  const head = mcHead(metric, currency, basis);
  const text = (value) => mcValue(value, metric.unit);
  const dots = levels.map((level, index) => ({ key: String(level), value: metric.quantiles[index] }));
  const missing = dots.filter((dot) => !Number.isFinite(dot.value)).map((dot) => `${dot.key} %`);
  const ariaLabel = `${head}: secuencia original ${text(metric.original)}; ${dots.map((dot) => `nivel ${dot.key} %: ${text(dot.value)}`).join("; ")}; peor observado ${text(metric.worst_observed)}`;
  const svg = ladderSvg({ measure: /drawdown/.test(metric.name) ? "drawdown" : "balance", ariaLabel, dots, original: metric.original, worst: metric.worst_observed });
  const readout = [`Original: ${text(metric.original)}`, `Nivel ${levels[0]} %: ${text(metric.quantiles[0])}`, `Nivel ${levels.at(-1)} %: ${text(metric.quantiles[levels.length - 1])}`, `Peor observado: ${text(metric.worst_observed)}`, ...(missing.length ? [`Niveles no disponibles: ${missing.join(", ")}`] : [])];
  return `<figure class="mc-ladder" data-metric="${e(metric.name)}"><figcaption><strong>${e(head)}</strong>${sharedCoverage === `${mcCoverage(metric)}|${metric.unavailable}` ? "" : `<span>Simulaciones definidas / evaluadas: ${e(mcCoverage(metric))} · No disponibles: ${e(metric.unavailable)}</span>`}</figcaption>${svg || '<p class="unavailable">No disponible</p>'}<p class="ladder-readout">${e(readout.join(" · "))}</p><p class="mc-level-legend">${e(dots.map((dot) => `Nivel ${dot.key} %: ${text(dot.value)}`).join(" · "))}</p></figure>`;
}
function monteCarloDistribution(row, data, currency) {
  const projected = row.distribution;
  const title = "<h4>Distribución simulada de métricas</h4>";
  if (!projected || projected.status === "not_recorded") return `<div class="mc-distribution" data-distribution="not-recorded">${title}<p class="muted">Distribución no registrada: este resultado se guardó antes de que se conservara y no se recalcula al mostrarlo.</p></div>`;
  if (projected.status !== "recorded" || !projected.value) return `<div class="mc-distribution" data-distribution="malformed">${title}<p class="unavailable" role="alert">La distribución registrada no cumple su formato y no se muestra: se trata como evidencia dañada.</p></div>`;
  const distribution = projected.value;
  const metrics = distribution.metrics;
  const basis = capitalBasis(row);
  const capital = e(money(distribution.capital.amount, currency));
  const basisText = {
    recorded: `Porcentajes de beneficio y drawdown sobre el capital inicial registrado (${capital}), no sobre el pico.`,
    reference: `Porcentajes de beneficio y drawdown sobre el capital de referencia del criterio heredado (${capital}): el depósito inicial de las operaciones o el capital configurado, sin verificar como capital inicial registrado; no sobre el pico.`,
    unverified: `Porcentajes de beneficio y drawdown sobre el capital de referencia (${capital}); sin una política de riesgo registrada no se puede verificar su procedencia; no sobre el pico.`,
  }[basis];
  const rows = [["Secuencia original", (m) => mcValue(m.original, m.unit)],
    ...distribution.levels.map((level, index) => [`${level} %`, (m) => mcValue(m.quantiles[index], m.unit)]),
    ["Peor observado", (m) => mcValue(m.worst_observed, m.unit)],
    ["Simulaciones definidas / evaluadas", mcCoverage]];
  const table = `<p id="mc-distribution-note" class="mc-distribution-note muted">Cada columna se resume por separado; una fila no es una simulación conjunta. «Peor observado» es el extremo de ${e(n(data.n_simulations))} simulaciones, no una garantía futura.</p><p class="mc-scroll-cue">Desplaza horizontalmente para ver todas las métricas →</p><div class="comparison-table-region data-table-wrap" role="region" aria-label="Distribución simulada de métricas" tabindex="0"><table class="mc-distribution-table data-table" aria-describedby="mc-distribution-note"><caption class="visually-hidden">Distribución simulada de métricas</caption><thead><tr><th scope="col">Nivel</th>${metrics.map((metric) => `<th scope="col" class="num" data-metric="${e(metric.name)}">${e(mcHead(metric, currency, basis))}</th>`).join("")}</tr></thead><tbody>${rows.map(([label, cell]) => `<tr><th scope="row">${e(label)}</th>${metrics.map((metric) => `<td class="num${cell(metric) === "No disponible" ? " cell-null" : ""}" data-metric="${e(metric.name)}">${e(cell(metric))}</td>`).join("")}</tr>`).join("")}</tbody></table></div>`;
  const coverageCounts = metrics.map((metric) => `${mcCoverage(metric)}|${metric.unavailable}`);
  const sharedCoverage = coverageCounts.find((coverage) => coverageCounts.filter((candidate) => candidate === coverage).length > 1) || null;
  const sharedMetric = metrics.find((metric) => `${mcCoverage(metric)}|${metric.unavailable}` === sharedCoverage);
  const ladders = `<div class="mc-ladders" role="group" aria-label="Distribución simulada de métricas"><p class="ladder-legend muted"><i class="ladder-key ladder-key-level" aria-hidden="true"></i>Nivel de la distribución · <i class="ladder-key ladder-key-original" aria-hidden="true"></i>Secuencia original · <i class="ladder-key ladder-key-worst" aria-hidden="true"></i>Peor observado. La posición usa el rango propio de cada fila y solo es dibujo: los valores impresos son los registrados.</p>${sharedMetric ? `<p class="mc-shared-coverage muted">Salvo donde se indique otra cobertura: Simulaciones definidas / evaluadas: ${e(mcCoverage(sharedMetric))} · No disponibles: ${e(sharedMetric.unavailable)}</p>` : ""}${metrics.map((metric) => mcLadder(metric, distribution.levels, currency, basis, sharedCoverage)).join("")}</div>`;
  return `<details class="mc-distribution" data-distribution="recorded" open><summary>Distribución simulada de métricas · nivel, secuencia original y peor observado</summary><p class="muted">Métricas favorables en la cola inferior y adversas en la superior: al nivel 95 %, el 95 % de las simulaciones fue igual o mejor. <span data-capital-basis="${basis}">${basisText}</span> El estancamiento cuenta posiciones de operación sin nuevo máximo de balance, no días. Los cuantiles usan solo las simulaciones donde la métrica está definida.</p><p class="muted">«Secuencia original»: las mismas definiciones sobre las operaciones del backtest en su orden real, sin estrés de costos ni omisiones.</p>${ladders}${table}<h4>Política de riesgo congelada</h4>${monteCarloPolicy(row)}<h4>Estrés de costos congelado</h4>${monteCarloCostContext(data)}</details>`;
}
// Descriptive summaries already persisted in the Monte Carlo result. Values are read as
// stored (never recomputed), a missing or non-finite value stays "No disponible", and the
// currency is named only when the caller passes the baseline backtest's own currency.
// T8. What the frozen policy did with the ruin frequency: an applied limit, a declared
// policy without one, the legacy criterion (no ruin limit), or no valid record at all.
function ruinControl(row) {
  const policy = declaredPolicy(row);
  if (policy?.ruin_enabled === true) return ["applied", `Control aplicado por la política de riesgo congelada: cuenta como ruina una pérdida del ${n(policy.ruin_critical_loss_pct, " %")} del capital inicial, y una frecuencia superior al ${n(policy.ruin_max_frequency_pct, " %")} de las simulaciones rechaza el candidato.`];
  if (policy) return ["descriptive", "La política de riesgo congelada no declaró un límite de ruina: la frecuencia es un resultado descriptivo, no un control aplicado."];
  if (row.risk_policy?.status === "not_declared") return ["legacy", "Sin política de riesgo declarada: el criterio heredado no aplica un límite de ruina, así que la frecuencia es un resultado descriptivo, no un control aplicado."];
  return ["unknown", "No hay un registro válido de la política de riesgo: no se puede saber si la frecuencia de ruina fue un control aplicado."];
}
function monteCarloTradeSummary(row, data, currency) {
  const [control, controlText] = ruinControl(row);
  const unit = currency || "divisa no documentada";
  return `<div class="mc-trade-summary" data-measure="trade-risk"><h4>Rachas de pérdidas · operaciones</h4>${facts([["Racha máxima de pérdidas consecutivas", n(data.losing_streak_max)], ["Racha de pérdidas P50", n(data.losing_streak_p50)], ["Racha de pérdidas P90", n(data.losing_streak_p90)]])}<p class="muted">Peor racha observada en las simulaciones registradas; no es un máximo garantizado.</p><h4>Esperanza matemática por operación · ${e(unit)}</h4>${facts([["Esperanza por operación P2,5", money(data.expectancy_ci_low, currency)], ["Esperanza por operación P50", money(data.expectancy_ci_mid, currency)], ["Esperanza por operación P97,5", money(data.expectancy_ci_high, currency)]])}<p class="muted">Resultado medio por operación de cada simulación, resumido por percentiles.</p><h4>Ruina simulada</h4>${facts([["Frecuencia de ruina simulada", percentage(data.risk_of_ruin)]])}<p class="muted" data-ruin-control="${control}">Proporción de simulaciones que alcanzaron el umbral de ruina configurado. ${e(controlText)}</p></div>`;
}
const STAGES = { optimization: "Optimización", sensitivity: "Sensibilidad", classic_walk_forward: "Walk-forward clásico", true_walk_forward: "Walk-forward con reoptimización", monte_carlo: "Monte Carlo", professional_attempts: "Verificación de ejecución" };
// Ordered analytics entries immediately after Resumen.
const RESULT_ANALYTICS_TABS = [
  ["equity", "Curva de capital", "IS · OOS · drawdown"],
  ["breakdowns", "Análisis de resultados", "Año · mes · día · hora · duración"],
  ["trades", "Operaciones", "Listado ordenable"],
];
// The strip lists every journey row in its recorded order and reads the same fields as the
// journey: a stored `passed`, a recorded run or attempt list, or the row's stated absence.
export function recordedStages(rows) {
  return `<nav class="recorded-stages stage-rail" aria-label="Etapas registradas"><h2 id="stage-rail-heading">Etapas registradas</h2><div class="stage-tablist" role="tablist" aria-labelledby="stage-rail-heading" aria-orientation="vertical"><button type="button" role="tab" data-stage-key="summary"><strong>Resumen</strong><small>IS · OOS · comparativo</small></button>${RESULT_ANALYTICS_TABS.map(([key, label, subtitle]) => `<button type="button" role="tab" data-stage-key="${e(key)}"><strong>${e(label)}</strong><small>${e(subtitle)}</small></button>`).join("")}${rows.map((row) => {
    const recorded = row.kind === "run" ? row.evidence?.available === true : row.available === true || row.attempts?.length > 0;
    // An absent stage is stated, never shown as failed: only the recorded stop is "no alcanzada".
    if (!recorded) return stageLink(row, row.kind === "run" ? "#ejecuciones" : "#recorrido", row.absence_context === "stopped_after_oos_rejection" ? "No alcanzada" : "Sin registro disponible", "stage-absent");
    // Runs and execution attempts carry no stage verdict here: an attempt's PASS certifies the
    // execution, not the OOS gate, so it is reported as a recorded fact, never as "superado".
    if (row.kind === "run") return stageLink(row, "#ejecuciones", "Ejecución registrada");
    // Execution attempts are counted; an "attempts" row without that list (true walk-forward)
    // carries its own stored verdict and falls through to the recorded `passed` below.
    if (Array.isArray(row.attempts)) return stageLink(row, "#recorrido", `${row.attempts.length} ${row.attempts.length === 1 ? "ejecución registrada" : "ejecuciones registradas"}`);
    // Same wording as the journey's result(): a missing stored value reads "No evaluado".
    // Several optimization passes keep one value each, identified by their position.
    const passes = row.kind === "optimization" ? row.passes || [] : null;
    const stored = (value) => result(typeof value === "boolean" ? value : null);
    const text = passes
      ? passes.length > 1 ? passes.map((pass, index) => `Pasada ${index + 1}: ${stored(pass.passed)}`).join(" · ") : stored(passes[0]?.passed)
      : stored(row.passed);
    return stageLink(row, "#recorrido", text);
  }).join("")}<button type="button" role="tab" data-stage-key="como-opera"><strong>Cómo opera</strong></button><button type="button" role="tab" data-stage-key="evidencia"><strong>Evidencia técnica</strong></button></div><div class="stage-divider" aria-hidden="true"></div></nav>`;
}

function stageLink(row, target, text, state = "") {
  return `<button type="button" role="tab" data-stage-key="${e(row.key)}"${state ? ` class="${state}"` : ""}><strong>${e(STAGES[row.key] || row.label)}</strong><small>${e(text)}</small></button>`;
}
// `context.monteCarloCurrency` is optional: the caller supplies it only from a run that is
// the Monte Carlo baseline backtest itself. Every other stage ignores it.
export function journeyPresentation(rows, context = {}) {
  const analytical = [], coverage = [];
  rows.filter((row) => row.kind !== "run" && row.key !== "final_oos_m4").forEach((row) => {
    const available = row.kind === "optimization" && Object.hasOwn(row, "screening") ? true : row.available ?? Boolean(row.attempts?.length);
    if (!available || row.key === "professional_attempts" || row.attempts) {
      const attempts = row.attempts || [];
      const text = row.absence_context === "stopped_after_oos_rejection" ? "La evaluación se detuvo tras el rechazo del OOS. No hay un resultado registrado para esta prueba posterior; no se interpreta como una prueba ejecutada y fallida." : attempts.length ? `${attempts.length} ejecuciones registradas; ${attempts.filter((attempt) => attempt.receipt_authentication?.status === "authenticated").length} con recibo autenticado. Estos registros verifican las pruebas IS/OOS; no son una fase analítica adicional.` : row.key === "true_walk_forward" ? "No hay un registro vinculado de reoptimización por ventana. El walk-forward clásico, cuando existe, divide resultados en ventanas y no demuestra esa reoptimización." : row.key === "professional_attempts" ? "No hay un registro de recibos de ejecución en esta fuente. La evidencia histórica disponible se identifica por separado; no se presenta como ejecución autenticada." : "No hay un registro disponible de esta evaluación en la fuente consultada. Esto no permite afirmar si no se configuró, no se ejecutó o no se conservó.";
      const chronology = [...attempts].sort((a,b) => (parseUtcTime(a.dispatched_at_utc) || 0) - (parseUtcTime(b.dispatched_at_utc) || 0));
      coverage.push(`<section data-journey-key="${e(row.key)}"><h4>${e(STAGES[row.key] || row.label)}</h4><p>${text}</p>${chronology.length ? `<ol class="attempt-chronology">${chronology.map((attempt) => `<li><strong>${e(({ "winner-revalidation": "Revalidación IS", "final-oos": "OOS final" }[attempt.stage] || humanize(attempt.stage)))} · intento ${e(attempt.retry_ordinal ?? attempt.ordinal)}</strong><span>${e(({ PASS: "Superado", FAIL: "No superado", INCONCLUSIVE: "No concluyente" }[attempt.verdict] || "Resultado pendiente"))} · ${attempt.receipt_authentication?.status === "authenticated" ? "Recibo autenticado" : "Sin recibo autenticado"}</span></li>`).join("")}</ol>` : ""}${rawDisclosure("Registro técnico original", row)}</section>`);
      return;
    }
    const content = row.kind === "optimization" ? optimization(row, context.optimizationCurrency) : row.key === "sensitivity" ? sensitivity(row) : row.key === "classic_walk_forward" ? walkForward(row, (() => { const currency = fieldValue(row.provenance_json)?.robustness_backtest_kwargs?.currency; return typeof currency === 'string' && currency.trim() ? currency : undefined; })()) : row.key === "monte_carlo" ? monteCarlo(row, context.monteCarloCurrency || undefined, context.monteCarloRunLabel) : facts([["Resultado", result(row.passed)]]);
    analytical.push(`<section class="journey-entry" data-journey-key="${e(row.key)}"><header><span>${String(analytical.length + 1).padStart(2, "0")}</span><h3>${e(STAGES[row.key] || row.label)}</h3><p>Evidencia persistida</p></header><div class="panel">${content}${rawDisclosure("Evidencia original completa", row)}</div></section>`);
  });
  return `<section id="recorrido" class="section"><header class="section-heading"><span>03</span><h2>Del hallazgo a la prueba final</h2><p>Evidencia de evaluación</p></header><div class="journey">${analytical.join("")}</div>${coverage.length ? `<details class="stage-coverage panel"><summary>Cobertura y verificación de ejecución · ${coverage.length} registros</summary>${coverage.join("")}</details>` : ""}</section>`;
}
export function strategyPresentation(payload) {
  const design = payload.design || {}, raw = design.design || fieldValue(design.raw_design) || {};
  const behavior = design.behavior || {}, signals = raw.signals || {};
  const risk = fieldValue(behavior.risk) || raw.risk || {};
  const execution = fieldValue(behavior.execution) || raw.execution || {};
  const oos = payload.final_oos;
  const passes = payload.journey?.find((row) => row.kind === "optimization")?.passes || [];
  const latest = passes.at(-1);
  const selected = oos?.receipt_context?.available ? oos.receipt_context.effective_parameters : oos?.parameters?.available ? oos.parameters.values : fieldValue(latest?.best_params_json);
  const origin = oos?.receipt_context?.available ? "Parámetros efectivos del OOS final autenticado." : oos?.parameters?.available ? "Parámetros registrados de la ejecución OOS." : selected ? "Configuración elegida en optimización; no confirma los parámetros efectivos del OOS." : "La configuración elegida no está disponible; no se sustituye por valores por defecto.";
  const entry = fieldValue(behavior.entry_description) || signals.entry_description;
  const exit = fieldValue(behavior.exit_description) || signals.exit_description;
  const narrative = translatedRules(entry, exit);
  const riskText = `${risk.mode === "fixed_cash_risk" ? `Riesgo planificado de ${n(risk.risk_per_trade)} por operación, en la moneda de la cuenta. Las pérdidas pueden superarlo por huecos de precio o deslizamiento.` : `Modo declarado: ${humanize(risk.mode)}.`} ${execution.max_positions != null ? `Máximo de posiciones: ${execution.max_positions}.` : ""} ${risk.min_lot != null ? `Lote mínimo: ${n(risk.min_lot)}.` : ""} ${risk.max_lot != null ? `Lote máximo: ${n(risk.max_lot)}.` : ""}`;
  const rules = [["Cuándo entra", narrative?.entry || (execution.evaluate_on === "closed_bar" ? "Evalúa sobre vela cerrada. La condición completa se conserva en el diseño original; no se infiere a partir del nombre." : "La condición completa se conserva en el diseño original; no se infiere a partir del nombre.")], ["Cuándo sale", narrative?.exit || "Consulte la regla original de salida: no hay una traducción verificada para esta descripción."], ["Cómo controla el riesgo", riskText]];
  return `<section id="como-opera" class="section"><header class="section-heading"><span>02</span><h2>Cómo opera</h2><p>Reglas respaldadas por el diseño</p></header><div class="strategy-grid"><section class="panel strategy-rules"><p class="strategy-description">${e(narrative?.idea || "Estrategia definida por sus condiciones de entrada, salida y riesgo registradas.")}</p><ol class="logic-rules">${rules.map(([heading,text]) => `<li><h3>${heading}</h3><p>${e(text)}</p></li>`).join("")}</ol><p class="muted">Diseño de estrategia persistido · ${e(({ VERIFIED: "Verificado", GENERATED: "Generado" }[design.status] || humanize(design.status)))}</p>${rawDisclosure("Diseño y reglas originales completos", design)}</section><section class="panel selected-parameters"><h3>Configuración seleccionada</h3><p class="muted">${origin}</p>${parameterTable(selected)}${rawDisclosure("Identidad y ventanas exactas", { identity: payload.identity, source: payload.source, campaign_id: payload.campaign_id, campaign_window: payload.campaign_window })}</section></div></section>`;
}

// Roving-tabindex keyboard model for the optimization heatmap; binding twice is a no-op.
export function bindHeatmapNavigation(root) {
  // CSSOM is not blocked by the CSP that drops inline style attributes. Grid cells and the
  // non-2D list share one tint.
  root.querySelectorAll(".heatmap-cell[data-magnitude], .optimization-point[data-magnitude]").forEach((cell) => cell.style.setProperty("--magnitude", cell.dataset.magnitude));
  root.querySelectorAll(".optimization-heatmap").forEach((table) => {
    if (table.dataset.keyboardBound === "true") return;
    table.dataset.keyboardBound = "true";
    const makeStop = (target) => {
      table.querySelectorAll('.heatmap-cell[tabindex="0"]').forEach((cell) => { if (cell !== target) cell.setAttribute("tabindex", "-1"); });
      target.setAttribute("tabindex", "0");
    };
    // Pointer focus moves the single tab stop too, so Tab returns to the last visited cell.
    table.addEventListener("focusin", (event) => { const cell = event.target.closest?.(".heatmap-cell"); if (cell) makeStop(cell); });
    table.addEventListener("keydown", (event) => {
      const current = event.target.closest?.(".heatmap-cell");
      if (!current || event.altKey || event.metaKey) return;
      // rows[r][c] lists every cell of a grid square: duplicated configurations share one.
      const rows = [...table.tBodies[0].rows].map((row) => [...row.cells].map((td) => [...td.querySelectorAll(".heatmap-cell")]));
      const r = rows.findIndex((row) => row.some((cells) => cells.includes(current)));
      const c = rows[r].findIndex((cells) => cells.includes(current));
      const line = rows[r].flat();
      let target = null;
      if (event.key === "ArrowLeft" || event.key === "ArrowRight") {
        target = line[line.indexOf(current) + (event.key === "ArrowLeft" ? -1 : 1)] ?? null;
      } else if (event.key === "ArrowUp" || event.key === "ArrowDown") {
        const step = event.key === "ArrowUp" ? -1 : 1;
        for (let row = r + step; rows[row] && !target; row += step) target = rows[row][c]?.[0] ?? null;
      } else if (event.key === "Home" || event.key === "End") {
        const pool = event.ctrlKey ? rows.flat(2) : line;
        target = event.key === "Home" ? pool[0] : pool[pool.length - 1];
      } else return;
      if (!target && event.key.startsWith("Arrow")) {
        const vertical = event.key === "ArrowUp" || event.key === "ArrowDown";
        const direction = event.key === "ArrowUp" || event.key === "ArrowLeft" ? -1 : 1;
        const candidates = rows.flatMap((row, ri) => row.flatMap((cells, ci) => cells.map((cell) => ({ cell, dr: ri - r, dc: ci - c }))));
        const eligible = candidates.filter(({ dr, dc }) => (vertical ? dr : dc) * direction > 0);
        eligible.sort((a, b) => {
          const distance = ({ dr, dc }) => dr * dr + dc * dc;
          return distance(a) - distance(b) || Math.abs(vertical ? a.dc : a.dr) - Math.abs(vertical ? b.dc : b.dr);
        });
        target = eligible[0]?.cell ?? null;
      }
      event.preventDefault();
      if (!target || target === current) return;
      makeStop(target);
      target.focus();
    });
  });
}
