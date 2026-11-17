// Compare a semantic snapshot against the baseline: number-bearing tokens, hrefs, ids, overflow.
// Usage: node compare-semantic.cjs <baseline semantic.json> <candidate semantic.json>
const fs = require("fs");
const [basePath, candPath] = process.argv.slice(2);
const base = JSON.parse(fs.readFileSync(basePath, "utf8"));
const cand = JSON.parse(fs.readFileSync(candPath, "utf8"));
const tokens = (text) => (text.match(/[-−+]?\d[\d.,]*\s?(?:%|×|USD|días)?/g) || []).map((t) => t.trim());
const count = (list) => list.reduce((m, t) => m.set(t, (m.get(t) || 0) + 1), new Map());
const report = {};
for (const key of Object.keys(base).filter((k) => k.endsWith("@1440"))) {
  if (!cand[key]) { report[key] = "MISSING PAGE"; continue; }
  const b = base[key], c = cand[key];
  const ct = count(tokens(c.text));
  const missingTokens = [...count(tokens(b.text))].filter(([t, n]) => (ct.get(t) || 0) < n).map(([t, n]) => `${t} x${n - (ct.get(t) || 0)}`);
  const missingHrefs = b.hrefs.filter((h) => !c.hrefs.includes(h));
  const missingIds = b.ids.filter((i) => !c.ids.includes(i));
  report[key] = { tokens: tokens(b.text).length, missingTokens, missingHrefs, missingIds, pressedEqual: JSON.stringify(b.pressed) === JSON.stringify(c.pressed) };
}
report.overflow = Object.fromEntries(Object.entries(cand).filter(([, v]) => v.overflowX > 0).map(([k, v]) => [k, v.overflowX]));
console.log(JSON.stringify(report, null, 2));
const bad = Object.values(report).some((r) => r === "MISSING PAGE" || r.missingTokens?.length || r.missingHrefs?.length || r.missingIds?.length || r.pressedEqual === false) || Object.keys(report.overflow).length;
process.exit(bad ? 1 : 0);
