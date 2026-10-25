import { useState, type FormEvent, type ReactNode } from "react";
import { Link } from "react-router-dom";
import { listResearchRequests, type ResearchRequestProjection } from "../api/researchRequests";
import type { ApiResult } from "../api/client";
import { EmptyState } from "../components/EmptyState";
import { ErrorMessage } from "../components/ErrorMessage";
import { Loading } from "../components/Loading";
import "../styles/research-requests.css";

const label = (value: string) => {
  if (!value) return "Not recorded";
  const words = value.toLowerCase().replaceAll("_", " ");
  return words[0].toUpperCase() + words.slice(1);
};

type RequestError = Exclude<ApiResult<ResearchRequestProjection[]>, { kind: "ok" }>;

/** Stage counts in first-seen order: a projection of the loaded array, never a new read. */
function stageDistribution(requests: ResearchRequestProjection[]) {
  const counts = new Map<string, number>();
  for (const request of requests) counts.set(request.stage, (counts.get(request.stage) ?? 0) + 1);
  return [...counts].map(([stage, count]) => `${label(stage)} ${count}`).join(" · ");
}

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
    <div className="page-stack research-requests">
      <header className="requests-heading">
        <p className="eyebrow">Monitoring</p>
        <h2>Research request monitoring</h2>
        <p className="requests-intro">
          Create and advance research requests with your terminal/TUI LLM through research MCP.
          This browser reads persisted checkpoints and never authors or continues a request.
        </p>
      </header>

      <form className="monitor-toolbar requests-toolbar" onSubmit={load} aria-busy={busy}>
        <label>
          Campaign ID
          <input
            required
            value={campaignId}
            onChange={(event) => setCampaignId(event.target.value)}
            autoComplete="off"
            spellCheck={false}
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

      {/* The page's own refresh button is the retry, so the typed campaign must survive. */}
      {error && <ErrorMessage result={error} offerReload={false} className="requests-alert" />}
      <section className="requests-results" aria-live="polite" aria-label="Persisted research requests">
        {busy && <Loading />}
        {requests !== null && (requests.length === 0
          ? <EmptyState message="No persisted research requests for this campaign." className="requests-empty" announce />
          : <>
            <div className="requests-inventory">
              <h3>Persisted requests <span>{requests.length}</span></h3>
              <p>{stageDistribution(requests)}</p>
            </div>
            <div className="requests-list">
              {requests.map((request) => <RequestProjection key={request.request_id} request={request} />)}
            </div>
          </>)}
      </section>
    </div>
  );
}

function Absent() {
  return <span className="requests-absent">Not attributed</span>;
}

function IdentityLink({ id, to }: { id: string | null; to: (id: string) => string }) {
  return id === null ? <Absent /> : <Link to={to(id)}><code>{id}</code></Link>;
}

function Notes({ title, items, open = false }: { title: string; items: string[]; open?: boolean }) {
  if (items.length === 0) return <p className="requests-none">{title}: none recorded.</p>;
  return (
    <details className={`requests-notes requests-notes-${title.toLowerCase()}`} open={open}>
      <summary>{title} ({items.length})</summary>
      {/* Items may repeat verbatim, so position is the stable identity. */}
      <ul>{items.map((item, index) => <li key={index}>{item}</li>)}</ul>
    </details>
  );
}

function Lineage({ children }: { children: ReactNode }) {
  return <p className="requests-lineage-row">{children}</p>;
}

function RequestProjection({ request }: { request: ResearchRequestProjection }) {
  return (
    <article className="evidence-card requests-card">
      <header className="requests-card-heading">
        <div>
          <p className="requests-mode">{label(request.execution_mode)}</p>
          <h3>Request {request.request_id}</h3>
        </div>
        <span className="status-badge requests-stage" data-stage={request.stage}>{label(request.stage)}</span>
      </header>
      <p className="requests-outcome">Outcome <strong>{label(request.outcome)}</strong></p>

      <div className="requests-lineage" aria-label={`Lineage of request ${request.request_id}`} role="group">
        <Lineage>Campaign ID: <Link to={`/campaigns/${encodeURIComponent(request.campaign_id)}`}><code>{request.campaign_id}</code></Link></Lineage>
        <Lineage>Design ID: <IdentityLink id={request.design_id} to={(id) => `/designs/${encodeURIComponent(id)}`} /></Lineage>
        <Lineage>Candidate ID: <IdentityLink id={request.candidate_id} to={(id) => `/candidates/${encodeURIComponent(id)}`} /></Lineage>
        {request.job_id !== null && <Lineage>Operator job: <Link to="/operator-jobs"><code>{request.job_id}</code></Link></Lineage>}
        <Lineage>Action ID: <code>{request.action_id}</code> · <span title={request.action}>{label(request.action)}</span></Lineage>
        <Lineage>Instruction SHA-256: <code className="digest">{request.instruction_sha256}</code></Lineage>
      </div>

      <div className="requests-detail">
        <Notes title="Ambiguities" items={request.ambiguities} open />
        <Notes title="Assumptions" items={request.assumptions} />
      </div>
    </article>
  );
}
