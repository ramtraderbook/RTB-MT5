"""A measurement, the line it had to clear, and the distance between them.

Every robustness stage in this pipeline reduces a rich measurement to a
PASS/FAIL and discards the rest -- which is correct for System A, and is
exactly why `rtb.reporting` exists. But a robustness page that reported
only the numbers would swing the omission the other way: the operator
would see "60% of folds profitable" with no way to know the campaign
demanded 60% and it cleared by nothing at all.

So the unit these pages are built from is not a metric. It is a
CRITERION: what was measured, what the campaign's own config required,
which direction the comparison runs, and therefore the MARGIN. The margin
is the number an operator actually acts on -- a stage that passed by a
hair and a stage that passed by a mile are different facts about the same
verdict, and only one of them is worth promoting.

## This states criteria, it does not evaluate them

`rtb.campaign.walk_forward_gate` and its siblings own the verdicts, write
them to the database and transition the candidate. Nothing here does any
of that. A `Criterion` is a rendering of a comparison the gate already
made, assembled from the same result and the same config the gate was
handed, so the page cannot disagree with the gate about what the
threshold was.

That separation is why `passed` here is derived rather than read: the
gate's stored verdict is the authority on the OUTCOME, and this is a
presentation of the arithmetic behind it. Where the two could ever
disagree the page is wrong and must be fixed -- which is a far better
failure than a page that quietly restates a verdict it did not check.

## A restatement drifts, so the restatement is CHECKED

That paragraph shipped as an aspiration and was wrong within one review
round. Two blind judges found the same defect independently in all three
panels: they restated the gates FROM MEMORY, and every one of the three
restatements was wrong. Walk-forward omitted the fixed
`total_net_profit > 0` term, sensitivity omitted the fixed
`baseline_net_profit > 0` term, and Monte Carlo compared the real
drawdown against `dd_p95` while the gate the driver actually installs
compares against `dd_p90`. Each produced a GREEN page for a candidate
the pipeline rejected.

The remedy is not three corrected thresholds -- that is the same
restatement, one round younger. It is
`backend/tests/test_reporting_gate_agreement.py`: for each stage it
builds real engine results, runs the REAL gate criterion the driver
installs, and asserts the panel's own tally agrees with that boolean on
every case including both sides of each boundary. A future drift now
fails a test instead of a report.

Two consequences of that discipline are visible here:

- `strict` exists because `total_net_profit > 0` and
  `baseline_net_profit > 0` are STRICT in the gate. A criterion cannot
  claim to mirror a comparison whose tie it decides the other way.
- A measurement the installed gate does NOT evaluate carries
  `threshold=None`. `risk_of_ruin` (opt-in only, and the driver does not
  opt in) and the worst single perturbation (the gate scores a FRACTION
  of points, never the worst one) are CONTEXT, and scoring them
  pass/fail is how a page fails a stage the pipeline passed.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

__all__ = [
    "AT_LEAST",
    "AT_MOST",
    "Criterion",
    "criterion",
]

AT_LEAST = "at_least"
"""The measurement must reach the threshold or exceed it."""

AT_MOST = "at_most"
"""The measurement must stay at or below the threshold."""


@dataclass(frozen=True, slots=True)
class Criterion:
    """One declared requirement, measured.

    `key` names the copy entry, never the prose -- the same rule
    `IntegrityReport` states for its kinds. `unit` drives formatting on
    the page (`fraction`, `percent`, `currency`, `count`, `days`,
    `ratio`) and nothing else; it never changes the comparison.

    `threshold` is `None` for a measurement the INSTALLED GATE does not
    evaluate. Those are still worth showing -- the worst fold's net
    profit is informative whether or not anything gates on it -- and they
    render without a margin rather than against a fabricated zero. Note
    the phrasing: a measurement that some OTHER, opt-in criterion could
    gate on belongs here too, because the page describes the run that
    happened.
    """

    key: str
    measured: float | None
    threshold: float | None
    direction: str
    unit: str
    digits: int = 2

    strict: bool = False
    """Whether the gate's own comparison EXCLUDES the boundary.

    Almost every threshold in this pipeline is inclusive, which is why
    this defaults to `False`. Two are not: `total_net_profit > 0` and
    `baseline_net_profit > 0` are fixed, strict terms of their gates'
    criteria and no campaign can configure them away. A candidate whose
    walk-forward nets exactly 0.00 is REJECTED, and a panel that drew
    that boundary inclusively would print `cumple` beside a rejection.
    """

    @property
    def margin(self) -> float | None:
        """How far the measurement is on the passing side of the line.

        POSITIVE MEANS CLEARED, in both directions, and that is the whole
        reason this is not just a subtraction. For an `AT_MOST` criterion
        the raw difference has the opposite sign, so a drawdown ceiling
        beaten by a wide margin would read as a large negative number and
        a reader scanning a column of margins would take it for the worst
        row on the page.
        """
        if self.measured is None or self.threshold is None:
            return None
        if not math.isfinite(self.measured) or not math.isfinite(self.threshold):
            return None
        if self.direction == AT_MOST:
            return self.threshold - self.measured
        return self.measured - self.threshold

    @property
    def passed(self) -> bool | None:
        """Whether the measurement is on the passing side.

        `None` when there is nothing to compare -- an absent measurement
        or an absent threshold. NOT `False`: "we could not tell" and "it
        failed" are different statements, and this package refuses to
        collapse them anywhere else either.

        A margin of exactly zero PASSES unless `strict`, because that is
        how the gates compare: `>=` and `<=` almost everywhere, and `>`
        for the two fixed net-profit terms. A page that drew either
        boundary the other way would disagree with the pipeline about a
        candidate sitting exactly on the line -- in one direction
        reporting a failure that did not happen, in the other reporting a
        pass that did not.
        """
        margin = self.margin
        if margin is None:
            return None
        return margin > 0.0 if self.strict else margin >= 0.0

    @property
    def margin_share(self) -> float | None:
        """The margin as a fraction of the threshold's own magnitude.

        The number that makes two criteria comparable when their units
        are not: cleared a 0.60 fraction requirement by 0.05, and cleared
        a 5000-unit drawdown ceiling by 400, are both "about 8% of the
        way clear". `None` for a zero threshold, where the question has
        no answer rather than an infinite one.
        """
        margin = self.margin
        if margin is None or not self.threshold:
            return None
        return margin / abs(self.threshold)


def criterion(
    key: str,
    *,
    measured: float | None,
    threshold: float | None,
    direction: str,
    unit: str,
    digits: int = 2,
    strict: bool = False,
) -> Criterion:
    """Build a `Criterion`, refusing an unknown direction.

    Keyword-only and validated because the direction is the field that
    silently inverts a verdict: `AT_MOST` mistyped is not a crash, it is
    a page that reports a breached ceiling as a comfortable pass. A typo
    fails here instead.
    """
    if direction not in (AT_LEAST, AT_MOST):
        raise ValueError(
            f"direction must be {AT_LEAST!r} or {AT_MOST!r}, got {direction!r} -- "
            "an unrecognised direction would silently invert the margin's sign "
            "and turn a breached threshold into a comfortable pass"
        )
    return Criterion(
        key=key,
        measured=measured,
        threshold=threshold,
        direction=direction,
        unit=unit,
        digits=digits,
        strict=strict,
    )
