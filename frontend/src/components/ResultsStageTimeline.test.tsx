import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { ResultsStageTimeline } from "./ResultsStageTimeline";

describe("ResultsStageTimeline", () => {
  it("labels missing evidence as not executed rather than zero", () => {
    render(<ResultsStageTimeline stages={[{ key: "oos", label: "OOS", status: "not_reached", reason: null, occurred_at_utc: null, source: "stored", metrics: [{ label: "Net profit", value: null, unit: null, provenance: "stored", unavailable_reason: "Not available" }], thresholds: [] }]} />);
    expect(screen.getByText("OOS: Not executed")).toBeInTheDocument();
    expect(screen.getByText("Net profit: Not available")).toBeInTheDocument();
  });
});
