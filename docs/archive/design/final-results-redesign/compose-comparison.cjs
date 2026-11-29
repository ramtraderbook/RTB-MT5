// Builds a local, self-contained comparison page from two capture-sections.cjs runs:
// each row shows the same section, target, theme and width before (left) and after (right).
// Usage: node compose-comparison.cjs <beforeDir> <afterDir> <outDir> [beforeLabel] [afterLabel] [dataNote]
const path = require("path");
const fs = require("fs");
const [beforeDir, afterDir, outDir] = process.argv.slice(2, 5).map((p) => path.resolve(p));
const [beforeLabel = "Antes", afterLabel = "Después", dataNote = "El origen de los datos lo declara quien genera la comparación."] = process.argv.slice(5);
const esc = (t) => t.replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]);
fs.mkdirSync(outDir, { recursive: true });
const files = [...new Set([...fs.readdirSync(beforeDir), ...fs.readdirSync(afterDir)])].filter((f) => f.endsWith(".png")).sort();
const rel = (dir, f) => fs.existsSync(path.join(dir, f)) ? path.relative(outDir, path.join(dir, f)).split(path.sep).join("/") : null;
const cell = (src, label) => src ? `<figure><figcaption>${label}</figcaption><img src="${src}" alt="${label}"></figure>` : `<figure><figcaption>${label}</figcaption><p>No capturada</p></figure>`;
const rows = files.map((f) => `<section><h2>${f.replace(/\.png$/, "")}</h2><div class="pair">${cell(rel(beforeDir, f), esc(beforeLabel))}${cell(rel(afterDir, f), esc(afterLabel))}</div></section>`).join("\n");
const html = `<!doctype html><html lang="es"><meta charset="utf-8"><title>final-results: antes / después</title>
<style>body{font:14px system-ui;margin:24px;background:#f4f5f7;color:#1b2430}h1{font-size:20px}h2{font-size:14px;margin:28px 0 8px}.pair{display:grid;grid-template-columns:1fr 1fr;gap:16px;align-items:start}figure{margin:0;background:#fff;border:1px solid #d5dae1;padding:8px}figcaption{font-weight:600;margin-bottom:6px}img{max-width:100%;height:auto;display:block}</style>
<h1>final-results.html: antes / después (mismos datos, viewport y tema)</h1>
<p>${esc(dataNote)} ${files.length} pares.</p>
${rows}
</html>`;
fs.writeFileSync(path.join(outDir, "index.html"), html);
console.log(JSON.stringify({ pairs: files.length, page: path.join(outDir, "index.html") }));
