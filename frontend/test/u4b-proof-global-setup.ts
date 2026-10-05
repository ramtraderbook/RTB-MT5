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
 * OUTPUT ROOTS, AND WHY BOTH ARE REDIRECTABLE
 * -------------------------------------------
 * A verifier who cannot confine a gate's outputs cannot run it, so every destination is chosen
 * before any child starts, resolved to an absolute path, and required to live inside this
 * checkout's owned tree:
 *
 * * `RTB_U4B_GATE_DIR` moves the gate's ONE directory — the capture, the producer log and the
 *   machine-readable report. Default:
 *   `<checkout>/.rtb-oos-visual-check/delivery-commits-01/gate-capture-01/`. In gate mode this
 *   module creates it when it is absent, because the JSON reporter has to write the guard's
 *   report inside it; an explicit capture can reach the gate without the producer step having
 *   created that directory.
 * * the report file is INVOCATION-SCOPED. This module generates a unique name per process,
 *   publishes it as `RTB_U4B_GATE_REPORT`, and `vite.config.ts` reads that same value in the
 *   same process for the JSON reporter's `outputFile`. The guard therefore reads the report
 *   THIS invocation produced; a report that already existed at a caller-declared path is a
 *   REFUSAL, never accepted as this run's evidence. Nothing is deleted — uniqueness is the
 *   mechanism, not cleanup.
 *
 * A CALLER-DECLARED REPORT PATH THAT ALREADY HOLDS A FILE IS REFUSED
 * ------------------------------------------------------------------
 * The rule is ONE pure function, `reportPreExistenceRefusal()`, and it is enforced at two
 * points because measurement says one of them is not enough:
 *
 * * `vite.config.ts` calls it at CONFIG EVALUATION, before the JSON reporter exists. That is
 *   the refusal which actually protects the file: vitest's reporter truncates its `outputFile`
 *   whenever a run ends, and a run whose global setup threw still ends. Both halves are
 *   measured and recorded in `odd/tasks/model1-is-results.md` — with only the teardown
 *   objecting, a declared 30,091 B report came back 28,719 B before the refusal was printed;
 *   with `setup()` objecting, it came back 483 B (an empty report) and the refusal was still
 *   printed. Throwing at config evaluation leaves no reporter to write.
 * * `setup()` calls it immediately after the mode-table control and BEFORE `planForEnv()`
 *   decides anything, before the producer step, before any suite starts. It is this module's
 *   own refusal point and the one a reader here sees; the config covers the window in which
 *   this module has not been loaded yet.
 *
 * The teardown repeats it through the same function, so a caller that reaches
 * `enforceGateReport` without going through either has no third wording to learn.
 *
 * THE MODE TABLE, EVALUATED IN THIS ORDER
 * ---------------------------------------
 * 1. `RTB_U4B_REOPEN_PROOF_GATE=1` together with `RTB_U4B_REOPEN_PROOF_CORE`: REFUSAL, and gate
 *    mode is decided FIRST for exactly this reason. The committed core cannot carry the three
 *    heavy sections, so the combination is a contradiction: the consumers would refuse the
 *    sections they check while the completeness guard — which needs a report produced by a run
 *    that executed every label — never ran. Fail closed and say why, rather than produce a
 *    green-looking run with seven absent labels.
 * 2. `RTB_U4B_REOPEN_PROOF_CORE` alone: the documented OFFLINE path. Nothing is provisioned, no
 *    gate mode, no guard, no child process — tier 1 behaves exactly as its README describes.
 * 3. `RTB_U4B_REOPEN_PROOF` set: an explicit override, the path the tier-2 runner
 *    (`scripts/reopen_proof_run.py`) and a control use. It is VERIFIED (complete, every key the
 *    consumers read, all three heavy sections) and never re-produced. Gate mode is on only when
 *    `RTB_U4B_REOPEN_PROOF_GATE=1` was asked for as well.
 * 4. Neither set: provision through the committed producer step into the gate directory. GATE
 *    MODE is on.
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
 *
 * THE MACHINE-READABLE EVIDENCE THE GATE PRINTS
 * ---------------------------------------------
 * The teardown prints one line per fact, so the gate's own record can be read without parsing
 * prose: `RTB-GATE-REPORT=<path>` (the invocation's report file), `RTB-GATE-PRODUCER-CALLS=<n>`
 * (how many times this invocation invoked the committed producer step — asserted to be at most
 * one, since a second invocation would mean two captures for one run), and
 * `RTB-GATE-LABEL-STATUS=<json>` (every required label with the status the report observed).
 *
 * THE MODE TABLE IS ITSELF CONTROLLED TWICE: IN-GATE, AND IN A COMMITTED TEST FILE
 * --------------------------------------------------------------------------------
 * `controlPlanForEnv()` exercises `planForEnv()` with fabricated environments — including the
 * `CORE` + `GATE=1` combination that must be refused — and is called before this module decides
 * anything. Its outcome is printed as `RTB-GATE-CONTROL-MODE-TABLE=<n> cases …`.
 *
 * `frontend/test/u4b-proof-global-setup.test.ts` is the committed TEST-FILE surface for this
 * module: it asserts the same mode table, the four gate-directory rules, the report
 * pre-existence rule and every refusal `evaluateGateReport` performs, with no capture, no
 * producer and no child. What the in-gate control adds on top of those cases is reach rather
 * than different evidence: it runs on EVERY gate invocation, including a filtered one that
 * never selects the control suite, so the ordering property — gate mode is evaluated BEFORE
 * the offline early return — is still checked when no test file runs at all. The two are
 * complements, and neither is the only control.
 *
 * Its end-to-end sibling — the real `CORE` + `GATE=1` invocation refusing before a single suite
 * runs — is executed and recorded in `odd/tasks/model1-is-results.md`.
 *
 * WHAT THIS MODULE CONFINES, AND WHAT IT DOES NOT
 * -----------------------------------------------
 * This module itself writes ONE thing, and only in gate mode: the producer step's output
 * directory, under `RTB_U4B_GATE_DIR` (or the default owned path), created if absent. It
 * confines nothing else, because it cannot: the children do their own writing.
 *
 * * the vitest cache. Vitest resolves its own cache as
 *   `<root>/<vite cacheDir>/vitest/<sha1(project name)>/` and writes `results.json` and its
 *   transform cache there, so a run that leaves `cacheDir` alone writes inside
 *   `frontend/node_modules/.vite/` whatever `TEMP` points at. `vite.config.ts` therefore
 *   points vite's `cacheDir` at `<gate dir>/vite-cache` WHEN — and only when — the caller has
 *   already redirected the gate with `RTB_U4B_GATE_DIR`, through `gateViteCacheDir()`. A bare
 *   `npm test` keeps the default and its warm cache by design.
 * * the TypeScript build info at `frontend/node_modules/.tmp/tsconfig.{app,node}.tsbuildinfo`.
 *   That path comes from the committed `tsconfig.*.json` (`tsBuildInfoFile`), and NOTHING here
 *   moves it, in either mode: a `tsc -b` run writes there whether or not the gate is
 *   redirected, and a redirected gate must not claim otherwise.
 * * everything else both runners leave in the repository is what their own tools write
 *   (pytest's caches, node's own), and it is the same set an ordinary `npm test` produces.
 */

import { spawnSync } from "node:child_process";
import { randomUUID } from "node:crypto";
import { existsSync, mkdirSync, readFileSync } from "node:fs";
import { isAbsolute, join, relative, resolve } from "node:path";

/** The variable the three consumers already read, and the one this gate sets for them. */
export const PROOF_ENV = "RTB_U4B_REOPEN_PROOF";
/** The variable that moves the committed core the consumers fall back to. */
export const CORE_ENV = "RTB_U4B_REOPEN_PROOF_CORE";
/** Set by this module (and honoured if a control sets it) so consumers refuse instead of skipping. */
export const GATE_MODE_ENV = "RTB_U4B_REOPEN_PROOF_GATE";
/** The producer step's override seam, owned by `scripts/reopen_proof_run.py`. */
export const PRODUCER_CMD_ENV = "RTB_U4B_PRODUCER_CMD";
/** Moves the gate's ONE output directory: the capture, its log and the machine-readable report. */
export const GATE_DIR_ENV = "RTB_U4B_GATE_DIR";
/** The exact report file of THIS invocation. Set by this module; honoured if already set. */
export const GATE_REPORT_ENV = "RTB_U4B_GATE_REPORT";

/** The producer step's one-line interface: `RTB-GATE-CAPTURE=<path>`, and the labels line. */
const CAPTURE_LINE = "RTB-GATE-CAPTURE=";
const SOURCE_LINE = "RTB-GATE-CAPTURE-SOURCE=";
const LABELS_LINE = "RTB-GATE-REQUIRED-LABELS=";

/** The gate's own machine-readable lines. */
export const REPORT_LINE = "RTB-GATE-REPORT=";
export const PRODUCER_CALLS_LINE = "RTB-GATE-PRODUCER-CALLS=";
export const LABEL_STATUS_LINE = "RTB-GATE-LABEL-STATUS=";
export const CONTROL_LINE = "RTB-GATE-CONTROL-MODE-TABLE=";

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
  verdicts: LabelVerdict[];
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

/** The ONE owned tree inside this checkout that a gate may write into. */
export const OWNED_ROOT = join(
  repositoryRoot(),
  ".rtb-oos-visual-check",
  "delivery-commits-01",
);
export const DEFAULT_GATE_DIR = join(OWNED_ROOT, "gate-capture-01");

/** True when `child`, resolved, is `root` or lies inside it. */
export function isInside(child: string, root: string): boolean {
  const folded = resolve(child);
  const base = resolve(root);
  const step = relative(base, folded);
  return step === "" || (!step.startsWith("..") && !isAbsolute(step));
}

/**
 * The gate directory THIS invocation writes into: `RTB_U4B_GATE_DIR` when the caller declared
 * one, else the default. A declared value must be absolute and must stay inside the owned tree,
 * or the gate refuses BEFORE launching anything — a destination nobody chose is worse than a
 * refusal, because the child would write where the caller is not looking.
 */
export function resolveGateDir(
  env: Record<string, string | undefined>,
  ownedRoot: string = OWNED_ROOT,
): string {
  const declared = env[GATE_DIR_ENV]?.trim();
  if (!declared) return resolve(DEFAULT_GATE_DIR);
  if (!isAbsolute(declared)) {
    throw new Error(
      `${GATE_DIR_ENV}=${declared} is not an absolute path; the gate's destinations must be `
        + "explicit absolute paths the caller chose, so a relative value is refused",
    );
  }
  const dir = resolve(declared);
  if (!isInside(dir, ownedRoot)) {
    throw new Error(
      `${GATE_DIR_ENV}=${dir} is outside ${ownedRoot}; the gate writes only inside this `
        + "checkout's owned tree, so every destination is a path the caller actually chose",
    );
  }
  return dir;
}

export const GATE_DIR = resolveGateDir(process.env);

/**
 * Vite's `cacheDir` for a redirected gate invocation, or `null` to leave the default alone.
 *
 * Vitest writes its `results.json` and its transform cache under `<root>/<cacheDir>/vitest/`,
 * which puts them in `frontend/node_modules/.vite/` unless `cacheDir` moves — regardless of
 * where `TEMP`/`TMP`/`TMPDIR` point, since those constrain a child's temp files and not
 * vite's own cache root. So when, and only when, the caller has ALREADY redirected the gate
 * with `RTB_U4B_GATE_DIR`, the cache follows it into `<gate dir>/vite-cache` and a redirected
 * invocation then leaves nothing new under `frontend/node_modules/.vite/`.
 *
 * A bare `npm test` returns `null` on purpose, leaving vite's default (and the warm deps cache
 * beside it) exactly where it was: moving the cache is a confinement measure for a caller who
 * asked for one, not a change to the ordinary path. An invalid redirect throws here for the
 * same reason the setup refuses it — a destination nobody chose is worse than a refusal.
 */
export function gateViteCacheDir(env: Record<string, string | undefined>): string | null {
  const declared = env[GATE_DIR_ENV]?.trim();
  if (!declared) return null;
  return join(resolveGateDir(env), "vite-cache");
}

/**
 * The report-path rule, as a pure function: the refusal message when the requested path
 * already held a file, `null` when the path is usable.
 *
 * Pure so it can be asserted without a run — and because the SAME words have to be spoken by
 * `setup()`, which refuses before anything can overwrite the file, and by the teardown that
 * reads the report afterwards. Two copies of one rule is how the rule ends up meaning two
 * things.
 */
export function reportPreExistenceRefusal(requested: string, preexisted: boolean): string | null {
  if (!preexisted) return null;
  return (
    `the report file ${requested} already existed before this invocation started, so it `
    + "cannot be this run's evidence and the gate does not read it; every invocation names "
    + "its own report path"
  );
}

/**
 * The report file of THIS invocation, and whether it was already there when this process first
 * looked. The name is unique per process, so "the report this run wrote" cannot be confused with
 * a report that was already on disk — and if the caller declared a path that already holds a
 * file, that file is REFUSED rather than read as this invocation's evidence.
 */
function reportPathFor(env: Record<string, string | undefined>, gateDir: string): {
  path: string;
  preexisted: boolean;
} {
  const declared = env[GATE_REPORT_ENV]?.trim();
  if (declared) {
    if (!isAbsolute(declared)) {
      throw new Error(
        `${GATE_REPORT_ENV}=${declared} is not an absolute path; the guard reads only the file `
          + "this invocation named, and a relative value would resolve against a cwd nobody chose",
      );
    }
    const path = resolve(declared);
    if (!isInside(path, gateDir)) {
      throw new Error(
        `${GATE_REPORT_ENV}=${path} is outside the gate directory ${gateDir}; the gate's report `
          + "is written beside the capture it describes",
      );
    }
    return { path, preexisted: existsSync(path) };
  }
  const path = join(gateDir, `vitest-report-${randomUUID()}.json`);
  return { path, preexisted: existsSync(path) };
}

const RESOLVED_REPORT = reportPathFor(process.env, GATE_DIR);
export const GATE_REPORT_PATH = RESOLVED_REPORT.path;
export const GATE_REPORT_PREEXISTED = RESOLVED_REPORT.preexisted;
/** Every later module instance in this process (and every child) reads the same report path. */
process.env[GATE_REPORT_ENV] = GATE_REPORT_PATH;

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
 *
 * `producerCalls` is the gate's own count of these invocations: the mode table above says at
 * most one per vitest invocation, and a second call would mean two captures for one run, so the
 * count is asserted rather than assumed.
 */
let producerCalls = 0;

export function producerCallCount(): number {
  return producerCalls;
}

export function provisionGateCapture(options: {
  repoRoot: string;
  gateDir: string;
  python: string;
  runner: CommandRunner;
  reuse: string | null;
}): GateCapture {
  if (producerCalls >= 1) {
    throw new Error(
      `the gate already invoked the committed producer step ${producerCalls} time(s) in this `
        + "invocation; a second call would provision a second capture for one run, so the gate "
        + "refuses instead of measuring two artifacts",
    );
  }
  producerCalls += 1;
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
export function evaluateGateVerdicts(
  report: unknown,
  required: readonly RequiredLabel[],
  repoRoot: string,
): LabelVerdict[] {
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

  return required.map((entry) => {
    const byLabel = results.get(resolve(repoRoot, entry.suite).toLowerCase());
    const scheduled = byLabel !== undefined;
    const status = byLabel?.get(entry.label) ?? (scheduled ? "missing" : "not-scheduled");
    return { ...entry, status, scheduled };
  });
}

export function evaluateGateReport(
  report: unknown,
  required: readonly RequiredLabel[],
  repoRoot: string,
): GateReportVerdict {
  const verdicts = evaluateGateVerdicts(report, required, repoRoot);
  const offenders = verdicts.filter((verdict) => verdict.status !== "passed");
  return { ok: offenders.length === 0, offenders, checked: verdicts.length, verdicts };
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

/** The gate's own machine-readable record: report path, producer calls, per-label status. */
export function printGateEvidence(
  reportPath: string,
  verdicts: readonly LabelVerdict[],
  calls: number = producerCallCount(),
): void {
  console.log(`${REPORT_LINE}${reportPath}`);
  console.log(`${PRODUCER_CALLS_LINE}${calls}`);
  console.log(
    `${LABEL_STATUS_LINE}${JSON.stringify(
      verdicts.map((entry) => ({
        section: entry.section,
        suite: entry.suite,
        label: entry.label,
        status: entry.status,
      })),
    )}`,
  );
}

/** The guard: read the report THIS invocation named, and refuse on any offender.
 *
 * The report was named in `GATE_REPORT_PATH` before the config's JSON reporter was configured,
 * so the only file this reads is the one this invocation produced. A path that already held a
 * file, an absent file, an empty file and unparseable JSON are all REFUSALS: none of them is
 * "the labels ran and passed".
 *
 * The pre-existence arm repeats `reportPreExistenceRefusal()`, the same rule `setup()` refuses
 * by before the run can overwrite anything; here it is the belt to that brace, for a caller
 * that reached this teardown without going through `setup()`.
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
    // The same rule `setup()` refused by, repeated so this guard is safe to call on its own.
    // By this point a pre-existing file has usually already been refused, and this arm exists
    // for a caller that reached the teardown without going through `setup()`.
    const preExistence =
      resolve(reportPath) === resolve(GATE_REPORT_PATH)
        ? reportPreExistenceRefusal(reportPath, GATE_REPORT_PREEXISTED)
        : null;
    if (preExistence !== null) {
      throw new Error(preExistence);
    }
    if (!existsSync(reportPath)) {
      throw new Error(
        `gate mode is on and no machine-readable vitest report was written at ${reportPath}, so `
          + "the gate cannot prove its required labels ran",
      );
    }
    const text = readFileSync(reportPath, "utf8");
    if (text.trim().length === 0) {
      throw new Error(
        `the machine-readable vitest report at ${reportPath} is empty, so the gate cannot prove `
          + "its required labels ran",
      );
    }
    const verdict = evaluateGateReport(JSON.parse(text), required, repoRoot);
    printGateEvidence(reportPath, verdict.verdicts);
    if (verdict.ok) return verdict;
    process.exitCode = 1;
    console.error(`\n[${GATE_MODE_ENV}] ${gateFailureMessage(verdict, required)}\n`);
    return verdict;
  } catch (error) {
    process.exitCode = 1;
    console.error(
      `\n[${GATE_MODE_ENV}] the gate could not be enforced: ${(error as Error).message}\n`,
    );
    return { ok: false, offenders: [], checked: 0, verdicts: [] };
  }
}

/** What an invocation must do, decided from the environment alone (no I/O, no children). */
export type SetupPlan =
  | { kind: "refuse"; reason: string }
  | { kind: "offline-core" }
  | { kind: "explicit"; reuse: string; gateMode: boolean }
  | { kind: "provision" };

/**
 * The mode table above, as a pure function of an environment object — which is what makes the
 * `CORE` + `GATE=1` refusal controllable with fabricated input instead of a real capture.
 */
export function planForEnv(env: Record<string, string | undefined>): SetupPlan {
  const gateRequested = env[GATE_MODE_ENV] === "1";
  const core = env[CORE_ENV]?.trim();
  if (gateRequested && core) {
    return {
      kind: "refuse",
      reason:
        `${GATE_MODE_ENV}=1 was asked for together with ${CORE_ENV}=${core}. Gate mode requires `
        + "a capture that carries every section its labels read, and the committed core is a "
        + "strict subset that deliberately omits capture.pages, capture.narrative_blocks and "
        + "capture.lifecycle_cases: the consumers would refuse exactly those labels while the "
        + "completeness guard, which needs a report from a run that executed them, would never "
        + "guard anything. Gate mode is refused over the core instead of reporting a green run "
        + "with seven absent labels. Run `npm test` for gate mode, or drop "
        + `${GATE_MODE_ENV} to use the offline core.`,
    };
  }
  if (core) return { kind: "offline-core" };
  const explicit = env[PROOF_ENV]?.trim();
  if (explicit) return { kind: "explicit", reuse: explicit, gateMode: gateRequested };
  return { kind: "provision" };
}

/**
 * The committed control over the mode table: one fabricated environment per reachable branch,
 * each with the plan it must produce. It is run before this module decides anything, so the
 * ordering property — gate mode is evaluated BEFORE the offline early return — is checked on
 * every invocation rather than trusted to the order of two `if` statements.
 */
export function controlPlanForEnv(): string {
  const cases: Array<{ name: string; env: Record<string, string | undefined>; want: string }> = [
    { name: "core+gate", env: { [CORE_ENV]: "core.json", [GATE_MODE_ENV]: "1" }, want: "refuse" },
    { name: "core", env: { [CORE_ENV]: "core.json" }, want: "offline-core" },
    { name: "gate-only", env: { [GATE_MODE_ENV]: "1" }, want: "provision" },
    {
      name: "explicit+gate",
      env: { [PROOF_ENV]: "capture.json", [GATE_MODE_ENV]: "1" },
      want: "explicit",
    },
    { name: "explicit", env: { [PROOF_ENV]: "capture.json" }, want: "explicit" },
    { name: "bare", env: {}, want: "provision" },
  ];
  const lines: string[] = [];
  for (const item of cases) {
    const plan = planForEnv(item.env);
    if (plan.kind !== item.want) {
      throw new Error(
        `the gate's own mode table is wrong: ${item.name} produced ${plan.kind} where `
          + `${item.want} is required`,
      );
    }
    if (item.name === "explicit+gate" && (plan.kind !== "explicit" || !plan.gateMode)) {
      throw new Error("an explicit capture with gate mode requested must stay in gate mode");
    }
    lines.push(`${item.name}=${plan.kind}`);
  }
  const refusal = planForEnv({ [CORE_ENV]: "core.json", [GATE_MODE_ENV]: "1" });
  if (refusal.kind !== "refuse" || !refusal.reason.includes("capture.pages")) {
    throw new Error(
      "the CORE + GATE=1 refusal must name the sections the core cannot carry, so the reader "
        + "learns why the combination is refused rather than guessing",
    );
  }
  const summary = `${cases.length} cases: ${lines.join(", ")}`;
  console.log(`${CONTROL_LINE}${summary}`);
  return summary;
}

export default async function setup(): Promise<(() => void) | void> {
  controlPlanForEnv();
  // Immediately after the mode-table control, before the producer step and before any suite
  // starts: a caller-declared report path that already holds a file is refused here.
  // `vite.config.ts` refuses by the same function even earlier, at config evaluation, because a
  // run whose global setup throws still has its report rewritten by the JSON reporter on the way
  // out (measured: 30,087 B -> 483 B) — this call is the gate's own refusal point, and it is the
  // one that runs whenever this module is loaded without the config having been (a control, or
  // an importer of this module).
  const reportRefusal = reportPreExistenceRefusal(GATE_REPORT_PATH, GATE_REPORT_PREEXISTED);
  if (reportRefusal !== null) {
    throw new Error(reportRefusal);
  }
  const plan = planForEnv(process.env);
  if (plan.kind === "refuse") {
    throw new Error(plan.reason);
  }
  if (plan.kind === "offline-core") {
    console.log(
      `[u4b-proof] ${CORE_ENV} is set, so the committed core is the artifact this run reads: `
        + "the offline tier is unchanged and this gate provisions nothing.",
    );
    return undefined;
  }

  const repoRoot = repositoryRoot();
  const gateDir = resolveGateDir(process.env);
  const capture = provisionGateCapture({
    repoRoot,
    gateDir,
    python: join(repoRoot, ".venv", "Scripts", "python.exe"),
    runner: spawnRunner,
    reuse: plan.kind === "explicit" ? plan.reuse : null,
  });
  process.env[PROOF_ENV] = capture.artifact;
  requiredLabels = capture.required;
  const gateMode = plan.kind === "provision" || plan.gateMode;
  if (gateMode) {
    process.env[GATE_MODE_ENV] = "1";
  } else {
    delete process.env[GATE_MODE_ENV];
  }
  console.log(
    `[u4b-proof] capture ${capture.source}: ${capture.artifact}\n`
      + `[u4b-proof] gate directory ${gateDir}\n`
      + `[u4b-proof] ${capture.required.length} required label(s); gate mode `
      + `${gateMode ? "ON" : "off (an explicit override decides)"}; producer calls `
      + `${producerCallCount()}`,
  );

  if (!gateMode) {
    return undefined;
  }
  // The reporter writes the guard's report INSIDE the gate directory, and with an explicit
  // capture the producer step may not have created that directory at all. Creating it is this
  // module's job in gate mode, so a missing parent can never be the reason a gate cannot prove
  // its labels.
  mkdirSync(gateDir, { recursive: true });
  return () => {
    enforceGateReport(GATE_REPORT_PATH, capture.required, repoRoot);
  };
}
