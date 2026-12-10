/// <reference types="vitest/config" />
import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

import {
  GATE_REPORT_PATH,
  GATE_REPORT_PREEXISTED,
  GATE_VITE_CACHE_DIR,
  reportPreExistenceRefusal,
} from "./test/u4b-proof-global-setup.ts";

// THE REFUSAL THAT ACTUALLY STOPS THE REPORTER, and it has to live here.
//
// A caller-declared report path that already holds a file must be refused before the JSON
// reporter can truncate it. Refusing only in the vitest global setup does NOT achieve that:
// vitest still finishes the run when globalSetup throws, and its reporter rewrites
// `outputFile` on the way out — measured, the declared 30,087 B report came back as 483 B of
// empty report. Throwing during config evaluation is earlier than the reporter exists, so
// nothing can write. `setup()` refuses by the same function as well; see the module.
//
// `GATE_REPORT_PATH` IS `null` UNLESS THIS INVOCATION IS THE GATE, and that is the whole
// narrowing. The module resolves the mode table first and only then reserves a destination, so
// a caller who left `RTB_U4B_GATE_REPORT` or `RTB_U4B_GATE_DIR` in the environment for an
// earlier run does not refuse a later invocation that is not the gate: `vite build`, the dev
// server (neither of which produces gate output) and an explicit-capture run outside gate mode
// all get `null` here. They also get NO JSON reporter below, which is what makes the narrowing
// safe instead of a way to reopen the overwrite defect this refusal closed — an `outputFile`
// that is never configured can never truncate the caller's file.
const reportRefusal = GATE_REPORT_PATH === null
  ? null
  : reportPreExistenceRefusal(GATE_REPORT_PATH, GATE_REPORT_PREEXISTED);
if (reportRefusal !== null) {
  throw new Error(reportRefusal);
}

// Vitest resolves its own cache as `<root>/<vite cacheDir>/vitest/<project-hash>/` and writes
// `results.json` plus its transform cache there, so wherever `TEMP`/`TMP`/`TMPDIR` point, a run
// that leaves `cacheDir` alone still writes under `frontend/node_modules/.vite/`. When — and
// only when — this invocation reserves the gate's destinations AND the caller redirected the
// gate with `RTB_U4B_GATE_DIR`, that cache follows the gate into `<gate dir>/vite-cache`, and a
// redirected gate run then leaves `node_modules/.vite` untouched. A bare `npm test` gets `null`
// here and keeps vite's default and its warm deps cache on purpose: the redirect exists to
// confine a run whose caller asked for confinement, not to change the ordinary path. An
// invocation that is not the gate also gets `null`, because a non-gate run must not write into
// a gate directory either — both halves come from the module's ONE resolution.
//
// NOTHING HERE MOVES THE TYPESCRIPT BUILD INFO. `frontend/node_modules/.tmp/tsconfig.app.tsbuildinfo`
// and `tsconfig.node.tsbuildinfo` are named by `tsBuildInfoFile` in the committed
// `tsconfig.app.json` / `tsconfig.node.json`, so a `tsc -b` run writes there in either mode and
// `RTB_U4B_GATE_DIR` does not govern it. That limitation is stated in
// `backend/tests/fixtures/reopen_proof/README.md` rather than papered over.

