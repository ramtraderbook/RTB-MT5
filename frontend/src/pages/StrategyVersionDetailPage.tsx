import { useEffect, useRef, useState, type FormEvent } from "react";
import { Link, useParams, useSearchParams } from "react-router-dom";
import { previewStrategyLibraryReuse } from "../api/strategyLibrary";
import type { ApiResult } from "../api/client";
import type { FinalResultReportItem, StrategyLibraryEvaluationLinkResponse, StrategyLibraryReusePreviewRequested, StrategyLibraryReusePreviewRequest, StrategyLibraryReusePreviewResponse } from "../api/types";
import { useFinalResultsReport, useStrategyLibraryVersion } from "../api/hooks";
import { ErrorMessage } from "../components/ErrorMessage";
import { Loading } from "../components/Loading";

const DEFAULT_INPUTS = "{}";
const WINDOWS_FORMAT_PLACEHOLDER = '[["<start_utc>","<end_utc>"]]';

type PreviewState = {
  selectionKey: string;
  submissionNonce: number;
  formSnapshot: string;
  requestSnapshot: string;
  expectedRequested: StrategyLibraryReusePreviewRequested;
  loading: boolean;
  result: ApiResult<StrategyLibraryReusePreviewResponse> | null;
};

export function StrategyVersionDetailPage() {
  const { strategyId = "", versionId = "" } = useParams<{ strategyId: string; versionId: string }>();
  // ONLY a missing selector means primary. An empty or malformed value is still
  // forwarded, so the backend refuses it: falling back to primary here would
  // render one origin's version under another origin's identity.
  const [searchParams] = useSearchParams();
  const originKey = searchParams.get("origin_key");
  const external = originKey !== null;
  // The origin is part of the request IDENTITY: switching it is a new read and
  // invalidates any preview captured under the previous selector.
  const routeIdentity = JSON.stringify([strategyId, versionId, originKey]);
  const [refreshKey, setRefreshKey] = useState(0);
  const state = useStrategyLibraryVersion(strategyId, versionId, originKey, refreshKey);
  const refresh = <button type="button" disabled={state.loading}
    onClick={() => setRefreshKey((previous) => previous + 1)}>Refresh version</button>;
  const outcomes = useFinalResultsReport({ limit: 100, offset: 0 });
  const requestGuard = useRef({ routeIdentity, generation: 0 });
  if (requestGuard.current.routeIdentity !== routeIdentity) {
    requestGuard.current = { routeIdentity, generation: requestGuard.current.generation + 1 };
  }
  const currentSelectionKeyRef = useRef<string | null>(null);
  const previewNonce = useRef(0);
  const previewFormRef = useRef<HTMLFormElement | null>(null);
  const [symbol, setSymbol] = useState("");
  const [timeframe, setTimeframe] = useState("");
  const [direction, setDirection] = useState("LONG");
  const [profileId, setProfileId] = useState("");
  const [capital, setCapital] = useState("");
  const [inputsJson, setInputsJson] = useState(DEFAULT_INPUTS);
  const [windowsJson, setWindowsJson] = useState("");
  const [previewState, setPreviewState] = useState<PreviewState | null>(null);
  const [formError, setFormError] = useState<string | null>(null);
  const [copyState, setCopyState] = useState<{ selectionKey: string; submissionNonce: number; message: string } | null>(null);

  const selectionKey = !state.loading && state.kind === "ok"
    ? JSON.stringify([strategyId, versionId, state.data.version.manifest_sha256])
    : null;
  currentSelectionKeyRef.current = selectionKey;
  useEffect(() => {
    previewNonce.current += 1;
    setPreviewState(null);
    setCopyState(null);
    setFormError(null);
    // Refresh can change qualification without changing the immutable manifest.
    // A previously prepared preview must not survive that evidence refresh.
  }, [routeIdentity, state.loading]);
  const visiblePreview = selectionKey !== null && previewState?.selectionKey === selectionKey &&
    previewState.submissionNonce === previewNonce.current &&
    previewState.formSnapshot === readFormSnapshot(previewFormRef.current)
    ? previewState
    : null;
  const preview = visiblePreview?.loading === false ? visiblePreview.result : null;
  const previewLoading = visiblePreview?.loading === true;
  const visibleCopyState = copyState?.selectionKey === selectionKey &&
    copyState.submissionNonce === visiblePreview?.submissionNonce ? copyState.message : null;

  if (state.loading) return <><Loading />{refresh}</>;
  if (state.kind !== "ok") return <><ErrorMessage result={state} />{refresh}</>;
  const { strategy, version, evidence, evaluation_links: evaluations } = state.data;

  function invalidatePreview(setter: (value: string) => void, value: string) {
    previewNonce.current += 1;
    requestGuard.current.generation += 1;
    setPreviewState(null);
    setCopyState(null);
    setFormError(null);
    setter(value);
  }

  async function runPreview(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setFormError(null);
    if (external) return;
    if (selectionKey === null) return;
    const selectedKey = selectionKey;
    const expectedRouteIdentity = routeIdentity;
    const formSnapshot = readFormSnapshot(event.currentTarget);
    if (formSnapshot === null) return;
    const submissionNonce = ++previewNonce.current;
    const generation = ++requestGuard.current.generation;
    setPreviewState(null);
    setCopyState(null);
    let inputs: Record<string, string | number | boolean | null>;
    let windows: [string, string][];
    if (!windowsJson.trim()) {
      setFormError("Enter at least one evaluation window before previewing.");
      setPreviewState(null);
      return;
    }
    try {
      inputs = JSON.parse(inputsJson);
      if (!isRequestedInputs(inputs)) throw new Error("Inputs must be a JSON object of scalar values.");
      windows = normalizeEvaluationWindows(JSON.parse(windowsJson));
    } catch (error) {
      setFormError(error instanceof SyntaxError ? "Enter valid JSON." : error instanceof Error ? error.message : "Enter valid JSON.");
      setPreviewState(null);
      return;
    }
    const selectedProfile = Number(profileId);
    const requestedCapital = Number(capital);
    if (!Number.isInteger(selectedProfile) || selectedProfile <= 0 || !Number.isFinite(requestedCapital) || requestedCapital <= 0) {
      setFormError("Profile ID and capital must be positive numbers.");
      setPreviewState(null);
      return;
    }
    const request: StrategyLibraryReusePreviewRequest = {
      symbol: symbol.trim(), timeframe: timeframe.trim(), direction,
      profile_id: selectedProfile, requested_capital: requestedCapital,
      inputs_json: JSON.stringify(inputs), evaluation_windows_json: JSON.stringify(windows),
    };
    const expectedRequested: StrategyLibraryReusePreviewRequested = {
      version_id: versionId,
      library_strategy_id: strategyId,
      expected_manifest_sha256: version.manifest_sha256,
      symbol: request.symbol,
      timeframe: request.timeframe,
      direction: request.direction,
      profile_id: request.profile_id,
      requested_capital: request.requested_capital,
      requested_inputs: inputs,
      evaluation_windows: windows.map(([start_utc, end_utc]) => ({ start_utc, end_utc })),
    };
    const requestSnapshot = stableJson(expectedRequested);
    setPreviewState({ selectionKey: selectedKey, submissionNonce, formSnapshot, requestSnapshot, expectedRequested, loading: true, result: null });
    let result: ApiResult<StrategyLibraryReusePreviewResponse>;
    try {
      result = await previewStrategyLibraryReuse(strategyId, versionId, version.manifest_sha256, request);
    } catch {
      result = { kind: "backendError", status: 0, message: "Unexpected error" };
    }
    if (requestGuard.current.routeIdentity !== expectedRouteIdentity ||
      requestGuard.current.generation !== generation || currentSelectionKeyRef.current !== selectedKey ||
      previewNonce.current !== submissionNonce || readFormSnapshot(previewFormRef.current) !== formSnapshot) return;
    setPreviewState({ selectionKey: selectedKey, submissionNonce, formSnapshot, requestSnapshot, expectedRequested, loading: false, result });
  }

  const previewData = preview?.kind === "ok" ? preview.data : null;
  const previewSelectionMatches = previewData !== null && selectionKey !== null &&
    previewData.library_strategy_id === strategyId && previewData.version_id === versionId &&
    previewData.manifest_sha256 === version.manifest_sha256;
  const previewRequestMatches = previewData !== null && visiblePreview !== null &&
    visiblePreview.requestSnapshot === stableJson(visiblePreview.expectedRequested) &&
    matchesRequestedDeclaration(previewData.requested, visiblePreview.expectedRequested);
  const instruction = previewData !== null && previewSelectionMatches && previewRequestMatches &&
    previewData.status === "compatible" && previewData.qualified === true && previewData.executable === true &&
    previewData.blockers.length === 0 && previewData.blocked_reason === null
    ? makePreparationInstruction({
      strategyId, versionId, manifestSha256: version.manifest_sha256, preview: previewData,
    })
    : null;

  async function copyInstruction() {
    if (!instruction || selectionKey === null || visiblePreview === null) return;
    const selectedKey = selectionKey;
    const selectedNonce = visiblePreview.submissionNonce;
    try {
      await navigator.clipboard.writeText(instruction);
      if (currentSelectionKeyRef.current === selectedKey && previewNonce.current === selectedNonce) {
        setCopyState({ selectionKey: selectedKey, submissionNonce: selectedNonce, message: "Instruction copied." });
      }
    } catch {
      if (currentSelectionKeyRef.current === selectedKey && previewNonce.current === selectedNonce) {
        setCopyState({ selectionKey: selectedKey, submissionNonce: selectedNonce, message: "Clipboard access is unavailable. Select and copy the instruction below." });
      }
    }
  }

  return <article className="page-stack strategy-version-detail">
    <nav aria-label="Strategy library navigation"><Link to="/strategies">Strategy library</Link></nav>
    <section aria-labelledby="strategy-version-heading">
      <p className="eyebrow">Immutable strategy version</p>
      <h2 id="strategy-version-heading">{strategy.name ?? "Registration pending"} · {version.version_id}</h2>
      {refresh}
      {external && <p role="status">External catalogue origin <code>{originKey}</code> is read-only. Local profiles are not queried; reuse from this source is not supported.</p>}
      <p>{version.description}</p>
      {strategy.description && <p>{strategy.description}</p>}
      <dl className="request-summary">
        <div><dt>Created</dt><dd>{version.created_at_utc}</dd></div>
        <div><dt>Original EA folder</dt><dd><code className="digest">{strategy.workspace_directory ?? "Not recorded for this version"}</code></dd></div>
        <div><dt>Source SHA-256</dt><dd><code className="digest">{version.source_sha256}</code></dd></div>
        <div><dt>Version manifest SHA-256</dt><dd><code className="digest">{version.manifest_sha256}</code></dd></div>
        <div><dt>Provenance SHA-256</dt><dd><code className="digest">{version.provenance_sha256 ?? "Not recorded"}</code></dd></div>
      </dl>
      <p>The immutable original source is not served by this API. This page shows its digest only; there is no source or EX5 download.</p>
      <p><strong>Compatibility qualification:</strong> {version.eligible_for_compatibility_execution ? "Native technical checks qualify this version for compatibility preview; this is not approval or profitability." : "This version is not technically qualified for compatibility execution."}</p>
    </section>

    <section aria-labelledby="version-contract-heading">
      <h3 id="version-contract-heading">Pinned dependencies and inputs</h3>
      <p>Kernel version: <code>{version.dependencies.kernel_version}</code></p>
      {version.dependencies.dependencies.length === 0 ? <p>No dependency files are recorded.</p> : <ul>{version.dependencies.dependencies.map((dependency) => <li key={dependency.path}><code>{dependency.path}</code> · SHA-256 <code className="digest">{dependency.sha256}</code></li>)}</ul>}
      <h4>Supported inputs</h4>
      {version.supported_inputs.length === 0 ? <p>No supported inputs are recorded.</p> : <ul>{version.supported_inputs.map((input) => <li key={input.name}><code>{input.name}</code> ({input.kind}); {input.required ? "required" : "optional"}{input.minimum !== null ? `; minimum ${input.minimum}` : ""}{input.maximum !== null ? `; maximum ${input.maximum}` : ""}</li>)}</ul>}
    </section>

    <section aria-labelledby="technical-evidence-heading">
      <h3 id="technical-evidence-heading">Technical checks and evidence context</h3>
      {version.checks === null ? <p>No check states can be attributed to this version because its provenance digest is missing.</p> : <ul aria-label="Technical check states">{Object.entries(version.checks).map(([check, status]) => <li key={check}><strong>{check}:</strong> {status}</li>)}</ul>}
      {evidence.length === 0 ? <p>No detailed technical evidence records are available.</p> : <ul>{evidence.map((item) => <li key={item.evidence_id}>
        <strong>{item.check_kind}: {item.state}</strong> · observed {item.observed_at_utc} · recorded {item.recorded_at_utc}
        <p>Context: {formatContext(item.context)}</p>
        {typeof item.detail.reason === "string" && <p>{item.detail.reason}</p>}
        <p>Design {external ? <code>{item.design_id}</code> : <Link to={`/designs/${encodeURIComponent(item.design_id)}`}>{item.design_id}</Link>} · Candidate {external ? <code>{item.candidate_id}</code> : <Link to={`/candidates/${encodeURIComponent(item.candidate_id)}`}>{item.candidate_id}</Link>} · Campaign {external ? <code>{item.campaign_id}</code> : <Link to={`/campaigns/${encodeURIComponent(item.campaign_id)}`}>{item.campaign_id}</Link>}</p>
      </li>)}</ul>}
    </section>

    <section aria-labelledby="evaluation-history-heading">
      <h3 id="evaluation-history-heading">Market evaluations</h3>
      <p>Each row is a separate evaluation link. {external ? "Final outcomes are not resolved across catalogue origins." : "Final outcomes are matched only against the first page (up to 100 rows) of the existing final-results projection using candidate, campaign, symbol and timeframe together. A result not observed on that page does not mean no final result exists."}</p>
      {evaluations.length === 0 ? <p>No evaluation links are recorded for this version.</p> : <ul>{evaluations.map((item) => <li key={item.evaluation_link_id}>
        <h4>{item.symbol ?? "Market not recorded"} {item.timeframe ?? ""}</h4>
        <p>Evaluation recorded {item.created_at_utc}. Final outcome: {external ? "Not resolved across catalogue origins" : resolveOutcome(item, outcomes)}.</p>
        <p>Effective inputs: <code>{JSON.stringify(item.effective_inputs)}</code></p>
        <p>Version manifest: <code className="digest">{item.manifest_sha256}</code></p>
        {item.design_id && <p>Design: {external ? <code>{item.design_id}</code> : <Link to={`/designs/${encodeURIComponent(item.design_id)}`}>{item.design_id}</Link>}</p>}
        {item.candidate_id ? <p>Candidate: {external ? <code>{item.candidate_id}</code> : <Link to={`/candidates/${encodeURIComponent(item.candidate_id)}`}>{item.candidate_id}</Link>}</p> : <p>Candidate identity is not recorded; no candidate outcome link is available.</p>}
        {item.campaign_id ? <p>Campaign: {external ? <code>{item.campaign_id}</code> : <Link to={`/campaigns/${encodeURIComponent(item.campaign_id)}`}>{item.campaign_id}</Link>}</p> : <p>Campaign identity is not recorded.</p>}
        <p>Native result reference: {item.native_result_reference ?? "Not recorded"}</p>
        <p>Approved package is unavailable from this evaluation link: the API contract has no package eligibility or package ID field. No specific package link is inferred. <Link to="/packages">Check approved packages</Link>. This does not claim this evaluation has an eligible package.</p>
      </li>)}</ul>}
    </section>

    {/* An external origin is read-only on this surface: its identifiers belong to a
        different database, so no preview is offered and none can be submitted. */}
    {!external && <section aria-labelledby="reuse-preview-heading">
      <h3 id="reuse-preview-heading">Read-only evaluation preview</h3>
      <p>This form issues only GET requests. The expected manifest digest is pinned to this version and is not editable.</p>
      <form ref={previewFormRef} className="form-grid" onSubmit={(event) => void runPreview(event)}>
        <label>Symbol<input name="symbol" required value={symbol} onChange={(event) => invalidatePreview(setSymbol, event.target.value)} /></label>
        <label>Timeframe<input name="timeframe" required value={timeframe} onChange={(event) => invalidatePreview(setTimeframe, event.target.value)} /></label>
        <label>Direction<select name="direction" value={direction} onChange={(event) => invalidatePreview(setDirection, event.target.value)}><option value="LONG">LONG</option><option value="SHORT">SHORT</option></select></label>
        <label>Execution profile ID<input name="profile_id" required type="number" min="1" step="1" value={profileId} onChange={(event) => invalidatePreview(setProfileId, event.target.value)} /></label>
        <label>Capital<input name="requested_capital" required type="number" min="0" step="any" value={capital} onChange={(event) => invalidatePreview(setCapital, event.target.value)} /></label>
        <label className="wide">Inputs JSON<input name="inputs_json" required aria-label="Inputs JSON" value={inputsJson} onChange={(event) => invalidatePreview(setInputsJson, event.target.value)} /></label>
        <label className="wide">Evaluation windows JSON<textarea name="evaluation_windows_json" required placeholder={WINDOWS_FORMAT_PLACEHOLDER} value={windowsJson} onChange={(event) => invalidatePreview(setWindowsJson, event.target.value)} /></label>
        <p className="wide">Pinned expected manifest SHA-256: <code className="digest">{version.manifest_sha256}</code></p>
        {formError && <p className="wide" role="alert">{formError}</p>}
        <button type="submit" disabled={previewLoading}>{previewLoading ? "Checking…" : "Preview evaluation compatibility"}</button>
      </form>
      {previewLoading && <p role="status">Loading compatibility preview…</p>}
      {preview && preview.kind !== "ok" && <ErrorMessage result={preview} />}
      {preview?.kind === "ok" && previewSelectionMatches && previewRequestMatches && <PreviewResult result={preview.data} instruction={instruction} copyInstruction={copyInstruction} copyState={visibleCopyState} />}
      {preview?.kind === "ok" && (!previewSelectionMatches || !previewRequestMatches) && <p role="alert">Preview unavailable: the response does not match the selected version and exact submitted evaluation declaration.</p>}
    </section>}
  </article>;
}

