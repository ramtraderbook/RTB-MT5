import { describe, expect, it, vi } from "vitest";
import { advanceResearchRequest, createResearchRequest, getResearchRequest } from "./researchRequests";
import { mockFetch } from "../test/mockFetch";

const projection = {
  request_id: "req-1",
  campaign_id: "20260814-eurusd-h1-natural-001",
  candidate_id: null,
  design_id: null,
  execution_mode: "STAGED",
  stage: "REQUEST_VALIDATED",
  outcome: "CHECKPOINT_COMMITTED",
  assumptions: [],
  ambiguities: [],
  instruction_sha256: "a".repeat(64),
  job_id: "job-1",
  action: "CREATE",
} as const;

const request = {
  instruction: "Trade the trend on closed H1 bars.",
  execution_mode: "STAGED" as const,
  normalized_request: {
    symbol: "EURUSD", timeframe: "H1", directions: ["long" as const],
    reference_capital: 10_000,
    position_sizing: { mode: "fixed_lot" as const, fixed_lot: 0.1 },
    execution: { evaluate_on: "closed_bar" as const, max_positions: 1 },
    logic: "Enter with the trend and exit on reversal.",
  },
  assumptions: [], ambiguities: [], idempotency_key: "stable-create-key",
};

describe("research request API", () => {
  it("omits absent optional design and provider metadata instead of sending null", async () => {
    mockFetch(202, projection);
    await createResearchRequest(projection.campaign_id, request);
    const body = JSON.parse(vi.mocked(globalThis.fetch).mock.calls[0][1]?.body as string);
    expect(body.design).toBeUndefined();
    expect(body.provider_metadata).toBeUndefined();
    expect(body.idempotency_key).toBe("stable-create-key");
  });

  it("uses the supplied stable idempotency key when resuming", async () => {
    mockFetch(202, { ...projection, stage: "READY_FOR_AUTHORING", action: "ADVANCE" });
    await advanceResearchRequest("req-1", "stable-advance-key");
    expect(globalThis.fetch).toHaveBeenCalledWith("/api/research-requests/req-1/advance", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ idempotency_key: "stable-advance-key" }),
    });
  });

  it("fails closed on an unsupported lifecycle stage", async () => {
    mockFetch(200, { ...projection, stage: "MAGIC_UNKNOWN_STAGE" });
    expect(await getResearchRequest("req-1")).toEqual({
      kind: "backendError", status: 0, message: "Invalid response body",
    });
  });
});
