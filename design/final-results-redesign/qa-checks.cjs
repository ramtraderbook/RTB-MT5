// Read-only QA checks on the routed page (this worktree's assets, live data):
// clipped content (wider than its box without a scrollable ancestor), keyboard focus
// on the view selector, theme persistence, and axe violations when axe-core is installed.
// Usage: node qa-checks.cjs <outFile>
const path = require("path");
const fs = require("fs");
const root = path.resolve(__dirname, "..", "..");
const pageDir = path.join(root, "frontend", "report", "final-results");
const nm = path.join(root, "frontend", "node_modules");
const { chromium } = require(path.join(nm, "playwright"));
// Machine-specific defaults, overridable: RTB_FR_CHROMIUM (browser executable) and
// RTB_FR_BASELINE (directory holding the baseline targets.json and semantic.json).
const EXE = process.env.RTB_FR_CHROMIUM || "C:/Users/Administrator/AppData/Local/ms-playwright/chromium_headless_shell-1254/chrome-headless-shell-win64/chrome-headless-shell.exe";
const BASELINE = process.env.RTB_FR_BASELINE || "C:/Users/Administrator/Desktop/RTB-MT5/.odd-baseline/before";
const TYPES = { ".html": "text/html", ".js": "text/javascript", ".mjs": "text/javascript", ".css": "text/css" };
const targets = JSON.parse(fs.readFileSync(path.join(BASELINE, "targets.json"), "utf8"));
let axeSource = null;
try { axeSource = fs.readFileSync(require.resolve("axe-core/axe.min.js", { paths: [nm] }), "utf8"); } catch { /* axe not installed */ }

async function route(context) {
  // Live headers (CSP included) with this checkout's body.
  await context.route("**/api/reports/final-results.html*", async (r) => r.fulfill({ response: await r.fetch(), body: fs.readFileSync(path.join(pageDir, "index.html")) }));
  await context.route("**/api/reports/final-results/**", (r) => {
    const name = decodeURIComponent(new URL(r.request().url()).pathname.split("/api/reports/final-results/")[1]);
    const file = path.join(pageDir, name);
    if (!file.startsWith(pageDir + path.sep) || !fs.existsSync(file)) return r.fulfill({ status: 404, contentType: "text/plain", body: "asset not in the served directory" });
    r.fulfill({ status: 200, contentType: TYPES[path.extname(file)] || "application/octet-stream", body: fs.readFileSync(file) });
  });
}

const clipped = () => {
  const out = [];
  const scrollable = (el) => { for (let n = el; n && n !== document.body; n = n.parentElement) { const o = getComputedStyle(n).overflowX; if (o === "auto" || o === "scroll") return true; } return false; };
  for (const el of document.querySelectorAll("main *")) {
    if (el.closest("details:not([open])")) continue;
    const s = getComputedStyle(el);
    if (s.display === "none" || s.visibility === "hidden") continue;
    if (el.scrollWidth > el.clientWidth + 1 && el.clientWidth > 0 && (s.overflowX === "hidden" || s.overflowX === "clip") && !scrollable(el.parentElement)) {
      out.push(`${el.tagName.toLowerCase()}.${[...el.classList].join(".")} ${el.scrollWidth}>${el.clientWidth}`);
    }
  }
  return [...new Set(out)].slice(0, 20);
};

(async () => {
  const browser = await chromium.launch({ executablePath: EXE });
  const report = { axeAvailable: Boolean(axeSource), pages: {} };
  for (const [name, url] of Object.entries(targets)) {
    for (const width of [320, 390, 1440]) {
      for (const theme of ["dark", "light"]) {
        const c = await browser.newContext({ viewport: { width, height: 900 } });
        await route(c);
        await c.addInitScript((t) => localStorage.setItem("rtb-final-results-theme", t), theme);
        const p = await c.newPage();
        await p.goto(url); await p.waitForLoadState("networkidle").catch(() => {}); await p.waitForTimeout(700);
        const key = `${name}@${width}-${theme}`;
        const entry = { clipped: await p.evaluate(clipped), theme: await p.evaluate(() => document.documentElement.dataset.theme) };
        if (axeSource && width === 1440) {
          // Evaluated through DevTools rather than an inline <script>, which the page CSP forbids;
          // every pass therefore keeps running under the live policy.
          await p.evaluate(axeSource);
          entry.axe = await p.evaluate(async () => (await axe.run(document, { resultTypes: ["violations"] })).violations.map((v) => `${v.id}(${v.impact}) x${v.nodes.length}`));
        }
        if (name !== "catalogue" && width === 1440 && theme === "dark") {
          const btn = p.locator('[data-view="is"]'); await btn.focus(); await p.keyboard.press("Enter"); await p.waitForTimeout(400);
          entry.keyboardSelector = await p.evaluate(() => document.querySelector('[data-view="is"]').getAttribute("aria-pressed"));
          entry.focusVisible = await p.evaluate(() => getComputedStyle(document.activeElement, ":focus-visible").outlineStyle);
          await p.reload(); await p.waitForTimeout(500);
          entry.themeAfterReload = await p.evaluate(() => document.documentElement.dataset.theme);
        }
        report.pages[key] = entry;
        await c.close();
      }
    }
  }
  await browser.close();
  fs.writeFileSync(process.argv[2], JSON.stringify(report, null, 2));
  const summary = Object.fromEntries(Object.entries(report.pages).map(([k, v]) => [k, { clipped: v.clipped.length, axe: v.axe, kb: v.keyboardSelector, theme: v.themeAfterReload }]));
  console.log(JSON.stringify({ axeAvailable: report.axeAvailable, summary }, null, 1));
})().catch((e) => { console.error(e); process.exit(1); });