function PreviewResult({
  result, instruction, copyInstruction, copyState,
}: {
  result: StrategyLibraryReusePreviewResponse;
  instruction: string | null;
  copyInstruction: () => void;
  copyState: string | null;
}) {
  return <section aria-labelledby="preview-result-heading" className="decision-summary">
    <h4 id="preview-result-heading">Compatibility result: {result.status}</h4>
    <p>Executable: <strong>{result.executable ? "yes" : "no"}</strong>. Technical qualification: {result.qualified ? "qualified" : "not qualified"}.</p>
    <h5>Criteria</h5>
    <ul>{result.criteria.map((criterion) => <li key={criterion.name}><strong>{criterion.name}: {criterion.status}</strong> — {criterion.reason}{Object.keys(criterion.evidence).length > 0 && <p>Evidence: <code>{JSON.stringify(criterion.evidence)}</code></p>}</li>)}</ul>
    <h5>Blockers</h5>
    {result.blockers.length ? <ul>{result.blockers.map((blocker) => <li key={blocker}>{blocker}</li>)}</ul> : <p>No compatibility or technical blockers were reported. This does not authorize an evaluation.</p>}
    {!instruction && <p role="status">No agent handoff is available: this preview is not both compatible and executable. Resolve the displayed blockers and request a fresh preview.</p>}
    {instruction && <div>
      <h5>Preparation-only agent instruction</h5>
      <p>This text carries no intent confirmation or execution authority. Obtain separate intent confirmation and authorization before any existing workflow action.</p>
      <textarea aria-label="Preparation-only agent instruction" readOnly value={instruction} />
      <button type="button" onClick={copyInstruction}>Copy preparation instruction</button>
      {copyState && <p role="status">{copyState}</p>}
    </div>}
  </section>;
}

