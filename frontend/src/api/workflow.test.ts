import { describe, expect, it, vi } from "vitest";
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

  type Contract = Record<string, unknown>;

  function completeAdditiveContract(): Contract {
    return {
      row: {
        job_id: "job-1", kind: "drive", state: "succeeded", campaign_public_id: "campaign-1",
        candidate_public_id: "candidate-1", created_at_utc: "2026-08-27T16:00:00Z", finished_at_utc: null,
        exit_code: 0, phase: null, completed_units: null, total_units: null, unit: null, recorded_at_utc: null,
        execution_outcome: "completed", research_outcome: "oos_passed", research_stage: "final-oos",
        research_reason: "Verified", evaluation_identity: { kind: "oos_result", id: 3 },
        family_fingerprint: "f".repeat(64), diagnostic_category: "present",
      },
      summary: {
        execution_jobs_total: 4, execution_state_counts: { succeeded: 4 }, execution_outcome_counts: { completed: 4 },
        verified_evaluations_total: 2, oos_passed: 1, oos_failed: 1, unknown_jobs: 2,
        oos_pass_percent: 50, oos_failed_percent: 50, distinct_candidates: 3, distinct_families: 2,
        unknown_family_jobs: 1, execution_unit: "operator_job", evaluation_unit: "database_local_oos_evaluation",
        family_unit: "advisory_structural_family_fingerprint", database_local: true,
        family_is_economic_independence: false,
      },
    };
  }

  function operatorJobPage(contract: Contract): Record<string, unknown> {
    return { items: [contract.row], next_cursor: "cursor+next", summary: contract.summary };
  }

  function leafPaths(value: unknown, prefix = ""): string[] {
    if (value !== null && typeof value === "object") {
      return Object.entries(value).flatMap(([key, child]) => leafPaths(child, prefix ? `${prefix}.${key}` : key));
    }
    return [prefix];
  }

  function readLeaf(contract: Contract, path: string): unknown {
    return path.split(".").reduce<unknown>((value, key) => (value as Contract)[key], contract);
  }

  function setLeaf(contract: Contract, path: string, replacement: unknown): void {
    const keys = path.split(".");
    const parent = keys.slice(0, -1).reduce<Contract>((value, key) => value[key] as Contract, contract);
    parent[keys.at(-1)!] = replacement;
  }

  function deleteLeaf(contract: Contract, path: string): void {
    const keys = path.split(".");
    const parent = keys.slice(0, -1).reduce<Contract>((value, key) => value[key] as Contract, contract);
    delete parent[keys.at(-1)!];
  }

  const contractLeafPaths = leafPaths(completeAdditiveContract());
  const invalidLeafMutations = contractLeafPaths.map((path) => [path, (contract: Contract) => {
    const value = readLeaf(contract, path);
    setLeaf(contract, path, value === null ? true : typeof value === "string" ? 1 : typeof value === "number" ? "invalid" : "invalid");
  }] as const);

  it("derives exhaustive malformed leaf coverage from the complete contract", () => {
    expect(new Set(invalidLeafMutations.map(([path]) => path))).toEqual(new Set(contractLeafPaths));
  });

  it("accepts the complete additive operator-job contract", async () => {
    mockFetch(200, operatorJobPage(completeAdditiveContract()));
    await expect(listOperatorJobs()).resolves.toMatchObject({ kind: "ok", data: { summary: { oos_passed: 1 } } });
  });

  it("accepts the insufficient-evidence native outcome at the runtime boundary", async () => {
    const contract = completeAdditiveContract();
    setLeaf(contract, "row.state", "failed");
    setLeaf(contract, "row.exit_code", 4);
    setLeaf(contract, "row.execution_outcome", "failed");
    setLeaf(contract, "row.research_outcome", "insufficient_evidence");
    setLeaf(contract, "row.research_stage", "native_pipeline");
    setLeaf(contract, "row.research_reason", "insufficient_real_tick_history");
    setLeaf(contract, "row.evaluation_identity", null);
    mockFetch(200, operatorJobPage(contract));
    await expect(listOperatorJobs(undefined, undefined, undefined, 50, { research: "insufficient_evidence" }))
      .resolves.toMatchObject({ kind: "ok" });
  });

  it("accepts nullable additive outcome values", async () => {
    const contract = completeAdditiveContract();
    setLeaf(contract, "row.research_stage", null);
    setLeaf(contract, "row.evaluation_identity", null);
    setLeaf(contract, "row.family_fingerprint", null);
    mockFetch(200, operatorJobPage(contract));
    await expect(listOperatorJobs()).resolves.toMatchObject({ kind: "ok" });
  });

  it.each(invalidLeafMutations)("fails closed for malformed additive %s", async (_path, mutate) => {
    const contract = completeAdditiveContract();
    mutate(contract);
    mockFetch(200, operatorJobPage(contract));
    await expect(listOperatorJobs()).resolves.toEqual({ kind: "backendError", status: 0, message: "Invalid response body" });
  });

  const summaryLeafPaths = Object.keys(completeAdditiveContract().summary as Contract)
    .map((key) => `summary.${key}`);
  const additiveOutcomeKeys = Object.keys(completeAdditiveContract().row as Contract).filter((key) => ![
    "job_id", "kind", "state", "campaign_public_id", "candidate_public_id", "created_at_utc",
    "finished_at_utc", "exit_code", "phase", "completed_units", "total_units", "unit", "recorded_at_utc",
  ].includes(key));

  it.each(additiveOutcomeKeys)("rejects partial additive operator-job row missing %s", async (key) => {
    const contract = completeAdditiveContract();
    delete (contract.row as Contract)[key];
    mockFetch(200, operatorJobPage(contract));
    await expect(listOperatorJobs()).resolves.toEqual({ kind: "backendError", status: 0, message: "Invalid response body" });
  });

  it("accepts a legacy operator-job row with all additive outcome fields absent", async () => {
    const contract = completeAdditiveContract();
    for (const key of additiveOutcomeKeys) delete (contract.row as Contract)[key];
    mockFetch(200, { items: [contract.row], next_cursor: null });
    await expect(listOperatorJobs()).resolves.toMatchObject({ kind: "ok" });
  });

  it.each(summaryLeafPaths)("rejects partial summary missing %s", async (path) => {
    const contract = completeAdditiveContract();
    deleteLeaf(contract, path);
    mockFetch(200, operatorJobPage(contract));
    await expect(listOperatorJobs()).resolves.toEqual({ kind: "backendError", status: 0, message: "Invalid response body" });
  });

  it.each([0, -1, 1.5])("rejects non-positive evaluation identity id %s", async (id) => {
    const contract = completeAdditiveContract();
    setLeaf(contract, "row.evaluation_identity.id", id);
    mockFetch(200, operatorJobPage(contract));
    await expect(listOperatorJobs()).resolves.toEqual({ kind: "backendError", status: 0, message: "Invalid response body" });
  });

  const countLeafPaths = contractLeafPaths.filter((path) => path.startsWith("summary.") &&
    !path.endsWith("percent") && Number.isInteger(readLeaf(completeAdditiveContract(), path)));
  it.each(countLeafPaths.flatMap((path) => [[path, -1], [path, 1.5]] as const))(
    "rejects non-integer or negative count %s", async (path, value) => {
      const contract = completeAdditiveContract();
      setLeaf(contract, path, value);
      mockFetch(200, operatorJobPage(contract));
      await expect(listOperatorJobs()).resolves.toEqual({ kind: "backendError", status: 0, message: "Invalid response body" });
    },
  );

  const fixedLabelPaths = Object.entries(completeAdditiveContract().summary as Contract)
    .filter(([, value]) => typeof value === "string").map(([key]) => `summary.${key}`);
  it.each(fixedLabelPaths)("rejects altered fixed label %s", async (path) => {
    const contract = completeAdditiveContract();
    setLeaf(contract, path, "incorrect");
    mockFetch(200, operatorJobPage(contract));
    await expect(listOperatorJobs()).resolves.toEqual({ kind: "backendError", status: 0, message: "Invalid response body" });
  });

  const fixedBooleanPaths = Object.entries(completeAdditiveContract().summary as Contract)
    .filter(([, value]) => typeof value === "boolean").map(([key]) => `summary.${key}`);
  it.each(fixedBooleanPaths)("rejects altered fixed boolean %s", async (path) => {
    const contract = completeAdditiveContract();
    setLeaf(contract, path, !readLeaf(contract, path));
    mockFetch(200, operatorJobPage(contract));
    await expect(listOperatorJobs()).resolves.toEqual({ kind: "backendError", status: 0, message: "Invalid response body" });
  });

  it.each([-1, 101, Number.NaN])("rejects out-of-range OOS percentage %s", async (percentage) => {
    const contract = completeAdditiveContract();
    setLeaf(contract, "summary.oos_pass_percent", percentage);
    if (Number.isNaN(percentage)) {
      vi.stubGlobal("fetch", vi.fn(async () => ({
        ok: true, status: 200, json: async () => operatorJobPage(contract), text: async () => "",
      } as Response)));
    } else {
      mockFetch(200, operatorJobPage(contract));
    }
    await expect(listOperatorJobs()).resolves.toEqual({ kind: "backendError", status: 0, message: "Invalid response body" });
  });

  it("accepts nullable OOS percentages", async () => {
    const contract = completeAdditiveContract();
    setLeaf(contract, "summary.oos_pass_percent", null);
    setLeaf(contract, "summary.oos_failed_percent", null);
    mockFetch(200, operatorJobPage(contract));
    await expect(listOperatorJobs()).resolves.toMatchObject({ kind: "ok" });
  });

  it.each([0, 100])("accepts OOS percentage boundary %s", async (percentage) => {
    const contract = completeAdditiveContract();
    setLeaf(contract, "summary.oos_pass_percent", percentage);
    setLeaf(contract, "summary.oos_failed_percent", percentage);
    mockFetch(200, operatorJobPage(contract));
    await expect(listOperatorJobs()).resolves.toMatchObject({ kind: "ok" });
  });

  it("encodes trailing operator-job options without changing positional calls", async () => {
    mockFetch(200, { items: [], next_cursor: null });
    await listOperatorJobs("candidate/a", "running", undefined, 10, {
      kind: "drive", research: "oos_passed", created_from_utc: "2026-08-01T00:00:00Z",
      created_to_utc: "2026-09-01T00:00:00Z", cursor: "cursor+next",
    });
    expect(globalThis.fetch).toHaveBeenCalledWith(
      "/api/operator-jobs?limit=10&candidate=candidate%2Fa&state=running&kind=drive&research=oos_passed&created_from=2026-08-01T00%3A00%3A00Z&created_to=2026-09-01T00%3A00%3A00Z&cursor=cursor%2Bnext",
      undefined,
    );
  });

  it("accepts a legacy operator-job page without additive fields", async () => {
    mockFetch(200, { items: [], next_cursor: null });
    await expect(listOperatorJobs()).resolves.toEqual({ kind: "ok", data: { items: [], next_cursor: null } });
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
