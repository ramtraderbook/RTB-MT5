import { useCallback, useEffect, useState } from "react";
import { getCampaignCreationSchema } from "../api/campaigns";
import type { CampaignCreationField } from "../api/types";
import { getWalkForwardPolicy, type WalkForwardPolicy } from "../api/walkForwardPolicy";
import type { ApiResult } from "../api/client";

type Props = {
  onLimits: (value: string) => void;
  onRobustness: (value: string) => void;
  timeframe?: string;
  trainStart?: string;
  oosStart?: string;
  onApplyPolicy?: (value: WalkForwardPolicy["walk_forward"]) => boolean;
  onApplyTruePolicy?: (value: NonNullable<NonNullable<WalkForwardPolicy["true_walk_forward"]>["config"]>) => boolean;
};

type CollectionRows = Record<string, Array<Record<string, string>>>;
const SCALAR_ITEM = "$value";
const POLICY = "robustness_config.monte_carlo.risk_policy";
const POLICY_RUIN = `${POLICY}.ruin_enabled`;
const POLICY_LABELS: Record<string, string> = {
  max_drawdown_pct: "Maximum drawdown (% of initial capital)",
  drawdown_percentile: "Drawdown level (simulated percentile)",
  min_profit_p10_pct: "Minimum P10 net profit (% of initial capital)",
  ruin_enabled: "Ruin limit",
  ruin_critical_loss_pct: "Critical loss (% of initial capital)",
  ruin_max_frequency_pct: "Maximum ruin frequency (% of simulations)",
};

function isPolicyField(field: CampaignCreationField): boolean {
  return field.path.startsWith(`${POLICY}.`);
}

// T4.3: the sourced cost-stress declaration, described field by field by the
// backend. Every operational value starts blank; nothing here supplies one.
const COST = "robustness_config.monte_carlo.cost_stress";
const COST_LABELS: Record<string, string> = {
  account_currency: "Account currency (code)",
  spread_extra_points_min: "Extra spread, minimum (points per trade)",
  spread_extra_points_max: "Extra spread, maximum (points per trade)",
  swap_extra_per_lot_night_min:
    "Extra swap, minimum (account currency per lot and charge-night)",
  swap_extra_per_lot_night_max:
    "Extra swap, maximum (account currency per lot and charge-night)",
  rollover_cutoff: "Rollover cutoff (HH:MM, broker server time)",
  valid_from: "Valid from (YYYY-MM-DD, broker server date)",
  valid_to: "Valid to (YYYY-MM-DD, broker server date)",
  source: "Source of these costs",
  observed_at_utc: "Observed at (YYYY-MM-DDTHH:MM:SSZ, UTC)",
};

function isCostField(field: CampaignCreationField): boolean {
  return field.path.startsWith(`${COST}.`);
}

function isBlank(raw: string | undefined): boolean {
  return raw === undefined || raw === "";
}

/** Whether the operator entered ANY cost value. Fixed protocol metadata alone
 * is not a declaration, so an untouched fieldset publishes no `cost_stress`. */
function costEntered(
  next: Record<string, string>, rows: CollectionRows, descriptors: CampaignCreationField[],
): boolean {
  return descriptors.some((field) => isCostField(field) && field.fixed === undefined && (
    field.collection ?
      (rows[field.path] ?? []).some((row) => !isBlank(row[SCALAR_ITEM])) :
      !isBlank(next[field.path])));
}
const NUMBER_LITERAL = "$number";
const JSON_NUMBER = /^-?(?:0|[1-9]\d*)(?:\.\d+)?(?:[eE][+-]?\d+)?$/;

function assign(root: Record<string, unknown>, path: string[], value: unknown): void {
  let cursor = root;
  for (const segment of path.slice(0, -1)) {
    const existing = cursor[segment];
    if (existing === null || typeof existing !== "object" || Array.isArray(existing)) {
      cursor[segment] = {};
    }
    cursor = cursor[segment] as Record<string, unknown>;
  }
  cursor[path.at(-1) ?? ""] = value;
}

function scalarValue(raw: string, field: CampaignCreationField): unknown {
  if (field.kind === "boolean") return raw === "true";
  if (field.kind === "integer" || field.kind === "number") return { [NUMBER_LITERAL]: raw };
  return raw;
}

