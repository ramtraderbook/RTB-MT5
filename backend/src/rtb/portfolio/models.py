"""Frozen, JSON-serializable dataclasses for `rtb.portfolio` (design
`Design: Phase 8d -- skfolio Portfolio Selection over Approved
Packages`).

Every dataclass here exposes `to_dict()` with a FIXED key order (same
pattern as `rtb.analytics.models`) -- the same input always produces the
same `dict`, and therefore the same serialized output.
"""

from __future__ import annotations

import math
import numbers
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
    "Monthly return series construction").

    `months` is CANONICALIZED on construction to `'YYYY-MM'` strings (see
    `__post_init__`), so the stored value is always exactly the key
    `align_return_matrix()` looks it up by."""

    asset_id: str
    months: tuple[str, ...]
    returns: tuple[float, ...]
    clock: str | None = None

    def __post_init__(self) -> None:
        """Fail-closed boundary guard: EVERY consumer of `ReturnSeries`
        (not just `build_return_series()`'s own densified, sorted output)
        can rely on `PortfolioError` -- never a raw `IndexError`,
        `ValueError`, or `KeyError` -- for a malformed hand-built series
        (empty `months`, a `months`/`returns` length mismatch, an
        internal month gap/duplicate/out-of-order `months`, a `months`
        entry that is not parseable as a calendar month at all, or a
        `returns` entry that is not a finite real number).

        Also CANONICALIZES `months` to `'YYYY-MM'` (FIX B1). The
        validation below compares parsed `pandas.Period`s, so a
        Period-EQUIVALENT but differently-spelled input (`'2025-01-01'`,
        `'Jan 2025'`, a `pandas.Period` object) used to be accepted here
        and then stored verbatim -- after which `align_return_matrix()`
        looked the month up by its own canonical `'YYYY-MM'` key and died
        with a bare `KeyError: '2025-01'`. Rewriting the accepted value
        to its canonical spelling deletes that entire mismatch class at
        the boundary instead of patching the lookup downstream."""
        if self.clock not in (None, 'utc', 'broker_server_naive_unknown_offset'):
            raise PortfolioError('return series clock is unsupported')
        if not self.months:
            raise PortfolioError(
                f"ReturnSeries for asset_id={self.asset_id!r} has empty months"
            )
        if len(self.months) != len(self.returns):
            raise PortfolioError(
                f"ReturnSeries for asset_id={self.asset_id!r}: months length "
                f"({len(self.months)}) != returns length ({len(self.returns)})"
            )
        # phase-8-round2 FIX B1: the boundary promise above was
        # implemented for `months` only -- `returns` was never checked at
        # all. A `str` entry escaped as a RAW `ValueError: could not
        # convert string to float: 'bad'` from
        # `align_return_matrix()`'s `matrix[row, column] = lookup[month]`
        # assignment, and `None`/NaN/inf were accepted outright and
        # aligned into the matrix. NaN/inf happened to be caught further
        # downstream by `select_portfolio()`'s `np.isfinite` guard, so no
        # wrong NUMBER ever escaped -- but a documented boundary that
        # relies on a guard three modules away is not a boundary. Checked
        # here, where the object claiming the contract is built, exactly
        # as `months` already is.
        #
        # `bool` is deliberately NOT numeric: `True`/`False` are an
        # `int` subclass and would silently align as `1.0`/`0.0`, i.e. a
        # 100%/0% monthly return, which is never what a caller meant.
        for index, value in enumerate(self.returns):
            if isinstance(value, bool | np.bool_) or not isinstance(value, numbers.Real):
                raise PortfolioError(
                    f"ReturnSeries for asset_id={self.asset_id!r}: returns must all be real "
                    f"numbers -- found {value!r} ({type(value).__name__}) at index {index}"
                )
            if not math.isfinite(value):
                raise PortfolioError(
                    f"ReturnSeries for asset_id={self.asset_id!r}: returns must all be "
                    f"finite -- found {value!r} at index {index}"
                )
        # FIX B2: `pd.PeriodIndex` raises a RAW `pandas` `DateParseError`
        # (a `ValueError` subclass, but emphatically not this package's
        # documented failure type) on an unparseable month such as
        # `'not-a-month'` or an out-of-range one such as `'2026-13'`.
        try:
            periods = pd.PeriodIndex(self.months, freq="M")
        except Exception as exc:
            raise PortfolioError(
                f"ReturnSeries for asset_id={self.asset_id!r}: months must all be parseable "
                f"as calendar months -- found {list(self.months)!r} ({exc})"
            ) from exc
        expected = pd.period_range(periods[0], periods[-1], freq="M")
        if len(periods) != len(expected) or list(periods) != list(expected):
            raise PortfolioError(
                f"ReturnSeries for asset_id={self.asset_id!r}: months must be sorted, "
                "contiguous, and free of duplicates -- found "
                f"{list(self.months)!r}"
            )
        # `object.__setattr__` is the frozen-dataclass-compatible way to
        # normalize a field in `__post_init__` (the same escape hatch
        # `AlignedReturns` uses below); `frozen=True` still holds for
        # every caller.
        object.__setattr__(self, "months", tuple(str(period) for period in periods))

    def to_dict(self) -> dict[str, object]:
        return {
            "asset_id": self.asset_id,
            "months": list(self.months),
            "returns": list(self.returns),
            "clock": self.clock,
        }


@dataclass(frozen=True, slots=True)
class AlignedReturns:
    """N asset series aligned onto the intersection of their covered
    month ranges: a T×N `matrix` (rows = `months`, columns = `asset_ids`,
    same order as the series `align_return_matrix()` was given -- spec
    `portfolio-selection`, requirement "N-asset return-matrix
    alignment").

    `matrix` is stored as a defensive, read-only COPY of whatever the
    caller passed (see `__post_init__`), so the instance owns its data
    outright."""

    asset_ids: tuple[str, ...]
    months: tuple[str, ...]
    matrix: np.ndarray
    clock: str | None = None

    def __post_init__(self) -> None:
        """Fail-closed boundary guard + real (not merely nominal)
        immutability. `AlignedReturns` is a public, hand-constructible
        dataclass exactly like its sibling `ReturnSeries`, so it gets the
        same treatment `ReturnSeries.__post_init__` already had (FIX-1):
        a malformed hand-built instance raises `PortfolioError`, never a
        raw builtin.

        FIX B3: a `matrix` whose column count disagreed with `asset_ids`
        (or whose row count disagreed with `months`) used to sail through
        construction and only blow up much later, inside
        `select_portfolio()`, as a raw `ValueError` from the unwrapped
        `pd.DataFrame(matrix, columns=asset_ids)` call ("Shape of passed
        values is (24, 3), indices imply (24, 2)"). The shape contract
        belongs here, where the object claiming it is built.

        FIX B4: a non-ndarray `matrix` (a plain nested `list`, say) used
        to raise a raw `AttributeError: 'list' object has no attribute
        'flags'` from the freeze below. Type first, then shape, then
        freeze.

        `phase-8-consolidated-audit R2`: the dtype is checked too, not
        just the container type. A 2-D `object`- or `str`-dtype ndarray
        of the CORRECT shape passed every guard here and then blew up
        far downstream, inside `select_portfolio()`, as a raw
        `TypeError: ufunc 'isfinite' not supported for the input types`
        from `np.all(np.isfinite(aligned.matrix))` -- the exact "never a
        raw builtin" promise above, broken. Only real numeric dtypes
        (floating/integer) are accepted: `complex` is deliberately NOT,
        since a complex return series is not a return series at all.

        FIX B5: freezing used to be done by flipping the CALLER's OWN
        array to `writeable=False` in place -- a visible side effect on
        an object this class does not own, and only a PARTIAL guarantee
        anyway, since for a view the still-writable base array can be
        mutated straight through the "frozen" view. Copy first, then
        freeze the copy: the caller's array is left exactly as it was,
        and the copy has no writable base to go around."""
        if not self.asset_ids:
            raise PortfolioError("AlignedReturns has empty asset_ids")
        if not self.months:
            raise PortfolioError("AlignedReturns has empty months")
        if not isinstance(self.matrix, np.ndarray):
            raise PortfolioError(
                "AlignedReturns matrix must be a numpy.ndarray, got "
                f"{type(self.matrix).__name__}"
            )
        if not (
            np.issubdtype(self.matrix.dtype, np.floating)
            or np.issubdtype(self.matrix.dtype, np.integer)
        ):
            raise PortfolioError(
                "AlignedReturns matrix must have a real numeric (floating or integer) "
                f"dtype, got {self.matrix.dtype!s}"
            )
        if self.matrix.ndim != 2:
            raise PortfolioError(
                f"AlignedReturns matrix must be 2-D (T×N), got {self.matrix.ndim}-D with "
                f"shape {self.matrix.shape!r}"
            )
        n_rows, n_columns = self.matrix.shape
        if n_columns != len(self.asset_ids):
            raise PortfolioError(
                f"AlignedReturns matrix has {n_columns} column(s) but "
                f"{len(self.asset_ids)} asset_ids {list(self.asset_ids)!r}"
            )
        if n_rows != len(self.months):
            raise PortfolioError(
                f"AlignedReturns matrix has {n_rows} row(s) but {len(self.months)} months"
            )
        # `.copy()` always returns a fresh, writable, base-less array --
        # so freezing it below can never reach back to the caller.
        # `object.__setattr__` is the frozen-dataclass-compatible way to
        # rebind the field; `frozen=True` still holds for every caller.
        owned_matrix = self.matrix.copy()
        owned_matrix.flags.writeable = False
        object.__setattr__(self, "matrix", owned_matrix)

    def to_dict(self) -> dict[str, object]:
        return {
            "asset_ids": list(self.asset_ids),
            "months": list(self.months),
            "matrix": self.matrix.tolist(),
            "clock": self.clock,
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
