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
 * A verifier who cannot confine a gate's outputs cannot run it, so every destination is
 * resolved to an absolute path and required to live inside this checkout's owned tree — but
 * ONLY for an invocation that will actually produce gate output. Which invocation that is, is
 * decided first and in ONE place: `planGateDestinations()` below resolves the mode table and,
 * when it does not come out enforcing, validates NO destination, reads NO caller-declared path
 * and configures NO JSON reporter. `vite.config.ts` reads that same single resolution, so the
 * decision cannot mean two things. The destinations themselves are:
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
 * GATE VARIABLES STRANDED IN A DEVELOPER ENVIRONMENT DO NOT REFUSE A NON-GATE RUN
 * ------------------------------------------------------------------------------
 * This module used to resolve and validate both destinations while it was being IMPORTED, and
 * `vite.config.ts` validated the report path at CONFIG EVALUATION — before anything asked which
 * mode this invocation is in. A caller who had exported `RTB_U4B_GATE_REPORT` or
 * `RTB_U4B_GATE_DIR` for an earlier run therefore refused a later invocation that was not the
 * gate at all, and a `vite build` or dev server (which import this same config and produce no
 * gate output) inherited the same refusals. Measured by the round-3 verifier, with
 * `RTB_U4B_REOPEN_PROOF_GATE` unset:
 *
 * * a pre-existing `RTB_U4B_GATE_REPORT` under an owned `RTB_U4B_GATE_DIR` -> exit 1, the
 *   pre-existence refusal, naming the file (the sentence itself lives in
 *   `reportPreExistenceRefusal()` and nowhere else in this module);
 * * that same report path with no `RTB_U4B_GATE_DIR` -> exit 1, "outside the gate directory";
 * * an outside-owned `RTB_U4B_GATE_DIR` -> exit 1, "outside ... the owned tree".
 *
 * The narrowing is TWO properties, and the second is what makes the first safe rather than a
 * way to reopen the round-3 overwrite defect:
 *
 * 1. the three destination rules — the gate directory's containment, the report path's
 *    containment, and its pre-existence — are applied ONLY when `planGateDestinations()`
 *    returns `enforce: true`, which requires BOTH a mode that enforces the gate AND a config
 *    load made by vitest itself (`isVitestConfigLoad()`: `process.env.VITEST === "true"`,
 *    which `prepareVitest()` sets before it resolves a config file, so the marker is already
 *    there when this module is evaluated);
 * 2. an invocation that does not enforce the gate configures NO `outputFile` at all, so the
 *    caller's declared report path is never opened by anything — `test.reporters` is
 *    `["default"]` in that case. Narrowing the CHECK while still writing the file would hand
 *    back the defect round 3 closed: the reporter truncates its `outputFile`, so a refusal
 *    that happens after the truncation has already destroyed the evidence it cites.
 *
 * Neither half weakens a gate-enforcing invocation, which still refuses, still refuses before
 * the reporter exists, and still leaves a pre-existing file byte-identical (measured, three
 * ways, in `odd/tasks/model1-is-results.md`).
 *
 * A CALLER-DECLARED REPORT PATH THAT ALREADY HOLDS A FILE IS REFUSED
 * ------------------------------------------------------------------
 * The rule is ONE pure function, `reportPreExistenceRefusal()`, and it is enforced at two
 * points because measurement says one of them is not enough. Both points sit inside the
 * `enforce: true` case: an invocation with no report has no path to protect.
 *
 * * `vite.config.ts` calls it at CONFIG EVALUATION, before the JSON reporter exists. That is
 *   the refusal which actually protects the file: vitest's reporter truncates its `outputFile`
 *   whenever a run ends, and a run whose global setup threw still ends. Both halves are
 *   measured and recorded in `odd/tasks/model1-is-results.md` — with only the teardown
 *   objecting, a declared 30,091 B report came back 28,719 B before the refusal was printed;
 *   with `setup()` objecting, it came back 483 B (an empty report) and the refusal was still
 *   printed. Throwing at config evaluation leaves no reporter to write.
 * * `setup()` calls it after the mode table has been resolved and after `planForEnv()` has
 *   decided the mode, and before the producer step and any suite starts. It is this module's
 *   own refusal point and the one a reader here sees, for a caller that reached this module
 *   without the config having refused first (a control, or an importer of this module). On its
 *   own it was measured to be too late to protect the file, which is why the config's copy
 *   exists.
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
 * A mode that enforces the gate is NOT by itself enough to reserve a destination: the second
 * half of `planGateDestinations()` also requires that this config load is a vitest run. The two
 * agree on every vitest invocation, because vitest sets its marker before it reads the config;
 * they differ only where a mode that would enforce the gate is resolved by something that is
 * not vitest — a build, the dev server, or a control importing this module — and that produces
 * no gate output, so it reserves nothing and refuses nothing.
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
 * THE GUARD'S SCOPE IS THE INVOCATION'S OWN SCOPE (compat-round-01, coordinator decision (a)).
 * "Every required label ran and passed in this invocation" is the property the FULL gate exists
 * to state, and it is not a property a filtered run can hold: `npx vitest run
 * report/backtest/page.test.js` deliberately schedules ONE of the three gate suites, so
 * requiring the labels of the other two there refused an ordinary developer command. The guard
 * now enforces what the invocation actually selected, decided once by `classifyGateScope()`
 * from vitest's OWN record of the invocation:
 *
 * * the whole applicable suite set was requested and no `-t` was given -> ALL SEVEN required
 *   labels must be present and `passed`. This is `npm test`, and it is unchanged.
 * * the invocation named FILE FILTERS -> every required label of a suite it SCHEDULED must be
 *   present and `passed`. Labels of suites it did not schedule are outside this invocation's
 *   scope and are reported as such, never as offenders.
 * * the invocation gave a `-t` NAME PATTERN -> every required label that pattern SELECTED must be
 *   `passed`. A required label the pattern did not select is outside the scope, because its
 *   absence is the filter working rather than a hole. The selector is the resolved pattern
 *   itself and NOT the status the report prints, and that is measured rather than assumed: the
 *   JSON reporter emits a filtered-out test as `skipped`, exactly as it emits a genuine
 *   `it.skip`, so a status-based rule could not tell "the filter excluded it" from "this
 *   required check stepped aside" and would have to excuse both. A selected label that skipped
 *   therefore still refuses.
 * * `RTB_U4B_REOPEN_PROOF_GATE=1` was asked for BY THE CALLER -> ALL SEVEN, whatever the
 *   invocation selected, so a caller who wants the full gate on a filtered run still gets the
 *   refusal that names every label it did not run.
 *
 * WHAT ALREADY FAILED KEEPS FAILING, in every scope. A required label that RAN and skipped,
 * failed or errored is an offender even for the narrowest scope: the hole this gate exists to
 * close is a required check stepping aside, and a filtered run is no licence for that. What
 * changed is only the treatment of required labels this invocation never selected — and which
 * those are is printed, never merely assumed (see `RTB-GATE-INVOCATION-SCOPE`).
 *
 * THE TWO SIGNALS ARE MEASURED, NOT GUESSED. Probe invocations against the installed vitest
 * 4.1.10, with setup and teardown agreeing in every one of them, showed that the `project` object
 * vitest hands global setup carries exactly what the decision needs:
 * `project.vitest.filenamePattern` is `undefined` for a run with no positional filters and the
 * filter array otherwise (`["probe.test.ts"]` for one file), and
 * `project.config.testNamePattern` is `undefined` without `-t` and the resolved `RegExp` with
 * it. The file-filter field is marked `@internal` in the shipped types and NO public API exposes
 * it — the typed `ResolvedConfig.filters` is declared but never written anywhere in the shipped
 * `dist/`, which is also measured. So the scope is read from that runtime field, and any value
 * that is not a non-empty array of strings is read as "no file filters", i.e. as the full gate.
 * A future vitest that stops exposing it therefore makes focused runs refuse LOUDLY rather than
 * silently enforce nothing: the failure mode is the old refusal, not a silent hole.
 *
 * THE RESIDUAL, stated rather than papered over: a `-t` filtered run over the whole suite set
 * cannot be required to carry every label, because the filter is exactly why the others did not
 * run. That is the documented consequence of "focused", and the escape hatch for a caller who
 * wants all seven regardless is `RTB_U4B_REOPEN_PROOF_GATE=1`. A run narrowed by something OTHER
 * than a positional filter or `-t` (a narrowed `test.include`, `--changed`, `--related`)
 * classifies as the full gate and enforces all seven, exactly as it did before this correction.
 * Set `RTB_U4B_REOPEN_PROOF` (or `RTB_U4B_REOPEN_PROOF_CORE`) to run any subset outside gate
 * mode entirely, which is what the tier-2 runner does for its per-suite report.
 *
 * The guard's verdict is reported by setting `process.exitCode`, not by throwing: vitest catches
 * an error raised in global teardown, logs it, and still exits 0 (measured against vitest
 * 4.1.10), so a throw there would be a red message on a green gate.
 *
 * THE MACHINE-READABLE EVIDENCE THE GATE PRINTS
 * ---------------------------------------------
 * Two lines are printed as soon as the invocation's scope is resolved, before any suite runs,
 * and two more by the teardown, so the gate's own record can be read without parsing prose:
 * `RTB-GATE-INVOCATION-SCOPE=<json>` (the scope this invocation resolved to, WHY, the file
 * filters and name pattern it was read from, and whether the caller asked for the full gate),
 * `RTB-GATE-REPORT=<path>` (the invocation's report file), `RTB-GATE-PRODUCER-CALLS=<n>` (how
 * many times this invocation invoked the committed producer step — asserted to be at most one,
 * since a second invocation would mean two captures for one run), and `RTB-GATE-LABEL-STATUS=
 * <json>` (every required label with the status the report observed AND whether this invocation
 * enforced it, so an out-of-scope label is readable as out of scope rather than as absent).
 *
 * THE MODE TABLE IS ITSELF CONTROLLED TWICE: IN-GATE, AND IN A COMMITTED TEST FILE
 * --------------------------------------------------------------------------------
 * `controlPlanForEnv()` exercises `planForEnv()` with fabricated environments — including the
 * `CORE` + `GATE=1` combination that must be refused — and is called before this module decides
 * anything. Its outcome is printed as `RTB-GATE-CONTROL-MODE-TABLE=<n> cases …`.
 *
 * `frontend/test/u4b-proof-global-setup.test.ts` is the committed TEST-FILE surface for this
 * module: it asserts the same mode table, the four gate-directory rules, the report
 * pre-existence rule, the invocation-scope table (full run / file-filtered / name-filtered /
 * forced full gate, and the two context fields the decision is read from) and every refusal
 * `evaluateGateReport` performs, with no capture, no producer and no child. What the in-gate
 * control adds on top of those cases is reach rather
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
 *   points vite's `cacheDir` at `<gate dir>/vite-cache` WHEN — and only when — this invocation
 *   reserves the gate's destinations and the caller has ALREADY redirected the gate with
 *   `RTB_U4B_GATE_DIR`; both halves come from the one resolution, which reaches
 *   `gateViteCacheDir()`. A bare `npm test` keeps the default and its warm cache by design, and
 *   so does an invocation that is not the gate: a non-gate run must not write into a gate
 *   directory either, so its cache stays where vite puts it by default.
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
/** The marker vitest's own CLI sets before it resolves a config file. */
export const VITEST_LOAD_ENV = "VITEST";

