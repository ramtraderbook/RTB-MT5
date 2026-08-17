from __future__ import annotations

import pytest

from rtb.analytics.professional import (
    ClosedTradeNet,
    ProfessionalStatisticsInput,
    calculate_professional_statistics,
)


def _trades(values: tuple[float, ...], *, prefix: str = "t", unit: str = "USD"):
    return tuple(
        ClosedTradeNet(f"{prefix}{index}", value, unit)
        for index, value in enumerate(values)
    )
def _inputs(**changes: object) -> ProfessionalStatisticsInput:
    values: dict[str, object] = {
        "oos": _trades((10.0, -5.0, 20.0, -5.0)),
        "stressed": _trades((8.0, -7.0, 18.0, -7.0)),
        "in_sample": _trades((20.0, 0.0, 20.0, 0.0), prefix="i"),
        "initial_equity": 100.0,
        "expected_unit": "USD",
        "stress_attested": True,
        "trials_complete": True,
        "prior_dispatched_trial_sharpes": (0.2, None, -0.1),
    }
    values.update(changes)
    return ProfessionalStatisticsInput(**values)  # pyright: ignore[reportArgumentType]
def test_professional_statistics_use_net_paired_trades_and_all_search_cost() -> None:
    result = calculate_professional_statistics(_inputs())
    assert result.metrics is not None
    assert (result.metrics.trades, result.metrics.expectancy,
            result.metrics.stressed_expectancy) == pytest.approx((4, 5.0, 3.0))
    assert result.metrics.max_drawdown_pct == pytest.approx(5 / 110 * 100)
    assert (result.metrics.profit_concentration,
            result.metrics.profitable_quartile_fraction,
            result.metrics.is_degradation) == pytest.approx((2 / 3, 0.5, 0.5))
    assert result.metrics.deflated_sharpe.trial_count == 3
@pytest.mark.parametrize(
    ("change", "reason"),
    [
        ({"oos": _trades((1.0, 2.0), unit="pips")}, "unit"),
        ({"stressed": _trades((1.0, 2.0), prefix="other")}, "pair"),
        ({"oos": _trades((-1.0, -2.0)), "stressed": _trades((-2.0, -3.0))},
         "profit denominator"),
        ({"stress_attested": False}, "stress"),
        ({"trials_complete": False}, "trial"),
    ],
)
def test_professional_statistics_are_inconclusive_for_ambiguous_inputs(change, reason) -> None:
    result = calculate_professional_statistics(_inputs(**change))
    assert result.status == "INCONCLUSIVE"
    assert any(reason in blocker for blocker in result.blockers)


@pytest.mark.parametrize(
    "change",
    [
        # Every source value is finite, but the running equity overflows.
        {"oos": _trades((1e308, 1e308)), "stressed": _trades((1e308, 1e308)),
         "in_sample": _trades((1.0, 2.0), prefix="i")},
        # The IS-minus-OOS degradation numerator overflows.
        {"oos": _trades((-1e308, -1e308, 1e307)),
         "stressed": _trades((-1.0, -1.0, 1.0)),
         "in_sample": _trades((1e308, 1e308), prefix="i"),
         "initial_equity": 1e308},
    ],
)
def test_professional_statistics_refuse_finite_inputs_with_nonfinite_derivations(change) -> None:
    result = calculate_professional_statistics(_inputs(**change))
    assert result.status == "INCONCLUSIVE"
    assert result.metrics is None
    assert any("non-finite" in blocker for blocker in result.blockers)
