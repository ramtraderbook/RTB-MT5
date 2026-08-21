/** `ApiResult<T>` discriminated union (design "Result type") — every API
 * call returns one of these instead of throwing, so views handle the full
 * taxonomy with an exhaustive `switch`/`kind` check instead of try/catch. */
export type ApiResult<T> =
  | { kind: "ok"; data: T }
  | { kind: "notFound"; detail: string }
  | { kind: "validationError"; fieldErrors: FieldError[] }
  | { kind: "backendError"; status: number; error?: string; message: string };

export interface FieldError {
  field: string;
  message: string;
}

interface DomainErrorBody {
  detail?: unknown;
  error?: string;
}

interface PydanticValidationErrorItem {
  loc: (string | number)[];
  msg: string;
  type: string;
}

/** 5xx messages are CLIENT-SIDE constants, never derived from the
 * server's `detail` — the backend's 5xx `detail` is intentionally
 * generic/diagnostic-free and MUST NOT be parsed for structured
 * information (spec `frontend-api-client`, "5xx detail is never
 * parsed").
 *
 * The 502 wording is deliberately about the upstream data source in
 * general, not about account information specifically: `rtb.api.app`
 * registers THREE distinct generic 502 bodies — `AccountInfoUnavailableError`
 * ("audit account information unavailable"), `HistoryUnavailableError`
 * ("audit history data unavailable") and `MarketDataUnavailableError`
 * ("audit market data unavailable"). Since the client may never read the
 * 5xx `detail`, it cannot tell them apart; naming only one of the three
 * would make the message confidently wrong for the other two. An honest
 * superset is the correct client-side constant.
 *
 * `phase-8-consolidated-audit R2`: the 503 wording follows the same rule
 * for the same reason. It used to read "Audit terminal unavailable", which
 * was true while `rtb.api.app`'s `TerminalNotInstalledError` /
 * `TerminalConnectFailedError` handlers were the only 503 producers. The
 * C4 fix added a second one — `routes/audits.py` raises 503
 * ("audit execution busy") when the process-global MT5 lock cannot be
 * acquired in time — and that request did not fail because the terminal is
 * down, it merely queued behind another audit. Since the client may never
 * read the 5xx `detail`, it cannot tell the two apart, so the constant must
 * be true for BOTH: the audit service cannot serve this request right now,
 * whatever the cause. */
function backendErrorMessage(status: number): string {
  if (status === 503) return "Audit service unavailable";
  if (status === 502) return "Audit data source unavailable";
  return "Backend error";
}

/** Contract guard for a 2xx body, supplied by the calling API module that
 * knows the endpoint's expected response model.
 *
 * `apiFetch` cannot know whether a well-formed JSON body actually matches
 * `T` — TypeScript's `T` is erased at runtime. Without a guard, a 2xx body
 * of the wrong shape (a backend violating its own `response_model`) would
 * be handed to a view as `kind: "ok"`, where a list page's `.map()` or a
 * detail page's field read throws with no localized error state.
 *
 * `phase-8-round2`: the concrete predicates live in `./guards.ts` and check
 * the required FIELDS each response interface declares, not merely
 * object-ness. The previous shape-only guards accepted `{}`, which is what
 * still let a wrong 200 crash a view. This type stays here because it is
 * part of `apiFetch`'s signature; the contract knowledge belongs next to
 * the types it mirrors. */
export type BodyGuard<T> = (value: unknown) => value is T;

async function safeJson(response: Response): Promise<unknown> {
  try {
    return await response.json();
  } catch {
    return undefined;
  }
}

/** Where the backend lives FROM THE BROWSER, defined once.
 *
 * The backend's routers are unprefixed (`/reports`, not `/api/reports`);
 * this prefix exists only so Vite's dev proxy can recognise a backend
 * call and strip it again. `apiFetch` applies it to every request, and
 * `apiHref` applies it to anything the user NAVIGATES to -- a report page
 * is served by the same backend but opened rather than fetched, so it
 * needs the identical prefix by a path that is not `apiFetch`.
 *
 * One constant because two literals drift, and the failure is silent in
 * the worst way: a link that 404s against Vite's own dev server while
 * every fetch beside it works.
 *
 * Not exported: `apiHref` is the whole surface, so a caller cannot
 * concatenate the prefix by hand and reintroduce the second literal. */
const API_PREFIX = "/api";

/** The `/api`-prefixed href for a backend path the user NAVIGATES to. */
export function apiHref(path: string): string {
  return `${API_PREFIX}${path}`;
}

