/* The Monte Carlo page, EXECUTED.
 *
 * The stage that had no view at all, so it also had no runtime coverage.
 * What this pins is the one judgement the page makes on its own: WHERE
 * the real drawdown sits on the simulated ladder, and the fact that the
 * label is a rung it cleared rather than an interpolated percentile. */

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
    <section class="panel" id="panel-drawdown">
      <header><h2 id="drawdown-h">El drawdown real contra el simulado</h2></header><figure><div class="chart" id="c-drawdown"></div></figure>
      <p class="note tight" id="drawdown-verdict"></p>
    </section>
    <section class="panel" id="panel-expectancy">
      <div class="verdict" id="exp-verdict">
        <header>
          <span class="flag"><span class="dot" id="exp-dot"></span
          ><span id="exp-flag"></span></span>
          <h3 id="exp-headline"></h3>
        </header>
        <p class="note" id="exp-body"></p>
      </div>
      <figure><div class="chart" id="c-expectancy"></div></figure>
    </section>
    <section class="panel" id="panel-profit">
      <header><h2 id="profit-h">Resultado simulado</h2></header><figure><div class="chart" id="c-profit"></div></figure>
    </section>
    <section class="panel" id="panel-streak">
      <header><h2 id="streak-h">Racha perdedora simulada</h2></header><figure><div class="chart" id="c-streak"></div></figure>
    </section>
