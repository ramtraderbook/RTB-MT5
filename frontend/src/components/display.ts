import type { MetricProjection } from "../api/types";

/** Normalize enum-like values only at the presentation boundary. */
export function displayEnum(value: string): string {
  if (value === "CANDIDATE_POSITIVE_INCONCLUSIVE" || value === "POSITIVE_INCONCLUSIVE" || value === "positive_inconclusive") return "Positivo no concluyente";
  return value.replaceAll("_", " ");
}

export function displayMetricLabel(metric: MetricProjection): string {
  if (metric.provenance === "backtests.max_drawdown") {
    return "Maximum balance drawdown";
  }
  if (metric.provenance === "backtests.max_drawdown_percent") {
    return "Maximum balance drawdown percentage";
  }
  if (metric.provenance === "oos_results.metrics_json.max_drawdown") {
    return "Maximum balance drawdown";
  }
  if (metric.provenance === "oos_results.metrics_json.max_drawdown_percent") {
    return "Maximum balance drawdown percentage";
  }
  if (metric.provenance === "monte_carlo_results.real_max_drawdown") {
    return "Observed realized-balance maximum drawdown";
  }
  if (metric.provenance.startsWith("monte_carlo_results.result_json")) {
    const percentile = metric.provenance.match(/\.dd_p(\d+)$/)?.[1];
    if (percentile) {
      return `${percentile}th percentile simulated realized-balance drawdown`;
    }
    if (metric.label.toLowerCase().includes("drawdown")) {
      return metric.label.replace("simulated drawdown", "simulated realized-balance drawdown");
    }
  }
  return metric.label;
}

export function displayThresholdLabel(label: string): string {
  if (label === "Enforced: observed maximum drawdown ≤ simulated dd_p90") {
    return "Enforced: observed realized-balance maximum drawdown ≤ simulated realized-balance dd_p90";
  }
  return label;
}
