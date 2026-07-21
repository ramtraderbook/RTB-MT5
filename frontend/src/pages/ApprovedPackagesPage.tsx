import { Link } from "react-router-dom";
import { usePackages } from "../api/hooks";
import { Loading } from "../components/Loading";
import { ErrorMessage } from "../components/ErrorMessage";
import { EmptyState } from "../components/EmptyState";

export function ApprovedPackagesPage() {
  const state = usePackages();

  if (state.loading) return <Loading />;
  if (state.kind !== "ok") return <ErrorMessage result={state} />;
  if (state.data.length === 0) return <EmptyState />;

  return (
    <ul>
      {state.data.map((pkg) => (
        <li key={pkg.id}>
          <Link to={`/packages/${pkg.id}/audits`}>
            Package #{pkg.id} (candidate {pkg.candidate_id})
          </Link>
        </li>
      ))}
    </ul>
  );
}
