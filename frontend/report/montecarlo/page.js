/* The Monte Carlo stage.
 *
 * The stage with no view at all until now, and the one with the most to
 * say: it asks what the SAME trades could have produced in a different
 * order, at a different cost, or with some of them missing.
 *
 * THE LEAD IS THE COMPARISON, NOT THE DISTRIBUTION. A simulated drawdown
 * ladder on its own is trivia; the question an operator has is where the
 * run they are actually holding falls on it. So the real maximum
 * drawdown is marked on the same scale as the simulated percentiles, and
 * that panel comes first.
 *
 * NO EQUITY CONE AND NO HISTOGRAM, and the page says why rather than
 * leaving a reader to wonder. `MonteCarloResult` carries percentiles;
 * the engine builds the full simulation matrix, reduces it and discards
 * it. Four points do not define a distribution, so they are drawn as
 * discrete rungs -- joining them with a curve would be inventing one. */

(function () {
  "use strict";

  var D = JSON.parse(document.getElementById("report-data").textContent);
  var F = RTBFormat;
  var C = RTBCharts;
  var K = RTBCriteria;

  F.applyCopy(D.copy);

  var M = D.identity;

  function text(id, value) {
    var node = document.getElementById(id);
    if (node) node.textContent = value;
  }

  /* ---------------- identity ---------------- */

  (function () {
    text("page-title", F.label("mc_title"));
    text("page-eyebrow", F.label("rb_eyebrow"));
    text("page-deck", F.label("mc_deck"));

    var host = document.getElementById("idstrip");
    [
      ["id_symbol", M.symbol],
      ["id_period", M.period],
      ["id_campaign", M.campaign_id],
      ["id_candidate", M.candidate_id],
      ["mc_m_methods", D.methods.join(", ")]
    ].forEach(function (pair) {
      if (pair[1] === null || pair[1] === undefined || pair[1] === "") return;
      var cell = F.html("div", null, host);
      cell.textContent = F.label(pair[0]) + ": ";
      F.html("b", null, cell).textContent = String(pair[1]);
    });
    text("f-generated", D.generated_at);
    text("f-candidate", M.candidate_id || F.DASH);
  })();

  /* ONE sentence for the drawdown comparison, used by the verdict panel
   * and again under the ladder. Two call sites deriving it separately is
   * how the panel and its own section came to say different things. */
  function headline(verdict) {
    if (verdict === "absent") return F.label("mc_observed_absent");
    if (verdict === "beyond") {
      return F.label("mc_observed_beyond")
        .replace("{label}", D.drawdown.observed_percentile_label || "p90");
    }
    return F.label("mc_observed_within");
  }

  /* ---------------- headline ---------------- */

  (function () {
    var panel = document.getElementById("outcome");
    var dot = document.getElementById("outcome-dot");

    /* THE VERDICT IS COMPUTED IN PYTHON, from the criterion itself.
     *
     * This panel used to derive its own tone from
     * `observed_percentile_label`, and that is not the gate's
     * comparison: the label is INCLUSIVE (`observed >= rung`) while
     * `default_monte_carlo_criterion` is `real_max_drawdown <= dd_p90`.
     * At exactly dd_p90 the two disagree, so the page painted amber and
     * printed "supera el p90" directly above a criteria row reading
     * `cumple` with a 0,00 margin.
     *
     * Deriving it once, next to the criterion, makes that class of
     * disagreement unrepresentable rather than merely corrected. Three
     * values, because `absent` — nobody supplied the real drawdown — is
     * not `within`. */
    var v = D.drawdown_verdict;
    panel.className = "panel verdict " + (v === "beyond" ? "warn" : "info");
    dot.className = "dot " + (v === "beyond" ? "w" : "i");
    text("outcome-flag", F.label("mc_title"));
    text("outcome-headline", headline(v));
    text(
      "outcome-body",
      F.label(v === "absent" ? "mc_observed_absent_body" : "sec_mc_drawdown_note")
    );

    F.kpis(document.getElementById("kpis"), [
      [F.label("mc_m_simulations"), F.nf(D.n_simulations, 0),
        F.label("mc_m_simulations_sub"), ""],
      [F.label("mc_m_ruin"), F.pct(D.risk_of_ruin * 100, 2),
        F.label("mc_m_ruin_sub").replace("{pct}", F.pct(D.ruin_threshold_pct, 0)),
        D.risk_of_ruin > 0 ? "neg" : "pos"],
      [F.label("mc_m_negative"), F.pct(D.prob_end_negative * 100, 2),
        F.label("mc_m_negative_sub"), D.prob_end_negative > 0.5 ? "neg" : ""],
      [F.label("mc_m_balance"), F.nf(D.starting_balance, 2),
        F.label("mc_m_balance_sub"), ""],
      [F.label("mc_m_seed"), String(D.seed), F.label("mc_m_seed_sub"), ""],
      [F.label("mc_m_methods"), String(D.methods.length),
        F.label("mc_m_methods_sub"), ""]
    ], 6);
  })();

  /* ---------------- criteria ---------------- */

  K.table(document.getElementById("tbl-criteria"), D.criteria);

  /* ---------------- the three ladders ---------------- */

  ladder("c-drawdown", D.drawdown);
  ladder("c-profit", D.profit);
  ladder("c-streak", D.losing_streak);

  text("drawdown-verdict", headline(D.drawdown_verdict));

  function ladder(hostId, band) {
    C.percentileLadder(
      hostId,
      band.points.map(function (entry) { return [entry[0], entry[1]]; }),
      {
        digits: band.digits,
        observed: band.observed,
        observedLabel: band.observed === null ? null : F.nf(band.observed, band.digits),
            observedName: hostId === "c-drawdown" ? headline(D.drawdown_verdict) : null
      }
    );
  }

  /* ---------------- the expectancy interval ---------------- */

  (function () {
    /* THREE BRANCHES, NOT TWO. An interval lying entirely BELOW zero
     * does not contain zero either, so a boolean `crosses` sent it down
     * the same path as one lying entirely above — and the page printed
     * "queda por encima del cero", in green, about a purely negative
     * measurement. A two-valued flag cannot carry a three-valued fact.
     *
     * The severe tier carries NO modifier: bare `.verdict` and bare
     * `.dot` are already `--crit` in base.css. Spelling a `.bad` that
     * does not exist would render the same red by accident, and the next
     * person to add `.verdict.bad` would silently change this panel. */
    var VERDICTS = {
      above: ["verdict good", "dot g", "mc_expectancy_clear", "mc_expectancy_clear_body"],
      crosses: ["verdict warn", "dot w", "mc_expectancy_crosses", "mc_expectancy_crosses_body"],
      below: ["verdict", "dot", "mc_expectancy_below", "mc_expectancy_below_body"]
    };
    /* An unknown verdict falls to the SEVERE branch, never the flattering
     * one: a payload this page cannot read is not evidence of an edge. */
    var v = VERDICTS[D.expectancy_verdict] || VERDICTS.below;
    document.getElementById("exp-verdict").className = v[0];
    document.getElementById("exp-dot").className = v[1];
    text("exp-flag", F.label("sec_mc_expectancy"));
    text("exp-headline", F.label(v[2]));
    text("exp-body", F.label(v[3]));

    /* THE SAME LADDER PRIMITIVE, because a confidence interval IS three
     * declared points and nothing between them was measured. Drawing it
     * as a filled band would imply a density the result does not carry. */
    C.percentileLadder(
      "c-expectancy",
      [
        ["p2,5", D.expectancy_low],
        ["p50", D.expectancy_mid],
        ["p97,5", D.expectancy_high]
      ],
      { digits: 4 }
    );
  })();

})();
