import { formatSpanishNumber } from "./format.mjs";

const esc = (v) => String(v ?? "").replaceAll("&", "&amp;").replaceAll("<", "&lt;").replaceAll(">", "&gt;").replaceAll('"', "&quot;").replaceAll("'", "&#39;");
const absent = (reason = "No hay evidencia registrada") => ({ status: "unavailable", reason });
const defs = [
  ["net_profit", "Beneficio neto", "money"], ["trade_count", "Operaciones MT5", "count"],
  ["sharpe_monthly_annualized", "Sharpe", "ratio"], ["profit_factor", "Factor de beneficio", "ratio"],
  ["return_to_max_drawdown", "Retorno / DD", "ratio"], ["win_rate_percent", "Acierto", "percent"],
  ["max_drawdown", "DD monetario máximo", "money"], ["max_drawdown_percent", "DD %", "percent"],
  ["expected_payoff", "Resultado medio", "money"], ["expectancy_r", "Expectativa R", "R"],
  ["sqn", "SQN", "ratio"], ["max_stagnation_days", "Estancamiento", "days"],
  ["runs_z", "Z-score", "ratio"], ["runs_probability_two_sided", "Probabilidad bilateral", "probability"],
  ["exposure_pct", "Exposición", "percent"], ["mean_bars_per_trade", "Barras medias por operación", "bars"],
  ["gross_profit", "Beneficio bruto", "money"], ["gross_loss", "Pérdida bruta", "money"],
  ["average_win", "Ganancia media", "money"], ["average_loss", "Pérdida media", "money"],
  ["extremes.largest_win", "Mayor ganancia neta por tramo", "money"], ["extremes.largest_loss", "Mayor pérdida neta por tramo", "money"],
  ["extremes.max_win_streak", "Racha ganadora por tramo", "count"], ["extremes.max_loss_streak", "Racha perdedora por tramo", "count"],
  ["extremes.average_hold_days", "Duración media por tramo", "days"],
];
const derived = new Set(["sharpe_monthly_annualized", "expectancy_r", "sqn", "runs_z", "runs_probability_two_sided", "exposure_pct", "mean_bars_per_trade"]);
function value(run, key) {
  if (derived.has(key)) return run?.trade_metrics?.[key] || absent(run?.trade_metrics?.reason);
  if (key === "trade_count") {
    const n = run?.metrics?.total_trades;
    return Number.isSafeInteger(n) && n >= 0 ? { status: "available", value: n } : absent();
  }
  const items = [...(run?.summaryData?.values || []), ...(run?.summaryGroups || []).flatMap((g) => g.metrics || [])];
  const found = items.find((item) => item.field === key || item.identifier === key);
  if (found) return found;
  return absent();
}
function number(item, unit) {
  if (item?.status !== "available" || typeof item.value !== "number" || !Number.isFinite(item.value)) return null;
  return unit === "probability" ? item.value * 100 : item.value;
}
function display(item, unit) {
  const n = number(item, unit);
  if (n === null) return `<span title="${esc(item?.reason || "No hay evidencia registrada")}" aria-label="No disponible: ${esc(item?.reason || "No hay evidencia registrada")}">No disponible</span>`;
  const suffix = { percent: " %", probability: " %", ratio: "", R: " R", days: " días", bars: " aprox.", money: item.currency ? ` ${esc(item.currency)}` : " · divisa no documentada" }[unit] || "";
  return `${unit === "bars" ? "≈ " : ""}${formatSpanishNumber(n)}${suffix}`;
}
function rows(run, keys) { return keys.map((key) => { const def = defs.find((d) => d[0] === key); return `<tr><th scope="row">${esc(def[1])}</th><td>${display(value(run, key), def[2])}</td></tr>`; }).join(""); }
function months(runs) {
  const entries = runs.flatMap(([tag, run]) => {
    const metric = run?.trade_metrics?.monthly_returns;
    return metric?.status === "available" && Array.isArray(metric.value) ? metric.value.filter((m) => Number.isInteger(m.year) && Number.isInteger(m.month) && m.month >= 1 && m.month <= 12 && Number.isFinite(m.net_change)).map((m) => ({ ...m, tag })) : [];
  });
  if (!entries.length) return '<section class="panel"><h3>Rendimiento mensual</h3><p>No disponible: no hay cambios mensuales registrados.</p></section>';
  const years = [...new Set(entries.map((m) => m.year))].sort((a, b) => a - b);
  let previous = null;
  const signed = (n) => `${n > 0 ? "+" : ""}${formatSpanishNumber(n)}`;
  return `<section class="panel summary-monthly"><h3>Rendimiento mensual${runs.length > 1 ? " · IS + OOS" : ""}</h3><div class="data-table-wrap"><table><caption>IS y OOS son ejecuciones independientes con su propio capital; no forman una cuenta continua. YTD suma únicamente los meses de cada ejecución.</caption><thead><tr><th>Año</th>${["Ene","Feb","Mar","Abr","May","Jun","Jul","Ago","Sep","Oct","Nov","Dic"].map((m) => `<th>${m}</th>`).join("")}<th>YTD por ejecución</th></tr></thead><tbody>${years.map((year) => `<tr><th scope="row">${year}</th>${Array.from({ length: 12 }, (_, i) => { const cells = entries.filter((m) => m.year === year && m.month === i + 1); const boundary = cells.length && previous && cells[0].tag !== previous; if (cells.length) previous = cells.at(-1).tag; return `<td${boundary ? ' class="boundary"' : ""}>${cells.length ? cells.map((m) => `<small>${esc(m.tag)}</small> ${signed(m.net_change)}`).join("<br>") : "—"}</td>`; }).join("")}<td>${runs.map(([tag]) => { const values = entries.filter((m) => m.year === year && m.tag === tag); return values.length ? `${esc(tag)} ${signed(values.reduce((sum, m) => sum + m.net_change, 0))}` : ""; }).filter(Boolean).join(" · ")}</td></tr>`).join("")}</tbody></table></div></section>`;
}
function methods(runs) { return `<p class="summary-methods">Métodos: Sharpe mensual anualizado con rf = 0; expectativa R usa riesgo planificado; SQN usa resultados netos y tope N = 100; Z usa prueba de rachas bilateral; exposición es unión de intervalos. Barras aproximadas según sesiones. ${runs.map(([tag, run]) => `${esc(tag)}: fórmula ${esc(run?.trade_metrics?.formula_version || "no disponible")}, origen ${esc(run?.trade_metrics?.origin || "no disponible")}`).join(" · ")}</p>`; }
export function renderSummary(is, oos, view = "oos") {
  const runs = [["IS", is], ["OOS", oos]];
  if (view === "comparativo") return `<section class="panel"><h3>IS revalidado vs OOS final</h3><p>Ventanas de duración distinta: no comparar beneficios o recuentos como tasas.</p><div class="data-table-wrap"><table><caption>Diferencia absoluta: OOS menos IS; porcentajes en puntos porcentuales (pp).</caption><thead><tr><th>Métrica</th><th>IS</th><th>OOS</th><th>Diferencia (OOS − IS)</th></tr></thead><tbody>${defs.map(([key, label, unit]) => { const a = value(is, key), b = value(oos, key), x = number(a, unit), y = number(b, unit); const comparable = unit !== "money" || a.currency && a.currency === b.currency; const delta = x === null || y === null || !comparable ? absent("Faltan valores comparables o moneda común") : { status: "available", value: y - x, currency: a.currency }; return `<tr><th scope="row">${esc(label)}</th><td>${display(a, unit)}</td><td>${display(b, unit)}</td><td>${unit === "percent" || unit === "probability" ? (delta.status === "available" ? `${formatSpanishNumber(delta.value)} pp` : display(delta, "ratio")) : display(delta, unit)}</td></tr>`; }).join("")}</tbody></table></div></section>${months(runs)}${methods(runs)}`;
  const run = view === "is" ? is : oos, tag = view === "is" ? "IS" : "OOS";
  const kpis = defs.slice(1, 11);
  return `<section class="panel summary-hero"><p>Beneficio neto · ${tag}</p><strong>${display(value(run, "net_profit"), "money")}</strong><p>${esc(run?.model || "Modelo no disponible")} · ${esc(run?.symbol || "Activo no disponible")} · ${esc(run?.timeframe || "Temporalidad no disponible")}</p></section>${!run?.trade_metrics || run.trade_metrics.status === "unavailable" ? '<p class="notice">Métricas de operaciones no disponibles para esta ejecución; se muestran los datos existentes.</p>' : ""}<section class="panel"><h3>Indicadores principales</h3><div class="summary-kpis">${kpis.map(([key, label, unit]) => `<div><span>${esc(label)}</span><strong>${display(value(run, key), unit)}</strong></div>`).join("")}</div></section><h3>Estadísticas</h3><div class="summary-statistics"><section class="panel"><h4>Estrategia</h4><table><tbody>${rows(run, ["return_to_max_drawdown", "expected_payoff", "max_stagnation_days", "runs_z", "runs_probability_two_sided", "exposure_pct", "mean_bars_per_trade"])}</tbody></table></section><section class="panel"><h4>Operaciones</h4><table><tbody>${rows(run, defs.slice(16).map((d) => d[0]))}</tbody></table></section></div>${months([[tag, run]])}${methods([[tag, run]])}`;
}
