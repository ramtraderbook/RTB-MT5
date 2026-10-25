import { readFileSync } from "node:fs";
import { JSDOM } from "jsdom";
import { describe, expect, it } from "vitest";

const root = `${process.cwd()}/report/final-results`;
const html = readFileSync(`${root}/index.html`, "utf8");
const script = readFileSync(`${root}/theme.js`, "utf8");

// Runs the real bootstrap against a page head with a given OS preference and stored choice.
function boot({ prefersLight, stored = null }) {
  const dom = new JSDOM(html.replace(/<script[^>]*theme\.js[^>]*><\/script>/, ""), { runScripts: "outside-only", url: "http://127.0.0.1/reports/final-results.html" });
  dom.window.matchMedia = (query) => ({ matches: query === "(prefers-color-scheme: light)" ? prefersLight : !prefersLight, media: query });
  if (stored) dom.window.localStorage.setItem("rtb-final-results-theme", stored);
  dom.window.eval(script);
  return dom.window;
}
const themeColors = (window) => [...window.document.querySelectorAll('meta[name="theme-color"]')].map((meta) => meta.getAttribute("content"));

describe("final results theme bootstrap", () => {
  it("follows prefers-color-scheme on a first visit", () => {
    expect(boot({ prefersLight: true }).document.documentElement.dataset.theme).toBe("light");
    expect(boot({ prefersLight: false }).document.documentElement.dataset.theme).toBe("dark");
  });
  it("keeps an explicitly stored choice over the OS preference", () => {
    expect(boot({ prefersLight: true, stored: "dark" }).document.documentElement.dataset.theme).toBe("dark");
    expect(boot({ prefersLight: false, stored: "light" }).document.documentElement.dataset.theme).toBe("light");
  });
  it("declares a theme-color per color scheme matching the header surface", () => {
    expect(html).toContain('<meta name="theme-color" content="#ffffff" media="(prefers-color-scheme: light)">');
    expect(html).toContain('<meta name="theme-color" content="#142131" media="(prefers-color-scheme: dark)">');
  });
  it("aligns the browser chrome with the applied theme, including a later change", async () => {
    const window = boot({ prefersLight: true, stored: "dark" });
    // The selector binds on DOMContentLoaded, which jsdom dispatches asynchronously.
    if (window.document.readyState === "loading") await new Promise((resolve) => window.document.addEventListener("DOMContentLoaded", resolve, { once: true }));
    expect(themeColors(window)).toEqual(["#142131", "#142131"]);
    const control = window.document.getElementById("theme-toggle");
    control.value = "light";
    control.dispatchEvent(new window.Event("change"));
    expect(themeColors(window)).toEqual(["#ffffff", "#ffffff"]);
    expect(window.localStorage.getItem("rtb-final-results-theme")).toBe("light");
  });
});
