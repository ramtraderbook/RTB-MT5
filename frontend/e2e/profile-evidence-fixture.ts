import { readFileSync } from "node:fs";
import { join, resolve } from "node:path";

export const profileStates = ["full", "sampled", "incomplete", "singleton", "legacy"] as const;
export type ProfileState = (typeof profileStates)[number];
const root = process.cwd();
const read = (path: string) => readFileSync(resolve(root, path), "utf8");
const hugeN = "1144561273430837494885949696427"; // 3^63, not a Number.
const metricUnits = {
  net_profit: "account_currency", max_drawdown: "account_currency", trade_count: "trades",
  score: "objective_ratio", return_to_max_drawdown: "ratio", profit_factor: "ratio",
  expected_payoff: "account_currency", gross_profit: "account_currency", gross_loss: "account_currency",
  win_rate_percent: "percent", max_drawdown_percent: "percent", max_stagnation_days: "days",
};

// Synthetic persisted-shaped descriptions, not receipts or a second statistical engine.
export function profileData(state: ProfileState): Record<string, unknown> | undefined {
  if (state === "legacy") return undefined;
  const singleton = state === "singleton", partial = state === "incomplete", sampled = state === "sampled";
  const planned = singleton ? "1" : "3", completed = singleton || partial ? "1" : "3";
  const N = singleton ? "1" : sampled ? hugeN : "3";
  const ids = singleton ? ["point-0"] : ["point-0", "point-1", "point-2"];
  const metrics = Object.fromEntries(Object.entries(metricUnits).map(([name, unit]) => {
    const retained = ["net_profit", "score", "max_drawdown", "trade_count", "return_to_max_drawdown"].includes(name);
    const one = singleton || partial;
    const valid = retained ? one ? "1" : name === "score" ? "2" : "3" : "0";
    const excluded = retained && name === "score" && !one ? "1" : "0";
    const missing = !retained ? planned : partial ? "2" : "0";
    const value = name === "score" ? 1 : name === "max_drawdown" ? 200 : name === "trade_count" ? 100 : name === "return_to_max_drawdown" ? -.01 : -2;
    const constant = name === "max_drawdown" || name === "trade_count";
    const observed = retained && !one;
    const statistics = !retained ? {} : one ? {
      minimum: value, maximum: value, mean: value, median: value, q1: null, q3: null,
      range: null, iqr: null, mad: null, population_variance: null, population_sd: null,
    } : constant ? {
      minimum: value, maximum: value, mean: value, median: value, q1: value, q3: value,
      range: 0, iqr: 0, mad: 0, population_variance: 0, population_sd: 0,
    } : name === "return_to_max_drawdown" ? {
      minimum: -.01, maximum: .005, mean: -1 / 600, median: 0, q1: -.005, q3: .0025,
      range: .015, iqr: .0075, mad: .005, population_variance: 14 / 360000, population_sd: .006236095644623235,
    } : name === "score" ? {
      minimum: 1, maximum: 2, mean: 1.5, median: 1.5, q1: 1.25, q3: 1.75,
      range: 1, iqr: .5, mad: .5, population_variance: .25, population_sd: .5,
    } : {
      minimum: -2, maximum: 1, mean: -1 / 3, median: 0, q1: -1, q3: .5,
      range: 3, iqr: 1.5, mad: 1, population_variance: 14 / 9, population_sd: 1.247219128924647,
    };
    const unavailable = retained && one ? Object.fromEntries(
      ["q1", "q3", "range", "iqr", "mad", "population_variance", "population_sd"].map((k) => [k, "singleton"]),
    ) : {};
    const dispositions = ids.map((id, i) => ({ point_id: id,
      state: partial && i > 0 || !retained ? "missing" : name === "score" && i === 2 ? "excluded" : "valid",
      reason: partial && i > 0 ? "incomplete_or_failed" : !retained ? "not_retained" : name === "score" && i === 2 ? "native_objective_exclusion" : null,
    }));
    const reasons = !retained ? { "missing:not_retained": planned } : partial ? { "missing:incomplete_or_failed": "2" }
      : name === "score" && !singleton ? { "excluded:native_objective_exclusion": "1" } : {};
    const cdf = !retained ? [] : !observed ? [{ value, numerator: "1", denominator: "1" }]
      : constant ? [{ value, numerator: "3", denominator: "3" }]
        : name === "score" ? [{ value: 1, numerator: "1", denominator: "2" }, { value: 2, numerator: "2", denominator: "2" }]
          : [{ value: name === "return_to_max_drawdown" ? -.01 : -2, numerator: "1", denominator: "3" }, { value: 0, numerator: "2", denominator: "3" }, { value: name === "return_to_max_drawdown" ? .005 : 1, numerator: "3", denominator: "3" }];
    return [name, { unit, denominator_basis: "planned", denominator: planned,
      counts: { valid, missing, nonfinite: "0", excluded }, reasons, dispositions,
      summary: { n: valid, state: !retained ? "unavailable" : one ? "singleton" : "observed",
        statistics, unavailable_reasons: unavailable, cdf } }];
  }));
  const axes = Array.from({ length: sampled ? 63 : 7 }, (_, i) => {
    const varying = !singleton && (sampled || i === 0);
    return { name: "axis-" + i, values: varying ? [1, 2, 3] : [1],
      planned_hits: varying ? ["1", "1", "1"] : [planned],
      completed_hits: varying ? partial ? ["1", "0", "0"] : ["1", "1", "1"] : [completed],
      unvisited_levels: varying && partial ? ["1", "2"] : [],
      hit_min: varying ? partial ? "0" : "1" : completed, hit_max: varying ? "1" : completed };
  });
  const supported = !sampled && !partial && !singleton;
  return { schema_version: 1, kind: "staged_joint_profile", state: "available",
    source_plan: { N, P: planned, method: "baseline-antipode-floyd-sha256-v1", seed_hex: "synthetic-fixed-seed",
      domains: axes.map((axis) => ({ name: axis.name, type: "int", unit: "native-unit", values: axis.values })) },
    statistics: { method: "empirical-type7-population-v1",
      population: { stage: "exploration", model: 1, window: ["2025-01-01", "2025-05-31"] },
      currency: "USD", drawdown_basis: "unknown", N, P: planned, A: planned, C: completed,
      selection: sampled ? "sampled" : "full", execution: partial ? "partial" : "complete",
      coverage: { planned: { numerator: planned, denominator: N }, completed: { numerator: completed, denominator: planned } },
      raw_counts: { raw_launches: null, retries: null, reuse: null, failures: null }, axis_hits: axes, metrics },
    neighbours: { method: "immediate-lattice-neighbours-v1", metrics: { net_profit: { centers: [{
      center: { point_id: singleton || partial ? "point-0" : "point-1" },
      status: supported ? "not_local_peak" : "insufficient_neighbour_evidence",
      support: { expected: singleton ? "0" : sampled ? "126" : partial ? "1" : "2", planned: partial ? "1" : supported ? "2" : "0", valid_completed: supported ? "2" : "0" },
      gaps: { center_minus_neighbour_max: { value: supported ? -1 : null, unavailable_reason: supported ? null : "insufficient_neighbour_evidence" },
        center_minus_neighbour_median: { value: supported ? .5 : null, unavailable_reason: supported ? null : "insufficient_neighbour_evidence" } },
      summary: supported ? { statistics: { minimum: -2, median: -.5, maximum: 1 } } : null,
      neighbours: [], insufficient_reasons: supported ? [] : ["insufficient_neighbour_evidence"],
      missing_neighbours: partial ? [{ point_id: "point-1", reason: "incomplete_or_failed" }] : [] }] } } },
    limitations: ["Synthetic UI fixture; not native receipt authority or market evidence"] };
}

