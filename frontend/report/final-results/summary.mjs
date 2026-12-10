import { formatDisplayNumber, moneyHtml } from "./format.mjs";

const esc = (v) => String(v ?? "").replaceAll("&", "&amp;").replaceAll("<", "&lt;").replaceAll(">", "&gt;").replaceAll('"', "&quot;").replaceAll("'", "&#39;");
const absent = (reason = "No hay evidencia registrada") => ({ status: "unavailable", reason });
const defs = [
  ["net_profit", "Beneficio neto", "money"], ["trade_count", "Operaciones MT5", "count"],
  ["sharpe_monthly_annualized", "Sharpe", "ratio"], ["profit_factor", "Factor de beneficio", "multiple"],
  ["return_to_max_drawdown", "Retorno / DD", "multiple"], ["win_rate_percent", "Acierto por deal de cierre", "percent"],
  ["max_drawdown", "DD monetario máximo", "money"], ["max_drawdown_percent", "DD del evento monetario", "percent"],
  ["expected_payoff", "Resultado medio", "money"], ["expectancy_r", "Expectativa R", "R"],
  ["sqn", "SQN", "ratio"], ["max_stagnation_days", "Estancamiento", "days"],
  ["runs_z", "Z-score (prueba de rachas)", "ratio"], ["runs_probability_two_sided", "p-valor (prueba de rachas)", "probability"],
  ["exposure_pct", "Exposición", "percent"], ["mean_bars_per_trade", "Barras medias por operación", "bars"],
  ["gross_profit", "Beneficio bruto", "money"], ["gross_loss", "Pérdida bruta", "money"],
  ["average_win", "Ganancia media", "money"], ["average_loss", "Pérdida media", "money"],
  ["extremes.largest_win", "Mayor ganancia neta por tramo", "money"], ["extremes.largest_loss", "Mayor pérdida neta por tramo", "money"],
  ["extremes.max_win_streak", "Racha ganadora por tramo", "count"], ["extremes.max_loss_streak", "Racha perdedora por tramo", "count"],
  ["extremes.average_hold_days", "Duración media por tramo", "days"],
];
const derived = new Set(["sharpe_monthly_annualized", "expectancy_r", "sqn", "runs_z", "runs_probability_two_sided", "exposure_pct", "mean_bars_per_trade"]);
const scalarFields = { net_profit: "total_net_profit", profit_factor: "profit_factor", max_drawdown: "max_drawdown", final_balance: "final_balance" };
function currency(run) {
  for (const fact of [run?.currency, run?.snapshot?.context?.currency, run?.receipt_context?.currency]) {
    if (fact?.status === "available" && typeof fact.value === "string" && fact.value.trim()) return fact.value;
  }
  return null;
}
function value(run, key) {
  if (derived.has(key)) return run?.trade_metrics?.[key] || absent(run?.trade_metrics?.reason);
  if (key === "trade_count") {
    const n = run?.metrics?.total_trades;
    return Number.isSafeInteger(n) && n >= 0 ? { status: "available", value: n } : absent();
  }
  const items = [...(run?.summaryData?.values || []), ...(run?.summaryGroups || []).flatMap((g) => g.metrics || [])];
  const aliases = key.startsWith("extremes.") ? [key.slice(9), key] : key === "max_drawdown_percent" ? ["balance_drawdown_maximal_percent", key] : [key];
  const found = aliases.map((alias) => items.find((item) => item.field === alias || item.identifier === alias)).find(Boolean);
  if (found) return found;
  const scalar = run?.metrics?.[scalarFields[key]];
  if (typeof scalar === "number" && Number.isFinite(scalar)) return { status: "available", value: scalar, currency: currency(run) };
  return absent();
}
function number(item, unit) {
  const raw = unit === "bars" && item?.value && typeof item.value === "object" ? item.value.mean : item?.value;
  if (item?.status !== "available" || typeof raw !== "number" || !Number.isFinite(raw)) return null;
  if (unit === "count" && !Number.isSafeInteger(raw)) return null;
  return unit === "probability" ? raw * 100 : raw;
}
function display(item, unit, signed = false) {
  const n = number(item, unit);
  if (n === null) return `<span class="summary-unavailable" title="${esc(item?.reason || "No hay evidencia registrada")}" aria-label="No disponible: ${esc(item?.reason || "No hay evidencia registrada")}">No disponible</span>`;
  if (unit === "money") return moneyHtml(n, item.currency, signed && n > 0 ? "+" : "");
  const suffix = { percent: " %", probability: " %", ratio: "", multiple: " ×", R: " R", days: " días", bars: "" }[unit] || "";
  const formatted = formatDisplayNumber(n, unit);
  return `${unit === "bars" && item.approximate ? "≈ " : ""}${signed && n > 0 ? "+" : ""}${formatted}${suffix}`;
}
const economic = new Set(["net_profit", "gross_profit", "gross_loss", "average_win", "average_loss", "extremes.largest_win", "extremes.largest_loss"]);
const higherBetter = new Set(["sharpe_monthly_annualized", "profit_factor", "win_rate_percent", "expected_payoff", "expectancy_r", "sqn", "average_win"]);
const lowerBetter = new Set();
const lossMagnitude = new Set(["average_loss"]);
const signClass = (n) => n > 0 ? "sign-positive" : n < 0 ? "sign-negative" : "";
function economicValue(run, key, unit) {
  const item = value(run, key), n = number(item, unit);
  return economic.has(key) && n !== null ? `<span class="${signClass(n)}">${display(item, unit, true)}</span>` : display(item, unit);
}
function deltaClass(key, x, y) {
  if (x === null || y === null) return "";
  const improvement = higherBetter.has(key) ? y - x : lowerBetter.has(key) ? x - y : lossMagnitude.has(key) ? Math.abs(x) - Math.abs(y) : 0;
  return signClass(improvement);
}
function rows(run, keys) { return keys.map((key) => { const def = defs.find((d) => d[0] === key); return `<tr><th scope="row"${key === "runs_probability_two_sided" ? ' title="Es el valor p bilateral de la prueba de rachas; no es una probabilidad de éxito."' : ""}>${esc(def[1])}</th><td>${economicValue(run, key, def[2])}</td></tr>`; }).join(""); }
function months(runs) {
  const entries = runs.flatMap(([tag, run]) => {
    const metric = run?.trade_metrics?.monthly_returns;
    return metric?.status === "available" && Array.isArray(metric.value) ? metric.value.filter((m) => Number.isInteger(m.year) && Number.isInteger(m.month) && m.month >= 1 && m.month <= 12 && Number.isFinite(m.net_change)).map ( (m) => ({ ...m, tag })) : [];
  });
  const missing = runs.filter(([, run]) => run?.trade_metrics?.monthly_returns?.status !== "available").map(([tag, run]) => `<p>${esc(tag)}: ${display(absent(run?.trade_metrics?.monthly_returns?.reason || run?.trade_metrics?.reason), "money")}</p>`).join("");
  if (!entries.length) return `<section class="panel summary-monthly"><h3>Rendimiento mensual</h3>${missing || "<p>No disponible: no hay cambios mensuales registrados.</p>"}</section>`;
  const years = [...new Set(entries.map((m) => m.year))].sort((a, b) => a - b);
  let previous = null;
  const maxMagnitude = Math.max(...entries.map((m) => Math.abs(m.net_change)), 0);
  const magnitude = (n) => !n || !maxMagnitude ? 0 : Math.min(3, Math.ceil(Math.abs(n) / maxMagnitude * 3));
  const signed = (n) => `${n >= 0 ? "+" : ""}${new Intl.NumberFormat("es-ES", { minimumFractionDigits: 2, maximumFractionDigits: 2, useGrouping: "always" }).format(n)}`;
  return `<section class="panel summary-monthly"><h3>Rendimiento mensual${runs.length > 1 ? " · IS + OOS" : ""}</h3><p class="summary-legend">Importes con signo: ganancia (+), pérdida (−); intensidad según magnitud mensual. La línea marca el cambio de ejecución.</p>${missing}<div class="data-table-wrap" role="region" aria-label="Rendimiento mensual" tabindex="0"><table><caption>IS y OOS son ejecuciones independientes con su propio capital; no forman una cuenta continua. YTD suma únicamente los meses de cada ejecución.</caption><thead><tr><th scope="col">Año</th>${["Ene","Feb","Mar","Abr","May","Jun","Jul","Ago","Sep","Oct","Nov","Dic"].map((m) => `<th scope="col">${m}</th>`).join("")}<th scope="col">YTD por ejecución</th></tr></thead><tbody>${years.map((year) => `<tr><th scope="row">${year}</th>${Array.from({ length: 12 }, (_, i) => { const cells = entries.filter((m) => m.year === year && m.month === i + 1); return `<td>${cells.length ? cells.map((m) => { const boundary = previous && m.tag !== previous; previous = m.tag; return `<span class="monthly-entry ${signClass(m.net_change)}${boundary ? " boundary" : ""}" data-magnitude="${magnitude(m.net_change)}"><small>${esc(m.tag)}</small> ${signed(m.net_change)}</span>`; }).join("") : "—"}</td>`; }).join("")}<td class="monthly-ytd">${runs.map(([tag]) => { const values = entries.filter((m) => m.year === year && m.tag === tag); const total = values.reduce((sum, m) => sum + m.net_change, 0); return values.length ? `<span class="${signClass(total)}">${esc(tag)} ${signed(total)}</span>` : ""; }).filter(Boolean).join(" · ")}</td></tr>`).join("")}</tbody></table></div></section>`;
}
function methods(runs) {
  return `<p class="summary-methods">Métodos: Sharpe mensual anualizado con rf = 0; expectativa R usa riesgo planificado; SQN usa resultados netos y tope N = 100; Z usa prueba de rachas bilateral; exposición es unión de intervalos. Barras aproximadas según sesiones.</p><details class="summary-provenance"><summary>Procedencia de las métricas</summary><p>${runs.map(([tag, run]) => { const m = run?.trade_metrics; const provenance = m?.provenance && typeof m.provenance === "object" ? Object.entries(m.provenance).map(([key, source]) => `${key}: ${typeof source === "string" ? source : JSON.stringify(source)}`).join("; ") : "no disponible"; return `${esc(tag)}: fórmula ${esc(m?.formula_version || "no disponible")}, origen ${esc(m?.origin || "no disponible")}, procedencia ${esc(provenance)}`; }).join(" · ")}</p></details>`;
}
function groupCurrency(html) {
  return html.replace(/<section class="panel[^>]*>[\s\S]*?<\/section>/g, (section) => {
    if (!section.includes('data-currency="unknown"') || section.includes('data-currency="documented"')) return section;
    const badge = '<span class="currency-unavailable" title="Divisa no documentada en la evidencia" aria-label="Divisa no documentada en la evidencia">n/d</span>';
    const note = `<span class="summary-currency-note">Divisa: ${badge}</span>`;
    return section.replaceAll(` ${badge}`, '').replace(/(<(h3|h4|p)\b[^>]*>[^<]*)(<\/\2>)/, `$1 ${note}$3`);
  });
}
export function renderSummary(is, oos, view = "oos") {
  const runs = [["IS", is], ["OOS", oos]];
  const isLabel = is?.summaryLabel || "IS", oosLabel = oos?.summaryLabel || "OOS";
  if (view === "comparativo") return groupCurrency(`<section class="panel"><h3>${esc(isLabel)} vs ${esc(oosLabel)}</h3><p>Ejecuciones independientes con su propio capital. Ventanas de duración distinta: no comparar beneficios, recuentos ni días de estancamiento como tasas.</p><p class="summary-legend">Diferencia: <span class="sign-positive">favorable</span> / <span class="sign-negative">desfavorable</span>; sin color cuando no hay dirección favorable definida. El signo indica OOS menos IS.</p><div class="data-table-wrap" role="region" aria-label="Comparación IS y OOS" tabindex="0"><table class="summary-comparison-table"><caption>Diferencia absoluta: OOS menos IS; porcentajes en puntos porcentuales (pp).</caption><thead><tr><th scope="col">Métrica</th><th scope="col">${esc(isLabel)}${is?.summaryWindow ? ` · ${esc(is.summaryWindow)}` : ""}</th><th scope="col">${esc(oosLabel)}${oos?.summaryWindow ? ` · ${esc(oos.summaryWindow)}` : ""}</th><th scope="col">Diferencia (OOS − IS)</th></tr></thead><tbody>${defs.map(([key, label, unit]) => { const a = value(is, key), b = value(oos, key), x = number(a, unit), y = number(b, unit); const comparable = unit !== "money" || a.currency && a.currency === b.currency; const delta = x === null || y === null || !comparable ? absent("Faltan valores comparables o moneda común") : { status: "available", value: y - x, currency: a.currency, approximate: a.approximate || b.approximate }; return `<tr><th scope="row"${key === "runs_probability_two_sided" ? ' title="Es el valor p bilateral de la prueba de rachas; no es una probabilidad de éxito."' : ""}>${esc(label)}</th><td>${economicValue(is, key, unit)}</td><td>${economicValue(oos, key, unit)}</td><td class="${delta.status === "available" ? deltaClass(key, x, y) : ""}">${unit === "percent" || unit === "probability" ? (delta.status === "available" ? `${delta.value > 0 ? "+" : ""}${formatDisplayNumber(delta.value, "percent")} pp` : display(delta, "ratio")) : display(delta, unit, true)}${delta.status === "available" && deltaClass(key, x, y) ? `<small class="summary-delta-label"> ${deltaClass(key, x, y) === "sign-positive" ? "favorable" : "desfavorable"}</small>` : ""}</td></tr>`; }).join("")}</tbody></table></div></section>${months(runs)}${methods(runs)}`);
  const run = view === "is" ? is : oos, tag = view === "is" ? "IS" : "OOS";
  const kpis = defs.slice(1, 11);
  const unavailable = !run?.trade_metrics || run.trade_metrics.status === "unavailable";
  const runCurrency = currency(run);
  const capitalSource = run?.trade_metrics?.provenance?.capital;
  const capitalConflict = typeof capitalSource === "string" && capitalSource.includes(" vs ");
  const capital = capitalConflict ? "Capital en conflicto" : run?.capital?.available && Number.isFinite(run.capital.initial) ? `${run.capital.derived ? "Balance inicial derivado" : "Capital inicial"} ${formatDisplayNumber(run.capital.initial)}${runCurrency ? ` ${esc(runCurrency)}` : ""}` : "";
  const context = [esc(run?.summaryLabel || ""), esc(run?.summaryWindow || ""), esc(runCurrency || ""), capital].filter(Boolean).join(" · ");
  return groupCurrency(`${context ? `<p class="summary-run-context">${context}</p>` : ""}<section class="panel summary-hero"><div><p>Beneficio neto · ${tag}</p><strong>${economicValue(run, "net_profit", "money")}</strong><p>Balance final ${display(value(run, "final_balance"), "money")}</p><p>${esc(run?.model || "Modelo no disponible")} · ${esc(run?.symbol || "Activo no disponible")} · ${esc(run?.timeframe || "Temporalidad no disponible")}</p></div></section>${unavailable ? `<p class="notice">Métricas de operaciones no disponibles para esta ejecución: ${esc(run?.trade_metrics?.reason || "No hay evidencia registrada")}; se muestran los datos existentes.</p>` : ""}<section class="panel"><h3>Indicadores principales</h3><div class="summary-kpis">${kpis.map(([key, label, unit]) => `<div><span>${esc(label)}</span><strong>${display(value(run, key), unit)}</strong></div>`).join("")}</div></section><h3>Estadísticas</h3><div class="summary-statistics"><section class="panel"><h4>Estrategia</h4><table><tbody>${rows(run, ["return_to_max_drawdown", "expected_payoff", "max_stagnation_days", "runs_z", "runs_probability_two_sided", "exposure_pct", "mean_bars_per_trade"])}</tbody></table></section><section class="panel"><h4>Operaciones</h4><table><tbody>${rows(run, defs.slice(16).map((d) => d[0]))}</tbody></table></section></div>${months([[tag, run]])}${methods([[tag, run]])}`);
}
