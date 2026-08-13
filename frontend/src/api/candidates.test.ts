import { describe, expect, it } from "vitest";
import { getCandidate, getMonteCarloVisualization } from "./candidates";
import { mockFetch } from "../test/mockFetch";
import { candidateDetailResponse } from "../test/fixtures";

describe("candidates API", () => {
  it("getCandidate fetches a candidate by its string business id", async () => {
    const body = candidateDetailResponse({ id: 5, candidate_id: "cand-5" });
    mockFetch(200, body);
    const result = await getCandidate("cand-5");
    expect(globalThis.fetch).toHaveBeenCalledWith("/api/candidates/cand-5", undefined);
    expect(result).toEqual({ kind: "ok", data: body });
  });

  it("fetches candidate-specific Monte Carlo visualization evidence", async () => {
    const body = { status: "legacy_absent", artifact: null, reason: "not recorded" };
    mockFetch(200, body);
    expect(await getMonteCarloVisualization("cand/5")).toEqual({ kind: "ok", data: body });
    expect(globalThis.fetch).toHaveBeenCalledWith(
      "/api/candidates/cand%2F5/monte-carlo-visualization",
      undefined,
    );
  });

  it("maps 404 to a notFound result", async () => {
    mockFetch(404, { detail: "candidate_id 'cand-x' not found", error: "KeyError" });
    const result = await getCandidate("cand-x");
    expect(result).toEqual({ kind: "notFound", detail: "candidate_id 'cand-x' not found" });
  });

  it("maps 5xx to a fixed backend error message", async () => {
    mockFetch(503, { detail: "leaked", error: "TerminalNotInstalledError" });
    const result = await getCandidate("cand-5");
    expect(result).toEqual({
      kind: "backendError",
      status: 503,
      error: "TerminalNotInstalledError",
      message: "Audit service unavailable",
    });
  });

  // `phase-8-round2`: the exact body that used to pass the shape-only guard
  // and then crash `CandidateDetailPage` — `Object.entries(undefined)` on the
  // first absent evidence block. It must be an error result at the fetch
  // boundary instead.
  it("rejects a 200 candidate body that omits an evidence block key", async () => {
    const withoutOosResult: Record<string, unknown> = { ...candidateDetailResponse() };
    delete withoutOosResult.oos_result;
    mockFetch(200, withoutOosResult);
    expect(await getCandidate("cand-5")).toEqual({
      kind: "backendError",
      status: 0,
      message: "Invalid response body",
    });
  });

  it("rejects a 200 body that is an empty object", async () => {
    mockFetch(200, {});
    expect(await getCandidate("cand-5")).toEqual({
      kind: "backendError",
      status: 0,
      message: "Invalid response body",
    });
  });
});
