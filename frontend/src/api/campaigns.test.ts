import { describe, expect, it, vi } from "vitest";
import { createCampaign, getCampaign, getCampaignCandidates, getCampaignComparison, getCampaigns } from "./campaigns";
import { mockFetch } from "../test/mockFetch";
import { campaignResponse, candidateResponse } from "../test/fixtures";
import type { CampaignCreateRequest } from "./types";

function createRequest(
  overrides: Partial<CampaignCreateRequest> = {},
): CampaignCreateRequest {
  return {
    campaign_id: "camp-1",
    symbol: "EURUSD",
    timeframe: "H1",
    spec: {},
    limits: { max_candidates: 10 },
    train_start_utc: "2026-01-01T00:00:00Z",
    train_end_utc: "2026-02-01T00:00:00Z",
    validation_start_utc: "2026-02-01T00:00:00Z",
    validation_end_utc: "2026-03-01T00:00:00Z",
    oos_start_utc: "2026-03-01T00:00:00Z",
    oos_end_utc: "2026-04-01T00:00:00Z",
    robustness_config: { walk_forward: {}, sensitivity: {}, monte_carlo: {}, optimization: {} },
    execution_profile_id: 7,
    screening_opt_in: false,
    ...overrides,
  };
}

describe("campaigns API", () => {
  it("getCampaigns fetches the campaigns list", async () => {
    mockFetch(200, []);
    await getCampaigns();
    expect(globalThis.fetch).toHaveBeenCalledWith("/api/campaigns", undefined);
  });

  it("getCampaign fetches a single campaign by id", async () => {
    mockFetch(200, campaignResponse());
    await getCampaign("camp-1");
    expect(globalThis.fetch).toHaveBeenCalledWith("/api/campaigns/camp-1", undefined);
  });

  it("getCampaignCandidates fetches a campaign's candidates", async () => {
    mockFetch(200, []);
    await getCampaignCandidates("camp-1");
    expect(globalThis.fetch).toHaveBeenCalledWith("/api/campaigns/camp-1/candidates", undefined);
  });

  it("falls back from a missing comparison route to candidate navigation", async () => {
    const candidate = candidateResponse({ candidate_id: "cand-legacy", state: "CANDIDATE_REJECTED" });
    const fetchMock = vi.fn()
      .mockResolvedValueOnce(new Response(JSON.stringify({ detail: "Not found" }), { status: 404, headers: { "Content-Type": "application/json" } }))
      .mockResolvedValueOnce(new Response(JSON.stringify([candidate]), { status: 200, headers: { "Content-Type": "application/json" } }));
    vi.stubGlobal("fetch", fetchMock);
    const result = await getCampaignComparison("camp-legacy");
    expect(result).toEqual({ kind: "ok", data: {
      campaign_id: "camp-legacy",
      rows: [{ design_id: null, candidate_id: "cand-legacy", outcome: "CANDIDATE_REJECTED", reason: "Legacy campaign API: open the candidate dossier for available evidence.", metrics: [], report_slugs: ["cand-legacy"] }],
    } });
    expect(fetchMock).toHaveBeenCalledTimes(2);
  });

  it("does not mask non-404 comparison errors with the legacy candidates route", async () => {
    const fetchMock = vi.fn().mockResolvedValue(new Response(JSON.stringify({ detail: "broken" }), { status: 500, headers: { "Content-Type": "application/json" } }));
    vi.stubGlobal("fetch", fetchMock);
    expect(await getCampaignComparison("camp-1")).toEqual({ kind: "backendError", status: 500, error: undefined, message: "Backend error" });
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });

  it("getCampaigns returns ok with the list intact when the 200 body is a proper array", async () => {
    const body = [campaignResponse({ id: 1, campaign_id: "camp-1", state: "IDEA" })];
    mockFetch(200, body);
    const result = await getCampaigns();
    expect(result).toEqual({ kind: "ok", data: body });
  });

  it("getCampaigns reports an error when a 200 body is an object where the list is expected", async () => {
    mockFetch(200, campaignResponse());
    const result = await getCampaigns();
    expect(result).toEqual({ kind: "backendError", status: 0, message: "Invalid response body" });
  });

  it("getCampaignCandidates reports an error when a 200 body is not a list", async () => {
    mockFetch(200, candidateResponse());
    const result = await getCampaignCandidates("camp-1");
    expect(result).toEqual({ kind: "backendError", status: 0, message: "Invalid response body" });
  });

  it("getCampaign returns ok for a proper object body and errors on a list body", async () => {
    const body = campaignResponse({ id: 1, campaign_id: "camp-1", state: "IDEA" });
    mockFetch(200, body);
    expect(await getCampaign("camp-1")).toEqual({ kind: "ok", data: body });

    mockFetch(200, [body]);
    expect(await getCampaign("camp-1")).toEqual({
      kind: "backendError",
      status: 0,
      message: "Invalid response body",
    });
  });

  // `phase-8-round2`: these endpoints are wired to CONTRACT guards, so a 200
  // that is the right container but the wrong content is an error result, not
  // an `ok` that crashes a view one field-read later. A shape-only guard
  // accepted both of the bodies below.
  it("getCampaign rejects a 200 object that is missing required campaign fields", async () => {
    mockFetch(200, { id: 1, campaign_id: "camp-1", state: "IDEA" });
    expect(await getCampaign("camp-1")).toEqual({
      kind: "backendError",
      status: 0,
      message: "Invalid response body",
    });
  });

  it("getCampaigns rejects a 200 list whose element is missing required campaign fields", async () => {
    mockFetch(200, [campaignResponse(), { id: 2, campaign_id: "camp-2" }]);
    expect(await getCampaigns()).toEqual({
      kind: "backendError",
      status: 0,
      message: "Invalid response body",
    });
  });

  it("createCampaign POSTs the request body as JSON to /campaigns", async () => {
    mockFetch(201, campaignResponse());
    const request = createRequest();
    await createCampaign(request);
    expect(globalThis.fetch).toHaveBeenCalledWith("/api/campaigns", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(request),
    });
  });

  it("preserves screening execution fidelity when opted in and omits it when opted out", async () => {
    mockFetch(201, campaignResponse());
    const fidelity = { name: "funnel-v1", schema_version: 1 };
    await createCampaign(createRequest({ screening_opt_in: true, execution_fidelity: fidelity }));
    expect(JSON.parse(String((vi.mocked(globalThis.fetch).mock.calls[0][1] as RequestInit).body)))
      .toMatchObject({ screening_opt_in: true, execution_fidelity: fidelity });

    mockFetch(201, campaignResponse());
    await createCampaign(createRequest({ screening_opt_in: false }));
    expect(JSON.parse(String((vi.mocked(globalThis.fetch).mock.calls[0][1] as RequestInit).body)))
      .not.toHaveProperty("execution_fidelity");
  });

  it("preserves backend-authored numeric literals in the immutable robustness pin", async () => {
    mockFetch(201, campaignResponse());
    const request = createRequest();
    const raw = '{"monte_carlo":{"per_trade_cost":0.0}}';
    await createCampaign(request, raw);
    const init = vi.mocked(globalThis.fetch).mock.calls[0][1] as RequestInit;
    expect(init.body).toContain('"per_trade_cost":0.0');
    expect(JSON.parse(String(init.body)).robustness_config.monte_carlo.per_trade_cost).toBe(0);
  });

  // The endpoint answers 201, not 200 -- `apiFetch` treats every non-error
  // status through the same success branch, so this pins that a 201 is not
  // accidentally routed anywhere else.
  it("createCampaign returns ok for a 201 body", async () => {
    const body = campaignResponse({ id: 7, campaign_id: "camp-7", state: "IDEA" });
    mockFetch(201, body);
    expect(await createCampaign(createRequest())).toEqual({ kind: "ok", data: body });
  });

  // A duplicate `campaign_id` -- the one 4xx this endpoint raises that is
  // neither a 404 nor a 422. The server's generic detail must reach the
  // operator verbatim, because "this id is taken" is the entire actionable
  // content of that response.
  it("createCampaign surfaces a 409 duplicate as a backend error carrying the server detail", async () => {
    mockFetch(409, { detail: "campaign_id already exists" });
    expect(await createCampaign(createRequest())).toEqual({
      kind: "backendError",
      status: 409,
      error: undefined,
      message: "campaign_id already exists",
    });
  });

  it("createCampaign maps a 422 to field errors", async () => {
    mockFetch(422, {
      detail: [{ loc: ["body", "limits"], msg: "campaign limits missing required keys", type: "value_error" }],
    });
    expect(await createCampaign(createRequest())).toEqual({
      kind: "validationError",
      fieldErrors: [{ field: "limits", message: "campaign limits missing required keys" }],
    });
  });

  it("createCampaign rejects a 201 body that is not a campaign", async () => {
    mockFetch(201, { id: 1, campaign_id: "camp-1" });
    expect(await createCampaign(createRequest())).toEqual({
      kind: "backendError",
      status: 0,
      message: "Invalid response body",
    });
  });
});
