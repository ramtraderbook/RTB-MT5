import { describe, expect, it } from "vitest";
import { mockFetch } from "../test/mockFetch";
import { decideScreening, decideTickDivergence, getOperatorJob, getReadiness, listOperatorJobs } from "./workflow";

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

  it("accepts a legacy readiness response without the additive preview", async () => {
    mockFetch(200, {
      candidate_state: "GENERATED", next_stage: "COMPILED", binding_matches: true,
      ready: false, blockers: [], powershell_command: null, processes: [],
    });

    await expect(getReadiness("cand-5", "research_01", "config/pipeline.json"))
      .resolves.toMatchObject({ kind: "ok" });
  });

  it.each([
    ["complexity status", (preview: Record<string, unknown>) => {
      ((preview.complexity as Record<string, unknown>).status) = "future";
    }],
    ["coverage status", (preview: Record<string, unknown>) => {
      ((preview.tick_coverage as Record<string, unknown>).status) = "future";
    }],
    ["coverage window minutes", (preview: Record<string, unknown>) => {
      ((preview.tick_coverage as Record<string, unknown>).windows as Record<string, unknown>[])[0].covered_minutes = "120";
    }],
    ["coverage missing range", (preview: Record<string, unknown>) => {
      ((((preview.tick_coverage as Record<string, unknown>).windows as Record<string, unknown>[])[0].missing_ranges as Record<string, unknown>[])[0].end_exclusive_utc) = 1;
    }],
    ["requested status", (preview: Record<string, unknown>) => {
      ((preview.requested as Record<string, unknown>).status) = "future";
    }],
    ["requested window", (preview: Record<string, unknown>) => {
      ((preview.requested as Record<string, unknown>).windows as Record<string, unknown>[])[0].start_utc = null;
    }],
    ["predeclared pin", (preview: Record<string, unknown>) => {
      (preview.predeclared as Record<string, unknown>).immutable_robustness_config_pin = "true";
    }],
    ["unattended status", (preview: Record<string, unknown>) => {
      (((preview.predeclared as Record<string, unknown>).unattended as Record<string, unknown>).status) = "future";
    }],
    ["fidelity nullable name", (preview: Record<string, unknown>) => {
      (((((preview.predeclared as Record<string, unknown>).unattended as Record<string, unknown>).execution_fidelity as Record<string, unknown>).campaign_policy as Record<string, unknown>).name) = 3;
    }],
  ])("rejects malformed readiness preview %s at the API boundary", async (_case, mutate) => {
    const preview: Record<string, unknown> = {
      complexity: { observed: 49, limit: 50, status: "below" },
      tick_coverage: { status: "covered", reason: null, windows: [{
        start_utc: "2025-01-01T00:00:00Z", end_exclusive_utc: "2025-02-01T00:00:00Z",
        tradable_minutes: 120, covered_minutes: 120,
        missing_ranges: [{ start_utc: "2025-01-10T00:00:00Z", end_exclusive_utc: "2025-01-11T00:00:00Z" }],
      }] },
      requested: { status: "known", terminal_id: "research_01", profile: "config/pipeline.json",
        symbol: "EURUSD", period: "H1", windows: [{ start_utc: "2025-01-01T00:00:00Z", end_exclusive_utc: "2025-02-01T00:00:00Z" }] },
      predeclared: { immutable_robustness_config_pin: true, real_tick_admission_policy: "real-ticks-only",
        screening_opt_in: false, unattended: { status: "unknown",
          oos_spend_authorization: { status: "unknown", reason: "not persisted" },
          required_operator_decisions: { status: "unknown", reason: "not persisted" },
          execution_fidelity: { status: "ready", reason: null,
            campaign_policy: { status: "ready", name: "funnel-v1" },
            selected_profile: { status: "missing", name: null } },
        } },
    };
    mutate(preview);
    mockFetch(200, { candidate_state: "GENERATED", next_stage: "COMPILED", binding_matches: true,
      ready: false, blockers: [], powershell_command: null, processes: [], preview });

    await expect(getReadiness("cand-5", "research_01", "config/pipeline.json"))
      .resolves.toEqual({ kind: "backendError", status: 0, message: "Invalid response body" });
  });
});
