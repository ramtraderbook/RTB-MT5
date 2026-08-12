/* The criteria table, shared by the three robustness pages.
 *
 * Walk-forward, sensitivity and Monte Carlo each end in the same
 * question -- what did the campaign require, what was measured, and by
 * how much did it clear -- so they draw the same table. Written once
 * here rather than three times in three page scripts, because the one
 * thing in it that can be subtly wrong is the MARGIN'S SIGN, and three
 * copies is three chances to get it wrong in only one of them.
 *
 * The sign flip itself is NOT here. `rtb.reporting.criteria` already
 * normalised it in Python so that positive always means "cleared", in
 * both directions; this only renders. That split is deliberate: a
 * comparison a golden file can pin belongs on the side a golden file can
 * see.
 *
 * Publishes `RTBCriteria`. Loaded for every page by
 * `rtb.reporting.assets`, which costs the two pages that do not use it a
 * few dozen bytes and buys one definition instead of three. */

// oxlint-disable-next-line no-unused-vars -- exported into the generated HTML global scope
var RTBCriteria = (function () {
  "use strict";

  var F = RTBFormat;

  /* A criterion's measured or threshold value, in its declared unit.
   *
   * `fraction` arrives as 0..1 and is shown as a percentage, because a
   * campaign declares "60% of folds" and reading `0,60` against that
   * costs the reader a conversion on every row. `percent` is already
   * scaled. The unit never changes the comparison -- only how the number
   * reads. */
  function value(raw, item) {
    if (raw === null || raw === undefined) return F.DASH;
    if (item.unit === "fraction") return F.pct(raw * 100, 1);
    if (item.unit === "percent") return F.pct(raw, item.digits);
    if (item.unit === "count") return F.nf(raw, 0);
    return F.nf(raw, item.digits);
  }

  /* The SAME unit, with an explicit sign. A margin is a difference in
   * the criterion's own unit, so it has to be scaled the same way the
   * two values it sits between are — the margin column ignored the unit
   * for one review round, and a `fraction` row then read
   * "Medido 72,7 % · Umbral 65,0 % · Margen -0,08", three numbers on two
   * scales, where the visible gap is 7,7 puntos. That is exactly the
   * conversion cost `value` above exists to remove. */
  function signedValue(raw, item) {
    if (raw === null || raw === undefined) return F.DASH;
    var sign = raw > 0 ? "+" : "";
    if (item.unit === "fraction") return sign + F.pct(raw * 100, 1);
    if (item.unit === "percent") return sign + F.pct(raw, item.digits);
    if (item.unit === "count") return F.sgn(raw, 0);
    return F.sgn(raw, item.digits);
  }

  /* Fill `node` with one row per criterion.
   *
   * The pass/fail tag is a THREE-way: `null` means the comparison could
   * not be made -- an absent measurement or an absent threshold -- and
   * rendering that as a failure would turn "we could not tell" into "it
   * did not clear", which is the substitution this whole package
   * refuses. */
  function table(node, criteria) {
    F.table(
      node,
      [
        { label: F.label("crit_col_name"), left: true },
        { label: F.label("crit_col_measured") },
        { label: F.label("crit_col_threshold") },
        { label: F.label("crit_col_margin") },
        { label: F.label("crit_col_share") }
      ],
      criteria.map(function (item) {
        return {
          className: null,
          tag: item.passed === null
            ? { column: 0, kind: "s", text: F.label("crit_unknown") }
            : {
              column: 0,
              kind: item.passed ? "g" : "c",
              text: F.label(item.passed ? "crit_passed" : "crit_failed")
            },
          cells: [
            { text: F.label(item.key), className: "l" },
            { text: value(item.measured, item) },
            {
              text: item.threshold === null
                ? F.label("crit_no_threshold")
                : value(item.threshold, item),
              className: item.threshold === null ? "l" : ""
            },
            /* The tone can follow the sign without knowing which way the
             * comparison ran, because Python already normalised it. */
            {
              text: signedValue(item.margin, item),
              className: "ink " + F.tone(item.margin)
            },
            {
              text: F.pct(
                item.margin_share === null || item.margin_share === undefined
                  ? null
                  : item.margin_share * 100,
                1
              )
            }
          ]
        };
      })
    );
  }

  /* How many criteria carry a real verdict, and how many of those
   * cleared. Used for the headline; `null` verdicts are in neither
   * count, so "3 of 3" never quietly means "3 of 3 that we could
   * measure, and two we could not". */
  function tally(criteria) {
    var judged = criteria.filter(function (item) { return item.passed !== null; });
    return {
      judged: judged.length,
      passed: judged.filter(function (item) { return item.passed; }).length,
      unknown: criteria.length - judged.length
    };
  }

  return { table: table, tally: tally, value: value };
})();
