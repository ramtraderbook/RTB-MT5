import { describe, expect, it, vi } from "vitest";
import {
  getStrategyLibrary,
  getStrategyLibraryVersion,
  previewStrategyLibraryReuse,
} from "./strategyLibrary";
import type {
  StrategyLibraryReusePreviewRequest,
  StrategyLibraryStrategyResponse,
  StrategyLibraryVersionDetailResponse,
} from "./types";
import { mockFetch } from "../test/mockFetch";
import {
  strategyLibraryResponse,
  strategyReusePreviewResponse,
  strategyVersionDetailResponse,
} from "../test/fixtures";

/** AC4 transport contract for the automatic catalogue.
 *
 * `src/api/strategyLibrary.ts` is NOT touched by this unit. The module as it
 * stands declares `getStrategyLibrary()` with no parameters and always fetches
 * `/strategy-library`, and `getStrategyLibraryVersion` with two parameters.
 * The future implementation adds an optional `{ includeSources: true }`
 * option, an optional `origin_key` on the version lookup, and an optional
 * `origin_key` on the reuse-preview request.
 *
 * The three casts below are therefore a RUNTIME bridge, not a type shortcut:
 * they keep this file type-clean today AND after the production overloads
 * land, while the assertions stay behavioural. `isolatedModules`/Vitest
 * strips types, so the RED these tests produce today comes from the request
 * the old function actually issues and the body it actually returns — never
 * from a missing import, a `@ts-expect-error` or a thrown TypeError.
 */
type CatalogueOptions = { includeSources?: boolean };
type CatalogueEnvelope = {
  strategies: StrategyLibraryStrategyResponse[];
  unavailable_origins: { origin_key: string | null; reason: string }[];
  partial: boolean;
};

const getCatalogue = getStrategyLibrary as unknown as (
  options?: CatalogueOptions,
) => Promise<{ kind: string; data?: unknown; message?: string }>;

const getCatalogueVersion = getStrategyLibraryVersion as unknown as (
  strategyId: string,
  versionId: string,
  originKey?: string,
) => Promise<{ kind: string; data?: StrategyLibraryVersionDetailResponse; message?: string }>;

const STRATEGY_ID = "library-turtle";
const VERSION_ID = "version-1";
// A 64-lowerhex origin identity, the shape the backend accepts as `origin_key`.
const ORIGIN_KEY = "0123456789abcdef".repeat(4);
const MANIFEST_SHA256 = "b".repeat(64);

/** The recorded `fetch` call, resolved against a dummy origin so the path and
 * its query are inspectable. Also asserts exactly one request was issued:
 * "the query was present" must not be satisfiable by a second, retried call. */
function requestedUrl(): URL {
  const calls = vi.mocked(globalThis.fetch).mock.calls;
  expect(calls).toHaveLength(1);
  return new URL(String(calls[0][0]), "http://localhost");
}

