import { useState, type FormEvent } from "react";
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
  const initialCandidateId = searchParams.get("candidate_id") ?? "";

  const [terminalId, setTerminalId] = useState("");
  const [candidateId, setCandidateId] = useState(initialCandidateId);
  const [windowStart, setWindowStart] = useState("");
  const [windowEnd, setWindowEnd] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [result, setResult] = useState<ApiResult<AuditResultResponse> | null>(null);
  const [clientValidationError, setClientValidationError] = useState<string | null>(null);

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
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

    setSubmitting(true);
    const response = await runAudit({
      terminal_id: terminalId,
      candidate_id: numericCandidateId,
      window_start_utc: windowStart,
      window_end_utc: windowEnd,
    });
    setSubmitting(false);
    setResult(response);
  }

  return (
    <div>
      <h2>Run audit</h2>
      <form onSubmit={handleSubmit}>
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
        <button type="submit" disabled={submitting}>
          Run audit
        </button>
      </form>

      {clientValidationError !== null && <p role="alert">{clientValidationError}</p>}

      {result !== null && result.kind === "ok" && (
        <section>
          <h3>Result</h3>
          <p>Verdict: {result.data.verdict}</p>
          {result.data.blocked_reason !== null && (
            <p>Blocked reason: {result.data.blocked_reason}</p>
          )}
          <KeyValueTable data={result.data} />
        </section>
      )}
      {result !== null && result.kind !== "ok" && <ErrorMessage result={result} />}
    </div>
  );
}
