import { describe, expect, it } from "vitest";
import { getReports, reportHref } from "./reports";
import { mockFetch } from "../test/mockFetch";
import { reportResponse } from "../test/fixtures";

/* THE REQUEST PATH IS THE ONE THING THAT DECIDES WHETHER THIS WORKS, and
 * `mockFetch` answers ANY url with the same body -- so without this file
 * a typo (`/report`, `/reports/`) leaves every rendering test green while
 * the section 404s against the real backend. Every other API module has
 * this sibling; this one departed from the convention. */
describe("reports API", () => {
  it("getReports asks the backend listing route, through the proxy prefix", async () => {
    const body = [reportResponse()];
    mockFetch(200, body);
    const result = await getReports();
    expect(globalThis.fetch).toHaveBeenCalledWith("/api/reports", undefined);
    expect(result).toEqual({ kind: "ok", data: body });
  });

  it("accepts an empty listing as a legitimate result, not an error", async () => {
    mockFetch(200, []);
    expect(await getReports()).toEqual({ kind: "ok", data: [] });
  });

  it("rejects a body that is not a list of reports", async () => {
    /* The route's `response_model` is a list; an object here means the
       backend broke its own contract, and the caller must see an error
       state rather than a crash. */
    mockFetch(200, { slug: "x" });
    expect(await getReports()).toEqual({
      kind: "backendError",
      status: 0,
      message: "Invalid response body",
    });
  });

  it("maps a 5xx to a backend error", async () => {
    mockFetch(503, { detail: "unavailable" });
    const result = await getReports();
    expect(result.kind).toBe("backendError");
  });

  it("reportHref prefixes the server-composed url exactly once", () => {
    const href = reportHref(reportResponse({ url: "/reports/cand-1/in-sample.html" }));
    expect(href).toBe("/api/reports/cand-1/in-sample.html");
  });
});