/**
 * True when THIS config load is happening inside a vitest run.
 *
 * `prepareVitest()` sets `process.env.VITEST = "true"` and only then builds the vite server
 * whose `resolveConfig()` evaluates `vite.config.ts` (vitest 4.1.10,
 * `dist/chunks/cli-api.BK8pd4xc.js`), so the marker is already present when this module is
 * imported. It is the ONE thing that separates a test run — the only invocation that produces
 * gate output — from `vite build` and the dev server, which import the same config and produce
 * none of it. Those must not be refused for a caller's leftover gate variables: they are not
 * the gate.
 *
 * The predicate is a pure function of an environment object so the committed control can pin
 * both of its values without a run.
 */
export function isVitestConfigLoad(env: Record<string, string | undefined>): boolean {
  return env[VITEST_LOAD_ENV] === "true";
}

/** The producer step's one-line interface: `RTB-GATE-CAPTURE=<path>`, and the labels line. */
const CAPTURE_LINE = "RTB-GATE-CAPTURE=";
const SOURCE_LINE = "RTB-GATE-CAPTURE-SOURCE=";
const LABELS_LINE = "RTB-GATE-REQUIRED-LABELS=";

/** The gate's own machine-readable lines. */
export const REPORT_LINE = "RTB-GATE-REPORT=";
/** What THIS invocation was asked to run, and the scope the guard derived from it. */
export const SCOPE_LINE = "RTB-GATE-INVOCATION-SCOPE=";
export const PRODUCER_CALLS_LINE = "RTB-GATE-PRODUCER-CALLS=";
export const LABEL_STATUS_LINE = "RTB-GATE-LABEL-STATUS=";
export const CONTROL_LINE = "RTB-GATE-CONTROL-MODE-TABLE=";