/** Single fetch abstraction every API module routes through — the sole
 * `fetch` caller in this app (spec `frontend-api-client`, "Mockable fetch
 * boundary"). Every call is issued relative to `/api/...`, resolved by
 * the Vite dev-proxy to the backend (`vite.config.ts`); no direct
 * cross-origin fetch is ever made (no CORS exists server-side).
 *
 * `isValidBody` is an OPTIONAL structural guard applied to a 2xx body
 * before it is returned as `ok`; a body that fails it becomes the same
 * `"Invalid response body"` backendError as an unparseable one, so callers
 * always see an error state and never a crash. This function still NEVER
 * throws and still never parses a 5xx `detail`. */
export async function apiFetch<T>(
  path: string,
  init?: RequestInit,
  isValidBody?: BodyGuard<T>,
): Promise<ApiResult<T>> {
  let response: Response;
  try {
    response = await fetch(apiHref(path), init);
  } catch {
    return { kind: "backendError", status: 0, message: "Network error" };
  }

  if (response.status === 404) {
    const body = (await safeJson(response)) as DomainErrorBody | undefined;
    const detail = typeof body?.detail === "string" ? body.detail : "Not found";
    return { kind: "notFound", detail };
  }

  if (response.status === 422) {
    const body = (await safeJson(response)) as { detail?: unknown } | undefined;
    if (typeof body?.detail === "string") {
      return { kind: "validationError", fieldErrors: [{ field: "request", message: body.detail }] };
    }
    const items = Array.isArray(body?.detail) ? body.detail : [];
    // Each item is defensively treated as a *possibly malformed*
    // `PydanticValidationErrorItem` — a `detail[]` item lacking a `loc`
    // array (or any array at all) must fall back to a generic field/message
    // rather than throwing (spec: apiFetch never throws).
    const fieldErrors: FieldError[] = items.map((item): FieldError => {
      const candidate = item as Partial<PydanticValidationErrorItem> | null | undefined;
      const loc = Array.isArray(candidate?.loc) ? candidate.loc : undefined;
      const field = loc && loc.length > 0 ? String(loc[loc.length - 1]) : "unknown";
      const message = typeof candidate?.msg === "string" ? candidate.msg : "Invalid value";
      return { field, message };
    });
    return { kind: "validationError", fieldErrors };
  }

  if (response.status >= 400 && response.status < 500) {
    const body = (await safeJson(response)) as DomainErrorBody | undefined;
    return {
      kind: "backendError",
      status: response.status,
      error: body?.error,
      message: typeof body?.detail === "string" ? body.detail : "Request failed",
    };
  }

  if (response.status >= 500) {
    const body = (await safeJson(response)) as DomainErrorBody | undefined;
    return {
      kind: "backendError",
      status: response.status,
      error: body?.error,
      message: backendErrorMessage(response.status),
    };
  }

  const data = await safeJson(response);
  // A 2xx body that fails to parse (`safeJson` -> `undefined`) or that
  // parses to a legitimate JSON `null` is NOT the same failure as a network
  // rejection — reporting it as `{ status: 0, "Network error" }` would be
  // indistinguishable from a real fetch throw, and letting `null` reach a
  // list page's `.data.length` would crash. Report a distinct, honest
  // backendError instead so callers always see an error state, never a
  // crash.
  if (data === undefined || data === null) {
    return { kind: "backendError", status: 0, message: "Invalid response body" };
  }
  // Defense in depth: a 2xx body that parses but violates the endpoint's
  // CONTRACT (a backend not honouring its own pydantic `response_model`)
  // would otherwise reach a view as `ok` and crash it — a list page calling
  // `.map()` on an object throws, and a detail page reading a field that is
  // `undefined` throws one level further in. `phase-8-consolidated-audit R2`:
  // such a throw IS caught, by `AppErrorBoundary` (mounted in `main.tsx`
  // above `BrowserRouter`), but that boundary is a last resort which unmounts
  // the entire view tree and leaves reloading the page as the only way back.
  // Validating the body here, at the fetch boundary, keeps a bad response a
  // LOCALIZED, recoverable error state in the one view that asked for it.
  // The guard is optional, so a caller that genuinely accepts any JSON
  // keeps today's behaviour; a caller that supplies one gets narrowing
  // instead of the `as T` assertion below.
  if (isValidBody !== undefined) {
    if (!isValidBody(data)) {
      return { kind: "backendError", status: 0, message: "Invalid response body" };
    }
    return { kind: "ok", data };
  }
  return { kind: "ok", data: data as T };
}
