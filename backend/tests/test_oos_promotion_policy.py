from __future__ import annotations

import hashlib
import sqlite3

import pytest

from rtb.oos_metrics import OOSPromotionPolicy
from rtb.storage.oos_promotion import OOSPromotionPolicyRepository
from rtb.storage.schema import apply_migrations, latest_version


def _insert_campaign(conn: sqlite3.Connection) -> None:
    conn.execute(
        "INSERT INTO campaigns (campaign_id,spec_json,limits_json,train_start_utc,train_end_utc,"
        "validation_start_utc,validation_end_utc,oos_start_utc,oos_end_utc,state,created_at_utc) "
        "VALUES ('camp', '{}', '{}', '2020-01-01', '2020-01-01', '2020-01-01', '2020-01-01',"
        "'2020-01-01', '2020-01-02', 'ACTIVE', '2026-01-01T00:00:00Z')"
    )


def test_explicit_none_is_distinct_from_legacy_no_row() -> None:
    conn = sqlite3.connect(":memory:")
    apply_migrations(conn)
    repository = OOSPromotionPolicyRepository(conn)

    assert repository.get(1) is None
    _insert_campaign(conn)
    repository.pin(campaign_id=1, policy=None, recorded_at_utc="2026-01-01T00:00:00Z")

    pin = repository.get(1)
    assert pin is not None
    assert pin.policy is None
    assert pin.policy_json == '{"name":"none","version":1}'
    assert pin.policy_sha256 == hashlib.sha256(pin.policy_json.encode()).hexdigest()


def test_professional_policy_pin_preserves_v3_canonical_bytes() -> None:
    conn = sqlite3.connect(":memory:")
    apply_migrations(conn)
    _insert_campaign(conn)
    repository = OOSPromotionPolicyRepository(conn)
    policy = OOSPromotionPolicy.calibrated_defaults()

    repository.pin(campaign_id=1, policy=policy, recorded_at_utc="2026-01-01T00:00:00Z")

    pin = repository.get(1)
    assert pin is not None
    assert pin.policy == policy
    assert pin.policy_json == policy.canonical_json()


def test_latest_schema_is_migration_064() -> None:
    assert latest_version() == 64


@pytest.mark.parametrize(
    ("statement", "trigger_message"),
    [
        (
            "UPDATE campaign_oos_promotion_policies SET policy_json='{}' WHERE campaign_id=1",
            "OOS promotion policy is write-once",
        ),
        (
            "DELETE FROM campaign_oos_promotion_policies WHERE campaign_id=1",
            "OOS promotion policy is write-once",
        ),
        (
            "INSERT INTO campaign_oos_promotion_policies "
            "(campaign_id,policy_json,policy_sha256,recorded_at_utc) "
            "VALUES (1, '{\"name\":\"none\",\"version\":1}', "
            "'e9f9d52657e7806f4a00f86a2d8fcc422197d122250149feae57267710495c38', "
            "'2026-01-01T00:00:00Z')",
            "OOS promotion policy identity is write-once",
        ),
        (
            "INSERT OR REPLACE INTO campaign_oos_promotion_policies "
            "(campaign_id,policy_json,policy_sha256,recorded_at_utc) "
            "VALUES (1, '{\"name\":\"none\",\"version\":1}', "
            "'e9f9d52657e7806f4a00f86a2d8fcc422197d122250149feae57267710495c38', "
            "'2026-01-01T00:00:00Z')",
            "OOS promotion policy identity is write-once",
        ),
    ],
)
def test_policy_pin_is_write_once(statement: str, trigger_message: str) -> None:
    conn = sqlite3.connect(":memory:")
    apply_migrations(conn)
    _insert_campaign(conn)
    OOSPromotionPolicyRepository(conn).pin(
        campaign_id=1, policy=None, recorded_at_utc="2026-01-01T00:00:00Z"
    )

    with pytest.raises(sqlite3.IntegrityError, match=trigger_message):
        conn.execute(statement)


def test_policy_pin_foreign_key_is_enforced() -> None:
    conn = sqlite3.connect(":memory:")
    conn.execute("PRAGMA foreign_keys=ON")
    apply_migrations(conn)

    with pytest.raises(sqlite3.IntegrityError, match="FOREIGN KEY constraint failed"):
        OOSPromotionPolicyRepository(conn).pin(
            campaign_id=999, policy=None, recorded_at_utc="2026-01-01T00:00:00Z"
        )
