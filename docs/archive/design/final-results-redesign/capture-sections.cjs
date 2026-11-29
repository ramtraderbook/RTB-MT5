// Section-by-section screenshots of final-results.html, served from ANY asset directory
// (e.g. an export of the pre-redesign commit, or this checkout) with the live response's
// headers (real CSP) and read-only live data. Same targets, viewports and themes every run,
// so two runs make a fair before/after pair.
// Usage: node capture-sections.cjs <assetDir> <outDir>
const path = require("path");
const fs = require("fs");
const root = path.resolve(__dirname, "..", "..");
const { chromium } = require(path.join(root, "frontend", "node_modules", "playwright"));
// Machine-specific defaults, overridable: RTB_FR_CHROMIUM (browser executable) and
// RTB_FR_BASELINE (directory holding the baseline targets.json and semantic.json).
const EXE = process.env.RTB_FR_CHROMIUM || "C:/Users/Administrator/AppData/Local/ms-playwright/chromium_headless_shell-1254/chrome-headless-shell-win64/chrome-headless-shell.exe";
const BASELINE = process.env.RTB_FR_BASELINE || "C:/Users/Administrator/Desktop/RTB-MT5/.odd-baseline/before";
const TYPES = { ".html": "text/html", ".js": "text/javascript", ".mjs": "text/javascript", ".css": "text/css" };
const [assetDir, outDir] = process.argv.slice(2).map((p) => path.resolve(p));
const targets = JSON.parse(fs.readFileSync(path.join(BASELINE, "targets.json"), "utf8"));

// Each section is located by a stable anchor or heading text present before and after.
const SECTIONS = {
  catalogue: [["catalogue-top", "main", { top: true }]],
  detail: [
    ["header", ".detail-head", { through: "#resultado" }],
    ["summary-and-chart", "#resultado", {}],
    ["executions", "#ejecuciones", {}],
    ["optimization", "#recorrido", { heading: /Optimizaci/ }],
    ["sensitivity", "#recorrido", { heading: /Sensibilidad/ }],
    ["walk-forward", "#recorrido", { heading: /Walk-forward/ }],
    ["monte-carlo", "#recorrido", { heading: /Monte Carlo/ }],
    ["strategy", "#como-opera", {}],
    ["evidence", "#evidencia", {}],
  ],
};

async function route(context) {
  await context.route("**/api/reports/final-results.html*", async (r) => r.fulfill({ response: await r.fetch(), body: fs.readFileSync(path.join(assetDir, "index.html")) }));
  await context.route("**/api/reports/final-results/**", (r) => {
    const name = decodeURIComponent(new URL(r.request().url()).pathname.split("/api/reports/final-results/")[1]);
    const file = path.join(assetDir, name);
    if (!file.startsWith(assetDir + path.sep) || !fs.existsSync(file)) return r.fulfill({ status: 404, contentType: "text/plain", body: "asset not in the served directory" });
    r.fulfill({ status: 200, contentType: TYPES[path.extname(file)] || "application/octet-stream", body: fs.readFileSync(file) });
  });
}

// Returns the page-coordinate box of a section: the element itself, or, for a journey
// stage, the block from that stage's heading to the next stage heading.
async function box(page, selector, opts) {
  return page.evaluate(({ selector, opts }) => {
    const el = document.querySelector(selector);
    if (!el) return null;
    const abs = (r) => ({ x: 0, y: r.top + scrollY, width: document.documentElement.clientWidth, height: r.height });
    if (opts.top) return { x: 0, y: 0, width: document.documentElement.clientWidth, height: Math.min(1400, document.documentElement.scrollHeight) };
    if (opts.through) {
      const end = document.querySelector(opts.through);
      const top = el.getBoundingClientRect().top;
      return end ? abs({ top, height: Math.max(80, end.getBoundingClientRect().top - top) }) : abs(el.getBoundingClientRect());
    }
    if (opts.heading) {
      const re = new RegExp(opts.heading.source);
      const heads = [...el.querySelectorAll("h2, h3")].filter((h) => h.offsetParent);
      const start = heads.find((h) => re.test(h.textContent));
      if (!start) return null;
      // Prefer the whole journey entry that holds the stage heading; fall back to the span
      // from this heading to the next one of the same level.
      const entry = start.closest(".journey-entry");
      if (entry) { entry.setAttribute("data-capture", "1"); return { element: true }; }
      const next = heads.find((h) => h !== start && h.compareDocumentPosition(start) & Node.DOCUMENT_POSITION_PRECEDING && h.tagName === start.tagName);
      const top = start.getBoundingClientRect().top - 12;
      const bottom = next ? next.getBoundingClientRect().top - 12 : el.getBoundingClientRect().bottom;
      return abs({ top, height: Math.min(2600, Math.max(80, bottom - top)) });
    }
    const r = el.getBoundingClientRect();
    return abs({ top: r.top, height: Math.min(2600, r.height) });
  }, { selector, opts: { ...opts, heading: opts.heading ? { source: opts.heading.source } : undefined } });
}

(async () => {
  fs.mkdirSync(outDir, { recursive: true });
  const browser = await chromium.launch({ executablePath: EXE });
  const index = [];
  const errors = [];
  for (const [name, url] of Object.entries(targets)) {
    for (const width of [1440, 390]) {
      for (const theme of ["dark", "light"]) {
        const c = await browser.newContext({ viewport: { width, height: 900 } });
        await route(c);
        await c.addInitScript((t) => localStorage.setItem("rtb-final-results-theme", t), theme);
        const p = await c.newPage();
        p.on("console", (m) => { if (m.type() === "error") errors.push(`${name} ${m.text()}`); });
        await p.goto(url); await p.waitForLoadState("networkidle").catch(() => {}); await p.waitForTimeout(900);
        for (const [section, selector, opts] of SECTIONS[name === "catalogue" ? "catalogue" : "detail"]) {
          const clip = await box(p, selector, opts);
          const file = `${name}-${section}-${theme}-${width}.png`;
          if (!clip || clip.height < 10) { index.push({ file, missing: true }); continue; }
          // Whole elements are captured as elements (exact bounds, no scroll offset drift).
          if (clip.element) { const loc = p.locator("[data-capture]"); await loc.screenshot({ path: path.join(outDir, file) }); await loc.evaluate((n) => n.removeAttribute("data-capture")); }
          else await p.screenshot({ path: path.join(outDir, file), fullPage: true, clip });
          index.push({ file });
        }
        await c.close();
      }
    }
  }
  await browser.close();
  fs.writeFileSync(path.join(outDir, "index.json"), JSON.stringify({ index, errors }, null, 2));
  console.log(JSON.stringify({ shots: index.filter((i) => !i.missing).length, missing: index.filter((i) => i.missing).map((i) => i.file), errors: errors.length }));
})().catch((e) => { console.error(e); process.exit(1); });
