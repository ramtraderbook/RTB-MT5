import { describe, expect, it } from "vitest";
import {
  COMPARABILITY_SUPPORTED_VERSIONS,
  COMPARISON_GROUP_LABELS,
  COMPARISON_GROUP_ORDER,
  METRIC_COMPARABILITY_REGISTRY,
  METRIC_DIRECTION,
  OBSERVATION_BASIS_NOT_PROVEN,
  compareMetricPair,
  comparisonGroups,
  comparisonSummary,
  declaredWindow,
  deltaReading,
  metricCurrency,
  registeredMetric,
  snapshotMetric,
  snapshotVersionRefusal,
  windowOverlap,
} from "./comparability.mjs";

// ---------------------------------------------------------------------------
// SYNTHETIC policy fixtures
// ---------------------------------------------------------------------------
//
// Every definition, value, parameter set and identity below is constructed HERE to
// exercise the policy. The definition tokens are the emitted ones, but no fixture is a
// captured dataset, an authenticated attempt or an operational authority, and no number
// here is evidence about any real run.

function metric(overrides = {}) {
  return {
    registry: "rich",
    identifier: "net_profit",
    meaning: "Métrica sintética",
    unit: "account_currency",
    source: "rtb_derived",
    basis: "signed_economics",
    formula_version: "performance-summary-v1",
    curve_basis: "balance",
    count_basis: "closing_deal_rows",
    window_basis: "full_report_window",
    value: 50,
    status: "available",
    reason: "reused_rtb_derivation",
    currency: null,
    sample_size: 2,
    sample_basis: "closing_deal_rows",
    quality_flags: [],
    native_traces: [],
    ...overrides,
  };
}

// The DEFINITION each identifier's own payload declares in the emitted contract. A
// mutation a test performs is visibly a mutation OF these tokens.
const DEFINITIONS = {
  net_profit: {
    unit: "account_currency", source: "rtb_derived", basis: "signed_economics",
    formula_version: "performance-summary-v1", curve_basis: "balance",
    count_basis: "closing_deal_rows", sample_basis: "closing_deal_rows",
    meaning: "Beneficio neto de la ventana completa",
  },
  profit_factor: {
    unit: "ratio", source: "rtb_derived", basis: "nonnegative_ratio",
    formula_version: "performance-summary-v1", curve_basis: "balance",
    count_basis: "closing_deal_rows", sample_basis: "closing_deal_rows",
    meaning: "Beneficio bruto sobre la magnitud de la pérdida bruta",
  },
  win_rate_percent: {
    unit: "percent", source: "rtb_derived", basis: "bounded_percentage",
    formula_version: "performance-summary-v1", curve_basis: "balance",
    count_basis: "closing_deal_rows", sample_basis: "closing_deal_rows",
    meaning: "Proporción de deals de cierre con beneficio bruto positivo",
  },
  net_win_rate_percent: {
    unit: "percent", source: "rtb_derived", basis: "bounded_percentage",
    formula_version: "reporting-analysis-v1", curve_basis: "balance",
    count_basis: "paired_net_slices", sample_basis: "paired_net_slices",
    meaning: "Proporción de tramos emparejados netos positivos",
  },
  completed_trade_count: {
    unit: "count", source: "rtb_derived", basis: "completed_round_trip",
    formula_version: "pairer-volume-lifecycle-v1", curve_basis: "not_applicable",
    count_basis: "completed_round_trip", sample_basis: "source_deal_rows",
    meaning: "Ciclos de apertura cerrados por completo",
  },
  orphan_count: {
    unit: "count", source: "rtb_derived", basis: "nonnegative_count",
    formula_version: "reporting-integrity-v1", curve_basis: "balance",
    count_basis: "paired_net_slices", sample_basis: "paired_net_slices",
    meaning: "Tramos de cierre marcados como huérfanos",
  },
};

function registeredMetricFixture(identifier, overrides = {}) {
  return metric({ identifier, ...DEFINITIONS[identifier], ...overrides });
}

const GROUP_BY_IDENTIFIER = {
  net_profit: "economy",
  profit_factor: "economy",
  win_rate_percent: "closing",
  net_win_rate_percent: "paired",
  completed_trade_count: "trades",
  orphan_count: "integrity",
};

function fact(value, reason = "source_evidenced") {
  return { value, status: "available", reason, source_ref: `synthetic:${reason}` };
}

function absentFact(reason = "not_evidenced_by_this_run") {
  return { value: null, status: "unavailable", reason, source_ref: null };
}

function parameters(values) {
  return fact(JSON.stringify(values), "selected_parameters_persisted_with_this_run");
}

const PARAMETERS = { InpEntryPeriod: 20, InpExitPeriod: 20, InpSymbol: "EURUSD" };

function contextOverrides({
  model = fact(4),
  timeframe = fact("H1"),
  riskSizing = fact("fixed_cash_risk"),
  currency = fact("USD"),
  parametersJson = parameters(PARAMETERS),
  extra = {},
} = {}) {
  return {
    model: model === null ? absentFact("execution_model_is_not_evidenced_by_this_run") : model,
    timeframe: timeframe === null ? absentFact("timeframe_is_not_evidenced_by_this_run") : timeframe,
    risk_sizing: riskSizing === null ? absentFact("risk_sizing_is_not_evidenced_by_this_run") : riskSizing,
    currency: currency === null ? absentFact("native_label_missing") : currency,
    parameters_json: parametersJson,
    ...extra,
  };
}

function summaryFixture({
  from = "2022-01-01",
  to = "2024-12-31",
  clock = "broker_server_naive_unknown_offset",
  clockReason = "summary_times_are_the_report_own_naive_broker_timestamps",
  windowStatus = "available",
  windowReason = "dispatch_supplied_measured_window",
  available = true,
  netProfit = 1000,
} = {}) {
  return {
    available,
    unavailable_reason: available ? null : "this_extension_version_predates_the_summary_section",
    values: available ? [
      { field: "net_profit", value: netProfit, status: "available", reason: "performance_summary_naive_broker_time", unit: "account_currency", basis: "performance-summary-v1", population: "closing_deal_rows", currency: "USD" },
      { field: "max_drawdown", value: 120, status: "available", reason: "performance_summary_naive_broker_time", unit: "account_currency", basis: "performance-summary-v1", population: "not_applicable", currency: "USD" },
      { field: "max_drawdown_percent", value: 7.5, status: "available", reason: "performance_summary_naive_broker_time", unit: "percent", basis: "performance-summary-v1", population: "not_applicable", currency: null },
    ] : [],
    timestamps: available ? [
      { field: "first_trade_at", value: "2022-01-01T00:02:00", status: "available", reason: "performance_summary_naive_broker_time", clock },
    ] : [],
    time_context: available ? {
      clock,
      clock_reason: clockReason,
      window_from: from,
      window_to: to,
      window_status: windowStatus,
      window_reason: windowReason,
    } : null,
  };
}

function snapshotFixture({ role = "selected_is", groups = [], summary = summaryFixture(), versions = {}, ...context } = {}) {
  return {
    available: true,
    unavailable_reason: null,
    identity: {
      candidate_id: `synthetic-candidate-${role}`,
      run_identity: `synthetic-run-${role}`,
      stage: role === "final_oos" ? "final-oos" : "in-sample",
      role,
      attempt_identity: role === "initial_is" ? null : `synthetic-attempt-${role}`,
      schema_version: COMPARABILITY_SUPPORTED_VERSIONS.schema,
      calculation_version: COMPARABILITY_SUPPORTED_VERSIONS.calculation,
      rich_calculation_version: COMPARABILITY_SUPPORTED_VERSIONS.rich,
      ...versions,
    },
    evidence: {
      report_sha256: "a".repeat(64),
      snapshot_content_sha256: "b".repeat(64),
      rich_content_sha256: "c".repeat(64),
      evidence_locator: "synthetic:policy-fixture",
      snapshot_created_at_utc: "2026-09-30T12:00:00Z",
      recorded_at_utc: "2026-09-30T12:00:00Z",
      persisted_generations: 1,
    },
    context: contextOverrides(context),
    groups,
    panels: [],
    notes: [],
    summary,
  };
}

function side(identifier, overrides = {}, options = {}) {
  const item = registeredMetricFixture(identifier, overrides);
  const key = GROUP_BY_IDENTIFIER[identifier] || "economy";
  const snapshot = snapshotFixture({
    ...options,
    groups: [{ key, label: `Grupo sintético ${key}`, metrics: [item] }],
  });
  return { snapshot, item };
}

function withMetric(snapshot, identifier, overrides = {}) {
  const item = registeredMetricFixture(identifier, overrides);
  const key = GROUP_BY_IDENTIFIER[identifier] || "integrity";
  return { ...snapshot, groups: [...snapshot.groups, { key, label: `Grupo sintético ${key}`, metrics: [item] }] };
}

function pairFor(identifier, leftOverrides = {}, rightOverrides = {}, leftOptions = {}, rightOptions = {}) {
  const left = side(identifier, leftOverrides, { role: "selected_is", ...leftOptions });
  const right = side(identifier, rightOverrides, { role: "final_oos", ...rightOptions });
  return {
    left,
    right,
    row: compareMetricPair(identifier, left.item, right.item, left.snapshot, right.snapshot),
  };
}

function configuredWindow(snapshot, from, to, clock = "declared_campaign_window_utc") {
  return {
    ...snapshot,
    context: {
      ...snapshot.context,
      configured_start: fact(from, "declared_campaign_window_start"),
      configured_end: fact(to, "declared_campaign_window_end"),
      configured_clock: fact(clock, "campaign_window_is_a_declared_utc_contract"),
    },
  };
}

/** The same window with the facts injected RAW, so a case can declare a filler, an
 * untraceable value or an absence where a real declaration belongs. */
function rawConfigured(snapshot, { from, to, clock }) {
  return {
    ...snapshot,
    context: {
      ...snapshot.context,
      configured_start: from,
      configured_end: to,
      configured_clock: clock,
    },
  };
}

/** A plausible-looking value copied beside an `unavailable` status: the shape a legacy or
 * hostile payload can carry and the emitted contract itself forbids. */
function fillerFact(value, reason = "window_not_evidenced_by_this_run") {
  return { value, status: "unavailable", reason, source_ref: null };
}

/** An AVAILABLE declaration that names no locator: a claim this view may not act on. */
function untraceableFact(value, reason = "window_declared_without_a_locator") {
  return { value, status: "available", reason, source_ref: null };
}

// ---------------------------------------------------------------------------
// INDEPENDENT case tables
// ---------------------------------------------------------------------------
//
// Every table below is iterated with `it.each` rather than inside a loop: one failing
// case must not abort the cases after it, or a later context, calendar or overflow
// refutation would be silently unexercised while the suite still read green.

/** Required-context refusals. The mismatching rows declare an AVAILABLE, typed and
 * TRACEABLE fact whose value differs, which is the only shape that can be a mismatch:
 * a scalar where the contract types a fact record, or a value beside an `unavailable`
 * status, is not a mismatch candidate at all. */
