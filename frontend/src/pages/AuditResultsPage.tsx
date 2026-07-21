import { useAuditResults } from "../api/hooks";
import { Loading } from "../components/Loading";
import { ErrorMessage } from "../components/ErrorMessage";
import { EmptyState } from "../components/EmptyState";
import { KeyValueTable } from "../components/KeyValueTable";

export function AuditResultsPage() {
  const state = useAuditResults();

  if (state.loading) return <Loading />;
  if (state.kind !== "ok") return <ErrorMessage result={state} />;
  if (state.data.length === 0) return <EmptyState />;

  return (
    <ul>
      {state.data.map((audit) => (
        <li key={audit.id}>
          <KeyValueTable data={audit as unknown as Record<string, unknown>} />
        </li>
      ))}
    </ul>
  );
}
