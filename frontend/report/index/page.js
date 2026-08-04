/* The report index: every generated report, newest first.
 *
 * THE ONE PAGE IN THIS DIRECTORY THAT MAY TALK TO THE NETWORK, and the
 * exception is principled rather than convenient. A report is an
 * ARCHIVAL ARTEFACT -- it must show the same numbers in a year, from a
 * USB stick, with no server anywhere, so it embeds everything and
 * fetches nothing. An index is the opposite: it is a VIEW OF A
 * DIRECTORY, and a directory listing that cannot refresh is wrong the
 * moment the next report is written.
 *
 * So it does both. Served over HTTP by `rtb.api`, it refreshes from
 * `GET /reports` and shows what is on disk right now. Opened from
 * `file://` it does not attempt the request at all -- the protocol is
 * checked first, because a rejected cross-origin fetch is noise in the
 * console for an outcome already known -- and the snapshot embedded at
 * generation time stands, labelled as one. */

(function () {
  "use strict";

  var D = JSON.parse(document.getElementById("report-data").textContent);
  var F = RTBFormat;

  /* DECLARED BEFORE THE FIRST RENDER, and that placement is the whole
   * point. It began life next to `hasMetrics` at the bottom of this
   * file, where a `function` declaration is hoisted whole but a `var`
   * assignment is not -- so by the time `render()` ran, forty lines
   * above it, this list (then called `METRIC_KEYS`) was `undefined` and
   * `.some` threw. The page
   * drew its heading, its report count and one group header, then
   * stopped: a listing that reported "9 informes" and showed one
   * candidate with no table.
   *
   * It shipped because the test for it asserted that the SOURCE TEXT
   * contained "METRIC_KEYS.some". It did. Naming a symbol is not
   * running it, and every page in this directory is now executed by one.
   *
   * ONE ROW PER METRIC COLUMN, and everything about that column comes
   * from it: the payload field the presence check reads, the copy key
   * for its abbreviated head, the copy key for the expansion attached to
   * that head, and the decimals its cells carry. Those used to be three
   * separate lists in three places with nothing forcing them to agree,
   * so a sixth metric could arrive with a head and no expansion, or a
   * cell and no head. Note the return ratio's copy key (`return_dd`) is
   * deliberately shorter than its field (`return_to_max_drawdown`) --
   * exactly the kind of mismatch a reader would "fix" into a bug. */
  var METRIC_COLUMNS = [
    { field: "profit_factor", copy: "profit_factor", digits: 2 },
    { field: "return_to_max_drawdown", copy: "return_dd", digits: 2 },
    { field: "max_drawdown_percent", copy: "drawdown", digits: 2 },
    { field: "max_stagnation_days", copy: "stagnation", digits: 1 },
    { field: "trade_count", copy: "trades", digits: 0 }
  ];

  F.applyCopy(D.copy);

  function text(id, value) {
    var node = document.getElementById(id);
    if (node) node.textContent = value;
  }

  text("page-eyebrow", F.label("index_eyebrow"));
  text("page-title", F.label("index_title"));
  text("page-deck", F.label("index_deck"));
  text("f-generated", D.generated_at);
  text("f-root", D.root);

  render(D.reports, false);
  refresh();

  /* The live list, when there is a server to ask. `D.api_path` is the
   * route `rtb.api` serves; a relative URL keeps this working behind any
   * host or port without the generator needing to know either. */
  function refresh() {
    if (typeof fetch !== "function" || location.protocol === "file:") {
      markSnapshot();
      return;
    }
    fetch(D.api_path, { headers: { Accept: "application/json" } })
      .then(function (response) {
        if (!response.ok) throw new Error(String(response.status));
        return response.json();
      })
      .then(function (live) {
        if (!Array.isArray(live)) throw new Error("unexpected payload");
        render(live, true);
      })
      .catch(function () {
        markSnapshot();
      });
  }

  function markSnapshot() {
    var node = document.getElementById("freshness");
    if (node) {
      node.textContent = F.label("index_snapshot");
      node.hidden = false;
    }
  }

  function render(reports, live) {
    var host = document.getElementById("index-body");
    host.textContent = "";

    var node = document.getElementById("freshness");
    if (live && node) {
      node.textContent = F.label("index_live");
      node.hidden = false;
    }

    text(
      "index-count",
      F.label(reports.length === 1 ? "index_count_one" : "index_count_many")
        .replace("{n}", String(reports.length))
    );

    if (!reports.length) {
      var empty = F.html("p", "absent", host);
      empty.textContent = F.label("index_empty");
      /* THE EARLY RETURN HAS TO DECIDE THE LEGEND TOO. This page renders
       * TWICE -- once from the embedded snapshot, then again from a live
       * `GET /reports` -- and a first render that showed the legend
       * followed by a live refresh returning nothing left the page
       * telling the reader to hover over column headers that no longer
       * existed. Every exit path sets it; none inherits it. */
      applyLegend(false);
      return;
    }

    /* Grouped by candidate, because that is the unit an operator
     * compares across: two attempts of the SAME candidate sitting next
     * to each other is the whole reason the writer keeps both files
     * instead of overwriting. A flat newest-first list would scatter
     * them among every other candidate's runs. */
    var groups = {};
    var order = [];
    reports.forEach(function (report) {
      if (!groups[report.slug]) {
        groups[report.slug] = [];
        order.push(report.slug);
      }
      groups[report.slug].push(report);
    });

    /* MOST RECENTLY WORKED-ON CANDIDATE FIRST. The server returns groups
     * in slug order, which is alphabetical and therefore arbitrary with
     * respect to what an operator is actually doing: the candidate they
     * ran ten minutes ago could sit at the bottom of the page behind six
     * they abandoned last month.
     *
     * Keyed on the group's NEWEST stamp, compared as a string --
     * `generated_at` is `YYYY-MM-DD HH:MM:SS`, zero-padded and
     * fixed-width, so lexicographic order IS chronological order and no
     * date parsing is involved. A group whose every report is unstamped
     * keys on "" and sinks to the bottom; slug breaks the tie so the
     * order is stable rather than dependent on sort implementation. */
    order.sort(function (a, b) {
      var newestA = newestStamp(groups[a]);
      var newestB = newestStamp(groups[b]);
      if (newestA !== newestB) return newestA < newestB ? 1 : -1;
      return a < b ? -1 : a > b ? 1 : 0;
    });

    /* Whether ANY group carries metrics, which is what decides the one
     * page-level line. Accumulated across the loop rather than tested
     * again afterwards: the per-group answer is already computed there,
     * and a second pass would be a second rule that could disagree. */
    var anyMetrics = false;

    order.forEach(function (slug) {
      var section = F.html("section", "panel", host);
      var header = F.html("header", null, section);
      var heading = F.html("h2", null, header);
      heading.textContent = slug;
      var note = F.html("p", "note tight", header);
      note.textContent = F.label("index_group_count")
        .replace("{n}", String(groups[slug].length));

      /* Metric columns are drawn only where there is something to put in
       * them. A grid page has no single profit factor -- it summarises a
       * whole structure of backtests -- and a report written before the
       * sidecar existed has none either. Both would render as a block of
       * dashes, which reads as "measured and empty" rather than as "not
       * applicable"; the aggregate grid page already resolves the same
       * question the same way. */
      var withMetrics = groups[slug].some(hasMetrics);
      if (withMetrics) anyMetrics = true;

      var columns = [
        { label: F.label("index_col_stage"), left: true },
        { label: F.label("index_col_generated"), left: true }
      ];
      if (withMetrics) {
        /* EACH ABBREVIATION CARRIES ITS OWN EXPANSION, on the head it
         * explains. The previous shape put all five in one run-on line
         * under the candidate's name, where a reader looks for a
         * description of the CANDIDATE -- so it read as noise, nothing
         * tied a phrase to a column, and it repeated on every group. */
        METRIC_COLUMNS.forEach(function (column) {
          columns.push({
            label: F.label("index_col_" + column.copy),
            title: F.label("index_col_" + column.copy + "_full")
          });
        });
      }
      columns.push({ label: F.label("index_col_size") });
      columns.push({ label: F.label("index_col_open"), left: true });

      var scroll = F.html("div", "scroll", section);
      var table = F.html("table", null, scroll);
      F.table(
        table,
        columns,
        groups[slug].map(function (report) {
          var cells = [
            { text: report.stage || F.DASH, className: "l" },
            { text: report.generated_at || F.DASH, className: "l" }
          ];
          if (withMetrics) {
            METRIC_COLUMNS.forEach(function (column) {
              cells.push({ text: F.nf(report[column.field], column.digits) });
            });
          }
          cells.push({
            text: F.nf(report.size_bytes / 1024, 0) + " " + F.label("index_size_unit")
          });
          /* `l` so the link lines up under its own heading. Without it the
           * cell inherited the numeric right alignment while the `Abrir`
           * head stayed left, and the two sat at opposite ends of the
           * column. */
          cells.push({ text: "", className: "l" });
          return { cells: cells };
        })
      );

      /* `F.table` renders text cells; the open column needs a real
       * anchor, so it is filled here rather than by teaching the shared
       * table helper about links it has no other use for. Addressed as
       * the LAST cell rather than by a literal index: the metric columns
       * move that position, and a hardcoded one silently overwrote the
       * trade count on exactly the groups this change added columns to. */
      var rows = table.querySelectorAll("tbody tr");
      groups[slug].forEach(function (report, rowIndex) {
        var cell = rows[rowIndex].lastElementChild;
        cell.textContent = "";
        var anchor = F.html("a", null, cell);
        anchor.href = report.url;
        anchor.textContent = F.label("index_open");
        anchor.setAttribute("target", "_blank");
        anchor.setAttribute("rel", "noopener");
      });
    });

    applyLegend(anyMetrics);
  }

  /* ONE LINE, ONCE, and only when some run on the page actually carries
   * metrics. It points at the tooltips rather than repeating them: five
   * phrases in a row under a candidate's name is what the operator could
   * not identify as a key in the first place.
   *
   * A function rather than a block at the end of `render()`, because
   * `render()` has two exits and the state must not survive from one
   * call into the next. */
  function applyLegend(anyMetrics) {
    var legend = document.getElementById("metric-legend");
    if (!legend) return;
    legend.textContent = F.label("index_metric_legend");
    legend.hidden = !anyMetrics;
  }

  /* The newest stamp in a group, or "" when none of its reports carry
   * one. Used only as a sort key, never displayed. */
  function newestStamp(reports) {
    var newest = "";
    reports.forEach(function (report) {
      var stamp = report.generated_at || "";
      if (stamp > newest) newest = stamp;
    });
    return newest;
  }

  /* Whether a row carries any metric worth drawing a column for.
   *
   * ANY OF THE FOUR, not one nominated field. Keying this on
   * `trade_count` alone -- the only one the writer always emits -- read
   * correctly for a whole sidecar and wrongly for a partial one: the
   * reader drops corrupt keys individually, so a sidecar whose trade
   * count alone was unreadable still yields three real measurements, and
   * the narrow test hid all three. */
  function hasMetrics(report) {
    return METRIC_COLUMNS.some(function (column) {
      var value = report[column.field];
      return value !== null && value !== undefined;
    });
  }
})();
