import type { MetricProjection, StageProjection } from "../api/types";

const PERCENTILES = ["50", "80", "90", "95"] as const;
const PERCENTILE_SOURCES = new Map(PERCENTILES.flatMap((percentile) => [
  [`monte_carlo_results.result_json.dd_p${percentile}`, percentile],
  [`legacy.monte_carlo_result.result.dd_p${percentile}`, percentile],
]));
const OBSERVED_SOURCES = new Set([
  "monte_carlo_results.real_max_drawdown",
  "legacy.monte_carlo_result.real_max_drawdown",
]);

function finiteValue(metric: MetricProjection | undefined): number | null {
  return typeof metric?.value === "number" && Number.isFinite(metric.value)
    ? metric.value
    : null;
}

function percentileMetric(metrics: MetricProjection[], percentile: string) {
  return metrics.find((metric) => PERCENTILE_SOURCES.get(metric.provenance) === percentile);
}

function unavailableMessage(status: StageProjection["status"]): string | null {
  if (status === "not_reached") {
    return "Monte Carlo was not reached; no percentile chart is available.";
  }
  if (status === "unavailable") {
    return "Monte Carlo summary evidence is unavailable for this record.";
  }
  if (status === "inconclusive") {
    return "Monte Carlo evidence is inconclusive; no percentile chart is available.";
  }
  return null;
}

// The plot's own frame width, and the margin inside which a centred label would
// run past the viewBox edge and be clipped. The labels follow the marker instead of
// the marker moving, so every value, key and drawn position stays as projected.
const PLOT_WIDTH = 520;
const LABEL_EDGE = 100;

export function MonteCarloDrawdownChart({ stage }: { stage: StageProjection }) {
  const statusMessage = unavailableMessage(stage.status);
  if (statusMessage) return <p>{statusMessage}</p>;

  const points = PERCENTILES.flatMap((percentile) => {
    const metric = percentileMetric(stage.metrics, percentile);
    const value = finiteValue(metric);
    return value === null ? [] : [{ percentile, value, unit: metric?.unit ?? null }];
  });
  if (points.length === 0) {
    return <p>No persisted Monte Carlo drawdown percentiles are available to plot.</p>;
  }

  const observedMetric = stage.metrics.find((metric) =>
    OBSERVED_SOURCES.has(metric.provenance),
  );
  const observed = finiteValue(observedMetric);
  const units = new Set(points.map((point) => point.unit)
    .concat(observed === null ? [] : [observedMetric?.unit ?? null])
    .filter((unit): unit is string => unit !== null));
  if (units.size > 1) {
    return <p>Monte Carlo drawdown values use mixed units and cannot share one truthful scale.</p>;
  }
  const unit = [...units][0];
  const values = points.map((point) => point.value).concat(observed ?? []);
  const minimum = Math.min(0, ...values);
  const maximum = Math.max(0, ...values);
  const span = maximum - minimum || 1;
  const x = (value: number) => 35 + ((value - minimum) / span) * 450;
  // A centred label at either extreme extends past the viewBox and loses its
  // leading or trailing characters; the anchor follows the marker so the whole
  // string stays visible.
  const labelAnchor = (marker: number): "start" | "middle" | "end" =>
    marker < LABEL_EDGE ? "start" : marker > PLOT_WIDTH - LABEL_EDGE ? "end" : "middle";
  const groups = points.reduce<typeof points[]>((result, point) => {
    const last = result.at(-1);
    if (last && Math.abs(x(last[0].value) - x(point.value)) < 30) last.push(point);
    else result.push([point]);
    return result;
  }, []);
  const legacy = stage.metrics.some((metric) => metric.provenance.startsWith("legacy."));
  const partial = points.length < PERCENTILES.length;

  return (
    <figure>
      <div
        className="monte-carlo-drawdown-scroll"
        role="group"
        tabIndex={0}
        aria-label="Retained drawdown percentile chart"
      >
      <svg
        role="img"
        aria-label="Monte Carlo realized-balance drawdown percentiles"
        viewBox="0 0 520 145"
      >
        <title>Monte Carlo realized-balance drawdown percentiles</title>
        <line x1="35" x2="485" y1="74" y2="74" stroke="currentColor" strokeWidth="2" />
        {groups.map((group, index) => {
          const markerX = group.reduce((sum, point) => sum + x(point.value), 0) / group.length;
          const labelY = index % 2 === 0 ? 48 : 34;
          return (
            <g key={group.map((point) => point.percentile).join("-")}>
              <line className="monte-carlo-drawdown-projection" x1={markerX} x2={markerX} y1="64" y2="84" strokeWidth="3" />
              <text x={markerX} y={labelY} textAnchor={labelAnchor(markerX)}>{group.map((point) => `p${point.percentile}`).join(" / ")}</text>
              <text x={markerX} y="104" textAnchor={labelAnchor(markerX)}>{[...new Set(group.map((point) => point.value))].join(" / ")}</text>
            </g>
          );
        })}
        {observed !== null && (
          <g>
            <line className="monte-carlo-drawdown-observed" x1={x(observed)} x2={x(observed)} y1="56" y2="92" strokeWidth="3" />
            <text x={x(observed)} y="124" textAnchor={labelAnchor(x(observed))}>Observed {observed}</text>
          </g>
        )}
      </svg>
      </div>
      <figcaption>
        {unit ? `Unit: ${unit}. ` : "Unit was not persisted. "}
        {legacy ? "Legacy summary. " : ""}
        {partial ? "Partial summary: only persisted percentile rungs are shown. " : ""}
        These are persisted distribution percentiles, not simulation paths. Missing percentiles
        are not interpolated, and no equity cone is synthesized.
        {observed === null ? " Observed realized-balance drawdown is unavailable." : ""}
      </figcaption>
    </figure>
  );
}
