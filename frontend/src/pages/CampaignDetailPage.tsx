import { useState } from "react";
import { useParams } from "react-router-dom";
import { useCampaign, useCampaignComparison } from "../api/hooks";
import { Loading } from "../components/Loading";
import { ErrorMessage } from "../components/ErrorMessage";
import { KeyValueTable } from "../components/KeyValueTable";
import { JsonBlock } from "../components/JsonBlock";
import { CampaignComparison } from "../components/CampaignComparison";
import { OosEvidence } from "../components/OosEvidence";
import { bindCampaign, getAuthoringGuidance, type AuthoringGuidanceResponse } from "../api/workflow";
import type { ApiResult } from "../api/client";
import "../styles/campaign-detail.css";

/** Declared JSON stays available on demand; it never widens the document. */
function DeclaredJson({ title, value }: { title: string; value: unknown }) {
  return (
    <details className="campaign-declared">
      <summary>{title}</summary>
      <div className="campaign-json"><JsonBlock value={value} /></div>
    </details>
  );
}

export function CampaignDetailPage() {
  const [bindingMessage, setBindingMessage] = useState<string | null>(null);
  const [guidance, setGuidance] = useState<AuthoringGuidanceResponse | null>(null);
  const [selectedRecipe, setSelectedRecipe] = useState("");
  const [actionError, setActionError] = useState<Exclude<ApiResult<unknown>, { kind: "ok" }> | null>(null);
  const { campaignId } = useParams<{ campaignId: string }>();
  const campaignState = useCampaign(campaignId ?? "");
  const comparisonState = useCampaignComparison(campaignId ?? "");

  // Loading and failure render inside the page root so they share its theme and region.
  if (campaignState.loading) return <div className="page-stack campaign-detail"><Loading /></div>;
  if (campaignState.kind !== "ok") return <div className="page-stack campaign-detail"><ErrorMessage result={campaignState} /></div>;

  const campaign = campaignState.data;
  const { spec, limits, oos_outcome, oos_sample_advisory, ...scalars } = campaign;

  return (
    <div className="page-stack campaign-detail">
      <header className="campaign-heading">
        <p className="eyebrow">Campaign</p>
        <h2><code>{campaign.campaign_id}</code></h2>
      </header>

      <section className="campaign-record" aria-label="Campaign record">
        <KeyValueTable data={scalars} />
        {oos_outcome?.positive_inconclusive && <p>Positivo no concluyente</p>}
        <OosEvidence outcome={oos_outcome} advisory={oos_sample_advisory} />
        <DeclaredJson title="Declared spec" value={spec} />
        <DeclaredJson title="Declared limits" value={limits} />
      </section>

      <section className="campaign-actions" aria-label="Campaign actions">
        <button type="button" onClick={async () => {
          setActionError(null);
          const result = await bindCampaign(campaign.campaign_id);
          if (result.kind === "ok") setBindingMessage(
            "Prepared for the next MCP start. Reopen the agent session; an open session cannot be updated."
          );
          else setActionError(result);
        }}>Work on this campaign</button>
        {bindingMessage && <p role="status" className="campaign-note">{bindingMessage}</p>}
        {actionError && <ErrorMessage result={actionError} className="campaign-alert" />}
      </section>

      <section className="campaign-checklist">
        <h3>Authoring checklist</h3>
        <button type="button" onClick={async () => {
          setActionError(null);
          const result = await getAuthoringGuidance(campaign.campaign_id);
          if (result.kind === "ok") setGuidance(result.data);
          else setActionError(result);
        }}>Load checklist</button>
        {guidance && <>
          <ul>{guidance.checklist.map((item) =>
            <li key={item.label}>{item.complete ? "Ready" : "Required"}: {item.label}</li>
          )}</ul>
          <label>Bounded recipe<select value={selectedRecipe}
            onChange={(event) => setSelectedRecipe(event.target.value)}>
            <option value="">Select a recipe</option>
            {guidance.recipes.map((recipe) =>
              <option key={recipe.id} value={recipe.id}>{recipe.summary}</option>)}
          </select></label>
          <button type="button" disabled={!selectedRecipe} onClick={async () => {
            setActionError(null);
            const result = await getAuthoringGuidance(campaign.campaign_id, selectedRecipe);
            if (result.kind === "ok") setGuidance(result.data);
            else setActionError(result);
          }}>Prepare MCP brief</button>
          {guidance.brief && <><div className="campaign-json"><pre>{guidance.brief}</pre></div>
            <p>This brief creates no candidate and authors no MQL5 in the browser.</p></>}
        </>}
      </section>

      {/* One status at a time: the campaign itself has already loaded here. */}
      {comparisonState.loading && <Loading />}
      {!comparisonState.loading && comparisonState.kind !== "ok" && (
        <ErrorMessage result={comparisonState} className="campaign-alert" />
      )}
      {!comparisonState.loading && comparisonState.kind === "ok" && (
        <CampaignComparison comparison={comparisonState.data} />
      )}
    </div>
  );
}
