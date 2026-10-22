import { expect, test } from "@playwright/test";
import AxeBuilder from "@axe-core/playwright";
import { strategyLibraryResponse } from "../src/test/fixtures";

const identity = "20261022-eurusd-h1-" + "breakout".repeat(24);
const versionId = "release/" + "immutable".repeat(14);
const originKey = "0123456789abcdef".repeat(4);
const description = "Full strategy description retained for human inspection. ".repeat(6);
const primary = strategyLibraryResponse({ library_strategy_id: identity, name: "Systematic".repeat(18), description });
primary.versions[0] = { ...primary.versions[0], library_strategy_id: identity, version_id: versionId };
primary.pending_registrations = [{
  pending_id: "pending-1", library_strategy_id: identity, design_id: "design-1",
  campaign_id: "campaign-1", candidate_id: "candidate-1", provenance_sha256: "c".repeat(64),
  authored_source_sha256: "a".repeat(64), missing_metadata: ["name", "supported_inputs"],
  reason: "Human publication metadata is incomplete.", created_at_utc: "2026-09-23T00:00:00Z",
  resolved_version_id: null,
}];
const external = { ...primary, origin_key: originKey, name: "External catalogue fixture",
  versions: [{ ...primary.versions[0], eligible_for_compatibility_execution: false }] };

for (const width of [320, 390, 768, 1440]) {
  test(`catalogue retains evidence without overflow at ${width}px`, async ({ page }) => {
    await page.setViewportSize({ width, height: 900 });
    // Anchor to the origin: Vite also serves source modules under /src/api/.
    await page.route(new RegExp("^http://[^/]+/api/"), async (route) => {
      const path = new URL(route.request().url()).pathname;
      if (path === "/api/results-source") return route.fulfill({ status: 404, json: {} });
      if (path === "/api/strategy-library") return route.fulfill({ json: {
        strategies: [primary, external], partial: true,
        unavailable_origins: [{ origin_key: "f".repeat(64), reason: "origin_unreadable" }],
      } });
      return route.fulfill({ status: 404, json: {} });
    });
    await page.goto("/strategies");
    await expect(page.getByRole("heading", { name: "Strategy library", exact: true })).toBeVisible();
    await expect(page.getByRole("status")).toContainText("This list may be incomplete.");
    await expect(page.locator(".strategy-library")).toContainText(description.trim());
    const links = page.getByRole("link", { name: `Version ${versionId}`, exact: true });
    await expect(links.nth(0)).toHaveAttribute("href", `/strategies/${identity}/versions/${encodeURIComponent(versionId)}`);
    await expect(links.nth(1)).toHaveAttribute("href", `/strategies/${identity}/versions/${encodeURIComponent(versionId)}?origin_key=${originKey}`);
    await expect(page.getByRole("link", { name: "candidate-1", exact: true })).toHaveCount(1);
    await expect(page.getByRole("link", { name: "campaign-1", exact: true })).toHaveCount(1);
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
    await expect(page.locator(".strategy-library")).toContainText("not technically qualified for compatibility execution");
    const disclosures = page.locator(".strategy-library summary");
    await expect(disclosures).toHaveCount(2);
    for (const summary of await disclosures.all()) {
      await summary.focus();
      await page.keyboard.press("Enter");
      await expect(summary.locator("..")).toHaveAttribute("open", "");
    }
    await expect(page.locator(".strategy-library")).toContainText("a".repeat(64));
    await expect(page.locator(".strategy-library")).toContainText(identity);
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
    expect((await new AxeBuilder({ page }).include(".strategy-library").analyze()).violations).toEqual([]);
    await page.screenshot({ path: test.info().outputPath(`catalogue-${width}.png`), fullPage: true });
  });
}
