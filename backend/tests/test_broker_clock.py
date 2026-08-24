from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from rtb.broker_clock import BrokerClock, broker_local_to_utc

_DARWINEX = BrokerClock(
    "dst_schedule",
    standard_utc_offset_minutes=120,
    daylight_utc_offset_minutes=180,
    daylight_schedule_timezone="America/New_York",
)


def test_darwinex_rule_tracks_new_york_dst_for_every_campaign_hour() -> None:
    current = datetime(2018, 1, 1, tzinfo=UTC)
    end = datetime(2026, 1, 1, tzinfo=UTC)
    new_york = BrokerClock("iana", timezone="America/New_York")
    checked = 0
    while current < end:
        ny_offset = new_york.utc_offset_at(current)
        expected = timedelta(hours=3 if ny_offset == timedelta(hours=-4) else 2)
        assert _DARWINEX.utc_offset_at(current) == expected
        checked += 1
        current += timedelta(hours=1)
    assert checked == 70_128


@pytest.mark.parametrize(
    ("local", "expected"),
    (
        ("2024-03-10T08:59:59", "2024-03-10T06:59:59+00:00"),
        ("2024-03-10T10:00:00", "2024-03-10T07:00:00+00:00"),
        ("2024-11-03T07:59:59", "2024-11-03T04:59:59+00:00"),
        ("2024-11-03T09:00:00", "2024-11-03T07:00:00+00:00"),
    ),
)
def test_darwinex_conversion_on_each_side_of_us_transitions(local: str, expected: str) -> None:
    assert broker_local_to_utc(local, _DARWINEX).isoformat() == expected


@pytest.mark.parametrize("local", ("2024-03-10T09:30:00", "2024-11-03T08:30:00"))
def test_darwinex_conversion_rejects_transition_gap_and_fold(local: str) -> None:
    with pytest.raises(ValueError, match="nonexistent|ambiguous"):
        broker_local_to_utc(local, _DARWINEX)


def test_legacy_iana_conversion_and_reference_remain_exact() -> None:
    clock = BrokerClock.from_reference("America/New_York")
    assert clock.reference() == "America/New_York"
    actual = broker_local_to_utc("2024-01-15T12:00:00", clock).isoformat()
    assert actual == "2024-01-15T17:00:00+00:00"
    with pytest.raises(ValueError, match="ambiguous"):
        broker_local_to_utc("2024-11-03T01:30:00", clock)


@pytest.mark.parametrize(
    "payload",
    (
        {"kind": "dst_schedule", "standard_utc_offset_minutes": float("nan")},
        {"kind": "dst_schedule", "standard_utc_offset_minutes": 120.0},
        {
            "kind": "dst_schedule",
            "standard_utc_offset_minutes": 120,
            "daylight_utc_offset_minutes": 180,
            "daylight_schedule_timezone": "Mars/Olympus",
        },
    ),
)
def test_broker_clock_rejects_malformed_rules(payload: dict[str, object]) -> None:
    with pytest.raises(ValueError):
        BrokerClock.from_mapping(payload)
