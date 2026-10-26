/**
 * Descriptive selected-IS versus final-OOS comparison policy for the existing
 * final-results report page.
 *
 * PURE: it reads two retained `backtest-snapshot-v1` payloads -- including the reused
 * `backtest-rich-v1` derivations inside them -- and decides, metric by metric,
 * whether a signed difference may be displayed. It performs no I/O, formats nothing
 * and recomputes nothing: no duration arithmetic, currency conversion, rescaling,
 * annualisation or rate.
 *
 * The difference convention is `OOS final - IS seleccionado`, and it is DESCRIPTIVE:
 * nothing here ranks the runs, scores an improvement, colours a positive difference
 * as an improvement, or introduces a threshold.
 *
 * Ground rules, each taken from the emitted contract rather than invented:
 *   - every registered metric pins the ACTUAL emitted definition, and EACH side is
 *     validated against it INDEPENDENTLY -- a correct left side never excuses a
 *     mutated right side. Pinned: identifier, unit, source, basis, formula version,
 *     curve/count/window basis, and the required sample population where the emitted
 *     contract fixes one. A declaration that is not the registered one yields
 *     `not_comparable`; a generic "same formula" pass with arbitrary pinning does not
 *     exist, and two sides agreeing on an invented token is still refused.
 *   - the REQUESTED identifier is pinned on EACH side too, not merely compared between
 *     the two: a row whose own payload names a different metric than the caller asked
 *     about is a mismatch even when both sides agree with each other, so two sides
 *     cannot silently re-label the row they are rendered under.
 *   - sample SIZES and window BOUNDS may legitimately differ: nothing here requires an
 *     equal N or an equal window, only that the compared quantity means the same thing.
 *     Where the emitted contract fixes a metric's population, that population ALSO
 *     requires its measured `sample_size`: the contract ties a non-`not_applicable`
 *     population to a non-null size (`sample_size is None <=> sample_basis ==
 *     "not_applicable"`), so a null, absent, non-integer or negative size means the
 *     population is NOT EVIDENCED and the difference is refused. Different Ns on the two
 *     sides are allowed, are never pooled, and are never required to match.
 *   - a REQUIRED context fact must be TYPED, AVAILABLE and TRACEABLE: the value must
 *     carry the type its contract types (an evidenced MT5 integer 0..4 for the model, a
 *     non-blank string otherwise) and a non-empty declared `source_ref`. An unknown is
 *     never matched against another unknown, values are never compared as strings, and
 *     a blank, sentinel, object, array, boolean or non-finite declaration is refused.
 *   - `parameters_json` is compared STRUCTURALLY from its parsed JSON, so key order and
 *     value nesting are not differences, while malformed input, a non-object root and a
 *     non-finite number ANYWHERE in the tree (including a nested overflow) refuse. The
 *     PRECEDENCE between refusals is deliberate: the contract types that fact as JSON
 *     OBJECT TEXT, so an available declaration is validated structurally FIRST and the
 *     unknown-value sentinel vocabulary does NOT apply to it. The JSON text `null` parses
 *     to a value that is not an object and is therefore MALFORMED, never "unavailable",
 *     which keeps the two refusals distinct instead of collapsing one into the other.
 *     The sentinel vocabulary applies to the free-text facts (timeframe, risk sizing,
 *     currency), where it is the contract's own way of saying "no value"; a provenance
 *     identity that declares a sentinel is refused by name instead (next bullet).
 *   - a DECLARED provenance identity (dataset/code/profile) has THREE per-side states and
 *     only one of them is silent: GENUINELY ABSENT (no value carried, or unavailable with
 *     no value), DEFECTIVE (declared available but malformed, a sentinel, or naming no
 *     locator), and DECLARED AND TRACEABLE (available, a non-blank non-sentinel string,
 *     with a non-empty `source_ref`). A defective declaration is REFUSED BY NAME instead
 *     of being erased into "not declared", and a value carried beside a non-available
 *     status is a FILLER -- not evidence -- and is refused too. One side declaring an
 *     identity whose counterpart is genuinely absent is refused, because a one-sided
 *     declaration cannot show the two runs share that context. Only when BOTH sides are
 *     genuinely absent does the identity stay an OPTIONAL ABSENCE, and even then nothing
 *     here invents equality or authentication -- each run's own absence stays disclosed by
 *     its own provenance rows. Two declared, traceable values that differ refuse as a
 *     mismatch; two that are equal are only equal, never authenticated by this view.
 *   - a CUMULATIVE money or count difference has no PROVEN matched observation basis in
 *     this delivery, so it is refused with `observation_basis_not_proven` while both
 *     original values stay visible. Equal persisted days, bounds or clocks do not change
 *     that, and no horizon/exposure arithmetic is performed to "establish" one.
 *   - a window bound or clock is read from EVIDENCE, never from a filler: the fact must
 *     be AVAILABLE, typed as the contract types it, and TRACEABLE through its own
 *     non-empty declared `source_ref` (the summary's measured window is traceable the
 *     same way, through its own window and clock reasons). A plausible-looking value
 *     carried beside an `unavailable` status, or one that names no locator at all, is
 *     not a declaration this view may act on, so it can never establish an overlap.
 *   - window overlap is reported ONLY from validated chronological bounds read on one
 *     supported clock basis, and it NAMES the window each side used: `configured` (the
 *     declared campaign-window facts) or `measured` (the summary's own declared window),
 *     with that side's own dates and clock, so a measured window is never silently
 *     presented as a configured one and the two sides' origins never have to match. A
 *     window counts only when its own declared clock states an available, traceable UTC
 *     contract; each bound is then read from its explicit offset or, for a naive bound, as
 *     UTC by that declaration -- and a DATE-ONLY bound is readable only under such a UTC
 *     clock declaration, never with an invented one. The accepted bound grammar is ONE
 *     ISO-8601 shape and is deliberately SMALLER than ISO-8601: `YYYY-MM-DD`, an optional
 *     `THH:MM` with an optional `:SS`, a fractional second of ONE to THREE digits nested
 *     UNDER that explicit `:SS`, and an optional `Z`/`+HH:MM` offset that may only follow a
 *     TIME, never a bare date. A fraction without seconds, a fraction of four or more
 *     digits (trailing zeros included), an offset suffix with no time, and every other
 *     shape are refused as `invalid_bound_format`: no substring is sliced, truncated or
 *     rounded into a different instant, and no precision engine is involved. Its CALENDAR
 *     COMPONENTS are validated against the calendar itself, so February 30, February 29
 *     outside a leap year, a zero or thirteenth month, an impossible day or an
 *     out-of-bounds clock component is refused as `invalid_calendar_component`. The
 *     supported OFFSET range is this view's OWN deliberately conservative support -- an
 *     absolute offset of at most 14:00, with 14:00 itself only at an exact `:00` -- and an
 *     offset outside it is refused as `unsupported_offset_component`; that is a statement
 *     about what THIS VIEW supports, never a claim about the range MT5 itself accepts. A
 *     missing or undeclared clock, a clock that is not a UTC contract (a broker-naive
 *     clock), a missing, unsupported, impossible, reversed or mixed-basis bound, and two
 *     windows resolved on different bases all leave the overlap UNDETERMINED. Bound
 *     strings are never compared as text.
 *
 * Units of a difference: a ratio differences in RATIO units; a percentage rate
 * differences in PERCENTAGE POINTS. A relative percentage change is deliberately not
 * produced (it needs a meaningful positive baseline, and a zero or negative baseline
 * would turn the omission into a misleading "improvement").
 *
 * The FIRST failing requirement is reported, in this order: retained version, metric
 * absence, identity, value, sample population (basis AND its required measured size),
 * required context, declared provenance, and finally the cumulative observation-basis
 * refusal. A cumulative metric whose required context is unknown therefore reports that
 * context first; it reports `observation_basis_not_proven` as soon as its context is
 * satisfied, and it never produces a delta either way.
 *
 * Reason tokens (the page renders a neutral Spanish label with the token kept as its
 * technical detail): unsupported_<schema|calculation|rich>_version_on_<left|right>,
 * metric_identifier_mismatch, metric_identifier_not_registered, metric_<field>_mismatch,
 * metric_sample_basis_not_declared, metric_sample_basis_mismatch,
 * metric_sample_size_not_evidenced_on_<left|right>, metric_absent_on_<left|right>,
 * value_not_available_on_<left|right>:<status>, nonfinite_value_on_<left|right>,
 * value_outside_declared_domain_on_<left|right>, required_context_unavailable:<key>,
 * required_context_untyped:<key>, required_context_untraceable:<key>,
 * required_context_mismatch:<key>, required_context_malformed:<key>,
 * declared_provenance_mismatch:<key>, declared_provenance_malformed:<key>,
 * declared_provenance_untraceable:<key>, declared_provenance_not_evidenced:<key>,
 * declared_provenance_missing_counterpart:<key>, observation_basis_not_proven,
 * window_overlap_not_determined:<detail>,
 * summary_field_declares_no_source_or_formula_version, summary_timestamp_is_not_a_delta,
 * summary_unavailable_on_<left|right>:<reason>.
 *
 * The window-overlap details this view produces are: missing_bound,
 * invalid_bound_format, invalid_calendar_component, unsupported_offset_component,
 * reversed_bounds, mixed_bound_basis, missing_clock_declaration, unsupported_clock_basis
 * and no_matching_supported_clock_basis, plus the run-level absences
 * (neither_run_declares_a_window, left_run_declares_no_window and
 * right_run_declares_no_window).
 */

