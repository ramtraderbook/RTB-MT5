/* Two complete backtests, side by side.
 *
 * Reads the payload embedded by `rtb.reporting.html_comparison`, renders
 * every section, and writes no user-visible string of its own -- all copy
 * comes from `D.copy`, the one Spanish dictionary on the Python side.
 *
 * THIS PAGE DECLARES NO WINNER, and that is the whole design rather than
 * a missing feature. It colours each metric by that metric's DECLARED
 * direction, states the delta twice (against the base and against the
 * account), and shows the sampling error of each side separately. It
 * never aggregates those into a verdict: on the run this page was built
 * against, the "winner" more than triples its return-on-drawdown ratio
 * and its edge is still not distinguishable from zero.
 *
 * The page derives nothing. Every judgement -- `improved`, the shared
 * histogram bins, `crosses_breakeven` -- arrives already computed, so
 * what a Python golden file pins is what a reader sees. */

(function () {
  "use strict";

  var D = JSON.parse(document.getElementById("report-data").textContent);
  var F = RTBFormat;
  var C = RTBCharts;

  F.applyCopy(D.copy);

  var M = D.identity;
  var ROWS = D.rows;

  /* THE TWO SERIES WEAR CATEGORICAL HUES, not ink tokens. `--amber` was
   * added to the token set for exactly this pair and validated against
   * both surfaces with the dataviz palette validator: all six checks
   * pass, worst colour-vision separation ΔE 26. Ink is for text; a
   * curve drawn in a text colour reads as a rule rather than as data.
   *
   * Identity is never colour alone -- the base series is also DASHED, so
   * the pair survives greyscale, forced-colors and print. */
  var BASE_COLOR = "var(--amber)";
  var VARIANT_COLOR = "var(--blue)";

  function text(id, value) {
    var node = document.getElementById(id);
    if (node) node.textContent = value;
  }

  function hide(id) {
    var node = document.getElementById(id);
    if (node) node.hidden = true;
  }

  function rowOf(field) {
    for (var i = 0; i < ROWS.length; i++) {
      if (ROWS[i].field === field) return ROWS[i];
    }
    return null;
  }

  /* A metric's colour follows its DIRECTION, never the sign of its delta.
   * `improved` already applied the direction on the Python side; an
   * absent value means the metric is neutral or the delta is unmeasurable,
   * and both must render uncoloured rather than green-by-default. */
  function deltaTone(row) {
    if (row.improved === true) return "pos";
    if (row.improved === false) return "neg";
    return "";
  }

  /* ---------------- identity ---------------- */

  (function () {
    text("page-title", F.label("cmp_title"));
    text("page-eyebrow", F.label("cmp_eyebrow"));
    text("page-deck", F.label("cmp_deck"));

    var host = document.getElementById("idstrip");
    [
      ["id_symbol", M.symbol],
      ["id_period", M.period],
      ["id_campaign", M.campaign_id],
      ["id_candidate", M.candidate_id],
      ["cmp_id_base", D.base_label],
      ["cmp_id_variant", D.variant_label],
      ["cmp_id_account", D.account_reference === null || D.account_reference === undefined
        ? null
        : F.nf(D.account_reference, 2) + (M.currency ? " " + M.currency : "")]
    ].forEach(function (pair) {
      if (pair[1] === null || pair[1] === undefined || pair[1] === "") return;
      var cell = F.html("div", null, host);
      cell.textContent = F.label(pair[0]) + ": ";
      F.html("b", null, cell).textContent = String(pair[1]);
    });

    /* THE TWO SOURCE REPORTS, one click away. A comparison that cannot
     * reach the runs it compares makes the reader go back to the index
     * and guess which filename is which side. The URLs are relative and
     * were computed by the writer, so they resolve identically opened
     * from disk and served by rtb.api. */
    [
      ["cmp_source_base", D.base_page_url],
      ["cmp_source_variant", D.variant_page_url]
    ].forEach(function (pair) {
      if (!pair[1]) return;
      var cell = F.html("div", null, host);
      var link = F.html("a", null, cell);
      link.setAttribute("href", pair[1]);
      link.textContent = F.label(pair[0]);
    });

    text("f-generated", D.generated_at);
    text("f-candidate", M.candidate_id || F.DASH);
  })();

  /* ---------------- headline, deliberately verdict-free ---------------- */

  (function () {
    document.getElementById("outcome").className = "panel verdict info";
    document.getElementById("outcome-dot").className = "dot i";
    text("outcome-flag", F.label("cmp_flag"));
    text("outcome-headline", F.label("cmp_headline"));
    text("outcome-body", F.label("cmp_body"));

    var net = rowOf("net_profit");
    var mar = rowOf("return_to_max_drawdown");
    var dd = rowOf("max_drawdown");
    var stagnation = rowOf("max_stagnation_days");

    F.kpis(document.getElementById("kpis"), [
      kpi("m_net_profit", net, 2),
      kpi("m_return_dd", mar, 3),
      kpi("m_max_dd", dd, 2),
      kpi("m_stagnation", stagnation, 1),
      [
        F.label("sig_flag_" + flagOf(D.significance.base)),
        D.base_label,
        intervalText(D.significance.base),
        ""
      ],
      [
        F.label("sig_flag_" + flagOf(D.significance.variant)),
        D.variant_label,
        intervalText(D.significance.variant),
        ""
      ]
    ], 6);
  })();

  /* A KPI tile carries the VARIANT's value with the delta underneath --
   * never the delta alone. A tile reading "+92,45" without the level it
   * moved from is the same size-free number the relative columns exist to
   * fix. */
  function kpi(labelKey, row, digits) {
    if (!row) return [F.label(labelKey), F.DASH, "", ""];
    return [
      F.label(labelKey),
      F.nf(row.variant, digits),
      F.label("cmp_col_delta") + " " + F.sgn(row.delta, digits) +
        " · " + F.label("cmp_id_base") + " " + F.nf(row.base, digits),
      deltaTone(row)
    ];
  }

  /* The label key IS the verdict. `crosses_breakeven` cannot serve here:
   * it is direction-free, so "does not cross" collapsed a proven edge and
   * a proven LOSS onto one flag that named only the favourable one. */
  function flagOf(significance) {
    if (!significance.measurable || !significance.verdict) {
      return "unavailable";
    }
    return significance.verdict;
  }

  function intervalText(significance) {
    if (!significance.measurable) return F.label("sig_unavailable_headline");
    return F.label("sig_interval_sub")
      .replace("{low}", F.pct(significance.confidence_low_percent, 1))
      .replace("{high}", F.pct(significance.confidence_high_percent, 1));
  }

  /* ---------------- the paired metric table ---------------- */

  (function () {
    F.table(
      document.getElementById("tbl-metrics"),
      [
        { label: F.label("cmp_col_metric"), left: true },
        { label: D.base_label },
        { label: D.variant_label },
        { label: F.label("cmp_col_delta") },
        { label: F.label("cmp_col_relative") },
        { label: F.label("cmp_col_account") }
      ],
      ROWS.map(function (row) {
        var digits = row.digits;
        /* A TIMESTAMP ROW CARRIES NO DELTA. The difference between two
         * dates is a duration in a unit nothing else in this table uses,
         * and rendering it beside currency deltas invites reading it as
         * one. The Python side already emptied those columns; this only
         * renders what arrived. */
        var isText = row.unit === "timestamp";
        return {
          className: null,
          tag: null,
          cells: [
            { text: F.label(row.key), className: "l" },
            { text: isText ? (row.base_text || F.DASH) : formatValue(row, row.base, digits) },
            {
              text: isText ? (row.variant_text || F.DASH) : formatValue(row, row.variant, digits)
            },
            { text: F.sgn(row.delta, digits), className: "ink " + deltaTone(row) },
            { text: F.pct(row.relative_to_base_percent, 1) },
            { text: F.pct(row.relative_to_account_percent, 2) }
          ]
        };
      })
    );
    text(
      "table-legend",
      F.label("cmp_direction_note") + " " + F.label("cmp_relative_note")
    );
  })();

  function formatValue(row, value, digits) {
    if (row.unit === "percent") return F.pct(value, digits);
    if (row.unit === "count") return F.intOr(value);
    return F.nf(value, digits);
  }

  /* ---------------- overlaid balance curves ---------------- */

  (function () {
    var base = (D.curves.base || []).map(toPoint);
    var variant = (D.curves.variant || []).map(toPoint);
    if (base.length < 2 || variant.length < 2) {
      text("curves-legend", F.label("cmp_absent_curve"));
      document.getElementById("c-curves").textContent = "";
      return;
    }
    C.multiSeries("c-curves", [
      { label: D.base_label, color: BASE_COLOR, points: base, dashed: true },
      { label: D.variant_label, color: VARIANT_COLOR, points: variant }
    ], { name: D.base_label + " · " + D.variant_label });

    /* A LEGEND IS ALWAYS PRESENT for two or more series -- identity can
     * never rest on colour alone. The base swatch is a dashed rule so it
     * mirrors the stroke it labels rather than only its hue. */
    var legend = document.getElementById("curves-legend");
    legend.textContent = "";
    [
      [D.base_label, BASE_COLOR, "sw dash"],
      [D.variant_label, VARIANT_COLOR, "sw"]
    ].forEach(function (entry) {
      var item = F.html("span", null, legend);
      var swatch = F.html("i", entry[2], item);
      if (entry[2] === "sw dash") {
        swatch.style.color = entry[1];
      } else {
        swatch.style.background = entry[1];
      }
      item.appendChild(document.createTextNode(entry[0]));
    });
  })();

  function toPoint(entry) {
    return { t: F.time(entry.t), v: entry.v };
  }

  /* ---------------- sampling error, one card per side ---------------- */

  (function () {
    var host = document.getElementById("edge");
    host.textContent = "";
    [[D.base_label, D.significance.base], [D.variant_label, D.significance.variant]]
      .forEach(function (entry) {
        var card = F.html("div", "panel-inset", host);
        F.html("h3", null, card).textContent = entry[0];
        renderSignificance(card, entry[1]);
      });
    text("edge-note", F.label("sig_independence_note"));
  })();

  function renderSignificance(host, significance) {
    /* `verdict` as well as `measurable`, matching `flagOf` and the
     * backtest page.
     *
     * The two are provably equivalent today -- `measurable` and a
     * non-null `verdict` require the same three quantities -- so this
     * clause adds no protection a real payload can exercise. It is here
     * so the guard and the dereference below name the SAME field: the
     * pair that drifts is a guard on one and a lookup on the other. */
    if (!significance.measurable || !significance.verdict) {
      var absent = F.html("p", "absent", host);
      absent.textContent = F.label("sig_unavailable_body");
      return;
    }
    F.facts(F.html("div", "facts", host), [
      [F.label("sig_payoff"), F.nf(significance.payoff_ratio, 3), F.label("sig_payoff_sub")],
      [
        F.label("sig_breakeven"),
        F.pct(significance.breakeven_win_rate_percent, 2),
        F.label("sig_breakeven_sub")
      ],
      [
        F.label("sig_observed"),
        F.pct(significance.observed_win_rate_percent, 2),
        F.label("sig_observed_sub")
          .replace("{wins}", F.intOr(significance.win_count))
          .replace("{total}", String(significance.trade_count))
      ],
      [
        F.label("sig_margin"),
        F.sgn(significance.margin_percentage_points, 2),
        F.label("sig_margin_sub")
      ],
      [
        F.label("sig_error"),
        F.nf(significance.standard_error_percentage_points, 2),
        F.label("sig_error_sub")
      ],
      [
        F.label("sig_margin_errors"),
        F.sgn(significance.margin_in_standard_errors, 2),
        F.label("sig_margin_errors_sub")
      ],
      [
        F.label("sig_interval"),
        F.pct(significance.confidence_low_percent, 1) + " · " +
          F.pct(significance.confidence_high_percent, 1),
        F.label("sig_interval_sub")
          .replace("{low}", F.pct(significance.confidence_low_percent, 1))
          .replace("{high}", F.pct(significance.confidence_high_percent, 1))
      ]
    ]);

    var conclusion = F.html("p", "note", host);
    conclusion.textContent = F.label("sig_" + significance.verdict + "_body")
      .replace("{breakeven}", F.pct(significance.breakeven_win_rate_percent, 2));

    if (significance.normal_approximation_adequate === false) {
      F.html("p", "note tight", host).textContent = F.label("sig_approximation_thin");
    }
  }

  /* ---------------- the two distributions, shared bins ---------------- */

  (function () {
    var host = document.getElementById("dist");
    host.textContent = "";
    [
      [D.base_label, D.histograms.base, "c-hist-base"],
      [D.variant_label, D.histograms.variant, "c-hist-variant"]
    ].forEach(function (entry) {
      if (!entry[1] || !entry[1].length) return;
      var figure = F.html("figure", null, host);
      var chartHost = F.html("div", "chart", figure);
      chartHost.id = entry[2];
      F.html("figcaption", null, figure).textContent = entry[0];
      C.histogram(entry[2], entry[1], { caption: F.label("hist_caption") });
    });
    if (!host.children.length) hide("panel-dist");
  })();

  /* ---------------- costs ---------------- */

  (function () {
    if (!D.costs || D.costs.model.is_free) {
      text("costs-assumption", F.label("cost_assumption_none"));
      hide("panel-costs");
      return;
    }
    var model = D.costs.model;
    text(
      "costs-assumption",
      F.label("cost_assumption")
        .replace("{slippage}", F.nf(model.slippage_pips_per_side, 2))
        .replace("{pip}", F.nf(model.pip_value_per_lot, 2))
        .replace("{commission}", F.nf(model.commission_per_lot_per_order, 2))
        .replace("{spread}", F.nf(model.declared_spread_pips, 2)) +
        " " + F.label("cost_base_note")
    );

    /* ONE ROW PER METRIC, FOUR CELLS PER SIDE: reported, adjusted, and
     * the two labels. The adjusted figure never replaces the reported
     * one -- an adjusted number alone is a measurement mixed with an
     * assumption, and a reader who cannot see both cannot tell how much
     * of the result is which. */
    var metrics = [
      ["cost_m_net", "reported_net_profit", "adjusted_net_profit", 2],
      ["cost_m_expectancy", "reported_expectancy", "adjusted_expectancy", 3],
      ["cost_m_profit_factor", "reported_profit_factor", "adjusted_profit_factor", 3],
      ["cost_m_win_rate", "reported_win_rate_percent", "adjusted_win_rate_percent", 2],
      ["cost_m_payoff", "reported_payoff_ratio", "adjusted_payoff_ratio", 3],
      [
        "cost_m_breakeven",
        "reported_breakeven_win_rate_percent",
        "adjusted_breakeven_win_rate_percent",
        2
      ]
    ];

    var columns = [{ label: F.label("cost_col_metric"), left: true }];
    [D.base_label, D.variant_label].forEach(function (side) {
      columns.push({ label: side + " · " + F.label("cost_col_reported") });
      columns.push({ label: side + " · " + F.label("cost_col_adjusted") });
    });

    var rows = metrics.map(function (metric) {
      var cells = [{ text: F.label(metric[0]), className: "l" }];
      [D.costs.base, D.costs.variant].forEach(function (side) {
        cells.push({ text: F.nf(side[metric[1]], metric[3]) });
        cells.push({
          text: F.nf(side[metric[2]], metric[3]),
          className: "ink"
        });
      });
      return { className: null, tag: null, cells: cells };
    });

    [
      ["cost_m_total", "total_cost", 2],
      ["cost_m_per_trade", "mean_cost_per_trade", 4]
    ].forEach(function (extra) {
      rows.push({
        className: null,
        tag: null,
        cells: [{ text: F.label(extra[0]), className: "l" }]
          .concat([D.costs.base, D.costs.variant].reduce(function (cells, side) {
            return cells.concat([
              { text: F.DASH },
              { text: F.nf(side[extra[1]], extra[2]) }
            ]);
          }, []))
      });
    });

    rows.push({
      className: null,
      tag: null,
      cells: [{ text: F.label("cost_m_flipped"), className: "l" }]
        .concat([D.costs.base, D.costs.variant].reduce(function (cells, side) {
          return cells.concat([
            { text: F.DASH },
            { text: String(side.trades_flipped_to_loss) }
          ]);
        }, []))
    });

    /* SAME WARNING, ONE PER SIDE. A shortfall on one run and not the
     * other would otherwise be invisible here, and this is the page
     * whose whole job is telling two runs apart. */
    [
      [D.base_label, D.costs.base],
      [D.variant_label, D.costs.variant]
    ].forEach(function (entry) {
      if (!entry[1].has_unchargeable_volume) return;
      var warning = F.html("p", "note tight", document.getElementById("panel-costs"));
      warning.className = "note tight unchargeable";
      warning.textContent =
        entry[0] + " · " +
        F.label("cost_unchargeable_headline")
          .replace("{count}", String(entry[1].trades_with_unchargeable_volume)) +
        " " + F.label("cost_unchargeable_body");
    });

    F.table(document.getElementById("tbl-costs"), columns, rows);
  })();
})();
