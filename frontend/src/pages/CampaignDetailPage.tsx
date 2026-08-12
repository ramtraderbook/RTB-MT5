import { useParams } from "react-router-dom";
import { useCampaign, useCampaignComparison } from "../api/hooks";
import { Loading } from "../components/Loading";
import { ErrorMessage } from "../components/ErrorMessage";
import { KeyValueTable } from "../components/KeyValueTable";
import { CampaignComparison } from "../components/CampaignComparison";

export function CampaignDetailPage() {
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
