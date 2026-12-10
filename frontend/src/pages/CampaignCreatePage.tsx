import { useEffect, useRef, useState, type FormEvent } from "react";
import { Link } from "react-router-dom";
import {
  createCampaign,
  getExecutionProfileCompatibility,
  getExecutionProfiles,
} from "../api/campaigns";
import type { ApiResult } from "../api/client";
import type { WalkForwardPolicy } from "../api/walkForwardPolicy";
import type {
  CampaignResponse,
  ExecutionProfileCompatibilityResponse,
  OOSPromotionPolicySelection,
  StoredExecutionProfileResponse,
} from "../api/types";
import { ErrorMessage } from "../components/ErrorMessage";
import { KeyValueTable } from "../components/KeyValueTable";
import { CampaignGuidedConfig } from "../components/CampaignGuidedConfig";

/** Campaign-creation form: submits `campaign_id`, the six window bounds,
 * and the three object-valued fields (`spec`, `limits`,
 * `robustness_config`) to `POST /campaigns`.
 *
 * Why this form matters more than its size suggests: `robustness_config`
 * is the campaign's WRITE-ONCE binding — it carries
 * `optimization.axes`, the parameter grid, so the first pin fixes which
 * parameters the campaign can ever search, and there is no amend verb
 * (`docs/NON-GOALS.md` entry 6). A campaign pinned to an unusable config
 * is recovered by creating a new campaign and by nothing else. That is
 * why the config is declared HERE, explicitly, instead of being an
 * invisible side effect of whichever candidate happened to drive first.
 *
 * Client-side validation is limited to what this component cannot avoid
 * doing anyway: required-field presence, and parsing each JSON field
 * (which it must do to build the request body at all). Window ordering,
 * the six required limit keys, and every robustness value belong to the
 * server alone — `CampaignRepository.create()` refuses BEFORE its INSERT
 * and each engine dataclass rejects at validation time, so re-stating any
 * of those rules here would create a second, drifting copy of a check
 * that already fails closed. This mirrors the audit form's rule (spec
 * `frontend-shell`, "Audit-trigger form invokes the validated endpoint
 * only"). */
/** Today as `YYYYMMDD-`, the prefix a campaign id must start with.
 *
 * A DEFAULT VALUE, not a validation. This page deliberately does not
 * re-state server rules (see the note above), and prefilling breaks none
 * of that: the server still decides, and an operator who clears or edits
 * the prefix gets the server's refusal rather than a second opinion from
 * here. What it removes is the need to remember the format and to look
 * up today's date, which is the whole reason ids went unprefixed.
 *
 * Local date, not UTC: it stamps when the OPERATOR created the campaign,
 * and `toISOString()` would show them yesterday for an evening session
 * west of Greenwich. The campaign's own windows carry UTC and are a
 * different thing entirely. */
function todayPrefix(): string {
  const now = new Date();
  const month = String(now.getMonth() + 1).padStart(2, "0");
  const day = String(now.getDate()).padStart(2, "0");
  return `${now.getFullYear()}${month}${day}-`;
}

function provenanceSummary(provenance: Record<string, unknown>): string {
  return ["value", "source_kind", "verification", "source_identity"]
    .map((key) => String(provenance[key]))
    .join(" | ");
}

// Exact JSON shape emitted by `ExecutionFidelityPolicy.canonical_json()`.
const CANONICAL_EXECUTION_FIDELITY = {
  calibration: { minimum_first_choice_pass_rate: 0.7, minimum_observations: 10 },
  decisive: { evidence: "decisive-attested", model: 4, shortlist_size: 2 },
  exploration: { evidence: "selection-only", model: 1 },
  final_oos: { evidence: "decisive-attested", model: 4 },
  name: "funnel-v1",
  robustness: { evidence: "selection-only", model: 1 },
  schema_version: 1,
};

