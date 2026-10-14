/* Persisted descriptions only: no statistics, selection, or receipt verification here. */
// oxlint-disable-next-line no-unused-vars
var RTBProfileEvidence = (function () {
  "use strict";
  function node(tag, text, className) {
    var el = document.createElement(tag);
    if (text !== undefined) el.textContent = String(text);
    if (className) el.className = className;
    return el;
  }
  function object(value) { return value !== null && typeof value === "object" && !Array.isArray(value); }
  function exact(value) {
    if (typeof value === "number" && Number.isSafeInteger(value) && value >= 0) return String(value);
    return typeof value === "string" && /^\d+$/.test(value) ? value : "—";
  }
  function scalar(value) {
    if (typeof value === "number" && Number.isFinite(value)) return String(value);
    return typeof value === "string" ? value : "—";
  }
  function table(headers, rows, label) {
    var box = node("div", undefined, "pe-scroll");
    box.tabIndex = 0;
    box.setAttribute("role", "region");
    box.setAttribute("aria-label", label);
    var t = node("table"), head = node("thead"), tr = node("tr"), body = node("tbody");
    headers.forEach(function (h) { var th = node("th", h); th.scope = "col"; tr.appendChild(th); });
    head.appendChild(tr);
    rows.forEach(function (row) {
      var r = node("tr");
      row.forEach(function (v, i) { var c = node(i === 0 ? "th" : "td", v); if (i === 0) c.scope = "row"; r.appendChild(c); });
      body.appendChild(r);
    });
    t.append(head, body); box.appendChild(t); return box;
  }
  function disclosure(parent, label) {
    var d = node("details"), s = node("summary", label);
    d.appendChild(s); parent.appendChild(d); return d;
  }
  function render(host, evidence, F) {
    if (!host) return;
    host.replaceChildren();
    var L = function (key) { return F.label("pe_" + key); };
    var unknown = L("unknown");
    function described(value) {
      return value == null ? unknown : JSON.stringify(value, function (_key, v) {
        return v === null ? unknown : v;
      });
    }
    var heading = node("h2", L("title"), "pe-heading");
    heading.id = "profile-h"; host.appendChild(heading);
    var known = object(evidence) && evidence.schema_version === 1 &&
      ["staged_joint_profile", "separate_oat_profile"].includes(evidence.kind) &&
      object(evidence.statistics) && object(evidence.statistics.population) &&
      object(evidence.statistics.metrics) && object(evidence.neighbours) && object(evidence.source_plan);
    if (!known) {
      host.appendChild(node("p", L("unavailable"), "pe-notice"));
      if (object(evidence) && evidence.reason) host.appendChild(node("p", evidence.reason));
      return;
    }
    var S = evidence.statistics, P = S.population, oat = evidence.kind === "separate_oat_profile";
    host.appendChild(node("p", L(oat ? "oat" : "joint"), "pe-notice"));
    host.appendChild(node("p", L("state") + ": " + scalar(evidence.state)));
    host.appendChild(node("p", [L("population"), scalar(P.stage), P.model == null ? unknown : scalar(P.model),
      P.window == null ? unknown : (Array.isArray(P.window) && P.window.length === 2 &&
        P.window.every(function (endpoint) { return typeof endpoint === "string"; })
        ? P.window.join(" → ") : JSON.stringify(P.window)), S.currency || unknown, S.drawdown_basis || unknown].join(" · ")));
    host.appendChild(node("p", L("selection") + ": " + scalar(S.selection) + " · " + L("execution") + ": " + scalar(S.execution)));
    host.appendChild(table([L("count"), L("value")], [
      [L("N"), exact(S.N)], [L("P"), exact(S.P)], [L("A"), exact(S.A)], [L("C"), exact(S.C)]
    ], L("coverage")));
    var coverage = object(S.coverage) ? S.coverage : {};
    ["planned", "completed"].forEach(function (k) {
      var f = coverage[k];
      host.appendChild(node("p", L(k) + ": " + (object(f) ? exact(f.numerator) + " / " + exact(f.denominator) : unknown)));
    });
    host.appendChild(node("p", L("source_N") + ": " + exact(oat ? evidence.oat_population_size : evidence.source_plan.N)));
    host.appendChild(node("p", L("raw") + ": " + described(S.raw_counts)));
    host.appendChild(node("p", L("descriptive"), "pe-notice"));
    var legend = node("ul", undefined, "pe-legend");
    ["loss_zero", "baseline_selected", "excluded", "unmeasured", "unavailable"].forEach(function (k) {
      legend.appendChild(node("li", L(k === "unavailable" ? "legend_unavailable" : k), "pe-mark pe-" + k));
    });
    host.appendChild(legend);
    host.appendChild(node("h3", L("metrics")));
    Object.entries(S.metrics).forEach(function (entry) {
      var name = entry[0], metric = entry[1];
      if (!object(metric)) return;
      var d = disclosure(host, name + " · " + (metric.unit || unknown));
      var counts = object(metric.counts) ? metric.counts : {};
      var summary = object(metric.summary) ? metric.summary : {};
      d.appendChild(node("p", L("denominator") + ": " + exact(metric.denominator) + " · " + scalar(metric.denominator_basis)));
      d.appendChild(table([L("state"), L("count")], [
        [L("valid"), exact(counts.valid)], [L("missing"), exact(counts.missing)],
        [L("nonfinite"), exact(counts.nonfinite)], [L("excluded"), exact(counts.excluded)]
      ], name + " " + L("availability")));
      d.appendChild(node("p", L("n") + ": " + exact(summary.n) + " · " + scalar(summary.state)));
      d.appendChild(node("p", L("reasons") + ": " + JSON.stringify(metric.reasons || {})));
      var stats = object(summary.statistics) ? summary.statistics : {};
      var reasons = object(summary.unavailable_reasons) ? summary.unavailable_reasons : {};
      d.appendChild(table([L("statistic"), L("value"), L("reasons")], Object.keys(stats).map(function (k) {
        return [k, scalar(stats[k]), stats[k] == null ? scalar(reasons[k]) : "—"];
      }), name + " " + L("distribution")));
      var cdf = disclosure(d, L("cdf"));
      cdf.appendChild(table([L("value"), L("fraction")], (Array.isArray(summary.cdf) ? summary.cdf : []).filter(object).map(function (v) {
        return [scalar(v.value), exact(v.numerator) + " / " + exact(v.denominator)];
      }), name + " " + L("cdf")));
      if (summary.state === "singleton") d.appendChild(node("p", L("singleton"), "pe-notice"));
      var dispositions = disclosure(d, L("point_availability"));
      dispositions.appendChild(table([L("point"), L("state"), L("reasons")],
        (Array.isArray(metric.dispositions) ? metric.dispositions : []).filter(object).map(function (v) {
          return [scalar(v.point_id), scalar(v.state), scalar(v.reason)];
        }), name + " " + L("point_availability")));
    });
    host.appendChild(node("h3", L("neighbours")));
    var metrics = object(evidence.neighbours.metrics) ? evidence.neighbours.metrics : {};
    Object.entries(metrics).forEach(function (entry) {
      var item = object(entry[1]) ? entry[1] : {};
      var centers = Array.isArray(item.centers) ? item.centers.filter(object) : [];
      var d = disclosure(host, entry[0] + " · " + L("neighbours"));
      d.appendChild(table([L("point"), L("state"), L("support"), L("gaps"), L("distribution"), L("reasons")], centers.map(function (v) {
        var c = object(v.center) ? v.center : {}, support = object(v.support) ? v.support : {};
        return [scalar(c.point_id), scalar(v.status),
          [exact(support.expected), exact(support.planned), exact(support.valid_completed)].join(" / "),
          described(v.gaps), described(object(v.summary) ? v.summary.statistics : null),
          JSON.stringify({ insufficient: v.insufficient_reasons || [], missing: v.missing_neighbours || [] })];
      }), entry[0] + " " + L("neighbours")));
      d.appendChild(node("p", L("support_order")));
    });
    host.appendChild(node("h3", L("axes")));
    var domains = Array.isArray(evidence.source_plan.domains) ? evidence.source_plan.domains : [];
    if (!Array.isArray(S.axis_hits)) host.appendChild(node("p", L("unavailable")));
    var axes = Array.isArray(S.axis_hits) ? S.axis_hits : domains;
    axes.filter(object).forEach(function (axis) {
      var domain = domains.find(function (v) { return object(v) && v.name === axis.name; }) || {};
      var d = disclosure(host, scalar(axis.name) + " · " + (domain.unit || unknown));
      var values = Array.isArray(axis.values) ? axis.values : [];
      var sourceHits = object(evidence.source_plan.planned_hits) ? evidence.source_plan.planned_hits[axis.name] : null;
      var headers = [L("level"), L("planned"), L("completed")];
      if (oat) headers.push(L("source_planned"));
      d.appendChild(table(headers, values.map(function (v, i) {
        var row = [scalar(v), exact(Array.isArray(axis.planned_hits) ? axis.planned_hits[i] : null),
          exact(Array.isArray(axis.completed_hits) ? axis.completed_hits[i] : null)];
        if (oat) row.push(exact(Array.isArray(sourceHits) ? sourceHits[i] : null));
        return row;
      }), scalar(axis.name) + " " + L("axes")));
      d.appendChild(node("p", L("unvisited") + ": " + described(axis.unvisited_levels)));
      d.appendChild(node("p", L("hit_range") + ": " + exact(axis.hit_min) + " / " + exact(axis.hit_max)));
      if (values.length === 1) d.appendChild(node("p", L("constant")));
    });
    var context = disclosure(host, L("context"));
    context.appendChild(node("pre", JSON.stringify({ schema_version: evidence.schema_version, kind: evidence.kind,
      binding: evidence.binding, method: S.method, neighbour_method: evidence.neighbours.method,
      source_plan: evidence.source_plan, native_plan_sha256: evidence.native_plan_sha256,
      native_receipts: evidence.native_receipts, limitations: evidence.limitations }, null, 2)));
  }
  return { render: render };
})();