describe("strategy library catalogue API", () => {
  it("keeps the no-argument list call on the old array contract (control)", async () => {
    const strategy = strategyLibraryResponse();
    mockFetch(200, [strategy]);
    expect(await getStrategyLibrary()).toEqual({ kind: "ok", data: [strategy] });
    expect(requestedUrl().pathname).toBe("/api/strategy-library");
    expect(requestedUrl().search).toBe("");
  });

  it("sends include_sources=true when the catalogue envelope is requested", async () => {
    mockFetch(200, { strategies: [strategyLibraryResponse()], unavailable_origins: [], partial: false });
    await getCatalogue({ includeSources: true });
    // Expected RED today: the current function takes no options and requests
    // the bare path, so `searchParams` holds no `include_sources`.
    expect(requestedUrl().searchParams.get("include_sources")).toBe("true");
  });

  it("returns the canonical envelope with its declared unavailable origin", async () => {
    const strategy = strategyLibraryResponse();
    const envelope: CatalogueEnvelope = {
      strategies: [strategy],
      unavailable_origins: [{ origin_key: null, reason: "origin_directory_unavailable" }],
      partial: true,
    };
    mockFetch(200, envelope);
    // Expected RED today: the current function returns `data: [strategy]`.
    // The shape assert compares whole objects, so no extra or invented key
    // can pass for the canonical envelope.
    expect(await getCatalogue({ includeSources: true })).toEqual({ kind: "ok", data: envelope });
  });

  it("normalises a legacy array reply into an explicitly partial envelope", async () => {
    const strategy = strategyLibraryResponse();
    mockFetch(200, [strategy]);
    // Expected RED today (returns the bare array). A legacy server claims no
    // source health, so the envelope must say so instead of inventing a
    // healthy origin set: `partial: true` plus a null-origin reason.
    expect(await getCatalogue({ includeSources: true })).toEqual({
      kind: "ok",
      data: {
        strategies: [strategy],
        unavailable_origins: [{ origin_key: null, reason: "source_health_unavailable" }],
        partial: true,
      },
    });
  });

  it("carries origin_key on the version detail request when an origin is named", async () => {
    const detail = strategyVersionDetailResponse();
    mockFetch(200, detail);
    const result = await getCatalogueVersion(STRATEGY_ID, VERSION_ID, ORIGIN_KEY);
    // Expected RED today: the current function ignores a third argument, so
    // the request carries no `origin_key`. The path stays identical, which is
    // why the query is the assertion rather than the URL.
    expect(requestedUrl().searchParams.get("origin_key")).toBe(ORIGIN_KEY);
    expect(requestedUrl().pathname).toBe(
      `/api/strategy-library/${STRATEGY_ID}/versions/${VERSION_ID}`,
    );
    expect(result).toEqual({ kind: "ok", data: detail });
  });

  it("omits origin_key from a version lookup that names no origin (control)", async () => {
    const detail = strategyVersionDetailResponse();
    mockFetch(200, detail);
    expect(await getStrategyLibraryVersion(STRATEGY_ID, VERSION_ID)).toEqual({ kind: "ok", data: detail });
    const requested = requestedUrl();
    expect(requested.pathname).toBe(`/api/strategy-library/${STRATEGY_ID}/versions/${VERSION_ID}`);
    expect(requested.searchParams.has("origin_key")).toBe(false);
  });

  it("carries origin_key on the reuse preview and never falls back to a primary origin", async () => {
    const response = strategyReusePreviewResponse({
      // The fixture's `requested` is a UI-shaped subset; the response guard
      // requires the endpoint's full ten-key echo, so state it completely.
      requested: {
        version_id: VERSION_ID,
        library_strategy_id: STRATEGY_ID,
        expected_manifest_sha256: MANIFEST_SHA256,
        symbol: "EURUSD",
        timeframe: "H1",
        direction: "LONG",
        profile_id: 7,
        requested_capital: 10000,
        requested_inputs: { InpRiskPerTrade: 25 },
        evaluation_windows: [
          { start_utc: "2024-01-01T00:00:00Z", end_utc: "2025-01-01T00:00:00Z" },
        ],
      },
    });
    mockFetch(200, response);
    const request: StrategyLibraryReusePreviewRequest & { origin_key?: string } = {
      symbol: "EURUSD",
      timeframe: "H1",
      direction: "LONG",
      profile_id: 7,
      requested_capital: 10000,
      inputs_json: JSON.stringify({ InpRiskPerTrade: 25 }),
      evaluation_windows_json: JSON.stringify([["2024-01-01T00:00:00Z", "2025-01-01T00:00:00Z"]]),
      origin_key: ORIGIN_KEY,
    };
    expect(await previewStrategyLibraryReuse(STRATEGY_ID, VERSION_ID, MANIFEST_SHA256, request)).toEqual({
      kind: "ok",
      data: response,
    });
    const requested = requestedUrl();
    // Expected RED today: the current query ignores the new property, so the
    // selector that names the chosen origin is absent and the caller cannot
    // tell a selected origin from an implicit primary one.
    expect(requested.searchParams.get("origin_key")).toBe(ORIGIN_KEY);
    expect(requested.searchParams.get("expected_manifest_sha256")).toBe(MANIFEST_SHA256);
  });

  it("rejects an envelope whose partial flag is not a boolean (control)", async () => {
    mockFetch(200, {
      strategies: [strategyLibraryResponse()],
      unavailable_origins: [],
      partial: "yes",
    });
    // Passes before AND after: the installed array guard already refuses an
    // object body. Kept so a future envelope guard cannot accept a
    // non-boolean `partial`, and explicitly not claimed as a RED.
    expect(await getCatalogue({ includeSources: true })).toEqual({
      kind: "backendError",
      status: 0,
      message: "Invalid response body",
    });
  });
});
