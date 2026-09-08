"""Sparse synthetic provider regressions; no terminal or historical authentication."""

from datetime import UTC, datetime, timedelta

import pytest

from rtb.tester.process import copy_ticks_range_chunked
from rtb.tester.profile_probe import copy_ticks_range_with_retry
from rtb.tester.tickdata import build_real_tick_coverage


@pytest.mark.parametrize("days", [900, 901])
@pytest.mark.parametrize("consumer", ["identity", "coverage"])
def test_sparse_identity_and_coverage_do_not_create_empty_residual(days, consumer):
    start = datetime(2020, 2, 6, tzinfo=UTC)
    end = start + timedelta(days=days)
    records = []
    minutes = []
    for day in range(days):
        instant = start + timedelta(days=day, hours=12)
        if instant.weekday() < 5:  # Synthetic availability, not a real session claim.
            minutes.append(instant)
            msc = int(instant.timestamp() * 1000)
            records.append(
                dict(
                    time=msc // 1000,
                    time_msc=msc,
                    bid=1.0,
                    ask=1.1,
                    last=1.05,
                    volume=1,
                    volume_real=1.0,
                    flags=2,
                )
            )

    def fetch(_symbol, left, right, _flags):
        return tuple(
            row
            for row in records
            if int(left.timestamp() * 1000) <= row["time_msc"] <= int(right.timestamp() * 1000)
        )

    def guarded(*args):
        return copy_ticks_range_with_retry(fetch, lambda: (1, "Success"), *args)

    if consumer == "identity":
        expected = copy_ticks_range_chunked(
            guarded,
            "GBPJPY",
            start,
            end - timedelta(milliseconds=1),
            -1,
            chunk_days=days,
            timeframe="H1",
        )
        actual = copy_ticks_range_chunked(
            guarded, "GBPJPY", start, end - timedelta(milliseconds=1), -1, timeframe="H1"
        )
        assert actual == expected
        return
    coverage = build_real_tick_coverage(
        guarded,
        symbol="GBPJPY",
        windows=(
            (
                start.isoformat().replace("+00:00", "Z"),
                end.isoformat().replace("+00:00", "Z"),
                minutes,
            ),
        ),
    )
    window = coverage.windows[0]
    assert window.tradable_minutes == window.covered_minutes == len(minutes)
    assert window.missing_ranges == ()


@pytest.mark.parametrize(
    "duration",
    [1, 2, 86400000, 86400001, 2678400000, 2678400001, 900 * 86400000, 901 * 86400000 + 17],
)
def test_balanced_windows_preserve_every_millisecond_and_maximum(duration):
    from rtb.tester.provider_diagnostics import balanced_tick_windows

    start = datetime(2020, 2, 6, 3, 4, 5, 6000, tzinfo=UTC)
    end = start + timedelta(milliseconds=duration - 1)
    windows = list(balanced_tick_windows(start, end, chunk_days=31))
    assert windows[0][0] == start and windows[-1][1] == end
    assert (
        sum((right - left) // timedelta(milliseconds=1) + 1 for left, right in windows) == duration
    )
    assert all(timedelta(0) <= right - left <= timedelta(days=31) for left, right in windows)
    assert all(
        right + timedelta(milliseconds=1) == next_left
        for (_, right), (next_left, _) in zip(windows[:-1], windows[1:], strict=True)
    )
    assert all(left.time() == start.time() for left, _ in windows)


@pytest.mark.parametrize("days", [0.5, 1.5, True, 31])
@pytest.mark.parametrize("offset", [0, 1, 999])
def test_direct_reader_preserves_fractional_days_and_submillisecond_bounds(days, offset):
    from rtb.tester.provider_diagnostics import balanced_tick_windows

    start = datetime(2020, 2, 6, tzinfo=UTC) + timedelta(microseconds=offset)
    end = start + timedelta(days=5, microseconds=123)
    windows = list(balanced_tick_windows(start, end, chunk_days=days))
    assert windows[0][0] == start and windows[-1][1] == end
    assert all(timedelta(0) <= right - left <= timedelta(days=days) for left, right in windows)
    assert all(
        right + timedelta(milliseconds=1) == left
        for (_, right), (left, _) in zip(windows[:-1], windows[1:], strict=True)
    )

    records = []
    for index in range(5):
        instant = start + timedelta(days=index, hours=6)
        msc = int(instant.timestamp() * 1000)
        records.append(
            dict(
                time=msc // 1000,
                time_msc=msc,
                bid=1.0,
                ask=1.1,
                last=1.05,
                volume=1,
                volume_real=1.0,
                flags=2,
            )
        )

    def fetch(_symbol, left, right, _flags):
        return tuple(
            row
            for row in records
            if int(left.timestamp() * 1000) <= row["time_msc"] <= int(right.timestamp() * 1000)
        )

    expected = copy_ticks_range_chunked(fetch, "GBPJPY", start, end, -1, chunk_days=6)
    actual = copy_ticks_range_chunked(fetch, "GBPJPY", start, end, -1, chunk_days=days)
    assert actual == expected


def test_direct_empty_range_preserves_no_provider_call():
    start = datetime(2020, 2, 6, tzinfo=UTC)
    evidence = copy_ticks_range_chunked(
        lambda *_: pytest.fail("empty interval fetched"),
        "GBPJPY",
        start,
        start - timedelta(milliseconds=1),
        -1,
    )
    assert evidence.count == 0


def test_balanced_coverage_still_reports_real_tradable_minute_hole():
    start = datetime(2020, 2, 6, tzinfo=UTC)
    observed = [start + timedelta(days=day, hours=12) for day in range(900)]
    missing = start + timedelta(days=450, hours=12, minutes=1)

    def fetch(_symbol, left, right, _flags):
        rows = []
        for instant in observed:
            if left <= instant <= right:
                msc = int(instant.timestamp() * 1000)
                rows.append(
                    dict(
                        time=msc // 1000,
                        time_msc=msc,
                        bid=1.0,
                        ask=1.1,
                        last=1.05,
                        volume=1,
                        volume_real=1.0,
                        flags=2,
                    )
                )
        return rows

    def guarded(*args):
        return copy_ticks_range_with_retry(fetch, lambda: (1, "Success"), *args)

    coverage = build_real_tick_coverage(
        guarded,
        symbol="GBPJPY",
        windows=(("2020-02-06T00:00:00Z", "2022-07-25T00:00:00Z", sorted([*observed, missing])),),
    )
    window = coverage.windows[0]
    assert window.tradable_minutes == 901 and window.covered_minutes == 900
    assert len(window.missing_ranges) == 1
    assert window.missing_ranges[0].start_utc == "2021-05-01T12:01:00Z"
