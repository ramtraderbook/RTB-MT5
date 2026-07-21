import { describe, expect, it, vi } from "vitest";
import { apiFetch } from "./client";
import { mockFetch, mockFetchReject } from "../test/mockFetch";

describe("apiFetch", () => {
  it("maps 2xx to an ok result", async () => {
    mockFetch(200, { id: 1 });
    const result = await apiFetch<{ id: number }>("/campaigns");
    expect(result).toEqual({ kind: "ok", data: { id: 1 } });
  });

  it("maps a 200 BLOCKED audit verdict to an ok result, not an error", async () => {
    mockFetch(200, { id: 1, verdict: "BLOCKED", blocked_reason: "threshold breach" });
    const result = await apiFetch("/audits/run");
    expect(result.kind).toBe("ok");
  });

  it("maps 404 to a notFound result carrying the detail", async () => {
    mockFetch(404, { detail: "campaign_id 'x' not found", error: "KeyError" });
    const result = await apiFetch("/campaigns/x");
    expect(result).toEqual({ kind: "notFound", detail: "campaign_id 'x' not found" });
  });

  it("maps 422 to a validationError with field = last loc segment", async () => {
    mockFetch(422, {
      detail: [
        { loc: ["body", "candidate_id"], msg: "field required", type: "missing" },
        { loc: ["body", "window_start_utc"], msg: "invalid format", type: "value_error" },
      ],
    });
    const result = await apiFetch("/audits/run");
    expect(result).toEqual({
      kind: "validationError",
      fieldErrors: [
        { field: "candidate_id", message: "field required" },
        { field: "window_start_utc", message: "invalid format" },
      ],
    });
  });

  it("maps 403 to a backendError carrying the descriptive 4xx detail", async () => {
    mockFetch(403, {
      detail: "terminal_id 'x' has mode 'research', not 'audit_readonly' -- refusing to connect",
      error: "TerminalModeRejectedError",
    });
    const result = await apiFetch("/audits/run");
    expect(result).toEqual({
      kind: "backendError",
      status: 403,
      error: "TerminalModeRejectedError",
      message: "terminal_id 'x' has mode 'research', not 'audit_readonly' -- refusing to connect",
    });
  });

  it("maps 503 to a fixed client-side message, never reading detail", async () => {
    mockFetch(503, { detail: "leaked internal path", error: "TerminalNotInstalledError" });
    const result = await apiFetch("/audits/run");
    expect(result).toEqual({
      kind: "backendError",
      status: 503,
      error: "TerminalNotInstalledError",
      message: "Audit terminal unavailable",
    });
  });

  it("maps 502 to a fixed client-side message, never reading detail", async () => {
    mockFetch(502, { detail: "leaked internal path", error: "AccountInfoUnavailableError" });
    const result = await apiFetch("/audits/run");
    expect(result).toEqual({
      kind: "backendError",
      status: 502,
      error: "AccountInfoUnavailableError",
      message: "Audit account information unavailable",
    });
  });

  it("maps other 5xx statuses to a generic backend error message", async () => {
    mockFetch(500, { detail: "internal", error: "Exception" });
    const result = await apiFetch("/campaigns");
    expect(result).toEqual({
      kind: "backendError",
      status: 500,
      error: "Exception",
      message: "Backend error",
    });
  });

  it("maps a fetch throw (network failure) to a backendError with status 0", async () => {
    mockFetchReject();
    const result = await apiFetch("/campaigns");
    expect(result).toEqual({ kind: "backendError", status: 0, message: "Network error" });
  });

  it("issues every call relative to the /api prefix (proxy contract)", async () => {
    mockFetch(200, []);
    await apiFetch("/campaigns");
    expect(globalThis.fetch).toHaveBeenCalledWith("/api/campaigns", undefined);
  });

  it("maps a 422 detail[] item lacking a `loc` array to a generic field/message instead of throwing", async () => {
    mockFetch(422, { detail: [{ msg: "field required", type: "missing" }] });
    const result = await apiFetch("/audits/run");
    expect(result).toEqual({
      kind: "validationError",
      fieldErrors: [{ field: "unknown", message: "field required" }],
    });
  });

  it("maps a 200 body of literal JSON null to a distinct backendError, not ok/null and not 'Network error'", async () => {
    mockFetch(200, null);
    const result = await apiFetch("/campaigns");
    expect(result).toEqual({ kind: "backendError", status: 0, message: "Invalid response body" });
  });

  it("maps a 200 body that fails JSON parsing to a distinct backendError, not 'Network error'", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => new Response("not json", { status: 200, headers: { "Content-Type": "application/json" } })),
    );
    const result = await apiFetch("/campaigns");
    expect(result).toEqual({ kind: "backendError", status: 0, message: "Invalid response body" });
  });
});
