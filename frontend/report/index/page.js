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
   * Both lists below live up here for that reason. */

  /* The stage names the driver emits, `approved-for-demo` included. A
   * COPY of `rtb.reports_root.PIPELINE_STAGES`, and the only place this
   * page is allowed to hold one -- see `isPipeline` for why it must.
   * `test_reporting_index_stages.py` pins it against the definition, so
   * a stage added there and not here fails rather than filing a gated
   * run under exploration. */
  var PIPELINE_STAGES = [
    "smoke",
    "in-sample",
    "optimization",
    "winner-revalidation",
    "out-of-sample",
    "walk-forward",
    "true-walk-forward",
    "sensitivity",
    "monte-carlo",
    "approved-for-demo"
  ];

  /* ONE ROW PER METRIC COLUMN, and everything about that column comes
   * from it: the payload field the presence check reads, the copy key
   * for its abbreviated head, the copy key for the expansion attached to
   * that head, and the decimals its cells carry. Those used to be three
   * separate lists in three places with nothing forcing them to agree,
   * so a sixth metric could arrive with a head and no expansion, or a
   * cell and no head. `tint` is the value at which the sign of the
   * column changes meaning, and only a column whose sign means ONE thing
   * has it: a profit factor above 1 is a gross win larger than the gross
   * loss, and a return/drawdown ratio takes the sign of the net result.
   * Drawdown, stagnation and trade count are magnitudes -- a larger one is
   * not "positive" -- so they carry no `tint` and are never coloured.
   * Note the return ratio's copy key (`return_dd`) is
   * deliberately shorter than its field (`return_to_max_drawdown`) --
   * exactly the kind of mismatch a reader would "fix" into a bug. */
  var METRIC_COLUMNS = [
    { field: "profit_factor", copy: "profit_factor", digits: 2, tint: 1 },
    { field: "return_to_max_drawdown", copy: "return_dd", digits: 2, tint: 0 },
    { field: "max_drawdown_percent", copy: "drawdown", digits: 2 },
    { field: "max_stagnation_days", copy: "stagnation", digits: 1 },
    { field: "trade_count", copy: "trades", digits: 0 }
  ];

  /* T4.2: decimals per distribution unit and the frozen policy fields, up
   * here for the hoisting reason above (`render()` runs below). */
  var MC_DIGITS = {
    account_currency: 2,
    percent_of_initial_capital: 2,
    ratio: 2,
    percent_of_kept_trades: 2,
    kept_trades: 1,
    account_currency_per_kept_trade: 2,
    trade_slots: 1
  };
  var MC_POLICY_FIELDS = [
    "max_drawdown_pct",
    "drawdown_percentile",
    "min_profit_p10_pct",
    "ruin_enabled",
    "ruin_critical_loss_pct",
    "ruin_max_frequency_pct"
  ];
  // I5: a plain number or percentage in a key/value cell, and the ladder geometry.
  var MC_PLAIN_NUMBER = /^[-+\u2212]?\d[\d.,]*( %)?$/;
  var LADDER_LEFT = 16;
  var LADDER_RIGHT = 344;
  var LADDER_TRACK = 30;
  var LADDER_HEIGHT = 64;

  /* The filter state, DECLARED BEFORE THE FIRST RENDER for the hoisting reason
   * above. `allReports` is what the last render was handed, so a filter change
   * re-renders from the full listing rather than the already-narrowed one. */
  var allReports = [];
  var filterState = { stage: "", kind: "" };
  var filterSignature = "";
  /* The sort chosen per block, `{ field, direction }` keyed by candidate and
   * block. It lives here, outside the DOM, because the DOM is rebuilt on every
   * filter change and live refresh: a header that kept `aria-sort` while its
   * rows were redrawn in the default order would claim an order nobody
   * applied. Every build reads this and applies it, so the claim and the rows
   * come from one place. */
  var sortState = {};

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

  /* One API-owned entry point; this is navigation, not a second renderer. */
  var finalResults = F.html("a", "final-results-link", document.getElementById("page-title").parentNode);
  finalResults.href = "/reports/final-results.html";
  finalResults.textContent = "Resultados finales";

  document.getElementById("index-body").addEventListener("click", onSortClick);

  render(D.reports, false);
  refresh();

  /* The masthead tiles: COUNTS OF THE ROWS THIS PAGE HOLDS, nothing else.
   * Rows carry no verdict, so none is shown or implied. The labels are the
   * existing copy: the count template with its placeholder removed, the two
   * block headings and the "Generado" column head. Whole listing, not the
   * filtered one -- a filter narrows the tables, it does not change what the
   * directory holds. */
  function renderTiles(reports) {
    var host = document.getElementById("index-kpis");
    if (!host) {
      host = document.createElement("div");
      host.id = "index-kpis";
      host.className = "kpis";
      var strip = document.querySelector(".idstrip");
      strip.parentNode.insertBefore(host, strip.nextSibling);
    }
    if (!reports.length) {
      host.textContent = "";
      host.hidden = true;
      return;
    }
    host.hidden = false;
    var pipeline = reports.filter(isPipeline).length;
    var newest = newestStamp(reports);
    /* Distinct groups that carry the "Candidato" phase badge, judged by the
     * group's first row like the heading is; design-only groups do not count. */
    var seen = {};
    var candidates = 0;
    reports.forEach(function (report) {
      if (seen[report.slug]) return;
      seen[report.slug] = true;
      if (report.phase === "candidate") candidates += 1;
    });
    F.kpis(host, [
      [
        F.label(reports.length === 1 ? "index_count_one" : "index_count_many")
          .replace("{n}", "").trim(),
        String(reports.length)
      ],
      [F.label("index_block_pipeline"), String(pipeline)],
      [F.label("index_block_exploratory"), String(reports.length - pipeline)],
      [F.label("index_kpi_candidates"), String(candidates)],
      [F.label("index_col_generated"), newest || F.DASH]
    ], 8);
  }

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
    allReports = reports;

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
    renderTiles(reports);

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
      buildFilters([]);
      return;
    }

    buildFilters(reports);
    var shown = reports.filter(matchesFilter);
    text(
      "filter-summary",
      F.label("index_filter_summary")
        .replace("{shown}", String(shown.length))
        .replace("{total}", String(reports.length))
    );
    if (!shown.length) {
      /* A FILTER RESULT, NOT AN EMPTY DIRECTORY: the copy says the reports
       * exist and are hidden, and the way out is one click away. */
      var hidden = F.html("p", "absent", host);
      hidden.textContent = F.label("index_filter_empty")
        .replace("{total}", String(reports.length));
      var clear = F.html("button", null, host);
      clear.type = "button";
      clear.textContent = F.label("index_filter_clear");
      clear.addEventListener("click", clearFilters);
      applyLegend(false);
      return;
    }
    reports = shown;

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
      /* WHAT THIS GROUP IS, before its raw id.
       *
       * The heading used to be the slug and nothing else, so ONE idea
       * appeared as two adjacent groups whose names differed by a single
       * `c`: `...-turtle-donchian-001` holding the smoke and diagnostic
       * runs, `...-turtle-donchian-c001` holding the in-sample
       * measurements. Those are the two halves of this project's own
       * central distinction -- a verification run is not a measurement
       * run -- and an operator reading the index asked why the same
       * thing was listed twice.
       *
       * The id stays, in full, directly underneath: it is the identity
       * every other surface keys on, and a title that REPLACED it would
       * make the page unusable for looking a directory up. */
      var first = groups[slug][0];
      var heading = F.html("h2", null, header);
      /* A TEXT NODE, then the badge, and both are load-bearing. A first
       * version set `heading.textContent` and appended a `<span class=
       * "badge phase-...">` straight onto it: no separator, and NEITHER
       * class had a rule in either inlined stylesheet, so every heading
       * rendered as one unbroken run -- `EURUSD H4 · turtle-donchianDiseño`
       * -- on the surface this change exists to make readable. The jsdom
       * test could not see it because `textContent` concatenates anyway.
       *
       * `.tag` is the primitive this stylesheet already defines, with the
       * tone variants it already ships. Inventing a class name is what
       * produced an unstyled span; reusing one cannot. */
      heading.appendChild(document.createTextNode(first.title || slug));
      if (first.phase) {
        heading.appendChild(document.createTextNode(" "));
        var tone = first.phase === "candidate" ? "l" : "s";
        var badge = F.html("span", "tag " + tone, heading);
        badge.textContent = F.label("index_phase_" + first.phase);
        badge.title = F.label("index_phase_" + first.phase + "_full");
      }
      /* The id stays, in full: it is what every other surface keys on,
       * and a title that REPLACED it would make the page unusable for
       * looking a directory up. `note tight` only -- an earlier draft
       * added a `mono` class this stylesheet does not define. */
      var identity = F.html("p", "note tight", header);
      identity.textContent = slug;
      var note = F.html("p", "note tight", header);
      note.textContent = F.label("index_group_count")
        .replace("{n}", String(groups[slug].length));

      /* TWO BLOCKS, NOT ONE TABLE, and this is the whole point of the
       * `kind` field. A pipeline stage stands behind a gate; an
       * exploratory run is a hand-named tanteo that gated nothing. One
       * candidate on this machine accumulated 66 reports of which
       * exactly ONE was a pipeline stage, and drawing all 66 alike made
       * 65 tanteos look like evidence.
       *
       * The pipeline block comes first because it is the answer; the
       * exploratory block is how the question was arrived at. */
      var pipeline = groups[slug].filter(isPipeline);
      var exploratory = groups[slug].filter(function (r) { return !isPipeline(r); });

      if (renderBlock(section, pipeline, "index_block_pipeline", null)) {
        anyMetrics = true;
      }
      if (renderBlock(section, exploratory, "index_block_exploratory", searchCost(exploratory))) {
        anyMetrics = true;
      }
    });

    applyLegend(anyMetrics);
  }

  /* The classes of one metric cell: `num` for every number, `cell-null` for
   * an absent one, and a sign tint only for a column that declares a `tint`
   * and a finite value off that point. Equal to the point stays neutral, and
   * so does anything unmeasured -- an absent value is never read as zero. */
  function metricClass(column, value) {
    if (value === null || value === undefined || !isFinite(value)) {
      return "num cell-null";
    }
    if (typeof column.tint !== "number" || value === column.tint) return "num";
    return value > column.tint ? "num sign-positive" : "num sign-negative";
  }

  function stageOf(report) {
    return report.stage_base || report.stage || "";
  }

  function matchesFilter(report) {
    if (filterState.stage && stageOf(report) !== filterState.stage) return false;
    if (filterState.kind) {
      return (isPipeline(report) ? "pipeline" : "exploratory") === filterState.kind;
    }
    return true;
  }

  function clearFilters() {
    filterState.stage = "";
    filterState.kind = "";
    render(allReports, false);
  }

  /* Select controls built from the values PRESENT in the listing, "Todas"
   * first. They are rebuilt only when their option set changes, so choosing
   * a value (which re-renders) does not replace the focused element. */
  function buildFilters(reports) {
    var host = document.getElementById("index-filters");
    if (!host) {
      host = document.createElement("div");
      host.id = "index-filters";
      var body = document.getElementById("index-body");
      body.parentNode.insertBefore(host, body);
    }
    if (!reports.length) {
      host.textContent = "";
      host.hidden = true;
      filterSignature = "";
      return;
    }
    host.hidden = false;
    var stages = [];
    var kinds = [];
    reports.forEach(function (report) {
      var stage = stageOf(report);
      if (stage && stages.indexOf(stage) === -1) stages.push(stage);
      var kind = isPipeline(report) ? "pipeline" : "exploratory";
      if (kinds.indexOf(kind) === -1) kinds.push(kind);
    });
    stages.sort();
    kinds.sort();
    if (stages.indexOf(filterState.stage) === -1) filterState.stage = "";
    if (kinds.indexOf(filterState.kind) === -1) filterState.kind = "";
    var signature = JSON.stringify([stages, kinds]);
    if (signature !== filterSignature) {
      filterSignature = signature;
      host.textContent = "";
      host.className = "toolbar";
      /* A named region, not a bare group: the strip sits between the masthead
       * and `<main>`, and content outside every landmark is an accessibility
       * failure (axe `region`). */
      host.setAttribute("role", "region");
      host.setAttribute("aria-labelledby", "filter-label");
      var title = F.html("span", "note tight", host);
      title.id = "filter-label";
      title.textContent = F.label("index_filter_label") + " ";
      addSelect(host, "filter-stage", "index_filter_stage", "stage",
        stages.map(function (stage) { return [stage, stage]; }));
      addSelect(host, "filter-kind", "index_filter_kind", "kind",
        kinds.map(function (kind) { return [kind, F.label("index_block_" + kind)]; }));
      F.html("span", "note tight", host).id = "filter-summary";
    }
    document.getElementById("filter-stage").value = filterState.stage;
    document.getElementById("filter-kind").value = filterState.kind;
  }

  function addSelect(host, id, labelKey, stateKey, options) {
    var label = F.html("label", "note tight", host);
    label.setAttribute("for", id);
    label.textContent = F.label(labelKey) + " ";
    // Nested in its label so the pair wraps as one unit on narrow screens.
    var select = F.html("select", null, label);
    select.id = id;
    var all = F.html("option", null, select);
    all.value = "";
    all.textContent = F.label("index_filter_all");
    options.forEach(function (option) {
      var node = F.html("option", null, select);
      node.value = option[0];
      node.textContent = option[1];
    });
    select.addEventListener("change", function () {
      filterState[stateKey] = select.value;
      render(allReports, false);
    });
  }

  function isPipeline(report) {
    /* `kind` WHEN THE PAYLOAD HAS IT, the name rule when it does not.
     *
     * The server resolves the two-layer rule and this must not re-decide
     * a `kind` it was given -- but ABSENT is not the same as
     * `"exploratory"`, and treating it so shipped a real defect: the
     * page fetches a live listing, and an `rtb.api` process older than
     * this page sends no `kind` at all. Every gated stage then landed in
     * the exploratory block, so a candidate driven cleanly through the
     * whole pipeline displayed as nine hand-driven tanteos -- the exact
     * confusion this split exists to remove, inverted.
     *
     * The fallback is the same reserved-name rule the server uses when
     * it has no recorded provenance, so the two agree by construction on
     * everything except a borrowed name, which only the server can see
     * anyway. */
    if (report.kind === "pipeline" || report.kind === "exploratory") {
      return report.kind === "pipeline";
    }
    /* `report.stage` is the FULL recorded name, unchanged by the
     * stage/variant split -- `stage_base` carries the split half. So
     * `in-sample-ec50` is still not in the reserved list and this answers
     * exploratory, exactly as it did before. Keeping `stage` whole here
     * is why this line needed no new clause. */
    return PIPELINE_STAGES.indexOf(report.stage) !== -1;
  }

  /* THE COST OF THE SEARCH, stated beside the search.
   *
   * A best-of-N is a MAXIMUM OVER N DRAWS and rises with N alone, so a
   * profit factor of 2,91 chosen from 66 variants is half a fact. The
   * median says what the neighbourhood looks like: on this operator's
   * 66-run sweep it was 1,03, with 37 of 66 above 1 -- i.e. half the
   * search sitting in the noise, which the maximum alone hides
   * completely.
   *
   * The optimization surface page already reports exactly this pair for
   * a driven grid. This brings the same reading to a sweep driven by
   * hand, which is where it is easiest to fool yourself.
   *
   * `null` when nothing in the block carries a profit factor -- there is
   * no search to cost. */
  function searchCost(reports) {
    var factors = [];
    reports.forEach(function (report) {
      var value = report.profit_factor;
      if (value !== null && value !== undefined && isFinite(value)) factors.push(value);
    });
    if (!factors.length) return null;
    factors.sort(function (a, b) { return a - b; });
    var middle = Math.floor(factors.length / 2);
    return {
      count: reports.length,
      measured: factors.length,
      best: factors[factors.length - 1],
      median: factors.length % 2
        ? factors[middle]
        : (factors[middle - 1] + factors[middle]) / 2,
      above: factors.filter(function (v) { return v > 1; }).length
    };
  }

  /* One titled block of rows. Returns whether it drew metric columns, so
   * the caller can decide the legend the same way it always did.
   *
   * Empty blocks are SKIPPED rather than drawn with a "0 corridas" note:
   * a candidate driven straight through the pipeline has no exploratory
   * runs at all, and an empty heading there is noise. */
  function renderBlock(section, reports, titleKey, cost) {
    if (!reports.length) return false;

    var head = F.html("div", "blockhead", section);
    F.html("h3", null, head).textContent = F.label(titleKey);
    var sub = F.html("p", "note tight", head);
    if (cost) {
      sub.textContent = F.label("index_search_cost")
        .replace("{n}", String(cost.count))
        .replace("{best}", F.nf(cost.best, 2))
        .replace("{median}", F.nf(cost.median, 2))
        .replace("{above}", String(cost.above))
        .replace("{measured}", String(cost.measured));
    } else {
      sub.textContent = F.label(titleKey + "_note");
    }

    var withMetrics = reports.some(hasMetrics);
    var withSearchCost = reports.some(hasIndexedSearchCost);

    /* THE VARIANT COLUMN EARNS ITS PLACE PER BLOCK. A pipeline block has
     * one report per stage and nothing varied, so the column would be a
     * run of dashes; an exploratory block is almost entirely variations
     * and the column is the only thing telling its rows apart. Drawn
     * when any row in THIS block carries one, exactly as the metric
     * columns already decide. */
    var withVariant = reports.some(function (r) { return Boolean(r.variant); });

    var columns = [
      { label: F.label("index_col_stage"), left: true }
    ];
    if (withVariant) {
      /* NO `title`. `F.table` turns one into the `.abbr` treatment --
       * dotted underline, help cursor -- and this page pins the rule
       * that only an ABBREVIATION earns that: a tooltip on every head
       * trains the reader to ignore all of them. "Variante" is a word. */
      columns.push({ label: F.label("index_col_variant"), left: true });
    }
    columns.push({ label: F.label("index_col_generated"), left: true });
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
    if (withSearchCost) {
      columns.push({ label: F.label("index_col_search_cost"), left: true });
    }
    columns.push({ label: F.label("index_col_size") });

    var scroll = F.html("div", "scroll", section);
    var table = F.html("table", "data-table", scroll);
    F.table(
      table,
      columns,
      reports.map(function (report) {
        var cells = [
          { text: report.stage_base || report.stage || F.DASH, className: "l" }
        ];
        if (withVariant) {
          cells.push({ text: report.variant || F.DASH, className: "l" });
        }
        cells.push({ text: report.generated_at || F.DASH, className: "l" });
        if (withMetrics) {
          METRIC_COLUMNS.forEach(function (column) {
            cells.push({
              text: F.nf(report[column.field], column.digits),
              className: metricClass(column, report[column.field])
            });
          });
        }
        if (withSearchCost) {
          cells.push({ text: indexedSearchCostText(report), className: "l index-search-cost" });
        }
        cells.push({
          text: F.nf(report.size_bytes / 1024, 0) + " " + F.label("index_size_unit"),
          className: "num"
        });
        /* `l` so the link lines up under its own heading. Without it the
         * cell inherited the numeric right alignment while the `Abrir`
         * head stayed left, and the two sat at opposite ends of the
         * column. */
        // The stage anchor is attached after the shared table renders.
        return { cells: cells };
      })
    );

    /* The visible definition list (see `applyDefinitions`) is the accessible
     * description of every abbreviated head; `title` stays for hover. The same
     * heads are the sortable ones, and only they. */
    METRIC_COLUMNS.forEach(function (column) {
      var head = Array.prototype.filter.call(table.querySelectorAll("thead th"), function (th) {
        return th.textContent === F.label("index_col_" + column.copy);
      })[0];
      if (!head) return;
      head.setAttribute("aria-describedby", "metric-def-" + column.copy);
      makeSortable(head, column);
    });

    /* `F.table` renders text cells; the stage cell needs a real anchor,
     * so it is filled here rather than teaching the shared table helper
     * about links it has no other use for. The stage cell stays before the
     * horizontally scrolling detail columns. */
    var rows = table.querySelectorAll("tbody tr");
    reports.forEach(function (report, rowIndex) {
      var cell = rows[rowIndex].firstElementChild;
      cell.textContent = "";
      var anchor = F.html("a", null, cell);
      anchor.href = report.url;
      anchor.textContent = report.stage_base || report.stage || F.DASH;
      anchor.setAttribute("target", "_blank");
      anchor.setAttribute("rel", "noopener");
      /* THE PROVENANCE, ON THE ROW. The block heading says it once per
       * block; a row copied, filtered or screenshotted out of its block
       * loses that, so each carries its own chip. The text is the block
       * label, and the tone class never encodes a verdict. */
      var kind = isPipeline(report) ? "pipeline" : "exploratory";
      cell.appendChild(document.createTextNode(" "));
      var chip = F.html("span", "tag prov-" + kind, cell);
      chip.textContent = F.label("index_block_" + kind);
      /* The default position, and the STORED metric values, ride on the row so
       * a sort reads numbers and never the formatted text beside them. */
      rows[rowIndex].setAttribute("data-sort-origin", String(rowIndex));
      Array.prototype.forEach.call(table.querySelectorAll("thead th[data-sort-field]"), function (th) {
        var value = report[th.getAttribute("data-sort-field")];
        if (typeof value === "number" && isFinite(value)) {
          rows[rowIndex].children[th.cellIndex].setAttribute("data-sort-value", String(value));
        }
      });
    });
    table.setAttribute("data-sort-block", reports[0].slug + "|" + titleKey);
    renderReportHistory(section, table, reports);
    applySort(table);
    return withMetrics;
  }

  /* Keep every report and its sorting data in the same table. Only visibility
   * changes: the newest timestamp per stage is the overview, never the best
   * metric. Equal timestamps retain the listing's existing order. */
  function renderReportHistory(section, table, reports) {
    var latest = Object.create(null);
    reports.forEach(function (report, index) {
      var stage = stageOf(report) || report.name || report.url;
      var previous = latest[stage];
      if (previous === undefined ||
          (report.generated_at || "") > (reports[previous].generated_at || "")) {
        latest[stage] = index;
      }
    });
    var rows = table.querySelectorAll("tbody tr");
    var older = [];
    var prefix = "report-history-" + encodeURIComponent(table.getAttribute("data-sort-block"));
    reports.forEach(function (report, index) {
      var stage = stageOf(report) || report.name || report.url;
      if (latest[stage] === index) return;
      rows[index].id = prefix + "-" + index;
      rows[index].hidden = true;
      older.push(rows[index]);
    });
    if (!older.length) return;
    var toggle = F.html("button", "report-history-toggle", section);
    toggle.type = "button";
    toggle.setAttribute("aria-expanded", "false");
    toggle.setAttribute("aria-controls", older.map(function (row) { return row.id; }).join(" "));
    toggle.textContent = "Ver historial (" + older.length + ")";
    toggle.addEventListener("click", function () {
      var expanded = toggle.getAttribute("aria-expanded") !== "true";
      toggle.setAttribute("aria-expanded", String(expanded));
      toggle.textContent = (expanded ? "Ocultar historial (" : "Ver historial (") + older.length + ")";
      older.forEach(function (row) { row.hidden = !expanded; });
    });
  }

  /* SORTING A BLOCK'S METRIC COLUMNS, in place.
   *
   * The header text becomes a button (the text, `title` and
   * `aria-describedby` stay on the `th`), and `aria-sort` sits on the `th`.
   * The cycle is ascending, descending, then the default order the rows
   * arrived in. Ordering is by the stored number carried in
   * `data-sort-value`; a row without a finite value carries none and goes
   * last in BOTH directions, never read as zero. Ties keep their default
   * relative order in both directions, so a sort is stable and reversible. */
  function makeSortable(head, column) {
    var label = head.textContent;
    head.textContent = "";
    var button = F.html("button", "sort-button", head);
    button.type = "button";
    button.textContent = label;
    /* The description is reachable from the control that takes focus. The
     * `title` is the fallback: a browser drops `aria-describedby` while its
     * target sits in a collapsed `<details>`, and an expansion on hover is
     * what the head already offered. */
    button.setAttribute("aria-describedby", head.getAttribute("aria-describedby"));
    button.setAttribute("title", head.getAttribute("title"));
    head.setAttribute("aria-sort", "none");
    head.setAttribute("data-sort-field", column.field);
  }

  function onSortClick(event) {
    var button = event.target.closest ? event.target.closest("button.sort-button") : null;
    var head = button && button.closest("th");
    var table = head && head.closest("table[data-sort-block]");
    if (!table) return;
    var key = table.getAttribute("data-sort-block");
    var field = head.getAttribute("data-sort-field");
    var current = sortState[key];
    var direction = current && current.field === field ? current.direction : "none";
    direction = direction === "none" ? "ascending" : direction === "ascending" ? "descending" : "none";
    if (direction === "none") delete sortState[key];
    else sortState[key] = { field: field, direction: direction };
    applySort(table);
  }

  /* Make the rows and every header agree with `sortState`. A state naming a
   * column this block no longer draws is dropped, so a header never keeps
   * claiming an order that is not applied. */
  function applySort(table) {
    var key = table.getAttribute("data-sort-block");
    var state = sortState[key];
    var heads = Array.prototype.slice.call(table.querySelectorAll("thead th[data-sort-field]"));
    var active = state && heads.filter(function (th) {
      return th.getAttribute("data-sort-field") === state.field;
    })[0];
    if (state && !active) {
      delete sortState[key];
      state = null;
    }
    heads.forEach(function (th) {
      th.setAttribute("aria-sort", th === active ? state.direction : "none");
    });
    var body = table.tBodies[0];
    var rows = Array.prototype.slice.call(body.rows);
    var origin = function (row) { return Number(row.getAttribute("data-sort-origin")); };
    var sign = state && state.direction === "descending" ? -1 : 1;
    var column = active ? active.cellIndex : -1;
    rows.sort(function (a, b) {
      if (column >= 0) {
        var left = a.children[column].getAttribute("data-sort-value");
        var right = b.children[column].getAttribute("data-sort-value");
        if (left === null || right === null) {
          if (left !== right) return left === null ? 1 : -1;
        } else if (Number(left) !== Number(right)) {
          return (Number(left) < Number(right) ? -1 : 1) * sign;
        }
      }
      return origin(a) - origin(b);
    });
    rows.forEach(function (row) { body.appendChild(row); });
  }

  /* T4.2. THE MONTE CARLO DISTRIBUTION IN PLACE, under the block that lists
   * its run, read from the `monte_carlo` row key the shared leaf validated
   * (`recorded` or `malformed`). An older Monte Carlo row carries no key
   * and reads "not recorded": nothing here computes a value. Every string
   * goes through `textContent`, never markup. The table is wrapped in the
   * same horizontally scrolling container as the listing above. */

  function mcCell(value, unit) {
    if (value === null || value === undefined) return F.label("mc_dist_unavailable");
    var text = F.nf(value, MC_DIGITS[unit]);
    return unit.indexOf("percent") === 0 ? text + " %" : text;
  }

  // A percentage of the calculation capital names a legacy row's capital a reference.
  function mcHead(metric, currency, reference) {
    var key = "mc_dist_m_" + metric.name;
    var label = F.label(reference && metric.unit === "percent_of_initial_capital"
      ? key + "_reference" : key);
    if (metric.unit.indexOf("account_currency") === 0) {
      label += " (" + (currency || F.label("mc_dist_currency_unknown")) + ")";
    }
    return label;
  }

  function mcCoverage(metric) {
    var text = metric.defined + " / " + metric.evaluated;
    var reasons = Object.keys(metric.unavailable_reasons || {});
    if (reasons.length) {
      text += " (" + reasons.map(function (reason) {
        return metric.unavailable_reasons[reason] + " " + F.label("mc_dist_reason_" + reason);
      }).join(", ") + ")";
    }
    return text;
  }

  /* I5. A labelled record as a key/value table in the shared idiom: the key is
   * the row head, a plain number or percentage is right-aligned, an absent
   * value reads as null, and anything else (a hash, a JSON string, a range)
   * stays left-aligned. The cells wrap at the character, so a 64-character
   * identity never widens the page (S31). */
  function mcPairs(node, pairs, name) {
    var table = F.html("table", "data-table mc-facts", node);
    table.setAttribute("aria-label", name);
    var body = F.html("tbody", null, table);
    var unavailable = F.label("mc_dist_unavailable");
    pairs.forEach(function (pair) {
      var row = F.html("tr", null, body);
      var head = F.html("th", "l", row);
      head.setAttribute("scope", "row");
      head.textContent = pair[0];
      var cell = F.html("td", pair[1] === unavailable ? "num cell-null"
        : (MC_PLAIN_NUMBER.test(pair[1]) ? "num" : "l"), row);
      cell.textContent = pair[1];
    });
  }

  /* I5. One ladder per stored metric, in the shape of the final-results one: the
   * levels are dots on the row's own axis, the original sequence is a rotated
   * square and the worst observed value an end bar. Position is only a drawing
   * transform of the persisted values (the row's own min..max, rounded to two
   * decimals); every printed number is the one the table prints. A level with
   * no value has no dot and is listed as unavailable, never placed at zero. The
   * shared `RTBCharts.percentileLadder` draws ONE series into a host id with a
   * single observed marker and no end marker, so it does not fit and this one
   * stays page-local. */
  function isNumber(value) {
    return typeof value === "number" && isFinite(value);
  }

  function ladderAnchor(x) {
    return x < 80 ? "start" : (x > 280 ? "end" : "middle");
  }

  function ladderLegend(node) {
    var legend = F.html("p", "note ladder-legend", node);
    [["ladder-key-level", "mc_dist_level"], ["ladder-key-original", "mc_dist_row_original"],
      ["ladder-key-worst", "mc_dist_row_worst"]].forEach(function (entry, index) {
      if (index) legend.appendChild(document.createTextNode(" \u00b7 "));
      F.html("i", "ladder-key " + entry[0], legend).setAttribute("aria-hidden", "true");
      legend.appendChild(document.createTextNode(F.label(entry[1])));
    });
    F.html("p", "note ladder-note", node).textContent = F.label("index_mc_ladder_note");
  }

  function renderLadder(node, metric, levels, head) {
    var text = function (value) { return mcCell(value, metric.unit); };
    var figure = F.html("figure", "mc-ladder", node);
    figure.setAttribute("data-metric", metric.name);
    var caption = F.html("figcaption", null, figure);
    F.html("strong", null, caption).textContent = head;
    F.html("span", null, caption).textContent =
      F.label("mc_dist_row_coverage") + ": " + mcCoverage(metric);
    var drawn = [];
    var missing = [];
    levels.forEach(function (level, index) {
      (isNumber(metric.quantiles[index]) ? drawn : missing).push(index);
    });
    var values = drawn.map(function (index) { return metric.quantiles[index]; })
      .concat([metric.original, metric.worst_observed]).filter(isNumber);
    if (!values.length) {
      F.html("p", "unavailable note", figure).textContent = F.label("mc_dist_unavailable");
      return;
    }
    var low = Math.min.apply(null, values);
    var high = Math.max.apply(null, values);
    var x = function (value) {
      var share = high === low ? 0.5 : (value - low) / (high - low);
      return Number((LADDER_LEFT + share * (LADDER_RIGHT - LADDER_LEFT)).toFixed(2));
    };
    var levelText = function (index) {
      return F.label("mc_dist_level") + " " + levels[index] + " %: " + text(metric.quantiles[index]);
    };
    var plot = F.svg("svg", {
      "class": "ladder-plot", viewBox: "0 0 360 " + LADDER_HEIGHT, role: "img",
      "data-measure": /drawdown/.test(metric.name) ? "drawdown" : "balance",
      "aria-label": head + ": " + F.label("mc_dist_row_original") + ": " + text(metric.original) +
        "; " + levels.map(function (_level, index) { return levelText(index); }).join("; ") +
        "; " + F.label("mc_dist_row_worst") + ": " + text(metric.worst_observed)
    }, figure);
    F.svg("line", { "class": "ladder-range", x1: x(low), x2: x(high), y1: LADDER_TRACK, y2: LADDER_TRACK }, plot);
    drawn.forEach(function (index) {
      F.svg("circle", { "data-level": levels[index], cx: x(metric.quantiles[index]), cy: LADDER_TRACK, r: 3.5 }, plot);
    });
    [[metric.original, "original", "ladder-original", "mc_dist_row_original", 12],
      [metric.worst_observed, "worst_observed", "ladder-worst", "mc_dist_row_worst", LADDER_TRACK + 28]]
      .forEach(function (mark) {
        if (!isNumber(mark[0])) return;
        var at = x(mark[0]);
        var shape = mark[1] === "original"
          ? F.svg("rect", { x: at - 4, y: LADDER_TRACK - 4, width: 8, height: 8,
            transform: "rotate(45 " + at + " " + LADDER_TRACK + ")" }, plot)
          : F.svg("rect", { x: at - 1.5, y: LADDER_TRACK - 9, width: 3, height: 18 }, plot);
        shape.setAttribute("class", mark[2]);
        shape.setAttribute("data-marker", mark[1]);
        shape.setAttribute("data-x", at);
        F.svg("text", { "class": "ladder-label", x: at, y: mark[4], "text-anchor": ladderAnchor(at) }, plot)
          .textContent = F.label(mark[3]);
      });
    // The ends of the persisted range and every unavailable level, as printed text.
    var shown = {};
    [0, levels.length - 1].concat(missing).forEach(function (index) { shown[index] = true; });
    var readout = [F.label("mc_dist_row_original") + ": " + text(metric.original)]
      .concat(Object.keys(shown).map(Number).sort(function (a, b) { return a - b; }).map(levelText))
      .concat([F.label("mc_dist_row_worst") + ": " + text(metric.worst_observed)]);
    F.html("p", "ladder-readout", figure).textContent = readout.join(" \u00b7 ");
  }

  function renderMonteCarloDistribution(section, report) {
    var details = F.html("details", "mc-distribution", section);
    details.setAttribute("data-report", report.name);
    var heading = F.label("mc_dist_title") + " · " + (report.generated_at || report.name);
    F.html("summary", null, details).textContent = heading;
    var recorded = report.monte_carlo;
    if (!recorded) {
      F.html("p", "note", details).textContent = F.label("mc_dist_not_recorded");
      return;
    }
    if (recorded.status !== "recorded") {
      var alert = F.html("p", "note", details);
      alert.setAttribute("role", "alert");
      alert.textContent = F.label("mc_dist_malformed");
      return;
    }
    details.open = true;
    var distribution = recorded.distribution;
    // T8: only a declared policy guarantees the evidenced opening capital; a legacy
    // row (no frozen policy) names the amount it used as a reference.
    var reference = !recorded.risk_policy;
    var basisKey = reference ? "mc_dist_basis_note_reference" : "mc_dist_basis_note";
    var capitalKey = reference ? "mc_dist_capital_reference" : "mc_dist_capital";
    ["mc_dist_note", basisKey, "mc_dist_original_note"].forEach(function (key) {
      F.html("p", "note", details).textContent = F.label(key);
    });
    var columns = [{ label: F.label("mc_dist_level"), left: true }].concat(
      distribution.metrics.map(function (metric) {
        return { label: mcHead(metric, recorded.currency, reference) };
      })
    );
    var rows = [[F.label("mc_dist_row_original"), function (m) { return mcCell(m.original, m.unit); }]];
    distribution.levels.forEach(function (level, index) {
      rows.push([level + " %", function (m) { return mcCell(m.quantiles[index], m.unit); }]);
    });
    rows.push([F.label("mc_dist_row_worst"), function (m) { return mcCell(m.worst_observed, m.unit); }]);
    rows.push([F.label("mc_dist_row_coverage"), mcCoverage]);
    // The region is named like its summary plus the report identity (candidate and file),
    // so two runs generated in the same second still differ, and is reachable by keyboard,
    // so a table wider than the panel scrolls there and can be scrolled without a mouse.
    var scroll = F.html("div", "scroll", details);
    scroll.setAttribute("tabindex", "0");
    scroll.setAttribute("role", "region");
    var parts = [F.label("mc_dist_title"), report.generated_at, report.slug, report.name]
      .filter(function (part, index, all) { return part && all.indexOf(part) === index; });
    scroll.setAttribute("aria-label", parts.join(" · "));
    var table = F.html("table", "data-table mc-distribution-table", scroll);
    var unavailable = F.label("mc_dist_unavailable");
    F.table(table, columns, rows.map(function (row) {
      return {
        cells: [{ text: row[0], className: "l" }].concat(
          distribution.metrics.map(function (metric) {
            var text = row[1](metric);
            return { text: text, className: text === unavailable ? "num cell-null" : "num" };
          })
        )
      };
    }));
    if (distribution.metrics.length) {
      var ladders = F.html("div", "mc-ladders", details);
      ladderLegend(ladders);
      distribution.metrics.forEach(function (metric) {
        renderLadder(ladders, metric, distribution.levels, mcHead(metric, recorded.currency, reference));
      });
    }
    F.html("h4", null, details).textContent = F.label("mc_dist_context");
    mcPairs(details, [
      [F.label("mc_dist_simulations"), String(recorded.n_simulations)],
      [F.label(capitalKey),
        F.nf(distribution.capital.amount, 2) + " " +
        (recorded.currency || F.label("mc_dist_currency_unknown"))],
      [F.label("mc_dist_ruin"), F.nf(100 * recorded.risk_of_ruin, 2) + " %"],
      [F.label("mc_dist_prob_negative"), F.nf(100 * recorded.prob_end_negative, 2) + " %"]
    ], F.label("mc_dist_context"));
    F.html("h4", null, details).textContent = F.label("mc_dist_policy");
    var policy = recorded.risk_policy;
    if (!policy) {
      F.html("p", "note", details).textContent = F.label("mc_dist_policy_none");
    } else {
      mcPairs(details, MC_POLICY_FIELDS.map(function (name) {
        var value = policy[name];
        var text = name === "ruin_enabled"
          ? F.label(value === true ? "mc_dist_yes" : "mc_dist_no")
          : (value === null || value === undefined
            ? F.label("mc_dist_unavailable")
            : F.nf(value, name === "drawdown_percentile" ? 0 : 2));
        return [F.label("mc_dist_policy_" + name), text];
      }), F.label("mc_dist_policy"));
    }
    F.html("h4", null, details).textContent = F.label("mc_dist_cost");
    var cost = recorded.cost_stress;
    var declaration = cost && cost.declaration;
    if (!declaration) {
      F.html("p", "note", details).textContent = F.label("mc_dist_cost_none");
    } else {
      mcPairs(details, mcCostRows(cost), F.label("mc_dist_cost"));
      if (Array.isArray(cost.limitations) && cost.limitations.length) {
        F.html("h4", null, details).textContent = F.label("mc_cost_limitations");
        var limits = F.html("ul", null, details);
        cost.limitations.forEach(function (code) {
          F.html("li", null, limits).textContent = mcKnown("mc_cost_lim_" + code, String(code));
        });
      }
    }
  }

  /* T4.4. The retained cost record as LABELLED evidence, in the same order and
   * wording as the Monte Carlo page (`copy_es.MONTE_CARLO_COST_COPY`). Values
   * are shown as stored, never recomputed or defaulted; any field or code this
   * page has no label for is still shown, named as unlabelled, so nothing the
   * record holds is hidden. */
  function mcKnown(key, fallback) {
    var text = F.label(key);
    return text.charAt(0) === "?" ? fallback : text;
  }

  function mcNumber(value) {
    return typeof value === "number" && isFinite(value)
      ? value.toLocaleString("es-ES", { maximumFractionDigits: 10 })
      : (value === null || value === undefined ? F.label("mc_dist_unavailable") : String(value));
  }

  /* FX5. A converted (v2) record's conversion as compact labelled rows, read
   * from the retained metadata only: currencies, each route leg with its side,
   * the recorded quote policy, the evidence digest and the converted-trade
   * count. The per-trade quotes stay in the stored record, not in this list;
   * any other stored field is still shown as unlabelled. */
  function mcConversionRows(record) {
    if (!Object.prototype.hasOwnProperty.call(record, "conversion")) return [];
    var conversion = record.conversion;
    var unlabelled = F.label("mc_cost_unlabelled");
    var own = function (object, key) { return Object.prototype.hasOwnProperty.call(object, key); };
    var plain = function (value) { return value !== null && typeof value === "object" && !Array.isArray(value); };
    var legKeys = ["currency_base", "currency_profit", "side", "symbol"];
    var policy = plain(conversion) ? conversion.policy : undefined;
    var summarizable = plain(conversion) && Array.isArray(conversion.route) && conversion.route.length > 0 &&
      conversion.route.every(function (leg) {
        return plain(leg) && Object.keys(leg).sort().join() === legKeys.join() &&
          legKeys.every(function (key) { return typeof leg[key] === "string"; });
      }) && plain(policy) && typeof policy.quote === "string" &&
      typeof policy.forward_fill === "string" && typeof policy.max_quote_age_seconds === "number" &&
      typeof conversion.evidence_sha256 === "string" && Number.isInteger(conversion.converted_trades) &&
      Array.isArray(conversion.trades);
    if (!summarizable) return [[unlabelled + " · conversion", JSON.stringify(conversion)]];
    var known = ["evidence_sha256", "policy", "route", "trades", "converted_trades"];
    var implied = { version: 1,
      pay_profit_currency: "ask_for_profit_base_leg_and_one_over_bid_for_inverse_leg" };
    var instrument = record.instrument || {};
    var template = mcKnown("mc_cost_conv_quote_" + policy.quote, "");
    var quote = template ? template.replace("{seconds}", String(policy.max_quote_age_seconds))
      : policy.quote;
    var rows = [
      [F.label("mc_cost_conv_currencies"),
        String(instrument.currency_profit) + " → " + String(instrument.account_currency)],
      [F.label("mc_cost_conv_route"), conversion.route.map(function (leg) {
        return leg.symbol + " (" + leg.currency_base + "/" + leg.currency_profit + ", " +
          mcKnown("mc_cost_conv_side_" + leg.side, leg.side) + ")";
      }).join(" × ")],
      [F.label("mc_cost_conv_policy"), quote + "; " +
        mcKnown("mc_cost_conv_fill_" + policy.forward_fill, policy.forward_fill)],
      [F.label("mc_cost_conv_evidence"), conversion.evidence_sha256],
      [F.label("mc_cost_conv_trades"), mcNumber(conversion.converted_trades)]
    ];
    var used = ["quote", "forward_fill"].concat(template ? ["max_quote_age_seconds"] : []);
    Object.keys(policy).sort().forEach(function (key) {
      if (used.indexOf(key) >= 0 || (own(implied, key) && implied[key] === policy[key])) return;
      rows.push([unlabelled + " · conversion.policy." + key, JSON.stringify(policy[key])]);
    });
    Object.keys(conversion).sort().forEach(function (key) {
      if (known.indexOf(key) >= 0) return;
      var raw = conversion[key];
      rows.push([unlabelled + " · conversion." + key,
        typeof raw === "string" ? raw : JSON.stringify(raw)]);
    });
    return rows;
  }

  function mcCostRows(record) {
    var sections = {
      declaration: record.declaration || {},
      coverage: record.coverage || {},
      instrument: record.instrument || {}
    };
    var used = { declaration: {}, coverage: {}, instrument: {} };
    var rows = [];
    function has(section, key) {
      return Object.prototype.hasOwnProperty.call(sections[section], key);
    }
    function value(section, key) {
      used[section][key] = true;
      return sections[section][key];
    }
    function add(labelKey, section, keys, text) {
      if (!keys.some(function (key) { return has(section, key); })) return;
      var values = keys.map(function (key) { return value(section, key); });
      rows.push([F.label(labelKey), text(values)]);
    }
    var d = "declaration";
    var currency = sections.declaration.account_currency || sections.instrument.account_currency ||
      F.label("mc_dist_currency_unknown");
    add("mc_cost_source", d, ["source"], function (v) { return String(v[0]); });
    add("mc_cost_observed", d, ["observed_at_utc"], function (v) { return String(v[0]); });
    add("mc_cost_valid", d, ["valid_from", "valid_to"], function (v) {
      return mcNumber(v[0]) + " .. " + mcNumber(v[1]);
    });
    add("mc_cost_currency", d, ["account_currency"], function (v) { return String(v[0]); });
    add("mc_cost_spread", d, ["spread_extra_points_min", "spread_extra_points_max"], function (v) {
      return mcNumber(v[0]) + " – " + mcNumber(v[1]) + " " + F.label("mc_cost_unit_points");
    });
    add("mc_cost_swap", d, ["swap_extra_per_lot_night_min", "swap_extra_per_lot_night_max"],
      function (v) {
        return mcNumber(v[0]) + " – " + mcNumber(v[1]) + " " +
          F.label("mc_cost_unit_swap").replace("{currency}", currency);
      });
    add("mc_cost_cutoff", d, ["rollover_cutoff"], function (v) { return String(v[0]); });
    add("mc_cost_clock", d, ["clock_basis"], function (v) { return String(v[0]); });
    add("mc_cost_multipliers", d, ["cutoff_weekday_multipliers"], function (v) {
      var days = F.label("mc_cost_weekdays").split(",");
      var weights = v[0];
      if (!Array.isArray(weights) || weights.length !== days.length) {
        return Array.isArray(weights) ? weights.join(" / ") : String(weights);
      }
      return weights.map(function (weight, index) {
        return days[index] + " ×" + mcNumber(weight);
      }).join(" · ");
    });
    add("mc_cost_version", d, ["version"], function (v) { return mcNumber(v[0]); });
    add("mc_cost_trades", "coverage", ["covered_trades", "trades"], function (v) {
      return mcNumber(v[0]) + " / " + mcNumber(v[1]);
    });
    [["mc_cost_charged", "charged_trades"], ["mc_cost_nights", "total_charge_nights"],
      ["mc_cost_lot_nights", "total_lot_charge_nights"]].forEach(function (pair) {
      add(pair[0], "coverage", [pair[1]], function (v) { return mcNumber(v[0]); });
    });
    [["mc_cost_calc_mode", "trade_calc_mode"], ["mc_cost_profit_currency", "currency_profit"],
      ["mc_cost_profile", "profile_sha256"], ["mc_cost_profile_currency", "account_currency"],
      ["mc_cost_symbol", "symbol"], ["mc_cost_symbol_suffix", "symbol_suffix"],
      ["mc_cost_point", "point"], ["mc_cost_contract_size", "contract_size"],
      ["mc_cost_clock_reference", "clock_reference"]].forEach(function (pair) {
      add(pair[0], "instrument", [pair[1]], function (v) { return mcNumber(v[0]); });
    });
    rows = rows.concat(mcConversionRows(record));
    if (record.model !== undefined) rows.push([F.label("mc_cost_model"), String(record.model)]);
    ["declaration", "coverage", "instrument"].forEach(function (section) {
      Object.keys(sections[section]).sort().forEach(function (key) {
        if (used[section][key]) return;
        var raw = sections[section][key];
        rows.push([F.label("mc_cost_unlabelled") + " · " +
          (section === "declaration" ? key : section + "." + key),
          Array.isArray(raw) ? raw.join(" / ") : (typeof raw === "object" && raw !== null
            ? JSON.stringify(raw) : mcNumber(raw))]);
      });
    });
    Object.keys(record).sort().forEach(function (key) {
      if (["model", "declaration", "coverage", "instrument", "limitations", "conversion"]
        .indexOf(key) >= 0) {
        return;
      }
      rows.push([F.label("mc_cost_unlabelled") + " · " + key, JSON.stringify(record[key])]);
    });
    return rows;
  }

  function renderMonteCarloDistributions(section, reports) {
    reports.forEach(function (report) {
      if ((report.stage_base || report.stage) === "monte-carlo") {
        renderMonteCarloDistribution(section, report);
      }
    });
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
    applyDefinitions(legend, anyMetrics);
  }

  /* THE COLUMN KEY, VISIBLE. Built from the same `METRIC_COLUMNS` and copy
   * keys as the heads, so a head and its definition cannot drift; the
   * heads point at these `dd` ids through `aria-describedby`. Hidden under
   * the same rule as the legend. */
  function applyDefinitions(legend, anyMetrics) {
    var box = document.getElementById("metric-definitions");
    if (!box) {
      box = document.createElement("details");
      box.id = "metric-definitions";
      /* DECIDED ONCE, WHEN FIRST DRAWN, by viewport width: open from 768 px,
       * closed below it, where the open panel pushes the table off the first
       * screen. Measured in Chromium: while a `<details>` is closed its
       * content is not in the accessibility tree and the heads'
       * `aria-describedby` stops resolving, so a closed panel leans on the
       * `title` of each head and sort button, which carries the same text.
       * This element is reused by every re-render, so neither a later media
       * change nor a re-render overrides the reader's own toggle. A browser
       * without `matchMedia` gets the open panel. */
      box.open = !window.matchMedia || window.matchMedia("(min-width: 768px)").matches;
      legend.parentNode.insertBefore(box, legend.nextSibling);
    }
    box.textContent = "";
    box.hidden = !anyMetrics;
    if (!anyMetrics) return;
    F.html("summary", null, box).textContent = F.label("index_defs_title");
    var list = F.html("dl", null, box);
    METRIC_COLUMNS.forEach(function (column) {
      F.html("dt", null, list).textContent = F.label("index_col_" + column.copy);
      var meaning = F.html("dd", null, list);
      meaning.id = "metric-def-" + column.copy;
      meaning.textContent = F.label("index_col_" + column.copy + "_full");
    });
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

  /* Search-cost confidence is a PAIRED claim. A deflated value without
   * its undeflated baseline, positive trial count, and explicit
   * approximation flag is not rendered. Trial count remains useful on
   * its own and is kept separate from the profit-factor sweep summary. */
  function hasIndexedSearchCost(report) {
    var cost = report.search_cost;
    return Boolean(cost) && (
      Number.isInteger(cost.trial_count) || hasConfidencePair(cost)
    );
  }

  function hasConfidencePair(cost) {
    return Boolean(cost) &&
      Number.isInteger(cost.trial_count) && cost.trial_count > 0 &&
      typeof cost.undeflated_confidence === "number" &&
      isFinite(cost.undeflated_confidence) &&
      typeof cost.deflated_confidence === "number" &&
      isFinite(cost.deflated_confidence) &&
      cost.approximate === true;
  }

  function indexedSearchCostText(report) {
    var cost = report.search_cost;
    if (!cost) return F.DASH;
    var parts = [];
    if (Number.isInteger(cost.trial_count)) {
      parts.push(F.label("index_search_trials").replace("{n}", String(cost.trial_count)));
    }
    if (hasConfidencePair(cost)) {
      parts.push(
        F.label("index_search_confidence_pair")
          .replace("{undeflated}", F.nf(cost.undeflated_confidence * 100, 1))
          .replace("{deflated}", F.nf(cost.deflated_confidence * 100, 1))
      );
      parts.push(F.label("index_search_approximation"));
    }
    return parts.length ? parts.join(" ") : F.DASH;
  }
})();
