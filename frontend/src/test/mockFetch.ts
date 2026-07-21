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
