import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { OosEvidence, outcomeLabel } from "./OosEvidence";

describe("OOS evidence", () => {
  it("shows the retained positive outcome and advisory without inventing numbers", () => {
    render(<OosEvidence outcome={{ positive_inconclusive: true, reason_es: "Razón exacta", trade_count: 84, observed_hit_rate_percent: 36.9, breakeven_hit_rate_percent: 31.58, confidence_low_percent: 26, confidence_high_percent: 47, trades_needed_estimate: 330 }} advisory={{ status: "likely_inconclusive", expected_oos_trades: 40, trades_needed: 330, caveat: "IS optimista" }} />);
    expect(screen.getByText("Razón exacta")).toBeInTheDocument();
    expect(screen.getByText(/Operaciones OOS esperadas 40 · necesarias 330/)).toBeInTheDocument();
    expect(screen.getByText(/likely_inconclusive/)).toBeInTheDocument();
    expect(screen.getByText(/IS optimista/)).toBeInTheDocument();
    expect(screen.getByText(/84/)).toBeInTheDocument();
    expect(screen.getByText(/26.*47/)).toBeInTheDocument();
  });
  it("uses unavailable for missing values", () => {
    render(<OosEvidence outcome={{ positive_inconclusive: true }} advisory={{}} />);
    expect(screen.getAllByText(/no disponible/).length).toBeGreaterThan(0);
  });
  it("keeps approved and rejected labels", () => {
    expect(outcomeLabel("approved")).toBe("Approved for demo");
    expect(outcomeLabel("rejected")).toBe("Rejected");
    expect(outcomeLabel("CANDIDATE_POSITIVE_INCONCLUSIVE")).toBe("Positivo no concluyente");
  });
});
