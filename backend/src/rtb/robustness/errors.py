"""`rtb.robustness` error types (Phase 5 slice 1, task 1.1).

Fail-closed contract (spec `monte-carlo-robustness`, requirement
"Fail-Closed on Degraded or Insufficient Deal Input"): degraded
(`pairing_ok=False`), empty, or below-`min_trades` deal input ALWAYS
raises one of these typed errors -- `extract_pnl_series()` never
returns a partial/garbage `PnLSeries`, and `run_monte_carlo()` never
runs over one.
"""

from __future__ import annotations

__all__ = [
    "DegradedInputError",
    "EmptyInputError",
    "InsufficientTradesError",
    "RobustnessError",
    "UnevidencedCapitalError",
]


class RobustnessError(Exception):
    """Base class for every typed error raised by `rtb.robustness`."""


class DegradedInputError(RobustnessError):
    """Raised when `rtb.analytics.pairing.pair_deals()` reports
    `pairing_ok=False` -- at least one deal could not be paired
    unambiguously, so the trade-level P&L series cannot be trusted as
    complete. Never resampled, never silently ignored."""


class EmptyInputError(RobustnessError):
    """Raised when the supplied `deals` sequence itself is empty --
    there is nothing to pair or resample."""


class InsufficientTradesError(RobustnessError):
    """Raised when the number of successfully paired trades is below
    `MonteCarloConfig.min_trades` -- too few trades for the
    distributional statistics to be meaningful."""


class UnevidencedCapitalError(DegradedInputError):
    """Raised when a declared risk policy would be measured against a
    starting capital the deals do not record. The policy's percentages are
    of the frozen starting capital, so the legacy `config.starting_balance`
    fallback is never silently used in its place. A `DegradedInputError`
    subclass, so every existing fail-closed catcher keeps refusing it."""
