import { useState, type FormEvent } from "react";
import { listResearchRequests, type ResearchRequestProjection } from "../api/researchRequests";
import type { ApiResult } from "../api/client";
import { EmptyState } from "../components/EmptyState";
import { ErrorMessage } from "../components/ErrorMessage";

const label = (value: string) => {
  const words = value.toLowerCase().replaceAll("_", " ");
  return words[0].toUpperCase() + words.slice(1);
};

type RequestError = Exclude<ApiResult<ResearchRequestProjection[]>, { kind: "ok" }>;

export function ResearchRequestsPage() {
  const [campaignId, setCampaignId] = useState("");
  const [requests, setRequests] = useState<ResearchRequestProjection[] | null>(null);
  const [error, setError] = useState<RequestError | null>(null);
  const [busy, setBusy] = useState(false);

  async function load(event: FormEvent) {
    event.preventDefault();
    if (busy) return;
    setBusy(true);
    setError(null);
    const result = await listResearchRequests(campaignId);
    if (result.kind === "ok") setRequests(result.data);
    else setError(result);
    setBusy(false);
  }

  return (
    <div className="page-stack">
      <header>
        <p className="eyebrow">Monitoring</p>
        <h2>Research request monitoring</h2>
        <p>
          Create and advance research requests with your terminal/TUI LLM through research MCP.
          This browser reads persisted checkpoints and never authors or continues a request.
        </p>
      </header>

      <form className="monitor-toolbar" onSubmit={load} aria-busy={busy}>
        <label>
          Campaign ID
          <input
            required
            value={campaignId}
            onChange={(event) => setCampaignId(event.target.value)}
            autoComplete="off"
          />
        </label>
        <button disabled={busy} aria-busy={busy}>
          {busy
            ? "Loading persisted requests…"
            : requests === null
              ? "Load persisted requests"
              : "Refresh persisted requests"}
        </button>
      </form>

      {error && <ErrorMessage result={error} />}
      {requests !== null && (
        <section className="request-monitor" aria-live="polite" aria-label="Persisted research requests">
          {requests.length === 0
            ? <EmptyState message="No persisted research requests for this campaign." />
            : requests.map((request) => <RequestProjection key={request.request_id} request={request} />)}
        </section>
      )}
    </div>
  );
}

function RequestProjection({ request }: { request: ResearchRequestProjection }) {
  return (
    <article className="evidence-card">
      <div className="request-card-heading">
        <div>
          <p className="eyebrow">{label(request.execution_mode)}</p>
          <h3>Request {request.request_id}</h3>
        </div>
        <span className="status-badge">{label(request.stage)}</span>
      </div>

      <dl className="request-summary">
        <div><dt>Mode</dt><dd>{label(request.execution_mode)}</dd></div>
        <div><dt>Stage</dt><dd>{label(request.stage)}</dd></div>
        <div><dt>Outcome</dt><dd>{label(request.outcome)}</dd></div>
        <div><dt>Latest action</dt><dd>{label(request.action)}</dd></div>
      </dl>

      <section>
        <h4>Ambiguities</h4>
        {request.ambiguities.length === 0
          ? <p>None recorded.</p>
          : <ul>{request.ambiguities.map((ambiguity) => <li key={ambiguity}>{ambiguity}</li>)}</ul>}
      </section>
      <section>
        <h4>Assumptions</h4>
        {request.assumptions.length === 0
          ? <p>None recorded.</p>
          : <ul>{request.assumptions.map((assumption) => <li key={assumption}>{assumption}</li>)}</ul>}
      </section>

      <details>
        <summary>Evidence and lineage</summary>
        <p>Campaign ID: <code>{request.campaign_id}</code></p>
        <p>Design ID: <code>{request.design_id ?? "Not attributed"}</code></p>
        <p>Candidate ID: <code>{request.candidate_id ?? "Not attributed"}</code></p>
        <p>Instruction SHA-256: <code className="digest">{request.instruction_sha256}</code></p>
        <p>Action ID: <code>{request.action_id}</code> · {request.action}</p>
        {request.job_id !== null && <p>Operator job: <code>{request.job_id}</code></p>}
      </details>
    </article>
  );
}