function makePreparationInstruction({
  strategyId, versionId, manifestSha256, preview,
}: {
  strategyId: string;
  versionId: string;
  manifestSha256: string;
  preview: StrategyLibraryReusePreviewResponse;
}): string {
  return [
    "Preparation only: assess the requested strategy-library evaluation. This instruction itself confers no execution authority.",
    `Pinned library strategy: ${strategyId}`,
    `Pinned immutable version: ${versionId}`,
    `Expected manifest SHA-256: ${manifestSha256}`,
    `Requested evaluation: ${JSON.stringify(preview.requested)}`,
    `Compatibility preview: ${preview.status}; executable=${preview.executable}; blockers=${JSON.stringify(preview.blockers)}`,
    "A separate explicit intent confirmation and authorization are required before any existing workflow may proceed.",
    "Do not call campaign, job, or OOS endpoints. Do not download EX5. Do not use an LLM to author or rewrite source.",
  ].join("\n");
}

function readFormSnapshot(form: HTMLFormElement | null): string | null {
  if (form === null) return null;
  return JSON.stringify(Array.from(new FormData(form).entries()));
}

function isRequestedInputs(value: unknown): value is Record<string, string | number | boolean | null> {
  return typeof value === "object" && value !== null && !Array.isArray(value) &&
    Object.entries(value).every(([key, item]) => key.trim().length > 0 &&
      (item === null || typeof item === "string" || typeof item === "boolean" ||
        (typeof item === "number" && Number.isFinite(item))));
}

