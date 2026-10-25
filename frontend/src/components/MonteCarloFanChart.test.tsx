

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
  it("captions both value tables and scopes their headers", () => {
    const { container } = render(<MonteCarloFanChart artifact={artifact} />);
    const tables = container.querySelectorAll("table");
    expect(tables).toHaveLength(2);
    for (const table of tables) {
      expect(table.querySelector("caption")).not.toBeNull();
      for (const header of table.querySelectorAll("thead th")) expect(header).toHaveAttribute("scope", "col");
    }
    expect(screen.getByRole("table", { name: /Monte Carlo values by balance step/i })).toBeInTheDocument();
  });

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
    expect(screen.getAllByText("Observed")).not.toHaveLength(0);
    expect(screen.getByText(/p05–p95/)).toBeInTheDocument();
    expect(screen.getByText(/Trade slots include flat dropout positions/)).toBeInTheDocument();
    expect(screen.getByText(/Schema version 1/)).toBeInTheDocument();
    expect(screen.getByText("aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa")).toBeInTheDocument();
    expect(screen.getByRole("checkbox", { name: /Show 20 persisted representative sample paths/i })).not.toBeChecked();
    expect(screen.getByRole("table", { name: /Monte Carlo values by balance step/i })).toHaveTextContent("1010");
  });

  it("keeps percentile-band geometry decorative while preserving the named chart, legend, and numeric evidence", () => {
      const { container } = render(<MonteCarloFanChart artifact={artifact} />);

      expect(screen.getByRole("img", { name: /Monte Carlo realized-balance fan chart/i })).toBeInTheDocument();
      expect(screen.getByRole("list", { name: /Monte Carlo chart legend/i })).toHaveTextContent("p05–p95 (outlined band)");
      expect(screen.getByRole("table", { name: /Monte Carlo values by balance step/i })).toHaveTextContent("1010");
      for (const band of container.querySelectorAll(".monte-carlo-band")) {
        expect(band).toHaveAttribute("aria-hidden", "true");
        expect(band).not.toHaveAttribute("aria-label");
      }
    });

    it("renders middle and inner bands with SVG pattern fills", () => {
    const { container } = render(<MonteCarloFanChart artifact={artifact} />);

    expect(container.querySelector(".monte-carlo-band-middle")).toHaveAttribute("fill", expect.stringMatching(/^url\(#monte-carlo-stripes-/));
    expect(container.querySelector(".monte-carlo-band-inner")).toHaveAttribute("fill", expect.stringMatching(/^url\(#monte-carlo-dots-/));
  });

  it("renders finite labelled axes, unit-aware legend keys, and unique SVG descriptions", () => {
    const { container } = render(<>
      <MonteCarloFanChart artifact={artifact} />
      <MonteCarloFanChart artifact={artifact} />
    </>);
    const charts = screen.getAllByRole("img", { name: /Monte Carlo realized-balance fan chart/i });

    expect(charts).toHaveLength(2);
    expect(within(charts[0]).getByText("Persisted trade slot")).toBeInTheDocument();
    expect(within(charts[0]).getByText(`Realized balance (${artifact.unit})`)).toBeInTheDocument();
    expect(within(charts[0]).getByText("0")).toBeInTheDocument();
    expect(within(charts[0]).getByText("2")).toBeInTheDocument();
    expect(within(charts[0]).getByText("970")).toBeInTheDocument();
    expect(within(charts[0]).getByText("1030")).toBeInTheDocument();
    const legends = screen.getAllByRole("list", { name: /Monte Carlo chart legend/i });
    expect(legends).toHaveLength(2);
    for (const legend of legends) {
      expect(within(legend).getByText("Observed")).toBeInTheDocument();
      expect(within(legend).getByText("p50 (dashed line)")).toBeInTheDocument();
      expect(within(legend).getByText("p05–p95 (outlined band)")).toBeInTheDocument();
      expect(within(legend).getByText("p10–p90 (striped band)")).toBeInTheDocument();
      expect(within(legend).getByText("p25–p75 (dotted band)")).toBeInTheDocument();
    }

    const titleIds = container.querySelectorAll("svg title[id]");
    const descriptionIds = container.querySelectorAll("svg desc[id]");
    expect(titleIds).toHaveLength(2);
    expect(descriptionIds).toHaveLength(2);
    expect(new Set([...titleIds].map((element) => element.id)).size).toBe(2);
    expect(new Set([...descriptionIds].map((element) => element.id)).size).toBe(2);
    for (const chart of charts) {
      expect(chart).toHaveAttribute("aria-labelledby", expect.stringContaining("monte-carlo-chart-title"));
      expect(chart).toHaveAttribute("aria-describedby", expect.stringContaining("monte-carlo-chart-description"));
    }
  });

  it("keeps a finite domain for negative, constant, and one-slot artifacts regardless of path visibility", async () => {
    const user = userEvent.setup();
    const negativeConstant: MonteCarloVisualizationArtifact = {
      ...artifact,
      step_axis: [0],
      observed: [-10],
      percentiles: { p05: [-10], p10: [-10], p25: [-10], p50: [-10], p75: [-10], p90: [-10], p95: [-10] },
      representative_paths: artifact.representative_paths.map((path) => ({ ...path, values: [-10] })),
    };
    const { container } = render(<MonteCarloFanChart artifact={negativeConstant} />);
    const before = [...container.querySelectorAll(".monte-carlo-band, .monte-carlo-median, .monte-carlo-observed")]
      .map((element) => element.getAttribute("points"));

    for (const element of container.querySelectorAll("[points]")) {
      expect(element.getAttribute("points")).not.toMatch(/NaN|Infinity/);
    }
    expect(screen.getAllByText("0")).not.toHaveLength(0);
    expect(screen.getAllByText("-10")).not.toHaveLength(0);
    await user.click(screen.getByRole("checkbox", { name: /Show 20 persisted representative sample paths/i }));
    expect(screen.getByText("Representative paths (thin line)")).toBeInTheDocument();
    expect([...container.querySelectorAll(".monte-carlo-band, .monte-carlo-median, .monte-carlo-observed")]
      .map((element) => element.getAttribute("points"))).toEqual(before);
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
