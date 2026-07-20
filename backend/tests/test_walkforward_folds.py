"""Tests for `rtb.walkforward.folds.generate_fold_windows()` (change
`campaign-walk-forward`, PR1, tasks 2.2-2.6).

Mandatory RED tests: written before `rtb/walkforward/folds.py` existed.
Covers spec `walk-forward-robustness`, requirement "In-Sample Fold
Confinement Is Load-Bearing", and design's pinned fold arithmetic
(`D = (oos - train_start).days`, `L = D // n_folds`, remainder dropped
at the oldest front).
"""

from __future__ import annotations

from datetime import date, timedelta
from itertools import pairwise

import pytest

from rtb.walkforward.config import WalkForwardConfig
from rtb.walkforward.errors import FoldWindowError
from rtb.walkforward.folds import generate_fold_windows

_TRAIN_START = "2020-01-01T00:00:00Z"
_OOS_START = "2020-06-30T00:00:00Z"  # 181 days after train_start


def _parse(text: str) -> date:
    return date.fromisoformat(text)


class TestDisjointAndContiguous:
    def test_folds_disjoint_and_contiguous_no_gaps(self) -> None:
        config = WalkForwardConfig(n_folds=5, min_fold_days=1)
        windows = generate_fold_windows(_TRAIN_START, _OOS_START, config)

        assert len(windows) == 5
        for previous, current in pairwise(windows):
            previous_end = _parse(previous.to_date)
            current_start = _parse(current.from_date)
            # Contiguous: the next fold starts exactly one day after the
            # previous fold ends -- no gap, no overlap.
            assert current_start == previous_end + timedelta(days=1)

    def test_folds_do_not_overlap(self) -> None:
        config = WalkForwardConfig(n_folds=4, min_fold_days=1)
        windows = generate_fold_windows(_TRAIN_START, _OOS_START, config)

        for window in windows:
            assert _parse(window.from_date) <= _parse(window.to_date)
        for i in range(len(windows) - 1):
            assert _parse(windows[i].to_date) < _parse(windows[i + 1].from_date)


class TestConfinement:
    def test_first_fold_starts_on_or_after_train_start(self) -> None:
        config = WalkForwardConfig(n_folds=5, min_fold_days=1)
        windows = generate_fold_windows(_TRAIN_START, _OOS_START, config)
        assert _parse(windows[0].from_date) >= _parse(_TRAIN_START[:10])

    def test_last_fold_ends_strictly_before_oos_start(self) -> None:
        config = WalkForwardConfig(n_folds=5, min_fold_days=1)
        windows = generate_fold_windows(_TRAIN_START, _OOS_START, config)
        assert _parse(windows[-1].to_date) < _parse(_OOS_START[:10])

    def test_last_fold_ends_exactly_the_day_before_oos_start(self) -> None:
        """Design decision 1: "Recency-flush keeps the last fold ending
        the day before OOS"."""
        config = WalkForwardConfig(n_folds=5, min_fold_days=1)
        windows = generate_fold_windows(_TRAIN_START, _OOS_START, config)
        oos_date = _parse(_OOS_START[:10])
        assert _parse(windows[-1].to_date) == oos_date - timedelta(days=1)

    def test_every_fold_never_crosses_oos_start(self) -> None:
        config = WalkForwardConfig(n_folds=7, min_fold_days=1)
        windows = generate_fold_windows(_TRAIN_START, _OOS_START, config)
        oos_date = _parse(_OOS_START[:10])
        for window in windows:
            assert _parse(window.from_date) >= _parse(_TRAIN_START[:10])
            assert _parse(window.to_date) < oos_date


