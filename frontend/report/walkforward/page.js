/* The walk-forward stage.
 *
 * The question is whether the result holds up ACROSS TIME, so the lead
 * is a timeline: each fold occupies the width of its own window on a
 * real date axis, not an equal slot in a row. A narrow spike and a wide
 * plateau with the same net are different facts, and the generic
 * aggregate page — which draws every structure as an ordered scatter —
 * cannot tell them apart, because a grid point has no date.
 *
 * CONCENTRATION IS NAMED, NOT JUST SCORED. "The run failed on profit
 * share" is a far less useful sentence than "one fold produced 78% of
 * the result, and it was fold 3", so the headline says which. */

(function () {
  "use strict";

  var D = JSON.parse(document.getElementById("report-data").textContent);
  var F = RTBFormat;
  var C = RTBCharts;
  var K = RTBCriteria;

  F.applyCopy(D.copy);

  var M = D.identity;
  var FOLDS = D.folds;

  function text(id, value) {
    var node = document.getElementById(id);
    if (node) node.textContent = value;
  }

  /* ---------------- identity ---------------- */

  (function () {
    text("page-title", F.label(D.title_key || "wf_title"));
    text("page-eyebrow", F.label("rb_eyebrow"));
    text("page-deck", F.label("wf_deck"));

    var host = document.getElementById("idstrip");
    [
      ["id_symbol", M.symbol],
      ["id_period", M.period],
      ["id_campaign", M.campaign_id],
      ["id_candidate", M.candidate_id],
      ["wf_m_folds", String(FOLDS.length)]
    ].forEach(function (pair) {
      if (pair[1] === null || pair[1] === undefined || pair[1] === "") return;
      var cell = F.html("div", null, host);
      cell.textContent = F.label(pair[0]) + ": ";
      F.html("b", null, cell).textContent = String(pair[1]);
    });
    text("f-generated", D.generated_at);
    text("f-candidate", M.candidate_id || F.DASH);
  })();

  /* ---------------- headline ---------------- */

  (function () {
    var tally = K.tally(D.criteria);
    var worst = FOLDS.reduce(function (lowest, fold) {
      return lowest === null || fold.net_profit < lowest.net_profit ? fold : lowest;
    }, null);
    var concentrated = FOLDS.filter(function (fold) {
      return fold.index === D.concentration_fold;
    })[0] || null;

    var verdict = D.verdict || (tally.judged > 0 && tally.passed === tally.judged
      ? "PASS" : "FAIL");
    var clean = verdict === "PASS";
    document.getElementById("outcome").className =
      "panel verdict " + (clean ? "good" : "warn");
    document.getElementById("outcome-dot").className = "dot " + (clean ? "g" : "w");
    text("outcome-flag", F.label(D.title_key || "wf_title"));
    text(
      "outcome-headline",
      F.label(verdict === "INCONCLUSIVE" ? "crit_inconclusive" :
        (clean ? "crit_passed" : "crit_failed")) + " · " +
        tally.passed + "/" + tally.judged
    );
    /* NOT THE DECK AGAIN. It is three centimetres above this line. */
    text(
      "outcome-body",
      F.label("rb_tally_body")
        .replace("{passed}", String(tally.passed))
        .replace("{judged}", String(tally.judged))
    );

    F.kpis(document.getElementById("kpis"), [
      [F.label("wf_m_folds"), String(FOLDS.length), F.label("wf_m_folds_sub"), ""],
      [F.label("wf_m_profitable"), String(D.profitable_count),
        F.label("wf_m_profitable_sub").replace(
          "{share}", F.pct(FOLDS.length ? (D.profitable_count / FOLDS.length) * 100 : null, 0)
        ),
        D.profitable_count ? "pos" : "neg"],
      [F.label("wf_m_total"), F.sgn(D.total_net_profit), F.label("wf_m_total_sub"),
        F.tone(D.total_net_profit)],
      [F.label("wf_m_worst"), worst ? F.sgn(worst.net_profit) : F.DASH,
        F.label("wf_m_worst_sub"), worst ? F.tone(worst.net_profit) : ""],
      [F.label("wf_m_concentration"),
        concentrated ? F.pct((concentrated.share_of_total || 0) * 100, 1) : F.DASH,
        concentrated
          ? F.label("wf_m_concentration_sub").replace("{fold}", String(concentrated.index))
          : "",
        ""]
    ], 6);
  })();

  K.table(document.getElementById("tbl-criteria"), D.criteria);

  /* ---------------- the timeline ---------------- */

  (function () {
    var drawable = FOLDS.filter(function (fold) {
      return isFinite(F.time(fold.from_date)) && isFinite(F.time(fold.to_date));
    });
    if (!drawable.length) {
      var absent = document.getElementById("timeline-absent");
      absent.hidden = false;
      absent.textContent = F.label("wf_absent");
      document.getElementById("c-timeline").textContent = "";
      return;
    }
    C.foldTimeline("c-timeline", drawable.map(function (fold) {
      return {
        from: F.time(fold.from_date),
        to: F.time(fold.to_date),
        v: fold.net_profit,
        label: String(fold.index),
        detail: F.label("wf_tip")
          .replace("{index}", String(fold.index))
          .replace("{from}", fold.from_date)
          .replace("{to}", fold.to_date)
          .replace("{net}", F.sgn(fold.net_profit))
          .replace("{trades}", String(fold.total_trades))
          .replace("{share}", F.pct(
            fold.share_of_total === null ? null : fold.share_of_total * 100, 1
          ))
      };
    }), { name: F.label(D.title_key || "wf_title") });
  })();

  /* ---------------- the fold table ---------------- */

  F.table(
    document.getElementById("tbl-folds"),
    [
      { label: F.label("wf_col_fold"), left: true },
      { label: F.label("wf_col_window"), left: true },
      { label: F.label("col_net") },
      { label: F.label("m_profit_factor") },
      { label: F.label("m_expectancy") },
      { label: F.label("m_trades") },
      { label: F.label("m_max_dd") },
      { label: F.label("m_max_dd_percent") },
      { label: F.label("wf_col_share") }
    ],
    FOLDS.map(function (fold) {
      return {
        className: null,
        tag: fold.index === D.concentration_fold
          ? { column: 0, kind: "l", text: F.label("wf_m_concentration") }
          : null,
        cells: [
          { text: String(fold.index), className: "l" },
          {
            text: fold.from_date + " " + F.label("range_arrow") + " " + fold.to_date,
            className: "l"
          },
          { text: F.sgn(fold.net_profit), className: "ink " + F.tone(fold.net_profit) },
          { text: F.nf(fold.profit_factor) },
          { text: F.sgn(fold.expected_payoff) },
          { text: String(fold.total_trades) },
          { text: F.nf(fold.max_drawdown) },
          { text: F.pct(fold.max_drawdown_percent, 2) },
          {
            text: F.pct(
              fold.share_of_total === null ? null : fold.share_of_total * 100, 1
            )
          }
        ]
      };
    })
  );
})();
