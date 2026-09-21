import { defineConfig, devices } from "@playwright/test";

const vitePort = process.env.PLAYWRIGHT_VITE_PORT ?? "5183";
const baseURL = `http://127.0.0.1:${vitePort}`;

export default defineConfig({
  testDir: "./e2e",
  outputDir: process.env.PLAYWRIGHT_OUTPUT_DIR ?? "test-results",
  fullyParallel: false,
  use: { baseURL, trace: "retain-on-failure" },
  webServer: { command: `npm run dev -- --host 127.0.0.1 --port ${vitePort}`, url: baseURL, reuseExistingServer: false },
  projects: [{ name: "chromium", use: { ...devices["Desktop Chrome"] } }],
});
