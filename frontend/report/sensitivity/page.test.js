/* The sensitivity page, EXECUTED.
 *
 * The one thing here a reader cannot verify by eye is the INVERTED tone
 * on the degradation column: a degradation is a FALL, so the sign that
 * paints every other number green has to be flipped for that one. Get it
 * wrong and the worst point on the sweep is the greenest cell on the
 * page. */

import { beforeEach, describe, expect, it } from "vitest";
import { oatProfileData } from "../../e2e/profile-evidence-fixture";
import {
  COPY,
  FOOT,
  HEAD,
  assertCopyIsComplete,
  criterion,
  identity,
  renderPage,
} from "../shared/robustness-fixture.js";

/* COPIED FROM `html_robustness._SENSITIVITY`, attribute for attribute.
 * The first revision wrote `class="curves"` and `id="panel-points"`
 * against an emitted `class="grid2"` and `id="panel-table"`, and nothing
 * failed — the page script queries by id, so drift in anything it does
 * not query is invisible here. That is a real limit of these tests, now
 * stated in the fixture rather than denied by it. */
const SKELETON = `${HEAD}
    <section class="panel" id="panel-profile" aria-labelledby="profile-h"></section>
    <section class="panel" id="panel-curves" aria-labelledby="curves-h">
      <div class="grid2" id="curves"></div>
      <p class="absent" id="curves-absent" hidden></p>
    </section>
    <section class="panel" id="panel-table" aria-labelledby="table-h">
      <div class="scroll nocap"><table id="tbl-points"></table></div>
    </section>
${FOOT}`;

function point(offset, net, degradation, overrides = {}) {
  return {
    offset,
    value: 2 + offset,
    net_profit: net,
    degradation,
    profit_factor: 1.2,
    total_trades: 40,
    max_drawdown: 180.0,
    ...overrides,
  };
}

function payload(overrides = {}) {
  return {
    copy: COPY,
    generated_at: "2026-08-04 14:00:00",
    identity: { ...identity(), stage: "sensitivity" },
    criteria: [criterion({ key: "sn_c_robust_fraction" })],
    measured_count: 6,
    baseline_net_profit: 155.3,
    curves: [
      {
        param_name: "period",
        points: [point(-2, 61.0, 0.607), point(-1, 96.4, 0.379), point(1, 171.8, -0.106)],
      },
      {
        param_name: "threshold",
        points: [point(-1, -42.0, 1.27), point(1, 140.2, 0.097), point(2, 130.0, 0.163)],
      },
    ],
    ...overrides,
  };
}

const render = (data) => renderPage(SKELETON, "sensitivity", data);

const rows = () => [...document.querySelectorAll("#tbl-points tbody tr")];

