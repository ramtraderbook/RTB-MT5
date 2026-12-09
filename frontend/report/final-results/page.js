import { sourceLabel, strategyTitle, assetName, rawDisclosure, parameterDisclosure, journeyPresentation, recordedStages, bindHeatmapNavigation, bindSortableTables, sortHead, strategyPresentation, evidencedAccountCurrency } from "./presentation.mjs";
import { bindOptimizationGrid } from "./optimization-grid.mjs";
import { configureCharts, disposeCharts, renderCombinedChart, renderMiniChart, renderRunChart, reportedCalendarDate } from "./charts.mjs";
import * as lightweightCharts from "./vendor-lightweight-charts.mjs";
import { bindCardNavigation, renderCatalogueCharts } from "./catalogue.mjs";
import { formatSpanishDate, formatSpanishNumber, formatEvidenceNumber, formatDisplayNumber, moneyHtml } from "./format.mjs";
import { renderSummary } from "./summary.mjs";
import { mountEdgeReference } from "./edge-reference.mjs";
import { mountEquityChart } from "./equity-chart.mjs";
import { mountBreakdowns } from "./breakdowns-panel.mjs";
import { mountTradesTable } from "./trades-table.mjs";
import { catalogueQuery, escapeState, facets, mergePage, requestPath, routeFromUrl } from "./helpers.mjs";
import { comparisonGroups, comparisonSummary, deltaReading, snapshotMetric, windowOverlap } from "./comparability.mjs";

// Wording reuses the page's existing summary-container provenance labels.
const SUMMARY_SOURCE_LABELS = {
  snapshot: "detalle ampliado retenido", documented: "métricas históricas documentadas",
  scalars: "resultados registrados de esta ejecución", archive: "archivo nativo verificado",
  openings: "aperturas registradas de la ejecución",
};

export function runMetricsProvenance(run, phase) {
  // run.metrics holds the report's native scalars, not the admitted summary.
  const detail = ownRunScalarDetail(phase, run);
  const source = ["historical_reported_is", "historical_reported_oos"].includes(run?.kind) ? "documented"
    : detail ? (detail.source === "receipt_hash_bound_native_archive" ? "archive" : "scalars") : null;
  return { source, label: SUMMARY_SOURCE_LABELS[source] };
}

// The vendored library is injected once; charts.mjs never imports it (see its header).
configureCharts(lightweightCharts);

const STRUCTURED_MAX_DEPTH = 6;
const STRUCTURED_NODE_BUDGET = 96;

const SNAPSHOT_STATUS = {
  available: "Disponible",
  unavailable: "No disponible",
  inconclusive: "Inconcluso",
  not_applicable: "No aplica",
};
const SNAPSHOT_UNITS = {
  account_currency: "Moneda de la cuenta",
  percent: "Porcentaje",
  count: "Recuento",
  ratio: "Ratio",
  days: "Días",
  boolean: "Conclusión booleana",
};
const SNAPSHOT_FACTS = [
  ["model", "Modelo de ejecución"],
  ["authentication", "Autenticación"],
  ["timeframe", "Temporalidad solicitada"],
  ["report_symbol", "Activo del informe"],
  ["report_timeframe", "Temporalidad del informe"],
  ["configured_start", "Ventana configurada · inicio"],
  ["configured_end", "Ventana configurada · fin"],
  ["configured_clock", "Reloj de la ventana configurada"],
  ["report_window_start", "Período del informe · inicio"],
  ["report_window_end", "Período del informe · fin"],
  ["observed_start", "Primera operación observada"],
  ["observed_end", "Última operación observada"],
  ["observed_clock", "Reloj de los extremos observados"],
  ["currency", "Divisa del informe"],
  ["capital", "Capital inicial persistido"],
  ["parameters_json", "Parámetros"],
  ["risk_sizing", "Base de riesgo"],
  ["code_identity", "Identidad de código"],
  ["profile_identity", "Perfil de ejecución"],
  ["dataset_identity", "Conjunto de datos"],
  ["receipt_reference", "Referencia de recibo"],
];

function escapeText(value) {
  return String(value == null ? "No disponible" : value)
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#39;");
}

function snapshotNumber(value) {
  return typeof value === "number" && Number.isFinite(value) ? formatEvidenceNumber(value) : "—";
}

// A value is shown as a MEASUREMENT only when its own status says it was measured.
// An unavailable row that still carries a number (a legacy payload whose reused
// integrity list was copied with its filler zeros, for instance) is shown as "—"
// with its reason, so a refusal can never read as a measured zero. This is the
// difference the whole extension exists to keep: a real zero is a result and stays
// a zero.
function snapshotMeasured(value, status) {
  if (status !== "available") return "—";
  if (typeof value === "boolean") return value ? "Sí" : "No";
  return snapshotNumber(value);
}

// The existing 19-field `PerformanceSummary`, under the names the operator table
// already uses. Every numeric field names its unit and the population it was
// measured over, and the four time fields state the clock they were read on.
const SUMMARY_FIELD_LABELS = {
  net_profit: "Beneficio neto",
  gross_profit: "Beneficio bruto",
  gross_loss: "Pérdida bruta",
  profit_factor: "Factor de beneficio",
  return_to_max_drawdown: "Beneficio / DD monetario máx.",
  trade_count: "Deals de cierre contados",
  deal_count: "Deals de la tabla de operaciones",
  max_drawdown: "DD monetario máximo",
  max_drawdown_percent: "DD máximo asociado (%)",
  max_stagnation_days: "Estancamiento máximo",
  expected_payoff: "Resultado medio por operación",
  win_rate_percent: "Tasa de acierto (%)",
  average_win: "Ganancia media",
  average_loss: "Pérdida media",
  final_balance: "Balance final",
};

const SUMMARY_TIME_LABELS = {
  first_trade_at: "Primera operación negociada",
  last_trade_at: "Última operación negociada",
  balance_series_starts_at: "Inicio de la serie de balance (depósito inicial)",
  balance_series_ends_at: "Fin de la serie de balance",
};

export function summaryFieldLabel(field) {
  return SUMMARY_FIELD_LABELS[field] || SUMMARY_TIME_LABELS[field] || String(field || "Campo no disponible");
}

// The population each metric's sample was drawn from, in Spanish, because the
// registry's own tokens are technical identifiers a reader should not have to
// decode -- and because two of them differ by a fact that changes how the number
// may be read: `paired_net_slices` counts closing SLICES, where a partial exit adds
// another slice to the SAME operation, while `completed_operation` counts provable
// full lifecycles once. The raw token is always kept beside its label, and an
// unknown token is shown as-is rather than guessed at.
const SNAPSHOT_POPULATIONS = {
  paired_net_slices: "tramos emparejados (incluye cierres parciales)",
  winning_paired_net_slices: "tramos emparejados ganadores",
  losing_paired_net_slices: "tramos emparejados perdedores",
  completed_operation: "operaciones completadas (ciclo completo probado, contadas una vez)",
  // The closing-deal populations are named after the DEAL ROWS the summary publishes,
  // never after the completed lifecycle: a closing deal is one MT5 row while a
  // completed operation is a provable opening through full closure counted once, and
  // a paired slice is a third thing again. `operaciones completadas` belongs to the
  // completed-operation population alone.
  closing_deal_rows: "deals de cierre (bruto)",
  winning_closing_deal_rows: "deals de cierre ganadores",
  losing_closing_deal_rows: "deals de cierre perdedores",
  reported_deal_rows: "filas de deals informadas",
  source_deal_rows: "filas de deals del informe",
  completed_round_trip: "ciclo completo (una operación contada una vez)",
  paired_slice: "tramo emparejado",
  incomplete_opening_lifecycle: "apertura aún expuesta al final de la observación",
  not_applicable: "sin muestra aplicable",
};

export function snapshotPopulationLabel(population) {
  return SNAPSHOT_POPULATIONS[population] || "";
}

function populationNote(population) {
  const label = snapshotPopulationLabel(population);
  return label ? ` — ${escapeText(label)}` : "";
}

function summaryReason(item, technical = false) {
  return item.status !== "available" && item.reason ? `<small class="snapshot-reason">${escapeText(technical ? item.reason : snapshotReasonText(item.reason))}</small>` : "";
}

function summaryUnitSuffix(unit) {
  return { percent: " %", ratio: " ×", days: " días", count: "" }[unit] || "";
}

function humanClockLabel(clock) {
  const token = String(clock || "").toLowerCase();
  if (token === "utc" || token.includes("utc") && !token.includes("historical") && !token.includes("report_timestamp")) return "UTC declarado";
  if (token.includes("historical") || token.includes("report_timestamp") || token.includes("calendar")) return "Calendario reportado; huso horario no documentado";
  return clock ? "Reloj declarado por el informe" : "Reloj no documentado";
}

function humanWindowReason(reason) {
  return reason ? snapshotReasonText(reason) : "Ventana medida documentada por el informe.";
}

// The state of a retained fact is STATED, whatever it is, and `available` is drawn with
// the page's own neutral badge (`.snapshot-badge.available`, the same one the comparison
// cells use). Omitting the label for `available` left a measured row indistinguishable from
// a row whose state had never been stated at all, and the surfaces that read this page
// require the label for EVERY state. A refusal keeps its reason beside the badge exactly as
// before, and a measured zero stays a zero: only the label is restored here.
function summaryStatusBadge(status) {
  return `<span class="snapshot-badge${status === "available" ? " available" : ""}">${escapeText(snapshotStatusLabel(status))}</span>`;
}

function summaryFieldRow(item, technical = false) {
  const currency = item.currency ? ` ${escapeText(item.currency)}` : "";
  // The population is labelled whenever the registry declares one, `not_applicable`
  // INCLUDED. Suppressing that token's Spanish label was a rewrite regression: the surfaces
  // that read this page have required the label whenever `snapshotPopulationLabel()` yields
  // one since the feature's own commit, where this row rendered `populationNote(item.population)`
  // with no exception, and `snapshotPopulationLabel("not_applicable")` is still mapped. The
  // raw token stays beside the label in the technical line, so nothing is hidden by it, and
  // an undeclared or unknown token still labels nothing.
  const population = snapshotPopulationLabel(item.population);
  const metadata = technical
    ? `<small class="snapshot-id">${escapeText(item.field)} · ${escapeText(item.basis || "base no declarada")} · ${escapeText(population || item.population || "población no documentada")} (${escapeText(item.population || "población no documentada")})</small>`
    : population ? `<small class="snapshot-context-note">${escapeText(population)}</small>` : "";
  return `<div class="snapshot-summary-row" data-field="${escapeText(item.field)}"><dt>${escapeText(summaryFieldLabel(item.field))}</dt><dd><span class="snapshot-summary-value">${snapshotMeasured(item.value, item.status)}${currency}${summaryUnitSuffix(item.unit)}</span><small class="snapshot-unit">${escapeText(snapshotUnitLabel(item.unit))}</small>${summaryStatusBadge(item.status)}${metadata}${summaryReason(item, technical)}</dd></div>`;
}

function reportedCalendarParts(value) {
  const match = typeof value === "string" && value.match(/^(\d{4})-(\d{2})-(\d{2})(?:[ T](\d{2}):(\d{2})(?::(\d{2})(?:\.\d{1,9})?)?(Z|[+-]\d{2}:\d{2})?)?$/);
  if (!match) return null;
  const year = Number(match[1]);
  const month = Number(match[2]);
  const day = Number(match[3]);
  const hour = match[4] == null ? null : Number(match[4]);
  const minute = match[5] == null ? null : Number(match[5]);
  const second = match[6] == null ? 0 : Number(match[6]);
  const offsetHour = match[7] && match[7] !== "Z" ? Number(match[7].slice(1, 3)) : 0;
  const offsetMinute = match[7] && match[7] !== "Z" ? Number(match[7].slice(4, 6)) : 0;
  const leap = year % 4 === 0 && (year % 100 !== 0 || year % 400 === 0);
  const daysInMonth = [31, leap ? 29 : 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31];
  if (month < 1 || month > 12 || day < 1 || day > daysInMonth[month - 1] || (hour !== null && (hour > 23 || minute > 59 || second > 59)) || offsetHour > 23 || offsetMinute > 59) return null;
  return { year, month, day, hour, minute };
}

function reportedCalendarLabel(value) {
  const parts = reportedCalendarParts(value);
  if (!parts) return "Fecha no disponible";
  return `${String(parts.day).padStart(2, "0")}/${String(parts.month).padStart(2, "0")}/${parts.year}${parts.hour == null ? "" : ` ${String(parts.hour).padStart(2, "0")}:${String(parts.minute).padStart(2, "0")}`}`;
}

function reportedCalendarValidityReason(value) {
  return reportedCalendarParts(value) ? "" : "Fecha no disponible: formato de fecha inválido.";
}

function summaryTimeRow(item, technical = false, derivedOpening = false) {
  const label = item.field === "balance_series_starts_at" && derivedOpening
    ? "Inicio de la serie de balance (primera muestra conservada)"
    : summaryFieldLabel(item.field);
  const valid = item.status === "available" && reportedCalendarParts(item.value);
  const value = item.status === "available" ? reportedCalendarLabel(item.value) : "—";
  const invalidReason = item.status === "available" && !valid ? `<small class="snapshot-reason">${reportedCalendarValidityReason(item.value)}</small>` : "";
  const metadata = technical ? `<small class="snapshot-id">timestamp original: ${escapeText(item.value || "no documentado")} · reloj original: ${escapeText(item.clock || "no documentado")}</small>` : "";
  return `<div class="snapshot-summary-row" data-field="${escapeText(item.field)}"><dt>${escapeText(label)}</dt><dd><span class="snapshot-summary-value">${escapeText(value)}</span><small class="snapshot-id">${escapeText(humanClockLabel(item.clock))}</small>${summaryStatusBadge(item.status)}${invalidReason}${metadata}${summaryReason(item, technical)}</dd></div>`;
}

/**
 * The persisted 19-field summary, or an explicit note when this extension
 * version predates it. Rendered as its own section: the grouped metrics below
 * carry the same quantities under their own population basis, and this section
 * exists so every field of the table the program already computes has a visible
 * place, including the four timestamps.
 */
export function summarySectionHtml(snapshot, technical = false, derivedOpening = false) {
  const summary = snapshot?.summary;
  if (!summary || !summary.available) {
    return `<section class="snapshot-summary" data-summary-available="false"><p class="snapshot-reason">Resumen de 19 campos no disponible: ${escapeText(summary?.unavailable_reason || "la extensión no conserva el resumen")}</p></section>`;
  }
  const context = summary.time_context || {};
  const windowText = context.window_from && context.window_to
    ? `${escapeText(reportedCalendarLabel(context.window_from))} → ${escapeText(reportedCalendarLabel(context.window_to))}`
    : `Sin ventana medida declarada (${escapeText(humanWindowReason(context.window_reason))})`;
  const rawClock = technical && context.clock ? `<small class="snapshot-id">Reloj original: ${escapeText(context.clock)}</small>` : "";
  const rawClockReason = technical && context.clock_reason ? `<small class="snapshot-id">Motivo original: ${escapeText(context.clock_reason)}</small>` : "";
  const rawWindowReason = technical && context.window_reason ? `<small class="snapshot-id">Motivo original: ${escapeText(context.window_reason)}</small>` : "";
  const rawWindow = technical && context.window_from && context.window_to ? `<small class="snapshot-id">Ventana original: ${escapeText(context.window_from)} → ${escapeText(context.window_to)}</small>` : "";
  return `<section class="snapshot-summary" data-summary-available="true"><dl class="snapshot-summary-values">${summary.values.map((item) => summaryFieldRow(item, technical)).join("")}</dl><h5 class="snapshot-subhead">Ventanas temporales del informe</h5><dl class="snapshot-summary-times">${summary.timestamps.map((item) => summaryTimeRow(item, technical, derivedOpening)).join("")}</dl><dl class="snapshot-time-context"><div><dt>Reloj de las marcas temporales</dt><dd>${escapeText(humanClockLabel(context.clock))}<small class="snapshot-reason">${escapeText(technical ? context.clock_reason || "Reloj conservado según el registro." : "Se conserva el reloj original sin convertirlo a otra zona horaria.")}</small>${rawClock}${rawClockReason}</dd></div><div><dt>Ventana medida de esta ejecución</dt><dd>${windowText}${context.window_status ? summaryStatusBadge(context.window_status) : ""}<small class="snapshot-reason">${escapeText(technical ? context.window_reason || "Ventana declarada por el informe." : humanWindowReason(context.window_reason))}</small>${rawWindow}${rawWindowReason}</dd></div></dl><p class="snapshot-reason">${derivedOpening ? "La primera muestra conservada no autentica el depósito inicial ni una marca anterior; se conserva su valor y reloj sin inferir un origen." : "La serie conserva la apertura registrada y no la primera operación como origen; las marcas se conservan sin convertirlas a UTC."}</p></section>`;
}

export function snapshotStatusLabel(status) {
  return SNAPSHOT_STATUS[status] || String(status || "No disponible");
}

export function snapshotUnitLabel(unit) {
  return SNAPSHOT_UNITS[unit] || String(unit || "—");
}

function snapshotFactRow(key, label, fact) {
  // The reason is ALWAYS stated: a fact the retained context does not evidence is
  // shown as a dash with why it is unavailable, never as a zero and never as a
  // plausible-looking value.
  const reason = fact?.status !== "available" ? `<small class="snapshot-reason">${escapeText(fact?.reason || "motivo no declarado en el contexto retenido")}</small>` : "";
  const status = fact?.status && fact.status !== "available" ? `<small class="snapshot-status">${escapeText(snapshotStatusLabel(fact.status))}</small>` : "";
  const value = fact?.value == null ? "—" : escapeText(fact.value);
  // The fact's OWN provenance is displayed whenever the retained payload carries one,
  // under the same `snapshot-id` class the other surfaces use for it, and NOTHING is
  // drawn when it does not -- an absent source stays an absence rather than becoming an
  // empty element that reads like one that was withheld. `escapeText` is what keeps a
  // hostile locator inside the cell instead of inside the document.
  const source = fact?.source_ref ? `<small class="snapshot-id">${escapeText(fact.source_ref)}</small>` : "";
  return `<div data-fact="${escapeText(key)}"><dt>${escapeText(label)}</dt><dd>${value}${status}${reason}${source}</dd></div>`;
}

function snapshotMetricEntry(metric) {
  const available = metric.status === "available";
  const reason = available ? "" : `<small class="snapshot-reason">${escapeText(metric.reason)}</small>`;
  const sample = metric.sample_size == null
    ? ""
    : `<small class="snapshot-id">n = ${escapeText(metric.sample_size)} · ${escapeText(metric.sample_basis)}${populationNote(metric.sample_basis)}</small>`;
  const currency = metric.currency ? ` ${escapeText(metric.currency)}` : "";
  const status = summaryStatusBadge(metric.status);
  const flags = Array.isArray(metric.quality_flags) && metric.quality_flags.length
    ? `<small class="snapshot-reason">Calidad: ${metric.quality_flags.map(escapeText).join(" · ")}</small>` : "";
  return `<div class="snapshot-metric" data-metric="${escapeText(metric.identifier)}"><div class="snapshot-metric-head"><span class="snapshot-metric-meaning">${escapeText(metric.meaning)}</span><span class="snapshot-metric-value">${snapshotMeasured(metric.value, metric.status)}${currency}<small class="snapshot-unit">${escapeText(snapshotUnitLabel(metric.unit))}</small></span></div><p class="snapshot-metric-meta">${status}<small class="snapshot-id">${escapeText(metric.identifier)}</small><small class="snapshot-id">${escapeText(metric.source)} · ${escapeText(metric.basis)} · ${escapeText(metric.formula_version)} · ${escapeText(metric.count_basis)}${populationNote(metric.count_basis)} · ${escapeText(metric.curve_basis)} · ${escapeText(metric.window_basis)}</small>${reason}${flags}${sample}</p></div>`;
}

