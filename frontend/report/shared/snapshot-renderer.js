/* The retained-extension role detail, drawn from ONE published role entry.
 *
 * No module system: this file is inlined into a self-contained HTML
 * document, so it publishes one global, `RTBSnapshot`, exactly as
 * `format.js` publishes `RTBFormat` and `criteria.js` publishes
 * `RTBCriteria`. `rtb.reporting.assets` loads it for every page, BEFORE
 * the page script that reads it.
 *
 * WHAT THIS FILE DOES NOT DO, and the omission is the whole point: it
 * never looks anything up, infers, recalculates or repairs. Every
 * displayed value, unit, basis, population, status, reason, version and
 * digest is COPIED from an entry the public
 * `rtb.storage.final_results_report.role_snapshots` projection already
 * published, and a quantity the payload does not evidence is shown as an
 * em dash with its own persisted reason -- never as a zero, never as a
 * neighbouring metric's sample, and never as another execution's.
 *
 * DISTINCT STATES, and collapsing any two of them is the defect this module
 * exists to avoid:
 *
 *   1. NO entry attached (`block.available !== true`). The ordinary
 *      historical report. It states its own absence with the payload's
 *      reason: "nobody retained an extension for this execution".
 *   2. AN entry attached whose OWN extension is unreadable
 *      (`entry.snapshot.available !== true`). The role and the scope it
 *      was matched against are real and are shown; the measurement is
 *      absent with its reason. The envelope's `available` therefore means
 *      "an entry is attached", NOT "the extension resolved", and the two
 *      levels are reported separately because they are different facts.
 *   3. AN entry whose identity is not this report's own. That is NOT an
 *      absence -- it is a wiring defect -- so nothing from it is shown and
 *      the refusal says so.
 *   4. AN entry whose declared CONTRACT VERSION this view cannot read, or
 *      whose record declares one at a level this contract never puts one on.
 *      The record may claim `available: true`; an unknown schema or
 *      calculation version is still not read, and not read partially through
 *      the fields it happens to share with the supported one. The refusal
 *      names the level and the versions the record declared.
 *
 * The guards below are DEFENSIVE. The Python boundary already refused a
 * foreign or self-contradicting entry before this page existed (see
 * `rtb.reporting.html.role_snapshot_payload`), so what they protect is a
 * hand-built payload, a vendored copy of the page, or a future caller
 * that reaches this renderer directly. The report's own stage and
 * candidate are the authority; the entry's claimed role is never used to
 * CHOOSE which role this page is showing.
 *
 * An entry must also agree with ITSELF. A record claiming one candidate in
 * its scope and carrying another inside its own retained identity leaves a
 * reader unable to tell which field is the wrong one, and rendering the
 * convenient half of a self-contradicting record is how a foreign value
 * ends up inside a verified-looking block.
 *
 * TWO RULES EVERY VALUE OBEYS. First, a value reaches the page only as the
 * exact text the entry persisted, written through `textContent`: nothing is
 * ever interpreted as HTML, and a STRUCTURED value is printed as its own
 * JSON text rather than as `[object Object]`, which is what the React
 * dossier already does with the same fact (`FactValue` in
 * `frontend/src/components/RoleSnapshot.tsx`). That includes the operator's
 * execution profile and the raw parameter document: they are persisted
 * context facts of THIS execution, like every other one, and withholding
 * them would be this page inventing a privacy rule the contract never
 * declared. Second, a fact whose own status is not `available` keeps its
 * persisted status and reason instead of a value -- never a zero, never a
 * currency, a capital or a clock this page supplied for it.
 *
 * AND ONE GUARD RUNS BEFORE ANY OF IT. The extension's declared contract
 * versions are compared against the ones this build reads, so a payload
 * written under a schema or calculation version this view cannot interpret
 * is refused whole -- not read generously as the newest version, and not
 * partially, with the sections it happens to resemble.
 *
 * The label maps below name the contract's own machine tokens in Spanish,
 * so an operator is not made to decode `paired_net_slices`; an unknown
 * token is shown AS ITSELF rather than guessed at or blanked, because a
 * token this file has not heard of is a fact about the contract version,
 * not a licence to hide it. The ROLE label is the one thing this file does
 * NOT name: the projection publishes `entry.label` with every entry, so
 * that is what is shown, and an entry with no label falls back to the
 * contract's own role token instead of a Spanish name kept here -- a
 * second copy of those three labels is a second place for them to drift. */