/**
 * What THIS vitest invocation was asked to run, read from vitest's own record of it.
 *
 * It is deliberately the NARROW shape: the two fields that were measured to carry the decision
 * (`vitest.filenamePattern` for the CLI positional filters, `config.testNamePattern` for `-t`),
 * plus the one fact about the caller's request that no field can express — whether the full gate
 * was asked for with `RTB_U4B_REOPEN_PROOF_GATE=1`.
 */
export type InvocationScope = {
  /** The CLI positional file filters vitest recorded for THIS run; `[]` when none were given. */
  fileFilters: readonly string[];
  /** The source text of the resolved `-t` name pattern, or `null` when no name filter was given. */
  nameFilter: string | null;
  /** That pattern's flags, so the selector below is the SAME regexp vitest selected with. */
  nameFilterFlags: string;
  /** The CALLER asked for the full gate before this module set that variable for the children. */
  fullGateRequested: boolean;
};

/**
 * What the guard enforces for THIS invocation. `all-required` is the strictest and the default
 * wherever no invocation context was resolved, so an unreadable context fails closed.
 */
export type GateScope = {
  kind: "all-required" | "scheduled-suites" | "witnessed";
  /** The reason, printed verbatim in the machine-readable scope line. */
  why: string;
  /** The invocation this was classified from, carried so the record can show its own inputs. */
  invocation: InvocationScope;
};