export const COMPARABLE = "comparable";
export const NOT_COMPARABLE = "not_comparable";

/** The one refusal a cumulative money/count difference carries in this delivery: the
 * retained payload does not prove a matched observation basis, so no delta is shown. */
export const OBSERVATION_BASIS_NOT_PROVEN = "observation_basis_not_proven";

/** The retained extension versions this view knows how to read. */
export const COMPARABILITY_SUPPORTED_VERSIONS = Object.freeze({
  schema: 1,
  calculation: "backtest-snapshot-v1",
  rich: "backtest-rich-v1",
});

/** The nine evidence groups the projection publishes, in its own order and with its own
 * labels. A payload label always wins; these are the fallback for a payload that omits
 * one, and they are the strings the backend emits. */
export const COMPARISON_GROUP_ORDER = Object.freeze([
  "economy",
  "risk",
  "trades",
  "closing",
  "paired",
  "costs",
  "significance",
  "integrity",
  "evidence",
]);

export const COMPARISON_GROUP_LABELS = Object.freeze({
  economy: "Economía",
  risk: "Riesgo y drawdown",
  trades: "Operaciones, deals y tramos",
  closing: "Estadística por deal de cierre (bruto)",
  paired: "Estadística por tramo emparejado (neto, incluye cierres parciales)",
  costs: "Costos registrados",
  significance: "Significancia de la muestra",
  integrity: "Atribución, exposición y tramos marcados",
  evidence: "Evidencia nativa e historia",
});

export const COMPARISON_SUMMARY_GROUP_LABEL = "Resumen de 19 campos";

/** How a difference is expressed for each metric kind. `money`, `count` and `days`
 * members exist for completeness: every cumulative metric refuses its delta, so the
 * reachable unit in this delivery is a ratio or a percentage-point difference. */
export const DELTA_UNIT_BY_KIND = Object.freeze({
  money: "currency",
  ratio: "ratio",
  percent_rate: "percentage_points",
  count: "count",
  duration: "days",
});

/** The sense in which a larger value of each metric is better, declared once per
 * metric whose difference can be shown. This table is the ONLY source of a "better" or
 * "worse" reading: a sign alone never implies one (more drawdown is worse while more
 * profit factor is better), and an identifier absent here gets the signed difference
 * and no judgment. It judges one metric in isolation and never aggregates into a
 * verdict. */
export const METRIC_DIRECTION = Object.freeze({
  profit_factor: "higher_is_better",
  win_rate_percent: "higher_is_better",
  net_win_rate_percent: "higher_is_better",
});

/** The sign of an already-computed difference and, only where `directions` declares the
 * metric, whether that sign is better or worse for it. Pure formatting policy: the
 * delta is never recomputed, and a non-finite one has no reading. */
export function deltaReading(identifier, delta, directions = METRIC_DIRECTION) {
  if (typeof delta !== "number" || !Number.isFinite(delta)) return null;
  const sign = delta > 0 ? "positive" : delta < 0 ? "negative" : "zero";
  const direction = Object.hasOwn(directions, identifier) ? directions[identifier] : null;
  if (sign === "zero" || (direction !== "higher_is_better" && direction !== "lower_is_better")) return { sign, judgment: null };
  const raised = sign === "positive";
  return { sign, judgment: raised === (direction === "higher_is_better") ? "better" : "worse" };
}

/** The value domains the emitted contract enforces per basis
 * (`require_rich_metric_value` / `require_metric_value`), so a payload value outside
 * its own declared domain is refused here instead of producing an impossible delta. */
const DOMAIN_CHECKS = Object.freeze({
  signed_finite: () => true,
  nonnegative: (value) => value >= 0,
  nonnegative_count: (value) => Number.isInteger(value) && value >= 0,
  bounded_percentage: (value) => value >= 0 && value <= 100,
});

