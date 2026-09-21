import { defineConfig, devices } from "@playwright/test";

function requiredEnvironment(name: "RTB_FINAL_RESULTS_BASE_URL" | "RTB_FINAL_RESULTS_EVIDENCE_DIR"): string {
  const value = process.env[name]?.trim();
  if (!value) throw new Error(`${name} is required: start the isolated API independently, then provide its base URL and an external evidence directory.`);
  return value;
}

const baseURL = requiredEnvironment("RTB_FINAL_RESULTS_BASE_URL");
const outputDir = requiredEnvironment("RTB_FINAL_RESULTS_EVIDENCE_DIR");

export default defineConfig({
  testDir: "./e2e",
  testMatch: "final-results-report.spec.ts",
  fullyParallel: false,
  outputDir,
  use: {
    baseURL,
    trace: "retain-on-failure",
  },
  projects: [{ name: "chromium", use: { ...devices["Desktop Chrome"] } }],
});
