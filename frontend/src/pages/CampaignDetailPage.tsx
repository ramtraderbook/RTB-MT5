import { useState } from "react";
import { useParams } from "react-router-dom";
import { useCampaign, useCampaignComparison } from "../api/hooks";
import { Loading } from "../components/Loading";
import { ErrorMessage } from "../components/ErrorMessage";
import { KeyValueTable } from "../components/KeyValueTable";
import { CampaignComparison } from "../components/CampaignComparison";
import { bindCampaign, getAuthoringGuidance, type AuthoringGuidanceResponse } from "../api/workflow";
import type { ApiResult } from "../api/client";

export function CampaignDetailPage() {
  const [bindingMessage, setBindingMessage] = useState<string | null>(null);
  const [guidance, setGuidance] = useState<AuthoringGuidanceResponse | null>(null);
  const [selectedRecipe, setSelectedRecipe] = useState("");
  const [actionError, setActionError] = useState<Exclude<ApiResult<unknown>, { kind: "ok" }> | null>(null);
  const { campaignId } = useParams<{ campaignId: string }>();
  const campaignState = useCampaign(campaignId ?? "");
  const comparisonState = useCampaignComparison(campaignId ?? "");

  if (campaignState.loading) return <Loading />;
  if (campaignState.kind !== "ok") return <ErrorMessage result={campaignState} />;

  const campaign = campaignState.data;

  return (
    <div>
      <h2>{campaign.campaign_id}</h2>
      <KeyValueTable data={campaign} />
      <button onClick={async () => {
        setActionError(null);
        const result = await bindCampaign(campaign.campaign_id);
        if (result.kind === "ok") setBindingMessage(
          "Prepared for the next MCP start. Reopen the agent session; an open session cannot be updated."
        );
        else setActionError(result);
      }}>Work on this campaign</button>
      {bindingMessage && <p role="status">{bindingMessage}</p>}
      {actionError && <ErrorMessage result={actionError} />}

      <section>
        <h3>Authoring checklist</h3>
        <button onClick={async () => {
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
          <button disabled={!selectedRecipe} onClick={async () => {
            setActionError(null);
            const result = await getAuthoringGuidance(campaign.campaign_id, selectedRecipe);
            if (result.kind === "ok") setGuidance(result.data);
            else setActionError(result);
          }}>Prepare MCP brief</button>
          {guidance.brief && <><pre>{guidance.brief}</pre>
            <p>This brief creates no candidate and authors no MQL5 in the browser.</p></>}
        </>}
      </section>

      {comparisonState.loading && <Loading />}
      {!comparisonState.loading && comparisonState.kind !== "ok" && (
        <ErrorMessage result={comparisonState} />
      )}
      {!comparisonState.loading && comparisonState.kind === "ok" && (
        <CampaignComparison comparison={comparisonState.data} />
      )}
    </div>
  );
}
