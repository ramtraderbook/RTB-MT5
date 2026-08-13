import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import { isMonteCarloVisualizationResponse } from "../api/guards";
import type { MonteCarloVisualizationArtifact } from "../api/types";
import { MonteCarloFanChart, MonteCarloVisualizationState } from "./MonteCarloFanChart";

const artifact: MonteCarloVisualizationArtifact = {
  schema_version: 1,
  step_axis: [0, 1, 2],
  unit: "account_currency_balance",
  observed: [1000, 1010, 1005],
  percentiles: { p05: [1000, 980, 970], p10: [1000, 985, 975], p25: [1000, 995, 990], p50: [1000, 1005, 1000], p75: [1000, 1015, 1010], p90: [1000, 1020, 1020], p95: [1000, 1025, 1030] },
  representative_paths: Array.from({ length: 20 }, (_, rank) => ({
    rank, simulation_index: rank, values: [1000, 980, 980],
  })),
  provenance: { seed: 17, config: { dropout_rate: 0.1 }, input_sha256: "a".repeat(64), engine_version: "v1", numpy_version: "2.0" },
};

describe("MonteCarlo visualization contract", () => {
  it("accepts the bounded aligned envelope and rejects missing, non-finite and misaligned data", () => {
    expect(isMonteCarloVisualizationResponse({ status: "available", artifact, reason: null })).toBe(true);
    expect(isMonteCarloVisualizationResponse({ status: "available", artifact: { ...artifact, observed: [1000, Number.NaN, 2] }, reason: null })).toBe(false);
    expect(isMonteCarloVisualizationResponse({ status: "available", artifact: { ...artifact, percentiles: { ...artifact.percentiles, p95: [1] } }, reason: null })).toBe(false);
    expect(isMonteCarloVisualizationResponse({ status: "available", artifact: { ...artifact, representative_paths: artifact.representative_paths.slice(0, 19) }, reason: null })).toBe(false);
    expect(isMonteCarloVisualizationResponse({ status: "available", artifact: { ...artifact, representative_paths: Array(26).fill(artifact.representative_paths[0]) }, reason: null })).toBe(false);
    expect(isMonteCarloVisualizationResponse({ status: "available", artifact: { ...artifact, provenance: { ...artifact.provenance, config: { bad: Number.POSITIVE_INFINITY } } }, reason: null })).toBe(false);
    expect(isMonteCarloVisualizationResponse({ status: "legacy_absent", artifact: null, reason: "not recorded" })).toBe(true);
  });
});

