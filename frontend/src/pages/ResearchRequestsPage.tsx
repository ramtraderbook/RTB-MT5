import { useRef, useState, type FormEvent } from "react";
import { advanceResearchRequest, createResearchRequest, type ExecutionMode, type ResearchRequestProjection } from "../api/researchRequests";
import { ErrorMessage } from "../components/ErrorMessage";
import type { ApiResult } from "../api/client";

const lines = (value: string) => value.split("\n").map((x) => x.trim()).filter(Boolean);
const key = (scope: string) => `ui:${scope}:${crypto.randomUUID?.() ?? Math.random().toString(36).slice(2)}`;
const label = (stage: string) => { const value = stage.toLowerCase().replaceAll("_", " "); return value[0].toUpperCase() + value.slice(1); };

export function ResearchRequestsPage() {
  const [campaign, setCampaign] = useState(""); const [instruction, setInstruction] = useState("");
  const [logic, setLogic] = useState(""); const [mode, setMode] = useState<ExecutionMode>("STAGED");
  const [symbol, setSymbol] = useState("EURUSD"); const [timeframe, setTimeframe] = useState("H1");
  const [direction, setDirection] = useState<"long" | "short" | "both">("long");
  const [capital, setCapital] = useState(10000); const [fixedLot, setFixedLot] = useState(0.1);
  const [evaluateOn, setEvaluateOn] = useState<"closed_bar" | "tick">("closed_bar");
  const [maxPositions, setMaxPositions] = useState(1);
  const [ambiguities, setAmbiguities] = useState(""); const [result, setResult] = useState<ApiResult<ResearchRequestProjection> | null>(null);
  const [busy, setBusy] = useState(false); const lock = useRef(false); const keys = useRef(new Map<string, string>());
  const stableKey = (intent: string) => { let value = keys.current.get(intent); if (!value) {
    const scope = intent.startsWith("advance:") ? `advance:${intent.slice(8, 108)}` : "create";
    value = key(scope); keys.current.set(intent, value);
  } return value; };

  async function submit(event: FormEvent) {
    event.preventDefault(); if (lock.current) return; lock.current = true; setBusy(true); setResult(null);
    const intent = JSON.stringify({ campaign, instruction, mode, symbol, timeframe, direction, capital, fixedLot, evaluateOn, maxPositions, logic, ambiguities: lines(ambiguities) });
    const response = await createResearchRequest(campaign, {
      instruction, execution_mode: mode,
      normalized_request: { symbol, timeframe, directions: direction === "both" ? ["long", "short"] : [direction], reference_capital: capital,
        position_sizing: { mode: "fixed_lot", fixed_lot: fixedLot }, execution: { evaluate_on: evaluateOn, max_positions: maxPositions }, logic },
      assumptions: [], ambiguities: lines(ambiguities), idempotency_key: stableKey(intent),
    });
    setResult(response); if (response.kind === "ok") setAmbiguities(""); setBusy(false); lock.current = false;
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
      <label>Symbol<input required value={symbol} onChange={(e) => setSymbol(e.target.value)} /></label>
      <label>Timeframe<input required value={timeframe} onChange={(e) => setTimeframe(e.target.value)} /></label>
      <label>Direction<select value={direction} onChange={(e) => setDirection(e.target.value as typeof direction)}><option value="long">Long</option><option value="short">Short</option><option value="both">Long and short</option></select></label>
      <label>Reference capital<input type="number" min="0.01" step="0.01" required value={capital} onChange={(e) => setCapital(e.target.valueAsNumber)} /></label>
      <label>Fixed lot<input type="number" min="0.01" step="0.01" required value={fixedLot} onChange={(e) => setFixedLot(e.target.valueAsNumber)} /></label>
      <label>Evaluate on<select value={evaluateOn} onChange={(e) => setEvaluateOn(e.target.value as typeof evaluateOn)}><option value="closed_bar">Closed bar</option><option value="tick">Tick</option></select></label>
      <label>Maximum positions<input type="number" min="1" step="1" required value={maxPositions} onChange={(e) => setMaxPositions(e.target.valueAsNumber)} /></label>
      <label className="wide">Instructions<textarea required value={instruction} onChange={(e) => setInstruction(e.target.value)} /></label>
      <label className="wide">Strategy logic<textarea required value={logic} onChange={(e) => setLogic(e.target.value)} /></label>
      <label className="wide">Known ambiguities<textarea value={ambiguities} onChange={(e) => setAmbiguities(e.target.value)} /></label>
      <button disabled={busy} aria-busy={busy}>{busy ? "Creating request…" : "Create research request"}</button>
    </form>
    {result && result.kind !== "ok" && <ErrorMessage result={result} />}
    {projection && <article className="evidence-card" aria-live="polite"><h3>Request {projection.request_id}</h3>
      <p className="status-badge">{label(projection.stage)}</p><p><strong>Current state:</strong> {label(projection.stage)}</p>
      <p><strong>Next action:</strong> {canResume ? "Resume the validated checkpoint." : projection.stage === "READY_FOR_AUTHORING" ? "Ready for authoring." : "Resolve blockers and submit a clarified request."}</p>
      {projection.ambiguities.length > 0 && <section><h4>Blockers</h4><ul>{projection.ambiguities.map((x) => <li key={x}>{x}</li>)}</ul></section>}
      <details><summary>Technical evidence</summary><p>Instruction SHA-256: <code>{projection.instruction_sha256}</code></p><p>Job: {projection.job_id} · {projection.action}</p></details>
      {canResume && <button onClick={resume} disabled={busy} aria-busy={busy}>{busy ? "Resuming checkpoint…" : "Resume next checkpoint"}</button>}
    </article>}
  </div>;
}