// Preserve raw numeric literals and unrelated fields while replacing only the policy keys.
function mergeRawObject(raw: string, updates: Record<string, string>): string {
  const parsed: unknown = JSON.parse(raw);
  if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) throw new Error("Expected an object");
  const start = raw.indexOf("{");
  let pos = start + 1;
  const spans = new Map<string, [number, number]>();
  const skip = () => { while (/\s/.test(raw[pos] ?? "") && pos < raw.length) pos++; };
  const stringEnd = () => {
    pos++;
    while (pos < raw.length) {
      if (raw[pos] === "\\") { pos += 2; continue; }
      if (raw[pos++] === '"') return;
    }
  };
  skip();
  while (raw[pos] !== "}") {
    const keyStart = pos;
    stringEnd();
    const key = JSON.parse(raw.slice(keyStart, pos)) as string;
    if (spans.has(key)) throw new Error("Duplicate keys");
    skip(); pos++; skip();
    const valueStart = pos;
    if (raw[pos] === '"') stringEnd();
    else if (raw[pos] === "{" || raw[pos] === "[") {
      let depth = 0;
      do {
        if (raw[pos] === '"') { stringEnd(); continue; }
        if (raw[pos] === "{" || raw[pos] === "[") depth++;
        if (raw[pos] === "}" || raw[pos] === "]") depth--;
        pos++;
      } while (depth > 0);
    } else {
      while (pos < raw.length && !/[\s,}\]]/.test(raw[pos])) pos++;
    }
    spans.set(key, [valueStart, pos]);
    skip();
    if (raw[pos] === ",") { pos++; skip(); }
  }
  const missing = Object.entries(updates).filter(([key]) => !spans.has(key));
  let result = raw.slice(0, pos) + (missing.length ?
    `${spans.size ? "," : ""}${missing.map(([key, value]) => `${JSON.stringify(key)}:${value}`).join(",")}` : "") + raw.slice(pos);
  const replacements = Object.entries(updates).flatMap(([key, value]) => {
    const span = spans.get(key);
    return span ? [{ start: span[0], end: span[1], value }] : [];
  }).sort((a, b) => b.start - a.start);
  for (const replacement of replacements) {
    result = result.slice(0, replacement.start) + replacement.value + result.slice(replacement.end);
  }
  return result;
}

function applyRawWalkForward(raw: string, policy: object, section = "walk_forward"): string {
  const parsed: unknown = JSON.parse(raw);
  if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) throw new Error("Expected an object");
  // Locate the existing nested object without serializing any operator-entered number.
  let marker = "__rtb_walk_forward_marker__";
  while (raw.includes(marker)) marker += "_";
  const record = parsed as Record<string, unknown>;
  const hasWalkForward = Object.hasOwn(record, section);
  const probe = mergeRawObject(raw, { [section]: JSON.stringify(marker) });
  const prefix = probe.indexOf(JSON.stringify(marker));
  const suffixLength = probe.length - prefix - JSON.stringify(marker).length;
  const existing = hasWalkForward ? raw.slice(prefix, raw.length - suffixLength) : "{}";
  if (!existing.trim().startsWith("{")) throw new Error("Expected a walk-forward object");
  const nested = existing;
  const merged = mergeRawObject(nested, Object.fromEntries(
    Object.entries(policy).map(([key, value]) => [key, JSON.stringify(value)]),
  ));
  return mergeRawObject(raw, { [section]: merged });
}

