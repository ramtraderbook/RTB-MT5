import type {
  RoleSnapshotFactProjection,
  RoleSnapshotMetricProjection,
  RoleSnapshotRoleEntryProjection,
  RoleSnapshotsProjection,
} from "../api/types";
import { MetricValue } from "./MetricValue";
import { displayEnum } from "./display";

/** One persisted fact, rendered by the value it actually carries.
 *
 * A fact with no value is shown by its own persisted `status` and `reason` — the
 * contract's availability vocabulary — and never as a zero, an empty string or a
 * plausible-looking default. `0` is a MEASUREMENT and renders as `0`; `null` is the
 * absence of one and says so. */
function FactValue({ fact }: { fact: RoleSnapshotFactProjection }) {
  if (fact.value === null || fact.value === undefined) {
    return <span>{displayEnum(fact.status)}{fact.reason ? ` — ${fact.reason}` : ""}</span>;
  }
  if (typeof fact.value === "object") {
    return <code>{JSON.stringify(fact.value)}</code>;
  }
  return <MetricValue value={fact.value} />;
}

function ContextFacts({
  context,
  labels,
}: {
  context: Record<string, RoleSnapshotFactProjection>;
  labels: Record<string, string>;
}) {
  const keys = Object.keys(context);
  if (keys.length === 0) return <p>No execution context was persisted for this role.</p>;
  return (
    <dl className="decision-summary">
      {keys.map((key) => {
        const fact = context[key];
        // An unnamed fact keeps its persisted key rather than disappearing: adding a
        // context fact upstream must never make metadata invisible here.
        const label = labels[key] ?? key;
        return (
          <div key={key}>
            <dt>{label}</dt>
            <dd>
              {fact ? <FactValue fact={fact} /> : "Unavailable — this fact was not persisted."}
              {fact?.source_ref ? <small> · {fact.source_ref}</small> : null}
            </dd>
          </div>
        );
      })}
    </dl>
  );
}

/** The producer and the registry one metric was published under.
 *
 * `rtb_derived`/`rich` and `native_mt5`/`native_snapshot` are different evidence
 * kinds — a value this codebase computed from the retained deals versus a label read
 * straight out of the tester report — so both halves are printed and never collapsed
 * into one word. A payload that omits either field says so. */
function metricRegistry(metric: RoleSnapshotMetricProjection): string {
  const source = displayEnum(metric.source ?? "unavailable");
  const registry = displayEnum(metric.registry ?? "unavailable");
  return `${source} · ${registry}`;
}

/** How many observations the metric was computed over, and over which population.
 *
 * A null `sample_size` is the payload saying it has no sample for this metric —
 * `not_applicable` for a native label, or a derived statistic undefined for an empty
 * population — so it renders as `unavailable` beside its own basis, never as a zero
 * and never as the sample of a neighbouring metric. */
function metricSample(metric: RoleSnapshotMetricProjection): string {
  const size =
    metric.sample_size === null || metric.sample_size === undefined
      ? "unavailable"
      : String(metric.sample_size);
  return `${size} · ${displayEnum(metric.sample_basis ?? "unavailable")}`;
}

/** The basis of the measurement, with the curve and window it was measured over.
 *
 * `balance` and `equity` are different objects and the payload distinguishes them
 * here; `not_applicable` is the payload's own word for "this basis does not have
 * one" and is kept rather than blanked. */
function metricBasis(metric: RoleSnapshotMetricProjection): string {
  const parts = [metric.basis];
  if (metric.curve_basis && metric.curve_basis !== "not_applicable") parts.push(metric.curve_basis);
  if (metric.window_basis && metric.window_basis !== "not_applicable") {
    parts.push(metric.window_basis);
  }
  return parts.join(" · ");
}

/** The availability status, with any persisted quality flag named beside it.
 *
 * A flagged measurement keeps its flag in words rather than losing it to a colour. */
function metricStatus(metric: RoleSnapshotMetricProjection): string {
  const status = displayEnum(metric.status);
  const flags = metric.quality_flags ?? [];
  return flags.length === 0 ? status : `${status} · ${flags.map(displayEnum).join(", ")}`;
}

