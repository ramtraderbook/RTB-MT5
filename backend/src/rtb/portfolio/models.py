"""Frozen, JSON-serializable dataclasses for `rtb.portfolio` (design
`Design: Phase 8d -- skfolio Portfolio Selection over Approved
Packages`).

Every dataclass here exposes `to_dict()` with a FIXED key order (same
pattern as `rtb.analytics.models`) -- the same input always produces the
same `dict`, and therefore the same serialized output.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

__all__ = [
    "AlignedReturns",
    "PortfolioAllocation",
    "PortfolioError",
    "ReturnSeries",
]


class PortfolioError(ValueError):
    """Fail-closed error for every `rtb.portfolio` guard: a missing or
    misplaced deposit deal, an empty monthly breakdown, insufficient
    month-range overlap, a duplicate asset id, a singular/near-singular
    covariance matrix, a degenerate asset/observation count, or a
    non-optimal solver status. Never a silent fallback -- every one of
    these refuses to produce weights at all."""


@dataclass(frozen=True, slots=True)
class ReturnSeries:
    """One asset's densified monthly fractional-return series.

    Covers every calendar month in `[months[0], months[-1]]` with no
    gaps -- an in-window trade-free month is filled `0.0` by
    `build_return_series()` (spec `portfolio-selection`, requirement
    "Monthly return series construction")."""

    asset_id: str
    months: tuple[str, ...]
    returns: tuple[float, ...]

    def __post_init__(self) -> None:
        """Fail-closed boundary guard: EVERY consumer of `ReturnSeries`
        (not just `build_return_series()`'s own densified, sorted output)
        can rely on `PortfolioError` -- never a raw `IndexError`,
        `ValueError`, or `KeyError` -- for a malformed hand-built series
        (empty `months`, a `months`/`returns` length mismatch, or an
        internal month gap/duplicate/out-of-order `months`)."""
        if not self.months:
            raise PortfolioError(
                f"ReturnSeries for asset_id={self.asset_id!r} has empty months"
            )
        if len(self.months) != len(self.returns):
            raise PortfolioError(
                f"ReturnSeries for asset_id={self.asset_id!r}: months length "
                f"({len(self.months)}) != returns length ({len(self.returns)})"
            )
        periods = pd.PeriodIndex(self.months, freq="M")
        expected = pd.period_range(periods[0], periods[-1], freq="M")
        if len(periods) != len(expected) or list(periods) != list(expected):
            raise PortfolioError(
                f"ReturnSeries for asset_id={self.asset_id!r}: months must be sorted, "
                "contiguous, and free of duplicates -- found "
                f"{list(self.months)!r}"
            )

    def to_dict(self) -> dict[str, object]:
        return {
            "asset_id": self.asset_id,
            "months": list(self.months),
            "returns": list(self.returns),
        }


@dataclass(frozen=True, slots=True)
class AlignedReturns:
    """N asset series aligned onto the intersection of their covered
    month ranges: a T×N `matrix` (rows = `months`, columns = `asset_ids`,
    same order as the series `align_return_matrix()` was given -- spec
    `portfolio-selection`, requirement "N-asset return-matrix
    alignment")."""

    asset_ids: tuple[str, ...]
    months: tuple[str, ...]
    matrix: np.ndarray

    def __post_init__(self) -> None:
        """Make the immutability guarantee real, not merely nominal: a
        `frozen` dataclass only blocks reassigning the `matrix` FIELD --
        it does nothing to stop in-place mutation of the ndarray object
        it points at. Flip the array itself read-only (no dataclass
        field is reassigned, so this is compatible with `frozen=True`)."""
        self.matrix.flags.writeable = False

    def to_dict(self) -> dict[str, object]:
        return {
            "asset_ids": list(self.asset_ids),
            "months": list(self.months),
            "matrix": self.matrix.tolist(),
        }


@dataclass(frozen=True, slots=True)
class PortfolioAllocation:
    """The selector's output: per-asset weights (sum to 1, in
    `asset_ids` order) plus variance/volatility/per-asset
    risk-contribution diagnostics (spec `portfolio-selection`,
    requirement "Deterministic minimum-variance weight selection")."""

    asset_ids: tuple[str, ...]
    weights: tuple[float, ...]
    variance: float
    volatility: float
    risk_contributions: tuple[float, ...]
    n_observations: int
    months: tuple[str, ...]

    def to_dict(self) -> dict[str, object]:
        return {
            "asset_ids": list(self.asset_ids),
            "weights": list(self.weights),
            "variance": self.variance,
            "volatility": self.volatility,
            "risk_contributions": list(self.risk_contributions),
            "n_observations": self.n_observations,
            "months": list(self.months),
        }
