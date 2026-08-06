import { Link } from "react-router-dom";
import { useCampaigns, useResearchBinding } from "../api/hooks";
import { Loading } from "../components/Loading";
import { ErrorMessage } from "../components/ErrorMessage";
import { EmptyState } from "../components/EmptyState";
import type { CampaignResponse } from "../api/types";

/** Which campaign the NEXT research session will bind to.
 *
 * WHY IT IS HERE: this is where an operator chooses what to work on, and
 * the binding is the thing that decides whether that choice reaches the
 * tooling. Until now the only way to see it was to open a JSON file by
 * hand.
 *
 * IT REPORTS A FILE, NEVER A LAUNCHER OUTCOME, and that distinction is
 * the whole correctness of the wording. The binding supplies DEFAULTS
 * for flags an invocation OMITS: `_apply_active_binding_or_exit()`
 * returns without opening the file when nothing is missing, and
 * `merge_into()` never overwrites a flag that was passed. So a
 * `.mcp.json` carrying the seven research flags neither reads this file
 * nor is affected by it. A first version of this panel announced that an
 * empty binding would make "the next research session refuse to start",
 * which is false for exactly that invocation, and announced the bound
 * campaign as a certainty when an explicit `--campaign-id` outranks it.
 *
 * It also says nothing about what a RUNNING session is serving, and
 * deliberately prescribes no remedy: whether a respawn suffices or the
 * session must be reopened depends on whether that session's own
 * `.mcp.json` carries the flags, which this panel cannot see. The two
 * backend docs that describe it each assume a different answer.
 *
 * DEGRADES, NEVER BLOCKS: the campaign list is what this page exists for,
 * so an unreachable binding renders an alert of its own and nothing
 * more. */
export function ResearchBinding() {
  const state = useResearchBinding();

  // NO SECOND SPINNER. This panel is one line of supplementary context
  // beside the list the page exists for, and two spinners racing on one
  // screen is noise rather than information -- it renders nothing until
  // it has something to say. An ERROR still shows, because a binding
  // that cannot be read is exactly the thing this panel exists to
  // surface.
  if (state.loading) return null;
  if (state.kind !== "ok") return <ErrorMessage result={state} />;

  const binding = state.data;
  if (binding.campaign_id === null) {
    return (
      <p>
        No campaign is declared in <code>{binding.path}</code>. A research session that does not
        pass <code>--campaign-id</code> itself will refuse to start.
      </p>
    );
  }

  // Named for what it is, not `window` -- which shadowed the global for
  // the whole component body.
  const evidenceWindow =
    binding.from_date && binding.to_date ? `${binding.from_date} → ${binding.to_date}` : null;

  return (
    <p>
      A research session that does not name its own campaign will bind to{" "}
      <strong>{binding.campaign_id}</strong>
      {binding.symbol && binding.period ? ` (${binding.symbol} ${binding.period})` : null}
      {evidenceWindow ? `, evidence window ${evidenceWindow}` : null}
      {", declared in "}
      <code>{binding.path}</code>.
    </p>
  );
}

export function CampaignsListPage() {
  const state = useCampaigns();

  return (
    <>
      <ResearchBinding />
      {state.loading ? (
        <Loading />
      ) : state.kind !== "ok" ? (
        <ErrorMessage result={state} />
      ) : state.data.length === 0 ? (
        <EmptyState />
      ) : (
        <CampaignList campaigns={state.data} />
      )}
    </>
  );
}

function CampaignList({ campaigns }: { campaigns: CampaignResponse[] }) {
  return (
    <ul>
      {campaigns.map((campaign) => (
        <li key={campaign.id}>
          <Link to={`/campaigns/${encodeURIComponent(campaign.campaign_id)}`}>
            {campaign.campaign_id} ({campaign.state})
          </Link>
        </li>
      ))}
    </ul>
  );
}
