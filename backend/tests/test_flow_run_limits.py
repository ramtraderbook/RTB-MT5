"""Deterministic contract checks; no native execution authority is exercised."""

import math
from dataclasses import FrozenInstanceError, replace
from decimal import Decimal

import pytest

from rtb.flow.run_limits import (
    DEFAULT_DIAGNOSTIC_CAPTURE_LIMIT_BYTES,
    DEFAULT_TESTER_RUN_LIMITS,
    DEFAULT_TESTER_TIMEOUT_SECONDS,
    MAX_DIAGNOSTIC_CAPTURE_LIMIT_BYTES,
    MAX_TESTER_TIMEOUT_SECONDS,
)
from rtb.flow.run_limits import (
    TesterRunLimits as RunLimits,
)


def test_defaults_are_equal_immutable_hashable_values():
    limits = RunLimits()
    assert limits == DEFAULT_TESTER_RUN_LIMITS == RunLimits(timeout_seconds=300)
    assert limits.timeout_seconds == DEFAULT_TESTER_TIMEOUT_SECONDS == 300.0
    assert type(limits.timeout_seconds) is float
    assert limits.capture_limit_bytes == DEFAULT_DIAGNOSTIC_CAPTURE_LIMIT_BYTES == 8 * 1024**2
    assert hash(limits) == hash(DEFAULT_TESTER_RUN_LIMITS)
    assert len({limits, RunLimits(timeout_seconds=300.0)}) == 1
    with pytest.raises(FrozenInstanceError):
        limits.timeout_seconds = 10
    with pytest.raises(FrozenInstanceError):
        limits.capture_limit_bytes = 10


@pytest.mark.parametrize('value', [1, 0.5, math.nextafter(0.0, 1.0), 3600, 3600.0])
def test_valid_timeout_is_normalized(value):
    limits = RunLimits(timeout_seconds=value)
    assert limits.timeout_seconds == value
    assert type(limits.timeout_seconds) is float


@pytest.mark.parametrize('value', [
    False, True, None, '300', Decimal('300'), 300 + 0j, b'300', [], {}, (),
    float('nan'), float('inf'), -float('inf'), -0.0, 0, -1,
    3601, math.nextafter(3600.0, math.inf),
    pytest.param(10**10000, id='huge-integer'),
])
def test_invalid_timeout_refuses_without_fallback(value):
    with pytest.raises(ValueError):
        RunLimits(timeout_seconds=value)


@pytest.mark.parametrize('value', [1, 8 * 1024**2, 128 * 1024**2])
def test_valid_capture_limit(value):
    assert RunLimits(capture_limit_bytes=value).capture_limit_bytes == value


@pytest.mark.parametrize('value', [
    False, True, None, 8.0, '8', Decimal('8'), 8 + 0j, b'8', [], {}, (),
    float('nan'), float('inf'), -float('inf'), -0.0, 0, -1,
    128 * 1024**2 + 1, pytest.param(10**10000, id='huge-integer'),
])
def test_invalid_capture_refuses_without_fallback(value):
    with pytest.raises(ValueError):
        RunLimits(capture_limit_bytes=value)


def test_named_maxima_match_contract():
    assert MAX_TESTER_TIMEOUT_SECONDS == 3600.0
    assert MAX_DIAGNOSTIC_CAPTURE_LIMIT_BYTES == 128 * 1024**2
    assert RunLimits(MAX_TESTER_TIMEOUT_SECONDS, MAX_DIAGNOSTIC_CAPTURE_LIMIT_BYTES)


def test_replace_revalidates_and_preserves_original():
    original = DEFAULT_TESTER_RUN_LIMITS
    changed = replace(original, timeout_seconds=600, capture_limit_bytes=1)
    assert changed == RunLimits(600.0, 1)
    assert original == RunLimits()
    with pytest.raises(ValueError):
        replace(original, timeout_seconds=None)
    with pytest.raises(ValueError):
        replace(original, capture_limit_bytes=8.0)


def test_unknown_fields_are_not_ignored():
    with pytest.raises(TypeError):
        RunLimits(unknown_limit=1)
