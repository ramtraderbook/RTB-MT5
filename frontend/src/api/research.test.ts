import { describe, expect, it } from "vitest";
import { getResearchBinding } from "./research";
import { mockFetch } from "../test/mockFetch";
import { researchBindingResponse } from "../test/fixtures";

describe("research API", () => {
  it("asks the binding route through the proxy prefix", async () => {
    /* `mockFetch` answers ANY url with the same body, so without this
       assertion a typo in the path leaves every rendering test green
       while the panel 404s against the real backend. */
    const body = researchBindingResponse();
    mockFetch(200, body);
    const result = await getResearchBinding();
    expect(globalThis.fetch).toHaveBeenCalledWith("/api/research/binding", undefined);
    expect(result).toEqual({ kind: "ok", data: body });
  });

  it("accepts a binding with no campaign as a legitimate answer", async () => {
    /* An absent or partial binding file is a real state -- a fresh
       checkout has one -- and must reach the view's own wording, not an
       error banner. */
    const body = researchBindingResponse({ campaign_id: null, symbol: null, period: null });
    mockFetch(200, body);
    expect(await getResearchBinding()).toEqual({ kind: "ok", data: body });
  });

  it("rejects a body that is not a binding", async () => {
    mockFetch(200, { nope: true });
    expect(await getResearchBinding()).toEqual({
      kind: "backendError",
      status: 0,
      message: "Invalid response body",
    });
  });
});
