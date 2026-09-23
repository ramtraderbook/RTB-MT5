import { render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ResultsStageTimeline } from "./ResultsStageTimeline";

/** React reports a duplicated child key through `console.error`; no other
 * contract here can observe it, so the regression has to read that channel
 * directly rather than infer uniqueness from the rendered text. */
function duplicateKeyErrors(spy: ReturnType<typeof vi.spyOn>): string[] {
  return spy.mock.calls
    .map((call: unknown[]) => call.map(String).join(" "))
    .filter((message: string) => /same key/i.test(message));
}

describe("ResultsStageTimeline", () => {
  it("labels missing evidence as not executed rather than zero", () => {
    render(<ResultsStageTimeline stages={[{ key: "oos", label: "OOS", status: "not_reached", reason: null, occurred_at_utc: null, source: "stored", metrics: [{ label: "Net profit", value: null, unit: null, provenance: "stored", unavailable_reason: "Not available" }], thresholds: [] }]} />);
    expect(screen.getByText("OOS: Not executed")).toBeInTheDocument();
    expect(screen.getByText("Net profit: Not available")).toBeInTheDocument();
  });
});

describe("ResultsStageTimeline metric keys", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("renders every same-label metric of one stage without a duplicate key", () => {
    // One stage may legitimately carry two metrics that share a display label:
    // the operational detail page reported `Maximum drawdown` under both the
    // in-sample and the OOS stage, and the live projection has no rule making a
    // label unique inside a stage. Keying by stage + label therefore collided.
    const consoleError = vi.spyOn(console, "error").mockImplementation(() => {});
    render(<ResultsStageTimeline stages={[
      { key: "in_sample", label: "In-sample", status: "passed", reason: null, occurred_at_utc: null, source: "stored", metrics: [
        { label: "Maximum drawdown", value: 12.5, unit: "%", provenance: "stored", unavailable_reason: null },
        { label: "Maximum drawdown", value: 4.25, unit: "%", provenance: "stored", unavailable_reason: null },
      ], thresholds: [] },
      { key: "oos", label: "OOS", status: "failed", reason: null, occurred_at_utc: null, source: "stored", metrics: [
        { label: "Maximum drawdown", value: null, unit: null, provenance: "stored", unavailable_reason: "Not available" },
        { label: "Maximum drawdown", value: 9, unit: "%", provenance: "stored", unavailable_reason: null },
      ], thresholds: [] },
    ]} />);

    // Both same-label metrics must survive, in declaration order, with nothing
    // collapsed: deduplicating them would hide a measurement the backend sent.
    expect(screen.getAllByText(/^Maximum drawdown: /)).toHaveLength(4);
    expect(screen.getAllByText(/^Maximum drawdown: /).map((item) => item.textContent)).toEqual([
      "Maximum drawdown: 12.5",
      "Maximum drawdown: 4.25",
      "Maximum drawdown: Not available",
      "Maximum drawdown: 9",
    ]);
    expect(duplicateKeyErrors(consoleError)).toEqual([]);
  });

  it("keeps two indistinguishable same-label metrics instead of deduplicating them", () => {
    // The negative case for the keying rule: identical label AND identical value
    // is the shape a de-duplicating fix would silently collapse. Both rows are
    // separate measurements the backend sent and both must stay.
    const consoleError = vi.spyOn(console, "error").mockImplementation(() => {});
    render(<ResultsStageTimeline stages={[
      { key: "in_sample", label: "In-sample", status: "passed", reason: null, occurred_at_utc: null, source: "stored", metrics: [
        { label: "Maximum drawdown", value: 12.5, unit: "%", provenance: "stored", unavailable_reason: null },
        { label: "Maximum drawdown", value: 12.5, unit: "%", provenance: "stored", unavailable_reason: null },
      ], thresholds: [] },
    ]} />);

    expect(screen.getAllByText("Maximum drawdown: 12.5")).toHaveLength(2);
    expect(duplicateKeyErrors(consoleError)).toEqual([]);
  });
});