/** The strictest scope, and the default wherever no invocation context was resolved. */
export const ALL_REQUIRED_SCOPE: GateScope = {
  kind: "all-required",
  why:
    "no invocation context was resolved, so every required label is enforced: the guard fails "
    + "closed rather than reading an unreadable invocation as a narrow one",
  invocation: { fileFilters: [], nameFilter: null, nameFilterFlags: "", fullGateRequested: false },
};

/** The part of the project vitest hands global setup that this decision reads. */
export type VitestInvocationContext = {
  config?: { testNamePattern?: unknown } | undefined;
  vitest?: { filenamePattern?: unknown } | undefined;
};

/**
 * The two measured fields, read defensively, as a pure function of the project object.
 *
 * Anything that is not a non-empty array of strings reads as "no file filters", which means the
 * FULL gate: the shape a future vitest would produce if it stopped exposing the field is the
 * strict scope, never the permissive one.
 */
export function invocationScopeFromProject(
  project: VitestInvocationContext | null | undefined,
  fullGateRequested: boolean,
): InvocationScope {
  const rawFilters = project?.vitest?.filenamePattern;
  const fileFilters = Array.isArray(rawFilters)
    ? rawFilters.filter((entry): entry is string => typeof entry === "string")
    : [];
  const rawNamePattern = project?.config?.testNamePattern;
  const nameFilter =
    rawNamePattern instanceof RegExp
      ? rawNamePattern.source
      : typeof rawNamePattern === "string" && rawNamePattern.length > 0
        ? rawNamePattern
        : null;
  const nameFilterFlags = rawNamePattern instanceof RegExp ? rawNamePattern.flags : "";
  return { fileFilters, nameFilter, nameFilterFlags, fullGateRequested };
}

/**
 * THE scope table, as a pure function of the invocation.
 *
 * Ordering is the whole decision and each branch is a measured invocation shape:
 * a caller-requested full gate outranks everything (a subset must still refuse); a `-t` filter
 * narrows to what actually ran, INSIDE whatever suites were scheduled; a file filter narrows to
 * the scheduled suites' own required labels; and nothing narrowed means the whole applicable run,
 * which is the unchanged strict case.
 */
export function classifyGateScope(invocation: InvocationScope): GateScope {
  if (invocation.fullGateRequested) {
    return {
      kind: "all-required",
      why:
        `${GATE_MODE_ENV}=1 was asked for, so this invocation is the full gate whatever it `
        + "selected and every required label it did not run is an offender",
      invocation,
    };
  }
  if (invocation.nameFilter !== null) {
    return {
      kind: "witnessed",
      why:
        `a -t name pattern (${invocation.nameFilter}) selected the labels this invocation ran, `
        + "and the SAME regexp decides per label whether it was selected: a required label it did "
        + "select must have passed (a skip there is still a hole), while one it did not select is "
        + "outside this invocation's scope however the report words its absence",
      invocation,
    };
  }
  if (invocation.fileFilters.length > 0) {
    return {
      kind: "scheduled-suites",
      why:
        `the invocation named ${invocation.fileFilters.length} file filter(s), so only the `
        + "required labels of the suites it scheduled are in scope",
      invocation,
    };
  }
  return {
    kind: "all-required",
    why:
      "the invocation requested the whole applicable suite set and gave no name pattern, so "
      + "every required label must be present and passed",
    invocation,
  };
}

/** The scope line's payload: the decision, its reason, and the inputs it was read from. */
export function scopeSummary(scope: GateScope): Record<string, unknown> {
  return {
    kind: scope.kind,
    why: scope.why,
    fileFilters: [...scope.invocation.fileFilters],
    nameFilter: scope.invocation.nameFilter,
    nameFilterFlags: scope.invocation.nameFilterFlags,
    fullGateRequested: scope.invocation.fullGateRequested,
  };
}

export type RequiredLabel = { section: string; suite: string; label: string };

export type GateCapture = { artifact: string; source: string; required: RequiredLabel[] };

export type CommandResult = { status: number | null; stdout: string; stderr: string };

