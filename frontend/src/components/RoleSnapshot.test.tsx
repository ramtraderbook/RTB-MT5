/// <reference types="node" />
import { existsSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type {
  CandidateDossierResponse,
  RoleSnapshotProjection,
  RoleSnapshotRoleEntryProjection,
  RoleSnapshotsProjection,
} from "../api/types";
import { candidateResponse } from "../test/fixtures";
import { EvaluationDossier } from "./EvaluationDossier";
import { displayEnum } from "./display";

/** The retained-extension evidence the backend ODD run published for THIS checkout.
 *
 * Read from the artifact the backend proof wrote — never from a DTO invented here —
 * so the two surfaces are pinned to one observation. The artifact is populated from
 * the after-reopen HTTP responses and the persisted projection. */
type ProofMetric = {
  role: string;
  identifier: string;
  meaning: string;
  unit: string;
  basis: string;
  status: string;
  reason: string | null;
  value: unknown;
  registry: string;
  source: string;
  formula_version: string | null;
  curve_basis: string | null;
  window_basis: string | null;
  count_basis: string | null;
  currency: string | null;
  sample_size: number | null;
  sample_basis: string | null;
  quality_flags: string[];
};


/** The visible value cell of one persisted metric row: the measured number in the page's
 * documented display format, or the absence with its own status and reason. A missing
 * measurement is never rendered as a zero, and a real zero is never a dash. */
function expectedMetricValueCell(metric: {
  value: unknown;
  status: string;
  reason: string | null;
}): string {
  const reason = metric.reason ? ` (${metric.reason})` : "";
  if (metric.value === null || metric.value === undefined) {
    return `Unavailable — ${displayEnum(metric.status)}${reason}`;
  }
  return `${displayedMetricValue(metric.value)}${reason}`;
}

type ProofMetricRow = Omit<ProofMetric, "role">;

type Proof = {
  candidate_id: string;
  candidate_db_id: number;
  role_snapshots: RoleSnapshotsProjection;
  narrative_snapshots: Record<string, RoleSnapshotProjection>;
  agreements: { role: string; metric_count: number; summary_fields: string[] }[];
  zero_metric: ProofMetric;
  null_metric: ProofMetric;
  absent_case: { candidate_id: string; role_snapshots: RoleSnapshotsProjection };
  /** The GENUINE captured chain: one real three-role drive (fake external MT5 only),
   * its temporary database closed and reopened, both endpoints read through the real
   * HTTP surface. The hand-seeded section above is the synthetic control; THIS one is
   * the observation the three renderers are pinned to. */
  capture: {
    source: string;
    database: string;
    candidate_id: string;
    candidate_db_id: number;
    dossier_status: number;
    narrative_status: number;
    persisted_identities: {
      role: string;
      stage: string;
      attempt_identity: string | null;
      snapshot_record_id: number;
      backtest_id: number;
      run_identity: string;
      report_sha256: string;
      candidate_id: string;
    }[];
    storage_projections: Record<string, RoleSnapshotProjection>;
    pages: Record<
      string,
      {
        stage: string;
        identity: Record<string, unknown>;
        entry: RoleSnapshotRoleEntryProjection;
        page_data: {
          identity: Record<string, unknown>;
          role_snapshot: { available: boolean; entry: RoleSnapshotRoleEntryProjection };
        };
      }
    >;
    lifecycle_cases: Record<
      string,
      {
        case: string;
        outcome_error: string | null;
        roles: Record<
          string,
          {
            shape: string;
            retained: boolean;
            availability: string;
            entry: RoleSnapshotRoleEntryProjection | null;
            counts: Record<string, ProofMetricRow>;
          }
        >;
      }
    >;
    role_snapshots: RoleSnapshotsProjection;
    narrative_blocks: Record<string, { capital?: unknown; snapshot: RoleSnapshotProjection }>;
    narrative_snapshots: Record<string, RoleSnapshotProjection>;
    agreements: { role: string; metric_count: number; summary_fields: string[] }[];
    zero_metric: ProofMetric;
    null_metric: ProofMetric;
    lifecycle: Record<string, Record<string, ProofMetricRow>>;
  };
};

/** Where the after-reopen proof comes from, in this order -- and the order IS the point:
 *
 * 1. `RTB_U4B_REOPEN_PROOF`: an EXPLICIT override naming a full capture. A missing file
 *    here FAILS; it is never silently replaced by the committed core, because "the
 *    artifact named is not the artifact read" is the one thing this boundary must not
 *    absorb.
 * 2. `RTB_U4B_REOPEN_PROOF_CORE`: names the CORE the fallback reads, so a control can make
 *    the fallback unreachable without deleting anything. A missing file FAILS here for the
 *    same reason.
 * 3. Otherwise the vitest global setup PROVISIONS a complete capture through the committed
 *    producer step and hands it to this suite (`frontend/test/u4b-proof-global-setup.ts`), so
 *    gate mode is on: an absent heavy section is REFUSED, never skipped. The committed core is
 *    the OFFLINE path, selected by `RTB_U4B_REOPEN_PROOF_CORE`; there the three multi-megabyte
 *    sections (`lifecycle_cases`, `pages`, `narrative_blocks`) and every machine-local absolute
 *    path are absent, so the labels that read one SKIP -- see `requireSection`, whose reason
 *    names the command that restores them.
 *
 * No third observation enters by either route: every byte of both artifacts came from that
 * one real drive, and neither is a DTO invented here. */
const REOPEN_PROOF_CORE = [
  "backend",
  "tests",
  "fixtures",
  "reopen_proof",
  "u4b-reopen-proof-core.json",
];
const RUN_REOPEN_PROOF = "./.venv/Scripts/python.exe scripts/reopen_proof_run.py";
/* ONE command restores the full coverage, and every skip and refusal in this file quotes it:
 * the committed runner produces a COMPLETE capture and runs all four surfaces against it
 * with ZERO skips. A skip here is therefore never the end of the story -- it names this. */

function reopenProofCorePath(): string | null {
  const declared = process.env.RTB_U4B_REOPEN_PROOF_CORE;
  if (declared) {
    if (!existsSync(declared)) {
      throw new Error(
        `RTB_U4B_REOPEN_PROOF_CORE names ${declared}, which is not a file; a declared path is `
        + "never silently replaced by the committed core.",
      );
    }
    return declared;
  }
  for (const base of [process.cwd(), join(process.cwd(), "..")]) {
    const candidate = join(base, ...REOPEN_PROOF_CORE);
    if (existsSync(candidate)) return candidate;
  }
  return null;
}

function reopenProofPath(): string {
  const declared = process.env.RTB_U4B_REOPEN_PROOF;
  if (declared) {
    if (!existsSync(declared)) {
      throw new Error(
        `RTB_U4B_REOPEN_PROOF names ${declared}, which is not a file; an explicit override is `
        + "never replaced by the committed core fixture.",
      );
    }
    return declared;
  }
  const core = reopenProofCorePath();
  if (core !== null) return core;
  throw new Error(
    "the after-reopen proof did not resolve: RTB_U4B_REOPEN_PROOF is unset and the committed "
    + `core ${REOPEN_PROOF_CORE.join("/")} was not found from the Vitest root. Run the `
    + `complete capture with: ${RUN_REOPEN_PROOF}`,
  );
}

function readProof(): Proof {
  return JSON.parse(readFileSync(reopenProofPath(), "utf8")) as Proof;
}

/** The three multi-megabyte sections the committed core does NOT carry.
 *
 * A label that reads an ABSENT section SKIPS here, naming the command that runs the complete
 * capture, instead of failing on data a checkout deliberately does not ship. The skip is not
 * a silent gap: `scripts/reopen_proof_run.py` runs this whole suite against a complete
 * capture with zero skips, and that is what the reason tells the reader to run.
 *
 * GATE MODE IS THE OPPOSITE ANSWER, on purpose. When the vitest global setup provisioned the
 * capture for this run (`frontend/test/u4b-proof-global-setup.ts`), the artifact was verified
 * COMPLETE before any suite started, so an absent section means the artifact the labels were
 * handed is not the one that was verified -- and a skip there would be the hole `npm test`
 * exists to close. It REFUSES instead: never a skip, never a weakened assertion. */
function gateMode(): boolean {
  return process.env.RTB_U4B_REOPEN_PROOF_GATE === "1";
}

function requireSection(
  context: { skip: (note?: string) => void },
  capture: Record<string, unknown>,
  section: string,
): void {
  if (capture[section] === undefined) {
    if (gateMode()) {
      throw new Error(
        `the gate's capture omits capture.${section}, which this label requires. In gate `
        + "mode the artifact is verified COMPLETE before the suites run, so a missing section "
        + "here means the artifact the labels were handed is not that capture: "
        + `${process.env.RTB_U4B_REOPEN_PROOF}. A skip on this path is never the answer.`,
      );
    }
    context.skip(
      `the committed core fixture omits capture.${section}; that section is only in the `
      + `complete capture. Run it with: ${RUN_REOPEN_PROOF}`,
    );
  }
}

/** THE DOSSIER'S OWN HALF OF THE GATE'S REFUSAL.
 *
 * Its `capture.lifecycle_cases` label reads a section the committed core omits, so with the
 * gate's capture in hand an absent section is REFUSED here rather than skipped: the artifact was
 * verified complete before this suite ran. A fake context and a fake capture keep the control to
 * milliseconds, and the offline tier (the committed core) still skips. */
describe("the gate handoff that hands the AC21 labels their capture", () => {
  it("refuses a required AC21 section the gate's capture omits, and still skips it offline", () => {
    const skipped: string[] = [];
    const context = { skip: (why?: string) => skipped.push(why ?? "") };
    const previous = process.env.RTB_U4B_REOPEN_PROOF_GATE;
    try {
      process.env.RTB_U4B_REOPEN_PROOF_GATE = "1";
      expect(() => requireSection(context, {}, "lifecycle_cases")).toThrow(/the gate's capture omits/);
      expect(skipped).toEqual([]);
      process.env.RTB_U4B_REOPEN_PROOF_GATE = "0";
      requireSection(context, {}, "lifecycle_cases");
      expect(skipped).toHaveLength(1);
      expect(skipped[0]).toContain("committed core fixture omits");
      expect(skipped[0]).toContain("lifecycle_cases");
    } finally {
      if (previous === undefined) delete process.env.RTB_U4B_REOPEN_PROOF_GATE;
      else process.env.RTB_U4B_REOPEN_PROOF_GATE = previous;
    }
  });
});

/** The versioned contract that owns the persisted role vocabulary and its clock.
 *
 * Resolved from the Vitest root (`frontend/`), NOT from `import.meta.url`: under the
 * jsdom environment that is not a `file:` URL. The role set is read from this source at
 * TEST TIME, so the page and the proof are both checked against the contract's own enum
 * instead of against a second hand-kept list of role names. */
function readRunRoleContract(): string {
  for (const base of [process.cwd(), join(process.cwd(), "..")]) {
    const candidate = join(base, "backend", "src", "rtb", "backtest_snapshot_contract.py");
    if (existsSync(candidate)) return readFileSync(candidate, "utf8");
  }
  throw new Error("the role contract file was not found from the Vitest root");
}

function contractRunRoles(): string[] {
  // The contract is a CRLF file on Windows, so the class boundary tolerates either
  // line ending: the role set is derived from the source, never hand-listed here.
  const body =
    /class RunRole\(StrEnum\):\r?\n([\s\S]*?)\r?\n\r?\n/.exec(readRunRoleContract())?.[1] ?? "";
  return [...body.matchAll(/"([a-z_]+)"/g)].map((match) => match[1]);
}

/** The source body of ONE contract class, up to the next top-level definition or the EOF.
 *
 * `BacktestSnapshot` is the LAST definition in the contract file, so a body that could only
 * end at a following module-level `def` matched nothing and reported its vocabulary as empty.
 * The terminator therefore also accepts the end of the file, and both fact taxonomies below
 * are derived from the same extractor. */
function contractClassBody(name: string): string {
  const pattern = new RegExp(
    `class ${name}\\(_Frozen\\):\\r?\\n([\\s\\S]*?)(?=\\r?\\n(?:class |def )|$)`,
  );
  return pattern.exec(readRunRoleContract())?.[1] ?? "";
}

/** The CALLER-declared execution-context facts the contract itself enumerates. */
function contractContextFields(): string[] {
  return [...contractClassBody("RunContext").matchAll(/^ {4}([a-z_]+):/gm)].map(
    (match) => match[1],
  );
}

/** The facts the RETAINED REPORT itself establishes, from `BacktestSnapshot`'s source.
 *
 * The context section mixes two kinds of fact, and this is the other kind: the facts
 * a report can evidence on its own rather than the ones only a declaring authority can
 * supply. Both sets are read from the contract, so "every rendered key is a declared
 * fact" is checked against the source of truth instead of against a remembered list. */
function contractReportFactFields(): string[] {
  return [
    ...contractClassBody("BacktestSnapshot").matchAll(/^ {4}([a-z_]+):\s*EvidenceFact\b/gm),
  ].map((match) => match[1]);
}

function contractNaiveClock(): string {
  const clock = /BROKER_SERVER_NAIVE_CLOCK = "([a-z_]+)"/.exec(readRunRoleContract())?.[1];
  if (!clock) throw new Error("the contract declares no naive broker-server clock");
  return clock;
}

/** The documented display form of a measured number (see `MetricValue`): an integer
 * stays as it is, a fraction is shown to four decimals, and a value that would round
 * away is kept so a small measurement is not read as a zero. This is the FORMAT the
 * page promises, never a second computation of the measurement. */
function displayedNumber(value: number): string {
  if (Number.isInteger(value)) return String(value);
  const rounded = Number(value.toFixed(4));
  return rounded === 0 ? String(value) : String(rounded);
}

function displayedMetricValue(value: unknown): string {
  if (typeof value === "number") return displayedNumber(value);
  if (typeof value === "string" || typeof value === "boolean") return String(value);
  return "Unavailable";
}

type SummaryValue = RoleSnapshotProjection["summary"]["values"][number];
type SummaryTimestamp = RoleSnapshotProjection["summary"]["timestamps"][number];

/** The summary value cell: the measured number with its own unit, or the absence with
 * its own status and reason. A missing measurement is never rendered as a zero. */
function expectedSummaryValueCell(item: SummaryValue): string {
  const reason = item.reason ? ` (${item.reason})` : "";
  if (item.value === null || item.value === undefined) {
    return `Unavailable — ${displayEnum(item.status)}${reason}`;
  }
  return `${displayedMetricValue(item.value)} ${item.unit}${reason}`;
}

function expectedSummaryBasisCell(item: SummaryValue): string {
  return item.population === "not_applicable"
    ? item.basis
    : `${item.basis} · ${item.population}`;
}

function expectedSummaryTimestampText(item: SummaryTimestamp): string {
  const body =
    item.value === null || item.value === undefined
      ? `${displayEnum(item.status)}${item.reason ? ` — ${item.reason}` : ""}`
      : String(item.value);
  return item.clock ? `${body} (${item.clock})` : body;
}

function dossierWith(
  snapshots: RoleSnapshotsProjection | undefined,
  candidateId: string,
  candidateDbId: number,
): CandidateDossierResponse {
  return {
    candidate: candidateResponse({ id: candidateDbId, candidate_id: candidateId }),
    outcome: "CANDIDATE_REJECTED",
    outcome_reason: "Persisted verdict for the retained-extension read model.",
    timeline: [
      {
        key: "optimization",
        status: "failed",
        label: "Optimization",
        reason: "No selectable point",
        occurred_at_utc: "2026-01-01T00:00:00Z",
        source: "persisted_gate_result",
        metrics: [
          {
            label: "Highest observed objective score",
            value: -1,
            unit: null,
            provenance: "optimization_results.best_score",
            unavailable_reason: null,
          },
        ],
        thresholds: [],
      },
    ],
    optimization_attempts: [],
    design: null,
    report_slugs: [],
    limitations: [
      {
        key: "balance_not_equity",
        title: "Realized balance is not intratrade equity",
        explanation: "Tester results contain realized balance outcomes.",
      },
    ],
    screening: null,
    funnel_calibration: null,
    professional_summary: null,
    professional_evidence: null,
    optimization_trials: [],
    role_snapshots: snapshots,
  };
}

function renderDossierFor(
  snapshots: RoleSnapshotsProjection | undefined,
  candidateId: string,
  candidateDbId: number,
) {
  return render(
    <MemoryRouter>
      <EvaluationDossier dossier={dossierWith(snapshots, candidateId, candidateDbId)} />
    </MemoryRouter>,
  );
}

function renderDossier(snapshots: RoleSnapshotsProjection | undefined, proof: Proof) {
  return renderDossierFor(snapshots, proof.candidate_id, proof.candidate_db_id);
}

/** The table row whose measurement label is `meaning`, inside one role's article. */
function metricRow(article: HTMLElement, meaning: string): HTMLTableRowElement {
  const header = within(article).getByRole("rowheader", { name: meaning });
  const row = header.closest("tr");
  if (!row) throw new Error(`no row for measurement ${meaning}`);
  return row as HTMLTableRowElement;
}

function roleArticle(label: string): HTMLElement {
  const heading = screen.getByRole("heading", { level: 4, name: label });
  const article = heading.closest("article");
  if (!article) throw new Error(`no article for role ${label}`);
  return article as HTMLElement;
}

/** The SAME lookup, scoped to ONE render's own container.
 *
 * A test that renders the dossier several times in a row otherwise resolves the same
 * global heading more than once, which is an artefact of the test's own mounting and not
 * a statement about the page. No global screen state is consulted here. */
function roleArticleIn(container: HTMLElement, label: string): HTMLElement {
  const headings = [...container.querySelectorAll("h4")].filter(
    (node) => node.textContent === label,
  );
  if (headings.length !== 1) {
    throw new Error(`expected exactly one article for role ${label}, found ${headings.length}`);
  }
  const article = headings[0].closest("article");
  if (!article) throw new Error(`no article for role ${label}`);
  return article as HTMLElement;
}

/** The rendered value list entry of one summary timestamp field, in its own role. */
function summaryTimestampText(article: HTMLElement, field: string): string {
  const label = displayEnum(field);
  const term = [...article.querySelectorAll("dt")].find((node) => node.textContent === label);
  if (!term) throw new Error(`no summary timestamp term for ${field}`);
  const value = term.parentElement?.querySelector("dd")?.textContent;
  if (value === null || value === undefined) throw new Error(`no summary timestamp value for ${field}`);
  return value;
}

beforeEach(() => {
  vi.stubGlobal(
    "fetch",
    vi.fn(
      async () =>
        new Response(
          JSON.stringify({
            status: "legacy_absent",
            artifact: null,
            reason: "Artifact was not recorded.",
          }),
          { status: 200, headers: { "Content-Type": "application/json" } },
        ),
    ),
  );
});

describe("RoleSnapshot inside the candidate dossier", () => {
  it("renders the same three scoped roles the API published after the reopen", () => {
    const proof = readProof();
    const published = proof.role_snapshots;
    renderDossier(published, proof);

    expect(screen.getByRole("heading", { name: published.label })).toBeInTheDocument();
    expect(screen.getByText(published.note)).toBeInTheDocument();
    const available = published.roles.filter((entry) => entry.availability === "available");
    expect(screen.getByText(`${available.length} of ${published.roles.length} run roles carry a retained extension.`))
      .toBeInTheDocument();

    for (const entry of published.roles) {
      const article = roleArticle(entry.label);
      // The DECLARED scope: the numeric row and the public slug together, never one
      // standing in for the other, and never the other candidate's.
      expect(within(article).getByText(`${entry.scoped_candidate_id} (row ${entry.scoped_candidate_db_id})`))
        .toBeInTheDocument();
      expect(within(article).getByText(displayEnum(entry.role))).toBeInTheDocument();
      if (entry.availability === "available") {
        // The retained extension's OWN identity is displayed, and it is the identity
        // the narrative reported for the same role.
        expect(within(article).getByText(String(entry.run_identity))).toBeInTheDocument();
        expect(proof.narrative_snapshots[entry.role].identity?.run_identity)
          .toBe(entry.run_identity);
        if (entry.attempt_identity) {
          expect(within(article).getAllByText(entry.attempt_identity).length).toBeGreaterThan(0);
        }
        // A sibling role's evidence never appears under this role's label: both the
        // scope IDs and the authenticated attempt IDs are the ones this run actually
        // published, so a foreign match is detectable rather than asserted away.
        for (const sibling of published.roles) {
          if (sibling.role === entry.role) continue;
          if (sibling.attempt_identity && sibling.attempt_identity !== entry.attempt_identity) {
            expect(within(article).queryByText(sibling.attempt_identity)).toBeNull();
          }
          if (sibling.scoped_candidate_id !== entry.scoped_candidate_id) {
            expect(
              within(article).queryByText(
                `${sibling.scoped_candidate_id} (row ${sibling.scoped_candidate_db_id})`,
              ),
            ).toBeNull();
          }
        }
      } else {
        expect(within(article).getByText(/No retained extension is available for this role/))
          .toBeInTheDocument();
        // An absence is explicit: it names its own persisted reason.
        expect(within(article).getByText(new RegExp(displayEnum(entry.unavailable_reason ?? ""))))
          .toBeInTheDocument();
        // and it never claims a matched source identity.
        expect(entry.run_identity).toBeNull();
        expect(entry.attempt_identity).toBeNull();
      }
    }
  });

  it("covers the role enum the persisted contract declares, one branch per role", () => {
    const proof = readProof();
    const { container } = renderDossier(proof.role_snapshots, proof);

    // The vocabulary is the contract's OWN enum, read from its source: what the page
    // renders and what the proof published are both checked against it, so a branch
    // that fell out of the page cannot hide behind a proof that fell out with it.
    const contractRoles = contractRunRoles();
    expect(contractRoles.length).toBeGreaterThan(0);
    expect(new Set(contractRoles).size).toBe(contractRoles.length);

    const publishedRoles = proof.role_snapshots.roles.map((entry) => entry.role);
    expect(new Set(publishedRoles)).toEqual(new Set(contractRoles));
    expect(publishedRoles).toHaveLength(contractRoles.length);

    const renderedRoles = [...container.querySelectorAll("h4[id^='role-snapshot-']")].map(
      (node) => node.id.replace("role-snapshot-", ""),
    );
    expect(new Set(renderedRoles)).toEqual(new Set(contractRoles));
    expect(renderedRoles).toHaveLength(contractRoles.length);

    // Each role renders its OWN role value, and where the proof published an attempt
    // identity for a role, that identity is shown in that role's own article. The run
    // identity is deliberately NOT the discriminator: two roles can legitimately retain
    // the same run while carrying different attempts, so the distinct branches are
    // proven through the authenticated attempt each role was resolved against.
    const renderedRoleValues = contractRoles.map((role) => {
      const entry = proof.role_snapshots.roles.find((published) => published.role === role);
      expect(entry, `the proof published no ${role} role`).toBeTruthy();
      const article = roleArticle(entry!.label);
      expect(within(article).getByText(displayEnum(role))).toBeInTheDocument();
      if (entry!.attempt_identity) {
        expect(within(article).getAllByText(entry!.attempt_identity).length).toBeGreaterThan(0);
      }
      return within(article).getByText(displayEnum(role)).textContent;
    });
    expect(renderedRoleValues).toHaveLength(contractRoles.length);
    expect(new Set(renderedRoleValues)).toEqual(new Set(contractRoles.map(displayEnum)));

    const publishedAttempts = proof.role_snapshots.roles
      .map((entry) => entry.attempt_identity)
      .filter((identity): identity is string => identity !== null);
    expect(publishedAttempts.length).toBeGreaterThan(0);
    for (const attempt of publishedAttempts) {
      const carriers = proof.role_snapshots.roles.filter(
        (entry) => entry.attempt_identity === attempt,
      );
      expect(carriers).toHaveLength(1);
      expect(
        within(roleArticle(carriers[0].label)).getAllByText(attempt).length,
      ).toBeGreaterThan(0);
    }
  });

  it("keeps a measured zero, an unavailable value and their bases distinct", () => {
    const proof = readProof();
    renderDossier(proof.role_snapshots, proof);
    const zero = proof.zero_metric;
    const unavailable = proof.null_metric;
    const zeroEntry = proof.role_snapshots.roles.find((entry) => entry.role === zero.role);
    const unavailableEntry = proof.role_snapshots.roles.find(
      (entry) => entry.role === unavailable.role,
    );
    expect(zeroEntry?.availability).toBe("available");
    expect(unavailableEntry?.availability).toBe("available");
    expect(zero.value).toBe(0);
    expect(unavailable.value).toBeNull();

    const zeroCells = metricRow(roleArticle(zeroEntry!.label), zero.meaning).querySelectorAll("td");
    expect(zeroCells[0].textContent?.startsWith("0")).toBe(true);
    expect(zeroCells[1].textContent).toContain(zero.unit);
    expect(zeroCells[1].textContent).toContain(String(zero.currency));
    expect(zeroCells[2].textContent).toContain(zero.basis);
    expect(zeroCells[3].textContent).toBe(displayEnum(zero.status));
    // The registry distinguishes a value this codebase DERIVED from a native label, and
    // the sample says what it was computed over. Pinned to the literals this run
    // persisted: gross_profit is rtb_derived/rich over 1 closing deal row.
    expect(zeroCells[4].textContent).toBe("rtb derived · rich");
    expect(zeroCells[5].textContent).toBe("1 · closing deal rows");
    expect(zeroCells[6].textContent).toBe("closing deal rows");
    expect(zeroCells[7].textContent).toBe("performance-summary-v1");
    // The same cells, derived from this run's own metric rather than from a literal, so
    // a payload whose facts moved cannot keep passing against a stale expectation.
    expect(zero.source).toBe("rtb_derived");
    expect(zero.registry).toBe("rich");
    expect(zero.value).toBe(0);
    expect(zeroCells[0].textContent?.startsWith(displayedNumber(zero.value as number))).toBe(true);
    expect(zeroCells[1].textContent).toBe(`${zero.unit} · ${zero.currency}`);
    expect(zeroCells[2].textContent).toBe(
      `${zero.basis} · ${zero.curve_basis} · ${zero.window_basis}`,
    );
    expect(zeroCells[3].textContent).toBe(displayEnum(zero.status));
    expect(zero.quality_flags.length).toBe(0);
    expect(zeroCells[4].textContent).toBe(
      `${displayEnum(zero.source)} · ${displayEnum(zero.registry)}`,
    );
    expect(zeroCells[5].textContent).toBe(
      zero.sample_size === null
        ? `unavailable · ${displayEnum(String(zero.sample_basis))}`
        : `${zero.sample_size} · ${displayEnum(String(zero.sample_basis))}`,
    );
    expect(zeroCells[6].textContent).toBe(displayEnum(String(zero.count_basis)));
    expect(zeroCells[7].textContent).toBe(zero.formula_version);

    // The null is NOT rendered as a zero, and it keeps its own unit and basis.
    const nullCells = metricRow(roleArticle(unavailableEntry!.label), unavailable.meaning)
      .querySelectorAll("td");
    expect(nullCells[0].textContent?.startsWith("0")).toBe(false);
    expect(nullCells[0].textContent).toContain(displayEnum(unavailable.status));
    if (unavailable.reason) {
      expect(nullCells[0].textContent).toContain(unavailable.reason);
    }
    expect(nullCells[1].textContent).toContain(unavailable.unit);
    expect(nullCells[2].textContent).toContain(unavailable.basis);
    expect(nullCells[3].textContent).toBe(displayEnum(unavailable.status));
    // The native label has NO sample, and says so instead of borrowing the derived
    // metric's one row: balance_drawdown_relative_amount is native_mt5/native_snapshot.
    expect(nullCells[4].textContent).toBe("native mt5 · native snapshot");
    expect(nullCells[5].textContent).toBe("unavailable · not applicable");
    expect(nullCells[6].textContent).toBe("not applicable");
    expect(nullCells[7].textContent).toBe("native-label-v1");
    expect(zeroCells[4].textContent).not.toBe(nullCells[4].textContent);
    expect(zeroCells[5].textContent).not.toBe(nullCells[5].textContent);
    // ... and it is the SAME payload's facts in every one of them.
    expect(nullCells[0].textContent).toBe("Unavailable" + ` — ${displayEnum(unavailable.status)}` + (unavailable.reason ? ` (${unavailable.reason})` : ""));
    expect(nullCells[1].textContent).toBe(
      `${unavailable.unit}${unavailable.currency ? ` · ${unavailable.currency}` : ""}`,
    );
    expect(nullCells[2].textContent).toBe(
      `${unavailable.basis} · ${unavailable.curve_basis} · ${unavailable.window_basis}`,
    );
    expect(nullCells[7].textContent).toBe(unavailable.formula_version);

    // The performance summary is shown field by field, under the payload's own field
    // names, and the list the agreements published is the SAME fieldset this role's own
    // extension carries -- so the per-field loops below cannot pass against a drifted
    // list. The count is derived: no fixed total is written into the expectation.
    const zeroAgreement = proof.agreements.find((role) => role.role === zeroEntry!.role);
    const zeroNarrative = proof.narrative_snapshots[zeroEntry!.role];
    expect(zeroAgreement, `no agreement row was published for ${zeroEntry!.role}`).toBeTruthy();
    const publishedSummaryFields = [...(zeroAgreement?.summary_fields ?? [])].sort();
    const narrativeSummaryFields = zeroNarrative.summary.values.map((item) => item.field).sort();
    expect(publishedSummaryFields).toEqual(narrativeSummaryFields);
    expect(publishedSummaryFields.length).toBeGreaterThan(0);
  });

  it("renders every performance-summary field of every available role from the same proof", () => {
    const proof = readProof();
    renderDossier(proof.role_snapshots, proof);
    const naiveClock = contractNaiveClock();
    let rolesChecked = 0;
    let fieldsChecked = 0;

    for (const entry of proof.role_snapshots.roles) {
      const narrative = proof.narrative_snapshots[entry.role];
      expect(narrative, `no narrative extension was published for ${entry.role}`).toBeTruthy();
      if (entry.availability !== "available") continue;
      const summary = narrative.summary;
      expect(summary.available).toBe(true);
      const article = roleArticle(entry.label);

      // The fieldset is the one THIS proof published -- the measured values and their
      // stamped counterparts together. No count is written here, so a contract that grew
      // a field cannot go unrendered while this test still passes.
      const numericFields = summary.values.map((item) => item.field);
      const timestampFields = summary.timestamps.map((item) => item.field);
      const fields = [...numericFields, ...timestampFields];
      expect(fields.length).toBeGreaterThan(0);
      expect(new Set(fields).size).toBe(fields.length);

      const agreement = proof.agreements.find((published) => published.role === entry.role);
      expect(agreement, `no agreement row was published for ${entry.role}`).toBeTruthy();
      expect([...(agreement?.summary_fields ?? [])].sort()).toEqual([...numericFields].sort());

      for (const item of summary.values) {
        const cells = metricRow(article, displayEnum(item.field)).querySelectorAll("td");
        expect(cells).toHaveLength(4);
        fieldsChecked += 1;
        // The visible cell against the payload's own fact: the measured number in the
        // documented format with its unit, or the absence with its status and reason.
        expect(cells[0].textContent).toBe(expectedSummaryValueCell(item));
        expect(cells[1].textContent).toBe(
          `${item.unit}${item.currency ? ` · ${item.currency}` : ""}`,
        );
        expect(cells[2].textContent).toBe(expectedSummaryBasisCell(item));
        expect(cells[3].textContent).toBe(displayEnum(item.status));
        if (item.value === null || item.value === undefined) {
          expect(cells[0].textContent?.startsWith("0")).toBe(false);
        }
        // The monetary case, explicitly: a field whose payload recorded a currency
        // names it beside its own unit, and a field with no recorded currency stays
        // unit-only. Nothing invents a context default for either.
        if (item.currency) {
          expect(cells[1].textContent).toContain(` · ${item.currency}`);
        } else {
          expect(cells[1].textContent).not.toContain(" · ");
        }
      }

      for (const item of summary.timestamps) {
        fieldsChecked += 1;
        const rendered = summaryTimestampText(article, item.field);
        expect(rendered).toBe(expectedSummaryTimestampText(item));
        if (item.value !== null && item.value !== undefined) {
          // The stamp round-trips as the naive broker-server value it is: no UTC
          // instant is invented for it, and its clock is the contract's own name.
          expect(item.clock).toBe(naiveClock);
          expect(rendered).not.toContain("UTC");
          expect(rendered).toContain(String(item.value));
        }
      }

      // The window and clock provenance is stated beside the fields, from the same
      // payload: an unavailable window names its reason instead of borrowing a span.
      const timeContext = summary.time_context;
      expect(timeContext, `no time context was published for ${entry.role}`).toBeTruthy();
      const text = article.textContent ?? "";
      expect(text).toContain(`Timestamps were read on clock ${String(timeContext?.clock)}`);
      expect(text).toContain(`(${String(timeContext?.clock_reason)})`);
      expect(text).toContain(
        `${String(timeContext?.window_from)} to ${String(timeContext?.window_to)}`,
      );
      expect(text).toContain(
        `(${displayEnum(String(timeContext?.window_status))} — ${String(timeContext?.window_reason)})`,
      );
      rolesChecked += 1;
    }

    // Every role the proof published and every field of every one of them was compared,
    // with both totals derived from the proof rather than from a written-in count.
    const publishedFields = Object.values(proof.narrative_snapshots)
      .filter((snapshot) => snapshot.available)
      .reduce(
        (total, snapshot) =>
          total + snapshot.summary.values.length + snapshot.summary.timestamps.length,
        0,
      );
    expect(fieldsChecked).toBe(publishedFields);
    expect(rolesChecked).toBe(proof.agreements.length);
    expect(publishedFields).toBeGreaterThan(0);
  });

  it("states three explicit absences without inventing a single value", () => {
    const proof = readProof();
    const { container } = renderDossier(proof.absent_case.role_snapshots, proof.absent_case as Proof);
    const published = proof.absent_case.role_snapshots;
    expect(published.available).toBe(false);
    expect(screen.getByText(`0 of ${published.roles.length} run roles carry a retained extension.`))
      .toBeInTheDocument();
    for (const entry of published.roles) {
      expect(entry.availability).toBe("unavailable");
      const article = roleArticle(entry.label);
      expect(within(article).getByText(/No retained extension is available for this role/))
        .toBeInTheDocument();
      expect(within(article).getAllByText(/No extension matched/).length).toBeGreaterThan(0);
    }
    // No metric table, no summary table, no value: an absence is not a zero. The
    // claim is scoped to the role articles, because tables belonging to other dossier
    // surfaces (the timeline) are not this role's evidence and must not be read as it.
    const roleTables = published.roles.flatMap((entry) =>
      within(roleArticle(entry.label)).queryAllByRole("table"),
    );
    expect(roleTables).toHaveLength(0);
    expect(container.querySelectorAll("h4[id^='role-snapshot-']")).toHaveLength(
      published.roles.length,
    );
    // The timeline's own table is not this role's evidence: it survives beside the
    // explicit absences instead of being dropped or read as a role measurement.
    const dossierTables = [...container.querySelectorAll("table.metric-table")];
    expect(dossierTables.length).toBeGreaterThan(0);
    for (const table of dossierTables) {
      for (const entry of published.roles) {
        expect(roleArticle(entry.label).contains(table)).toBe(false);
      }
    }
    // The snapshot declares NO context for these roles. The page stays explicit about
    // that: it shows the role's own reason and detail, and claims no execution model,
    // deposit, clock or currency the snapshot never carried.
    for (const entry of published.roles) {
      expect(entry.snapshot.context).toBeNull();
      const article = roleArticle(entry.label);
      if (entry.unavailable_detail) {
        expect(article.textContent).toContain(entry.unavailable_detail);
      }
      const text = article.textContent ?? "";
      expect(text).not.toMatch(/M4|10000|10 000|\bUTC\b|\bUSD\b/);
    }
  });

  it("renders a legacy dossier without the field exactly as before", () => {
    const proof = readProof();
    const { container } = renderDossier(undefined, proof);
    expect(screen.queryByRole("heading", { name: proof.role_snapshots.label })).toBeNull();
    // The rest of the dossier is untouched: the timeline and the native cards remain.
    expect(screen.getByRole("heading", { name: "Evaluation timeline" })).toBeInTheDocument();
    expect(screen.getByText("No selectable point")).toBeInTheDocument();
    expect(container.querySelectorAll("table.metric-table").length).toBeGreaterThan(0);
    expect(screen.getByRole("heading", { name: "Realized balance is not intratrade equity" }))
      .toBeInTheDocument();
  });

  it("shows the producer, registry, formula and sample of every persisted metric", () => {
    const proof = readProof();
    renderDossier(proof.role_snapshots, proof);
    let checked = 0;
    let published = 0;
    for (const entry of proof.role_snapshots.roles) {
      const narrative = proof.narrative_snapshots[entry.role];
      expect(narrative, `no narrative extension was published for ${entry.role}`).toBeTruthy();
      if (entry.availability !== "available") continue;
      expect(narrative.available).toBe(true);
      const article = roleArticle(entry.label);

      // The execution context renders each persisted fact by what it carries: an
      // unestablished fact names its own status and reason rather than a plausible
      // default, the one evidenced account currency keeps its value, and every fact
      // keeps the source reference the payload recorded for it.
      const context = narrative.context;
      expect(context, `no execution context was published for ${entry.role}`).toBeTruthy();
      for (const [key, fact] of Object.entries(context ?? {})) {
        const label = proof.role_snapshots.context_labels[key] ?? key;
        const term = [...article.querySelectorAll("dt")].find(
          (node) => node.textContent === label,
        );
        expect(term, `no context term was rendered for ${key}`).toBeTruthy();
        const value = term?.parentElement?.querySelector("dd")?.textContent ?? "";
        if (fact.value === null || fact.value === undefined) {
          const reason = fact.reason ?? "";
          expect(reason.length).toBeGreaterThan(0);
          expect(value).toContain(displayEnum(fact.status));
          expect(value).toContain(reason);
        } else if (typeof fact.value === "object") {
          expect(value).toContain(JSON.stringify(fact.value));
        } else {
          expect(value).toContain(displayedMetricValue(fact.value));
        }
        if (fact.source_ref) expect(value).toContain(fact.source_ref);
      }

      for (const group of narrative.groups) {
        for (const metric of group.metrics) {
          const cells = metricRow(article, metric.meaning).querySelectorAll("td");
          expect(cells).toHaveLength(8);
          checked += 1;
          published += 1;
          // A measured zero and an absent value stay distinguishable in the value cell:
          // a value is shown in the documented display format, a missing one keeps its
          // own status and reason and is never rendered as a zero.
          if (metric.value === null || metric.value === undefined) {
            expect(cells[0].textContent).toContain("Unavailable");
            expect(cells[0].textContent).toContain(displayEnum(metric.status));
            expect(cells[0].textContent?.startsWith("0")).toBe(false);
            if (metric.reason) expect(cells[0].textContent).toContain(metric.reason);
          } else {
            expect(cells[0].textContent?.startsWith(displayedMetricValue(metric.value))).toBe(true);
            expect(cells[0].textContent).not.toContain(displayEnum(metric.status));
            if (metric.reason) expect(cells[0].textContent).toContain(metric.reason);
          }
          // The unit cell carries the metric's own unit and, for a monetary metric, the
          // currency the payload recorded for it.
          expect(cells[1].textContent).toBe(
            `${metric.unit}${metric.currency ? ` · ${metric.currency}` : ""}`,
          );
          if (metric.currency) expect(metric.unit).toBe("account_currency");
          // The basis cell names the basis, and the curve and the window it was measured
          // over whenever the payload declares one for it.
          const basisParts = [metric.basis];
          if (metric.curve_basis && metric.curve_basis !== "not_applicable") {
            basisParts.push(metric.curve_basis);
          }
          if (metric.window_basis && metric.window_basis !== "not_applicable") {
            basisParts.push(metric.window_basis);
          }
          expect(cells[2].textContent).toBe(basisParts.join(" · "));
          // The status cell is the status plus every persisted quality flag, in words:
          // a descriptive flag is named, and nothing here claims the measurement is
          // profitable.
          const flags = metric.quality_flags ?? [];
          const expectedStatus =
            flags.length === 0
              ? displayEnum(metric.status)
              : `${displayEnum(metric.status)} · ${flags.map(displayEnum).join(", ")}`;
          expect(cells[3].textContent).toBe(expectedStatus);
          expect(cells[3].textContent).not.toMatch(/profitab/i);
          // The registry pair, the sample and its population, the count unit and the
          // formula family — all copied from this role's own payload.
          expect(cells[4].textContent).toBe(
            `${displayEnum(metric.source ?? "unavailable")} · ${displayEnum(metric.registry ?? "unavailable")}`,
          );
          expect(cells[4].textContent).toContain(displayEnum(metric.registry));
          expect(cells[5].textContent).toBe(
            metric.sample_size === null
              ? `unavailable · ${displayEnum(metric.sample_basis ?? "unavailable")}`
              : `${metric.sample_size} · ${displayEnum(metric.sample_basis ?? "unavailable")}`,
          );
          expect(cells[6].textContent).toBe(displayEnum(metric.count_basis ?? "unavailable"));
          expect(cells[7].textContent).toBe(metric.formula_version ?? "unavailable");
        }
      }
    }
    // Every metric the API reported for these roles is on the page, and the count agrees
    // with the agreements AND with the metric lists the same proof carries -- both totals
    // derived, never a written-in breadth.
    const reported = proof.agreements.reduce((total, role) => total + role.metric_count, 0);
    const expectedPublished = Object.values(proof.narrative_snapshots)
      .filter((snapshot) => snapshot.available)
      .reduce(
        (total, snapshot) =>
          total + snapshot.groups.reduce((count, group) => count + group.metrics.length, 0),
        0,
      );
    expect(reported).toBe(expectedPublished);
    expect(published).toBe(reported);
    expect(checked).toBeGreaterThan(0);
  });

  it("names each absent role's own reason and never borrows another candidate's body", () => {
    const proof = readProof();
    const published = proof.absent_case.role_snapshots;
    renderDossier(published, proof.absent_case as Proof);
    for (const entry of published.roles) {
      const article = roleArticle(entry.label);
      expect(within(article).queryAllByRole("table")).toHaveLength(0);
      // The scope printed is the candidate THIS read was resolved for.
      expect(entry.scoped_candidate_id).toBe(proof.absent_case.candidate_id);
      expect(
        within(article).getByText(
          `${entry.scoped_candidate_id} (row ${entry.scoped_candidate_db_id})`,
        ),
      ).toBeInTheDocument();
      expect(within(article).queryByText(new RegExp(proof.candidate_id))).toBeNull();
      // An absence is explicit: it names its own persisted reason.
      expect(entry.unavailable_reason).toBeTruthy();
      expect(
        within(article).getByText(new RegExp(displayEnum(entry.unavailable_reason ?? ""))),
      ).toBeInTheDocument();
      // The other candidate's REAL measurements for the same role name are not
      // substituted in here, and neither is its retained identity.
      const elsewhere = proof.narrative_snapshots[entry.role];
      if (!elsewhere?.available) continue;
      for (const group of elsewhere.groups) {
        for (const metric of group.metrics) {
          expect(within(article).queryByText(metric.meaning)).toBeNull();
        }
      }
      expect(within(article).queryByText(String(elsewhere.identity?.run_identity))).toBeNull();
    }
  });

  /* The GENUINELY captured chain: one real three-role drive (fake external MT5 only)
   * whose temporary database was closed and reopened, read through the real HTTP
   * surface. These three tests pin the React dossier to THAT observation rather than
   * to a snapshot invented beside it. */
  it("renders the genuinely captured three-role chain the API published after the reopen", () => {
    const proof = readProof();
    const captured = proof.capture;
    const published = captured.role_snapshots;
    expect(captured.source).toBe("real_three_role_driver_capture");
    expect(captured.dossier_status).toBe(200);
    expect(captured.narrative_status).toBe(200);
    expect(published.available).toBe(true);
    renderDossierFor(published, captured.candidate_id, captured.candidate_db_id);

    const persisted = new Map(
      captured.persisted_identities.map((row) => [row.role, row] as const),
    );
    const runs = new Set<string | null>();
    const digests = new Set<string>();
    const stages = new Set<string | null>();
    for (const entry of published.roles) {
      expect(entry.availability).toBe("available");
      const article = roleArticle(entry.label);
      const narrative = captured.narrative_snapshots[entry.role];
      const storage = captured.storage_projections[entry.role];
      const row = persisted.get(entry.role);
      expect(row, `no persisted row was published for ${entry.role}`).toBeTruthy();
      // The DECLARED scope, printed as the numeric row and the public slug together.
      expect(
        within(article).getByText(
          `${entry.scoped_candidate_id} (row ${entry.scoped_candidate_db_id})`,
        ),
      ).toBeInTheDocument();
      // ONE observation across the storage read model, the typed dossier payload and
      // the narrative: same identity, same versions, same content digests.
      expect(narrative.identity).toEqual(entry.snapshot?.identity);
      expect(storage.identity).toEqual(entry.snapshot?.identity);
      expect(narrative.evidence).toEqual(entry.snapshot?.evidence);
      expect(storage.evidence).toEqual(entry.snapshot?.evidence);
      expect(entry.run_identity).toBe(row?.run_identity);
      expect(entry.attempt_identity).toBe(row?.attempt_identity);
      expect(entry.snapshot?.evidence?.report_sha256).toBe(row?.report_sha256);
      expect(within(article).getByText(String(entry.run_identity))).toBeInTheDocument();
      const identity = entry.snapshot?.identity;
      const text = article.textContent ?? "";
      expect(text).toContain(String(identity?.schema_version));
      expect(text).toContain(String(identity?.calculation_version));
      expect(text).toContain(String(identity?.rich_calculation_version));
      // Every metric this role retained is on the page with its OWN VISIBLE value,
      // unit, status, quality flags and formula family -- and the value is the one the
      // payload measured, in the page's documented format.
      expect(narrative.groups.length).toBeGreaterThan(0);
      for (const group of narrative.groups) {
        for (const metric of group.metrics) {
          const cells = metricRow(article, metric.meaning).querySelectorAll("td");
          expect(cells).toHaveLength(8);
          expect(cells[0].textContent).toBe(expectedMetricValueCell(metric));
          if (metric.value === null) {
            expect(cells[0].textContent?.startsWith("0")).toBe(false);
          }
          expect(cells[1].textContent).toBe(
            `${metric.unit}${metric.currency ? ` · ${metric.currency}` : ""}`,
          );
          const flags = metric.quality_flags ?? [];
          expect(cells[3].textContent).toBe(
            flags.length === 0
              ? displayEnum(metric.status)
              : `${displayEnum(metric.status)} · ${flags.map(displayEnum).join(", ")}`,
          );
          expect(cells[4].textContent).toBe(
            `${displayEnum(metric.source ?? "unavailable")} · ${displayEnum(metric.registry ?? "unavailable")}`,
          );
          expect(cells[5].textContent).toBe(
            metric.sample_size === null
              ? `unavailable · ${displayEnum(metric.sample_basis ?? "unavailable")}`
              : `${metric.sample_size} · ${displayEnum(metric.sample_basis ?? "unavailable")}`,
          );
          expect(cells[6].textContent).toBe(displayEnum(metric.count_basis ?? "unavailable"));
          expect(cells[7].textContent).toBe(metric.formula_version ?? "unavailable");
        }
      }
      // ...and the performance summary's own fields, with the same rule: the visible
      // value, the unit, the basis with its population, and the absence with its reason.
      const summary = narrative.summary;
      expect(summary.available).toBe(true);
      for (const item of summary.values) {
        const cells = metricRow(article, displayEnum(item.field)).querySelectorAll("td");
        expect(cells).toHaveLength(4);
        expect(cells[0].textContent).toBe(expectedSummaryValueCell(item));
        expect(cells[1].textContent).toBe(
          `${item.unit}${item.currency ? ` · ${item.currency}` : ""}`,
        );
        expect(cells[2].textContent).toBe(expectedSummaryBasisCell(item));
        expect(cells[3].textContent).toBe(displayEnum(item.status));
        if (item.value === null || item.value === undefined) {
          expect(cells[0].textContent?.startsWith("0")).toBe(false);
        }
      }
      runs.add(entry.run_identity);
      stages.add(entry.stage);
      digests.add(String(entry.snapshot?.evidence?.snapshot_content_sha256));
    }
    // Three roles, three measurements: distinct run identities, stages and content
    // digests, so no role can be answering with a sibling's evidence.
    expect(runs.size).toBe(3);
    expect(digests.size).toBe(3);
    expect(stages).toEqual(new Set(["in-sample", "winner-revalidation", "out-of-sample"]));
  });

  it("renders every declared execution-context fact of every captured role", () => {
    const proof = readProof();
    const captured = proof.capture;
    const published = captured.role_snapshots;
    const declared = contractContextFields();
    const reportFacts = contractReportFactFields();
    expect(declared.length, "the contract's declared-context vocabulary did not parse")
      .toBeGreaterThan(0);
    expect(new Set(declared).size).toBe(declared.length);
    expect(reportFacts.length, "the contract's report-fact vocabulary did not parse")
      .toBeGreaterThan(0);
    expect(new Set(reportFacts).size).toBe(reportFacts.length);
    renderDossierFor(published, captured.candidate_id, captured.candidate_db_id);

    let checked = 0;
    const available = { declared: 0, report: 0 };
    const unavailable = { declared: 0, report: 0 };
    for (const entry of published.roles) {
      expect(entry.availability).toBe("available");
      const article = roleArticle(entry.label);
      const context = entry.snapshot?.context ?? {};
      // EVERY declared fact of the contract is carried by this role's own extension...
      for (const key of declared) {
        expect(Object.keys(context)).toContain(key);
      }
      // ...and no key on the page is invented: each one is either a fact the CALLER
      // declared or a fact the retained report itself establishes.
      for (const key of Object.keys(context)) {
        expect(declared.includes(key) || reportFacts.includes(key)).toBe(true);
      }
      for (const [key, fact] of Object.entries(context)) {
        const label = published.context_labels[key] ?? key;
        const term = [...article.querySelectorAll("dt")].find(
          (node) => node.textContent === label,
        );
        expect(term, `no context term was rendered for ${key}`).toBeTruthy();
        const value = term?.parentElement?.querySelector("dd")?.textContent ?? "";
        checked += 1;
        const taxonomy: "declared" | "report" = declared.includes(key) ? "declared" : "report";
        if (fact.value === null || fact.value === undefined) {
          // An unevidenced fact states its own status and reason, never a value.
          expect(value).toContain(displayEnum(fact.status));
          expect(value).toContain(fact.reason ?? "");
          unavailable[taxonomy] += 1;
        } else {
          expect(value).toContain(displayedMetricValue(fact.value));
          available[taxonomy] += 1;
        }
        if (fact.source_ref) expect(value).toContain(fact.source_ref);
      }
      // The capture must ACTUALLY carry the report-fact vocabulary too, so the coverage
      // loop above is a statement about this fixture rather than about an empty taxonomy.
      expect(Object.keys(context).filter((key) => reportFacts.includes(key)).length)
        .toBeGreaterThan(0);
    }
    expect(checked).toBeGreaterThan(0);
    // The capture PROVES both categories rather than assuming either: declared facts that ARE
    // available (the campaign's own window, a decisive run's observed model), declared facts
    // that stay UNKNOWN (no run here evidences its risk-sizing basis) and report facts these
    // retained bytes could not establish.
    expect(available.declared).toBeGreaterThan(0);
    expect(unavailable.declared).toBeGreaterThan(0);
    expect(unavailable.report).toBeGreaterThan(0);

    // The SAME fact is evidenced for the two decisive roles and explicitly absent for
    // the initial exploratory one: the model is never read out of the role's label, and the
    // risk-sizing basis stays UNKNOWN for every role.
    for (const entry of published.roles) {
      const context = entry.snapshot?.context ?? {};
      expect(context.risk_sizing?.status).not.toBe("available");
      if (entry.role === "initial_is") {
        expect(context.model?.status).not.toBe("available");
        expect(context.model?.value).toBeNull();
        expect(context.authentication?.status).not.toBe("available");
      } else {
        expect(context.model?.status).toBe("available");
        expect(context.model?.value).toBe(4);
        expect(entry.authentication.status).toBe("authenticated");
      }
    }
  });

  it("shows the captured lifecycle counts with their own denominators", () => {
    const proof = readProof();
    const captured = proof.capture;
    renderDossierFor(captured.role_snapshots, captured.candidate_id, captured.candidate_db_id);
    for (const entry of captured.role_snapshots.roles) {
      const article = roleArticle(entry.label);
      const metrics = captured.lifecycle[entry.role];
      expect(metrics, `no captured lifecycle row for ${entry.role}`).toBeTruthy();
      expect(Object.keys(metrics).sort()).toEqual(
        [
          "native_total_deals",
          "completed_trade_count",
          "incomplete_trade_count",
          "paired_slice_count",
        ].sort(),
      );
      for (const metric of Object.values(metrics)) {
        expect(metric.status).toBe("available");
        const cells = metricRow(article, metric.meaning).querySelectorAll("td");
        // The count unit the page prints is THIS metric's own declared denominator, and
        // the VISIBLE value is the count the payload measured: a measurable zero stays
        // `0` and is never drawn as a dash.
        expect(cells[6].textContent).toBe(displayEnum(String(metric.count_basis)));
        expect(cells[0].textContent).toBe(expectedMetricValueCell(metric));
        if (metric.value === 0) {
          expect(cells[0].textContent?.startsWith("0")).toBe(true);
        }
      }
      // One full round trip per operation: two deal rows, one completed operation,
      // one attributed slice and nothing left open -- three counts, not one relabeled.
      expect(metrics.native_total_deals.value).toBe(
        2 * (metrics.completed_trade_count.value as number),
      );
      expect(metrics.paired_slice_count.value).toBe(metrics.completed_trade_count.value);
      expect(metrics.incomplete_trade_count.value).toBe(0);
      // The gross-based closing-deal columns keep THEIR own population.
      const summary = captured.narrative_snapshots[entry.role].summary;
      for (const field of ["trade_count", "net_profit", "win_rate_percent"]) {
        const item = summary.values.find((value) => value.field === field);
        expect(item?.population, `no ${field} population was published`).toBe(
          "closing_deal_rows",
        );
      }
    }
  });

  it("renders each captured AC21 population with its visible counts", (context) => {
    /* The other populations AC21 names, captured through the same real seams and read
     * back through the real reopened API. The blocks are the REAL published ones (their
     * labels, columns and context labels come from the capture); only the role under test
     * is placed in the block, so each case is rendered from its own published entry and a
     * role the existing gates never promoted is checked as an explicit absence. */
    const proof = readProof();
    const capture = proof.capture;
    requireSection(context, capture, "lifecycle_cases");
    const cases = capture.lifecycle_cases;
    expect(Object.keys(cases).sort()).toEqual([
      "ambiguous", "open_at_end", "partial_exit", "zero_completed",
    ]);
    for (const [name, scenario] of Object.entries(cases)) {
      expect(scenario.case).toBe(name);
      expect(scenario.outcome_error).toBeNull();
      let covered = 0;
      for (const [role, caseRole] of Object.entries(scenario.roles)) {
        if (caseRole.shape === "baseline") {
          // A role whose report did not carry this case is never presented as it.
          expect(caseRole.entry).toBeNull();
          continue;
        }
        expect(caseRole.retained, `${name}/${role}: ${caseRole.availability}`).toBe(true);
        const entry = caseRole.entry;
        expect(entry, `${name}/${role} published no extension`).toBeTruthy();
        expect(entry!.role).toBe(role);
        const view = renderDossierFor(
          { ...capture.role_snapshots, roles: [entry!] } as RoleSnapshotsProjection,
          capture.candidate_id,
          capture.candidate_db_id,
        );
        try {
          // Scoped to THIS render's own container, and unmounted before the next case:
          // an accumulator left mounted between iterations is the test's own artefact,
          // and two live dossiers would resolve one global heading twice.
          const article = roleArticleIn(view.container as HTMLElement, entry!.label);
          for (const metric of Object.values(caseRole.counts)) {
            const cells = metricRow(article, metric.meaning).querySelectorAll("td");
            expect(cells[0].textContent).toBe(expectedMetricValueCell(metric));
            if (metric.value === 0) {
              expect(cells[0].textContent?.startsWith("0")).toBe(true);
            }
            if (metric.status !== "available") {
              expect(cells[0].textContent).toContain(metric.reason ?? "");
            }
          }
        } finally {
          view.unmount();
        }
        covered += 1;
      }
      expect(covered).toBeGreaterThan(0);
    }
  });
});

/** The declarations of ONE rule in the shell's stylesheet, read from the file.
 *
 * The wrapping that keeps a long identity inside its card is a STYLE, and jsdom
 * computes no cascade: `getComputedStyle` there resolves neither `var()` nor a grid
 * track, so a rendered assertion would report every element as unconstrained and
 * pass whatever the stylesheet happened to say. What is read here is the rule's own
 * source, and the assertions below follow whatever token and property it declares
 * instead of restating them. */
function appCssDeclarations(selector: string): Record<string, string> {
  // The suite's root is `frontend/`, so the first candidate is the ordinary one;
  // the second covers a run started from the repository root.
  let css = "";
  for (const candidate of [
    join(process.cwd(), "src", "styles", "app.css"),
    join(process.cwd(), "frontend", "src", "styles", "app.css"),
  ]) {
    if (existsSync(candidate)) {
      css = readFileSync(candidate, "utf8");
      break;
    }
  }
  if (!css) throw new Error("src/styles/app.css was not found from the Vitest root");
  const escaped = selector.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  // The anchor accepts a newline OR a closing brace, because the stylesheet puts
  // short rules on one line: `.decision-summary dd` follows its sibling's `}` rather
  // than starting a line, and a selector that matched nothing would throw below.
  const match = new RegExp(`(?:^|[\\n}])\\s*${escaped}\\s*\\{([^}]*)\\}`).exec(css);
  if (!match) throw new Error(`app.css declares no ${selector} rule`);
  return Object.fromEntries(
    match[1]
      .split(";")
      .map((declaration) => declaration.split(":"))
      .filter((parts) => parts.length === 2)
      .map(([name, value]) => [name.trim(), value.trim()]),
  );
}

/** One long unbroken token, in the shape that widened the page.
 *
 * 20260804-eurusd-d1-rsi2-connors-001-winner-revalidation-attempt, and the same
 * token again with a suffix: a wrapped PHRASE would never have overflowed, and a
 * shorter token would have fitted the narrowest track. */
const LONG_IDENTITY = "20260804-eurusd-d1-rsi2-connors-001-winner-revalidation-attempt";

/** The other token the narrow viewport run measured: one unbroken 47-character
 * snake_case value, `authenticated_professional_source_is_unresolved`, carried as a
 * role's `unavailable_detail` on the availability line. */
const UNAVAILABLE_DETAIL = "authenticated_professional_source_is_unresolved";

/** The `unavailable_reason` that travels beside it on the same line. */
const UNAVAILABLE_REASON = "source_not_resolved";

function identityMetric(): RoleSnapshotProjection["groups"][number]["metrics"][number] {
  return {
    registry: "rich",
    identifier: "net_profit",
    meaning: "Net profit over the full report window",
    unit: "account_currency",
    source: "rtb_derived",
    basis: "signed_economics",
    formula_version: "performance-summary-v1",
    curve_basis: "balance",
    count_basis: "closing_deal_rows",
    window_basis: "full_report_window",
    value: 0,
    status: "available",
    reason: "reused_rtb_derivation",
    currency: "USD",
    sample_size: 1,
    sample_basis: "closing_deal_rows",
    quality_flags: [],
  };
}

/** A role whose run, attempt, scope and limitation are all the long token.
 *
 * Built here rather than taken from the session proof: this test is about what the
 * component does with a LONG value, so it must control the length itself. */
function longIdentityEntry(): RoleSnapshotRoleEntryProjection {
  return {
    role: "selected_is",
    label: "IS revalidado",
    stage: "winner-revalidation",
    scoped_candidate_db_id: 12,
    scoped_candidate_id: LONG_IDENTITY,
    backtest_id: 41,
    run_identity: `${LONG_IDENTITY}-run`,
    attempt_identity: LONG_IDENTITY,
    scoped_attempt_identity: `${LONG_IDENTITY}-scoped`,
    availability: "available",
    unavailable_reason: null,
    unavailable_detail: null,
    authentication: {
      available: false,
      status: "unavailable",
      limitation: `${LONG_IDENTITY}-limitation`,
    },
    snapshot: {
      available: true,
      unavailable_reason: null,
      unavailable_detail: null,
      identity: {
        candidate_id: LONG_IDENTITY,
        run_identity: `${LONG_IDENTITY}-run`,
        stage: "winner-revalidation",
        role: "selected_is",
        attempt_identity: LONG_IDENTITY,
        schema_version: 1,
        calculation_version: "backtest-snapshot-v1",
        rich_calculation_version: "backtest-rich-v1",
      },
      evidence: null,
      context: null,
      groups: [
        { key: "economy", label: "Economía", metrics: [identityMetric()] },
      ],
      panels: [],
      summary: {
        available: false,
        unavailable_reason: "this_extension_version_predates_the_summary_section",
        values: [],
        timestamps: [],
        time_context: null,
      },
      notes: [],
    },
  };
}

describe("a long retained identity inside the dossier", () => {
  const entry = longIdentityEntry();
  const snapshots: RoleSnapshotsProjection = {
    available: true,
    label: "Contexto y extensión retenida por rol",
    note: "Cada rol responde con la extensión que su propia ejecución retuvo.",
    columns: { metric: "Métrica" },
    identity_labels: { role: "Rol" },
    context_labels: {},
    roles: [entry],
  };

  it("renders every identity whole and names its metric table as a focusable region", () => {
    const { container } = renderDossierFor(snapshots, LONG_IDENTITY, entry.scoped_candidate_db_id);
    const article = roleArticleIn(container as HTMLElement, entry.label);

    // The values the payload carried, complete: an identity that was shortened to
    // fit -- an ellipsis, a middle-dot elision, a prefix -- would fail here, and
    // that is the failure mode this test exists for.
    expect(within(article).getByText(`${LONG_IDENTITY}-run`)).toBeInTheDocument();
    expect(within(article).getAllByText(LONG_IDENTITY).length).toBeGreaterThan(0);
    expect(within(article).getByText(`${LONG_IDENTITY}-scoped`)).toBeInTheDocument();
    expect(article.textContent).toContain(`${LONG_IDENTITY}-limitation`);
    expect(article.textContent).not.toContain("…");

    // The table scrolls locally, so it is focusable and it says which table it is:
    // `role="group"` because an `aria-label` on a bare `div` is not exposed at all.
    const region = screen.getByRole("group", { name: `Economía · ${entry.label}` });
    expect(region).toHaveAttribute("tabindex", "0");
    expect(within(region).getByRole("table")).toBeInTheDocument();
  });

  it("constrains the identity block and wraps its values instead of widening the page", () => {
    // Measured on the capture: a 390px viewport produced a 909px document, because
    // the identity block builds ONE implicit column out of the `display: grid` its
    // class carries, and an implicit `auto` track grows to the widest thing it
    // holds -- here, one unbroken identifier.
    expect(appCssDeclarations(".decision-summary")["grid-auto-columns"]).toMatch(
      /^minmax\(0[^,]*,\s*1fr\)$/,
    );
    // An item's automatic minimum size is the other half: the track can only stay
    // inside the card if the item is allowed to shrink.
    expect(appCssDeclarations(".decision-summary > div")["min-width"]).toBe("0");
    // `anywhere` and NOT `break-word`: only `anywhere` also shrinks the element's
    // MIN-CONTENT contribution, which is the thing the track is sized against.
    expect(appCssDeclarations(".decision-summary dd")["overflow-wrap"]).toBe("anywhere");
  });

  it("wraps the technical disclosure's own identifiers, which are not code elements", () => {
    // The authenticated-attempt and checkpoint lists print their identifiers as
    // plain text, so the stylesheet's `code` rule does not reach them. The list
    // itself is rendered by `EvaluationDossier`; the rule that contains it is
    // pinned here, beside the other long-identity containment this unit added.
    expect(appCssDeclarations(".technical-evidence li")["overflow-wrap"]).toBe("anywhere");
  });

  it("prints the machine time context in full and wraps it locally", () => {
    /* The summary's time-context line is the only place the clock provenance is
     * stated, and it carries a clock name plus underscore reasons that offer no
     * break opportunity. This pins BOTH halves: nothing about the line may be
     * shortened to fit, and the containment that lets it wrap belongs to the line
     * itself rather than to the page. */
    const withContext = longIdentityEntry();
    withContext.snapshot.summary = {
      ...withContext.snapshot.summary,
      available: true,
      time_context: {
        clock: "broker_server_naive_unknown_offset",
        clock_reason: "summary_times_are_the_report_own_naive_broker_timestamps",
        window_from: "2024-01-01",
        window_to: "2024-12-31",
        window_status: "available",
        window_reason: "declared_by_the_caller",
      },
    };
    const { container } = renderDossierFor(
      { ...snapshots, roles: [withContext] },
      LONG_IDENTITY,
      withContext.scoped_candidate_db_id,
    );
    const article = roleArticleIn(container as HTMLElement, withContext.label);

    const timeContext = article.querySelector(".role-snapshot-time-context");
    expect(timeContext).not.toBeNull();
    expect(timeContext?.textContent).toContain(
      "Timestamps were read on clock broker_server_naive_unknown_offset",
    );
    expect(timeContext?.textContent).toContain(
      "summary_times_are_the_report_own_naive_broker_timestamps",
    );
    expect(timeContext?.textContent).toContain("declared_by_the_caller");
    expect(timeContext?.textContent).toContain("2024-01-01 to 2024-12-31");
    expect(article.textContent).not.toContain("…");

    // The containment is that line's own class, not a page-wide overflow rule.
    expect(appCssDeclarations(".role-snapshot-time-context")["overflow-wrap"]).toBe("anywhere");
  });

  it("wraps the availability line that names an unresolved source", () => {
    /* The availability paragraph is the other place an underscore reason travels as
     * plain text -- `Retained extension: unavailable — <reason> (<detail>)`, with no
     * break opportunity in either token -- and the 320px run measured the document at
     * 370px against a 320px viewport on exactly this line. jsdom computes no layout,
     * so what is asserted here is the class HOOK the stylesheet is written against and
     * the token staying whole inside that paragraph; `.role-availability`'s own
     * `overflow-wrap` rule below is what actually prevents the overflow. No width is
     * read, because none is measurable in this environment. */
    const unresolved = longIdentityEntry();
    unresolved.availability = "unavailable";
    unresolved.unavailable_reason = UNAVAILABLE_REASON;
    unresolved.unavailable_detail = UNAVAILABLE_DETAIL;
    // An entry with no retained extension carries no snapshot, so the fixture does not
    // claim one while its availability line says otherwise.
    unresolved.snapshot = { ...unresolved.snapshot, available: false };
    const { container } = renderDossierFor(
      { ...snapshots, roles: [unresolved] },
      LONG_IDENTITY,
      unresolved.scoped_candidate_db_id,
    );
    const article = roleArticleIn(container as HTMLElement, unresolved.label);

    const paragraph = article.querySelector("p.role-availability");
    expect(paragraph).not.toBeNull();
    expect(paragraph?.textContent).toContain("Retained extension:");
    expect(paragraph?.textContent).toContain(displayEnum(unresolved.availability));
    expect(paragraph?.textContent).toContain(displayEnum(UNAVAILABLE_REASON));
    // The detail is printed whole: an elision to make it fit would fail here.
    expect(paragraph?.textContent).toContain(UNAVAILABLE_DETAIL);
    expect(article.textContent).not.toContain("…");

    // The containment is that line's own class, not a page-wide overflow rule.
    expect(appCssDeclarations(".role-availability")["overflow-wrap"]).toBe("anywhere");
  });

  it("collapses run provenance behind a keyboard-operable disclosure and keeps metrics outside it", async () => {
    /* Progressive disclosure: the raw identity/provenance block moves under the SAME
     * `<details class="technical-evidence">` convention the sibling EvaluationDossier
     * uses, so the panel leads with the decision and the measured metrics and the run
     * identity becomes an explicit opt-in. This pins the four things that make that
     * correct rather than merely shorter: the disclosure is CLOSED by default, the
     * identity VALUES survive the fold (nothing is dropped, only deferred), the metric
     * table and its summary live OUTSIDE the fold (so a reader never has to open
     * provenance to see the measurement), and the summary is a real keyboard affordance
     * (native `<summary>` toggles on Enter/Space). jsdom keeps closed `<details>`
     * children in the DOM, so presence is checked structurally, never via visibility. */
    const user = userEvent.setup();
    const { container } = renderDossierFor(snapshots, LONG_IDENTITY, entry.scoped_candidate_db_id);
    const article = roleArticleIn(container as HTMLElement, entry.label);

    const disclosure = article.querySelector("details.role-provenance");
    expect(disclosure).not.toBeNull();
    const summary = disclosure?.querySelector("summary");
    expect(summary?.textContent).toBe("Run identity and provenance");

    // Closed by default, and the identity is folded inside it.
    expect((disclosure as HTMLDetailsElement).open).toBe(false);
    const identity = disclosure?.querySelector("dl.decision-summary");
    expect(identity).not.toBeNull();
    expect(within(identity as HTMLElement).getByText(`${LONG_IDENTITY}-run`)).toBeInTheDocument();

    // The decision sentence and the measured metric table are OUTSIDE the fold.
    const availability = article.querySelector("p.role-availability");
    expect(availability?.closest("details")).toBeNull();
    const metricTable = within(article).getByRole("table");
    expect(metricTable.closest("details")).toBeNull();

    /* Metrics-first: the execution-context facts (raw reason tokens + sha256 source
     * references) are ALSO behind a disclosure, and it comes AFTER the metric table, so
     * the first painted screen of a role leads with the decision and the measurement, not
     * provenance. Second half of the readability fix, pinned so a reorder cannot silently
     * put raw tokens back on top. */
    const contextDisclosure = article.querySelector("details.role-context");
    expect(contextDisclosure).not.toBeNull();
    expect((contextDisclosure as HTMLDetailsElement).open).toBe(false);
    expect(contextDisclosure?.querySelector("summary")?.textContent).toBe("Execution context");
    // The context facts survive inside the fold (deferred, never dropped) -- this fixture's
    // context is empty, so ContextFacts renders its own "no context" notice rather than a
    // dl; either way the disclosure must carry content, not be an empty shell.
    expect(contextDisclosure?.children.length).toBeGreaterThan(1); // summary + body
    // Metric table precedes the context disclosure in document order.
    const flow = [...article.querySelectorAll("table.metric-table, details.role-context")];
    const firstTable = flow.findIndex((n) => n.tagName === "TABLE");
    const firstContext = flow.findIndex((n) => n.tagName === "DETAILS");
    expect(firstTable).toBeGreaterThanOrEqual(0);
    expect(firstContext).toBeGreaterThan(firstTable);

    // Operable toggle: native `<summary>` activation flips `open` (and jsdom implements
    // the activation behavior on the synthesized click, exactly as the sibling
    // EvaluationDossier disclosure test relies on). Keyboard access comes from the native
    // `<summary>` being in the tab order and the browser's own default activation, not
    // from a hand-rolled handler this component adds.
    await user.click(summary as HTMLElement);
    expect((disclosure as HTMLDetailsElement).open).toBe(true);
    await user.click(summary as HTMLElement);
    expect((disclosure as HTMLDetailsElement).open).toBe(false);
  });
});