/** Tokens that DECLARE an absolute clock, so a naive bound carrying one is a UTC
 * instant by the payload's own contract. The list is deliberately tiny and evidenced:
 * `declared_campaign_window_utc` is what the campaign window declares, and `utc` is the
 * plain form of the same statement. A broker-server naive clock is NOT here, because an
 * unknown offset cannot be normalised by guessing. */
const UTC_CONTRACT_CLOCKS = Object.freeze(["utc", "declared_campaign_window_utc"]);

/** Declared values that mean "not known" rather than a measurement or a setting. They
 * are refused as required evidence instead of being compared as if they were facts. */
const UNKNOWN_VALUE_SENTINELS = Object.freeze([
  "unknown",
  "undefined",
  "null",
  "n/a",
  "na",
  "none",
  "not_applicable",
  "not_available",
  "not_evidenced",
  "unavailable",
]);

/**
 * The per-metric registry: the small, versioned set of definitions this view
 * authorizes a difference for. Every field is the ACTUAL emitted declaration, and
 * `requires_*` is justified per metric instead of applied universally:
 *   - `requires_model` / `requires_parameters` / `requires_timeframe`: a ratio or a
 *     rate is only meaningful between two runs of the SAME strategy under the same
 *     execution model, so those facts must be declared, typed, traceable and equal;
 *   - `requires_risk_sizing`: position sizing changes the economics a profit factor is
 *     computed from, so the risk basis must be known and equal;
 *   - `requires_currency`: only a MONETARY amount needs its currency, and it must be
 *     known and equal -- two unknown currencies are never a match;
 *   - `sample_basis_values`: the sample population(s) the emitted contract fixes for an
 *     AVAILABLE value of this metric, AND the measured size that population requires. The
 *     contract's own "no sample" declaration (`not_applicable`, which it ties to a null
 *     sample size) is never admitted here: a metric that could only report no sample is
 *     refused by the VALUE check, with its own reason, before the population is reached.
 *     The SAME rule ties a fixed population to a non-null size, so a metric listed here
 *     must also carry a non-null, nonnegative integer `sample_size`; a null, absent,
 *     invalid or negative one is refused as `metric_sample_size_not_evidenced_on_<side>`,
 *     and the two sides may legitimately carry different sizes.
 *   - `cumulative`: the value accumulates over the observation window, and this
 *     delivery cannot prove a matched basis for it, so its difference is refused.
 */
export const METRIC_COMPARABILITY_REGISTRY = Object.freeze({
  net_profit: Object.freeze({
    unit: "account_currency", value_domain: "signed_finite", kind: "money",
    source: "rtb_derived", basis: "signed_economics",
    formula_versions: Object.freeze(["performance-summary-v1"]),
    curve_basis: "balance", count_basis: "closing_deal_rows",
    window_basis: "full_report_window", sample_basis_values: null, cumulative: true,
    requires_model: true, requires_parameters: true, requires_timeframe: true,
    requires_risk_sizing: false, requires_currency: true,
  }),
  profit_factor: Object.freeze({
    unit: "ratio", value_domain: "nonnegative", kind: "ratio",
    source: "rtb_derived", basis: "nonnegative_ratio",
    formula_versions: Object.freeze(["performance-summary-v1"]),
    curve_basis: "balance", count_basis: "closing_deal_rows",
    window_basis: "full_report_window",
    sample_basis_values: Object.freeze(["closing_deal_rows"]), cumulative: false,
    requires_model: true, requires_parameters: true, requires_timeframe: true,
    requires_risk_sizing: true, requires_currency: false,
  }),
  win_rate_percent: Object.freeze({
    unit: "percent", value_domain: "bounded_percentage", kind: "percent_rate",
    source: "rtb_derived", basis: "bounded_percentage",
    formula_versions: Object.freeze(["performance-summary-v1"]),
    curve_basis: "balance", count_basis: "closing_deal_rows",
    window_basis: "full_report_window",
    sample_basis_values: Object.freeze(["closing_deal_rows"]), cumulative: false,
    requires_model: true, requires_parameters: true, requires_timeframe: true,
    requires_risk_sizing: false, requires_currency: false,
  }),
  // The NET rate is a DIFFERENT derivation over a DIFFERENT population. Its required
  // population is the paired slice, and that is the ONLY population an AVAILABLE value of
  // it may declare: the contract's own rule ties `not_applicable` to "no sample" (a null
  // sample size, an inconclusive or inapplicable attribution), and a rate cannot be
  // MEASURED over no sample. What the PRODUCER emits when its normal branch is reached is
  // established from the producer's own source: an AVAILABLE finite rate over
  // `paired_net_slices` carrying a non-null `sample_size` equal to the number of paired
  // nets it attributed, while the branches that measure nothing report `not_applicable`
  // with a null size. That is what makes the paired slice the supported population HERE.
  // It is NOT a claim that any captured run published an available value -- the retained
  // capture this view was checked against reports this metric as inconclusive with a null
  // value -- and it verifies no formula. Any other token, and a null or invalid size, is
  // refused; the two sides may carry different sizes.
  net_win_rate_percent: Object.freeze({
    unit: "percent", value_domain: "bounded_percentage", kind: "percent_rate",
    source: "rtb_derived", basis: "bounded_percentage",
    formula_versions: Object.freeze(["reporting-analysis-v1"]),
    curve_basis: "balance", count_basis: "paired_net_slices",
    window_basis: "full_report_window",
    sample_basis_values: Object.freeze(["paired_net_slices"]),
    cumulative: false,
    requires_model: true, requires_parameters: true, requires_timeframe: true,
    requires_risk_sizing: false, requires_currency: false,
  }),
  completed_trade_count: Object.freeze({
    unit: "count", value_domain: "nonnegative_count", kind: "count",
    source: "rtb_derived", basis: "completed_round_trip",
    formula_versions: Object.freeze(["pairer-volume-lifecycle-v1"]),
    curve_basis: "not_applicable", count_basis: "completed_round_trip",
    window_basis: "full_report_window", sample_basis_values: null, cumulative: true,
    requires_model: false, requires_parameters: false, requires_timeframe: false,
    requires_risk_sizing: false, requires_currency: false,
  }),
  // A finding over the paired-classification SLICES of the run, not a
  // horizon-independent quality figure: it is classified per slice over the
  // observation window, so its difference is refused with the cumulative metrics.
  orphan_count: Object.freeze({
    unit: "count", value_domain: "nonnegative_count", kind: "count",
    source: "rtb_derived", basis: "nonnegative_count",
    formula_versions: Object.freeze(["reporting-integrity-v1"]),
    curve_basis: "balance", count_basis: "paired_net_slices",
    window_basis: "full_report_window", sample_basis_values: null, cumulative: true,
    requires_model: false, requires_parameters: false, requires_timeframe: false,
    requires_risk_sizing: false, requires_currency: false,
  }),
});

