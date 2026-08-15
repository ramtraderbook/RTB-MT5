import { useRef, useState, type FormEvent } from "react";
import { advanceResearchRequest, createResearchRequest, type ExecutionMode, type ResearchRequestProjection } from "../api/researchRequests";
import { ErrorMessage } from "../components/ErrorMessage";
import type { ApiResult } from "../api/client";

const key = (scope: string) => `ui:${scope}:${crypto.randomUUID?.() ?? Math.random().toString(36).slice(2)}`;
const label = (stage: string) => { const value = stage.toLowerCase().replaceAll("_", " "); return value[0].toUpperCase() + value.slice(1); };

export function ResearchRequestsPage() {
  const [campaign, setCampaign] = useState(""); const [instruction, setInstruction] = useState("");
  const [mode, setMode] = useState<ExecutionMode>("STAGED");
  const [result, setResult] = useState<ApiResult<ResearchRequestProjection> | null>(null);
  const [busy, setBusy] = useState(false); const lock = useRef(false); const keys = useRef(new Map<string, string>());
  const stableKey = (intent: string) => { let value = keys.current.get(intent); if (!value) {
    const scope = intent.startsWith("advance:") ? `advance:${intent.slice(8, 108)}` : "create";
    value = key(scope); keys.current.set(intent, value);
  } return value; };

  async function submit(event: FormEvent) {
    event.preventDefault(); if (lock.current) return; lock.current = true; setBusy(true); setResult(null);
    const intent = JSON.stringify({ campaign, instruction, mode });
    const response = await createResearchRequest(campaign, {
      instruction, execution_mode: mode, idempotency_key: stableKey(intent),
    });
    setResult(response); setBusy(false); lock.current = false;
  }
  async function resume() {
    if (lock.current || result?.kind !== "ok") return; lock.current = true; setBusy(true);
    const requestId = result.data.request_id;
    setResult(await advanceResearchRequest(requestId, stableKey(`advance:${requestId}`)));
    setBusy(false); lock.current = false;
  }
  const projection = result?.kind === "ok" ? result.data : null;
  const canResume = projection?.execution_mode === "STAGED" && projection.stage === "REQUEST_VALIDATED" && projection.ambiguities.length === 0;
  return <div className="page-stack">
    <header><p className="eyebrow">Ideas</p><h2>Natural-language research request</h2><p>Describe the intent; the backend validates and persists every checkpoint.</p></header>
    <form className="form-grid" onSubmit={submit} aria-busy={busy}>
      <label>Campaign ID<input required value={campaign} onChange={(e) => setCampaign(e.target.value)} /></label>
      <label>Execution mode<select value={mode} onChange={(e) => setMode(e.target.value as ExecutionMode)}><option>AUTOMATIC</option><option>STAGED</option></select></label>
      <label className="wide">Instructions<textarea required value={instruction} onChange={(e) => setInstruction(e.target.value)} /></label>
      <button disabled={busy} aria-busy={busy}>{busy ? "Creating request…" : "Create research request"}</button>
    </form>
    {result && result.kind !== "ok" && <ErrorMessage result={result} />}
    {projection && <article className="evidence-card" aria-live="polite"><h3>Request {projection.request_id}</h3>
      <p className="status-badge">{label(projection.stage)}</p><p><strong>Current state:</strong> {label(projection.stage)}</p>
      <p><strong>Next action:</strong> {canResume ? "Resume the validated checkpoint." : projection.stage === "READY_FOR_AUTHORING" ? "Ready for authoring." : "Resolve blockers and submit a clarified request."}</p>
      {projection.ambiguities.length > 0 && <section><h4>Blockers</h4><ul>{projection.ambiguities.map((x) => <li key={x}>{x}</li>)}</ul></section>}
      <details><summary>Technical evidence</summary>
        <p>Instruction SHA-256: <code>{projection.instruction_sha256}</code></p>
        <p>Action ID: <code>{projection.action_id}</code> · {projection.action}</p>
        {projection.job_id !== null && <p>Operator job: <code>{projection.job_id}</code></p>}
      </details>
      {canResume && <button onClick={resume} disabled={busy} aria-busy={busy}>{busy ? "Resuming checkpoint…" : "Resume next checkpoint"}</button>}
    </article>}
  </div>;
}
