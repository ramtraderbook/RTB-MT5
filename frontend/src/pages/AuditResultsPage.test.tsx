import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { AuditResultsPage } from "./AuditResultsPage";
import { mockFetch, mockFetchPending } from "../test/mockFetch";
import { auditResultResponse } from "../test/fixtures";

describe("AuditResultsPage", () => {
  it("shows a loading state while the fetch is in flight", () => {
    mockFetchPending();
    render(<AuditResultsPage />);
    // Loading is synchronous first render, before the mocked promise resolves.
    expect(screen.getByRole("status")).toHaveTextContent("Loading");
  });

  it("shows an empty state when there are no audit results", async () => {
    mockFetch(200, []);
    render(<AuditResultsPage />);
    expect(await screen.findByText("No data")).toBeInTheDocument();
  });

  it("shows a backend-unavailable error on 5xx", async () => {
    mockFetch(502, { detail: "internal", error: "AccountInfoUnavailableError" });
    render(<AuditResultsPage />);
    expect(await screen.findByRole("alert")).toHaveTextContent("Audit data source unavailable");
  });

  it("renders an audit row for a contract-complete 200 body", async () => {
    mockFetch(200, [auditResultResponse({ id: 1, terminal_id: "audit-1", verdict: "OK" })]);
    render(<AuditResultsPage />);
    expect(await screen.findByText("audit-1")).toBeInTheDocument();
  });

  // `phase-8-round2`: contract guard, not shape guard.
  it("shows an error banner when the 200 list contains objects that are not audit results", async () => {
    mockFetch(200, [{ id: 1, verdict: "OK" }]);
    render(<AuditResultsPage />);
    expect(await screen.findByRole("alert")).toHaveTextContent("Invalid response body");
  });
});
