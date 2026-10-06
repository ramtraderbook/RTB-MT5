/* The chart kit every report page draws with. Publishes `RTBCharts`.
 *
 * Hand-written SVG rather than a charting library, for one reason that is
 * not preference: the generated page is self-contained and a strict CSP
 * blocks every external script, so a library would have to be vendored in
 * full into each file. These six primitives cover what the reports need
 * at a fraction of the weight.
 *
 * RULES ENCODED HERE, each because it has already gone wrong in this
 * project:
 *
 * - ONE axis. No chart in this kit accepts a second scale. A dual axis
 *   lets any two series be made to look correlated by choosing the
 *   ranges.
 * - Every bar's value lives in its OWN right-hand column, never at the
 *   bar's tip. At the tip it collides with the category label whenever
 *   the bar is short or points the other way.
 * - Empty categories are DRAWN, labelled as empty. Dropping them redraws
 *   the axis around the data and implies a continuous series.
 * - Thin marks, recessive grid, legend only with two or more series. */

// oxlint-disable-next-line no-unused-vars -- exported into the generated HTML global scope
var RTBCharts = (function () {
  "use strict";

  var F = RTBFormat;

  function tooltipFor(host) {
    var node = F.html("div", "tip", host);
    /* The tooltip is centred on the point and lifted above it by the stylesheet's
     * `translate(-50%, -115%)`, so at the edge of a horizontally scrolled chart its
     * box would extend past the VISIBLE host and lose its text. Only the computed
     * position is clamped, to the window the reader can see: the intersection of the
     * host rect, the scroller rect inside it and the viewport -- never the host's
     * width assumed unclipped. The transform itself is untouched, and a box wider
     * than that window is WRAPPED rather than shortened or elided. */
    var LIFT = 1.15;
    /* The window the reader can actually see, in HOST coordinates -- which is where
     * `left`/`top` are applied, because `.chart` is positioned and is therefore this
     * node's `offsetParent`.
     *
     * It is the CHART-HOST rect intersected with the scroller's own rect and with the
     * viewport: the scroller is the visible window of the scrolled SVG and need not
     * share the host's right edge (a scrollbar narrows it), and the host itself can
     * sit partly outside the viewport. `scrollLeft` is deliberately NOT read: the
     * coordinates handed to `show()` are cursor-aligned and ALREADY carry the SVG's
     * displacement (`pointer().dx`), so adding the scroll offset again would move the
     * box away from the point it names. Vertically the host can sit partly above the
     * viewport while the page is scrolled, so the lifted box is held at or below the
     * viewport's top edge in HOST coordinates. */
    function visibleBand() {
      var hostRect = host.getBoundingClientRect();
      var scroller = host.querySelector(".chart-scroll");
      var scrollerRect = scroller ? scroller.getBoundingClientRect() : hostRect;
      var viewportWidth = typeof window !== "undefined"
        ? window.innerWidth || window.document?.documentElement?.clientWidth || 0
        : 0;
      var viewportHeight = typeof window !== "undefined"
        ? window.innerHeight || window.document?.documentElement?.clientHeight || 0
        : 0;
      var right = viewportWidth > 0 ? Math.min(hostRect.right, scrollerRect.right, viewportWidth) : Math.min(hostRect.right, scrollerRect.right);
      var bottom = viewportHeight > 0 ? Math.min(hostRect.bottom, scrollerRect.bottom, viewportHeight) : Math.min(hostRect.bottom, scrollerRect.bottom);
      return {
        left: Math.max(hostRect.left, scrollerRect.left, 0) - hostRect.left,
        right: right - hostRect.left,
        top: Math.max(hostRect.top, scrollerRect.top, 0) - hostRect.top,
        bottom: bottom - hostRect.top
      };
    }
    function place(x, y) {
      /* This node is REUSED across shows, so it owns its wrapping constraints for
       * exactly one placement: the previous show may have pinned it to a narrower
       * band, and measuring this show's natural box under that stale constraint would
       * report the OLD band's width as if it were the text's own. Reset before
       * measuring. The TEXT is never reset -- `show()` has already written the whole
       * string, hard newlines included. */
      node.style.maxWidth = "";
      node.style.whiteSpace = "";
      node.style.overflowWrap = "";
      var band = visibleBand();
      var width = band.right - band.left;
      var height = band.bottom - band.top;
      /* Percentage translation uses the fractional rendered box; integer offsets
       * can round it down and leave a fraction of the tooltip outside the band.
       * Keep offsets only as the fallback when no rendered dimension is available. */
      var box = node.getBoundingClientRect();
      var boxWidth = box.width > 0 ? box.width : node.offsetWidth;
      var boxHeight = box.height > 0 ? box.height : node.offsetHeight;
      if (!(width > 0) || !(height > 0)) {
        /* No visible window to clamp against: jsdom's zero rects, or a chart the page
         * has not laid out (a hidden panel, a zero-width column). The requested anchor
         * is kept unchanged rather than clamped into a zero-area band, which would
         * report a fit nobody can see. */
        node.style.left = x + "px";
        node.style.top = y + "px";
        return;
      }
      if (boxWidth > width) {
        /* Wider than the window: WRAP rather than elide or leave clipped, so every
         * value and every word stays in the node. `pre-wrap` PRESERVES the hard
         * newlines the tooltip text is built from -- what the stylesheet's
         * `white-space: pre` already implies and `normal` would collapse into spaces.
         * `overflow-wrap: anywhere` is what lets the box actually shrink to
         * `max-width` when a line offers no break opportunity; without it one long
         * token (a path, a bare value) keeps the box wider than the window no matter
         * what `max-width` says. No inline `box-sizing` is written: base.css sets
         * border-box for every element, so `max-width` already bounds the border box
         * the padding sits inside. */
        node.style.maxWidth = width + "px";
        node.style.whiteSpace = "pre-wrap";
        node.style.overflowWrap = "anywhere";
        /* Measure what the browser ACTUALLY laid out. The wrapped box is narrower and
         * TALLER than the natural one, and the vertical bounds below are a function
         * of that height: keeping the pre-wrap height would lift the box straight out
         * of the window it was just clamped into. */
        box = node.getBoundingClientRect();
        boxWidth = box.width > 0 ? box.width : node.offsetWidth;
        boxHeight = box.height > 0 ? box.height : node.offsetHeight;
      }
      var lifted = boxHeight * LIFT;
      var half = boxWidth / 2;
      /* `translate(-50%, -115%)` puts the anchor at the box's CENTRE, so the
       * horizontal bounds are bounds on the anchor. A box that still exceeds the
       * window after the wrap attempt -- the residual: a declared minimum, or text
       * the browser will not break -- is centred on the window so it overflows evenly
       * on both sides, instead of being pinned to one edge. */
      var centre = half >= width / 2
        ? (band.left + band.right) / 2
        : Math.min(Math.max(x, band.left + half), band.right - half);
      node.style.left = centre + "px";
      /* `style.top` is the ANCHOR, not the box top: the stylesheet still lifts it by
       * LIFT, so the four bounds are expressed as bounds on the anchor. A box taller
       * than the visible window cannot satisfy both, and keeps the honest floor --
       * pinned to the window's TOP, overflowing downward where it is still
       * readable -- rather than being reported as fitting. */
      var minAnchor = band.top + lifted;
      var maxAnchor = Math.max(minAnchor, band.bottom - boxHeight + lifted);
      node.style.top = Math.min(Math.max(y, minAnchor), maxAnchor) + "px";
    }
    return {
      show: function (x, y, text) {
        node.textContent = text;
        place(x, y);
        node.classList.add("on");
      },
      hide: function () {
        node.classList.remove("on");
      }
    };
  }

  /* A drawing surface with a viewBox, margins and a tooltip.
   *
   * The SVG scales to its container, so pointer coordinates must be
   * converted back into viewBox units before they can be compared against
   * plotted positions -- `pointer()` below does that with the measured
   * width ratio. Skipping the conversion makes every tooltip land at the
   * wrong point on any screen whose width is not exactly `w`. */
  function frame(hostId, options) {
    options = options || {};
    var width = options.w || 760;
    var height = options.h || 300;
    var margin = options.m || { t: 14, r: 16, b: 30, l: 52 };
    var host = document.getElementById(hostId);
    if (!host) return null;
    var figure = host.closest("figure");
    var caption = figure && figure.querySelector("figcaption");
    var panel = host.closest(".panel");
    var heading = panel && panel.querySelector("h1, h2, h3");
    var captionName = caption && caption.textContent.trim();
    var headingName = heading && heading.textContent.trim();
    var name = [captionName, headingName, options.name, options.yLabel].filter(Boolean).join(" \u00b7 ");
    var svgAttrs = { viewBox: "0 0 " + width + " " + height, role: "img" };
    if (name) svgAttrs["aria-label"] = name;
        if (options.tableId) svgAttrs["aria-describedby"] = options.tableId;
    host.textContent = "";
    // The chart keeps its own readable width and is reachable by keyboard: without a
    // scrollable, focusable host the SVG is scaled down with the container and its
    // tick text shrinks with it. The wrapper is the scroll region; the SVG, its
    // viewBox and `pointer()`'s measured-rect maths below are unchanged, so the
    // tooltip still lands on the plotted point.
    var scroller = document.createElement("div");
    scroller.className = "chart-scroll";
    scroller.setAttribute("tabindex", "0");
    scroller.setAttribute("role", "group");
    if (name) scroller.setAttribute("aria-label", name);
    host.appendChild(scroller);
    var svg = F.svg("svg", svgAttrs, scroller);
    return {
      host: host,
      svg: svg,
          name: name,
      w: width,
      h: height,
      m: margin,
      iw: width - margin.l - margin.r,
      ih: height - margin.t - margin.b,
      tip: tooltipFor(host)
    };
  }

  /* Simple charts already have a bounded set of values. Their pointer
       * targets are deliberately not focusable -- a long report must not
       * become a tab stop per bar -- so one native disclosure supplies the
       * same values to keyboard and assistive-technology users. */
      function accessibleTable(frameRef, rows) {
        var PAGE_SIZE = 100;
        if (!frameRef.name) return;
        var details = F.html("details", "chart-data", frameRef.host);
        F.html("summary", null, details).textContent = frameRef.name;
        var table = F.html("table", null, details);
        F.html("caption", null, table).textContent = frameRef.name;
        var body = F.html("tbody", null, table);
        var controls = F.html("div", "chart-data-pages", details);
        var pager = F.html("input", null, controls);
        pager.type = "range";
        pager.min = "1";
        pager.step = "1";
        pager.setAttribute("aria-label", frameRef.name);
        var status = F.html("output", null, controls);
        status.setAttribute("aria-live", "polite");
        var page = 0;
        var pages = Math.max(1, Math.ceil(rows.length / PAGE_SIZE));
        function draw() {
          var start = page * PAGE_SIZE;
          body.textContent = "";
          rows.slice(start, start + PAGE_SIZE).forEach(function (row) {
            var tr = F.html("tr", null, body);
            var label = F.html("th", "l", tr);
            label.setAttribute("scope", "row");
            label.textContent = row.label;
            var value = F.html("td", null, tr);
            value.textContent = row.value;
            if (row.detail) F.html("div", null, value).textContent = row.detail;
          });
          pager.value = String(page + 1);
          pager.max = String(pages);
          var state = (page + 1) + " / " + pages;
          pager.setAttribute("aria-valuetext", state);
          status.textContent = state;
        }
        pager.addEventListener("input", function () {
          page = Number(pager.value) - 1;
          draw();
        });
        draw();
      }

      /* Pointer position in the SVG's own coordinate space, plus the SVG's
   * offset inside its host.
   *
   * MEASURED ON THE SVG, NOT THE HOST, and that distinction is a real
   * bug rather than pedantry: a theme is free to give `.chart` padding
   * or a border, and then the host is wider than the drawing. Deriving
   * the scale from the host made every tooltip and crosshair land a few
   * pixels off the point it named -- growing as the chart narrowed, and
   * only in the theme that padded. `x`/`y` are relative to the SVG so
   * the inverse mapping is exact; `dx`/`dy` carry the offset back,
   * because the tooltip is absolutely positioned against the HOST and
   * would otherwise inherit the same error in the other direction. */
  function pointRows(points, describe) {
    return points.map(function (point) {
      return {
        label: F.isoDate(point.t),
        value: describe ? describe(point) : F.isoDate(point.t) + "\n" + F.nf(point.v)
      };
    });
  }

  function pointer(frameRef, event) {
    var host = frameRef.host.getBoundingClientRect();
    var box = frameRef.svg.getBoundingClientRect();
    return {
      x: event.clientX - box.left,
      y: event.clientY - box.top,
      scale: (box.width || host.width) / frameRef.w,
      dx: box.left - host.left,
      dy: box.top - host.top
    };
  }

  function nearest(points, target) {
    var best = points[0];
    for (var i = 1; i < points.length; i++) {
      if (Math.abs(points[i].t - target) < Math.abs(best.t - target)) best = points[i];
    }
    return best;
  }

  /* ---------- horizontal diverging bars ---------- */

  /* `items` are `{k, v, sub, empty}`. The value column sits at `w - 8`,
   * right-aligned, outside the plot area entirely. */
  function barChart(hostId, items, options) {
    options = options || {};
    var width = options.w || 430;
    var height = options.h || 280;
    var labelWidth = options.labelW || 86;
    var format = options.fmt || function (v) { return F.sgn(v); };
    var emptyText = options.emptyText || F.label("chart_empty_bucket");
    var frameRef = frame(hostId, {
      w: width,
      h: height,
      m: { t: 12, r: 80, b: 22, l: labelWidth }
    });
    if (!frameRef || !items.length) return frameRef;

    var values = items.map(function (item) { return item.empty ? 0 : item.v; });
    var limit =
      Math.max(
        Math.abs(Math.min.apply(null, values.concat([0]))),
        Math.abs(Math.max.apply(null, values.concat([0])))
      ) * 1.12 || 1;
    var X = function (v) { return frameRef.m.l + ((v + limit) / (2 * limit)) * frameRef.iw; };
    var slot = frameRef.ih / items.length;
    var barHeight = Math.min(24, slot - 8);
    var group = F.svg("g", {}, frameRef.svg);

    F.svg("line", {
      x1: X(0),
      x2: X(0),
      y1: frameRef.m.t - 4,
      y2: frameRef.m.t + frameRef.ih,
      class: "zero",
      stroke: "var(--rule-strong)"
    }, group);

    items.forEach(function (item, index) {
      var cy = frameRef.m.t + slot * index + slot / 2;
      var label = F.svg("text", {
        x: frameRef.m.l - 10,
        y: cy + 4,
        class: "lbl",
        "text-anchor": "end"
      }, group);
      label.textContent = item.k;

      var valueCell = F.svg("text", {
        x: width - 8,
        y: cy + 4,
        class: "vcol",
        "text-anchor": "end"
      }, group);

      if (item.empty) {
        var marker = F.svg("text", { x: X(0) + 10, y: cy + 4, class: "tick" }, group);
        marker.textContent = emptyText;
        valueCell.textContent = F.DASH;
        return;
      }

      valueCell.textContent = format(item.v);
      var x0 = X(0);
      var x1 = X(item.v);
      F.svg("rect", {
        x: Math.min(x0, x1),
        y: cy - barHeight / 2,
        width: Math.max(Math.abs(x1 - x0), 2),
        height: barHeight,
        rx: 3,
        fill: item.v < 0 ? "var(--red)" : "var(--blue)"
      }, group);

      var hit = F.svg("rect", {
        x: frameRef.m.l,
        y: cy - slot / 2,
        width: frameRef.iw,
        height: slot,
        fill: "transparent"
      }, group);
      hit.style.cursor = "pointer";
      hit.addEventListener("pointermove", function (event) {
        var p = pointer(frameRef, event);
        frameRef.tip.show(
          p.x + p.dx,
          cy * p.scale + p.dy,
          item.k + "\n" + format(item.v) + (item.sub ? "\n" + item.sub : "")
        );
      });
      hit.addEventListener("pointerleave", function () { frameRef.tip.hide(); });
    });
    accessibleTable(frameRef, items.map(function (item) {
      return {
        label: item.k,
        value: item.empty ? F.DASH : format(item.v),
        detail: item.empty ? emptyText : item.sub
      };
    }));
    return frameRef;
  }

      /* ---------- time series with crosshair ---------- */

  /* `points` are `{t, v, extra}` in milliseconds. `bands` are optional
   * `{from, to, label}` shaded intervals. */
  function timeSeries(hostId, points, options) {
    options = options || {};
    var frameRef = frame(hostId, {
      w: options.w || 900,
      h: options.h || 330,
      m: options.m || { t: 16, r: 18, b: 34, l: 64 },
          yLabel: options.yLabel,
      name: options.name
    });
    if (!frameRef || !points.length) return frameRef;

    var t0 = options.t0 !== undefined ? options.t0 : points[0].t;
    var t1 = options.t1 !== undefined ? options.t1 : points[points.length - 1].t;
    if (!(t1 > t0)) { t1 = t0 + 1; }

    var values = points.map(function (p) { return p.v; });
    if (options.reference !== undefined && options.reference !== null) {
      values = values.concat([options.reference]);
    }
    var vmin = Math.min.apply(null, values);
    var vmax = Math.max.apply(null, values);
    var pad = (vmax - vmin) * 0.18 || Math.max(Math.abs(vmax) * 0.05, 1);
    var y0 = vmin - pad;
    var y1 = vmax + pad;

    var X = function (t) { return frameRef.m.l + ((t - t0) / (t1 - t0)) * frameRef.iw; };
    var Y = function (v) {
      return frameRef.m.t + (1 - (v - y0) / (y1 - y0)) * frameRef.ih;
    };
    var group = F.svg("g", {}, frameRef.svg);

    if (options.bands && options.bands.length) {
      var defs = F.svg("defs", {}, frameRef.svg);
      var pattern = F.svg("pattern", {
        id: hostId + "-hatch",
        width: 7,
        height: 7,
        patternUnits: "userSpaceOnUse",
        patternTransform: "rotate(45)"
      }, defs);
      F.svg("rect", {
        width: 7, height: 7, fill: "var(--rule-strong)", "fill-opacity": 0.16
      }, pattern);
      F.svg("line", {
        x1: 0, y1: 0, x2: 0, y2: 7,
        stroke: "var(--rule-strong)", "stroke-width": 2.2, "stroke-opacity": 0.55
      }, pattern);
      options.bands.forEach(function (band) {
        var a = X(band.from);
        var b = X(band.to);
        F.svg("rect", {
          x: Math.min(a, b),
          y: frameRef.m.t,
          width: Math.max(Math.abs(b - a), 2),
          height: frameRef.ih,
          fill: "url(#" + hostId + "-hatch)"
        }, group);
      });
    }

    var gridGroup = F.svg("g", { class: "grid" }, group);
    var step = (y1 - y0) / 4;
    for (var i = 0; i <= 4; i++) {
      var value = y0 + step * i;
      var yy = Y(value);
      F.svg("line", {
        x1: frameRef.m.l, x2: frameRef.m.l + frameRef.iw, y1: yy, y2: yy
      }, gridGroup);
      var tickLabel = F.svg("text", {
        x: frameRef.m.l - 9, y: yy + 3.5, class: "tick", "text-anchor": "end"
      }, group);
      tickLabel.textContent = F.nf(value, 0);
    }

    if (options.reference !== undefined && options.reference !== null) {
      F.svg("line", {
        x1: frameRef.m.l,
        x2: frameRef.m.l + frameRef.iw,
        y1: Y(options.reference),
        y2: Y(options.reference),
        class: "zero"
      }, group);
    }

    yearTicks(frameRef, group, t0, t1, X);

    var color = options.color || "var(--blue)";
    var path = points.map(function (p, index) {
      return (index ? "L" : "M") + X(p.t) + " " + Y(p.v);
    }).join(" ");
    F.svg("path", {
      d: path +
        " L" + X(points[points.length - 1].t) + " " + Y(y0) +
        " L" + X(points[0].t) + " " + Y(y0) + " Z",
      fill: color,
      "fill-opacity": 0.1
    }, group);
    F.svg("path", {
      d: path,
      fill: "none",
      stroke: color,
      "stroke-width": 2,
      "stroke-linejoin": "round",
      "stroke-linecap": "round"
    }, group);

    attachCrosshair(frameRef, group, points, X, Y, color, options.describe, t0, t1);
    accessibleTable(frameRef, pointRows(points, options.describe));
    return frameRef;
  }

  /* Under-water area: everything at or below zero. Shares `timeSeries`'
   * geometry but pins the top of the scale at zero, because a drawdown
   * chart whose axis floats would make a shallow decline look deep. */
  function underwater(hostId, points, options) {
    options = options || {};
    var frameRef = frame(hostId, {
      w: options.w || 900,
      h: options.h || 190,
      m: { t: 14, r: 18, b: 32, l: 64 },
      name: options.name
    });
    if (!frameRef || !points.length) return frameRef;

    var t0 = options.t0 !== undefined ? options.t0 : points[0].t;
    var t1 = options.t1 !== undefined ? options.t1 : points[points.length - 1].t;
    if (!(t1 > t0)) { t1 = t0 + 1; }
    var deepest = Math.min.apply(null, points.map(function (p) { return p.v; }).concat([0]));
    if (deepest === 0) deepest = -1;

    var X = function (t) { return frameRef.m.l + ((t - t0) / (t1 - t0)) * frameRef.iw; };
    var Y = function (v) { return frameRef.m.t + (v / deepest) * frameRef.ih; };
    var group = F.svg("g", {}, frameRef.svg);
    var gridGroup = F.svg("g", { class: "grid" }, group);

    for (var i = 0; i <= 3; i++) {
      var value = (deepest / 3) * i;
      var yy = Y(value);
      F.svg("line", {
        x1: frameRef.m.l, x2: frameRef.m.l + frameRef.iw, y1: yy, y2: yy
      }, gridGroup);
      var label = F.svg("text", {
        x: frameRef.m.l - 9, y: yy + 3.5, class: "tick", "text-anchor": "end"
      }, group);
      label.textContent = i === 0 ? "0" : F.nf(value, 0);
    }
    yearTicks(frameRef, group, t0, t1, X);

    var path = points.map(function (p, index) {
      return (index ? "L" : "M") + X(p.t) + " " + Y(p.v);
    }).join(" ");
    F.svg("path", {
      d: path +
        " L" + X(points[points.length - 1].t) + " " + Y(0) +
        " L" + X(points[0].t) + " " + Y(0) + " Z",
      fill: "var(--red)",
      "fill-opacity": 0.16
    }, group);
    F.svg("path", {
      d: path, fill: "none", stroke: "var(--red)", "stroke-width": 2, "stroke-linejoin": "round"
    }, group);
    F.svg("line", {
      x1: frameRef.m.l, x2: frameRef.m.l + frameRef.iw, y1: Y(0), y2: Y(0),
      stroke: "var(--rule-strong)"
    }, group);

    attachCrosshair(frameRef, group, points, X, Y, "var(--red)", options.describe, t0, t1);
    accessibleTable(frameRef, pointRows(points, options.describe));
    return frameRef;
  }

  function yearTicks(frameRef, group, t0, t1, X) {
    var startYear = new Date(t0).getUTCFullYear();
    var endYear = new Date(t1).getUTCFullYear();
    /* At most eleven labels: past that they overlap and the axis becomes
     * unreadable. The stride is chosen so the first and last year always
     * appear. */
    var stride = Math.max(1, Math.ceil((endYear - startYear + 1) / 11));
    for (var year = startYear; year <= endYear; year += stride) {
      var t = Date.UTC(year, 0, 1);
      if (t < t0 || t > t1) continue;
      var x = X(t);
      F.svg("line", {
        x1: x, x2: x,
        y1: frameRef.m.t + frameRef.ih, y2: frameRef.m.t + frameRef.ih + 4,
        stroke: "var(--rule-strong)"
      }, group);
      var label = F.svg("text", {
        x: x, y: frameRef.m.t + frameRef.ih + 17, class: "tick", "text-anchor": "middle"
      }, group);
      label.textContent = String(year);
    }
    F.svg("line", {
      x1: frameRef.m.l, x2: frameRef.m.l + frameRef.iw,
      y1: frameRef.m.t + frameRef.ih, y2: frameRef.m.t + frameRef.ih,
      stroke: "var(--rule-strong)"
    }, group);
  }

  /* `t0`/`t1` are the PLOTTED domain, and they must be the same bounds
   * X() maps against. Inverting the pointer position against the
   * points' own extremes instead put the highlighted point away from the
   * cursor by exactly the gap between the declared window's edge and the
   * first/last trade -- which on a strategy that waited months to enter
   * is most of the chart. */
  function attachCrosshair(frameRef, group, points, X, Y, color, describe, t0, t1) {
    var cross = F.svg("line", {
      y1: frameRef.m.t, y2: frameRef.m.t + frameRef.ih,
      stroke: "var(--ink-3)", "stroke-width": 1, opacity: 0
    }, group);
    var marker = F.svg("circle", {
      r: 5, fill: color, stroke: "var(--panel)", "stroke-width": 2, opacity: 0
    }, group);
    var hit = F.svg("rect", {
      x: frameRef.m.l, y: frameRef.m.t,
      width: frameRef.iw, height: frameRef.ih, fill: "transparent"
    }, group);
    hit.style.cursor = "crosshair";
    hit.addEventListener("pointermove", function (event) {
      var p = pointer(frameRef, event);
      var domainX = (p.x / p.scale - frameRef.m.l) / frameRef.iw;
      var low = t0 === undefined ? points[0].t : t0;
      var high = t1 === undefined ? points[points.length - 1].t : t1;
      var target = low + domainX * (high - low);
      var best = nearest(points, target);
      cross.setAttribute("x1", X(best.t));
      cross.setAttribute("x2", X(best.t));
      cross.setAttribute("opacity", 1);
      marker.setAttribute("cx", X(best.t));
      marker.setAttribute("cy", Y(best.v));
      marker.setAttribute("opacity", 1);
      frameRef.tip.show(
        X(best.t) * p.scale + p.dx,
        Y(best.v) * p.scale + p.dy,
        describe ? describe(best) : F.isoDate(best.t) + "\n" + F.nf(best.v)
      );
    });
    hit.addEventListener("pointerleave", function () {
      cross.setAttribute("opacity", 0);
      marker.setAttribute("opacity", 0);
      frameRef.tip.hide();
    });
  }

  /* ---------- histogram ---------- */

  function histogram(hostId, bins, options) {
    options = options || {};
    var frameRef = frame(hostId, {
      w: options.w || 430,
      h: options.h || 262,
      m: { t: 14, r: 14, b: 44, l: 34 }
    });
    if (!frameRef || !bins.length) return frameRef;

    var peak = Math.max.apply(null, bins.map(function (bin) { return bin.n; })) || 1;
    var binWidth = frameRef.iw / bins.length;
    var group = F.svg("g", {}, frameRef.svg);
    var gridGroup = F.svg("g", { class: "grid" }, group);

    for (var i = 0; i <= 3; i++) {
      var yy = frameRef.m.t + frameRef.ih - (frameRef.ih / 3) * i;
      F.svg("line", {
        x1: frameRef.m.l, x2: frameRef.m.l + frameRef.iw, y1: yy, y2: yy
      }, gridGroup);
      var label = F.svg("text", {
        x: frameRef.m.l - 8, y: yy + 3.5, class: "tick", "text-anchor": "end"
      }, group);
      label.textContent = String(Math.round((peak / 3) * i));
    }

    bins.forEach(function (bin, index) {
      var barHeight = (bin.n / peak) * frameRef.ih;
      var x = frameRef.m.l + binWidth * index + 1.5;
      if (bin.n) {
        F.svg("rect", {
          x: x,
          y: frameRef.m.t + frameRef.ih - barHeight,
          width: Math.max(binWidth - 3, 1),
          height: barHeight,
          rx: 3,
          fill: bin.hi <= 0 ? "var(--red)" : "var(--blue)"
        }, group);
      }
      var hit = F.svg("rect", {
        x: frameRef.m.l + binWidth * index, y: frameRef.m.t,
        width: binWidth, height: frameRef.ih, fill: "transparent"
      }, group);
      hit.style.cursor = "pointer";
      hit.addEventListener("pointermove", function (event) {
        var p = pointer(frameRef, event);
        frameRef.tip.show(
          p.x + p.dx,
          (frameRef.m.t + frameRef.ih - barHeight) * p.scale + p.dy,
          F.nf(bin.lo) + " " + F.label("range_join") + " " + F.nf(bin.hi) + "\n" +
            bin.n + " " + F.label(bin.n === 1 ? "trade_one" : "trade_many")
        );
      });
      hit.addEventListener("pointerleave", function () { frameRef.tip.hide(); });
    });

    F.svg("line", {
      x1: frameRef.m.l, x2: frameRef.m.l + frameRef.iw,
      y1: frameRef.m.t + frameRef.ih, y2: frameRef.m.t + frameRef.ih,
      stroke: "var(--rule-strong)"
    }, group);

    accessibleTable(frameRef, bins.map(function (bin) {
          return {
            label: F.nf(bin.lo) + " " + F.label("range_join") + " " + F.nf(bin.hi),
            value: bin.n + " " + F.label(bin.n === 1 ? "trade_one" : "trade_many")
          };
        }));

        /* The MIDPOINT VALUE of the axis, not the literal 0. The scale runs
     * from bins[0].lo to the last bin's hi, and its centre is only zero
     * when the range happens to be symmetric -- which a P&L distribution
     * essentially never is. On the reference data (losses to -155, wins
     * to +40) the centre is about -57 and was labelled "0", so every
     * asymmetric histogram carried a mislabelled axis. */
    var axisLow = bins[0].lo;
    var axisHigh = bins[bins.length - 1].hi;
    [
      [0, axisLow, "start"],
      [bins.length / 2, (axisLow + axisHigh) / 2, "middle"],
      [bins.length, axisHigh, "end"]
    ].forEach(function (entry) {
      var label = F.svg("text", {
        x: frameRef.m.l + binWidth * entry[0],
        y: frameRef.m.t + frameRef.ih + 16,
        class: "tick",
        "text-anchor": entry[2]
      }, group);
      label.textContent = F.nf(entry[1], 0);
    });

    if (options.caption) {
      var caption = F.svg("text", {
        x: frameRef.m.l + frameRef.iw / 2,
        y: frameRef.m.t + frameRef.ih + 34,
        class: "tick",
        "text-anchor": "middle"
      }, group);
      caption.textContent = options.caption;
    }
    return frameRef;
  }

  /* ---------- year x month matrix ---------- */

  function matrix(hostId, years, cellByKey, options) {
    options = options || {};
    var frameRef = frame(hostId, {
      w: options.w || 760,
      h: options.h || Math.max(120, 34 + years.length * 26),
      m: { t: 22, r: 14, b: 16, l: 52 },
          name: options.name,
          tableId: options.tableId
    });
    if (!frameRef || !years.length) return frameRef;
        frameRef.matrixYears = years;
        frameRef.matrixCells = cellByKey;
        addMatrixDisclosure(frameRef, years, cellByKey);
        frameRef.matrixDisclosure = true;

    var group = F.svg("g", {}, frameRef.svg);
    var cellWidth = frameRef.iw / 12;
    var cellHeight = frameRef.ih / years.length;
    var magnitudes = Object.keys(cellByKey).map(function (key) {
      return Math.abs(cellByKey[key].net);
    });
    var limit = magnitudes.length ? Math.max.apply(null, magnitudes) : 1;
    if (!limit) limit = 1;

    F.months().forEach(function (name, index) {
      var label = F.svg("text", {
        x: frameRef.m.l + cellWidth * index + cellWidth / 2,
        y: frameRef.m.t - 8,
        class: "tick",
        "text-anchor": "middle"
      }, group);
      label.textContent = name;
    });

    years.forEach(function (year, row) {
      var yearLabel = F.svg("text", {
        x: frameRef.m.l - 10,
        y: frameRef.m.t + cellHeight * row + cellHeight / 2 + 3.5,
        class: "lbl",
        "text-anchor": "end"
      }, group);
      yearLabel.textContent = String(year);

      for (var month = 1; month <= 12; month++) {
        var key = year + "-" + (month < 10 ? "0" + month : String(month));
        var cell = cellByKey[key];
        var x = frameRef.m.l + cellWidth * (month - 1) + 1;
        var y = frameRef.m.t + cellHeight * row + 1;
        var w = cellWidth - 2;
        var h = cellHeight - 2;
        if (!cell) {
          F.svg("rect", {
            x: x, y: y, width: w, height: h, rx: 2,
            fill: "none", stroke: "var(--rule)", "stroke-width": 1
          }, group);
          continue;
        }
        var intensity = Math.min(1, Math.abs(cell.net) / limit);
        F.svg("rect", {
          x: x, y: y, width: w, height: h, rx: 2,
          fill: cell.net < 0 ? "var(--red)" : "var(--blue)",
          "fill-opacity": (0.18 + 0.82 * intensity).toFixed(3)
        }, group);
        attachCellTip(frameRef, group, x, y, w, h, cell, month, year);
      }
    });
    return frameRef;
  }

  function addMatrixDisclosure(frameRef, years, cellByKey) {
        accessibleTable(frameRef, years.reduce(function (rows, year) {
          for (var month = 1; month <= 12; month++) {
            var key = year + "-" + (month < 10 ? "0" + month : String(month));
            var cell = cellByKey[key];
            rows.push({
              label: F.months()[month - 1] + " " + year,
              value: cell
                ? F.sgn(cell.net) + "\n" + cell.n + " " + F.label("trade_abbrev") + " · " + cell.wins + " " + F.label("won_abbrev")
                : F.label("chart_empty_bucket")
            });
          }
          return rows;
        }, []));

      }

      function attachCellTip(frameRef, group, x, y, w, h, cell, month, year) {
    var hit = F.svg("rect", {
      x: x, y: y, width: w, height: h, fill: "transparent"
    }, group);
    hit.style.cursor = "pointer";
    hit.addEventListener("pointermove", function (event) {
      var p = pointer(frameRef, event);
      frameRef.tip.show(
        p.x + p.dx,
        y * p.scale + p.dy,
        F.months()[month - 1] + " " + year + "\n" + F.sgn(cell.net) + "\n" +
          cell.n + " " + F.label("trade_abbrev") + " · " +
          cell.wins + " " + F.label("won_abbrev")
      );
    });
    hit.addEventListener("pointerleave", function () { frameRef.tip.hide(); });
  }

  /* ---------- grid-point scatter ---------- */

      /* Placeholders keep the module's chart-local disclosure builders inert
       * until their owning primitive invokes them. */
      var frameRef = { name: null };
      var points = [];

  /* One dot per measured point of a structure of backtests, ordered along
   * the x axis by index. Used for optimization grids, walk-forward folds
   * and sensitivity steps alike: the question is the same in all three --
   * is the selected point a peak its neighbours support, or a spike. */
  function pointScatter(hostId, points, options) {
    options = options || {};
    var frameRef = frame(hostId, {
      w: options.w || 900,
      h: options.h || 300,
      m: { t: 16, r: 18, b: 42, l: 64 },
          name: options.name || options.caption,
          tableId: options.tableId
    });
    if (!frameRef || !points.length) return frameRef;

    var values = points.map(function (p) { return p.v; });
    var vmin = Math.min.apply(null, values.concat([0]));
    var vmax = Math.max.apply(null, values.concat([0]));
    var pad = (vmax - vmin) * 0.12 || 1;
    var y0 = vmin - pad;
    var y1 = vmax + pad;
    var slot = frameRef.iw / points.length;

    var X = function (index) { return frameRef.m.l + slot * index + slot / 2; };
    var Y = function (v) { return frameRef.m.t + (1 - (v - y0) / (y1 - y0)) * frameRef.ih; };
    var group = F.svg("g", {}, frameRef.svg);
    var gridGroup = F.svg("g", { class: "grid" }, group);

    for (var i = 0; i <= 4; i++) {
      var value = y0 + ((y1 - y0) / 4) * i;
      var yy = Y(value);
      F.svg("line", {
        x1: frameRef.m.l, x2: frameRef.m.l + frameRef.iw, y1: yy, y2: yy
      }, gridGroup);
      var label = F.svg("text", {
        x: frameRef.m.l - 9, y: yy + 3.5, class: "tick", "text-anchor": "end"
      }, group);
      label.textContent = F.nf(value, 0);
    }
    F.svg("line", {
      x1: frameRef.m.l, x2: frameRef.m.l + frameRef.iw, y1: Y(0), y2: Y(0), class: "zero"
    }, group);

    points.forEach(function (point, index) {
          if (!options.tableId && !frameRef.scatterDisclosure) {
            frameRef.scatterDisclosure = true;
            accessibleTable(frameRef, points.map(function (entry) {
              return { label: entry.label, value: entry.detail || F.sgn(entry.v) };
            }));
          }
      var cx = X(index);
      var cy = Y(point.v);
      F.svg("line", {
        x1: cx, x2: cx, y1: Y(0), y2: cy,
        stroke: point.v < 0 ? "var(--red)" : "var(--blue)",
        "stroke-width": 1, "stroke-opacity": 0.4
      }, group);
      F.svg("circle", {
        cx: cx,
        cy: cy,
        r: point.selected ? 6 : 3.5,
        fill: point.selected ? "var(--good)" : point.v < 0 ? "var(--red)" : "var(--blue)",
        stroke: point.selected ? "var(--panel)" : "none",
        "stroke-width": point.selected ? 2 : 0
      }, group);

      var hit = F.svg("rect", {
        x: frameRef.m.l + slot * index, y: frameRef.m.t,
        width: slot, height: frameRef.ih, fill: "transparent"
      }, group);
      hit.style.cursor = "pointer";
      hit.addEventListener("pointermove", function (event) {
        var p = pointer(frameRef, event);
        frameRef.tip.show(p.x + p.dx, cy * p.scale + p.dy, point.label + "\n" + (point.detail || F.sgn(point.v)));
      });
      hit.addEventListener("pointerleave", function () { frameRef.tip.hide(); });
    });

    F.svg("line", {
      x1: frameRef.m.l, x2: frameRef.m.l + frameRef.iw,
      y1: frameRef.m.t + frameRef.ih, y2: frameRef.m.t + frameRef.ih,
      stroke: "var(--rule-strong)"
    }, group);
    if (options.caption) {
      var caption = F.svg("text", {
        x: frameRef.m.l + frameRef.iw / 2,
        y: frameRef.m.t + frameRef.ih + 30,
        class: "tick",
        "text-anchor": "middle"
      }, group);
      caption.textContent = options.caption;
    }
    return frameRef;
  }

  accessibleTable(frameRef, points.map(function (point) {
          return { label: point.label, value: point.detail || F.sgn(point.v) };
        }));

      /* ---------- two series on ONE scale ---------- */

  /* `series` are `{label, color, points:[{t, v}]}`. Every series shares
   * one value axis and one time axis, and that is the whole point: this
   * is the primitive the comparison page overlays two balance curves
   * with, and the comparison is only honest if neither curve gets its own
   * scale. The kit's standing "ONE axis" rule is not relaxed here -- it is
   * the reason this function exists instead of a dual-axis chart.
   *
   * The legend lives in the page's own `.legend` block rather than inside
   * the SVG, so it wraps with the layout at narrow widths. */
  function multiSeries(hostId, series, options) {
    options = options || {};
    var frameRef = frame(hostId, {
      w: options.w || 900,
      h: options.h || 340,
      m: options.m || { t: 16, r: 18, b: 34, l: 68 },
          yLabel: options.yLabel,
      name: options.name
    });
    var drawable = (series || []).filter(function (s) { return s.points && s.points.length; });
    if (!frameRef || !drawable.length) return frameRef;

    var allT = [];
    var allV = [];
    drawable.forEach(function (s) {
      s.points.forEach(function (p) { allT.push(p.t); allV.push(p.v); });
    });
    var t0 = options.t0 !== undefined ? options.t0 : Math.min.apply(null, allT);
    var t1 = options.t1 !== undefined ? options.t1 : Math.max.apply(null, allT);
    if (!(t1 > t0)) { t1 = t0 + 1; }

    var vmin = Math.min.apply(null, allV);
    var vmax = Math.max.apply(null, allV);
    var pad = (vmax - vmin) * 0.14 || Math.max(Math.abs(vmax) * 0.05, 1);
    var y0 = vmin - pad;
    var y1 = vmax + pad;

    var X = function (t) { return frameRef.m.l + ((t - t0) / (t1 - t0)) * frameRef.iw; };
    var Y = function (v) { return frameRef.m.t + (1 - (v - y0) / (y1 - y0)) * frameRef.ih; };
    var group = F.svg("g", {}, frameRef.svg);
    var gridGroup = F.svg("g", { class: "grid" }, group);

    for (var i = 0; i <= 4; i++) {
      var value = y0 + ((y1 - y0) / 4) * i;
      var yy = Y(value);
      F.svg("line", {
        x1: frameRef.m.l, x2: frameRef.m.l + frameRef.iw, y1: yy, y2: yy
      }, gridGroup);
      var tickLabel = F.svg("text", {
        x: frameRef.m.l - 9, y: yy + 3.5, class: "tick", "text-anchor": "end"
      }, group);
      tickLabel.textContent = F.nf(value, 0);
    }

    if (options.reference !== undefined && options.reference !== null) {
      F.svg("line", {
        x1: frameRef.m.l, x2: frameRef.m.l + frameRef.iw,
        y1: Y(options.reference), y2: Y(options.reference), class: "zero"
      }, group);
    }

    yearTicks(frameRef, group, t0, t1, X);

    drawable.forEach(function (s) {
      var path = s.points.map(function (p, index) {
        return (index ? "L" : "M") + X(p.t) + " " + Y(p.v);
      }).join(" ");
      F.svg("path", {
        d: path,
        fill: "none",
        stroke: s.color,
        "stroke-width": 2,
        "stroke-dasharray": s.dashed ? "5 4" : "none",
        "stroke-linejoin": "round",
        "stroke-linecap": "round"
      }, group);
    });

    /* ONE crosshair for BOTH series, reporting each one's own nearest
     * point at the pointer's instant. Two independent crosshairs would
     * let the reader compare two different moments, which is the one
     * mistake an overlay is supposed to make impossible. */
    var cross = F.svg("line", {
      y1: frameRef.m.t, y2: frameRef.m.t + frameRef.ih,
      stroke: "var(--ink-3)", "stroke-width": 1, opacity: 0
    }, group);
    var markers = drawable.map(function (s) {
      return F.svg("circle", {
        r: 4.5, fill: s.color, stroke: "var(--panel)", "stroke-width": 2, opacity: 0
      }, group);
    });
    var hit = F.svg("rect", {
      x: frameRef.m.l, y: frameRef.m.t,
      width: frameRef.iw, height: frameRef.ih, fill: "transparent"
    }, group);
    hit.style.cursor = "crosshair";
    hit.addEventListener("pointermove", function (event) {
      var p = pointer(frameRef, event);
      var domainX = (p.x / p.scale - frameRef.m.l) / frameRef.iw;
      var target = t0 + domainX * (t1 - t0);
      var lines = [F.isoDate(target)];
      var anchorY = frameRef.m.t;
      drawable.forEach(function (s, index) {
        var best = nearest(s.points, target);
        markers[index].setAttribute("cx", X(best.t));
        markers[index].setAttribute("cy", Y(best.v));
        markers[index].setAttribute("opacity", 1);
        lines.push(s.label + ": " + F.nf(best.v));
        if (!index) anchorY = Y(best.v);
      });
      cross.setAttribute("x1", X(target));
      cross.setAttribute("x2", X(target));
      cross.setAttribute("opacity", 1);
      frameRef.tip.show(X(target) * p.scale + p.dx, anchorY * p.scale + p.dy, lines.join("\n"));
    });
    hit.addEventListener("pointerleave", function () {
      cross.setAttribute("opacity", 0);
      markers.forEach(function (marker) { marker.setAttribute("opacity", 0); });
      frameRef.tip.hide();
    });
    accessibleTable(frameRef, drawable.reduce(function (rows, series) {
      return rows.concat(series.points.map(function (point) {
        return { label: series.label + " · " + F.isoDate(point.t), value: F.nf(point.v) };
      }));
    }, []));
    return frameRef;
  }

  /* ---------- parameter surface ---------- */

      var spec = { cells: [] };
      var rows = [];
      var cols = [];

  /* One cell per measured grid point, laid out on its own axes.
   *
   * `spec` is `{rowLabels, colLabels, rowAxis, colAxis, cells}` where each
   * cell is `{row, col, value, label, detail, selected, measured,
   * discarded}` and `row`/`col` are INDICES into the label arrays.
   *
   * TWO INDEPENDENT ENCODINGS, because there are two independent facts:
   *
   * - the FILL carries the measured value -- red or blue by sign,
   *   opacity by magnitude, the same encoding the monthly matrix already
   *   uses, so a reader who has seen one page has learned this one;
   * - a HATCH OVERLAY plus a dashed outline carries EXCLUSION. The
   *   objective set that point aside for lack of evidence, which is a
   *   fact about the scoring rather than about the result.
   *
   * A cell with no point at all gets an empty outline: a hole in the
   * grid, not a zero. */
  function surfaceMatrix(hostId, spec, options) {
    options = options || {};
    var rows = spec.rowLabels && spec.rowLabels.length ? spec.rowLabels : [""];
    var cols = spec.colLabels || [];
    var cellW = options.cellW || 88;
    var cellH = options.cellH || 46;
    var labelW = options.labelW || (spec.rowAxis ? 84 : 12);
    var frameRef = frame(hostId, {
      w: labelW + cols.length * cellW + 16,
      h: 34 + rows.length * cellH + 20,
      m: { t: 30, r: 16, b: 20, l: labelW },
          name: options.name,
          tableId: options.tableId
    });
    if (!frameRef || !cols.length) return frameRef;

    var group = F.svg("g", {}, frameRef.svg);
    /* THE SCALE COVERS EVERY CELL THE FILL COVERS, discarded included.
     *
     * The fill is applied to every MEASURED cell, so deriving its limit
     * from the non-discarded subset put the two out of step: any
     * discarded cell whose magnitude exceeded the largest scored one
     * clamped to full saturation. Not hypothetical -- on the reference
     * grid the worst point (-718) is discarded and the largest scored
     * magnitude is 155, so five different losses all rendered as the
     * same maximum red and the surface stopped distinguishing a bad
     * neighbourhood from a catastrophic one. */
    var magnitudes = spec.cells
      .filter(function (cell) { return cell.measured && isFinite(cell.value); })
      .map(function (cell) { return Math.abs(cell.value); });
    var limit = magnitudes.length ? Math.max.apply(null, magnitudes) : 1;
    if (!limit) limit = 1;

    cols.forEach(function (name, index) {
      var label = F.svg("text", {
        x: frameRef.m.l + cellW * index + cellW / 2,
        y: frameRef.m.t - 10,
        class: "tick",
        "text-anchor": "middle"
      }, group);
      label.textContent = name;
    });

    rows.forEach(function (name, index) {
      if (!spec.rowAxis) return;
      var label = F.svg("text", {
        x: frameRef.m.l - 10,
        y: frameRef.m.t + cellH * index + cellH / 2 + 4,
        class: "lbl",
        "text-anchor": "end"
      }, group);
      label.textContent = name;
    });

    var defs = F.svg("defs", {}, frameRef.svg);
    var hatch = F.svg("pattern", {
      id: hostId + "-discard",
      width: 6, height: 6,
      patternUnits: "userSpaceOnUse",
      patternTransform: "rotate(45)"
    }, defs);
    F.svg("line", {
      x1: 0, y1: 0, x2: 0, y2: 6,
      stroke: "var(--rule-strong)", "stroke-width": 2
    }, hatch);

    spec.cells.forEach(function (cell) {
          if (!options.tableId && !frameRef.surfaceDisclosure) {
            frameRef.surfaceDisclosure = true;
            accessibleTable(frameRef, spec.cells.map(function (entry) {
              return {
                label: entry.label || [rows[entry.row], cols[entry.col]].filter(Boolean).join(" · "),
                value: entry.measured ? (entry.detail || F.nf(entry.value, options.digits)) : F.label("chart_empty_bucket")
              };
            }));
          }
      var x = frameRef.m.l + cellW * cell.col + 2;
      var y = frameRef.m.t + cellH * cell.row + 2;
      var w = cellW - 4;
      var h = cellH - 4;

      if (!cell.measured) {
        F.svg("rect", {
          x: x, y: y, width: w, height: h, rx: 3,
          fill: "none", stroke: "var(--rule)", "stroke-width": 1
        }, group);
        return;
      }

      /* EVERY MEASURED CELL IS FILLED AND LABELLED, discarded or not.
       *
       * An earlier revision drew a discarded cell as a bare hatch with a
       * dash where its number should be -- and on the reference grid
       * that blanked sixteen of twenty-five cells, which erased the very
       * shape the surface exists to show. The point WAS measured: the
       * objective set it aside for lack of evidence, and "we did not
       * score this" is not "we did not measure this".
       *
       * So the fill carries the measured result and a SECOND, separate
       * encoding carries the exclusion: a hatch overlay and a dashed
       * outline. Two facts, two marks, neither standing in for the
       * other. */
      var intensity = Math.min(1, Math.abs(cell.value) / limit);
      F.svg("rect", {
        x: x, y: y, width: w, height: h, rx: 3,
        fill: cell.value < 0 ? "var(--red)" : "var(--blue)",
        "fill-opacity": (0.14 + 0.8 * intensity).toFixed(3)
      }, group);

      if (cell.discarded) {
        F.svg("rect", {
          x: x, y: y, width: w, height: h, rx: 3,
          fill: "url(#" + hostId + "-discard)",
          "fill-opacity": 0.5
        }, group);
        F.svg("rect", {
          x: x, y: y, width: w, height: h, rx: 3,
          fill: "none",
          stroke: "var(--ink-3)",
          "stroke-width": 1.2,
          "stroke-dasharray": "4 3"
        }, group);
      }

      if (cell.selected) {
        F.svg("rect", {
          x: x - 1.5, y: y - 1.5, width: w + 3, height: h + 3, rx: 4,
          fill: "none", stroke: "var(--good)", "stroke-width": 2.5
        }, group);
      }

      /* THE VALUE SITS ON TOP OF ITS OWN FILL, so it needs a halo rather
       * than a colour. A muted ink reads fine on a pale cell and
       * disappears on a saturated one -- and the saturated cells are the
       * extremes, which are exactly the numbers a reader is looking for.
       * `paint-order: stroke` draws a panel-coloured outline behind the
       * glyphs, so the same label is legible over every step of the
       * scale in both themes without the fill having to be weakened. */
      var caption = F.svg("text", {
        x: x + w / 2,
        y: y + h / 2 + 4,
        class: "cell-value",
        "text-anchor": "middle"
      }, group);
      caption.textContent = F.nf(cell.value, options.digits);

      var hit = F.svg("rect", {
        x: x, y: y, width: w, height: h, fill: "transparent"
      }, group);
      hit.style.cursor = "pointer";
      hit.addEventListener("pointermove", function (event) {
        var p = pointer(frameRef, event);
        frameRef.tip.show(p.x + p.dx, y * p.scale + p.dy, cell.detail || cell.label || "");
      });
      hit.addEventListener("pointerleave", function () { frameRef.tip.hide(); });
    });
    return frameRef;
  }

  accessibleTable(frameRef, spec.cells.map(function (cell) {
          return {
            label: cell.label || [rows[cell.row], cols[cell.col]].filter(Boolean).join(" · "),
            value: cell.measured ? (cell.detail || F.nf(cell.value, options.digits)) : F.label("chart_empty_bucket")
          };
        }));

      /* ---------- walk-forward fold timeline ---------- */

  /* `folds` are `{from, to, v, label, detail}` with `from`/`to` in
   * milliseconds. Each fold is drawn as a BAND ON A REAL TIME AXIS, at a
   * width proportional to its own window.
   *
   * That is why this exists rather than reusing the grid scatter. A
   * walk-forward fold is not an anonymous point: it is a period, the
   * periods are consecutive, and the question the stage exists to answer
   * -- did this hold up across time -- is only visible when they are laid
   * out in time. A scatter draws five equal dots and throws the axis
   * away. */
  function foldTimeline(hostId, folds, options) {
    options = options || {};
    var frameRef = frame(hostId, {
      w: options.w || 900,
      h: options.h || 300,
      m: { t: 16, r: 18, b: 44, l: 64 },
      name: options.name
    });
    if (!frameRef || !folds.length) return frameRef;

    var t0 = Math.min.apply(null, folds.map(function (f) { return f.from; }));
    var t1 = Math.max.apply(null, folds.map(function (f) { return f.to; }));
    if (!(t1 > t0)) { t1 = t0 + 1; }

    var values = folds.map(function (f) { return f.v; });
    var limit = Math.max(
      Math.abs(Math.min.apply(null, values.concat([0]))),
      Math.abs(Math.max.apply(null, values.concat([0])))
    ) * 1.15 || 1;

    var X = function (t) { return frameRef.m.l + ((t - t0) / (t1 - t0)) * frameRef.iw; };
    var Y = function (v) {
      return frameRef.m.t + (1 - (v + limit) / (2 * limit)) * frameRef.ih;
    };
    var group = F.svg("g", {}, frameRef.svg);
    var gridGroup = F.svg("g", { class: "grid" }, group);

    for (var i = 0; i <= 4; i++) {
      var value = -limit + (2 * limit / 4) * i;
      var yy = Y(value);
      F.svg("line", {
        x1: frameRef.m.l, x2: frameRef.m.l + frameRef.iw, y1: yy, y2: yy
      }, gridGroup);
      var tick = F.svg("text", {
        x: frameRef.m.l - 9, y: yy + 3.5, class: "tick", "text-anchor": "end"
      }, group);
      tick.textContent = F.nf(value, 0);
    }
    F.svg("line", {
      x1: frameRef.m.l, x2: frameRef.m.l + frameRef.iw, y1: Y(0), y2: Y(0), class: "zero"
    }, group);

    folds.forEach(function (fold) {
      var x0 = X(fold.from);
      var x1 = X(fold.to);
      var width = Math.max(x1 - x0 - 3, 2);
      var top = Math.min(Y(fold.v), Y(0));
      var height = Math.max(Math.abs(Y(fold.v) - Y(0)), 2);
      F.svg("rect", {
        x: x0 + 1.5, y: top, width: width, height: height, rx: 3,
        fill: fold.v < 0 ? "var(--red)" : "var(--blue)",
        "fill-opacity": 0.85
      }, group);
      /* The window's own extent, drawn at the zero line, so a fold that
       * made almost nothing still shows how long it ran. A bar two pixels
       * tall would otherwise be indistinguishable from a gap. */
      F.svg("line", {
        x1: x0 + 1.5, x2: x0 + 1.5 + width, y1: Y(0), y2: Y(0),
        stroke: "var(--rule-strong)", "stroke-width": 2
      }, group);

      var label = F.svg("text", {
        x: x0 + 1.5 + width / 2,
        y: frameRef.m.t + frameRef.ih + 30,
        class: "tick",
        "text-anchor": "middle"
      }, group);
      label.textContent = fold.label;

      var hit = F.svg("rect", {
        x: x0, y: frameRef.m.t, width: Math.max(x1 - x0, 4), height: frameRef.ih,
        fill: "transparent"
      }, group);
      hit.style.cursor = "pointer";
      hit.addEventListener("pointermove", function (event) {
        var p = pointer(frameRef, event);
        frameRef.tip.show(p.x + p.dx, top * p.scale + p.dy, fold.detail || fold.label);
      });
      hit.addEventListener("pointerleave", function () { frameRef.tip.hide(); });
    });

    yearTicks(frameRef, group, t0, t1, X);
    accessibleTable(frameRef, folds.map(function (fold) {
      return { label: fold.label, value: fold.detail || fold.label };
    }));
    return frameRef;
  }

  /* ---------- sensitivity degradation curve ---------- */

  /* `points` are `{k, v, detail}` in offset order, with
   * `options.baseline` the value the sweep is a deviation FROM.
   *
   * THE BASELINE IS A LINE, NEVER A POINT, and that is a fact about the
   * data rather than a drawing choice: the unperturbed run carries
   * `param_name = null` and belongs to no parameter's curve, so no curve
   * can contain an offset-0 point. An earlier revision drew a larger
   * "centre" marker on `point.offset === 0` and the copy told the reader
   * to look for it — a landmark that could never render.
   *
   * One curve per parameter, and the SHAPE is the reading: a flat line is
   * robustness, a cliff on one side is a boundary the optimizer parked
   * against, and a peak that falls away on both sides is a fit to the
   * sample. A ranked list of the same numbers shows none of the three,
   * which is what the generic aggregate page drew. */
  function degradationCurve(hostId, points, options) {
    options = options || {};
    var frameRef = frame(hostId, {
      w: options.w || 430,
      h: options.h || 240,
      m: { t: 16, r: 16, b: 34, l: 56 },
          name: options.name,
          tableId: options.tableId
    });
    if (!frameRef || !points.length) return frameRef;

    var values = points.map(function (p) { return p.v; });
    if (options.baseline !== undefined && options.baseline !== null) {
      values = values.concat([options.baseline]);
    }
    var vmin = Math.min.apply(null, values.concat([0]));
    var vmax = Math.max.apply(null, values.concat([0]));
    var pad = (vmax - vmin) * 0.16 || 1;
    var y0 = vmin - pad;
    var y1 = vmax + pad;
    var slot = frameRef.iw / Math.max(points.length - 1, 1);

    var X = function (index) {
      return points.length === 1
        ? frameRef.m.l + frameRef.iw / 2
        : frameRef.m.l + slot * index;
    };
    var Y = function (v) { return frameRef.m.t + (1 - (v - y0) / (y1 - y0)) * frameRef.ih; };
    var group = F.svg("g", {}, frameRef.svg);
    var gridGroup = F.svg("g", { class: "grid" }, group);

    for (var i = 0; i <= 3; i++) {
      var value = y0 + ((y1 - y0) / 3) * i;
      var yy = Y(value);
      F.svg("line", {
        x1: frameRef.m.l, x2: frameRef.m.l + frameRef.iw, y1: yy, y2: yy
      }, gridGroup);
      var tick = F.svg("text", {
        x: frameRef.m.l - 8, y: yy + 3.5, class: "tick", "text-anchor": "end"
      }, group);
      tick.textContent = F.nf(value, 0);
    }
    F.svg("line", {
      x1: frameRef.m.l, x2: frameRef.m.l + frameRef.iw, y1: Y(0), y2: Y(0), class: "zero"
    }, group);

    /* THE BASELINE IS A REFERENCE LINE, not a second series. It is a
     * constant, so drawing it as a curve would need a legend for
     * something that never varies -- and the sweep is only meaningful as
     * a deviation from it. */
    if (options.baseline !== undefined && options.baseline !== null) {
      F.svg("line", {
        x1: frameRef.m.l, x2: frameRef.m.l + frameRef.iw,
        y1: Y(options.baseline), y2: Y(options.baseline),
        stroke: "var(--amber)", "stroke-width": 1.5, "stroke-dasharray": "5 4"
      }, group);
    }

    var path = points.map(function (p, index) {
      return (index ? "L" : "M") + X(index) + " " + Y(p.v);
    }).join(" ");
    F.svg("path", {
      d: path, fill: "none", stroke: "var(--blue)", "stroke-width": 2,
      "stroke-linejoin": "round", "stroke-linecap": "round"
    }, group);

    points.forEach(function (p, index) {
          if (!options.tableId && !frameRef.degradationDisclosure) {
            frameRef.degradationDisclosure = true;
            accessibleTable(frameRef, points.map(function (entry) {
              return { label: entry.k, value: entry.detail || F.sgn(entry.v) };
            }));
          }
      F.svg("circle", {
        cx: X(index), cy: Y(p.v), r: 3.5, fill: "var(--blue)"
      }, group);
      var label = F.svg("text", {
        x: X(index), y: frameRef.m.t + frameRef.ih + 16,
        class: "tick", "text-anchor": "middle"
      }, group);
      label.textContent = p.k;

      var hit = F.svg("rect", {
        x: X(index) - slot / 2, y: frameRef.m.t,
        width: Math.max(slot, 8), height: frameRef.ih, fill: "transparent"
      }, group);
      hit.style.cursor = "pointer";
      hit.addEventListener("pointermove", function (event) {
        var pt = pointer(frameRef, event);
        frameRef.tip.show(pt.x + pt.dx, Y(p.v) * pt.scale + pt.dy, p.detail || p.k);
      });
      hit.addEventListener("pointerleave", function () { frameRef.tip.hide(); });
    });
    return frameRef;
  }

  accessibleTable(frameRef, points.map(function (point) {
          return { label: point.k, value: point.detail || F.sgn(point.v) };
        }));

      /* ---------- percentile ladder ---------- */

  /* `points` are `[label, value]` in increasing order, with an optional
   * `options.observed` marker.
   *
   * A LADDER RATHER THAN A CURVE, and that is the honest shape for the
   * input. `MonteCarloResult` carries four drawdown percentiles and no
   * simulation series, so joining them with a line would draw a
   * distribution nobody measured. Discrete rungs say exactly what was
   * computed and no more.
   *
   * The observed marker is the point of the chart: a simulated ladder is
   * context, and the question is where the run the operator is actually
   * holding falls on it. */
  function percentileLadder(hostId, points, options) {
    options = options || {};
    var frameRef = frame(hostId, {
      w: options.w || 430,
      h: options.h || 190,
      m: { t: 62, r: 28, b: 48, l: 28 }
    });
    if (!frameRef || !points.length) return frameRef;

    var values = points.map(function (p) { return p[1]; });
    if (options.observed !== undefined && options.observed !== null) {
      values = values.concat([options.observed]);
    }
    var lo = Math.min.apply(null, values.concat([0]));
    var hi = Math.max.apply(null, values.concat([0]));
    var pad = (hi - lo) * 0.12 || 1;
    lo -= pad;
    hi += pad;

    var X = function (v) { return frameRef.m.l + ((v - lo) / (hi - lo)) * frameRef.iw; };
    var group = F.svg("g", {}, frameRef.svg);
    var axisY = frameRef.m.t + frameRef.ih / 2;

    F.svg("line", {
      x1: frameRef.m.l, x2: frameRef.m.l + frameRef.iw, y1: axisY, y2: axisY,
      stroke: "var(--rule-strong)", "stroke-width": 2
    }, group);
    if (lo <= 0 && hi >= 0) {
      F.svg("line", {
        x1: X(0), x2: X(0), y1: axisY - 14, y2: axisY + 14, class: "zero"
      }, group);
    }

    var digits = options.digits === undefined ? 0 : options.digits;
        var accessibleRows = points.map(function (entry) {
          return { label: entry[0], value: F.nf(entry[1], digits) };
        });
        if (options.observed !== undefined && options.observed !== null) {
          accessibleRows.push({
            label: options.observedName || options.observedLabel || F.nf(options.observed, digits),
            value: F.nf(options.observed, digits)
          });
        }
        accessibleTable(frameRef, accessibleRows);

    /* LABELS STAGGER WHEN THEY WOULD COLLIDE, rather than overprinting.
     *
     * Percentiles cluster: a p80 of 196 and a p90 of 208 land a few
     * pixels apart on any real scale, and both their names and their
     * values then render on top of each other -- which reads as one
     * corrupt number rather than as two close ones. Measured on the
     * reference run, where `196,00` and `208,00` came out as
     * `196,0208,00`.
     *
     * The width is ESTIMATED from the character count rather than
     * measured, because `getBBox()` returns zeros in a headless document
     * and this chart has to lay out correctly in one. The estimate is
     * deliberately generous: a label pushed to the second row when it
     * would have fitted costs nothing, and one left on the first row
     * when it does not fit costs the number. */
    var CHAR_WIDTH = 6.2;
    var lastRight = { top: -Infinity, bottom: -Infinity };
    var rows = { top: [axisY - 15, axisY - 29], bottom: [axisY + 26, axisY + 39] };

    points.forEach(function (entry) {
      var x = X(entry[1]);
      var name = entry[0];
      var shown = F.nf(entry[1], digits);

      F.svg("line", {
        x1: x, x2: x, y1: axisY - 9, y2: axisY + 9,
        stroke: "var(--blue)", "stroke-width": 2
      }, group);

      var nameHalf = (name.length * CHAR_WIDTH) / 2;
      var nameRow = x - nameHalf < lastRight.top ? 1 : 0;
      if (nameRow === 0) lastRight.top = x + nameHalf;
      var nameNode = F.svg("text", {
        x: x, y: rows.top[nameRow], class: "tick", "text-anchor": "middle"
      }, group);
      nameNode.textContent = name;

      var valueHalf = (shown.length * CHAR_WIDTH) / 2;
      var valueRow = x - valueHalf < lastRight.bottom ? 1 : 0;
      if (valueRow === 0) lastRight.bottom = x + valueHalf;
      var valueNode = F.svg("text", {
        x: x, y: rows.bottom[valueRow], class: "tick", "text-anchor": "middle"
      }, group);
      valueNode.textContent = shown;
    });

    if (options.observed !== undefined && options.observed !== null) {
      var ox = X(options.observed);
      F.svg("line", {
        x1: ox, x2: ox, y1: axisY - 22, y2: axisY + 22,
        stroke: "var(--amber)", "stroke-width": 2.5
      }, group);
      /* ABOVE BOTH NAME ROWS. The staggered percentile names occupy
       * axisY-15 and axisY-29, and an observed marker drawn at -28 sat
       * exactly on the second one -- which hid whichever percentile had
       * been pushed down, and that percentile is by definition the one
       * NEXT TO the observed value. The label that mattered most was the
       * one it erased. */
      var mark = F.svg("text", {
        x: ox, y: axisY - 43, class: "cell-value", "text-anchor": "middle"
      }, group);
      mark.textContent = options.observedLabel || F.nf(options.observed, digits);
    }
    return frameRef;
  }

  return {
    frame: frame,
    pointer: pointer,
    barChart: barChart,
    degradationCurve: degradationCurve,
    foldTimeline: foldTimeline,
    timeSeries: timeSeries,
    underwater: underwater,
    histogram: histogram,
    matrix: matrix,
    multiSeries: multiSeries,
    percentileLadder: percentileLadder,
    pointScatter: pointScatter,
    surfaceMatrix: surfaceMatrix
  };
})();
