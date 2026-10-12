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
  RTBProfileEvidence.render(document.getElementById("panel-profile"), D.profile_evidence, F);

  var M = D.identity;
  var P = D.points;
  var SURF = D.surface;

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

    /* THE MEDIAN AND THE SEARCH COST SIT BESIDE THE MAXIMUM, and that
     * placement is the argument. A best point is a maximum over a
     * sample: search 25 points instead of 3 and it rises for reasons
     * that have nothing to do with the strategy. The median says what
     * the parameter family is worth; the count says how many draws the
     * maximum was taken over. Neither is derivable from the winner, and
     * a headline that shows only the winner is the overfitting reading
     * left out. */
    F.kpis(document.getElementById("kpis"), [
      /* THE SELECTION READING ONLY APPLIES WHERE THERE IS A SELECTION.
       * A walk-forward fold and a sensitivity step carry no score
       * because those structures have no objective -- not because an
       * objective rejected them. Rendering the selectable clause anyway
       * announced "5 corridas completas; 0 seleccionables" over a
       * walk-forward whose every fold was profitable. */
      [F.label("grid_m_search"), String(SURF.search_cost),
        SURF.scoring
          ? F.label("grid_m_search_sub")
            .replace("{selectable}", String(SURF.selectable_count))
          : F.label("grid_m_search_sub_unscored"), ""],
      [F.label("grid_m_profitable"), String(profitable),
        F.label("grid_m_profitable_sub").replace(
          "{share}", F.pct(P.length ? (profitable / P.length) * 100 : null, 0)
        ),
        profitable ? "pos" : "neg"],
      [F.label("grid_m_median_net"), F.nf(SURF.median_net_profit),
        F.label("grid_m_median_net_sub"), F.tone(SURF.median_net_profit)],
      [F.label("grid_m_median_score"), F.nf(SURF.median_score, 4),
        F.label("grid_m_median_score_sub"), ""],
      [F.label("grid_m_best"), F.nf(best), F.label("grid_m_best_sub"), F.tone(best)],
      [F.label("grid_m_worst"), F.nf(worst), F.label("grid_m_worst_sub"), F.tone(worst)],
      [F.label("grid_m_spread"), F.nf(best === null ? null : best - worst),
        F.label("grid_m_spread_sub"), ""],
      [F.label("grid_m_discarded"),
        SURF.excluded_count === null ? F.DASH : String(SURF.excluded_count),
        F.label("grid_m_discarded_sub"), ""],
      [F.label("grid_m_selected"), selected ? selected.label : F.DASH,
        selected ? F.label("grid_m_selected_sub").replace("{net}", F.nf(selected.net_profit))
          : F.label("grid_m_selected_none"), ""]
    ], 6);
  })();

  /* ---------------- the parameter surface ---------------- */

  /* THE SECTION THAT ANSWERS THE QUESTION THE GRID EXISTS FOR. Every
   * point in its place on its own axes, not in measurement order: a
   * ridge reads as a consistent row or column, noise reads as isolated
   * patches. The scatter below still earns its place -- it shows the
   * spread over the whole run without needing the axes to be legible --
   * but it cannot show a neighbourhood, and the neighbourhood is the
   * evidence. */

  (function () {
    if (SURF.layout === "none" || !SURF.panels.length) {
      document.getElementById("surface").textContent = "";
      hide("surface-legend");
      text(
        "surface-note",
        SURF.unavailable_reason
          /* THE COUNT THE LAYOUT WOULD HAVE NEEDED, carried on the
           * payload. Substituting `panels.length` here reads 0 on
           * exactly this branch -- `_flat()` returns no panels -- so the
           * sentence explaining why the picture is missing quoted a
           * fabricated number. */
          ? F.label("grid_surface_unavailable_" + SURF.unavailable_reason)
            .replace("{panels}", String(SURF.required_panel_count))
            .replace("{maximum}", String(SURF.maximum_panels))
          : ""
      );
      if (!SURF.unavailable_reason) hide("panel-surface");
      return;
    }

    var host = document.getElementById("surface");
    host.textContent = "";
    SURF.panels.forEach(function (panel, index) {
      var figure = F.html("figure", null, host);
      var chartHost = F.html("div", "chart", figure);
      chartHost.id = "c-surface-" + index;
      var caption = F.html("figcaption", null, figure);
      caption.textContent = panel.coordinates.length
        ? panel.coordinates.map(function (pair) { return pair[0] + " = " + pair[1]; }).join(" · ")
        : [
          SURF.row_axis ? F.label("grid_surface_rows").replace("{axis}", SURF.row_axis) : null,
          SURF.column_axis
            ? F.label("grid_surface_cols").replace("{axis}", SURF.column_axis)
            : null
        ].filter(Boolean).join(" · ");

      C.surfaceMatrix(chartHost.id, {
        rowAxis: SURF.row_axis,
        colAxis: SURF.column_axis,
        rowLabels: SURF.row_values,
        colLabels: SURF.column_values,
        /* COLOURED BY NET RESULT, not by score, and that choice is what
         * makes the surface show anything at all. A discarded point
         * carries no score, so a score scale would leave sixteen of this
         * grid's twenty-five cells blank -- erasing the shape the
         * section exists to reveal. Net is measured for every point,
         * discarded or not, so the scale covers the whole surface and
         * exclusion is drawn as its own separate mark. */
        cells: panel.cells.map(function (cell) {
          return {
            row: cell.row,
            col: cell.col,
            value: cell.net_profit,
            label: cell.label,
            selected: cell.selected,
            measured: cell.measured,
            discarded: cell.discarded,
            detail: cellDetail(cell)
          };
        })
      }, { digits: 0, tableId: "tbl-points" });
    });

    var legend = document.getElementById("surface-legend");
    legend.textContent = "";
    [
      ["grid_surface_legend_selected", "var(--good)", "sw"],
      ["grid_surface_legend_discarded", null, "sw hatch"],
      ["grid_surface_legend_hole", null, "sw"]
    ].forEach(function (entry) {
      var item = F.html("span", null, legend);
      var swatch = F.html("i", entry[2], item);
      if (entry[1]) swatch.style.background = entry[1];
      else if (entry[2] === "sw") swatch.style.border = "1px solid var(--rule)";
      item.appendChild(document.createTextNode(F.label(entry[0])));
    });

    var note = F.label("grid_surface_discard_note");
    if (SURF.unplaced_count) {
      note += " " + F.label("grid_surface_unplaced")
        .replace("{count}", String(SURF.unplaced_count));
    }
    text("surface-note", note);
  })();

  function cellDetail(cell) {
    if (!cell.measured) return F.label("grid_surface_legend_hole");
    var lines = [cell.label];
    if (cell.row_value !== null && SURF.row_axis) {
      lines.push(SURF.row_axis + " = " + cell.row_value);
    }
    if (cell.column_value !== null && SURF.column_axis) {
      lines.push(SURF.column_axis + " = " + cell.column_value);
    }
    lines.push(F.label("col_net") + " " + F.sgn(cell.net_profit));
    lines.push(F.label("m_trades") + " " + F.intOr(cell.trade_count));
    lines.push(
      cell.discarded
        ? F.label("grid_surface_legend_discarded")
        : F.label("grid_col_score") + " " + F.nf(cell.score, 4)
    );
    return lines.join("\n");
  }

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
      { caption: F.label("grid_scatter_caption"), tableId: "tbl-points" }
    );
  } else {
    hide("panel-points");
  }

  /* ---------------- per-axis breakdown ---------------- */

  /* THE MEAN, NOT THE SUM, and the ordering comes from Python.
   *
   * A sum is a count in disguise: an axis value present in more points
   * accumulates more of everything and looks better for reasons that
   * have nothing to do with the parameter. The earlier revision of this
   * block summed, and it also re-derived the aggregation in JavaScript
   * from the raw point list -- two implementations of one rule, and only
   * one of them testable. `rtb.reporting.surface` now owns both the
   * arithmetic and the numeric axis ordering, and this only draws. */

  (function () {
    var host = document.getElementById("axes");
    var axes = SURF.axis_aggregates || [];
    if (!axes.length || !P.length) {
      hide("panel-axes");
      return;
    }
    var names = [];
    axes.forEach(function (entry) {
      if (names.indexOf(entry.axis) === -1) names.push(entry.axis);
    });

    names.forEach(function (axis, index) {
      var section = F.html("figure", null, host);
      var chartHost = F.html("div", "chart", section);
      chartHost.id = "c-axis-" + index;
      var caption = F.html("figcaption", null, section);
      caption.textContent = F.label("grid_axis_caption").replace("{axis}", axis);

      var entries = axes.filter(function (entry) { return entry.axis === axis; });
      C.barChart(
        chartHost.id,
        entries.map(function (entry) {
          return {
            k: entry.value,
            v: entry.mean_net_profit,
            empty: entry.mean_net_profit === null,
            sub: F.label("grid_axis_positive")
              .replace("{positive}", String(entry.positive_count))
              .replace("{total}", String(entry.point_count))
          };
        }),
        { w: 430, h: Math.max(160, 40 + entries.length * 30), labelW: 76 }
      );
    });
    text("axes-note", F.label("sec_grid_axes_mean_note"));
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
        cells.push({ text: point.score === null && SURF.scoring
              ? F.label("grid_surface_legend_discarded")
              : F.nf(point.score, 4) });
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