export type CommandRunner = (argv: readonly string[], cwd: string) => CommandResult;

/** One instance of the metadata the consumers must not skip, as the report witnesses it. */
export type ObservedLabelVerdict = {
  suite: string;
  label: string;
  section: string;
  status: string;
  scheduled: boolean;
  /** The name the report carried for this label — vitest's OWN `fullName` for it, ancestors
   * included — or `null` when the report has no such label. It is the string a `-t` pattern is
   * matched against, so the scope selector reproduces vitest's own selection instead of
   * guessing from the title. */
  fullName: string | null;
};

/**
 * An observed label plus THIS invocation's scope decision about it. `enforced` is the second
 * fact the scope adds: a required label this invocation never selected is reported as out of
 * scope, which is a different statement from "it did not run".
 */
export type LabelVerdict = ObservedLabelVerdict & {
  /** Whether THIS invocation's scope enforces this label at all. Printed, so an out-of-scope
   * label reads as out of scope rather than as an absence. */
  enforced: boolean;
};

export type GateReportVerdict = {
  ok: boolean;
  offenders: LabelVerdict[];
  checked: number;
  verdicts: LabelVerdict[];
  /** The scope these verdicts were read under, so a caller can print what was enforced. */
  scope: GateScope;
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
 *
 * `planGateDestinations()` is the only caller, from its `enforce: true` branch, so that throw is
 * reachable only for an invocation that owns gate destinations. A non-gate invocation returns
 * `null` from the plan WITHOUT calling this, because putting the cache inside a gate directory
 * is a gate write like any other.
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
 *
 * Reached only from `planGateDestinations()`' `enforce: true` branch. A non-enforcing invocation
 * never resolves a report path at all, which is what makes "a non-gate run never writes the
 * caller's report" structural rather than conventional: there is no path for it to write.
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

/**
 * The gate's destinations for THIS invocation, or the reason there are none.
 *
 * Callers use the union rather than a set of nullable paths because the decision is the whole
 * point: `enforce: true` is the ONLY case in which a caller-declared report path or gate
 * directory is read, validated or written, and `enforce: false` carries no report path at all,
 * so no consumer can accidentally write the file this invocation declined to own.
 */
export type GateDestinations =
  | { enforce: false; why: string }
  | {
      enforce: true;
      gateDir: string;
      viteCacheDir: string | null;
      reportPath: string;
      reportPreexisted: boolean;
    };

/**
 * THE destination decision, as a pure function of the environment plus one fact about this
 * config load. Both halves are required, and both are checked BEFORE any destination is read:
 *
 * 1. the resolved mode table (`planForEnv()`) must actually enforce the gate — `provision`, or
 *    an explicit capture with `GATE=1` asked for as well;
 * 2. this config load must be a vitest run (`isVitestConfigLoad()`), because `vite build` and
 *    the dev server import this same config and produce no gate output for the rules to protect.
 *
 * Either half missing returns `enforce: false` with the reason, and NO caller-declared path is
 * looked at: not `RTB_U4B_GATE_REPORT` (so a leftover pre-existing file cannot refuse the run),
 * and not `RTB_U4B_GATE_DIR` (so a leftover destination outside the owned tree cannot either).
 * Only when both hold are the rules applied, in the order that makes each refusal name the more
 * basic problem: the gate directory first (nothing can be inside a directory that does not
 * resolve), then the report path inside it.
 */
export function planGateDestinations(
  env: Record<string, string | undefined>,
  options: { vitestLoad: boolean },
): GateDestinations {
  const plan = planForEnv(env);
  const enforcesGate = plan.kind === "provision" || (plan.kind === "explicit" && plan.gateMode);
  if (!enforcesGate) {
    return {
      enforce: false,
      why:
        `the resolved plan (${plan.kind}) does not enforce the gate, so this invocation produces `
        + "no gate output and none of the gate's destinations is read, validated or written",
    };
  }
  if (!options.vitestLoad) {
    return {
      enforce: false,
      why:
        `${VITEST_LOAD_ENV} is not "true", so this config load is not a vitest run and produces `
        + "no gate output; `vite build` and the dev server read the same config and must not be "
        + "refused for a caller's leftover gate variables",
    };
  }
  const gateDir = resolveGateDir(env);
  const report = reportPathFor(env, gateDir);
  return {
    enforce: true,
    gateDir,
    viteCacheDir: gateViteCacheDir(env),
    reportPath: report.path,
    reportPreexisted: report.preexisted,
  };
}

const DESTINATIONS = planGateDestinations(process.env, {
  vitestLoad: isVitestConfigLoad(process.env),
});

/** The gate directory THIS invocation owns, or `null` when this invocation is not the gate. */
export const GATE_DIR = DESTINATIONS.enforce ? DESTINATIONS.gateDir : null;
/**
 * Vite's `cacheDir` for THIS invocation, or `null` to leave vite's default alone: non-`null`
 * only for a gate-enforcing invocation whose caller redirected `RTB_U4B_GATE_DIR`.
 */
export const GATE_VITE_CACHE_DIR = DESTINATIONS.enforce ? DESTINATIONS.viteCacheDir : null;
/**
 * The report file of THIS invocation, or `null` when this invocation produces no gate output.
 * `vite.config.ts` configures NO JSON reporter when it is `null`, so the caller's declared
 * report path is never opened — that is the property that makes the narrowing safe.
 */
export const GATE_REPORT_PATH = DESTINATIONS.enforce ? DESTINATIONS.reportPath : null;
export const GATE_REPORT_PREEXISTED = DESTINATIONS.enforce ? DESTINATIONS.reportPreexisted : false;
/**
 * Whether the CALLER asked for the full gate, read at MODULE LOAD — before `setup()` sets
 * `GATE_MODE_ENV=1` for the consumers on the provision path, which would otherwise make every
 * ordinary run look like an explicit full-gate request and void the whole scope table.
 */
const FULL_GATE_REQUESTED = process.env[GATE_MODE_ENV] === "1";
/** Every later module instance in this process (and every child) reads the same report path. */
if (GATE_REPORT_PATH !== null) {
  process.env[GATE_REPORT_ENV] = GATE_REPORT_PATH;
}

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
): ObservedLabelVerdict[] {
  const body = report as { testResults?: unknown } | null;
  const suites = Array.isArray(body?.testResults) ? (body?.testResults as unknown[]) : null;
  if (suites === null) {
    throw new Error(
      "the machine-readable vitest report carries no `testResults`, so the gate cannot tell "
        + "which of its required labels ran",
    );
  }
  const results = new Map<string, Map<string, { status: string; fullName: string | null }>>();
  for (const entry of suites) {
    const record = entry as { name?: unknown; assertionResults?: unknown };
    if (typeof record?.name !== "string" || !Array.isArray(record?.assertionResults)) continue;
    const key = resolve(record.name).toLowerCase();
    const byLabel = results.get(key) ?? new Map<string, { status: string; fullName: string | null }>();
    for (const assertion of record.assertionResults as unknown[]) {
      const item = assertion as { title?: unknown; status?: unknown; fullName?: unknown };
      if (typeof item?.title !== "string") continue;
      byLabel.set(item.title, {
        status: typeof item?.status === "string" ? item.status : "unknown",
        fullName: typeof item?.fullName === "string" ? item.fullName : null,
      });
    }
    results.set(key, byLabel);
  }

  return required.map((entry) => {
    const byLabel = results.get(resolve(repoRoot, entry.suite).toLowerCase());
    const scheduled = byLabel !== undefined;
    const observed = byLabel?.get(entry.label);
    return {
      ...entry,
      status: observed?.status ?? (scheduled ? "missing" : "not-scheduled"),
      scheduled,
      fullName: observed?.fullName ?? null,
    };
  });
}

