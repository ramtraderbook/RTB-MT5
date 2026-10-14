/* The sensitivity stage.
 *
 * The question is whether the result survives MOVING A PARAMETER, and
 * the sweep is one-at-a-time, so the lead is one curve per parameter
 * against the baseline. The SHAPE is the reading:
 *
 *   - a flat line is robustness;
 *   - a cliff on one side is a boundary the optimizer parked against;
 *   - a spike at the centre is a fit to the sample.
 *
 * None of those three is visible in a list sorted by result, which is
 * what the generic aggregate page drew for this stage. */

(function () {
  "use strict";

  var D = JSON.parse(document.getElementById("report-data").textContent);
  var F = RTBFormat;
  var C = RTBCharts;
  var K = RTBCriteria;

  F.applyCopy(D.copy);
  RTBProfileEvidence.render(document.getElementById("panel-profile"), D.profile_evidence, F);

  var M = D.identity;
  var CURVES = D.curves;

  function text(id, value) {
    var node = document.getElementById(id);
    if (node) node.textContent = value;
  }

  function allPoints() {
    return CURVES.reduce(function (all, curve) {
      return all.concat(curve.points.map(function (point) {
        return { param: curve.param_name, point: point };
      }));
    }, []);
  }

  /* ---------------- identity ---------------- */

  (function () {
    text("page-title", F.label("sn_title"));
    text("page-eyebrow", F.label("rb_eyebrow"));
    text("page-deck", F.label("sn_deck"));

    var host = document.getElementById("idstrip");
    [
      ["id_symbol", M.symbol],
      ["id_period", M.period],
      ["id_campaign", M.campaign_id],
      ["id_candidate", M.candidate_id],
      ["sn_m_params", CURVES.map(function (c) { return c.param_name; }).join(", ")]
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
    var points = allPoints();
    var worst = points.reduce(function (lowest, entry) {
      return lowest === null || entry.point.net_profit < lowest.point.net_profit
        ? entry
        : lowest;
    }, null);

    var clean = tally.judged > 0 && tally.passed === tally.judged;
    document.getElementById("outcome").className =
      "panel verdict " + (clean ? "good" : "warn");
    document.getElementById("outcome-dot").className = "dot " + (clean ? "g" : "w");
    text("outcome-flag", F.label("sn_title"));
    text(
      "outcome-headline",
      F.label(clean ? "crit_passed" : "crit_failed") + " · " +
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
      [F.label("sn_m_points"), String(D.measured_count), F.label("sn_m_points_sub"), ""],
      [F.label("sn_m_params"), String(CURVES.length), F.label("sn_m_params_sub"), ""],
      [F.label("sn_m_baseline"), F.sgn(D.baseline_net_profit),
        F.label("sn_m_baseline_sub"), F.tone(D.baseline_net_profit)],
      [F.label("sn_m_worst"), worst ? F.sgn(worst.point.net_profit) : F.DASH,
        F.label("sn_m_worst_sub"), worst ? F.tone(worst.point.net_profit) : ""]
    ], 6);
  })();

  K.table(document.getElementById("tbl-criteria"), D.criteria);

  /* ---------------- one curve per parameter ---------------- */

  (function () {
    var host = document.getElementById("curves");
    if (!CURVES.length) {
      var absent = document.getElementById("curves-absent");
      absent.hidden = false;
      absent.textContent = F.label("sn_absent");
      return;
    }
    CURVES.forEach(function (curve, index) {
      var figure = F.html("figure", null, host);
      var chartHost = F.html("div", "chart", figure);
      chartHost.id = "c-curve-" + index;
      F.html("figcaption", null, figure).textContent =
        F.label("sn_curve_caption").replace("{param}", curve.param_name);

      C.degradationCurve(
        chartHost.id,
        curve.points.map(function (point) {
          return {
            k: (point.offset > 0 ? "+" : "") + point.offset,
            v: point.net_profit,
            detail: F.label("sn_tip")
              .replace("{offset}", (point.offset > 0 ? "+" : "") + point.offset)
              .replace("{value}", point.value === null ? F.DASH : point.value)
              .replace("{net}", F.sgn(point.net_profit))
              .replace("{degradation}", F.pct(
                point.degradation === null ? null : point.degradation * 100, 1
              ))
          };
        }),
        { baseline: D.baseline_net_profit, tableId: "tbl-points" }
      );
    });
  })();

  /* ---------------- the point table ---------------- */

  F.table(
    document.getElementById("tbl-points"),
    [
      { label: F.label("sn_col_param"), left: true },
      { label: F.label("sn_col_offset") },
      { label: F.label("sn_col_value"), left: true },
      { label: F.label("col_net") },
      { label: F.label("sn_col_degradation") },
      { label: F.label("m_profit_factor") },
      { label: F.label("m_trades") },
      { label: F.label("m_max_dd") }
    ],
    allPoints().map(function (entry) {
      var point = entry.point;
      return {
        className: null,
        /* NO BASELINE TAG. The unperturbed run carries `param_name =
         * null`, so `sensitivity_view` gives it to no curve and it never
         * reaches this table. A tag keyed on `offset === 0` was
         * unreachable, and the test asserting it appeared was validating
         * a document the generator cannot emit. The baseline is stated in
         * the KPI strip and drawn as the curves' reference line. */
        tag: null,
        cells: [
          { text: entry.param, className: "l" },
          { text: (point.offset > 0 ? "+" : "") + point.offset },
          { text: point.value === null ? F.DASH : point.value, className: "l" },
          { text: F.sgn(point.net_profit), className: "ink " + F.tone(point.net_profit) },
          /* THE TONE IS INVERTED HERE ON PURPOSE: a degradation is a
           * FALL, so a positive one is bad and a negative one means the
           * neighbour beat the centre. Passing the raw value to `tone`
           * would paint every fall green. */
          {
            text: F.pct(point.degradation === null ? null : point.degradation * 100, 1),
            className: "ink " + F.tone(
              point.degradation === null ? null : -point.degradation
            )
          },
          { text: F.nf(point.profit_factor) },
          { text: String(point.total_trades) },
          { text: F.nf(point.max_drawdown) }
        ]
      };
    })
  );
})();