function normalizeEvaluationWindows(value: unknown): [string, string][] {
  if (!Array.isArray(value) || value.length === 0) {
    throw new Error("Evaluation windows must be a non-empty JSON array.");
  }
  return value.map((window) => {
    if (!Array.isArray(window) || window.length !== 2) {
      throw new Error("Each evaluation window must contain a start and end UTC timestamp.");
    }
    const start = normalizeUtcTimestamp(window[0]);
    const end = normalizeUtcTimestamp(window[1]);
    if (start === null || end === null || end <= start) {
      throw new Error("Evaluation windows must use valid, increasing UTC timestamps ending in Z.");
    }
    return [start, end];
  });
}

function normalizeUtcTimestamp(value: unknown): string | null {
  if (typeof value !== "string") return null;
  const match = /^(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2})(?:\.(\d+))?Z$/.exec(value);
  if (!match) return null;
  const base = match[1];
  const parsedBase = Date.parse(`${base}Z`);
  if (!Number.isFinite(parsedBase) || new Date(parsedBase).toISOString().slice(0, 19) !== base) return null;
  const fraction = (match[2] ?? "").replace(/0+$/, "");
  return `${base}${fraction ? `.${fraction}` : ""}Z`;
}

function stableJson(value: unknown): string {
  if (Array.isArray(value)) return `[${value.map(stableJson).join(",")}]`;
  if (typeof value === "object" && value !== null) {
    return `{${Object.keys(value).sort().map((key) => `${JSON.stringify(key)}:${stableJson((value as Record<string, unknown>)[key])}`).join(",")}}`;
  }
  return JSON.stringify(value);
}

