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
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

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
      <p class="note tight" id="metric-legend" hidden></p>
    </header>
    <main id="index-body"></main>
    <footer class="foot"><code id="f-root"></code><code id="f-generated"></code></footer>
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
  index_col_variant: "Variante",
  index_phase_design: "Diseño",
  index_phase_design_full: "Sin id de candidato en el nombre.",
  index_phase_candidate: "Candidato",
  index_phase_candidate_full: "Con id de candidato en el nombre.",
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
  index_col_search_cost: "Costo de b\u00fasqueda",
  index_search_trials: "{n} intentos.",
  index_search_confidence_pair:
    "Confianza sin ajustar {undeflated}%; ajustada por b\u00fasqueda {deflated}%.",
  index_search_approximation:
    "Aproximaci\u00f3n basada en intentos comparables; no es una garant\u00eda.",
  index_metric_legend:
    "Cada cabecera se explica en «Qué mide cada columna»; también al pasar el cursor.",
  index_defs_title: "Qué mide cada columna",
  index_filter_label: "Filtrar",
  index_filter_stage: "Etapa",
  index_filter_kind: "Origen",
  index_filter_all: "Todas",
  index_filter_summary: "Mostrando {shown} de {total} informes.",
  index_filter_empty:
    "Ningún informe coincide con el filtro actual; hay {total} en total, ocultos por este filtro.",
  index_filter_clear: "Limpiar filtros",
  index_col_profit_factor_full: "Factor de ganancia: bruto ganado / bruto perdido",
  index_col_return_dd_full: "Retorno sobre drawdown máximo",
  index_col_drawdown_full: "Drawdown máximo, como porcentaje de la cuenta",
  index_col_stagnation_full: "Estancamiento: días sin nuevo máximo de BALANCE",
  index_col_trades_full: "Operaciones cerradas, no deals",
  index_block_pipeline: "Del pipeline",
  index_block_pipeline_note: "Etapas del flujo, cada una detrás de su gate.",
  index_block_exploratory: "Exploración",
  index_kpi_candidates: "Candidatos",
  index_mc_ladder_note:
    "La posición usa el rango propio de cada fila y solo es dibujo: los valores impresos son los registrados.",
  index_block_exploratory_note: "Corridas a mano; no gatean nada.",
  index_search_cost:
    "{n} corridas a mano. Mejor {best}, MEDIANO {median}, {above} de {measured} por encima de 1.",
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
    search_cost: null,
    kind: "pipeline",
    ...overrides,
  };
}

