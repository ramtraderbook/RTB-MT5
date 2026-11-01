"""The robustness measurements, turned into what a page can draw.

`OUT_OF_SAMPLE_PASSED -> WALK_FORWARD -> SENSITIVITY -> MONTE_CARLO ->
APPROVED_FOR_DEMO`. Each of those stages already had a gate that reduced
it to PASS/FAIL; two of them had a generic aggregate page and the third
had nothing at all. This module builds the view model each one deserves,
because they answer genuinely different questions and a shared
scatter plot flattens them into "here are some numbers".

A FOURTH view lives here now -- `true_walk_forward_view` -- and this
docstring said "three" until it landed. It is deliberately not in the
state chain above: the true walk-forward is a pre-OOS SCREEN inside
`rtb.orchestrator.driver._step_optimized()`, not a `*_PASSED` state with
a gate of its own, so counting these from the state list undercounts by
exactly this one. `rtb.reports_root.PIPELINE_STAGES` is the enumeration
that does not drift.

- WALK-FORWARD asks whether the result holds up ACROSS TIME. Its folds
  are ordered windows, so the reading is a timeline -- which the generic
  grid page cannot draw, because a grid point has no date.
- SENSITIVITY asks whether the result survives MOVING A PARAMETER. It is
  one-at-a-time, so the reading is one degradation curve per parameter
  against the baseline: a plateau is robustness, a cliff is a fit.
- MONTE CARLO asks what the SAME trades could have produced in a
  different order, at a different cost, without some of them. Its reading
  is distributional, and the one comparison that matters is where the
  REAL run sits inside the simulated distribution.

## Every stage carries its criteria, and the criteria carry their margin

See `rtb.reporting.criteria`. A page that reported "60% of folds
profitable" without the campaign's own 60% requirement beside it would
have swapped one omission for another.

## What Monte Carlo cannot show, stated rather than implied

`rtb.robustness.models.MonteCarloResult` carries PERCENTILES and nothing
else -- the engine builds the full simulation matrix, reduces it, and
discards it. So there is no equity cone here and no histogram of final
balances: those would need the matrix, and inventing a curve through four
percentile points would be drawing a distribution nobody measured. The
page says so.

What the percentiles DO support is the comparison the gate itself makes:
the real run's worst drawdown against the simulated drawdown ladder. That
is the reading, and it is the one this page leads with.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from rtb.reporting.criteria import AT_LEAST, AT_MOST, Criterion, criterion
from rtb.reporting.models import RunIdentity
from rtb.walkforward.professional import (
    true_walk_forward_measurements,
    true_walk_forward_verdict,
)

__all__ = [
    "DegradationCurve",
    "DegradationPoint",
    "Fold",
    "MonteCarloView",
    "PercentileBand",
    "SensitivityView",
    "WalkForwardView",
    "monte_carlo_view",
    "sensitivity_view",
    "true_walk_forward_view",
    "walk_forward_view",
]


# --------------------------------------------------------------------------
# walk-forward
# --------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Fold:
    """One walk-forward window and what the strategy did inside it.

    `share_of_total` is this fold's share of the run's GROSS PROFIT --
    the sum of the winning folds only -- and it is deliberately the exact
    quantity `WalkForwardResult.max_fold_profit_share` is the maximum of.
    That is the point: a walk-forward whose entire result came from one
    fold has not shown stability across time, it has shown one good
    month, and the KPI naming that fold and the criterion scoring it must
    be the SAME NUMBER.

    An earlier revision divided by `abs(total_net_profit)` instead, which
    was a different statistic wearing the same label. On the real fold
    set `[+42.1, -88.4, +112.0]` it put `170,5 %` in the "Mayor aporte"
    KPI while the criterion row beside it read `72,7 %` against a 65 %
    ceiling -- two numbers, both called the largest contribution, one of
    them above 100 %.

    `None` for a LOSING fold, and `None` for every fold of a run with no
    winning fold at all. A loss is not a contribution to profit, and a
    substituted `0.0` would read as "this fold contributed nothing",
    which is a different and usually false claim. That also removes the
    inversion the old denominator carried into `concentration_fold`: a
    signed maximum over `[-0.80, -0.10, -0.10]` named the fold that lost
    the LEAST as the largest contributor.
    """

    index: int
    from_date: str
    to_date: str
    net_profit: float
    profit_factor: float | None
    expected_payoff: float | None
    total_trades: int
    max_drawdown: float | None
    max_drawdown_percent: float | None
    share_of_total: float | None

    @property
    def profitable(self) -> bool:
        return self.net_profit > 0.0


@dataclass(frozen=True, slots=True)
class WalkForwardView:
    """A whole walk-forward run, ready to draw.

    `folds` are in window order, which is also time order -- the runner
    generates them chronologically and this preserves it. That ordering
    is the page's whole subject, so it is never re-sorted by result.
    """

    identity: RunIdentity
    folds: tuple[Fold, ...]
    total_net_profit: float
    criteria: tuple[Criterion, ...]
    verdict: str | None = None

    @property
    def profitable_count(self) -> int:
        return sum(1 for fold in self.folds if fold.profitable)

    @property
    def concentration_fold(self) -> Fold | None:
        """The fold carrying the largest share of the gross profit.

        Named on the page because the concentration criterion is about
        THIS fold specifically, and "the run failed on profit share" is a
        far less useful sentence than "one fold produced 78% of the
        result, and it was fold 3".

        `None` when no fold made money -- there is no largest contributor
        to a profit that does not exist, and the gate's own statistic is
        `0.0` in that case for the same reason.
        """
        contributing = [fold for fold in self.folds if fold.share_of_total is not None]
        if not contributing:
            return None
        return max(contributing, key=lambda fold: fold.share_of_total or 0.0)


def _profit_share(net: float, gross_profit: float) -> float | None:
    """One fold's share of the gross profit, or `None` if it has none.

    A losing fold has no share OF PROFIT, and neither does any fold of a
    run that made none. Both are `None` rather than `0.0`: this package
    spends `| None` on exactly this distinction everywhere else, and a
    zero here would read as "contributed nothing to the profit" for a
    fold that lost 400.
    """
    if gross_profit <= 0.0 or net <= 0.0:
        return None
    return net / gross_profit


def walk_forward_view(result: object, config: object, identity: RunIdentity) -> WalkForwardView:
    """Assemble the walk-forward reading from the engine's result and the
    campaign's own config.

    Takes both because a measurement without its threshold is half the
    story, and takes them as the SAME objects the gate was handed so the
    page cannot disagree with the gate about what was required.

    Read by attribute rather than typed, matching
    `rtb.reporting.builders`' own convention: this package may import the
    engines, and does for the builders, but a view model that only ever
    reads five fields does not need to bind to their classes to do it.
    """
    total = _float(getattr(result, "total_net_profit", None)) or 0.0
    # THE SAME DENOMINATOR THE ENGINE USES for `max_fold_profit_share`
    # (`rtb.walkforward.models.build_walk_forward_result`): the sum of the
    # WINNING folds, never the signed total and never its absolute value.
    # Deriving it here rather than reading a field is unavoidable -- the
    # result carries only the maximum, and the page draws every fold --
    # so `test_reporting_gate_agreement.py` pins that the maximum of what
    # this computes equals the field the gate scores.
    gross_profit = sum(
        net
        for net in (
            _float(getattr(item, "net_profit", None)) or 0.0
            for item in getattr(result, "fold_results", ())
        )
        if net > 0.0
    )
    folds = tuple(
        Fold(
            index=getattr(item, "index", position),
            from_date=getattr(item, "from_date", ""),
            to_date=getattr(item, "to_date", ""),
            net_profit=_float(getattr(item, "net_profit", None)) or 0.0,
            profit_factor=_float(getattr(item, "profit_factor", None)) or 0.0,
            expected_payoff=_float(getattr(item, "expected_payoff", None)) or 0.0,
            total_trades=int(getattr(item, "total_trades", 0) or 0),
            max_drawdown=_float(getattr(item, "max_drawdown", None)) or 0.0,
            max_drawdown_percent=_float(getattr(item, "max_drawdown_percent", None)) or 0.0,
            share_of_total=_profit_share(
                _float(getattr(item, "net_profit", None)) or 0.0, gross_profit
            ),
        )
        for position, item in enumerate(getattr(result, "fold_results", ()))
    )

    profitable_fraction = _float(getattr(result, "profitable_fold_fraction", None))
    criteria = (
        criterion(
            "wf_c_profitable_fraction",
            measured=profitable_fraction,
            threshold=_float(getattr(config, "min_profitable_fold_fraction", None)),
            direction=AT_LEAST,
            unit="fraction",
        ),
        criterion(
            "wf_c_profit_share",
            measured=_float(getattr(result, "max_fold_profit_share", None)),
            threshold=_float(getattr(config, "max_fold_profit_share", None)),
            direction=AT_MOST,
            unit="fraction",
        ),
        # THE FIXED TERM, and it is fixed in the strongest sense: every
        # criterion `walk_forward_criterion()` can build carries
        # `total_net_profit > 0`, and no campaign can configure it away.
        # Omitting it rendered a green "cumple 3/3" for folds netting
        # [+10, +10, +10, -40] -- profitable fraction 0.75, concentration
        # 0.33, both comfortably clear -- on a run the gate REJECTED.
        #
        # STRICT: a run netting exactly 0.00 is rejected.
        criterion(
            "wf_c_total_net",
            measured=total,
            threshold=0.0,
            direction=AT_LEAST,
            unit="currency",
            strict=True,
        ),
        # NO THRESHOLD, and shown anyway. Two different reasons, and both
        # matter for reading the panel:
        #
        # `wf_c_min_trades` HAS a configured floor, but the runner raises
        # `InsufficientFoldTradesError` before a below-floor fold can
        # reach a result -- so no result that reaches this page can fail
        # it, and scoring an unfailable condition inflates the tally with
        # a guaranteed pass. The floor is stated in the copy instead.
        #
        # Nothing gates on the worst fold's own result at all, but "the
        # worst window lost 400" is one of the few numbers that changes an
        # operator's mind about a run that passed every gate.
        criterion(
            "wf_c_min_trades",
            measured=float(min((fold.total_trades for fold in folds), default=0)),
            threshold=None,
            direction=AT_LEAST,
            unit="count",
            digits=0,
        ),
        criterion(
            "wf_c_worst_fold",
            measured=_float(getattr(result, "worst_fold_net_profit", None)),
            threshold=None,
            direction=AT_LEAST,
            unit="currency",
        ),
    )
    return WalkForwardView(
        identity=identity, folds=folds, total_net_profit=total, criteria=criteria
    )


def true_walk_forward_view(
    result: object, config: object, identity: RunIdentity
) -> WalkForwardView:
    measured = true_walk_forward_measurements(result)  # type: ignore[arg-type]
    largest_profit = max(
        (
            fold.forward_metrics.net_profit  # type: ignore[attr-defined]
            for fold in getattr(result, "folds", ())
            if fold.forward_metrics.net_profit > 0  # type: ignore[attr-defined]
        ),
        default=0.0,
    )
    folds = tuple(
        Fold(
            index=fold.window.index,
            from_date=fold.window.validation_from,
            to_date=fold.window.validation_to,
            net_profit=fold.forward_metrics.net_profit,
            profit_factor=None,
            expected_payoff=None,
            total_trades=fold.forward_metrics.total_trades,
            max_drawdown=None,
            max_drawdown_percent=None,
            share_of_total=(
                (fold.forward_metrics.net_profit / largest_profit)
                * measured.max_forward_profit_share
                if fold.forward_metrics.net_profit > 0 and largest_profit > 0
                else None
            ),
        )
        for fold in getattr(result, "folds", ())
    )
    criteria = (
        criterion(
            "twf_c_total_net",
            measured=measured.total_forward_net_profit,
            threshold=0.0,
            direction=AT_LEAST,
            unit="currency",
            strict=True,
        ),
        criterion(
            "twf_c_profitable_fraction",
            measured=measured.profitable_forward_fraction,
            threshold=getattr(config, "min_profitable_fold_fraction", None),
            direction=AT_LEAST,
            unit="fraction",
        ),
        criterion(
            "twf_c_profit_share",
            measured=measured.max_forward_profit_share,
            threshold=getattr(config, "max_fold_profit_share", None),
            direction=AT_MOST,
            unit="fraction",
        ),
        criterion(
            "twf_c_min_trades",
            measured=float(measured.minimum_forward_trades),
            threshold=float(getattr(config, "min_trades_per_forward_window", 0)),
            direction=AT_LEAST,
            unit="count",
            digits=0,
        ),
    )
    verdict = true_walk_forward_verdict(result, config)  # type: ignore[arg-type]
    return WalkForwardView(identity, folds, measured.total_forward_net_profit, criteria, verdict)


# --------------------------------------------------------------------------
# sensitivity
# --------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class DegradationPoint:
    """One step away from the baseline along one parameter."""

    offset: int

    value: str | None
    """The parameter's value at this point, as TEXT.

    `GridPoint.params` is a `Mapping[str, object]`: an EA input can be an
    int, a float, a bool or a string, and the sweep does not narrow it.
    So this is `str()` of whatever the grid held, not a number -- it is
    an input the operator declared, never a measurement, and rendering it
    verbatim beats localising a value they typed. `None` when the point's
    own parameter is absent from its params map.
    """

    net_profit: float
    profit_factor: float
    total_trades: int
    max_drawdown: float
    degradation: float | None
    """How far this point fell from the baseline, as a fraction.

    `0.2` means it kept 80% of the baseline's result. Negative means it
    did BETTER than the baseline, which happens and is worth seeing:
    a sweep whose neighbours all beat the centre is telling you the
    optimizer stopped early, not that the strategy is robust.

    `None` when the baseline made no money -- degradation from zero is
    not a proportion, and this package does not invent one.
    """


@dataclass(frozen=True, slots=True)
class DegradationCurve:
    """One parameter, swept one step at a time around the baseline.

    THE UNIT OF THE SENSITIVITY PAGE. A flat curve is robustness; a cliff
    on one side is a boundary the optimizer parked against; a spike at
    the centre is a fit to the sample. None of those three is visible in
    a list sorted by result, which is what the generic aggregate page
    drew.
    """

    param_name: str
    points: tuple[DegradationPoint, ...]

    @property
    def worst(self) -> DegradationPoint | None:
        if not self.points:
            return None
        return min(self.points, key=lambda point: point.net_profit)


@dataclass(frozen=True, slots=True)
class SensitivityView:
    identity: RunIdentity
    baseline_net_profit: float
    curves: tuple[DegradationCurve, ...]
    criteria: tuple[Criterion, ...]

    measured_count: int = 0
    """Every backtest the sweep dispatched, INCLUDING the baseline.

    READ FROM THE ENGINE'S OWN `n_points` when it has one, falling back
    to `len(point_results)` when it does not -- the two agree for every
    result `build_sensitivity_result` produces, and the fallback exists
    for the namespaces the tests build. An earlier draft of this
    docstring said "never derived", which the fallback on the very next
    line made false. The baseline is
    a full measured run -- the engine dispatched it and every degradation
    on the page is measured against it -- but it belongs to no
    parameter's curve, so summing the curve points reported the reference
    three-point grid as 2 under a KPI labelled "Puntos medidos".

    Deriving it as `sum(curve points) + 1` would have been the same
    number by a worse route: on an EMPTY result it claims one measurement
    that never happened.
    """

    profile_evidence_json: str | None = None

    @property
    def curve_point_count(self) -> int:
        """The perturbed points only -- what the curves actually draw.

        Deliberately NOT in the payload: no page reads it, and an emitted
        key nothing consumes is the defect this property was flagged for
        in the first place. It exists so the distinction it names --
        `measured_count` counts dispatched backtests, this counts curve
        points, and they differ by exactly the baseline -- is stated once
        in code and pinned by a test rather than living in a comment.
        """
        return sum(len(curve.points) for curve in self.curves)


def sensitivity_view(
    result: object, config: object, identity: RunIdentity, *,
    profile_evidence_json: str | None = None,
) -> SensitivityView:
    """Assemble the sensitivity reading, grouped BY PARAMETER.

    The engine emits a flat point list with a `param_name` on each; the
    page needs one curve per parameter, ordered by offset. Grouping here
    rather than in JavaScript keeps the ordering testable and keeps the
    page a renderer.
    """
    baseline = _float(getattr(result, "baseline_net_profit", None)) or 0.0
    grid_points = {
        getattr(point, "index", position): point
        for position, point in enumerate(getattr(result, "grid_points", ()))
    }

    by_param: dict[str, list[DegradationPoint]] = {}
    for position, item in enumerate(getattr(result, "point_results", ())):
        name = getattr(item, "param_name", None)
        # THE BASELINE POINT BELONGS TO NO CURVE. It carries
        # `param_name is None` because it moved nothing, and adding it to
        # every curve would draw the same point five times and make each
        # sweep look one step wider than it is.
        if not name:
            continue
        net = _float(getattr(item, "net_profit", None)) or 0.0
        grid_point = grid_points.get(getattr(item, "index", position))
        params = getattr(grid_point, "params", {}) if grid_point is not None else {}
        by_param.setdefault(name, []).append(
            DegradationPoint(
                offset=int(getattr(item, "offset", 0) or 0),
                value=str(params[name]) if name in params else None,
                net_profit=net,
                profit_factor=_float(getattr(item, "profit_factor", None)) or 0.0,
                total_trades=int(getattr(item, "total_trades", 0) or 0),
                max_drawdown=_float(getattr(item, "max_drawdown", None)) or 0.0,
                degradation=((baseline - net) / baseline) if baseline > 0.0 else None,
            )
        )

    curves = tuple(
        DegradationCurve(
            param_name=name,
            points=tuple(sorted(points, key=lambda point: point.offset)),
        )
        for name, points in by_param.items()
    )

    criteria = (
        # THE FIXED TERM. `sensitivity_criterion()` carries
        # `baseline_net_profit > 0` in every criterion it can build and no
        # campaign can configure it away. Omitting it produced a green
        # "cumple" for a baseline that LOST money: with `baseline <= 0`
        # every point's degradation is `None`, so the one row that might
        # have hinted at trouble carried no verdict, and the panel scored a
        # clean sweep on a candidate the gate rejected.
        #
        # STRICT: a baseline netting exactly 0.00 is rejected.
        criterion(
            "sn_c_baseline_profit",
            measured=baseline,
            threshold=0.0,
            direction=AT_LEAST,
            unit="currency",
            strict=True,
        ),
        criterion(
            "sn_c_robust_fraction",
            measured=_float(getattr(result, "robust_point_fraction", None)),
            threshold=_float(getattr(config, "min_robust_point_fraction", None)),
            direction=AT_LEAST,
            unit="fraction",
        ),
        # NO THRESHOLD, and this one is the interesting case: the config
        # HAS `max_neighbor_profit_degradation`, but the gate never
        # applies it to the WORST point. It feeds
        # `SensitivityResult.robust_point_fraction`, which is the FRACTION
        # of neighbours inside the band -- the criterion above. Scoring
        # the worst point against that same number failed the panel in
        # the opposite direction from the omissions above: nine points at
        # 10% and one at 90% gives a robust fraction of 0.9, which the
        # gate PASSES, while this row read "no cumple" and painted the
        # whole stage amber.
        #
        # It stays on the page because it is a real and useful number.
        # The band it is measured against is named in the copy.
        criterion(
            "sn_c_degradation",
            measured=_worst_degradation(curves),
            threshold=None,
            direction=AT_MOST,
            unit="fraction",
        ),
        # Unfailable for the same reason as `wf_c_min_trades`: the runner
        # raises before a below-floor point can reach a result.
        criterion(
            "sn_c_min_trades",
            measured=float(
                min(
                    (point.total_trades for curve in curves for point in curve.points),
                    default=0,
                )
            ),
            threshold=None,
            direction=AT_LEAST,
            unit="count",
            digits=0,
        ),
        criterion(
            "sn_c_worst_point",
            measured=_float(getattr(result, "worst_point_net_profit", None)),
            threshold=None,
            direction=AT_LEAST,
            unit="currency",
        ),
    )
    policy = getattr(config, "criterion", None)
    if policy is not None:
        from rtb.sensitivity.profile_config import distribution_statistics

        stats = distribution_statistics(result)
        fraction, median, p25 = stats if stats is not None else (None, None, None)
        evidence = (() if stats is not None else (
            criterion("sn_c_distribution_available", measured=0.0, threshold=1.0,
                      direction=AT_LEAST, unit="count", digits=0),
        ))
        criteria = (criteria[0], *evidence,
                    criterion("sn_c_profitable_fraction", measured=fraction,
                              threshold=policy.min_profitable_neighbor_fraction,
                              direction=AT_LEAST, unit="fraction"),
                    criterion("sn_c_median_retention", measured=median,
                              threshold=baseline * policy.min_median_retention,
                              direction=AT_LEAST, unit="currency"),
                    criterion("sn_c_p25_profit", measured=p25, threshold=0.0,
                              direction=AT_LEAST, unit="currency", strict=True),
                    *criteria[2:])
    return SensitivityView(
        identity=identity,
        baseline_net_profit=baseline,
        profile_evidence_json=profile_evidence_json,
        curves=curves,
        criteria=criteria,
        measured_count=int(
            getattr(result, "n_points", None) or len(tuple(getattr(result, "point_results", ())))
        ),
    )


def _worst_degradation(curves: tuple[DegradationCurve, ...]) -> float | None:
    """The deepest fall from the baseline anywhere in the sweep.

    `None` when no point has a measurable degradation, which is the
    baseline-made-no-money case. Reported rather than defaulted to zero:
    zero would claim every neighbour matched the baseline exactly.
    """
    values = [
        point.degradation
        for curve in curves
        for point in curve.points
        if point.degradation is not None
    ]
    return max(values) if values else None


# --------------------------------------------------------------------------
# monte carlo
# --------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class PercentileBand:
    """A distribution reduced to named percentiles, plus where the REAL
    run landed in it.

    `observed` is the actual measured value from the backtest that fed
    the simulation. It is the whole point of the band: a simulated
    drawdown ladder is context, and the question is whether the run the
    operator is holding sits in the ordinary middle of it or out at the
    tail the campaign said it would not tolerate.

    `None` when the caller had nothing to place -- the profit band has no
    observed counterpart unless the caller supplies the run's own net.
    """

    key: str
    unit: str
    digits: int
    points: tuple[tuple[str, float], ...]
    observed: float | None

    @property
    def observed_percentile_label(self) -> str | None:
        """The highest declared percentile the observed value clears.

        Deliberately a LABEL rather than an interpolated percentile. Four
        points do not define a distribution, and reporting "the real
        drawdown is at the 87th percentile" would be a precision the
        input cannot support -- the honest statement is "it is past p80
        and short of p90".
        """
        if self.observed is None:
            return None
        cleared: str | None = None
        for label, value in self.points:
            if self.observed >= value:
                cleared = label
        return cleared


@dataclass(frozen=True, slots=True)
class MonteCarloView:
    """A Monte Carlo run, reduced to what its result actually carries.

    NO EQUITY CONE AND NO HISTOGRAM, and that is a property of the input
    rather than of this page. `MonteCarloResult` keeps percentiles; the
    engine builds the full simulation matrix and discards it. Drawing a
    curve through four percentile points would be a distribution nobody
    measured, so the page states the absence instead.
    """

    identity: RunIdentity
    n_simulations: int
    seed: int
    methods: tuple[str, ...]
    starting_balance: float
    drawdown: PercentileBand
    profit: PercentileBand
    losing_streak: PercentileBand
    expectancy_low: float
    expectancy_mid: float
    expectancy_high: float
    risk_of_ruin: float
    prob_end_negative: float
    ruin_threshold_pct: float
    criteria: tuple[Criterion, ...]
    # True when the campaign pinned a declared risk policy: the policy rows
    # decide and the observed-versus-p90 reading is context only.
    policy_declared: bool = False
    # The stored result's declared cost-stress record (T3b), copied verbatim:
    # declaration, bound instrument facts, coverage and limitations. None for a
    # run with no declared stress. Never recomputed here.
    cost_stress: dict[str, object] | None = None
    # T4.2, copied verbatim from the stored result and the frozen pin, never
    # recomputed: the versioned metric distribution (None for an older
    # result, which renders "not recorded"), the frozen risk policy, and the
    # account currency evidenced by the bound profile's cost facts (None
    # when nothing evidences it -- never a generic default).
    distribution: dict[str, object] | None = None
    risk_policy: dict[str, object] | None = None
    currency: str | None = None

    @property
    def expectancy_crosses_zero(self) -> bool:
        """Whether the simulated expectancy interval contains zero.

        The same conclusion `rtb.reporting.significance` draws about the
        hit rate, on a different estimate: an interval spanning zero says
        a reordering of these same trades could plausibly have produced
        no edge at all.
        """
        return self.expectancy_low <= 0.0 <= self.expectancy_high

    @property
    def expectancy_verdict(self) -> str:
        """Where the whole interval sits relative to zero: `above`,
        `crosses` or `below`.

        THREE VALUES, because there are three cases and a boolean can
        only carry two. `expectancy_crosses_zero` alone shipped for one
        review round with the page branching on it directly, which made
        an interval lying ENTIRELY BELOW zero take the same branch as one
        lying entirely above it: `[-2.40, -0.20]` does not contain zero,
        so `crosses` was `False`, so the page printed "el intervalo queda
        por encima del cero" in green. The worst kind of wrong -- a
        confident false statement in the flattering direction, on a
        measurement the operator cannot check without re-running the
        simulation.

        Reachable in ordinary use: the `cost` method subtracts a
        per-trade cost plus uniform slippage from every trade, so a thin
        positive real edge simulates negative.
        """
        if self.expectancy_crosses_zero:
            return "crosses"
        return "above" if self.expectancy_low > 0.0 else "below"

    @property
    def drawdown_verdict(self) -> str:
        """Whether the real drawdown broke the rung the GATE refuses on:
        `absent`, `within` or `beyond`.

        DERIVED FROM THE CRITERION, never re-compared. The page used to
        decide its own tone from `observed_percentile_label`, and the two
        disagree on the boundary: the label is inclusive (`observed >=
        rung`) while the gate is `real_max_drawdown <= dd_p90`. At
        exactly `dd_p90` that painted the panel amber and printed
        "supera el p90" directly above a criteria row reading `cumple`
        with a 0,00 margin -- the page contradicting the gate AND itself,
        on the one boundary the whole correction round existed to close.

        Reading the criterion's own `passed` makes a second disagreement
        unrepresentable rather than merely fixed. `absent` is its own
        value because "nobody supplied the real drawdown" is not
        "the real drawdown was ordinary": `real_max_drawdown` is
        optional on this view, and collapsing `None` into the calm branch
        is the same two-branches-for-three-cases error as the expectancy
        flag above.
        """
        if self.drawdown.observed is None:
            return "absent"
        if self.policy_declared:
            # Context only under a declared policy: the same inclusive
            # reading the legacy gate used, describing the run, not deciding it.
            rung = next((value for label, value in self.drawdown.points if label == "p90"), None)
            if rung is None:
                return "absent"
            return "within" if self.drawdown.observed <= rung else "beyond"
        passed = next(
            (item.passed for item in self.criteria if item.key == "mc_c_real_vs_p90"),
            None,
        )
        if passed is None:
            return "absent"
        return "within" if passed else "beyond"


def monte_carlo_view(
    result: object,
    config: object,
    identity: RunIdentity,
    *,
    real_max_drawdown: float | None = None,
    real_net_profit: float | None = None,
) -> MonteCarloView:
    """Assemble the Monte Carlo reading.

    `real_max_drawdown` is the measured drawdown of the run the
    simulation was built from, and it is what the gate itself compares
    against the simulated ladder. Optional because a caller may not hold
    it, in which case the band renders without its marker rather than
    against a fabricated one.
    """
    drawdown = PercentileBand(
        key="mc_band_drawdown",
        unit="currency",
        digits=2,
        points=(
            ("p50", _float(getattr(result, "dd_p50", None)) or 0.0),
            ("p80", _float(getattr(result, "dd_p80", None)) or 0.0),
            ("p90", _float(getattr(result, "dd_p90", None)) or 0.0),
            ("p95", _float(getattr(result, "dd_p95", None)) or 0.0),
        ),
        observed=_float(real_max_drawdown),
    )
    profit = PercentileBand(
        key="mc_band_profit",
        unit="currency",
        digits=2,
        points=(
            ("p10", _float(getattr(result, "profit_p10", None)) or 0.0),
            ("p50", _float(getattr(result, "profit_p50", None)) or 0.0),
            ("p90", _float(getattr(result, "profit_p90", None)) or 0.0),
        ),
        observed=_float(real_net_profit),
    )
    streak = PercentileBand(
        key="mc_band_streak",
        unit="count",
        digits=0,
        points=(
            ("p50", _float(getattr(result, "losing_streak_p50", None)) or 0.0),
            ("p90", _float(getattr(result, "losing_streak_p90", None)) or 0.0),
            ("max", float(getattr(result, "losing_streak_max", 0) or 0)),
        ),
        observed=None,
    )

    ruin = _float(getattr(result, "risk_of_ruin", None)) or 0.0
    policy = getattr(config, "risk_policy", None)
    if policy is not None:
        criteria = _policy_criteria(result, policy, real_max_drawdown, ruin)
        return _monte_carlo_view(
            result, config, identity, drawdown, profit, streak, ruin, criteria,
            policy_declared=True,
        )
    criteria = (
        # THE GATE'S OWN COMPARISON, and it is p90, not p95.
        # `default_monte_carlo_criterion` is `real_max_drawdown <=
        # result.dd_p90`, and `rtb.orchestrator.driver` installs it by
        # omission -- it passes no `criterion=` at all. This row read
        # `dd_p95` for one review round: on the reference numbers
        # (p90 = 208, p95 = 241, real = 215.10) it printed `cumple` with
        # a +25.90 margin for the exact comparison that had rejected the
        # candidate, three centimetres below a headline correctly reading
        # "el drawdown real supera el p90 simulado". The page contradicted
        # itself and the gate at the same time.
        criterion(
            "mc_c_real_vs_p90",
            measured=_float(real_max_drawdown),
            threshold=_float(getattr(result, "dd_p90", None)),
            direction=AT_MOST,
            unit="currency",
        ),
        # NO THRESHOLD, and the config HAS one. The ruin ceiling is
        # OPT-IN: it applies only when a caller passes
        # `monte_carlo_criterion_with_ruin_ceiling(...)`, and the driver
        # does not. Scoring the config's ceiling anyway would fail the
        # panel on a stage the pipeline passed -- the same wrong
        # direction `sn_c_degradation` was scored in. The ceiling the
        # campaign declared is named in the copy so the number still has
        # a reference.
        criterion(
            "mc_c_risk_of_ruin",
            measured=ruin,
            threshold=None,
            direction=AT_MOST,
            unit="fraction",
            digits=4,
        ),
        criterion(
            "mc_c_prob_negative",
            measured=_float(getattr(result, "prob_end_negative", None)),
            threshold=None,
            direction=AT_MOST,
            unit="fraction",
            digits=4,
        ),
        criterion(
            "mc_c_simulations",
            measured=float(getattr(result, "n_simulations", 0) or 0),
            threshold=None,
            direction=AT_LEAST,
            unit="count",
            digits=0,
        ),
    )
    return _monte_carlo_view(result, config, identity, drawdown, profit, streak, ruin, criteria)


def _policy_criteria(
    result: object, policy: object, real_max_drawdown: float | None, ruin: float
) -> tuple[Criterion, ...]:
    """The rows a declared risk policy is judged on, restating
    `rtb.campaign.montecarlo_gate.evaluate_monte_carlo_policy` exactly:
    budget and P10 floor as cash on the result's own starting capital, both
    inclusive, and ruin frequency as a fraction. The observed-versus-p90 row
    stays as context with no threshold, so it can no longer decide."""
    capital = _float(getattr(result, "starting_balance", None))
    percentile = policy.drawdown_percentile
    rows = [
        criterion(
            "mc_c_policy_drawdown",
            measured=_float(getattr(result, f"dd_p{percentile}", None)),
            threshold=None if capital is None else policy.max_drawdown_pct / 100.0 * capital,
            direction=AT_MOST,
            unit="currency",
        ),
        criterion(
            "mc_c_policy_profit_p10",
            measured=_float(getattr(result, "profit_p10", None)),
            threshold=None if capital is None else policy.min_profit_p10_pct / 100.0 * capital,
            direction=AT_LEAST,
            unit="currency",
        ),
    ]
    if policy.ruin_enabled:
        rows.append(criterion(
            "mc_c_policy_ruin_frequency",
            measured=ruin,
            threshold=float(policy.ruin_max_frequency_pct) / 100.0,
            direction=AT_MOST,
            unit="fraction",
            digits=4,
        ))
    else:
        rows.append(criterion(
            "mc_c_risk_of_ruin", measured=ruin, threshold=None, direction=AT_MOST,
            unit="fraction", digits=4,
        ))
    rows += [
        criterion(
            "mc_c_real_vs_p90", measured=_float(real_max_drawdown), threshold=None,
            direction=AT_MOST, unit="currency",
        ),
        criterion(
            "mc_c_prob_negative",
            measured=_float(getattr(result, "prob_end_negative", None)),
            threshold=None, direction=AT_MOST, unit="fraction", digits=4,
        ),
        criterion(
            "mc_c_simulations",
            measured=float(getattr(result, "n_simulations", 0) or 0),
            threshold=None, direction=AT_LEAST, unit="count", digits=0,
        ),
    ]
    return tuple(rows)


def _monte_carlo_view(
    result: object,
    config: object,
    identity: RunIdentity,
    drawdown: PercentileBand,
    profit: PercentileBand,
    streak: PercentileBand,
    ruin: float,
    criteria: tuple[Criterion, ...],
    *,
    policy_declared: bool = False,
) -> MonteCarloView:
    return MonteCarloView(
        identity=identity,
        n_simulations=int(getattr(result, "n_simulations", 0) or 0),
        seed=int(getattr(result, "seed", 0) or 0),
        methods=tuple(getattr(result, "methods", ()) or ()),
        starting_balance=_float(getattr(result, "starting_balance", None)) or 0.0,
        drawdown=drawdown,
        profit=profit,
        losing_streak=streak,
        expectancy_low=_float(getattr(result, "expectancy_ci_low", None)) or 0.0,
        expectancy_mid=_float(getattr(result, "expectancy_ci_mid", None)) or 0.0,
        expectancy_high=_float(getattr(result, "expectancy_ci_high", None)) or 0.0,
        risk_of_ruin=ruin,
        prob_end_negative=_float(getattr(result, "prob_end_negative", None)) or 0.0,
        ruin_threshold_pct=_float(getattr(config, "ruin_threshold_pct", None)) or 0.0,
        criteria=criteria,
        policy_declared=policy_declared,
        cost_stress=getattr(result, "cost_stress", None),
        distribution=getattr(result, "distribution", None),
        risk_policy=_policy_document(getattr(config, "risk_policy", None)),
        currency=_evidenced_currency(getattr(result, "cost_stress", None)),
    )


def _policy_document(policy: object) -> dict[str, object] | None:
    """The frozen risk policy as stored values, or None when none was declared."""
    if policy is None:
        return None
    return {
        name: getattr(policy, name)
        for name in (
            "version",
            "max_drawdown_pct",
            "drawdown_percentile",
            "min_profit_p10_pct",
            "ruin_enabled",
            "ruin_critical_loss_pct",
            "ruin_max_frequency_pct",
        )
    }


def _evidenced_currency(cost_stress: object) -> str | None:
    """The account currency recorded with the bound profile facts, if any."""
    if not isinstance(cost_stress, dict):
        return None
    instrument = cost_stress.get("instrument")
    currency = instrument.get("account_currency") if isinstance(instrument, dict) else None
    return currency if isinstance(currency, str) and currency.strip() else None


def _float(value: object) -> float | None:
    """A finite float, or `None`.

    Every engine field passes through here rather than being cast at the
    call site, because a non-finite value reaching the page is refused by
    `embed_json(allow_nan=False)` and costs the WHOLE report -- the same
    failure a cost overflow already caused once in this package.
    """
    if value is None or isinstance(value, bool):
        return None
    if not isinstance(value, int | float):
        return None
    number = float(value)
    return number if math.isfinite(number) else None
