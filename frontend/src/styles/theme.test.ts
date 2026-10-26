import { existsSync, readdirSync, readFileSync, statSync } from "node:fs";
import { join, relative } from "node:path";
import { describe, expect, it } from "vitest";

/** The `src` directory whether the suite runs from `frontend/` or the repository root. */
function srcRoot(): string {
  for (const root of [process.cwd(), join(process.cwd(), "frontend")]) {
    const candidate = join(root, "src");
    if (existsSync(join(candidate, "styles", "app.css"))) return candidate;
  }
  throw new Error("frontend/src was not found from the Vitest root");
}

function files(directory: string, extension: string): string[] {
  return readdirSync(directory).flatMap((name) => {
    const path = join(directory, name);
    if (statSync(path).isDirectory()) return files(path, extension);
    return path.endsWith(extension) ? [path] : [];
  });
}

const SRC = srcRoot();
const read = (path: string) => readFileSync(path, "utf8").replace(/\r\n/g, "\n");

/** The light palette the shell used before the dark theme; none of it may return. */
const LIGHT_LITERALS = ["#f4f7fb", "#162234", "#102a43", "#9fb3c8", "#e0f2fe", "#d9e2ec", "#52667a", "#075985",
  "#0369a1", "#0c4a6e", "#fbbf24", "#dbeafe", "#bfdbfe", "#93c5fd", "#1d4ed8", "#2563eb", "#b45309"];

describe("dark theme literal gate", () => {
  const sheets = files(join(SRC, "styles"), ".css");

  it("finds the stylesheets it guards", () => {
    expect(sheets.map((path) => relative(SRC, path).replaceAll("\\", "/"))).toEqual(expect.arrayContaining([
      "styles/app.css", "styles/candidate-detail.css", "styles/strategy-library.css",
    ]));
  });

  for (const literal of LIGHT_LITERALS) {
    it(`no stylesheet uses the light literal ${literal}`, () => {
      const offenders = sheets.filter((path) => read(path).toLowerCase().includes(literal));
      expect(offenders.map((path) => relative(SRC, path))).toEqual([]);
    });
  }

  it("no stylesheet paints a white background", () => {
    const offenders = sheets.filter((path) => /background(-color)?:\s*(white|#fff\b|#ffffff\b)/i.test(read(path)));
    expect(offenders.map((path) => relative(SRC, path))).toEqual([]);
  });

  it("no component hardcodes an SVG stroke or fill color", () => {
    const offenders = files(SRC, ".tsx").filter((path) => !path.endsWith(".test.tsx"))
      .filter((path) => /\b(stroke|fill)="#/.test(read(path)));
    expect(offenders.map((path) => relative(SRC, path))).toEqual([]);
  });
});