function matchesRequestedDeclaration(
  responseRequested: Record<string, unknown>,
  expected: StrategyLibraryReusePreviewRequested,
): boolean {
  const actualKeys = Object.keys(responseRequested).sort();
  const expectedKeys = Object.keys(expected).sort();
  if (actualKeys.length !== expectedKeys.length || actualKeys.some((key, index) => key !== expectedKeys[index])) return false;
  const actual = responseRequested as unknown as StrategyLibraryReusePreviewRequested;
  if (actual.version_id !== expected.version_id || actual.library_strategy_id !== expected.library_strategy_id ||
    actual.expected_manifest_sha256 !== expected.expected_manifest_sha256 || actual.symbol !== expected.symbol ||
    actual.timeframe !== expected.timeframe || actual.direction !== expected.direction ||
    actual.profile_id !== expected.profile_id || actual.requested_capital !== expected.requested_capital ||
    stableJson(actual.requested_inputs) !== stableJson(expected.requested_inputs)) return false;
  if (actual.evaluation_windows === null || expected.evaluation_windows === null ||
    actual.evaluation_windows.length !== expected.evaluation_windows.length) return false;
  return actual.evaluation_windows.every((window, index) => {
    const expectedWindow = expected.evaluation_windows?.[index];
    return expectedWindow !== undefined &&
      normalizeUtcTimestamp(window.start_utc) === normalizeUtcTimestamp(expectedWindow.start_utc) &&
      normalizeUtcTimestamp(window.end_utc) === normalizeUtcTimestamp(expectedWindow.end_utc);
  });
}

function resolveOutcome(
  evaluation: StrategyLibraryEvaluationLinkResponse,
  state: ReturnType<typeof useFinalResultsReport>,
): string {
  if (state.loading) return "loading final-results projection";
  if (state.kind !== "ok") return "unavailable; final-results projection could not be read";
  if (!evaluation.candidate_id || !evaluation.campaign_id || !evaluation.symbol || !evaluation.timeframe) {
    return "unknown; evaluation identity is incomplete";
  }
  const matches = state.data.items.filter((item) =>
    item.candidate_id === evaluation.candidate_id && item.campaign_id === evaluation.campaign_id &&
    item.symbol === evaluation.symbol && item.timeframe === evaluation.timeframe,
  );
  if (matches.length > 1) return "ambiguous across final-results sources";
  const result: FinalResultReportItem | undefined = matches[0];
  return result ? `${result.verdict === "approved" ? "approved for demo" : "rejected"} (final result)` :
    "not observed in the current first-page projection; this does not mean no final result exists";
}

function formatContext(context: Record<string, unknown>): string {
  return Object.entries(context).map(([key, value]) => `${key}=${String(value)}`).join(" · ") || "No context fields recorded.";
}
