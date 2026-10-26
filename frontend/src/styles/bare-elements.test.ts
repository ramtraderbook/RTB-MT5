import { existsSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";

function appCss(): string {
  for (const root of [process.cwd(), join(process.cwd(), "frontend")]) {
    const candidate = join(root, "src", "styles", "app.css");
    if (existsSync(candidate)) return readFileSync(candidate, "utf8").replace(/\r\n/g, "\n");
  }
  throw new Error("src/styles/app.css was not found from the Vitest root");
}

const css = appCss();
/** A flat top-level rule's declarations (the first match wins). */
function rule(selector: string): string {
  const escaped = selector.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  return new RegExp(`(?:^|[\\n}])\\s*${escaped}\\s*\\{([^}]*)\\}`).exec(css)?.[1] ?? "";
}

describe("bare elements read the theme", () => {
  it("styles unclassed tables, code blocks, rules, fieldsets and legends from tokens", () => {
    expect(rule("th, td")).toMatch(/border-top:\s*1px solid var\(--rtb-line\)/);
    expect(rule("thead th")).toMatch(/color:\s*var\(--rtb-muted\)/);
    expect(rule("pre")).toMatch(/background:\s*var\(--rtb-inset\)/);
    expect(rule("pre")).toMatch(/color:\s*var\(--rtb-text\)/);
    expect(rule("pre")).toMatch(/max-width:\s*100%/);
    // A scrolling <pre> is not keyboard-focusable (axe scrollable-region-focusable): code wraps instead.
    for (const selector of ["pre", ".candidate-dossier pre", ".key-value-table pre"]) {
      expect(rule(selector), selector).toMatch(/white-space:\s*pre-wrap/);
      expect(rule(selector), selector).not.toMatch(/overflow-x:\s*auto/);
    }
    expect(rule("hr")).toMatch(/border-top:\s*1px solid var\(--rtb-line\)/);
    expect(rule("fieldset")).toMatch(/border:\s*1px solid var\(--rtb-line\)/);
    expect(rule("legend")).toMatch(/color:\s*var\(--rtb-text\)/);
  });

  it("keeps fieldsets and form grids from growing with their widest child", () => {
    // A fieldset's default min-inline-size is min-content: one unbroken JSON line widened the create form.
    expect(rule("fieldset")).toMatch(/min-width:\s*0/);
    expect(rule(".form-grid > *")).toMatch(/min-width:\s*0/);
    expect(css).toMatch(/@media \(max-width: 720px\) \{[^\n]*\.form-grid \{ grid-template-columns: minmax\(0, 1fr\); \}/);
    // Measured on /create-campaign: label tracks grew to each input's intrinsic width (320px) and a
    // one-line dataset snapshot JSON in a <dd> spilled the form (1440px).
    expect(rule(".form-grid label")).toMatch(/grid-template-columns:\s*minmax\(0, 1fr\)/);
    expect(rule(".form-grid")).toMatch(/overflow-wrap:\s*anywhere/);
    expect(rule("input, textarea, select")).toMatch(/max-width:\s*100%/);
  });

  it("lets key-value tables wrap long identities and JSON inside the page width", () => {
    expect(rule(".key-value-table")).toMatch(/width:\s*100%/);
    expect(rule(".key-value-table td")).toMatch(/overflow-wrap:\s*anywhere/);
    expect(rule(".key-value-table pre")).toMatch(/white-space:\s*pre-wrap/);
  });

  it("fits the final-results KPI tiles on the narrowest screens", () => {
    expect(css).toMatch(/\.final-result-kpis \{ display: grid; grid-template-columns: repeat\(auto-fit, minmax\(min\(100%, 6rem\), 1fr\)\); \}/);
  });
});
