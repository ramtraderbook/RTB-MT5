import { describe, expect, it, vi } from "vitest";
import { apiFetch } from "./client";
import { isJsonObject } from "./guards";
import { mockFetch, mockFetchReject } from "../test/mockFetch";

/** A minimal stand-in contract used only to exercise `apiFetch`'s guard
 * PLUMBING. `phase-8-round2`: the real per-endpoint contracts moved to
 * `api/guards.ts` and are tested in `guards.test.ts`; this file must not
 * re-test them, only that `apiFetch` calls whatever guard it is given and
 * maps a failure to the documented error result. */
interface Thing {
  id: number;
}

function isThing(value: unknown): value is Thing {
  return isJsonObject(value) && typeof value.id === "number";
}

function isThingList(value: unknown): value is Thing[] {
  return Array.isArray(value) && value.every(isThing);
}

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

  it("preserves a string-valued 422 detail as a visible validation error", async () => {
    mockFetch(422, { detail: "execution profile scope changed" });
    const result = await apiFetch("/campaigns");
    expect(result).toEqual({
      kind: "validationError",
      fieldErrors: [{ field: "request", message: "execution profile scope changed" }],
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
      message: "Audit service unavailable",
    });
  });

  // `phase-8-consolidated-audit R2`: the backend has TWO 503 producers —
  // terminal unavailable, and `routes/audits.py`'s "audit execution busy"
  // (the MT5 lock could not be acquired). The client may never read the 5xx
  // `detail`, so the single constant must not name the terminal: a request
  // that merely queued behind another audit would then be reported as a
  // dead terminal.
  it("uses the same 503 message for a busy audit, without claiming the terminal is down", async () => {
    mockFetch(503, { detail: "audit execution busy" });
    const result = await apiFetch("/audits/run");
    expect(result).toEqual({
      kind: "backendError",
      status: 503,
      error: undefined,
      message: "Audit service unavailable",
    });
    if (result.kind === "backendError") {
      expect(result.message).not.toMatch(/terminal/i);
    }
  });

  it("maps 502 to a fixed client-side message, never reading detail", async () => {
    mockFetch(502, { detail: "leaked internal path", error: "AccountInfoUnavailableError" });
    const result = await apiFetch("/audits/run");
    expect(result).toEqual({
      kind: "backendError",
      status: 502,
      error: "AccountInfoUnavailableError",
      message: "Audit data source unavailable",
    });
  });

  // The backend registers THREE generic 502 bodies (account info, history
  // data, market data). The client may not read the 5xx detail, so the one
  // message it shows must be true for all three — not falsely specific to
  // whichever one happens to be reachable today.
  it("shows the SAME honest 502 message for history- and market-data failures as for account info", async () => {
    mockFetch(502, { detail: "leaked internal path", error: "HistoryUnavailableError" });
    const history = await apiFetch("/audits/run");
    mockFetch(502, { detail: "leaked internal path", error: "MarketDataUnavailableError" });
    const marketData = await apiFetch("/audits/run");

    expect(history).toEqual({
      kind: "backendError",
      status: 502,
      error: "HistoryUnavailableError",
      message: "Audit data source unavailable",
    });
    expect(marketData).toEqual({
      kind: "backendError",
      status: 502,
      error: "MarketDataUnavailableError",
      message: "Audit data source unavailable",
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

  it("returns ok with the data intact when a guarded 2xx body satisfies the guard", async () => {
    mockFetch(200, [{ id: 1, extra: "kept" }]);
    const result = await apiFetch("/campaigns", undefined, isThingList);
    expect(result).toEqual({ kind: "ok", data: [{ id: 1, extra: "kept" }] });
  });

  it("rejects a guarded 2xx body that is an object where a list is expected", async () => {
    mockFetch(200, { id: 1 });
    const result = await apiFetch("/campaigns", undefined, isThingList);
    expect(result).toEqual({ kind: "backendError", status: 0, message: "Invalid response body" });
  });

  it("rejects a guarded 2xx list whose elements fail the element guard", async () => {
    mockFetch(200, ["camp-1", null]);
    const result = await apiFetch("/campaigns", undefined, isThingList);
    expect(result).toEqual({ kind: "backendError", status: 0, message: "Invalid response body" });
  });

  it("accepts a guarded empty list as ok, so an empty result stays an empty state", async () => {
    mockFetch(200, []);
    const result = await apiFetch("/campaigns", undefined, isThingList);
    expect(result).toEqual({ kind: "ok", data: [] });
  });

  it("returns ok with the data intact when a guarded 2xx body satisfies the object guard", async () => {
    mockFetch(200, { id: 1 });
    const result = await apiFetch("/campaigns/camp-1", undefined, isThing);
    expect(result).toEqual({ kind: "ok", data: { id: 1 } });
  });

  it("rejects a guarded 2xx body that is a list where an object is expected", async () => {
    mockFetch(200, [{ id: 1 }]);
    const result = await apiFetch("/campaigns/camp-1", undefined, isThing);
    expect(result).toEqual({ kind: "backendError", status: 0, message: "Invalid response body" });
  });

  // `phase-8-round2`: the guard is applied to the body's CONTENT, not just
  // its container. An object that is structurally an object but is missing
  // the field the guard requires must be rejected — that is precisely the
  // `{}`-passes hole the shape-only guards left open.
  it("rejects a guarded 2xx object that is missing a field the guard requires", async () => {
    mockFetch(200, {});
    const result = await apiFetch("/campaigns/camp-1", undefined, isThing);
    expect(result).toEqual({ kind: "backendError", status: 0, message: "Invalid response body" });
  });

  it("still returns ok for an unguarded 2xx body, keeping the pre-existing contract", async () => {
    mockFetch(200, "a bare string");
    const result = await apiFetch<string>("/campaigns");
    expect(result).toEqual({ kind: "ok", data: "a bare string" });
  });
});
