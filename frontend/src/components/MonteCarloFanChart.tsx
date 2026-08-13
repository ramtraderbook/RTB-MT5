import { useMemo, useState } from "react";
import type { ApiState } from "../api/hooks";
import type { MonteCarloVisualizationArtifact, MonteCarloVisualizationResponse } from "../api/types";
import { ErrorMessage } from "./ErrorMessage";
import { Loading } from "./Loading";

const WIDTH = 760;
const HEIGHT = 300;
const PAD = 40;
const TEXT_PAGE_SIZE = 100;

type PageControlsProps = {
  label: string;
  page: number;
  pageCount: number;
  firstItem: number;
  lastItem: number;
  totalItems: number;
  onPageChange: (page: number) => void;
};

function PageControls({
  label,
  page,
  pageCount,
  firstItem,
  lastItem,
  totalItems,
  onPageChange,
}: PageControlsProps) {
  return <nav aria-label={`${label} pagination`}>
    <p aria-live="polite">
      Showing {firstItem + 1}–{lastItem} of {totalItems}. Page {page + 1} of {pageCount}.
    </p>
    <button type="button" disabled={page === 0} onClick={() => onPageChange(page - 1)}>
      Previous {label} page
    </button>
    <button
      type="button"
      disabled={page === pageCount - 1}
      onClick={() => onPageChange(page + 1)}
    >
      Next {label} page
    </button>
  </nav>;
}

export function MonteCarloVisualizationState({
  state,
}: { state: ApiState<MonteCarloVisualizationResponse> }) {
  if (state.loading) return <Loading />;
  if (state.kind !== "ok") return <ErrorMessage result={state} />;
  if (state.data.status === "available" && state.data.artifact) {
    return <MonteCarloFanChart artifact={state.data.artifact} />;
  }
  return <p role="status">
    Monte Carlo fan-chart evidence is {state.data.status.replaceAll("_", " ")}.
    {state.data.reason ? ` ${state.data.reason}` : ""}
  </p>;
}

