from __future__ import annotations

import dataclasses
import hashlib
import json
import sqlite3

import pytest

from rtb.storage import db, schema
from rtb.storage.campaigns import (
    CampaignExecutionProfileInput,
    CampaignRepository,
    ExecutionProfileRepository,
)
from rtb.tester.profile import (
    InconclusiveExecutionProfileError,
)
from rtb.tester.profile import (
    TesterExecutionProfile as ExecutionProfile,
)


def _profile(*, model: int = 4, spread_points: float = 12.0) -> ExecutionProfile:
    dataset_json = '{"entries":[{"path":"bases/eurusd.hcc","sha256":"abc"}],"version":1}'
    return ExecutionProfile(
        schema_version=1,
        model=model,
        deposit=10_000.0,
        currency="USD",
        leverage=100,
        terminal_id="research_01",
        terminal_build=5370,
        tester_agent="local",
        broker="Darwinex",
        data_server="Darwinex-Demo",
        account_mode="hedging",
        symbol="EURUSD",
        symbol_suffix="",
        symbol_digits=5,
        point=0.00001,
        contract_size=100_000.0,
        volume_min=0.01,
        volume_max=100.0,
        volume_step=0.01,
        stops_level_points=0,
        freeze_level_points=0,
        spread_points=spread_points,
        commission_per_lot=2.5,
        swap_long=-6.3,
        swap_short=2.1,
        slippage_points=3.0,
        sessions=("mon-fri:00:00-23:59",),
        timezone="UTC",
        dataset_snapshot_json=dataset_json,
        dataset_sha256=hashlib.sha256(dataset_json.encode()).hexdigest(),
    )


def _binding(profile: ExecutionProfile) -> CampaignExecutionProfileInput:
    return CampaignExecutionProfileInput(
        schema_version=profile.schema_version,
        model=profile.model,
        profile_json=profile.canonical_json(),
        profile_sha256=profile.canonical_sha256(),
    )


def _create_campaign(
    conn: sqlite3.Connection,
    *,
    campaign_id: str = "camp-profile",
    profile: ExecutionProfile | None = None,
):
    return CampaignRepository(conn).create(
        campaign_id=campaign_id,
        spec_json="{}",
        limits={
            "max_candidates": 2,
            "max_generations": 2,
            "max_optimization_passes": 2,
            "max_campaign_runtime_seconds": 60.0,
            "max_parameter_count": 4,
            "max_strategy_complexity_score": 10.0,
        },
        train_start_utc="2025-01-01T00:00:00Z",
        train_end_utc="2025-06-01T00:00:00Z",
        validation_start_utc="2025-05-01T00:00:00Z",
        validation_end_utc="2025-06-01T00:00:00Z",
        oos_start_utc="2025-07-01T00:00:00Z",
        oos_end_utc="2025-08-01T00:00:00Z",
        created_at_utc="2026-08-14T00:00:00Z",
        execution_profile=_binding(profile) if profile else None,
    )


def test_profile_has_stable_canonical_hash_and_is_frozen() -> None:
    profile = _profile()
    reordered = json.dumps(json.loads(profile.canonical_json()), indent=2, sort_keys=False)

    assert profile.canonical_sha256() == hashlib.sha256(
        profile.canonical_json().encode()
    ).hexdigest()
    assert profile.canonical_json() != reordered
    assert ExecutionProfile.from_json(reordered) == profile
    assert ExecutionProfile.from_json(reordered).canonical_sha256() == (
        profile.canonical_sha256()
    )
    with pytest.raises(dataclasses.FrozenInstanceError):
        profile.model = 1  # type: ignore[misc]


def test_profile_rejects_dataset_hash_drift() -> None:
    with pytest.raises(ValueError, match="dataset_sha256"):
        dataclasses.replace(_profile(), dataset_sha256="0" * 64)