/**
 * The `-t` selector, rebuilt from the resolved pattern vitest itself used, or `null` when there
 * is no usable pattern. A pattern that cannot be rebuilt (`labelIsEnforced` below) ENFORCES
 * rather than excuses: an unreadable selector must never become a wider scope.
 */
export function namePatternOf(scope: GateScope): RegExp | null {
  const source = scope.invocation.nameFilter;
  if (source === null) return null;
  try {
    return new RegExp(source, scope.invocation.nameFilterFlags);
  } catch {
    return null;
  }
}

/**
 * Whether THIS invocation's scope enforces this label at all.
 *
 * `all-required` enforces every one of them. `scheduled-suites` enforces the required labels of
 * the suites the invocation actually scheduled. `witnessed` narrows once more, to the labels the
 * `-t` pattern SELECTED — and the selector is the resolved pattern itself, not the status the
 * report happened to print, because the JSON reporter emits a filtered-out test as `skipped`
 * (measured): status alone cannot tell "the filter did not select it" from "this required check
 * stepped aside", and treating both as out of scope would be the exact hole the gate exists to
 * close. A selected label is therefore enforced whatever its status says, and an unselected one
 * is out of scope whether the report carries it as skipped or does not carry it at all.
 */
export function labelIsEnforced(verdict: ObservedLabelVerdict, scope: GateScope): boolean {
  if (scope.kind === "all-required") return true;
  if (!verdict.scheduled) return false;
  if (scope.kind === "scheduled-suites") return true;
  const pattern = namePatternOf(scope);
  if (pattern === null) return true;
  return pattern.test(verdict.fullName ?? verdict.label);
}

