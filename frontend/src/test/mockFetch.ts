import { vi } from "vitest";

/** Stubs global `fetch` to resolve with a JSON response of the given
 * `status`/`body` — the sole fetch-mocking helper tests need, since the
 * API client is the only `fetch` caller in this app. */
export function mockFetch(status: number, body: unknown): void {
  vi.stubGlobal(
    "fetch",
    vi.fn(
      async () =>
        new Response(JSON.stringify(body), {
          status,
          headers: { "Content-Type": "application/json" },
        }),
    ),
  );
}

/** Stubs a request that deliberately remains in flight.
 *
 * Loading-state tests need the request to stay pending for the lifetime of
 * the rendered component. Letting an immediately resolved mock settle after
 * the synchronous assertion transfers ownership of the resulting React
 * update outside the test and produces a real `act(...)` warning.
 */
export function mockFetchPending(): void {
  vi.stubGlobal(
    "fetch",
    vi.fn(() => new Promise<Response>(() => undefined)),
  );
}

/** Stubs global `fetch` to reject, simulating a network failure (no
 * response at all — e.g. connection refused, DNS failure). */
export function mockFetchReject(error: Error = new Error("network error")): void {
  vi.stubGlobal(
    "fetch",
    vi.fn(async () => {
      throw error;
    }),
  );
}

/** Stubs global `fetch` per URL SUFFIX, for a view that issues more than
 * one request.
 *
 * `mockFetch` answers every url with one body, which is fine for a page
 * with a single fetch and actively misleading for a page with two: both
 * requests then fail together with byte-identical text, and an assertion
 * meant for one component becomes satisfiable by the other. A page that
 * grew a second independent fetch needs each one driven on its own.
 *
 * Any path with no entry resolves 200 with `[]` -- an empty list is a
 * legitimate answer everywhere in this app, so an unlisted call degrades
 * to the view's empty state rather than to a spurious error.
 */
export function mockFetchByPath(routes: Record<string, { status: number; body: unknown }>): void {
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      const match = Object.keys(routes).find((path) => url.endsWith(path));
      const answer = match ? routes[match] : { status: 200, body: [] };
      return new Response(JSON.stringify(answer.body), {
        status: answer.status,
        headers: { "Content-Type": "application/json" },
      });
    }),
  );
}
