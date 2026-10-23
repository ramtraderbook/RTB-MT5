import { useCallback, useEffect, useState } from "react";
import { getCampaignCreationSchema } from "../api/campaigns";
import type { CampaignCreationField } from "../api/types";

type Props = {
  onLimits: (value: string) => void;
  onRobustness: (value: string) => void;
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

export function CampaignGuidedConfig({ onLimits, onRobustness }: Props) {
  const [fields, setFields] = useState<CampaignCreationField[] | null>(null);
  const [values, setValues] = useState<Record<string, string>>({});
  const [collections, setCollections] = useState<CollectionRows>({});
  const [error, setError] = useState<string | null>(null);

  const publish = useCallback((
    next: Record<string, string>, rows: CollectionRows, descriptors: CampaignCreationField[],
  ) => {
    const limits: Record<string, unknown> = {};
    const robustness: Record<string, unknown> = {};
    for (const field of descriptors.filter((item) => !item.path.includes("[]"))) {
      let value: unknown;
      if (field.collection) {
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
        .map((field) => [field.path, Array.isArray(field.default) ?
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

  const policyFields = fields.filter(isPolicyField);
  const ruinOff = values[POLICY_RUIN] === "false";
  const policyLabel = (field: CampaignCreationField) =>
    POLICY_LABELS[field.path.slice(POLICY.length + 1)] ?? field.path;

  return <section>
    <h3>Guided immutable configuration</h3>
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
    {fields.filter((field) => !field.path.includes("[]") && !isPolicyField(field)).map((field) => {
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