/** The provenance identities a run may declare. A DECLARED difference refuses; an
 * undeclared one is never invented into agreement and never blocks on its own. */
export const COMPARISON_PROVENANCE_IDENTITY_FACTS = Object.freeze([
  "dataset_identity",
  "code_identity",
  "profile_identity",
]);

/** The context facts a metric may require, with the reason key each one reports. */
export const COMPARISON_CONTEXT_REQUIREMENTS = Object.freeze({
  model: "model",
  parameters: "parameters_json",
  timeframe: "timeframe",
  risk_sizing: "risk_sizing",
  currency: "currency",
});

export function registeredMetric(identifier) {
  return METRIC_COMPARABILITY_REGISTRY[identifier] || null;
}

function declaredText(value) {
  return typeof value === "string" && value.trim().length > 0;
}

/** Raw declared context fact, or `null` when the payload does not carry one at all. */
function factRecord(snapshot, key) {
  const fact = snapshot?.context?.[key];
  return fact && typeof fact === "object" && !Array.isArray(fact) ? fact : null;
}

/** A required fact's value, only when the evidence REALLY declares it: available
 * status, a value of the type the contract types for that fact, and a non-empty
 * declared `source_ref` for traceability (traceability is not authentication -- this
 * asserts that a locator exists, never what it authenticates).
 *
 * `kind` is the contract's OWN type for that fact: `model` (an evidenced MT5 integer
 * 0..4), `text` (a free-text declaration), or `json` (JSON object text). `json` is the
 * one kind whose structural validation belongs to its own reader, so the sentinel
 * vocabulary is deliberately not applied here for it -- see the precedence note in the
 * module docstring. */
function typedFact(snapshot, key, kind) {
  const fact = factRecord(snapshot, key);
  if (!fact || fact.status !== "available" || fact.value === null || fact.value === undefined) {
    return { ok: false, reason: `required_context_unavailable:${key}` };
  }
  if (!declaredText(fact.source_ref)) return { ok: false, reason: `required_context_untraceable:${key}` };
  const value = fact.value;
  if (kind === "model") {
    if (typeof value !== "number" || !Number.isInteger(value) || value < 0 || value > 4) {
      return { ok: false, reason: `required_context_untyped:${key}` };
    }
    return { ok: true, value };
  }
  if (typeof value !== "string") return { ok: false, reason: `required_context_untyped:${key}` };
  const text = value.trim();
  if (!text) return { ok: false, reason: `required_context_untyped:${key}` };
  // A free-text fact may declare "no value" through the sentinel vocabulary; JSON object
  // text may not, because there its own structure decides and `null` is a malformed
  // object rather than an absent fact.
  if (kind !== "json" && UNKNOWN_VALUE_SENTINELS.includes(text.toLowerCase())) {
    return { ok: false, reason: `required_context_unavailable:${key}` };
  }
  return { ok: true, value: text };
}

/** An evidenced scalar fact, read as EVIDENCE only when it is really declared: an
 * `available` status, a non-blank non-sentinel string, and a non-empty declared
 * `source_ref` for traceability.
 *
 * Traceability is not authentication -- it asserts that the retained fact names its own
 * locator, never what that locator authenticates. Both conditions are what keep a FILLER
 * out of a decision: a plausible-looking window bound or clock copied beside an
 * `unavailable` status, or one nobody can locate, is not a declaration at all and can
 * therefore never establish a window overlap. (A provenance identity is read by the
 * classifier below instead, because there a defective declaration is REFUSED rather than
 * erased.) */
function declaredValue(snapshot, key) {
  const fact = factRecord(snapshot, key);
  if (!fact || fact.status !== "available") return null;
  if (fact.value === null || fact.value === undefined) return null;
  if (!declaredText(fact.source_ref)) return null;
  if (typeof fact.value !== "string" || !declaredText(fact.value)) return null;
  const text = fact.value.trim();
  return UNKNOWN_VALUE_SENTINELS.includes(text.toLowerCase()) ? null : text;
}

/** One provenance identity's state on ONE side: the whole point is that these states are
 * distinguished rather than flattened into "declared" or "not declared".
 *
 * `absent` is a GENUINE absence: the key carries no fact record at all (a non-object
 * entry is not one, which is what the contract types), no value is carried, or an
 * unavailable declaration carries no value. `not_evidenced` is a FILLER, a value carried
 * beside a non-available status, which is not evidence of anything. `malformed` is a
 * declaration marked available whose value is not a usable non-blank non-sentinel string,
 * and `untraceable` is a usable value that names no locator. `declared` is the ONLY state
 * this view may compare: available, a usable string, and its own non-empty `source_ref`.
 * Traceability is not authentication -- equality of two declared values is still only
 * equality. */
function declaredIdentityState(snapshot, key) {
  const fact = factRecord(snapshot, key);
  if (!fact) return { state: "absent" };
  const hasValue = fact.value !== null && fact.value !== undefined;
  if (fact.status !== "available") {
    return hasValue ? { state: "not_evidenced" } : { state: "absent" };
  }
  if (!hasValue) return { state: "malformed" };
  if (typeof fact.value !== "string" || !declaredText(fact.value)) return { state: "malformed" };
  const text = fact.value.trim();
  if (UNKNOWN_VALUE_SENTINELS.includes(text.toLowerCase())) return { state: "malformed" };
  if (!declaredText(fact.source_ref)) return { state: "untraceable" };
  return { state: "declared", value: text };
}

/** The monetary currency the evidence declares: the metric's own when the contract
 * allows one, otherwise the retained report currency with its declared locator. Never a
 * guessed default, and never a sentinel. */
export function metricCurrency(snapshot, metric) {
  if (declaredText(metric?.currency)) {
    const text = metric.currency.trim();
    if (!UNKNOWN_VALUE_SENTINELS.includes(text.toLowerCase())) return text;
  }
  const fact = typedFact(snapshot, "currency", "text");
  return fact.ok ? fact.value : null;
}

/** A run's own DECLARED measured window from the summary's time context, or `null`.
 * Returned as declared; whether it can support an overlap comparison is decided by
 * `windowOverlap()`, never here. */
export function declaredWindow(snapshot) {
  const context = snapshot?.summary?.time_context;
  if (!context || typeof context !== "object") return null;
  if (context.window_status !== "available") return null;
  if (!declaredText(context.window_from) || !declaredText(context.window_to)) return null;
  if (!declaredText(context.window_reason) || !declaredText(context.clock)) return null;
  // The measured window is evidence about a real run only while it names its own clock
  // and the reason that window was supplied; without them it is an undated declaration.
  if (!declaredText(context.clock_reason)) return null;
  return {
    from: context.window_from,
    to: context.window_to,
    reason: context.window_reason,
    clock: context.clock,
  };
}

