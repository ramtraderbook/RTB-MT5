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
  job_id: null,
  action_id: "action-1",
  action: "CREATE",
} as const;

const request = {
  instruction: "Trade the trend on closed H1 bars.",
  execution_mode: "STAGED" as const,
  idempotency_key: "stable-create-key",
};

describe("research request API", () => {
  it("accepts the production projection with an action and no operator job", async () => {
    mockFetch(200, projection);
    expect(await getResearchRequest("req-1")).toEqual({ kind: "ok", data: projection });
  });

  it("sends only operator intent and leaves normalized design authority to backend", async () => {
    mockFetch(202, projection);
    await createResearchRequest(projection.campaign_id, request);
    const body = JSON.parse(vi.mocked(globalThis.fetch).mock.calls[0][1]?.body as string);
    expect(Object.keys(body).sort()).toEqual(["execution_mode", "idempotency_key", "instruction"]);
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
