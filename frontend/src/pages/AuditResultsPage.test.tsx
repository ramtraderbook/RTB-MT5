import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { AuditResultsPage } from "./AuditResultsPage";
import { mockFetch } from "../test/mockFetch";

describe("AuditResultsPage", () => {
  it("shows a loading state while the fetch is in flight", () => {
    mockFetch(200, []);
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
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Audit account information unavailable",
    );
  });
});
