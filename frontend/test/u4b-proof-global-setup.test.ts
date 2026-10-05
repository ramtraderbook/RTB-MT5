import { describe, expect, it } from "vitest";
import { readFileSync } from "node:fs";
import { join, resolve } from "node:path";

import {
  CORE_ENV,
  DEFAULT_GATE_DIR,
  GATE_DIR_ENV,
  GATE_MODE_ENV,
  OWNED_ROOT,
  PROOF_ENV,
  controlPlanForEnv,
  evaluateGateReport,
  gateViteCacheDir,
  isInside,
  planForEnv,
  reportPreExistenceRefusal,
  resolveGateDir,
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
