import { Link } from "react-router-dom";
import { useCampaigns } from "../api/hooks";
import { Loading } from "../components/Loading";
import { ErrorMessage } from "../components/ErrorMessage";
import { EmptyState } from "../components/EmptyState";

export function CampaignsListPage() {
  const state = useCampaigns();

  if (state.loading) return <Loading />;
  if (state.kind !== "ok") return <ErrorMessage result={state} />;
  if (state.data.length === 0) return <EmptyState />;

  return (
    <ul>
      {state.data.map((campaign) => (
        <li key={campaign.id}>
          <Link to={`/campaigns/${encodeURIComponent(campaign.campaign_id)}`}>
            {campaign.campaign_id} ({campaign.state})
          </Link>
        </li>
      ))}
    </ul>
  );
}
