"""Tests for `rtb.audit.config` (change `phase-7-audit-tooling`, PR2).

Covers spec `audit-verdict` scenarios: invalid bound rejected at
construction, same config applies to demo and real."""

from __future__ import annotations

import pytest

from rtb.audit.config import AuditThresholdConfig, MetricTolerance
from rtb.audit.errors import AuditError


class TestFailClosedBounds:
    """Spec scenario: Invalid bound rejected at construction -- one
    case per validated bound."""

    def test_empty_tolerances_rejected(self) -> None:
        with pytest.raises(AuditError):
            AuditThresholdConfig(tolerances=())

    def test_duplicate_metric_rejected(self) -> None:
        with pytest.raises(AuditError):
            AuditThresholdConfig(
                tolerances=(
                    MetricTolerance("net_profit", "below", 50.0),
                    MetricTolerance("net_profit", "below", 10.0),
                )
            )

    def test_unknown_metric_rejected(self) -> None:
        with pytest.raises(AuditError):
            MetricTolerance("not_a_real_metric", "below", 50.0)

    def test_bad_adverse_direction_rejected(self) -> None:
        with pytest.raises(AuditError):
            MetricTolerance("net_profit", "sideways", 50.0)

    def test_non_positive_max_adverse_pct_rejected(self) -> None:
        with pytest.raises(AuditError):
            MetricTolerance("net_profit", "below", 0.0)

    def test_nan_max_adverse_pct_rejected(self) -> None:
        """GENUINE pre-fix regression (`jd-fix-round-9`, G3a): the guard
        before `math.isfinite()` was added was exactly `max_adverse_pct
        <= 0.0` -- `float("nan") <= 0.0` is `False` in Python (every NaN
        comparison is `False`), so the pre-fix guard did NOT raise for
        NaN. Verified empirically: this test FAILS against a scratch
        copy of the pre-`isfinite` guard, and PASSES against the current
        code."""
        with pytest.raises(AuditError):
            MetricTolerance("net_profit", "below", float("nan"))

    def test_positive_inf_max_adverse_pct_rejected(self) -> None:
        """GENUINE pre-fix regression (`jd-fix-round-9`, G3a): `float("inf")
        <= 0.0` is `False`, so the pre-`isfinite` guard (bare
        `max_adverse_pct <= 0.0`) did NOT raise for `+inf` either --
        `math.isfinite()` is the ONLY thing that catches this case."""
        with pytest.raises(AuditError):
            MetricTolerance("net_profit", "below", float("inf"))

    def test_negative_inf_max_adverse_pct_rejected(self) -> None:
        """COVERAGE-ONLY, NOT a regression test (`jd-fix-round-9`, G3a,
        empirically verified): `float("-inf") <= 0.0` is `True`, so this
        exact case was ALREADY rejected by the bare `max_adverse_pct <=
        0.0` bound check that predates `math.isfinite()` being added --
        this parametrization proves nothing about the `isfinite` guard's
        own regression power. It is kept purely for coverage symmetry
        with the `nan`/`+inf` cases above, which ARE genuine regressions
        (see their own docstrings) and are what actually exercise
        `math.isfinite()`."""
        with pytest.raises(AuditError):
            MetricTolerance("net_profit", "below", float("-inf"))

    def test_min_trades_below_one_rejected(self) -> None:
        with pytest.raises(AuditError):
            AuditThresholdConfig(min_trades=0)

    def test_negative_balance_tolerance_rejected(self) -> None:
        with pytest.raises(AuditError):
            AuditThresholdConfig(balance_tolerance=-0.01)

    def test_nan_balance_tolerance_rejected(self) -> None:
        with pytest.raises(AuditError):
            AuditThresholdConfig(balance_tolerance=float("nan"))

    def test_inf_balance_tolerance_rejected(self) -> None:
        with pytest.raises(AuditError):
            AuditThresholdConfig(balance_tolerance=float("inf"))

    def test_valid_defaults_construct_successfully(self) -> None:
        config = AuditThresholdConfig()
        assert config.min_trades == 30
        assert config.balance_tolerance == 0.01
        assert len(config.tolerances) == 4


class TestSerialization:
    """Spec scenario: Same config applies to demo and real -- no
    account-kind branch anywhere; deterministic to_dict()/to_json()."""

    def test_to_dict_and_to_json_are_deterministic(self) -> None:
        config = AuditThresholdConfig()
        other = AuditThresholdConfig()

        assert config.to_dict() == other.to_dict()
        assert config.to_json() == other.to_json()

    def test_to_json_is_compact_and_round_trips_via_dict(self) -> None:
        import json

        config = AuditThresholdConfig()
        assert json.loads(config.to_json()) == config.to_dict()

    def test_same_config_object_usable_for_demo_and_real(self) -> None:
        """No account-kind field or branch exists anywhere on the
        config -- the identical instance is valid input regardless of
        which account kind it is later applied to."""
        config = AuditThresholdConfig()
        assert not hasattr(config, "account_kind")
        # Same config, applied conceptually to two different account
        # kinds, is still the exact same object -- nothing to branch on.
        demo_config = config
        real_config = config
        assert demo_config is real_config
