import { describe, expect, it, vi } from "vitest";
import { getAuditResults, runAudit } from "./audits";
import { mockFetch } from "../test/mockFetch";
import { auditResultResponse } from "../test/fixtures";

const request = {
  terminal_id: "audit-1",
  candidate_id: 42,
  window_start_utc: "2026-01-01T00:00:00Z",
  window_end_utc: "2026-01-02T00:00:00Z",
};

describe("audits API", () => {
  it("getAuditResults fetches the global audit results list", async () => {
    mockFetch(200, []);
    await getAuditResults();
    expect(globalThis.fetch).toHaveBeenCalledWith("/api/audit-results", undefined);
  });

  it("runAudit POSTs the request body as JSON", async () => {
    mockFetch(200, auditResultResponse());
    await runAudit(request);
    expect(globalThis.fetch).toHaveBeenCalledWith("/api/audits/run", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(request),
    });
  });

  it("runAudit's numeric candidate_id survives the POST body unchanged", async () => {
    mockFetch(200, auditResultResponse());
    await runAudit(request);
    const call = vi.mocked(globalThis.fetch).mock.calls[0];
    const body = JSON.parse(call[1]?.body as string);
    expect(body.candidate_id).toBe(42);
    expect(typeof body.candidate_id).toBe("number");
  });

  // `phase-8-round2`: an audit is write-once, so a 200 whose body does not
  // honour `AuditResultResponse` must never be presented as a recorded
  // verdict — it becomes an error result instead.
  it("runAudit rejects a 200 body that is missing required audit-result fields", async () => {
    mockFetch(200, { id: 1, verdict: "OK" });
    expect(await runAudit(request)).toEqual({
      kind: "backendError",
      status: 0,
      message: "Invalid response body",
    });
  });

  it("getAuditResults rejects a 200 list element that is missing required fields", async () => {
    mockFetch(200, [auditResultResponse(), { id: 2, verdict: "BLOCKED" }]);
    expect(await getAuditResults()).toEqual({
      kind: "backendError",
      status: 0,
      message: "Invalid response body",
    });
  });
});
