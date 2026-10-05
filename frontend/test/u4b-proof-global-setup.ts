/**
 * u4b-proof-global-setup.ts — the gate that hands the after-reopen proof to the suites that read it.
 *
 * WHY THIS EXISTS
 * ---------------
 * `frontend/report/backtest/page.test.js`, `frontend/report/final-results/page.test.mjs` and
 * `frontend/src/components/RoleSnapshot.test.tsx` each read one real after-reopen capture. The
 * committed core fixture is a strict SUBSET of it, so seven labels whose reads need one of the
 * three heavy sections (`capture.pages`, `capture.narrative_blocks`, `capture.lifecycle_cases`)
 * SKIP on a bare checkout. `npm test` is the normal applicable gate, and a skip there is a hole
 * in the gate, not a coverage note: this module provisions a COMPLETE capture BEFORE any suite
 * starts and hands it to the workers through `RTB_U4B_REOPEN_PROOF`, so all seven run and none
 * of them can silently step aside.
 *
 * It does not produce a second observation and it does not own the producer. The producer step
 * is the one already committed in `scripts/reopen_proof_run.py` (`--gate-capture`), invoked ONCE
 * per vitest run, and the path it writes is the path this module reads from that command's own
 * output rather than guessing. That command never runs vitest, so nothing here recurses; the
 * backend gate stays `pytest` and never invokes npm.
 *
 * WHAT IT DOES, IN ORDER
 * ----------------------
 * 1. `RTB_U4B_REOPEN_PROOF_CORE` set: the documented OFFLINE path. Nothing is provisioned, no
 *    gate mode, no guard, no child process — tier 1 behaves exactly as its README describes.
 * 2. `RTB_U4B_REOPEN_PROOF` set: an explicit override, the path the tier-2 runner
 *    (`scripts/reopen_proof_run.py`) and a control use. It is VERIFIED (complete, every key the
 *    consumers read, all three heavy sections) and never re-produced. An absent or incomplete
 *    artifact is REFUSED here, because the gate does not hand an unverified artifact to labels
 *    that require one; the committed core is reached by setting the CORE variable instead.
 * 3. Neither set: provision through the committed producer step into
 *    `<checkout>/.rtb-oos-visual-check/delivery-commits-01/gate-capture-01/`. GATE MODE is on.
 *
 * GATE MODE means two things, and both fail closed:
 *
 * * the three consumers REFUSE (never skip) a required section the capture does not carry, and
 * * the teardown reads the machine-readable vitest JSON report this config writes and requires
 *   every required label to be present and neither skipped nor failed. The list is not written
 *   here: it is DERIVED from the consumers' own sources by `derive_references()` in
 *   `scripts/reopen_proof_fixture.py` and printed by the producer step, so a label added to a
 *   suite is enforced instead of forgotten.
 *
 * A vitest invocation that runs a SUBSET in gate mode therefore fails the guard, naming every
 * required label it did not run: "every required label ran and passed in this invocation" is
 * the property the gate exists to state, and a partial proof is not a proof. Set
 * `RTB_U4B_REOPEN_PROOF` (or `RTB_U4B_REOPEN_PROOF_CORE`) to run a subset outside gate mode,
 * which is exactly what the tier-2 runner does for its per-suite report.
 *
 * The guard's verdict is reported by setting `process.exitCode`, not by throwing: vitest catches
 * an error raised in global teardown, logs it, and still exits 0 (measured against vitest
 * 4.1.10), so a throw there would be a red message on a green gate.
 */

import { spawnSync } from "node:child_process";
import { existsSync, readFileSync } from "node:fs";
import { join, resolve } from "node:path";

/** The variable the three consumers already read, and the one this gate sets for them. */
export const PROOF_ENV = "RTB_U4B_REOPEN_PROOF";
/** The variable that moves the committed core the consumers fall back to. */
export const CORE_ENV = "RTB_U4B_REOPEN_PROOF_CORE";
/** Set by this module (and honoured if a control sets it) so consumers refuse instead of skipping. */
export const GATE_MODE_ENV = "RTB_U4B_REOPEN_PROOF_GATE";
/** The producer step's override seam, owned by `scripts/reopen_proof_run.py`. */
export const PRODUCER_CMD_ENV = "RTB_U4B_PRODUCER_CMD";