/** The ONE bound shape this view accepts, and it is deliberately SMALLER than
 * ISO-8601: a four-digit date, an optional `THH:MM` time with an optional `:SS`, a
 * fractional second of ONE TO THREE digits nested UNDER that explicit `:SS`, and an
 * optional `Z`/`+HH:MM` offset that may only follow a TIME -- never a bare date. Nothing
 * else is a supported bound: the space separator some parsers tolerate is not in this
 * grammar, neither is a missing minute, neither is a fraction without seconds, and
 * neither is a fraction of four or more digits (trailing zeros included). No substring is
 * ever sliced, truncated or rounded into a different instant, and a date-only bound is
 * readable only because its own clock declaration states a supported UTC contract. */
const BOUND_PATTERN = /^(\d{4})-(\d{2})-(\d{2})(?:T(\d{2}):(\d{2})(?::(\d{2})(?:\.(\d{1,3}))?)?(?:([Zz])|([+-])(\d{2}):(\d{2}))?)?$/;

const DAYS_PER_MONTH = Object.freeze([31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31]);

/** The month's length in `year`, from the calendar itself: February has 29 days only in
 * a leap year, and a century year is a leap year only when it is divisible by 400. */
function daysInMonth(year, month) {
  if (month === 2 && year % 4 === 0 && (year % 100 !== 0 || year % 400 === 0)) return 29;
  return DAYS_PER_MONTH[month - 1];
}

/** The instant of ALREADY-VALIDATED calendar components, built field by field.
 *
 * The year is set with `setUTCFullYear` because a bare `Date.UTC(year, ...)` remaps the
 * years 0..99 into the twentieth century -- a silent normalization this view refuses to
 * inherit. Every component has already been checked against the calendar, and the
 * resolved components are then read BACK and compared, so a rollover that somehow
 * happened would be reported as an impossible bound instead of becoming an instant. */
function utcInstant(parts) {
  const date = new Date(0);
  date.setUTCFullYear(parts.year, parts.month - 1, parts.day);
  date.setUTCHours(parts.hour, parts.minute, parts.second, parts.millisecond);
  const instant = date.getTime();
  if (
    !Number.isFinite(instant)
    || date.getUTCFullYear() !== parts.year
    || date.getUTCMonth() !== parts.month - 1
    || date.getUTCDate() !== parts.day
    || date.getUTCHours() !== parts.hour
    || date.getUTCMinutes() !== parts.minute
    || date.getUTCSeconds() !== parts.second
  ) {
    return null;
  }
  return instant;
}

/**
 * One declared bound resolved to an instant, or an explicit reason it cannot be.
 *
 * The clock has already been established as an available, traceable UTC contract, so a
 * naive bound -- including a DATE-ONLY bound -- is read as UTC by that declaration; a
 * bound carrying an explicit offset is read from its own signed offset. No timezone is
 * ever invented and no platform date parser decides the calendar: an impossible component
 * is REFUSED rather than normalized forward. The calendar is not the only bound either:
 * an offset outside this view's deliberately conservative support is refused as
 * `unsupported_offset_component` rather than read as if it were an ordinary one.
 */
function boundInstant(bound) {
  if (typeof bound !== "string" || !bound.trim()) return { ok: false, reason: "missing_bound" };
  const match = BOUND_PATTERN.exec(bound.trim());
  if (!match) return { ok: false, reason: "invalid_bound_format" };
  const [, year, month, day, hour, minute, second, fraction, zulu, sign, offsetHour, offsetMinute] = match;
  const parts = {
    year: Number(year),
    month: Number(month),
    day: Number(day),
    hour: hour === undefined ? 0 : Number(hour),
    minute: minute === undefined ? 0 : Number(minute),
    second: second === undefined ? 0 : Number(second),
    // The grammar carries ONE to THREE digits, so padding a short fraction is the whole
    // conversion: nothing is sliced away, and no sub-millisecond precision is invented.
    millisecond: fraction === undefined ? 0 : Number(fraction.padEnd(3, "0")),
  };
  if (parts.month < 1 || parts.month > 12) return { ok: false, reason: "invalid_calendar_component" };
  if (parts.day < 1 || parts.day > daysInMonth(parts.year, parts.month)) {
    return { ok: false, reason: "invalid_calendar_component" };
  }
  if (parts.hour > 23 || parts.minute > 59 || parts.second > 59) {
    return { ok: false, reason: "invalid_calendar_component" };
  }
  const explicitOffset = zulu !== undefined || sign !== undefined;
  let offsetMinutes = 0;
  if (sign !== undefined) {
    const hours = Number(offsetHour);
    const minutes = Number(offsetMinute);
    // A minute past 59 is not a time component at all.
    if (minutes > 59) return { ok: false, reason: "invalid_calendar_component" };
    // THIS VIEW's conservative support: an absolute offset of at most 14:00, and 14:00
    // itself only at an exact `:00`. The bound says what this view supports for a
    // chronological comparison; it is not a claim about the offsets MT5 itself accepts.
    if (hours > 14 || (hours === 14 && minutes !== 0)) {
      return { ok: false, reason: "unsupported_offset_component" };
    }
    offsetMinutes = (hours * 60 + minutes) * (sign === "-" ? -1 : 1);
  }
  const instant = utcInstant(parts);
  if (instant === null) return { ok: false, reason: "invalid_calendar_component" };
  return {
    ok: true,
    instant: instant - offsetMinutes * 60000,
    basis: explicitOffset ? "explicit_offset" : "declared_utc_contract",
  };
}

/** Every window a run declares, each labelled and marked usable only when its clock is
 * a declared UTC contract, BOTH of its bounds resolve on that basis, and the range is
 * not reversed. A window with no clock declaration, or with a clock that is not a UTC
 * contract (a broker-naive clock, for instance), is never usable here. */