/**
 * The guard's decision, as a pure function of the machine-readable report, the derived list and
 * THIS invocation's scope.
 *
 * A label outside the scope is never an offender -- that is the compatibility correction -- and
 * it is still REPORTED, with `enforced: false`, so the record shows what was left out and why
 * rather than looking like a complete green run. Every label INSIDE the scope must be `passed`:
 * `not-scheduled`, `missing`, `skipped`, `failed` and `unknown` are all offenders there, because
 * "the report does not mention it" and "it ran" are different statements and only the second is
 * the gate's claim.
 */
export function evaluateScopedGateReport(
  report: unknown,
  required: readonly RequiredLabel[],
  repoRoot: string,
  scope: GateScope = ALL_REQUIRED_SCOPE,
): GateReportVerdict {
  const verdicts = evaluateGateVerdicts(report, required, repoRoot).map((observed) => ({
    ...observed,
    enforced: labelIsEnforced(observed, scope),
  }));
  const offenders = verdicts.filter(
    (verdict) => verdict.enforced && verdict.status !== "passed",
  );
  return { ok: offenders.length === 0, offenders, checked: verdicts.length, verdicts, scope };
}

export function evaluateGateReport(
  report: unknown,
  required: readonly RequiredLabel[],
  repoRoot: string,
): GateReportVerdict {
  return evaluateScopedGateReport(report, required, repoRoot, ALL_REQUIRED_SCOPE);
}

