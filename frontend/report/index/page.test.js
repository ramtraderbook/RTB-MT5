/* The report index page, EXECUTED.
 *
 * Every other guard on these pages is a source-text check, because
 * `frontend/report/README.md` records that they have no JS runner. That
 * was true and it stopped being true the moment this file existed, and
 * the reason it had to exist is worth stating plainly.
 *
 * A change moved `hasMetrics` to test an array of metric keys instead of
 * one field, and declared that array with `var` at the BOTTOM of the
 * file, below the `render()` call that reaches it. A `function`
 * declaration hoists whole; a `var` assignment does not. So `render()`
 * read `undefined` and `.some` threw, and the page shipped drawing its
 * heading, its "9 informes" count and one group header before stopping
 * dead -- a listing that claimed nine reports and showed one candidate
 * with no table.
 *
 * It passed review by two blind judges and a full backend suite, because
 * the test written for it asserted that the source contains the string
 * "METRIC_KEYS.some". It does. NAMING A SYMBOL IS NOT RUNNING IT.
 *
 * This page is the one in that directory whose JS a jsdom test can
 * honestly execute: it needs no SVG layout, no chart geometry and no
 * measured element sizes. So it is executed here, against the same
 * `RTBFormat` global the real document inlines.
 */

import { readFileSync } from "node:fs";
import { join } from "node:path";
import { beforeEach, describe, expect, it, vi } from "vitest";

/* Resolved from the Vitest root (`frontend/`), NOT from
 * `import.meta.url`: under the jsdom environment that is not a `file:`
 * URL and `fileURLToPath` refuses it. */
const REPORT = join(process.cwd(), "report");
const FORMAT_JS = readFileSync(join(REPORT, "shared", "format.js"), "utf-8");
const PAGE_JS = readFileSync(join(REPORT, "index", "page.js"), "utf-8");

/* The ids `rtb.reporting.index_page._SKELETON` actually emits. Kept as a
 * literal rather than parsed out of the Python: if the two drift, this
 * test fails loudly with a null-node error, which is the correct
 * outcome -- the page would be equally broken in a browser. */
const SKELETON = `
  <div class="wrap">
    <header class="masthead">
      <div class="eyebrow" id="page-eyebrow"></div>
      <h1 id="page-title"></h1>
      <p class="deck" id="page-deck"></p>
      <div class="idstrip">
        <div id="index-count"></div>
        <div id="freshness" hidden></div>
      </div>
    </header>
    <div id="index-body"></div>
    <p class="foot"><code id="f-root"></code><code id="f-generated"></code></p>
  </div>
  <script id="report-data" type="application/json"></script>
`;

const COPY = {
  index_eyebrow: "Informes generados",
  index_title: "Informes de backtest",
  index_deck: "deck",
  index_live: "lista en vivo",
  index_snapshot: "instantánea",
  index_count_one: "{n} informe",
  index_count_many: "{n} informes",
  index_group_count: "{n} corrida(s)",
  index_empty: "sin informes",
  index_col_stage: "Etapa",
  index_col_generated: "Generado",
  index_col_size: "Tamaño",
  index_size_unit: "kB",
  index_col_open: "Abrir",
  index_open: "ver informe",
  index_col_profit_factor: "F. ganancia",
  index_col_return_dd: "RR/DD máx",
  index_col_drawdown: "DD máx %",
  index_col_stagnation: "Estancam.",
  index_col_trades: "Ops.",
  index_metric_legend: "leyenda",
};

function report(overrides = {}) {
  return {
    slug: "cand-001",
    name: "in-sample-20260803-120000.html",
    stage: "in-sample",
    generated_at: "2026-08-03 12:00:00",
    size_bytes: 128_000,
    url: "cand-001/in-sample-20260803-120000.html",
    profit_factor: null,
    return_to_max_drawdown: null,
    max_drawdown_percent: null,
    max_stagnation_days: null,
    trade_count: null,
    ...overrides,
  };
}

