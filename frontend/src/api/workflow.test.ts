import { describe, expect, it } from "vitest";
import { mockFetch } from "../test/mockFetch";
import { decideScreening, decideTickDivergence, getOperatorJob, listOperatorJobs } from "./workflow";

describe("operator workflow API", () => {
  it("posts a divergence decision and accepts only the exact response", async () => {
    mockFetch(200, { incident_id: 17, decision: "continue", disposition: "resumable", actionable: false });

    const result = await decideTickDivergence("cand-5", 17, {
      decision: "continue", justification: "Reviewed bars",
    }, "operator-token");

    expect(result).toEqual({ kind: "ok", data: { incident_id: 17, decision: "continue", disposition: "resumable", actionable: false } });
    expect(globalThis.fetch).toHaveBeenCalledWith(
      "/api/candidates/cand-5/tick-divergences/17/decision",
      { method: "POST", headers: {
        "Content-Type": "application/json", "Authorization": "Bearer operator-token",
      }, body: JSON.stringify({ decision: "continue", justification: "Reviewed bars" }) },
    );
  });

  it("posts a screening decision using only the bearer principal", async () => {
    mockFetch(200, { candidate_id: "cand-5", decision: "continue", disposition: "resumable" });
    await expect(decideScreening("cand-5", { decision: "continue" }, "operator-token"))
      .resolves.toEqual({ kind: "ok", data: { candidate_id: "cand-5", decision: "continue", disposition: "resumable" } });
    expect(globalThis.fetch).toHaveBeenCalledWith("/api/candidates/cand-5/screening/decision", {
      method: "POST", headers: { "Content-Type": "application/json", "Authorization": "Bearer operator-token" },
      body: JSON.stringify({ decision: "continue" }),
    });
  });

  it("fails closed when a successful decision response is malformed", async () => {
    mockFetch(200, { incident_id: 17, decision: "continue", disposition: "rejected", actionable: false });
    await expect(decideTickDivergence("cand-5", 17, {
      decision: "continue", justification: "Reviewed bars",
    }, "operator-token")).resolves.toEqual({ kind: "backendError", status: 0, message: "Invalid response body" });
  });

  it("fails closed when a successful job response carries an unsupported state", async () => {
    mockFetch(200, {
      job_id: "job-from-future", kind: "drive", state: "paused", stdout: null, stderr: null, error: null, result_path: null,
    });
    expect(await getOperatorJob("job-from-future")).toEqual({ kind: "backendError", status: 0, message: "Invalid response body" });
  });

  it("lists all jobs without inventing candidate or state filters", async () => {
    mockFetch(200, { items: [], next_cursor: null });
    expect(await listOperatorJobs(undefined, undefined, undefined, 200)).toEqual({ kind: "ok", data: { items: [], next_cursor: null } });
    expect(globalThis.fetch).toHaveBeenCalledWith("/api/operator-jobs?limit=200", undefined);
  });
});
