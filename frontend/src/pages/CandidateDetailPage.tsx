import { Link, useParams } from "react-router-dom";
import { useCandidate } from "../api/hooks";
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
    </div>
  );
}