export function CampaignCreatePage() {
  const [campaignId, setCampaignId] = useState(todayPrefix);
  const [trainStart, setTrainStart] = useState("");
  const [trainEnd, setTrainEnd] = useState("");
  const [validationStart, setValidationStart] = useState("");
  const [validationEnd, setValidationEnd] = useState("");
  const [oosStart, setOosStart] = useState("");
  const [oosEnd, setOosEnd] = useState("");
  const [symbol, setSymbol] = useState("");
  const [timeframe, setTimeframe] = useState("");
  const [spec, setSpec] = useState("{}");
  const [limits, setLimits] = useState("");
  const [robustnessConfig, setRobustnessConfig] = useState("");
  const [policyApplyError, setPolicyApplyError] = useState<string | null>(null);
  const applyTruePolicy = (policy: NonNullable<NonNullable<WalkForwardPolicy["true_walk_forward"]>["config"]>): boolean => {
    try {
      setRobustnessConfig(applyRawWalkForward(robustnessConfig, policy, "true_walk_forward"));
      setPolicyApplyError(null);
      return true;
    } catch {
      setPolicyApplyError("Cannot apply the policy: robustness JSON must be a valid object without duplicate keys.");
      return false;
    }
  };
  const applyPolicy = (policy: WalkForwardPolicy["walk_forward"]): boolean => {
    try {
      setRobustnessConfig(applyRawWalkForward(robustnessConfig, policy));
      setPolicyApplyError(null);
      return true;
    } catch {
      setPolicyApplyError("Cannot apply the policy: robustness JSON must be a valid object without duplicate keys.");
      return false;
    }
  };
  const [screeningOptIn, setScreeningOptIn] = useState(false);
  const [oosPromotionPolicy, setOosPromotionPolicy] =
    useState<OOSPromotionPolicySelection>("professional");
  const [profiles, setProfiles] = useState<StoredExecutionProfileResponse[]>([]);
  const [profileLoadState, setProfileLoadState] = useState<"loading" | "loaded" | "failed">(
    "loading",
  );
  const [inspectedProfileId, setInspectedProfileId] = useState("");
  const [profileId, setProfileId] = useState("");
  const [compatibility, setCompatibility] = useState<
    Record<number, ExecutionProfileCompatibilityResponse>
  >({});
  const [compatibilityError, setCompatibilityError] = useState<string | null>(null);
  const [compatibilityState, setCompatibilityState] =
    useState<"idle" | "loading" | "loaded" | "failed">("idle");
  const compatibilityRequest = useRef(0);
  const [submitting, setSubmitting] = useState(false);
  const [result, setResult] = useState<ApiResult<CampaignResponse> | null>(null);
  const [lastSubmission, setLastSubmission] = useState<{
    payload: Parameters<typeof createCampaign>[0];
    robustnessConfig: string;
  } | null>(null);
  const [clientValidationError, setClientValidationError] = useState<string | null>(null);
  const [confirmedPreview, setConfirmedPreview] = useState<string | null>(null);
  const previewIdentity = JSON.stringify({
    campaignId, symbol, timeframe, spec, trainStart, trainEnd, validationStart,
    validationEnd, oosStart, oosEnd, limits, robustnessConfig, profileId, screeningOptIn,
    oosPromotionPolicy,
  });
  const pinConfirmed = confirmedPreview === previewIdentity;
  const selectedProfile = profiles.find((profile) => String(profile.id) === profileId);
  const inspectedProfile = profiles.find(
    (profile) => String(profile.id) === inspectedProfileId,
  );
  const readyProfiles = profiles.filter((profile) => profile.readiness === "READY");
  const compatibleReadyProfiles = readyProfiles.filter(
    (profile) => compatibility[profile.id]?.compatible,
  );
  const allProfilesInconclusive = profiles.length > 0 && readyProfiles.length === 0;

  useEffect(() => {
    void getExecutionProfiles().then((response) => {
      if (response.kind !== "ok") {
        setProfileLoadState("failed");
        return;
      }
      setProfiles(response.data);
      setProfileLoadState("loaded");
      const firstReady = response.data.find((profile) => profile.readiness === "READY");
      const firstInspected = firstReady ?? response.data[0];
      if (firstInspected) setInspectedProfileId(String(firstInspected.id));
    });
  }, []);

  useEffect(() => {
    const requestId = ++compatibilityRequest.current;
    setCompatibility({});
    setCompatibilityError(null);
    setCompatibilityState("idle");
    if (!symbol || !timeframe || !trainStart || !trainEnd || !validationStart ||
        !validationEnd || !oosStart || !oosEnd || !limits || !robustnessConfig) return;
    let parsedLimits: unknown;
    let parsedRobustness: unknown;
    try {
      parsedLimits = JSON.parse(limits);
      parsedRobustness = JSON.parse(robustnessConfig);
    } catch {
      return;
    }
    if (!parsedLimits || typeof parsedLimits !== "object" || Array.isArray(parsedLimits) ||
        !parsedRobustness || typeof parsedRobustness !== "object" ||
        Array.isArray(parsedRobustness)) return;
    setCompatibilityState("loading");
    void getExecutionProfileCompatibility({
      symbol,
      timeframe,
      limits: parsedLimits as Record<string, unknown>,
      train_start_utc: trainStart,
      train_end_utc: trainEnd,
      validation_start_utc: validationStart,
      validation_end_utc: validationEnd,
      oos_start_utc: oosStart,
      oos_end_utc: oosEnd,
      robustness_config: parsedRobustness as Record<string, unknown>,
    }).then((response) => {
      if (requestId !== compatibilityRequest.current) return;
      if (response.kind !== "ok") {
        const detail = response.kind === "validationError"
          ? response.fieldErrors.map((item) => item.message).join("; ")
          : "The backend could not evaluate this draft.";
        setCompatibilityError(detail);
        setCompatibilityState("failed");
        return;
      }
      setCompatibility(Object.fromEntries(response.data.map((item) => [item.profile_id, item])));
      setCompatibilityState("loaded");
    });
  }, [symbol, timeframe, trainStart, trainEnd, validationStart, validationEnd,
    oosStart, oosEnd, limits, robustnessConfig]);

  useEffect(() => {
    const compatible = profiles.filter(
      (profile) => profile.readiness === "READY" && compatibility[profile.id]?.compatible,
    );
    if (!compatible.some((profile) => String(profile.id) === profileId)) {
      setProfileId(
        compatible.length > 0 ? String(compatible[0].id) : "",
      );
    }
  }, [profiles, profileId, compatibility]);

  async function submitCampaign(
    payload: Parameters<typeof createCampaign>[0],
    pinnedRobustnessConfig: string,
  ) {
    setResult(null);
    setSubmitting(true);
    const response = await createCampaign(payload, pinnedRobustnessConfig);
    setSubmitting(false);
    setResult(response);
  }

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setClientValidationError(null);
    setResult(null);

    if (
      !campaignId ||
      !symbol.trim() ||
      !timeframe.trim() ||
      !trainStart ||
      !trainEnd ||
      !validationStart ||
      !validationEnd ||
      !oosStart ||
      !oosEnd
    ) {
      setClientValidationError(
        "Campaign ID, symbol, timeframe, and all six window bounds are required.",
      );
      return;
    }
    if (symbol !== symbol.trim() || timeframe !== timeframe.trim()) {
      setClientValidationError("Symbol and timeframe cannot have surrounding whitespace.");
      return;
    }
    if (!pinConfirmed) {
      setClientValidationError(
        "Confirm the immutable campaign preview before creating the campaign.",
      );
      return;
    }
    // Parsed here rather than sent as raw text because the endpoint takes
    // three JSON OBJECTS, not three strings. The object check on top of
    // the parse is the same class of guard as the audit form's numeric
    // `candidate_id` check: `JSON.parse("5")` and `JSON.parse("[]")` both
    // succeed, and sending either would earn a server 422 against a field
    // the operator can plainly see is filled in.
    const parsedFields: Record<string, unknown> = {};
    for (const [label, field, raw] of [
      ["Spec", "spec", spec],
      ["Limits", "limits", limits],
      ["Robustness config", "robustness_config", robustnessConfig],
    ] as const) {
      let parsed: unknown;
      try {
        parsed = JSON.parse(raw);
      } catch {
        setClientValidationError(`${label} is not valid JSON.`);
        return;
      }
      if (parsed === null || typeof parsed !== "object" || Array.isArray(parsed)) {
        setClientValidationError(`${label} must be a JSON object.`);
        return;
      }
      parsedFields[field] = parsed;
    }
    if (selectedProfile?.readiness !== "READY" || !compatibility[selectedProfile.id]?.compatible) {
      setClientValidationError(
        "Select a READY execution profile compatible with the complete campaign scope.",
      );
      return;
    }

    const payload = {
      campaign_id: campaignId,
      symbol,
      timeframe,
      spec: parsedFields.spec as Record<string, unknown>,
      limits: parsedFields.limits as Record<string, unknown>,
      train_start_utc: trainStart,
      train_end_utc: trainEnd,
      validation_start_utc: validationStart,
      validation_end_utc: validationEnd,
      oos_start_utc: oosStart,
      oos_end_utc: oosEnd,
      robustness_config: parsedFields.robustness_config as Record<string, unknown>,
      execution_profile_id: selectedProfile.id,
      screening_opt_in: screeningOptIn,
      oos_promotion_policy: oosPromotionPolicy,
      ...(screeningOptIn ? { execution_fidelity: CANONICAL_EXECUTION_FIDELITY } : {}),
    };
    setLastSubmission({ payload, robustnessConfig });
    await submitCampaign(payload, robustnessConfig);
  }

  return (
    <div>
      <h2>Create campaign</h2>
      <p>
        The robustness config is bound write-once at creation and can never be amended. Its
        <code> optimization.axes</code> fixes the parameter grid this campaign may ever search; a
        campaign pinned to an unusable config is replaced, not corrected.
      </p>
      <form className="form-grid" onSubmit={handleSubmit}>
        <label>
          Campaign ID
          <input value={campaignId} onChange={(event) => setCampaignId(event.target.value)} />
        </label>
        <CampaignGuidedConfig onLimits={setLimits} onRobustness={setRobustnessConfig}
          timeframe={timeframe} trainStart={trainStart} oosStart={oosStart} onApplyPolicy={applyPolicy}
          onApplyTruePolicy={applyTruePolicy} />
        {policyApplyError && <p role="alert">{policyApplyError}</p>}
        {/* OUTSIDE the label, deliberately. A `<small>` nested inside it
            becomes part of the field's accessible name, so the control
            stops answering to "Campaign ID" — for a screen reader and,
            identically, for `getByLabelText`. Ten tests said so. */}
        <small className="wide">
          <code>YYYYMMDD-name</code>, lowercase ASCII letters, digits and hyphens — for
          example <code>20260804-eurusd-d1-rsi2-connors-001</code>. The date prefix is what
          makes campaigns sort chronologically wherever they are listed. The id is
          write-once: a badly-named campaign is replaced, not renamed.
        </small>
        <label>
          Symbol
          <input required value={symbol} onChange={(event) => setSymbol(event.target.value)} />
        </label>
        <label>
          Timeframe
          <input required value={timeframe}
            onChange={(event) => setTimeframe(event.target.value)} />
        </label>
        <label>
          Train start (UTC)
          <input type="date" value={trainStart} onChange={(event) => setTrainStart(event.target.value)} />
        </label>
        <label>
          Train end (UTC)
          <input type="date" value={trainEnd} onChange={(event) => setTrainEnd(event.target.value)} />
        </label>
        <label>
          Validation start (UTC)
          <input
            type="date"
            value={validationStart}
            onChange={(event) => setValidationStart(event.target.value)}
          />
        </label>
        <label>
          Validation end (UTC)
          <input type="date" value={validationEnd} onChange={(event) => setValidationEnd(event.target.value)} />
        </label>
        <label>
          OOS start (UTC)
          <input type="date" value={oosStart} onChange={(event) => setOosStart(event.target.value)} />
        </label>
        <label>
          OOS end (UTC)
          <input type="date" value={oosEnd} onChange={(event) => setOosEnd(event.target.value)} />
        </label>
        <label>
          Spec (JSON)
          <textarea
            value={spec}
            onChange={(event) => setSpec(event.target.value)}
            placeholder="{}"
          />
        </label>
        <details className="wide">
          <summary>Advanced raw pin JSON</summary>
          <p>The guided controls above are the normal path. Use this only to inspect or
            recover a schema response; the server remains the sole validator.</p>
          <label>
            Limits (JSON)
            <textarea
              value={limits}
              onChange={(event) => setLimits(event.target.value)}
              placeholder="All six campaign limits, each a positive number."
            />
          </label>
          {/* No starting skeleton is offered on purpose: any template shipped
              here would be a client-side copy of engine-owned key sets and
              defaults, and would drift the moment an engine gains a field.
              The shape is the orchestrator's own `--config` file minus its
              `smoke` and `oos_criterion` sections, which are per-drive inputs
              this endpoint would throw away. */}
          <p>Editing any guided control above replaces this robustness JSON with the guided
            configuration, including its risk policy and cost stress. Make raw edits last.</p>
          <label>
            Robustness config (JSON)
            <textarea
              value={robustnessConfig}
              onChange={(event) => setRobustnessConfig(event.target.value)}
              placeholder='All four sections required: {"walk_forward": {...}, "sensitivity": {...}, "monte_carlo": {...}, "optimization": {...}}. Omit a key to take its engine default — sending null is not the same thing.'
            />
          </label>
        </details>
        <section className="wide">
          <h3>Pre-Model4 screening</h3>
          <label>
            <input type="checkbox" checked={screeningOptIn}
              onChange={(event) => setScreeningOptIn(event.target.checked)} />
            Require an operator screening checkpoint after M1 robustness and before Model4
          </label>
          <p>Off by default. M1 evidence can select or discard only; it never approves. Continue records permission only; the next authorized drive resumes Model4 work.</p>
        </section>
        <section className="wide">
          <h3>OOS promotion policy</h3>
          <label>
            Promotion policy
            <select
              value={oosPromotionPolicy}
              onChange={(event) => setOosPromotionPolicy(
                event.target.value as OOSPromotionPolicySelection,
              )}
            >
              <option value="professional">Professional (current canonical profile)</option>
              <option value="none">None (legacy net-positive bar)</option>
            </select>
          </label>
          <p>
            This selection is write-once. A mismatched drive profile is refused; recover by
            creating a replacement campaign. “None” is an explicit recorded choice, not a
            missing legacy policy row.
          </p>
        </section>
        <section className="wide">
          <h3>Stored execution profile</h3>
          <p>Profiles are captured by doctor. This page only selects immutable stored evidence.</p>
          {profileLoadState === "loading" && <p role="status">Loading stored profiles...</p>}
          {profileLoadState === "failed" && <p role="alert">
            Stored profiles could not be loaded. Check the backend connection, then reload this
            page. If no professional profile exists yet, run doctor first.
          </p>}
          {profileLoadState === "loaded" && profiles.length === 0 &&
            <p role="alert">No stored profiles. Run doctor, then reload this page.</p>}
          {allProfilesInconclusive && <div role="alert">
            <p>No stored profile is READY. Resolve these recorded blockers, run doctor, and reload:</p>
            <ul>{profiles.flatMap((profile) => profile.blockers.map((blocker) =>
              <li key={`${profile.id}-${blocker}`}>Profile #{profile.id}: {blocker}</li>))}</ul>
          </div>}
          {compatibilityError && <p role="alert">Profile compatibility: {compatibilityError}</p>}
          {compatibilityState === "loading" && <p role="status">Checking profile compatibility...</p>}
          {!allProfilesInconclusive && symbol.trim() && profiles.length > 0 &&
            compatibilityState === "loaded" &&
            compatibleReadyProfiles.length === 0 && <p role="alert">
              No READY stored profile matches this campaign scope. Inspect the reasons below,
              then change the draft or run doctor for this exact scope.
            </p>}
          {profiles.length > 0 && <>
            <label>Inspect stored profile
              <select value={inspectedProfileId}
                onChange={(event) => setInspectedProfileId(event.target.value)}>
                {profiles.map((profile) => <option key={profile.id} value={profile.id}>
                  #{profile.id} | {profile.readiness} | {profile.profile_sha256.slice(0, 12)}
                </option>)}
              </select>
            </label>
            <label>Execution profile
              <select value={profileId} onChange={(event) => setProfileId(event.target.value)}>
                {compatibleReadyProfiles.length === 0 && <option value="">
                  {compatibilityState === "loaded" ? "No compatible READY profile" :
                    compatibilityState === "loading" ? "Checking compatibility..." :
                      "Complete campaign scope to check compatibility"}
                </option>}
                {compatibleReadyProfiles.map((profile) => <option key={profile.id} value={profile.id}>
                  #{profile.id} | {String(profile.fields.symbol?.value)} |
                  {profile.profile_sha256.slice(0, 12)}
                </option>)}
              </select>
            </label>
          </>}
          {inspectedProfile && <>
            {inspectedProfile.blockers.map((blocker) =>
              <p role="alert" key={blocker}>{blocker}</p>)}
            {compatibility[inspectedProfile.id]?.blockers.map((blocker) =>
              <p role="alert" key={`scope-${blocker}`}>{blocker}</p>)}
            <dl>{Object.entries(inspectedProfile.fields).map(([name, provenance]) =>
              <div key={name}><dt>{name}</dt><dd>{provenanceSummary(provenance)}</dd></div>)}</dl>
          </>}
        </section>
        <section className="wide">
          <h3>Immutable preview</h3>
          <p>OOS is reserved history, never future data. These limits, axes, perturbations, and
            windows are fixed forever; replace a badly pinned campaign instead of editing it.</p>
          <pre>{JSON.stringify({ campaignId, symbol, timeframe, spec, trainStart, trainEnd,
            validationStart, validationEnd, oosStart, oosEnd, limits, robustnessConfig,
            executionProfileId: profileId, screeningOptIn, oosPromotionPolicy }, null, 2)}</pre>
          <label>
            <input type="checkbox" checked={pinConfirmed}
              onChange={(event) => setConfirmedPreview(
                event.target.checked ? previewIdentity : null,
              )} />
            I confirm this write-once campaign pin
          </label>
        </section>
        <button type="submit" disabled={submitting}>
          Create campaign
        </button>
      </form>

      {clientValidationError !== null && <p role="alert">{clientValidationError}</p>}

      {result !== null && result.kind === "ok" && (
        <section>
          <h3>Created</h3>
          <p>
            <Link to={`/campaigns/${encodeURIComponent(result.data.campaign_id)}`}>
              {result.data.campaign_id}
            </Link>
          </p>
          <p role="status">
            The campaign was created, but its research binding was not activated. Use "Work on
            this campaign" from its
            detail page, then reopen the agent session; an open MCP session never changes binding.
          </p>
          <KeyValueTable data={result.data} />
        </section>
      )}
      {result !== null && result.kind !== "ok" && (
        <ErrorMessage
          result={result}
          onRetry={lastSubmission === null ? undefined : () => {
            void submitCampaign(lastSubmission.payload, lastSubmission.robustnessConfig);
          }}
        />
      )}
    </div>
  );
}