function windowCandidates(snapshot) {
  const candidates = [];
  const configuredFrom = declaredValue(snapshot, "configured_start");
  const configuredTo = declaredValue(snapshot, "configured_end");
  const configuredClock = declaredValue(snapshot, "configured_clock");
  if (configuredFrom || configuredTo || configuredClock) {
    candidates.push({ label: "configured", from: configuredFrom, to: configuredTo, clock: configuredClock });
  }
  const measured = declaredWindow(snapshot);
  if (measured) {
    candidates.push({ label: "measured", from: measured.from, to: measured.to, clock: measured.clock });
  }
  return candidates.map((candidate) => {
    const clock = declaredText(candidate.clock) ? candidate.clock.trim().toLowerCase() : null;
    if (!clock) return { ...candidate, usable: false, reason: "missing_clock_declaration" };
    if (!UTC_CONTRACT_CLOCKS.includes(clock)) return { ...candidate, usable: false, reason: "unsupported_clock_basis" };
    const from = boundInstant(candidate.from);
    if (!from.ok) return { ...candidate, usable: false, reason: from.reason };
    const to = boundInstant(candidate.to);
    if (!to.ok) return { ...candidate, usable: false, reason: to.reason };
    if (from.instant > to.instant) return { ...candidate, usable: false, reason: "reversed_bounds" };
    if (from.basis !== to.basis) return { ...candidate, usable: false, reason: "mixed_bound_basis" };
    return {
      ...candidate,
      usable: true,
      basis: from.basis,
      fromInstant: from.instant,
      toInstant: to.instant,
    };
  });
}

/**
 * Whether the two runs' declared windows overlap, decided ONLY from validated
 * chronological bounds read on one supported, matching clock basis.
 *
 * Determinable outcomes come from instants: a window counts only when its own declared
 * clock states an available, traceable UTC contract, and each bound is then read from its
 * explicit offset or, for a naive bound, as UTC by that declaration. A resolved outcome
 * also NAMES the window each side actually used -- `configured` when the declared campaign
 * window is the usable one, `measured` when the summary's own window is -- together with
 * that side's own bounds and clock, so the origin travels as provenance and a presenter
 * never has to guess or relabel it. The two sides may use DIFFERENT origins: a matching
 * origin is not required, and where both of one side's windows are usable the CONFIGURED
 * declaration is the one used, deterministically. Everything else -- a window nobody
 * declared, a missing or undeclared clock, a clock that is not a UTC contract (a
 * broker-naive clock, for instance), a missing, malformed, unsupported, impossible,
 * reversed or mixed-basis bound, or two windows resolved on different bases -- is reported
 * as UNDETERMINED with its reason. Bound strings are never compared as text.
 */
export function windowOverlap(leftSnapshot, rightSnapshot) {
  const left = windowCandidates(leftSnapshot);
  const right = windowCandidates(rightSnapshot);
  const undetermined = (detail) => ({
    determined: false,
    reason: `window_overlap_not_determined:${detail}`,
    overlap: null,
    basis: null,
    clocks: [],
    left: null,
    right: null,
  });
  if (!left.length && !right.length) return undetermined("neither_run_declares_a_window");
  if (!left.length) return undetermined("left_run_declares_no_window");
  if (!right.length) return undetermined("right_run_declares_no_window");
  const usableLeft = left.filter((candidate) => candidate.usable);
  const usableRight = right.filter((candidate) => candidate.usable);
  if (!usableLeft.length || !usableRight.length) {
    const reasons = [...left, ...right].filter((candidate) => !candidate.usable).map((candidate) => candidate.reason);
    return undetermined([...new Set(reasons)].join("+") || "unsupported_window_evidence");
  }
  for (const leftWindow of usableLeft) {
    for (const rightWindow of usableRight) {
      if (leftWindow.basis !== rightWindow.basis) continue;
      return {
        determined: true,
        reason: "declared_bounds_resolved_to_instants",
        overlap: leftWindow.fromInstant <= rightWindow.toInstant && rightWindow.fromInstant <= leftWindow.toInstant,
        basis: leftWindow.basis,
        clocks: [leftWindow.clock, rightWindow.clock],
        // The window each side ACTUALLY used, with its own origin label, bounds and clock:
        // `configured` and `measured` are different provenance and are never interchanged.
        left: { label: leftWindow.label, from: leftWindow.from, to: leftWindow.to, clock: leftWindow.clock },
        right: { label: rightWindow.label, from: rightWindow.from, to: rightWindow.to, clock: rightWindow.clock },
      };
    }
  }
  return undetermined("no_matching_supported_clock_basis");
}

/** The first snapshot-version refusal, or `null` when both sides are readable. */
export function snapshotVersionRefusal(leftSnapshot, rightSnapshot) {
  const pairs = [
    ["schema_version", "schema"],
    ["calculation_version", "calculation"],
    ["rich_calculation_version", "rich"],
  ];
  for (const [field, key] of pairs) {
    const supported = COMPARABILITY_SUPPORTED_VERSIONS[key];
    for (const [side, snapshot] of [["left", leftSnapshot], ["right", rightSnapshot]]) {
      if (snapshot?.identity?.[field] !== supported) return `unsupported_${key}_version_on_${side}`;
    }
  }
  return null;
}

/** One declared token against the registry's pinned token. The pinned token is the
 * ONLY supported one: an unregistered variant is a mismatch, never a synonym. */
function pinnedRefusal(actual, pinned, prefix) {
  return actual === pinned ? null : `${prefix}_mismatch`;
}

/** An auxiliary declaration (`sample_basis`) that some payloads legitimately omit:
 * nothing declared on either side is nothing to disagree about, one side declaring
 * while the other does not is a refusal, and two different populations refuse. */
function auxiliaryRefusal(leftValue, rightValue, prefix) {
  const left = declaredText(leftValue) ? leftValue : null;
  const right = declaredText(rightValue) ? rightValue : null;
  if (left === null && right === null) return null;
  if (left === null || right === null) return `${prefix}_not_declared`;
  return left === right ? null : `${prefix}_mismatch`;
}

/** The metric's own declared identity, validated on EACH side against the registry.
 *
 * The REQUESTED identifier is part of that validation: a payload whose own identifier is
 * not the one the caller asked about is a mismatch even while both sides agree with each
 * other, so two sides cannot silently re-label the row they are rendered under. */
function identityRefusal(identifier, registry, left, right) {
  if (left.identifier !== right.identifier) return "metric_identifier_mismatch";
  if (left.identifier !== identifier) return "metric_identifier_mismatch";
  if (right.identifier !== identifier) return "metric_identifier_mismatch";
  const fields = [
    ["unit", "metric_unit"],
    ["source", "metric_source"],
    ["basis", "metric_basis"],
    ["curve_basis", "metric_curve_basis"],
    ["count_basis", "metric_count_basis"],
    ["window_basis", "metric_window_basis"],
  ];
  for (const [field, prefix] of fields) {
    const refusal = pinnedRefusal(left[field], registry[field], prefix)
      || pinnedRefusal(right[field], registry[field], prefix);
    if (refusal) return refusal;
  }
  if (!registry.formula_versions.includes(left.formula_version)) return "metric_formula_version_mismatch";
  if (!registry.formula_versions.includes(right.formula_version)) return "metric_formula_version_mismatch";
  return null;
}

