import { useState } from "react";

type MetricValueProps = {
  value: unknown;
  unit?: string | null;
};

function displayNumber(value: number): string {
  if (Number.isInteger(value)) return String(value);
  const rounded = Number(value.toFixed(4));
  return rounded === 0 ? String(value) : String(rounded);
}

export function MetricValue({ value, unit = null }: MetricValueProps) {
  const [showExact, setShowExact] = useState(false);
  const suffix = unit ? ` ${unit}` : "";
  if (value === null || value === undefined) return <span>Unavailable</span>;
  if (typeof value === "number") {
    if (!Number.isFinite(value)) return <span>Unavailable</span>;
    const displayed = displayNumber(value);
    const raw = String(value);
    if (displayed !== raw) {
      return <span className="metric-value-exact">
        <button type="button" aria-expanded={showExact} onClick={() => setShowExact((open) => !open)}>
          {displayed}{suffix}
        </button>
        {showExact && <span>Exact value: {raw}{suffix}</span>}
      </span>;
    }
    return <span>{displayed}{suffix}</span>;
  }
  if (typeof value === "string" || typeof value === "boolean") return <span>{String(value)}{suffix}</span>;
  return <span>Unavailable</span>;
}
