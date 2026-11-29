// Read-only capture of final-results.html from THIS checkout's frontend files.
// Data requests go to the live API (GET only); page assets are served from
// frontend/report/final-results/ of this worktree, so the running servers of
// another checkout never need to be restarted.
// Usage: node capture-routed.cjs <outDir> [catalogue|all]
const path = require("path");
const fs = require("fs");
const root = path.resolve(__dirname, "..", "..");
const pageDir = path.join(root, "frontend", "report", "final-results");
const { chromium } = require(path.join(root, "frontend", "node_modules", "playwright"));
// Machine-specific defaults, overridable: RTB_FR_CHROMIUM (browser executable) and
// RTB_FR_BASELINE (directory holding the baseline targets.json and semantic.json).
const EXE = process.env.RTB_FR_CHROMIUM || "C:/Users/Administrator/AppData/Local/ms-playwright/chromium_headless_shell-1254/chrome-headless-shell-win64/chrome-headless-shell.exe";
const BASELINE = process.env.RTB_FR_BASELINE || "C:/Users/Administrator/Desktop/RTB-MT5/.odd-baseline/before";
const BASE = "http://localhost:5183/api/reports/final-results.html";
const WIDTHS = [320, 390, 768, 1024, 1440, 1920];
const SHOT_WIDTHS = [390, 1440];
const TYPES = { ".html": "text/html", ".js": "text/javascript", ".mjs": "text/javascript", ".css": "text/css" };
const [outDir, mode = "all"] = process.argv.slice(2);
const targetsFile = path.join(BASELINE, "targets.json");

async function routeAssets(context, served) {
  // Keep the live response's headers (including its Content-Security-Policy) and swap only
  // the body, so captures run under the same policy as the served page.
  await context.route("**/api/reports/final-results.html*", async (route) => {
    served.add("final-results.html");
    const live = await route.fetch();
    if (!live.headers()["content-security-policy"]) served.add("WARNING: live response carries no CSP header");
    await route.fulfill({ response: live, body: fs.readFileSync(path.join(pageDir, "index.html")) });
  });
  await context.route("**/api/reports/final-results/**", (route) => {
    const name = decodeURIComponent(new URL(route.request().url()).pathname.split("/api/reports/final-results/")[1]);
    const file = path.join(pageDir, name);
    if (!file.startsWith(pageDir + path.sep) || !fs.existsSync(file)) return route.fulfill({ status: 404, contentType: "text/plain", body: "asset not in the served directory" });
    served.add(name);
    route.fulfill({ status: 200, contentType: TYPES[path.extname(file)] || "application/octet-stream", body: fs.readFileSync(file) });
  });
}

async function settle(page) {
  await page.waitForLoadState("networkidle").catch(() => {});
  await page.waitForTimeout(800);
}

async function semantic(page) {
  return page.evaluate(() => ({
    text: document.querySelector("main")?.innerText ?? document.body.innerText,
    hrefs: [...document.querySelectorAll("a[href]")].map((a) => a.getAttribute("href")),
    ids: [...document.querySelectorAll("[id]")].map((e) => e.id),
    pressed: [...document.querySelectorAll("[aria-pressed]")].map((e) => e.dataset.catalogueView ? `catalogue:${e.dataset.catalogueView}:${e.getAttribute("aria-pressed")}` : `${e.dataset.view}:${e.getAttribute("aria-pressed")}`),
    overflowX: document.documentElement.scrollWidth - document.documentElement.clientWidth,
  }));
}

(async () => {
  fs.mkdirSync(outDir, { recursive: true });
  const all = JSON.parse(fs.readFileSync(targetsFile, "utf8"));
  const targets = mode === "catalogue" ? { catalogue: all.catalogue } : all;
  const browser = await chromium.launch({ executablePath: EXE });
  const errors = [];
  const served = new Set();
  const snapshot = {};
  for (const theme of ["dark", "light"]) {
    for (const width of WIDTHS) {
      const c = await browser.newContext({ viewport: { width, height: 900 } });
      await routeAssets(c, served);
      await c.addInitScript((t) => localStorage.setItem("rtb-final-results-theme", t), theme);
      const p = await c.newPage();
      p.on("console", (m) => { if (m.type() === "error") errors.push(`${p.url()} ${m.text()}`); });
      p.on("request", (r) => {
        const u = new URL(r.url());
        if (!["localhost", "127.0.0.1"].includes(u.hostname)) errors.push(`EXTERNAL ${r.url()}`);
        if (r.method() !== "GET") errors.push(`NON-GET ${r.method()} ${r.url()}`);
      });
      for (const [name, url] of Object.entries(targets)) {
        await p.goto(url); await settle(p);
        const views = name === "catalogue" ? [null] : ["oos", "is", "combined"];
        for (const view of views) {
          if (view) { const b = p.locator(`[data-view="${view}"]`); if (await b.count()) { await b.first().click(); await p.waitForTimeout(600); } }
          const key = `${name}${view ? "-" + view : ""}`;
          const sem = await semantic(p);
          if (theme === "dark") snapshot[`${key}@${width}`] = width === 1440 ? sem : { overflowX: sem.overflowX };
          else if (sem.overflowX > 0) snapshot[`${key}@${width}-light`] = { overflowX: sem.overflowX };
          if (SHOT_WIDTHS.includes(width)) await p.screenshot({ path: path.join(outDir, `${key}-${theme}-${width}.png`), fullPage: true });
        }
      }
      await c.close();
    }
  }
  await browser.close();
  fs.writeFileSync(path.join(outDir, "semantic.json"), JSON.stringify(snapshot, null, 2));
  fs.writeFileSync(path.join(outDir, "errors.json"), JSON.stringify(errors, null, 2));
  console.log(JSON.stringify({ served: [...served].sort(), errors: errors.length,
    overflow: Object.fromEntries(Object.entries(snapshot).filter(([, v]) => v.overflowX > 0).map(([k, v]) => [k, v.overflowX])) }));
})().catch((e) => { console.error(e); process.exit(1); });
