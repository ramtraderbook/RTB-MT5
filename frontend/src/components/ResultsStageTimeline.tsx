import type { StageProjection } from "../api/types";

const label: Record<StageProjection["status"], string> = {
  passed: "Passed", failed: "Failed", inconclusive: "Inconclusive", unavailable: "Not executed", not_reached: "Not executed",
};

export function ResultsStageTimeline({ stages }: { stages: StageProjection[] }) {
  return <ol className="results-stage-timeline">{stages.map((stage) => <li key={stage.key}>
    <strong>{stage.label}: {label[stage.status]}</strong>
    <p>{stage.reason ?? "Unavailable"}</p>
    {stage.metrics.length > 0 && <ul>{stage.metrics.map((metric, index) => <li key={`${stage.key}-${index}`}>
      {metric.label}: {metric.value === null ? metric.unavailable_reason ?? "Unavailable" : String(metric.value)}
    </li>)}</ul>}
  </li>)}</ol>;
}
