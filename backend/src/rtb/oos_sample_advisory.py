"""Will the final OOS window hold enough trades to be conclusive? (advisory only)

The professional OOS promotion requires the 95% Wald interval of the NET hit
rate to sit entirely above the breakeven hit rate `1 / (1 + payoff)`. This
leaf estimates, from in-sample evidence that already exists, how many trades
that would take and how many trades the OOS window is likely to produce:

- expected OOS trades = IS trades x (OOS days / IS days);
- trades needed       = ceil(z^2 * p * (1 - p) / margin^2), where p is the IS
  net hit rate and margin = p - breakeven (both from IS net results), raised
  to the normal-approximation floor (n*p >= 5 and n*(1-p) >= 5).

It is ADVISORY and never a gate: it does not stop, ask, dispatch or change a
verdict. The in-sample window is the optimized one, so its edge is usually
optimistic and the trades it says are needed are a LOWER bound. Trades are
treated as independent, as the gate itself does.

A root-level leaf: stdlib only, no `rtb` import, so `rtb.api` and
`rtb.reporting` can both use it.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date

Z_95 = 1.959963984540054
NORMAL_APPROXIMATION_MINIMUM_COUNT = 5

LIKELY_CONCLUSIVE = "likely_conclusive"
LIKELY_INCONCLUSIVE = "likely_inconclusive"
NO_IN_SAMPLE_EDGE = "no_in_sample_edge"
UNAVAILABLE = "unavailable"

__all__ = [
    "LIKELY_CONCLUSIVE",
    "LIKELY_INCONCLUSIVE",
    "NO_IN_SAMPLE_EDGE",
    "UNAVAILABLE",
    "OOSSampleAdvisory",
    "advise_oos_sample",
]


@dataclass(frozen=True, slots=True)
class OOSSampleAdvisory:
    status: str
    in_sample_trades: int
    in_sample_days: int | None
    oos_days: int | None
    expected_oos_trades: float | None
    trades_needed: int | None
    in_sample_net_hit_rate_percent: float | None
    breakeven_hit_rate_percent: float | None
    caveat: str = (
        "Estimate from the optimized in-sample window: usually optimistic, so the trades "
        "needed are a lower bound. Advisory only; it never changes a verdict."
    )

    def to_dict(self) -> dict[str, object]:
        return {field: getattr(self, field) for field in self.__dataclass_fields__}


def _ceil(value: float) -> int:
    """Ceiling that ignores float noise (5 / 0.1 is 50.000000000004)."""
    return math.ceil(value - 1e-9)


def _days(start: date | None, end: date | None) -> int | None:
    if start is None or end is None:
        return None
    days = (end - start).days
    return days if days > 0 else None


def advise_oos_sample(
    in_sample_net_results: Sequence[float],
    *,
    in_sample_start: date | None,
    in_sample_end: date | None,
    oos_start: date | None,
    oos_end: date | None,
) -> OOSSampleAdvisory:
    """Estimate expected vs needed OOS trades from in-sample per-trade NET results."""
    nets = [float(value) for value in in_sample_net_results]
    trades = len(nets)
    is_days = _days(in_sample_start, in_sample_end)
    oos_days = _days(oos_start, oos_end)

    def result(status: str, **values: object) -> OOSSampleAdvisory:
        base = dict(
            in_sample_trades=trades, in_sample_days=is_days, oos_days=oos_days,
            expected_oos_trades=None, trades_needed=None,
            in_sample_net_hit_rate_percent=None, breakeven_hit_rate_percent=None,
        )
        base.update(values)
        return OOSSampleAdvisory(status=status, **base)

    if trades == 0 or any(not math.isfinite(value) for value in nets):
        return result(UNAVAILABLE)
    wins = [value for value in nets if value > 0]
    losses = [value for value in nets if value < 0]
    expected = None
    if is_days is not None and oos_days is not None:
        expected = trades * oos_days / is_days
    if not wins or not losses:
        return result(UNAVAILABLE, expected_oos_trades=expected)
    p = len(wins) / trades
    payoff = (sum(wins) / len(wins)) / abs(sum(losses) / len(losses))
    breakeven = 1.0 / (1.0 + payoff)
    common = dict(
        expected_oos_trades=expected,
        in_sample_net_hit_rate_percent=100.0 * p,
        breakeven_hit_rate_percent=100.0 * breakeven,
    )
    margin = p - breakeven
    if margin <= 0:
        return result(NO_IN_SAMPLE_EDGE, **common)
    needed = _ceil(Z_95**2 * p * (1.0 - p) / margin**2)
    floor = _ceil(NORMAL_APPROXIMATION_MINIMUM_COUNT / min(p, 1.0 - p))
    needed = max(needed, floor)
    if expected is None:
        return result(UNAVAILABLE, trades_needed=needed, **common)
    status = LIKELY_CONCLUSIVE if expected >= needed else LIKELY_INCONCLUSIVE
    return result(status, trades_needed=needed, **common)
