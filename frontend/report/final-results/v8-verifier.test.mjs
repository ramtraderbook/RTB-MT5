import { readFileSync } from "node:fs";
import { afterEach, expect, it, vi } from "vitest";

const shell = readFileSync(
  process.cwd() + "/report/final-results/index.html", "utf8",
);
afterEach(() => {
  vi.unstubAllGlobals();
  document.body.replaceChildren();
});

// S49: identical rules do not make two stored verdicts one authority.
it.each([
  ["approved", "pending", "Aprobada para demo", "Veredicto no documentado"],
  [undefined, "rejected", "Veredicto no documentado", "Rechazada para demo"],
  [null, "approved", "Veredicto no documentado", "Aprobada para demo"],
])("keeps header %s separate from recorded verdict %s",
  async (header, recorded, badge, row) => {
    vi.resetModules();
    document.documentElement.innerHTML =
      shell.replace(/<!doctype html>/i, "");
    history.replaceState(
      {}, "", "/reports/final-results.html?source=operational&candidate=v8",
    );
    const payload = {
      identity: {
        symbol: "EURUSD", timeframe: "H1", strategy_id: "v8-fixture",
      },
      source: { id: "operational", label: "Operational database" },
      verdict: header,
      recorded_summary: { verdict: recorded, metrics: {} },
      journey: [], limitations: [],
      final_oos: null, selected_is: null, exploratory_is: null,
    };
    vi.stubGlobal("fetch", vi.fn(async () => ({
      ok: true, json: async () => payload,
    })));
    await import("./page.js");
    await vi.waitFor(() =>
      expect(document.querySelector(".recorded-summary")).not.toBeNull());
    expect(document.querySelector(".detail-head .badge").textContent)
      .toBe(badge);
    expect(document.querySelector(".recorded-summary dd").textContent)
      .toBe(row);
  });
