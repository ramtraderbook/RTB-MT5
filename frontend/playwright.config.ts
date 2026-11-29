import { defineConfig, devices } from "@playwright/test";

const vitePort = process.env.PLAYWRIGHT_VITE_PORT ?? "5183";
const baseURL = `http://127.0.0.1:${vitePort}`;
// The F3 controlled fixture suite runs against an ALREADY-STARTED owned preview, so no
// dev server is spawned and no `/api` proxy (vite forwards it to 8010) is ever used. When
// this is unset the config behaves exactly as before: vite on `PLAYWRIGHT_VITE_PORT`.
const ownedBaseURL = process.env.RTB_F3_BASE_URL?.trim();

export default defineConfig({
  testDir: "./e2e",
  // The final-results report suites need their own preview or isolated API; see report/README.md.
  testIgnore: ownedBaseURL ? undefined : "final-results-report.spec.ts",
  outputDir: process.env.PLAYWRIGHT_OUTPUT_DIR ?? "test-results",
  fullyParallel: false,
  use: { baseURL: ownedBaseURL || baseURL, trace: "retain-on-failure" },
  webServer: ownedBaseURL
    ? undefined
    : { command: `npm run dev -- --host 127.0.0.1 --port ${vitePort}`, url: baseURL, reuseExistingServer: false },
  projects: [{ name: "chromium", use: { ...devices["Desktop Chrome"] } }],
});
