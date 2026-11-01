import { useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { useCampaigns, useResearchBinding } from "../api/hooks";
import { Loading } from "../components/Loading";
import { ErrorMessage } from "../components/ErrorMessage";
import type { CampaignResponse } from "../api/types";
import { OosEvidence, outcomeLabel } from "../components/OosEvidence";

const CAMPAIGNS_PER_PAGE = 25;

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
    <div className="page-stack">
      <section aria-labelledby="campaigns-heading">
        <h2 id="campaigns-heading">Campaigns</h2>
        <p>Browse persisted campaign context. Open a campaign to inspect its results.</p>
        {state.loading ? (
          <Loading />
        ) : state.kind !== "ok" ? (
          <ErrorMessage result={state} />
        ) : state.data.length === 0 ? (
          <p>No campaigns are available.</p>
        ) : (
          <CampaignList campaigns={state.data} />
        )}
      </section>
      <section aria-label="Research binding context">
        <ResearchBinding />
      </section>
    </div>
  );
}

function CampaignList({ campaigns }: { campaigns: CampaignResponse[] }) {
  const [search, setSearch] = useState("");
  const [selectedState, setSelectedState] = useState("");
  const [page, setPage] = useState(1);
  const stateOf = (campaign: CampaignResponse) => campaign.oos_outcome?.positive_inconclusive ? "CANDIDATE_POSITIVE_INCONCLUSIVE" : campaign.state;
  const states = useMemo(() => [...new Set(campaigns.map(stateOf))], [campaigns]);
  const matchingCampaigns = useMemo(
    () => campaigns.filter((campaign) => (
      campaign.campaign_id.toLocaleLowerCase().includes(search.toLocaleLowerCase())
      && (selectedState === "" || stateOf(campaign) === selectedState)
    )),
    [campaigns, search, selectedState],
  );
  const pageCount = Math.max(1, Math.ceil(matchingCampaigns.length / CAMPAIGNS_PER_PAGE));
  const currentPage = Math.min(page, pageCount);
  const first = (currentPage - 1) * CAMPAIGNS_PER_PAGE;
  const visibleCampaigns = matchingCampaigns.slice(first, first + CAMPAIGNS_PER_PAGE);
  const rangeStart = matchingCampaigns.length === 0 ? 0 : first + 1;
  const rangeEnd = first + visibleCampaigns.length;

  function updateSearch(value: string) {
    setSearch(value);
    setPage(1);
  }

  function updateState(value: string) {
    setSelectedState(value);
    setPage(1);
  }

  function clearFilters() {
    setSearch("");
    setSelectedState("");
    setPage(1);
  }

  return (
    <div className="campaign-list">
      <div className="campaign-toolbar">
        <label>
          Campaign ID search
          <input
            value={search}
            onChange={(event) => updateSearch(event.target.value)}
            type="search"
          />
        </label>
        <label>
          State
          <select value={selectedState} onChange={(event) => updateState(event.target.value)}>
            <option value="">All states</option>
            {states.map((state) => <option key={state} value={state}>{state === "CANDIDATE_POSITIVE_INCONCLUSIVE" ? "Positivo no concluyente" : state}</option>)}
          </select>
        </label>
        <button type="button" onClick={clearFilters}>Clear filters</button>
      </div>
      <p aria-live="polite">
        Showing {rangeStart}-{rangeEnd} of {matchingCampaigns.length} matching campaigns ({campaigns.length} loaded)
      </p>
      {matchingCampaigns.length === 0 ? (
        <p>No campaigns match the current filters.</p>
      ) : (
        <div className="campaign-table-wrap" tabIndex={0} aria-label="Campaign results">
          <table className="campaign-table">
            <caption>Persisted campaign context</caption>
            <thead>
              <tr>
                <th scope="col">Campaign ID / open details</th>
                <th scope="col">Operational state</th>
                <th scope="col">Created (UTC)</th>
                <th scope="col">Training (UTC)</th>
                <th scope="col">Validation (UTC)</th>
                <th scope="col">OOS (UTC)</th>
              </tr>
            </thead>
            <tbody>
              {visibleCampaigns.map((campaign) => (
                <tr key={campaign.id}>
                  <th scope="row"><Link to={`/campaigns/${encodeURIComponent(campaign.campaign_id)}`}>{campaign.campaign_id}</Link></th>
                  <td>{stateOf(campaign) === "CANDIDATE_POSITIVE_INCONCLUSIVE" ? outcomeLabel(stateOf(campaign), campaign.oos_outcome) : campaign.state}<OosEvidence outcome={campaign.oos_outcome} advisory={campaign.oos_sample_advisory} /></td>
                  <td>{campaign.created_at_utc}</td>
                  <td>{campaign.train_start_utc} → {campaign.train_end_utc}</td>
                  <td>{campaign.validation_start_utc} → {campaign.validation_end_utc}</td>
                  <td>{campaign.oos_start_utc} → {campaign.oos_end_utc}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      <nav className="campaign-pagination" aria-label="Campaign pagination">
        <button type="button" onClick={() => setPage(currentPage - 1)} disabled={currentPage === 1}>Previous</button>
        <span>Page {currentPage} of {pageCount}</span>
        <button type="button" onClick={() => setPage(currentPage + 1)} disabled={currentPage === pageCount}>Next</button>
      </nav>
    </div>
  );
}