const CONTEXT_REFUSAL_CASES = Object.freeze([
  // Absent, unavailable or unknown-on-both-sides evidence is never a match.
  ["model unknown on one side", "profit_factor", { model: null }, {}, "required_context_unavailable:model"],
  ["model unknown on BOTH sides", "profit_factor", { model: null }, { model: null }, "required_context_unavailable:model"],
  ["model disagreement", "profit_factor", { model: fact(4) }, { model: fact(1) }, "required_context_mismatch:model"],
  ["timeframe unknown", "profit_factor", { timeframe: null }, {}, "required_context_unavailable:timeframe"],
  ["timeframe disagreement", "profit_factor", { timeframe: fact("H1") }, { timeframe: fact("H4") }, "required_context_mismatch:timeframe"],
  ["risk sizing unknown (the ratio needs it)", "profit_factor", { riskSizing: null }, {}, "required_context_unavailable:risk_sizing"],
  ["risk sizing disagreement", "profit_factor", { riskSizing: fact("fixed_cash_risk") }, { riskSizing: fact("fixed_lot") }, "required_context_mismatch:risk_sizing"],
  ["gross-rate timeframe unknown", "win_rate_percent", { timeframe: null }, {}, "required_context_unavailable:timeframe"],
  ["net-rate model unknown", "net_win_rate_percent", { model: null }, {}, "required_context_unavailable:model"],
  // Typed: the value must be what the contract types, without string coercion.
  ["model declared as a string", "profit_factor", { model: fact("4") }, {}, "required_context_untyped:model"],
  ["model declared as a boolean", "profit_factor", { model: fact(true) }, {}, "required_context_untyped:model"],
  ["model declared as an object", "profit_factor", { model: fact({ value: 4 }) }, {}, "required_context_untyped:model"],
  ["model outside the evidenced range", "profit_factor", { model: fact(5) }, {}, "required_context_untyped:model"],
  ["model not an integer", "profit_factor", { model: fact(3.5) }, {}, "required_context_untyped:model"],
  ["model non-finite", "profit_factor", { model: fact(Number.POSITIVE_INFINITY) }, {}, "required_context_untyped:model"],
  ["timeframe as an array", "profit_factor", { timeframe: fact(["H1"]) }, {}, "required_context_untyped:timeframe"],
  ["timeframe blank", "profit_factor", { timeframe: fact("   ") }, {}, "required_context_untyped:timeframe"],
  ["timeframe non-finite number", "profit_factor", { timeframe: fact(1.5) }, {}, "required_context_untyped:timeframe"],
  // A declared sentinel is not a fact.
  ["timeframe sentinel", "profit_factor", { timeframe: fact("unknown") }, {}, "required_context_unavailable:timeframe"],
  ["risk sizing sentinel (case-insensitive)", "profit_factor", { riskSizing: fact("NOT_APPLICABLE") }, {}, "required_context_unavailable:risk_sizing"],
  // Traceability: an available value without a declared locator is not evidence.
  ["model without a locator", "profit_factor", { model: { ...fact(4), source_ref: null } }, {}, "required_context_untraceable:model"],
  ["timeframe with a blank locator", "profit_factor", { timeframe: { ...fact("H1"), source_ref: "   " } }, {}, "required_context_untraceable:timeframe"],
  ["risk sizing with an object locator", "profit_factor", { riskSizing: { ...fact("fixed_cash_risk"), source_ref: { locator: "design" } } }, {}, "required_context_untraceable:risk_sizing"],
]);

/** `parameters_json` declarations that are MALFORMED rather than unavailable: the
 * contract types this fact as JSON object text, so its structure decides. */
const PARAMETER_TEXT_REFUSALS = Object.freeze([
  ["a truncated object", "{not json"],
  ["a stray parenthesis", ")"],
  ["an array root", "[1,2,3]"],
  ["a JSON null root", "null"],
  ["a number root", "42"],
  ["a string root", "\"a string\""],
  ["a bare boolean root", "true"],
  ["a positive overflow", "{\"a\": 1e999}"],
  ["a negative overflow", "{\"a\": -1e999}"],
  ["a nested array overflow", "{\"a\": {\"b\": [[1e999]]}}"],
  ["a nested object overflow", "{\"a\": [{\"b\": -1e999}]}"],
]);

/** Value refusals the domain check owns, one per shape, so none can hide behind a
 * previous case's early failure. */
const VALUE_REFUSAL_CASES = Object.freeze([
  ["an unavailable value", { value: null, status: "unavailable", reason: "undefined_for_this_sample" }, "value_not_available_on_right:unavailable"],
  ["a not_applicable value", { value: null, status: "not_applicable", reason: "no_sample" }, "value_not_available_on_right:not_applicable"],
  ["an inconclusive value", { value: null, status: "inconclusive", reason: "ambiguous_pairing_attribution" }, "value_not_available_on_right:inconclusive"],
  ["a non-finite value", { value: Number.POSITIVE_INFINITY }, "nonfinite_value_on_right"],
  ["a malformed value", { value: "50" }, "nonfinite_value_on_right"],
  ["a value outside the bounded percentage", { value: 150 }, "value_outside_declared_domain_on_right"],
  ["a negative percentage", { value: -3 }, "value_outside_declared_domain_on_right"],
]);

/** Cumulative money/count metrics: EVERY one of them refuses a difference, whatever the
 * two runs declare. A measured zero is a value and stays visible in both columns. */
const CUMULATIVE_REFUSAL_CASES = Object.freeze([
  ["net profit, negative against positive", "net_profit", { value: -250, currency: null }, { value: 1400, currency: null }],
  ["net profit, zero against zero", "net_profit", { value: 0, currency: null }, { value: 0, currency: null }],
  ["completed operations", "completed_trade_count", { value: 61 }, { value: 40 }],
  ["marked orphan slices", "orphan_count", { value: 0 }, { value: 7 }],
  ["marked orphan slices, zero against zero", "orphan_count", { value: 0 }, { value: 0 }],
]);

/** Every way a provenance identity can be DEFECTIVELY declared, and the ONE reason each
 * one carries. None of these is erased into "not declared": a defective declaration is
 * refused by name, and a value carried beside a non-available status is a filler.
 * Iterated with `it.each` so one defect cannot hide the next. */
const PROVENANCE_DEFECT_CASES = Object.freeze([
  ["a non-string value", fact({ identity: "dataset:eurusd-m1-2024" }), "declared_provenance_malformed:dataset_identity"],
  ["a blank value", { value: "   ", status: "available", reason: "identity_declared", source_ref: "synthetic:identity" }, "declared_provenance_malformed:dataset_identity"],
  ["a sentinel value", fact("unknown"), "declared_provenance_malformed:dataset_identity"],
  ["a null value beside an available status", { value: null, status: "available", reason: "identity_declared", source_ref: "synthetic:identity" }, "declared_provenance_malformed:dataset_identity"],
  ["no locator", { value: "dataset:eurusd-m1-2024", status: "available", reason: "identity_declared", source_ref: null }, "declared_provenance_untraceable:dataset_identity"],
  ["a blank locator", { value: "dataset:eurusd-m1-2024", status: "available", reason: "identity_declared", source_ref: "   " }, "declared_provenance_untraceable:dataset_identity"],
  ["a value beside an unavailable status", fillerFact("dataset:eurusd-m1-2024"), "declared_provenance_not_evidenced:dataset_identity"],
]);

/** The three declared provenance identities, each with two DIFFERENT traceable values. */
const PROVENANCE_MISMATCH_CASES = Object.freeze([
  ["dataset_identity", "dataset:eurusd-m1-2024", "dataset:xauusd-m5-2025"],
  ["code_identity", "code:mine", "code:other"],
  ["profile_identity", "profile:a", "profile:b"],
]);

/** The sizes a fixed population may NOT carry: the contract ties a supported
 * non-`not_applicable` population to a MEASURED, non-null, nonnegative integer N. */
const SAMPLE_SIZE_REFUSAL_CASES = Object.freeze([
  ["a null size", { sample_size: null }],
  ["an absent size", { sample_size: undefined }],
  ["a non-integer size", { sample_size: 2.5 }],
  ["a negative size", { sample_size: -1 }],
  ["a string size", { sample_size: "12" }],
  ["a boolean size", { sample_size: true }],
  ["a non-finite size", { sample_size: Number.POSITIVE_INFINITY }],
]);

/** The SAME declared measured window on both sides, so no case below can be refused for
 * a window difference. */
function sameDeclaredWindow() {
  return summaryFixture({ from: "2022-01-01", to: "2024-12-31" });
}

/** One run whose ONLY window is that same measured window: no configured facts are
 * declared, so this fixture's window is the measured one. */
function cumulativeSnapshot(role, identifier, overrides) {
  return withMetric(snapshotFixture({ role, summary: sameDeclaredWindow() }), identifier, overrides);
}

/** The same fixture carrying an AVAILABLE exposure denominator and an available
 * real-exposure fraction, both measured over that same window. */
function exposureSnapshot(role) {
  return withMetric(
    cumulativeSnapshot(role, "measured_window_days", {
      unit: "days", basis: "nonnegative_days", formula_version: "reporting-integrity-v1",
      curve_basis: "balance", count_basis: "not_applicable", sample_size: null,
      sample_basis: "not_applicable", currency: null, value: 730,
    }),
    "real_exposure_percent",
    {
      unit: "percent", basis: "nonnegative_percent", formula_version: "reporting-integrity-v1",
      curve_basis: "balance", count_basis: "paired_net_slices", currency: null, value: 12.5,
    },
  );
}

/** The two runs whose 19-field summary the per-field refusals are checked against. */
function summaryPair() {
  return {
    left: snapshotFixture({ role: "selected_is", summary: summaryFixture({ netProfit: 900 }) }),
    right: snapshotFixture({ role: "final_oos", summary: summaryFixture({ netProfit: 1500 }) }),
  };
}

/** Every declared summary field and the ONE reason its difference carries. The summary
 * drawdown pair has NO registered rich twin, so no delta is invented for it from the
 * same-named field, and a timestamp is not a difference at all. Iterated with `it.each`
 * so a failure in one field cannot hide the next. */
const SUMMARY_FIELD_REFUSALS = Object.freeze([
  ["net_profit", "summary_field_declares_no_source_or_formula_version"],
  ["max_drawdown", "summary_field_declares_no_source_or_formula_version"],
  ["max_drawdown_percent", "summary_field_declares_no_source_or_formula_version"],
  ["first_trade_at", "summary_timestamp_is_not_a_delta"],
]);

