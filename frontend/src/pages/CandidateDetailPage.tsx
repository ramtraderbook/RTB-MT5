import { Link, useParams } from "react-router-dom";
import { useCandidate, useReports } from "../api/hooks";
import { reportHref } from "../api/reports";
import type { ReportResponse } from "../api/types";
import { Loading } from "../components/Loading";
import { ErrorMessage } from "../components/ErrorMessage";
import { KeyValueTable } from "../components/KeyValueTable";
import { JsonBlock } from "../components/JsonBlock";

function isScalar(value: unknown): boolean {
  return value === null || typeof value !== "object";
}

/** Renders one evidence block: scalar fields as a key/value table,
 * dict/list fields via `JsonBlock`, an ABSENT block marked "not reached"
 * (spec `frontend-shell`, "Candidate detail with 4-block evidence chain"
 * — extended to 5 blocks by `phase-8-round2` R2-F1, which added the
 * optimization stage the chain had been silently missing).
 *
 * `phase-8-round2`: "absent" means `null` OR `undefined`, and the prop type
 * says so. The contract guard in `api/guards.ts` now rejects a response
 * missing an evidence key before it ever reaches this component, but this
 * is the second half of that defense: `data === null` alone let a MISSING
 * field (`undefined`, which is `!== null`) fall through to
 * `Object.entries(undefined)`, which throws a TypeError. A block the
 * backend did not send is semantically the same as one it sent as `null` —
 * the candidate has not reached that gate — so render it identically
 * instead of taking down the view.
 *
 * Exported so that second half can be tested directly: the fetch-boundary
 * guard now stops such a body before the page ever mounts, so the only
 * honest way to prove this branch works is to render the component with it. */
export function EvidenceBlock<T extends object>({
  title,
  data,
}: {
  title: string;
  data: T | null | undefined;
}) {
  if (data === null || data === undefined) {
    return (
      <section>
        <h3>{title}</h3>
        <p>not reached</p>
      </section>
    );
  }

  const entries = Object.entries(data);
  const scalarEntries = Object.fromEntries(entries.filter(([, value]) => isScalar(value)));
  const complexEntries = entries.filter(([, value]) => !isScalar(value));

  return (
    <section>
      <h3>{title}</h3>
      <KeyValueTable data={scalarEntries} />
      {complexEntries.map(([key, value]) => (
        <div key={key}>
          <h4>{key}</h4>
          <JsonBlock value={value} />
        </div>
      ))}
    </section>
  );
}

/** This candidate's own generated reports.
 *
 * WHY IT EXISTS: the shell and the reports were two disconnected
 * surfaces. An operator created a campaign here, drove it, and then had
 * to know that a separate static page existed at another URL to see a
 * single measurement. Nothing in the app linked to it.
 *
 * MATCHED BY DIRECTORY, exactly. `ReportWriter` keys a report's output
 * directory on `RunIdentity.slug`, which for a driven run IS the
 * candidate id; `rtb.identifiers` requires ASCII at the three PRODUCTION
 * creation surfaces, and a minted id is a strict subset of what the slug
 * sanitiser passes through, so there the slug is the id unchanged and
 * equality is sound. No prefix or fuzzy match, because a report attributed to the
 * wrong candidate is worse than one an operator has to go and find.
 *
 * WHAT IT DELIBERATELY DOES NOT SHOW: the design-phase runs (smoke,
 * semantic verification). Those live under a DIFFERENT directory -- the
 * design or campaign id, one character apart from this one -- and this
 * page holds no reliable way to name it. Showing a guess would be worse
 * than showing nothing.
 *
 * OPENED, NOT ROUTED. A report is a self-contained HTML page served by
 * the backend, not a view in this app, so `<a target="_blank">` and not
 * `<Link>`: the operator reads it BESIDE the candidate they are judging,
 * and a same-tab navigation would drop them out of the shell entirely.
 * `rel="noreferrer"` because `target="_blank"` otherwise hands the opened
 * page a live `window.opener`. */
function ReportList({ title, reports }: { title: string; reports: ReportResponse[] }) {
  if (reports.length === 0) return null;
  return (
    <>
      <h4>{title}</h4>
      <ul>
        {reports.map((report) => (
          <li key={report.name}>
            <a href={reportHref(report)} target="_blank" rel="noreferrer">
              {/* THE BASE, not the full recorded stage. `in-sample-ec50`
                  would otherwise read `in-sample-ec50 · ec50`, repeating
                  the variant the next span already carries -- the same
                  split the index page makes, for the same reason. */}
              {report.stage_base ?? report.stage ?? report.name}
            </a>
            {report.variant ? <span> · {report.variant}</span> : null}
            {report.generated_at ? <span> · {report.generated_at}</span> : null}
          </li>
        ))}
      </ul>
    </>
  );
}