function snapshotGroup(group) {
  return `<details class="snapshot-group" data-group="${escapeText(group.key)}"><summary><h5>${escapeText(group.label)}</h5></summary><div class="snapshot-metrics">${group.metrics.map(snapshotMetricEntry).join("")}</div></details>`;
}

function snapshotPanel(panel) {
  const rows = panel.rows.map((row) => `<li data-row="${escapeText(row.key)}"><strong>${escapeText(row.label)}</strong> ${row.measures.map((measure) => `<span class="snapshot-measure">${escapeText(measure.name)}: ${snapshotMeasured(measure.value, measure.status)} <small class="snapshot-unit">${escapeText(snapshotUnitLabel(measure.unit))}</small>${measure.status === "available" ? "" : ` (${escapeText(snapshotStatusLabel(measure.status))} · ${escapeText(measure.reason)})`}</span>`).join(" ")}</li>`).join("");
  const flags = panel.flags.map((flag) => `<li data-flag="${escapeText(flag.identifier)}">${escapeText(flag.meaning)}: <strong>${flag.value == null ? "—" : flag.value ? "Sí" : "No"}</strong> <small class="snapshot-reason">${escapeText(flag.reason)}</small></li>`).join("");
  const list = panel.rows.length ? `<ul class="snapshot-rows">${rows}</ul>` : "";
  const flagList = panel.flags.length ? `<ul class="snapshot-flags">${flags}</ul>` : "";
  const status = panel.status !== "available" ? ` <small>${escapeText(snapshotStatusLabel(panel.status))}</small>` : "";
  return `<section class="snapshot-panel" data-panel="${escapeText(panel.key)}"><h5>${escapeText(panel.label)}${status}</h5>${panel.status !== "available" && panel.reason ? `<p class="snapshot-reason">${escapeText(panel.reason)}</p>` : ""}${list}${flagList}</section>`;
}

// The existing narrative phases, each DECLARED with the RunRole it owns and the
// Spanish heading it publishes. The PHASE decides which card a payload belongs to:
// `snapshot.identity.role` is a claim carried inside the retained row, never the
// authority that chooses the card, so a payload whose role disagrees is reported
// instead of being displayed under a heading it does not own. The heading names the
// phase and the model that phase exists for -- it is NOT a measurement: the evidenced
// execution model is read from the snapshot's own context fact, and a model the
// evidence does not declare stays unknown.
export const SNAPSHOT_PHASE_CONTRACT = Object.freeze({
  "exploratory-is": Object.freeze({ role: "initial_is", heading: "IS exploratorio M1" }),
  "selected-is": Object.freeze({ role: "selected_is", heading: "IS revalidado M4" }),
  "final-oos": Object.freeze({ role: "final_oos", heading: "OOS final M4" }),
});

// The contract versions this view knows how to read. A retained payload written by a
// newer schema or calculation version is reported as unsupported rather than read as
// the newest, which is the same refusal the backend reader already makes.
export const SNAPSHOT_SUPPORTED_VERSIONS = Object.freeze({
  schema: 1,
  calculation: "backtest-snapshot-v1",
  rich: "backtest-rich-v1",
});

function snapshotAdmission(phase, run) {
  const expectedRole = snapshotExpectedRole(phase);
  const snapshot = run?.snapshot;
  const identity = snapshot?.identity || null;
  const declaredRole = identity?.role;
  if (!expectedRole || !snapshot?.available || !identity || declaredRole !== expectedRole) return { accepted: false, expectedRole, snapshot, identity, declaredRole };
  const supported = identity.schema_version === SNAPSHOT_SUPPORTED_VERSIONS.schema
    && identity.calculation_version === SNAPSHOT_SUPPORTED_VERSIONS.calculation
    && identity.rich_calculation_version === SNAPSHOT_SUPPORTED_VERSIONS.rich;
  return { accepted: supported, expectedRole, snapshot, identity, declaredRole };
}

function hasAuthenticatedNativeArchive(run, detail = run?.archive_detail || run?.recorded_detail) {
  const digest = detail?.report_sha256;
  // Display admission only: cryptographic/native archive checks belong to the backend.
  return detail?.source === "receipt_hash_bound_native_archive"
    && run.authentication?.status === "authenticated" && run.curve_authentication?.status === "authenticated"
    && run.receipt_context?.available && /^[0-9a-f]{64}$/.test(digest || "")
    && digest === run.artifact_provenance?.sha256 && digest === run.receipt_context.report_sha256
    && detail.source === run.artifact_provenance?.kind && /^[0-9a-f]{64}$/.test(detail.attempt_id || "")
    && detail.attempt_id === run.attempt?.attempt_id;
}

export function ownRunScalarDetail(phase, run) {
  const expectedRole = snapshotExpectedRole(phase), snapshot = run?.snapshot;
  // Only an ABSENT extension permits fallback. A corrupt, mismatched or unsupported
  // retained payload must keep its own refusal instead of being silently replaced.
  if (!run?.available || !expectedRole || snapshot && !(snapshot.available === false && !snapshot.identity
    && ["no_retained_extension_for_this_run", "no_retained_extension_for_the_declared_association",
      "no_authenticated_attempt_binding_for_this_role"].includes(snapshot.unavailable_reason))) return null;
  const detail = run.archive_detail || run.recorded_detail;
  if (!detail?.available || !detail.summary?.available || detail.role !== expectedRole) return null;
  if (detail.source === "persisted_backtest_scalars") {
    return Number.isSafeInteger(run.backtest_id) && run.backtest_id > 0 && detail.backtest_id === run.backtest_id ? detail : null;
  }
  return hasAuthenticatedNativeArchive(run, detail) ? detail : null;
}

export function snapshotExpectedRole(phase) {
  return SNAPSHOT_PHASE_CONTRACT[phase]?.role || null;
}

export function snapshotPhaseHeading(phase) {
  return SNAPSHOT_PHASE_CONTRACT[phase]?.heading || "";
}

/**
 * The run's OWN persisted initial capital, never a default. A run that does not
 * persist one reports the absence with its reason: the program-wide tester default is
 * not this run's measurement and is never displayed as one.
 */
function capitalLabel(run, short = false) {
  return run?.capital?.derived === true || run?.capital?.source === "first_recorded_curve_sample" ? "Primer balance conservado (derivado)" : short ? "Capital inicial" : "Capital inicial persistido";
}

function initialCapitalFact(run, context) {
  const capital = run?.capital;
  // The amount must be the run's OWN persisted number, and an explicit refusal is
  // authoritative even when a filler value was copied beside it.
  const amount = typeof capital?.initial === "number" && Number.isFinite(capital.initial) && capital.available !== false
    ? formatEvidenceNumber(capital.initial)
    : null;
  if (amount === null) {
    return { value: null, status: "unavailable", reason: capital?.unavailable_reason || "persisted_initial_capital_is_unavailable" };
  }
  // The currency is only named when the retained context evidences it; the amount is
  // never relabelled with a currency this payload does not carry.
  const currency = context?.currency?.status === "available" ? context.currency.value : null;
  return { value: currency ? `${amount} ${currency}` : amount, status: "available", reason: capital.derived === true ? "first_retained_deal_balance_not_authenticated_opening" : "initial_capital_persisted_with_this_run" };
}

function snapshotScope(phase, role, expectedRole) {
  return `data-snapshot-phase="${escapeText(phase)}" data-snapshot-role="${escapeText(role == null ? expectedRole : role)}" data-snapshot-expected-role="${escapeText(expectedRole)}"`;
}

const SNAPSHOT_REASON_LABELS = {
  no_authenticated_attempt_binding_for_this_role: "No existe un intento autenticado vinculado a este rol.",
  final_oos_authentication_unavailable: "La autenticación profesional del OOS final no está disponible.",
  unknown_authentication_status: "El estado de autenticación de esta ejecución es desconocido; no se presenta como autenticado.",
  authenticated_professional_source_is_unresolved: "La fuente profesional autenticada de esta ejecución no está resuelta.",
  final_oos_snapshot_missing: "El snapshot ampliado del OOS final no está disponible.",
  extension_not_registered: "Esta ejecución no conserva el detalle ampliado de evidencia.",
  no_cost_model_was_declared_for_this_run: "Este informe no declara un modelo de costes.",
};

function snapshotReasonText(reason) {
  const source = String(reason || "");
  const token = Object.keys(SNAPSHOT_REASON_LABELS).find((candidate) => source === candidate || source.includes(candidate));
  return SNAPSHOT_REASON_LABELS[token] || "La evidencia ampliada no está disponible para esta ejecución.";
}

function snapshotAbsenceBlock(phase, role, expectedRole, reason, detail = reason) {
  const technical = detail ? `<details class="snapshot-technical"><summary>Motivo técnico</summary><small class="snapshot-id">${escapeText(detail)}</small></details>` : "";
  return `<div class="snapshot-block snapshot-absent" ${snapshotScope(phase, role, expectedRole)} data-snapshot-available="false"><p class="snapshot-reason">${escapeText(snapshotReasonText(reason))}</p>${technical}</div>`;
}

/**
 * The retained extension detail of ONE existing phase, or an explicit statement of why
 * it cannot be shown. The SAME renderer serves the initial exploratory run, the
 * selected/revalidated run and the final out-of-sample run: the phase and the role it
 * must carry are explicit INPUTS, while every displayed value comes from that run's own
 * retained payload. A role that disagrees with the phase, a payload written by an
 * unsupported version, an absent extension and a refusal are each reported honestly
 * instead of being replaced by a value, a zero, or another run's evidence.
 */
export function phaseSnapshotHtml(phase, run) {
  const expectedRole = snapshotExpectedRole(phase);
  if (!expectedRole) {
    return snapshotAbsenceBlock(phase, null, "sin rol declarado", "phase_not_supported", `Detalle ampliado no disponible: esta vista no declara la fase solicitada (${phase}).`);
  }
  const snapshot = run?.snapshot;
  const scalar = ownRunScalarDetail(phase, run);
  if (scalar) {
    const archived = scalar.source === "receipt_hash_bound_native_archive";
    return `<section class="scalar-detail-notice ${archived ? "archive-detail-notice " : ""}panel" data-scalar-role="${escapeText(scalar.role)}"><h3>${archived ? "Resultados del archivo nativo verificado" : "Resultados registrados de esta ejecución"}</h3><p>${archived ? "Las métricas disponibles proceden del informe vinculado al intento y recibo autenticados." : "Se muestran las métricas propias del backtest registrado. Su estado de autenticación no cambia."} La extensión ampliada no está disponible; su ausencia no elimina los resultados propios ni crea una extensión nueva.</p><details><summary>Procedencia y ausencia de la extensión retenida</summary>${rawDisclosure("Estado original de la extensión", snapshot || { available: false })}${rawDisclosure("Fuente de los resultados propios", { role: scalar.role, backtest_id: scalar.backtest_id, attempt_id: scalar.attempt_id, report_sha256: scalar.report_sha256, source: scalar.source })}</details></section>`;
  }
  if (!snapshot) {
    return snapshotAbsenceBlock(phase, expectedRole, expectedRole, "extension_not_registered", "Esta ejecución no conserva el detalle ampliado de evidencia (extensión no registrada). La ausencia no se reemplaza por ceros ni por otra ejecución.");
  }
  const admission = snapshotAdmission(phase, run);
  const identity = admission.identity;
  const declaredRole = admission.declaredRole;
  if (!snapshot.available) {
    const reason = snapshot.unavailable_reason || "evidencia_ausente";
    const detail = snapshot.unavailable_detail ? ` (${snapshot.unavailable_detail})` : "";
    return snapshotAbsenceBlock(phase, declaredRole, expectedRole, reason, `${reason}${detail}`);
  }
  if (!identity || declaredRole !== expectedRole) {
    return `<div class="snapshot-block snapshot-mismatch" ${snapshotScope(phase, declaredRole, expectedRole)} data-snapshot-available="false"><p class="snapshot-reason">Detalle ampliado no presentado: el rol declarado por el registro (${escapeText(declaredRole ?? "sin rol declarado")}) no es el rol de esta fase (${escapeText(expectedRole)}). No se muestran valores de otra ejecución.</p></div>`;
  }
  if (!admission.accepted) {
    return `<div class="snapshot-block snapshot-unsupported" ${snapshotScope(phase, declaredRole, expectedRole)} data-snapshot-available="false"><p class="snapshot-reason">Detalle ampliado no presentado: versión no soportada por esta vista (esquema ${escapeText(identity.schema_version)}, cálculo ${escapeText(identity.calculation_version)}, cálculo enriquecido ${escapeText(identity.rich_calculation_version)}). Sus valores no se interpretan.</p></div>`;
  }
  const evidence = snapshot.evidence || {};
  const context = snapshot.context || {};
  const contextFacts = { ...context, capital: initialCapitalFact(run, context) };
  const factRows = SNAPSHOT_FACTS.map(([key, label]) => snapshotFactRow(key, key === "capital" ? capitalLabel(run) : label, contextFacts[key])).join("");
  const notes = (snapshot.notes || []).map((note) => `<li>${escapeText(note)}</li>`).join("");
  return `<div class="snapshot-block" ${snapshotScope(phase, declaredRole, expectedRole)} data-snapshot-available="true"><details class="technical-catalog"><summary>Definición y procedencia del detalle ampliado</summary><header class="snapshot-head"><h4>Detalle ampliado del ${escapeText(snapshotPhaseHeading(phase))}</h4><p class="snapshot-reason">El modelo medido solo se informa en el contexto cuando la evidencia lo declara.</p></header><h5 class="snapshot-subhead">Resumen de 19 campos (PerformanceSummary)</h5>${summarySectionHtml(snapshot, true, run?.capital?.derived === true)}<h5 class="snapshot-subhead">Métricas agrupadas</h5><div class="snapshot-groups">${(snapshot.groups || []).map(snapshotGroup).join("")}</div><h5 class="snapshot-subhead">Paneles estructurados</h5><div class="snapshot-panels">${(snapshot.panels || []).map(snapshotPanel).join("")}</div>${notes ? `<ul class="snapshot-notes">${notes}</ul>` : ""}<details class="snapshot-technical"><summary>Contexto y evidencia técnica</summary><p class="snapshot-reason">Contrato: esquema ${escapeText(identity.schema_version)} · cálculo ${escapeText(identity.calculation_version)} · cálculo enriquecido ${escapeText(identity.rich_calculation_version)}</p><dl class="snapshot-identity">${[["Candidato", identity.candidate_id], ["Rol", identity.role], ["Etapa", identity.stage], ["Intento", identity.attempt_identity ?? "No aplica"], ["Identidad de la ejecución", identity.run_identity]].map(([label, value]) => `<div><dt>${escapeText(label)}</dt><dd>${escapeText(value)}</dd></div>`).join("")}</dl><dl class="snapshot-evidence">${[["SHA-256 del informe", evidence.report_sha256], ["SHA-256 de los bytes retenidos", evidence.raw_report_sha256], ["Bytes retenidos", evidence.raw_report_byte_length], ["SHA-256 del contenido retenido", evidence.snapshot_content_sha256], ["SHA-256 del contenido enriquecido", evidence.rich_content_sha256], ["Localizador de evidencia", evidence.evidence_locator], ["Creado", evidence.snapshot_created_at_utc], ["Registrado", evidence.recorded_at_utc], ["Generaciones persistidas", evidence.persisted_generations]].map(([label, value]) => `<div><dt>${escapeText(label)}</dt><dd>${escapeText(value)}</dd></div>`).join("")}</dl><h5 class="snapshot-subhead">Contexto, ventana y reloj</h5><dl class="snapshot-context">${factRows}</dl></details></details></div>`;
}

// ---------------------------------------------------------------------------
// Descriptive selected-IS versus final-OOS comparison
// ---------------------------------------------------------------------------
// One policy (`./comparability.mjs`) decides per metric whether a signed difference
// exists; this section only PRESENTS that decision. It is the same Metric | Selected
// IS | Final OOS | Difference reading the individual views already publish, over the
// same nine evidence groups plus the 19-field summary, and it leaves the two actual
// balance curves exactly as they were: separate, never joined, summed, pooled or
// averaged into a global account result.

const DELTA_UNIT_LABELS = {
  currency: "Moneda de la cuenta",
  ratio: "Ratio (unidades de ratio)",
  percentage_points: "Puntos porcentuales",
  count: "Recuento",
  days: "Días",
};

function deltaUnitLabel(unit) {
  return DELTA_UNIT_LABELS[unit] || String(unit || "—");
}

// Neutral Spanish labels for the policy's machine-readable reasons. The token is always
// kept beside the sentence as its technical detail, an UNMAPPED token is shown as its own
// detail rather than dressed in an invented explanation, and nothing here decides a
// comparison: the policy already did.
const COMPARISON_CONTEXT_LABELS = {
  model: "modelo de ejecución",
  parameters_json: "parámetros de estrategia",
  timeframe: "temporalidad del EA",
  risk_sizing: "base de riesgo",
  currency: "divisa del informe",
  dataset_identity: "identidad del conjunto de datos",
  code_identity: "identidad de código",
  profile_identity: "perfil de ejecución",
};

const COMPARISON_FIELD_LABELS = {
  identifier: "identificador",
  unit: "unidad",
  source: "origen",
  basis: "base",
  formula_version: "versión de fórmula",
  curve_basis: "base de curva",
  count_basis: "población contada",
  window_basis: "base de ventana",
  sample_basis: "población de la muestra",
};

function contextLabel(key) {
  return COMPARISON_CONTEXT_LABELS[key] || String(key || "contexto");
}

function fieldLabel(field) {
  return COMPARISON_FIELD_LABELS[field] || String(field || "definición");
}

