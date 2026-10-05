import { sourceLabel, strategyTitle, assetName, rawDisclosure, parameterDisclosure, journeyPresentation, strategyPresentation } from "./presentation.mjs";
import { renderCombinedChart, renderMiniChart, renderRunChart } from "./charts.mjs";
import { bindCardNavigation, renderCatalogueCharts } from "./catalogue.mjs";
import { formatSpanishDate, formatSpanishNumber } from "./format.mjs";
import { catalogueQuery, escapeState, facets, mergePage, requestPath, routeFromUrl } from "./helpers.mjs";
import { comparisonGroups, comparisonSummary, snapshotMetric, windowOverlap } from "./comparability.mjs";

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
  return typeof value === "number" && Number.isFinite(value) ? formatSpanishNumber(value) : "—";
}

// A value is shown as a MEASUREMENT only when its own status says it was measured.
// An unavailable row that still carries a number (a legacy payload whose reused
// integrity list was copied with its filler zeros, for instance) is shown as "—"
// with its reason, so a refusal can never read as a measured zero. This is the
// difference the whole extension exists to keep: a real zero is a result and stays
// a zero.
function snapshotMeasured(value, status) {
  return status === "available" ? snapshotNumber(value) : "—";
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

function summaryFieldRow(item) {
  const available = item.status === "available";
  const currency = item.currency ? ` ${escapeText(item.currency)}` : "";
  return `<div class="snapshot-summary-row" data-field="${escapeText(item.field)}"><dt>${escapeText(summaryFieldLabel(item.field))}<small class="snapshot-id">${escapeText(item.field)}</small></dt><dd><span class="snapshot-summary-value">${snapshotMeasured(item.value, item.status)}${currency}</span> <small class="snapshot-unit">${escapeText(snapshotUnitLabel(item.unit))}</small><span class="snapshot-badge${available ? " available" : ""}">${escapeText(snapshotStatusLabel(item.status))}</span><small class="snapshot-id">${escapeText(item.basis)} · ${escapeText(item.population)}${populationNote(item.population)}</small><small class="snapshot-reason">${escapeText(item.reason)}</small></dd></div>`;
}

function summaryTimeRow(item) {
  const available = item.status === "available";
  return `<div class="snapshot-summary-row" data-field="${escapeText(item.field)}"><dt>${escapeText(summaryFieldLabel(item.field))}<small class="snapshot-id">${escapeText(item.field)}</small></dt><dd><span class="snapshot-summary-value">${available ? escapeText(item.value) : "—"}</span><span class="snapshot-badge${available ? " available" : ""}">${escapeText(snapshotStatusLabel(item.status))}</span><small class="snapshot-id">reloj: ${escapeText(item.clock || "sin reloj evidenciado")}</small><small class="snapshot-reason">${escapeText(item.reason)}</small></dd></div>`;
}

/**
 * The persisted 19-field summary, or an explicit note when this extension
 * version predates it. Rendered as its own section: the grouped metrics below
 * carry the same quantities under their own population basis, and this section
 * exists so every field of the table the program already computes has a visible
 * place, including the four timestamps.
 */
export function summarySectionHtml(snapshot) {
  const summary = snapshot?.summary;
  if (!summary || !summary.available) {
    return `<section class="snapshot-summary" data-summary-available="false"><p class="snapshot-reason">Resumen de 19 campos no disponible: ${escapeText(summary?.unavailable_reason || "la extensión no conserva el resumen")}</p></section>`;
  }
  const context = summary.time_context || {};
  const windowText = context.window_from && context.window_to
    ? `${escapeText(context.window_from)} → ${escapeText(context.window_to)}`
    : `Sin ventana medida declarada (${escapeText(context.window_reason || "motivo no disponible")})`;
  return `<section class="snapshot-summary" data-summary-available="true"><dl class="snapshot-summary-values">${summary.values.map(summaryFieldRow).join("")}</dl><h6 class="snapshot-subhead">Ventanas temporales del informe</h6><dl class="snapshot-summary-times">${summary.timestamps.map(summaryTimeRow).join("")}</dl><dl class="snapshot-time-context"><div><dt>Reloj de las marcas temporales</dt><dd>${escapeText(context.clock || "sin reloj evidenciado")}<small class="snapshot-reason">${escapeText(context.clock_reason || "motivo no disponible")}</small></dd></div><div><dt>Ventana medida de esta ejecución</dt><dd>${windowText}<small class="snapshot-status">${escapeText(snapshotStatusLabel(context.window_status))}</small><small class="snapshot-id">${escapeText(context.window_reason || "motivo no disponible")}</small></dd></div></dl><p class="snapshot-reason">El inicio de la serie de balance es el depósito inicial y no la primera operación; ambas marcas se conservan separadas y sin convertir a UTC.</p></section>`;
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
  const reason = `<small class="snapshot-reason">${escapeText(fact?.reason || "motivo no declarado en el contexto retenido")}</small>`;
  const status = fact?.status ? `<small class="snapshot-status">${escapeText(snapshotStatusLabel(fact.status))}</small>` : "";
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
  return `<div class="snapshot-metric" data-metric="${escapeText(metric.identifier)}"><div class="snapshot-metric-head"><span class="snapshot-metric-meaning">${escapeText(metric.meaning)}</span><span class="snapshot-metric-value">${snapshotMeasured(metric.value, metric.status)}${currency}<small class="snapshot-unit">${escapeText(snapshotUnitLabel(metric.unit))}</small></span></div><p class="snapshot-metric-meta"><span class="snapshot-badge${available ? " available" : ""}">${escapeText(snapshotStatusLabel(metric.status))}</span><small class="snapshot-id">${escapeText(metric.identifier)}</small><small class="snapshot-id">${escapeText(metric.source)} · ${escapeText(metric.basis)} · ${escapeText(metric.formula_version)} · ${escapeText(metric.count_basis)}${populationNote(metric.count_basis)}</small>${reason}${sample}</p></div>`;
}

function snapshotGroup(group) {
  return `<section class="snapshot-group" data-group="${escapeText(group.key)}"><h5>${escapeText(group.label)}</h5><div class="snapshot-metrics">${group.metrics.map(snapshotMetricEntry).join("")}</div></section>`;
}

function snapshotPanel(panel) {
  const rows = panel.rows.map((row) => `<li data-row="${escapeText(row.key)}"><strong>${escapeText(row.label)}</strong> ${row.measures.map((measure) => `<span class="snapshot-measure">${escapeText(measure.name)}: ${snapshotMeasured(measure.value, measure.status)}${measure.status === "available" ? "" : ` (${escapeText(snapshotStatusLabel(measure.status))})`}</span>`).join(" ")}</li>`).join("");
  const flags = panel.flags.map((flag) => `<li data-flag="${escapeText(flag.identifier)}">${escapeText(flag.meaning)}: <strong>${flag.value == null ? "—" : flag.value ? "Sí" : "No"}</strong> <small class="snapshot-reason">${escapeText(flag.reason)}</small></li>`).join("");
  const list = panel.rows.length ? `<ul class="snapshot-rows">${rows}</ul>` : "";
  const flagList = panel.flags.length ? `<ul class="snapshot-flags">${flags}</ul>` : "";
  return `<section class="snapshot-panel" data-panel="${escapeText(panel.key)}"><h5>${escapeText(panel.label)} <small>${escapeText(snapshotStatusLabel(panel.status))}</small></h5><p class="snapshot-reason">${escapeText(panel.reason)}</p>${list}${flagList}</section>`;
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
function initialCapitalFact(run, context) {
  const capital = run?.capital;
  // The amount must be the run's OWN persisted number, and an explicit refusal is
  // authoritative even when a filler value was copied beside it.
  const amount = typeof capital?.initial === "number" && Number.isFinite(capital.initial) && capital.available !== false
    ? formatSpanishNumber(capital.initial)
    : null;
  if (amount === null) {
    return { value: null, status: "unavailable", reason: capital?.unavailable_reason || "persisted_initial_capital_is_unavailable" };
  }
  // The currency is only named when the retained context evidences it; the amount is
  // never relabelled with a currency this payload does not carry.
  const currency = context?.currency?.status === "available" ? context.currency.value : null;
  return { value: currency ? `${amount} ${currency}` : amount, status: "available", reason: "initial_capital_persisted_with_this_run" };
}

function snapshotScope(phase, role, expectedRole) {
  return `data-snapshot-phase="${escapeText(phase)}" data-snapshot-role="${escapeText(role == null ? expectedRole : role)}" data-snapshot-expected-role="${escapeText(expectedRole)}"`;
}

function snapshotAbsenceBlock(phase, role, expectedRole, reason) {
  return `<div class="snapshot-block snapshot-absent" ${snapshotScope(phase, role, expectedRole)} data-snapshot-available="false"><p class="snapshot-reason">${escapeText(reason)}</p></div>`;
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
    return snapshotAbsenceBlock(phase, null, "sin rol declarado", `Detalle ampliado no disponible: esta vista no declara la fase solicitada (${phase}).`);
  }
  const snapshot = run?.snapshot;
  if (!snapshot) {
    return snapshotAbsenceBlock(phase, expectedRole, expectedRole, "Esta ejecución no conserva el detalle ampliado de evidencia (extensión no registrada). La ausencia no se reemplaza por ceros ni por otra ejecución.");
  }
  const identity = snapshot.identity || null;
  const declaredRole = identity?.role;
  if (!snapshot.available) {
    const detail = snapshot.unavailable_detail ? ` (${snapshot.unavailable_detail})` : "";
    return snapshotAbsenceBlock(phase, declaredRole, expectedRole, `Detalle ampliado no disponible: ${snapshot.unavailable_reason || "evidencia ausente"}${detail}`);
  }
  if (!identity || declaredRole !== expectedRole) {
    return `<div class="snapshot-block snapshot-mismatch" ${snapshotScope(phase, declaredRole, expectedRole)} data-snapshot-available="false"><p class="snapshot-reason">Detalle ampliado no presentado: el rol declarado por el registro (${escapeText(declaredRole ?? "sin rol declarado")}) no es el rol de esta fase (${escapeText(expectedRole)}). No se muestran valores de otra ejecución.</p></div>`;
  }
  if (identity.schema_version !== SNAPSHOT_SUPPORTED_VERSIONS.schema
    || identity.calculation_version !== SNAPSHOT_SUPPORTED_VERSIONS.calculation
    || identity.rich_calculation_version !== SNAPSHOT_SUPPORTED_VERSIONS.rich) {
    return `<div class="snapshot-block snapshot-unsupported" ${snapshotScope(phase, declaredRole, expectedRole)} data-snapshot-available="false"><p class="snapshot-reason">Detalle ampliado no presentado: versión no soportada por esta vista (esquema ${escapeText(identity.schema_version)}, cálculo ${escapeText(identity.calculation_version)}, cálculo enriquecido ${escapeText(identity.rich_calculation_version)}). Sus valores no se interpretan.</p></div>`;
  }
  const evidence = snapshot.evidence || {};
  const context = snapshot.context || {};
  const contextFacts = { ...context, capital: initialCapitalFact(run, context) };
  const factRows = SNAPSHOT_FACTS.map(([key, label]) => snapshotFactRow(key, label, contextFacts[key])).join("");
  const notes = (snapshot.notes || []).map((note) => `<li>${escapeText(note)}</li>`).join("");
  return `<div class="snapshot-block" ${snapshotScope(phase, declaredRole, expectedRole)} data-snapshot-available="true"><header class="snapshot-head"><h4>Detalle ampliado del ${escapeText(snapshotPhaseHeading(phase))}</h4><p class="snapshot-reason">Snapshot ${escapeText(identity.schema_version)} · cálculo ${escapeText(identity.calculation_version)} · ${escapeText(identity.rich_calculation_version)}</p><p class="snapshot-role-note">El encabezado nombra la fase y el modelo para el que existe; el modelo medido solo se informa en el contexto cuando la evidencia lo declara.</p></header><dl class="snapshot-identity">${[["Candidato", identity.candidate_id], ["Rol", identity.role], ["Etapa", identity.stage], ["Intento", identity.attempt_identity ?? "No aplica"], ["Identidad de la ejecución", identity.run_identity]].map(([label, value]) => `<div><dt>${escapeText(label)}</dt><dd>${escapeText(value)}</dd></div>`).join("")}</dl><dl class="snapshot-evidence">${[["SHA-256 del informe", evidence.report_sha256], ["SHA-256 de los bytes retenidos", evidence.raw_report_sha256], ["Bytes retenidos", evidence.raw_report_byte_length], ["SHA-256 del contenido retenido", evidence.snapshot_content_sha256], ["SHA-256 del contenido enriquecido", evidence.rich_content_sha256], ["Localizador de evidencia", evidence.evidence_locator], ["Creado", evidence.snapshot_created_at_utc], ["Registrado", evidence.recorded_at_utc], ["Generaciones persistidas", evidence.persisted_generations]].map(([label, value]) => `<div><dt>${escapeText(label)}</dt><dd>${escapeText(value)}</dd></div>`).join("")}</dl><h5 class="snapshot-subhead">Contexto, ventana y reloj</h5><dl class="snapshot-context">${factRows}</dl><h5 class="snapshot-subhead">Resumen de 19 campos (PerformanceSummary)</h5>${summarySectionHtml(snapshot)}<h5 class="snapshot-subhead">Métricas agrupadas</h5><div class="snapshot-groups">${(snapshot.groups || []).map(snapshotGroup).join("")}</div><h5 class="snapshot-subhead">Paneles estructurados</h5><div class="snapshot-panels">${(snapshot.panels || []).map(snapshotPanel).join("")}</div>${notes ? `<ul class="snapshot-notes">${notes}</ul>` : ""}</div>`;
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
    ? escapeText(formatSpanishNumber(capital.initial))
    : "sin capital inicial persistido";
  return `<li data-comparison-run="${escapeText(identity.role || "sin rol declarado")}"><strong>${escapeText(title)}</strong><span>Rol declarado: ${escapeText(identity.role || "sin rol declarado")} · ejecución ${escapeText(identity.run_identity || "sin identidad")} · intento ${escapeText(identity.attempt_identity ?? "No aplica")}</span><span>Versiones: esquema ${escapeText(identity.schema_version ?? "—")} · cálculo ${escapeText(identity.calculation_version || "—")} · enriquecido ${escapeText(identity.rich_calculation_version || "—")}</span><span>Modelo de ejecución: ${comparisonFactText(snapshot, "model")} · reloj observado: ${comparisonFactText(snapshot, "observed_clock")} · divisa: ${comparisonFactText(snapshot, "currency")}</span><span>Ventana configurada: ${comparisonFactText(snapshot, "configured_start")} → ${comparisonFactText(snapshot, "configured_end")} (${comparisonFactText(snapshot, "configured_clock")})</span><span>Capital inicial persistido: ${capitalText}</span></li>`;
}

function comparisonSideCell(metric, side) {
  const label = side === "left" ? "IS seleccionado" : "OOS final";
  if (!metric) {
    return `<td data-comparison-side="${side}" data-comparison-cell="absent"><span class="comparison-value">—</span><small class="snapshot-reason">Esta ejecución no conserva la métrica en su propio payload.</small></td>`;
  }
  const available = metric.status === "available";
  const currency = metric.currency ? ` ${escapeText(metric.currency)}` : "";
  const reason = available ? "" : `<small class="snapshot-reason">${escapeText(metric.reason)}</small>`;
  return `<td data-comparison-side="${side}" data-comparison-cell="${available ? "value" : "refused"}"><span class="comparison-value">${snapshotMeasured(metric.value, metric.status)}${currency}</span><small class="snapshot-unit">${escapeText(snapshotUnitLabel(metric.unit))}</small><small class="snapshot-id">${escapeText(metric.source)} · ${escapeText(metric.basis)} · ${escapeText(metric.formula_version)} · curva ${escapeText(metric.curve_basis || "—")} · cuenta ${escapeText(metric.count_basis || "—")} · ventana ${escapeText(metric.window_basis || "—")} · muestra ${escapeText(metric.sample_basis || "—")}${metric.sample_size == null ? "" : ` (n = ${escapeText(metric.sample_size)})`}</small><small class="snapshot-badge${available ? " available" : ""}">${escapeText(snapshotStatusLabel(metric.status))}</small>${reason}<small class="comparison-side-label">${escapeText(label)}</small></td>`;
}

function comparisonDeltaCell(row) {
  if (row.status === "comparable" && typeof row.delta === "number" && Number.isFinite(row.delta)) {
    // Percentage points are spelled out; a ratio difference carries no suffix because its
    // own unit label says so. Money and count deltas are never rendered here: every
    // cumulative metric refuses its difference with `observation_basis_not_proven`.
    const suffix = row.deltaUnit === "percentage_points" ? " pp" : "";
    return `<td class="comparison-delta" data-comparison-status="comparable" data-comparison-delta-unit="${escapeText(row.deltaUnit || "none")}"><span class="comparison-value">${formatSpanishNumber(row.delta)}${suffix}</span><small class="snapshot-unit">${escapeText(deltaUnitLabel(row.deltaUnit))}</small><small class="snapshot-id">OOS final − IS seleccionado</small></td>`;
  }
  return `<td class="comparison-delta" data-comparison-status="not_comparable"><span class="comparison-value">—</span>${comparisonReasonHtml(row.reason)}<small class="snapshot-id">OOS final − IS seleccionado</small></td>`;
}

function comparisonSummaryCell(item, kind) {
  if (!item) return `<td data-comparison-cell="absent"><span class="comparison-value">—</span><small class="snapshot-reason">Este resumen no declara el campo.</small></td>`;
  if (kind === "timestamp") {
    return `<td data-comparison-cell="${item.status === "available" ? "value" : "refused"}"><span class="comparison-value">${item.status === "available" ? escapeText(item.value) : "—"}</span><small class="snapshot-id">reloj: ${escapeText(item.clock || "sin reloj evidenciado")}</small><small class="snapshot-badge${item.status === "available" ? " available" : ""}">${escapeText(snapshotStatusLabel(item.status))}</small><small class="snapshot-reason">${escapeText(item.reason)}</small></td>`;
  }
  const currency = item.currency ? ` ${escapeText(item.currency)}` : "";
  const available = item.status === "available";
  return `<td data-comparison-cell="${available ? "value" : "refused"}"><span class="comparison-value">${snapshotMeasured(item.value, item.status)}${currency}</span><small class="snapshot-unit">${escapeText(snapshotUnitLabel(item.unit))}</small><small class="snapshot-id">${escapeText(item.basis)} · ${escapeText(item.population)}${populationNote(item.population)}</small><small class="snapshot-badge${available ? " available" : ""}">${escapeText(snapshotStatusLabel(item.status))}</small><small class="snapshot-reason">${escapeText(item.reason)}</small></td>`;
}

function comparisonGroupRow(label, key) {
  return `<tr class="comparison-group-row"><th scope="colgroup" colspan="4">${escapeText(label)}<small class="snapshot-id">${escapeText(key)}</small></th></tr>`;
}

function comparisonGroupsHtml(groups) {
  return groups.map((group) => `${comparisonGroupRow(group.label, group.key)}${group.metrics.map((row) => `<tr data-comparison-metric="${escapeText(row.identifier)}" data-comparison-group="${escapeText(group.key)}" data-comparison-status="${escapeText(row.status)}" data-comparison-kind="${escapeText(row.kind || "unregistered")}"><th scope="row">${escapeText(row.meaning)}<small class="snapshot-id">${escapeText(row.identifier)}</small></th>${comparisonSideCell(row.left, "left")}${comparisonSideCell(row.right, "right")}${comparisonDeltaCell(row)}</tr>`).join("")}`).join("");
}

function comparisonSummaryHtml(rows) {
  if (!rows.length) return "";
  return `${comparisonGroupRow("Resumen de 19 campos (PerformanceSummary)", "summary")}${rows.map((row) => `<tr data-comparison-summary="${escapeText(row.field)}" data-comparison-kind="summary_${escapeText(row.kind)}" data-comparison-status="not_comparable"><th scope="row">${escapeText(summaryFieldLabel(row.field))}<small class="snapshot-id">${escapeText(row.field)}</small></th>${comparisonSummaryCell(row.left, row.kind)}${comparisonSummaryCell(row.right, row.kind)}<td class="comparison-delta" data-comparison-status="not_comparable"><span class="comparison-value">—</span>${comparisonReasonHtml(row.reason)}<small class="snapshot-id">OOS final − IS seleccionado</small></td></tr>`).join("")}`;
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
    ? `<p class="comparison-note">La campaña declara que los datos OOS ya se exploraron (OOS_IS_CONTAMINATED). Una advertencia de contaminación declarada no se convierte aquí en una métrica.</p>`
    : "";
  return `<section class="panel comparison-panel" data-comparison-available="true" data-comparison-pair="selected-is:final-oos" data-comparison-basis="not_proven">${heading}<ul class="comparison-context">${comparisonRunContext(leftTitle, leftRun)}${comparisonRunContext(rightTitle, rightRun)}</ul><details class="comparison-caveats"><summary>Contexto, ventanas y advertencias de lectura</summary><p class="comparison-note">${comparisonOverlapNote(leftSnapshot, rightSnapshot)}</p><p class="comparison-note">El IS seleccionado es la ejecución de entrenamiento elegida por el embudo; su valor no descuenta esa selección, y el OOS final es la única mirada reservada de la campaña.</p><p class="comparison-note">Son ejecuciones separadas; esta evidencia no permite afirmar independencia estadística. Las diferencias mostradas son descriptivas: no hay umbral, mejora, ventaja ni veredicto, y una diferencia positiva de riesgo no significa una mejora.</p><p class="comparison-note">Diferencias acumuladas (beneficio neto, operaciones completadas y tramos marcados como huérfanos): la evidencia retenida no prueba una base de observación emparejada, así que no se calcula ninguna diferencia y se conservan ambos valores originales. Días, límites o relojes iguales no la prueban, y esta vista no recalcula duración, exposición, denominador ni tasa de cambio.</p><p class="comparison-note">Cada ejecución se muestra con su propia ventana declarada y su propio denominador de exposición. El solapamiento solo se informa cuando ambas declaran ventana con reloj conocido y comparable.</p><p class="comparison-note">Un porcentaje se diferencia en puntos porcentuales y un ratio en unidades de ratio. El cambio porcentual relativo no se calcula: sin una base positiva con sentido, un cero o un valor negativo produciría una mejora ficticia.</p>${contamination}${comparisonProvenanceHtml(leftTitle, leftRun)}${comparisonProvenanceHtml(rightTitle, rightRun)}${comparisonOwnEvidenceHtml(leftTitle, leftRun)}${comparisonOwnEvidenceHtml(rightTitle, rightRun)}<p class="comparison-detail-id">Resumen de 19 campos: cada campo declara valor, unidad, base y población, pero no fuente ni versión de fórmula, así que sus valores originales se conservan sin unirlos a la métrica enriquecida del mismo nombre.</p></details><div class="comparison-table-region" role="region" aria-label="Tabla comparativa por métrica: IS seleccionado y OOS final" tabindex="0"><table class="comparison-table"><caption>Comparación descriptiva entre el IS seleccionado y el OOS final. La diferencia es OOS final − IS seleccionado; cada valor procede del payload retenido por su propia ejecución.</caption><thead><tr><th scope="col">Métrica</th><th scope="col">IS seleccionado<small class="snapshot-id">${escapeText(leftTitle)}</small></th><th scope="col">OOS final<small class="snapshot-id">${escapeText(rightTitle)}</small></th><th scope="col">Diferencia (OOS − IS)</th></tr></thead><tbody data-comparison-group-order="declared">${comparisonGroupsHtml(groups)}${comparisonSummaryHtml(summaryRows)}</tbody></table></div></section>`;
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

  const pageSize = 25;
  const state = { items: [], query: new URLSearchParams(location.search), total: 0, visibleDetailRoute: null };
  const byId = (id) => document.getElementById(id);
  const escape = (value) => {
    const node = document.createElement("span");
    node.textContent = value == null ? "No disponible" : String(value);
    return node.innerHTML;
  };
  const number = (value, suffix = "") => (typeof value === "number" ? `${formatSpanishNumber(value)}${suffix}` : "No disponible");
  const money = (value) => number(value, " USD");
  const humanDate = formatSpanishDate;
  const windowText = (window) => window?.from_utc && window?.to_utc
    ? `${humanDate(window.from_utc)} → ${humanDate(window.to_utc)}`
    : "Fechas no disponibles";
  const knownLimitation = (value) => ({
    "Balance samples are realized balance, not floating equity.": "Las muestras de balance son balance realizado, no equity flotante.",
    "Missing evidence is unavailable and is not replaced with zero.": "La evidencia ausente no está disponible y no se reemplaza por cero.",
    "report files are not database-bound evidence in this projection": "Los archivos de informe no son evidencia vinculada a la base de datos en esta proyección.",
  }[value] || value || "Limitación no disponible");
  const localizedKnownValue = (value) => ({
    VERIFIED: "Verificado",
    persisted_strategy_design: "Diseño de estrategia persistido",
  }[value] || value || "No disponible");
  const authenticatedM4 = (run) => run?.authentication?.status === "authenticated" && run?.receipt_context?.available === true && run.receipt_context.model === "M4";
  const runTitle = (base, run) => authenticatedM4(run) ? `${base} M4 autenticado` : `${base} · modelo no autenticado`;
  const selectedTitle = (run) => run?.kind === "historical_reported_is" ? "IS histórico documentado" : run?.curve_authentication?.status === "authenticated" ? "IS revalidado M4 autenticado" : "IS seleccionado · curva de etapa";
  const selectedRun = (payload) => payload.selected_is || payload.selected_model4_is;
  const runWindow = (run) => run?.receipt_context?.available ? run.receipt_context.effective_window : run?.window || (run?.balance?.samples?.length ? { from_utc: run.balance.samples[0].time_utc, to_utc: run.balance.samples.at(-1).time_utc } : null);
  const runProof = (run) => run?.kind === "historical_reported_is" ? "Informe histórico vinculado por identidad; no es una revalidación M4 ni un recibo autenticado." : run?.curve_authentication?.status === "authenticated" ? "Curva vinculada al intento y al informe del recibo autenticado." : run?.curve_authentication?.status === "candidate_stage_only" ? "Curva registrada de la etapa; no se verificó su vínculo con el recibo del intento." : run?.model === "M4" ? "Ejecución M4 autenticada." : "Evidencia de ejecución registrada; modelo no autenticado.";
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
  const catalogueStatusText = () => (state.total ? `${state.total} evaluaciones coincidentes · resultados OOS en USD` : "Sin coincidencias con estos filtros");
  // Ownership follows the REQUESTED route, not what happens to be visible: the
  // catalogue section stays on screen while a detail route is being fetched, so
  // `!catalogue.hidden` would let an abandoned catalogue request announce over the
  // detail's wait. `requestedRoute` is set at the top of showRoute().
  let requestedRoute = { view: "catalogue", detailRoute: null };
  const catalogueIsRequested = () => requestedRoute.view === "catalogue";
  let catalogueGeneration = 0;
  let detailGeneration = 0;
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
    status.textContent = text;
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
      .map(([value, label]) => `<div><b>${escape(value)}</b><span>${escape(label)}</span></div>`).join("");
    const coverage = catalogue.source_coverage || [];
    const unavailable = coverage.filter((source) => !source.available);
    byId("coverage").innerHTML = coverage.map((source) => `<div class="coverage-item ${source.available ? "available" : "unavailable"}"><strong>${escape(sourceLabel(source))}</strong><span>${source.available ? `${escape(source.count)} resultados · esquema ${escape(source.schema)}` : `No disponible · ${escape(source.cause || "causa no disponible")}`}</span></div>`).join("");
    byId("coverage-note").textContent = unavailable.length ? `Cobertura parcial: ${unavailable.length} fuente${unavailable.length === 1 ? "" : "s"} no disponible${unavailable.length === 1 ? "" : "s"}.` : "Cobertura completa de las fuentes registradas.";
  }

  function badge(verdict) {
    return `<span class="badge ${escape(verdict)}">${verdict === "approved" ? "Aprobada para demo" : "Rechazada para demo"}</span>`;
  }

  function card(item) {
    const metrics = item.metrics || {};
    const runDate = item.completed_at_utc || item.recorded_at_utc || item.final_oos_recorded_at_utc;
    const title = strategyTitle(item);
    const detailHref = `?${new URLSearchParams({ ...Object.fromEntries(state.query), source: item.source?.id || "operational", candidate: item.candidate_id })}`;
    return `<article class="card" aria-label="Informe de ${escape(item.strategy_id)}">
      <div class="card-top"><span class="kicker">${escape(sourceLabel(item.source))} · ${escape(item.symbol)} / ${escape(item.timeframe)}</span>${badge(item.verdict)}</div>
      <h3><a href="${escape(detailHref)}">${escape(title)}</a></h3>
      <p class="card-sub">${escape(`${item.symbol} · ${item.timeframe}`)} · Evaluada ${escape(humanDate(runDate))}</p>
      <div class="card-middle"><div><span class="metric-label">Beneficio neto · OOS final</span><p class="metric">${money(metrics.total_net_profit)}</p></div>
        <div class="mini-chart-host" data-result-key="${escape(item.result_key || item.candidate_id)}"></div></div>
      <dl class="card-stats"><div><dt>Beneficio / DD monetario máx.</dt><dd>${number(metrics.return_to_max_drawdown, " ×")}</dd></div><div><dt>Drawdown máximo</dt><dd>${number(metrics.max_drawdown_percent, " %")}<small>${money(metrics.max_drawdown)}</small></dd></div><div><dt>Operaciones</dt><dd>${number(metrics.total_trades)}</dd></div></dl>
      <div class="card-bottom"><span>OOS final · ${escape(item.mini_series?.available ? "Balance realizado" : "Curva no disponible")}</span><a class="card-link" href="${escape(detailHref)}" aria-label="Ver informe de ${escape(title)}">Ver informe <span aria-hidden="true">↗</span></a></div>
      ${rawDisclosure("Identidad de la evaluación", { strategy_id: item.strategy_id, candidate_id: item.candidate_id, source: item.source })}
    </article>`;
  }

  function renderCards() {
    const host = byId("cards");
    const grouped = new Map();
    state.items.forEach((item) => {
      const key = `${assetName(item.symbol)} · ${item.symbol}`;
      grouped.set(key, [...(grouped.get(key) || []), item]);
    });
    host.innerHTML = [...grouped].map(([key, items]) => `<section class="group"><div class="group-heading"><h2>${escape(key)}</h2><span class="group-line" aria-hidden="true"></span><span>${items.length} mostradas</span></div><div class="cards">${items.map(card).join("")}</div></section>`).join("");
    setBusy("cards", false);
    // The catalogue's own count belongs to the catalogue route: while a detail route
    // is the requested one, a late catalogue settle must not overwrite its state.
    if (catalogueIsRequested()) announce(catalogueStatusText());
    byId("more").hidden = state.items.length >= state.total;
    renderCatalogueCharts(host, state.items);
    bindCardNavigation(host);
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
    setBusy("cards", true); announce(WAITING_CATALOGUE);
    return api(null, query).then((catalogue) => {
      if (generation !== catalogueGeneration || !catalogueIsRequested()) return;
      state.items = append ? mergePage(state.items, catalogue.items) : catalogue.items;
      state.total = catalogue.total;
      counters(catalogue);
      restoreForm(catalogue.groups);
      renderCards();
    }).catch(() => {
      if (generation !== catalogueGeneration || !catalogueIsRequested()) return;
      setBusy("cards", false);
      announce("No fue posible cargar el catálogo; la evidencia permanece sin mostrar.");
    });
  }

  function definitionList(rows, className = "facts") {
    return `<dl class="${className}">${rows.map(([label, value]) => `<div><dt>${escape(label)}</dt><dd>${escape(value)}</dd></div>`).join("")}</dl>`;
  }

  function metricStrip(metrics, capital, title, model) {
    return `<dl class="metric-strip"><div class="metric-item" data-metric="net-profit"><dt>Beneficio neto · ${escape(title)}</dt><dd><span class="metric-value">${money(metrics.total_net_profit)}</span><small>Capital inicial: ${money(capital.initial)}</small></dd></div><div class="metric-item" data-metric="return-to-max-drawdown"><dt>Beneficio / DD monetario máx.</dt><dd><span class="metric-value">${number(metrics.return_to_max_drawdown, " ×")}</span><small>${money(metrics.max_drawdown)} de DD monetario máx.</small></dd></div><div class="metric-item" data-metric="max-drawdown-percent"><dt>Drawdown máximo asociado</dt><dd><span class="metric-value">${number(metrics.max_drawdown_percent, " %")}</span><small>Porcentaje del descenso máximo</small></dd></div><div class="metric-item" data-metric="closed-trades"><dt>Operaciones cerradas</dt><dd><span class="metric-value">${number(metrics.total_trades)}</span><small>${escape(model || "Modelo no autenticado")}</small></dd></div></dl>`;
  }

  function runCard(run, title, summary = null, phase = "is") {
    if (!run?.available) return `<section id="resultado" class="result-view">${summary ? metricStrip(summary.metrics || {}, {}, "OOS registrado") : ""}<section class="panel result-panel"><h2>${escape(title)}</h2><p class="unavailable">No hay una ejecución vinculada disponible para esta fase. La evidencia ausente no se sustituye por ceros.</p>${rawDisclosure("Detalle de disponibilidad", run)}</section></section>`;
    const metrics = run.metrics || {}, capital = run.capital || {}, context = run.receipt_context || {};
    const window = runWindow(run);
    return `<section id="resultado" class="result-view"><p class="selected-context">${escape(runProof(run))} ${escape(windowText(window))}${!context.available && !run.window && window ? " · fechas de las muestras" : ""}.</p>${metricStrip(metrics, capital, title, run.model)}
      <section class="panel chart-panel"><div class="panel-heading"><div><h2>${hasCurve(run) ? "El recorrido del balance" : "Resultado documentado"}</h2><p>${escape(title)} · ${escape(windowText(window))}</p></div><span class="chart-unit">Balance realizado en USD</span></div>
      ${hasCurve(run) ? `<div class="chart-legend"><span><i class="legend-line ${phase === "oos" ? "oos" : ""}"></i>${escape(title)}</span><span><i class="legend-line reset"></i>Capital inicial: ${money(capital.initial)}</span></div><div class="chart-layout"><div class="run-chart-host"></div><aside class="chart-reading"><div class="context-block"><span class="kicker">Balance al cierre</span><strong>${money(metrics.final_balance)}</strong><p>Resultado de balance realizado</p></div><div class="context-block"><span class="kicker">Ventana</span><strong>${escape(windowText(window))}</strong><p>${context.available || run.window ? "Fechas de la ejecución registrada" : "Extremos de las muestras conservadas"}</p></div><div class="context-block secondary-evidence"><span class="kicker">Factor de beneficio</span><strong>${number(metrics.profit_factor)}</strong></div></aside></div><p class="chart-note">Inspeccione con puntero, toque o teclado · fechas UTC. Balance realizado, no equity flotante.</p>` : '<p class="unavailable">Hay métricas registradas, pero no muestras de balance vinculadas. No se dibuja una curva estimada.</p>'}
      ${parameterDisclosure(run)}${rawDisclosure("Evidencia técnica de la ejecución", run)}</section></section>`;
  }

  function combined(payload) {
    const runs = [[selectedTitle(selectedRun(payload)), selectedRun(payload)], [runTitle("OOS final", payload.final_oos), payload.final_oos]];
    const curves = runs.filter(([, run]) => hasCurve(run));
    const separate = curves.length === 2 && curves.every(([,run]) => Number.isFinite(run.capital?.initial)) && curves[0][1].capital.initial !== curves[1][1].capital.initial;
    return `<section id="resultado" class="result-view"><p class="selected-context">Cada ejecución conserva su propio capital, fechas y drawdown. No existe una estadística global de cuenta ni una cuenta continua. Son ejecuciones separadas; esta evidencia no permite afirmar independencia estadística.</p><div class="comparison-cards">${runs.map(([title, run]) => run?.available ? `<section class="comparison-card"><div><strong>${escape(title)}</strong><span>${escape(windowText(runWindow(run)))}</span></div>${definitionList([["Neto", money(run.metrics?.total_net_profit)], ["DD máximo", money(run.metrics?.max_drawdown)], ["Operaciones", number(run.metrics?.total_trades)], ["Capital inicial", money(run.capital?.initial)]], "comparison-metrics")}</section>` : `<section class="comparison-card"><strong>${escape(title)}</strong><p class="unavailable">Sin ejecución vinculada disponible.</p></section>`).join("")}</div>${comparisonSectionHtml(payload, { left: runs[0][0], right: runs[1][0] })}<section class="panel chart-panel"><div class="panel-heading"><div><h2>${curves.length === 2 ? "Balance IS y OOS" : curves.length === 1 ? "Una curva documentada" : "Sin curvas vinculadas"}</h2><p>${curves.length === 2 ? (separate ? "Capitales distintos: cada panel conserva su escala monetaria y su ventana." : "Curvas separadas sobre el mismo calendario; no forman una cuenta continua.") : curves.length === 1 ? "Solo se muestra la serie disponible; no se reconstruye la fase ausente." : "Se conservan las métricas disponibles; no se fabrica una curva combinada."}</p></div></div>${curves.length ? `<div class="chart-legend">${curves.map(([title, run]) => `<span><i class="legend-line ${run === payload.final_oos ? "oos" : ""}"></i>${escape(title)}</span>`).join("")}</div>` : ""}<div class="combined-chart-host">${separate ? curves.map(([title],i) => `<section class="independent-chart"><h3>${escape(title)}</h3><div class="combined-run-chart-host" data-run-index="${i}"></div></section>`).join("") : ""}${!curves.length ? '<p class="unavailable">No hay muestras vinculadas; no se fabrica una curva combinada.</p>' : ""}</div>${curves.length === 2 && !separate ? '<p class="chart-note">Las líneas base corresponden al capital de cada prueba. El marcador vertical identifica el inicio del OOS, no una transferencia de capital ni un salto de una cuenta.</p>' : ""}</section></section>`;
  }

  function recordedSummary(summary) {
    const metrics = summary?.metrics || {};
    return `<section class="panel recorded-summary"><p class="kicker">Resumen final registrado</p><h2>Resultado económico persistido</h2><p>Estos datos provienen de la evaluación final completa. No son evidencia de ejecución autenticada ni sustituyen una curva.</p>${definitionList([["Veredicto", summary?.verdict === "approved" ? "Aprobada para demo" : "Rechazada para demo"], ["Finalización", summary?.completion === "complete" ? "Completa" : summary?.completion], ["Integridad", summary?.evidence_integrity === "verified" ? "Verificada" : summary?.evidence_integrity], ["Fecha registrada", humanDate(summary?.recorded_at_utc)], ["Beneficio neto", money(metrics.total_net_profit)], ["Beneficio / DD monetario máx.", number(metrics.return_to_max_drawdown, " ×")], ["DD monetario máximo", money(metrics.max_drawdown)], ["DD máximo asociado (%)", number(metrics.max_drawdown_percent, " %")], ["Factor de beneficio", number(metrics.profit_factor)], ["Operaciones", number(metrics.total_trades)]], "technical-list")}</section>`;
  }

  function phaseCard(phase, title, run) {
    if (!run?.available) return "";
    const expectedRole = snapshotExpectedRole(phase);
    const snapshotDetail = phaseSnapshotHtml(phase, run);
    return `<section class="panel phase-card" data-phase="${escapeText(phase)}" data-expected-snapshot-role="${escapeText(expectedRole ?? "sin rol declarado")}"><span class="kicker">${escape(title)}</span><h3>${money(run.metrics?.total_net_profit)}</h3><p>${escape(windowText(runWindow(run)))}</p><p class="phase-trades">Operaciones cerradas: <strong>${number(run.metrics?.total_trades)}</strong></p>${hasCurve(run) ? `<div class="phase-mini-chart-host" data-phase="${phase}"></div><p class="mini-caption">Balance realizado · USD<br>Capital inicial: ${money(run.capital?.initial)}</p>` : '<p class="unavailable">Métricas disponibles; curva no conservada.</p>'}<p class="muted">${escape(runProof(run))}</p>${snapshotDetail}</section>`;
  }

  function renderDetail(payload) {
    const detail = byId("detail");
    const isRun = selectedRun(payload);
    const reason = payload.recorded_reason || payload.verdict_reason || payload.reason;
    detail.hidden = false; byId("catalogue").hidden = true;
    const title = strategyTitle(payload.identity);
    detail.innerHTML = `<nav class="breadcrumb" aria-label="Ubicación"><a class="back" href="?${state.query}">← Resultados finales</a><span>${escape(sourceLabel(payload.source))} · ${escape(assetName(payload.identity.symbol))}</span></nav>
      <header class="detail-head"><div><p class="kicker">Informe de estrategia · ${escape(sourceLabel(payload.source))}</p><h1>${escape(title)}</h1><p class="detail-meta">${escape(payload.identity.symbol)} · ${escape(payload.identity.timeframe)} · Registrada ${escape(humanDate(payload.recorded_summary?.recorded_at_utc || payload.final_oos?.recorded_at_utc))}</p></div>${badge(payload.verdict)}</header>
      <div class="notice ${escape(payload.verdict)}">${reason ? `<strong>Motivo registrado</strong><span>${escape(reason)}</span>` : '<span>Veredicto de la evaluación completa para demo · lectura de evidencia registrada, no recomendación de inversión.</span>'}</div>
      ${payload.campaign_spec?.OOS_IS_CONTAMINATED ? `<aside class="notice quality-warning" role="note"><strong>OOS previamente explorado</strong><span>La campaña declara que estos datos ya se utilizaron para elegir la configuración. La aprobación registra la finalización del proceso, no valida una ventaja ni un OOS independiente.</span>${rawDisclosure("Advertencia original de la campaña", payload.campaign_spec.OOS_IS_CONTAMINATED)}</aside>` : ""}
      <nav class="section-nav" aria-label="Secciones del informe"><a href="#resultado">Balance IS / OOS</a><a href="#ejecuciones">Ejecuciones documentadas</a><a href="#como-opera">Cómo opera</a><a href="#recorrido">Recorrido de evaluación</a><a href="#evidencia">Evidencia técnica</a></nav>
      <div class="selector" role="group" aria-label="Seleccionar fase"><button type="button" data-view="oos" aria-pressed="true">${escape(runTitle("OOS final", payload.final_oos))}</button><button type="button" data-view="is" aria-pressed="false">${escape(selectedTitle(isRun))}</button><button type="button" data-view="combined" aria-pressed="false">Vista del período <small>IS + OOS</small></button></div><div id="runview"></div>
      <section id="ejecuciones" class="section"><header class="section-heading"><span>01</span><h2>Ejecuciones documentadas</h2></header><p class="section-intro">Cada curva conserva su ventana y su capital inicial. No forman una cuenta continua.</p><div class="phase-grid">${phaseCard("exploratory-is", "IS exploratorio M1", payload.exploratory_is)}${phaseCard("selected-is", selectedTitle(isRun), isRun)}${phaseCard("final-oos", runTitle("OOS final", payload.final_oos), payload.final_oos)}</div></section>
      ${strategyPresentation(payload)}${journeyPresentation(payload.journey || [])}
      <section id="evidencia" class="section"><header class="section-heading"><span>04</span><h2>Evidencia y límites de lectura</h2></header><div class="evidence-grid"><section class="panel"><h3>Identidad y trazabilidad</h3><p>Los identificadores, recibos y métricas originales se conservan sin recortes. La autenticación se informa por ejecución.</p><details><summary>Resumen final registrado</summary>${recordedSummary(payload.recorded_summary)}</details>${rawDisclosure("Identidad y valores originales", { identity: payload.identity, source: payload.source, campaign_id: payload.campaign_id, recorded_summary: payload.recorded_summary })}${rawDisclosure("Evidencia técnica completa del informe", payload)}</section><section class="panel"><h3>Ausencia explícita, no ceros</h3><ul>${(payload.limitations || ["La evidencia ausente no está disponible y no se reemplaza por cero."]).map((item) => `<li>${escape(knownLimitation(item))}</li>`).join("")}</ul><p>Balance realizado, no equity flotante. Son ejecuciones separadas; esta evidencia no permite afirmar independencia estadística. No se calculan métricas globales.</p></section></div></section>`;
    const phaseRuns = { "exploratory-is": payload.exploratory_is, "selected-is": { ...isRun, label: selectedTitle(isRun) }, "final-oos": { ...payload.final_oos, verdict: payload.verdict } };
    detail.querySelectorAll(".phase-mini-chart-host").forEach((host) => renderMiniChart(host, phaseRuns[host.dataset.phase], { phase: host.dataset.phase === "final-oos" ? "oos" : "is" }));
    const show = (view) => {
      const selectedRun = view === "is" ? { ...isRun, label: selectedTitle(isRun) } : { ...payload.final_oos, verdict: payload.verdict };
      detail.querySelectorAll("[data-view]").forEach((button) => button.setAttribute("aria-pressed", String(button.dataset.view === view)));
      byId("runview").innerHTML = view === "combined" ? combined(payload) : runCard(selectedRun, view === "is" ? selectedTitle(selectedRun) : runTitle("OOS final", selectedRun), view === "oos" ? payload.recorded_summary : null, view);
      if (view === "combined") {
        const host = detail.querySelector(".combined-chart-host");
        if (host.querySelector(".combined-run-chart-host")) host.querySelectorAll(".combined-run-chart-host").forEach((part) => renderRunChart(part, part.dataset.runIndex === "0" ? { ...isRun, label: selectedTitle(isRun) } : { ...payload.final_oos, label: runTitle("OOS final", payload.final_oos), verdict: payload.verdict }, { phase: part.dataset.runIndex === "0" ? "is" : "oos" }));
        else if (hasCurve(isRun) && hasCurve(payload.final_oos)) renderCombinedChart(host, { ...isRun, label: selectedTitle(isRun) }, { ...payload.final_oos, label: runTitle("OOS final", payload.final_oos) });
        else if (hasCurve(isRun) || hasCurve(payload.final_oos)) renderRunChart(host, hasCurve(isRun) ? { ...isRun, label: selectedTitle(isRun) } : { ...payload.final_oos, label: runTitle("OOS final", payload.final_oos), verdict: payload.verdict }, { phase: hasCurve(isRun) ? "is" : "oos" });
      }
      else renderRunChart(detail.querySelector(".run-chart-host"), selectedRun, { phase: view });
    };
    detail.querySelectorAll("[data-view]").forEach((button) => { button.onclick = () => show(button.dataset.view); });
    show("oos");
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
    if (!candidateId) {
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
      // The detail is the active view now, so the wait is cleared; the catalogue's
      // own count is not left standing where the detail's state belongs.
      announce("");
    }).catch(() => { const detail = byId("detail"); if (generation !== detailGeneration) return; detail.hidden = false; byId("catalogue").hidden = true; setBusy("detail", false); announce("No fue posible cargar este informe; la evaluación solicitada no está disponible."); detail.innerHTML = "<header class=\"detail-head\"><div><p class=\"kicker\">Informe de estrategia</p><h1>Resultado final no disponible</h1></div></header><p class=\"unavailable\">La evaluación solicitada no está disponible.</p>"; });
  }

  byId("filters").addEventListener("submit", (event) => { event.preventDefault(); state.query = catalogueQuery(new FormData(event.currentTarget)); state.items = []; updateUrl(); showRoute(); });
  byId("filters").addEventListener("reset", () => setTimeout(() => { state.query = new URLSearchParams(); state.items = []; updateUrl(); showRoute(); }));
  byId("more").onclick = () => loadCatalogue(true);
  document.addEventListener("keydown", (event) => { if (escapeState(event.key).hidden) document.querySelectorAll(".chart-tooltip").forEach((node) => { node.hidden = true; }); });
  window.addEventListener("popstate", showRoute);
  showRoute();
})();