describe("descriptive selected-IS versus final-OOS comparability policy", () => {
  it("pins the ACTUAL emitted definition of every registered metric and refuses an unknown identifier", () => {
    const registered = Object.entries(METRIC_COMPARABILITY_REGISTRY);
    expect(registered.length).toBeGreaterThan(0);
    for (const [identifier, entry] of registered) {
      expect(entry.unit, identifier).toBeTruthy();
      expect(entry.value_domain, identifier).toBeTruthy();
      expect(entry.kind, identifier).toBeTruthy();
      expect(entry.source, identifier).toBeTruthy();
      expect(entry.basis, identifier).toBeTruthy();
      expect(entry.formula_versions.length, identifier).toBeGreaterThan(0);
      expect(entry.curve_basis, identifier).toBeTruthy();
      expect(entry.count_basis, identifier).toBeTruthy();
      expect(entry.window_basis, identifier).toBe("full_report_window");
      expect(typeof entry.cumulative, identifier).toBe("boolean");
    }
    // The three sample-bearing definitions pin the populations the contract fixes for an
    // AVAILABLE value. The net rate's set is the paired slice ALONE: the contract's own
    // "no sample" declaration is not a population a measured rate was taken over, so it is
    // not admitted as producer support (see the case below).
    expect(METRIC_COMPARABILITY_REGISTRY.profit_factor.sample_basis_values).toEqual(["closing_deal_rows"]);
    expect(METRIC_COMPARABILITY_REGISTRY.win_rate_percent.sample_basis_values).toEqual(["closing_deal_rows"]);
    expect([...METRIC_COMPARABILITY_REGISTRY.net_win_rate_percent.sample_basis_values])
      .toEqual(["paired_net_slices"]);
    // The two rates stay DISTINCT definitions over DISTINCT populations.
    expect(METRIC_COMPARABILITY_REGISTRY.win_rate_percent.formula_versions).not.toEqual(
      METRIC_COMPARABILITY_REGISTRY.net_win_rate_percent.formula_versions,
    );
    expect(METRIC_COMPARABILITY_REGISTRY.net_win_rate_percent.count_basis).toBe("paired_net_slices");
    // There is deliberately NO registered drawdown metric: no rich twin is invented for
    // the summary's drawdown pair.
    expect(registeredMetric("max_drawdown_percent")).toBeNull();
    expect(registeredMetric("measured_window_days")).toBeNull();
    expect(registeredMetric("invented_metric")).toBeNull();

    const left = side("invented_metric", { value: 1 });
    const right = side("invented_metric", { value: 2 }, { role: "final_oos" });
    const row = compareMetricPair("invented_metric", left.item, right.item, left.snapshot, right.snapshot);
    expect(row.status).toBe("not_comparable");
    expect(row.reason).toBe("metric_identifier_not_registered");
    expect(row.delta).toBeNull();
    expect(row.left.value).toBe(1);
    expect(row.right.value).toBe(2);
  });

  it("names an identifier mismatch instead of differencing two different metrics", () => {
    const left = side("net_profit");
    const right = side("profit_factor", {}, { role: "final_oos" });
    expect(compareMetricPair("net_profit", left.item, right.item, left.snapshot, right.snapshot).reason)
      .toBe("metric_identifier_mismatch");
  });

  it("pins the REQUESTED identifier on EACH side, not merely the two sides against each other", () => {
    // Both sides agree with EACH OTHER, and every other pin still matches the requested
    // metric's own registry -- so an equality-only check would happily difference this
    // pair while rendering it under an identifier neither payload declares.
    const renamed = (item) => ({ ...item, identifier: "net_win_rate_percent" });
    const left = side("win_rate_percent", { value: 38.5 });
    const right = side("win_rate_percent", { value: 40 }, { role: "final_oos" });
    const bothRenamed = compareMetricPair("win_rate_percent", renamed(left.item), renamed(right.item), left.snapshot, right.snapshot);
    expect(bothRenamed.status).toBe("not_comparable");
    expect(bothRenamed.reason).toBe("metric_identifier_mismatch");
    expect(bothRenamed.delta).toBeNull();
    // ...and ONE side alone is the same refusal, whichever side it is.
    expect(compareMetricPair("win_rate_percent", left.item, renamed(right.item), left.snapshot, right.snapshot).reason)
      .toBe("metric_identifier_mismatch");
    expect(compareMetricPair("win_rate_percent", renamed(left.item), right.item, left.snapshot, right.snapshot).reason)
      .toBe("metric_identifier_mismatch");
    // The UNCHANGED pair is the control: same payloads, identifier left alone.
    const control = compareMetricPair("win_rate_percent", left.item, right.item, left.snapshot, right.snapshot);
    expect(control.status).toBe("comparable");
    expect(control.delta).toBeCloseTo(1.5, 10);
  });

  it.each([
    ["unit", { unit: "percent" }, "metric_unit_mismatch"],
    ["source", { source: "native_mt5" }, "metric_source_mismatch"],
    ["basis", { basis: "signed_economics" }, "metric_basis_mismatch"],
    ["formula_version", { formula_version: "reporting-integrity-v1" }, "metric_formula_version_mismatch"],
    ["curve_basis", { curve_basis: "equity" }, "metric_curve_basis_mismatch"],
    ["count_basis", { count_basis: "paired_net_slices" }, "metric_count_basis_mismatch"],
    ["window_basis", { window_basis: "partial_window" }, "metric_window_basis_mismatch"],
  ])("refuses a %s mutation on EITHER side, independently", (_field, mutation, reason) => {
    // LEFT mutated: the correct right side never excuses it.
    const left = pairFor("profit_factor", { value: 1.5, ...mutation }, { value: 2.0 });
    expect(left.row.status).toBe("not_comparable");
    expect(left.row.reason).toBe(reason);
    expect(left.row.delta).toBeNull();
    expect(left.row.left.value).toBe(1.5);
    expect(left.row.right.value).toBe(2.0);

    // RIGHT mutated with the left side correct: the old left-only pinning would have
    // accepted this pair, so each side is validated against the registry on its own.
    const right = pairFor("profit_factor", { value: 1.5 }, { value: 2.0, ...mutation });
    expect(right.row.status).toBe("not_comparable");
    expect(right.row.reason).toBe(reason);
    expect(right.row.delta).toBeNull();
    expect(right.row.left.value).toBe(1.5);
    expect(right.row.right.value).toBe(2.0);
  });

  it("refuses a sample population the metric does not declare, on either side", () => {
    const leftMutated = pairFor("profit_factor", { value: 1.5, sample_basis: "paired_net_slices" }, { value: 2.0 });
    expect(leftMutated.row.reason).toBe("metric_sample_basis_mismatch");
    const rightMutated = pairFor("profit_factor", { value: 1.5 }, { value: 2.0, sample_basis: "paired_net_slices" });
    expect(rightMutated.row.reason).toBe("metric_sample_basis_mismatch");
    // Agreeing on an unsupported token is still not a contract.
    const bothInvented = pairFor("profit_factor", { value: 1.5, sample_basis: "custom_population" }, { value: 2.0, sample_basis: "custom_population" });
    expect(bothInvented.row.reason).toBe("metric_sample_basis_mismatch");
    // A missing declaration is not a supported declaration either.
    const missing = pairFor("profit_factor", { value: 1.5, sample_basis: undefined }, { value: 2.0, sample_basis: undefined }, {}, {});
    expect(missing.row.reason).toBe("metric_sample_basis_mismatch");

    // The gross rate pins one population.
    expect(pairFor("win_rate_percent", { value: 100 }, { value: 40 }).row.status).toBe("comparable");
    expect(pairFor("win_rate_percent", { value: 100 }, { value: 40, sample_basis: "not_applicable" }).row.reason)
      .toBe("metric_sample_basis_mismatch");

    // The net rate's supported set is the paired slice ALONE. The contract's own "no
    // sample" declaration (`not_applicable`, which it ties to a null sample size) is not a
    // population an AVAILABLE rate was measured over, so an available value declaring it
    // is refused as unsupported metadata instead of being admitted as producer support.
    expect(METRIC_COMPARABILITY_REGISTRY.net_win_rate_percent.sample_basis_values).toEqual(["paired_net_slices"]);
    const netSame = pairFor("net_win_rate_percent", { value: 58.5 }, { value: 44.5 });
    expect(netSame.row.status).toBe("comparable");
    expect(netSame.row.delta).toBeCloseTo(-14, 10);
    const netNoSample = pairFor("net_win_rate_percent", { value: 58.5, sample_size: null, sample_basis: "not_applicable" }, { value: 44.5, sample_size: null, sample_basis: "not_applicable" });
    expect(netNoSample.row.status).toBe("not_comparable");
    expect(netNoSample.row.reason).toBe("metric_sample_basis_mismatch");
    // Both originals survive: the refusal never rewrites a value.
    expect(netNoSample.row.left.value).toBe(58.5);
    expect(netNoSample.row.right.value).toBe(44.5);
    expect(pairFor("net_win_rate_percent", { value: 58.5 }, { value: 44.5, sample_size: null, sample_basis: "not_applicable" }).row.reason)
      .toBe("metric_sample_basis_mismatch");
    expect(pairFor("net_win_rate_percent", { value: 58.5, sample_basis: "closing_deal_rows" }, { value: 44.5, sample_basis: "closing_deal_rows" }).row.reason)
      .toBe("metric_sample_basis_mismatch");

    // A metric whose population the contract does not fix still refuses a partial
    // declaration, while two identical omissions stay undecided-but-untouched.
    const partial = pairFor("net_profit", { value: 10, sample_basis: "closing_deal_rows" }, { value: 20, sample_basis: undefined });
    expect(partial.row.reason).toBe("metric_sample_basis_not_declared");
  });

  it.each(SAMPLE_SIZE_REFUSAL_CASES)("refuses a fixed population carrying %s on either side", (label, overrides) => {
    // The contract ties a supported non-`not_applicable` population to a MEASURED size, so
    // a size that is not a non-null nonnegative integer leaves the producer population NOT
    // EVIDENCED: no delta, and both originals stay visible.
    const rightSide = pairFor("net_win_rate_percent", { value: 58.5 }, { value: 44.5, ...overrides });
    expect(rightSide.row.status, label).toBe("not_comparable");
    expect(rightSide.row.reason, label).toBe("metric_sample_size_not_evidenced_on_right");
    expect(rightSide.row.delta, label).toBeNull();
    expect(rightSide.row.left.value, label).toBe(58.5);
    expect(rightSide.row.right.value, label).toBe(44.5);
    const leftSide = pairFor("net_win_rate_percent", { value: 58.5, ...overrides }, { value: 44.5 });
    expect(leftSide.row.reason, label).toBe("metric_sample_size_not_evidenced_on_left");
    // The gross rate and the profit factor pin the SAME rule, on the same contract.
    expect(pairFor("win_rate_percent", { value: 50 }, { value: 40, ...overrides }).row.reason, label)
      .toBe("metric_sample_size_not_evidenced_on_right");
    expect(pairFor("profit_factor", { value: 1.5 }, { value: 2.0, ...overrides }).row.reason, label)
      .toBe("metric_sample_size_not_evidenced_on_right");
  });

  it("allows DIFFERENT measured Ns on the two sides of a fixed population", () => {
    const row = pairFor("net_win_rate_percent", { value: 44.5, sample_size: 4 }, { value: 58.5, sample_size: 12 });
    expect(row.row.status).toBe("comparable");
    expect(row.row.delta).toBeCloseTo(14, 10);
    expect(row.row.deltaUnit).toBe("percentage_points");
    // The Ns are never pooled, averaged or required to match.
    expect(row.row.left.sample_size).toBe(4);
    expect(row.row.right.sample_size).toBe(12);
  });

  it("refuses two sides that AGREE on a mutated net-rate definition", () => {
    // The gross formula on both sides: agreeing with each other does not make an
    // unregistered definition registered, and the same holds for the population token and
    // the unit.
    const formula = pairFor("net_win_rate_percent", { value: 58.5, formula_version: "performance-summary-v1" }, { value: 44.5, formula_version: "performance-summary-v1" });
    expect(formula.row.status).toBe("not_comparable");
    expect(formula.row.reason).toBe("metric_formula_version_mismatch");
    const basis = pairFor("net_win_rate_percent", { value: 58.5, sample_basis: "custom_population" }, { value: 44.5, sample_basis: "custom_population" });
    expect(basis.row.reason).toBe("metric_sample_basis_mismatch");
    const unit = pairFor("net_win_rate_percent", { value: 58.5, unit: "days" }, { value: 44.5, unit: "days" });
    expect(unit.row.reason).toBe("metric_unit_mismatch");
  });

  it("refuses the REAL captured net-rate state by its own reason and keeps both gross and net ids", () => {
    // The shape a fresh capture actually published for `net_win_rate_percent`: an
    // INCONCLUSIVE value, a null sample size and the contract's "no sample" declaration.
    // That is NOT evidence of an available numeric population, so it is refused by the
    // VALUE check -- never upgraded to a measurement, never given a population this view
    // invented, and never compared against the gross rate.
    const captured = pairFor("net_win_rate_percent", {
      value: null, status: "inconclusive", reason: "ambiguous_pairing_attribution",
      sample_size: null, sample_basis: "not_applicable",
    }, {
      value: null, status: "inconclusive", reason: "ambiguous_pairing_attribution",
      sample_size: null, sample_basis: "not_applicable",
    });
    expect(captured.row.status).toBe("not_comparable");
    expect(captured.row.reason).toBe("value_not_available_on_left:inconclusive");
    expect(captured.row.delta).toBeNull();
    // Both originals stay visible, with their own null value and their own reason.
    expect(captured.row.left.value).toBeNull();
    expect(captured.row.left.reason).toBe("ambiguous_pairing_attribution");
    expect(captured.row.right.value).toBeNull();
    expect(captured.row.right.reason).toBe("ambiguous_pairing_attribution");
    // The gross and net rates stay DISTINCT identifiers over DISTINCT populations, both
    // measured over the full report window -- no substitution, no rebasing.
    expect(METRIC_COMPARABILITY_REGISTRY.win_rate_percent).not.toBe(METRIC_COMPARABILITY_REGISTRY.net_win_rate_percent);
    expect(METRIC_COMPARABILITY_REGISTRY.win_rate_percent.count_basis).toBe("closing_deal_rows");
    expect(METRIC_COMPARABILITY_REGISTRY.net_win_rate_percent.count_basis).toBe("paired_net_slices");
    expect(METRIC_COMPARABILITY_REGISTRY.win_rate_percent.window_basis).toBe("full_report_window");
    expect(METRIC_COMPARABILITY_REGISTRY.net_win_rate_percent.window_basis).toBe("full_report_window");
    // And a measured zero over the supported population is still a value: the SYNTHETIC
    // counterfactual below is labelled as such, it is not a captured result.
    const syntheticZero = pairFor("net_win_rate_percent", { value: 0, sample_size: 4 }, { value: 12.5, sample_size: 8 });
    expect(syntheticZero.row.status).toBe("comparable");
    expect(syntheticZero.row.delta).toBeCloseTo(12.5, 10);
    expect(syntheticZero.row.deltaUnit).toBe("percentage_points");
  });

  it.each([
    ["schema_version", 2, "unsupported_schema_version_on_right"],
    ["calculation_version", "backtest-snapshot-v2", "unsupported_calculation_version_on_right"],
    ["rich_calculation_version", "backtest-rich-v2", "unsupported_rich_version_on_right"],
  ])("refuses a pair whose %s is not the supported one", (field, value, reason) => {
    const left = side("profit_factor", { value: 1.5 });
    const right = side("profit_factor", { value: 2.0 }, { role: "final_oos" });
    right.snapshot.identity[field] = value;
    expect(snapshotVersionRefusal(left.snapshot, right.snapshot)).toBe(reason);
    const row = compareMetricPair("profit_factor", left.item, right.item, left.snapshot, right.snapshot);
    expect(row.reason).toBe(reason);
    expect(row.delta).toBeNull();
  });

  it.each(CONTEXT_REFUSAL_CASES)(
    "refuses the required-context case %s with its own reason",
    (label, identifier, leftContext, rightContext, reason) => {
      const value = identifier === "profit_factor" ? 1.5 : 50;
      const left = side(identifier, { value }, { role: "selected_is", ...leftContext });
      const right = side(identifier, { value: value + 0.5 }, { role: "final_oos", ...rightContext });
      const row = compareMetricPair(identifier, left.item, right.item, left.snapshot, right.snapshot);
      expect(row.status, label).toBe("not_comparable");
      expect(row.reason, label).toBe(reason);
      expect(row.left, label).toBeTruthy();
      expect(row.right, label).toBeTruthy();
    },
  );

  it("leaves a rate comparable when only an UNREQUIRED fact is unavailable", () => {
    // A rate needs no currency, so an unavailable currency leaves it comparable; and it
    // needs no capital either, which nothing here reads.
    const noCurrencyLeft = side("win_rate_percent", { value: 50 }, { currency: null });
    const noCurrencyRight = side("win_rate_percent", { value: 40 }, { role: "final_oos", currency: null });
    expect(compareMetricPair("win_rate_percent", noCurrencyLeft.item, noCurrencyRight.item, noCurrencyLeft.snapshot, noCurrencyRight.snapshot).status)
      .toBe("comparable");
  });

  it("compares parameters STRUCTURALLY and refuses overflow anywhere in the tree", () => {
    const ordered = side("profit_factor", { value: 1.5 });
    const reordered = side("profit_factor", { value: 2.0 }, {
      role: "final_oos",
      parametersJson: parameters({ InpSymbol: "EURUSD", InpExitPeriod: 20, InpEntryPeriod: 20 }),
    });
    expect(compareMetricPair("profit_factor", ordered.item, reordered.item, ordered.snapshot, reordered.snapshot).delta)
      .toBeCloseTo(0.5, 10);

    // Nested objects and arrays compare by content, not by key order.
    const nested = side("profit_factor", { value: 1.5 }, {
      parametersJson: parameters({ InpGrid: { fast: [10, 20], slow: 200 }, InpRisk: { kind: "fixed_cash_risk", value: 50 } }),
    });
    const nestedReordered = side("profit_factor", { value: 2.0 }, {
      role: "final_oos",
      parametersJson: parameters({ InpRisk: { value: 50, kind: "fixed_cash_risk" }, InpGrid: { slow: 200, fast: [10, 20] } }),
    });
    expect(compareMetricPair("profit_factor", nested.item, nestedReordered.item, nested.snapshot, nestedReordered.snapshot).status)
      .toBe("comparable");
    const nestedDifferent = side("profit_factor", { value: 2.0 }, {
      role: "final_oos",
      parametersJson: parameters({ InpGrid: { fast: [10, 25], slow: 200 }, InpRisk: { kind: "fixed_cash_risk", value: 50 } }),
    });
    expect(compareMetricPair("profit_factor", nested.item, nestedDifferent.item, nested.snapshot, nestedDifferent.snapshot).reason)
      .toBe("required_context_mismatch:parameters_json");

    // THE PRECEDENCE, stated where it matters: this fact is JSON OBJECT TEXT, so its own
    // structure decides between the two refusals. `null` is a JSON value that is not an
    // object -- it is MALFORMED, never "unavailable" -- while an ABSENT declaration is
    // unavailable and names itself as such. The malformed shapes live in their own table,
    // iterated with `it.each`, so none of them is exercised behind another's early failure.

    // A declared object where the contract carries JSON text, an absent declaration and
    // an untraceable one are each refused by name.
    const objectValue = side("profit_factor", { value: 2.0 }, { role: "final_oos", parametersJson: fact({ InpEntryPeriod: 20 }) });
    expect(compareMetricPair("profit_factor", ordered.item, objectValue.item, ordered.snapshot, objectValue.snapshot).reason)
      .toBe("required_context_untyped:parameters_json");
    const missing = side("profit_factor", { value: 2.0 }, { role: "final_oos", parametersJson: absentFact("current_candidate_parameters_are_not_this_run_evidence") });
    expect(compareMetricPair("profit_factor", ordered.item, missing.item, ordered.snapshot, missing.snapshot).reason)
      .toBe("required_context_unavailable:parameters_json");
    const untraceable = side("profit_factor", { value: 2.0 }, { role: "final_oos", parametersJson: { ...parameters(PARAMETERS), source_ref: null } });
    expect(compareMetricPair("profit_factor", ordered.item, untraceable.item, ordered.snapshot, untraceable.snapshot).reason)
      .toBe("required_context_untraceable:parameters_json");

    // The JSON text `null`, spelled out on its own: MALFORMED, and not the unavailable
    // declaration an earlier precedence would have reported it as.
    const nullText = side("profit_factor", { value: 2.0 }, { role: "final_oos", parametersJson: fact("null") });
    expect(compareMetricPair("profit_factor", ordered.item, nullText.item, ordered.snapshot, nullText.snapshot).reason)
      .toBe("required_context_malformed:parameters_json");
  });

  it.each(PARAMETER_TEXT_REFUSALS)(
    "refuses the parameters declaration %s as MALFORMED on either side",
    (_label, text) => {
      const ordered = side("profit_factor", { value: 1.5 });
      const reordered = side("profit_factor", { value: 2.0 }, {
        role: "final_oos",
        parametersJson: parameters({ InpSymbol: "EURUSD", InpExitPeriod: 20, InpEntryPeriod: 20 }),
      });
      const broken = side("profit_factor", { value: 2.0 }, { role: "final_oos", parametersJson: fact(text) });
      expect(compareMetricPair("profit_factor", ordered.item, broken.item, ordered.snapshot, broken.snapshot).reason, text)
        .toBe("required_context_malformed:parameters_json");
      // The same broken declaration on the LEFT refuses identically.
      const brokenLeft = side("profit_factor", { value: 1.5 }, { parametersJson: fact(text) });
      expect(compareMetricPair("profit_factor", brokenLeft.item, reordered.item, brokenLeft.snapshot, reordered.snapshot).reason, text)
        .toBe("required_context_malformed:parameters_json");
    },
  );

  it("allows distinct legitimate sample sizes and windows, and shows SYNTHETIC percentage-point counterfactuals in BOTH directions", () => {
    const ratioLeft = side("profit_factor", { value: 1.5, sample_size: 10 }, { summary: summaryFixture({ from: "2022-01-01", to: "2024-12-31" }) });
    const ratioRight = side("profit_factor", { value: 2.0, sample_size: 250 }, { role: "final_oos", summary: summaryFixture({ from: "2025-01-01", to: "2025-06-30" }) });
    const ratio = compareMetricPair("profit_factor", ratioLeft.item, ratioRight.item, ratioLeft.snapshot, ratioRight.snapshot);
    expect(ratio.status).toBe("comparable");
    expect(ratio.delta).toBeCloseTo(0.5, 10);
    expect(ratio.deltaUnit).toBe("ratio");

    const grossUp = pairFor("win_rate_percent", { value: 38.5, sample_size: 400 }, { value: 100, sample_size: 2 });
    expect(grossUp.row.delta).toBeCloseTo(61.5, 10);
    expect(grossUp.row.deltaUnit).toBe("percentage_points");
    const grossDown = pairFor("win_rate_percent", { value: 100, sample_size: 2 }, { value: 38.5, sample_size: 400 });
    expect(grossDown.row.delta).toBeCloseTo(-61.5, 10);
    expect(grossDown.row.deltaUnit).toBe("percentage_points");

    const netUp = pairFor("net_win_rate_percent", { value: 44.5, sample_size: 4 }, { value: 58.5, sample_size: 12 });
    expect(netUp.row.delta).toBeCloseTo(14, 10);
    expect(netUp.row.deltaUnit).toBe("percentage_points");
    const netDown = pairFor("net_win_rate_percent", { value: 58.5, sample_size: 12 }, { value: 44.5, sample_size: 4 });
    expect(netDown.row.delta).toBeCloseTo(-14, 10);
    expect(netDown.row.deltaUnit).toBe("percentage_points");
  });

  it.each(CUMULATIVE_REFUSAL_CASES)(
    "refuses the cumulative delta of %s with observation_basis_not_proven",
    (label, identifier, leftOverrides, rightOverrides) => {
      // Both sides declare the SAME measured window, and the originals include a measured
      // zero: none of that proves the matched basis a cumulative delta needs, so the
      // difference stays refused while both originals stay visible.
      const leftSnapshot = cumulativeSnapshot("selected_is", identifier, leftOverrides);
      const rightSnapshot = cumulativeSnapshot("final_oos", identifier, rightOverrides);
      const left = registeredMetricFixture(identifier, leftOverrides);
      const right = registeredMetricFixture(identifier, rightOverrides);
      const row = compareMetricPair(identifier, left, right, leftSnapshot, rightSnapshot);
      expect(row.status, label).toBe("not_comparable");
      expect(row.reason, label).toBe(OBSERVATION_BASIS_NOT_PROVEN);
      expect(row.delta, label).toBeNull();
      expect(row.left.value, label).toBe(leftOverrides.value);
      expect(row.right.value, label).toBe(rightOverrides.value);
    },
  );

  it("does not establish an observation basis from equal available windows, clocks and denominators", () => {
    // ONE combined fixture: an AVAILABLE exposure denominator with the SAME value, the
    // SAME declared window bounds, the SAME clock declaration and the SAME window length
    // on both sides.
    const left = exposureSnapshot("selected_is");
    const right = exposureSnapshot("final_oos");
    expect(snapshotMetric(left, "measured_window_days").status).toBe("available");
    expect(snapshotMetric(right, "measured_window_days").status).toBe("available");
    expect(snapshotMetric(left, "measured_window_days").value).toBe(730);
    expect(snapshotMetric(right, "measured_window_days").value).toBe(730);
    expect(declaredWindow(left).clock).toBe(declaredWindow(right).clock);
    expect(declaredWindow(left).from).toBe(declaredWindow(right).from);
    expect(declaredWindow(left).to).toBe(declaredWindow(right).to);
    // That equal clock is the report's OWN broker-naive clock, so even the overlap stays
    // undetermined on that basis: no date string is read as an instant here.
    expect(windowOverlap(left, right).determined).toBe(false);
    expect(windowOverlap(left, right).reason).toBe("window_overlap_not_determined:unsupported_clock_basis");
  });

  it.each([
    ["net_profit", 1000],
    ["completed_trade_count", 61],
    ["orphan_count", 0],
  ])("refuses the %s delta even over that equal-denominator fixture", (identifier, value) => {
    const left = exposureSnapshot("selected_is");
    const right = exposureSnapshot("final_oos");
    const row = compareMetricPair(
      identifier,
      registeredMetricFixture(identifier, { value }),
      registeredMetricFixture(identifier, { value }),
      left,
      right,
    );
    expect(row.status).toBe("not_comparable");
    expect(row.reason).toBe(OBSERVATION_BASIS_NOT_PROVEN);
    expect(row.delta).toBeNull();
    expect(row.left.value).toBe(value);
    expect(row.right.value).toBe(value);
  });

  it("requires a KNOWN, EQUAL currency before a monetary amount is even reached", () => {
    // Two unknowns never become a monetary delta, and neither does one known side; a VALID
    // mismatch is declared with two AVAILABLE, typed, traceable currencies.
    const unknownCurrency = side("net_profit", { value: 1000 }, { currency: null });
    const unknownOther = side("net_profit", { value: 1000 }, { role: "final_oos", currency: null });
    expect(compareMetricPair("net_profit", unknownCurrency.item, unknownOther.item, unknownCurrency.snapshot, unknownOther.snapshot).reason)
      .toBe("required_context_unavailable:currency");
    const knownLeft = side("net_profit", { value: 1000 }, { currency: fact("USD") });
    const unknownRight = side("net_profit", { value: 1000 }, { role: "final_oos", currency: null });
    expect(compareMetricPair("net_profit", knownLeft.item, unknownRight.item, knownLeft.snapshot, unknownRight.snapshot).reason)
      .toBe("required_context_unavailable:currency");
    const mismatchedCurrency = side("net_profit", { value: 1000 }, { currency: fact("USD") });
    const mismatchedOther = side("net_profit", { value: 1000 }, { role: "final_oos", currency: fact("EUR") });
    const mismatched = compareMetricPair("net_profit", mismatchedCurrency.item, mismatchedOther.item, mismatchedCurrency.snapshot, mismatchedOther.snapshot);
    expect(mismatched.status).toBe("not_comparable");
    expect(mismatched.reason).toBe("required_context_mismatch:currency");
    // Both originals survive the refusal, each with its own measured value.
    expect(mismatched.left.value).toBe(1000);
    expect(mismatched.right.value).toBe(1000);
  });

  it.each(PROVENANCE_MISMATCH_CASES)("refuses the declared provenance identity %s when it differs", (key, leftValue, rightValue) => {
    const left = side("profit_factor", { value: 1.5 }, { extra: { [key]: fact(leftValue) } });
    const right = side("profit_factor", { value: 2.0 }, { role: "final_oos", extra: { [key]: fact(rightValue) } });
    const row = compareMetricPair("profit_factor", left.item, right.item, left.snapshot, right.snapshot);
    expect(row.status).toBe("not_comparable");
    expect(row.reason).toBe(`declared_provenance_mismatch:${key}`);
    expect(row.delta).toBeNull();
    // Both originals survive a provenance refusal.
    expect(row.left.value).toBe(1.5);
    expect(row.right.value).toBe(2.0);
    // ...and the same difference mirrored makes no difference to the refusal.
    expect(compareMetricPair("profit_factor", right.item, left.item, right.snapshot, left.snapshot).reason)
      .toBe(`declared_provenance_mismatch:${key}`);
  });

  it.each(PROVENANCE_DEFECT_CASES)("refuses the provenance declaration with %s instead of erasing it", (label, declared, reason) => {
    const declaredSide = side("profit_factor", { value: 1.5 }, { extra: { dataset_identity: fact("dataset:eurusd-m1-2024") } });
    const defectiveSide = side("profit_factor", { value: 2.0 }, { role: "final_oos", extra: { dataset_identity: declared } });
    const row = compareMetricPair("profit_factor", declaredSide.item, defectiveSide.item, declaredSide.snapshot, defectiveSide.snapshot);
    expect(row.status, label).toBe("not_comparable");
    expect(row.reason, label).toBe(reason);
    expect(row.delta, label).toBeNull();
    // Both originals survive the refusal: it never rewrites a metric value.
    expect(row.left.value, label).toBe(1.5);
    expect(row.right.value, label).toBe(2.0);
    // The same defective declaration on the LEFT refuses identically.
    const mirrored = side("profit_factor", { value: 1.5 }, { extra: { dataset_identity: declared } });
    const otherRight = side("profit_factor", { value: 2.0 }, { role: "final_oos", extra: { dataset_identity: fact("dataset:xauusd-m5-2025") } });
    expect(compareMetricPair("profit_factor", mirrored.item, otherRight.item, mirrored.snapshot, otherRight.snapshot).reason, label)
      .toBe(reason);
  });

  it("refuses a one-sided provenance declaration whose counterpart is genuinely absent", () => {
    const declared = side("profit_factor", { value: 1.5 }, { extra: { code_identity: fact("code:mine") } });
    // The counterpart is not carried at all.
    const notCarried = side("profit_factor", { value: 2.0 }, { role: "final_oos" });
    expect(compareMetricPair("profit_factor", declared.item, notCarried.item, declared.snapshot, notCarried.snapshot).reason)
      .toBe("declared_provenance_missing_counterpart:code_identity");
    // The counterpart is carried but genuinely unavailable, with no value at all.
    const unavailable = side("profit_factor", { value: 2.0 }, { role: "final_oos", extra: { code_identity: absentFact("code_identity_is_not_evidenced_by_this_run") } });
    expect(compareMetricPair("profit_factor", declared.item, unavailable.item, declared.snapshot, unavailable.snapshot).reason)
      .toBe("declared_provenance_missing_counterpart:code_identity");
    // ...and mirrored: the declaration on the RIGHT with no counterpart on the left.
    expect(compareMetricPair("profit_factor", notCarried.item, declared.item, notCarried.snapshot, declared.snapshot).reason)
      .toBe("declared_provenance_missing_counterpart:code_identity");
  });

  it("leaves a genuinely absent identity on BOTH sides optional, with its own disclosure", () => {
    // Neither run carries the identity at all: the comparison proceeds, and nothing here
    // upgrades that absence into an agreement or an authentication.
    const left = side("profit_factor", { value: 1.5 });
    const right = side("profit_factor", { value: 2.0 }, { role: "final_oos" });
    const row = compareMetricPair("profit_factor", left.item, right.item, left.snapshot, right.snapshot);
    expect(row.status).toBe("comparable");
    expect(row.reason).toBe("declared_definition_and_context_agree");
    // An EXPLICIT absence on both sides (unavailable, no value) is the same optional
    // absence -- and each payload keeps its OWN unavailable fact with its OWN reason,
    // which is the disclosure the page renders per run.
    const leftAbsent = side("profit_factor", { value: 1.5 }, { extra: { dataset_identity: absentFact("dataset_identity_is_not_evidenced_by_this_run") } });
    const rightAbsent = side("profit_factor", { value: 2.0 }, { role: "final_oos", extra: { dataset_identity: absentFact("dataset_identity_is_not_evidenced_by_this_run") } });
    const both = compareMetricPair("profit_factor", leftAbsent.item, rightAbsent.item, leftAbsent.snapshot, rightAbsent.snapshot);
    expect(both.status).toBe("comparable");
    expect(both.reason).toBe("declared_definition_and_context_agree");
    expect(leftAbsent.snapshot.context.dataset_identity).toEqual({
      value: null, status: "unavailable",
      reason: "dataset_identity_is_not_evidenced_by_this_run", source_ref: null,
    });
    expect(rightAbsent.snapshot.context.dataset_identity.status).toBe("unavailable");
  });

  it("accepts two declared, traceable identities that are EQUAL -- as equality only", () => {
    const left = side("profit_factor", { value: 1.5 }, { extra: { dataset_identity: fact("dataset:same") } });
    const right = side("profit_factor", { value: 2.0 }, { role: "final_oos", extra: { dataset_identity: fact("dataset:same") } });
    const row = compareMetricPair("profit_factor", left.item, right.item, left.snapshot, right.snapshot);
    expect(row.status).toBe("comparable");
    // The decision names the contract pins it agreed on, and claims no authentication of
    // the identity itself.
    expect(row.reason).toBe("declared_definition_and_context_agree");
    expect(row.reason).not.toContain("authentication");
  });

  it.each(VALUE_REFUSAL_CASES)(
    "refuses the %s of a metric without inventing a measurement",
    (label, mutation, reason) => {
      const base = side("win_rate_percent", { value: 50 });
      const other = side("win_rate_percent", mutation, { role: "final_oos" });
      const row = compareMetricPair("win_rate_percent", base.item, other.item, base.snapshot, other.snapshot);
      expect(row.reason, label).toBe(reason);
      expect(row.delta, label).toBeNull();
      // The unavailability is a refusal, never a measured zero.
      if (mutation.status) expect(row.right.value, label).toBeNull();
      // ...while the measured side keeps its own value.
      expect(row.left.value, label).toBe(50);
    },
  );

  it("keeps a measured zero comparable and refuses out-of-domain values", () => {
    const base = side("win_rate_percent", { value: 50 });
    // A measured ZERO is a value: it is comparable and it stays zero.
    const zero = pairFor("win_rate_percent", { value: 0 }, { value: 0 });
    expect(zero.row.status).toBe("comparable");
    expect(zero.row.delta).toBe(0);
    // A count must be a nonnegative integer and a ratio cannot be negative.
    expect(pairFor("completed_trade_count", { value: 61 }, { value: 1.5 }).row.reason)
      .toBe("value_outside_declared_domain_on_right");
    expect(pairFor("profit_factor", { value: 1.5 }, { value: -1 }).row.reason)
      .toBe("value_outside_declared_domain_on_right");
    // A negative ratio delta is a real descriptive reading in the other direction.
    expect(pairFor("profit_factor", { value: 1.25 }, { value: 0 }).row.delta).toBeCloseTo(-1.25, 10);
    // A missing metric on one side is its own refusal.
    expect(compareMetricPair("profit_factor", null, base.item, base.snapshot, base.snapshot).reason).toBe("metric_absent_on_left");
  });

  it("keeps both summary originals and lists every declared summary field once", () => {
    const { left, right } = summaryPair();
    const rows = comparisonSummary(left, right);
    expect(rows.map((row) => row.field)).toEqual(SUMMARY_FIELD_REFUSALS.map(([field]) => field));
    // Both originals are retained for every field, and NO field is ever a delta: the
    // per-field reason is asserted independently, one case per field, below.
    for (const row of rows) {
      expect(row.status, row.field).toBe("not_comparable");
      expect(row.delta, row.field).toBeNull();
      expect(row.left, row.field).toBeTruthy();
      expect(row.right, row.field).toBeTruthy();
    }
  });

  it.each(SUMMARY_FIELD_REFUSALS)("refuses the summary field %s difference by name", (field, reason) => {
    const { left, right } = summaryPair();
    const row = comparisonSummary(left, right).find((item) => item.field === field);
    expect(row.status).toBe("not_comparable");
    expect(row.reason).toBe(reason);
    expect(row.delta).toBeNull();
    // Both originals stay visible, each in its own column.
    expect(row.left).toBeTruthy();
    expect(row.right).toBeTruthy();
  });

  it.each(SUMMARY_FIELD_REFUSALS)("reports the unavailable summary side for the field %s", (field) => {
    const { right } = summaryPair();
    const missing = comparisonSummary(snapshotFixture({ summary: summaryFixture({ available: false }) }), right);
    expect(missing.map((row) => row.field)).toEqual(SUMMARY_FIELD_REFUSALS.map(([item]) => item));
    const row = missing.find((item) => item.field === field);
    expect(row.reason).toContain("summary_unavailable_on_left:");
    expect(row.left).toBeNull();
    expect(row.right).toBeTruthy();
  });

  it("decides window overlap only from validated bounds on one supported clock basis", () => {
    const base = snapshotFixture({ role: "selected_is", summary: summaryFixture({ windowStatus: "unavailable" }) });
    const other = snapshotFixture({ role: "final_oos", summary: summaryFixture({ windowStatus: "unavailable" }) });
    const disjointLeft = configuredWindow(base, "2022-01-01T00:00:00Z", "2024-12-31T00:00:00Z");
    const disjointRight = configuredWindow(other, "2025-01-01T00:00:00Z", "2025-06-30T00:00:00Z");
    const disjoint = windowOverlap(disjointLeft, disjointRight);
    expect(disjoint.determined).toBe(true);
    expect(disjoint.overlap).toBe(false);
    expect(disjoint.basis).toBe("explicit_offset");
    expect(disjoint.clocks).toEqual(["declared_campaign_window_utc", "declared_campaign_window_utc"]);
    expect(disjoint.reason).toBe("declared_bounds_resolved_to_instants");

    const touching = windowOverlap(disjointLeft, configuredWindow(other, "2024-06-01T00:00:00Z", "2025-06-30T00:00:00Z"));
    expect(touching.determined).toBe(true);
    expect(touching.overlap).toBe(true);

    // A naive bound is used only when its own declared clock states a UTC contract, and
    // two SUPPORTED clock declarations on the same basis still agree.
    const naiveUtc = windowOverlap(
      configuredWindow(base, "2022-01-01", "2024-12-31"),
      configuredWindow(other, "2025-01-01", "2025-06-30"),
    );
    expect(naiveUtc.determined).toBe(true);
    expect(naiveUtc.basis).toBe("declared_utc_contract");
    expect(naiveUtc.overlap).toBe(false);
    const otherUtcToken = windowOverlap(disjointLeft, configuredWindow(other, "2025-01-01T00:00:00Z", "2025-06-30T00:00:00Z", "utc"));
    expect(otherUtcToken.determined).toBe(true);
    expect(otherUtcToken.overlap).toBe(false);

    // The summary's own measured window carries the broker-naive clock, so it is NOT a
    // supported basis and its date-only strings are never compared as text.
    const measured = windowOverlap(
      snapshotFixture({ role: "selected_is", summary: summaryFixture({ from: "2022-01-01", to: "2024-12-31" }) }),
      snapshotFixture({ role: "final_oos", summary: summaryFixture({ from: "2025-01-01", to: "2025-06-30" }) }),
    );
    expect(measured.determined).toBe(false);
    expect(measured.reason).toBe("window_overlap_not_determined:unsupported_clock_basis");
    expect(measured.overlap).toBeNull();

    // No window at all, on both sides and on one side.
    expect(windowOverlap(base, other).reason).toBe("window_overlap_not_determined:neither_run_declares_a_window");
    expect(windowOverlap(base, disjointRight).reason).toBe("window_overlap_not_determined:left_run_declares_no_window");
    expect(windowOverlap(disjointLeft, other).reason).toBe("window_overlap_not_determined:right_run_declares_no_window");

    // Reversed, malformed, non-finite, mixed-basis and missing bounds each stay undetermined.
    expect(windowOverlap(configuredWindow(base, "2025-01-01T00:00:00Z", "2024-01-01T00:00:00Z"), disjointRight).reason)
      .toBe("window_overlap_not_determined:reversed_bounds");
    expect(windowOverlap(configuredWindow(base, "not-a-date", "2024-01-01T00:00:00Z"), disjointRight).reason)
      .toBe("window_overlap_not_determined:invalid_bound_format");
    // An IMPOSSIBLE calendar component is refused by name rather than rolled forward: the
    // two cases below were reported as "not a finite instant" while a platform date parser
    // decided the calendar, which is exactly what this validation replaced.
    expect(windowOverlap(configuredWindow(base, "2024-13-45T99:99:99Z", "2024-01-01T00:00:00Z"), disjointRight).reason)
      .toBe("window_overlap_not_determined:invalid_calendar_component");
    expect(windowOverlap(configuredWindow(base, "2024-13-45", "2024-01-01"), disjointRight).reason)
      .toBe("window_overlap_not_determined:invalid_calendar_component");
    expect(windowOverlap(configuredWindow(base, "2022-01-01T00:00:00Z", "2024-12-31"), disjointRight).reason)
      .toBe("window_overlap_not_determined:mixed_bound_basis");
    expect(windowOverlap({ ...disjointLeft, context: { ...disjointLeft.context, configured_end: absentFact("window_end_not_evidenced") } }, disjointRight).reason)
      .toBe("window_overlap_not_determined:missing_bound");

    // An unknown or undeclared clock is never "the same unknown clock" on both sides.
    expect(windowOverlap(disjointLeft, configuredWindow(other, "2025-01-01T00:00:00Z", "2025-06-30T00:00:00Z", "broker_server_naive_unknown_offset")).reason)
      .toBe("window_overlap_not_determined:unsupported_clock_basis");
    const sentinelClock = configuredWindow(base, "2022-01-01T00:00:00Z", "2024-12-31T00:00:00Z", "unknown");
    expect(windowOverlap(sentinelClock, disjointRight).reason).toBe("window_overlap_not_determined:missing_clock_declaration");

    // Two windows resolved on DIFFERENT bases are not one basis.
    expect(windowOverlap(configuredWindow(base, "2022-01-01", "2024-12-31"), disjointRight).reason)
      .toBe("window_overlap_not_determined:no_matching_supported_clock_basis");
  });

  it("reads a configured bound and clock only from an AVAILABLE, TRACEABLE fact", () => {
    const base = snapshotFixture({ role: "selected_is", summary: summaryFixture({ windowStatus: "unavailable" }) });
    const other = snapshotFixture({ role: "final_oos", summary: summaryFixture({ windowStatus: "unavailable" }) });
    const right = configuredWindow(other, "2025-01-01T00:00:00Z", "2025-06-30T00:00:00Z");
    // Control: available AND traceable on both sides resolves.
    const control = windowOverlap(configuredWindow(base, "2022-01-01T00:00:00Z", "2024-12-31T00:00:00Z"), right);
    expect(control.determined).toBe(true);
    expect(control.overlap).toBe(false);

    // A FILLER -- a plausible-looking value copied beside an `unavailable` status --
    // declares nothing, so no overlap is computed from it.
    const fillers = (snapshot, from, to) => rawConfigured(snapshot, {
      from: fillerFact(from), to: fillerFact(to), clock: fillerFact("declared_campaign_window_utc"),
    });
    const fillerOverlap = windowOverlap(
      fillers(base, "2022-01-01T00:00:00Z", "2024-12-31T00:00:00Z"),
      fillers(other, "2025-01-01T00:00:00Z", "2025-06-30T00:00:00Z"),
    );
    expect(fillerOverlap.determined).toBe(false);
    expect(fillerOverlap.reason).toBe("window_overlap_not_determined:neither_run_declares_a_window");
    // Nothing of the filler is echoed back as a declared window either.
    expect(fillerOverlap.left).toBeNull();
    expect(fillerOverlap.right).toBeNull();
    expect(fillerOverlap.basis).toBeNull();
    expect(fillerOverlap.overlap).toBeNull();

    // AVAILABLE but UNTRACEABLE is not evidence: a bound nobody can locate leaves the
    // window without that bound.
    const untraceable = rawConfigured(base, {
      from: untraceableFact("2022-01-01T00:00:00Z"),
      to: untraceableFact("2024-12-31T00:00:00Z"),
      clock: fact("declared_campaign_window_utc"),
    });
    expect(windowOverlap(untraceable, right).reason).toBe("window_overlap_not_determined:missing_bound");

    // One real bound beside a filler one is a MISSING bound, not a resolved window.
    const mixed = rawConfigured(base, {
      from: fact("2022-01-01T00:00:00Z"),
      to: fillerFact("2024-12-31T00:00:00Z"),
      clock: fact("declared_campaign_window_utc"),
    });
    expect(windowOverlap(mixed, right).reason).toBe("window_overlap_not_determined:missing_bound");

    // A filler CLOCK is no clock declaration at all, even for otherwise real bounds.
    const fillerClock = rawConfigured(base, {
      from: fact("2022-01-01"), to: fact("2024-12-31"), clock: fillerFact("declared_campaign_window_utc"),
    });
    expect(windowOverlap(fillerClock, right).reason).toBe("window_overlap_not_determined:missing_clock_declaration");
  });

  it("requires the summary's measured window to carry its own window and clock reasons", () => {
    const undated = summaryFixture({ clock: "declared_campaign_window_utc", clockReason: "" });
    const declares = snapshotFixture({ role: "selected_is", summary: undated });
    const other = snapshotFixture({ role: "final_oos", summary: undated });
    // Without its own reason the window is an undated declaration, so it is not offered.
    expect(declaredWindow(declares)).toBeNull();
    expect(windowOverlap(declares, other).reason).toBe("window_overlap_not_determined:neither_run_declares_a_window");
    // With the reason restored, the SAME naive bound shape is readable on its declared UTC
    // contract -- and only then.
    const traceable = snapshotFixture({
      role: "selected_is",
      summary: summaryFixture({ clock: "declared_campaign_window_utc", from: "2022-01-01", to: "2024-12-31" }),
    });
    const otherTraceable = snapshotFixture({
      role: "final_oos",
      summary: summaryFixture({ clock: "declared_campaign_window_utc", from: "2025-01-01", to: "2025-06-30" }),
    });
    const overlap = windowOverlap(traceable, otherTraceable);
    expect(overlap.determined).toBe(true);
    expect(overlap.basis).toBe("declared_utc_contract");
    expect(overlap.overlap).toBe(false);
  });

  // A date-only bound is readable ONLY because the window's own clock declaration states a
  // supported, available, traceable UTC contract; the grammar never supplies an instant for
  // a bare date by itself. Each row is [label, from, to, the basis those bounds were read
  // on].
  const ACCEPTED_BOUNDS = [
    ["a date with no time, under a declared UTC clock", "2024-01-01", "2024-12-31", "declared_utc_contract"],
    ["a minute-precision time", "2024-01-01T00:30", "2024-12-31T00:30", "declared_utc_contract"],
    ["a second-precision time", "2024-01-01T00:30:45", "2024-12-31T00:30:45", "declared_utc_contract"],
    ["a one-digit fraction", "2024-01-01T00:30:45.5", "2024-12-31T00:30:45.5", "declared_utc_contract"],
    ["a two-digit fraction", "2024-01-01T00:30:45.05", "2024-12-31T00:30:45.05", "declared_utc_contract"],
    ["a three-digit fraction", "2024-01-01T00:30:45.123", "2024-12-31T00:30:45.123", "declared_utc_contract"],
    ["February 29 of a leap year", "2024-02-29", "2024-03-01", "declared_utc_contract"],
    ["February 29 of a 400-year leap year", "2000-02-29", "2000-03-01", "declared_utc_contract"],
    ["the last day of a 30-day month", "2024-04-30", "2024-05-01", "declared_utc_contract"],
    ["a lowercase zulu", "2024-01-01T00:00:00z", "2024-12-31T00:00:00z", "explicit_offset"],
    ["a zero offset", "2024-01-01T00:00:00+00:00", "2024-12-31T00:00:00+00:00", "explicit_offset"],
    ["a time with an offset and no seconds", "2024-01-01T00:30Z", "2024-12-31T00:30Z", "explicit_offset"],
    ["the largest supported positive offset", "2024-01-01T00:00:00+14:00", "2024-12-31T00:00:00+14:00", "explicit_offset"],
    ["the largest supported negative offset", "2024-01-01T00:00:00-14:00", "2024-12-31T00:00:00-14:00", "explicit_offset"],
    ["a half-hour negative offset", "2024-01-01T00:00:00-11:30", "2024-12-31T00:00:00-11:30", "explicit_offset"],
  ];
  // Each row is [label, the bound under test, the reason its window stays undetermined].
  // A calendar or clock component is REFUSED here rather than normalized into a different
  // instant; an offset outside this view's conservative support is refused as UNSUPPORTED
  // rather than as impossible; and the format rows are the shapes this view deliberately
  // does not accept, including any fraction of four or more digits (trailing zeros in-
  // cluded), any fraction without seconds, and any offset suffix with no time.
  const REFUSED_BOUNDS = [
    ["an impossible February day", "2024-02-30T00:00:00Z", "invalid_calendar_component"],
    ["February 29 of a non-leap year", "2023-02-29T00:00:00Z", "invalid_calendar_component"],
    ["February 29 of a non-leap century", "1900-02-29T00:00:00Z", "invalid_calendar_component"],
    ["a zero month", "2024-00-10T00:00:00Z", "invalid_calendar_component"],
    ["a thirteenth month", "2024-13-10T00:00:00Z", "invalid_calendar_component"],
    ["a zero day", "2024-01-00T00:00:00Z", "invalid_calendar_component"],
    ["a thirty-second day", "2024-01-32T00:00:00Z", "invalid_calendar_component"],
    ["a day past a 30-day month", "2024-04-31T00:00:00Z", "invalid_calendar_component"],
    ["an hour 24", "2024-01-01T24:00:00Z", "invalid_calendar_component"],
    ["a minute 60", "2024-01-01T00:60:00Z", "invalid_calendar_component"],
    ["a second 60", "2024-01-01T00:00:60Z", "invalid_calendar_component"],
    ["an offset minute past 59", "2024-01-01T00:00:00-02:60", "invalid_calendar_component"],
    ["a four-digit fraction", "2024-01-01T00:00:00.1234Z", "invalid_bound_format"],
    ["a five-digit fraction", "2024-01-01T00:00:00.12345Z", "invalid_bound_format"],
    ["a nine-digit fraction of trailing zeros", "2024-01-01T00:00:00.500000000Z", "invalid_bound_format"],
    ["a ten-digit fraction", "2024-01-01T00:00:00.1234567890Z", "invalid_bound_format"],
    ["a fraction without seconds", "2024-01-01T00:00.5Z", "invalid_bound_format"],
    ["a fractional minute with no seconds", "2024-01-01T00:00.500", "invalid_bound_format"],
    ["an offset suffix with no time", "2024-01-01Z", "invalid_bound_format"],
    ["a numeric offset with no time", "2024-01-01+02:00", "invalid_bound_format"],
    ["an absent bound", null, "missing_bound"],
    ["a single-digit month", "2024-1-01T00:00:00Z", "invalid_bound_format"],
    ["a slash-separated date", "2024/01/01", "invalid_bound_format"],
    ["a space-separated time", "2024-01-01 00:00:00", "invalid_bound_format"],
    ["a time with no minutes", "2024-01-01T00", "invalid_bound_format"],
    ["a day-first spelling", "01-01-2024T00:00:00Z", "invalid_bound_format"],
    ["a two-digit year", "24-01-01", "invalid_bound_format"],
    ["a word", "not-a-date", "invalid_bound_format"],
    ["an offset hour past this view's support", "2024-01-01T00:00:00+15:00", "unsupported_offset_component"],
    ["an offset hour past this view's support, negative", "2024-01-01T00:00:00-15:30", "unsupported_offset_component"],
    ["the support boundary with nonzero minutes", "2024-01-01T00:00:00+14:30", "unsupported_offset_component"],
    ["the support boundary with one nonzero minute", "2024-01-01T00:00:00-14:01", "unsupported_offset_component"],
  ];

  it.each(ACCEPTED_BOUNDS)("accepts the bound %s on its own declared basis", (_label, from, to, basis) => {
    const base = snapshotFixture({ role: "selected_is", summary: summaryFixture({ windowStatus: "unavailable" }) });
    const other = snapshotFixture({ role: "final_oos", summary: summaryFixture({ windowStatus: "unavailable" }) });
    // The right window is declared on the SAME basis as the bound under test, and its year
    // is far earlier, so a resolved pair is genuinely disjoint.
    const right = basis === "explicit_offset"
      ? configuredWindow(other, "1000-01-01T00:00:00Z", "1000-12-31T00:00:00Z")
      : configuredWindow(other, "1000-01-01", "1000-12-31");
    const overlap = windowOverlap(configuredWindow(base, from, to), right);
    expect(overlap.determined).toBe(true);
    expect(overlap.basis).toBe(basis);
    expect(overlap.overlap).toBe(false);
  });

  it.each(REFUSED_BOUNDS)("refuses the bound %s as undetermined", (_label, bound, reason) => {
    const base = snapshotFixture({ role: "selected_is", summary: summaryFixture({ windowStatus: "unavailable" }) });
    const other = snapshotFixture({ role: "final_oos", summary: summaryFixture({ windowStatus: "unavailable" }) });
    const right = configuredWindow(other, "2025-01-01T00:00:00Z", "2025-06-30T00:00:00Z");
    const overlap = windowOverlap(configuredWindow(base, bound, "2030-01-01T00:00:00Z"), right);
    expect(overlap.determined).toBe(false);
    expect(overlap.reason).toBe(`window_overlap_not_determined:${reason}`);
    expect(overlap.overlap).toBeNull();
  });

  it("resolves valid offsets and calendar days chronologically, in both directions", () => {
    const base = snapshotFixture({ role: "selected_is", summary: summaryFixture({ windowStatus: "unavailable" }) });
    const other = snapshotFixture({ role: "final_oos", summary: summaryFixture({ windowStatus: "unavailable" }) });
    const window = (snapshot, from, to) => configuredWindow(snapshot, from, to);
    // A +02:00 wall clock is the SAME instant as 22:00Z the day before.
    const plusTwo = windowOverlap(
      window(base, "2024-01-01T00:00:00+02:00", "2024-01-01T12:00:00+02:00"),
      window(other, "2023-12-31T22:00:00Z", "2024-01-01T09:00:00Z"),
    );
    expect(plusTwo.determined).toBe(true);
    expect(plusTwo.overlap).toBe(true);
    // A -11:00 wall clock moves the instant LATER in UTC, so a window ending one second
    // before it does not overlap...
    const minusEleven = windowOverlap(
      window(base, "2024-01-01T00:00:00-11:00", "2024-01-01T12:00:00-11:00"),
      window(other, "2023-12-31T00:00:00Z", "2024-01-01T10:59:59Z"),
    );
    expect(minusEleven.determined).toBe(true);
    expect(minusEleven.overlap).toBe(false);
    // ...and touching its start instant one second later is an overlap.
    const touching = windowOverlap(
      window(base, "2024-01-01T00:00:00-11:00", "2024-01-01T12:00:00-11:00"),
      window(other, "2023-12-31T00:00:00Z", "2024-01-01T11:00:00Z"),
    );
    expect(touching.overlap).toBe(true);
    // Leap-day boundaries resolve as real days, and the day after does not overlap them.
    const leap = windowOverlap(
      window(base, "2024-02-29T00:00:00Z", "2024-02-29T23:59:59Z"),
      window(other, "2024-02-29T12:00:00Z", "2024-03-01T00:00:00Z"),
    );
    expect(leap.determined).toBe(true);
    expect(leap.overlap).toBe(true);
    const afterLeap = windowOverlap(
      window(base, "2024-02-29T00:00:00Z", "2024-02-29T23:59:59Z"),
      window(other, "2024-03-01T00:00:00Z", "2024-03-02T00:00:00Z"),
    );
    expect(afterLeap.overlap).toBe(false);
    // A declared fraction keeps the millisecond it names, so a window ending 50ms before
    // it does not touch.
    const milliseconds = windowOverlap(
      window(base, "2024-01-01T00:00:00.500Z", "2024-01-01T00:00:01Z"),
      window(other, "2024-01-01T00:00:00.400Z", "2024-01-01T00:00:00.450Z"),
    );
    expect(milliseconds.determined).toBe(true);
    expect(milliseconds.overlap).toBe(false);
  });

  it("refuses a REVERSED window whose bounds carry a sub-millisecond fraction", () => {
    // Reversed AND sub-millisecond: the grammar refuses the fraction first, so no
    // reversed-bound reading ever happens and nothing is truncated to milliseconds.
    const base = snapshotFixture({ role: "selected_is", summary: summaryFixture({ windowStatus: "unavailable" }) });
    const other = snapshotFixture({ role: "final_oos", summary: summaryFixture({ windowStatus: "unavailable" }) });
    const refused = windowOverlap(
      configuredWindow(base, "2024-12-31T00:00:00.1234Z", "2024-01-01T00:00:00.1234Z"),
      configuredWindow(other, "2025-01-01T00:00:00Z", "2025-06-30T00:00:00Z"),
    );
    expect(refused.determined).toBe(false);
    expect(refused.reason).toBe("window_overlap_not_determined:invalid_bound_format");
    expect(refused.overlap).toBeNull();
  });

  it("refuses a DISJOINT window whose bounds carry a sub-millisecond fraction, trailing zeros included", () => {
    const base = snapshotFixture({ role: "selected_is", summary: summaryFixture({ windowStatus: "unavailable" }) });
    const other = snapshotFixture({ role: "final_oos", summary: summaryFixture({ windowStatus: "unavailable" }) });
    const right = configuredWindow(other, "2025-01-01T00:00:00Z", "2025-06-30T00:00:00Z");
    // Four digits, and nine digits that are all trailing zeros: neither shape is supported,
    // and neither is trimmed into a supported one.
    const fourDigits = windowOverlap(configuredWindow(base, "2022-01-01T00:00:00.1234Z", "2024-12-31T00:00:00.1Z"), right);
    expect(fourDigits.determined).toBe(false);
    expect(fourDigits.reason).toBe("window_overlap_not_determined:invalid_bound_format");
    expect(fourDigits.left).toBeNull();
    const trailingZeros = windowOverlap(configuredWindow(base, "2022-01-01T00:00:00.500000000Z", "2024-12-31T00:00:00.1Z"), right);
    expect(trailingZeros.determined).toBe(false);
    expect(trailingZeros.reason).toBe("window_overlap_not_determined:invalid_bound_format");
  });

  it("refuses a fractional minute that carries no seconds", () => {
    const base = snapshotFixture({ role: "selected_is", summary: summaryFixture({ windowStatus: "unavailable" }) });
    const other = snapshotFixture({ role: "final_oos", summary: summaryFixture({ windowStatus: "unavailable" }) });
    const right = configuredWindow(other, "2025-01-01T00:00:00Z", "2025-06-30T00:00:00Z");
    // A fraction belongs to SECONDS: `00:00.5` is not a supported time, and the refusal is
    // the same whether or not an offset suffix follows it.
    const withOffset = windowOverlap(configuredWindow(base, "2024-01-01T00:00.5Z", "2024-12-31T00:00:00Z"), right);
    expect(withOffset.determined).toBe(false);
    expect(withOffset.reason).toBe("window_overlap_not_determined:invalid_bound_format");
    const naive = windowOverlap(configuredWindow(base, "2024-01-01T00:00.500", "2024-12-31T00:00:00"), right);
    expect(naive.determined).toBe(false);
    expect(naive.reason).toBe("window_overlap_not_determined:invalid_bound_format");
  });

  it("refuses an offset suffix that carries no time", () => {
    const base = snapshotFixture({ role: "selected_is", summary: summaryFixture({ windowStatus: "unavailable" }) });
    const other = snapshotFixture({ role: "final_oos", summary: summaryFixture({ windowStatus: "unavailable" }) });
    const right = configuredWindow(other, "2025-01-01T00:00:00Z", "2025-06-30T00:00:00Z");
    // An offset qualifies a TIME; a bare date cannot carry one, and a naive date is the
    // only supported date-only shape.
    const zulu = windowOverlap(configuredWindow(base, "2024-01-01Z", "2024-12-31T00:00:00Z"), right);
    expect(zulu.determined).toBe(false);
    expect(zulu.reason).toBe("window_overlap_not_determined:invalid_bound_format");
    const positive = windowOverlap(configuredWindow(base, "2024-01-01+02:00", "2024-12-31T00:00:00Z"), right);
    expect(positive.determined).toBe(false);
    expect(positive.reason).toBe("window_overlap_not_determined:invalid_bound_format");
    const negative = windowOverlap(configuredWindow(base, "2024-01-01-14:00", "2024-12-31T00:00:00Z"), right);
    expect(negative.determined).toBe(false);
    expect(negative.reason).toBe("window_overlap_not_determined:invalid_bound_format");
    expect(negative.overlap).toBeNull();
  });

  it("distinguishes an offset this view does not support from one that cannot exist", () => {
    const base = snapshotFixture({ role: "selected_is", summary: summaryFixture({ windowStatus: "unavailable" }) });
    const other = snapshotFixture({ role: "final_oos", summary: summaryFixture({ windowStatus: "unavailable" }) });
    const right = configuredWindow(other, "2025-01-01T00:00:00Z", "2025-06-30T00:00:00Z");
    // The support boundary itself is supported...
    const atBoundary = windowOverlap(configuredWindow(base, "2024-01-01T00:00:00+14:00", "2024-12-31T00:00:00+14:00"), right);
    expect(atBoundary.determined).toBe(true);
    expect(atBoundary.basis).toBe("explicit_offset");
    // ...while an offset beyond it is refused as UNSUPPORTED by this view, leaving the
    // overlap undetermined with no window reported and no value inferred.
    const beyondSupport = windowOverlap(configuredWindow(base, "2024-01-01T00:00:00+15:00", "2030-01-01T00:00:00+15:00"), right);
    expect(beyondSupport.determined).toBe(false);
    expect(beyondSupport.reason).toBe("window_overlap_not_determined:unsupported_offset_component");
    expect(beyondSupport.left).toBeNull();
    expect(beyondSupport.right).toBeNull();
    expect(beyondSupport.overlap).toBeNull();
    // An offset whose minute is not a time component at all stays a CALENDAR refusal: the
    // two statements are different and are never collapsed.
    expect(windowOverlap(configuredWindow(base, "2024-01-01T00:00:00-02:60", "2030-01-01T00:00:00Z"), right).reason)
      .toBe("window_overlap_not_determined:invalid_calendar_component");
  });

  it("names the window ORIGIN and clock of EACH side that supported the overlap", () => {
    // Two DIFFERENT origins, which this view is not required to match: the left run's
    // usable window is its own MEASURED window, the right run's is its CONFIGURED one.
    const measuredLeft = snapshotFixture({
      role: "selected_is",
      summary: summaryFixture({ clock: "declared_campaign_window_utc", from: "2022-01-01T00:00:00Z", to: "2024-12-31T00:00:00Z" }),
    });
    const configuredRight = configuredWindow(
      snapshotFixture({ role: "final_oos", summary: summaryFixture({ windowStatus: "unavailable" }) }),
      "2025-01-01T00:00:00Z", "2025-06-30T00:00:00Z",
    );
    const overlap = windowOverlap(measuredLeft, configuredRight);
    expect(overlap.determined).toBe(true);
    expect(overlap.left.label).toBe("measured");
    expect(overlap.left.clock).toBe("declared_campaign_window_utc");
    expect(overlap.left.from).toBe("2022-01-01T00:00:00Z");
    expect(overlap.left.to).toBe("2024-12-31T00:00:00Z");
    expect(overlap.right.label).toBe("configured");
    expect(overlap.right.clock).toBe("declared_campaign_window_utc");
    expect(overlap.right.from).toBe("2025-01-01T00:00:00Z");
    expect(overlap.overlap).toBe(false);

    // Where BOTH of one side's windows are usable, the CONFIGURED declaration is the one
    // used -- deterministically, and reported as configured.
    const bothUsable = configuredWindow(
      snapshotFixture({
        role: "selected_is",
        summary: summaryFixture({ clock: "declared_campaign_window_utc", from: "2023-01-01", to: "2023-06-30" }),
      }),
      "2022-01-01T00:00:00Z", "2024-12-31T00:00:00Z",
    );
    const bothUsableOverlap = windowOverlap(bothUsable, configuredRight);
    expect(bothUsableOverlap.determined).toBe(true);
    expect(bothUsableOverlap.left.label).toBe("configured");
    expect(bothUsableOverlap.left.from).toBe("2022-01-01T00:00:00Z");

    // A window resolved from the MEASURED declaration is never reported as configured, on
    // either side.
    const measuredOnly = windowOverlap(measuredLeft, measuredLeft);
    expect(measuredOnly.determined).toBe(true);
    expect(measuredOnly.left.label).toBe("measured");
    expect(measuredOnly.right.label).toBe("measured");

    // An UNDETERMINED overlap reports no origin at all: nothing is inferred from a window
    // that was never usable.
    const undetermined = windowOverlap(
      measuredLeft,
      snapshotFixture({ role: "final_oos", summary: summaryFixture({ windowStatus: "unavailable" }) }),
    );
    expect(undetermined.determined).toBe(false);
    expect(undetermined.left).toBeNull();
    expect(undetermined.right).toBeNull();
  });

  it("lists every declared group in reporting order and never drops one side's group", () => {
    const leftSnapshot = snapshotFixture({
      groups: [
        { key: "risk", metrics: [registeredMetricFixture("net_profit", { value: 100 })] },
        { key: "economy", label: "Economía", metrics: [registeredMetricFixture("net_profit", { value: 100 })] },
        { key: "custom_group", label: "Grupo propio", metrics: [metric({ identifier: "custom_metric", value: 1 })] },
      ],
    });
    const rightSnapshot = snapshotFixture({
      role: "final_oos",
      groups: [
        { key: "economy", label: "Economía", metrics: [registeredMetricFixture("net_profit", { value: 120 }), registeredMetricFixture("profit_factor", { value: 1.4 })] },
        { key: "evidence", label: "Evidencia nativa e historia", metrics: [metric({ identifier: "native_rows", value: 10 })] },
      ],
    });
    const groups = comparisonGroups(leftSnapshot, rightSnapshot);
    const keys = groups.map((group) => group.key);
    const reporting = keys.filter((key) => COMPARISON_GROUP_ORDER.includes(key));
    expect(reporting).toEqual([...COMPARISON_GROUP_ORDER.filter((key) => keys.includes(key))]);
    expect(keys).toContain("custom_group");
    expect(keys.indexOf("economy")).toBeLessThan(keys.indexOf("risk"));
    const economy = groups.find((group) => group.key === "economy");
    expect(economy.metrics.map((row) => row.identifier)).toEqual(["net_profit", "profit_factor"]);
    expect(economy.label).toBe("Economía");
    expect(groups.find((group) => group.key === "risk").label).toBe(COMPARISON_GROUP_LABELS.risk);
    const evidence = groups.find((group) => group.key === "evidence");
    expect(evidence.metrics[0].status).toBe("not_comparable");
    expect(evidence.metrics[0].right.value).toBe(10);
    expect(evidence.metrics[0].left).toBeNull();
  });

  it("exposes each run's own metric payload and currency without recomputing them", () => {
    const snapshot = withMetric(snapshotFixture(), "measured_window_days", {
      unit: "days", basis: "nonnegative_days", formula_version: "reporting-integrity-v1",
      curve_basis: "balance", count_basis: "not_applicable", sample_size: null,
      sample_basis: "not_applicable", currency: null, value: 730,
    });
    expect(snapshotMetric(snapshot, "measured_window_days").value).toBe(730);
    expect(snapshotMetric(snapshot, "absent_metric")).toBeNull();
    // Currency is read from the metric when the contract allows one, otherwise from the
    // retained report context -- never invented, and never a sentinel.
    const monetary = side("net_profit", { value: 10, currency: "USD" });
    expect(metricCurrency(monetary.snapshot, monetary.item)).toBe("USD");
    const declared = side("net_profit", { value: 10, currency: null });
    expect(metricCurrency(declared.snapshot, declared.item)).toBe("USD");
    const unknown = side("net_profit", { value: 10, currency: null }, { currency: null });
    expect(metricCurrency(unknown.snapshot, unknown.item)).toBeNull();
    const sentinel = side("net_profit", { value: 10, currency: "unknown" });
    expect(metricCurrency(sentinel.snapshot, sentinel.item)).toBe("USD");
  });
});

