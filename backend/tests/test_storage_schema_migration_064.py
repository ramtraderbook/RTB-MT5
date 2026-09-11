from __future__ import annotations

import sqlite3
from datetime import UTC, datetime

import pytest

from rtb.storage.campaigns import CampaignRepository
from rtb.storage.oos_promotion import OOSPromotionPolicyRepository
from rtb.storage.schema import apply_migrations

_LIMITS = {
    "max_candidates": 10,
    "max_generations": 5,
    "max_optimization_passes": 3,
    "max_campaign_runtime_seconds": 3600,
    "max_parameter_count": 20,
    "max_strategy_complexity_score": 100.0,
}


@pytest.mark.parametrize(
    ("created_at_utc", "expected_pin"),
    (
        ("2026-01-01T12:34:56Z", "2026-01-01T12:34:56Z"),
        ("2026-01-01T12:34:56+00:00", "2026-01-01T12:34:56Z"),
        ("2026-01-01T12:34:56", "2026-01-01T12:34:56Z"),
        ("not-a-timestamp", None),
    ),
)
def test_campaign_creation_preserves_legacy_timestamp_and_pins_canonical_utc_z(
    created_at_utc: str, expected_pin: str | None
) -> None:
    conn = sqlite3.connect(":memory:")
    apply_migrations(conn)
    before = datetime.now(UTC).replace(microsecond=0)
    campaign = CampaignRepository(conn).create(
        campaign_id="timestamp-pin",
        spec_json="{}",
        limits=_LIMITS,
        train_start_utc="2020-01-01T00:00:00Z",
        train_end_utc="2021-01-01T00:00:00Z",
        validation_start_utc="2021-01-01T00:00:00Z",
        validation_end_utc="2021-06-01T00:00:00Z",
        oos_start_utc="2021-06-01T00:00:00Z",
        oos_end_utc="2022-01-01T00:00:00Z",
        created_at_utc=created_at_utc,
    )
    after = datetime.now(UTC).replace(microsecond=0)

    assert campaign.created_at_utc == created_at_utc
    pin = OOSPromotionPolicyRepository(conn).get(campaign.id)
    assert pin is not None
    assert pin.recorded_at_utc.endswith("Z")
    if expected_pin is not None:
        assert pin.recorded_at_utc == expected_pin
    else:
        inserted_at = datetime.fromisoformat(pin.recorded_at_utc.replace("Z", "+00:00"))
        assert before <= inserted_at <= after



def test_migration_064_upgrades_63_without_backfill() -> None:
    conn = sqlite3.connect(":memory:")
    assert apply_migrations(conn, target_version=63) == 63
    assert conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' "
        "AND name='campaign_oos_promotion_policies'"
    ).fetchone() is None
    campaign = CampaignRepository(conn).create(
        campaign_id="legacy",
        spec_json="{}",
        limits=_LIMITS,
        train_start_utc="2020-01-01T00:00:00Z",
        train_end_utc="2021-01-01T00:00:00Z",
        validation_start_utc="2021-01-01T00:00:00Z",
        validation_end_utc="2021-06-01T00:00:00Z",
        oos_start_utc="2021-06-01T00:00:00Z",
        oos_end_utc="2022-01-01T00:00:00Z",
        created_at_utc="2026-01-01T00:00:00Z",
    )

    assert apply_migrations(conn, target_version=64) == 64
    assert conn.execute("SELECT COUNT(*) FROM campaign_oos_promotion_policies").fetchone()[0] == 0
    assert OOSPromotionPolicyRepository(conn).get(campaign.id) is None
    triggers = conn.execute(
        "SELECT name FROM sqlite_master WHERE type='trigger' "
        "AND tbl_name='campaign_oos_promotion_policies' ORDER BY name"
    ).fetchall()
    assert triggers == [
        ("campaign_oos_promotion_policy_no_delete",),
        ("campaign_oos_promotion_policy_no_reinsert",),
        ("campaign_oos_promotion_policy_no_update",),
    ]


def test_migration_064_clean_schema_matches_upgrade_schema() -> None:
    upgraded = sqlite3.connect(":memory:")
    clean = sqlite3.connect(":memory:")
    apply_migrations(upgraded, target_version=63)
    apply_migrations(upgraded, target_version=64)
    apply_migrations(clean, target_version=64)

    def objects(conn: sqlite3.Connection) -> list[tuple[str, str, str]]:
        return conn.execute(
            "SELECT type,name,sql FROM sqlite_master "
            "WHERE name NOT LIKE 'sqlite_%' ORDER BY type,name"
        ).fetchall()

    assert objects(upgraded) == objects(clean)
