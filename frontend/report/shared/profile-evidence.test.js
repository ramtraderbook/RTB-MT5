import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { describe, expect, it } from "vitest";
import { oatProfileData, profileData, profileStates } from "../../e2e/profile-evidence-fixture";

const source = readFileSync(resolve("report/shared/profile-evidence.js"), "utf8");
const format = readFileSync(resolve("report/shared/format.js"), "utf8");
const copySource = readFileSync(resolve("../backend/src/rtb/reporting/copy_es.py"), "utf8");
const copy = Object.fromEntries([...copySource
  .matchAll(/"(pe_[a-zA-Z_]+)":\s*(\((?:\s*"(?:[^"\\]|\\.)*"\s*)+\)|"(?:[^"\\]|\\.)*"),/g)]
  .map((entry) => [entry[1], [...entry[2].matchAll(/"(?:[^"\\]|\\.)*"/g)]
    .map((part) => JSON.parse(part[0])).join("")]));
function render(data) {
  document.body.innerHTML = '<section id="panel-profile" aria-labelledby="profile-h"></section>';
  new Function("evidence", format + "\n" + source + "\nRTBFormat.applyCopy(" + JSON.stringify(copy) + ");RTBProfileEvidence.render(document.getElementById('panel-profile'),evidence,RTBFormat);")(data);
  return document.getElementById("panel-profile");
}

describe("persisted profile evidence only", () => {
  it.each(profileStates)("renders %s without inventing a verdict", (state) => {
    const host = render(profileData(state));
    expect(host.textContent).not.toMatch(/\?pe_/);
    expect(host.querySelector("h2").id).toBe("profile-h");
    expect(host.querySelectorAll("th:not([scope])")).toHaveLength(0);
    if (state === "legacy") expect(host.textContent).toContain(copy.pe_unavailable);
    else {
      expect(host.textContent).toContain("empirical-type7-population-v1");
      expect(host.querySelectorAll(".pe-scroll").length).toBeGreaterThan(0);
      for (const region of host.querySelectorAll(".pe-scroll")) expect(region.tabIndex).toBe(0);
      for (let i = 0; i < 7; i++) expect(host.textContent).toContain("axis-" + i);
    }
  });
  it("preserves huge counts/fractions without invoking Number on strings", () => {
    const data = profileData("sampled");
    const before = JSON.stringify(data);
    const host = render(data);
    expect(host.textContent).toContain("3 / 1144561273430837494885949696427");
    expect(host.textContent).not.toContain("100%");
    expect(JSON.stringify(data)).toBe(before);
    expect(source).not.toMatch(/Number\(/);
  });
  it.each([undefined, null, {}, { schema_version: 2 }, { schema_version: true }, { state: "unavailable", reason: "unsupported_profile_evidence_version" }])("keeps unsupported or absent evidence unavailable: %j", (data) => {
    expect(render(data).textContent).toContain(copy.pe_unavailable);
  });
  it("keeps independent metric reasons, nulls and overflow visible", () => {
    const data = profileData("incomplete");
    data.statistics.metrics.score.counts = { valid: "0", missing: "1", nonfinite: "1", excluded: "1" };
    data.statistics.metrics.score.reasons = { numerical_overflow: "1", not_retained: "1", objective: "1" };
    data.statistics.metrics.score.summary.statistics.median = null;
    data.statistics.metrics.score.summary.unavailable_reasons.median = "numerical_overflow";
    const host = render(data);
    expect(host.textContent).toContain("numerical_overflow");
    expect(host.textContent).toContain("not_retained");
    expect(host.textContent).toContain("objective");
    expect(host.textContent).toContain("1 / 3");
    expect(host.textContent).toContain("insufficient_neighbour_evidence");
  });
  it("labels OAT input provenance without deriving model or admitted completion", () => {
    const data = oatProfileData();
    const host = render(data);
    expect(host.textContent).toContain(copy.pe_oat);
    expect(host.textContent).toContain("measured_rows_only");
    expect(host.textContent).toContain(copy.pe_unknown);
    expect(host.textContent).toContain("partial_provenance");
    expect(host.textContent).toContain(copy.pe_source_planned);
    for (let i = 0; i < 7; i++) expect(host.textContent).toContain("axis-" + i);
    expect(host.querySelector(".pe-legend").textContent).toContain(copy.pe_legend_unavailable);
  });
  it("uses text nodes for hostile payloads and preserves all independent axes", () => {
    const data = profileData("full");
    data.statistics.population.stage = '<img src=x onerror="fetch(1)">';
    data.source_plan.seed_hex = "</script><script>evil()</script>";
    const host = render(data);
    expect(host.querySelector("img,script")).toBeNull();
    expect(host.textContent).toContain("<img src=x");
    expect(host.textContent).toContain("</script>");
    expect(host.querySelectorAll("summary").length).toBeGreaterThan(7);
  });
  it("renders singleton unavailable dispersion rather than stable zero", () => {
    const host = render(profileData("singleton"));
    expect(host.textContent).toContain(copy.pe_singleton);
    expect(host.textContent).toContain("singleton");
    expect(host.textContent).toContain(copy.pe_constant);
  });
});


describe("F3 shared Python public contract candidate", () => {
  const candidate = JSON.parse(readFileSync(resolve(
    "../backend/tests/fixtures/profile-evidence/sensitivity-oat.json"), "utf8"));
  it("renders the same expected partial-provenance payload without mutation", () => {
    expect(candidate.preparation_status).toBe("UNVERIFIED_SOURCE_DERIVED_EXPECTED");
    const data = candidate.payload;
    const before = JSON.stringify(data);
    const host = render(data);
    expect(host.textContent).toContain("sensitivity");
    expect(host.textContent).toContain("partial_provenance");
    expect(host.textContent).toContain("measured_rows_only");
    expect(host.textContent).toContain("native_write_time_inputs_and_window_only");
    expect(host.textContent).toContain("x · bars");
    expect(host.textContent).toContain(data.source_plan.plan_digest);
    expect(host.textContent).not.toMatch(/\?pe_/);
    expect(JSON.stringify(data)).toBe(before);
  });
  it("detects a renamed public stage through lost expected renderer text", () => {
    const data = structuredClone(candidate.payload);
    data.statistics.population.renamed_stage = data.statistics.population.stage;
    delete data.statistics.population.stage;
    // Renderer does not authenticate schema/digests: expected visible text is the oracle.
    const paragraphs = [...render(data).querySelectorAll("p")];
    expect(paragraphs.some((p) => p.textContent.includes("sensitivity"))).toBe(false);
  });
  it("renders unsupported schema drift as unavailable", () => {
    const data = structuredClone(candidate.payload);
    data.schema_version = 2;
    expect(render(data).textContent).toContain(copy.pe_unavailable);
  });
});


describe("F4 persisted population window presentation", () => {
  it.each(["full", "incomplete"])("renders endpoint pairs consistently at %s", (state) => {
    const data = profileData(state);
    data.statistics.population.window = ["2020-01-01", "2021-05-31"];
    const before = JSON.stringify(data);
    const host = render(data);
    expect(host.textContent).toContain("2020-01-01 → 2021-05-31");
    expect(JSON.stringify(data)).toBe(before);
  });
  it.each([
    ["2020-01-01T12:34:56Z", "2021-05-31T01:02:03.123456Z"],
    ["2020-01-01T00:00:00+02:00", "2021-05-31T00:00:00-03:00"],
    ["2020-01-01T00:00:00.000001Z", "2021-05-31T23:59:59.999999+00:00"],
  ])("preserves precision and offsets: %s to %s", (from, to) => {
    const data = profileData("full");
    data.statistics.population.window = [from, to];
    const before = JSON.stringify(data);
    const host = render(data);
    expect(host.textContent).toContain(from + " → " + to);
    expect(JSON.stringify(data)).toBe(before);
  });
  it("uses the same window text in a narrow simulated DOM without changing stage or source", () => {
    const data = oatProfileData();
    data.statistics.population.window = ["2020-01-01", "2021-05-31"];
    const before = JSON.stringify(data);
    const previous = window.innerWidth;
    try {
      Object.defineProperty(window, "innerWidth", { configurable: true, value: 360 });
      const host = render(data);
      expect(host.textContent).toContain("2020-01-01 → 2021-05-31");
      expect(host.textContent).toContain(data.statistics.population.stage);
      expect(JSON.stringify(data)).toBe(before);
    } finally {
      Object.defineProperty(window, "innerWidth", { configurable: true, value: previous });
    }
  });
});


describe("persisted marginal and independent scalar descriptions", () => {
  it("retains declared source axes when marginal counters are absent", () => {
    const data = oatProfileData();
    data.statistics.axis_hits = null;
    const host = render(data);
    for (let i = 0; i < 7; i++) expect(host.textContent).toContain("axis-" + i);
    expect(host.textContent).toContain(copy.pe_source_planned);
    expect(host.querySelectorAll("th:not([scope])")).toHaveLength(0);
  });
  it("does not discard net observations because score is objective-excluded", () => {
    const data = profileData("full");
    const before = JSON.stringify(data);
    const host = render(data);
    expect(data.statistics.metrics.net_profit.counts.valid).toBe("3");
    expect(data.statistics.metrics.score.counts.excluded).toBe("1");
    expect(host.textContent).toContain("native_objective_exclusion");
    expect(host.textContent).toContain("3 / 3");
    expect(JSON.stringify(data)).toBe(before);
  });
  it.each([
    ["zero", 0, "0"], ["positive", 3, "3"],
    ["maximum safe", Number.MAX_SAFE_INTEGER, "9007199254740991"],
    ["unsafe", Number.MAX_SAFE_INTEGER + 1, "—"], ["negative", -1, "—"],
    ["fraction", 0.5, "—"], ["NaN", NaN, "—"],
    ["positive infinity", Infinity, "—"], ["negative infinity", -Infinity, "—"],
    ["zero string", "0", "0"], ["leading zero string", "0003", "0003"],
    ["huge string", "1144561273430837494885949696427", "1144561273430837494885949696427"],
    ["huge leading zero string", "0001144561273430837494885949696427", "0001144561273430837494885949696427"],
  ])("H2 exact count cell: %s", (_label, value, expected) => {
    const data = profileData("full");
    data.statistics.N = value;
    const before = JSON.stringify(data);
    const host = render(data);
    expect(host.querySelector("table tbody tr td").textContent).toBe(expected);
    expect(Object.is(data.statistics.N, value)).toBe(true);
    expect(JSON.stringify(data)).toBe(before);
  });
  it("H2 numeric axis hit cells preserve digit-string ranges", () => {
    const data = profileData("full");
    Object.assign(data.statistics.axis_hits[0], {
      planned_hits: [0, "1", "2"], completed_hits: [Number.MAX_SAFE_INTEGER, "0", "1"],
      hit_min: "0000", hit_max: "001",
    });
    const before = JSON.stringify(data);
    const host = render(data);
    const axis = [...host.querySelectorAll("details")].find((el) =>
      el.querySelector("summary").textContent.startsWith("axis-0 ·"));
    const cells = axis.querySelector("tbody tr").children;
    expect(cells[1].textContent).toBe("0");
    expect(cells[2].textContent).toBe("9007199254740991");
    expect(axis.textContent).toContain("0000 / 001");
    expect(JSON.stringify(data)).toBe(before);
  });
  it("uses exact planned denominators and reconciled bounded fixture counts", () => {
    for (const state of profileStates.filter((v) => v !== "legacy")) {
      const data = profileData(state);
      for (const metric of Object.values(data.statistics.metrics)) {
        const total = Object.values(metric.counts).reduce((n, value) => n + BigInt(value), 0n);
        expect(total).toBe(BigInt(metric.denominator));
        expect(metric.counts.valid).toBe(metric.summary.n);
      }
    }
  });
});