/** The message the gate prints when a required label it enforced did not run and pass. */
export function gateFailureMessage(
  verdict: GateReportVerdict,
  required: readonly RequiredLabel[],
  scope: GateScope = verdict.scope,
): string {
  const lines = verdict.offenders.map(
    (entry) =>
      `  - ${entry.status.toUpperCase()}  ${entry.suite} :: ${entry.label}`
        + (entry.scheduled ? "" : "  (its suite did not run in this invocation)"),
  );
  const outOfScope = verdict.verdicts.filter((entry) => !entry.enforced);
  const wording =
    scope.kind === "scheduled-suites"
      ? `the gate requires every required label of the suites THIS invocation scheduled to run `
        + `and pass; ${verdict.offenders.length} did not:`
      : scope.kind === "witnessed"
        ? `the gate requires every required label this invocation's -t pattern SELECTED to `
          + `pass; ${verdict.offenders.length} did not:`
        : `the gate requires all ${required.length} of its derived labels to run and pass; `
          + `${verdict.offenders.length} did not:`;
  return [
    `${wording}  [scope ${scope.kind}: ${scope.why}]`,
    ...lines,
    ...(outOfScope.length > 0
      ? [
        `${outOfScope.length} required label(s) were outside this invocation's scope and are `
          + "NOT what failed here:",
        ...outOfScope.map((entry) => `  - out of scope  ${entry.suite} :: ${entry.label}`),
      ]
      : []),
    "a required label that SKIPS is a hole in the gate, and a missing one means the suite that",
    "carries it did not run in this invocation. Run the whole gate with `npm test`, ask for it",
    `explicitly on a filtered run with ${GATE_MODE_ENV}=1, or set`,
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
        enforced: entry.enforced,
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
 * `scope` is the invocation scope `setup()` resolved and classified; it defaults to
 * `ALL_REQUIRED_SCOPE`, the strictest one, so a caller that reaches this guard directly cannot
 * acquire a narrower gate by omitting it.
 *
 * Both a failed verdict and an unreadable report set `process.exitCode`, because vitest swallows
 * an exception raised in global teardown (measured against 4.1.10): throwing alone would print
 * the refusal and still exit 0.
 */
export function enforceGateReport(
  reportPath: string,
  required: readonly RequiredLabel[],
  repoRoot: string,
  scope: GateScope = ALL_REQUIRED_SCOPE,
): GateReportVerdict {
  try {
    // The same rule `setup()` refused by, repeated so this guard is safe to call on its own.
    // By this point a pre-existing file has usually already been refused, and this arm exists
    // for a caller that reached the teardown without going through `setup()`.
    const preExistence =
      GATE_REPORT_PATH !== null && resolve(reportPath) === resolve(GATE_REPORT_PATH)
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
    const verdict = evaluateScopedGateReport(JSON.parse(text), required, repoRoot, scope);
    printGateEvidence(reportPath, verdict.verdicts);
    if (verdict.ok) return verdict;
    process.exitCode = 1;
    console.error(`\n[${GATE_MODE_ENV}] ${gateFailureMessage(verdict, required, scope)}\n`);
    return verdict;
  } catch (error) {
    process.exitCode = 1;
    console.error(
      `\n[${GATE_MODE_ENV}] the gate could not be enforced: ${(error as Error).message}\n`,
    );
    return { ok: false, offenders: [], checked: 0, verdicts: [], scope };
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

export default async function setup(
  project?: VitestInvocationContext,
): Promise<(() => void) | void> {
  controlPlanForEnv();
  // MODE FIRST, and that order is the correction this round made. The destination checks used
  // to run at config evaluation and at import, BEFORE anything asked which mode this invocation
  // is in, so gate variables stranded in a developer environment refused a run that was not the
  // gate at all. `planForEnv()` is pure and decides the mode from the environment alone, so it
  // is now evaluated before any caller-declared path is even read.
  const plan = planForEnv(process.env);
  if (plan.kind === "refuse") {
    throw new Error(plan.reason);
  }
  // A caller-declared report path that already holds a file is refused here — but only when
  // this invocation reserved one. `GATE_REPORT_PATH` is `null` whenever no gate output is
  // produced, and in that case `vite.config.ts` configures no JSON reporter either, so the
  // caller's named path is never opened and a leftover file cannot refuse the run.
  // `vite.config.ts` refuses by the same function even earlier, at config evaluation, because a
  // run whose global setup throws still has its report rewritten by the JSON reporter on the way
  // out (measured: 30,087 B -> 483 B) — this call is the gate's own refusal point, and it is the
  // one that runs whenever this module is loaded without the config having been (a control, or
  // an importer of this module).
  if (GATE_REPORT_PATH !== null) {
    const reportRefusal = reportPreExistenceRefusal(GATE_REPORT_PATH, GATE_REPORT_PREEXISTED);
    if (reportRefusal !== null) {
      throw new Error(reportRefusal);
    }
  }
  if (plan.kind === "offline-core") {
    console.log(
      `[u4b-proof] ${CORE_ENV} is set, so the committed core is the artifact this run reads: `
        + "the offline tier is unchanged and this gate provisions nothing.",
    );
    return undefined;
  }

  // THE SCOPE, resolved before a single destination is written and before any suite runs, from
  // vitest's own record of this invocation (the `project` object it hands global setup) plus the
  // one fact no field can express: whether the CALLER asked for the full gate. It is decided once
  // and carried into the teardown, so the guard enforces what THIS invocation selected rather
  // than what some later read of the environment happens to say. The machine line is printed only
  // for an invocation whose scope will be enforced; a run outside gate mode produces no gate
  // record and gets the human line only.
  const scope = classifyGateScope(invocationScopeFromProject(project, FULL_GATE_REQUESTED));
  if (DESTINATIONS.enforce) {
    console.log(`${SCOPE_LINE}${JSON.stringify(scopeSummary(scope))}`);
  }

  const repoRoot = repositoryRoot();
  // The producer step runs in BOTH provision and explicit mode (the explicit path verifies the
  // capture it was handed), and with `--reuse` it writes nothing and creates nothing. When this
  // invocation is not the gate, the caller's `RTB_U4B_GATE_DIR` is deliberately NOT resolved —
  // that resolution is one of the three refusals this round removed — so the write-free `--out`
  // is the default owned directory, which is a path this checkout owns either way.
  const gateDir = DESTINATIONS.enforce ? DESTINATIONS.gateDir : resolve(DEFAULT_GATE_DIR);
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
      + `[u4b-proof] ${capture.required.length} required label(s); gate mode `
      + `${gateMode ? "ON" : "off (an explicit override decides)"}; producer calls `
      + `${producerCallCount()}\n`
      + `[u4b-proof] invocation scope ${scope.kind}: ${scope.why}`,
  );

  if (!DESTINATIONS.enforce) {
    // No destination was reserved, so there is nothing to guard and nothing to create. The
    // message says which half of the decision declined, because "gate mode off" and "no
    // destinations reserved" are different statements and only the second explains why the
    // caller's report path is not written.
    console.log(
      `[u4b-proof] no gate destination is reserved for this invocation: ${DESTINATIONS.why}. `
        + "No JSON reporter is configured, so no report is written anywhere.",
    );
    return undefined;
  }
  console.log(`[u4b-proof] gate directory ${DESTINATIONS.gateDir}`);
  // The reporter writes the guard's report INSIDE the gate directory, and with an explicit
  // capture the producer step may not have created that directory at all. Creating it is this
  // module's job in gate mode, so a missing parent can never be the reason a gate cannot prove
  // its labels.
  mkdirSync(DESTINATIONS.gateDir, { recursive: true });
  const reportPath = DESTINATIONS.reportPath;
  return () => {
    enforceGateReport(reportPath, capture.required, repoRoot, scope);
  };
}
