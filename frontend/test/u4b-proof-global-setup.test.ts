import { afterAll, describe, expect, it } from "vitest";
import { existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { basename, join, resolve } from "node:path";

import {
  CORE_ENV,
  DEFAULT_GATE_DIR,
  GATE_DIR_ENV,
  GATE_MODE_ENV,
  GATE_REPORT_ENV,
  OWNED_ROOT,
  PROOF_ENV,
  SCOPE_LINE,
  VITEST_LOAD_ENV,
  classifyGateScope,
  controlPlanForEnv,
  evaluateGateReport,
  evaluateScopedGateReport,
  gateViteCacheDir,
  invocationScopeFromProject,
  isInside,
  isVitestConfigLoad,
  labelIsEnforced,
  planForEnv,
  planGateDestinations,
  reportPreExistenceRefusal,
  resolveGateDir,
  scopeSummary,
  type GateScope,
  type InvocationScope,
  type ObservedLabelVerdict,
  type RequiredLabel,
} from "./u4b-proof-global-setup";

/**
 * The committed negative control for the reopen-proof gate wiring.
 *
 * `controlPlanForEnv()` already exercises the mode table inside every gate run, but an
 * in-gate self-check is not a test case: it cannot be selected, reported or run without a
 * capture. These are the same decisions as pure functions of a fabricated environment and a
 * fabricated report, so each refusal is asserted with no producer, no capture and no child.
 */

// ---------------------------------------------------------------- mode table

const CAPTURE = join(OWNED_ROOT, "some-invocation", "u4b-reopen-proof.json");
const CORE = join(OWNED_ROOT, "..", "..", "backend", "tests", "fixtures", "reopen_proof", "u4b-reopen-proof-core.json");

describe("the gate's mode table, as a function of the environment", () => {
  it("refuses the committed core when gate mode is asked for", () => {
    const plan = planForEnv({ [CORE_ENV]: CORE, [GATE_MODE_ENV]: "1" });
    expect(plan.kind).toBe("refuse");
    // The refusal has to say why the core cannot satisfy a gate, not just "no".
    if (plan.kind === "refuse") {
      expect(plan.reason.toLowerCase()).toContain("core");
      expect(plan.reason).toContain(GATE_MODE_ENV);
    }
  });

  it("keeps the core usable as the offline path when gate mode is not asked for", () => {
    expect(planForEnv({ [CORE_ENV]: CORE }).kind).toBe("offline-core");
  });

  it("provisions a capture for a bare gate run and for gate mode alone", () => {
    expect(planForEnv({}).kind).toBe("provision");
    expect(planForEnv({ [GATE_MODE_ENV]: "1" }).kind).toBe("provision");
  });

  it("honours an explicit capture, and keeps gate mode on when both are given", () => {
    const overrideOnly = planForEnv({ [PROOF_ENV]: CAPTURE });
    expect(overrideOnly.kind).toBe("explicit");
    if (overrideOnly.kind === "explicit") {
      expect(overrideOnly.reuse).toBe(CAPTURE);
      expect(overrideOnly.gateMode).toBe(false);
    }

    const both = planForEnv({ [PROOF_ENV]: CAPTURE, [GATE_MODE_ENV]: "1" });
    expect(both.kind === "explicit" && both.gateMode).toBe(true);
  });

  it("runs the same table the in-gate control reports", () => {
    expect(controlPlanForEnv()).toContain("6 cases");
  });
});

// ------------------------------------------------------------ gate dir guard

describe("the gate directory can be redirected, but only inside the owned tree", () => {
  it("falls back to the default owned location", () => {
    expect(resolveGateDir({})).toBe(resolve(DEFAULT_GATE_DIR));
  });

  it("refuses a relative destination", () => {
    expect(() => resolveGateDir({ [GATE_DIR_ENV]: "gate-somewhere" })).toThrow(/absolute/i);
  });

  it("refuses a destination outside the repository's owned tree", () => {
    const outside = process.platform === "win32" ? "C:\\Users\\Public\\gate" : "/tmp/gate";
    expect(() => resolveGateDir({ [GATE_DIR_ENV]: outside })).toThrow(/owned/i);
  });

  it("accepts a caller-chosen directory inside the owned tree", () => {
    const chosen = join(OWNED_ROOT, "gate-invocation-01");
    expect(resolveGateDir({ [GATE_DIR_ENV]: chosen })).toBe(resolve(chosen));
  });
});

// ------------------------------------------------- report path pre-existence

const DECLARED_REPORT = join(OWNED_ROOT, "some-invocation", "vitest-report-already-there.json");

describe("a caller-declared report path is refused before the reporter can write", () => {
  it("refuses a path that already held a file, naming the path and the rule", () => {
    const refusal = reportPreExistenceRefusal(DECLARED_REPORT, true);
    expect(refusal).not.toBeNull();
    // The refusal has to name the file the caller declared...
    expect(refusal).toContain(DECLARED_REPORT);
    // ...and the rule that makes it unusable, so the remedy is readable from the message.
    expect(refusal).toContain("already existed before this invocation started");
    expect(refusal).toContain("every invocation names its own report path");
  });

  it("accepts a path that was not there, which is the normal invocation-scoped case", () => {
    expect(reportPreExistenceRefusal(DECLARED_REPORT, false)).toBeNull();
  });

  it("states the rule in exactly one place, so setup and teardown cannot drift", () => {
    // `setup()` refuses by this function and `enforceGateReport` repeats it, so the sentence
    // must exist ONCE in the module: a second hand-written copy is how one refusal comes to
    // mean something different from the other.
    const source = readFileSync(resolve(process.cwd(), "test", "u4b-proof-global-setup.ts"), "utf8");
    expect(source.match(/already existed before this invocation started/g)).toHaveLength(1);
    // And both surfaces go THROUGH the function rather than carrying their own copy: the
    // setup's own report path, and whatever path the teardown was handed.
    expect(source).toContain("reportPreExistenceRefusal(GATE_REPORT_PATH, GATE_REPORT_PREEXISTED)");
    expect(source).toContain("reportPreExistenceRefusal(reportPath, GATE_REPORT_PREEXISTED)");
  });
});

// ------------------------------------------------------------ vite cache guard

describe("vite's cache follows a redirected gate, and only then", () => {
  it("leaves vite's cache directory alone when the gate directory was not redirected", () => {
    // The ordinary `npm test` keeps vite's default (`frontend/node_modules/.vite`) and its warm
    // cache: confinement is for a caller who asked for a confined run.
    expect(gateViteCacheDir({})).toBeNull();
    expect(gateViteCacheDir({ [GATE_MODE_ENV]: "1" })).toBeNull();
  });

  it("puts the cache under the caller's own gate directory when it was redirected", () => {
    const chosen = join(OWNED_ROOT, "gate-invocation-02");
    const cache = gateViteCacheDir({ [GATE_DIR_ENV]: chosen });
    expect(cache).toBe(join(resolve(chosen), "vite-cache"));
    expect(isInside(cache ?? "", OWNED_ROOT)).toBe(true);
  });

  it("refuses an invalid redirect through the cache helper too", () => {
    expect(() => gateViteCacheDir({ [GATE_DIR_ENV]: "gate-somewhere" })).toThrow(/absolute/i);
  });
});

// ------------------------------------------------------- report enforcement

const REPO = process.cwd();
const SUITES: Record<string, string> = {
  backtest: "report/backtest/page.test.js",
  "final-results": "report/final-results/page.test.mjs",
  react: "src/components/RoleSnapshot.test.tsx",
};

const REQUIRED: readonly RequiredLabel[] = [
  { section: "capture.pages", suite: SUITES.backtest!, label: "label A" },
  { section: "capture.pages", suite: SUITES.backtest!, label: "label B" },
  { section: "capture.lifecycle_cases", suite: SUITES.backtest!, label: "label C" },
  { section: "capture.narrative_blocks", suite: SUITES["final-results"]!, label: "label D" },
  { section: "capture.narrative_blocks", suite: SUITES["final-results"]!, label: "label E" },
  { section: "capture.lifecycle_cases", suite: SUITES["final-results"]!, label: "label F" },
  { section: "capture.lifecycle_cases", suite: SUITES.react!, label: "label G" },
];

/** A vitest-shaped report: one entry per suite, one assertionResult per label. */
function reportOf(
  statuses: Partial<Record<string, "passed" | "failed" | "skipped" | "todo">>,
  suites: readonly string[] = Object.values(SUITES),
): unknown {
  return {
    testResults: suites.map((suite) => ({
      name: resolve(REPO, suite),
      assertionResults: Object.entries(SUITES)
        .filter(([, path]) => resolve(REPO, path) === resolve(REPO, suite))
        .flatMap(([, path]) =>
          REQUIRED.filter((entry) => entry.suite === path).map((entry) => ({
            title: entry.label,
            status: statuses[entry.label] ?? "passed",
          })),
        ),
    })),
  };
}

describe("the gate fails closed unless all seven required labels ran and passed", () => {
  it("accepts a report where every required label passed", () => {
    const verdict = evaluateGateReport(reportOf({}), REQUIRED, REPO);
    expect(verdict.ok).toBe(true);
    expect(verdict.checked).toBe(7);
    expect(verdict.offenders).toEqual([]);
  });
  it("refuses a required label that skipped", () => {
    const verdict = evaluateGateReport(reportOf({ "label C": "skipped" }), REQUIRED, REPO);
    expect(verdict.ok).toBe(false);
    expect(verdict.offenders).toHaveLength(1);
    expect(verdict.offenders[0]!.status).toBe("skipped");
    expect(verdict.offenders[0]!.label).toBe("label C");
  });

  it("refuses a required label that failed", () => {
    const verdict = evaluateGateReport(reportOf({ "label G": "failed" }), REQUIRED, REPO);
    expect(verdict.ok).toBe(false);
    expect(verdict.offenders[0]!.status).toBe("failed");
  });

  it("refuses a required label that is absent from a suite that ran", () => {
    const body = reportOf({});
    const suiteKey = resolve(REPO, SUITES.react!);
    const entry = (body as { testResults: { name: string; assertionResults: unknown[] }[] })
      .testResults.find((item) => resolve(REPO, item.name) === suiteKey)!;
    entry.assertionResults = [];
    const verdict = evaluateGateReport(body, REQUIRED, REPO);
    expect(verdict.ok).toBe(false);
    expect(verdict.offenders[0]!.status).toBe("missing");
  });

  it("refuses a suite that did not run at all, and says so separately", () => {
    const verdict = evaluateGateReport(
      reportOf({}, [SUITES.backtest!, SUITES["final-results"]!]),
      REQUIRED,
      REPO,
    );
    expect(verdict.ok).toBe(false);
    expect(verdict.offenders.every((entry) => entry.status === "not-scheduled")).toBe(true);
    expect(verdict.offenders[0]!.scheduled).toBe(false);
  });

  it("refuses a report that carries no testResults at all", () => {
    expect(() => evaluateGateReport({}, REQUIRED, REPO)).toThrow(/testResults/);
    expect(() => evaluateGateReport(null, REQUIRED, REPO)).toThrow(/testResults/);
  });
});

// ---------------------- gate destinations are reserved only for gate output

/**
 * The combinations the round-3 verifier measured as STARTUP REFUSALS with the gate flag unset,
 * plus one relative path: the shapes a developer's leftover gate variables actually take. Each
 * one is now a decision with a branch per mode rather than a single refusal reached before the
 * mode was ever resolved.
 */
type VerifierCombination = {
  name: string;
  env: Record<string, string>;
  /** The refusal the ENFORCING branch must produce. `null` = the pre-existence arm, which needs
   * a file on disk and is therefore asserted through `reportPreExistenceRefusal`. */
  enforcingRefusal: RegExp | null;
};

/**
 * Every path this suite needs is PROVISIONED BY THIS SUITE.
 *
 * A previous revision of this file pointed `EXISTING_OWNED_REPORT` at another round's scratch
 * sentinel and `COMPLETE_CAPTURE` at a capture some earlier run had left behind, so the committed
 * suite passed in this working tree and could not pass anywhere else - the exact defect this
 * delivery had already found and closed once, in the fixture layer, when four test surfaces
 * required a proof pinned outside the checkout. `planForEnv` is pure, so most of these paths are
 * only strings; the pre-existence arm is the one that must be a real file, and a real file the
 * suite creates for itself is both portable and honest about who owns it.
 */
const FIXTURE_PARENT = OWNED_ROOT;
mkdirSync(FIXTURE_PARENT, { recursive: true });
const FIXTURE_ROOT = mkdtempSync(join(FIXTURE_PARENT, "gate-selftest-"));
const EXISTING_OWNED_GATE_DIR = FIXTURE_ROOT;
const EXISTING_OWNED_REPORT = join(FIXTURE_ROOT, "vitest-report-self-provisioned.json");
writeFileSync(EXISTING_OWNED_REPORT, '{"sentinel":"written by this suite, owned by this suite"}\n');
// Never stat'd - planForEnv is pure - so no capture from any earlier round is required.
const COMPLETE_CAPTURE = join(FIXTURE_ROOT, "u4b-reopen-proof.json");
const OUTSIDE_GATE_DIR = process.platform === "win32" ? "C:\\Users\\Public\\gate" : "/tmp/gate";

afterAll(() => {
  // Only this suite's own directory, and only if the path still says so.
  if (basename(FIXTURE_ROOT).startsWith("gate-selftest-")) {
    rmSync(FIXTURE_ROOT, { recursive: true, force: true });
  }
});

const VERIFIER_COMBINATIONS: readonly VerifierCombination[] = [
  {
    name: "a leftover report path under an owned gate directory",
    env: { [GATE_DIR_ENV]: EXISTING_OWNED_GATE_DIR, [GATE_REPORT_ENV]: EXISTING_OWNED_REPORT },
    enforcingRefusal: null,
  },
  {
    name: "the same report path with no gate directory",
    env: { [GATE_REPORT_ENV]: EXISTING_OWNED_REPORT },
    enforcingRefusal: /outside the gate directory/,
  },
  {
    name: "an outside-owned gate directory",
    env: { [GATE_DIR_ENV]: OUTSIDE_GATE_DIR },
    enforcingRefusal: /owned/i,
  },
  {
    name: "a relative report path",
    env: { [GATE_REPORT_ENV]: "vitest-report-leftover.json" },
    enforcingRefusal: /absolute/i,
  },
];

describe("the gate's destinations are reserved only for an invocation that produces gate output", () => {
  it("still resolves every combination to the gate itself when nothing else is set", () => {
    // The mode table is asserted FIRST because the narrowing is keyed to it: `provision` is the
    // default and it DOES enforce the gate, which is why the enforcing branch below still
    // refuses. A narrowing that let these inputs disable the gate would not be a narrowing.
    for (const combo of VERIFIER_COMBINATIONS) {
      expect(planForEnv(combo.env).kind, combo.name).toBe("provision");
    }
  });

  it("keeps the mode table's other branches exactly as they were", () => {
    for (const combo of VERIFIER_COMBINATIONS) {
      const explicit = planForEnv({ ...combo.env, [PROOF_ENV]: COMPLETE_CAPTURE });
      expect(explicit.kind, combo.name).toBe("explicit");
      expect(explicit.kind === "explicit" && explicit.gateMode, combo.name).toBe(false);
      expect(planForEnv({ ...combo.env, [CORE_ENV]: CORE }).kind, combo.name).toBe(
        "offline-core",
      );
      const asked = planForEnv({
        ...combo.env,
        [PROOF_ENV]: COMPLETE_CAPTURE,
        [GATE_MODE_ENV]: "1",
      });
      expect(asked.kind === "explicit" && asked.gateMode, combo.name).toBe(true);
    }
  });

  it("neither refuses nor reserves a report outside gate mode", () => {
    for (const combo of VERIFIER_COMBINATIONS) {
      const plan = planGateDestinations(
        { ...combo.env, [PROOF_ENV]: COMPLETE_CAPTURE },
        { vitestLoad: true },
      );
      expect(plan.enforce, combo.name).toBe(false);
      // NO report path in the plan at all, so `vite.config.ts` configures no `outputFile` and
      // the caller's file is never opened. That is what makes this a narrowing rather than a
      // way to reopen the truncate-then-refuse defect round 3 closed.
      expect("reportPath" in plan, combo.name).toBe(false);
      if (!plan.enforce) expect(plan.why, combo.name).toContain("does not enforce the gate");
    }
  });

  it("neither refuses nor reserves a report for the offline core", () => {
    for (const combo of VERIFIER_COMBINATIONS) {
      const plan = planGateDestinations(
        { ...combo.env, [CORE_ENV]: CORE },
        { vitestLoad: true },
      );
      expect(plan.enforce, combo.name).toBe(false);
      expect("reportPath" in plan, combo.name).toBe(false);
    }
  });

  it("neither refuses nor reserves a report for a load that is not a vitest run", () => {
    // `vite build` and the dev server read this same config and produce no gate output. The
    // qualification is the marker vitest itself sets, so a leftover knob environment cannot
    // break either of them.
    for (const combo of VERIFIER_COMBINATIONS) {
      const plan = planGateDestinations(combo.env, { vitestLoad: false });
      expect(plan.enforce, combo.name).toBe(false);
      expect("reportPath" in plan, combo.name).toBe(false);
      expect("viteCacheDir" in plan, combo.name).toBe(false);
      if (!plan.enforce) expect(plan.why, combo.name).toContain(VITEST_LOAD_ENV);
    }
  });

  it("still refuses every combination when the gate IS enforcing", () => {
    for (const combo of VERIFIER_COMBINATIONS) {
      const run = () => planGateDestinations(combo.env, { vitestLoad: true });
      if (combo.enforcingRefusal === null) {
        // The pre-existence arm needs a file that is really there; this case depends on it and
        // must fail loudly rather than pass quietly if that evidence is ever moved.
        expect(existsSync(EXISTING_OWNED_REPORT), combo.name).toBe(true);
        const plan = run();
        expect(plan.enforce, combo.name).toBe(true);
        if (plan.enforce) {
          expect(plan.reportPreexisted).toBe(true);
          const refusal = reportPreExistenceRefusal(plan.reportPath, plan.reportPreexisted);
          expect(refusal, combo.name).toContain(EXISTING_OWNED_REPORT);
          expect(refusal).toContain("already existed before this invocation started");
        }
        continue;
      }
      expect(run, combo.name).toThrow(combo.enforcingRefusal);
    }
  });

  it("keeps the round-3 cache redirect, and only on the enforcing branch", () => {
    const redirected = { [GATE_DIR_ENV]: join(OWNED_ROOT, "gate-selftest-cache-probe") };
    const enforcing = planGateDestinations(redirected, { vitestLoad: true });
    expect(enforcing.enforce).toBe(true);
    if (enforcing.enforce) {
      expect(enforcing.gateDir).toBe(resolve(join(OWNED_ROOT, "gate-selftest-cache-probe")));
      expect(enforcing.viteCacheDir).toBe(
        join(resolve(join(OWNED_ROOT, "gate-selftest-cache-probe")), "vite-cache"),
      );
    }
    const outsideGateMode = planGateDestinations(
      { ...redirected, [PROOF_ENV]: COMPLETE_CAPTURE },
      { vitestLoad: true },
    );
    expect(outsideGateMode.enforce).toBe(false);
    expect("viteCacheDir" in outsideGateMode).toBe(false);
  });

  it("keeps enforcement on for an explicit capture when GATE=1 was asked for", () => {
    const plan = planGateDestinations(
      {
        [GATE_DIR_ENV]: join(OWNED_ROOT, "gate-selftest-cache-probe"),
        [PROOF_ENV]: COMPLETE_CAPTURE,
        [GATE_MODE_ENV]: "1",
      },
      { vitestLoad: true },
    );
    expect(plan.enforce).toBe(true);
    if (plan.enforce) {
      expect(isInside(plan.reportPath, plan.gateDir)).toBe(true);
      expect(existsSync(plan.reportPath)).toBe(false);
    }
  });

  it("recognises a vitest config load by the marker vitest's own CLI sets", () => {
    expect(isVitestConfigLoad({ [VITEST_LOAD_ENV]: "true" })).toBe(true);
    expect(isVitestConfigLoad({})).toBe(false);
    expect(isVitestConfigLoad({ [VITEST_LOAD_ENV]: "1" })).toBe(false);
    expect(isVitestConfigLoad({ [VITEST_LOAD_ENV]: "false" })).toBe(false);
  });
});

// ---------------------- the guard enforces the scope THIS invocation selected

/**
 * THE compatibility correction (compat-round-01, coordinator decision (a)), pinned as decisions.
 *
 * The five cases below are the four rows the coordinator specified plus the signal they are read
 * from. They are asserted on fabricated reports and fabricated invocation scopes, so no capture,
 * no producer and no child is involved: what is being pinned is WHICH labels the guard enforces,
 * not what a particular run's capture contained.
 */
const SCOPE_SUITE = SUITES.backtest!;
const SCOPE_OTHER_SUITES: readonly string[] = [SUITES["final-results"]!, SUITES.react!];
/** A report where ONLY the backtest suite ran, carrying exactly the labels named. */
function backtestOnlyReport(
  titles: readonly string[],
  skipped: readonly string[] = ["label C"],
): unknown {
  return {
    testResults: [
      {
        name: resolve(REPO, SCOPE_SUITE),
        assertionResults: titles.map((title) => ({
          title,
          fullName: `captured chain ${title}`,
          status: skipped.includes(title) ? "skipped" : "passed",
        })),
      },
    ],
  };
}

function scopeFor(over: Partial<InvocationScope>): GateScope {
  return classifyGateScope({
    fileFilters: [],
    nameFilter: null,
    nameFilterFlags: "",
    fullGateRequested: false,
    ...over,
  });
}

describe("the guard enforces the scope THIS invocation selected, not the whole gate", () => {
  it("classifies a whole applicable run as the full gate", () => {
    const scope = scopeFor({});
    expect(scope.kind).toBe("all-required");
    expect(scope.why).toContain("whole applicable suite set");
  });

  it("classifies a file-filtered invocation as its own scheduled suites", () => {
    const scope = scopeFor({ fileFilters: [SCOPE_SUITE] });
    expect(scope.kind).toBe("scheduled-suites");
    expect(scope.why).toContain("1 file filter(s)");
  });

  it("classifies a -t invocation as what its pattern selected", () => {
    const scope = scopeFor({ fileFilters: [SCOPE_SUITE], nameFilter: "label A" });
    expect(scope.kind).toBe("witnessed");
    expect(scope.why).toContain("label A");
  });

  it("lets a caller-requested full gate outrank the invocation's own filters", () => {
    // Row 4: the same filtered inputs, with RTB_U4B_REOPEN_PROOF_GATE=1 asked for. The scope is
    // the full gate again, so a subset REFUSES exactly as it did before this correction.
    const scope = scopeFor({ fileFilters: [SCOPE_SUITE], nameFilter: "label A", fullGateRequested: true });
    expect(scope.kind).toBe("all-required");
    expect(scope.why).toContain(`${GATE_MODE_ENV}=1`);
  });

  it("still refuses every label a whole applicable run did not run", () => {
    // Row 1, unchanged: the full gate over a report that ran ONE of the three suites still names
    // all seven labels, four of them not-scheduled. This is the behaviour `npm test` relies on.
    const verdict = evaluateScopedGateReport(
      reportOf({}, [SCOPE_SUITE]),
      REQUIRED,
      REPO,
      scopeFor({}),
    );
    expect(verdict.ok).toBe(false);
    expect(verdict.checked).toBe(7);
    expect(verdict.offenders).toHaveLength(4);
    expect(verdict.offenders.every((entry) => entry.status === "not-scheduled")).toBe(true);
  });

  it("makes an ordinary file-filtered run usable without another suite's labels", () => {
    // Row 2, the whole point: `npx vitest run report/backtest/page.test.js` with no gate
    // variables. Its three own labels passed, and the four belonging to the suites it did not
    // schedule are out of scope rather than offenders.
    const verdict = evaluateScopedGateReport(
      reportOf({}, [SCOPE_SUITE]),
      REQUIRED,
      REPO,
      scopeFor({ fileFilters: [SCOPE_SUITE] }),
    );
    expect(verdict.ok).toBe(true);
    expect(verdict.offenders).toEqual([]);
    expect(verdict.checked).toBe(7);
    expect(verdict.verdicts.filter((entry) => !entry.enforced)).toHaveLength(4);
    // ...and EVERY one of the four is a suite this invocation did not schedule, not a label it
    // silently dropped from a suite it did run.
    const outOfScope = verdict.verdicts.filter((entry) => !entry.enforced);
    expect(outOfScope.every((entry) => !entry.scheduled)).toBe(true);
    expect([...new Set(outOfScope.map((entry) => entry.suite))].sort()).toEqual(
      [...SCOPE_OTHER_SUITES].sort(),
    );
  });

  it("refuses a required label that a scheduled suite RAN and skipped", () => {
    // The hole the gate exists to close does NOT reopen for a filtered run: `label C` is one of
    // the scheduled suite's own required labels and it skipped.
    const verdict = evaluateScopedGateReport(
      backtestOnlyReport(["label A", "label B", "label C"]),
      REQUIRED,
      REPO,
      scopeFor({ fileFilters: [SCOPE_SUITE] }),
    );
    expect(verdict.ok).toBe(false);
    expect(verdict.offenders.map((entry) => entry.label)).toEqual(["label C"]);
    expect(verdict.offenders[0]!.status).toBe("skipped");
    expect(verdict.offenders[0]!.enforced).toBe(true);
  });

  it("refuses a required label that a scheduled suite dropped entirely", () => {
    // A suite RAN but no longer carries a derived label: that is a stale label list or a removed
    // check, never "out of scope", because nothing this invocation did explains the absence.
    const verdict = evaluateScopedGateReport(
      backtestOnlyReport(["label A", "label B"]),
      REQUIRED,
      REPO,
      scopeFor({ fileFilters: [SCOPE_SUITE] }),
    );
    expect(verdict.ok).toBe(false);
    expect(verdict.offenders.map((entry) => entry.label)).toEqual(["label C"]);
    expect(verdict.offenders[0]!.status).toBe("missing");
  });

  it("tolerates the labels a -t pattern did not select, and refuses one it did", () => {
    // Row 3. The report is shaped the way the JSON reporter really shapes a `-t` run: every test
    // of the scheduled suite is present, the ones the pattern did not select as `skipped`. The
    // pattern here selects A and C but not B, which is the interesting shape: `label A`
    // (selected, passed) is in scope and fine, `label B` is a filtered-out skip that must NOT
    // refuse the run, and `label C` is SELECTED by the same pattern and skipped, which must still
    // refuse it.
    const scope = scopeFor({ fileFilters: [SCOPE_SUITE], nameFilter: "label [AC]" });
    expect(scope.kind).toBe("witnessed");
    const report = backtestOnlyReport(["label A", "label B", "label C"], ["label B", "label C"]);
    const verdict = evaluateScopedGateReport(report, REQUIRED, REPO, scope);
    expect(verdict.ok).toBe(false);
    expect(verdict.offenders.map((entry) => entry.label)).toEqual(["label C"]);
    const byLabel = new Map(verdict.verdicts.map((entry) => [entry.label, entry]));
    expect(byLabel.get("label A")!.enforced).toBe(true);
    expect(byLabel.get("label A")!.status).toBe("passed");
    expect(byLabel.get("label B")!.enforced).toBe(false);
    expect(byLabel.get("label B")!.status).toBe("skipped");
  });

  it("makes the selection the pattern's decision, not the status the report printed", () => {
    // The measured fact this rule exists for: a filtered-out test and a genuine `it.skip` are
    // BOTH reported as `skipped`, so only the resolved pattern can separate them.
    const selected = scopeFor({ nameFilter: "label C" });
    const notSelected = scopeFor({ nameFilter: "label Z" });
    const skipped: ObservedLabelVerdict = {
      section: "capture.pages",
      suite: SCOPE_SUITE,
      label: "label C",
      status: "skipped",
      scheduled: true,
      fullName: "captured chain label C",
    };
    expect(labelIsEnforced(skipped, selected)).toBe(true);
    expect(labelIsEnforced(skipped, notSelected)).toBe(false);
    // The pattern matches the report's OWN full name (ancestors included), which is the string
    // vitest selected on, and not merely the title.
    expect(labelIsEnforced(skipped, scopeFor({ nameFilter: "captured chain" }))).toBe(true);
    // Flags survive, so an -i filter selects what vitest selected.
    expect(labelIsEnforced(skipped, scopeFor({ nameFilter: "LABEL C", nameFilterFlags: "i" }))).toBe(true);
  });

  it("refuses every missing label when GATE=1 was asked for on a filtered run", () => {
    // Row 4 end to end at the decision level: the same report row 2 accepts, with the caller's
    // full-gate request, names the four labels the invocation never scheduled.
    const scope = scopeFor({ fileFilters: [SCOPE_SUITE], fullGateRequested: true });
    const verdict = evaluateScopedGateReport(reportOf({}, [SCOPE_SUITE]), REQUIRED, REPO, scope);
    expect(verdict.ok).toBe(false);
    expect(verdict.offenders).toHaveLength(4);
    expect(verdict.offenders.map((entry) => entry.label)).toEqual(["label D", "label E", "label F", "label G"]);
    expect(verdict.verdicts.every((entry) => entry.enforced)).toBe(true);
  });

  it("reads the two measured invocation signals from the project vitest hands setup", () => {
    // `vitest.filenamePattern` and `config.testNamePattern` are the fields measured, at both
    // setup and teardown, against vitest 4.1.10: undefined/undefined for the whole suite set,
    // the filter array for a file filter, and the resolved RegExp for -t.
    expect(
      invocationScopeFromProject(
        {
          vitest: { filenamePattern: [SCOPE_SUITE] },
          config: { testNamePattern: /LABEL\s+C/i },
        },
        false,
      ),
    ).toEqual({
      fileFilters: [SCOPE_SUITE],
      nameFilter: "LABEL\\s+C",
      nameFilterFlags: "i",
      fullGateRequested: false,
    });
    expect(invocationScopeFromProject({ vitest: {}, config: {} }, true)).toEqual({
      fileFilters: [],
      nameFilter: null,
      nameFilterFlags: "",
      fullGateRequested: true,
    });
  });

  it("fails closed to the full gate when the invocation context is unreadable", () => {
    // Nothing here is a narrowing: an absent project, an absent field, a non-array filter and a
    // pattern that is neither a RegExp nor a non-empty string all read as "no filters", which is
    // the strict scope. A future vitest that stops exposing them refuses loudly instead of
    // silently enforcing nothing.
    for (const project of [undefined, null, {}, { vitest: {} }, { config: {} }]) {
      const scope = classifyGateScope(invocationScopeFromProject(project, false));
      expect(scope.kind, JSON.stringify(project)).toBe("all-required");
    }
    expect(invocationScopeFromProject({ vitest: { filenamePattern: SCOPE_SUITE } }, false).fileFilters)
      .toEqual([]);
    expect(invocationScopeFromProject({ vitest: { filenamePattern: [] } }, false).fileFilters)
      .toEqual([]);
    expect(invocationScopeFromProject({ config: { testNamePattern: "" } }, false).nameFilter)
      .toBeNull();
    // A pattern that cannot be rebuilt enforces rather than excuses.
    const broken = { ...scopeFor({ nameFilter: "label C" }), invocation: { ...scopeFor({ nameFilter: "label C" }).invocation, nameFilterFlags: "zz" } };
    expect(labelIsEnforced({
      section: "capture.pages",
      suite: SCOPE_SUITE,
      label: "label C",
      status: "skipped",
      scheduled: true,
      fullName: null,
    }, broken)).toBe(true);
  });

  it("names the invocation scope and every out-of-scope label in its record", () => {
    // The scope is printed, not merely applied: a reader can see what this invocation enforced
    // AND which required labels it left out, rather than reading a green line as a full proof.
    expect(SCOPE_LINE).toBe("RTB-GATE-INVOCATION-SCOPE=");
    const scope = scopeFor({ fileFilters: [SCOPE_SUITE] });
    const summary = scopeSummary(scope);
    expect(summary).toMatchObject({
      kind: "scheduled-suites",
      fileFilters: [SCOPE_SUITE],
      nameFilter: null,
      nameFilterFlags: "",
      fullGateRequested: false,
    });
    expect(String(summary.why)).toContain("file filter");
    const verdict = evaluateScopedGateReport(reportOf({}, [SCOPE_SUITE]), REQUIRED, REPO, scope);
    expect(verdict.scope).toBe(scope);
    expect(verdict.verdicts.filter((entry) => !entry.enforced)).toHaveLength(4);
  });
});

// ---------------------------------------- this suite must not need another round's leftovers

describe("the committed control suite is self-provisioning, and pins that fact", () => {
  const source = readFileSync(new URL(import.meta.url), "utf8");

  it("reads its own source", () => {
    // The scan below is worthless if the path resolves to nothing; assert the bytes arrived.
    expect(source.length).toBeGreaterThan(2000);
    expect(source).toContain("gate-selftest-");
    // The whole file is scanned, so a case appended AFTER this guard block is covered too - the
    // property the fifth verifier measured as missing when the scan stopped at a marker.
    expect(source.lastIndexOf("gate-selftest-")).toBeGreaterThan(source.indexOf("FIXTURE_ROOT"));
  });

  it("names no directory or artifact that another round of this delivery left behind", () => {
    // This is the class of defect, not one instance of it: a committed test that consumes
    // verification scratch passes in the working tree it was written in and cannot run on a
    // fresh checkout. A previous revision of this very file did exactly that, pointing at a
    // sentinel another round had written and a capture another round had produced.
    //
    // The scan covers the WHOLE file. An earlier revision stopped at a marker placed before this
    // block, and the fifth verifier measured that a case appended after the marker escaped it.
    // The tokens below are assembled from fragments because a contiguous spelling would match
    // its own definition line; comment lines are excluded so the prose that names the rule (this
    // comment, and the docstring above the fixture) does not trip the guard it describes.
    const lines = source.split("\n").filter((line) => !/^\s*(\/\/|\/\*|\*)/.test(line));
    const forbidden = [
      new RegExp(["verify", "-round-"].join("")),
      new RegExp(["fix", "-round-"].join("")),
      new RegExp(["gate", "-capture-\\d"].join("")),
      new RegExp(["delivery", "-commits-\\d"].join("")),
      new RegExp(["candidate", "-\\d"].join("")),
      new RegExp(["round", "-\\d+-"].join("")),
    ];
    const offenders = lines
      .map((line, i) => ({ line, n: i + 1 }))
      .flatMap(({ line, n }) =>
        forbidden.filter((pattern) => pattern.test(line)).map(() => `line ${n}: ${line.trim()}`),
      );
    expect(offenders).toEqual([]);
  });

  it("provisions the only real file its enforcing arm needs", () => {
    // If the fixture ever stops being created here, the enforcing arm would again depend on
    // somebody else's artifact, and this assertion says so instead of passing quietly.
    // The parent directory is created with `recursive: true` because a fresh checkout has no
    // owned scratch tree yet: mkdtempSync alone fails with ENOENT there, which is exactly what
    // running this suite out of a `git archive` candidate exposed on the first attempt.
    expect(existsSync(FIXTURE_PARENT), "the suite must create its own parent directory").toBe(true);
    expect(existsSync(EXISTING_OWNED_REPORT)).toBe(true);
    expect(basename(FIXTURE_ROOT)).toMatch(/^gate-selftest-/);
    expect(readFileSync(EXISTING_OWNED_REPORT, "utf8")).toContain("written by this suite");
  });
});
