import { existsSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";

/** Reads a page sheet whether the suite runs from `frontend/` or the repository root. */
function sheet(name: string): string {
  for (const root of [process.cwd(), join(process.cwd(), "frontend")]) {
    const candidate = join(root, "src", "styles", name);
    if (existsSync(candidate)) return readFileSync(candidate, "utf8").replace(/\r\n/g, "\n");
  }
  throw new Error(`src/styles/${name} was not found from the Vitest root`);
}

/** Each former island and the root class its page renders. */
const ISLANDS: Array<[file: string, root: string, prefix: string]> = [
  ["strategy-library.css", ".strategy-library", "--library-"],
  ["research-requests.css", ".research-requests", "--requests-"],
  ["operator-jobs.css", ".operator-jobs", "--jobs-"],
  ["campaign-detail.css", ".campaign-detail", "--campaign-"],
  ["design-detail.css", ".design-detail", "--design-"],
];

function rule(css: string, selector: string): string {
  const escaped = selector.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  return new RegExp(`(?:^|[\\n}])\\s*${escaped}\\s*\\{([^}]*)\\}`).exec(css)?.[1] ?? "";
}

describe("page sheets sit on the global theme", () => {
  for (const [file, root, prefix] of ISLANDS) {
    const css = sheet(file);

    it(`${file}: reads only global tokens and carries no color literal`, () => {
      expect(css).not.toContain(prefix);
      expect(css).not.toMatch(/#[0-9a-f]{3,8}\b/i);
      expect(css).toMatch(/var\(--rtb-/);
    });

    it(`${file}: the root is no longer a framed box with its own color scheme`, () => {
      const declarations = rule(css, root);
      expect(declarations, `${root} rule`).not.toBe("");
      for (const property of ["background", "border", "border-radius", "padding", "color-scheme"]) {
        expect(declarations, `${root} ${property}`).not.toMatch(new RegExp(`(^|[;\\s])${property}\\s*:`));
      }
      expect(declarations).toMatch(/min-width:\s*0/);
    });

    it(`${file}: focus rings match the global rule`, () => {
      const rings = [...css.matchAll(/:focus-visible[^{]*\{([^}]*)\}/g)].map((match) => match[1]);
      expect(rings.length).toBeGreaterThan(0);
      for (const ring of rings) expect(ring).toMatch(/outline:\s*2px solid var\(--rtb-focus\);\s*outline-offset:\s*3px/);
    });

    it(`${file}: keeps eyebrow typography but not a duplicate eyebrow color`, () => {
      const eyebrow = rule(css, `${root} .eyebrow`);
      if (eyebrow) expect(eyebrow).not.toMatch(/(^|[;\s])color\s*:/);
    });
  }

  it("operator-jobs.css no longer restates the global badge or progress colors", () => {
    const css = sheet("operator-jobs.css");
    expect(rule(css, ".operator-jobs .status-badge")).not.toMatch(/(^|[;\s])(color|background|border)\s*:/);
    expect(rule(css, ".operator-jobs .jobs-table .last-progress")).not.toMatch(/(^|[;\s])color\s*:/);
  });
});
