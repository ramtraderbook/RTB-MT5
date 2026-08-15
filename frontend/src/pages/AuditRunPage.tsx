import { useRef, useState, type FormEvent } from "react";
import { useSearchParams } from "react-router-dom";
import { runAudit } from "../api/audits";
import type { ApiResult } from "../api/client";
import type { AuditResultResponse } from "../api/types";
import { ErrorMessage } from "../components/ErrorMessage";
import { KeyValueTable } from "../components/KeyValueTable";

/** Audit-trigger form: submits `terminal_id`, `candidate_id` (NUMERIC row
 * id), `window_start_utc`, `window_end_utc` to `POST /audits/run`.
 * Client-side validation is limited to required-field presence and
 * `candidate_id` numeric well-formedness — window bound and terminal-mode
 * validation is the server's job alone (spec `frontend-shell`, "Audit-
 * trigger form invokes the validated endpoint only"). Any 200 response,
 * including a `BLOCKED` verdict, renders as a normal result, never an
 * error banner. */
export function AuditRunPage() {
  const [searchParams] = useSearchParams();
  const queryCandidateId = searchParams.get("candidate_id") ?? "";

  const [terminalId, setTerminalId] = useState("");
  const [candidateId, setCandidateId] = useState(queryCandidateId);
  const [windowStart, setWindowStart] = useState("");
  const [windowEnd, setWindowEnd] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const submittingRef = useRef(false);
  // `phase-8-round2 R2`: the result is stored TOGETHER with the candidate
  // the URL identified when it was requested, because clearing `result` on
  // navigation is not enough on its own — a POST already in flight resolves
  // AFTER the reset and used to re-display candidate 1's verdict under a
  // form now pre-filled with candidate 2 (measured: navigate mid-submit,
  // then resolve, and "Verdict: OK" reappeared under `?candidate_id=2`),
  // which is the exact mis-attribution the reset exists to remove.
  const [result, setResult] = useState<{
    requestedFor: string;
    submittedCandidateId: number;
    payload: Parameters<typeof runAudit>[0];
    value: ApiResult<AuditResultResponse>;
  } | null>(null);
  const [clientValidationError, setClientValidationError] = useState<string | null>(null);

  // `phase-8-round2`: `useState(queryCandidateId)` is an INITIALIZER — it
  // runs once per mount. React Router keeps this component mounted when only
  // the query string changes, so navigating from `?candidate_id=1` to
  // `?candidate_id=2` used to leave the field holding 1, and submitting then
  // PERSISTED a write-once audit against the previous candidate.
  //
  // The chosen behavior: the URL owns the candidate's identity, so a CHANGE
  // in `?candidate_id=` wins over whatever is in the field. This is not a
  // "controlled by the URL" input — the operator may still type over the
  // pre-fill, and that edit survives every re-render (including ones caused
  // by unrelated query params) because the reset fires only when the param
  // VALUE itself changes. The alternative (never overriding a dirty field)
  // was rejected: it keeps the exact silent mis-target this fix exists to
  // remove, and an audit is write-once, so a wrong submit is unrecoverable.
  //
  // The in-render reset is React's documented "adjusting state when a prop
  // changes" pattern; done in an effect it would render one frame showing
  // the previous candidate under the new URL.
  const [syncedQueryCandidateId, setSyncedQueryCandidateId] = useState(queryCandidateId);
  if (syncedQueryCandidateId !== queryCandidateId) {
    setSyncedQueryCandidateId(queryCandidateId);
    setCandidateId(queryCandidateId);
    // A result and a validation message belong to the candidate that was
    // targeted when they were produced. Leaving them on screen under a new
    // `?candidate_id=` would attribute one candidate's verdict to another.
    setResult(null);
    setClientValidationError(null);
  }

  async function submitAudit(
    payload: Parameters<typeof runAudit>[0],
    requestedFor: string,
  ) {
    if (submittingRef.current) return;
    setResult(null);
    submittingRef.current = true;
    setSubmitting(true);
    try {
      const response = await runAudit(payload);
      setResult({
        requestedFor,
        submittedCandidateId: payload.candidate_id,
        payload,
        value: response,
      });
    } finally {
      submittingRef.current = false;
      setSubmitting(false);
    }
  }

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (submittingRef.current) return;
    setClientValidationError(null);
    setResult(null);

    if (!terminalId || !candidateId || !windowStart || !windowEnd) {
      setClientValidationError("All fields are required.");
      return;
    }

    // A non-numeric `candidate_id` (e.g. a malformed `?candidate_id=` query
    // pre-fill) serializes to JSON `null` (`Number("abc")` is `NaN`, and
    // `JSON.stringify` turns `NaN` into `null`) — caught here so the user
    // gets a clear client-side message instead of a confusing server 422
    // against a visually-non-empty field.
    const numericCandidateId = Number(candidateId);
    if (!Number.isFinite(numericCandidateId)) {
      setClientValidationError("Candidate ID must be a valid number.");
      return;
    }

    // Captured BEFORE the await: this is the candidate the URL identified
    // at the moment of submission, and the response is tagged with it so a
    // later render can never show it under a different one.
    const requestedFor = queryCandidateId;
    await submitAudit(
      {
        terminal_id: terminalId,
        candidate_id: numericCandidateId,
        window_start_utc: windowStart,
        window_end_utc: windowEnd,
      },
      requestedFor,
    );
  }

  // The staleness guard itself, declarative rather than a cancellation
  // flag: a stored response is rendered ONLY while the URL still targets
  // the candidate it was requested for. A response that lands after the
  // operator navigated away is simply never displayed (and the in-render
  // reset above discards it outright on the next `?candidate_id=` change,
  // so it can never resurface by navigating back). Display-only — the
  // PERSISTED audit always targeted the candidate it was submitted for.
  const displayedResult =
    result !== null && result.requestedFor === queryCandidateId ? result.value : null;

  return (
    <div>
      <h2>Run audit</h2>
      <form className="form-grid" onSubmit={handleSubmit}>
        <label>
          Terminal ID
          <input value={terminalId} onChange={(event) => setTerminalId(event.target.value)} />
        </label>
        <label>
          Candidate ID
          <input
            type="number"
            value={candidateId}
            onChange={(event) => setCandidateId(event.target.value)}
          />
        </label>
        <label>
          Window start (UTC)
          <input value={windowStart} onChange={(event) => setWindowStart(event.target.value)} />
        </label>
        <label>
          Window end (UTC)
          <input value={windowEnd} onChange={(event) => setWindowEnd(event.target.value)} />
        </label>
        <button type="submit" disabled={submitting} aria-busy={submitting}>
          {submitting ? "Running audit…" : "Run audit"}
        </button>
      </form>

      {clientValidationError !== null && <p role="alert">{clientValidationError}</p>}

      {displayedResult !== null && displayedResult.kind === "ok" && (
        <section>
          <h3>Result</h3>
          <p>Candidate: {result?.submittedCandidateId}</p>
          <p>Verdict: {displayedResult.data.verdict}</p>
          {displayedResult.data.blocked_reason !== null && (
            <p>Blocked reason: {displayedResult.data.blocked_reason}</p>
          )}
          <KeyValueTable data={displayedResult.data} />
        </section>
      )}
      {displayedResult !== null && displayedResult.kind !== "ok" && (
        <ErrorMessage
          result={displayedResult}
          onRetry={result === null ? undefined : () => {
            void submitAudit(result.payload, result.requestedFor);
          }}
        />
      )}
    </div>
  );
}
