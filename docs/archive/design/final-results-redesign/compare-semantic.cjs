// Compare a semantic snapshot against the baseline: number-bearing tokens, critical phrases
// (verdicts in their order, warnings, provenance and authentication wording), hrefs, ids, overflow.
// aria-pressed: only the catalogue Tarjetas/Tabla toggle (tagged "catalogue:" by the capture)
// is excluded, because the baseline predates it; every other pressed control stays exact.
// Usage: node compare-semantic.cjs <baseline semantic.json> <candidate semantic.json>
const fs = require("fs");
const [basePath, candPath] = process.argv.slice(2);
const base = JSON.parse(fs.readFileSync(basePath, "utf8"));
const cand = JSON.parse(fs.readFileSync(candPath, "utf8"));
const tokens = (text) => (text.match(/[-−+]?\d[\d.,]*\s?(?:%|×|USD|días)?/g) || []).map((t) => t.trim());
const count = (list) => list.reduce((m, t) => m.set(t, (m.get(t) || 0) + 1), new Map());
// Phrases whose loss or reordering would change what the page claims, not how it looks.
const CRITICAL = /Aprobada para demo|Rechazada para demo|Positivo no concluyente|Veredicto no documentado|OOS previamente explorado|Motivo registrado|no recomendación de inversión|no equity flotante|no autenticad\w*|autenticad\w*|No documentado|Curva no disponible|no registrada/g;
const VERDICTS = /Aprobada para demo|Rechazada para demo|Positivo no concluyente|Veredicto no documentado/g;
const report = {};
for (const key of Object.keys(base).filter((k) => k.endsWith("@1440"))) {
  if (!cand[key]) { report[key] = "MISSING PAGE"; continue; }
  const b = base[key], c = cand[key];
  const ct = count(tokens(c.text));
  const missingTokens = [...count(tokens(b.text))].filter(([t, n]) => (ct.get(t) || 0) < n).map(([t, n]) => `${t} x${n - (ct.get(t) || 0)}`);
  const missingHrefs = b.hrefs.filter((h) => !c.hrefs.includes(h));
  const missingIds = b.ids.filter((i) => !c.ids.includes(i));
  const cc = count(c.text.match(CRITICAL) || []);
  const missingCritical = [...count(b.text.match(CRITICAL) || [])].filter(([t, n]) => (cc.get(t) || 0) < n).map(([t, n]) => `${t} x${n - (cc.get(t) || 0)}`);
  const verdictOrderEqual = JSON.stringify(b.text.match(VERDICTS) || []) === JSON.stringify((c.text.match(VERDICTS) || []).slice(0, (b.text.match(VERDICTS) || []).length));
  report[key] = { tokens: tokens(b.text).length, missingTokens, missingCritical, verdictOrderEqual, missingHrefs, missingIds, pressedEqual: JSON.stringify(b.pressed) === JSON.stringify(c.pressed.filter((p) => !p.startsWith("catalogue:"))) };
}
report.overflow = Object.fromEntries(Object.entries(cand).filter(([, v]) => v.overflowX > 0).map(([k, v]) => [k, v.overflowX]));
console.log(JSON.stringify(report, null, 2));
const bad = Object.values(report).some((r) => r === "MISSING PAGE" || r.missingTokens?.length || r.missingCritical?.length || r.verdictOrderEqual === false || r.missingHrefs?.length || r.missingIds?.length || r.pressedEqual === false) || Object.keys(report.overflow).length;
process.exit(bad ? 1 : 0);