function comparisonReasonLabel(reason) {
  const token = String(reason || "");
  const [head, detail] = token.split(":", 2);
  if (head === "observation_basis_not_proven") {
    return "No comparable: la evidencia retenida no prueba una base de observación emparejada para una diferencia acumulada (dinero o recuento de tramos). Se conservan ambos valores originales.";
  }
  if (head === "metric_identifier_not_registered") {
    return "No comparable: esta vista no declara la semántica de esta métrica. Se conservan ambos valores originales.";
  }
  if (head === "metric_identifier_mismatch") {
    return "No comparable: las dos columnas no describen la misma métrica.";
  }
  if (head === "metric_absent_on_left" || head === "metric_absent_on_right") {
    return "No comparable: una de las ejecuciones no conserva esta métrica en su propio payload.";
  }
  if (head.startsWith("value_not_available_on_")) {
    return `No comparable: una de las ejecuciones no tiene un valor medido (estado ${detail || "desconocido"}).`;
  }
  if (head.startsWith("nonfinite_value_on_")) {
    return "No comparable: uno de los valores no es un número finito.";
  }
  if (head.startsWith("value_outside_declared_domain_on_")) {
    return "No comparable: uno de los valores queda fuera del dominio declarado por el contrato para esta métrica.";
  }
  if (head === "required_context_unavailable") {
    return `No comparable: falta el contexto obligatorio «${contextLabel(detail)}» en una de las ejecuciones.`;
  }
  if (head === "required_context_mismatch") {
    return `No comparable: el contexto obligatorio «${contextLabel(detail)}» difiere entre las ejecuciones.`;
  }
  if (head === "required_context_malformed") {
    return `No comparable: el contexto obligatorio «${contextLabel(detail)}» no es un objeto JSON válido.`;
  }
  if (head === "required_context_untyped") {
    return `No comparable: el contexto obligatorio «${contextLabel(detail)}» no está declarado con el tipo que el contrato exige.`;
  }
  if (head === "required_context_untraceable") {
    return `No comparable: el contexto obligatorio «${contextLabel(detail)}» no declara una referencia de origen que lo respalde.`;
  }
  if (head === "window_overlap_not_determined") {
    return "Solapamiento de ventanas: no se determina con la evidencia declarada. Los límites no se comparan como texto ni sobre un reloj desconocido.";
  }
  if (head === "declared_provenance_mismatch") {
    return `No comparable: una identidad de procedencia declarada difiere entre las ejecuciones («${contextLabel(detail)}»).`;
  }
  if (head === "declared_provenance_malformed") {
    return `No comparable: una identidad de procedencia declarada («${contextLabel(detail)}») no es un valor utilizable. Se conservan ambos valores originales.`;
  }
  if (head === "declared_provenance_untraceable") {
    return `No comparable: una identidad de procedencia declarada («${contextLabel(detail)}») no declara una referencia de origen que la respalde.`;
  }
  if (head === "declared_provenance_not_evidenced") {
    return `No comparable: una identidad de procedencia («${contextLabel(detail)}») lleva un valor junto a un estado no disponible; ese relleno no es evidencia.`;
  }
  if (head === "declared_provenance_missing_counterpart") {
    return `No comparable: solo una de las ejecuciones declara la identidad de procedencia «${contextLabel(detail)}»; la otra no la conserva, así que no se afirma que ambas compartan ese contexto.`;
  }
  if (head === "summary_unavailable_on_left" || head === "summary_unavailable_on_right") {
    return "No comparable: el resumen de 19 campos de una de las ejecuciones no está disponible.";
  }
  if (head === "summary_field_declares_no_source_or_formula_version") {
    return "No comparable: el resumen de 19 campos no declara fuente ni versión de fórmula por campo. Se conservan ambos valores originales.";
  }
  if (head === "summary_timestamp_is_not_a_delta") {
    return "No es una diferencia: una marca temporal no se resta.";
  }
  if (head.startsWith("unsupported_")) {
    return "No comparable: la versión de la evidencia retenida no está soportada por esta vista.";
  }
  if (head.startsWith("metric_") && head.endsWith("_not_declared")) {
    return "No comparable: una ejecución declara una base de muestra y la otra no.";
  }
  if (head.startsWith("metric_sample_size_not_evidenced")) {
    return "No comparable: la población que el contrato fija para esta métrica no lleva el tamaño de muestra medido que ese contrato exige. Se conservan ambos valores originales.";
  }
  if (head.startsWith("metric_") && head.endsWith("_mismatch")) {
    return `No comparable: la definición declarada (${fieldLabel(head.slice("metric_".length, -"_mismatch".length))}) no coincide con la definición registrada de esta métrica.`;
  }
  if (head === "declared_definition_and_context_agree") {
    return "Diferencia calculada: la definición registrada y el contexto obligatorio coinciden.";
  }
  return "No comparable: motivo técnico declarado.";
}

function comparisonReasonHtml(reason) {
  return `<span class="comparison-reason-label">${escapeText(comparisonReasonLabel(reason))}</span><small class="snapshot-id">${escapeText(reason || "not_comparable")}</small>`;
}

function comparisonFactText(snapshot, key) {
  const fact = snapshot?.context?.[key];
  if (!fact || fact.status !== "available" || fact.value == null) return "sin dato evidenciado";
  return escapeText(fact.value);
}

function comparisonRunContext(title, run) {
  const snapshot = run?.snapshot || null;
  const identity = snapshot?.identity || {};
  const capital = run?.capital;
  const capitalText = typeof capital?.initial === "number" && Number.isFinite(capital.initial) && capital.available !== false
    ? escapeText(formatEvidenceNumber(capital.initial))
    : "sin capital inicial persistido";
  return `<li data-comparison-run="${escapeText(identity.role || "sin rol declarado")}"><strong>${escapeText(title)}</strong><span>Rol declarado: ${escapeText(identity.role || "sin rol declarado")} · ejecución ${escapeText(identity.run_identity || "sin identidad")} · intento ${escapeText(identity.attempt_identity ?? "No aplica")}</span><span>Versiones: esquema ${escapeText(identity.schema_version ?? "—")} · cálculo ${escapeText(identity.calculation_version || "—")} · enriquecido ${escapeText(identity.rich_calculation_version || "—")}</span><span>Modelo de ejecución: ${comparisonFactText(snapshot, "model")} · reloj observado: ${comparisonFactText(snapshot, "observed_clock")} · divisa: ${comparisonFactText(snapshot, "currency")}</span><span>Ventana configurada: ${comparisonFactText(snapshot, "configured_start")} → ${comparisonFactText(snapshot, "configured_end")} (${comparisonFactText(snapshot, "configured_clock")})</span><span>${escapeText(capitalLabel(run))}: ${capitalText}</span></li>`;
}

function comparisonSideCell(metric, side) {
  const label = side === "left" ? "IS seleccionado" : "OOS final";
  if (!metric) {
    return `<td class="num cell-null" data-comparison-side="${side}" data-comparison-cell="absent"><span class="comparison-value">—</span><small class="snapshot-reason">Esta ejecución no conserva la métrica en su propio payload.</small></td>`;
  }
  const available = metric.status === "available";
  const currency = metric.currency ? ` ${escapeText(metric.currency)}` : "";
  const reason = available ? "" : `<small class="snapshot-reason">${escapeText(metric.reason)}</small>`;
  return `<td class="num${available ? "" : " cell-null"}" data-comparison-side="${side}" data-comparison-cell="${available ? "value" : "refused"}"><span class="comparison-value">${snapshotMeasured(metric.value, metric.status)}${currency}</span><small class="snapshot-unit">${escapeText(snapshotUnitLabel(metric.unit))}</small><small class="snapshot-id">${escapeText(metric.source)} · ${escapeText(metric.basis)} · ${escapeText(metric.formula_version)} · curva ${escapeText(metric.curve_basis || "—")} · cuenta ${escapeText(metric.count_basis || "—")} · ventana ${escapeText(metric.window_basis || "—")} · muestra ${escapeText(metric.sample_basis || "—")}${metric.sample_size == null ? "" : ` (n = ${escapeText(metric.sample_size)})`}</small><small class="snapshot-badge${available ? " available" : ""}">${escapeText(snapshotStatusLabel(metric.status))}</small>${reason}<small class="comparison-side-label">${escapeText(label)}</small></td>`;
}

const DELTA_DIRECTION_WORDS = Object.freeze({ positive: "OOS mayor que IS", negative: "OOS menor que IS", zero: "Sin diferencia" });
export function comparisonDeltaCell(row) {
  if (row.status === "comparable" && typeof row.delta === "number" && Number.isFinite(row.delta)) {
    // Percentage points are spelled out; a ratio difference carries no suffix because its
    // own unit label says so. Money and count deltas are never rendered here: every
    // cumulative metric refuses its difference with `observation_basis_not_proven`.
    const suffix = row.deltaUnit === "percentage_points" ? " pp" : "";
    // Direction is stated in words and sign only: no better/worse word and no tint, because the
    // comparison carries no threshold, improvement, advantage or verdict. The delta itself is
    // the policy's number, only formatted here.
    const reading = deltaReading(row.identifier, row.delta);
    const sign = reading.sign === "positive" ? "+" : "";
    return `<td class="comparison-delta num" data-comparison-status="comparable" data-comparison-delta-unit="${escapeText(row.deltaUnit || "none")}"><span class="comparison-value">${sign}${formatSpanishNumber(row.delta)}${suffix}</span><small class="comparison-direction">${DELTA_DIRECTION_WORDS[reading.sign]}</small><small class="snapshot-unit">${escapeText(deltaUnitLabel(row.deltaUnit))}</small><small class="snapshot-id">OOS final − IS seleccionado</small></td>`;
  }
  return `<td class="comparison-delta num cell-null" data-comparison-status="not_comparable"><span class="comparison-value">—</span>${comparisonReasonHtml(row.reason)}<small class="snapshot-id">OOS final − IS seleccionado</small></td>`;
}

function comparisonSummaryCell(item, kind) {
  if (!item) return `<td class="num cell-null" data-comparison-cell="absent"><span class="comparison-value">—</span><small class="snapshot-reason">Este resumen no declara el campo.</small></td>`;
  if (kind === "timestamp") {
    return `<td class="num${item.status === "available" ? "" : " cell-null"}" data-comparison-cell="${item.status === "available" ? "value" : "refused"}"><span class="comparison-value">${item.status === "available" ? escapeText(item.value) : "—"}</span><small class="snapshot-id">reloj: ${escapeText(item.clock || "sin reloj evidenciado")}</small><small class="snapshot-badge${item.status === "available" ? " available" : ""}">${escapeText(snapshotStatusLabel(item.status))}</small><small class="snapshot-reason">${escapeText(item.reason)}</small></td>`;
  }
  const currency = item.currency ? ` ${escapeText(item.currency)}` : "";
  const available = item.status === "available";
  return `<td class="num${available ? "" : " cell-null"}" data-comparison-cell="${available ? "value" : "refused"}"><span class="comparison-value">${snapshotMeasured(item.value, item.status)}${currency}</span><small class="snapshot-unit">${escapeText(snapshotUnitLabel(item.unit))}</small><small class="snapshot-id">${escapeText(item.basis)} · ${escapeText(item.population)}${populationNote(item.population)}</small><small class="snapshot-badge${available ? " available" : ""}">${escapeText(snapshotStatusLabel(item.status))}</small><small class="snapshot-reason">${escapeText(item.reason)}</small></td>`;
}

function comparisonGroupRow(label, key) {
  return `<tr class="comparison-group-row"><th scope="colgroup" colspan="4">${escapeText(label)}<small class="snapshot-id">${escapeText(key)}</small></th></tr>`;
}

function comparisonGroupsHtml(groups) {
  return groups.map((group) => `${comparisonGroupRow(group.label, group.key)}${group.metrics.map((row) => `<tr data-comparison-metric="${escapeText(row.identifier)}" data-comparison-group="${escapeText(group.key)}" data-comparison-status="${escapeText(row.status)}" data-comparison-kind="${escapeText(row.kind || "unregistered")}"><th scope="row">${escapeText(row.meaning)}<small class="snapshot-id">${escapeText(row.identifier)}</small></th>${comparisonSideCell(row.left, "left")}${comparisonSideCell(row.right, "right")}${comparisonDeltaCell(row)}</tr>`).join("")}`).join("");
}

function comparisonSummaryHtml(rows) {
  if (!rows.length) return "";
  return `${comparisonGroupRow("Resumen de 19 campos (PerformanceSummary)", "summary")}${rows.map((row) => `<tr data-comparison-summary="${escapeText(row.field)}" data-comparison-kind="summary_${escapeText(row.kind)}" data-comparison-status="not_comparable"><th scope="row">${escapeText(summaryFieldLabel(row.field))}<small class="snapshot-id">${escapeText(row.field)}</small></th>${comparisonSummaryCell(row.left, row.kind)}${comparisonSummaryCell(row.right, row.kind)}<td class="comparison-delta num cell-null" data-comparison-status="not_comparable"><span class="comparison-value">—</span>${comparisonReasonHtml(row.reason)}<small class="snapshot-id">OOS final − IS seleccionado</small></td></tr>`).join("")}`;
}

/** The declared-window overlap, decided by the policy from validated chronological
 * bounds on one supported clock basis. A missing, unsupported, malformed, reversed or
 * unknown-clock declaration stays UNDETERMINED, and no economic metric is derived from
 * the overlap.
 *
 * Each side's window ORIGIN is disclosed from the policy's own provenance -- the
 * configured campaign window or the summary's measured window -- beside that side's own
 * dates and clock, so a measured window is never silently presented as a configured one
 * and the two sides' origins are never required to match. Nothing here recomputes,
 * relabels or infers a bound. */
const COMPARISON_WINDOW_ORIGIN_LABELS = {
  configured: "ventana configurada (declarada por la campaña)",
  measured: "ventana medida del resumen (su propia declaración)",
};

function comparisonWindowOrigin(label) {
  return COMPARISON_WINDOW_ORIGIN_LABELS[label]
    || `origen de ventana no declarado (${String(label == null ? "sin origen" : label)})`;
}

function comparisonSideWindow(title, side) {
  return `${escapeText(title)}: ${escapeText(comparisonWindowOrigin(side.label))} ${escapeText(side.from)} → ${escapeText(side.to)} (reloj: ${escapeText(side.clock || "sin reloj declarado")})`;
}

function comparisonOverlapNote(leftSnapshot, rightSnapshot) {
  const overlap = windowOverlap(leftSnapshot, rightSnapshot);
  if (!overlap.determined) {
    return `Solapamiento de ventanas: no se determina (${escapeText(String(overlap.reason).replace("window_overlap_not_determined:", ""))}). No se comparan cadenas de fecha ni relojes desconocidos, y el solapamiento no se convierte en una métrica económica.`;
  }
  const bounds = `Ventanas declaradas de cada ejecución (${escapeText(overlap.basis)}): ${comparisonSideWindow("IS seleccionado", overlap.left)}; ${comparisonSideWindow("OOS final", overlap.right)}.`;
  return `${bounds} ${overlap.overlap ? "Se solapan según sus límites declarados; el solapamiento no se convierte en una métrica económica." : "No se solapan según sus límites declarados."}`;
}

/**
 * The provenance facts this comparison publishes per run. The list is the retained
 * context's OWN vocabulary: a fact the payload does not carry is shown as an absence
 * with its reason, never as a plausible default and never omitted silently.
 */
const COMPARISON_PROVENANCE_FACTS = [
  ["parameters_json", "Parámetros de la ejecución"],
  ["risk_sizing", "Base de riesgo"],
  ["code_identity", "Identidad de código"],
  ["profile_identity", "Perfil de ejecución"],
  ["dataset_identity", "Conjunto de datos"],
  ["receipt_reference", "Referencia del recibo"],
  ["authentication", "Autenticación"],
  ["timeframe", "Temporalidad solicitada"],
  ["report_symbol", "Activo del informe"],
  ["report_expert", "Experto del informe"],
  ["report_period", "Período del informe"],
  ["report_timeframe", "Temporalidad del informe"],
  ["report_window_start", "Período del informe · inicio"],
  ["report_window_end", "Período del informe · fin"],
  ["observed_start", "Primera operación observada"],
  ["observed_end", "Última operación observada"],
];

function comparisonProvenanceHtml(title, run) {
  const snapshot = run?.snapshot || null;
  const rows = COMPARISON_PROVENANCE_FACTS.map(([key, label]) => {
    const fact = snapshot?.context?.[key];
    const available = fact?.status === "available" && fact.value != null;
    const status = fact?.status ? `<small class="snapshot-status">${escapeText(snapshotStatusLabel(fact.status))}</small>` : "";
    const reason = `<small class="snapshot-reason">${escapeText(fact?.reason || "motivo no declarado en el contexto retenido")}</small>`;
    return `<li data-comparison-fact="${escapeText(key)}"><strong>${escapeText(label)}</strong><span class="comparison-fact-value">${available ? escapeText(fact.value) : "—"}</span>${status}${reason}</li>`;
  }).join("");
  return `<div class="comparison-provenance" data-comparison-run="${escapeText(snapshot?.identity?.role || "sin rol declarado")}"><p class="comparison-note">${escapeText(title)} · contexto retenido por esta ejecución</p><ul>${rows}</ul></div>`;
}

/**
 * Each run's OWN window and exposure evidence, shown beside it and never subtracted or
 * normalised. This is the honest replacement for the removed matched-window claim: the
 * reader sees the declared bounds, the observed endpoints, the clock of each and the
 * persisted exposure denominator, or an explicit absence with its reason.
 */
const COMPARISON_OWN_WINDOW_FACTS = [
  ["configured_start", "Ventana configurada declarada · inicio"],
  ["configured_end", "Ventana configurada declarada · fin"],
  ["configured_clock", "Reloj de la ventana configurada"],
  ["report_window_start", "Período del informe · inicio"],
  ["report_window_end", "Período del informe · fin"],
  ["observed_start", "Primera operación observada"],
  ["observed_end", "Última operación observada"],
  ["observed_clock", "Reloj de los extremos observados"],
];

const COMPARISON_OWN_EXPOSURE_METRICS = [
  ["measured_window_days", "Denominador de exposición persistido"],
  ["real_exposure_percent", "Tiempo real en mercado"],
  ["nominal_exposure_percent", "Tiempo nominal en mercado"],
];

function comparisonOwnEvidenceHtml(title, run) {
  const snapshot = run?.snapshot || null;
  const windowRows = COMPARISON_OWN_WINDOW_FACTS.map(([key, label]) => {
    const fact = snapshot?.context?.[key];
    const available = fact?.status === "available" && fact.value != null;
    return `<li data-comparison-window-fact="${escapeText(key)}"><strong>${escapeText(label)}</strong><span class="comparison-fact-value">${available ? escapeText(fact.value) : "—"}</span><small class="snapshot-reason">${escapeText(fact?.reason || "motivo no declarado en el contexto retenido")}</small></li>`;
  }).join("");
  const metricRows = COMPARISON_OWN_EXPOSURE_METRICS.map(([identifier, label]) => {
    const metric = snapshotMetric(snapshot, identifier);
    const available = metric?.status === "available" && typeof metric.value === "number" && Number.isFinite(metric.value);
    const detail = metric
      ? `${escapeText(metric.basis)}${metric.count_basis ? ` · ${escapeText(metric.count_basis)}` : ""} · ${escapeText(snapshotStatusLabel(metric.status))}`
      : "métrica no conservada";
    return `<li data-comparison-exposure-metric="${escapeText(identifier)}"><strong>${escapeText(label)}</strong><span class="comparison-fact-value">${available ? snapshotNumber(metric.value) : "—"}</span><small class="snapshot-unit">${escapeText(metric ? snapshotUnitLabel(metric.unit) : "—")}</small><small class="snapshot-id">${detail}</small><small class="snapshot-reason">${escapeText(metric?.reason || "esta ejecución no conserva la métrica")}</small></li>`;
  }).join("");
  return `<div class="comparison-provenance comparison-own-evidence" data-comparison-run="${escapeText(snapshot?.identity?.role || "sin rol declarado")}"><p class="comparison-note">${escapeText(title)} · ventanas y exposición PROPIAS de esta ejecución (no se restan ni se normalizan)</p><ul>${windowRows}${metricRows}</ul></div>`;
}

/**
 * The descriptive comparison section of the existing combined route.
 *
 * Both columns come from the EXACT selected and final runs the caller passes in; the
 * exploratory initial M1 run never fills a missing selected column, and no fallback
 * (`selected_model4_is`, first/latest PASS or a sibling run) is read here. When either
 * side lacks the retained extension, the section says so and computes nothing.
 */