/* Build the document, inject the payload, run both scripts in order.
 *
 * `format.js` publishes `RTBFormat` as a bare top-level `var`, which in
 * the real document lands on `window` because the file is inlined
 * directly into a `<script>`. Under `new Function` it lands in that
 * function's scope instead and `page.js` would see `undefined` -- a
 * failure of the harness, not of the page. So the value is returned out
 * and re-published on `globalThis`, which is the binding a free
 * `RTBFormat` reference in `page.js` then resolves to. */
function renderPage(reports) {
  document.body.innerHTML = SKELETON;
  document.getElementById("report-data").textContent = JSON.stringify({
    copy: COPY,
    generated_at: "2026-08-04 07:51:02",
    root: "reports",
    api_path: "/reports",
    reports,
  });
  globalThis.RTBFormat = new Function(`${FORMAT_JS}\nreturn RTBFormat;`)();
  new Function(PAGE_JS)();
}

function rowsOf(panelIndex = 0) {
  const panel = document.querySelectorAll("#index-body .panel")[panelIndex];
  return Array.from(panel.querySelectorAll("tbody tr")).map((tr) =>
    Array.from(tr.children).map((td) => td.textContent),
  );
}

function headsOf(panelIndex = 0) {
  const panel = document.querySelectorAll("#index-body .panel")[panelIndex];
  return Array.from(panel.querySelectorAll("thead th")).map(
    (th) => th.textContent,
  );
}

/* A row's cells keyed by their own column heading.
 *
 * Positional slices were the first shape here and they were wrong: they
 * made adding one metric column break three assertions that had nothing
 * to do with it, and every fix was an off-by-one waiting to be made. A
 * test should say "the profit-factor cell", not "index 2". */
function cellsByHead(rowIndex = 0, panelIndex = 0) {
  const heads = headsOf(panelIndex);
  const row = rowsOf(panelIndex)[rowIndex];
  return Object.fromEntries(heads.map((head, index) => [head, row[index]]));
}

beforeEach(() => {
  /* The page fetches the live listing when the protocol is not
   * `file:`. jsdom reports `http:`, so the fetch is stubbed to reject:
   * that exercises the snapshot path deterministically and asserts what
   * the embedded payload alone produces. */
  vi.stubGlobal(
    "fetch",
    vi.fn(() => Promise.reject(new Error("offline"))),
  );
});

describe("the index page renders at all", () => {
  it("draws a table for every group it counts", () => {
    // THE REGRESSION. The broken build set the count and then threw, so
    // the page claimed nine reports and drew one group with no table.
    // Asserting the count alone would have passed on the broken build;
    // asserting a table exists per counted group is what catches it.
    renderPage([
      report({ slug: "cand-a", trade_count: 55 }),
      report({ slug: "cand-b", name: "smoke-20260804-090000.html" }),
    ]);
    expect(document.getElementById("index-count").textContent).toBe(
      "2 informes",
    );
    expect(document.querySelectorAll("#index-body .panel")).toHaveLength(2);
    expect(document.querySelectorAll("#index-body table")).toHaveLength(2);
  });

  it("throws nothing while rendering a metric-bearing group", () => {
    // The exact shape that was broken: a group whose rows carry metrics,
    // which is the only path that reaches `hasMetrics`.
    expect(() =>
      renderPage([report({ trade_count: 55, profit_factor: 0.6 })]),
    ).not.toThrow();
    expect(document.querySelector("#index-body table")).not.toBeNull();
  });

  it("reports an empty directory without drawing a table", () => {
    renderPage([]);
    expect(document.querySelector("#index-body .absent").textContent).toBe(
      "sin informes",
    );
    expect(document.querySelector("#index-body table")).toBeNull();
  });
});

