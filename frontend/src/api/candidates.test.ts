import { describe, expect, it } from "vitest";
import { getCandidate } from "./candidates";
import { mockFetch } from "../test/mockFetch";

describe("candidates API", () => {
  it("getCandidate fetches a candidate by its string business id", async () => {
    mockFetch(200, { id: 5, candidate_id: "cand-5" });
    const result = await getCandidate("cand-5");
    expect(globalThis.fetch).toHaveBeenCalledWith("/api/candidates/cand-5", undefined);
    expect(result).toEqual({ kind: "ok", data: { id: 5, candidate_id: "cand-5" } });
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
      message: "Audit terminal unavailable",
    });
  });
});
