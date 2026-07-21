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
 * parsed"). */
function backendErrorMessage(status: number): string {
  if (status === 503) return "Audit terminal unavailable";
  if (status === 502) return "Audit account information unavailable";
  return "Backend error";
}

async function safeJson(response: Response): Promise<unknown> {
  try {
    return await response.json();
  } catch {
    return undefined;
  }
}

/** Single fetch abstraction every API module routes through — the sole
 * `fetch` caller in this app (spec `frontend-api-client`, "Mockable fetch
 * boundary"). Every call is issued relative to `/api/...`, resolved by
 * the Vite dev-proxy to the backend (`vite.config.ts`); no direct
 * cross-origin fetch is ever made (no CORS exists server-side). */
export async function apiFetch<T>(path: string, init?: RequestInit): Promise<ApiResult<T>> {
  let response: Response;
  try {
    response = await fetch(`/api${path}`, init);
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
  return { kind: "ok", data: data as T };
}