// https://vite.dev/config/
export default defineConfig({
  // `undefined` when no redirect was declared, and vite falls back to its own default for a
  // falsy `cacheDir` (`frontend/node_modules/.vite`).
  cacheDir: GATE_VITE_CACHE_DIR ?? undefined,
  // Restrict dependency pre-bundling scan to the React SPA entrypoint.
  // `frontend/report/final-results/index.html` is served directly by FastAPI under `/reports/`,
  // so its relative `final-results/page.js` script path is not resolvable from Vite's root.
  optimizeDeps: {
    entries: ["index.html"],
  },
  plugins: [react()],
  server: {
    // 5183, NOT vite's 5173 default, and pinned for the same reason the
    // backend sits on 8010 rather than 8000: this operator's machine
    // runs more than one checkout, and RTB-Flow-v1.0's own dev server
    // already holds 5173. Left on the default, vite silently
    // auto-increments to whatever is free, so "our" port was whatever
    // happened to be spare at the time — and a script that reports a URL,
    // or an operator with a bookmark, was reading a number nobody chose.
    //
    // `strictPort` makes a collision FAIL instead of moving, which is the
    // same discipline `rtb.api` applies to 8010: a port that quietly
    // relocates is worse than one that refuses, because everything
    // pointing at it keeps pointing at the old number.
    port: 5183,
    strictPort: true,
    proxy: {
      // Backend routers (`rtb.api`) are mounted UNPREFIXED (`/campaigns`,
      // not `/api/campaigns`) — the rewrite below is load-bearing, not
      // cosmetic. `changeOrigin` stays `false` so the forwarded `Host`
      // header remains loopback-compliant for the backend's
      // `TrustedHostMiddleware` (no CORS exists server-side either way).
      //
      // The target tracks `rtb.api.__main__.DEFAULT_PORT`, which is 8010
      // and not 8000 because 8000 belongs permanently to a different
      // repository on this operator's machine. If that default moves
      // again this must move with it: this proxy is the ONLY way the
      // shell reaches the backend, so a mismatch silently sends every
      // request to whatever else is listening.
      "/api": {
        target: "http://127.0.0.1:8010",
        changeOrigin: false,
        rewrite: (path) => path.replace(/^\/api/, ""),
      },
    },
  },
  test: {
    exclude: ["e2e/**", "node_modules/**", "dist/**", "test-results/**"],
    maxWorkers: 1,
    environment: "jsdom",
    setupFiles: "./src/test/setup.ts",
    globals: true,
    // THE GATE PROVISIONS THE PROOF BEFORE ANY SUITE STARTS. Seven labels read one of the
    // three heavy sections the committed core deliberately omits, so on this path they must
    // RUN rather than skip; `test/u4b-proof-global-setup.ts` produces or reuses one complete
    // after-reopen capture through the committed producer step and refuses (exit non-zero,
    // naming them) if any of them skipped or never ran. See that module for the two override
    // variables that take a run out of gate mode (the documented offline core, and the
    // explicit capture the tier-2 runner passes to its per-suite reporters).
    globalSetup: ["./test/u4b-proof-global-setup.ts"],
    // The guard reads this file, so the machine-readable report is the gate's own evidence
    // rather than something a run may or may not have asked for. `outputFile` is
    // INVOCATION-SCOPED and comes from the shared setup module — the same module, loaded in
    // this same process, that names the report before any suite starts — so the file written
    // here is exactly the file the teardown reads. `npm test` still prints its usual reporter
    // output, and the gate prints `RTB-GATE-REPORT=<path>` for its own record.
    //
    // The directory holding it is redirectable with `RTB_U4B_GATE_DIR` (default
    // `.rtb-oos-visual-check/delivery-commits-01/gate-capture-01/`), so a caller who must
    // confine the gate's outputs can; that redirect ALSO moves this run's vite/vitest cache
    // through the `cacheDir` above. A caller-declared `RTB_U4B_GATE_REPORT` that already holds a
    // file is refused by the check at the top of this file, before this reporter can truncate it
    // — the setup module refuses by the same rule as well, but on its own it was measured to be
    // too late.
    //
    // AND THE REPORTER IS NOT CONFIGURED AT ALL UNLESS THIS INVOCATION IS THE GATE
    // (`GATE_REPORT_PATH === null`). `["default"]` in that case is the whole narrowing: a run
    // that enforces nothing has no report to write, so it cannot overwrite a caller's file, and
    // its suites still report normally to the terminal.
    //
    // See `test/u4b-proof-global-setup.ts` for both variables and for the full list of what is
    // confined and what is not.
    reporters: GATE_REPORT_PATH === null
      ? ["default"]
      : ["default", ["json", { outputFile: GATE_REPORT_PATH }]],
  },
});