export function MonteCarloFanChart({ artifact }: { artifact: MonteCarloVisualizationArtifact }) {
  const [showPaths, setShowPaths] = useState(false);
  const [valuesPage, setValuesPage] = useState(0);
  const [pathPage, setPathPage] = useState(0);
  const [selectedPathIndex, setSelectedPathIndex] = useState(0);
  const p = artifact.percentiles;
  const geometry = useMemo(() => {
    const curves = [artifact.observed, ...Object.values(artifact.percentiles),
      ...artifact.representative_paths.map((path) => path.values)];
    let low = Number.POSITIVE_INFINITY;
    let high = Number.NEGATIVE_INFINITY;
    for (const curve of curves) {
      for (const value of curve) {
        if (value < low) low = value;
        if (value > high) high = value;
      }
    }
    const span = high - low || 1;
    const lastStep = artifact.step_axis.at(-1) ?? 0;
    const x = (step: number) => PAD + (step / (lastStep || 1)) * (WIDTH - PAD * 2);
    const y = (value: number) => HEIGHT - PAD - ((value - low) / span) * (HEIGHT - PAD * 2);
    const line = (curve: number[]) => curve.map((value, index) =>
      `${x(artifact.step_axis[index])},${y(value)}`).join(" ");
    const band = (lower: number[], upper: number[]) => [
      ...upper.map((value, index) => `${x(artifact.step_axis[index])},${y(value)}`),
      ...lower.map((value, index) => `${x(artifact.step_axis[index])},${y(value)}`).reverse(),
    ].join(" ");
    return {
      outerBand: band(p.p05, p.p95),
      middleBand: band(p.p10, p.p90),
      innerBand: band(p.p25, p.p75),
      median: line(p.p50),
      observed: line(artifact.observed),
      paths: artifact.representative_paths.map((path) => line(path.values)),
    };
  }, [artifact, p]);
  const pageCount = Math.ceil(artifact.step_axis.length / TEXT_PAGE_SIZE);
  const boundedValuesPage = Math.min(valuesPage, pageCount - 1);
  const valuesStart = boundedValuesPage * TEXT_PAGE_SIZE;
  const valuesEnd = Math.min(valuesStart + TEXT_PAGE_SIZE, artifact.step_axis.length);
  const selectedPath = artifact.representative_paths[
    Math.min(selectedPathIndex, artifact.representative_paths.length - 1)
  ];
  const boundedPathPage = Math.min(pathPage, pageCount - 1);
  const pathStart = boundedPathPage * TEXT_PAGE_SIZE;
  const pathEnd = Math.min(pathStart + TEXT_PAGE_SIZE, artifact.step_axis.length);

  return (
    <section aria-labelledby="monte-carlo-fan-chart-title">
      <h5 id="monte-carlo-fan-chart-title">Monte Carlo realized-balance fan chart</h5>
      <figure>
        <svg role="img" aria-label="Monte Carlo realized-balance fan chart" viewBox={`0 0 ${WIDTH} ${HEIGHT}`} width="100%">
          <title>Persisted Monte Carlo realized-balance percentiles by trade slot</title>
          <polygon points={geometry.outerBand} fill="#dbeafe" aria-label="p05–p95 band" />
          <polygon points={geometry.middleBand} fill="#bfdbfe" aria-label="p10–p90 band" />
          <polygon points={geometry.innerBand} fill="#93c5fd" aria-label="p25–p75 band" />
          {showPaths && artifact.representative_paths.map((path, index) => (
            <polyline key={`${path.rank}-${path.simulation_index}`} points={geometry.paths[index]} fill="none" stroke="#64748b" strokeWidth="1" opacity="0.45" />
          ))}
          <polyline points={geometry.median} fill="none" stroke="#1d4ed8" strokeWidth="3" />
          <polyline points={geometry.observed} fill="none" stroke="#b45309" strokeWidth="3" />
          <text x={PAD} y={20}>Observed</text><text x={PAD + 85} y={20}>p50</text>
        </svg>
        <figcaption>
          Shaded persisted intervals: p05–p95, p10–p90, and p25–p75. The solid lines are
          the persisted observed balance and p50. Trade slots include flat dropout positions;
          they are not compressed. Unit: {artifact.unit}. No missing points are interpolated
          and no paths or equity cone are synthesized.
        </figcaption>
      </figure>
      {artifact.representative_paths.length > 0 && <label>
        <input type="checkbox" checked={showPaths} onChange={(event) => setShowPaths(event.target.checked)} />
        Show {artifact.representative_paths.length} persisted representative sample paths
      </label>}
      <details>
        <summary>Visualization provenance</summary>
        <dl>
          <dt>Schema</dt><dd>Schema version {artifact.schema_version}</dd>
          <dt>Seed</dt><dd>{artifact.provenance.seed}</dd>
          <dt>Engine</dt><dd>{artifact.provenance.engine_version}</dd>
          <dt>NumPy</dt><dd>{artifact.provenance.numpy_version}</dd>
          <dt>Input SHA-256</dt><dd><code>{artifact.provenance.input_sha256}</code></dd>
          <dt>Configuration</dt><dd><code>{JSON.stringify(artifact.provenance.config)}</code></dd>
        </dl>
      </details>
      <p>Balance step 0 is the initial balance; every later step follows one persisted trade slot.</p>
      <PageControls
        label="Monte Carlo values"
        page={boundedValuesPage}
        pageCount={pageCount}
        firstItem={valuesStart}
        lastItem={valuesEnd}
        totalItems={artifact.step_axis.length}
        onPageChange={setValuesPage}
      />
      <table aria-label="Monte Carlo values by balance step">
        <thead><tr><th>Balance step</th><th>Observed</th><th>p05</th><th>p10</th><th>p25</th><th>p50</th><th>p75</th><th>p90</th><th>p95</th></tr></thead>
        <tbody>{artifact.step_axis.slice(valuesStart, valuesEnd).map((step, offset) => {
          const index = valuesStart + offset;
          return <tr key={step}>
            <th scope="row">{step}</th><td>{artifact.observed[index]}</td><td>{p.p05[index]}</td>
            <td>{p.p10[index]}</td><td>{p.p25[index]}</td><td>{p.p50[index]}</td>
            <td>{p.p75[index]}</td><td>{p.p90[index]}</td><td>{p.p95[index]}</td>
          </tr>;
        })}</tbody>
      </table>
      {selectedPath && <section aria-labelledby="representative-path-values-title">
        <h6 id="representative-path-values-title">Representative path values</h6>
        <label>
          Persisted path
          <select
            aria-label="Representative Monte Carlo path"
            value={selectedPathIndex}
            onChange={(event) => setSelectedPathIndex(Number(event.target.value))}
          >
            {artifact.representative_paths.map((path, index) => <option key={`${path.rank}-${path.simulation_index}`} value={index}>
              Rank {path.rank}, simulation {path.simulation_index}
            </option>)}
          </select>
        </label>
        <PageControls
          label="representative path values"
          page={boundedPathPage}
          pageCount={pageCount}
          firstItem={pathStart}
          lastItem={pathEnd}
          totalItems={artifact.step_axis.length}
          onPageChange={setPathPage}
        />
        <table aria-label={`Representative Monte Carlo path rank ${selectedPath.rank}`}>
          <thead><tr><th>Balance step</th><th>Persisted value</th></tr></thead>
          <tbody>{artifact.step_axis.slice(pathStart, pathEnd).map((step, offset) => {
            const index = pathStart + offset;
            return <tr key={step}><th scope="row">{step}</th><td>{selectedPath.values[index]}</td></tr>;
          })}</tbody>
        </table>
      </section>}
    </section>
  );
}
