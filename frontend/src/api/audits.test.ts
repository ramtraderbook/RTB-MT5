import { describe, expect, it, vi } from "vitest";
import { getAuditResults, runAudit } from "./audits";
import { mockFetch } from "../test/mockFetch";

describe("audits API", () => {
  it("getAuditResults fetches the global audit results list", async () => {
    mockFetch(200, []);
    await getAuditResults();
    expect(globalThis.fetch).toHaveBeenCalledWith("/api/audit-results", undefined);
  });

  it("runAudit POSTs the request body as JSON", async () => {
    mockFetch(200, { id: 1, verdict: "OK" });
    const request = {
      terminal_id: "audit-1",
      candidate_id: 42,
      window_start_utc: "2026-01-01T00:00:00Z",
      window_end_utc: "2026-01-02T00:00:00Z",
    };
    await runAudit(request);
    expect(globalThis.fetch).toHaveBeenCalledWith("/api/audits/run", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(request),
    });
  });

  it("runAudit's numeric candidate_id survives the POST body unchanged", async () => {
    mockFetch(200, { id: 1, verdict: "OK" });
    await runAudit({
      terminal_id: "audit-1",
      candidate_id: 42,
      window_start_utc: "2026-01-01T00:00:00Z",
      window_end_utc: "2026-01-02T00:00:00Z",
    });
    const call = vi.mocked(globalThis.fetch).mock.calls[0];
    const body = JSON.parse(call[1]?.body as string);
    expect(body.candidate_id).toBe(42);
    expect(typeof body.candidate_id).toBe("number");
  });
});
