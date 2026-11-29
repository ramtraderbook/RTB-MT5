// Screenshots for the visual review, section by section, plus the catalogue table and the
// detail IS/period views. Live data (GET only). With RTB_FR_ASSETS set, page assets come from
// that directory (e.g. this worktree's frontend/report/final-results) under the live CSP;
// otherwise the page served by 5183 is captured as is.
// Usage: node review-shots.cjs <outDir>
const fs = require("fs"), path = require("path");
const { chromium } = require("C:/Users/Administrator/Desktop/RTB-MT5-final-results/frontend/node_modules/playwright");
const out = process.argv[2];
const BASELINE = process.env.RTB_FR_BASELINE || "C:/Users/Administrator/Desktop/RTB-MT5/.odd-baseline/before";
const targets = JSON.parse(fs.readFileSync(path.join(BASELINE, "targets.json"), "utf8"));
const ASSETS = process.env.RTB_FR_ASSETS ? path.resolve(process.env.RTB_FR_ASSETS) : null;
const TYPES = { ".html": "text/html", ".js": "text/javascript", ".mjs": "text/javascript", ".css": "text/css" };
async function route(context) {
  if (!ASSETS) return;
  await context.route("**/api/reports/final-results.html*", async (r) => r.fulfill({ response: await r.fetch(), body: fs.readFileSync(path.join(ASSETS, "index.html")) }));
  await context.route("**/api/reports/final-results/**", (r) => {
    const name = decodeURIComponent(new URL(r.request().url()).pathname.split("/api/reports/final-results/")[1]);
    const file = path.join(ASSETS, name);
    if (!file.startsWith(ASSETS + path.sep) || !fs.existsSync(file)) return r.fulfill({ status: 404, contentType: "text/plain", body: "asset not in the served directory" });
    r.fulfill({ status: 200, contentType: TYPES[path.extname(file)] || "application/octet-stream", body: fs.readFileSync(file) });
  });
}
const SECTIONS = [["resultado", "#resultado"], ["ejecuciones", "#ejecuciones"], ["como-opera", "#como-opera"], ["recorrido", "#recorrido"], ["evidencia", "#evidencia"]];
(async () => {
  fs.mkdirSync(out, { recursive: true });
  const b = await chromium.launch({ executablePath: process.env.RTB_FR_CHROMIUM || "C:/Users/Administrator/AppData/Local/ms-playwright/chromium_headless_shell-1254/chrome-headless-shell-win64/chrome-headless-shell.exe" });
  const list = [];
  const shoot = async (p, sel, name) => {
    const loc = p.locator(sel).first();
    if (!(await loc.count())) { list.push(`${name}: MISSING ${sel}`); return; }
    const h = await loc.evaluate((e) => e.getBoundingClientRect().height);
    // Very tall sections are split into page-sized slices so each image stays readable.
    if (h <= 2400) { await loc.screenshot({ path: path.join(out, `${name}.png`) }); list.push(`${name}.png`); return; }
    const top = await loc.evaluate((e) => e.getBoundingClientRect().top + scrollY);
    const width = await p.evaluate(() => document.documentElement.clientWidth);
    for (let y = 0, i = 1; y < h; y += 2000, i++) {
      await p.screenshot({ path: path.join(out, `${name}-part${i}.png`), fullPage: true, clip: { x: 0, y: top + y, width, height: Math.min(2000, h - y) } });
      list.push(`${name}-part${i}.png`);
    }
  };
  for (const theme of ["dark", "light"]) for (const width of [1440, 390]) {
    const c = await b.newContext({ viewport: { width, height: 900 } });
    await route(c);
    await c.addInitScript((t) => localStorage.setItem("rtb-final-results-theme", t), theme);
    const p = await c.newPage();
    const tag = `${theme}-${width}`;
    await p.goto(targets.catalogue); await p.waitForLoadState("networkidle"); await p.waitForTimeout(700);
    await p.screenshot({ path: path.join(out, `catalogue-cards-top-${tag}.png`) }); list.push(`catalogue-cards-top-${tag}.png`);
    await shoot(p, "#cards", `catalogue-cards-${tag}`);
    await p.click('[data-catalogue-view="table"]'); await p.waitForTimeout(300);
    await shoot(p, "#catalogue-table", `catalogue-table-${tag}`);
    await p.click('[data-catalogue-view="cards"]');
    for (const name of ["approved", "rejected"]) {
      await p.goto(targets[name]); await p.waitForLoadState("networkidle"); await p.waitForTimeout(900);
      await p.screenshot({ path: path.join(out, `${name}-top-${tag}.png`) }); list.push(`${name}-top-${tag}.png`);
      for (const [s, sel] of SECTIONS) await shoot(p, sel, `${name}-${s}-${tag}`);
      for (const view of ["is", "combined"]) { await p.click(`[data-view="${view}"]`); await p.waitForTimeout(600); await shoot(p, "#resultado", `${name}-resultado-${view}-${tag}`); }
    }
    await c.close();
  }
  await b.close();
  fs.writeFileSync(path.join(out, "index.txt"), list.join("\n"));
  console.log(list.length, "images");
})().catch((e) => { console.error(e); process.exit(1); });