export function comparisonSectionHtml(payload, titles = {}) {
  const leftTitle = titles.left || "IS seleccionado";
  const rightTitle = titles.right || "OOS final M4";
  const leftRun = payload?.selected_is || payload?.selected_model4_is;
  const rightRun = payload?.final_oos;
  const leftSnapshot = leftRun?.snapshot || null;
  const rightSnapshot = rightRun?.snapshot || null;
  const heading = `<div class="panel-heading"><div><h2>Comparación descriptiva por métrica</h2><p>Métrica | IS seleccionado | OOS final | Diferencia (OOS final − IS seleccionado).</p></div><span class="chart-unit">Descriptivo · sin veredicto</span></div>`;
  if (!leftSnapshot || !rightSnapshot) {
    return `<section class="panel comparison-panel" data-comparison-available="false" data-comparison-pair="selected-is:final-oos">${heading}<p class="unavailable">La comparación por métrica no se calcula: ambas ejecuciones deben conservar su propio detalle ampliado de evidencia. La columna faltante no se rellena con el IS exploratorio M1, con la última medición disponible ni con otra ejecución.</p></section>`;
  }
  const groups = comparisonGroups(leftSnapshot, rightSnapshot);
  const summaryRows = comparisonSummary(leftSnapshot, rightSnapshot);
  const contamination = payload?.campaign_spec?.OOS_IS_CONTAMINATED
    ? `<p class="comparison-note callout" role="note">La campaña declara que los datos OOS ya se exploraron (OOS_IS_CONTAMINATED). Una advertencia de contaminación declarada no se convierte aquí en una métrica.</p>`
    : "";
  return `<section class="panel comparison-panel" data-comparison-available="true" data-comparison-pair="selected-is:final-oos" data-comparison-basis="not_proven">${heading}<p class="comparison-note">Cada ejecución conserva su ventana, capital y métricas; abrí el detalle técnico para comparar valores originales y procedencia sin atribuir una mejora global.</p><details class="comparison-technical"><summary>Comparación técnica completa: valores y procedencia</summary><ul class="comparison-context">${comparisonRunContext(leftTitle, leftRun)}${comparisonRunContext(rightTitle, rightRun)}</ul><details class="comparison-caveats"><summary>Contexto, ventanas y advertencias de lectura</summary><p class="comparison-note callout" role="note">${comparisonOverlapNote(leftSnapshot, rightSnapshot)}</p><p class="comparison-note callout" role="note">El IS seleccionado es la ejecución de entrenamiento elegida por el embudo; su valor no descuenta esa selección, y el OOS final es la única mirada reservada de la campaña.</p><p class="comparison-note callout" role="note">Son ejecuciones separadas; esta evidencia no permite afirmar independencia estadística. Las diferencias mostradas son descriptivas: no hay umbral, mejora, ventaja ni veredicto, y una diferencia positiva de riesgo no significa una mejora.</p><p class="comparison-note callout" role="note">Diferencias acumuladas (beneficio neto, operaciones completadas y tramos marcados como huérfanos): la evidencia retenida no prueba una base de observación emparejada, así que no se calcula ninguna diferencia y se conservan ambos valores originales. Días, límites o relojes iguales no la prueban, y esta vista no recalcula duración, exposición, denominador ni tasa de cambio.</p><p class="comparison-note callout" role="note">Cada ejecución se muestra con su propia ventana declarada y su propio denominador de exposición. El solapamiento solo se informa cuando ambas declaran ventana con reloj conocido y comparable.</p><p class="comparison-note callout" role="note">Un porcentaje se diferencia en puntos porcentuales y un ratio en unidades de ratio. El cambio porcentual relativo no se calcula: sin una base positiva con sentido, un cero o un valor negativo produciría una mejora ficticia.</p>${contamination}${comparisonProvenanceHtml(leftTitle, leftRun)}${comparisonProvenanceHtml(rightTitle, rightRun)}${comparisonOwnEvidenceHtml(leftTitle, leftRun)}${comparisonOwnEvidenceHtml(rightTitle, rightRun)}<p class="comparison-detail-id">Resumen de 19 campos: cada campo declara valor, unidad, base y población, pero no fuente ni versión de fórmula, así que sus valores originales se conservan sin unirlos a la métrica enriquecida del mismo nombre.</p></details><div class="comparison-table-region data-table-wrap" role="region" aria-label="Tabla comparativa por métrica: IS seleccionado y OOS final" tabindex="0"><table class="comparison-table data-table"><caption>Comparación descriptiva entre el IS seleccionado y el OOS final. La diferencia es OOS final − IS seleccionado; cada valor procede del payload retenido por su propia ejecución.</caption><thead><tr><th scope="col">Métrica</th><th scope="col">IS seleccionado<small class="snapshot-id">${escapeText(leftTitle)}</small></th><th scope="col">OOS final<small class="snapshot-id">${escapeText(rightTitle)}</small></th><th scope="col">Diferencia (OOS − IS)</th></tr></thead><tbody data-comparison-group-order="declared">${comparisonGroupsHtml(groups)}${comparisonSummaryHtml(summaryRows)}</tbody></table></div></details></section>`;
}

function escapeStructured(value) {
  return String(value == null ? "No disponible" : value)
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#39;");
}

export function structuredValue(value, { maxDepth = STRUCTURED_MAX_DEPTH, nodeBudget = STRUCTURED_NODE_BUDGET } = {}) {
  let root = value;
  if (typeof root === "string") {
    try { root = JSON.parse(root); } catch { return `<span>${escapeStructured(root)}</span>`; }
  }

  const output = [];
  const work = [{ kind: "render", value: root, depth: 0, ancestors: [] }];
  let remainingNodes = nodeBudget;

  while (work.length) {
    const step = work.pop();
    if (step.kind === "html") {
      output.push(step.value);
      continue;
    }

    const current = step.value;
    if (current != null && typeof current === "object" && step.ancestors.includes(current)) {
      output.push('<span class="structured-more">referencia circular no mostrada</span>');
      continue;
    }
    if (current != null && typeof current === "object" && step.depth >= maxDepth) {
      output.push('<span class="structured-more">nivel adicional no mostrado</span>');
      continue;
    }
    if (remainingNodes <= 0) {
      output.push('<span class="structured-more">Límite de evidencia alcanzado: contenido restante no mostrado</span>');
      continue;
    }
    remainingNodes -= 1;
    if (current == null || typeof current !== "object") {
      output.push(`<span>${escapeStructured(current)}</span>`);
      continue;
    }

    const isArray = Array.isArray(current);
    let entries;
    try {
      entries = isArray ? Array.from(current, (item, index) => [String(index + 1), item]) : Object.entries(current);
    } catch {
      output.push('<span class="structured-more">Contenido no mostrable</span>');
      continue;
    }
    if (!entries.length) {
      output.push("<span>Sin elementos</span>");
      continue;
    }

    const limit = isArray ? 6 : 12;
    const visible = entries.slice(0, limit);
    const ancestors = [...step.ancestors, current];
    work.push({ kind: "html", value: "</ul>" });
    if (entries.length > limit) work.push({ kind: "html", value: `<li class="structured-more">+${entries.length - limit} elementos más</li>` });
    for (let index = visible.length - 1; index >= 0; index -= 1) {
      const [key, item] = visible[index];
      work.push({ kind: "html", value: "</li>" });
      work.push({ kind: "render", value: item, depth: step.depth + 1, ancestors });
      if (!isArray) work.push({ kind: "html", value: `<strong>${escapeStructured(key)}</strong>: ` });
      work.push({ kind: "html", value: "<li>" });
    }
    work.push({ kind: "html", value: `<ul class="structured-value depth-${step.depth}">` });
  }

  return output.join("");
}