${FOOT}`;

function band(key, points, observed, label) {
  return {
    key,
    unit: "currency",
    digits: 2,
    points,
    observed,
    observed_percentile_label: label,
  };
}

function payload(overrides = {}) {
  return {
    copy: COPY,
    generated_at: "2026-08-04 14:00:00",
    identity: identity(),
    /* IN THE ORDER `monte_carlo_view` builds them: the gate's own
     * comparison first, then the two context rows. */
    criteria: [
      criterion({
        key: "mc_c_real_vs_p90",
        measured: 215.1,
        threshold: 208.0,
        unit: "currency",
        margin: -7.1,
        margin_share: -0.034,
        passed: false,
      }),
      criterion({
        key: "mc_c_risk_of_ruin",
        measured: 0.0,
        threshold: null,
        margin: null,
        margin_share: null,
        passed: null,
      }),
      criterion({
        key: "mc_c_prob_negative",
        measured: 0.21,
        threshold: null,
        margin: null,
        margin_share: null,
        passed: null,
      }),
    ],
    n_simulations: 1000,
    seed: 8134729,
    methods: ["cost", "reorder"],
    starting_balance: 10000.0,
    ruin_threshold_pct: 50.0,
    risk_of_ruin: 0.0,
    prob_end_negative: 0.21,
    drawdown: band(
      "mc_band_drawdown",
      [["p50", 142.0], ["p80", 196.0], ["p90", 208.0], ["p95", 241.0]],
      215.1,
      "p90"
    ),
    profit: band(
      "mc_band_profit",
      [["p10", -58.0], ["p50", 151.0], ["p90", 372.0]],
      null,
      null
    ),
    losing_streak: band(
      "mc_band_streak",
      [["p50", 5.0], ["p90", 8.0], ["max", 13.0]],
      null,
      null
    ),
    expectancy_low: -0.09,
    expectancy_mid: 1.16,
    expectancy_high: 2.41,
    expectancy_verdict: "crosses",
    drawdown_verdict: "beyond",
    ...overrides,
  };
}

const render = (data) => renderPage(SKELETON, "montecarlo", data);

describe("the Monte Carlo page", () => {
  beforeEach(() => {
    document.body.innerHTML = "";
  });

  it("renders end to end without throwing", () => {
    render(payload());
    expect(document.getElementById("page-title").textContent).toBe("Monte Carlo");
    expect(document.querySelectorAll("#tbl-criteria tbody tr")).toHaveLength(3);
    // Four ladders: drawdown, expectancy, profit, losing streak.
    expect(document.querySelectorAll("svg").length).toBe(4);
  });

  it("offers each percentile ladder through one keyboard disclosure", () => {
      render(payload());
      const drawdown = document.querySelector("#c-drawdown details");
      expect(drawdown.querySelector("summary").textContent).toBe("El drawdown real contra el simulado");
      expect(drawdown.textContent).toContain("p90");
      expect(drawdown.textContent).toContain("208,00");
      expect(drawdown.textContent).toContain("el drawdown real supera el p90 simulado");
      expect(drawdown.textContent).toContain("215,10");
      expect(drawdown.querySelectorAll("summary")).toHaveLength(1);
      expect(document.querySelectorAll("details")).toHaveLength(4);
    });

    it("names the rung the real drawdown cleared", () => {
    render(payload());
    const headline = document.getElementById("outcome-headline").textContent;
    expect(headline).toContain("p90");
    expect(document.getElementById("drawdown-verdict").textContent).toContain("p90");
  });

  it("says the drawdown is ordinary when it clears no rung", () => {
    render(
      payload({
        drawdown_verdict: "within",
        drawdown: band(
          "mc_band_drawdown",
          [["p50", 142.0], ["p80", 196.0], ["p90", 208.0], ["p95", 241.0]],
          40.0,
          null
        ),
      })
    );
    expect(document.getElementById("outcome-headline").textContent).toBe(
      "el drawdown real queda dentro de lo corriente"
    );
  });

  it("warns from p90, the rung the gate actually refuses on", () => {
    /* THIS TEST WAS THE DEFECT. It keyed the panel's tone to p95 because
     * p95 is the LAST rung on the ladder — and the ladder's shape has no
     * authority over which comparison the pipeline makes.
     * `default_monte_carlo_criterion` is `real_max_drawdown <= dd_p90`,
     * so the panel stayed calm through exactly the drawdowns that reject
     * the candidate. */
    render(payload());
    expect(document.getElementById("outcome").className).toContain("warn");

    render(
      payload({
        drawdown_verdict: "within",
        drawdown: band(
          "mc_band_drawdown",
          [["p50", 142.0], ["p80", 196.0], ["p90", 208.0], ["p95", 241.0]],
          150.0,
          "p50"
        ),
      })
    );
    expect(document.getElementById("outcome").className).toContain("info");
  });

  it("stays calm at EXACTLY p90, where the gate still passes", () => {
    /* THE BOUNDARY A RE-JUDGMENT CAUGHT. `observed_percentile_label` is
     * inclusive, so it returns "p90" here — but the gate is
     * `real <= dd_p90`, which passes. The page used to paint amber and
     * print "supera el p90" directly above a criteria row reading
     * `cumple`. It now branches on a verdict computed beside that
     * criterion, so the two cannot disagree. */
    render(
      payload({
        drawdown_verdict: "within",
        drawdown: band(
          "mc_band_drawdown",
          [["p50", 142.0], ["p80", 196.0], ["p90", 208.0], ["p95", 241.0]],
          208.0,
          "p90"
        ),
      })
    );
    expect(document.getElementById("outcome").className).toContain("info");
    expect(document.getElementById("outcome-headline").textContent).not.toContain("supera");
  });

  it("says the comparison was not made when no drawdown was supplied", () => {
    /* "Nobody passed the real drawdown" is not "it was ordinary".
     * `real_max_drawdown` is optional on the view, and collapsing the
     * two printed a flattering claim about a comparison that never
     * happened. */
    render(
      payload({
        drawdown_verdict: "absent",
        drawdown: band(
          "mc_band_drawdown",
          [["p50", 142.0], ["p90", 208.0]],
          null,
          null
        ),
      })
    );
    const headline = document.getElementById("outcome-headline").textContent;
    expect(headline).toContain("no se informó");
    expect(headline).not.toContain("dentro de lo corriente");
  });

  it("reports an expectancy interval that contains zero", () => {
    render(payload());
    expect(document.getElementById("exp-verdict").className).toContain("warn");
    expect(document.getElementById("exp-headline").textContent).toContain("cero");
  });

  it("reports an expectancy interval clear of zero", () => {
    render(payload({ expectancy_verdict: "above", expectancy_low: 0.2 }));
    expect(document.getElementById("exp-verdict").className).toContain("good");
  });

  it("does not call an ENTIRELY NEGATIVE interval clear of zero", () => {
    /* THE ONE A BOOLEAN COULD NOT CARRY. `[-2.40, -0.20]` does not
     * contain zero, so a `crosses` flag was false and the page printed
     * "queda por encima del cero" — in green — about a measurement
     * saying the opposite. Three cases need three values. */
    render(
      payload({
        expectancy_verdict: "below",
        expectancy_low: -2.4,
        expectancy_mid: -1.1,
        expectancy_high: -0.2,
      })
    );
    const headline = document.getElementById("exp-headline").textContent;
    expect(headline).toContain("por debajo");
    expect(headline).not.toContain("por encima");
    expect(document.getElementById("exp-verdict").className).not.toContain("good");
  });

  it("falls to the SEVERE branch on a verdict it cannot read", () => {
    /* Never the flattering one: a payload this page cannot parse is not
     * evidence of an edge. */
    render(payload({ expectancy_verdict: "who-knows" }));
    expect(document.getElementById("exp-verdict").className).not.toContain("good");
    expect(document.getElementById("exp-headline").textContent).toContain("por debajo");
  });

  it("renders a criterion with no threshold as unmeasurable, not failed", () => {
    render(payload());
    const rows = [...document.querySelectorAll("#tbl-criteria tbody tr")];
    // `mc_c_prob_negative`: a measurement nothing gates on at all.
    const unmeasurable = rows[2];
    expect(unmeasurable.textContent).toContain("sin veredicto");
    expect(unmeasurable.textContent).not.toContain("no cumple");
    expect(unmeasurable.textContent).toContain("el gate no lo evalúa");
    // And `mc_c_risk_of_ruin`: the config CAN declare a ceiling, but the
    // criterion the driver installs never reads it. Same rendering, and
    // that is the point — an unevaluated threshold is not a threshold.
    expect(rows[1].textContent).toContain("el gate no lo evalúa");
    expect(rows[1].textContent).not.toContain("no cumple");
  });

  it("never renders a missing copy key or an unsubstituted placeholder", () => {
    render(payload());
    assertCopyIsComplete(expect);
  });
});
