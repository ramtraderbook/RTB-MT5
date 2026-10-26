import { existsSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";

/** Reads a frontend file whether the suite runs from `frontend/` or the repository root. */
function frontendFile(...parts: string[]): string {
  for (const root of [process.cwd(), join(process.cwd(), "frontend")]) {
    const candidate = join(root, ...parts);
    if (existsSync(candidate)) return readFileSync(candidate, "utf8").replace(/\r\n/g, "\n");
  }
  throw new Error(`${parts.join("/")} was not found from the Vitest root`);
}

const css = frontendFile("src", "styles", "app.css");

function rootDeclarations(): Record<string, string> {
  const match = /(?:^|\n):root\s*\{([^}]*)\}/.exec(css);
  if (!match) throw new Error("app.css declares no :root rule");
  return Object.fromEntries(match[1].split(";").map((part) => part.split(":")).filter((parts) => parts.length >= 2)
    .map(([name, ...value]) => [name.trim(), value.join(":").trim()]));
}

function rule(source: string, selector: string): string {
  const escaped = selector.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  return new RegExp(`(?:^|[\\n}])\\s*${escaped}\\s*\\{([^}]*)\\}`).exec(source)?.[1] ?? "";
}

/** The Monte Carlo block, from its first rule through its 720 px media rule. */
function chartBlock(): string {
  const start = css.indexOf(".monte-carlo-fan-chart { margin: 0; }");
  const end = css.indexOf("@media (max-width: 720px) { .monte-carlo-fan-chart svg");
  expect(start).toBeGreaterThan(-1);
  expect(end).toBeGreaterThan(start);
  return css.slice(start, end);
}

describe("chart and candidate theme", () => {
  const root = rootDeclarations();

  it("declares the chart tokens on :root from the shared palette", () => {
    expect(root).toMatchObject({
      "--rtb-chart-axis": "var(--rtb-muted)",
      "--rtb-chart-median": "var(--rtb-accent)",
      "--rtb-chart-observed": "var(--rtb-amber)",
      "--rtb-chart-path": "var(--rtb-muted)",
    });
    for (const band of ["--rtb-chart-band-outer", "--rtb-chart-band-middle", "--rtb-chart-band-inner"]) {
      expect(root[band], band).toMatch(/^#[0-9a-f]{6}$/);
    }
  });

  it("draws the chart block only from tokens, with themed focus rings", () => {
    const block = chartBlock();
    expect(block).not.toMatch(/#[0-9a-f]{3,8}\b/i);
    const rings = [...block.matchAll(/:focus-visible[^{]*\{([^}]*)\}/g)].map((match) => match[1]);
    expect(rings.length).toBeGreaterThan(0);
    for (const ring of rings) expect(ring).toMatch(/outline:\s*2px solid var\(--rtb-focus\);\s*outline-offset:\s*3px/);
  });

  it("makes each legend swatch read the same token as the line it describes", () => {
    expect(rule(css, ".monte-carlo-median")).toMatch(/stroke:\s*var\(--rtb-chart-median\)/);
    expect(rule(css, ".monte-carlo-legend-median")).toMatch(/border-color:\s*var\(--rtb-chart-median\)/);
    expect(rule(css, ".monte-carlo-observed")).toMatch(/stroke:\s*var\(--rtb-chart-observed\)/);
    expect(rule(css, ".monte-carlo-legend-observed")).toMatch(/border-color:\s*var\(--rtb-chart-observed\)/);
    expect(rule(css, ".monte-carlo-band-outer")).toMatch(/fill:\s*var\(--rtb-chart-band-outer\)/);
    expect(rule(css, ".monte-carlo-legend-outer")).toMatch(/background:\s*var\(--rtb-chart-band-outer\)/);
    expect(rule(css, ".monte-carlo-drawdown-projection")).toMatch(/stroke:\s*var\(--rtb-chart-median\)/);
    expect(rule(css, ".monte-carlo-drawdown-observed")).toMatch(/stroke:\s*var\(--rtb-chart-observed\)/);
  });

  it("themes dossier code blocks and key-value tables from tokens", () => {
    expect(rule(css, ".candidate-dossier pre")).toMatch(/background:\s*var\(--rtb-inset\)/);
    expect(rule(css, ".key-value-table th")).toMatch(/color:\s*var\(--rtb-muted\)/);
  });

  it("aliases every candidate-detail token to a global one and keeps no color literal", () => {
    const candidate = frontendFile("src", "styles", "candidate-detail.css");
    const declarations = rule(candidate, ".candidate-detail");
    expect(declarations).toMatch(/--candidate-accent:\s*var\(--rtb-accent\)/);
    expect(declarations).toMatch(/--candidate-line:\s*var\(--rtb-line\)/);
    expect(declarations).toMatch(/--candidate-focus:\s*var\(--rtb-focus\)/);
    expect(candidate).not.toMatch(/#[0-9a-f]{3,8}\b/i);
  });

  it("bounds the final-result dossier grid so wide sections scroll inside, not the page", () => {
    expect(rule(css, ".final-result-detail")).toMatch(/grid-template-columns:\s*minmax\(0, 1fr\)/);
    expect(rule(css, ".final-result-detail")).toMatch(/overflow-wrap:\s*anywhere/);
    expect(rule(css, ".final-result-detail > *")).toMatch(/min-width:\s*0/);
  });

  it("keeps the drawdown chart free of inline color literals", () => {
    const source = frontendFile("src", "components", "MonteCarloDrawdownChart.tsx");
    expect(source).not.toMatch(/stroke="#/);
    expect(source).not.toMatch(/fill="#/);
  });
});