describe("declared per-metric delta direction", () => {
  it("declares a direction for every metric whose difference can be shown, and for no other", () => {
    const comparable = Object.entries(METRIC_COMPARABILITY_REGISTRY).filter(([, definition]) => !definition.cumulative).map(([identifier]) => identifier);
    expect(Object.keys(METRIC_DIRECTION).sort()).toEqual(comparable.sort());
    for (const direction of Object.values(METRIC_DIRECTION)) expect(["higher_is_better", "lower_is_better"]).toContain(direction);
    expect(Object.isFrozen(METRIC_DIRECTION)).toBe(true);
  });

  it("reads sign from the delta and judgment only from the declared direction", () => {
    expect(deltaReading("profit_factor", 0.5)).toEqual({ sign: "positive", judgment: "better" });
    expect(deltaReading("profit_factor", -0.5)).toEqual({ sign: "negative", judgment: "worse" });
    expect(deltaReading("win_rate_percent", -61.5)).toEqual({ sign: "negative", judgment: "worse" });
    expect(deltaReading("profit_factor", 0)).toEqual({ sign: "zero", judgment: null });
  });

  it("states more drawdown as worse only through an explicit lower-is-better declaration", () => {
    const directions = { max_drawdown_percent: "lower_is_better" };
    expect(deltaReading("max_drawdown_percent", 2, directions)).toEqual({ sign: "positive", judgment: "worse" });
    expect(deltaReading("max_drawdown_percent", -2, directions)).toEqual({ sign: "negative", judgment: "better" });
    // The same sign on the SAME identifier with no declaration carries no judgment word.
    expect(deltaReading("max_drawdown_percent", 2)).toEqual({ sign: "positive", judgment: null });
  });

  it("gives no judgment for an undeclared, malformed or inherited direction and no reading for a non-finite delta", () => {
    expect(deltaReading("unlisted_metric", 3)).toEqual({ sign: "positive", judgment: null });
    expect(deltaReading("x", 3, { x: "sideways" })).toEqual({ sign: "positive", judgment: null });
    expect(deltaReading("toString", 3)).toEqual({ sign: "positive", judgment: null });
    expect(deltaReading("profit_factor", Number.NaN)).toBeNull();
    expect(deltaReading("profit_factor", null)).toBeNull();
  });
});
