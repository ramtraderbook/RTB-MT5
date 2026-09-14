import { readFileSync } from "node:fs";
import { join } from "node:path";
import { beforeEach, describe, expect, it } from "vitest";

const REPORT = join(process.cwd(), "report");
const FORMAT_JS = readFileSync(join(REPORT, "shared", "format.js"), "utf-8");
const CHARTS_JS = readFileSync(join(REPORT, "shared", "charts.js"), "utf-8");

function render(heading, caption = "") {
  document.body.innerHTML = `
    <section class="panel"><header><h2 id="chart-heading">${heading}</h2></header>
      <figure><div class="chart" id="chart"></div>${caption ? `<figcaption>${caption}</figcaption>` : ""}</figure>
    </section>`;
  // eslint-disable-next-line no-new-func
  return new Function(`${FORMAT_JS}\nRTBFormat.applyCopy({ range_join: "a", trade_one: "operación", trade_many: "operaciones", months_short: ["Ene", "Feb", "Mar", "Abr", "May", "Jun", "Jul", "Ago", "Sep", "Oct", "Nov", "Dic"], chart_empty_bucket: "sin operaciones" });\n${CHARTS_JS}\nreturn RTBCharts;`)();
}

describe("simple chart access", () => {
  beforeEach(() => {
    document.body.innerHTML = "";
  });

  it("names a bar chart from its Spanish heading and exposes ordered values through one disclosure", () => {
    const charts = render("Resultado por año");
    charts.barChart("chart", [
      { k: "2023", v: -12.5, sub: "2 ops" },
      { k: "2024", v: 7, empty: false },
    ], { fmt: (value) => `valor ${value}` });

    const svg = document.querySelector("svg");
    const disclosure = document.querySelector("details");
    expect(svg.getAttribute("aria-label")).toBe("Resultado por año");
    expect(disclosure.querySelector("summary").textContent).toBe("Resultado por año");
    disclosure.querySelector("summary").focus();
    expect(document.activeElement).toBe(disclosure.querySelector("summary"));
    expect(svg.querySelectorAll("[tabindex]")).toHaveLength(0);
    expect(disclosure.querySelectorAll("summary")).toHaveLength(1);
    expect(disclosure.textContent).toContain("2023");
    expect(disclosure.textContent).toContain("valor -12.5");
    expect(disclosure.textContent).toContain("2 ops");
    expect(disclosure.textContent).toContain("2024");
    expect(disclosure.textContent).toContain("valor 7");
  });
      it("uses a meaningful y-axis label when no caption, heading, or explicit name exists", () => {
        const charts = render("");
        charts.multiSeries("chart", [{ label: "Balance", color: "var(--blue)", points: [{ t: Date.UTC(2024, 0, 1), v: 100 }] }], { yLabel: "Curva de balance (EURUSD)" });
        expect(document.querySelector("svg").getAttribute("aria-label")).toBe("Curva de balance (EURUSD)");
        expect(document.querySelector("summary").textContent).toBe("Curva de balance (EURUSD)");
        expect(document.querySelector("details").textContent).toContain("Balance ·");
        expect(document.querySelector("details").textContent).toContain("100,00");
      });

      it("pages a 20,000-row disclosure without changing order or creating per-mark tab stops", () => {
        const charts = render("Serie extensa");
        const points = Array.from({ length: 20000 }, (_, index) => ({ t: Date.UTC(2024, 0, 1) + index * 86400000, v: index }));
        charts.timeSeries("chart", points, { describe: (point) => "detalle exacto " + point.v });
        const disclosure = document.querySelector("details");
        expect(disclosure.querySelectorAll("tbody tr")).toHaveLength(100);
        expect(disclosure.textContent).toContain("detalle exacto 0");
        const pager = disclosure.querySelector("input[type='range']");
        expect(pager.getAttribute("aria-label")).toBe("Serie extensa");
        expect(pager.getAttribute("aria-valuetext")).toBe("1 / 200");
        pager.value = pager.max;
        pager.dispatchEvent(new Event("input", { bubbles: true }));
        expect(disclosure.querySelectorAll("tbody tr")).toHaveLength(100);
        expect(disclosure.textContent).toContain("detalle exacto 19999");
        expect(pager.getAttribute("aria-valuetext")).toBe("200 / 200");
        expect(document.querySelector("svg").querySelectorAll("[tabindex]")).toHaveLength(0);
      });


   it("prefers a figure caption while retaining the section heading for repeated charts", () => {
    const charts = render("Distribución por operación", "Base");
    charts.histogram("chart", [{ lo: -5, hi: 10, n: 2 }], { caption: "resultado neto" });

    expect(document.querySelector("svg").getAttribute("aria-label")).toBe(
      "Base · Distribución por operación"
    );
    expect(document.querySelector("summary").textContent).toBe("Base · Distribución por operación");
  });

  it("keeps histogram pointer formatting in its keyboard-accessible values", () => {
    const charts = render("Distribución del resultado");
    charts.histogram("chart", [{ lo: -5, hi: 10, n: 2 }], { caption: "resultado neto" });

    const disclosure = document.querySelector("details");
    expect(disclosure.textContent).toContain("-5,00 a 10,00");
    expect(disclosure.textContent).toContain("2 operaciones");
  });

  it("exposes time-series, underwater, paired-series and fold values through one focusable disclosure", () => {
    const charts = render("Balance y drawdown");
    const points = [{ t: Date.UTC(2024, 0, 1), v: 100 }, { t: Date.UTC(2024, 0, 2), v: 105 }];
    charts.timeSeries("chart", points, { describe: (point) => `${point.t === points[0].t ? "2024-01-01" : "2024-01-02"}\nBalance ${point.v.toFixed(2).replace(".", ",")}` });
    let disclosure = document.querySelector("details");
    expect(disclosure.querySelectorAll("summary")).toHaveLength(1);
    disclosure.querySelector("summary").focus();
    expect(document.activeElement).toBe(disclosure.querySelector("summary"));
    expect(disclosure.textContent).toContain("Balance 100,00");
    expect(document.querySelector("svg").querySelectorAll("[tabindex]")).toHaveLength(0);

    const chartsUnderwater = render("Drawdown");
    chartsUnderwater.underwater("chart", [{ t: points[0].t, v: 0 }, { t: points[1].t, v: -5 }], {
        describe: (point) => `${point.t === points[0].t ? "2024-01-01" : "2024-01-02"}
Drawdown ${point.v.toFixed(2).replace(".", ",")}`
      });
      expect(document.querySelector("details").textContent).toContain("Drawdown -5,00");

    const chartsPaired = render("Balance comparado");
    chartsPaired.multiSeries("chart", [
      { label: "Base", color: "var(--amber)", points },
      { label: "Optimizada", color: "var(--blue)", points: [{ t: points[0].t, v: 100 }, { t: points[1].t, v: 110 }] }
    ], { name: "Base · Optimizada" });
    disclosure = document.querySelector("details");
    expect(disclosure.textContent).toContain("Base · 2024-01-01");
    expect(disclosure.textContent).toContain("Optimizada · 2024-01-01");
    expect(disclosure.textContent).toContain("110,00");

    const chartsFolds = render("Folds");
    chartsFolds.foldTimeline("chart", [{
      from: points[0].t, to: points[1].t, v: 12, label: "1", detail: "fold 1\n2024-01-01 → 2024-01-02\nneto +12,00"
    }]);
    expect(document.querySelector("details").textContent).toContain("fold 1");
    expect(document.querySelector("details").textContent).toContain("2024-01-01 → 2024-01-02");
  });

  it("exposes monthly matrix cells including missing months through one disclosure", () => {
     const charts = render("Resultado mensual");
     charts.matrix("chart", [2024], { "2024-01": { net: 12, n: 2, wins: 1 } });
     const disclosure = document.querySelector("details");
     expect(disclosure.querySelectorAll("summary")).toHaveLength(1);
     expect(disclosure.textContent).toContain("Ene 2024");
     expect(disclosure.textContent).toContain("+12,00");
     expect(disclosure.textContent).toContain("Feb 2024");
     expect(disclosure.textContent).toContain("sin operaciones");
     expect(document.querySelector("svg").querySelectorAll("[tabindex]")).toHaveLength(0);
   });

   it("reuses a complete table for surface, scatter, and degradation values", () => {
     const charts = render("Superficie");
     const table = document.createElement("table");
     table.id = "all-points";
     document.body.appendChild(table);
     charts.surfaceMatrix("chart", {
       rowAxis: "lento", colAxis: "rápido", rowLabels: ["20"], colLabels: ["5"],
       cells: [{ row: 0, col: 0, value: 12, label: "punto 1", detail: "Neto +12,00", measured: true }]
     }, { tableId: "all-points" });
     expect(document.querySelector("svg").getAttribute("aria-describedby")).toBe("all-points");
     expect(document.querySelector("details")).toBeNull();

     const scatter = render("Puntos");
     const complete = document.createElement("table");
     complete.id = "all-points";
     document.body.appendChild(complete);
     scatter.pointScatter("chart", [{ label: "punto 1", v: 12, detail: "neto +12,00" }], { tableId: "all-points" });
     expect(document.querySelector("svg").getAttribute("aria-describedby")).toBe("all-points");
     expect(document.querySelector("details")).toBeNull();

     const curve = render("Sensibilidad", "parámetro periodo");
     const curveTable = document.createElement("table");
     curveTable.id = "all-points";
     document.body.appendChild(curveTable);
     curve.degradationCurve("chart", [{ k: "+1", v: 12, detail: "+1 · neto +12,00" }], { tableId: "all-points" });
     expect(document.querySelector("svg").getAttribute("aria-describedby")).toBe("all-points");
     expect(document.querySelector("details")).toBeNull();
   });

   it("exposes percentile rungs and the observed marker through one disclosure", () => {
    const charts = render("Drawdown real contra el simulado");
    charts.percentileLadder(
      "chart",
      [["p50", 142], ["p90", 208]],
      { digits: 2, observed: 215.1, observedName: "el drawdown real supera el p90 simulado" }
    );

    const disclosure = document.querySelector("details");
    expect(disclosure.querySelectorAll("summary")).toHaveLength(1);
    expect(disclosure.textContent).toContain("p50");
    expect(disclosure.textContent).toContain("142,00");
    expect(disclosure.textContent).toContain("p90");
    expect(disclosure.textContent).toContain("208,00");
    expect(disclosure.textContent).toContain("el drawdown real supera el p90 simulado");
    expect(disclosure.textContent).toContain("215,10");
  });
});
