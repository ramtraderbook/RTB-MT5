import { useState } from "react";
import type { ApiState } from "../api/hooks";
import type { MonteCarloVisualizationArtifact, MonteCarloVisualizationResponse } from "../api/types";
import { ErrorMessage } from "./ErrorMessage";
import { Loading } from "./Loading";

const WIDTH = 760;
const HEIGHT = 300;
const PAD = 40;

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
  const p = artifact.percentiles;

  return (
    <section aria-labelledby="monte-carlo-fan-chart-title">
      <h5 id="monte-carlo-fan-chart-title">Monte Carlo realized-balance fan chart</h5>
      <figure>
        <svg role="img" aria-label="Monte Carlo realized-balance fan chart" viewBox={`0 0 ${WIDTH} ${HEIGHT}`} width="100%">
          <title>Persisted Monte Carlo realized-balance percentiles by trade slot</title>
          <polygon points={band(p.p05, p.p95)} fill="#dbeafe" aria-label="p05–p95 band" />
          <polygon points={band(p.p10, p.p90)} fill="#bfdbfe" aria-label="p10–p90 band" />
          <polygon points={band(p.p25, p.p75)} fill="#93c5fd" aria-label="p25–p75 band" />
          {showPaths && artifact.representative_paths.map((path) => (
            <polyline key={`${path.rank}-${path.simulation_index}`} points={line(path.values)} fill="none" stroke="#64748b" strokeWidth="1" opacity="0.45" />
          ))}
          <polyline points={line(p.p50)} fill="none" stroke="#1d4ed8" strokeWidth="3" />
          <polyline points={line(artifact.observed)} fill="none" stroke="#b45309" strokeWidth="3" />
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
      <table aria-label="Monte Carlo values by trade slot">
        <thead><tr><th>Trade slot</th><th>Observed</th><th>p05</th><th>p10</th><th>p25</th><th>p50</th><th>p75</th><th>p90</th><th>p95</th></tr></thead>
        <tbody>{artifact.step_axis.map((step, index) => <tr key={step}>
          <th>{step}</th><td>{artifact.observed[index]}</td><td>{p.p05[index]}</td>
          <td>{p.p10[index]}</td><td>{p.p25[index]}</td><td>{p.p50[index]}</td>
          <td>{p.p75[index]}</td><td>{p.p90[index]}</td><td>{p.p95[index]}</td>
        </tr>)}</tbody>
      </table>
      {artifact.representative_paths.length > 0 && <table aria-label="Representative Monte Carlo paths">
        <thead><tr><th>Rank</th><th>Simulation index</th><th>Persisted values</th></tr></thead>
        <tbody>{artifact.representative_paths.map((path) => <tr key={`${path.rank}-${path.simulation_index}`}>
          <th>{path.rank}</th><td>{path.simulation_index}</td><td>{path.values.join(", ")}</td>
        </tr>)}</tbody>
      </table>}
    </section>
  );
}
