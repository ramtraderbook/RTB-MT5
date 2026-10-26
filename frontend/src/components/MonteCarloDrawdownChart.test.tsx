import { render, screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import type { MetricProjection, StageProjection } from "../api/types";
import { MonteCarloDrawdownChart } from "./MonteCarloDrawdownChart";

function metric(provenance: string, value: MetricProjection["value"], unit = "account currency"): MetricProjection {
  return { label: provenance, value, unit, provenance, unavailable_reason: null };
}

function stage(
  status: StageProjection["status"] = "passed",
  metrics: MetricProjection[] = [],
): StageProjection {
  return {
    key: "monte_carlo",
    status,
    label: "Monte Carlo",
    reason: "Persisted result",
    occurred_at_utc: "2026-01-01Z",
    source: "persisted_gate_result",
    metrics,
    thresholds: [],
  };
}

const currentMetrics = [
  metric("monte_carlo_results.result_json.dd_p50", 10),
  metric("monte_carlo_results.result_json.dd_p80", 20),
  metric("monte_carlo_results.result_json.dd_p90", 30),
  metric("monte_carlo_results.result_json.dd_p95", 40),
  metric("monte_carlo_results.real_max_drawdown", 25),
];

describe("MonteCarloDrawdownChart", () => {
  it("renders discrete persisted percentile rungs and the observed marker without a path", () => {
    const view = render(<MonteCarloDrawdownChart stage={stage("passed", currentMetrics)} />);
    const chart = screen.getByRole("img", { name: "Monte Carlo realized-balance drawdown percentiles" });
    for (const label of ["p50", "p80", "p90", "p95", "Observed 25"]) {
      expect(within(chart).getByText(label)).toBeInTheDocument();
    }
    expect(view.container.querySelector("path")).not.toBeInTheDocument();
    expect(screen.getByText(/not simulation paths/i)).toBeInTheDocument();
    expect(screen.getByText(/no equity cone is synthesized/i)).toBeInTheDocument();
  });

  it("renders a truthful partial legacy summary without interpolating missing rungs", () => {
    render(<MonteCarloDrawdownChart stage={stage("failed", [
      metric("legacy.monte_carlo_result.result.dd_p50", 11),
      metric("legacy.monte_carlo_result.result.dd_p90", 33),
    ])} />);
    expect(screen.getByText("p50")).toBeInTheDocument();
    expect(screen.getByText("p90")).toBeInTheDocument();
    expect(screen.queryByText("p80")).not.toBeInTheDocument();
    expect(screen.getByText(/Legacy summary\. Partial summary/)).toBeInTheDocument();
    expect(screen.getByText(/Observed realized-balance drawdown is unavailable/)).toBeInTheDocument();
  });

  it.each([
    ["not_reached", "Monte Carlo was not reached"],
    ["unavailable", "Monte Carlo summary evidence is unavailable"],
    ["inconclusive", "Monte Carlo evidence is inconclusive"],
  ] as const)("explains the %s state without drawing a chart", (status, message) => {
    render(<MonteCarloDrawdownChart stage={stage(status, currentMetrics)} />);
    expect(screen.getByText(new RegExp(message))).toBeInTheDocument();
    expect(screen.queryByRole("img")).not.toBeInTheDocument();
  });

  it("does not turn null or unrelated summary values into percentile evidence", () => {
    render(<MonteCarloDrawdownChart stage={stage("passed", [
      metric("monte_carlo_results.result_json.dd_p90", null),
      metric("monte_carlo_results.result_json.risk_of_ruin", 0.01),
    ])} />);
    expect(screen.getByText("No persisted Monte Carlo drawdown percentiles are available to plot.")).toBeInTheDocument();
    expect(screen.queryByRole("img")).not.toBeInTheDocument();
  });

  it("rejects nested lookalike provenance instead of treating it as a percentile", () => {
    render(<MonteCarloDrawdownChart stage={stage("passed", [
      metric("monte_carlo_results.result_json.nested.dd_p90", 30),
      metric("legacy.monte_carlo_result.result.nested.dd_p50", 10),
    ])} />);
    expect(screen.getByText(/No persisted Monte Carlo drawdown percentiles/)).toBeInTheDocument();
  });

  it("consolidates equal and nearby percentile markers and announces their unit", () => {
    render(<MonteCarloDrawdownChart stage={stage("passed", [
      metric("monte_carlo_results.result_json.dd_p50", 10),
      metric("monte_carlo_results.result_json.dd_p80", 10),
      metric("monte_carlo_results.result_json.dd_p90", 10.1),
    ])} />);
    expect(screen.getByText("p50 / p80 / p90")).toBeInTheDocument();
    expect(screen.getByText("10 / 10.1")).toBeInTheDocument();
    expect(screen.getByText(/Unit: account currency/)).toBeInTheDocument();
  });

  it("refuses a shared scale when persisted units differ", () => {
    render(<MonteCarloDrawdownChart stage={stage("passed", [
      metric("monte_carlo_results.result_json.dd_p50", 10),
      metric("monte_carlo_results.result_json.dd_p90", 20, "%"),
    ])} />);
    expect(screen.getByText(/mixed units and cannot share one truthful scale/)).toBeInTheDocument();
    expect(screen.queryByRole("img")).not.toBeInTheDocument();
  });

  it("draws projection and observed markers with themed classes, not inline colors", () => {
    const { container } = render(<MonteCarloDrawdownChart stage={stage("passed", [...currentMetrics, metric("monte_carlo_results.real_max_drawdown", 25)])} />);
    expect(container.querySelectorAll("line.monte-carlo-drawdown-projection").length).toBeGreaterThan(0);
    expect(container.querySelectorAll("line.monte-carlo-drawdown-observed")).toHaveLength(1);
    expect(container.querySelector("[stroke^=\"#\"]")).toBeNull();
  });
});