def test_decisive_model_one_is_inconclusive() -> None:
    profile = _profile(model=1)

    assert profile.decisive_status == "INCONCLUSIVE"
    with pytest.raises(InconclusiveExecutionProfileError, match="Model 4"):
        profile.require_decisive()


def test_campaign_creation_binds_profile_atomically_and_reuses_identity() -> None:
    conn = db.connect(":memory:")
    profile = _profile()
    campaign = _create_campaign(conn, profile=profile)
    second = _create_campaign(conn, campaign_id="camp-profile-2", profile=profile)
    repo = ExecutionProfileRepository(conn)

    first_projection = repo.project_for_campaign(campaign.id)
    second_projection = repo.project_for_campaign(second.id)
    rebound = repo.bind_once(
        campaign.id,
        profile=_binding(profile),
        recorded_at_utc="2026-08-14T02:00:00Z",
    )
    assert first_projection.profile_sha256 == profile.canonical_sha256()
    assert first_projection.provenance_status == "CURRENT"
    assert first_projection.decisive_status == "PROFILE_ELIGIBLE"
    assert rebound == first_projection
    assert second_projection.profile_id == first_projection.profile_id
    assert conn.execute("SELECT count(*) FROM tester_execution_profiles").fetchone() == (1,)
    assert conn.execute("SELECT count(*) FROM campaign_execution_profiles").fetchone() == (2,)


def test_bound_profile_drift_is_refused_without_mutation() -> None:
    conn = db.connect(":memory:")
    campaign = _create_campaign(conn, profile=_profile())
    repo = ExecutionProfileRepository(conn)
    before = repo.project_for_campaign(campaign.id)

    with pytest.raises(ValueError, match="different tester execution profile"):
        repo.bind_once(
            campaign.id,
            profile=_binding(_profile(spread_points=15.0)),
            recorded_at_utc="2026-08-14T01:00:00Z",
        )

    assert repo.project_for_campaign(campaign.id) == before


def test_profile_rows_and_bindings_are_structurally_write_once() -> None:
    conn = db.connect(":memory:")
    campaign = _create_campaign(conn, profile=_profile())
    profile_id = ExecutionProfileRepository(conn).project_for_campaign(campaign.id).profile_id

    with pytest.raises(sqlite3.IntegrityError, match="write-once"):
        conn.execute(
            "UPDATE tester_execution_profiles SET model = 1 WHERE id = ?", (profile_id,)
        )
    with pytest.raises(sqlite3.IntegrityError, match="write-once"):
        conn.execute("DELETE FROM tester_execution_profiles WHERE id = ?", (profile_id,))
    with pytest.raises(sqlite3.IntegrityError, match="write-once"):
        conn.execute(
            "DELETE FROM campaign_execution_profiles WHERE campaign_id = ?", (campaign.id,)
        )


def test_legacy_campaign_projects_without_fabricating_profile_authority() -> None:
    conn = db.connect(":memory:")
    campaign = _create_campaign(conn)

    projection = ExecutionProfileRepository(conn).project_for_campaign(campaign.id)

    assert projection.provenance_status == "LEGACY"
    assert projection.decisive_status == "INCONCLUSIVE"
    assert projection.profile_id is None
    assert projection.profile_sha256 is None


@pytest.mark.parametrize("old_version", [30, 32])
def test_v30_and_v32_migrate_forward_without_backfilling_profiles(old_version: int) -> None:
    conn = sqlite3.connect(":memory:")
    conn.execute("PRAGMA foreign_keys = ON")
    schema.apply_migrations(conn, target_version=old_version)
    # This row predates execution profiles and must stay truthful rather than
    # receiving a fabricated backfill.
    campaign = _create_campaign(conn)

    schema.apply_migrations(conn)

    assert schema.current_version(conn) == schema.latest_version()
    projection = ExecutionProfileRepository(conn).project_for_campaign(campaign.id)
    assert (projection.provenance_status, projection.decisive_status) == (
        "LEGACY",
        "INCONCLUSIVE",
    )