/** The producer step's one-line interface: `RTB-GATE-CAPTURE=<path>`, and the labels line. */
const CAPTURE_LINE = "RTB-GATE-CAPTURE=";
const SOURCE_LINE = "RTB-GATE-CAPTURE-SOURCE=";
const LABELS_LINE = "RTB-GATE-REQUIRED-LABELS=";

export type RequiredLabel = { section: string; suite: string; label: string };

export type GateCapture = { artifact: string; source: string; required: RequiredLabel[] };

export type CommandResult = { status: number | null; stdout: string; stderr: string };

export type CommandRunner = (argv: readonly string[], cwd: string) => CommandResult;

/** One instance of the metadata the consumers must not skip, as the label the report names. */
export type LabelVerdict = {
  suite: string;
  label: string;
  section: string;
  status: string;
  scheduled: boolean;
};

export type GateReportVerdict = {
  ok: boolean;
  offenders: LabelVerdict[];
  checked: number;
};

/** Where the repository root is. The consumers locate it the same way, from the vitest root. */
export function repositoryRoot(cwd: string = process.cwd()): string {
  for (const candidate of [resolve(cwd), resolve(cwd, "..")]) {
    if (
      existsSync(join(candidate, "backend", "src", "rtb")) &&
      existsSync(join(candidate, "frontend", "vite.config.ts"))
    ) {
      return candidate;
    }
  }
  throw new Error(
    `the repository root could not be located from ${cwd}: both backend/src/rtb and `
      + "frontend/vite.config.ts must be one level below it, because this gate resolves the "
      + "producer step, the pinned interpreter and the capture directory from there",
  );
}

/** The ONE owned directory a gate capture is produced into, and the report the guard reads. */
export const OWNED_ROOT = join(
  repositoryRoot(),
  ".rtb-oos-visual-check",
  "delivery-commits-01",
);
export const GATE_DIR = join(OWNED_ROOT, "gate-capture-01");
export const GATE_REPORT_PATH = join(GATE_DIR, "vitest-report.json");

function lastLine(stdout: string, prefix: string): string | null {
  const found = stdout
    .split(/\r?\n/)
    .filter((line) => line.startsWith(prefix))
    .map((line) => line.slice(prefix.length).trim());
  return found.length > 0 ? found[found.length - 1] : null;
}

/** Read the producer step's machine lines. A missing or malformed line is a REFUSAL. */
export function parseGateLines(stdout: string): GateCapture {
  const artifact = lastLine(stdout, CAPTURE_LINE);
  if (artifact === null || artifact.length === 0) {
    throw new Error(
      `the committed producer step printed no ${CAPTURE_LINE}<path> line, so the gate has no `
        + "artifact to hand its labels; its output is the only authority for that path",
    );
  }
  const source = lastLine(stdout, SOURCE_LINE) ?? "unknown";
  const rawLabels = lastLine(stdout, LABELS_LINE);
  if (rawLabels === null) {
    throw new Error(
      `the committed producer step printed no ${LABELS_LINE}<json> line, so the gate cannot `
        + "know which labels must run; the list is derived from the consumers' own sources and "
        + "is never restated here",
    );
  }
  let parsed: unknown;
  try {
    parsed = JSON.parse(rawLabels);
  } catch (error) {
    throw new Error(
      `the ${LABELS_LINE} line is not JSON: ${(error as Error).message}; the gate refuses `
        + "rather than enforcing a list it could not read",
    );
  }
  if (!Array.isArray(parsed) || parsed.length === 0) {
    throw new Error(
      `the ${LABELS_LINE} line names no label, so the gate would pass by enforcing nothing`,
    );
  }
  const required = parsed.map((entry) => {
    const record = entry as Partial<RequiredLabel>;
    if (
      typeof record?.section !== "string"
      || typeof record?.suite !== "string"
      || typeof record?.label !== "string"
    ) {
      throw new Error(
        `the ${LABELS_LINE} line carries an entry without section/suite/label: `
          + JSON.stringify(entry),
      );
    }
    return { section: record.section, suite: record.suite, label: record.label };
  });
  return { artifact, source, required };
}