(function finalResultsPage() {
  "use strict";

  let equityChart = null, breakdowns = null, trades = null;
  const disposeEquityChart = () => { equityChart?.dispose(); equityChart = null; breakdowns?.dispose(); breakdowns = null; trades?.dispose(); trades = null; };
  const pageSize = 25;
  const state = { items: [], query: new URLSearchParams(location.search), total: 0, visibleDetailRoute: null };
  const byId = (id) => document.getElementById(id);
  const viewKey = "rtb-final-results-view";
  let catalogueView = "cards";
  try { if (window.localStorage.getItem(viewKey) === "table") catalogueView = "table"; } catch { /* Storage is optional. */ }
  let catalogueSort = null;
  const escape = (value) => {
    const node = document.createElement("span");
    node.textContent = value == null ? "No disponible" : String(value);
    return node.innerHTML;
  };
  const number = (value, suffix = "") => (typeof value === "number" ? `${formatDisplayNumber(value)}${suffix}` : "No disponible");
  const money = (value, currency = null) => moneyHtml(value, currency) ?? "No disponible";
  const isHistorical = (run) => run?.kind === "historical_reported_is" || run?.kind === "historical_reported_oos";
  const availableFact = (fact) => fact?.status === "available" && typeof fact.value === "string" && fact.value.trim() ? fact.value : null;
  const runCurrency = (run) => availableFact(run?.currency) || availableFact(run?.snapshot?.context?.currency) || availableFact(run?.receipt_context?.currency);
  const runClock = (run) => availableFact(run?.snapshot?.context?.observed_clock) || availableFact(run?.clock) || (isHistorical(run) ? availableFact(run?.window?.clock) : null);
  // This formatter is used exclusively in HTML templates.
  const historicalAmount = (run, value) => escape(number(value, runCurrency(run) ? ` ${runCurrency(run)}` : ""));
  const amountUnit = () => "Balance realizado";
  const currencyContext = (run) => runCurrency(run) ? `Divisa: ${runCurrency(run)}` : "Divisa no documentada";
  const chartOptions = (run, extra = {}) => {
    // A run's window or snapshot clock is not the clock of its balance samples.
    const clock = run?.balance?.clock || runClock(run);
    const reportedCalendar = isHistorical(run) || clock !== "utc" && clock !== "UTC" && clock !== "declared_campaign_window_utc";
    return { ...extra, currencyLabel: runCurrency(run) || "divisa no documentada",
      clockLabel: isHistorical(run) && !clock || clock === "historical_report_timestamp_as_recorded" ? "reloj original conservado; huso horario desconocido" : clock === "broker_server_naive_unknown_offset" ? "reloj del servidor del bróker; desfase desconocido" : clock || "reloj no documentado",
      ...(reportedCalendar ? { dateFormatter: reportedCalendarDate, reportedCalendar: true } : { dateFormatter: humanDate, reportedCalendar: false }) };
  };
  const humanDate = formatSpanishDate;
  const windowText = (window) => window?.from_utc && window?.to_utc
    ? `${window?.timezone_status === "unknown" || window?.clock === "historical_report_timestamp_as_recorded" ? reportedCalendarDate(window.from_utc) : humanDate(window.from_utc)} → ${window?.timezone_status === "unknown" || window?.clock === "historical_report_timestamp_as_recorded" ? reportedCalendarDate(window.to_utc) : humanDate(window.to_utc)}`
    : "Fechas no disponibles";
  const knownLimitation = (value) => ({
    "Balance samples are realized balance, not floating equity.": "Las muestras de balance son balance realizado, no equity flotante.",
    "Missing evidence is unavailable and is not replaced with zero.": "La evidencia ausente no está disponible y no se reemplaza por cero.",
    "report files are not database-bound evidence in this projection": "Los archivos de informe no son evidencia vinculada a la base de datos en esta proyección.",
  }[value] || value || "Limitación no disponible");
  const authenticatedM4 = (run) => run?.authentication?.status === "authenticated" && run?.receipt_context?.available === true && run.receipt_context.model === "M4";
  const selectedTitle = (run) => run?.kind === "historical_reported_is" ? "IS histórico documentado" : run?.curve_authentication?.status === "authenticated" ? "IS revalidado M4 autenticado" : "IS seleccionado · curva de etapa";
  const selectedRun = (payload) => payload.selected_is || payload.selected_model4_is;
  const runWindow = (run) => run?.receipt_context?.available ? run.receipt_context.effective_window : run?.window || (run?.balance?.samples?.length ? { from_utc: run.balance.samples[0].time_utc, to_utc: run.balance.samples.at(-1).time_utc, timezone_status: run.balance.clock === 'utc' ? 'known' : 'unknown' } : null);
  const runProof = (run) => run?.kind === "historical_reported_is" ? "Informe histórico vinculado por identidad; no es una revalidación M4 ni un recibo autenticado." : run?.curve_authentication?.status === "authenticated" ? "Curva vinculada al intento y al informe del recibo autenticado." : run?.curve_authentication?.status === "candidate_stage_only" ? "Curva registrada de la etapa; no se verificó su vínculo con el recibo del intento." : run?.model === "M4" && run?.authentication?.status === "authenticated" ? "Ejecución M4 autenticada." : "La autenticación de esta ejecución no está disponible; sus métricas no se presentan como evidencia profesional.";
  const runAvailabilityReason = (run) => snapshotReasonText(run?.unavailable_reason || run?.authentication?.reason || run?.receipt_context?.reason);
  const runTitle = (base, run) => authenticatedM4(run) ? `${base} M4 autenticado` : base === "OOS final" ? `${base} · autenticación no disponible` : `${base} · modelo no autenticado`;
  const hasCurve = (run) => Boolean(run?.balance?.available && run.balance.samples?.length);


  function api(path, query = new URLSearchParams(), candidateId = null, sourceId = null) {
    return fetch(requestPath(location.pathname, query, candidateId || path, sourceId), { headers: { Accept: "application/json" } })
      .then((response) => {
        if (!response.ok) throw new Error(`request failed: ${response.status}`);
        return response.json();
      });
  }

  // The waits are announced on the page's existing live region (#status, role
  // status) and the region that is still loading carries aria-busy, so a slow
  // request is not silent. Two ownership rules keep the announcements honest: an
  // OLDER request for a surface can never settle it once a newer one has started,
  // and a surface that is not the active view never writes the shared status line,
  // clears a newer wait or lands a stale failure on top of it.
  const WAITING_CATALOGUE = "Cargando el catálogo de resultados…";
  const WAITING_DETAIL = "Cargando el informe de estrategia…";
  const catalogueStatusText = () => (state.total ? `${state.total} evaluaciones coincidentes` : "Sin coincidencias con estos filtros");
  // Ownership follows the REQUESTED route, not what happens to be visible: the
  // catalogue section stays on screen while a detail route is being fetched, so
  // `!catalogue.hidden` would let an abandoned catalogue request announce over the
  // detail's wait. `requestedRoute` is set at the top of showRoute().
  let requestedRoute = { view: "catalogue", detailRoute: null };
  const catalogueIsRequested = () => requestedRoute.view === "catalogue";
  let catalogueGeneration = 0;
  let detailGeneration = 0;
  let selectDetailHash = null;
  // `#status` ships inside the catalogue section and the detail view hides that
  // section, so a wait or a failure during a detail-to-detail navigation would be
  // written on a node nobody can see and no assistive technology reads. The
  // EXISTING node is moved once into the host both views share; no second status
  // region is created and the catalogue's own messages keep their text.
  function announce(text) {
    const status = byId("status");
    const main = byId("main");
    const catalogue = byId("catalogue");
    if (main && catalogue && status.parentElement !== main) main.insertBefore(status, catalogue);
    status.classList.toggle("catalogue-live-status", catalogueIsRequested());
    status.textContent = text;
  }
  // One "Reintentar" control beside the live region: it re-issues exactly the request
  // that failed (catalogue page or detail) and disappears as soon as a new load starts.
  function showRetry(action) {
    const status = byId("status");
    let button = byId("retry");
    if (!button) {
      button = document.createElement("button");
      button.id = "retry";
      button.type = "button";
      button.textContent = "Reintentar";
      status.after(button);
    }
    button.hidden = false;
    button.onclick = () => { hideRetry(); action(); };
  }
  function hideRetry() {
    const button = byId("retry");
    if (button) button.hidden = true;
  }
  function setBusy(regionId, busy) {
    const region = byId(regionId);
    if (busy) region.setAttribute("aria-busy", "true");
    else region.removeAttribute("aria-busy");
  }

  function updateUrl(route = {}, replace = false) {
    const query = new URLSearchParams(state.query);
    if (route.sourceId && route.candidateId) {
      query.set("source", route.sourceId);
      query.set("candidate", route.candidateId);
    }
    const target = `${location.pathname}${query.size ? `?${query}` : ""}${route.hash || ""}`;
    history[replace ? "replaceState" : "pushState"](null, "", target);
  }

  function fillSelect(select, values, label) {
    const selected = state.query.get(select.name) || "";
    select.innerHTML = `<option value="">${escape(label)}</option>${values.map((value) => `<option value="${escape(value)}">${escape(value)}</option>`).join("")}`;
    select.value = selected;
  }

  function restoreForm(groups) {
    const form = byId("filters");
    form.elements.search.value = state.query.get("search") || "";
    form.elements.verdict.value = state.query.get("verdict") || "";
    const values = facets(groups);
    fillSelect(form.elements.symbol, values.symbols, "Todos los activos");
    fillSelect(form.elements.timeframe, values.timeframes, "Todas las temporalidades");
  }

  function counters(catalogue) {
    const values = catalogue.counters;
    byId("counters").innerHTML = [[values.total, "evaluaciones"], [values.approved, "aprobadas para demo"], [values.rejected, "rechazadas para demo"]]
      .map(([value, label]) => `<div class="kpi-tile"><b>${escape(value)}</b><span>${escape(label)}</span></div>`).join("");
    const coverage = catalogue.source_coverage || [];
    const unavailable = coverage.filter((source) => !source.available);
    byId("coverage").innerHTML = coverage.map((source) => `<div class="coverage-item ${source.available ? "available" : "unavailable callout"}"${source.available ? "" : ' role="note"'}><strong>${escape(sourceLabel(source))}</strong><span>${source.available ? `${escape(source.count)} resultados · esquema ${escape(source.schema)}` : `No disponible · ${escape(source.cause || "causa no disponible")}`}</span></div>`).join("");
    byId("coverage-note").textContent = unavailable.length ? `Cobertura parcial: ${unavailable.length} fuente${unavailable.length === 1 ? "" : "s"} no disponible${unavailable.length === 1 ? "" : "s"}.` : "Cobertura completa de las fuentes registradas.";
  }

  // A header shows only the verdict its data carries; a missing or unknown one is stated, never derived.
  function verdictText(verdict) {
    if (verdict === "approved") return "Aprobada para demo";
    if (verdict === "positive_inconclusive" || verdict === "POSITIVE_INCONCLUSIVE") return "Positivo no concluyente";
    return verdict === "rejected" ? "Rechazada para demo" : "Veredicto no documentado";
  }

  function badge(verdict) {
    const known = verdict === "approved" || verdict === "rejected";
    const visual = known ? verdict : verdict === "positive_inconclusive" || verdict === "POSITIVE_INCONCLUSIVE" ? "positive_inconclusive" : "undocumented";
    return `<span class="badge${known ? ` ${verdict}` : ""} verdict-${visual}">${verdictText(verdict)}</span>`;
  }

  // Stable, unique heading ids so each card is named by its visible title.
  const cardHeadingIds = new Map();
  function cardHeadingId(item) {
    const key = item.result_key || item.candidate_id;
    if (!cardHeadingIds.has(key)) cardHeadingIds.set(key, `card-title-${cardHeadingIds.size + 1}`);
    return cardHeadingIds.get(key);
  }

  const detailLink = (item) => `?${new URLSearchParams({ ...Object.fromEntries(state.query), source: item.source?.id || "operational", candidate: item.candidate_id })}`;
  const itemVerdict = (item) => item.oos_outcome?.positive_inconclusive === true ? "positive_inconclusive" : item.verdict;
  const itemDate = (item) => item.completed_at_utc || item.recorded_at_utc || item.final_oos_recorded_at_utc;

  function card(item) {
    const metrics = item.metrics || {};
    const runDate = item.completed_at_utc || item.recorded_at_utc || item.final_oos_recorded_at_utc;
    const title = strategyTitle(item);
    const detailHref = detailLink(item);
    const currency = runCurrency(item);
    return `<article class="card" aria-labelledby="${cardHeadingId(item)}">
      <div class="card-head"><div class="card-identity"><p class="kicker card-eyebrow">${escape(item.symbol)} · ${escape(item.timeframe)}</p>
      <h3 id="${cardHeadingId(item)}"><a href="${escape(detailHref)}">${escape(title)}</a></h3>
      <p class="card-sub">Evaluada ${escape(humanDate(runDate))}</p></div>
      <div class="card-verdict">${badge(item.oos_outcome?.positive_inconclusive === true ? "positive_inconclusive" : item.verdict)}</div></div>
      <dl class="card-stats"><div><dt>Beneficio neto · OOS final</dt><dd class="metric">${money(metrics.total_net_profit, currency)}</dd></div><div><dt>Beneficio / DD monetario máx.</dt><dd>${number(metrics.return_to_max_drawdown, " ×")}</dd></div><div><dt>DD del evento de DD monetario máximo</dt><dd>${number(metrics.max_drawdown_percent, " %")}<small>${money(metrics.max_drawdown, currency)}</small></dd></div><div><dt>Aperturas con evidencia de ciclo</dt><dd>${openingDisplay(publishedOpening(item.opened_operations, "final_oos", item.candidate_id))}</dd></div>${documentedOperationTile(item, "final-oos", "documented-operations")}</dl>
      <div class="card-middle"><div class="mini-chart-host" data-result-key="${escape(item.result_key || item.candidate_id)}"></div></div>
      <div class="card-bottom"><span class="card-phase">OOS final · ${escape(item.mini_series?.available ? "Balance realizado" : "Curva no disponible")}</span><span class="card-source">Fuente: ${escape(sourceLabel(item.source))}</span><a class="card-link" href="${escape(detailHref)}" aria-label="Ver informe de ${escape(title)}">Ver informe <span aria-hidden="true">↗</span></a>
      ${rawDisclosure("Identidad de la evaluación", { strategy_id: item.strategy_id, candidate_id: item.candidate_id, source: item.source })}</div>
    </article>`;
  }

  const tableColumns = [
    ["strategy", "Estrategia", item => [item.display_name, item.strategy_id].some(value => typeof value === "string" && value.trim()) ? strategyTitle(item) : null],
    ["asset", "Activo · TF", item => typeof item.symbol === "string" && item.symbol.trim() && typeof item.timeframe === "string" && item.timeframe.trim() ? `${item.symbol}\u0000${item.timeframe}` : null],
    ["verdict", "Veredicto", item => ({ approved: 3, positive_inconclusive: 2, POSITIVE_INCONCLUSIVE: 2, rejected: 1 })[itemVerdict(item)] ?? null],
    ["net", "Beneficio neto OOS", item => item.metrics?.total_net_profit],
    ["pf", "Factor de beneficio", item => item.metrics?.profit_factor],
    ["ratio", "Beneficio / DD monetario máx.", item => item.metrics?.return_to_max_drawdown],
    ["dd", "DD del evento de DD monetario máximo (%)", item => item.metrics?.max_drawdown_percent],
    ["openings", "Aperturas con evidencia de ciclo", null],
    ["trades", "Operaciones documentadas", item => Number.isSafeInteger(item.metrics?.total_trades) && item.metrics.total_trades >= 0 ? item.metrics.total_trades : null],
    ["date", "Evaluada", item => { const value = itemDate(item); const time = Date.parse(value); return Number.isFinite(time) ? time : null; }],
  ];
  function renderTable() {
    const host = byId("catalogue-table");
    if (!host) return;
    if (!state.items.length) { host.innerHTML = ""; return; }
    const ordered = [...state.items];
    if (catalogueSort) {
      const column = tableColumns.find(([key]) => key === catalogueSort.key);
      const value = (item) => { const result = column[2](item); return ["strategy", "asset"].includes(column[0]) ? typeof result === "string" && result.trim() ? result : null : typeof result === "number" && Number.isFinite(result) ? result : null; };
      ordered.sort((a, b) => {
        const x = value(a), y = value(b);
        if (x === null || y === null) return x === y ? 0 : x === null ? 1 : -1;
        const comparison = typeof x === "string" ? x.localeCompare(y, "es") : x < y ? -1 : x > y ? 1 : 0;
        return comparison * (catalogueSort.direction === "ascending" ? 1 : -1);
      });
    }
    const shortHeaders = { dd: 'DD monetario (%)', ratio: 'Beneficio / DD' };
    const headers = tableColumns.map(([key, label, read]) => read ? `<th role="columnheader" scope="col" aria-sort="${catalogueSort?.key === key ? catalogueSort.direction : "none"}"><button type="button" data-catalogue-sort="${key}"${shortHeaders[key] ? ` aria-label="${escape(label)}" title="${escape(label)}"` : ''}>${shortHeaders[key] || label}</button></th>` : `<th role="columnheader" scope="col"><span class="catalogue-mobile-sr-only">${label}</span></th>`).join("");
    const rows = ordered.map(item => {
      const m = item.metrics || {}, href = escape(detailLink(item)), title = escape(strategyTitle(item));
      // The standard qualifier is stated once in the caption; a row keeps it only when it differs.
      const tile = documentedOperationTile(item, "final-oos", "documented-operations");
      const count = `<dl>${tile.replace(`<small class="documented-count-qualifier">${escape(documentedQualifier)}</small>`, "")}</dl>`;
      const cells = [escape(item.symbol) + " · " + escape(item.timeframe), badge(itemVerdict(item)), money(m.total_net_profit, runCurrency(item)), number(m.profit_factor), number(m.return_to_max_drawdown, " ×"), `${number(m.max_drawdown_percent, " %")}<small>${money(m.max_drawdown, runCurrency(item))}</small>`, openingDisplay(publishedOpening(item.opened_operations, "final_oos", item.candidate_id)), count, escape(humanDate(itemDate(item))), `<a href="${href}">Ver informe <span aria-hidden="true">↗</span></a>`];
      const labels = [...tableColumns.slice(1).map(column => column[1]), "Informe"];
      return `<tr role="row"><th role="rowheader" scope="row"><a href="${href}">${title}</a><details class="row-identity"><summary>Identidad</summary><small>Candidato: ${escape(item.candidate_id)}</small><small>Fuente: ${escape(sourceLabel(item.source))}</small></details></th>${cells.map((cell, i) => `<td role="cell" data-label="${labels[i]}">${cell}</td>`).join("")}</tr>`;
    }).join("");
    const countLabel = ordered.length === 1 ? "la 1 evaluación cargada" : `las ${ordered.length} evaluaciones cargadas`;
    const note = catalogueSort ? `<p class="catalogue-sort-note">Orden aplicado a ${countLabel} de ${state.total}${ordered.length < state.total ? "; carga más para incluir el resto" : ""}. <button type="button" data-catalogue-reset>Orden original</button></p>` : "";
    host.innerHTML = `${note}<div class="catalogue-table-scroll" tabindex="0" role="region" aria-label="Tabla de resultados"><table role="table" class="catalogue-table"><caption>Métricas del OOS final registradas; los valores ausentes se ordenan al final. Operaciones documentadas: ${escape(documentedQualifier)}, salvo que la fila indique otra cosa.</caption><thead role="rowgroup"><tr role="row">${headers}<th role="columnheader" scope="col"><span class="catalogue-mobile-sr-only">Informe</span></th></tr></thead><tbody role="rowgroup">${rows}</tbody></table></div>`;
    host.querySelector('[data-catalogue-reset]')?.addEventListener('click', () => {
      const key = catalogueSort.key;
      catalogueSort = null;
      renderTable();
      host.querySelector(`[data-catalogue-sort="${key}"]`)?.focus();
    });
    host.querySelectorAll("[data-catalogue-sort]").forEach(button => button.addEventListener("click", () => {
      const key = button.dataset.catalogueSort;
      const direction = catalogueSort?.key === key ? catalogueSort.direction === "ascending" ? "descending" : "ascending" : ["asset", "strategy"].includes(key) ? "ascending" : "descending";
      catalogueSort = { key, direction };
      renderTable();
      host.querySelector(`[data-catalogue-sort="${key}"]`)?.focus();
    }));
  }
  function applyCatalogueView() {
    const table = byId("catalogue-table");
    const controls = document.querySelectorAll("[data-catalogue-view]");
    if (!table || !controls.length) { byId("cards").hidden = false; return; }
    byId("cards").hidden = catalogueView === "table" && state.items.length > 0;
    table.hidden = catalogueView !== "table" || !state.items.length;
    document.querySelectorAll("[data-catalogue-view]").forEach(button => button.setAttribute("aria-pressed", String(button.dataset.catalogueView === catalogueView)));
    if (catalogueView === "table") renderTable();
  }
  document.querySelectorAll("[data-catalogue-view]").forEach(button => button.addEventListener("click", () => {
    catalogueView = button.dataset.catalogueView;
    try { window.localStorage.setItem(viewKey, catalogueView); } catch { /* Not remembered; the chosen view still applies now. */ }
    applyCatalogueView();
  }));
  if (byId("cards") && byId("catalogue-table")) applyCatalogueView();

  function groupItems(items) {
    const grouped = new Map();
    items.forEach((item) => {
      const name = assetName(item.symbol);
      const key = name === item.symbol ? item.symbol : `${name} · ${item.symbol}`;
      grouped.set(key, [...(grouped.get(key) || []), item]);
    });
    return grouped;
  }

  function settleCatalogueView() {
    setBusy("cards", false);
    // The catalogue's own count belongs to the catalogue route: while a detail route
    // is the requested one, a late catalogue settle must not overwrite its state.
    if (catalogueIsRequested()) {
      const count = catalogueStatusText();
      const visibleCount = document.querySelector("[data-catalogue-count]");
      if (visibleCount) visibleCount.textContent = count;
      announce(count);
    }
    byId("more").hidden = state.items.length >= state.total;
  }

  function renderCards() {
    const host = byId("cards");
    const grouped = groupItems(state.items);
    host.innerHTML = grouped.size
      ? `${[...grouped].map(([key, items]) => `<section class="group" data-group="${escape(key)}"><div class="group-heading"><h2>${escape(key)}</h2><span class="group-line" aria-hidden="true"></span><span class="group-count">${items.length} mostradas</span></div><div class="cards">${items.map(card).join("")}</div></section>`).join("")}`
      : '<p class="catalogue-empty">No hay estrategias para estos filtros. <button type="button" id="clear-filters">Limpiar filtros</button></p>';
    const clear = host.querySelector("#clear-filters");
    if (clear) clear.onclick = () => byId("filters").reset();
    settleCatalogueView();
    renderCatalogueCharts(host, state.items);
    bindCardNavigation(host);
  }

  // "Cargar más": only the new items are added. Cards, charts and listeners already on
  // screen stay the same DOM nodes; a group that exists gets the new cards merged in.
  function appendCards(newItems) {
    const host = byId("cards");
    if (!host.querySelector(".group")) { renderCards(); return; }
    const added = [];
    groupItems(newItems).forEach((items, key) => {
      let section = [...host.querySelectorAll(".group")].find((node) => node.dataset.group === key);
      if (!section) {
        section = document.createElement("section");
        section.className = "group";
        section.dataset.group = key;
        section.innerHTML = `<div class="group-heading"><h2>${escape(key)}</h2><span class="group-line" aria-hidden="true"></span><span class="group-count"></span></div><div class="cards"></div>`;
        host.append(section);
      }
      const before = new Set(section.querySelectorAll(".card"));
      section.querySelector(".cards").insertAdjacentHTML("beforeend", items.map(card).join(""));
      section.querySelectorAll(".card").forEach((node) => { if (!before.has(node)) added.push(node); });
      section.querySelector(".group-count").textContent = `${section.querySelectorAll(".card").length} mostradas`;
    });
    settleCatalogueView();
    added.forEach((node) => { renderCatalogueCharts(node, newItems); bindCardNavigation(node); });
    // The button that was pressed may have just hidden; focus moves to the first new card.
    added[0]?.querySelector("h3 a")?.focus({ preventScroll: true });
  }

  function loadCatalogue(append = false) {
    // A catalogue load may only start, mark busy or announce while the catalogue is
    // what the route requests: an in-flight "load more" must never write over a
    // detail request that took the route. The guard sits before the request starts.
    if (!catalogueIsRequested()) return Promise.resolve();
    const query = new URLSearchParams(state.query);
    query.set("limit", pageSize);
    query.set("offset", append ? state.items.length : 0);
    const generation = (catalogueGeneration += 1);
    hideRetry();
    setBusy("cards", true); announce(WAITING_CATALOGUE);
    return api(null, query).then((catalogue) => {
      if (generation !== catalogueGeneration || !catalogueIsRequested()) return;
      const previousCount = state.items.length;
      state.items = append ? mergePage(state.items, catalogue.items) : catalogue.items;
      state.total = catalogue.total;
      counters(catalogue);
      restoreForm(catalogue.groups);
      if (append && previousCount) appendCards(state.items.slice(previousCount)); else renderCards();
      applyCatalogueView();
      if (append && catalogueView === "table" && byId("catalogue-table") && document.querySelectorAll("[data-catalogue-view]").length) {
        const added = new Set(state.items.slice(previousCount).map(item => detailLink(item)));
        const link = [...byId("catalogue-table").querySelectorAll("tbody tr th a")].find(node => added.has(node.getAttribute("href")));
        const status = byId("status");
        if (!link) status.setAttribute("tabindex", "-1");
        (link || status).focus({ preventScroll: true });
      }
    }).catch(() => {
      if (generation !== catalogueGeneration || !catalogueIsRequested()) return;
      setBusy("cards", false);
      announce("No fue posible cargar el catálogo; la evidencia permanece sin mostrar.");
      showRetry(() => loadCatalogue(append));
    });
  }

  function definitionList(rows, className = "facts", afterRow = () => "") {
    return `<dl class="${className}">${rows.map(([label, value], index) => `<div><dt>${escape(label)}</dt><dd>${escape(value)}</dd></div>${afterRow(index)}`).join("")}</dl>`;
  }

  const PRIMARY_SUMMARY_FIELDS = [
    ["net_profit", "Beneficio neto"],
    ["profit_factor", "Factor de beneficio"],
    ["max_drawdown_percent", "DD del evento de DD monetario máximo"],
    ["opened_operation_count", "Aperturas con evidencia de ciclo"],
    ["max_stagnation_days", "Estancamiento"],
    ["expected_payoff", "Resultado medio"],
    ["win_rate_percent", "Acierto por deal de cierre"],
    ["return_to_max_drawdown", "Retorno/DD máx."],
  ];
  const SUMMARY_TABLE_GROUPS = [
    ["rentabilidad", "Rentabilidad", ["gross_profit", "gross_loss", "final_balance", "average_win", "average_loss", ["average_net_win", "extremes.average_net_win"], ["average_net_loss", "extremes.average_net_loss"], ["largest_win", "extremes.largest_win"], ["largest_loss", "extremes.largest_loss"]]],
    ["riesgo", "Riesgo", ["max_drawdown", ["balance_drawdown_maximal_percent", "max_drawdown_percent"], "max_stagnation_days", "balance_drawdown_relative_percent", "equity_drawdown_maximal_percent", "equity_drawdown_relative_percent", ["max_win_streak", "extremes.max_win_streak"], ["max_loss_streak", "extremes.max_loss_streak"]]],
    ["operaciones", "Operaciones y duración", [["trade_count", "native_total_trades"], ["deal_count", "native_total_deals"], ["paired_win_count", "significance.win_count"], ["net_win_rate_percent", "extremes.net_win_rate_percent"], ["average_hold_days", "extremes.average_hold_days"], ["median_hold_days", "extremes.median_hold_days"]]],
  ];
  const SUPPORT_LABELS = {
    trade_count: "Deals de cierre", deal_count: "Filas de deals", native_total_trades: "Operaciones según MT5",
    native_total_deals: "Deals según MT5", paired_win_count: "Tramos netos ganadores", "significance.win_count": "Tramos netos ganadores",
    max_drawdown_percent: "DD del evento de DD monetario máximo", balance_drawdown_maximal_percent: "DD del evento de DD monetario máximo",
    balance_drawdown_relative_percent: "DD relativo del balance", equity_drawdown_maximal_percent: "DD máximo de equity",
    equity_drawdown_relative_percent: "DD relativo de equity", max_win_streak: "Mayor racha ganadora por tramo",
    "extremes.max_win_streak": "Mayor racha ganadora por tramo", max_loss_streak: "Mayor racha perdedora por tramo",
    "extremes.max_loss_streak": "Mayor racha perdedora por tramo", net_win_rate_percent: "Acierto neto por tramo",
    "extremes.net_win_rate_percent": "Acierto neto por tramo", average_hold_days: "Duración media por tramo",
    "extremes.average_hold_days": "Duración media por tramo", median_hold_days: "Duración mediana por tramo",
    "extremes.median_hold_days": "Duración mediana por tramo", average_net_win: "Ganancia neta media por tramo",
    "extremes.average_net_win": "Ganancia neta media por tramo", average_net_loss: "Pérdida neta media por tramo",
    "extremes.average_net_loss": "Pérdida neta media por tramo", largest_win: "Mayor ganancia neta por tramo",
    "extremes.largest_win": "Mayor ganancia neta por tramo", largest_loss: "Mayor pérdida neta por tramo",
    "extremes.largest_loss": "Mayor pérdida neta por tramo",
  };
  const humanBasis = (basis, field) => ({
    signed_economics: ({
      gross_profit: "importe bruto de ganancias",
      gross_loss: "importe bruto de pérdidas",
      average_win: "promedio de ganancias",
      average_loss: "promedio de pérdidas",
      expected_payoff: "resultado medio por operación",
      net_profit: "resultado neto del informe",
    })[field] || "importe con signo del informe",
    absolute_account_currency: field === "final_balance" ? "importe de cierre del balance" : "importe de la cuenta",
    balance_series: "curva de balance realizado",
    reported_deal_rows: "filas de operaciones informadas",
    closing_deal_rows: "deals de cierre",
    nonnegative_ratio: "relación de resultados",
  }[basis] || "resultado documentado");
  const summaryQualifier = (item) => {
    if (item.status !== "available") return snapshotReasonText(item.reason);
    const basis = humanBasis(item.basis, item.field);
    const population = item.population === "not_applicable" ? "" : snapshotPopulationLabel(item.population);
    return population ? `${basis} · ${population}` : basis;
  };
  // The admitted summary and the container it was read from, decided in one place so a
  // card's source label can never disagree with the values the page renders.
  const admittedSummarySource = (run, phase) => {
    const admission = snapshotAdmission(phase, run);
    if (admission.accepted && admission.snapshot?.summary?.available) return { summary: admission.snapshot.summary, source: "snapshot" };
    if (!run?.snapshot && run?.documented_metrics?.available && run.documented_metrics.summary?.available) return { summary: run.documented_metrics.summary, source: "documented" };
    const scalar = ownRunScalarDetail(phase, run);
    if (!scalar?.summary) return { summary: null, source: null };
    return { summary: scalar.summary, source: scalar.source === "receipt_hash_bound_native_archive" ? "archive" : "scalars" };
  };
  const admittedSummary = (run, phase) => admittedSummarySource(run, phase).summary;
  const summaryUnitLabel = (item) => {
    if (item.status !== "available") return "";
    if (item.unit === "account_currency") return item.currency ? escape(item.currency) : "divisa no documentada";
    return { percent: "%", ratio: "×", days: "días", count: "operaciones" }[item.unit] || "";
  };
  const summaryDisplay = (item) => {
    if (item.status !== "available") return "—";
    if (typeof item.value === "boolean") return item.value ? "Sí" : "No";
    if (typeof item.value === "number") return `${formatDisplayNumber(item.value, item.unit === "account_currency" ? "money" : item.unit === "percent" ? "percent" : item.unit === "ratio" ? "ratio" : item.unit === "days" ? "days" : "number")}${summaryUnitSuffix(item.unit)}${item.currency ? ` ${escape(item.currency)}` : ""}`;
    return item.value == null ? "—" : escape(item.value);
  };
  const summaryTone = (item) => {
    if (item.status !== "available" || !["net_profit", "gross_profit", "gross_loss", "expected_payoff", "average_win", "average_loss"].includes(item.field) || typeof item.value !== "number") return "neutral";
    return item.value > 0 ? "positive" : item.value < 0 ? "negative" : "neutral";
  };
  const summaryRow = (item, shared = []) => `<tr class="summary-table-row tone-${summaryTone(item)}" data-summary-table-field="${escape(item.field)}"><th scope="row">${escape(SUPPORT_LABELS[item.field] || summaryFieldLabel(item.field))}</th><td class="num${summaryDisplay(item) === "—" ? " cell-null" : summaryTone(item) === "neutral" ? "" : ` sign-${summaryTone(item)}`}"><strong>${summaryDisplay(item)}</strong>${shared.includes(summaryQualifier(item)) ? "" : `<small>${escape(summaryQualifier(item))}</small>`}</td></tr>`;
  const admittedGroups = (run, phase) => {
    const admission = snapshotAdmission(phase, run);
    if (admission.accepted) return admission.snapshot.groups || [];
    if (!run?.snapshot && run?.documented_metrics?.available) return run.documented_metrics.groups || [];
    return ownRunScalarDetail(phase, run)?.groups || [];
  };
  const supportingMetric = (metric) => ({
    ...metric, field: metric.identifier, population: metric.count_basis,
  });
  const undocumentedOpening = () => ({
    field: "opened_operation_count", status: "unavailable", value: null, unit: "count",
    reason: "No documentado: falta evidencia de aperturas de esta ejecución.",
  });
  const publishedOpening = (count, role, candidateId, runIdentity = null) => {
    if (count?.status !== "available" || count.count_basis !== "opening_position_lifecycles"
      || count.role !== role || !Number.isSafeInteger(count.value) || count.value < 0
      || typeof count.candidate_id !== "string" || !count.candidate_id
      || (candidateId && count.candidate_id !== candidateId)
      || typeof count.run_identity !== "string" || !count.run_identity
      || (runIdentity && count.run_identity !== runIdentity)) return undocumentedOpening();
    return { ...count, field: "opened_operation_count", unit: "count" };
  };
  const operationMetric = (run, phase) => {
    const historical = isHistorical(run);
    const role = historical ? (run.kind === "historical_reported_is" ? "initial_is" : "final_oos")
      : snapshotExpectedRole(phase);
    if (!historical && !snapshotAdmission(phase, run).accepted) return undocumentedOpening();
    return publishedOpening(run?.opened_operations, role,
      run?.snapshot?.identity?.candidate_id || run?.identity?.candidate_id || run?.candidate_id,
      historical ? null : run?.snapshot?.identity?.run_identity);
  };
  const openingDisplay = (item) => item.status === "available" ? number(item.value) : "No documentado";

  // Shared wording: the card tile and the catalogue table caption state the same qualifier.
  const documentedQualifier = "operaciones según MT5 · informe documentado";
  function documentedOperationTile(run, phase, className = "summary-card tone-neutral documented-operations", includeSource = true) {
    // The report's count is distinct from lifecycle evidence. Never borrow another
    // population (significance, side breakdowns, or snapshot lifecycle counts).
    const value = run?.metrics?.total_trades;
    const available = Number.isSafeInteger(value) && value >= 0;
    const admitted = admittedSummarySource(run, phase);
    const dealItem = admitted.source === "documented"
      ? admitted.summary.values?.find((item) => item.field === "deal_count") : null;
    const deals = available && dealItem?.status === "available"
      && Number.isSafeInteger(dealItem.value) && dealItem.value >= 0 ? dealItem.value : null;
    const { source, label } = runMetricsProvenance(run, phase);
    const qualifier = available ? documentedQualifier
      : "No documentado: el informe no declara un conteo de operaciones.";
    return `<div class="${escape(className)}" data-summary-field="documented_operation_count"><dt>Operaciones documentadas</dt><dd><span>${available ? number(value) : "No documentado"}</span><small class="documented-count-qualifier">${escape(qualifier)}</small>${deals != null ? `<small class="documented-deals">${number(deals)} deals</small>` : ""}${source && includeSource ? `<small class="summary-source" data-source="${escape(source)}">Fuente: ${escape(label)}</small>` : ""}</dd></div>`;
  }

  function phaseTradeCount(run, phase) {
    return `<p class="phase-trades">Aperturas con evidencia de ciclo: <strong>${openingDisplay(operationMetric(run, phase))}</strong></p><dl class="phase-documented-count">${documentedOperationTile(run, phase)}</dl>`;
  }

  function primarySummaryCards(run, title, phase, headingLevel = 2) {
    const { summary, source: summarySource } = admittedSummarySource(run, phase);
    if (!summary?.available) return "";
    const values = new Map((summary.values || []).map((item) => [item.field, item]));
    const provenance = [];
    const cards = PRIMARY_SUMMARY_FIELDS.map(([field, label]) => {
      const item = field === "opened_operation_count" ? operationMetric(run, phase) : values.get(field);
      if (!item) return "";
      const qualifier = field === "opened_operation_count"
        ? (item.status === "available" ? "Una por apertura de posición; los cierres parciales no suman." : item.reason)
        : field === "return_to_max_drawdown" && item.status === "available"
          ? "Beneficio neto / DD monetario máximo del balance; no anualizado."
          : summaryQualifier(item);
      const display = field === "opened_operation_count" ? openingDisplay(item) : summaryDisplay(item);
      // An undocumented opening count has no published source; a summary item always has its container's.
      const origin = field === "opened_operation_count" ? (item.status === "available" ? "openings" : null) : summarySource;
      const unit = summaryUnitLabel(item);
      provenance.push(`<li data-summary-provenance-field="${escape(field)}">${escape(label)}${unit ? ` · <span class="summary-unit">Unidad: ${unit}</span>` : ""}${origin ? ` · <span class="summary-source" data-source="${origin}">Fuente: ${SUMMARY_SOURCE_LABELS[origin]}</span>` : ""}</li>`);
      if (field === "opened_operation_count") {
        const documented = runMetricsProvenance(run, phase);
        provenance.push(`<li data-summary-provenance-field="documented_operation_count">Operaciones documentadas${documented.source ? ` · <span class="summary-source" data-source="${escape(documented.source)}">Fuente: ${escape(documented.label)}</span>` : ""}</li>`);
      }
      return `<div class="summary-card tone-${summaryTone(item)}" data-summary-field="${escape(field)}"><dt>${escape(label)}</dt><dd><span>${display}</span><small>${escape(qualifier)}</small></dd></div>${field === "opened_operation_count" ? documentedOperationTile(run, phase, "summary-card tone-neutral documented-operations", false) : ""}`;
    }).filter(Boolean).join("");
    return cards ? `<section class="primary-summary" aria-label="Resumen principal · ${escape(title)}"><div class="snapshot-head"><h${headingLevel}>Resumen principal · ${escape(title)}</h${headingLevel}></div><dl class="summary-cards">${cards}</dl><details class="summary-provenance"><summary>Procedencia de las cifras</summary><ul>${provenance.join("")}</ul></details></section>` : "";
  }

  function summaryTablesHtml(run, phase, host) {
    const summary = admittedSummary(run, phase);
    if (!summary?.available) return "";
    const values = new Map((summary.values || []).map((item) => [item.field, item]));
    const groups = admittedGroups(run, phase);
    const metrics = new Map(groups.flatMap((group) => group.metrics || []).map((metric) => [metric.identifier, supportingMetric(metric)]));
    const tables = SUMMARY_TABLE_GROUPS.map(([key, label, fields]) => {
      // Native groups use bare identifiers; documented historical groups prefix their key.
      // Choose one evidenced source spelling per field, retaining its original identity and status.
      const rows = fields.map((field) => (Array.isArray(field) ? field : [field])
        .map((identifier) => metrics.get(identifier) || values.get(identifier)).find(Boolean))
        .filter(Boolean);
      if (!rows.length) return "";
      const counts = new Map();
      rows.forEach((item) => { const qualifier = summaryQualifier(item); counts.set(qualifier, (counts.get(qualifier) || 0) + 1); });
      const shared = [...counts].filter(([qualifier, count]) => qualifier && count > 1).map(([qualifier]) => qualifier);
      return `<section class="summary-table-group" data-summary-group="${key}" role="region" aria-label="${escapeText(`${host} · ${label}: métricas locales`)}" tabindex="0"><h3>${label}</h3>${shared.map((qualifier) => `<p class="summary-group-qualifier">${escape(qualifier)}</p>`).join("")}<table class="data-table"><caption>${label}</caption><thead><tr><th scope="col">Métrica</th><th scope="col" class="num">Valor</th></tr></thead><tbody>${rows.map((item) => summaryRow(item, shared)).join("")}</tbody></table></section>`;
    });
    return `<section class="summary-tables" aria-label="${escapeText(`Detalle resumido de métricas · ${host}`)}">${tables.filter(Boolean).join("")}</section>`;
  }

  function historicalOosContext(run) {
    return `<aside class="historical-oos-notice" role="note"><strong>OOS histórico documentado disponible</strong><span>Es una medición archivada separada; no autentica ni sustituye el OOS final profesional.</span><a href="#historical-oos-panel" data-focus-target="historical-oos-panel">Ver su panel de métricas y curva</a></aside>${historicalRunCard(run)}`;
  }

  function chartStats(run, window, windowNote, balanceNote = "Resultado de balance realizado") {
    return `<div class="chart-stats"><div class="context-block primary"><span class="kicker">Balance al cierre</span><strong>${historicalAmount(run, run.metrics?.final_balance)}</strong><p>${balanceNote}</p></div><div class="context-block"><span class="kicker">Ventana</span><strong>${escape(windowText(window))}</strong><p>${windowNote}</p></div><div class="context-block secondary-evidence"><span class="kicker">Factor de beneficio</span><strong>${number(run.metrics?.profit_factor)}</strong></div></div>`;
  }

  function historicalRunCard(run, phase = "oos") {
    if (!run?.available) return "";
    const window = runWindow(run);
    const isOos = phase === "oos";
    const title = isOos ? "OOS histórico documentado" : "IS histórico documentado";
    const relation = isOos ? "OOS registrado" : "IS seleccionado";
    return `<section id="${isOos ? "historical-oos-panel" : "historical-is-panel"}" tabindex="-1" class="panel historical-run-card" data-historical-role="${isOos ? "final_oos" : "selected_is"}" data-historical-kind="${escapeText(run.kind || "historical_reported")}"><div class="panel-heading"><div><h2>${title}</h2><p>${escape(windowText(window))} · ejecución separada de ${relation}</p></div><span class="chart-unit">${amountUnit(run)}</span></div><p class="selected-context">Este informe conserva su propia curva, ventana y métricas. No sustituye la ejecución registrada ni se combina con ella. Su identidad de bytes no autentica una ejecución; ${escape(currencyContext(run))} · reloj original conservado.</p>${primarySummaryCards(run, title, phase, 3)}<div class="chart-layout">${chartStats(run, window, "Identidad declarada por el informe · reloj original conservado", "Resultado del informe histórico")}<div class="historical-run-chart-host" data-historical-kind="${escapeText(run.kind || "historical_reported")}"></div></div>${summaryTablesHtml(run, phase, title)}${documentedMetricsHtml(run, `Métricas históricas del ${isOos ? "OOS" : "IS"}`)}</section>`;
  }

  function runCard(run, title, summary = null, phase = "is", documentedSibling = null) {
    const snapshotPhase = phase === "oos" ? "final-oos" : "selected-is";
    if (!run?.available) return `<section id="resultado" class="result-view">${phase === "oos" && documentedSibling?.available ? historicalOosContext(documentedSibling) : ""}<section class="panel result-panel"><h2>${escape(title)}</h2><p class="unavailable">${escape(runAvailabilityReason(run))} La evidencia ausente no se sustituye por ceros.</p>${phaseSnapshotHtml(snapshotPhase, run)}${rawDisclosure("Detalle de disponibilidad", run)}</section></section>`;
    const capital = run.capital || {}, context = run.receipt_context || {};
    const window = runWindow(run);
    const separateHistoricalSibling = documentedSibling?.available && run.kind !== documentedSibling.kind;
    const deferRegisteredCurve = separateHistoricalSibling && hasCurve(run) && hasCurve(documentedSibling);
    const registeredCurveLabel = run.authentication?.status === "authenticated"
      ? "Ver curva registrada · ejecución autenticada separada"
      : "Ver curva registrada sin autenticación · ejecución separada";
    return `<section id="resultado" class="result-view">${phase === "oos" && separateHistoricalSibling ? historicalOosContext(documentedSibling) : ""}<p class="selected-context">${escape(runProof(run))} · ${escape(windowText(window))} · ${escape(currencyContext(run))}${!context.available && !run.window && window ? " · fechas de las muestras" : ""}.</p>${primarySummaryCards(run, title, snapshotPhase)}
      ${deferRegisteredCurve ? `<details class="registered-curve-disclosure"><summary>${registeredCurveLabel}</summary>` : ""}<section class="panel chart-panel"><div class="panel-heading"><div><h2>${hasCurve(run) ? "El recorrido del balance" : "Resultado documentado"}</h2><p>${escape(title)} · ${escape(windowText(window))}</p></div><span class="chart-unit">${amountUnit(run)}</span></div>
      ${hasCurve(run) ? `<div class="chart-legend"><span><i class="legend-line ${phase === "oos" ? "oos" : ""}"></i>${escape(title)}</span><span><i class="legend-line capital"></i>${escape(capitalLabel(run, true))}: ${historicalAmount(run, capital.initial)}</span></div><div class="chart-layout">${chartStats(run, window, context.available || run.window ? "Fechas de la ejecución registrada" : "Extremos de las muestras conservadas")}<div class="run-chart-host"></div></div>` : '<p class="unavailable">Hay métricas registradas, pero no muestras de balance vinculadas. No se dibuja una curva estimada.</p>'}
      </section>${deferRegisteredCurve ? "</details>" : ""}${summaryTablesHtml(run, snapshotPhase, title)}${phaseSnapshotHtml(snapshotPhase, run)}${documentedMetricsHtml(run, title)}${parameterDisclosure(run)}${rawDisclosure("Evidencia técnica de la ejecución", run)}</section>${phase === "is" && separateHistoricalSibling ? historicalRunCard(documentedSibling, "is") : ""}</section>`;
  }

  function comparableCurveUnits(left, right) {
    const currency = runCurrency(left);
    const leftClock = left?.balance?.clock || runClock(left);
    const rightClock = right?.balance?.clock || runClock(right);
    // An equal unknown clock token is still not a shared time basis. Only an
    // explicitly evidenced UTC clock is understood by this combined renderer.
    return Boolean(currency && currency === runCurrency(right) &&
      leftClock?.toUpperCase() === "UTC" && rightClock?.toUpperCase() === "UTC");
  }

  function combined(payload, isRun) {
    const runs = [[selectedTitle(isRun), isRun], [runTitle("OOS final", payload.final_oos), payload.final_oos]];
    const curves = runs.filter(([, run]) => hasCurve(run));
    const separate = curves.length === 2 && (!comparableCurveUnits(curves[0][1], curves[1][1]) ||
      curves.every(([, run]) => Number.isFinite(run.capital?.initial)) && curves[0][1].capital.initial !== curves[1][1].capital.initial);
    return `<section id="resultado" class="result-view"><p class="selected-context">Cada ejecución conserva su propio capital, fechas y drawdown. No existe una estadística global de cuenta ni una cuenta continua. Son ejecuciones separadas; esta evidencia no permite afirmar independencia estadística.</p><div class="comparison-cards">${runs.map(([title, run], index) => run?.available ? `<section class="comparison-card"><div><strong>${escape(title)}</strong><span>${escape(windowText(runWindow(run)))}</span></div>${definitionList([["Neto", historicalAmount(run, run.metrics?.total_net_profit)], ["DD máximo", historicalAmount(run, run.metrics?.max_drawdown)], ["Aperturas con evidencia de ciclo", openingDisplay(operationMetric(run, index === 0 ? "selected-is" : "final-oos"))], [capitalLabel(run, true), historicalAmount(run, run.capital?.initial)]], "comparison-metrics", (rowIndex) => rowIndex === 2 ? documentedOperationTile(run, index === 0 ? "selected-is" : "final-oos") : "")}</section>` : `<section class="comparison-card"><strong>${escape(title)}</strong><p class="unavailable">Sin ejecución vinculada disponible.</p></section>`).join("")}</div><section class="panel chart-panel"><div class="panel-heading"><div><h2>${curves.length === 2 ? "Balance IS y OOS" : curves.length === 1 ? "Una curva documentada" : "Sin curvas vinculadas"}</h2><p>${curves.length === 2 ? (separate ? "Capitales, divisas o relojes no comparables: cada panel conserva su escala monetaria y su ventana." : "Curvas separadas sobre el mismo calendario; no forman una cuenta continua.") : curves.length === 1 ? "Solo se muestra la serie disponible; no se reconstruye la fase ausente." : "Se conservan las métricas disponibles; no se fabrica una curva combinada."}</p></div></div>${curves.length ? `<div class="chart-legend">${curves.map(([title, run]) => `<span><i class="legend-line ${run === payload.final_oos ? "oos" : ""}"></i>${escape(title)} · ${escape(amountUnit(run))}</span>`).join("")}${curves.length === 2 && !separate ? '<span><i class="legend-line capital"></i>Línea base de cada prueba</span><span><i class="legend-line reset-mark"></i>Inicio OOS</span>' : ""}</div>` : ""}<div class="combined-chart-host">${separate ? curves.map(([title],i) => `<section class="independent-chart"><h3>${escape(title)}</h3><div class="combined-run-chart-host" data-run-index="${i}"></div></section>`).join("") : ""}${!curves.length ? '<p class="unavailable">No hay muestras vinculadas; no se fabrica una curva combinada.</p>' : ""}</div>${curves.length === 2 && !separate ? '<p class="chart-note">Las líneas base indican la referencia de cada prueba, no una transferencia de capital ni un salto de una cuenta. El marcador vertical identifica el inicio del OOS.</p>' : ""}</section>${comparisonSectionHtml(payload, { left: runs[0][0], right: runs[1][0] })}</section>`;
  }

  function recordedSummary(summary, run) {
    const metrics = summary?.metrics || {};
    return `<section class="panel recorded-summary"><p class="kicker">Resumen final registrado</p><h2>Resultado económico persistido</h2><p>Estos datos provienen de la evaluación final completa. No son evidencia de ejecución autenticada ni sustituyen una curva.</p>${definitionList([["Veredicto", verdictText(summary?.verdict)], ["Finalización", summary?.completion === "complete" ? "Completa" : summary?.completion], ["Integridad", summary?.evidence_integrity === "verified" ? "Verificada" : summary?.evidence_integrity], ["Fecha registrada", humanDate(summary?.recorded_at_utc)], ["Beneficio neto", money(metrics.total_net_profit)], ["Beneficio / DD monetario máx.", number(metrics.return_to_max_drawdown, " ×")], ["DD monetario máximo", money(metrics.max_drawdown)], ["DD del evento de DD monetario máximo (%)", number(metrics.max_drawdown_percent, " %")], ["Factor de beneficio", number(metrics.profit_factor)], ["Aperturas con evidencia de ciclo", openingDisplay(operationMetric(run, "final-oos"))]], "technical-list")}</section>`;
  }

  function phaseCard(phase, title, run) {
    const expectedRole = snapshotExpectedRole(phase);
    const reference = phase === "exploratory-is"
      ? `<a href="#ejecuciones">Métricas iniciales documentadas en esta tarjeta</a>`
      : `<a href="#resultado" data-open-view="${phase === "final-oos" ? "oos" : "is"}">Ver curva y métricas de esta ejecución</a>`;
    if (!run?.available) return `<section class="panel phase-card" data-phase="${escapeText(phase)}" data-expected-snapshot-role="${escapeText(expectedRole ?? "sin rol declarado")}"><span class="kicker">${escape(title)}</span><h3>—</h3><p class="unavailable">La ejecución de esta fase no está disponible. No se sustituyen sus métricas ni su extensión retenida.</p><p class="phase-snapshot-reference">${reference}</p></section>`;
    const initialDetail = phase === "exploratory-is" ? `<details class="initial-run-results"><summary>Ver resultados propios del IS exploratorio</summary>${primarySummaryCards(run, title, phase, 4)}${summaryTablesHtml(run, phase, title)}${snapshotDisclosure(phase, run)}</details>` : "";
    return `<section class="panel phase-card" data-phase="${escapeText(phase)}" data-expected-snapshot-role="${escapeText(expectedRole ?? "sin rol declarado")}"><span class="kicker">${escape(title)}</span><h3>${historicalAmount(run, run.metrics?.total_net_profit)}</h3><p>${escape(windowText(runWindow(run)))}</p>${phaseTradeCount(run, phase)}${phase === "exploratory-is" && hasCurve(run) ? `<div class="phase-mini-chart-host" data-phase="${phase}"></div><p class="mini-caption">${escape(amountUnit(run))}<br>${escape(capitalLabel(run, true))}: ${historicalAmount(run, run.capital?.initial)}</p>` : !hasCurve(run) ? '<p class="unavailable">Métricas disponibles; curva no conservada.</p>' : ''}<p class="muted">${escape(runProof(run))}</p>${initialDetail}<p class="phase-snapshot-reference">${reference}</p></section>`;
  }

  function snapshotDisclosure(phase, run) {
    const html = phaseSnapshotHtml(phase, run);
    if (html.includes('data-snapshot-available="false"')) return html;
    return `<details class="snapshot-disclosure"><summary>Ver métricas completas de ${escapeText(snapshotPhaseHeading(phase))}</summary>${html}</details>`;
  }

  function documentedMetricMeaning(identifier) {
    const token = String(identifier || "").split(".").at(-1);
    const labels = { average_hold_days: "Duración media", median_hold_days: "Duración mediana", largest_loss: "Mayor pérdida", largest_win: "Mayor ganancia", max_loss_streak: "Racha máxima de pérdidas", max_win_streak: "Racha máxima de ganancias", payoff_ratio: "Ratio de payoff", net_win_rate_percent: "Tasa de acierto neta", breakeven_win_rate_percent: "Tasa de equilibrio", confidence_low_percent: "Límite inferior de confianza", confidence_high_percent: "Límite superior de confianza", margin_in_standard_errors: "Margen en errores estándar", margin_percentage_points: "Margen en puntos porcentuales", standard_error_percentage_points: "Error estándar en puntos porcentuales", observed_win_rate_percent: "Tasa de acierto observada", trade_count: "Operaciones registradas", n: "Recuento", net: "Resultado neto", wins: "Ganadoras", commission: "Comisión", spread: "Spread", slippage: "Slippage", crosses_breakeven: "Cruza el punto de equilibrio", measurable: "Medible", normal_approximation_adequate: "Aproximación normal adecuada" };
    return labels[token] || token.replaceAll("_", " ");
  }

  function documentedRecordsHtml(records) {
    if (!records || typeof records !== "object") return "";
    const known = [["trades", "Operaciones documentadas", ["number", "side", "entry_time", "exit_time", "hold_days", "gross", "net", "commission", "swap", "volume", "is_orphan"]], ["histogram", "Distribución de resultados", ["lo", "hi", "n"]]];
    const tables = known.map(([key, title, columns]) => {
      const rows = Array.isArray(records[key]) ? records[key] : [];
      if (!rows.length) return "";
      // Sorting reads the exact stored value (data-sort-value), never the displayed text.
      const exact = (value) => (typeof value === "number" && Number.isFinite(value)) || (typeof value === "string" && value !== "") || typeof value === "boolean";
      const recordCell = (value) => `<td${typeof value === "number" ? ' class="num"' : value == null ? ' class="cell-null"' : ""}${exact(value) ? ` data-sort-value="${escapeText(String(value))}"` : ""}>${escapeText(value == null ? "—" : value)}</td>`;
      return `<details class="historical-records"><summary>${escapeText(title)} · ${rows.length} filas</summary><div class="historical-records-scroll data-table-wrap" role="region" aria-label="${escapeText(title)}: registros históricos" tabindex="0"><table class="data-table" data-sortable><thead><tr>${columns.map((column) => `${sortHead(escapeText(column.replaceAll("_", " ")))}</th>`).join("")}</tr></thead><tbody>${rows.map((row) => `<tr>${columns.map((column) => recordCell(row?.[column])).join("")}</tr>`).join("")}</tbody></table></div></details>`;
    }).join("");
    const breakdownValue = (value) => {
      if (value == null) return "—";
      if (typeof value === "boolean") return value ? "Sí" : "No";
      if (typeof value === "number") return snapshotNumber(value);
      if (typeof value === "string") return escapeText(value);
      if (Array.isArray(value)) return value.length ? `<ul class="historical-breakdown-list">${value.map((item) => `<li>${breakdownValue(item)}</li>`).join("")}</ul>` : "0 filas documentadas";
      return `<dl class="historical-breakdown-nested">${Object.entries(value).map(([label, item]) => `<div><dt>${escapeText(documentedMetricMeaning(label))}</dt><dd>${breakdownValue(item)}</dd></div>`).join("") || "<div><dd>No hay valores documentados</dd></div>"}</dl>`;
    };
    const breakdownRows = (key, value) => {
      const rows = Array.isArray(value) ? value : value && typeof value === "object" ? [value] : [{ value }];
      const objectRows = rows.filter((row) => row && typeof row === "object" && !Array.isArray(row));
      const columns = objectRows.length ? [...new Set(objectRows.flatMap((row) => Object.keys(row)))] : ["value"];
      const body = rows.map((row) => `<tr>${columns.map((column) => { const cell = column === "value" ? row : row?.[column]; return `<td${cell == null ? ' class="cell-null"' : typeof cell === "number" ? ' class="num"' : ""}>${breakdownValue(cell)}</td>`; }).join("")}</tr>`).join("");
      return `<details class="historical-records"><summary>${escapeText(documentedMetricMeaning(key))} · ${rows.length} filas</summary><div class="historical-records-scroll data-table-wrap" role="region" aria-label="${escapeText(documentedMetricMeaning(key))}: desglose histórico" tabindex="0"><table class="historical-breakdown-table data-table"><caption>${escapeText(documentedMetricMeaning(key))}</caption><thead><tr>${columns.map((column) => `<th scope="col" data-breakdown-field="${escapeText(column)}">${escapeText(documentedMetricMeaning(column))}</th>`).join("")}</tr></thead><tbody>${body || `<tr><td colspan="${columns.length}">0 filas documentadas</td></tr>`}</tbody></table></div></details>`;
    };
    const breakdowns = records.breakdowns && typeof records.breakdowns === "object" ? Object.entries(records.breakdowns).map(([key, value]) => breakdownRows(key, value)).join("") : "";
    return tables + breakdowns;
  }

  function documentedMetricsHtml(run, title) {
    const documented = run?.documented_metrics;
    if (!documented?.available) return "";
    const groups = (documented.groups || []).map((group) => {
      const metrics = (group.metrics || []).map((metric) => ({ ...metric, meaning: documentedMetricMeaning(metric.identifier) }));
      if (metrics.length) return snapshotGroup({ ...group, metrics });
      return `<section class="snapshot-panel snapshot-group-empty" data-group="${escapeText(group.key)}"><h5>${escapeText(group.label)} <small>No disponible</small></h5><p class="snapshot-reason">${escapeText(snapshotReasonText(group.reason || (group.key === "costs" ? "no_cost_model_was_declared_for_this_run" : "no_metrics_retained_for_this_group")))}</p></section>`;
    }).join("");
    return `<section class="historical-metrics" data-historical-kind="${escapeText(run.kind || "historical_reported")}"><details class="technical-catalog"><summary>Definición y procedencia · catálogo completo</summary><header class="snapshot-head"><h3>${escapeText(title || run.label || "Resultado histórico documentado")}</h3><p class="snapshot-reason">Valores copiados del informe histórico; identidad de bytes, no autenticación de ejecución. Los costes no documentados permanecen no disponibles.</p></header><h4 class="snapshot-subhead">Resumen técnico de 19 campos</h4>${summarySectionHtml({ summary: documented.summary }, true, run?.capital?.source === "first_recorded_curve_sample")}<h4 class="snapshot-subhead">Grupos documentados</h4><div class="snapshot-groups">${groups}</div>${documentedRecordsHtml(documented.records)}</details></section>`;
  }

  // Monte Carlo names currency only when its own result retained it. A displayed run
  // with the same backtest may reveal a conflict, but cannot fill in a missing unit.
  function monteCarloCurrency(payload, isRun) {
    const row = (payload.journey || []).find((item) => item?.key === "monte_carlo");
    const retained = row ? evidencedAccountCurrency(row.result_json) : null;
    const backtestId = row?.backtest_id;
    const match = Number.isInteger(backtestId) ? [payload.exploratory_is, isRun, payload.final_oos].find((run) => run?.backtest_id === backtestId) : null;
    const displayed = match ? runCurrency(match) : null;
    if (retained && displayed && retained !== displayed) return null;
    return retained || null;
  }

  // Advisory only: expected vs needed final-OOS trades; missing numbers stay unavailable.
  function sampleAdvisory(advisory) {
    if (!advisory || typeof advisory !== "object") return "";
    const count = (value) => typeof value === "number" && Number.isFinite(value)
      ? value.toLocaleString("es-ES", { maximumFractionDigits: 1, useGrouping: "always" }) : "no disponible";
    const status = {
      likely_conclusive: "Probablemente concluyente",
      likely_inconclusive: "Probablemente no concluyente",
      no_in_sample_edge: "Sin ventaja en el in-sample",
      unavailable: "No disponible",
    }[advisory.status] || "No disponible";
    return `<details class="sample-advisory"><summary>Muestra OOS · ${escape(status)} · ${escape(count(advisory.expected_oos_trades))} / ${escape(count(advisory.trades_needed))} operaciones</summary><div class="sample-advisory-popover"><strong>Aviso previo de muestra OOS</strong><p class="sample-advisory-explanation">${escape(advisory.caveat || "")}</p></div></details>`;
  }

  function renderDetail(payload) {
    const detail = byId("detail");
    const selected = selectedRun(payload);
    const isRun = selected?.available ? selected : payload.historical_reported_is?.available ? payload.historical_reported_is : selected;
    const positive = payload.oos_outcome?.positive_inconclusive === true;
    const verdict = positive ? "positive_inconclusive" : payload.verdict;
    const reason = positive ? payload.oos_outcome.reason_es : payload.recorded_reason || payload.verdict_reason || payload.reason;
    detail.hidden = false; byId("catalogue").hidden = true;
    const railRows = [...(payload.journey || [])];
    const resultRows = [
      ['final_oos_m4', 'OOS final', payload.final_oos?.available || payload.historical_reported_oos?.available],
      ['selected_model4_is', 'IS seleccionado', isRun?.available || payload.historical_reported_is?.available],
    ];
    for (const [key, label, available] of resultRows) {
      if (!railRows.some((row) => row.key === key) && (available || key === 'final_oos_m4' && !railRows.some((row) => row.key === 'selected_model4_is'))) {
        railRows.push({ key, label, kind: 'run', evidence: { available: Boolean(available) } });
      }
    }
    const title = strategyTitle(payload.identity);
    disposeEquityChart();
    const mcId = (payload.journey || []).find((row) => row.key === 'monte_carlo')?.backtest_id;
    const mcRuns = [[payload.exploratory_is, 'IS exploratorio'], [isRun, 'IS seleccionado'], [payload.final_oos, 'OOS final']].filter(([run]) => Number.isSafeInteger(mcId) && mcId > 0 && run?.available && run.backtest_id === mcId);
    const mcRunLabel = mcRuns.length === 1 ? mcRuns[0][1] : null;
    disposeCharts(detail);
    detail.innerHTML = `<nav class="breadcrumb" aria-label="Ubicación"><a class="back" href="?${state.query}">← Resultados finales</a><span>${escape(sourceLabel(payload.source))} · ${escape(assetName(payload.identity.symbol))}</span></nav>
      <header class="detail-head"><div><p class="kicker">Informe de estrategia <span class="visually-hidden">· ${escape(sourceLabel(payload.source))}</span></p><h1>${escape(title)}</h1><div class="detail-meta"><span>${escape(payload.identity.symbol)} · ${escape(payload.identity.timeframe)} · Registrada ${escape(humanDate(payload.recorded_summary?.recorded_at_utc || payload.final_oos?.recorded_at_utc))}</span>${sampleAdvisory(payload.oos_sample_advisory)}</div>${reason ? `<p class="verdict-reason"><strong>Motivo registrado</strong> · ${escape(reason)}</p>` : ""}</div><div class="detail-verdict">${badge(verdict).replace('class="badge', 'aria-describedby="verdict-description" class="badge')}<p class="verdict-caption">Evaluación para demo · no es recomendación de inversión</p><span id="verdict-description" class="visually-hidden">Veredicto de la evaluación completa para demo · lectura de evidencia registrada.</span></div></header>
      ${payload.campaign_spec?.OOS_IS_CONTAMINATED ? `<aside class="notice quality-warning" role="note"><strong>OOS previamente explorado</strong><span>La campaña declara que estos datos ya se utilizaron para elegir la configuración. La aprobación registra la finalización del proceso, no valida una ventaja ni un OOS independiente.</span>${rawDisclosure("Advertencia original de la campaña", payload.campaign_spec.OOS_IS_CONTAMINATED)}</aside>` : ""}
      ${recordedStages(railRows)}
      <div class="selector segmented" role="group" aria-label="Seleccionar fase"><button type="button" data-view="oos" aria-pressed="true">${escape(runTitle("OOS final", payload.final_oos))}</button><button type="button" data-view="is" aria-pressed="false">${escape(selectedTitle(isRun))}</button><button type="button" data-view="combined" aria-pressed="false">Vista del período <small>IS + OOS</small></button></div><div id="runview"></div>
      <section id="ejecuciones" class="section"><header class="section-heading"><span>01</span><h2>Ejecuciones documentadas</h2></header><p class="section-intro">Cada curva conserva su ventana y la referencia de balance disponible. No forman una cuenta continua.</p><div class="phase-grid">${phaseCard("exploratory-is", "IS exploratorio M1", payload.exploratory_is)}${phaseCard("selected-is", selectedTitle(isRun), isRun)}${phaseCard("final-oos", runTitle("OOS final", payload.final_oos), payload.final_oos)}</div></section>
      ${strategyPresentation(payload)}${journeyPresentation(payload.journey || [], { optimizationCurrency: monteCarloCurrency(payload, isRun), monteCarloCurrency: monteCarloCurrency(payload, isRun), monteCarloRunLabel: mcRunLabel })}
      <section id="evidencia" class="section"><header class="section-heading"><span>04</span><h2>Evidencia y límites de lectura</h2></header><div class="evidence-grid"><section class="panel"><h3>Identidad y trazabilidad</h3><p>Los identificadores, recibos y métricas originales se conservan sin recortes. La autenticación se informa por ejecución.</p><details><summary>Resumen final registrado</summary>${recordedSummary(payload.recorded_summary, payload.final_oos)}</details>${rawDisclosure("Identidad y valores originales", { identity: payload.identity, source: payload.source, campaign_id: payload.campaign_id, recorded_summary: payload.recorded_summary })}${rawDisclosure("Evidencia técnica completa del informe", payload)}</section><section class="panel"><h3>Ausencia explícita, no ceros</h3><ul>${(payload.limitations || ["La evidencia ausente no está disponible y no se reemplaza por cero."]).map((item) => `<li>${escape(knownLimitation(item))}</li>`).join("")}</ul><p>${(payload.limitations || []).some((item) => ["Las muestras de balance son balance realizado, no equity flotante.", "Balance realizado, no equity flotante."].includes(knownLimitation(item))) ? "" : "Balance realizado, no equity flotante. "}Son ejecuciones separadas; esta evidencia no permite afirmar independencia estadística. No se calculan métricas globales.</p></section></div></section>`;
    const phaseRuns = { "exploratory-is": payload.exploratory_is, "selected-is": { ...isRun, label: selectedTitle(isRun) }, "final-oos": { ...payload.final_oos, verdict: payload.verdict } };
    bindHeatmapNavigation(detail);
    bindSortableTables(detail);
    bindOptimizationGrid(detail);
    const rail = detail.querySelector('.stage-rail');
    const layout = document.createElement('div'); layout.className = 'stage-layout';
    const main = document.createElement('div'); main.className = 'stage-main';
    const railContainer = document.createElement('div'); railContainer.className = 'stage-rail-container';
    rail.before(layout); layout.append(railContainer, main); railContainer.append(rail);
    railContainer.insertAdjacentHTML('beforeend', '<button type="button" class="rail-scroll-arrow rail-previous" data-rail-previous aria-label="Desplazar etapas a la izquierda">←</button><button type="button" class="rail-scroll-arrow rail-next" data-rail-next aria-label="Desplazar etapas a la derecha">→</button>');
    const previous = railContainer.querySelector('[data-rail-previous]'), next = railContainer.querySelector('[data-rail-next]');
    const updateRail = () => {
      const remaining = Math.max(0, rail.scrollWidth - rail.clientWidth);
      railContainer.dataset.railOverflow = String(remaining > 1);
      previous.disabled = rail.scrollLeft <= 1;
      next.disabled = rail.scrollLeft >= remaining - 1;
      railContainer.dataset.railStart = String(!previous.disabled);
      railContainer.dataset.railEnd = String(!next.disabled);
    };
    previous.onclick = () => rail.scrollBy?.({ left: -rail.clientWidth * .75, behavior: window.matchMedia?.("(prefers-reduced-motion: reduce)")?.matches ? 'auto' : 'smooth' });
    next.onclick = () => rail.scrollBy?.({ left: rail.clientWidth * .75, behavior: window.matchMedia?.("(prefers-reduced-motion: reduce)")?.matches ? 'auto' : 'smooth' });
    rail.addEventListener('scroll', updateRail, { passive: true });
    if (typeof ResizeObserver !== 'undefined') {
      const observer = new ResizeObserver(() => { if (!rail.isConnected) { observer.disconnect(); return; } updateRail(); });
      observer.observe(rail);
    }
    updateRail();
    const selector = detail.querySelector('.selector');
    const runview = byId('runview');
    const resultPanel = document.createElement('div'); resultPanel.id = 'stage-result'; resultPanel.setAttribute('role', 'tabpanel');
    main.append(resultPanel); resultPanel.append(selector, runview);
    const resultEmpty = document.createElement('section'); resultEmpty.className = 'panel stage-empty'; resultEmpty.hidden = true; resultPanel.append(resultEmpty);
    const executions = byId('ejecuciones');
    const journey = byId('recorrido');
    const stagePanels = new Map();
    const makePanel = (key, node) => {
      const panel = document.createElement('div'); panel.id = `stage-panel-${key}`; panel.setAttribute('role', 'tabpanel'); panel.hidden = true;
      if (node) panel.append(node);
      main.append(panel); stagePanels.set(key, panel); return panel;
    };
    const equityPanel = makePanel('equity', null);
    equityPanel.innerHTML = '<div class="equity-chart-host"></div>';
    const breakdownsPanel = makePanel('breakdowns', null);
    breakdownsPanel.innerHTML = '<h2>Análisis de resultados</h2><div class="breakdowns-host"></div>';
    const tradesPanel = makePanel('trades', null);
    tradesPanel.innerHTML = '<h2>Operaciones</h2><div class="trades-table-host"></div>';
    const summaryPanel = makePanel('summary', null);
    const summaryViews = [['is', 'IS revalidado'], ['oos', 'OOS final'], ['comparativo', 'Comparativo'], ['sensitivity', 'Sensibilidad'], ['monte_carlo', 'Monte Carlo']];
    summaryPanel.innerHTML = `<h2>Resumen de resultados</h2><div class="segmented summary-selector" role="tablist" aria-label="Vista del resumen">${summaryViews.map(([key, label]) => `<button type="button" role="tab" id="summary-tab-${key}" data-summary-view="${key}" aria-controls="summary-view-${key}" aria-selected="${key === 'oos'}" tabindex="${key === 'oos' ? '0' : '-1'}">${label}</button>`).join('')}</div><div class="summary-content">${summaryViews.slice(0, 3).map(([key]) => `<div id="summary-view-${key}" role="tabpanel" aria-labelledby="summary-tab-${key}" hidden></div>`).join('')}</div>${summaryViews.slice(3).map(([key]) => `<div id="summary-view-${key}" role="tabpanel" aria-labelledby="summary-tab-${key}" data-edge-summary="${key}" hidden>No disponible: falta la identidad de la referencia.</div>`).join('')}`;
    const summaryRun = (run, phase) => {
      const window = run?.receipt_context?.available ? run.receipt_context.effective_window : run?.window;
      return { ...run, summaryData: admittedSummary(run, phase), summaryGroups: admittedGroups(run, phase),
        summaryWindow: window?.from_utc && window?.to_utc ? windowText(window) : null,
        summaryLabel: run?.available ? (phase === 'selected-is' ? selectedTitle(run) : run.kind === 'historical_reported_oos' ? 'OOS histórico documentado' : runTitle('OOS final', run)) : null };
    };
    const oosRun = payload.final_oos?.available ? payload.final_oos : payload.historical_reported_oos?.available ? payload.historical_reported_oos : payload.final_oos;
    const summaryIs = summaryRun(isRun, 'selected-is'), summaryOos = summaryRun(oosRun, 'final-oos');
    summaryPanel.querySelector('[data-summary-view="is"]').textContent = summaryIs.summaryLabel || 'IS';
    summaryPanel.querySelector('[data-summary-view="oos"]').textContent = summaryOos.summaryLabel || 'OOS';
    const summaryTabs = [...summaryPanel.querySelectorAll('[data-summary-view]')];
    const showSummary = (view) => {
      const edgeView = ['sensitivity', 'monte_carlo'].includes(view);
      summaryPanel.querySelector('.summary-content').hidden = edgeView;
      for (const button of summaryTabs) {
        const selected = button.dataset.summaryView === view;
        button.setAttribute('aria-selected', String(selected));
        button.tabIndex = selected ? 0 : -1;
        const panel = summaryPanel.querySelector(`#${button.getAttribute('aria-controls')}`);
        panel.hidden = !selected;
        if (!['sensitivity', 'monte_carlo'].includes(button.dataset.summaryView)) {
          panel.innerHTML = selected ? renderSummary(summaryIs, summaryOos, view) : '';
        }
      }
    };
    summaryTabs.forEach((button, index) => {
      button.onclick = () => showSummary(button.dataset.summaryView);
      button.onkeydown = (event) => {
        let next;
        if (event.key === 'ArrowRight') next = (index + 1) % summaryTabs.length;
        else if (event.key === 'ArrowLeft') next = (index + summaryTabs.length - 1) % summaryTabs.length;
        else if (event.key === 'Home') next = 0;
        else if (event.key === 'End') next = summaryTabs.length - 1;
        else return;
        event.preventDefault();
        summaryTabs[next].focus();
        showSummary(summaryTabs[next].dataset.summaryView);
      };
    });
    showSummary('oos');
    makePanel('exploratory_is_m1', executions);
    main.append(journey);
    const entries = new Map([...journey.querySelectorAll('[data-journey-key]')].map((node) => [node.dataset.journeyKey, node]));
    journey.querySelector('.stage-coverage')?.remove();
    const journeyBody = journey.querySelector('.journey');
    for (const row of payload.journey || []) {
      if (['exploratory_is_m1', 'selected_model4_is', 'final_oos_m4'].includes(row.key)) continue;
      const panel = makePanel(row.key, null); journeyBody.append(panel);
      const node = entries.get(row.key);
      const absent = row.available !== true && !row.attempts?.length && !(row.kind === 'optimization' && Object.hasOwn(row, 'screening'));
      if (!node) { const label = [...rail.querySelectorAll('[data-stage-key]')].find((tab) => tab.dataset.stageKey === row.key)?.querySelector('strong')?.textContent || row.label; panel.innerHTML = `<section class="panel stage-empty"><h2>${escape(label)}</h2><p>${row.absence_context === 'stopped_after_oos_rejection' ? 'No alcanzada' : 'Sin registro disponible'}</p></section>`; }
      else { if (!node.querySelector('h2, h3')) { const heading = document.createElement('h2'); heading.textContent = row.label; panel.append(heading); const oldHeading = node.querySelector('h4'); if (oldHeading) { const subheading = document.createElement('h3'); subheading.textContent = oldHeading.textContent; oldHeading.replaceWith(subheading); } } if (absent) { node.classList.add('panel', 'stage-empty'); const status = document.createElement('p'); status.textContent = row.absence_context === 'stopped_after_oos_rejection' ? 'No alcanzada' : 'Sin registro disponible'; node.prepend(status); } panel.append(node); }
    }
    const exploratoryRow = (payload.journey || []).find((row) => row.key === 'exploratory_is_m1');
    if (exploratoryRow && exploratoryRow.evidence?.available !== true) {
      executions.hidden = true;
      stagePanels.get('exploratory_is_m1').insertAdjacentHTML('beforeend', `<section class="panel stage-empty"><h2>${escape(exploratoryRow.label)}</h2><p>${exploratoryRow.absence_context === 'stopped_after_oos_rejection' ? 'No alcanzada' : 'Sin registro disponible'}</p></section>`);
    }
    makePanel('como-opera', byId('como-opera'));
    makePanel('evidencia', byId('evidencia'));
    const tabs = [...rail.querySelectorAll('[role="tab"]')];
    const position = document.createElement('span'); position.className = 'stage-position'; position.setAttribute('aria-hidden', 'true'); rail.before(position);
    const resultKeys = ['final_oos_m4', 'selected_model4_is'];
    const displayable = {
      final_oos_m4: Boolean(payload.final_oos?.available || payload.historical_reported_oos?.available),
      selected_model4_is: Boolean(isRun?.available || payload.historical_reported_is?.available),
    };
    for (const [view, key] of [['oos', 'final_oos_m4'], ['is', 'selected_model4_is']]) {
      const button = selector.querySelector(`[data-view="${view}"]`);
      if (!displayable[key] && tabs.some((tab) => tab.dataset.stageKey === key)) {
        button.disabled = true;
        const tab = tabs.find((item) => item.dataset.stageKey === key);
        button.textContent = `${tab.querySelector('strong')?.textContent || button.textContent} · ${tab.querySelector('small')?.textContent || 'Sin registro disponible'}`;
      }
    }
    const panelFor = (key) => resultKeys.includes(key) ? resultPanel : stagePanels.get(key);
    tabs.forEach((tab, index) => { tab.id = `stage-tab-${index}`; tab.setAttribute('aria-controls', panelFor(tab.dataset.stageKey)?.id || resultPanel.id); });
    let activeKey = null;
    let currentView = 'oos';
    const show = (view) => {
      currentView = view;
      const selectedRun = view === "is" ? { ...isRun, label: selectedTitle(isRun) } : { ...payload.final_oos, verdict: payload.verdict };
      detail.querySelectorAll("[data-view]").forEach((button) => button.setAttribute("aria-pressed", String(button.dataset.view === view)));
      disposeCharts(byId("runview"));
      byId("runview").innerHTML = view === "combined" ? combined(payload, isRun) : runCard(selectedRun, view === "is" ? selectedTitle(selectedRun) : runTitle("OOS final", selectedRun), view === "oos" ? payload.recorded_summary : null, view, view === "oos" ? payload.historical_reported_oos : payload.historical_reported_is);
      if (view === "combined") {
        const host = detail.querySelector(".combined-chart-host");
        if (host.querySelector(".combined-run-chart-host")) host.querySelectorAll(".combined-run-chart-host").forEach((part) => { const run = part.dataset.runIndex === "0" ? { ...isRun, label: selectedTitle(isRun) } : { ...payload.final_oos, label: runTitle("OOS final", payload.final_oos), verdict: payload.verdict }; renderRunChart(part, run, chartOptions(run, { phase: part.dataset.runIndex === "0" ? "is" : "oos" })); });
        else if (hasCurve(isRun) && hasCurve(payload.final_oos)) renderCombinedChart(host, { ...isRun, label: selectedTitle(isRun) }, { ...payload.final_oos, label: runTitle("OOS final", payload.final_oos) }, chartOptions(isRun));
        else if (hasCurve(isRun) || hasCurve(payload.final_oos)) { const run = hasCurve(isRun) ? { ...isRun, label: selectedTitle(isRun) } : { ...payload.final_oos, label: runTitle("OOS final", payload.final_oos), verdict: payload.verdict }; renderRunChart(host, run, chartOptions(run, { phase: hasCurve(isRun) ? "is" : "oos" })); }
      }
      else {
        const registeredDisclosure = detail.querySelector("#runview .registered-curve-disclosure");
        if (registeredDisclosure) {
          registeredDisclosure.addEventListener("toggle", () => {
            if (resultPanel.hidden || !registeredDisclosure.open || registeredDisclosure.dataset.rendered === "true") return;
            renderRunChart(registeredDisclosure.querySelector(".run-chart-host"), selectedRun, chartOptions(selectedRun, { phase: view }));
            registeredDisclosure.dataset.rendered = "true";
          });
        } else renderRunChart(detail.querySelector(".run-chart-host"), selectedRun, chartOptions(selectedRun, { phase: view }));
        detail.querySelectorAll(".historical-run-chart-host").forEach((historicalHost) => {
          const historicalRun = historicalHost.dataset.historicalKind === "historical_reported_is"
            ? payload.historical_reported_is : payload.historical_reported_oos;
          renderRunChart(historicalHost, historicalRun, chartOptions(historicalRun, { phase: historicalRun?.kind === "historical_reported_is" ? "is" : "oos" }));
        });
      }
    };
    const select = (key, { focus = false, update = false, replace = false, scroll = false, view = null } = {}) => {
      const tab = tabs.find((item) => item.dataset.stageKey === key);
      if (!tab) return;
      const panel = panelFor(key);
      if (!panel) return;
      if (activeKey !== key) {
        if (activeKey === 'exploratory_is_m1') { disposeCharts(executions); executions.querySelectorAll('.phase-mini-chart-host').forEach((host) => { host.innerHTML = ''; }); }
        if (resultKeys.includes(activeKey)) disposeCharts(runview);
      }
      [resultPanel, ...stagePanels.values()].forEach((item) => { item.hidden = item !== panel; });
      journey.hidden = !journey.contains(panel);
      tabs.forEach((item) => { const selected = item === tab; item.setAttribute('aria-selected', String(selected)); item.tabIndex = selected ? 0 : -1; });
      panel.setAttribute('aria-labelledby', tab.id);
      const changed = activeKey !== key;
      activeKey = key;
      if (key === 'equity' && !equityChart) equityChart = mountEquityChart(equityPanel.querySelector('.equity-chart-host'), payload, { chartLib: lightweightCharts });
      if (key === 'breakdowns' && !breakdowns) breakdowns = mountBreakdowns(breakdownsPanel.querySelector('.breakdowns-host'), payload);
      if (key === 'trades' && !trades) trades = mountTradesTable(tradesPanel.querySelector('.trades-table-host'), payload);
      if (resultKeys.includes(key)) {
        const row = (payload.journey || []).find((item) => item.key === key);
        const absent = !displayable[key] && view !== 'combined';
        runview.hidden = Boolean(absent); resultEmpty.hidden = !absent;
        if (absent) { currentView = null; detail.querySelectorAll('[data-view]').forEach((button) => button.setAttribute('aria-pressed', 'false')); disposeCharts(runview); resultEmpty.innerHTML = `<h2>${escape(tab.querySelector('strong')?.textContent || row?.label)}</h2><p>${row?.absence_context === 'stopped_after_oos_rejection' ? 'No alcanzada' : 'Sin registro disponible'}</p>`; }
        else show(view || (key === 'selected_model4_is' ? 'is' : 'oos'));
      }
      else if (key === 'exploratory_is_m1' && changed && !executions.hidden) executions.querySelectorAll('.phase-mini-chart-host').forEach((host) => { const run = phaseRuns[host.dataset.phase]; renderMiniChart(host, run, chartOptions(run, { phase: 'is' })); });
      if (update && (changed || replace)) {
        const query = new URLSearchParams(location.search);
        const legacy = routeFromUrl(location.href).detailId;
        if (legacy && !query.has('candidate')) query.set('candidate', legacy);
        history[replace ? 'replaceState' : 'pushState'](null, '', `${location.pathname}${query.size ? `?${query}` : ''}#${key === 'como-opera' || key === 'evidencia' ? key : `etapa-${key}`}`);
      }
      const narrow = Boolean(window.matchMedia?.('(max-width: 900px)').matches);
      rail.querySelector('[role="tablist"]').setAttribute('aria-orientation', narrow ? 'horizontal' : 'vertical');
      position.textContent = `Etapa ${tabs.indexOf(tab) + 1} de ${tabs.length} · ${tab.querySelector('strong')?.textContent || ''}`;
      if (narrow) tab.scrollIntoView?.({ inline: 'center', block: 'nearest' });
      updateRail();
      if (focus) tab.focus();
      if (scroll) { const rect = main.getBoundingClientRect(); const offset = narrow ? railContainer.getBoundingClientRect().height : 0; if (narrow) main.style.scrollMarginTop = `${offset}px`; else main.style.removeProperty('scroll-margin-top'); if (rect.top < offset || rect.top >= window.innerHeight) main.scrollIntoView({ block: 'start' }); }
    };
    const keyFromHash = () => {
      const hash = decodeURIComponent(location.hash.slice(1));
      const fallback = 'summary';
      let key = fallback;
      if (hash.startsWith('etapa-') && new URLSearchParams(location.search).has('candidate')) key = hash.slice(6);
      else if (hash === 'resultado') key = 'final_oos_m4';
      else if (hash === 'ejecuciones') key = 'exploratory_is_m1';
      else if (hash === 'recorrido') key = (payload.journey || []).find((row) => row.kind !== 'run')?.key;
      else if (hash === 'como-opera' || hash === 'evidencia') key = hash;
      return tabs.some((tab) => tab.dataset.stageKey === key) ? key : fallback;
    };
    selectDetailHash = () => { const key = keyFromHash(); select(key, { view: key === activeKey && currentView === 'combined' ? 'combined' : null }); };
    tabs.forEach((tab, index) => {
      tab.onclick = () => select(tab.dataset.stageKey, { update: true, scroll: true });
      tab.onkeydown = (event) => {
        let next = null;
        if (event.key === 'ArrowDown' || event.key === 'ArrowRight') next = (index + 1) % tabs.length;
        if (event.key === 'ArrowUp' || event.key === 'ArrowLeft') next = (index + tabs.length - 1) % tabs.length;
        if (event.key === 'Home') next = 0;
        if (event.key === 'End') next = tabs.length - 1;
        if (next !== null) { event.preventDefault(); select(tabs[next].dataset.stageKey, { focus: true, update: true, replace: true, scroll: true }); }
      };
    });
    detail.querySelectorAll("[data-view]").forEach((button) => { button.onclick = () => {
      const view = button.dataset.view;
      const key = view === 'oos' ? 'final_oos_m4' : view === 'is' ? 'selected_model4_is' : activeKey;
      if (tabs.some((tab) => tab.dataset.stageKey === key)) select(key, { update: view !== 'combined', replace: true, view }); else { runview.hidden = false; resultEmpty.hidden = true; show(view); }
    }; });
    detail.querySelectorAll("[data-open-view]").forEach((link) => { link.onclick = (event) => { event.preventDefault(); select(link.dataset.openView === 'is' ? 'selected_model4_is' : 'final_oos_m4', { update: true, scroll: true }); }; });
    detail.onclick = (event) => {
      const link = event.target && typeof event.target.closest === "function" ? event.target.closest("[data-focus-target]") : null;
      if (!link || !detail.contains(link)) return;
      const target = byId(link.dataset.focusTarget);
      if (!target) return;
      event.preventDefault();
      target.focus({ preventScroll: true });
      target.scrollIntoView({ behavior: window.matchMedia?.("(prefers-reduced-motion: reduce)")?.matches ? "auto" : "smooth", block: "start" });
    };
    selectDetailHash();
    if (!activeKey) { journey.hidden = true; show(currentView); }
  }

  function showRoute() {
    const route = routeFromUrl(location.href);
    state.query = route.query;
    const candidateId = route.candidateId || route.detailId;
    const detailRoute = candidateId && route.sourceId ? `${route.sourceId}\u0000${candidateId}` : null;
    // Entry ownership, BEFORE any cached or no-candidate return: the route requested
    // before this one is abandoned here, so a request still in flight for it can
    // neither settle a surface nor clear the wait its successor owns. The requested
    // detail generation is captured once and used by that route's own handlers.
    catalogueGeneration += 1;
    const generation = (detailGeneration += 1);
    hideRetry();
    if (!candidateId) {
      disposeEquityChart();
      requestedRoute = { view: "catalogue", detailRoute: null };
      state.visibleDetailRoute = null;
      setBusy("detail", false);
      byId("detail").hidden = true;
      byId("catalogue").hidden = false;
      loadCatalogue();
      return;
    }
    requestedRoute = { view: "detail", detailRoute };
    if (detailRoute && detailRoute === state.visibleDetailRoute && !byId("detail").hidden) {
      selectDetailHash?.();
      // The requested detail is the one already on screen: its content is RETAINED,
      // and only the abandoned wait of the route we came from is cleared.
      setBusy("detail", false);
      announce("");
      return;
    }
    setBusy("detail", true); announce(WAITING_DETAIL);
    api(null, new URLSearchParams(), candidateId, route.sourceId).then((payload) => {
      if (generation !== detailGeneration) return;
      state.visibleDetailRoute = detailRoute;
      setBusy("detail", false);
      renderDetail(payload);
      if (payload.source?.id && payload.candidate_id) mountEdgeReference(byId("detail"), `${requestPath(location.pathname, new URLSearchParams(), payload.candidate_id, payload.source.id)}/edge-reference`);
      // The detail is the active view now, so the wait is cleared; the catalogue's
      // own count is not left standing where the detail's state belongs.
      announce("");
    }).catch(() => { const detail = byId("detail"); if (generation !== detailGeneration) return; state.visibleDetailRoute = null; selectDetailHash = null; detail.hidden = false; byId("catalogue").hidden = true; setBusy("detail", false); disposeEquityChart(); disposeCharts(detail); announce("No fue posible cargar este informe; la evaluación solicitada no está disponible."); showRetry(showRoute); detail.innerHTML = "<header class=\"detail-head\"><div><p class=\"kicker\">Informe de estrategia</p><h1>Resultado final no disponible</h1></div></header><p class=\"unavailable\">La evaluación solicitada no está disponible.</p>"; });
  }

  byId("filters").addEventListener("submit", (event) => { event.preventDefault(); state.query = catalogueQuery(new FormData(event.currentTarget)); state.items = []; updateUrl(); showRoute(); });
  byId("filters").addEventListener("reset", () => setTimeout(() => { state.query = new URLSearchParams(); state.items = []; updateUrl(); showRoute(); }));
  byId("more").onclick = () => loadCatalogue(true);
  document.addEventListener("keydown", (event) => { if (escapeState(event.key).hidden) document.querySelectorAll(".chart-tooltip").forEach((node) => { node.hidden = true; }); });
  window.addEventListener("pagehide", disposeEquityChart);
  window.addEventListener("pageshow", (event) => { if (event.persisted && !byId('detail').hidden) selectDetailHash?.(); });
  window.addEventListener("popstate", showRoute);
  window.addEventListener("hashchange", () => { if (!byId('detail').hidden) selectDetailHash?.(); });
  showRoute();
})();
