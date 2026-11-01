"""New campaigns pin professional v4; every campaign is judged by its own pin."""

from __future__ import annotations

import sqlite3

import pytest

from rtb.oos_metrics import OOSPromotionPolicy
from rtb.storage.oos_promotion import (
    OOSPromotionPolicyRepository,
    effective_oos_promotion_policy,
)
from rtb.storage.schema import apply_migrations

V3 = OOSPromotionPolicy.calibrated_defaults()
V4 = OOSPromotionPolicy.current_professional()


def _conn_with_campaign() -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:")
    apply_migrations(conn)
    conn.execute(
        "INSERT INTO campaigns (campaign_id,spec_json,limits_json,train_start_utc,train_end_utc,"
        "validation_start_utc,validation_end_utc,oos_start_utc,oos_end_utc,state,created_at_utc) "
        "VALUES ('camp', '{}', '{}', '2020-01-01', '2020-01-01', '2020-01-01', '2020-01-01',"
        "'2020-01-01', '2020-01-02', 'ACTIVE', '2026-01-01T00:00:00Z')"
    )
    return conn


def test_v3_bytes_are_unchanged_and_v4_differs_only_by_version() -> None:
    assert V3.version == 3
    assert V3.canonical_json() == (
        '{"maximum_drawdown_pct":20.0,"maximum_is_degradation":0.5,'
        '"maximum_profit_concentration":0.5,"minimum_normal_approximation_count":5,'
        '"minimum_profitable_subperiod_fraction":0.6,"minimum_stressed_net_expectancy":0.0,'
        '"version":3}'
    )
    assert V4.version == 4
    assert V4.thresholds() == V3.thresholds()


def test_named_professional_profile_resolves_to_v4_for_new_work() -> None:
    from rtb.orchestrator.bootstrap import _resolve_oos_promotion_policy

    assert _resolve_oos_promotion_policy("professional") == V4
    assert _resolve_oos_promotion_policy(None) is None


@pytest.mark.parametrize("pinned", [V3, V4], ids=["v3-pin", "v4-pin"])
def test_a_professional_pin_of_either_version_admits_the_professional_profile(pinned) -> None:
    conn = _conn_with_campaign()
    repository = OOSPromotionPolicyRepository(conn)
    repository.pin(campaign_id=1, policy=pinned, recorded_at_utc="2026-01-01T00:00:00Z")
    repository.require_match(1, V4)
    repository.require_match(1, V3)
    assert effective_oos_promotion_policy(conn, 1, V4) == pinned
    assert effective_oos_promotion_policy(conn, 1, V3) == pinned


def test_profile_family_mismatch_is_still_refused() -> None:
    conn = _conn_with_campaign()
    repository = OOSPromotionPolicyRepository(conn)
    repository.pin(campaign_id=1, policy=None, recorded_at_utc="2026-01-01T00:00:00Z")
    with pytest.raises(ValueError, match="persisted none/v1"):
        repository.require_match(1, V4)


def test_professional_pin_refuses_the_none_profile() -> None:
    conn = _conn_with_campaign()
    repository = OOSPromotionPolicyRepository(conn)
    repository.pin(campaign_id=1, policy=V3, recorded_at_utc="2026-01-01T00:00:00Z")
    with pytest.raises(ValueError, match="persisted professional/v3"):
        repository.require_match(1, None)


@pytest.mark.parametrize("configured", [None, V3, V4], ids=["none", "v3", "v4"])
@pytest.mark.parametrize("pinned", [None, V3, V4], ids=["none-pin", "v3-pin", "v4-pin"])
def test_a_persisted_pin_is_authoritative_whatever_was_configured(pinned, configured) -> None:
    conn = _conn_with_campaign()
    OOSPromotionPolicyRepository(conn).pin(
        campaign_id=1, policy=pinned, recorded_at_utc="2026-01-01T00:00:00Z"
    )
    assert effective_oos_promotion_policy(conn, 1, configured) == pinned


def _unpinned_legacy_campaign() -> sqlite3.Connection:
    # A campaign created at schema 63 has no promotion pin and keeps none after
    # upgrading: the pin table did not exist when it was created.
    conn = sqlite3.connect(":memory:")
    apply_migrations(conn, target_version=63)
    conn.execute(
        "INSERT INTO campaigns (campaign_id,spec_json,limits_json,train_start_utc,train_end_utc,"
        "validation_start_utc,validation_end_utc,oos_start_utc,oos_end_utc,state,created_at_utc) "
        "VALUES ('camp', '{}', '{}', '2020-01-01', '2020-01-01', '2020-01-01', '2020-01-01',"
        "'2020-01-01', '2020-01-02', 'ACTIVE', '2026-01-01T00:00:00Z')"
    )
    conn.commit()
    apply_migrations(conn)
    return conn


def test_an_unpinned_legacy_campaign_is_evaluated_with_v3() -> None:
    conn = _unpinned_legacy_campaign()
    assert OOSPromotionPolicyRepository(conn).get(1) is None
    assert effective_oos_promotion_policy(conn, 1, V4) == V3
    assert effective_oos_promotion_policy(conn, 1, V3) == V3
    assert effective_oos_promotion_policy(conn, 1, None) is None


def test_an_unpinned_legacy_crossing_is_still_a_rejection() -> None:
    from rtb.campaign.professional_gates import evaluate_oos_promotion
    from rtb.oos_metrics import EvidenceVerdict
    from tests.test_oos_positive_inconclusive import METRICS, SIGNIFICANCE

    conn = _unpinned_legacy_campaign()
    policy = effective_oos_promotion_policy(conn, 1, V4)
    result = evaluate_oos_promotion(
        METRICS, policy=policy, search_cost=1, significance=SIGNIFICANCE
    )
    assert result.verdict is EvidenceVerdict.FAIL


def test_lightweight_seams_keep_the_configured_policy() -> None:
    assert effective_oos_promotion_policy(object(), 1, V4) == V4


def test_a_pinned_policy_is_write_once_across_versions() -> None:
    conn = _conn_with_campaign()
    repository = OOSPromotionPolicyRepository(conn)
    repository.pin(campaign_id=1, policy=V3, recorded_at_utc="2026-01-01T00:00:00Z")
    with pytest.raises(ValueError, match="immutable"):
        repository.pin(campaign_id=1, policy=V4, recorded_at_utc="2026-01-02T00:00:00Z")
    assert repository.get(1).policy == V3