function searchCost(overrides = {}) {
  return {
    verdict: "below",
    trade_count: 841,
    trial_count: 5,
    sharpe_per_trade: 0.3350831,
    undeflated_confidence: 0.7514497,
    selection_bar: 0.596297,
    deflated_confidence: 0.2982779,
    approximate: true,
    measurable: true,
    charged: true,
    confident: false,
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
    api_path: "../reports",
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
    expect(headsOf()).toEqual(["Etapa", "Generado", "Tamaño"]);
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

describe("indexed search-cost evidence", () => {
  it("renders trial count and the paired confidences with the approximation caveat", () => {
    renderPage([
      report({
        kind: "exploratory",
        profit_factor: 1.4,
        search_cost: searchCost(),
      }),
    ]);

    const evidence = cellsByHead()["Costo de b\u00fasqueda"];
    expect(evidence).toContain("5 intentos");
    expect(evidence).toContain("sin ajustar 75,1%");
    expect(evidence).toContain("ajustada por b\u00fasqueda 29,8%");
    expect(evidence).toContain("Aproximaci\u00f3n basada en intentos comparables");

    const profitFactorSummary = document.querySelector(".blockhead .note").textContent;
    expect(profitFactorSummary).toContain("Mejor 1,40");
    expect(profitFactorSummary).not.toContain("Confianza");
  });

  it("shows a valid trial count but suppresses a partial confidence pair", () => {
    renderPage([
      report({
        search_cost: searchCost({ undeflated_confidence: null }),
      }),
    ]);

    const evidence = cellsByHead()["Costo de b\u00fasqueda"];
    expect(evidence).toContain("5 intentos");
    expect(evidence).not.toContain("Confianza");
    expect(evidence).not.toContain("29,8");
    expect(evidence).not.toContain("Aproximaci\u00f3n");
  });

  it("does not expose confidences when their trial count is unavailable", () => {
    renderPage([
      report({
        search_cost: searchCost({ trial_count: null }),
      }),
    ]);

    expect(headsOf()).not.toContain("Costo de b\u00fasqueda");
    expect(document.getElementById("index-body").textContent).not.toContain("Confianza");
  });

  it("requires the explicit approximation flag before rendering the pair", () => {
    renderPage([
      report({
        search_cost: searchCost({ approximate: false }),
      }),
    ]);

    const evidence = cellsByHead()["Costo de b\u00fasqueda"];
    expect(evidence).toContain("5 intentos");
    expect(evidence).not.toContain("Confianza");
  });
});

describe("the open link", () => {
  it("is a real anchor in the stage cell, before horizontal detail columns", () => {
    // It used to be addressed as `children[3]`, correct only while the
    // table had four columns. With the metric columns present that index
    // lands on the trade count, and the anchor would overwrite a
    // measurement.
    renderPage([report({ trade_count: 55, profit_factor: 0.6 })]);
    const row = document.querySelector("#index-body tbody tr");
    const stageCell = row.children[0];
    const anchor = stageCell.querySelector("a");
    expect(anchor).not.toBeNull();
    expect(anchor.getAttribute("href")).toBe(
      "cand-001/in-sample-20260803-120000.html",
    );
    expect(anchor.getAttribute("target")).toBe("_blank");
    expect(anchor.getAttribute("rel")).toBe("noopener");
    expect(anchor.textContent).toBe("in-sample");
    // The trade count is still where it belongs.
    expect(cellsByHead()["Ops."]).toBe("55");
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

describe("the metric legend", () => {
  /* It used to be five phrases in a run-on line under EVERY candidate
   * heading. The operator highlighted it in a screenshot and asked what
   * it was for, which is the reaction of someone who cannot tell it is a
   * key: it sat where a description of the CANDIDATE belongs, nothing
   * tied a phrase to a column, and it repeated on every group. */

  function heads() {
    return Array.from(document.querySelectorAll("#index-body thead th"));
  }

  /* The default fixture carries no metrics at all, which is the case the
   * columns are DROPPED for. These tests are about the columns, so they
   * have to ask for them. */
  function measured(overrides = {}) {
    return report({
      profit_factor: 1.05,
      return_to_max_drawdown: 0.22,
      max_drawdown_percent: 0.28,
      max_stagnation_days: 1770.0,
      trade_count: 126,
      ...overrides,
    });
  }

  it("attaches each expansion to the head it explains", () => {
    renderPage([measured()]);
    const byLabel = {};
    heads().forEach((th) => {
      byLabel[th.textContent] = th.getAttribute("title");
    });
    expect(byLabel["F. ganancia"]).toBe(
      "Factor de ganancia: bruto ganado / bruto perdido",
    );
    expect(byLabel["Estancam."]).toBe(
      "Estancamiento: días sin nuevo máximo de BALANCE",
    );
    expect(byLabel["Ops."]).toBe("Operaciones cerradas, no deals");
  });

  it("leaves the non-metric heads untouched", () => {
    /* Only an ABBREVIATION earns a tooltip. "Etapa" explains itself, and
     * a title on every head trains the reader to ignore all of them. */
    renderPage([measured()]);
    const plain = heads().filter((th) => th.textContent === "Etapa")[0];
    expect(plain.getAttribute("title")).toBeNull();
    expect(plain.classList.contains("abbr")).toBe(false);
  });

  it("states the page-level line once, not once per candidate", () => {
    renderPage([
      measured({ slug: "cand-a" }),
      measured({ slug: "cand-b" }),
      measured({ slug: "cand-c" }),
    ]);
    expect(document.querySelectorAll("#index-body .panel h2")).toHaveLength(3);
    const legend = document.getElementById("metric-legend");
    expect(legend.hidden).toBe(false);
    expect(legend.textContent).toContain("Qué mide cada columna");
    // And nowhere inside the groups.
    expect(document.getElementById("index-body").textContent).not.toContain(
      "Qué mide cada columna",
    );
  });

  it("stays hidden when nothing on the page carries a metric", () => {
    /* A key to columns that are not drawn is an instruction to hover
     * over something that is not there. */
    renderPage([report({ slug: "grid-only" })]);
    expect(document.getElementById("metric-legend").hidden).toBe(true);
    expect(heads().map((th) => th.textContent)).not.toContain("F. ganancia");
  });
});

describe("copy coverage", () => {
  it("never renders a missing copy key or an unsubstituted placeholder", () => {
    /* `?key` is `RTBFormat.label`'s documented fallback and it reaches
     * the operator verbatim. The same assertion on the backtest page
     * caught eight keys missing from its own fixture on the first run,
     * which is the other thing it is good for: it keeps these fixtures
     * honest as the page grows. */
    renderPage([
      report({ slug: "with-metrics", profit_factor: 1.05, trade_count: 126 }),
      report({ slug: "no-metrics" }),
    ]);
    const text = document.querySelector(".wrap").textContent;
    expect(text).not.toMatch(/\?[a-z][a-z_]{3,}/);
    expect(text).not.toMatch(/\{[a-z_]+\}/);
  });
});

describe("the legend across a live refresh", () => {
  /* THIS PAGE RENDERS TWICE: once from the embedded snapshot, then again
   * from `GET /reports` when a server is serving it. State that survives
   * from the first render into the second is the failure mode, and the
   * legend had it — `render()` has two exits and only one of them was
   * deciding. */

  function renderTwice(first, second) {
    document.body.innerHTML = SKELETON;
    document.getElementById("report-data").textContent = JSON.stringify({
      copy: COPY,
      generated_at: "2026-08-04 07:51:02",
      root: "reports",
      api_path: "../reports",
      reports: first,
    });
    /* `GET /reports` answers with a bare ARRAY, and `refresh()` refuses
     * anything else (`if (!Array.isArray(live)) throw`). Wrapping it in
     * an object would send this harness down the catch path and test the
     * SNAPSHOT instead of the refresh — silently, since both render. */
    vi.stubGlobal(
      "fetch",
      vi.fn(() => Promise.resolve({ ok: true, json: () => Promise.resolve(second) })),
    );
    globalThis.RTBFormat = new Function(`${FORMAT_JS}\nreturn RTBFormat;`)();
    new Function(PAGE_JS)();
    return flush();
  }

  /* `refresh()` chains two `.then`s over the `json()` promise, so a
   * single microtask tick lands before the second render. */
  function flush() {
    return Promise.resolve()
      .then(() => {})
      .then(() => {})
      .then(() => {})
      .then(() => {});
  }

  const measured = (slug) =>
    report({ slug, profit_factor: 1.05, trade_count: 126 });

  it("hides the legend when a refresh returns an empty listing", async () => {
    /* The early return for an empty listing skipped the legend
     * entirely, so a page that had shown it went on telling the reader
     * to hover over column headers that no longer existed. */
    await renderTwice([measured("cand-001")], []);
    expect(document.getElementById("index-count").textContent).toBe("0 informes");
    expect(document.getElementById("metric-legend").hidden).toBe(true);
  });

  it("hides the legend when a refresh returns only metric-less reports", async () => {
    await renderTwice([measured("cand-001")], [report({ slug: "grid-only" })]);
    expect(document.getElementById("metric-legend").hidden).toBe(true);
  });

  it("shows the legend when a refresh brings metrics the snapshot lacked", async () => {
    /* The other direction, which a hide-only fix would leave broken. */
    await renderTwice([report({ slug: "grid-only" })], [measured("cand-001")]);
    expect(document.getElementById("metric-legend").hidden).toBe(false);
  });
});


/* The blocks of one candidate panel, as `[title, rowCount]` pairs.
 *
 * Walks the panel's own children rather than querying `tbody tr` under
 * the section: a section holds BOTH tables, so a query scoped to it
 * counts every row twice over. Measured -- a first draft of this helper
 * reported 66 rows for each of two blocks that held 1 and 65. */
function blocksOf(panelIndex = 0) {
  const panel = document.querySelectorAll("#index-body .panel")[panelIndex];
  const kids = Array.from(panel.children);
  const blocks = [];
  kids.forEach((node, i) => {
    if (!node.classList.contains("blockhead")) return;
    const table = kids[i + 1] ? kids[i + 1].querySelector("table") : null;
    blocks.push([
      node.querySelector("h3").textContent,
      table ? table.querySelectorAll("tbody tr").length : 0,
      node.querySelector("p").textContent,
    ]);
  });
  return blocks;
}

describe("pipeline stages and exploration are different claims", () => {
  it("draws them as two blocks, the gated one first", () => {
    /* THE WHOLE POINT. One candidate on this machine had 66 reports of
     * which exactly ONE was a pipeline stage, and a single table made 65
     * hand-named tanteos look like evidence. */
    renderPage([
      report({ name: "a.html", stage: "in-sample", kind: "pipeline" }),
      report({ name: "b.html", stage: "sig-long-only", kind: "exploratory" }),
      report({ name: "c.html", stage: "trendfilter-sma50", kind: "exploratory" }),
    ]);
    const blocks = blocksOf();
    expect(blocks.map((b) => [b[0], b[1]])).toEqual([
      ["Del pipeline", 1],
      ["Exploración", 2],
    ]);
  });

  it("omits a block that has nothing in it", () => {
    /* A candidate driven straight through the pipeline has no
     * exploratory runs, and an empty heading there is noise. */
    renderPage([report({ stage: "in-sample", kind: "pipeline" })]);
    expect(blocksOf().map((b) => b[0])).toEqual(["Del pipeline"]);
  });

  it("falls back to the stage name when the payload carries no kind", () => {
    /* THE DEFECT THIS CAUGHT. The page fetches a live listing, and an
     * `rtb.api` process older than this page sends no `kind` at all.
     * Treating absent as `"exploratory"` put every gated stage in the
     * exploratory block, so a candidate driven cleanly through the whole
     * pipeline displayed as nine hand-driven tanteos. Seen in a real
     * screenshot before it was fixed. */
    renderPage([
      report({ name: "a.html", stage: "in-sample", kind: undefined }),
      report({ name: "b.html", stage: "monte-carlo", kind: undefined }),
      report({ name: "c.html", stage: "sig-long-only", kind: undefined }),
    ]);
    expect(blocksOf().map((b) => [b[0], b[1]])).toEqual([
      ["Del pipeline", 2],
      ["Exploración", 1],
    ]);
  });

  it("files the terminal summary in the gated block without a kind", () => {
    /* `approved-for-demo` is the stage the operator asked for by name and
     * the one page that summarises a whole approved candidate. It reached
     * the reserved set later than the other seven, so it is the entry the
     * page's own copy of that list was most likely to be missing — and
     * missing it would have put the summary beside hand-driven tanteos,
     * exactly where nobody looks for it. */
    renderPage([
      report({ name: "a.html", stage: "approved-for-demo", kind: undefined }),
      report({ name: "b.html", stage: "sig-long-only", kind: undefined }),
    ]);
    expect(blocksOf().map((b) => [b[0], b[1]])).toEqual([
      ["Del pipeline", 1],
      ["Exploración", 1],
    ]);
  });

  it("files true walk-forward evidence in the gated block without a kind", () => {
    renderPage([
      report({ name: "a.html", stage: "true-walk-forward", kind: undefined }),
      report({ name: "b.html", stage: "sig-long-only", kind: undefined }),
    ]);
    expect(blocksOf().map((b) => [b[0], b[1]])).toEqual([
      ["Del pipeline", 1],
      ["Exploración", 1],
    ]);
  });

  it("classifies on `kind`, never on the stage name", () => {
    /* A loose run stamped `in-sample` carries a name the reserved set
     * accepts and a provenance that contradicts it. The server already
     * resolved that; the page must not re-decide it here, or the two
     * rules drift. */
    renderPage([report({ stage: "in-sample", kind: "exploratory" })]);
    expect(blocksOf().map((b) => b[0])).toEqual(["Exploración"]);
  });

  it("states the search cost beside the search", () => {
    /* A best-of-N is a MAXIMUM OVER N DRAWS and rises with N alone. The
     * median is what says whether the neighbourhood is a plateau or the
     * one lucky cell. */
    renderPage([
      report({ name: "a.html", kind: "exploratory", profit_factor: 2.91 }),
      report({ name: "b.html", kind: "exploratory", profit_factor: 1.03 }),
      report({ name: "c.html", kind: "exploratory", profit_factor: 0.8 }),
    ]);
    const note = blocksOf()[0][2];
    expect(note).toContain("3 corridas");
    expect(note).toContain("Mejor 2,91");
    expect(note).toContain("MEDIANO 1,03");
    expect(note).toContain("2 de 3");
  });

  it("takes the median of an even count as the midpoint of the two", () => {
    renderPage([
      report({ name: "a.html", kind: "exploratory", profit_factor: 1.0 }),
      report({ name: "b.html", kind: "exploratory", profit_factor: 2.0 }),
    ]);
    expect(blocksOf()[0][2]).toContain("MEDIANO 1,50");
  });

  it("counts only the runs that carry a profit factor", () => {
    /* `measured` is not `n`. A block of five runs where two have no
     * sidecar is a search of five whose SHAPE is known for three, and
     * saying "2 de 5 por encima de 1" would understate the share. */
    renderPage([
      report({ name: "a.html", kind: "exploratory", profit_factor: 1.5 }),
      report({ name: "b.html", kind: "exploratory", profit_factor: 1.2 }),
      report({ name: "c.html", kind: "exploratory" }),
    ]);
    const note = blocksOf()[0][2];
    expect(note).toContain("3 corridas");
    expect(note).toContain("2 de 2");
  });

  it("falls back to the block note when nothing carries a profit factor", () => {
    renderPage([report({ kind: "exploratory" })]);
    expect(blocksOf()[0][2]).toBe("Corridas a mano; no gatean nada.");
  });

  it("never leaves a placeholder unsubstituted", () => {
    /* `String.replace` with a text pattern replaces only the FIRST
     * occurrence, and a first draft of `index_search_cost` used `{n}`
     * three times -- the last two reached the page verbatim. */
    renderPage([
      report({ name: "a.html", kind: "exploratory", profit_factor: 2.91 }),
      report({ name: "b.html", stage: "in-sample", kind: "pipeline" }),
    ]);
    expect(document.getElementById("index-body").textContent).not.toMatch(
      /\{[a-z_]+\}/,
    );
  });
});

/* THE HEADING AND THE VARIANT COLUMN.
 *
 * The heading used to be the slug alone, so one idea appeared as two
 * adjacent groups differing by a single `c` -- the design's smoke and
 * diagnostic runs, and the candidate's measurements. An operator
 * reading the index asked why the same thing was listed twice. */
describe("what a group says it is", () => {
  beforeEach(() => {
    document.body.innerHTML = "";
  });

  it("titles a group by what it is and keeps the id underneath", () => {
    renderPage([
      report({
        slug: "20260805-eurusd-h4-turtle-donchian-c001",
        title: "EURUSD H4 · turtle-donchian",
        phase: "candidate",
      }),
    ]);
    const heading = document.querySelector("section.panel h2");
    expect(heading.textContent).toContain("EURUSD H4 · turtle-donchian");
    /* The id is the identity every other surface keys on. A title that
     * REPLACED it would make the page useless for looking a directory
     * up. */
    expect(document.getElementById("index-body").textContent).toContain(
      "20260805-eurusd-h4-turtle-donchian-c001",
    );
  });

  it("tells the two phases of one idea apart", () => {
    renderPage([
      report({
        slug: "20260805-eurusd-h4-turtle-donchian-001",
        name: "smoke-20260805-100000.html",
        stage: "smoke",
        title: "EURUSD H4 · turtle-donchian",
        phase: "design",
      }),
      report({
        slug: "20260805-eurusd-h4-turtle-donchian-c001",
        title: "EURUSD H4 · turtle-donchian",
        phase: "candidate",
      }),
    ]);
    const badges = [...document.querySelectorAll("section.panel h2 .tag")];
    expect(badges).toHaveLength(2);
    expect(badges.map((b) => b.textContent)).toEqual(
      expect.arrayContaining(["Diseño", "Candidato"]),
    );
    /* THE BADGE MUST BE SEPARATED FROM THE TITLE AND STYLED.
     * A first version appended a <span class="badge phase-..."> straight
     * onto the heading text: no separator, and no stylesheet rule for
     * either class, so the heading rendered as one unbroken run --
     * `EURUSD H4 · turtle-donchianDiseño`. `textContent` concatenates
     * either way, which is why the first version of THIS test could not
     * see it. Assert the structure, not the string. */
    badges.forEach((badge) => {
      expect(badge.previousSibling.textContent.endsWith(" ")).toBe(true);
      expect(badge.classList.contains("tag")).toBe(true);
    });
  });

  it("falls back to the slug when the id predates the convention", () => {
    renderPage([report({ slug: "rsi2-connors-d1-c001", title: null, phase: "candidate" })]);
    expect(document.querySelector("section.panel h2").textContent).toContain(
      "rsi2-connors-d1-c001",
    );
  });

  it("draws the variant column only where something was varied", () => {
    renderPage([
      report({
        name: "in-sample-ec50-20260805-120000.html",
        stage: "in-sample-ec50",
        stage_base: "in-sample",
        variant: "ec50",
        kind: "exploratory",
      }),
    ]);
    const text = document.getElementById("index-body").textContent;
    expect(text).toContain("Variante");
    expect(text).toContain("ec50");
    /* The Etapa cell shows the BASE, which is the readable half. */
    expect(text).toContain("in-sample");
  });

  it("omits the variant column when nothing was varied", () => {
    renderPage([report({ stage: "in-sample", kind: "pipeline" })]);
    expect(document.getElementById("index-body").textContent).not.toContain(
      "Variante",
    );
  });

  /* THE FALLBACK MUST NOT PROMOTE. `stage` now carries the reserved name
   * with the variation split off it, so matching the stage alone would
   * answer "pipeline" for a hand-driven tanteo. This path runs whenever
   * an `rtb.api` older than the page sends no `kind` at all. */
  it("keeps a variant exploratory when the server sent no kind", () => {
    renderPage([
      report({
        name: "in-sample-ec50-20260805-120000.html",
        stage: "in-sample-ec50",
        stage_base: "in-sample",
        variant: "ec50",
        kind: undefined,
      }),
    ]);
    expect(document.getElementById("index-body").textContent).toContain(
      "Exploración",
    );
    expect(document.getElementById("index-body").textContent).not.toContain(
      "Del pipeline",
    );
  });
});

/* T4.2: the Monte Carlo distribution in place, read only from the row. */
const MC_COPY = {
  mc_dist_title: "Distribución simulada de métricas",
  mc_dist_note: "nota de colas",
  mc_dist_basis_note: "nota de base",
  mc_dist_original_note: "nota de original",
  mc_dist_not_recorded: "Distribución no registrada",
  mc_dist_malformed: "La distribución registrada no cumple su formato",
  mc_dist_row_original: "Secuencia original",
  mc_dist_row_worst: "Peor observado",
  mc_dist_row_coverage: "Simulaciones definidas / evaluadas",
  mc_dist_level: "Nivel",
  mc_dist_unavailable: "No disponible",
  mc_dist_m_net_profit: "Beneficio neto",
  mc_dist_m_profit_factor: "Factor de beneficio",
  mc_dist_reason_no_losing_trades: "sin operaciones perdedoras",
  mc_dist_currency_unknown: "divisa no documentada",
  mc_dist_context: "Contexto",
  mc_dist_simulations: "Simulaciones",
  mc_dist_capital: "Capital inicial registrado",
  mc_dist_capital_reference: "Capital de referencia (criterio heredado)",
  mc_dist_basis_note_reference: "nota de base de referencia",
  mc_dist_m_net_profit_pct: "Beneficio neto (% capital inicial)",
  mc_dist_m_net_profit_pct_reference: "Beneficio neto (% capital de referencia)",
  mc_dist_ruin: "Frecuencia de ruina simulada",
  mc_dist_prob_negative: "Terminan en negativo",
  mc_dist_policy: "Política de riesgo congelada",
  mc_dist_policy_none: "Sin política",
  mc_dist_policy_max_drawdown_pct: "Drawdown máximo permitido",
  mc_dist_policy_drawdown_percentile: "Percentil de drawdown evaluado",
  mc_dist_policy_min_profit_p10_pct: "Beneficio neto P10 mínimo (% capital inicial)",
  mc_dist_policy_ruin_enabled: "Límite de ruina",
  mc_dist_policy_ruin_critical_loss_pct: "Pérdida crítica (% capital inicial)",
  mc_dist_policy_ruin_max_frequency_pct: "Frecuencia máxima de ruina (% simulaciones)",
  mc_dist_cost: "Estrés de costos congelado",
  mc_dist_cost_none: "Sin estrés de costos declarado.",
  mc_dist_yes: "sí",
  mc_dist_no: "no",
};

const LEVELS = [50, 60, 70, 80, 90, 92, 95, 97, 98, 99];

function mcMetric(name, unit, tail, overrides = {}) {
  return {
    name, unit, tail, original: 12.5, original_unavailable_reason: null,
    quantiles: LEVELS.map((level) => (tail === "lower" ? 100 - level : level)),
    worst_observed: tail === "lower" ? -1 : 100, evaluated: 4, defined: 4, unavailable: 0,
    unavailable_reasons: {}, ...overrides,
  };
}

function monteCarlo(overrides = {}) {
  return {
    status: "recorded", version: 1, n_simulations: 4, currency: "USD",
    risk_of_ruin: 0.25, prob_end_negative: 0.5,
    risk_policy: { version: 1, max_drawdown_pct: 35, drawdown_percentile: 90,
      min_profit_p10_pct: -30, ruin_enabled: false,
      ruin_critical_loss_pct: null, ruin_max_frequency_pct: null },
    cost_stress: { declaration: { source: "<img src=x onerror=alert(1)>" },
      coverage: { trades: 3 }, limitations: ["not_a_historical_reconstruction"] },
    distribution: {
      version: 1, levels: LEVELS, capital: { amount: 1000, basis: "initial_capital" },
      metrics: [
        mcMetric("net_profit", "account_currency", "lower"),
        mcMetric("profit_factor", "ratio", "lower", {
          original: null, original_unavailable_reason: "no_losing_trades",
          quantiles: LEVELS.map(() => null), worst_observed: null, defined: 0, unavailable: 4,
          unavailable_reasons: { no_losing_trades: 4 } }),
      ],
    },
    ...overrides,
  };
}

function renderWithCopy(reports) {
  document.body.innerHTML = SKELETON;
  document.getElementById("report-data").textContent = JSON.stringify({
    copy: { ...COPY, ...MC_COPY }, generated_at: "2026-08-04 07:51:02", root: "reports",
    api_path: "../reports", reports,
  });
  globalThis.RTBFormat = new Function(`${FORMAT_JS}\nreturn RTBFormat;`)();
  new Function(PAGE_JS)();
}

function mcReport(overrides = {}) {
  return report({ name: "monte-carlo-20260803-130000.html", stage: "monte-carlo",
    stage_base: "monte-carlo", url: "cand-001/monte-carlo-20260803-130000.html", ...overrides });
}

describe("the Monte Carlo distribution in the catalogue", () => {
  it("draws the stored table with levels, original, worst observed and coverage", () => {
    renderWithCopy([mcReport({ monte_carlo: monteCarlo() })]);
    const details = document.querySelector("details.mc-distribution");
    expect(details.open).toBe(true);
    const rows = Array.from(details.querySelectorAll(".mc-distribution-table tbody tr"))
      .map((tr) => Array.from(tr.children).map((cell) => cell.textContent));
    expect(rows.map((row) => row[0])).toEqual([
      "Secuencia original", ...LEVELS.map((level) => `${level} %`), "Peor observado",
      "Simulaciones definidas / evaluadas",
    ]);
    const heads = Array.from(details.querySelectorAll("thead th")).map((th) => th.textContent);
    expect(heads).toEqual(["Nivel", "Beneficio neto (USD)", "Factor de beneficio"]);
    expect(rows[10][1]).toBe("1,00");
    expect(rows[11][1]).toBe("-1,00");
    expect(rows[0][2]).toBe("No disponible");
    expect(rows[12][2]).toBe("0 / 4 (4 sin operaciones perdedoras)");
    expect(details.textContent).toContain("Drawdown máximo permitido");
    expect(details.textContent).toContain("25,00 %");
  });

  it("renders hostile recorded text as text, never markup", () => {
    renderWithCopy([mcReport({ monte_carlo: monteCarlo() })]);
    const details = document.querySelector("details.mc-distribution");
    expect(details.querySelector("img")).toBeNull();
    expect(details.textContent).toContain("<img src=x onerror=alert(1)>");
  });

  it("names an unknown currency instead of defaulting one", () => {
    renderWithCopy([mcReport({ monte_carlo: monteCarlo({ currency: null }) })]);
    const heads = Array.from(document.querySelectorAll("details.mc-distribution thead th"))
      .map((th) => th.textContent);
    expect(heads[1]).toBe("Beneficio neto (divisa no documentada)");
  });

  it("says not recorded for an older Monte Carlo row and malformed for a corrupt one", () => {
    renderWithCopy([
      mcReport(),
      mcReport({ name: "monte-carlo-20260803-140000.html", monte_carlo: { status: "malformed" } }),
    ]);
    const notes = Array.from(document.querySelectorAll("details.mc-distribution"))
      .map((node) => node.textContent);
    expect(notes.some((text) => text.includes("Distribución no registrada"))).toBe(true);
    expect(document.querySelector("details.mc-distribution [role=alert]").textContent)
      .toContain("no cumple su formato");
    expect(document.querySelectorAll("details.mc-distribution table")).toHaveLength(0);
  });

  // T8: only a declared policy guarantees the evidenced opening capital; a legacy row
  // (no frozen policy) names the amount it used as a reference, never as recorded.
  it.each([
    ["declared", {}, "Capital inicial registrado", "nota de base", "Beneficio neto (% capital inicial)"],
    ["legacy", { risk_policy: null }, "Capital de referencia (criterio heredado)",
      "nota de base de referencia", "Beneficio neto (% capital de referencia)"],
  ])("labels the %s calculation capital honestly", (_kind, overrides, label, note, head) => {
    const recorded = monteCarlo(overrides);
    recorded.distribution.metrics.push(mcMetric("net_profit_pct", "percent_of_initial_capital", "lower"));
    renderWithCopy([mcReport({ monte_carlo: recorded })]);
    const details = document.querySelector("details.mc-distribution");
    const pairs = Object.fromEntries(Array.from(details.querySelectorAll("th[scope=row]"))
      .map((th) => [th.textContent, th.nextElementSibling.textContent]));
    expect(pairs[label]).toBe("1.000,00 USD");
    expect(Object.keys(pairs).filter((key) => key.startsWith("Capital"))).toEqual([label]);
    expect(Array.from(details.querySelectorAll("p.note")).map((p) => p.textContent)).toContain(note);
    expect(Array.from(details.querySelectorAll("thead th")).map((th) => th.textContent)[3]).toBe(head);
    expect(Array.from(details.querySelectorAll("tbody tr"))[1].children[3].textContent).toBe("50,00 %");
  });

  it("adds nothing to a block without a Monte Carlo run", () => {
    renderWithCopy([report()]);
    expect(document.querySelector("details.mc-distribution")).toBeNull();
  });
});

/* T4.4: the retained cost record reads as labelled evidence, not raw keys. */
const COST_COPY = {
  mc_cost_source: "Fuente",
  mc_cost_observed: "Observado (UTC)",
  mc_cost_valid: "Vigencia (fechas del servidor)",
  mc_cost_currency: "Moneda de la cuenta",
  mc_cost_spread: "Puntos de spread adicionales por operación (mín.–máx.)",
  mc_cost_swap: "Swap adicional por lote y noche de cargo (mín.–máx.)",
  mc_cost_cutoff: "Corte de rollover (hora del servidor)",
  mc_cost_multipliers: "Multiplicadores por día del corte (lunes a domingo)",
  mc_cost_trades: "Operaciones cubiertas",
  mc_cost_charged: "Operaciones con noches de cargo",
  mc_cost_nights: "Noches de cargo ponderadas",
  mc_cost_lot_nights: "Lotes × noches de cargo",
  mc_cost_calc_mode: "Modo de cálculo del símbolo (observación actual)",
  mc_cost_profit_currency: "Moneda de beneficio (observación actual)",
  mc_cost_profile: "Perfil de ejecución vinculado",
  mc_cost_limitations: "Límites del modelo",
  mc_cost_lim_not_a_historical_reconstruction: "No es una reconstrucción del historial de spread ni de swap.",
  mc_cost_unit_points: "puntos por operación",
  mc_cost_unit_swap: "{currency} por lote y noche de cargo",
  mc_cost_weekdays: "lunes,martes,miércoles,jueves,viernes,sábado,domingo",
  mc_cost_clock: "Base horaria del corte",
  mc_cost_version: "Versión del formato de costos",
  mc_cost_model: "Modelo de costo",
  mc_cost_unlabelled: "Dato registrado sin etiqueta",
};

/* FX5: the retained exact-close conversion, summarized from its own metadata. */
const CONVERSION_COPY = {
  mc_cost_conv_currencies: "Conversión del costo (beneficio → cuenta)",
  mc_cost_conv_route: "Ruta de conversión (tramo y precio usado)",
  mc_cost_conv_side_ask: "ask",
  mc_cost_conv_side_bid_inverse: "1/bid",
  mc_cost_conv_policy: "Cotización aplicada en cada cierre",
  mc_cost_conv_quote_latest_at_or_before_close: "última registrada al cierre o antes, como máximo {seconds} s antes",
  mc_cost_conv_fill_none_outside_evidence_window: "sin relleno fuera de la ventana de evidencia",
  mc_cost_conv_evidence: "Evidencia de conversión (sha256)",
  mc_cost_conv_trades: "Operaciones convertidas",
  mc_cost_lim_extra_spread_converted_at_close_quote_only: "Solo se convierte el spread adicional, con la cotización vigente al cierre de cada operación.",
};

function conversionRecord(route, overrides = {}) {
  return costRecord({
    model: "additional_adverse_cost_v2",
    instrument: { account_currency: "USD", currency_profit: "JPY", trade_calc_mode: 0,
      profile_sha256: "f".repeat(64) },
    limitations: ["not_a_historical_reconstruction", "extra_spread_converted_at_close_quote_only"],
    conversion: {
      evidence_sha256: "a".repeat(64),
      policy: { version: 1, quote: "latest_at_or_before_close", max_quote_age_seconds: 60,
        pay_profit_currency: "ask_for_profit_base_leg_and_one_over_bid_for_inverse_leg",
        forward_fill: "none_outside_evidence_window" },
      route,
      trades: [{ close_utc: "2020-03-02T11:00:00Z", rate: 0.008,
        legs: [{ symbol: "USDJPY", side: "bid_inverse", quote_time_utc: "2020-03-02T10:59:30Z", price: 125 }] }],
      converted_trades: 1,
      ...overrides,
    },
  });
}

const conversionLeg = (symbol, base, profit, side) => ({ symbol, currency_base: base, currency_profit: profit, side });

describe("FX5 the retained conversion in the catalogue is a compact summary", () => {
  const ROUTE = "Ruta de conversión (tramo y precio usado)";

  it("names currencies, route side, quote policy, evidence and count", () => {
    const { details, facts } = costFacts(conversionRecord([conversionLeg("USDJPY", "USD", "JPY", "bid_inverse")]));
    expect(facts["Conversión del costo (beneficio → cuenta)"]).toBe("JPY → USD");
    expect(facts[ROUTE]).toBe("USDJPY (USD/JPY, 1/bid)");
    expect(facts["Cotización aplicada en cada cierre"]).toBe(
      "última registrada al cierre o antes, como máximo 60 s antes; sin relleno fuera de la ventana de evidencia");
    expect(facts["Evidencia de conversión (sha256)"]).toBe("a".repeat(64));
    expect(facts["Operaciones convertidas"]).toBe("1");
    expect(details.textContent).not.toContain("2020-03-02T10:59:30Z");
    expect(Object.keys(facts).some((key) => key.includes("conversion"))).toBe(false);
    const items = [...details.querySelectorAll("li")].map((li) => li.textContent);
    expect(items).toContain("Solo se convierte el spread adicional, con la cotización vigente al cierre de cada operación.");
  });

  it("reads direct and suffixed cross legs from metadata", () => {
    expect(costFacts(conversionRecord([conversionLeg("EURUSD.m", "EUR", "USD", "ask")])).facts[ROUTE])
      .toBe("EURUSD.m (EUR/USD, ask)");
    expect(costFacts(conversionRecord([conversionLeg("USDCAD.x", "USD", "CAD", "bid_inverse"),
      conversionLeg("GBPUSD.x", "GBP", "USD", "ask")])).facts[ROUTE])
      .toBe("USDCAD.x (USD/CAD, 1/bid) × GBPUSD.x (GBP/USD, ask)");
  });

  it("keeps hostile symbols as text and unknown conversion fields visible", () => {
    const { details, facts } = costFacts(conversionRecord(
      [conversionLeg("<img src=x onerror=alert(1)>", "USD", "JPY", "sideways")], { future_key: "kept" }));
    expect(details.querySelector("img")).toBeNull();
    expect(facts[ROUTE]).toBe("<img src=x onerror=alert(1)> (USD/JPY, sideways)");
    expect(facts["Dato registrado sin etiqueta · conversion.future_key"]).toBe("kept");
  });

  it("adds no conversion row to a same-currency record", () => {
    const { facts } = costFacts(costRecord());
    expect(Object.keys(facts)).not.toContain(ROUTE);
  });

  // Independent-verification regressions (FX5): an unexpected shape stays visible.
  const probeRecord = () => conversionRecord([conversionLeg("USDJPY", "USD", "JPY", "bid_inverse")]);
  const probeNode = (cost) => costFacts(cost).details;

  it.each(["leg-key", "quote", "forward_fill", "side", "evidence_sha256",
    "converted_trades", "toString", "array-leg"])("FX5 retains %s", (key) => {
    const cost = probeRecord(), c = cost.conversion, marker = "FX5-KEEP-ME";
    if (key === "leg-key") c.route[0].broker_note = marker;
    else if (key === "array-leg") c.route = [[marker]];
    else if (key === "toString") c.policy[key] = marker;
    else if (["quote", "forward_fill"].includes(key)) c.policy[key] = { custom: marker };
    else if (key === "side") c.route[0].side = { custom: marker };
    else c[key] = { custom: marker };
    expect(probeNode(cost).textContent).toContain(marker);
  });
});

function costRecord(overrides = {}) {
  return {
    model: "additional_adverse_cost_v1",
    declaration: {
      version: 1, account_currency: "USD", spread_extra_points_min: 1,
      spread_extra_points_max: 3, swap_extra_per_lot_night_min: 0.1,
      swap_extra_per_lot_night_max: 0.4, clock_basis: "broker_server", rollover_cutoff: "00:00",
      cutoff_weekday_multipliers: [1, 1, 1, 3, 1, 0, 0], valid_from: "2015-01-01",
      valid_to: "2030-12-31", source: "<img src=x onerror=alert(1)>",
      observed_at_utc: "2015-01-01T00:00:00Z",
    },
    instrument: { account_currency: "USD", currency_profit: "USD", trade_calc_mode: 0,
      profile_sha256: "f".repeat(64) },
    coverage: { trades: 180, covered_trades: 180, charged_trades: 60,
      total_charge_nights: 75, total_lot_charge_nights: 7.5 },
    limitations: ["not_a_historical_reconstruction", "future_limit_code"],
    ...overrides,
  };
}

function costFacts(record) {
  document.body.innerHTML = SKELETON;
  document.getElementById("report-data").textContent = JSON.stringify({
    copy: { ...COPY, ...MC_COPY, ...COST_COPY, ...CONVERSION_COPY }, generated_at: "2026-08-04 07:51:02",
    root: "reports", api_path: "../reports",
    reports: [mcReport({ monte_carlo: monteCarlo({ cost_stress: record }) })],
  });
  globalThis.RTBFormat = new Function(`${FORMAT_JS}\nreturn RTBFormat;`)();
  new Function(PAGE_JS)();
  const details = document.querySelector("details.mc-distribution");
  const facts = {};
  details.querySelectorAll("th[scope=row]").forEach((th) => { facts[th.textContent] = th.nextElementSibling.textContent; });
  return { details, facts };
}

describe("the retained cost record in the catalogue is readable", () => {
  it("labels every declared value with its unit and the weekday order", () => {
    const { facts } = costFacts(costRecord());
    expect(facts["Puntos de spread adicionales por operación (mín.–máx.)"]).toBe("1 – 3 puntos por operación");
    expect(facts["Swap adicional por lote y noche de cargo (mín.–máx.)"]).toBe("0,1 – 0,4 USD por lote y noche de cargo");
    expect(facts["Multiplicadores por día del corte (lunes a domingo)"]).toBe(
      "lunes ×1 · martes ×1 · miércoles ×1 · jueves ×3 · viernes ×1 · sábado ×0 · domingo ×0");
    expect(facts["Vigencia (fechas del servidor)"]).toBe("2015-01-01 .. 2030-12-31");
    expect(facts["Operaciones cubiertas"]).toBe("180 / 180");
    expect(facts["Perfil de ejecución vinculado"]).toBe("f".repeat(64));
    expect(facts["Base horaria del corte"]).toBe("broker_server");
    for (const raw of ["spread_extra_points_min", "cutoff_weekday_multipliers", "covered_trades"]) {
      expect(Object.keys(facts)).not.toContain(raw);
    }
  });

  it("explains known limitations and keeps unknown codes and fields as evidence", () => {
    const { details, facts } = costFacts(costRecord({
      declaration: { ...costRecord().declaration, future_field: "kept" },
    }));
    const items = [...details.querySelectorAll("li")].map((li) => li.textContent);
    expect(items).toContain("No es una reconstrucción del historial de spread ni de swap.");
    expect(items).toContain("future_limit_code");
    expect(facts["Dato registrado sin etiqueta · future_field"]).toBe("kept");
  });

  it("keeps a hostile source as text", () => {
    const { details, facts } = costFacts(costRecord());
    expect(details.querySelector("img")).toBeNull();
    expect(facts.Fuente).toBe("<img src=x onerror=alert(1)>");
  });
});


describe("column explanations are visible and accessible (S6)", () => {
  const measured = (o = {}) => report({ profit_factor: 1.2, trade_count: 40, ...o });

  it("lists every metric definition from the same copy keys the heads use", () => {
    renderPage([measured()]);
    const defs = document.getElementById("metric-definitions");
    expect(defs.hidden).toBe(false);
    expect(defs.textContent).toContain("Qué mide cada columna");
    const terms = Array.from(defs.querySelectorAll("dt")).map((n) => n.textContent);
    const meanings = Array.from(defs.querySelectorAll("dd")).map((n) => n.textContent);
    expect(terms).toEqual(["F. ganancia", "RR/DD máx", "DD máx %", "Estancam.", "Ops."]);
    expect(meanings).toContain("Estancamiento: días sin nuevo máximo de BALANCE");
    expect(meanings).toContain("Operaciones cerradas, no deals");
  });

  it("ties each abbreviated head to its definition and keeps the title", () => {
    renderPage([measured()]);
    const th = Array.from(document.querySelectorAll("#index-body thead th")).find(
      (n) => n.textContent === "Ops.",
    );
    expect(th.getAttribute("title")).toBe("Operaciones cerradas, no deals");
    const target = document.getElementById(th.getAttribute("aria-describedby"));
    expect(target.textContent).toBe("Operaciones cerradas, no deals");
    expect(document.getElementById("metric-definitions").contains(target)).toBe(true);
  });

  it("hides the definitions when no run carries metrics", () => {
    renderPage([report({ slug: "grid-only" })]);
    expect(document.getElementById("metric-definitions").hidden).toBe(true);
  });
});

describe("the stage and origin filter (S6)", () => {
  const rows = () => [
    report({ slug: "a", stage: "in-sample", stage_base: "in-sample", kind: "pipeline" }),
    report({ slug: "a", name: "m.html", stage: "monte-carlo", stage_base: "monte-carlo", kind: "pipeline" }),
    report({ slug: "b", name: "x.html", stage: "tanteo", stage_base: "tanteo", kind: "exploratory" }),
  ];
  const pick = (id, value) => {
    const select = document.getElementById(id);
    select.value = value;
    select.dispatchEvent(new Event("change", { bubbles: true }));
  };
  const links = () =>
    Array.from(document.querySelectorAll("#index-body tbody tr a")).map((a) => a.textContent);

  it("offers only the values present, with Todas selected by default", () => {
    renderPage(rows());
    const options = Array.from(document.getElementById("filter-stage").options);
    expect(options.map((o) => o.textContent)).toEqual(["Todas", "in-sample", "monte-carlo", "tanteo"]);
    expect(document.getElementById("filter-stage").value).toBe("");
    expect(links()).toHaveLength(3);
  });

  it("keeps each filter label and its select together when the controls wrap", () => {
    renderPage(rows());
    for (const [id, text] of [["filter-stage", "Etapa"], ["filter-kind", "Origen"]]) {
      const label = document.getElementById(id).closest("label");
      expect(label, id).not.toBeNull();
      expect(label.textContent).toContain(text);
    }
  });

  it("filters by stage and states how many are shown", () => {
    renderPage(rows());
    pick("filter-stage", "monte-carlo");
    expect(links()).toEqual(["monte-carlo"]);
    expect(document.getElementById("filter-summary").textContent).toBe("Mostrando 1 de 3 informes.");
    expect(document.getElementById("index-count").textContent).toBe("3 informes");
  });

  it("filters by origin", () => {
    renderPage(rows());
    pick("filter-kind", "exploratory");
    expect(links()).toEqual(["tanteo"]);
  });

  it("says an empty result is a filter result and clears it on request", () => {
    renderPage(rows());
    pick("filter-stage", "tanteo");
    pick("filter-kind", "pipeline");
    const absent = document.querySelector("#index-body .absent");
    expect(absent.textContent).toContain("ocultos por este filtro");
    expect(absent.textContent).not.toBe("sin informes");
    const clear = document.querySelector("#index-body button");
    expect(clear.textContent).toBe("Limpiar filtros");
    clear.click();
    expect(links()).toHaveLength(3);
    expect(document.getElementById("filter-stage").value).toBe("");
  });

  it("draws no filter for an empty directory", () => {
    renderPage([]);
    expect(document.getElementById("filter-stage")).toBeNull();
  });
});

/* ---------- slice 3 unit U1: masthead tiles, provenance chip, table idiom (I1, I2, S31) ---------- */

const TOKENS_CSS = readFileSync(join(REPORT, "shared", "tokens.css"), "utf-8");
const BASE_CSS = readFileSync(join(REPORT, "shared", "base.css"), "utf-8");
const PAGE_CSS = readFileSync(join(REPORT, "index", "page.css"), "utf-8");

function tiles() {
  return Array.from(document.querySelectorAll('#index-kpis .kpi:not([aria-hidden="true"])')).map((tile) => [
    tile.querySelector(".k").textContent,
    tile.querySelector(".v").textContent,
  ]);
}

function tileRows() {
  return [
    report({ slug: "a-001", name: "a1.html", stage: "in-sample", generated_at: "2026-08-03 12:00:00" }),
    report({ slug: "a-001", name: "a2.html", stage: "smoke", generated_at: "2026-08-04 09:30:00" }),
    report({ slug: "b-001", name: "b1.html", stage: "out-of-sample", generated_at: "2026-08-01 08:00:00" }),
    report({ slug: "a-001", name: "a3.html", stage: "tanteo", kind: "exploratory", generated_at: "2026-08-02 10:00:00" }),
    report({ slug: "b-001", name: "b2.html", stage: "tanteo-2", kind: "exploratory", generated_at: "2026-08-03 18:45:10" }),
  ];
}

describe("the masthead tiles are counts of the rows the page holds (I1)", () => {
  it("states the totals with labels taken from the existing copy", () => {
    renderPage(tileRows());
    expect(tiles()).toEqual([
      ["informes", "5"],
      ["Del pipeline", "3"],
      ["Exploración", "2"],
      ["Candidatos", "0"],
      ["Generado", "2026-08-04 09:30:00"],
    ]);
  });

  it("S30: counts distinct candidates, not reports or design-only groups", () => {
    renderPage([
      report({ slug: "candidate-a", phase: "candidate" }),
      report({ slug: "candidate-a", phase: "candidate", name: "second.html" }),
      report({ slug: "candidate-a", phase: "candidate", name: "third.html" }),
      report({ slug: "candidate-b", phase: "candidate" }),
      report({ slug: "design-only", phase: "design" }),
    ]);
    expect(tiles()).toHaveLength(5);
    expect(tiles().map(([, value]) => value)).toContain("2");
    expect(tiles()[3]).toEqual(["Candidatos", "2"]);
  });

  it("S45: the candidate count covers the whole listing, not the filtered one", () => {
    renderPage([
      report({ slug: "candidate-a", phase: "candidate" }),
      report({ slug: "candidate-b", phase: "candidate", kind: "exploratory", stage: "tanteo" }),
    ]);
    const select = document.getElementById("filter-kind");
    select.value = "exploratory";
    select.dispatchEvent(new Event("change"));
    expect(tiles()[3]).toEqual(["Candidatos", "2"]);
  });

  it("uses the singular count label for one report", () => {
    renderPage([report()]);
    expect(tiles()[0]).toEqual(["informe", "1"]);
  });

  it("counts the whole listing, not the filtered one", () => {
    renderPage(tileRows());
    const select = document.getElementById("filter-kind");
    select.value = "exploratory";
    select.dispatchEvent(new Event("change"));
    expect(tiles()[0]).toEqual(["informes", "5"]);
    expect(tiles()[1]).toEqual(["Del pipeline", "3"]);
  });

  it("falls back to the name rule for a row without a kind", () => {
    renderPage([
      report({ kind: undefined, stage: "in-sample" }),
      report({ kind: undefined, stage: "sig-long-only", name: "x.html" }),
    ]);
    expect(tiles().slice(1, 3)).toEqual([["Del pipeline", "1"], ["Exploración", "1"]]);
  });

  it("pads the five tiles to complete rows at 1, 2 and 4 columns", () => {
    renderPage(tileRows());
    const cells = Array.from(document.querySelectorAll("#index-kpis .kpi"));
    const padding = cells.filter((cell) => cell.getAttribute("aria-hidden") === "true");
    expect(tiles()).toHaveLength(5);
    expect(cells.length % 4).toBe(0);
    expect(cells.length % 2).toBe(0);
    expect(padding).toHaveLength(cells.length - 5);
    padding.forEach((cell) => expect(cell.textContent).toBe(""));
    expect(cells.slice(0, 5).every((cell) => cell.getAttribute("aria-hidden") === null)).toBe(true);
  });

  it("shows a dash for the latest time when no row is stamped", () => {
    renderPage([report({ generated_at: "" })]);
    expect(tiles()[4]).toEqual(["Generado", "—"]);
  });

  it("invents no verdict", () => {
    renderPage(tileRows());
    const text = document.getElementById("index-kpis").textContent;
    expect(text).not.toMatch(/aprobad|rechazad|veredicto|pasa|falla/i);
  });

  it("draws nothing for an empty directory", () => {
    renderPage([]);
    const host = document.getElementById("index-kpis");
    expect(host === null || host.hidden || host.children.length === 0).toBe(true);
  });

  it("is redrawn from a live refresh", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(() => Promise.resolve({ ok: true, json: () => Promise.resolve(tileRows()) })),
    );
    renderPage([report()]);
    await new Promise((resolve) => setTimeout(resolve, 0));
    expect(tiles()[0]).toEqual(["informes", "5"]);
  });

  it("renders a hostile timestamp as text", () => {
    renderPage([report({ generated_at: '<img src=x onerror="alert(1)">' })]);
    expect(document.querySelector("#index-kpis img")).toBeNull();
    expect(document.getElementById("index-kpis").textContent).toContain("<img");
  });
});

describe("every row carries its provenance as a visible chip (I2)", () => {
  it("labels pipeline and exploratory rows with the existing block labels", () => {
    renderPage(tileRows());
    const chips = Array.from(document.querySelectorAll("#index-body tbody .tag"))
      .map((chip) => [
        chip.textContent,
        chip.classList.contains("prov-pipeline"),
        chip.classList.contains("prov-exploratory"),
      ])
      .sort((a, b) => (a[0] < b[0] ? -1 : a[0] > b[0] ? 1 : 0));
    expect(chips).toEqual([
      ["Del pipeline", true, false],
      ["Del pipeline", true, false],
      ["Del pipeline", true, false],
      ["Exploración", false, true],
      ["Exploración", false, true],
    ]);
  });

  it("sits in the stage cell after the link and adds no column", () => {
    renderPage([report({ trade_count: 5 })]);
    const cell = document.querySelector("#index-body tbody tr").children[0];
    expect(cell.firstElementChild.tagName).toBe("A");
    expect(cell.firstElementChild.textContent).toBe("in-sample");
    expect(cell.querySelector(".tag")).not.toBeNull();
    expect(headsOf()).not.toContain("Origen");
  });

  it("follows the name rule when the payload carries no kind", () => {
    renderPage([report({ kind: undefined, stage: "sig-long-only" })]);
    expect(document.querySelector("#index-body tbody .tag").textContent).toBe("Exploración");
  });

  it("renders a hostile stage as text beside the chip", () => {
    renderPage([report({ stage: "<script>alert(1)</script>", kind: "exploratory" })]);
    expect(document.querySelector("#index-body script")).toBeNull();
    expect(document.querySelector("#index-body tbody td").textContent).toContain("<script>");
  });
});

describe("the block tables use one idiom (I2)", () => {
  function table() {
    return document.querySelector("#index-body .scroll > table");
  }

  it("keeps each table inside its own scroll wrapper with the idiom class", () => {
    renderPage([report({ trade_count: 5, profit_factor: 1.2 })]);
    expect(table().classList.contains("data-table")).toBe(true);
  });

  it("marks numeric cells and leaves identity cells alone", () => {
    renderPage([report({ trade_count: 5, profit_factor: 1.2 })]);
    const cells = Object.fromEntries(
      headsOf().map((head, i) => [head, table().querySelector("tbody tr").children[i]]),
    );
    expect(cells["Ops."].classList.contains("num")).toBe(true);
    expect(cells["F. ganancia"].classList.contains("num")).toBe(true);
    expect(cells["Tamaño"].classList.contains("num")).toBe(true);
    expect(cells["Etapa"].classList.contains("num")).toBe(false);
    expect(cells["Generado"].classList.contains("num")).toBe(false);
  });

  it("marks an absent measurement as a neutral cell", () => {
    renderPage([report({ trade_count: 5, profit_factor: null })]);
    const index = headsOf().indexOf("F. ganancia");
    const cell = table().querySelector("tbody tr").children[index];
    expect(cell.textContent).toBe("—");
    expect(cell.classList.contains("cell-null")).toBe(true);
    expect(cell.classList.contains("sign-positive") || cell.classList.contains("sign-negative")).toBe(false);
  });

  it("styles zebra rows, a sticky head and tabular numerals inside the wrapper", () => {
    expect(PAGE_CSS).toMatch(/\.data-table\s+tbody\s+tr:nth-child\(even\)/);
    expect(BASE_CSS).toMatch(/\.scroll\s*\{[^}]*overflow-x:\s*auto[^}]*max-height/);
    expect(BASE_CSS).toMatch(/thead th\s*\{[^}]*position:\s*sticky/);
    expect(PAGE_CSS).toMatch(/font-variant-numeric:\s*tabular-nums/);
  });
});

describe("sign tint only where the sign has one meaning (I2)", () => {
  function tintOf(row, head) {
    renderPage([report({ trade_count: 5, ...row })]);
    const cell = document.querySelector("#index-body tbody tr").children[headsOf().indexOf(head)];
    return ["sign-positive", "sign-negative"].filter((name) => cell.classList.contains(name));
  }

  it("reads the return/drawdown ratio by its sign", () => {
    expect(tintOf({ return_to_max_drawdown: 2.5 }, "RR/DD máx")).toEqual(["sign-positive"]);
    expect(tintOf({ return_to_max_drawdown: -0.4 }, "RR/DD máx")).toEqual(["sign-negative"]);
    expect(tintOf({ return_to_max_drawdown: 0 }, "RR/DD máx")).toEqual([]);
    expect(tintOf({ return_to_max_drawdown: null }, "RR/DD máx")).toEqual([]);
  });

  it("reads the profit factor around its break-even of 1", () => {
    expect(tintOf({ profit_factor: 1.4 }, "F. ganancia")).toEqual(["sign-positive"]);
    expect(tintOf({ profit_factor: 0.7 }, "F. ganancia")).toEqual(["sign-negative"]);
    expect(tintOf({ profit_factor: 1 }, "F. ganancia")).toEqual([]);
    expect(tintOf({ profit_factor: null }, "F. ganancia")).toEqual([]);
  });

  it("never tints a magnitude column", () => {
    const row = { max_drawdown_percent: 12, max_stagnation_days: 40, profit_factor: 2 };
    expect(tintOf(row, "DD máx %")).toEqual([]);
    expect(tintOf(row, "Estancam.")).toEqual([]);
    expect(tintOf(row, "Ops.")).toEqual([]);
  });
});

describe("the index page stays inside the viewport (S31)", () => {
  it("breaks identity tokens inside the Monte Carlo and cost lists", () => {
    expect(PAGE_CSS).toMatch(/\.mc-distribution\s+\.mc-facts\s+td\s*\{[^}]*overflow-wrap:\s*anywhere/);
  });

  it("hides surplus padding tiles by breakpoint so no row is empty", () => {
    const padding = '#index-kpis\\s+\\.kpi\\[aria-hidden="true"\\]';
    // Default (two columns): padding from the seventh cell on is hidden.
    expect(PAGE_CSS).toMatch(
      new RegExp(padding + ":nth-child\\(n\\s*\\+\\s*7\\)\\s*\\{[^}]*display:\\s*none"),
    );
    // Single column (350px or less): every padding tile is hidden.
    expect(PAGE_CSS).toMatch(
      new RegExp("@media \\(max-width: 350px\\)\\s*\\{[^@]*?" + padding + "\\s*\\{[^}]*display:\\s*none"),
    );
    // Four columns (560px and up): all three padding tiles are shown again;
    // the override repeats the :nth-child term so it wins on specificity.
    expect(PAGE_CSS).toMatch(
      new RegExp(
        "@media \\(min-width: 560px\\)\\s*\\{[^@]*?" + padding + ":nth-child\\(n\\s*\\+\\s*7\\)\\s*\\{[^}]*display:\\s*flex",
      ),
    );
  });

  it("lets the masthead tiles shrink and wrap instead of setting a floor", () => {
    expect(PAGE_CSS).toMatch(/#index-kpis\s+\.kpi\s*\{[^}]*min-width:\s*0/);
    expect(PAGE_CSS).toMatch(/#index-kpis\s+\.kpi\s+\.v\s*\{[^}]*white-space:\s*normal/);
  });
});

/* ---------- contrast of everything the idiom paints, both themes ---------- */

function declarations(block) {
  const out = {};
  for (const match of block.matchAll(/(--[a-z0-9-]+)\s*:\s*([^;]+);/g)) out[match[1]] = match[2].trim();
  return out;
}

function blockOf(source, opener, optional = false) {
  const start = source.indexOf(opener);
  if (start < 0 && optional) return "";
  if (start < 0) throw new Error(`no block ${opener}`);
  const open = source.indexOf("{", start);
  let depth = 0;
  for (let i = open; i < source.length; i += 1) {
    if (source[i] === "{") depth += 1;
    if (source[i] === "}" && --depth === 0) return source.slice(open + 1, i);
  }
  throw new Error("unbalanced");
}

/* The tokens a theme resolves: tokens.css `:root`, overlaid by that theme's
 * block, then the page's own `:root` (and dark) declarations, which only
 * ever alias an existing token. */
function themeTokens(theme) {
  const root = declarations(blockOf(TOKENS_CSS, "\n:root {"));
  const themed = declarations(blockOf(TOKENS_CSS, `:root[data-theme="${theme}"]`));
  const page = declarations(blockOf(PAGE_CSS, "\n:root {", true));
  const pageThemed =
    theme === "dark" ? declarations(blockOf(PAGE_CSS, ':root[data-theme="dark"]', true)) : {};
  return { ...root, ...themed, ...page, ...pageThemed };
}

function resolve(tokens, name) {
  let value = tokens[name];
  while (value && value.startsWith("var(")) value = tokens[value.slice(4, -1).trim()];
  const mix = value && value.match(/^color-mix\(in srgb,\s*var\((--[a-z0-9-]+)\)\s+(\d+)%,\s*var\((--[a-z0-9-]+)\)\)$/);
  if (mix) {
    const a = resolve(tokens, mix[1]);
    const b = resolve(tokens, mix[3]);
    const share = Number(mix[2]) / 100;
    const channel = (i) =>
      Math.round(parseInt(a.slice(i, i + 2), 16) * share + parseInt(b.slice(i, i + 2), 16) * (1 - share));
    return "#" + [1, 3, 5].map((i) => channel(i).toString(16).padStart(2, "0")).join("");
  }
  return value;
}

function luminance(hex) {
  const channels = [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16) / 255);
  const [r, g, b] = channels.map((c) => (c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4));
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}

function contrast(a, b) {
  const [hi, lo] = [luminance(a), luminance(b)].sort((x, y) => y - x);
  return (hi + 0.05) / (lo + 0.05);
}

describe.each(["light", "dark"])("text contrast on the idiom surfaces, %s theme", (theme) => {
  const t = themeTokens(theme);
  const pairs = [
    ["--good-ink", "--good-wash"],
    ["--sign-negative-ink", "--crit-wash"],
    ["--ink-2", "--panel"],
    ["--ink-2", "--panel-2"],
    ["--ink-2", "--ground"],
    ["--ink-3", "--panel"],
    ["--ink-3", "--panel-2"],
    ["--ink-3", "--ground"],
    ["--blue-ink", "--panel"],
    ["--blue-ink", "--panel-2"],
    ["--blue-ink", "--ground"],
    ["--ink", "--panel"],
    ["--ink", "--panel-2"],
  ];
  it.each(pairs)("%s on %s is at least 4.5:1", (ink, ground) => {
    const fg = resolve(t, ink);
    const bg = resolve(t, ground);
    expect(fg, ink).toMatch(/^#[0-9a-f]{6}$/i);
    expect(bg, ground).toMatch(/^#[0-9a-f]{6}$/i);
    expect(contrast(fg, bg)).toBeGreaterThanOrEqual(4.5);
  });
});

/* ---------- slice 3 unit U2: sortable metric columns and the toolbar (I3, I4) ---------- */

function sortRows(values, extra = {}) {
  return values.map((value, index) =>
    report({
      name: `s${index}.html`,
      stage: `row-${index}`,
      stage_base: `row-${index}`,
      generated_at: `2026-08-03 12:00:0${index}`,
      profit_factor: value,
      trade_count: 10 + index,
      ...extra,
    }),
  );
}

function stageOrder(panelIndex = 0, block = 0) {
  const panel = document.querySelectorAll("#index-body .panel")[panelIndex];
  const table = panel.querySelectorAll("table.data-table")[block];
  return Array.from(table.querySelectorAll("tbody tr a")).map((a) => a.textContent);
}

function sortHead(label, block = 0) {
  const table = document.querySelectorAll("#index-body table.data-table")[block];
  return Array.from(table.querySelectorAll("thead th")).find((th) => th.textContent === label);
}

function clickSort(label, block = 0) {
  sortHead(label, block).querySelector("button").click();
}

describe("metric columns can be sorted in place (I3)", () => {
  it("puts a button only on the metric heads and keeps their text, title and description", () => {
    renderPage([
      report({
        variant: "v1",
        profit_factor: 1.2,
        return_to_max_drawdown: 0.3,
        max_drawdown_percent: 4,
        max_stagnation_days: 12,
        trade_count: 40,
      }),
    ]);
    const heads = Array.from(document.querySelectorAll("#index-body thead th"));
    const withButton = heads.filter((th) => th.querySelector("button"));
    expect(withButton.map((th) => th.textContent)).toEqual([
      "F. ganancia",
      "RR/DD máx",
      "DD máx %",
      "Estancam.",
      "Ops.",
    ]);
    withButton.forEach((th) => {
      expect(th.getAttribute("aria-sort")).toBe("none");
      expect(th.getAttribute("title")).toBeTruthy();
      expect(th.getAttribute("aria-describedby")).toMatch(/^metric-def-/);
      expect(document.getElementById(th.getAttribute("aria-describedby"))).not.toBeNull();
      expect(th.querySelector("button").type).toBe("button");
    });
    heads
      .filter((th) => !th.querySelector("button"))
      .forEach((th) => expect(th.hasAttribute("aria-sort")).toBe(false));
  });

  it("keeps the description reachable from the focusable control", () => {
    renderPage(sortRows([1.1, 1.2]));
    const th = sortHead("F. ganancia");
    expect(th.querySelector("button").getAttribute("aria-describedby")).toBe(
      th.getAttribute("aria-describedby"),
    );
  });

  it("cycles ascending, descending, then back to the default order", () => {
    renderPage(sortRows([2, 3, 1]));
    expect(stageOrder()).toEqual(["row-0", "row-1", "row-2"]);
    clickSort("F. ganancia");
    expect(sortHead("F. ganancia").getAttribute("aria-sort")).toBe("ascending");
    expect(stageOrder()).toEqual(["row-2", "row-0", "row-1"]);
    clickSort("F. ganancia");
    expect(sortHead("F. ganancia").getAttribute("aria-sort")).toBe("descending");
    expect(stageOrder()).toEqual(["row-1", "row-0", "row-2"]);
    clickSort("F. ganancia");
    expect(sortHead("F. ganancia").getAttribute("aria-sort")).toBe("none");
    expect(stageOrder()).toEqual(["row-0", "row-1", "row-2"]);
  });

  it("orders by the stored number, never by the formatted text", () => {
    /* 9.5 sorts after 10.25 as text; 1.004 and 1.001 print the same "1,00". */
    renderPage(sortRows([9.5, 10.25, 1.004, 1.001]));
    clickSort("F. ganancia");
    expect(stageOrder()).toEqual(["row-3", "row-2", "row-0", "row-1"]);
    clickSort("F. ganancia");
    expect(stageOrder()).toEqual(["row-1", "row-0", "row-2", "row-3"]);
  });

  it("sorts negative values below positive ones and treats zero as a value", () => {
    renderPage(sortRows([0.5, -2, 0, 3]));
    clickSort("F. ganancia");
    expect(stageOrder()).toEqual(["row-1", "row-2", "row-0", "row-3"]);
  });

  it("keeps ties in their default relative order in both directions", () => {
    renderPage(sortRows([2, 1, 2, 1]));
    clickSort("F. ganancia");
    expect(stageOrder()).toEqual(["row-1", "row-3", "row-0", "row-2"]);
    clickSort("F. ganancia");
    expect(stageOrder()).toEqual(["row-0", "row-2", "row-1", "row-3"]);
  });

  it("puts absent values last in both directions and never reads them as zero", () => {
    renderPage(sortRows([null, 5, undefined, -1, null]));
    clickSort("F. ganancia");
    expect(stageOrder()).toEqual(["row-3", "row-1", "row-0", "row-2", "row-4"]);
    clickSort("F. ganancia");
    expect(stageOrder()).toEqual(["row-1", "row-3", "row-0", "row-2", "row-4"]);
  });

  it("sorts another metric column and clears the previous column's claim", () => {
    renderPage(sortRows([1, 1, 1]));
    clickSort("F. ganancia");
    clickSort("Ops.");
    expect(sortHead("F. ganancia").getAttribute("aria-sort")).toBe("none");
    expect(sortHead("Ops.").getAttribute("aria-sort")).toBe("ascending");
    clickSort("Ops.");
    expect(stageOrder()).toEqual(["row-2", "row-1", "row-0"]);
  });

  it("sorts each block on its own and never moves rows between blocks", () => {
    const exploratory = sortRows([9, 7, 8], { kind: "exploratory" }).map((row, index) => ({
      ...row,
      stage: "tanteo",
      stage_base: "tanteo",
      name: `t${index}.html`,
      variant: `v${index}`,
    }));
    renderPage([...sortRows([3, 1, 2]), ...exploratory]);
    clickSort("F. ganancia", 1);
    expect(stageOrder(0, 0)).toEqual(["row-0", "row-1", "row-2"]);
    expect(sortHead("F. ganancia", 0).getAttribute("aria-sort")).toBe("none");
    expect(sortHead("F. ganancia", 1).getAttribute("aria-sort")).toBe("ascending");
    expect(
      document.querySelectorAll("#index-body table.data-table")[1].querySelectorAll("tbody tr"),
    ).toHaveLength(3);
  });

  it("keeps each row's anchor and chip attached when it moves", () => {
    renderPage(sortRows([2, 1]));
    clickSort("F. ganancia");
    const first = document.querySelector("#index-body tbody tr");
    expect(first.querySelector("a").textContent).toBe("row-1");
    expect(first.querySelector(".tag.prov-pipeline")).not.toBeNull();
  });

  it("leaves the default order untouched until someone sorts", () => {
    renderPage(sortRows([5, 1, 3]));
    expect(stageOrder()).toEqual(["row-0", "row-1", "row-2"]);
    expect(
      Array.from(document.querySelectorAll("#index-body thead th[aria-sort]")).every(
        (th) => th.getAttribute("aria-sort") === "none",
      ),
    ).toBe(true);
  });
});

describe("a sort never claims an order that is not applied (I3)", () => {
  const pick = (id, value) => {
    const select = document.getElementById(id);
    select.value = value;
    select.dispatchEvent(new Event("change", { bubbles: true }));
  };

  function mixed() {
    return [
      report({ name: "a.html", stage: "in-sample", stage_base: "in-sample", profit_factor: 3 }),
      report({ name: "b.html", stage: "smoke", stage_base: "smoke", profit_factor: 1 }),
      report({ name: "c.html", stage: "walk-forward", stage_base: "walk-forward", profit_factor: 2 }),
      report({ name: "d.html", stage: "sensitivity", stage_base: "sensitivity", profit_factor: 0.5 }),
    ];
  }

  it("keeps the chosen order and its header across a filter change", () => {
    renderPage(mixed());
    clickSort("F. ganancia");
    expect(stageOrder()).toEqual(["sensitivity", "smoke", "walk-forward", "in-sample"]);
    pick("filter-stage", "smoke");
    expect(stageOrder()).toEqual(["smoke"]);
    expect(sortHead("F. ganancia").getAttribute("aria-sort")).toBe("ascending");
    pick("filter-stage", "");
    expect(stageOrder()).toEqual(["sensitivity", "smoke", "walk-forward", "in-sample"]);
    expect(sortHead("F. ganancia").getAttribute("aria-sort")).toBe("ascending");
  });

  it("restores the default order and header when the sort is cycled off after a filter", () => {
    renderPage(mixed());
    clickSort("F. ganancia");
    pick("filter-kind", "pipeline");
    clickSort("F. ganancia");
    clickSort("F. ganancia");
    expect(sortHead("F. ganancia").getAttribute("aria-sort")).toBe("none");
    expect(stageOrder()).toEqual(["in-sample", "smoke", "walk-forward", "sensitivity"]);
  });

  /* The page renders twice: the embedded snapshot, then the live list. The
   * fetch is held until `between` has run, so a sort can be chosen on the
   * snapshot before the live rows replace it. */
  async function renderThenRefresh(first, second, between) {
    document.body.innerHTML = SKELETON;
    document.getElementById("report-data").textContent = JSON.stringify({
      copy: COPY,
      generated_at: "2026-08-04 07:51:02",
      root: "reports",
      api_path: "../reports",
      reports: first,
    });
    let release;
    const gate = new Promise((resolve) => {
      release = resolve;
    });
    vi.stubGlobal(
      "fetch",
      vi.fn(() => gate.then(() => ({ ok: true, json: () => Promise.resolve(second) }))),
    );
    globalThis.RTBFormat = new Function(`${FORMAT_JS}\nreturn RTBFormat;`)();
    new Function(PAGE_JS)();
    if (between) between();
    release();
    for (let i = 0; i < 8; i += 1) await Promise.resolve();
  }

  it("keeps a sort chosen before the live list arrives, applied to the live rows", async () => {
    const live = [
      ...mixed(),
      report({ name: "e.html", stage: "optimization", stage_base: "optimization", profit_factor: 0.1 }),
    ];
    await renderThenRefresh(mixed(), live, () => clickSort("F. ganancia"));
    expect(document.getElementById("freshness").textContent).toBe("lista en vivo");
    expect(sortHead("F. ganancia").getAttribute("aria-sort")).toBe("ascending");
    expect(stageOrder()).toEqual(["optimization", "sensitivity", "smoke", "walk-forward", "in-sample"]);
  });

  it("keeps the claim honest when the live rows have no value in that column", async () => {
    const live = [
      report({ name: "y.html", stage: "smoke", stage_base: "smoke", trade_count: 4 }),
      report({ name: "z.html", stage: "in-sample", stage_base: "in-sample", trade_count: 9 }),
    ];
    await renderThenRefresh(mixed(), live, () => clickSort("F. ganancia"));
    expect(document.getElementById("freshness").textContent).toBe("lista en vivo");
    /* Every value is absent, so ascending leaves the default order, and the
     * header says exactly that. */
    expect(sortHead("F. ganancia").getAttribute("aria-sort")).toBe("ascending");
    expect(stageOrder()).toEqual(["smoke", "in-sample"]);
  });

  it("drops the claim and the buttons when the live list has no metrics at all", async () => {
    const live = [report({ name: "z.html", stage: "smoke", stage_base: "smoke" })];
    await renderThenRefresh(mixed(), live, () => clickSort("F. ganancia"));
    expect(document.getElementById("freshness").textContent).toBe("lista en vivo");
    expect(document.querySelectorAll("#index-body th[aria-sort]")).toHaveLength(0);
    expect(document.querySelectorAll("#index-body .sort-button")).toHaveLength(0);
    expect(stageOrder()).toEqual(["smoke"]);
  });
});

describe("the filters are a compact toolbar (I4)", () => {
  const rows = () => [
    report({ slug: "a", stage: "in-sample", stage_base: "in-sample", kind: "pipeline" }),
    report({ slug: "b", name: "x.html", stage: "tanteo", stage_base: "tanteo", kind: "exploratory" }),
  ];

  it("is one named region holding the label, both selects and the summary", () => {
    renderPage(rows());
    const bar = document.getElementById("index-filters");
    expect(bar.classList.contains("toolbar")).toBe(true);
    expect(bar.getAttribute("role")).toBe("region");
    const named = document.getElementById(bar.getAttribute("aria-labelledby"));
    expect(named.textContent.trim()).toBe("Filtrar");
    expect(bar.contains(named)).toBe(true);
    expect(bar.querySelectorAll("select")).toHaveLength(2);
    expect(bar.contains(document.getElementById("filter-summary"))).toBe(true);
    expect(Array.from(bar.children).map((n) => n.id || n.tagName.toLowerCase())).toEqual([
      "filter-label",
      "label",
      "label",
      "filter-summary",
    ]);
  });

  it("stays before the listing and renders no missing label", () => {
    renderPage(rows());
    const bar = document.getElementById("index-filters");
    expect(bar.nextElementSibling.id).toBe("index-body");
    expect(bar.textContent).not.toMatch(/\?[a-z_]+|\{[a-z]+\}/);
  });

  it("does not replace the focused select when a value is chosen", () => {
    renderPage(rows());
    const select = document.getElementById("filter-stage");
    select.value = "tanteo";
    select.dispatchEvent(new Event("change", { bubbles: true }));
    expect(document.getElementById("filter-stage")).toBe(select);
  });

  it("honours the hidden attribute even though the toolbar is a flex container", () => {
    expect(PAGE_CSS).toMatch(/#index-filters\[hidden\]\s*\{[^}]*display:\s*none/);
  });
});

describe("the column key is a collapsible panel (I4)", () => {
  const measured = (o = {}) => report({ profit_factor: 1.2, trade_count: 40, ...o });

  it("is a details element whose summary is the existing heading", () => {
    renderPage([measured()]);
    const panel = document.getElementById("metric-definitions");
    expect(panel.tagName).toBe("DETAILS");
    expect(panel.firstElementChild.tagName).toBe("SUMMARY");
    expect(panel.firstElementChild.textContent).toBe("Qué mide cada columna");
  });

  /* OPEN WHEN FIRST DRAWN. Measured in Chromium: a closed <details> keeps its
   * content out of the accessibility tree, so the heads' aria-describedby stops
   * resolving. Closed is only allowed where the targets stay readable. */
  it("is open when first drawn, so every aria-describedby target is rendered", () => {
    renderPage([measured()]);
    const panel = document.getElementById("metric-definitions");
    expect(panel.open).toBe(true);
    const described = Array.from(document.querySelectorAll("#index-body thead th[aria-describedby]"));
    expect(described).toHaveLength(5);
    described.forEach((th) => {
      const target = document.getElementById(th.getAttribute("aria-describedby"));
      expect(panel.contains(target)).toBe(true);
      expect(target.textContent.length).toBeGreaterThan(0);
      expect(target.closest("[hidden]")).toBeNull();
      expect(target.closest("[aria-hidden]")).toBeNull();
    });
  });

  it("keeps the targets in the document and the title fallback when the reader collapses it", () => {
    renderPage([measured(), measured({ name: "q.html", stage: "smoke", stage_base: "smoke" })]);
    const panel = document.getElementById("metric-definitions");
    panel.open = false;
    const select = document.getElementById("filter-stage");
    select.value = "smoke";
    select.dispatchEvent(new Event("change", { bubbles: true }));
    expect(document.getElementById("metric-definitions").open).toBe(false);
    const th = sortHead("Ops.");
    expect(document.getElementById(th.getAttribute("aria-describedby"))).not.toBeNull();
    expect(th.getAttribute("title")).toBe("Operaciones cerradas, no deals");
    expect(th.querySelector("button").getAttribute("title")).toBe("Operaciones cerradas, no deals");
  });

  it("is rebuilt in place rather than duplicated when the filter re-renders", () => {
    renderPage([measured(), measured({ name: "q.html", stage: "smoke", stage_base: "smoke" })]);
    const panel = document.getElementById("metric-definitions");
    const select = document.getElementById("filter-stage");
    select.value = "smoke";
    select.dispatchEvent(new Event("change", { bubbles: true }));
    expect(document.querySelectorAll("#metric-definitions")).toHaveLength(1);
    expect(document.getElementById("metric-definitions")).toBe(panel);
    expect(panel.querySelectorAll("dt")).toHaveLength(5);
  });

  it("is styled as a panel with a pointer summary and a stacked list on narrow screens", () => {
    expect(PAGE_CSS).toMatch(/#metric-definitions\s*\{[^}]*border:/);
    expect(PAGE_CSS).toMatch(/#metric-definitions\s+summary\s*\{[^}]*cursor:\s*pointer/);
    expect(PAGE_CSS).toMatch(
      /@media\s*\(max-width:\s*\d+px\)\s*\{[^@]*#metric-definitions\s+dl\s*\{[^}]*grid-template-columns:\s*1fr/,
    );
  });
});

describe("the column key opens by viewport width, once (S47)", () => {
  const measured = (o = {}) => report({ profit_factor: 1.2, trade_count: 40, ...o });

  /* A matchMedia stub that answers a min-width query from a chosen width and
   * records every call, so the tests can tell "asked once" from "asked again". */
  function stubViewport(width) {
    const calls = [];
    vi.stubGlobal(
      "matchMedia",
      vi.fn((query) => {
        calls.push(query);
        const min = /min-width:\s*(\d+)px/.exec(query);
        const max = /max-width:\s*(\d+)px/.exec(query);
        const matches = min ? width >= Number(min[1]) : max ? width <= Number(max[1]) : false;
        return { matches, media: query, addEventListener() {}, removeEventListener() {}, addListener() {}, removeListener() {} };
      }),
    );
    return calls;
  }

  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("is open from 768 px", () => {
    stubViewport(768);
    renderPage([measured()]);
    expect(document.getElementById("metric-definitions").open).toBe(true);
  });

  it("is open on a wide viewport", () => {
    stubViewport(1440);
    renderPage([measured()]);
    expect(document.getElementById("metric-definitions").open).toBe(true);
  });

  it("is closed below 768 px", () => {
    stubViewport(767);
    renderPage([measured()]);
    expect(document.getElementById("metric-definitions").open).toBe(false);
    stubViewport(320);
    renderPage([measured()]);
    expect(document.getElementById("metric-definitions").open).toBe(false);
  });

  it("decides on the first render only: a re-render keeps the reader's choice", () => {
    const calls = stubViewport(1440);
    renderPage([measured(), measured({ name: "q.html", stage: "smoke", stage_base: "smoke" })]);
    const panel = document.getElementById("metric-definitions");
    expect(calls.length).toBe(1);
    panel.open = false;
    stubViewport(320);
    const select = document.getElementById("filter-stage");
    select.value = "smoke";
    select.dispatchEvent(new Event("change", { bubbles: true }));
    expect(document.getElementById("metric-definitions")).toBe(panel);
    expect(panel.open).toBe(false);
    panel.open = true;
    select.value = "";
    select.dispatchEvent(new Event("change", { bubbles: true }));
    expect(panel.open).toBe(true);
  });

  it("does not follow a later media change", () => {
    const calls = stubViewport(320);
    renderPage([measured()]);
    const panel = document.getElementById("metric-definitions");
    expect(panel.open).toBe(false);
    stubViewport(1440);
    const select = document.getElementById("filter-stage");
    select.dispatchEvent(new Event("change", { bubbles: true }));
    expect(panel.open).toBe(false);
    expect(calls.length).toBe(1);
  });

  it("keeps the description on the th and the sort button when closed", () => {
    stubViewport(320);
    renderPage([measured()]);
    const heads = Array.from(document.querySelectorAll("#index-body thead th[aria-describedby]"));
    expect(heads).toHaveLength(5);
    heads.forEach((th) => {
      expect(th.getAttribute("title")).toBeTruthy();
      const button = th.querySelector("button");
      expect(button.getAttribute("title")).toBe(th.getAttribute("title"));
    });
  });

  it("opens when the browser has no matchMedia", () => {
    vi.stubGlobal("matchMedia", undefined);
    renderPage([measured()]);
    expect(document.getElementById("metric-definitions").open).toBe(true);
  });
});

describe("the sort buttons look like header text, not page buttons (I3)", () => {
  it("overrides the page-level button chrome for the sort button", () => {
    const rule = PAGE_CSS.match(/#index-body\s+\.data-table\s+\.sort-button\s*\{([^}]*)\}/);
    expect(rule, "sort-button rule").not.toBeNull();
    expect(rule[1]).toMatch(/border:\s*0|border:\s*none/);
    expect(rule[1]).toMatch(/background:\s*transparent|background:\s*none/);
    expect(rule[1]).toMatch(/margin:\s*0/);
    expect(rule[1]).toMatch(/text-transform:\s*inherit/);
  });

  it("states the order with a glyph that is not part of the head text", () => {
    expect(PAGE_CSS).toMatch(/th\[aria-sort="ascending"\]\s+\.sort-button::after\s*\{[^}]*content:/);
    expect(PAGE_CSS).toMatch(/th\[aria-sort="descending"\]\s+\.sort-button::after\s*\{[^}]*content:/);
  });
});

/* ---------- I5: the Monte Carlo tables in the shared idiom, and a ladder per metric ---------- */

function ladderDetails(recorded) {
  renderWithCopy([mcReport({ monte_carlo: recorded || monteCarlo() })]);
  return document.querySelector("details.mc-distribution");
}

describe("the Monte Carlo tables use the shared table idiom (I5)", () => {
  it("draws the distribution as a data-table with numeric and null cells inside a focusable region", () => {
    const details = ladderDetails();
    const table = details.querySelector("table.mc-distribution-table");
    expect(table.classList.contains("data-table")).toBe(true);
    const scroll = table.parentElement;
    expect(scroll.classList.contains("scroll")).toBe(true);
    expect(scroll.getAttribute("tabindex")).toBe("0");
    expect(scroll.getAttribute("role")).toBe("region");
    expect(scroll.getAttribute("aria-label")).toBe(
      details.querySelector("summary").textContent + " · cand-001 · monte-carlo-20260803-130000.html");
    const first = table.querySelector("tbody tr").children;
    expect(first[0].className).toBe("l");
    expect(first[1].className).toBe("num");
    expect(first[2].className).toBe("num cell-null");
    expect(first[2].textContent).toBe("No disponible");
  });

  it("gives every region its own name so two runs never share one", () => {
    renderWithCopy([
      mcReport({ monte_carlo: monteCarlo() }),
      mcReport({ name: "monte-carlo-20260803-140000.html", generated_at: "2026-08-03 14:00:00",
        monte_carlo: monteCarlo() }),
    ]);
    const names = Array.from(document.querySelectorAll("details.mc-distribution > .scroll"))
      .map((node) => node.getAttribute("aria-label"));
    expect(names).toHaveLength(2);
    expect(new Set(names).size).toBe(2);
  });

  it("names the region by report identity when two candidates share a second", () => {
    const stamp = "2026-01-01 12:00:00";
    renderWithCopy([
      mcReport({ slug: "a", name: "monte-carlo-20260101-120000.html", generated_at: stamp,
        monte_carlo: monteCarlo() }),
      mcReport({ slug: "b", name: "monte-carlo-20260101-120000.html", generated_at: stamp,
        monte_carlo: monteCarlo() }),
    ]);
    const names = Array.from(document.querySelectorAll("details.mc-distribution > .scroll"))
      .map((node) => node.getAttribute("aria-label"));
    expect(names).toHaveLength(2);
    expect(new Set(names).size).toBe(2);
    expect(names[0]).toContain(stamp);
    expect(names[0]).toContain("a");
    expect(names[1]).toContain("b");
  });

  it("names the region with the report name once when generated_at is absent", () => {
    const name = "monte-carlo-20260803-130000.html";
    renderWithCopy([mcReport({ generated_at: "", monte_carlo: monteCarlo() })]);
    const label = document.querySelector("details.mc-distribution > .scroll").getAttribute("aria-label");
    expect(label.split(name)).toHaveLength(2);
    expect(label).toContain("cand-001");
  });

  it("draws the context, policy and cost records as labelled key/value tables", () => {
    const details = ladderDetails();
    expect(details.querySelectorAll("dl")).toHaveLength(0);
    const facts = Array.from(details.querySelectorAll("table.mc-facts"));
    expect(facts.map((t) => t.getAttribute("aria-label"))).toEqual([
      "Contexto", "Política de riesgo congelada", "Estrés de costos congelado"]);
    facts.forEach((table) => {
      expect(table.classList.contains("data-table")).toBe(true);
      table.querySelectorAll("tbody tr").forEach((tr) => {
        expect(tr.children[0].tagName).toBe("TH");
        expect(tr.children[0].getAttribute("scope")).toBe("row");
      });
    });
  });

  it("right-aligns plain numbers and marks an unavailable policy value as null", () => {
    const recorded = monteCarlo();
    recorded.risk_policy.min_profit_p10_pct = null;
    const details = ladderDetails(recorded);
    const rows = Array.from(details.querySelectorAll("table.mc-facts tr"));
    const row = (label) => rows.find((tr) => tr.children[0].textContent === label).children[1];
    expect(row("Drawdown máximo permitido").className).toBe("num");
    expect(row("Límite de ruina").className).toBe("l");
    expect(row("Beneficio neto P10 mínimo (% capital inicial)").className).toBe("num cell-null");
  });

  it("breaks long identity tokens inside the key/value cells", () => {
    expect(PAGE_CSS).toMatch(/\.mc-distribution\s+\.mc-facts\s+td\s*\{[^}]*overflow-wrap:\s*anywhere/);
    expect(PAGE_CSS).toMatch(/\.mc-distribution\s+\.mc-facts\s+th,\s*\.mc-distribution\s+\.mc-facts\s+td\s*\{[^}]*white-space:\s*normal/);
  });

  it("keeps the key labels readable: fixed layout, a declared label share, word breaks only (S34)", () => {
    expect(PAGE_CSS).toMatch(/\.mc-distribution\s+\.mc-facts\s*\{[^}]*table-layout:\s*fixed/);
    const label = /\.mc-distribution\s+\.mc-facts\s+th\s*\{([^}]*)\}/.exec(PAGE_CSS)[1];
    expect(label).toMatch(/width:\s*\d+%/);
    expect(label).toMatch(/overflow-wrap:\s*break-word/);
    expect(label).not.toMatch(/overflow-wrap:\s*anywhere/);
    expect(PAGE_CSS).toMatch(/@media\s*\(min-width:\s*768px\)\s*\{\s*\.mc-distribution\s+\.mc-facts\s+th\s*\{[^}]*width:\s*16rem/);
  });
});

describe("the Monte Carlo ladder per metric (I5)", () => {
  it("draws one ladder per stored metric with only persisted values and existing labels", () => {
    const details = ladderDetails();
    const figures = Array.from(details.querySelectorAll("figure.mc-ladder"));
    expect(figures.map((f) => f.getAttribute("data-metric"))).toEqual(["net_profit", "profit_factor"]);
    const plot = figures[0].querySelector("svg.ladder-plot");
    expect(plot.getAttribute("role")).toBe("img");
    expect(plot.getAttribute("aria-label")).toBe(
      "Beneficio neto (USD): Secuencia original: 12,50; " +
      LEVELS.map((level) => `Nivel ${level} %: ${(100 - level).toFixed(2).replace(".", ",")}`).join("; ") +
      "; Peor observado: -1,00");
    expect(figures[0].querySelector("figcaption").textContent).toContain(
      "Simulaciones definidas / evaluadas: 4 / 4");
    const owned = details.querySelector(".mc-ladders");
    expect(owned.textContent).not.toMatch(/\?mc_/);
    owned.querySelectorAll("svg").forEach((svg) => expect(svg.getAttribute("aria-label")).not.toMatch(/\?mc_/));
  });

  it("puts one dot per available level and a distinct original and worst-observed marker", () => {
    const plot = ladderDetails().querySelector("figure.mc-ladder svg.ladder-plot");
    expect(plot.querySelectorAll("circle[data-level]")).toHaveLength(LEVELS.length);
    expect(plot.querySelector("[data-marker=original]")).not.toBeNull();
    expect(plot.querySelector("[data-marker=worst_observed]")).not.toBeNull();
    // Axis = the row's own min..max: worst -1 is the left end, level 50 (value 50) the right end.
    const x = (value) => Number((16 + ((value + 1) / 51) * 328).toFixed(2));
    expect(Number(plot.querySelector("[data-marker=original]").getAttribute("data-x"))).toBe(x(12.5));
    expect(Number(plot.querySelector("[data-marker=worst_observed]").getAttribute("data-x"))).toBe(x(-1));
    expect(Number(plot.querySelector("circle[data-level='50']").getAttribute("cx"))).toBe(x(50));
    const text = Array.from(plot.querySelectorAll("text")).map((t) => t.textContent);
    expect(text).toEqual(["Secuencia original", "Peor observado"]);
  });

  it("draws no path, polygon or fan and carries no inline style", () => {
    const details = ladderDetails();
    expect(details.querySelectorAll("figure.mc-ladder path, figure.mc-ladder polygon, figure.mc-ladder polyline"))
      .toHaveLength(0);
    expect(details.querySelector("[style]")).toBeNull();
    expect(PAGE_JS).not.toMatch(/setAttribute\(\s*"style"/);
  });

  it("states an unavailable level explicitly and draws no dot for it", () => {
    const recorded = monteCarlo();
    recorded.distribution.metrics[0].quantiles[1] = null;
    const figure = ladderDetails(recorded).querySelector("figure.mc-ladder");
    expect(figure.querySelectorAll("circle[data-level]")).toHaveLength(LEVELS.length - 1);
    expect(figure.querySelector("circle[data-level='60']")).toBeNull();
    expect(figure.querySelector("svg").getAttribute("aria-label")).toContain("Nivel 60 %: No disponible");
    expect(figure.querySelector(".ladder-readout").textContent).toContain("Nivel 60 %: No disponible");
  });

  it("shows No disponible and no svg for a row without values", () => {
    const figures = Array.from(ladderDetails().querySelectorAll("figure.mc-ladder"));
    expect(figures[1].querySelector("svg")).toBeNull();
    expect(figures[1].querySelector("p.unavailable").textContent).toBe("No disponible");
    expect(figures[1].querySelector("figcaption").textContent).toContain("0 / 4");
  });

  it("explains the three marks with the existing labels", () => {
    const legend = ladderDetails().querySelector("p.ladder-legend");
    expect(legend.textContent).toBe("Nivel · Secuencia original · Peor observado");
    legend.querySelectorAll("i").forEach((key) => expect(key.getAttribute("aria-hidden")).toBe("true"));
  });

  it("S46: states the per-row axis once per Monte Carlo block, from the label", () => {
    const note = "La posición usa el rango propio de cada fila y solo es dibujo: los valores impresos son los registrados.";
    const details = ladderDetails();
    const notes = details.querySelectorAll(".mc-ladders .ladder-note");
    expect(notes).toHaveLength(1);
    expect(notes[0].textContent).toBe(note);
    expect(details.querySelector(".mc-ladders").firstElementChild.classList.contains("ladder-legend")).toBe(true);
    renderWithCopy([
      mcReport({ monte_carlo: monteCarlo() }),
      mcReport({ name: "monte-carlo-20260803-140000.html", generated_at: "2026-08-03 14:00:00", monte_carlo: monteCarlo() }),
    ]);
    const blocks = document.querySelectorAll("details.mc-distribution");
    expect(blocks).toHaveLength(2);
    blocks.forEach((block) => expect(block.querySelectorAll(".ladder-note")).toHaveLength(1));
  });

  it("renders hostile metric names as an attribute, never as markup", () => {
    const recorded = monteCarlo();
    recorded.distribution.metrics[0] = mcMetric("<script>alert(1)</script>", "ratio", "lower");
    const details = ladderDetails(recorded);
    expect(details.querySelector("script")).toBeNull();
    expect(details.querySelector("figure.mc-ladder").getAttribute("data-metric"))
      .toBe("<script>alert(1)</script>");
  });

  it("keeps a single-valued row on the middle of the axis instead of dividing by zero", () => {
    const recorded = monteCarlo();
    recorded.distribution.metrics[0] = mcMetric("net_profit", "account_currency", "lower", {
      original: 5, worst_observed: 5, quantiles: LEVELS.map(() => 5) });
    const plot = ladderDetails(recorded).querySelector("svg.ladder-plot");
    expect(plot.querySelector("[data-marker=original]").getAttribute("data-x")).toBe("180");
  });

  it("styles the ladder with classes and existing tokens only", () => {
    for (const selector of [".ladder-plot", ".ladder-range", ".ladder-original", ".ladder-worst",
      ".ladder-label", ".mc-ladder"]) {
      expect(PAGE_CSS).toContain(selector);
    }
    const block = PAGE_CSS.slice(PAGE_CSS.indexOf("/* ---------- Monte Carlo ladder"));
    expect(block).not.toMatch(/#[0-9a-fA-F]{3,8}\b/);
  });
});