function MetricRows({ metrics, caption }: { metrics: RoleSnapshotMetricProjection[]; caption: string }) {
  if (metrics.length === 0) {
    return <p>No measurements were persisted in this group.</p>;
  }
  return (
    /* Named, keyboard-focusable, and a GROUP rather than a region: `aria-label`
     * on a plain `div` (role `generic`) is not exposed at all, so the label needs
     * a role that carries one -- but this wrapper repeats once per metric group
     * per role, and a landmark per group would flood the landmark list and repeat
     * accessible names. Tab focus still reaches every table and scrolls it
     * locally without moving the page. */
    <div className="metric-table-wrap" role="group" tabIndex={0} aria-label={caption}>
      <table className="metric-table">
        <caption>{caption}</caption>
        <thead>
          <tr>
            <th scope="col">Measurement</th>
            <th scope="col">Value</th>
            <th scope="col">Unit</th>
            <th scope="col">Basis</th>
            <th scope="col">Status</th>
            <th scope="col">Metric registry</th>
            <th scope="col">Sample</th>
            <th scope="col">Count basis</th>
            <th scope="col">Formula</th>
          </tr>
        </thead>
        <tbody>
          {metrics.map((metric) => (
            <tr key={`${metric.registry}-${metric.identifier}`}>
              <th scope="row">{metric.meaning}</th>
              <td>
                <MetricValue value={metric.value} />
                {metric.value === null ? ` — ${displayEnum(metric.status)}` : ""}
                {metric.reason ? ` (${metric.reason})` : ""}
              </td>
              <td>
                {metric.unit}
                {metric.currency ? ` · ${metric.currency}` : ""}
              </td>
              <td>{metricBasis(metric)}</td>
              <td>{metricStatus(metric)}</td>
              <td>{metricRegistry(metric)}</td>
              <td>{metricSample(metric)}</td>
              <td>{displayEnum(metric.count_basis ?? "unavailable")}</td>
              <td>{metric.formula_version ?? "unavailable"}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function SummarySection({
  summary,
}: {
  summary: RoleSnapshotRoleEntryProjection["snapshot"]["summary"];
}) {
  if (!summary.available) {
    return (
      <p>
        Summary section unavailable: {summary.unavailable_reason ?? "no reason was persisted"}
      </p>
    );
  }
  const timeContext = summary.time_context;
  return (
    <>
      <div className="metric-table-wrap" role="group" tabIndex={0} aria-label="Persisted performance summary">
        <table className="metric-table">
          <caption>Persisted performance summary</caption>
          <thead>
            <tr>
              <th scope="col">Field</th>
              <th scope="col">Value</th>
              <th scope="col">Unit</th>
              <th scope="col">Basis</th>
              <th scope="col">Status</th>
            </tr>
          </thead>
          <tbody>
            {summary.values.map((item) => (
              <tr key={item.field}>
                <th scope="row">{displayEnum(item.field)}</th>
                <td>
                  <MetricValue value={item.value} unit={item.unit} />
                  {item.value === null ? ` — ${displayEnum(item.status)}` : ""}
                  {item.reason ? ` (${item.reason})` : ""}
                </td>
                <td>
                  {item.unit}
                  {item.currency ? ` · ${item.currency}` : ""}
                </td>
                <td>
                  {item.basis}
                  {item.population !== "not_applicable" ? ` · ${item.population}` : ""}
                </td>
                <td>{displayEnum(item.status)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {summary.timestamps.length > 0 && (
        <dl className="decision-summary">
          {summary.timestamps.map((item) => (
            <div key={item.field}>
              <dt>{displayEnum(item.field)}</dt>
              <dd>
                {item.value === null || item.value === undefined
                  ? `${displayEnum(item.status)}${item.reason ? ` — ${item.reason}` : ""}`
                  : String(item.value)}
                {item.clock ? ` (${item.clock})` : ""}
              </dd>
            </div>
          ))}
        </dl>
      )}
      {timeContext && (
        <p className="role-snapshot-time-context">
          <small>
            Timestamps were read on clock {timeContext.clock ?? "unavailable"}
            {timeContext.clock_reason ? ` (${timeContext.clock_reason})` : ""}; window{" "}
            {String(timeContext.window_from ?? "unavailable")} to{" "}
            {String(timeContext.window_to ?? "unavailable")} (
            {displayEnum(timeContext.window_status)}
            {timeContext.window_reason ? ` — ${timeContext.window_reason}` : ""})
          </small>
        </p>
      )}
    </>
  );
}

function RoleEntry({
  entry,
  labels,
}: {
  entry: RoleSnapshotRoleEntryProjection;
  labels: Record<string, string>;
}) {
  const headingId = `role-snapshot-${entry.role}`;
  const identity = entry.snapshot.identity;
  return (
    <article aria-labelledby={headingId}>
      <h4 id={headingId}>{entry.label}</h4>
      <p className="role-availability">
        <strong>Retained extension:</strong> {displayEnum(entry.availability)}
        {entry.availability === "available"
          ? ""
          : ` — ${displayEnum(entry.unavailable_reason ?? "unavailable")}${
              entry.unavailable_detail ? ` (${entry.unavailable_detail})` : ""
            }`}
      </p>
      {/* Progressive disclosure. This identity block carries the run's raw provenance —
          the scoped row/slug pair, backtest row, retained and authenticated attempt
          identities, the authentication status, and the three persisted calculation
          versions. It is the same kind of technical lineage the sibling
          `EvaluationDossier` collapses under `.technical-evidence`, so it is folded here
          too and placed AFTER the decision and metrics rather than above them. Nothing is
          dropped: the values stay in the DOM for the search and the tests, and the
          disclosure is keyboard-operable (a native `<details>` summary is focusable and
          toggles on Enter/Space). The availability sentence above stays visible because it
          IS the decision, not provenance. */}
      {entry.snapshot.available ? (
        <>
          {/* Metrics-first. The decision (availability, above) and the MEASUREMENT (the
              performance summary and the metric groups) come before any raw technical
              context. The execution-context facts and the run identity are provenance —
              underscore reason tokens and `sha256:…#Deals:time` source references that
              offer no break opportunity and, measured, pushed the first painted screen of
              the narrow role panel to raw SHA text before a single number. Both are now
              behind the SAME `.technical-evidence` progressive-disclosure convention the
              sibling `EvaluationDossier` uses, so nothing is dropped and both are
              keyboard-reachable, but neither saturates the decision screen. */}
          <h5>Performance summary</h5>
          <SummarySection summary={entry.snapshot.summary} />
          <h5>Metrics by group</h5>
          {entry.snapshot.groups.length === 0 ? (
            <p>No metric groups were persisted for this role.</p>
          ) : (
            entry.snapshot.groups.map((group) => (
              <section key={group.key}>
                <h6>{group.label}</h6>
                <MetricRows metrics={group.metrics} caption={`${group.label} · ${entry.label}`} />
              </section>
            ))
          )}
          {entry.snapshot.notes.length > 0 && (
            <>
              <h5>Provenance notes</h5>
              <ul>
                {entry.snapshot.notes.map((note, index) => (
                  <li key={`${index}-${note}`}>{note}</li>
                ))}
              </ul>
            </>
          )}
          <details className="technical-evidence role-context">
            <summary>Execution context</summary>
            {entry.snapshot.context ? (
              <ContextFacts context={entry.snapshot.context} labels={labels} />
            ) : (
              <p>No execution context was persisted for this role.</p>
            )}
          </details>
        </>
      ) : (
        <p>
          No retained extension is available for this role. Nothing is reconstructed,
          substituted from another role, or filled with a zero.
        </p>
      )}
      <details className="technical-evidence role-provenance">
        <summary>Run identity and provenance</summary>
        <dl className="decision-summary">
          <div>
            <dt>Role</dt>
            <dd>{displayEnum(entry.role)}</dd>
          </div>
          <div>
            <dt>Stage</dt>
            <dd>{entry.stage ? displayEnum(entry.stage) : "Unavailable"}</dd>
          </div>
          <div>
            <dt>Scoped candidate</dt>
            {/* The scope the association was matched against: the numeric row and the public
                slug this read was resolved for, printed together and never one for the other. */}
            <dd>
              {entry.scoped_candidate_id} (row {entry.scoped_candidate_db_id})
            </dd>
          </div>
          <div>
            <dt>Backtest row</dt>
            <dd>{entry.backtest_id ?? "Unavailable"}</dd>
          </div>
          <div>
            <dt>Retained run identity</dt>
            <dd>{entry.run_identity ?? "No extension matched"}</dd>
          </div>
          <div>
            <dt>Retained attempt</dt>
            <dd>{entry.attempt_identity ?? "No extension matched"}</dd>
          </div>
          <div>
            <dt>Authenticated attempt</dt>
            <dd>{entry.scoped_attempt_identity ?? "Not applicable to this role"}</dd>
          </div>
          <div>
            <dt>Authentication</dt>
            <dd>
              {displayEnum(entry.authentication.status)}
              {entry.authentication.limitation ? ` — ${entry.authentication.limitation}` : ""}
            </dd>
          </div>
          {identity && (
            <>
              <div>
                <dt>Contract schema version</dt>
                <dd>{identity.schema_version}</dd>
              </div>
              <div>
                <dt>Calculation version</dt>
                <dd>{identity.calculation_version}</dd>
              </div>
              <div>
                <dt>Rich calculation version</dt>
                <dd>{identity.rich_calculation_version}</dd>
              </div>
            </>
          )}
        </dl>
      </details>
    </article>
  );
}

/** The three run roles of one candidate, rendered inside the candidate dossier.
 *
 * The payload's own labels travel with their facts — the same definition the standalone
 * report consumes — while the surrounding affordances are the React shell's own English.
 * `snapshots` being absent (a backend without the read model) renders nothing rather
 * than inventing a role table. */
export function RoleSnapshot({ snapshots }: { snapshots: RoleSnapshotsProjection }) {
  const entries = snapshots.roles ?? [];
  const available = entries.filter((entry) => entry.availability === "available").length;
  return (
    <section aria-labelledby="role-snapshot-heading">
      <h3 id="role-snapshot-heading">{snapshots.label}</h3>
      <p>{snapshots.note}</p>
      <p aria-live="polite">
        {available} of {entries.length} run roles carry a retained extension.
      </p>
      {entries.length === 0 ? (
        <p>No run role was persisted for this candidate.</p>
      ) : (
        entries.map((entry) => (
          <RoleEntry key={entry.role} entry={entry} labels={snapshots.context_labels ?? {}} />
        ))
      )}
    </section>
  );
}