// oxlint-disable-next-line no-unused-vars -- exported into the generated HTML global scope
var RTBSnapshot = (function () {
  "use strict";

  var F = RTBFormat;

  /* The three stages this contract binds to a role. A stage outside them has
   * no role, so a supplied entry cannot be verified against the report at
   * all and is refused rather than shown. There is deliberately NO second
   * copy of the Spanish role labels here: the projection publishes
   * `entry.label` with each entry, so this renderer shows it and falls back
   * to the role TOKEN -- never to a Spanish name of its own that could drift
   * from the contract's. */
  var ROLE_FOR_STAGE = {
    "in-sample": "initial_is",
    "winner-revalidation": "selected_is",
    "out-of-sample": "final_oos"
  };

  var STATUS_LABELS = {
    available: "Disponible",
    unavailable: "No disponible",
    inconclusive: "Inconcluso",
    not_applicable: "No aplica"
  };

  var UNIT_LABELS = {
    account_currency: "Moneda de la cuenta",
    percent: "Porcentaje",
    count: "Recuento",
    ratio: "Ratio",
    days: "Días"
  };

  /* The population a number was measured OVER. The token is always shown
   * beside its gloss, because two of them differ by a fact that changes how
   * the number may be read: a paired net slice is a prorated slice of one
   * operation, while a completed operation is a provable lifecycle counted
   * once, and a closing deal row is a third thing again. */
  var POPULATION_LABELS = {
    not_applicable: "sin muestra aplicable",
    closing_deal_rows: "deals de cierre (bruto)",
    winning_closing_deal_rows: "deals de cierre ganadores",
    losing_closing_deal_rows: "deals de cierre perdedores",
    reported_deal_rows: "filas de deals informadas",
    paired_net_slices: "tramos emparejados (incluye cierres parciales)",
    winning_paired_net_slices: "tramos emparejados ganadores",
    losing_paired_net_slices: "tramos emparejados perdedores",
    completed_operation: "operaciones completadas (ciclo completo probado)",
    source_deal_rows: "filas de deals del informe"
  };

  /* The existing 19-field `PerformanceSummary`, under the names the
   * operator metric table already uses. Fifteen numeric fields plus the
   * four time fields. */
  var SUMMARY_FIELD_LABELS = {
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
    first_trade_at: "Primera operación negociada",
    last_trade_at: "Última operación negociada",
    balance_series_starts_at: "Inicio de la serie de balance (depósito inicial)",
    balance_series_ends_at: "Fin de la serie de balance"
  };

  var CONTEXT_LABELS = {
    model: "Modelo de ejecución",
    timeframe: "Temporalidad solicitada",
    configured_start: "Ventana configurada · inicio",
    configured_end: "Ventana configurada · fin",
    configured_clock: "Reloj de la ventana configurada",
    parameters_json: "Parámetros de la ejecución",
    code_identity: "Identidad de código",
    profile_identity: "Perfil de ejecución",
    dataset_identity: "Conjunto de datos",
    receipt_reference: "Referencia del recibo",
    authentication: "Autenticación",
    risk_sizing: "Base de riesgo",
    report_symbol: "Activo del informe",
    report_expert: "Experto del informe",
    report_period: "Período del informe",
    report_timeframe: "Temporalidad del informe",
    report_window_start: "Período del informe · inicio",
    report_window_end: "Período del informe · fin",
    observed_start: "Primera operación observada",
    observed_end: "Última operación observada",
    observed_clock: "Reloj de los extremos observados",
    currency: "Divisa del informe"
  };

  /* `model` is rendered ONCE, in the scope block, where a reader looks for
   * it; the scope row carries that fact's own status and reason, so the
   * value still has exactly one authority on the page. */
  var CONTEXT_ORDER = [
    "timeframe", "configured_start", "configured_end", "configured_clock",
    "report_symbol", "report_expert", "report_period", "report_timeframe",
    "report_window_start", "report_window_end",
    "observed_start", "observed_end", "observed_clock", "currency",
    "code_identity", "dataset_identity", "receipt_reference", "risk_sizing",
    "authentication", "profile_identity", "parameters_json"
  ];

  var EVIDENCE_FIELDS = [
    ["report_sha256", "SHA-256 del informe"],
    ["raw_report_sha256", "SHA-256 de los bytes retenidos"],
    ["raw_report_byte_length", "Bytes retenidos"],
    ["retained_raw_report", "Informe nativo retenido"],
    ["snapshot_content_sha256", "SHA-256 del contenido retenido"],
    ["rich_content_sha256", "SHA-256 del contenido enriquecido"],
    ["evidence_locator", "Localizador de evidencia"],
    ["snapshot_created_at_utc", "Extensión creada (UTC)"],
    ["recorded_at_utc", "Extensión registrada (UTC)"],
    ["persisted_generations", "Generaciones persistidas del alcance"]
  ];

  /* The contract versions this renderer KNOWS HOW TO READ. The three values
   * are the canonical ones this build stores: `SCHEMA_VERSION`,
   * `CALCULATION_VERSION` and `RICH_CALCULATION_VERSION` in
   * `backend/src/rtb/backtest_snapshot_contract.py`, and the same three
   * `frontend/report/final-results/page.js` declares as
   * `SNAPSHOT_SUPPORTED_VERSIONS`.
   *
   * Copying them here is the POINT rather than a duplication to avoid. The
   * storage projection refuses an unsupported generation on its own, but this
   * renderer is also reachable with a hand-built payload, a vendored copy of
   * the page or a future caller -- and a record that CLAIMS `available: true`
   * over a version this view cannot interpret must be refused rather than
   * read through the fields it happens to share with the supported one. The
   * scope block still prints what the entry declares, so a reader sees which
   * contract version an entry was written under. */
  var SUPPORTED_VERSIONS = {
    schema: 1,
    calculation: "backtest-snapshot-v1",
    rich: "backtest-rich-v1"
  };

  /* Each declared field with the supported value it must equal. Declared as a
   * LIST rather than three hand-written comparisons so the guard, its refusal
   * text and its tests cannot disagree about which fields were checked. */
  var VERSION_KEYS = [
    ["schema_version", "schema"],
    ["calculation_version", "calculation"],
    ["rich_calculation_version", "rich"]
  ];

  /* WHERE those three versions are declared, DERIVED from the canonical
   * projection instead of assumed. `RoleSnapshotIdentityProjection` -- in
   * `rtb.api.models` and in `frontend/src/api/types.ts`, both fed by
   * `rtb.storage.final_results_report._role_entry` -- is the ONE level that
   * carries them, and it carries all three: neither projection types any of
   * them as optional. The role ENTRY and the extension SNAPSHOT declare NONE,
   * so this file invents no version field for either level. A version key
   * sitting on one of those levels is a location this contract does not
   * define, and the guard refuses it by name rather than reading the record
   * through the nested identity's supported versions. */
  var VERSION_LEVEL_LABELS = {
    entry: "nivel de la entrada del rol",
    snapshot: "nivel de la extensión retenida",
    identity: "identidad retenida"
  };

  function byId(id) {
    return id ? document.getElementById(id) : null;
  }

  function el(tag, className, parent) {
    return F.html(tag, className, parent);
  }

  /* A scalar rendered as text, or `null` for anything that is not one. */
  function scalar(value) {
    if (value === null || value === undefined) return null;
    var type = typeof value;
    if (type === "string") return value === "" ? null : value;
    if (type === "number") return isFinite(value) ? String(value) : null;
    if (type === "boolean") return value ? "sí" : "no";
    return null;
  }

  /* A STRUCTURED persisted value, printed as its own JSON text. Written
   * through `textContent` by the caller, so a JSON body containing markup is
   * shown as the characters it is and never parsed. `null` for a value with
   * no serializable text at all -- an absence the fact's own status and
   * reason report, exactly as they do for a null value. */
  function structuredText(value) {
    try {
      var text = JSON.stringify(value);
      return typeof text === "string" && text !== "" ? text : null;
    } catch (error) {
      return null;
    }
  }

  /* The exact text of one persisted fact's value, or `null` when the fact has
   * no value to show. Only an `available` fact carries one: a legacy row with
   * a filler number beside an `unavailable` status stays a dash with its
   * reason, and a real zero -- which IS a result -- stays a zero. */
  function factValueText(fact) {
    if (!fact || typeof fact !== "object") return null;
    if (fact.status !== "available") return null;
    if (fact.value !== null && typeof fact.value === "object") {
      return structuredText(fact.value);
    }
    return scalar(fact.value);
  }

  function tokenText(value, fallback) {
    var text = scalar(value);
    return text === null ? fallback : text;
  }

  /* A value is shown as a MEASUREMENT only when its own status says it was
   * measured. A legacy row that still carries a filler number beside an
   * `unavailable` status therefore reads as a dash with its reason, while a
   * real zero -- which IS a result -- stays a zero. */
  function measured(value, status, unit) {
    if (status !== "available") return F.DASH;
    if (typeof value === "number" && isFinite(value)) {
      return unit === "count" ? F.nf(value, 0) : F.nf(value, 2);
    }
    var text = scalar(value);
    return text === null ? F.DASH : text;
  }

  function statusLabel(status) {
    return STATUS_LABELS[status] || tokenText(status, "No disponible");
  }

  function unitLabel(unit) {
    return UNIT_LABELS[unit] || tokenText(unit, F.DASH);
  }

  function populationText(population) {
    var token = tokenText(population, null);
    if (token === null) return F.DASH;
    var gloss = POPULATION_LABELS[token];
    return gloss ? token + " (" + gloss + ")" : token;
  }

  function roleLabel(entry, expectedRole) {
    var published = scalar(entry.label);
    if (published !== null) return published;
    return tokenText(entry.role, tokenText(expectedRole, "Rol sin etiqueta"));
  }

  /* The attempt the READER authenticated for this role, which is a
   * different fact from the identity the extension was found under: a role
   * with no authenticated attempt is not the same as one whose attempt
   * was never spelled the same way twice. */
  function authenticatedAttemptText(value) {
    if (value === null || value === undefined || value === "") return "no aplica a este rol";
    return scalar(value) === null ? F.DASH : scalar(value);
  }

  /* The initial in-sample execution documents NO professional attempt, and a
   * persisted record spells that absence as SQL NULL or as the empty string
   * -- one absence in either spelling. Every other role states one. */
  function attemptText(value, role) {
    if (value === null || value === undefined || value === "") {
      return role === "initial_is" ? "no aplica" : F.DASH;
    }
    return scalar(value) === null ? F.DASH : scalar(value);
  }

  function curveText(metric) {
    var parts = [];
    if (scalar(metric.basis) !== null) parts.push(String(metric.basis));
    if (metric.curve_basis && metric.curve_basis !== "not_applicable") {
      parts.push("curva " + String(metric.curve_basis));
    }
    if (metric.window_basis && metric.window_basis !== "not_applicable") {
      parts.push("ventana " + String(metric.window_basis));
    }
    return parts.length ? parts.join(" · ") : F.DASH;
  }

  function sampleText(metric) {
    if (metric.sample_size === null || metric.sample_size === undefined) return F.DASH;
    return "n = " + F.nf(metric.sample_size, 0) + " · " + populationText(metric.sample_basis);
  }

  /* The native labels this value was READ from, with the row and cell they
   * sat in. Rendered one line each rather than as an object, because the
   * provenance of a native number is exactly what makes it checkable. */
  function tracesText(metric) {
    var traces = metric.native_traces;
    if (!Array.isArray(traces) || !traces.length) return F.DASH;
    return traces
      .map(function (trace) {
        return tokenText(trace.source_label, "etiqueta sin declarar") +
          " = «" + tokenText(trace.raw_value, "") + "»" +
          " (fila " + F.nf(trace.row_index, 0) + ", celda " + F.nf(trace.cell_index, 0) + ")";
      })
      .join(" · ");
  }

  /* One labelled row. `meta` entries are `[className, text]` pairs, so a
   * caller adds the persisted reason and status without this function
   * knowing which of them the call site has. */
  function row(dl, key, label, valueText, meta) {
    var wrap = el("div", "snapshot-row", dl);
    wrap.setAttribute("data-key", key);
    el("dt", null, wrap).textContent = label;
    var dd = el("dd", null, wrap);
    el("span", "snapshot-value", dd).textContent = valueText === null ? F.DASH : valueText;
    (meta || []).forEach(function (item) {
      if (!item) return;
      el("small", item[0], dd).textContent = item[1];
    });
    return dd;
  }

  function factRow(dl, key, label, fact) {
    var hasFact = fact && typeof fact === "object";
    var status = hasFact ? fact.status : null;
    return row(dl, key, label, hasFact ? factValueText(fact) : null, [
      ["snapshot-status", statusLabel(status)],
      ["snapshot-reason", tokenText(hasFact ? fact.reason : null, "motivo no declarado en el contexto retenido")],
      hasFact && fact.source_ref ? ["snapshot-id", String(fact.source_ref)] : null
    ]);
  }

  /* A block that states something rather than showing values. `state` is
   * this renderer's own word for WHY, so a test can tell a refusal from an
   * absence without parsing Spanish prose. */
  function blockNode(host, state, reason) {
    var node = el("div", "snapshot-block", host);
    node.setAttribute("data-role-snapshot-state", state);
    if (reason) node.setAttribute("data-role-snapshot-reason", reason);
    return node;
  }

  function statement(host, state, reason, text, detail) {
    var node = blockNode(host, state, reason);
    el("p", "snapshot-lead", node).textContent = text;
    if (detail) el("small", "snapshot-reason", node).textContent = detail;
    return node;
  }

  function subhead(parent, text) {
    var node = el("h3", "snapshot-subhead", parent);
    node.textContent = text;
    return node;
  }

  /* The identity the entry was matched against, restated from the ENTRY's
   * own fields. Nothing here is read out of the retained payload except the
   * contract versions and the evidenced model, so an unreadable extension
   * still shows a real role and a real scope. */
  function scopeBlock(card, entry, identity, expectedRole, snapshot) {
    var declared = snapshot && typeof snapshot.identity === "object" ? snapshot.identity : null;
    var dl = el("dl", "snapshot-scope", card);
    row(dl, "role", "Rol", roleLabel(entry, expectedRole), [
      ["snapshot-id", tokenText(entry.role, "rol sin declarar")]
    ]);
    row(dl, "stage", "Etapa", tokenText(entry.stage, tokenText(identity.stage, F.DASH)), [
      ["snapshot-id", "etapa del informe: " + tokenText(identity.stage, F.DASH)]
    ]);
    row(dl, "candidate", "Candidato del alcance verificado", tokenText(entry.scoped_candidate_id, F.DASH), [
      ["snapshot-id", "fila interna: " + tokenText(entry.scoped_candidate_db_id, F.DASH)]
    ]);
    row(dl, "backtest", "Fila de backtest", tokenText(entry.backtest_id, F.DASH), null);
    row(dl, "run_identity", "Identidad de ejecución retenida", tokenText(entry.run_identity, F.DASH), null);
    row(dl, "attempt_identity", "Intento retenido", attemptText(entry.attempt_identity, entry.role), null);
    row(dl, "scoped_attempt_identity", "Intento autenticado del alcance",
      authenticatedAttemptText(entry.scoped_attempt_identity), null);

    /* THE EVIDENCED MODEL, never a declared one. A phase's heading names
     * the model that phase exists for; only this fact, read from the
     * retained context, says which execution model was actually measured,
     * and an unevidenced model stays unknown with its reason. */
    var context = snapshot && typeof snapshot.context === "object" ? snapshot.context : null;
    factRow(dl, "model", "Modelo observado", context ? context.model : null);
    row(dl, "contract", "Contrato retenido", contractText(declared), null);

    /* The nested scope the entry was authenticated under, which is a
     * DIFFERENT fact from the identity the retained payload carries. */
    if (entry.authentication && typeof entry.authentication === "object") {
      row(dl, "authentication", "Autenticación del intento",
        statusLabel(entry.authentication.status), [
          ["snapshot-reason", tokenText(entry.authentication.limitation, "motivo no declarado")]
        ]);
    }
  }

  function contractText(declared) {
    if (!declared || typeof declared !== "object") return F.DASH;
    return "esquema " + tokenText(declared.schema_version, F.DASH) +
      " · cálculo " + tokenText(declared.calculation_version, F.DASH) +
      " · cálculo enriquecido " + tokenText(declared.rich_calculation_version, F.DASH);
  }

  function contextSection(card, context) {
    subhead(card, "Contexto de ejecución");
    if (!context || typeof context !== "object") {
      el("p", "snapshot-note", card).textContent =
        "La extensión no conserva contexto de ejecución para este rol.";
      return;
    }
    var dl = el("dl", "snapshot-rows snapshot-context", card);
    var seen = {};
    CONTEXT_ORDER.forEach(function (key) {
      if (!Object.prototype.hasOwnProperty.call(context, key)) return;
      seen[key] = true;
      factRow(dl, key, CONTEXT_LABELS[key] || key, context[key]);
    });
    /* An unknown key keeps its persisted name rather than disappearing:
     * adding a context fact upstream must never make metadata invisible
     * here. */
    Object.keys(context).forEach(function (key) {
      /* `model` is deliberately absent from `CONTEXT_ORDER`: it is rendered
       * once, in the scope block, from this same fact. */
      if (seen[key] || key === "model") return;
      factRow(dl, key, CONTEXT_LABELS[key] || key, context[key]);
    });
  }

  function evidenceSection(card, evidence) {
    subhead(card, "Evidencia retenida");
    if (!evidence || typeof evidence !== "object") {
      el("p", "snapshot-note", card).textContent =
        "La extensión no conserva evidencia retenida para este rol.";
      return;
    }
    var dl = el("dl", "snapshot-rows snapshot-evidence", card);
    var seen = {};
    EVIDENCE_FIELDS.forEach(function (field) {
      if (!Object.prototype.hasOwnProperty.call(evidence, field[0])) return;
      seen[field[0]] = true;
      var raw = evidence[field[0]];
      row(dl, field[0], field[1],
        typeof raw === "number" ? F.nf(raw, 0) : scalar(raw), null);
    });
    Object.keys(evidence).forEach(function (key) {
      if (seen[key]) return;
      row(dl, key, key, scalar(evidence[key]), null);
    });
  }

  function summaryValueRow(dl, item) {
    var field = tokenText(item.field, "campo");
    return row(dl, field, SUMMARY_FIELD_LABELS[field] || field,
      measured(item.value, item.status, item.unit), [
        ["snapshot-status", statusLabel(item.status)],
        ["snapshot-unit", unitLabel(item.unit) +
          (scalar(item.currency) === null ? "" : " · " + scalar(item.currency))],
        ["snapshot-id", tokenText(item.basis, "base sin declarar") + " · " + populationText(item.population)],
        ["snapshot-reason", tokenText(item.reason, "motivo no declarado")]
      ]);
  }

  function summaryTimeRow(dl, item) {
    var field = tokenText(item.field, "campo");
    var valueText = item.status === "available" ? tokenText(item.value, F.DASH) : null;
    return row(dl, field, SUMMARY_FIELD_LABELS[field] || field, valueText, [
      ["snapshot-status", statusLabel(item.status)],
      ["snapshot-id", "reloj: " + tokenText(item.clock, "sin reloj evidenciado")],
      ["snapshot-reason", tokenText(item.reason, "motivo no declarado")]
    ]);
  }

  function summarySection(card, summary) {
    subhead(card, "Resumen de 19 campos (PerformanceSummary)");
    if (!summary || typeof summary !== "object") {
      el("p", "snapshot-note", card).textContent =
        "La extensión no conserva el resumen de 19 campos.";
      return;
    }
    if (summary.available !== true) {
      el("p", "snapshot-note", card).textContent =
        "Resumen no disponible: " + tokenText(summary.unavailable_reason, "motivo no declarado") + ".";
      return;
    }
    var values = el("dl", "snapshot-rows snapshot-summary-values", card);
    (Array.isArray(summary.values) ? summary.values : []).forEach(function (item) {
      summaryValueRow(values, item);
    });
    el("h4", "snapshot-subhead", card).textContent = "Ventanas temporales del informe";
    var times = el("dl", "snapshot-rows snapshot-summary-times", card);
    (Array.isArray(summary.timestamps) ? summary.timestamps : []).forEach(function (item) {
      summaryTimeRow(times, item);
    });
    var context = summary.time_context;
    var ctx = el("dl", "snapshot-rows snapshot-summary-context", card);
    if (!context || typeof context !== "object") {
      row(ctx, "window", "Ventana medida de esta ejecución", null, [
        ["snapshot-reason", "el resumen no conserva su contexto de reloj ni de ventana"]
      ]);
      return;
    }
    row(ctx, "clock", "Reloj de las marcas temporales", tokenText(context.clock, F.DASH), [
      ["snapshot-reason", tokenText(context.clock_reason, "motivo no declarado")]
    ]);
    var bounds = context.window_from === null || context.window_from === undefined ||
      context.window_to === null || context.window_to === undefined
      ? null
      : tokenText(context.window_from, "") + " → " + tokenText(context.window_to, "");
    row(ctx, "window", "Ventana medida de esta ejecución", bounds, [
      ["snapshot-status", statusLabel(context.window_status)],
      ["snapshot-reason", tokenText(context.window_reason, "motivo no declarado")]
    ]);
  }

  function metricCard(parent, metric) {
    var card = el("div", "snapshot-metric", parent);
    card.setAttribute("data-metric", tokenText(metric.identifier, "sin identificador"));
    var head = el("div", "snapshot-metric-head", card);
    el("span", "snapshot-metric-meaning", head).textContent =
      tokenText(metric.meaning, tokenText(metric.identifier, "Medición sin nombre"));
    var value = el("span", "snapshot-metric-value", head);
    value.textContent = measured(metric.value, metric.status, metric.unit);
    if (scalar(metric.currency) !== null) {
      value.appendChild(document.createTextNode(" " + scalar(metric.currency)));
    }
    el("span", "snapshot-unit", head).textContent = unitLabel(metric.unit);

    var meta = el("p", "snapshot-metric-meta", card);
    el("span", "snapshot-badge" + (metric.status === "available" ? " available" : ""), meta)
      .textContent = statusLabel(metric.status);
    el("small", "snapshot-id", meta).textContent = tokenText(metric.identifier, "sin identificador");
    /* The SOURCE line: which registry produced this number and from what.
     * `native_mt5` is a label read straight out of the tester report and
     * `rtb_derived` is a value this codebase computed from the retained
     * deals -- different evidence kinds, printed together and never
     * collapsed into one word. */
    el("small", "snapshot-id", meta).textContent = "fuente: " + tokenText(metric.source, F.DASH) +
      " · registro: " + tokenText(metric.registry, F.DASH);
    el("small", "snapshot-id", meta).textContent = "base: " + curveText(metric);
    el("small", "snapshot-id", meta).textContent = "fórmula: " + tokenText(metric.formula_version, F.DASH);
    el("small", "snapshot-id", meta).textContent = "población: " + populationText(metric.count_basis);
    el("small", "snapshot-id", meta).textContent = "muestra: " + sampleText(metric);
    el("small", "snapshot-id", meta).textContent = "trazas nativas: " + tracesText(metric);
    el("small", "snapshot-reason", meta).textContent = tokenText(metric.reason, "motivo no declarado");
    var flags = Array.isArray(metric.quality_flags) ? metric.quality_flags : [];
    flags.forEach(function (flag) {
      el("small", "snapshot-flag", meta).textContent = tokenText(flag, "bandera sin nombre");
    });
  }

  function groupsSection(card, groups) {
    subhead(card, "Métricas agrupadas");
    if (!Array.isArray(groups) || !groups.length) {
      el("p", "snapshot-note", card).textContent =
        "La extensión no conserva métricas agrupadas para este rol.";
      return;
    }
    groups.forEach(function (group) {
      if (!group || typeof group !== "object") return;
      var section = el("section", "snapshot-group", card);
      section.setAttribute("data-group", tokenText(group.key, "sin clave"));
      el("h4", "snapshot-subhead", section).textContent =
        tokenText(group.label, tokenText(group.key, "Grupo sin etiqueta"));
      var list = el("div", "snapshot-metrics", section);
      (Array.isArray(group.metrics) ? group.metrics : []).forEach(function (metric) {
        if (metric && typeof metric === "object") metricCard(list, metric);
      });
    });
  }

  function panelsSection(card, panels) {
    subhead(card, "Paneles estructurados");
    if (!Array.isArray(panels) || !panels.length) {
      el("p", "snapshot-note", card).textContent =
        "La extensión no conserva paneles estructurados para este rol.";
      return;
    }
    panels.forEach(function (panel) {
      if (!panel || typeof panel !== "object") return;
      var block = el("section", "snapshot-panel", card);
      block.setAttribute("data-panel", tokenText(panel.key, "sin clave"));
      el("h4", "snapshot-subhead", block).textContent =
        tokenText(panel.label, tokenText(panel.key, "Panel sin etiqueta")) +
        " · " + statusLabel(panel.status);
      el("small", "snapshot-reason", block).textContent =
        tokenText(panel.reason, "motivo no declarado");
      var list = el("ul", "snapshot-panel-rows", block);
      (Array.isArray(panel.rows) ? panel.rows : []).forEach(function (rowItem) {
        if (!rowItem || typeof rowItem !== "object") return;
        var item = el("li", null, list);
        item.setAttribute("data-row", tokenText(rowItem.key, "sin clave"));
        el("strong", null, item).textContent = tokenText(rowItem.label, tokenText(rowItem.key, "Fila"));
        (Array.isArray(rowItem.measures) ? rowItem.measures : []).forEach(function (measure) {
          el("span", "snapshot-measure", item).textContent =
            tokenText(measure.name, "medida") + ": " +
            measured(measure.value, measure.status, measure.unit) +
            (measure.status === "available" ? "" : " (" + statusLabel(measure.status) + ")");
        });
      });
      (Array.isArray(panel.flags) ? panel.flags : []).forEach(function (flag) {
        if (!flag || typeof flag !== "object") return;
        var item = el("li", "snapshot-flag", list);
        item.setAttribute("data-flag", tokenText(flag.identifier, "sin identificador"));
        el("strong", null, item).textContent = tokenText(flag.meaning, "Bandera sin nombre") + ": ";
        item.appendChild(document.createTextNode(scalar(flag.value) === null ? F.DASH : scalar(flag.value)));
        el("small", "snapshot-reason", item).textContent = tokenText(flag.reason, "motivo no declarado");
      });
    });
  }

  function notesSection(card, notes) {
    if (!Array.isArray(notes) || !notes.length) return;
    subhead(card, "Notas de procedencia");
    var list = el("ul", "snapshot-panel-rows", card);
    notes.forEach(function (note) {
      el("li", null, list).textContent = tokenText(note, "");
    });
  }

  /* Whether this entry's own retained identity contradicts the entry that
   * carries it. `declared` is `snapshot.identity`; the comparison is
   * INTERNAL to the record -- it says the two spellings of one identity
   * agree, never that either was captured from this run's native report. */
  function retainedAgrees(key, role, declared, entry) {
    function normalize(value) {
      var normal = value === undefined ? null : value;
      if (key === "attempt_identity" && role === "initial_is" && normal === "") return null;
      return normal;
    }
    return normalize(declared[key]) === normalize(entry[key]);
  }

  function scopeMismatch(entry, identity, expectedRole) {
    if (entry.role !== expectedRole) {
      return {
        code: "role_is_not_this_reports",
        text: "El rol declarado por la extensión («" + tokenText(entry.role, "sin rol") +
          "») no es el rol de la etapa de este informe («" + expectedRole +
          "»). No se muestra ningún valor: sería el de otra ejecución."
      };
    }
    if (entry.scoped_candidate_id !== identity.candidate_id) {
      return {
        code: "candidate_is_not_this_reports",
        text: "La extensión está atribuida a otro candidato que el de este informe " +
          "(«" + tokenText(entry.scoped_candidate_id, "sin candidato") + "»). " +
          "No se muestra ningún valor ajeno."
      };
    }
    if (entry.stage !== null && entry.stage !== undefined &&
      ROLE_FOR_STAGE[entry.stage] !== entry.role) {
      return {
        code: "stage_disagrees_with_role",
        text: "La extensión declara una etapa («" + tokenText(entry.stage, "sin etapa") +
          "») que no corresponde a su propio rol, así que sus campos se contradicen " +
          "y ninguno se muestra."
      };
    }
    var snapshot = entry.snapshot;
    if (!snapshot || typeof snapshot !== "object") return null;
    var declared = snapshot.identity;
    if (declared === undefined || declared === null) return null;
    if (typeof declared !== "object") {
      return {
        code: "retained_identity_unreadable",
        text: "La identidad retenida de la extensión no es legible, así que no se puede " +
          "comprobar contra el alcance con el que se adjuntó."
      };
    }
    if (declared.candidate_id !== entry.scoped_candidate_id || declared.role !== entry.role) {
      return {
        code: "entry_contradicts_itself",
        text: "La extensión se contradice: su identidad retenida nombra otro candidato u otro " +
          "rol que el alcance con el que se adjuntó. No se puede saber cuál de los dos campos " +
          "es el correcto, así que no se muestra ninguno."
      };
    }
    var inconsistent = ["stage", "run_identity", "attempt_identity"].filter(function (key) {
      return !retainedAgrees(key, entry.role, declared, entry);
    });
    if (inconsistent.length) {
      return {
        code: "entry_contradicts_itself",
        text: "La extensión se contradice: su identidad retenida no coincide con la que ella " +
          "misma declara en " + inconsistent.join(", ") + ", así que ninguno de los dos " +
          "valores se muestra."
      };
    }
    return null;
  }

  /* Whether one level declares a version this build does not read. Only the
   * fields the level ACTUALLY carries are compared: an absent key is an
   * absence rather than a mismatch, which is why presence is judged by
   * `declaredVersionKeys`/`declaresEveryVersion` and agreement by this. */
  function versionMismatch(declared) {
    if (!declared || typeof declared !== "object") return false;
    return VERSION_KEYS.some(function (pair) {
      if (!Object.prototype.hasOwnProperty.call(declared, pair[0])) return false;
      return declared[pair[0]] !== SUPPORTED_VERSIONS[pair[1]];
    });
  }

  /* The version keys a level really carries, so "declares none" can be told
   * apart from "declares the supported one". */
  function declaredVersionKeys(declared) {
    if (!declared || typeof declared !== "object") return [];
    return VERSION_KEYS.filter(function (pair) {
      return Object.prototype.hasOwnProperty.call(declared, pair[0]);
    }).map(function (pair) { return pair[0]; });
  }

  function declaresEveryVersion(declared) {
    return VERSION_KEYS.every(function (pair) {
      return Object.prototype.hasOwnProperty.call(declared, pair[0]);
    });
  }

  function versionRefusalText(level, declared) {
    return "La extensión declara un contrato que esta vista no sabe leer " +
      "(" + level + " · esquema " + tokenText(declared.schema_version, "sin declarar") +
      " · cálculo " + tokenText(declared.calculation_version, "sin declarar") +
      " · cálculo enriquecido " + tokenText(declared.rich_calculation_version, "sin declarar") +
      "). Ninguno de sus valores se interpreta ni se muestra.";
  }

  /* `null` when the versions this extension declares are the ones this build
   * reads, or the refusal to draw anything otherwise.
   *
   * ALL THREE LEVELS of the canonical projection are consulted. The role
   * ENTRY and the extension SNAPSHOT declare NO version at all -- see
   * `VERSION_LEVEL_LABELS` -- so a version key on either one is a location
   * this contract does not define, and that record is refused instead of
   * being read through the nested identity's supported versions. The nested
   * IDENTITY is where the contract DOES declare them, and it must declare ALL
   * THREE: an undeclared version is an unknown contract, not a version that
   * agreed with the supported one, and a record claiming `available: true`
   * with no identity at all declares none of them.
   *
   * The OFFENDING level is the one named in the refusal, so the reported
   * versions are the ones that disagreed rather than a supported neighbour's.
   */
  function versionRefusal(entry, snapshot) {
    var labels = VERSION_LEVEL_LABELS;
    var undeclared = [
      [labels.entry, entry],
      [labels.snapshot, snapshot]
    ].filter(function (level) {
      return declaredVersionKeys(level[1]).length > 0;
    });
    if (undeclared.length) {
      return {
        code: "retained_extension_version_is_unsupported_by_this_build",
        text: versionRefusalText(undeclared[0][0], undeclared[0][1])
      };
    }
    var declared = snapshot && typeof snapshot.identity === "object" &&
      snapshot.identity !== null ? snapshot.identity : null;
    if (declared === null || !declaresEveryVersion(declared) || versionMismatch(declared)) {
      return {
        code: "retained_extension_version_is_unsupported_by_this_build",
        text: versionRefusalText(labels.identity, declared === null ? {} : declared)
      };
    }
    return null;
  }

  /* Render ONE published role entry into `options.host`.
   *
   * `options.block` is the page payload's `role_snapshot` envelope and
   * `options.identity` is the report's own identity block. Availability is
   * read from the ENVELOPE (`block.available`) for "is an entry attached",
   * and from the entry's own extension for "could the measurement be read";
   * the two are reported separately and never collapsed. */
  function render(options) {
    var host = byId(options.host);
    if (!host) return;
    var section = byId(options.section);
    if (section) section.hidden = false;
    host.textContent = "";
    var heading = byId(options.heading);
    if (heading) heading.textContent = "Extensión retenida por rol";
    var note = byId(options.note);
    if (note) {
      note.textContent =
        "El rol, su alcance y su extensión retenida son los que el ciclo de vida de esta " +
        "ejecución persistió. Los valores, unidades, bases, poblaciones, motivos y versiones " +
        "se copian del contrato persistido; una ausencia se informa con su motivo y nunca se " +
        "sustituye con otro rol, otro candidato ni un cero.";
    }

    var block = options.block && typeof options.block === "object" ? options.block : null;
    var identity = options.identity && typeof options.identity === "object" ? options.identity : {};

    if (!block || block.available !== true) {
      return statement(host, "absent", "no_entry_attached",
        "Este informe no lleva ninguna ejecución verificada adjunta: su ciclo de vida no " +
        "retuvo una extensión por rol.",
        detailOf(block));
    }

    var entry = block.entry;
    if (!entry || typeof entry !== "object") {
      return statement(host, "refused", "unusable_entry",
        "El informe declara una extensión adjunta, pero la entrada que la describe no es " +
        "legible. No se muestra ningún valor.");
    }

    var expectedRole = ROLE_FOR_STAGE[identity.stage];
    if (!expectedRole) {
      return statement(host, "refused", "stage_without_role",
        "La etapa de este informe («" + tokenText(identity.stage, "sin etapa") + "») no tiene " +
        "un rol asociado en este contrato, así que no hay contra qué verificar la extensión " +
        "adjunta. No se muestra ningún valor.");
    }
    if (!identity.candidate_id) {
      return statement(host, "refused", "report_without_candidate",
        "Este informe no declara candidato, así que la extensión adjunta no se puede " +
        "atribuir a esta ejecución. No se muestra ningún valor.");
    }

    var mismatch = scopeMismatch(entry, identity, expectedRole);
    if (mismatch) return statement(host, "refused", mismatch.code, mismatch.text);

    /* BOTH levels must agree before a value is shown: the ENVELOPE said an
     * entry is attached (checked above), and the entry's own extension says
     * the measurement resolved. `available` on the envelope is deliberately
     * NOT read as "the extension resolved". */
    var snapshot = entry.snapshot && typeof entry.snapshot === "object" ? entry.snapshot : null;
    var declared = snapshot && typeof snapshot.identity === "object" ? snapshot.identity : null;
    var claimedAvailable = snapshot !== null && snapshot.available === true &&
      entry.availability === "available";

    /* THE VERSION GUARD runs HERE, before a single value is read out of the
     * payload and before the scope block reads the evidenced model out of the
     * context. A payload claiming `available: true` over a contract version
     * this view does not know -- or declaring one at a level this contract
     * never puts one on -- is refused whole, so no metric, no context fact and
     * no summary value is drawn from it, and no value of a neighbouring role
     * stands in. An entry or extension that claims UNAVAILABLE is untouched by
     * this guard: its own persisted reason is the honest answer there. */
    if (claimedAvailable) {
      var unsupported = versionRefusal(entry, snapshot);
      if (unsupported) {
        return statement(host, "unsupported", unsupported.code, unsupported.text);
      }
    }

    var readable = claimedAvailable && declared !== null;

    var card = blockNode(host, readable ? "detail" : "unavailable",
      readable ? null : "retained_extension_unreadable");
    /* The retained payload is READ only when it is readable: the scope block
     * takes the snapshot for its contract versions and its evidenced model,
     * and an unreadable extension must not leak either. The entry-level
     * fields above it are the reader's own resolved facts and are shown in
     * both cases. */
    scopeBlock(card, entry, identity, expectedRole, readable ? snapshot : null);

    if (!readable) {
      el("p", "snapshot-lead", card).textContent =
        "El ciclo de vida resolvió una ejecución para este rol, pero su extensión retenida no " +
        "se puede leer. El alcance de arriba es real; ningún valor se reconstruye ni se " +
        "sustituye por el de otro rol.";
      var reason = scalar(snapshot ? snapshot.unavailable_reason : null) ||
        scalar(entry.unavailable_reason);
      el("small", "snapshot-reason", card).textContent =
        reason === null ? "motivo no declarado" : reason;
      return card;
    }

    contextSection(card, snapshot.context);
    summarySection(card, snapshot.summary);
    evidenceSection(card, snapshot.evidence);
    groupsSection(card, snapshot.groups);
    panelsSection(card, snapshot.panels);
    notesSection(card, snapshot.notes);
    return card;
  }

  /* The envelope's own published reason and detail, printed as tokens: a
   * token is a stable fact about WHY, while prose would be this file's
   * guess at it. */
  function detailOf(block) {
    if (!block || typeof block !== "object") return null;
    var reason = scalar(block.unavailable_reason);
    var detail = scalar(block.unavailable_detail);
    if (reason === null && detail === null) return null;
    return "motivo: " + (reason === null ? "no declarado" : reason) +
      (detail === null ? "" : " · detalle: " + detail);
  }

  return {
    render: render,
    statusLabel: statusLabel,
    unitLabel: unitLabel,
    populationText: populationText
  };
})();
