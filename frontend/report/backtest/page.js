/* The single-run backtest report.
 *
 * Reads the payload embedded by `rtb.reporting.html`, renders every
 * section, and writes no user-visible string of its own -- all copy comes
 * from `D.copy`, which is the one Spanish dictionary on the Python side.
 *
 * SECTION ORDER IS DELIBERATE and matches the approved report: identity,
 * then integrity, then the measurement. Integrity comes BEFORE the
 * numbers because a run whose exit rule was disarmed for half the window
 * still produces a perfectly well-formed metric table, and an operator
 * who reads the table first has already formed a judgement by the time
 * they reach the caveat. */

(function () {
  "use strict";

  var D = JSON.parse(document.getElementById("report-data").textContent);
  var F = RTBFormat;
  var C = RTBCharts;

  F.applyCopy(D.copy);

  var S = D.summary;
  var I = D.integrity;
  var M = D.identity;
  var X = D.extremes;

  function show(id) {
    var node = document.getElementById(id);
    if (node) node.hidden = false;
    return node;
  }

  function hide(id) {
    var node = document.getElementById(id);
    if (node) node.hidden = true;
  }

  function text(id, value) {
    var node = document.getElementById(id);
    if (node) node.textContent = value;
  }

  /* ---------------- identity ---------------- */

  (function () {
    var host = document.getElementById("idstrip");
    var pairs = [
      ["id_symbol", M.symbol],
      ["id_period", M.period],
      ["id_in_sample", joinRange(M.in_sample_from, M.in_sample_to)],
      ["id_out_of_sample", joinRange(M.out_of_sample_from, M.out_of_sample_to)],
      ["id_campaign", M.campaign_id],
      ["id_candidate", M.candidate_id],
      ["id_tick_model", M.tick_model],
      ["id_history_quality", M.history_quality],
      ["id_deposit", M.deposit === null ? null : F.nf(M.deposit, 2) + " " + (M.currency || "")],
      ["id_leverage", M.leverage === null ? null : "1:" + M.leverage]
    ];
    pairs.forEach(function (pair) {
      if (pair[1] === null || pair[1] === undefined || pair[1] === "") return;
      var cell = F.html("div", null, host);
      cell.textContent = F.label(pair[0]) + ": ";
      F.html("b", null, cell).textContent = String(pair[1]);
    });

    text("page-title", F.label("page_title"));
    text("page-eyebrow", F.label("page_eyebrow"));
    text("page-deck", F.label("page_deck"));
    text("f-sha", M.code_sha256
      ? M.code_sha256.slice(0, 16) + F.label("truncated_suffix")
      : F.DASH);
    text("f-design", M.design_id || F.DASH);
    text("f-candidate", M.candidate_id || F.DASH);
    text("f-generated", D.generated_at);
    text("f-stage", M.stage || F.DASH);
  })();

  function joinRange(from, to) {
    if (!from && !to) return null;
    var unknown = F.label("unknown_bound");
    return (from || unknown) + " " + F.label("range_arrow") + " " + (to || unknown);
  }

  /* A supplied persisted outcome is presentation evidence, never recomputed here. */
  (function () {
    var outcome = D.oos_outcome;
    if (!outcome || outcome.positive_inconclusive !== true || M.stage !== "out-of-sample") return;
    var panel = document.createElement("section");
    panel.className = "panel verdict warn";
    var heading = document.createElement("h2");
    heading.textContent = "Positivo no concluyente";
    var reason = document.createElement("p");
    reason.textContent = outcome.reason_es || "Motivo no disponible";
    panel.append(heading, reason);
    var main = document.querySelector("main.panel-stack");
    if (main) main.prepend(panel);
  })();

  /* ---------------- integrity ---------------- */

  (function () {
    var panel = document.getElementById("integrity");
    var findings = [];

    if (I.orphans.length) {
      findings.push({
        severity: "crit",
        headline: F.label("integrity_orphans_headline")
          .replace("{count}", String(I.orphans.length))
          .replace("{share}", F.pct(I.orphan_share_of_window_percent, 1)),
        body: F.label("integrity_orphans_body")
          .replace("{longest}", F.nf(longestOrphan(), 0))
          .replace("{threshold}", F.nf(I.orphan_threshold_days, 1))
          .replace("{basis}", thresholdBasis())
      });
    } else if (I.orphan_unavailable_kind) {
      findings.push({
        severity: "warn",
        headline: F.label("integrity_orphans_unavailable"),
        body: orphanUnavailable()
      });
    }

    if (I.reconciliation && !I.reconciliation.reconciled) {
      findings.push({
        severity: I.reconciliation.missing > 0 ? "crit" : "warn",
        headline: F.label(
          I.reconciliation.missing > 0
            ? "integrity_missing_trades_headline"
            : "integrity_surplus_trades_headline"
        ).replace("{missing}", String(Math.abs(I.reconciliation.missing))),
        body: F.label("integrity_reconciliation_body")
          .replace("{decisions}", String(I.reconciliation.entry_decisions))
          .replace("{trades}", String(I.reconciliation.reported_trades))
      });
    } else if (!I.reconciliation) {
      // WHICH input was missing, not merely THAT the cotejo could not
      // run. `reconciliation` is absent whenever no parsed signal_evals
      // arrived, which is a different fact from "no journal arrived".
      // Both used to render "sin log diagnóstico", so a page that HAD a
      // journal -- and drew its rejected-order panel from it, right
      // below -- denied having one. `journal_available` separates them.
      const parsedOnly = I.journal_available;
      findings.push({
        severity: "info",
        headline: F.label(
          parsedOnly ? "integrity_decisions_not_parsed" : "integrity_no_diagnostic_log"
        ),
        body: F.label(
          parsedOnly
            ? "integrity_decisions_not_parsed_body"
            : "integrity_no_diagnostic_log_body"
        )
      });
    }

    if (I.rejected_orders.length) {
      findings.push({
        severity: "warn",
        headline: F.label("integrity_rejected_headline")
          .replace("{count}", String(I.rejected_orders.length))
          .replace("{exits}", String(countExits())),
        body: F.label("integrity_rejected_body")
      });
    }

    if (!I.journal_available) {
      findings.push({
        severity: "info",
        headline: F.label("integrity_no_journal"),
        body: F.label("integrity_no_journal_body")
      });
    }

    if (!I.pairing_ok) {
      findings.push({
        severity: "crit",
        headline: F.label("integrity_pairing_headline"),
        body: F.label("integrity_pairing_body")
          .replace("{count}", String(I.ambiguous_deal_count))
      });
    }

    /* A DIFFERENT finding from the one above, and it must appear even
     * when pairing succeeded. Pairing matched these deals confidently;
     * the question is whether it matched them to the right leg, which a
     * tester report cannot answer because it carries no position id.
     *
     * Rendered here because the alternative is worse than an omission:
     * `IntegrityReport.has_findings` counts this field and the CLI
     * prints its own line for it, so a page that ignored it would show
     * the clean panel for a run the terminal had just flagged. The page
     * and the terminal disagreeing about the same run is how an operator
     * stops trusting both. */
    if (I.concurrent_same_side_closes) {
      findings.push({
        severity: "warn",
        headline: F.label("integrity_overlap_headline")
          .replace("{count}", String(I.concurrent_same_side_closes)),
        body: F.label("integrity_overlap_body")
      });
    }

    /* The clean panel requires I.fully_analysed, not merely an empty
     * findings list. A run with no diagnostic log and no journal
     * contributes no finding from either absent check, so gating on
     * emptiness alone asserted "the broker rejected nothing" about a
     * journal that was never supplied. */
    if (!findings.length && I.fully_analysed) {
      panel.className = "panel verdict good";
      text("integrity-flag", F.label("integrity_clean_flag"));
      document.getElementById("integrity-dot").className = "dot g";
      text("integrity-headline", F.label("integrity_clean_headline"));
      var cleanBody = document.getElementById("integrity-body");
      cleanBody.textContent = "";
      F.html("p", "note", cleanBody).textContent = F.label("integrity_clean_body");
      hide("integrity-facts");
      return;
    }

    /* THREE TIERS, NOT TWO. Collapsing every non-critical set into
     * "warn" painted a perfectly clean run as an advertencia whenever a
     * check merely could not RUN -- which is every orchestrator-driven
     * report, since the driver supplies neither a diagnostic log nor a
     * journal. A missing input is not a defect in the strategy, and
     * dressing it as one makes the warning colour meaningless: an
     * operator who sees it on every report stops reading it on the one
     * that matters.
     *
     * "info" findings therefore get their own tier, whose flag says
     * exactly what happened -- the verification was partial. */
    var worst = "info";
    if (findings.some(function (f) { return f.severity === "crit"; })) {
      worst = "crit";
    } else if (findings.some(function (f) { return f.severity === "warn"; })) {
      worst = "warn";
    }
    var TONE = {
      crit: { panel: "panel verdict", dot: "dot", flag: "integrity_flag_critical" },
      warn: { panel: "panel verdict warn", dot: "dot w", flag: "integrity_flag_warning" },
      info: { panel: "panel verdict info", dot: "dot i", flag: "integrity_partial_flag" }
    };
    panel.className = TONE[worst].panel;
    document.getElementById("integrity-dot").className = TONE[worst].dot;
    text("integrity-flag", F.label(TONE[worst].flag));
    text(
      "integrity-headline",
      worst === "info" ? F.label("integrity_partial_headline") : findings[0].headline
    );

    var body = document.getElementById("integrity-body");
    body.textContent = "";
    findings.forEach(function (finding) {
      var paragraph = F.html("p", "note", body);
      F.html("b", null, paragraph).textContent = finding.headline + " ";
      paragraph.appendChild(document.createTextNode(finding.body));
    });

    var facts = show("integrity-facts");
    F.facts(facts, [
      [
        F.label("fact_orphan_days"),
        // `orphan_days` is 0.0 by construction when the threshold could
        // not be resolved -- the orphan set is empty because nothing was
        // classified, not because nothing was found. Rendering that as a
        // measured "0" is exactly the zero-for-unmeasurable substitution
        // this package refuses everywhere else.
        I.orphan_unavailable_kind ? F.DASH : F.nf(I.orphan_days, 0),
        F.label("fact_of_window")
          .replace("{window}", F.nf(I.window_days, 0))
          .replace("{share}", F.pct(I.orphan_share_of_window_percent, 1))
      ],
      [
        F.label("fact_orphan_count"),
        String(I.orphans.length),
        F.label("fact_of_trades").replace("{total}", String(D.trades.length))
      ],
      [
        F.label("fact_orphan_net"),
        F.nf(I.net_attributed_to_orphans),
        F.label("fact_share_of_net").replace(
          "{share}",
          F.pct(I.orphan_share_of_net_percent, 0)
        )
      ],
      [
        F.label("fact_net_excluding"),
        F.nf(I.net_excluding_orphans),
        F.label("fact_trades_excluding").replace(
          "{count}",
          String(I.trades_excluding_orphans)
        )
      ],
      [
        F.label("fact_rejected"),
        String(I.rejected_orders.length),
        F.label("fact_rejected_split")
          .replace("{entries}", String(I.rejected_orders.length - countExits()))
          .replace("{exits}", String(countExits()))
      ],
      [
        F.label("fact_real_exposure"),
        F.pct(I.real_exposure_percent, 1),
        F.label("fact_nominal_exposure").replace(
          "{nominal}",
          F.pct(I.nominal_exposure_percent, 1)
        )
      ]
    ]);
  })();

  /* The threshold's provenance, rendered from the KIND the analysis layer
   * emits. The analysis never produces this sentence itself -- doing so
   * put English prose into a Spanish report and made it unreachable to a
   * translator. See `IntegrityReport` on the Python side. */
  function thresholdBasis() {
    if (I.orphan_threshold_kind === "declared") {
      return F.label("orphan_basis_declared")
        .replace("{threshold}", F.nf(I.orphan_threshold_days, 1));
    }
    return F.label("orphan_basis_robust_median")
      .replace("{multiple}", F.nf(I.orphan_robust_multiple, 0))
      .replace("{median}", F.nf(I.orphan_threshold_median_days, 1));
  }

  function orphanUnavailable() {
    return F.label("orphan_unavailable_" + I.orphan_unavailable_kind)
      .replace("{count}", String(D.trades.length))
      .replace("{minimum}", String(I.orphan_minimum_trades))
      .replace("{median}", F.nf(I.orphan_threshold_median_days, 2));
  }

  function longestOrphan() {
    return I.orphans.reduce(function (best, span) {
      return Math.max(best, span.hold_days);
    }, 0);
  }

  function countExits() {
    return I.rejected_orders.filter(function (order) { return order.is_exit; }).length;
  }

  /* ---------------- metric table ---------------- */

  (function () {
    F.kpis(document.getElementById("kpis"), [
      [F.label("m_net_profit"), F.nf(S.net_profit), F.label("m_net_profit_sub"), F.tone(S.net_profit)],
      [F.label("m_profit_factor"), F.nf(S.profit_factor), F.label("m_profit_factor_sub"),
        S.profit_factor === null ? "" : S.profit_factor >= 1 ? "pos" : "neg"],
      [F.label("m_return_dd"), F.nf(S.return_to_max_drawdown), F.label("m_return_dd_sub"),
        F.tone(S.return_to_max_drawdown)],
      [F.label("m_trades"), F.intOr(S.trade_count),
        F.label("m_trades_sub").replace("{deals}", F.intOr(S.deal_count)), ""],
      [F.label("m_max_dd"), F.nf(S.max_drawdown),
        F.label("m_max_dd_sub").replace("{pct}", F.pct(S.max_drawdown_percent, 2)), ""],
      [F.label("m_stagnation"), F.nf(S.max_stagnation_days, 1), F.label("m_stagnation_sub"), ""],
      [F.label("m_expectancy"), F.nf(S.expected_payoff), F.label("m_expectancy_sub"),
        F.tone(S.expected_payoff)],
      [F.label("m_win_rate"), F.pct(S.win_rate_percent, 2), F.label("m_win_rate_sub"), ""],
      [F.label("m_avg_win"), F.nf(S.average_win), F.label("m_avg_win_sub"), "pos"],
      [F.label("m_avg_loss"), F.nf(S.average_loss), F.label("m_avg_loss_sub"), "neg"],
      [F.label("m_final_balance"), F.nf(S.final_balance), F.label("m_final_balance_sub"), ""],
      [F.label("m_traded_range"), (S.first_trade_at || F.DASH).slice(0, 10),
        F.label("m_traded_range_sub").replace("{last}", (S.last_trade_at || F.DASH).slice(0, 10)), ""],
      [F.label("m_gross_profit"), F.nf(S.gross_profit), F.label("m_gross_profit_sub"), ""],
      [F.label("m_gross_loss"), F.nf(S.gross_loss), F.label("m_gross_loss_sub"), ""],
      [F.label("m_balance_range"), (S.balance_series_starts_at || F.DASH).slice(0, 10),
        F.label("m_balance_range_sub").replace(
          "{end}", (S.balance_series_ends_at || F.DASH).slice(0, 10)
        ), ""]
    ], 6);
  })();

  /* ---------------- balance curve + drawdown ---------------- */

  var curvePoints = D.curve.map(function (row) {
    return { t: F.time(row[0]), v: row[1], dd: row[2] };
  });
  var bands = I.orphans.map(function (span) {
    return { from: F.time(span.entry_time), to: F.time(span.exit_time), n: span.trade_number };
  });
  /* The window THIS backtest ran over, falling back to the campaign's
   * in-sample span only when the caller declared none.
   *
   * `dayStart()` never concatenates a time onto a value that already
   * carries one: `train_start_utc` is legitimately stored as a full ISO
   * stamp ("...T00:00:00+00:00"), and appending " 00:00:00" to that
   * produced an unparseable string. `F.time()` then returned NaN, which
   * survived every guard (NaN comparisons are false) and made every X
   * coordinate NaN -- the equity and drawdown charts rendered empty with
   * nothing reported. */
  var windowFrom = dayBound(M.window_from || M.in_sample_from, false);
  var windowTo = dayBound(M.window_to || M.in_sample_to, true);

  /* `endOfDay` matters for the UPPER bound only. A bare date maps to
   * midnight at the START of that day, so a deal timestamped later on the
   * window's final day sits past t1 and is extrapolated into the right
   * margin. Never concatenates onto a value that already carries a time:
   * a stored full ISO stamp ("...T00:00:00+00:00") plus " 00:00:00" is
   * unparseable, `F.time()` returns NaN, and NaN survives every guard
   * because NaN comparisons are false -- the charts then render empty
   * with nothing reported. */
  function dayBound(value, endOfDay) {
    if (!value) return undefined;
    var bare = value.length <= 10;
    var ms = F.time(bare ? value + (endOfDay ? " 23:59:59" : " 00:00:00") : value);
    return isFinite(ms) ? ms : undefined;
  }

  if (curvePoints.length > 1) {
    C.timeSeries("c-equity", curvePoints, {
      t0: windowFrom,
      t1: windowTo,
      bands: bands,
      reference: M.deposit,
      describe: function (point) {
        var inside = bands.filter(function (band) {
          return point.t >= band.from && point.t <= band.to;
        })[0];
        return F.isoDate(point.t) +
          "\n" + F.label("tip_balance") + "  " + F.nf(point.v) +
          "\n" + F.label("tip_drawdown") + "  " + F.nf(point.dd) +
          (inside ? "\n\n" + F.label("tip_orphan_open").replace("{n}", String(inside.n)) : "");
      }
    });
    C.underwater(
      "c-dd",
      curvePoints.map(function (point) { return { t: point.t, v: point.dd }; }),
      {
        t0: windowFrom,
        t1: windowTo,
        describe: function (point) {
          return F.isoDate(point.t) + "\n" + F.label("tip_drawdown") + " " + F.nf(point.v);
        }
      }
    );
    if (!bands.length) hide("legend-orphan");
    // The deposit legend names the reference line, which is only drawn
    // when a deposit is known. The driver never populates one, so an
    // unconditional entry named a line that was never on the chart.
    if (M.deposit === null || M.deposit === undefined) hide("legend-deposit");
  } else {
    hide("panel-equity");
    hide("panel-dd");
    show("absent-curve");
  }

  /* ---------------- breakdowns ---------------- */

  function bucketItems(buckets, labeller) {
    return buckets.map(function (bucket) {
      if (bucket.empty) return { k: labeller(bucket), v: 0, empty: true };
      return {
        k: labeller(bucket),
        v: bucket.net,
        sub: bucket.n + " " + F.label("trade_abbrev") + " · " +
          bucket.wins + " " + F.label("won_abbrev")
      };
    });
  }

  C.barChart("c-year", bucketItems(D.by_year, function (b) { return b.label; }), {
    w: 430, h: Math.max(180, 40 + D.by_year.length * 30), labelW: 52
  });
  C.barChart(
    "c-weekday",
    bucketItems(D.by_weekday, function (b) { return F.label("weekday_" + b.key); }),
    { w: 430, h: 250, labelW: 90 }
  );
  C.barChart(
    "c-duration",
    bucketItems(D.by_duration, function (b) { return F.label("band_" + b.key); }),
    { w: 430, h: 262, labelW: 104 }
  );

  if (D.histogram.length) {
    C.histogram(
      "c-hist",
      D.histogram.map(function (bin) { return { lo: bin.lo, hi: bin.hi, n: bin.n }; }),
      { caption: F.label("hist_caption") }
    );
  } else {
    hide("panel-hist");
  }

  /* ---------------- sides, payoff, streaks ---------------- */

  (function () {
    var long = D.by_side.filter(function (b) { return b.key === "long"; })[0];
    var short = D.by_side.filter(function (b) { return b.key === "short"; })[0];
    F.kpis(document.getElementById("sidekpis"), [
      [F.label("s_long"), F.nf(long ? long.net : null),
        sideSub(long), F.tone(long ? long.net : null)],
      [F.label("s_short"), F.nf(short ? short.net : null),
        sideSub(short), F.tone(short ? short.net : null)],
      [F.label("s_payoff"), F.nf(X.payoff_ratio, 3), F.label("s_payoff_sub"), ""],
      [F.label("s_breakeven"), F.pct(X.breakeven_win_rate_percent, 1),
        F.label("s_breakeven_sub").replace("{actual}", F.pct(X.net_win_rate_percent, 1)),
        breakevenTone()],
      [F.label("s_largest_win"), F.nf(X.largest_win), F.label("s_largest_win_sub"), "pos"],
      [F.label("s_largest_loss"), F.nf(X.largest_loss), F.label("s_largest_loss_sub"), "neg"],
      [F.label("s_win_streak"), String(X.max_win_streak), F.label("s_streak_sub"), ""],
      [F.label("s_loss_streak"), String(X.max_loss_streak), F.label("s_streak_sub"), ""],
      [F.label("s_median_hold"), F.nf(X.median_hold_days, 1),
        F.label("s_median_hold_sub").replace("{mean}", F.nf(X.average_hold_days, 1)), ""],
      [F.label("s_avg_net_win"), F.nf(X.average_net_win), F.label("s_avg_net_win_sub"), "pos"],
      [F.label("s_avg_net_loss"), F.nf(X.average_net_loss), F.label("s_avg_net_loss_sub"), "neg"],
      [F.label("s_net_win_rate"), F.pct(X.net_win_rate_percent, 2),
        F.label("s_net_win_rate_sub").replace("{gross}", F.pct(S.win_rate_percent, 2)), ""]
    ]);
    text("payoff-note", payoffNote());
  })();

  function sideSub(bucket) {
    if (!bucket || !bucket.n) return F.label("s_no_trades");
    return bucket.n + " " + F.label("trade_abbrev") + " · " +
      F.pct((bucket.wins / bucket.n) * 100, 1) + " " + F.label("won_abbrev");
  }

  /* Compared against the NET hit rate, never the gross one in the metric
   * table. The breakeven rate is derived from the net payoff, so quoting
   * it against a gross achievement compares two different bases and
   * understates the gap -- the defect found in the report this page
   * reproduces. See `TradeExtremes` on the Python side. */
  function breakevenTone() {
    if (X.breakeven_win_rate_percent === null || X.net_win_rate_percent === null) return "";
    return X.net_win_rate_percent >= X.breakeven_win_rate_percent ? "pos" : "neg";
  }

  function payoffNote() {
    if (X.payoff_ratio === null || X.breakeven_win_rate_percent === null) {
      return F.label("payoff_note_unavailable");
    }
    return F.label("payoff_note")
      .replace("{payoff}", F.nf(X.payoff_ratio, 3))
      .replace("{breakeven}", F.pct(X.breakeven_win_rate_percent, 1))
      .replace("{actual}", F.pct(X.net_win_rate_percent, 1))
      .replace("{gross}", F.pct(S.win_rate_percent, 1));
  }

  /* ---------------- monthly matrix ---------------- */

  if (D.years.length && Object.keys(D.monthly).length) {
    C.matrix("c-month", D.years, D.monthly, {});
    var legend = document.getElementById("month-legend");
    legend.textContent = "";
    [
      ["var(--red)", 1, F.label("legend_loss_large")],
      ["var(--red)", 0.25, F.label("legend_loss_small")],
      ["var(--blue)", 0.25, F.label("legend_gain_small")],
      ["var(--blue)", 1, F.label("legend_gain_large")]
    ].forEach(function (entry) {
      var item = F.html("span", null, legend);
      var swatch = F.html("span", "sw", item);
      swatch.style.background = entry[0];
      swatch.style.opacity = entry[1];
      item.append(entry[2]);
    });
    var emptyItem = F.html("span", null, legend);
    var emptySwatch = F.html("span", "sw", emptyItem);
    emptySwatch.style.background = "transparent";
    emptySwatch.style.border = "1px solid var(--rule-strong)";
    emptyItem.append(F.label("legend_no_trades"));
  } else {
    hide("panel-month");
  }

  /* ---------------- trade table ---------------- */

  (function () {
    if (!D.trades.length) {
      hide("panel-trades");
      return;
    }
    F.table(
      document.getElementById("tbl-trades"),
      [
        { label: "#", left: true },
        { label: F.label("col_side"), left: true },
        { label: F.label("col_open"), left: true },
        { label: F.label("col_close"), left: true },
        { label: F.label("col_days") },
        { label: F.label("col_volume") },
        { label: F.label("col_entry_price") },
        { label: F.label("col_exit_price") },
        { label: F.label("col_gross") },
        { label: F.label("col_commission") },
        { label: F.label("col_swap") },
        { label: F.label("col_net") },
        { label: F.label("col_balance") }
      ],
      D.trades.map(function (trade) {
        return {
          className: trade.is_orphan ? "orphan" : null,
          tag: trade.is_orphan
            ? { column: 1, kind: "c", text: F.label("tag_orphan") }
            : null,
          cells: [
            { text: String(trade.number), className: "l" },
            { text: F.label("side_" + trade.side), className: "l" },
            { text: trade.entry_time.replace("T", " ") , className: "l" },
            { text: trade.exit_time.replace("T", " "), className: "l" },
            { text: F.nf(trade.hold_days, 1) },
            { text: F.nf(trade.volume, 2) },
            { text: F.nf(trade.entry_price, 5) },
            { text: F.nf(trade.exit_price, 5) },
            { text: F.sgn(trade.gross) },
            { text: F.nf(trade.commission) },
            { text: F.nf(trade.swap) },
            { text: F.sgn(trade.net), className: "ink " + F.tone(trade.net) },
            { text: F.nf(trade.balance_after) }
          ]
        };
      })
    );
    text("trades-count", F.label("trades_count").replace("{n}", String(D.trades.length)));
  })();

  /* ---------------- rejected orders ---------------- */

  (function () {
    if (!I.rejected_orders.length) {
      hide("panel-rejected");
      return;
    }
    F.table(
      document.getElementById("tbl-rejected"),
      [
        { label: F.label("col_when"), left: true },
        { label: F.label("col_operation"), left: true },
        { label: F.label("col_kind"), left: true },
        { label: F.label("col_volume") },
        { label: F.label("col_reason"), left: true }
      ],
      I.rejected_orders.map(function (order) {
        return {
          tag: order.is_exit
            ? { column: 2, kind: "c", text: F.label("tag_exit") }
            : null,
          cells: [
            { text: order.when.replace("T", " "), className: "l" },
            { text: F.label("op_" + order.operation), className: "l" },
            { text: F.label(order.is_exit ? "kind_exit" : "kind_entry"), className: "l" },
            { text: F.nf(order.volume, 2) },
            { text: order.reason, className: "l" }
          ]
        };
      })
    );
    text(
      "rejected-count",
      F.label("rejected_count")
        .replace("{n}", String(I.rejected_orders.length))
        .replace("{entries}", String(I.rejected_orders.length - countExits()))
        .replace("{exits}", String(countExits()))
    );
  })();

  /* ---------------- search cost (multiple testing) ---------------- */

  /* ALWAYS RENDERED, and for a stronger reason than the sampling-error
   * panel below. A trade count at least hints that an estimate is an
   * estimate; NOTHING else on this page suggests the run is one draw out
   * of several. So hiding this panel whenever the trial count is absent
   * would make "we never counted the search" and "we counted, it was
   * fine" look identical, which is the silence the panel exists to
   * break.
   *
   * FIVE states, and the THREE that yield no deflated figure stay
   * apart: `unmeasurable` says the return series cannot support a
   * Sharpe, `uncharged` says the Sharpe is fine and nobody supplied a
   * search context, `impossible_count` says somebody supplied one below
   * 1. Each sends a reader somewhere different.
   *
   * Every quantity arrives already computed from
   * `rtb.reporting.search_cost`; this only places it. Probabilities
   * arrive as probabilities and are multiplied here, matching the
   * terminal block -- the payload's units stay those of
   * `rtb.analytics.sharpe`, which is where a reader checks the maths. */

  (function () {
    var S = D.search_cost;
    var verdict = document.getElementById("sc-verdict");
    var dot = document.getElementById("sc-dot");
    var facts = document.getElementById("sc-facts");

    /* Same fallback discipline as the significance panel: a bare map
     * lookup returns undefined for an unknown verdict and dereferencing
     * it throws, which would abort every top-level block after this one
     * and blank the page. `below` is the unfavourable tier, so an
     * unrecognised state errs toward doubt rather than toward green. */
    var TIERS = {
      clears: ["good", "g"],
      below: ["", ""],
      uncharged: ["warn", "w"],
      unmeasurable: ["warn", "w"],
      /* A caller-supplied count below one. Amber like the other two
       * no-figure states: all three are findings about the EVIDENCE
       * rather than about the strategy. It is kept apart from
       * `uncharged` because the copy differs -- "nobody said" and "what
       * was said cannot be true" send a reader to different places. */
      impossible_count: ["warn", "w"]
    };
    var V = TIERS[S.verdict] || TIERS.below;
    /* THE GREEN TIER REQUIRES THE CONVENTIONAL THRESHOLD, not merely
     * clearing the bar. Clearing it is arithmetically identical to a
     * deflated confidence above 0.5, so painting that green would put an
     * affirmative colour on a coin flip. `confident` is computed in
     * Python (`SearchCostReport.confident`) so this script cannot carry
     * a threshold of its own that drifts from the terminal block's. */
    /* NOT the `below` tier, which base.css paints as the CRITICAL wash.
     * A clear under the threshold still SAYS "supera la barra de
     * selección" in its headline and flag, so painting it red put a red
     * panel beside an affirmative sentence -- and ranked it MORE severe
     * than `uncharged`, i.e. a run that measurably beat the bar at 90%
     * looked worse than one whose search was never counted. `info` is
     * the neutral tier this stylesheet already keeps for a statement
     * about the EVIDENCE rather than a warning about the strategy. */
    if (S.verdict === "clears" && !S.confident) V = ["info", "i"];
    verdict.className = ("verdict " + V[0]).trim();
    dot.className = ("dot " + V[1]).trim();
    text("sc-flag", F.label("sc_flag_" + S.verdict));
    text("sc-headline", F.label("sc_" + S.verdict + "_headline"));
    text("sc-body", F.label("sc_" + S.verdict + "_body"));

    if (!S.measurable) {
      facts.textContent = "";
      text("sc-caveat", "");
      return;
    }

    var rows = [
      [F.label("sc_sharpe"), F.nf(S.sharpe_per_trade, 3), F.label("sc_sharpe_sub")],
      [F.label("sc_undeflated"), F.pct(pctOf(S.undeflated_confidence), 1),
        F.label("sc_undeflated_sub")]
    ];
    /* The charged rows are appended together, never individually. The
     * trial count, the bar and the deflated figure are one statement:
     * a deflated number without the count it was computed against is
     * unreadable, and a bar without the deflated figure says nothing. */
    /* The offending value is shown, not withheld: this state exists to
     * say the count cannot be true, and hiding it says half of that.
     * Under its OWN label -- `sc_trials` reads "diseños registrados con
     * la misma huella estructural", which is a claim about what the
     * memory measured, and this row exists because the number cannot be
     * that. */
    if (S.verdict === "impossible_count") {
      rows.push([
        F.label("sc_trials_received"),
        F.intOr(S.trial_count),
        F.label("sc_trials_received_sub"),
      ]);
    }
    if (S.charged) {
      rows.push([F.label("sc_trials"), F.intOr(S.trial_count), F.label("sc_trials_sub")]);
      rows.push([F.label("sc_bar"), F.nf(S.selection_bar, 3), F.label("sc_bar_sub")]);
      rows.push([F.label("sc_deflated"), F.pct(pctOf(S.deflated_confidence), 1),
        F.label("sc_deflated_sub")]);
    }
    F.facts(facts, rows);
    text("sc-caveat", S.approximate ? F.label("sc_caveat") : "");

    function pctOf(probability) {
      return probability === null || probability === undefined
        ? null
        : probability * 100;
    }
  })();

  /* ---------------- sampling error ---------------- */

  /* ALWAYS RENDERED, never behind a flag. A report that leads with a hit
   * rate and no sampling error presents an estimate as a measurement:
   * 66,9 % over 130 trades and 66,9 % over 13 are the same number and
   * completely different evidence. Every quantity here arrives already
   * computed from `rtb.reporting.significance`; this only places it. */

  (function () {
    var G = D.significance;
    var verdict = document.getElementById("sig-verdict");
    var dot = document.getElementById("sig-dot");

    if (!G.measurable || !G.verdict) {
      verdict.className = "verdict warn";
      dot.className = "dot w";
      text("sig-flag", F.label("sig_flag_unavailable"));
      text("sig-headline", F.label("sig_unavailable_headline"));
      text("sig-body", F.label("sig_unavailable_body"));
      document.getElementById("sig-facts").textContent = "";
      text("sig-caveat", "");
      return;
    }

    /* THREE states, read from `verdict`, never from `crosses_breakeven`.
     *
     * CROSSING IS THE WARNING, not the good case: an interval containing
     * the breakeven rate means a strategy with no edge at all would
     * produce this result with perfectly ordinary frequency.
     *
     * But an interval can miss the requirement from EITHER side, and the
     * boolean cannot say which. Branching on it alone gave `good` and a
     * sentence claiming the interval sat above breakeven to a strategy
     * whose interval sat entirely BELOW it -- a loss distinguishable from
     * zero, painted green. BELOW takes the bare `verdict`/`dot` classes,
     * which are already the critical tier in base.css. */
    /* The fallback is not decoration. A bare map lookup returns undefined
     * for any verdict outside the three, and dereferencing it throws --
     * which aborts this IIFE and every top-level block after it, so a
     * future fourth enum member would turn a mislabelled panel into a
     * blank page. Falling back to the critical tier keeps the page
     * rendering and errs toward the unfavourable reading. */
    var TIERS = { above: ["good", "g"], crosses: ["warn", "w"], below: ["", ""] };
    var V = TIERS[G.verdict] || TIERS.below;
    verdict.className = ("verdict " + V[0]).trim();
    dot.className = ("dot " + V[1]).trim();
    text("sig-flag", F.label("sig_flag_" + G.verdict));
    text("sig-headline", F.label("sig_" + G.verdict + "_headline"));
    text(
      "sig-body",
      F.label("sig_" + G.verdict + "_body")
        .replace("{breakeven}", F.pct(G.breakeven_win_rate_percent, 2))
    );

    F.facts(document.getElementById("sig-facts"), [
      [F.label("sig_payoff"), F.nf(G.payoff_ratio, 3), F.label("sig_payoff_sub")],
      [F.label("sig_breakeven"), F.pct(G.breakeven_win_rate_percent, 2),
        F.label("sig_breakeven_sub")],
      [F.label("sig_observed"), F.pct(G.observed_win_rate_percent, 2),
        F.label("sig_observed_sub")
          .replace("{wins}", F.intOr(G.win_count))
          .replace("{total}", String(G.trade_count))],
      [F.label("sig_margin"), F.sgn(G.margin_percentage_points, 2), F.label("sig_margin_sub")],
      [F.label("sig_error"), F.nf(G.standard_error_percentage_points, 2),
        F.label("sig_error_sub")],
      [F.label("sig_margin_errors"), F.sgn(G.margin_in_standard_errors, 2),
        F.label("sig_margin_errors_sub")],
      [F.label("sig_interval"),
        F.pct(G.confidence_low_percent, 1) + " · " + F.pct(G.confidence_high_percent, 1),
        F.label("sig_interval_sub")
          .replace("{low}", F.pct(G.confidence_low_percent, 1))
          .replace("{high}", F.pct(G.confidence_high_percent, 1))]
    ]);

    var caveat = F.label("sig_independence_note");
    if (G.normal_approximation_adequate === false) {
      caveat = F.label("sig_approximation_thin") + " " + caveat;
    }
    text("sig-caveat", caveat);
  })();

  /* ---------------- costs ---------------- */

  /* PRESENT ONLY WHEN A COST WAS DECLARED. The slippage is the operator's
   * assumption about their own broker, not something this codebase can
   * measure, so with none supplied the panel is absent rather than
   * showing an adjustment against zero -- which would read as "costs
   * change nothing". */

  (function () {
    var K = D.costs;
    if (!K) return;
    show("panel-costs");

    var model = K.model;
    text(
      "costs-assumption",
      F.label("cost_assumption")
        .replace("{slippage}", F.nf(model.slippage_pips_per_side, 2))
        .replace("{pip}", F.nf(model.pip_value_per_lot, 2))
        .replace("{commission}", F.nf(model.commission_per_lot_per_order, 2))
        .replace("{spread}", F.nf(model.declared_spread_pips, 2)) +
        " " + F.label("cost_base_note")
    );

    F.kpis(document.getElementById("costs-kpis"), [
      [F.label("cost_m_net"), F.sgn(K.adjusted_net_profit, 2),
        F.label("cost_col_reported") + " " + F.sgn(K.reported_net_profit, 2),
        F.tone(K.adjusted_net_profit)],
      [F.label("cost_m_expectancy"), F.sgn(K.adjusted_expectancy, 3),
        F.label("cost_col_reported") + " " + F.sgn(K.reported_expectancy, 3),
        F.tone(K.adjusted_expectancy)],
      [F.label("cost_m_per_trade"), F.nf(K.mean_cost_per_trade, 4),
        F.label("cost_m_total") + " " + F.nf(K.total_cost, 2), ""],
      [F.label("cost_m_flipped"), String(K.trades_flipped_to_loss),
        F.label("cost_flipped_sub"), K.trades_flipped_to_loss ? "neg" : ""],
      [K.expectancy_cost_share_percent === null
        ? F.label("cost_m_expectancy")
        : F.label("cost_share_headline").replace(
          "{share}", F.pct(K.expectancy_cost_share_percent, 1)
        ),
        F.pct(K.expectancy_cost_share_percent, 1),
        F.label("cost_share_body"), ""],
      /* THREE STATES, NOT TWO. `survives` is null for a run with no
       * trades, and a truthiness test collapsed that into the FAILURE
       * headline with a red tone -- turning "there was nothing to
       * measure" into "the costs killed it". Exactly the null-as-false
       * substitution this package refuses everywhere else. */
      [F.label(K.survives === null
        ? "cost_unknown_headline"
        : K.survives ? "cost_survives_headline" : "cost_fails_headline"),
        F.sgn(K.adjusted_net_profit, 2),
        F.label(K.survives === null ? "cost_unknown_sub" : "cost_m_net"),
        K.survives === null ? "" : K.survives ? "pos" : "neg"]
    ], 6);

    /* AN UNCHARGED ROW MAKES THE ADJUSTED COLUMN A FLOOR, so the panel
     * says so before the table rather than after it. Rendered only when
     * there is something to report: this check always runs, so its
     * absence cannot be mistaken for a check that did not. */
    if (K.has_unchargeable_volume) {
      var warning = F.html("p", "note tight", document.getElementById("panel-costs"));
      warning.id = "costs-unchargeable";
      warning.textContent =
        F.label("cost_unchargeable_headline")
          .replace("{count}", String(K.trades_with_unchargeable_volume)) +
        " " + F.label("cost_unchargeable_body");
      var panel = document.getElementById("panel-costs");
      panel.insertBefore(warning, document.getElementById("costs-kpis"));
    }

    F.table(
      document.getElementById("tbl-costs"),
      [
        { label: F.label("cost_col_metric"), left: true },
        { label: F.label("cost_col_reported") },
        { label: F.label("cost_col_adjusted") }
      ],
      [
        ["cost_m_net", "reported_net_profit", "adjusted_net_profit", 2],
        ["cost_m_expectancy", "reported_expectancy", "adjusted_expectancy", 3],
        ["cost_m_profit_factor", "reported_profit_factor", "adjusted_profit_factor", 3],
        ["cost_m_win_rate", "reported_win_rate_percent", "adjusted_win_rate_percent", 2],
        ["cost_m_payoff", "reported_payoff_ratio", "adjusted_payoff_ratio", 3],
        ["cost_m_breakeven", "reported_breakeven_win_rate_percent",
          "adjusted_breakeven_win_rate_percent", 2]
      ].map(function (metric) {
        return {
          className: null,
          tag: null,
          cells: [
            { text: F.label(metric[0]), className: "l" },
            { text: F.nf(K[metric[1]], metric[3]) },
            { text: F.nf(K[metric[2]], metric[3]), className: "ink" }
          ]
        };
      })
    );
  })();

  /* ---------------- retained-extension role detail ---------------- */

  /* THE LAST PANEL, on purpose. Everything it carries is the evidence behind
   * the measurement above: a reader arrives at it having already read the
   * numbers it belongs to, and the approved section order -- identity, then
   * integrity, then the measurement -- is left exactly as it was.
   *
   * `role_snapshot` is DATA: one published role entry, or an explicit
   * absence. `RTBSnapshot` verifies that entry's own scope against THIS
   * report's stage and candidate before drawing anything, because the page
   * must never present a foreign execution's retained measurement as its
   * own. An entry whose role, candidate, stage, run or attempt is not this
   * report's is refused rather than rendered. */
  RTBSnapshot.render({
    host: "role-snapshot-body",
    heading: "role-snapshot-h",
    note: "role-snapshot-note",
    section: "panel-role-snapshot",
    block: D.role_snapshot,
    identity: M
  });
})();
