/* Formatting and DOM helpers shared by every report page.
 *
 * No module system: this file is inlined into a self-contained HTML
 * document, so it publishes one global, `RTBFormat`, and every page reads
 * from it.
 *
 * NULL IS NOT ZERO, and this file is where that contract becomes visible.
 * The Python side reports a value it could not measure as `null` rather
 * than substituting `0` (see `rtb.reporting.models`), and every formatter
 * here renders `null`/`undefined` as an em dash. A formatter that printed
 * `0,00` for an unmeasurable ratio would erase the whole distinction at
 * the last step. */

// oxlint-disable-next-line no-unused-vars -- exported into the generated HTML global scope
var RTBFormat = (function () {
  "use strict";

  var LOCALE = "es-AR";
  var DASH = "—";
  var SVG_NS = "http://www.w3.org/2000/svg";

  /* NO USER-VISIBLE STRING IS WRITTEN IN THIS FILE.
   *
   * Every label the page shows arrives in the embedded payload, from the
   * single module-level copy dictionary on the Python side
   * (`rtb.reporting.copy_es`). That is what makes the pages localisable
   * later without touching a line of rendering logic -- a translator
   * edits one Python dict, not five JavaScript files.
   *
   * `L` starts empty and is filled by `applyCopy()` before anything
   * renders. A missing key surfaces as a visible `?key` rather than as
   * `undefined`, so a copy dictionary that has drifted from the renderer
   * is obvious on sight instead of printing the word "undefined" into a
   * report an operator is reading. */
  var L = {};

  function applyCopy(copy) {
    L = copy || {};
  }

  function label(key) {
    return Object.prototype.hasOwnProperty.call(L, key) ? L[key] : "?" + key;
  }

  /* A number with `digits` decimals, or an em dash when it is not
   * measurable. NaN and Infinity are treated as unmeasurable too: they
   * can only arrive from a defect, and printing "NaN" in a metric tile
   * reads as a rendering glitch rather than as the data problem it is. */
  function nf(value, digits) {
    if (value === null || value === undefined) return DASH;
    var number = Number(value);
    if (!isFinite(number)) return DASH;
    var places = digits === undefined ? 2 : digits;
    return number.toLocaleString(LOCALE, {
      minimumFractionDigits: places,
      maximumFractionDigits: places
    });
  }

  /* Signed: a leading `+` on positives so a column of results reads as
   * directional at a glance. Zero carries no sign. */
  function sgn(value, digits) {
    if (value === null || value === undefined) return DASH;
    var number = Number(value);
    if (!isFinite(number)) return DASH;
    return (number > 0 ? "+" : "") + nf(number, digits);
  }

  function pct(value, digits) {
    if (value === null || value === undefined) return DASH;
    var number = Number(value);
    if (!isFinite(number)) return DASH;
    return nf(number, digits === undefined ? 1 : digits) + " %";
  }

  function intOr(value) {
    if (value === null || value === undefined) return DASH;
    return String(value);
  }

  /* Milliseconds for an ISO-ish stamp. The space-for-T replacement makes
   * `2018-03-19 00:00:00` parse in every engine; Safari rejects the space
   * form outright and would yield NaN, which silently collapses a whole
   * time axis to a single point. */
  function time(stamp) {
    if (!stamp) return NaN;
    return new Date(String(stamp).replace(" ", "T")).getTime();
  }

  /* Rendered from LOCAL calendar parts, because `time()` parses a naive
   * stamp as local. Going through `toISOString()` instead re-reads the
   * same instant in UTC, so a naive midnight rendered one calendar day
   * early for every viewer at a positive UTC offset -- the tester's
   * timestamps are naive, so this was a silent off-by-one-day on every
   * tooltip rather than a rounding curiosity. */
  function isoDate(stamp) {
    var ms = typeof stamp === "number" ? stamp : time(stamp);
    if (!isFinite(ms)) return DASH;
    var d = new Date(ms);
    var month = d.getMonth() + 1;
    var day = d.getDate();
    return d.getFullYear() +
      "-" + (month < 10 ? "0" + month : month) +
      "-" + (day < 10 ? "0" + day : day);
  }

  /* An SVG element with attributes, optionally appended. */
  function svg(tag, attributes, parent) {
    var node = document.createElementNS(SVG_NS, tag);
    for (var key in attributes) {
      if (Object.prototype.hasOwnProperty.call(attributes, key)) {
        node.setAttribute(key, attributes[key]);
      }
    }
    if (parent) parent.appendChild(node);
    return node;
  }

  /* An HTML element with an optional class, optionally appended. */
  function html(tag, className, parent) {
    var node = document.createElement(tag);
    if (className) node.className = className;
    if (parent) parent.appendChild(node);
    return node;
  }

  /* Fill a table from a header spec and a row builder.
   *
   * `columns` entries are `{label, left, title}`; `left` marks a text
   * column so it aligns left while every numeric column stays
   * right-aligned and tabular. Mixing the two by hand at each call site is
   * how a report ends up with one column of digits that does not line up.
   *
   * `title` is the head's own expansion, shown on hover and read out by a
   * screen reader. It exists because an abbreviated head is only
   * cryptic UNTIL you can ask it what it means, and asking has to work
   * with no server and no network -- which a native tooltip does and a
   * scripted popover would not. It is attached to the head it explains,
   * so nothing has to map a list of phrases back onto a row of columns. */
  function table(node, columns, rows) {
    node.textContent = "";
    var thead = html("thead", null, node);
    var headRow = html("tr", null, thead);
    columns.forEach(function (column) {
      var cell = html("th", column.left ? "l" : null, headRow);
      cell.textContent = column.label;
      if (column.title) {
        /* `title` is the part assistive technology and a hover both
         * read. The class is PURELY PRESENTATIONAL -- it draws the
         * dotted underline and the help cursor that make the tooltip
         * discoverable, and carries no semantics of its own. An earlier
         * comment here claimed it marked the head as an abbreviation for
         * assistive technology, which a CSS class cannot do. */
        cell.setAttribute("title", column.title);
        cell.classList.add("abbr");
      }
    });
    var tbody = html("tbody", null, node);
    rows.forEach(function (row) {
      var tr = html("tr", row.className || null, tbody);
      row.cells.forEach(function (cell) {
        var td = html("td", cell.className || null, tr);
        td.textContent = cell.text;
      });
      if (row.tag) {
        var host = tr.children[row.tag.column];
        host.appendChild(document.createTextNode(" "));
        var tag = html("span", "tag " + row.tag.kind, host);
        tag.textContent = row.tag.text;
      }
    });
  }

  /* Render a list of `[key, value, sub, tone]` tuples into a KPI grid.
   *
   * `padTo` completes the final row with blank tiles. The grid draws its
   * 1px separators as a background showing through a `gap`, so a short
   * final row leaves that background exposed as a visible grey block --
   * it reads as a rendering fault rather than as empty space. A blank
   * `.kpi` carries the panel background and is invisible. Pad to 6: it
   * divides by the 3- and 2-column breakpoints too, so one value
   * completes the row at every width. */
  function kpis(node, entries, padTo) {
    node.textContent = "";
    entries.forEach(function (entry) {
      var card = html("div", "kpi", node);
      html("div", "k", card).textContent = entry[0];
      var value = html("div", "v" + (entry[3] ? " " + entry[3] : ""), card);
      value.textContent = entry[1];
      html("div", "s", card).textContent = entry[2] || "";
    });
    if (padTo && entries.length % padTo !== 0) {
      var missing = padTo - (entries.length % padTo);
      for (var i = 0; i < missing; i++) {
        html("div", "kpi", node).setAttribute("aria-hidden", "true");
      }
    }
  }

  function facts(node, entries) {
    node.textContent = "";
    entries.forEach(function (entry) {
      var fact = html("div", "fact", node);
      html("div", "k", fact).textContent = entry[0];
      html("div", "v", fact).textContent = entry[1];
      html("div", "s", fact).textContent = entry[2] || "";
    });
  }

  /* Sign-driven tone class, used for every value whose colour should
   * follow its direction. Zero is neutral on purpose: a scratch result is
   * neither a win nor a loss, and colouring it green would flatter it. */
  function tone(value) {
    if (value === null || value === undefined || !isFinite(Number(value))) return "";
    if (Number(value) > 0) return "pos";
    if (Number(value) < 0) return "neg";
    return "";
  }

  return {
    DASH: DASH,
    applyCopy: applyCopy,
    label: label,
    months: function () { return L.months_short || []; },
    nf: nf,
    sgn: sgn,
    pct: pct,
    intOr: intOr,
    time: time,
    isoDate: isoDate,
    svg: svg,
    html: html,
    table: table,
    kpis: kpis,
    facts: facts,
    tone: tone
  };
})();
