import { apiFetch, type ApiResult } from "./client";

/** The isolated results viewer's source-specific identity.
 *
 * That application is READ-ONLY by construction: it answers with the source
 * it was started against and the paths it was confined to, which is the
 * whole point of the viewer. Its handler is its own (`rtb.api.results_viewer`)
 * and the normal API never produces this body. */
export interface ReadOnlyResultsSource {
  mode: "read_only";
  source_id: string;
  campaign_id: string | null;
  database_path: string;
  reports_root: string;
  schema_version: number;
}

/** The normal API's own mode: no source, no paths, no database.
 *
 * EXACTLY one key, and the runtime guard enforces that rather than trusting
 * it: a body that carries `mode: "operator"` plus any viewer or path field is
 * not this member, and is refused as an invalid response instead of being
 * accepted with the extra fields silently dropped. */
export interface OperatorResultsSource {
  mode: "operator";
}

/** Which application this backend is, as a DISCRIMINATED union.
 *
 * `mode` is the discriminant: an unknown mode is neither member and is
 * refused by the guard rather than guessed at, so the shell never renders
 * the wrong application over a body it did not understand.
 *
 * The two members do not overlap, and the viewer's side is enforced by the
 * compiler: `ResultsViewerPage` and every source prop inside it take
 * `ReadOnlyResultsSource`, so mounting that page with operator mode does not
 * type-check. What remains runtime's job is only the boundary itself -- the
 * `mode === "read_only"` branch in `App` plus the guard that decides whether
 * an HTTP body is a member at all. */
export type ResultsSource = ReadOnlyResultsSource | OperatorResultsSource;

/** The declared key sets, one per member. Each member is EXACT, not a
 * minimum: an extra key means the body is not the response this contract
 * defines, and accepting it would turn "the operator member discloses no
 * path" and "the viewer member carries no operator field" into properties of
 * whichever backend happens to be running rather than of the client. */
const OPERATOR_RESULTS_SOURCE_KEYS: readonly string[] = ["mode"];
const READ_ONLY_RESULTS_SOURCE_KEYS: readonly string[] = [
  "mode",
  "source_id",
  "campaign_id",
  "database_path",
  "reports_root",
  "schema_version",
];

function isRecord(value: unknown): value is Record<string, unknown> {
  return value !== null && typeof value === "object" && !Array.isArray(value);
}

function hasExactKeys(item: Record<string, unknown>, keys: readonly string[]): boolean {
  return Object.keys(item).length === keys.length && keys.every((key) => Object.hasOwn(item, key));
}

/** Operator mode is the single-key member, by COUNT as well as by value: a
 * response that also carries `database_path`, `source_id` or any other field
 * is not the body this contract defines. */
function isOperatorResultsSource(item: Record<string, unknown>): boolean {
  return item.mode === "operator" && hasExactKeys(item, OPERATOR_RESULTS_SOURCE_KEYS);
}

/** The viewer's six declared keys and no others. The per-field checks below
 * say what each value must BE; `hasExactKeys` says which fields may exist at
 * all, so a seventh key cannot ride along unvalidated. */
function isReadOnlyResultsSource(item: Record<string, unknown>): boolean {
  return item.mode === "read_only" && hasExactKeys(item, READ_ONLY_RESULTS_SOURCE_KEYS) &&
    typeof item.source_id === "string" &&
    (item.campaign_id === null || typeof item.campaign_id === "string") &&
    typeof item.database_path === "string" && typeof item.reports_root === "string" &&
    Number.isInteger(item.schema_version);
}

function isResultsSource(value: unknown): value is ResultsSource {
  if (!isRecord(value)) return false;
  if (isOperatorResultsSource(value)) return true;
  return isReadOnlyResultsSource(value);
}

/** Which application the backend is. The paired backend answers
 * `200 {"mode":"operator"}`; the isolated viewer answers
 * `200 {"mode":"read_only", ...}`.
 *
 * A 404 is NOT the current contract and is deliberately still surfaced as
 * `notFound`, so `App` can keep resolving it to the normal shell for a
 * backend started before this route existed. Malformed bodies, unknown
 * modes, either member carrying an undeclared field, network failures and
 * 5xx stay explicit `backendError`s: only an exact, recognized body picks an
 * application. */
export function getResultsSource(): Promise<ApiResult<ResultsSource>> {
  return apiFetch("/results-source", undefined, isResultsSource);
}
