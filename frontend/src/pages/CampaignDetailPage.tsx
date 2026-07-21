import { Link, useParams } from "react-router-dom";
import { useCampaign, useCandidates } from "../api/hooks";
import { Loading } from "../components/Loading";
import { ErrorMessage } from "../components/ErrorMessage";
import { EmptyState } from "../components/EmptyState";
import { KeyValueTable } from "../components/KeyValueTable";

export function CampaignDetailPage() {
  const { campaignId } = useParams<{ campaignId: string }>();
  const campaignState = useCampaign(campaignId ?? "");
  const candidatesState = useCandidates(campaignId ?? "");

  if (campaignState.loading) return <Loading />;
  if (campaignState.kind !== "ok") return <ErrorMessage result={campaignState} />;

  const campaign = campaignState.data;

  return (
    <div>
      <h2>{campaign.campaign_id}</h2>
      <KeyValueTable data={campaign as unknown as Record<string, unknown>} />

      <h3>Candidates</h3>
      {candidatesState.loading && <Loading />}
      {!candidatesState.loading && candidatesState.kind !== "ok" && (
        <ErrorMessage result={candidatesState} />
      )}
      {!candidatesState.loading && candidatesState.kind === "ok" && candidatesState.data.length === 0 && (
        <EmptyState />
      )}
      {!candidatesState.loading && candidatesState.kind === "ok" && candidatesState.data.length > 0 && (
        <ul>
          {candidatesState.data.map((candidate) => (
            <li key={candidate.id}>
              <Link to={`/candidates/${encodeURIComponent(candidate.candidate_id)}`}>
                {candidate.candidate_id} ({candidate.state})
              </Link>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