export function oatProfileData(): Record<string, unknown> {
  const data = JSON.parse(JSON.stringify(profileData("full")));
  data.kind = "separate_oat_profile";
  data.state = "partial_provenance";
  data.oat_population_size = "3";
  data.source_plan.planned_hits = Object.fromEntries(data.statistics.axis_hits.map((axis: { name: string; planned_hits: string[] }) => [axis.name, axis.planned_hits]));
  data.statistics.population.stage = "sensitivity-oat";
  data.statistics.population.model = null;
  for (const field of ["N", "P", "A", "C", "selection", "execution"]) data.statistics[field] = null;
  data.statistics.coverage = { planned: null, completed: null };
  for (const axis of data.statistics.axis_hits) {
    for (const field of ["planned_hits", "completed_hits", "unvisited_levels", "hit_min", "hit_max"]) axis[field] = null;
  }
  for (const metric of Object.values(data.statistics.metrics) as { denominator_basis: string }[]) metric.denominator_basis = "measured_rows_only";
  data.neighbours.metrics.net_profit.centers[0].status = "insufficient_neighbour_evidence";
  data.neighbours.metrics.net_profit.centers[0].summary = null;
  return data;
}

export function profileHtml(state: ProfileState): string {
  // Execute the real page scripts against the existing grid fixture, not a second renderer.
  const source = read("report/grid/page.test.js");
  const start = source.indexOf("const SKELETON ="), end = source.indexOf("function render(data)");
  if (start < 0 || end <= start) throw new Error("Grid fixture seam changed");
  const fixture = new Function("readFileSync", "join", "REPORT", source.slice(start, end) + "\nreturn {skeleton:SKELETON,data:payload()};")(readFileSync, join, resolve(root, "report"));
  const evidence = profileData(state);
  fixture.data.profile_evidence = evidence;
  if (evidence) {
    const data = JSON.parse(JSON.stringify(evidence));
    const domains: { name: string; values: number[] }[] = data.source_plan.domains;
    const n = state === "singleton" || state === "incomplete" ? 1 : 3;
    const original = fixture.data.points[0];
    fixture.data.axis_names = domains.map((axis) => axis.name);
    fixture.data.points = Array.from({ length: n }, (_, i) => ({ ...original,
      label: "point-" + i, parameters: domains.map((axis) => [axis.name, String(axis.values.length === 1 ? axis.values[0] : axis.values[i])]),
      net_profit: [-2, 0, 1][i], score: [1, 2, null][i], return_to_max_drawdown: [-.01, 0, .005][i], selected: i === (n === 1 ? 0 : 1),
    }));
    fixture.data.selected_label = n === 1 ? "point-0" : "point-1";
    fixture.data.surface = { ...fixture.data.surface, layout: "none", panels: [], axis_aggregates: [],
      search_cost: n, selectable_count: n === 1 ? 1 : 2, excluded_count: n === 1 ? 0 : 1,
      median_net_profit: data.statistics.metrics.net_profit.summary.statistics.median,
      median_score: data.statistics.metrics.score.summary.statistics.median,
    };
  }
  const css = ["tokens.css", "base.css", "profile-evidence.css"].map((p) => read("report/shared/" + p)).join("\n");
  const js = ["format.js", "charts.js", "criteria.js", "snapshot-renderer.js", "profile-evidence.js"].map((p) => read("report/shared/" + p)).join("\n") + "\n" + read("report/grid/page.js");
  const payload = JSON.stringify(fixture.data).replace(/</g, "\\u003c");
  return '<!doctype html><html lang="es"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><meta http-equiv="Content-Security-Policy" content="default-src \'none\'; style-src \'unsafe-inline\'; script-src \'unsafe-inline\'; img-src data:; connect-src \'none\'; base-uri \'none\'; form-action \'none\'"><title>Profile fixture</title><style>' + css + '</style></head><body>' + fixture.skeleton + '<script>document.getElementById("report-data").textContent=' + JSON.stringify(payload) + ';</script><script>' + js + '</script></body></html>';
}