/** The sample population, checked AFTER the value is known to be a measurement: an
 * unavailable metric is reported as unavailable rather than faulted for a population
 * nuance. Where the emitted contract fixes the population, EACH side must declare one of
 * the supported tokens, must carry the MEASURED SIZE that population requires, and the two
 * sides must agree on the token; two sides agreeing on an unsupported token is still
 * refused. */
function sampleBasisRefusal(registry, left, right) {
  const supported = registry.sample_basis_values;
  if (supported) {
    const sides = [["left", left], ["right", right]];
    for (const [, metric] of sides) {
      const token = metric.sample_basis;
      if (typeof token !== "string" || !supported.includes(token)) return "metric_sample_basis_mismatch";
    }
    for (const [side, metric] of sides) {
      // The contract ties a fixed population to a MEASURED size: a null size is admissible
      // ONLY with `not_applicable`. So the population this view may compare carries a real,
      // non-null, nonnegative integer N; a null, absent, non-integer or negative size
      // leaves the PRODUCER POPULATION NOT EVIDENCED and no delta is produced. Different Ns
      // on the two sides are allowed and are never pooled.
      if (!Number.isInteger(metric.sample_size) || metric.sample_size < 0) {
        return `metric_sample_size_not_evidenced_on_${side}`;
      }
    }
    return left.sample_basis === right.sample_basis ? null : "metric_sample_basis_mismatch";
  }
  return auxiliaryRefusal(left.sample_basis, right.sample_basis, "metric_sample_basis");
}

function valueRefusal(registry, left, right) {
  const check = DOMAIN_CHECKS[registry.value_domain];
  for (const [side, metric] of [["left", left], ["right", right]]) {
    if (!metric) return `metric_absent_on_${side}`;
    if (metric.status !== "available") return `value_not_available_on_${side}:${metric.status || "unknown"}`;
    if (typeof metric.value !== "number" || !Number.isFinite(metric.value)) return `nonfinite_value_on_${side}`;
    if (check && !check(metric.value)) return `value_outside_declared_domain_on_${side}`;
  }
  return null;
}

/** Every parsed JSON value must be finite: a number that overflowed on parse (1e999,
 * -1e999, or one nested inside the tree) is refused instead of being stringified,
 * because `JSON.stringify(Infinity)` reads as `null` and would fake agreement. */
function isFiniteJson(value) {
  if (typeof value === "number") return Number.isFinite(value);
  if (Array.isArray(value)) return value.every(isFiniteJson);
  if (value && typeof value === "object") return Object.values(value).every(isFiniteJson);
  return value === null || typeof value === "string" || typeof value === "boolean";
}

/** Parameters as a finite object, or a refusal. Key order and nesting are irrelevant;
 * malformed text, a non-object root and any non-finite number are not. */
function parseParameters(text) {
  let value;
  try {
    value = JSON.parse(text);
  } catch {
    return { ok: false };
  }
  if (!value || typeof value !== "object" || Array.isArray(value)) return { ok: false };
  if (!isFiniteJson(value)) return { ok: false };
  return { ok: true, value };
}

function canonicalJson(value) {
  if (Array.isArray(value)) return `[${value.map(canonicalJson).join(",")}]`;
  if (value && typeof value === "object") {
    const keys = Object.keys(value).sort();
    return `{${keys.map((key) => `${JSON.stringify(key)}:${canonicalJson(value[key])}`).join(",")}}`;
  }
  return JSON.stringify(value);
}

/** The required context, per metric and per fact, with no universally required fact. */
function contextRefusal(registry, leftSnapshot, rightSnapshot, left, right) {
  const typed = [
    ["model", "model", registry.requires_model],
    ["timeframe", "text", registry.requires_timeframe],
    ["risk_sizing", "text", registry.requires_risk_sizing],
  ];
  for (const [key, kind, required] of typed) {
    if (!required) continue;
    const leftFact = typedFact(leftSnapshot, key, kind);
    if (!leftFact.ok) return leftFact.reason;
    const rightFact = typedFact(rightSnapshot, key, kind);
    if (!rightFact.ok) return rightFact.reason;
    if (leftFact.value !== rightFact.value) return `required_context_mismatch:${key}`;
  }
  if (registry.requires_parameters) {
    // `json`, not `text`: the fact's own structure decides between "absent" and
    // "malformed" for this field, so the sentinel vocabulary is not applied to it.
    const leftFact = typedFact(leftSnapshot, "parameters_json", "json");
    if (!leftFact.ok) return leftFact.reason;
    const rightFact = typedFact(rightSnapshot, "parameters_json", "json");
    if (!rightFact.ok) return rightFact.reason;
    const leftParsed = parseParameters(leftFact.value);
    const rightParsed = parseParameters(rightFact.value);
    if (!leftParsed.ok || !rightParsed.ok) return "required_context_malformed:parameters_json";
    if (canonicalJson(leftParsed.value) !== canonicalJson(rightParsed.value)) {
      return "required_context_mismatch:parameters_json";
    }
  }
  if (registry.requires_currency) {
    const leftCurrency = metricCurrency(leftSnapshot, left);
    const rightCurrency = metricCurrency(rightSnapshot, right);
    if (!leftCurrency || !rightCurrency) return "required_context_unavailable:currency";
    if (leftCurrency !== rightCurrency) return "required_context_mismatch:currency";
  }
  return null;
}

/** The declared provenance identities, per key, in one documented order.
 *
 * Each side is classified first: a DEFECTIVE declaration (malformed, untraceable, or a
 * filler) is refused by name rather than erased into "not declared". Two declarations are
 * then compared -- a difference is a mismatch, an equality is only equality. A DECLARED
 * identity whose counterpart is genuinely absent is refused, because one side alone cannot
 * show the two runs share that context. Only when BOTH sides are genuinely absent is the
 * identity left an OPTIONAL ABSENCE, which the payload's own provenance rows disclose; no
 * equality and no authentication is invented for it. */
function provenanceRefusal(leftSnapshot, rightSnapshot) {
  const defective = (state) => state === "malformed" || state === "untraceable" || state === "not_evidenced";
  for (const key of COMPARISON_PROVENANCE_IDENTITY_FACTS) {
    const left = declaredIdentityState(leftSnapshot, key);
    const right = declaredIdentityState(rightSnapshot, key);
    for (const state of [left, right]) {
      if (defective(state.state)) return `declared_provenance_${state.state}:${key}`;
    }
    if (left.state === "declared" && right.state === "declared") {
      if (left.value !== right.value) return `declared_provenance_mismatch:${key}`;
      continue;
    }
    if (left.state === "declared" || right.state === "declared") {
      return `declared_provenance_missing_counterpart:${key}`;
    }
  }
  return null;
}