describe("MonteCarloFanChart", () => {
  it("renders the maximum bounded payload without overflowing argument limits", () => {
    const axis = Array.from({ length: 4096 }, (_, index) => index);
    const curve = axis.map((step) => 1000 + step / 10);
    const maximum: MonteCarloVisualizationArtifact = {
      ...artifact,
      step_axis: axis,
      observed: curve,
      percentiles: Object.fromEntries(
        Object.keys(artifact.percentiles).map((key) => [key, curve]),
      ) as MonteCarloVisualizationArtifact["percentiles"],
      representative_paths: Array.from({ length: 25 }, (_, rank) => ({
        rank, simulation_index: rank, values: curve,
      })),
    };

    const { container } = render(<MonteCarloFanChart artifact={maximum} />);
    const chart = screen.getByRole("img", { name: /Monte Carlo realized-balance fan chart/i });
    expect(chart).toBeInTheDocument();
    for (const element of container.querySelectorAll("[points]")) {
      expect(element.getAttribute("points")).not.toMatch(/NaN|Infinity/);
    }
    expect(within(screen.getByRole("table", { name: /Monte Carlo values by balance step/i })).getAllByRole("row")).toHaveLength(101);
    expect(within(screen.getByRole("table", { name: /Representative Monte Carlo path rank 0/i })).getAllByRole("row")).toHaveLength(101);
    expect(container.querySelectorAll("tbody tr")).toHaveLength(200);
  });

  it("navigates every bounded textual data page through the final partial page", async () => {
    const user = userEvent.setup();
    const axis = Array.from({ length: 205 }, (_, index) => index);
    const curve = axis.map((step) => 1000 + step);
    const paged: MonteCarloVisualizationArtifact = {
      ...artifact,
      step_axis: axis,
      observed: curve,
      percentiles: Object.fromEntries(
        Object.keys(artifact.percentiles).map((key) => [key, curve]),
      ) as MonteCarloVisualizationArtifact["percentiles"],
      representative_paths: artifact.representative_paths.map((path) => ({
        ...path,
        values: curve.map((value) => value + path.rank),
      })),
    };

    render(<MonteCarloFanChart artifact={paged} />);
    const valuesTable = screen.getByRole("table", { name: /Monte Carlo values by balance step/i });
    const valuesPagination = screen.getByRole("navigation", { name: /Monte Carlo values pagination/i });
    expect(within(valuesTable).getAllByRole("row")).toHaveLength(101);
    expect(within(valuesPagination).getByText("Showing 1–100 of 205. Page 1 of 3.")).toBeInTheDocument();
    expect(within(valuesPagination).getByRole("button", { name: /Previous Monte Carlo values page/i })).toBeDisabled();
    await user.click(within(valuesPagination).getByRole("button", { name: /Next Monte Carlo values page/i }));
    expect(within(valuesPagination).getByText("Showing 101–200 of 205. Page 2 of 3.")).toBeInTheDocument();
    await user.click(within(valuesPagination).getByRole("button", { name: /Next Monte Carlo values page/i }));
    expect(within(valuesPagination).getByText("Showing 201–205 of 205. Page 3 of 3.")).toBeInTheDocument();
    expect(within(valuesPagination).getByRole("button", { name: /Next Monte Carlo values page/i })).toBeDisabled();
    expect(within(valuesTable).getAllByRole("row")).toHaveLength(6);
    expect(within(valuesTable).getByRole("rowheader", { name: "204" })).toBeInTheDocument();

    await user.selectOptions(screen.getByRole("combobox", { name: /Representative Monte Carlo path/i }), "19");
    expect(screen.getByRole("table", { name: /Representative Monte Carlo path rank 19/i })).toBeInTheDocument();
    const pathPagination = screen.getByRole("navigation", { name: /representative path values pagination/i });
    await user.click(within(pathPagination).getByRole("button", { name: /Next representative path values page/i }));
    await user.click(within(pathPagination).getByRole("button", { name: /Next representative path values page/i }));
    const pathTable = screen.getByRole("table", { name: /Representative Monte Carlo path rank 19/i });
    expect(within(pathPagination).getByText("Showing 201–205 of 205. Page 3 of 3.")).toBeInTheDocument();
    expect(within(pathTable).getAllByRole("row")).toHaveLength(6);
    expect(within(pathTable).getByRole("cell", { name: "1223" })).toBeInTheDocument();
  });

  it("renders persisted bands, paths, observed curve, provenance and a textual equivalent", () => {
    render(<MonteCarloFanChart artifact={artifact} />);
    const chart = screen.getByRole("img", { name: /Monte Carlo realized-balance fan chart/i });
    expect(chart).toHaveAttribute("viewBox");
    expect(within(chart).getByText("Observed")).toBeInTheDocument();
    expect(screen.getByText(/p05–p95/)).toBeInTheDocument();
    expect(screen.getByText(/Trade slots include flat dropout positions/)).toBeInTheDocument();
    expect(screen.getByText(/Schema version 1/)).toBeInTheDocument();
    expect(screen.getByText("aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa")).toBeInTheDocument();
    expect(screen.getByRole("checkbox", { name: /Show 20 persisted representative sample paths/i })).not.toBeChecked();
    expect(screen.getByRole("table", { name: /Monte Carlo values by balance step/i })).toHaveTextContent("1010");
  });

  it.each(["legacy_absent", "malformed", "unsupported"] as const)(
    "renders the %s unavailable state without a chart",
    (status) => {
      render(<MonteCarloVisualizationState state={{ loading: false, kind: "ok", data: {
        status, artifact: null, reason: `${status} reason`,
      } }} />);
      expect(screen.getByRole("status")).toHaveTextContent(status.replaceAll("_", " "));
      expect(screen.queryByRole("img")).not.toBeInTheDocument();
    },
  );

  it("renders loading and transport error states", () => {
    const view = render(<MonteCarloVisualizationState state={{ loading: true }} />);
    expect(screen.getByRole("status")).toHaveTextContent("Loading");
    view.rerender(<MonteCarloVisualizationState state={{ loading: false, kind: "backendError", status: 500, message: "Unavailable" }} />);
    expect(screen.getByRole("alert")).toHaveTextContent("Unavailable");
  });
});