export function CandidateReports({ candidateId }: { candidateId: string }) {
  const state = useReports();

  // THE HEADING IS UNCONDITIONAL, and every other state nests inside it.
  // A first version returned a bare `<Loading />` before rendering one,
  // so the operator saw a spinner with nothing saying what it was for --
  // and the section vanished entirely from the page while it loaded.
  //
  // DEGRADES, NEVER BLOCKS. The listing is supplementary to this page; an
  // unreachable or malformed one must not replace the candidate evidence
  // the operator came for.
  // `ApiState` is `{loading: true} | ({loading: false} & ApiResult)`, so
  // `kind` alone does not narrow it -- the loading arm has no `kind` at
  // all. Both discriminants, or `strict` rejects the read.
  const mine: ReportResponse[] =
    !state.loading && state.kind === "ok"
      ? state.data.filter((report: ReportResponse) => report.slug === candidateId)
      : [];

  /* TWO BLOCKS, NOT ONE LIST, and this is what `kind` is for. A pipeline
     stage stood behind a gate; an exploratory run is a hand-named tanteo
     that gated nothing. `rtb.api.models.ReportResponse.kind` says the
     shell draws them apart -- a claim that was aspirational until this
     section existed, and that a flat list would have made FALSE.
     Measured on this operator's tree: one candidate holds 66 reports of
     which exactly ONE is a pipeline stage, and the listing is newest
     first, so that one row would have rendered below 65 tanteos. The
     gated block comes first because it is the answer. */
  const gated = mine.filter((report) => report.kind === "pipeline");
  const exploratory = mine.filter((report) => report.kind !== "pipeline");

  return (
    <section>
      <h3>Reports</h3>
      {state.loading ? (
        <Loading />
      ) : state.kind !== "ok" ? (
        <ErrorMessage result={state} />
      ) : mine.length === 0 ? (
        /* WORDED TO WHAT THE FILTER KNOWS. It establishes only that no
           directory is named exactly this candidate id -- not that no
           work was reported. A minted-but-undriven candidate's smoke and
           semantic runs sit under the DESIGN directory, one character
           away, and saying "none have been generated" about that is
           false. */
        <p>No reports are filed under this candidate id.</p>
      ) : (
        <>
          <ReportList title="From the pipeline" reports={gated} />
          <ReportList title="Exploration" reports={exploratory} />
        </>
      )}
    </section>
  );
}

export function CandidateDetailPage() {
  const { candidateId } = useParams<{ candidateId: string }>();
  const state = useCandidate(candidateId ?? "");

  if (state.loading) return <Loading />;
  if (state.kind !== "ok") return <ErrorMessage result={state} />;

  const candidate = state.data;

  return (
    <div>
      <h2>{candidate.candidate_id}</h2>
      <KeyValueTable
        data={{
          id: candidate.id,
          campaign_id: candidate.campaign_id,
          state: candidate.state,
          lineage_strategy_id: candidate.lineage_strategy_id,
          generation: candidate.generation,
          optimization_passes: candidate.optimization_passes,
          parameter_count: candidate.parameter_count,
          complexity_score: candidate.complexity_score,
          created_at_utc: candidate.created_at_utc,
        }}
      />
      <h3>Params</h3>
      <JsonBlock value={candidate.params} />

      {/* Audit pre-fill uses the NUMERIC row id (`candidate.id`), never
          the string `candidateId` route param — see design "Candidate IDs". */}
      <Link to={`/audits/run?candidate_id=${candidate.id}`}>Run audit</Link>

      {/* `phase-8-round2` R2-F1: rendered FIRST because optimization is
          the earliest gate in the chain (`BACKTESTED -> OPTIMIZED`),
          before OOS. `optimization_passes` in the table above is the
          COUNT of passes; this block is the pass that was actually gated
          on — its selected point, objective score and evaluated grid. */}
      <EvidenceBlock title="Optimization result" data={candidate.optimization_result} />
      <EvidenceBlock title="OOS result" data={candidate.oos_result} />
      <EvidenceBlock title="Walk-forward result" data={candidate.walk_forward_result} />
      <EvidenceBlock title="Sensitivity result" data={candidate.sensitivity_result} />
      <EvidenceBlock title="Monte Carlo result" data={candidate.monte_carlo_result} />

      <CandidateReports candidateId={candidate.candidate_id} />
    </div>
  );
}
