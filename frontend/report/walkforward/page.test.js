/* The walk-forward page, EXECUTED.
 *
 * What this pins is the reading the generic aggregate page could not
 * give: folds laid out on a REAL time axis, and the concentration fold
 * named rather than merely scored. */

import { beforeEach, describe, expect, it } from "vitest";
import {
  COPY,
  FOOT,
  HEAD,
  assertCopyIsComplete,
  criterion,
  identity,
  renderPage,
} from "../shared/robustness-fixture.js";

const SKELETON = `${HEAD}
    <section class="panel" id="panel-timeline">
      <figure><div class="chart" id="c-timeline"></div></figure>
      <p class="absent" id="timeline-absent" hidden></p>
    </section>
    <section class="panel" id="panel-table">
      <div class="scroll nocap"><table id="tbl-folds"></table></div>
    </section>
${FOOT}`;

function fold(index, net, share, overrides = {}) {
  return {
    index,
    from_date: `${2018 + index}-01-01`,
    to_date: `${2018 + index}-12-31`,
    net_profit: net,
    profit_factor: 1.1,
    expected_payoff: net / 20,
    total_trades: 20 + index,
    max_drawdown: 100.0,
    max_drawdown_percent: 1.0,
    share_of_total: share,
    profitable: net > 0,
    ...overrides,
  };
}

function payload(overrides = {}) {
  return {
    copy: COPY,
    generated_at: "2026-08-04 14:00:00",
    identity: identity(),
    criteria: [
      criterion(),
      criterion({
        key: "wf_c_profit_share",
        measured: 0.425,
        threshold: 0.65,
        direction: "at_most",
        margin: 0.225,
        margin_share: 0.346,
        passed: true,
      }),
    ],
    total_net_profit: 155.3,
    profitable_count: 3,
    concentration_fold: 3,
    /* SHARES AS `walk_forward_view` NOW EMITS THEM: of the GROSS profit
     * (42.1 + 112.0 + 109.2 = 263.3), and `null` for a losing fold. The
     * first revision of this fixture gave losing folds negative shares
     * against |total|, a payload the view cannot produce — so the
     * `share_of_total === null` branches, which are the common real
     * case, were executed by no test at all. */
    folds: [
      fold(1, 42.1, 0.160),
      fold(2, -88.4, null),
      fold(3, 112.0, 0.425),
      fold(4, -19.6, null),
      fold(5, 109.2, 0.415),
    ],
    ...overrides,
  };
}

const render = (data) => renderPage(SKELETON, "walkforward", data);

describe("the walk-forward page", () => {
  beforeEach(() => {
    document.body.innerHTML = "";
  });

  it("renders end to end without throwing", () => {
    render(payload());
    expect(document.getElementById("page-title").textContent).toBe("Walk-forward");
    expect(document.querySelectorAll("#tbl-folds tbody tr")).toHaveLength(5);
    expect(document.querySelectorAll("#c-timeline svg")).toHaveLength(1);
  });

  it("exposes fold windows and their pointer details through one keyboard disclosure", () => {
      render(payload());
      const disclosure = document.querySelector("#c-timeline details");
      expect(disclosure.querySelectorAll("summary")).toHaveLength(1);
      expect(disclosure.textContent).toContain("fold 1");
      expect(disclosure.textContent).toContain("2019-01-01 → 2019-12-31");
      expect(disclosure.textContent).toContain("neto +42,10");

    });

    it("names the concentration fold rather than only scoring it", () => {
    /* "The run failed on profit share" is far less useful than "one fold
     * produced 72% of it, and it was fold 3". */
    render(payload());
    const kpis = document.getElementById("kpis").textContent;
    expect(kpis).toContain("42,5 %");
    expect(kpis).toContain("del fold 3");
  });

  it("tags the concentration fold in the table too", () => {
    render(payload());
    const rows = [...document.querySelectorAll("#tbl-folds tbody tr")];
    const tagged = rows.filter((row) => row.querySelector(".tag"));
    expect(tagged).toHaveLength(1);
    expect(tagged[0].children[0].textContent).toContain("3");
  });

  it("keeps the folds in window order, never sorted by result", () => {
    /* Time order IS the subject. A table sorted by net would put the
     * best window first and destroy the only reading this page has. */
    render(payload());
    const first = [...document.querySelectorAll("#tbl-folds tbody tr")].map(
      (row) => row.children[0].textContent.trim().charAt(0)
    );
    expect(first).toEqual(["1", "2", "3", "4", "5"]);
  });

  it("does not repeat the deck as the verdict body", () => {
    /* An earlier revision printed the same paragraph twice, three
     * centimetres apart. */
    render(payload());
    const deck = document.getElementById("page-deck").textContent;
    const body = document.getElementById("outcome-body").textContent;
    expect(body).not.toBe(deck);
    expect(body).toContain("2 de 2");
  });

  it("renders a losing fold's absent share as a dash, never as zero", () => {
    /* `null` here means "did not contribute to the profit", which is not
     * "contributed nothing". A 0 % in that cell would be a measurement
     * the view deliberately refuses to make. */
    render(payload());
    const shares = [...document.querySelectorAll("#tbl-folds tbody tr")].map(
      (row) => row.children[row.children.length - 1].textContent
    );
    expect(shares[1]).toBe("—");
    expect(shares[3]).toBe("—");
    expect(shares[2]).toContain("42,5");
  });

  it("declares an absent timeline instead of drawing an empty axis", () => {
    render(payload({ folds: [] }));
    expect(document.getElementById("timeline-absent").hidden).toBe(false);
    expect(document.getElementById("c-timeline").textContent).toBe("");
  });

  it("survives a fold whose window dates cannot be parsed", () => {
    /* A malformed date must cost that fold's band, never the page. */
    render(payload({ folds: [fold(1, 10.0, 1.0, { from_date: "n/a", to_date: "n/a" })] }));
    expect(document.getElementById("timeline-absent").hidden).toBe(false);
    expect(document.querySelectorAll("#tbl-folds tbody tr")).toHaveLength(1);
  });

  it("never renders a missing copy key or an unsubstituted placeholder", () => {
    render(payload());
    assertCopyIsComplete(expect);
  });
    it("renders intended UTF-8 text without mojibake", () => {
      render(payload());
      const text = document.querySelector(".wrap").textContent;
      expect(text).toContain("·");
      expect(text).not.toMatch(/[ÂâÎ�]/);
    });

});
