"""`rtb.portfolio` -- a read-only, non-invasive library that turns an
approved package's ingested backtest deals into a monthly return series,
aligns N series into a return matrix, and runs a deterministic
minimum-variance selector recommending capital-allocation weights (spec
`portfolio-selection`).

It never executes, places, or mutates trades/orders; it only reads via
`rtb.analytics`/`rtb.storage` and outputs weights + diagnostics."""

from __future__ import annotations

from rtb.portfolio.models import (
    AlignedReturns,
    PortfolioAllocation,
    PortfolioError,
    ReturnSeries,
)
from rtb.portfolio.returns import align_return_matrix, build_return_series
from rtb.portfolio.selector import select_portfolio

__all__ = [
    "AlignedReturns",
    "PortfolioAllocation",
    "PortfolioError",
    "ReturnSeries",
    "align_return_matrix",
    "build_return_series",
    "select_portfolio",
]