describe("the sensitivity page", () => {
  beforeEach(() => {
    document.body.innerHTML = "";
  });

  it("renders end to end without throwing", () => {
    render(payload());
    expect(document.getElementById("page-title").textContent).toBe("Sensibilidad");
    expect(rows()).toHaveLength(6);
  });

  it("draws one curve per parameter, never one chart for the sweep", () => {
    /* A single chart would put two parameters on one x-axis, and the
     * offsets of different parameters are not the same quantity. */
    render(payload());
    expect(document.querySelectorAll("#curves figure")).toHaveLength(2);
    expect(document.querySelectorAll("#curves svg")).toHaveLength(2);
    const captions = [...document.querySelectorAll("#curves figcaption")].map(
      (node) => node.textContent
    );
    expect(captions).toEqual(["parámetro period", "parámetro threshold"]);
  });

  it("reuses the complete point table for every degradation curve", () => {
      render(payload());
      expect(document.querySelectorAll("#curves svg")).toHaveLength(2);
      document.querySelectorAll("#curves svg").forEach((chart) => {
        expect(chart.getAttribute("aria-describedby")).toBe("tbl-points");
      });
      expect(document.querySelector("#curves details")).toBeNull();
    });

    it("paints a FALL red and a gain green on the degradation column", () => {
    /* THE INVERSION. `degradation` is positive when the perturbed point
     * did WORSE, so its tone is the opposite of every neighbouring
     * column's. */
    render(payload());
    const degradation = rows().map((row) => row.children[4].className);
    expect(degradation[0]).toContain("neg"); // +60,7 % fall
    expect(degradation[1]).toContain("neg"); // +37,9 % fall
    expect(degradation[2]).toContain("pos"); // -10,6 %: it beat the centre
  });

  it("gives an unmeasurable degradation no tone at all", () => {
    /* `null` is the losing-baseline case: a fall from a number that made
     * no money is not a proportion. Neither red nor green — a colour
     * would be a claim about a comparison that did not happen. */
    render(
      payload({
        curves: [{ param_name: "period", points: [point(1, 96.4, null)] }],
      })
    );
    expect(rows()[0].children[4].className).toBe("ink ");
    expect(rows()[0].children[4].textContent).toBe("—");
  });

  it("keeps the net column on its own, uninverted, sign", () => {
    /* The proof the inversion above is deliberate and scoped: the same
     * row's net profit is green while its degradation is red. */
    render(payload());
    const worst = rows()[3];
    expect(worst.children[3].className).toContain("neg");
    expect(worst.children[4].className).toContain("neg");
    const recovered = rows()[2];
    expect(recovered.children[3].className).toContain("pos");
    expect(recovered.children[4].className).toContain("pos");
  });

  it("never tags a baseline row, because no curve can contain one", () => {
    /* REPLACES a test asserting the opposite, which is why it is worth
     * keeping rather than deleting. The unperturbed run carries
     * `param_name = null`, so `sensitivity_view` gives it to no curve
     * and it never reaches this table — `generate_perturbation_grid`
     * emits offset 0 only on that point. The old fixture injected
     * offset-0 points INSIDE a curve to make the tag appear, so the test
     * validated a document the generator cannot emit. */
    render(payload());
    expect(rows().filter((row) => row.querySelector(".tag"))).toHaveLength(0);
    expect(rows().map((row) => row.children[1].textContent.trim())).not.toContain("0");
  });

  it("takes the worst point across every curve, not within one", () => {
    /* A per-curve minimum would report -42 for `threshold` and 96,4 for
     * `period`, and the headline would name whichever curve came last. */
    render(payload());
    expect(document.getElementById("kpis").textContent).toContain("-42,00");
  });

  it("declares an absent sweep instead of drawing nothing", () => {
    render(payload({ curves: [] }));
    expect(document.getElementById("curves-absent").hidden).toBe(false);
    expect(document.getElementById("curves-absent").textContent).toBe(
      "Sin puntos perturbados."
    );
    expect(document.querySelectorAll("#curves figure")).toHaveLength(0);
  });

  it("renders a point whose parameter value could not be read", () => {
    render(
      payload({
        curves: [{ param_name: "period", points: [point(1, 155.3, null, { value: null })] }],
      })
    );
    expect(rows()[0].children[2].textContent).toBe("—");
    expect(rows()[0].children[4].textContent).toBe("—");
  });

  it("does not repeat the deck as the verdict body", () => {
    render(payload());
    expect(document.getElementById("outcome-body").textContent).not.toBe(
      document.getElementById("page-deck").textContent
    );
  });

  it("never renders a missing copy key or an unsubstituted placeholder", () => {
    render(payload());
    assertCopyIsComplete(expect);
  });
});


describe("separate OAT persisted profile in the real sensitivity page", () => {
  it("retains measured-row descriptions without granting model or completion", () => {
    render(payload({ profile_evidence: oatProfileData() }));
    const host = document.getElementById("panel-profile");
    expect(host.textContent).toContain(COPY.pe_oat);
    expect(host.textContent).toContain("partial_provenance");
    expect(host.textContent).toContain("measured_rows_only");
    expect(host.textContent).toContain(COPY.pe_source_planned);
    expect(host.textContent).toContain(COPY.pe_unknown);
    expect(host.querySelectorAll("th:not([scope])")).toHaveLength(0);
    for (let i = 0; i < 7; i++) expect(host.textContent).toContain("axis-" + i);
    expect(rows()).toHaveLength(6);
    assertCopyIsComplete(expect);
  });
  it.each([undefined, { schema_version: 2 }, { schema_version: true }])("keeps legacy or unknown evidence unavailable: %j", (profile_evidence) => {
    render(payload({ profile_evidence }));
    expect(document.getElementById("panel-profile").textContent).toContain(COPY.pe_unavailable);
    expect(rows()).toHaveLength(6);
  });
});