describe("the metric columns", () => {
  it("are drawn when a run carries metrics", () => {
    renderPage([
      report({
        profit_factor: 0.6,
        return_to_max_drawdown: 1.71,
        max_drawdown_percent: 0.35,
        max_stagnation_days: 2619.0,
        trade_count: 55,
      }),
    ]);
    expect(headsOf()).toEqual([
      "Etapa",
      "Generado",
      "F. ganancia",
      "RR/DD máx",
      "DD máx %",
      "Estancam.",
      "Ops.",
      "Tamaño",
      "Abrir",
    ]);
    // es-AR: comma decimal, POINT thousands separator. Pinned as the
    // locale actually renders it rather than as a naive reading would
    // guess -- `2.619,0` is four digits of stagnation, not 2.619 days.
    expect(cellsByHead()).toMatchObject({
      "F. ganancia": "0,60",
      "RR/DD máx": "1,71",
      "DD máx %": "0,35",
      "Estancam.": "2.619,0",
      "Ops.": "55",
    });
  });

  it("are omitted entirely when nothing in the group has any", () => {
    // A candidate whose every report predates the sidecar, and a grid
    // page, both land here. Four columns of dashes would read as
    // "measured and empty".
    renderPage([report()]);
    expect(headsOf()).toEqual(["Etapa", "Generado", "Tamaño", "Abrir"]);
  });

  it("survive a sidecar whose trade count alone was unreadable", () => {
    // The presence signal is ANY of the four, not `trade_count`. Keyed
    // on that one field, this row reported "no metrics" and threw away
    // three numbers the API was still serving.
    renderPage([
      report({
        profit_factor: 3.0,
        max_drawdown_percent: 0.4,
        max_stagnation_days: 12.0,
        trade_count: null,
      }),
    ]);
    expect(headsOf()).toContain("F. ganancia");
    expect(cellsByHead()).toMatchObject({
      "F. ganancia": "3,00",
      "DD máx %": "0,40",
      "Estancam.": "12,0",
      "Ops.": "—",
    });
  });

  it("draw a dash for a row without metrics beside one that has them", () => {
    // A candidate driven through the orchestrator has backtest pages
    // WITH sidecars and an optimization page without, all under one
    // slug. The dash says "this row has no such number" against a column
    // its neighbours give meaning to.
    renderPage([
      report({ stage: "in-sample", trade_count: 55, profit_factor: 0.6 }),
      report({ stage: "optimization", name: "optimization-20260803-110000.html" }),
    ]);
    expect(cellsByHead(1)).toMatchObject({
      "F. ganancia": "—",
      "RR/DD máx": "—",
      "DD máx %": "—",
      "Estancam.": "—",
      "Ops.": "—",
    });
  });
});

describe("the open link", () => {
  it("is a real anchor in the last cell, not in a metric column", () => {
    // It used to be addressed as `children[3]`, correct only while the
    // table had four columns. With the metric columns present that index
    // lands on the trade count, and the anchor would overwrite a
    // measurement.
    renderPage([report({ trade_count: 55, profit_factor: 0.6 })]);
    const cells = document.querySelectorAll("#index-body tbody tr td");
    const last = cells[cells.length - 1];
    const anchor = last.querySelector("a");
    expect(anchor).not.toBeNull();
    expect(anchor.getAttribute("href")).toBe(
      "cand-001/in-sample-20260803-120000.html",
    );
    expect(anchor.textContent).toBe("ver informe");
    // The trade count is still where it belongs.
    expect(cellsByHead()["Ops."]).toBe("55");
  });

  it("is left aligned like its own heading", () => {
    renderPage([report()]);
    const cells = document.querySelectorAll("#index-body tbody tr td");
    expect(cells[cells.length - 1].className).toBe("l");
  });
});

describe("group order", () => {
  it("puts the most recently worked-on candidate first", () => {
    // The server returns groups in slug order, which is alphabetical and
    // arbitrary with respect to what an operator is doing.
    renderPage([
      report({ slug: "aaa-old", generated_at: "2026-07-01 09:00:00" }),
      report({ slug: "zzz-new", generated_at: "2026-08-04 07:19:30" }),
    ]);
    const headings = Array.from(
      document.querySelectorAll("#index-body .panel h2"),
    ).map((h) => h.textContent);
    expect(headings).toEqual(["zzz-new", "aaa-old"]);
  });

  it("sinks a group whose reports carry no stamp, without throwing", () => {
    renderPage([
      report({ slug: "unstamped", generated_at: null }),
      report({ slug: "stamped", generated_at: "2026-08-04 07:19:30" }),
    ]);
    const headings = Array.from(
      document.querySelectorAll("#index-body .panel h2"),
    ).map((h) => h.textContent);
    expect(headings).toEqual(["stamped", "unstamped"]);
  });
});
