import { Link, useParams } from "react-router-dom";
import { useCandidate } from "../api/hooks";
import { Loading } from "../components/Loading";
import { ErrorMessage } from "../components/ErrorMessage";
import { KeyValueTable } from "../components/KeyValueTable";
import { JsonBlock } from "../components/JsonBlock";

function isScalar(value: unknown): boolean {
  return value === null || typeof value !== "object";
}

/** Renders one robustness-evidence block: scalar fields as a key/value
 * table, dict/list fields via `JsonBlock`, `null` block marked "not
 * reached" (spec `frontend-shell`, "Candidate detail with 4-block
 * evidence chain"). */
function EvidenceBlock({ title, data }: { title: string; data: Record<string, unknown> | null }) {
  if (data === null) {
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

      <EvidenceBlock
        title="OOS result"
        data={candidate.oos_result as unknown as Record<string, unknown> | null}
      />
      <EvidenceBlock
        title="Walk-forward result"
        data={candidate.walk_forward_result as unknown as Record<string, unknown> | null}
      />
      <EvidenceBlock
        title="Sensitivity result"
        data={candidate.sensitivity_result as unknown as Record<string, unknown> | null}
      />
      <EvidenceBlock
        title="Monte Carlo result"
        data={candidate.monte_carlo_result as unknown as Record<string, unknown> | null}
      />
    </div>
  );
}
