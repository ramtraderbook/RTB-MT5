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

/** The Monte Carlo chart block belongs to a later slice; everything else is themed now. */
function outsideChartBlock(source: string): string {
  const start = source.indexOf(".monte-carlo-fan-chart { margin: 0; }");
  const endMarker = "@media (max-width: 720px) { .monte-carlo-fan-chart svg { min-width: 38rem; } }";
  const end = source.indexOf(endMarker);
  expect(start).toBeGreaterThan(-1);
  expect(end).toBeGreaterThan(start);
  return source.slice(0, start) + source.slice(end + endMarker.length);
}

function rootDeclarations(): Record<string, string> {
  const match = /(?:^|\n):root\s*\{([^}]*)\}/.exec(css);
  if (!match) throw new Error("app.css declares no :root rule");
  return Object.fromEntries(match[1].split(";").map((part) => part.split(":")).filter((parts) => parts.length >= 2)
    .map(([name, ...value]) => [name.trim(), value.join(":").trim()]));
}

/** WCAG relative luminance contrast of two #rrggbb colors. */
function contrast(a: string, b: string): number {
  const luminance = (hex: string) => [1, 3, 5].map((index) => parseInt(hex.slice(index, index + 2), 16) / 255)
    .map((channel) => channel <= 0.04045 ? channel / 12.92 : ((channel + 0.055) / 1.055) ** 2.4)
    .reduce((sum, channel, index) => sum + channel * [0.2126, 0.7152, 0.0722][index], 0);
  const [high, low] = [luminance(a), luminance(b)].sort((x, y) => y - x);
  return (high + 0.05) / (low + 0.05);
}

describe("global dark theme foundation", () => {
  const root = rootDeclarations();

  it("declares the shared tokens with their exact values and a dark color scheme", () => {
    expect(root).toMatchObject({
      "color-scheme": "dark",
      "--rtb-bg": "#171b20", "--rtb-panel": "#20262c", "--rtb-line": "#3c474f",
      "--rtb-text": "#edf1f2", "--rtb-muted": "#b3bec4", "--rtb-accent": "#83ded0",
      "--rtb-accent-hover": "#bcf3e9", "--rtb-amber": "#efc781", "--rtb-warning-bg": "#302a20",
      "--rtb-warning-text": "#f5d9a8", "--rtb-on-accent": "#10201d", "--rtb-focus": "var(--rtb-amber)",
      color: "var(--rtb-text)", background: "var(--rtb-bg)",
    });
    for (const name of ["--rtb-inset", "--rtb-header-bg", "--rtb-danger-bg", "--rtb-danger-text"]) {
      expect(root[name], name).toMatch(/^#[0-9a-f]{6}$/);
    }
  });

  it("keeps every text-on-background token pair at WCAG AA", () => {
    const pairs: Array<[string, string, number]> = [
      ["--rtb-text", "--rtb-bg", 4.5], ["--rtb-text", "--rtb-panel", 4.5], ["--rtb-text", "--rtb-inset", 4.5],
      ["--rtb-text", "--rtb-header-bg", 4.5], ["--rtb-muted", "--rtb-bg", 4.5], ["--rtb-muted", "--rtb-panel", 4.5],
      ["--rtb-muted", "--rtb-inset", 4.5], ["--rtb-muted", "--rtb-header-bg", 4.5], ["--rtb-accent", "--rtb-bg", 4.5],
      ["--rtb-accent", "--rtb-panel", 4.5], ["--rtb-accent", "--rtb-inset", 4.5], ["--rtb-accent", "--rtb-header-bg", 4.5],
      ["--rtb-accent-hover", "--rtb-header-bg", 4.5], ["--rtb-on-accent", "--rtb-accent", 4.5],
      ["--rtb-warning-text", "--rtb-warning-bg", 4.5], ["--rtb-danger-text", "--rtb-danger-bg", 4.5],
      ["--rtb-amber", "--rtb-bg", 3], ["--rtb-amber", "--rtb-panel", 3], ["--rtb-line", "--rtb-bg", 1.5],
    ];
    for (const [foreground, background, minimum] of pairs) {
      expect(contrast(root[foreground], root[background]), `${foreground} on ${background}`).toBeGreaterThanOrEqual(minimum);
    }
  });

  it("leaves no light literal or panel shadow outside the chart block", () => {
    const themed = outsideChartBlock(css).toLowerCase();
    for (const literal of ["#f4f7fb", "#162234", "#102a43", "#9fb3c8", "#e0f2fe", "#d9e2ec", "#52667a",
      "#075985", "#0369a1", "#0c4a6e", "#fbbf24", "rgb(16 42 67"]) {
      expect(themed, literal).not.toContain(literal);
    }
    expect(themed).not.toMatch(/background:\s*white/);
    expect(themed).not.toMatch(/color:\s*white/);
  });

  it("draws every focus ring outside the chart block with the shared focus token", () => {
    const rings = [...outsideChartBlock(css).matchAll(/:focus-visible[^{]*\{([^}]*)\}/g)].map((match) => match[1]);
    expect(rings.length).toBeGreaterThan(0);
    for (const ring of rings) expect(ring).toMatch(/outline:\s*2px solid var\(--rtb-focus\);\s*outline-offset:\s*3px/);
  });

  it("defines the global alert, empty and loading states from tokens", () => {
    const rule = (selector: string) => new RegExp(`(?:^|[\\n}])\\s*${selector.replace(/[.]/g, "\\.")}\\s*\\{([^}]*)\\}`).exec(css)?.[1] ?? "";
    expect(rule(".app-alert")).toMatch(/background:\s*var\(--rtb-warning-bg\)/);
    expect(rule(".app-alert")).toMatch(/border-left:\s*3px solid var\(--rtb-amber\)/);
    expect(rule(".app-alert")).toMatch(/padding:\s*\.75rem 1rem/);
    expect(rule(".app-alert-danger")).toMatch(/background:\s*var\(--rtb-danger-bg\)/);
    expect(rule(".app-alert-danger")).toMatch(/border-left-color:\s*var\(--rtb-danger-text\)/);
    expect(rule(".app-empty")).toMatch(/color:\s*var\(--rtb-muted\)/);
    expect(rule(".app-loading")).toMatch(/color:\s*var\(--rtb-muted\)/);
  });

  it("declares the page theme color as the background token", () => {
    expect(frontendFile("index.html")).toContain(`<meta name="theme-color" content="${root["--rtb-bg"]}" />`);
  });
});