/**
 * Run the committed producer step once. It produces the capture when none usable is there,
 * verifies and reuses one that is, and never runs vitest.
 */
export function provisionGateCapture(options: {
  repoRoot: string;
  gateDir: string;
  python: string;
  runner: CommandRunner;
  reuse: string | null;
}): GateCapture {
  const argv = [
    options.python,
    join(options.repoRoot, "scripts", "reopen_proof_run.py"),
    "--gate-capture",
    "--out",
    options.gateDir,
  ];
  if (options.reuse !== null) {
    argv.push("--reuse", options.reuse);
  }
  const result = options.runner(argv, options.repoRoot);
  if (result.status !== 0) {
    const detail = result.stderr.trim().split(/\r?\n/).slice(-12).join("\n");
    throw new Error(
      `the committed producer step exited ${result.status === null ? "without a status" : result.status}, `
        + "so the gate has no complete capture and does NOT fall back to a fixture that skips "
        + "its own required labels.\n" + argv.join(" ") + (detail ? `\n${detail}` : ""),
    );
  }
  return parseGateLines(result.stdout);
}

/**
 * The guard's decision, as a pure function of the machine-readable report and the derived list.
 *
 * EVERY required label must be present in the report and `passed`. A label the report does not
 * carry at all is an offender too -- `not-scheduled` when its suite did not run, `missing` when
 * the suite ran without it -- because "the report does not mention it" and "it ran" are
 * different statements, and only the second is the gate's claim. A required label that SKIPS is
 * the exact hole this gate exists to close.
 */
export function evaluateGateReport(
  report: unknown,
  required: readonly RequiredLabel[],
  repoRoot: string,
): GateReportVerdict {
  const body = report as { testResults?: unknown } | null;
  const suites = Array.isArray(body?.testResults) ? (body?.testResults as unknown[]) : null;
  if (suites === null) {
    throw new Error(
      "the machine-readable vitest report carries no `testResults`, so the gate cannot tell "
        + "which of its required labels ran",
    );
  }
  const results = new Map<string, Map<string, string>>();
  for (const entry of suites) {
    const record = entry as { name?: unknown; assertionResults?: unknown };
    if (typeof record?.name !== "string" || !Array.isArray(record?.assertionResults)) continue;
    const key = resolve(record.name).toLowerCase();
    const byLabel = results.get(key) ?? new Map<string, string>();
    for (const assertion of record.assertionResults as unknown[]) {
      const item = assertion as { title?: unknown; status?: unknown };
      if (typeof item?.title !== "string") continue;
      byLabel.set(item.title, typeof item?.status === "string" ? item.status : "unknown");
    }
    results.set(key, byLabel);
  }

  const verdicts: LabelVerdict[] = required.map((entry) => {
    const byLabel = results.get(resolve(repoRoot, entry.suite).toLowerCase());
    const scheduled = byLabel !== undefined;
    const status = byLabel?.get(entry.label) ?? (scheduled ? "missing" : "not-scheduled");
    return { ...entry, status, scheduled };
  });
  const offenders = verdicts.filter((verdict) => verdict.status !== "passed");
  return { ok: offenders.length === 0, offenders, checked: verdicts.length };
}