class TestFrontRemainderDrop:
    def test_remainder_days_dropped_at_oldest_front(self) -> None:
        """`D=181`, `n_folds=5` -> `L=36`, `r=1`: the first fold's
        `from_date` sits exactly `r=1` day after `train_start_utc` --
        the oldest single day is dropped, never covered by any fold."""
        config = WalkForwardConfig(n_folds=5, min_fold_days=1)
        windows = generate_fold_windows(_TRAIN_START, _OOS_START, config)

        train_start_date = _parse(_TRAIN_START[:10])
        oos_date = _parse(_OOS_START[:10])
        total_days = (oos_date - train_start_date).days
        assert total_days == 181
        fold_length = total_days // config.n_folds
        remainder = total_days % config.n_folds
        assert fold_length == 36
        assert remainder == 1

        assert _parse(windows[0].from_date) == train_start_date + timedelta(days=remainder)
        # Exactly `remainder` day(s) between train_start and the first
        # fold's start -- dropped, uncovered by any fold.
        assert (_parse(windows[0].from_date) - train_start_date).days == remainder

    def test_each_fold_has_exact_pinned_length(self) -> None:
        config = WalkForwardConfig(n_folds=5, min_fold_days=1)
        windows = generate_fold_windows(_TRAIN_START, _OOS_START, config)
        for window in windows:
            length = (_parse(window.to_date) - _parse(window.from_date)).days + 1
            assert length == 36

    def test_zero_remainder_case_leaves_no_gap_at_front(self) -> None:
        """`D=180`, `n_folds=5` -> `L=36`, `r=0`: no days dropped, the
        first fold starts exactly on `train_start_utc`."""
        oos_start = "2020-06-29T00:00:00Z"  # 180 days after train_start
        config = WalkForwardConfig(n_folds=5, min_fold_days=1)
        windows = generate_fold_windows(_TRAIN_START, oos_start, config)

        train_start_date = _parse(_TRAIN_START[:10])
        total_days = (_parse(oos_start[:10]) - train_start_date).days
        assert total_days == 180
        assert total_days % config.n_folds == 0
        assert _parse(windows[0].from_date) == train_start_date


class TestMinFoldDaysFailClosed:
    def test_fold_length_below_min_fold_days_raises_and_produces_no_windows(self) -> None:
        # D=181, n_folds=5 -> L=36; min_fold_days=40 > 36 -> must reject.
        config = WalkForwardConfig(n_folds=5, min_fold_days=40)
        with pytest.raises(FoldWindowError, match="min_fold_days"):
            generate_fold_windows(_TRAIN_START, _OOS_START, config)

    def test_non_positive_in_sample_range_raises(self) -> None:
        config = WalkForwardConfig(n_folds=5, min_fold_days=1)
        with pytest.raises(FoldWindowError):
            generate_fold_windows(_OOS_START, _TRAIN_START, config)  # reversed

    def test_zero_length_in_sample_range_raises(self) -> None:
        config = WalkForwardConfig(n_folds=5, min_fold_days=1)
        with pytest.raises(FoldWindowError):
            generate_fold_windows(_TRAIN_START, _TRAIN_START, config)


class TestUtcOnlyTimestampParsing:
    """Fix 3 (fail-closed UTC contract): `oos_start_utc`/`train_start_utc`
    are contractually UTC TEXT -- a non-UTC offset must be REJECTED, not
    silently downgraded to that offset's local calendar date (which
    could shift fold confinement across the true UTC OOS instant)."""

    def test_non_utc_offset_train_start_is_rejected(self) -> None:
        config = WalkForwardConfig(n_folds=5, min_fold_days=1)
        non_utc_train_start = "2020-01-01T00:00:00+05:00"
        with pytest.raises(FoldWindowError, match="non-UTC"):
            generate_fold_windows(non_utc_train_start, _OOS_START, config)

    def test_non_utc_offset_oos_start_is_rejected(self) -> None:
        config = WalkForwardConfig(n_folds=5, min_fold_days=1)
        non_utc_oos_start = "2020-06-30T00:00:00+05:00"
        with pytest.raises(FoldWindowError, match="non-UTC"):
            generate_fold_windows(_TRAIN_START, non_utc_oos_start, config)

    def test_z_suffix_still_accepted(self) -> None:
        config = WalkForwardConfig(n_folds=5, min_fold_days=1)
        windows = generate_fold_windows(_TRAIN_START, _OOS_START, config)
        assert len(windows) == 5

    def test_explicit_plus_zero_offset_still_accepted(self) -> None:
        config = WalkForwardConfig(n_folds=5, min_fold_days=1)
        explicit_utc_train_start = "2020-01-01T00:00:00+00:00"
        explicit_utc_oos_start = "2020-06-30T00:00:00+00:00"
        windows = generate_fold_windows(
            explicit_utc_train_start, explicit_utc_oos_start, config
        )
        assert len(windows) == 5


class TestDeterminism:
    def test_same_inputs_called_twice_produce_identical_windows(self) -> None:
        config = WalkForwardConfig(n_folds=5, min_fold_days=1)
        first = generate_fold_windows(_TRAIN_START, _OOS_START, config)
        second = generate_fold_windows(_TRAIN_START, _OOS_START, config)
        assert first == second

    def test_byte_identical_replay_via_to_dict(self) -> None:
        config = WalkForwardConfig(n_folds=5, min_fold_days=1)
        first = generate_fold_windows(_TRAIN_START, _OOS_START, config)
        second = generate_fold_windows(_TRAIN_START, _OOS_START, config)
        assert [w.to_dict() for w in first] == [w.to_dict() for w in second]
