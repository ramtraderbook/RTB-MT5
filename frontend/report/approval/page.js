/* The approved-for-demo summary.
 *
 * The one page an operator reads before putting an EA on a demo account,
 * so its whole job is to make the two things that matter impossible to
 * miss: what the strategy did OUT OF SAMPLE, and how much room each
 * robustness gate cleared by.
 *
 * It declares no winner and it does not re-judge anything. Every verdict
 * on it was recorded by the gate that owns it; this page states them
 * together and shows the margin behind each. */

(function () {
  "use strict";

  var D = JSON.parse(document.getElementById("report-data").textContent);
  var F = RTBFormat;
  var C = RTBCharts;
  var K = RTBCriteria;

  F.applyCopy(D.copy);

  /* Evidence only: neither block changes the recorded approval or its gates. */
  (function () {
    var G = D.significance;
    if (!G || !G.measurable || !G.verdict) {
      text("sig-headline", F.label("sig_unavailable_headline"));
      text("sig-caveat", F.label(G ? "sig_unavailable_body" : "ap_evidence_unavailable"));
    } else {
      text("sig-headline", F.label("sig_" + G.verdict + "_headline"));
      F.facts(document.getElementById("sig-facts"), [
        [F.label("sig_payoff"), F.nf(G.payoff_ratio, 3)],
        [F.label("sig_observed"), F.pct(G.observed_win_rate_percent, 2),
          F.label("sig_observed_sub").replace("{wins}", String(G.win_count))
            .replace("{total}", String(G.trade_count))],
        [F.label("sig_breakeven"), F.pct(G.breakeven_win_rate_percent, 2)],
        [F.label("sig_margin"), F.sgn(G.margin_percentage_points, 2)],
        [F.label("sig_error"), F.nf(G.standard_error_percentage_points, 2)],
        [F.label("sig_margin_errors"), F.sgn(G.margin_in_standard_errors, 2)],
        [F.label("sig_interval"), F.pct(G.confidence_low_percent, 2) + " – " +
          F.pct(G.confidence_high_percent, 2)],
      ]);
      text("sig-caveat", (G.normal_approximation_adequate === false ?
        F.label("sig_approximation_thin") + " " : "") + F.label("sig_independence_note"));
    }
    var S = D.search_cost;
    if (!S || typeof S.undeflated_confidence !== "number" ||
        typeof S.deflated_confidence !== "number" ||
        !isFinite(S.undeflated_confidence) || !isFinite(S.deflated_confidence)) {
      text("sc-headline", F.label("ap_search_pair_unavailable"));
      return;
    }
    text("sc-headline", F.label("sc_" + S.verdict + "_headline"));
    F.facts(document.getElementById("sc-facts"), [
      [F.label("sc_undeflated"), F.pct(100 * S.undeflated_confidence, 2)],
      [F.label("sc_deflated"), F.pct(100 * S.deflated_confidence, 2)],
      [F.label("sc_trials"), F.intOr(S.trial_count)],
    ]);
    text("sc-caveat", S.approximate ? F.label("sc_caveat") : "");
  })();

  var M = D.identity;

  function text(id, value) {
    var node = document.getElementById(id);
    if (node) node.textContent = value;
  }

  /* ---------------- identity ---------------- */

  (function () {
    text("page-title", F.label("ap_title"));
    text("page-eyebrow", F.label("ap_eyebrow"));
    text("page-deck", F.label("ap_deck"));

    var host = document.getElementById("idstrip");
    [
      ["id_symbol", M.symbol],
      ["id_period", M.period],
      ["id_campaign", M.campaign_id],
      ["id_candidate", M.candidate_id],
      ["ap_id_approved", D.approved_at],
      ["ap_id_code", D.code_sha256 ? D.code_sha256.slice(0, 12) : null]
    ].forEach(function (pair) {
      if (pair[1] === null || pair[1] === undefined || pair[1] === "") return;
      var cell = F.html("div", null, host);
      cell.textContent = F.label(pair[0]) + ": ";
      F.html("b", null, cell).textContent = String(pair[1]);
    });
    text("f-generated", D.generated_at);
    text("f-candidate", M.candidate_id || F.DASH);
  })();

  /* ---------------- the headline ---------------- */

  (function () {
    var oos = D.out_of_sample && D.out_of_sample.metrics;
    /* CLEAN MEANS EVERY GATE WAS RE-READ AND EVERY ONE PASSED.
     *
     * `gates_passed === gates_available` alone is not it, and the test
     * caught that: with one gate unreadable that comparison is 2 === 2
     * and the panel went green, silently understating an expediente with
     * a hole in it. The total is what the comparison has to be against. */
    var clean =
      D.gates.length > 0 &&
      D.gates_available === D.gates.length &&
      D.gates_passed === D.gates_available &&
      /* AND THE MEASUREMENT THE APPROVAL RESTS ON HAS TO BE THERE.
       * Without this the panel read green over four dashed KPIs: the
       * out-of-sample curve can be drawable while its metric table is
       * not, and that is the one window the decision turns on. */
      D.out_of_sample_measured !== false;

    /* THE TONE FOLLOWS THE GATES, NOT THE PROFIT. A candidate reaches
     * this page only by passing every gate, so `warn` here means a gate
     * could not be READ back — which is a statement about the evidence,
     * not about the strategy. */
    document.getElementById("outcome").className =
      "panel verdict " + (clean ? "good" : "warn");
    document.getElementById("outcome-dot").className = "dot " + (clean ? "g" : "w");
    text("outcome-flag", F.label("ap_flag"));
    text("outcome-headline", F.label(clean ? "ap_headline" : "ap_headline_partial"));
    text(
      "outcome-body",
      F.label("ap_body")
        .replace("{passed}", String(D.gates_passed))
        .replace("{available}", String(D.gates_available))
    );

    if (D.oos_outcome && D.oos_outcome.positive_inconclusive === true) {
      document.getElementById("outcome").className = "panel verdict warn";
      document.getElementById("outcome-dot").className = "dot w";
      text("outcome-flag", "Positivo no concluyente");
      text("outcome-headline", "Positivo no concluyente");
      text("outcome-body", D.oos_outcome.reason_es || "Motivo no disponible");
      text("page-title", "Positivo no concluyente");
    }

    F.kpis(document.getElementById("kpis"), [
      [F.label("ap_m_oos_net"), oos ? F.sgn(oos.net_profit) : F.DASH,
        F.label("ap_m_oos_net_sub"), oos ? F.tone(oos.net_profit) : ""],
      [F.label("ap_m_oos_pf"), oos ? F.nf(oos.profit_factor) : F.DASH,
        F.label("ap_m_oos_pf_sub"), ""],
      [F.label("ap_m_oos_rr"), oos ? F.nf(oos.return_to_max_drawdown) : F.DASH,
        F.label("ap_m_oos_rr_sub"), ""],
      [F.label("ap_m_oos_trades"), oos ? String(oos.trade_count) : F.DASH,
        F.label("ap_m_oos_trades_sub"), ""],
      [F.label("ap_m_gates"), D.gates_passed + "/" + D.gates_available,
        F.label("ap_m_gates_sub"), ""],
      [F.label("ap_m_window"),
        M.out_of_sample_from ? F.isoDate(M.out_of_sample_from) : F.DASH,
        F.label("ap_m_window_sub"), ""]
    ], 6);
  })();

  /* ---------------- the curve across both windows ---------------- */

  var IS_COLOR = "var(--amber)";
  var OOS_COLOR = "var(--blue)";

  (function () {
    var series = [];
    [
      ["in_sample", "ap_series_is", IS_COLOR, true],
      ["out_of_sample", "ap_series_oos", OOS_COLOR, false]
    ].forEach(function (spec) {
      var window_ = D[spec[0]];
      if (!window_ || !window_.points.length) return;
      series.push({
        /* `label`, `color` and `dashed` are the keys `RTBCharts.multiSeries`
         * actually reads. This block passed `name` and no colour, so the
         * crosshair read "undefined: 9.999,64" and the stroke had no hue
         * to draw with. */
        label: F.label(spec[1]),
        color: spec[2],
        dashed: spec[3],
        points: window_.points.map(function (point) {
          /* THROUGH `F.time`, NOT RAW. The payload carries an ISO STRING
           * and the chart's x-scale is arithmetic: `(t - t0) / (t1 - t0)`
           * on two strings is NaN, so every path command came out
           * `MNaN 257.3` and the figure rendered its grid, its axis
           * labels and NO LINE — a chart that looks broken rather than
           * empty. Every other page in this directory already converts
           * here; this one was the exception. */
          return { t: F.time(point[0]), v: point[1] };
        })
      });
    });

    if (!series.length) {
      var absent = document.getElementById("curve-absent");
      absent.hidden = false;
      absent.textContent = F.label("ap_curve_absent");
      return;
    }

    /* EVERY MISSING HALF IS NAMED, never silently omitted. A curve drawn
     * from one window alone looks exactly like a complete one, and the
     * reader has no way to tell which they are looking at.
     *
     * COLLECTED, NOT CHAINED. These two were an `if / else if` writing
     * one element, so a candidate approved before migration 025 whose
     * out-of-sample summary was also refused stated the in-sample
     * absence and said NOTHING about the window the approval actually
     * rests on. They are independent facts and both are reachable at
     * once. */
    var notices = [];
    if (!D.in_sample && D.in_sample_absent_reason) {
      notices.push(F.label("ap_is_absent_" + D.in_sample_absent_reason));
    }
    /* TWO REASONS FOR THE OTHER HALF, kept apart. A window that is absent
     * entirely and one whose curve draws while `summarize_performance`
     * refuses its metrics are different facts, and the second message
     * asserts the curve IS drawn — saying that about a window with no
     * points would be a false statement about the evidence. */
    if (!D.out_of_sample || !D.out_of_sample.metrics) {
      notices.push(F.label(D.out_of_sample ? "ap_oos_unmeasured" : "ap_oos_absent"));
    }
    if (notices.length) {
      var note = document.getElementById("curve-absent");
      note.hidden = false;
      note.textContent = notices.join(" ");
    }

    C.multiSeries("c-curve", series, { yLabel: F.label("ap_axis_balance") });

    /* A LEGEND WHENEVER THERE ARE TWO SERIES. Identity can never rest on
     * colour alone, and this figure's whole point is the reader seeing
     * WHERE the in-sample half ends and the reserved window begins. One
     * series needs none — the section heading already names it. */
    var legend = document.getElementById("curve-legend");
    legend.textContent = "";
    if (series.length > 1) {
      series.forEach(function (entry) {
        var item = F.html("span", null, legend);
        var swatch = F.html("i", entry.dashed ? "sw dash" : "sw", item);
        if (entry.dashed) {
          swatch.style.color = entry.color;
        } else {
          swatch.style.background = entry.color;
        }
        item.appendChild(document.createTextNode(entry.label));
      });
    }
  })();

  /* ---------------- the two windows, side by side ---------------- */

  (function () {
    var windows = [];
    if (D.in_sample) windows.push(["ap_series_is", D.in_sample.metrics]);
    if (D.out_of_sample) windows.push(["ap_series_oos", D.out_of_sample.metrics]);

    var columns = [{ label: F.label("ap_col_metric"), left: true }];
    windows.forEach(function (entry) {
      columns.push({ label: F.label(entry[0]) });
    });

    F.table(
      document.getElementById("tbl-metrics"),
      columns,
      D.metric_fields.map(function (field) {
        var cells = [{ text: F.label("ap_f_" + field), className: "l" }];
        windows.forEach(function (entry) {
          var metrics = entry[1];
          var value = metrics ? metrics[field] : null;
          cells.push({ text: F.nf(value, digitsFor(field)) });
        });
        return { cells: cells };
      })
    );
  })();

  /* Counts are whole; everything else keeps two places. Spelled out
   * rather than inferred from the value, because a trade count that
   * happens to be 2.0 is still a count. */
  function digitsFor(field) {
    return field === "trade_count" || field === "deal_count" ? 0 : 2;
  }

  /* ---------------- what the optimization searched ---------------- */

  (function () {
    var opt = D.optimization;
    if (!opt.available) {
      var absent = document.getElementById("opt-absent");
      absent.hidden = false;
      absent.textContent = F.label("ap_opt_absent");
      return;
    }

    /* THE MEDIAN AND THE COUNT BESIDE THE WINNER. A best point is a
     * maximum over N draws and rises with N alone; the grid page already
     * states this pair, and a summary that showed only the winner would
     * be the one surface in this program that does not. */
    F.kpis(document.getElementById("opt-kpis"), [
      [F.label("ap_m_points"), String(opt.point_count),
        F.label("ap_m_points_sub"), ""],
      [F.label("ap_m_profitable"), String(opt.profitable_count),
        F.label("ap_m_profitable_sub"), ""],
      [F.label("ap_m_best"), F.nf(opt.best_score, 4),
        F.label("ap_m_best_sub"), ""],
      [F.label("ap_m_median"), F.nf(opt.median_score, 4),
        F.label("ap_m_median_sub"), ""]
    ], 4);

    var params = Object.keys(opt.selected_params || {}).sort();
    F.table(
      document.getElementById("tbl-params"),
      [
        { label: F.label("ap_col_param"), left: true },
        { label: F.label("ap_col_value"), left: true }
      ],
      params.map(function (name) {
        return {
          cells: [
            { text: name, className: "l" },
            { text: String(opt.selected_params[name]), className: "l" }
          ]
        };
      })
    );
  })();

  /* ---------------- each gate, with its margins ---------------- */

  (function () {
    var host = document.getElementById("gates");
    D.gates.forEach(function (gate) {
      var head = F.html("div", "blockhead", host);
      F.html("h3", null, head).textContent = F.label("ap_gate_" + gate.key);

      if (!gate.available) {
        F.html("p", "note tight", head).textContent = F.label("ap_gate_unavailable");
        return;
      }

      var sub = F.html("p", "note tight", head);
      var tally = K.tally(gate.criteria);
      sub.textContent = F.label(gate.passed ? "ap_gate_passed" : "ap_gate_failed")
        .replace("{passed}", String(tally.passed))
        .replace("{judged}", String(tally.judged));

      var scroll = F.html("div", "scroll nocap", host);
      K.table(F.html("table", null, scroll), gate.criteria);
    });
  })();
})();
