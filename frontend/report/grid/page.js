/* The aggregate report for a STRUCTURE of backtests.
 *
 * One page for a whole optimization grid, a whole set of walk-forward
 * folds, or a whole sensitivity sweep -- never one page per point. A grid
 * runs a backtest per point, so a page per point would multiply run time
 * and bury the only question the structure exists to answer: is the
 * selected point a peak its neighbours support, or a spike surrounded by
 * losses?
 *
 * That question is why the scatter comes first and the table last. A
 * ranked table sorts the spike to the top and makes it look like the
 * obvious winner; the scatter shows it standing alone. */

(function () {
  "use strict";

  var D = JSON.parse(document.getElementById("report-data").textContent);
  var F = RTBFormat;
  var C = RTBCharts;

  F.applyCopy(D.copy);

  var M = D.identity;
  var P = D.points;

  function text(id, value) {
    var node = document.getElementById(id);
    if (node) node.textContent = value;
  }

  function hide(id) {
    var node = document.getElementById(id);
    if (node) node.hidden = true;
  }

  /* ---------------- identity ---------------- */

  (function () {
    text("page-title", F.label("grid_title_" + D.kind));
    text("page-eyebrow", F.label("grid_eyebrow"));
    text("page-deck", F.label("grid_deck_" + D.kind));

    var host = document.getElementById("idstrip");
    [
      ["id_symbol", M.symbol],
      ["id_period", M.period],
      ["id_campaign", M.campaign_id],
      ["id_candidate", M.candidate_id],
      ["grid_id_axes", D.axis_names.length ? D.axis_names.join(", ") : null],
      ["grid_id_points", String(P.length)]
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
    var nets = P.map(function (point) { return point.net_profit; });
    var best = nets.length ? Math.max.apply(null, nets) : null;
    var worst = nets.length ? Math.min.apply(null, nets) : null;
    var profitable = P.filter(function (point) { return point.net_profit > 0; }).length;
    var selected = P.filter(function (point) { return point.selected; })[0] || null;

    var panel = document.getElementById("outcome");
    var dot = document.getElementById("outcome-dot");
    if (D.unselectable_reason) {
      panel.className = "panel verdict";
      dot.className = "dot";
      text("outcome-flag", F.label("grid_flag_unselectable"));
      text("outcome-headline", F.label("grid_unselectable_headline"));
      text("outcome-body", F.label("grid_unselectable_" + D.unselectable_reason));
    } else if (selected) {
      panel.className = "panel verdict good";
      dot.className = "dot g";
      text("outcome-flag", F.label("grid_flag_selected"));
      text(
        "outcome-headline",
        F.label("grid_selected_headline").replace("{label}", selected.label)
      );
      text(
        "outcome-body",
        F.label("grid_selected_body")
          .replace("{profitable}", String(profitable))
          .replace("{total}", String(P.length))
      );
    } else {
      panel.className = "panel verdict warn";
      dot.className = "dot w";
      text("outcome-flag", F.label("grid_flag_no_selection"));
      text("outcome-headline", F.label("grid_no_selection_headline"));
      text("outcome-body", F.label("grid_no_selection_body"));
    }

    F.kpis(document.getElementById("kpis"), [
      [F.label("grid_m_points"), String(P.length), F.label("grid_m_points_sub"), ""],
      [F.label("grid_m_profitable"), String(profitable),
        F.label("grid_m_profitable_sub").replace(
          "{share}", F.pct(P.length ? (profitable / P.length) * 100 : null, 0)
        ),
        profitable ? "pos" : "neg"],
      [F.label("grid_m_best"), F.nf(best), F.label("grid_m_best_sub"), F.tone(best)],
      [F.label("grid_m_worst"), F.nf(worst), F.label("grid_m_worst_sub"), F.tone(worst)],
      [F.label("grid_m_spread"), F.nf(best === null ? null : best - worst),
        F.label("grid_m_spread_sub"), ""],
      [F.label("grid_m_selected"), selected ? selected.label : F.DASH,
        selected ? F.label("grid_m_selected_sub").replace("{net}", F.nf(selected.net_profit))
          : F.label("grid_m_selected_none"), ""]
    ], 6);
  })();

  /* ---------------- point scatter ---------------- */

  if (P.length) {
    C.pointScatter(
      "c-points",
      P.map(function (point) {
        return {
          label: point.label,
          v: point.net_profit,
          selected: point.selected,
          detail: F.label("grid_tip")
            .replace("{net}", F.sgn(point.net_profit))
            .replace("{pf}", F.nf(point.profit_factor))
            .replace("{trades}", String(point.trade_count))
        };
      }),
      { caption: F.label("grid_scatter_caption") }
    );
  } else {
    hide("panel-points");
  }

  /* ---------------- per-axis breakdown ---------------- */

  (function () {
    var host = document.getElementById("axes");
    if (!D.axis_names.length || !P.length) {
      hide("panel-axes");
      return;
    }
    D.axis_names.forEach(function (axis, index) {
      var section = F.html("figure", null, host);
      var caption = F.html("figcaption", null, section);
      caption.textContent = F.label("grid_axis_caption").replace("{axis}", axis);
      var chartHost = F.html("div", "chart", section);
      chartHost.id = "c-axis-" + index;
      /* Insert the chart host BEFORE the caption so the figure reads
       * chart-then-explanation, matching every other figure on the page. */
      section.insertBefore(chartHost, caption);

      var byValue = {};
      P.forEach(function (point) {
        var coordinate = null;
        point.parameters.forEach(function (pair) {
          if (pair[0] === axis) coordinate = pair[1];
        });
        if (coordinate === null) return;
        if (!byValue[coordinate]) byValue[coordinate] = { net: 0, n: 0, wins: 0 };
        byValue[coordinate].net += point.net_profit;
        byValue[coordinate].n += 1;
        if (point.net_profit > 0) byValue[coordinate].wins += 1;
      });

      var keys = Object.keys(byValue).sort(function (a, b) {
        var na = Number(a);
        var nb = Number(b);
        if (isFinite(na) && isFinite(nb)) return na - nb;
        return a < b ? -1 : a > b ? 1 : 0;
      });
      C.barChart(
        chartHost.id,
        keys.map(function (key) {
          return {
            k: key,
            v: byValue[key].net,
            sub: byValue[key].n + " " + F.label("grid_points_abbrev") + " · " +
              byValue[key].wins + " " + F.label("won_abbrev")
          };
        }),
        { w: 430, h: Math.max(160, 40 + keys.length * 30), labelW: 76 }
      );
    });
  })();

  /* ---------------- table ---------------- */

  (function () {
    if (!P.length) {
      hide("panel-table");
      return;
    }
    var columns = [{ label: F.label("grid_col_point"), left: true }];
    D.axis_names.forEach(function (axis) {
      columns.push({ label: axis, left: true });
    });
    if (D.has_windows) {
      columns.push({ label: F.label("grid_col_window"), left: true });
    }
    columns.push(
      { label: F.label("col_net") },
      { label: F.label("m_profit_factor") },
      { label: F.label("m_trades") },
      { label: F.label("m_max_dd") },
      { label: F.label("m_return_dd") }
    );
    /* The detail columns exist only when SOME point kept them. Drawing
     * five columns of dashes for a structure that does not supply them
     * would read as five measurements that came back blank. Today only
     * the optimization grid supplies them. */
    if (D.has_detail) {
      columns.push(
        { label: F.label("grid_col_expectancy") },
        { label: F.label("grid_col_win_rate") },
        { label: F.label("grid_col_stagnation") }
      );
    }
    columns.push({ label: F.label("grid_col_score") });

    F.table(
      document.getElementById("tbl-points"),
      columns,
      P.map(function (point) {
        var cells = [{ text: point.label, className: "l" }];
        D.axis_names.forEach(function (axis) {
          var value = F.DASH;
          point.parameters.forEach(function (pair) {
            if (pair[0] === axis) value = pair[1];
          });
          cells.push({ text: value, className: "l" });
        });
        if (D.has_windows) {
          cells.push({
            text: (point.window_from || F.DASH) + " " + F.label("range_arrow") + " " +
              (point.window_to || F.DASH),
            className: "l"
          });
        }
        cells.push(
          { text: F.sgn(point.net_profit), className: "ink " + F.tone(point.net_profit) },
          { text: F.nf(point.profit_factor) },
          { text: String(point.trade_count) },
          { text: F.nf(point.max_drawdown) },
          { text: F.nf(point.return_to_max_drawdown) }
        );
        if (D.has_detail) {
          cells.push(
            { text: F.sgn(point.expected_payoff) },
            { text: F.pct(point.win_rate_percent, 1) },
            { text: F.nf(point.max_stagnation_days, 1) }
          );
        }
        cells.push({ text: F.nf(point.score, 4) });
        return {
          className: point.selected ? "selected" : null,
          tag: point.selected
            ? { column: 0, kind: "g", text: F.label("tag_selected") }
            : null,
          cells: cells
        };
      })
    );
  })();
})();
