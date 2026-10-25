import { useId, useMemo, useState } from "react";
import type { ApiState } from "../api/hooks";
import type { MonteCarloVisualizationArtifact, MonteCarloVisualizationResponse } from "../api/types";
import { ErrorMessage } from "./ErrorMessage";
import { Loading } from "./Loading";
import "../styles/table-captions.css";

const WIDTH = 760;
const HEIGHT = 300;
const PAD_LEFT = 68;
const PAD_RIGHT = 24;
const PAD_TOP = 36;
const PAD_BOTTOM = 52;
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

function tickValues(first: number, last: number, targetCount: number): number[] {
  if (first === last) return [first];
  return Array.from({ length: targetCount }, (_, index) =>
    first + ((last - first) * index) / (targetCount - 1));
}

function formatTick(value: number): string {
  return Number.isInteger(value) ? String(value) : String(Number(value.toPrecision(6)));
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
  const instanceId = useId().replaceAll(":", "");
  const titleId = `monte-carlo-chart-title-${instanceId}`;
  const descriptionId = `monte-carlo-chart-description-${instanceId}`;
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
    if (low === high) {
      const padding = Math.max(Math.abs(low) * 0.05, 0.5);
      low -= padding;
      high += padding;
    }
    const span = high - low;
    const lastStep = artifact.step_axis.at(-1) ?? 0;
    const plotWidth = WIDTH - PAD_LEFT - PAD_RIGHT;
    const plotHeight = HEIGHT - PAD_TOP - PAD_BOTTOM;
    const x = (step: number) => PAD_LEFT + (step / (lastStep || 1)) * plotWidth;
    const y = (value: number) => HEIGHT - PAD_BOTTOM - ((value - low) / span) * plotHeight;
    const line = (curve: number[]) => curve.map((value, index) =>
      `${x(artifact.step_axis[index])},${y(value)}`).join(" ");
    const band = (lower: number[], upper: number[]) => [
      ...upper.map((value, index) => `${x(artifact.step_axis[index])},${y(value)}`),
      ...lower.map((value, index) => `${x(artifact.step_axis[index])},${y(value)}`).reverse(),
    ].join(" ");
    const xTicks = [...new Set(tickValues(0, lastStep, Math.min(6, Math.max(3, lastStep + 1)))
      .map((value) => Math.round(value)))];
    return {
      low,
      high,
      x,
      y,
      xTicks,
      yTicks: tickValues(low, high, 5),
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
    <section aria-labelledby={`monte-carlo-fan-chart-title-${instanceId}`}>
      <h5 id={`monte-carlo-fan-chart-title-${instanceId}`}>Monte Carlo realized-balance fan chart</h5>
      <figure className="monte-carlo-fan-chart" tabIndex={0} aria-label="Monte Carlo chart scroll region">
        <svg
          role="img"
          aria-labelledby={titleId}
          aria-describedby={descriptionId}
          viewBox={`0 0 ${WIDTH} ${HEIGHT}`}
          width="100%"
        >
          <title id={titleId}>Monte Carlo realized-balance fan chart</title>
          <desc id={descriptionId}>Persisted realized-balance percentiles by trade slot. Values use {artifact.unit}.</desc>
          <defs>
            <pattern id={`monte-carlo-stripes-${instanceId}`} width="6" height="6" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">
              <line x1="0" y1="0" x2="0" y2="6" stroke="currentColor" strokeWidth="2" />
            </pattern>
            <pattern id={`monte-carlo-dots-${instanceId}`} width="6" height="6" patternUnits="userSpaceOnUse">
              <circle cx="2" cy="2" r="1" fill="currentColor" />
            </pattern>
          </defs>
          <g className="monte-carlo-axis" aria-hidden="true">
            <line x1={PAD_LEFT} y1={HEIGHT - PAD_BOTTOM} x2={WIDTH - PAD_RIGHT} y2={HEIGHT - PAD_BOTTOM} />
            <line x1={PAD_LEFT} y1={PAD_TOP} x2={PAD_LEFT} y2={HEIGHT - PAD_BOTTOM} />
            {geometry.xTicks.map((step) => <g key={step}>
              <line x1={geometry.x(step)} y1={HEIGHT - PAD_BOTTOM} x2={geometry.x(step)} y2={HEIGHT - PAD_BOTTOM + 5} />
              <text x={geometry.x(step)} y={HEIGHT - PAD_BOTTOM + 20} textAnchor="middle">{step}</text>
            </g>)}
            {geometry.yTicks.map((value) => <g key={value}>
              <line x1={PAD_LEFT - 5} y1={geometry.y(value)} x2={PAD_LEFT} y2={geometry.y(value)} />
              <text x={PAD_LEFT - 9} y={geometry.y(value) + 4} textAnchor="end">{formatTick(value)}</text>
            </g>)}
            <text x={(PAD_LEFT + WIDTH - PAD_RIGHT) / 2} y={HEIGHT - 9} textAnchor="middle">Persisted trade slot</text>
            <text x="15" y={HEIGHT / 2} textAnchor="middle" transform={`rotate(-90 15 ${HEIGHT / 2})`}>
              Realized balance ({artifact.unit})
            </text>
          </g>
          <polygon className="monte-carlo-band monte-carlo-band-outer" points={geometry.outerBand} aria-hidden="true" />
          <polygon className="monte-carlo-band monte-carlo-band-middle" points={geometry.middleBand} aria-hidden="true" fill={`url(#monte-carlo-stripes-${instanceId})`} />
          <polygon className="monte-carlo-band monte-carlo-band-inner" points={geometry.innerBand} aria-hidden="true" fill={`url(#monte-carlo-dots-${instanceId})`} />
          {showPaths && artifact.representative_paths.map((path, index) => (
            <polyline key={`${path.rank}-${path.simulation_index}`} points={geometry.paths[index]} fill="none" className="monte-carlo-path" />
          ))}
          <polyline points={geometry.median} fill="none" className="monte-carlo-median" />
          <polyline points={geometry.observed} fill="none" className="monte-carlo-observed" />
        </svg>
        <figcaption>
          Persisted realized-balance percentile envelopes, not an inferred confidence claim. Trade slots include flat dropout positions; they are not compressed. Unit: {artifact.unit}. No missing points are interpolated and no paths or equity cone are synthesized.
        </figcaption>
        <ul className="monte-carlo-legend" aria-label="Monte Carlo chart legend">
          <li><span className="monte-carlo-legend-observed" aria-hidden="true" />Observed</li>
          <li><span className="monte-carlo-legend-median" aria-hidden="true" />p50 (dashed line)</li>
          <li><span className="monte-carlo-legend-outer" aria-hidden="true" />p05–p95 (outlined band)</li>
          <li><span className="monte-carlo-legend-middle" aria-hidden="true" />p10–p90 (striped band)</li>
          <li><span className="monte-carlo-legend-inner" aria-hidden="true" />p25–p75 (dotted band)</li>
          {showPaths && <li><span className="monte-carlo-legend-path" aria-hidden="true" />Representative paths (thin line)</li>}
        </ul>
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
      <div className="monte-carlo-values-wrap" role="group" tabIndex={0} aria-label="Monte Carlo values scroll region">
        <table aria-label="Monte Carlo values by balance step">
          <caption className="table-caption-hidden">Monte Carlo values by balance step</caption>
          <thead><tr><th scope="col">Balance step</th><th scope="col">Observed</th><th scope="col">p05</th><th scope="col">p10</th><th scope="col">p25</th><th scope="col">p50</th><th scope="col">p75</th><th scope="col">p90</th><th scope="col">p95</th></tr></thead>
          <tbody>{artifact.step_axis.slice(valuesStart, valuesEnd).map((step, offset) => {
            const index = valuesStart + offset;
            return <tr key={step}>
              <th scope="row">{step}</th><td>{artifact.observed[index]}</td><td>{p.p05[index]}</td>
              <td>{p.p10[index]}</td><td>{p.p25[index]}</td><td>{p.p50[index]}</td>
              <td>{p.p75[index]}</td><td>{p.p90[index]}</td><td>{p.p95[index]}</td>
            </tr>;
          })}</tbody>
        </table>
      </div>
      {selectedPath && <section aria-labelledby={`representative-path-values-title-${instanceId}`}>
        <h6 id={`representative-path-values-title-${instanceId}`}>Representative path values</h6>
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
        <div className="monte-carlo-values-wrap" role="group" tabIndex={0} aria-label="Representative Monte Carlo path values scroll region">
          <table aria-label={`Representative Monte Carlo path rank ${selectedPath.rank}`}>
            <caption className="table-caption-hidden">Representative Monte Carlo path rank {selectedPath.rank}</caption>
            <thead><tr><th scope="col">Balance step</th><th scope="col">Persisted value</th></tr></thead>
            <tbody>{artifact.step_axis.slice(pathStart, pathEnd).map((step, offset) => {
              const index = pathStart + offset;
              return <tr key={step}><th scope="row">{step}</th><td>{selectedPath.values[index]}</td></tr>;
            })}</tbody>
          </table>
        </div>
      </section>}
    </section>
  );
}