/** The message the gate prints when a required label did not run. */
export function gateFailureMessage(
  verdict: GateReportVerdict,
  required: readonly RequiredLabel[],
): string {
  const lines = verdict.offenders.map(
    (entry) =>
      `  - ${entry.status.toUpperCase()}  ${entry.suite} :: ${entry.label}`
        + (entry.scheduled ? "" : "  (its suite did not run in this invocation)"),
  );
  return [
    `the gate requires all ${required.length} of its derived labels to run and pass; `
      + `${verdict.offenders.length} did not:`,
    ...lines,
    "a required label that SKIPS is a hole in the gate, and a missing one means the suite that",
    "carries it did not run in this invocation. Run the whole gate with `npm test`, or set",
    `  ${PROOF_ENV}=<complete capture>`,
    "to run a subset outside gate mode (the tier-2 runner does this for its per-suite report).",
  ].join("\n");
}

/** The real runner: one foreground child, no shell, bounded buffered output. */
export function spawnRunner(argv: readonly string[], cwd: string): CommandResult {
  const completed = spawnSync(argv[0], argv.slice(1), {
    cwd,
    env: process.env,
    encoding: "utf8",
    maxBuffer: 32 * 1024 * 1024,
  });
  const error = completed.error as Error | undefined;
  return {
    status: completed.status,
    stdout: completed.stdout ?? "",
    stderr: `${completed.stderr ?? ""}${error ? `\n${error.message}` : ""}`,
  };
}

let requiredLabels: readonly RequiredLabel[] = [];

export function requiredGateLabels(): readonly RequiredLabel[] {
  return requiredLabels;
}

/** The guard: read the report the config's JSON reporter wrote, and refuse on any offender.
 *
 * Both a failed verdict and an unreadable report set `process.exitCode`, because vitest swallows
 * an exception raised in global teardown (measured against 4.1.10): throwing alone would print
 * the refusal and still exit 0.
 */
export function enforceGateReport(
  reportPath: string,
  required: readonly RequiredLabel[],
  repoRoot: string,
): GateReportVerdict {
  try {
    if (!existsSync(reportPath)) {
      throw new Error(
        `gate mode is on and no machine-readable vitest report was written at ${reportPath}, so `
          + "the gate cannot prove its required labels ran",
      );
    }
    const verdict = evaluateGateReport(
      JSON.parse(readFileSync(reportPath, "utf8")),
      required,
      repoRoot,
    );
    if (verdict.ok) return verdict;
    process.exitCode = 1;
    console.error(`\n[${GATE_MODE_ENV}] ${gateFailureMessage(verdict, required)}\n`);
    return verdict;
  } catch (error) {
    process.exitCode = 1;
    console.error(
      `\n[${GATE_MODE_ENV}] the gate could not be enforced: ${(error as Error).message}\n`,
    );
    return { ok: false, offenders: [], checked: 0 };
  }
}

export default async function setup(): Promise<(() => void) | void> {
  if (process.env[CORE_ENV]) {
    console.log(
      `[u4b-proof] ${CORE_ENV} is set, so the committed core is the artifact this run reads: `
        + "the offline tier is unchanged and this gate provisions nothing.",
    );
    return undefined;
  }

  const repoRoot = repositoryRoot();
  const declared = process.env[PROOF_ENV]?.trim();
  const explicit = declared ? declared : null;
  const forcedGate = process.env[GATE_MODE_ENV] === "1";
  const capture = provisionGateCapture({
    repoRoot,
    gateDir: GATE_DIR,
    python: join(repoRoot, ".venv", "Scripts", "python.exe"),
    runner: spawnRunner,
    reuse: explicit,
  });
  process.env[PROOF_ENV] = capture.artifact;
  requiredLabels = capture.required;
  const producedByGate = explicit === null;
  if (producedByGate || forcedGate) {
    process.env[GATE_MODE_ENV] = "1";
  } else {
    delete process.env[GATE_MODE_ENV];
  }
  console.log(
    `[u4b-proof] capture ${capture.source}: ${capture.artifact}\n`
      + `[u4b-proof] ${capture.required.length} required label(s); gate mode `
      + `${process.env[GATE_MODE_ENV] === "1" ? "ON" : "off (an explicit override decides)"}`,
  );

  if (process.env[GATE_MODE_ENV] !== "1") {
    return undefined;
  }
  return () => {
    enforceGateReport(GATE_REPORT_PATH, capture.required, repoRoot);
  };
}
