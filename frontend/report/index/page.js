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

    order.forEach(function (slug) {
      var section = F.html("section", "panel", host);
      var header = F.html("header", null, section);
      var heading = F.html("h2", null, header);
      heading.textContent = slug;
      var note = F.html("p", "note tight", header);
      note.textContent = F.label("index_group_count")
        .replace("{n}", String(groups[slug].length));

      var scroll = F.html("div", "scroll", section);
      var table = F.html("table", null, scroll);
      F.table(
        table,
        [
          { label: F.label("index_col_stage"), left: true },
          { label: F.label("index_col_generated"), left: true },
          { label: F.label("index_col_size") },
          { label: F.label("index_col_open"), left: true }
        ],
        groups[slug].map(function (report) {
          return {
            cells: [
              { text: report.stage || F.DASH, className: "l" },
              { text: report.generated_at || F.DASH, className: "l" },
              { text: F.nf(report.size_bytes / 1024, 0) + " " + F.label("index_size_unit") },
              { text: "" }
            ]
          };
        })
      );

      /* `F.table` renders text cells; the open column needs a real
       * anchor, so it is filled here rather than by teaching the shared
       * table helper about links it has no other use for. */
      var rows = table.querySelectorAll("tbody tr");
      groups[slug].forEach(function (report, rowIndex) {
        var cell = rows[rowIndex].children[3];
        cell.textContent = "";
        var anchor = F.html("a", null, cell);
        anchor.href = report.url;
        anchor.textContent = F.label("index_open");
        anchor.setAttribute("target", "_blank");
        anchor.setAttribute("rel", "noopener");
      });
    });
  }
})();