/**
 * Compares ONE metric identifier across the selected-IS and final-OOS snapshots.
 *
 * Both originals are always returned; `delta` is a number only when the decision is
 * `comparable`. The signed difference is `right.value - left.value`, i.e.
 * `OOS final - IS seleccionado`.
 */
export function compareMetricPair(identifier, left, right, leftSnapshot, rightSnapshot) {
  const registry = registeredMetric(identifier);
  const base = {
    identifier,
    meaning: left?.meaning || right?.meaning || identifier,
    unit: left?.unit || right?.unit || registry?.unit || null,
    status: NOT_COMPARABLE,
    reason: null,
    delta: null,
    deltaUnit: null,
    left: left || null,
    right: right || null,
  };
  if (!registry) return { ...base, kind: null, reason: "metric_identifier_not_registered" };

  const versions = snapshotVersionRefusal(leftSnapshot, rightSnapshot);
  if (versions) return { ...base, kind: registry.kind, reason: versions };

  const value = valueRefusal(registry, left, right);
  if (value && value.startsWith("metric_absent_on_")) return { ...base, kind: registry.kind, reason: value };

  const identity = identityRefusal(identifier, registry, left, right);
  if (identity) return { ...base, kind: registry.kind, reason: identity };
  if (value) return { ...base, kind: registry.kind, reason: value };

  const sampleBasis = sampleBasisRefusal(registry, left, right);
  if (sampleBasis) return { ...base, kind: registry.kind, reason: sampleBasis };

  const context = contextRefusal(registry, leftSnapshot, rightSnapshot, left, right);
  if (context) return { ...base, kind: registry.kind, reason: context };

  const provenance = provenanceRefusal(leftSnapshot, rightSnapshot);
  if (provenance) return { ...base, kind: registry.kind, reason: provenance };

  if (registry.cumulative) return { ...base, kind: registry.kind, reason: OBSERVATION_BASIS_NOT_PROVEN };

  return {
    ...base,
    kind: registry.kind,
    status: COMPARABLE,
    reason: "declared_definition_and_context_agree",
    delta: right.value - left.value,
    deltaUnit: DELTA_UNIT_BY_KIND[registry.kind] || null,
  };
}

function groupIndex(snapshot) {
  const index = new Map();
  for (const group of snapshot?.groups || []) {
    if (!group || typeof group.key !== "string") continue;
    index.set(group.key, group);
  }
  return index;
}

function orderedGroupKeys(...indexes) {
  const seen = new Set();
  const keys = [];
  const push = (key) => {
    if (seen.has(key)) return;
    seen.add(key);
    keys.push(key);
  };
  COMPARISON_GROUP_ORDER.forEach(push);
  indexes.forEach((index) => index.forEach((_group, key) => push(key)));
  return keys;
}

function orderedIdentifiers(leftGroup, rightGroup) {
  const seen = new Set();
  const identifiers = [];
  const push = (identifier) => {
    if (typeof identifier !== "string" || seen.has(identifier)) return;
    seen.add(identifier);
    identifiers.push(identifier);
  };
  (leftGroup?.metrics || []).forEach((metric) => push(metric?.identifier));
  (rightGroup?.metrics || []).forEach((metric) => push(metric?.identifier));
  return identifiers;
}

function metricOf(group, identifier) {
  return (group?.metrics || []).find((metric) => metric?.identifier === identifier) || null;
}

/** The run's own retained metric payload, wherever its group carries it. Used by the
 * presenter to show each run's own window/exposure evidence without recomputing it. */
export function snapshotMetric(snapshot, identifier) {
  for (const group of snapshot?.groups || []) {
    const found = metricOf(group, identifier);
    if (found) return found;
  }
  return null;
}

/**
 * Every declared group, in reporting order, with one comparison row per identifier.
 * A group or an identifier only one side declares is still rendered, so nothing is
 * dropped for being absent on the other side.
 */
export function comparisonGroups(leftSnapshot, rightSnapshot) {
  const left = groupIndex(leftSnapshot);
  const right = groupIndex(rightSnapshot);
  return orderedGroupKeys(left, right).map((key) => {
    const leftGroup = left.get(key) || null;
    const rightGroup = right.get(key) || null;
    return {
      key,
      label: leftGroup?.label || rightGroup?.label || COMPARISON_GROUP_LABELS[key] || key,
      metrics: orderedIdentifiers(leftGroup, rightGroup).map((identifier) =>
        compareMetricPair(identifier, metricOf(leftGroup, identifier), metricOf(rightGroup, identifier), leftSnapshot, rightSnapshot),
      ),
    };
  });
}

/**
 * The 19-field summary section, per field, for the summary's OWN rows.
 *
 * A summary numeric row declares a value, a unit, a basis and a population, but NO
 * source and NO formula version, so this view does NOT join it to the same-named
 * enriched metric: the identifier alone does not prove the same population or the same
 * derivation, and inventing a rich twin for a field the registry does not register (the
 * summary drawdown pair) is exactly the phantom this refusal prevents. Both originals
 * stay visible and the difference is refused with an explicit reason. The four
 * timestamp rows are not a delta at all.
 */
export function comparisonSummary(leftSnapshot, rightSnapshot) {
  const leftSummary = leftSnapshot?.summary;
  const rightSummary = rightSnapshot?.summary;
  const unavailableSide = !leftSummary?.available ? ["left", leftSummary] : !rightSummary?.available ? ["right", rightSummary] : null;
  const unavailableReason = unavailableSide
    ? `summary_unavailable_on_${unavailableSide[0]}:${unavailableSide[1]?.unavailable_reason || "this_extension_version_predates_the_summary_section"}`
    : null;
  const rows = (kind, presentReason) => {
    const leftItems = (kind === "numeric" ? leftSummary?.values : leftSummary?.timestamps) || [];
    const rightItems = (kind === "numeric" ? rightSummary?.values : rightSummary?.timestamps) || [];
    const seen = new Set();
    const fields = [];
    for (const item of [...leftItems, ...rightItems]) {
      const field = item?.field;
      if (typeof field !== "string" || seen.has(field)) continue;
      seen.add(field);
      fields.push(field);
    }
    const pick = (items, field) => items.find((item) => item?.field === field) || null;
    return fields.map((field) => ({
      field,
      kind,
      status: NOT_COMPARABLE,
      reason: unavailableReason || presentReason,
      delta: null,
      deltaUnit: null,
      left: pick(leftItems, field),
      right: pick(rightItems, field),
    }));
  };
  return [
    ...rows("numeric", "summary_field_declares_no_source_or_formula_version"),
    ...rows("timestamp", "summary_timestamp_is_not_a_delta"),
  ];
}