function configJson(value: unknown): string {
  if (Array.isArray(value)) return `[${value.map(configJson).join(",")}]`;
  if (value !== null && typeof value === "object") {
    const record = value as Record<string, unknown>;
    if (Object.keys(record).length === 1 && typeof record[NUMBER_LITERAL] === "string") {
      const literal = record[NUMBER_LITERAL];
      return JSON_NUMBER.test(literal) ? literal : JSON.stringify(literal);
    }
    return `{${Object.entries(record).map(([key, item]) =>
      `${JSON.stringify(key)}:${configJson(item)}`).join(",")}}`;
  }
  return JSON.stringify(value);
}

function childrenFor(
  parent: CampaignCreationField, fields: CampaignCreationField[],
): CampaignCreationField[] {
  const prefix = `${parent.path}[]`;
  return fields.filter((field) => field.path.startsWith(`${prefix}.`));
}

export function CampaignGuidedConfig({ onLimits, onRobustness, timeframe = "", trainStart = "",
  oosStart = "", onApplyPolicy, onApplyTruePolicy }: Props) {
  const [fields, setFields] = useState<CampaignCreationField[] | null>(null);
  const [values, setValues] = useState<Record<string, string>>({});
  const [collections, setCollections] = useState<CollectionRows>({});
  const [error, setError] = useState<string | null>(null);
  const [recommendation, setRecommendation] = useState<{
    key: string; result: ApiResult<WalkForwardPolicy>;
  } | null>(null);
  const policyKey = JSON.stringify([timeframe, trainStart, oosStart]);

  useEffect(() => {
    if (!timeframe || !trainStart || !oosStart) return;
    let active = true;
    void getWalkForwardPolicy(timeframe, trainStart, oosStart).then((result) => {
      if (active) setRecommendation({ key: policyKey, result });
    });
    return () => { active = false; };
  }, [timeframe, trainStart, oosStart, policyKey]);

  const publish = useCallback((
    next: Record<string, string>, rows: CollectionRows, descriptors: CampaignCreationField[],
  ) => {
    const limits: Record<string, unknown> = {};
    const robustness: Record<string, unknown> = {};
    const declaredCost = costEntered(next, rows, descriptors);
    for (const field of descriptors.filter((item) => !item.path.includes("[]"))) {
      let value: unknown;
      if (isCostField(field) && !declaredCost) continue;
      if (field.positions) {
        // Fixed, named positions: published only when EVERY position is
        // entered, so a blank weekday is never dropped (shifting the rest)
        // nor read as zero; the backend then names the missing key.
        const cells = rows[field.path] ?? [];
        if (cells.length !== field.positions.length ||
          cells.some((cell) => isBlank(cell[SCALAR_ITEM]))) continue;
        value = cells.map((cell) => scalarValue(cell[SCALAR_ITEM], {
          ...field, kind: field.item_kind ?? "string", collection: false,
        }));
      } else if (field.collection) {
        const children = childrenFor(field, descriptors);
        value = (rows[field.path] ?? []).map((row) => {
          if (children.length === 0) return scalarValue(row[SCALAR_ITEM] ?? "", {
            ...field, kind: field.item_kind ?? "string", collection: false,
          });
          const item: Record<string, unknown> = {};
          for (const child of children) {
            const raw = row[child.path];
            if (raw === undefined || raw === "") continue;
            assign(
              item,
              child.path.slice(`${field.path}[].`.length).split("."),
              scalarValue(raw, child),
            );
          }
          return item;
        });
      } else if (field.fixed !== undefined) {
        value = field.fixed;
      } else if (isPolicyField(field) && field.nullable && next[POLICY_RUIN] === "false") {
        // A declared "no ruin limit" sends both ruin values as explicit nulls.
        value = null;
      } else {
        const raw = next[field.path];
        if (raw === undefined || raw === "") continue;
        value = scalarValue(raw, field);
      }
      const parts = field.path.split(".");
      if (parts[0] === "limits") assign(limits, parts.slice(1), value);
      if (parts[0] === "robustness_config") assign(robustness, parts.slice(1), value);
    }
    assign(robustness, ["sensitivity", "criterion"], { version: "distribution-v1" });
    if (descriptors.some((field) => field.path === "robustness_config.sensitivity.perturbations")) {
      assign(robustness, ["sensitivity", "mode"], "distribution-oat-v1");
    }
    onLimits(configJson(limits));
    onRobustness(configJson(robustness));
    setError(null);
  }, [onLimits, onRobustness]);

  const load = useCallback(async () => {
    const result = await getCampaignCreationSchema();
    if (result.kind !== "ok") {
      setError("The backend creation schema could not be loaded.");
      return;
    }
    const initial = Object.fromEntries(
      result.data.fields
        .filter((field) => !field.path.includes("[]") && !field.collection)
        .map((field) => [field.path, field.default_literal ??
          (field.default === undefined ? "" : String(field.default))]),
    );
    const initialCollections = Object.fromEntries(
      result.data.fields
        .filter((field) => field.collection && !field.path.includes("[]"))
        .map((field) => [field.path, field.positions ?
          field.positions.map(() => ({ [SCALAR_ITEM]: "" })) :
          Array.isArray(field.default) ?
            field.default.map((item) => ({ [SCALAR_ITEM]: String(item) })) : []]),
    );
    setFields(result.data.fields);
    setValues(initial);
    setCollections(initialCollections);
    publish(initial, initialCollections, result.data.fields);
  }, [publish]);

  useEffect(() => { void load(); }, [load]);

  if (fields === null) {
    return <section>
      <h3>Guided immutable configuration</h3>
      <p>Load the engine-owned field schema. No defaults are copied into this frontend.</p>
      <p>Loading the backend-owned field schema…</p>
      {error && <p role="alert">{error}</p>}
    </section>;
  }

  const updateScalar = (field: CampaignCreationField, raw: string) => {
    const next = { ...values, [field.path]: raw };
    setValues(next);
    publish(next, collections, fields);
  };

  const resolved = recommendation?.key === policyKey ? recommendation.result : null;
  const applyRecommendation = () => {
    if (resolved?.kind !== "ok") return;
    const policy = resolved.data.walk_forward;
    if (onApplyPolicy && !onApplyPolicy(policy)) return;
    const next = { ...values, ...Object.fromEntries(Object.entries(policy).map(([key, value]) =>
      [`robustness_config.walk_forward.${key}`, String(value)])) };
    setValues(next);
    if (!onApplyPolicy) publish(next, collections, fields);
  };
  const applyTrueRecommendation = () => {
    if (resolved?.kind !== "ok") return;
    const policy = resolved.data.true_walk_forward?.config;
    if (!policy || (onApplyTruePolicy && !onApplyTruePolicy(policy))) return;
    const next = { ...values, ...Object.fromEntries(Object.entries(policy).map(([key, value]) =>
      [`robustness_config.true_walk_forward.${key}`, String(value)])) };
    setValues(next);
    if (!onApplyTruePolicy) publish(next, collections, fields);
  };
  const policyFields = fields.filter(isPolicyField);
  const costFields = fields.filter(isCostField);
  const costLabel = (field: CampaignCreationField) =>
    COST_LABELS[field.path.slice(COST.length + 1)] ?? field.path;
  const updatePosition = (field: CampaignCreationField, index: number, raw: string) => {
    const cells = (collections[field.path] ?? []).map((cell, position) =>
      position === index ? { [SCALAR_ITEM]: raw } : cell);
    const nextCollections = { ...collections, [field.path]: cells };
    setCollections(nextCollections);
    publish(values, nextCollections, fields);
  };
  const ruinOff = values[POLICY_RUIN] === "false";
  const policyLabel = (field: CampaignCreationField) =>
    POLICY_LABELS[field.path.slice(POLICY.length + 1)] ?? field.path;

  return <section>
    <h3>Guided immutable configuration</h3>
    {resolved?.kind === "ok" && <div>
      <p>Folds depend on timeframe; minimum 230 days per fold, ≥60% profitable folds, and maximum profit share is 50% (65%/60% for 2/3 folds).</p>
      <dl className="policy-recommendation">
        <div><dt>Folds</dt><dd>{resolved.data.walk_forward.n_folds}</dd></div>
        <div><dt>Minimum days per fold</dt><dd>{resolved.data.walk_forward.min_fold_days}</dd></div>
        <div><dt>Minimum trades per fold</dt><dd>{resolved.data.walk_forward.min_trades_per_fold}</dd></div>
        <div><dt>Profitable folds required</dt><dd>{Number((resolved.data.walk_forward.min_profitable_fold_fraction * 100).toPrecision(12))} %</dd></div>
        <div><dt>Maximum profit share in one fold</dt><dd>{Number((resolved.data.walk_forward.max_fold_profit_share * 100).toPrecision(12))} %</dd></div>
      </dl>
      <button type="button" onClick={applyRecommendation}>Apply recommended walk-forward policy ({resolved.data.policy_version})</button>
    </div>}
    {resolved?.kind === "ok" && resolved.data.true_walk_forward && <div>
      <h4>True walk-forward recommendation</h4>
      <p>Adds Model4 forward validation before final OOS; about 4 windows × (shortlist + 1) Model4 runs.</p>
      {resolved.data.true_walk_forward.config ? <>
        <dl className="policy-recommendation">
          <div><dt>Mode</dt><dd>{resolved.data.true_walk_forward.config.mode === "ANCHORED" ? "Anchored" : resolved.data.true_walk_forward.config.mode}</dd></div>
          <div><dt>Windows</dt><dd>{resolved.data.true_walk_forward.config.n_windows}</dd></div>
          <div><dt>Training days</dt><dd>{resolved.data.true_walk_forward.config.train_days}</dd></div>
          <div><dt>Validation days</dt><dd>{resolved.data.true_walk_forward.config.validation_days}</dd></div>
          <div><dt>Step days</dt><dd>{resolved.data.true_walk_forward.config.step_days}</dd></div>
          <div><dt>Minimum trades per window</dt><dd>{resolved.data.true_walk_forward.config.min_trades_per_forward_window}</dd></div>
          <div><dt>Profitable windows required</dt><dd>{Number((resolved.data.true_walk_forward.config.min_profitable_fold_fraction * 100).toPrecision(12))} %</dd></div>
          <div><dt>Maximum profit share in one window</dt><dd>{Number((resolved.data.true_walk_forward.config.max_fold_profit_share * 100).toPrecision(12))} %</dd></div>
          <div><dt>Funnel stage</dt><dd>{resolved.data.true_walk_forward.config.funnel_stage ? "Enabled" : "Disabled"}</dd></div>
        </dl>
        <button type="button" onClick={applyTrueRecommendation}>Apply recommended true walk-forward (funnel stage)</button>
      </> : <p>Not available for {timeframe}: {resolved.data.true_walk_forward.reason ?? "reason unavailable"}</p>}
    </div>}
    {resolved?.kind === "validationError" && <p role="alert">
      {resolved.fieldErrors.map((item) => item.message).join("; ")}
    </p>}
    {resolved && resolved.kind !== "ok" && resolved.kind !== "validationError" && <p>
      {resolved.kind === "notFound" ? resolved.detail : resolved.message}
    </p>}
    <p>Neighbor distribution: ≥80% profitable, median ≥50% of the selected point, 25th percentile &gt; 0; the worst neighbor is reported but does not veto.</p>
    {policyFields.length > 0 && <fieldset>
      <legend>Monte Carlo risk policy (required)</legend>
      <p>No value is pre-selected: declare every limit for this campaign. Drawdown, P10 and
        critical-loss amounts are a percentage of the initial capital recorded for the run.</p>
      <p>The P10 net profit covers the whole evaluated period, not annualized.</p>
      <p>With a ruin limit, ruin_threshold_pct is the remaining-balance floor: set it to
        100 minus the critical loss, or creation is refused.</p>
      {policyFields.map((field) => {
        if (field.fixed !== undefined) {
          return <p key={field.path}>Policy format version: {String(field.fixed)}</p>;
        }
        if (field.path === POLICY_RUIN) {
          const choice = values[field.path] === "true" ? "yes" :
            values[field.path] === "false" ? "no" : "";
          return <label key={field.path}>{policyLabel(field)} (required)
            <select value={choice} onChange={(event) => updateScalar(field,
              event.target.value === "yes" ? "true" : event.target.value === "no" ? "false" : "")}>
              <option value="">Choose…</option>
              <option value="yes">yes</option>
              <option value="no">no</option>
            </select>
          </label>;
        }
        if (field.choices) {
          return <label key={field.path}>{policyLabel(field)} (required)
            <select value={values[field.path] ?? ""}
              onChange={(event) => updateScalar(field, event.target.value)}>
              <option value="">Choose…</option>
              {field.choices.map((choice) =>
                <option key={choice} value={String(choice)}>P{choice}</option>)}
            </select>
          </label>;
        }
        const disabled = field.nullable && ruinOff;
        return <label key={field.path}>{policyLabel(field)} (required)
          <input type="number" value={disabled ? "" : values[field.path] ?? ""} disabled={disabled}
            onChange={(event) => updateScalar(field, event.target.value)} />
        </label>;
      })}
    </fieldset>}
    {costFields.length > 0 && <fieldset>
      <legend>Monte Carlo cost stress (required)</legend>
      <p>Declare the sourced additional adverse costs for this instrument and broker. No value
        is pre-filled: ranges, currency, calendar, cutoff, validity dates and source are your
        evidence for this run. An explicit 0 is a declared value, never a blank.</p>
      <p>The historical swap stays in each trade's result; this adds an extra charge per lot
        and charge-night, counted when the declared cutoff is crossed.</p>
      {costFields.map((field) => {
        const name = field.path.slice(COST.length + 1);
        if (field.fixed !== undefined) {
          return <p key={field.path}>
            {name === "version" ? "Cost stress format version" : "Clock basis"}:{" "}
            {String(field.fixed)}
          </p>;
        }
        if (field.positions) {
          const cells = collections[field.path] ?? [];
          return <fieldset key={field.path}>
            <legend>Charge-night multiplier by weekday of the cutoff (required, 0 = no
              charge)</legend>
            {field.positions.map((position, index) => {
              const day = `${position[0].toUpperCase()}${position.slice(1)}`;
              return <label key={position}>{day} multiplier (required)
                <input type="number" step="1" data-testid={`cost-weekday-${position}`}
                  value={cells[index]?.[SCALAR_ITEM] ?? ""}
                  onChange={(event) => updatePosition(field, index, event.target.value)} />
              </label>;
            })}
          </fieldset>;
        }
        return <label key={field.path}>{costLabel(field)} (required)
          <input type={field.kind === "integer" || field.kind === "number" ? "number" : "text"}
            data-testid={`cost-${name}`} value={values[field.path] ?? ""}
            onChange={(event) => updateScalar(field, event.target.value)} />
        </label>;
      })}
    </fieldset>}
    {fields.filter((field) => !field.path.includes("[]") && !isPolicyField(field) &&
      !isCostField(field)).map((field) => {
      if (field.collection) {
        const children = childrenFor(field, fields);
        const rows = collections[field.path] ?? [];
        return <fieldset key={field.path}>
          <legend>{field.path}{field.required ? " (required)" : ""}</legend>
          {rows.map((row, index) => <div key={`${field.path}-${index}`}>
            {children.length === 0 && <label>Value
              <input type={field.item_kind === "number" || field.item_kind === "integer" ?
                "number" : "text"} value={row[SCALAR_ITEM] ?? ""}
                onChange={(event) => {
                  const updated = rows.map((item, rowIndex) => rowIndex === index ?
                    { [SCALAR_ITEM]: event.target.value } : item);
                  const nextCollections = { ...collections, [field.path]: updated };
                  setCollections(nextCollections); publish(values, nextCollections, fields);
                }} />
            </label>}
            {children.map((child) => <label key={child.path}>
              {child.path.slice(`${field.path}[].`.length)}{child.required ? " (required)" : ""}
              {child.kind === "boolean" ?
                <input type="checkbox" checked={row[child.path] === "true"}
                  onChange={(event) => {
                    const updated = rows.map((item, rowIndex) => rowIndex === index ?
                      { ...item, [child.path]: String(event.target.checked) } : item);
                    const nextCollections = { ...collections, [field.path]: updated };
                    setCollections(nextCollections); publish(values, nextCollections, fields);
                  }} /> :
                <input type={child.kind === "integer" || child.kind === "number" ?
                  "number" : "text"} value={row[child.path] ?? ""}
                  onChange={(event) => {
                    const updated = rows.map((item, rowIndex) => rowIndex === index ?
                      { ...item, [child.path]: event.target.value } : item);
                    const nextCollections = { ...collections, [field.path]: updated };
                    setCollections(nextCollections); publish(values, nextCollections, fields);
                  }} />}
            </label>)}
            <button type="button" onClick={() => {
              const updated = rows.filter((_item, rowIndex) => rowIndex !== index);
              const nextCollections = { ...collections, [field.path]: updated };
              setCollections(nextCollections); publish(values, nextCollections, fields);
            }}>Remove item</button>
          </div>)}
          <button type="button" onClick={() => {
            const empty = children.length === 0 ? { [SCALAR_ITEM]: "" } :
              Object.fromEntries(children.map((child) => [child.path,
                child.default_literal ??
                  (child.default === undefined ? "" : String(child.default))]));
            const nextCollections = { ...collections, [field.path]: [...rows, empty] };
            setCollections(nextCollections); publish(values, nextCollections, fields);
          }}>Add item</button>
        </fieldset>;
      }
      return <label key={field.path}>
        {field.path}{field.required ? " (required)" : ""}
        {field.kind === "boolean" ?
          <input type="checkbox" checked={values[field.path] === "true"}
            onChange={(event) => updateScalar(field, String(event.target.checked))} /> :
          <input type={field.kind === "integer" || field.kind === "number" ? "number" : "text"}
            value={values[field.path] ?? ""}
            onChange={(event) => updateScalar(field, event.target.value)} />}
      </label>;
    })}
    {error && <p role="alert">{error}</p>}
  </section>;
}
