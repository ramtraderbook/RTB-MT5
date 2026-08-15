import { useState, type FormEvent } from "react";
import { Link } from "react-router-dom";
import { createCampaign } from "../api/campaigns";
import type { ApiResult } from "../api/client";
import type { CampaignResponse } from "../api/types";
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
  const [executionProfile, setExecutionProfile] = useState("");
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
    validationEnd, oosStart, oosEnd, limits, robustnessConfig, executionProfile,
  });
  const pinConfirmed = confirmedPreview === previewIdentity;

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
      ["Execution profile", "execution_profile", executionProfile],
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
      execution_profile: parsedFields.execution_profile as Record<string, unknown>,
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
        <CampaignGuidedConfig onLimits={setLimits} onRobustness={setRobustnessConfig} />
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
          <label>
            Robustness config (JSON)
            <textarea
              value={robustnessConfig}
              onChange={(event) => setRobustnessConfig(event.target.value)}
              placeholder='All four sections required: {"walk_forward": {...}, "sensitivity": {...}, "monte_carlo": {...}, "optimization": {...}}. Omit a key to take its engine default — sending null is not the same thing.'
            />
          </label>
          <label>
            Execution profile (JSON)
            <textarea
              required
              value={executionProfile}
              onChange={(event) => setExecutionProfile(event.target.value)}
            />
          </label>
        </details>
        <section className="wide">
          <h3>Immutable preview</h3>
          <p>OOS is reserved history, never future data. These limits, axes, perturbations, and
            windows are fixed forever; replace a badly pinned campaign instead of editing it.</p>
          <pre>{JSON.stringify({ campaignId, symbol, timeframe, spec, trainStart, trainEnd,
            validationStart, validationEnd, oosStart, oosEnd, limits, robustnessConfig,
            executionProfile }, null, 2)}</pre>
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
          {result.data.activated === true ? (
            <p role="status">
              This campaign is prepared for the next MCP start. Reopen the agent session before
              working: an MCP session that is already open remains bound to its previous campaign.
            </p>
          ) : (
            <p role="status">
              The campaign was created, but its research binding was not activated. Use “Work on
              this campaign” from its detail page, then reopen the agent session. The current MCP
              session has not changed.
            </p>
          )}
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
