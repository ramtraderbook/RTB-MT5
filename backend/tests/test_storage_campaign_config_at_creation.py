"""Tests for `CampaignRepository.create(robustness_config=...)` -- the
campaign's canonical robustness config bound at CREATION instead of by
whichever candidate happened to drive the campaign first (change
`campaign-config-bound-at-creation`).

Scope note: this file pins the STORAGE contract only -- atomicity of the
two-row write, and how the creation-time row and the pre-existing
`CampaignRobustnessConfigRepository.put_once()` drive-time writer relate
to each other. The HTTP surface that makes the declaration mandatory in
production lives in `test_api_campaign_create.py`.
"""

from __future__ import annotations

import hashlib
import sqlite3

import pytest

from rtb.campaign.errors import RobustnessConfigMismatchError
from rtb.fidelity import ExecutionFidelityPolicy
from rtb.oos_metrics import OOSPromotionPolicy
from rtb.storage import db
from rtb.storage.campaigns import (
    CampaignRepository,
    CampaignRobustnessConfigInput,
    CampaignRobustnessConfigRepository,
)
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

# Four canonical-shaped strings. They are opaque to the storage layer --
# `create()` and `put_once()` both store and compare them as BYTES, never
# decoding them -- so literals are the honest fixture here; producing them
# from real engine dataclasses is `rtb.api.models`' job and is pinned in
# `test_api_campaign_create.py`.
_OMITTED = object()

_CONFIG = CampaignRobustnessConfigInput(
    walk_forward_json='{"n_folds":5}',
    sensitivity_json='{"perturbations":[]}',
    monte_carlo_json='{"n_simulations":1000,"seed":null}',
    optimization_json='{"axes":[]}',
)


@pytest.fixture
def conn() -> sqlite3.Connection:
    connection = db.connect(":memory:")
    try:
        yield connection
    finally:
        connection.close()


def _create(
    conn: sqlite3.Connection,
    *,
    campaign_id: str = "camp_001",
    robustness_config: CampaignRobustnessConfigInput | None = None,
    screening_opt_in: bool = False,
    execution_fidelity: ExecutionFidelityPolicy | None | object = _OMITTED,
):
    kwargs = (
        {} if execution_fidelity is _OMITTED
        else {"execution_fidelity": execution_fidelity}
    )
    return CampaignRepository(conn).create(
        campaign_id=campaign_id,
        spec_json="{}",
        limits=_LIMITS,
        train_start_utc="2020-01-01T00:00:00Z",
        train_end_utc="2021-01-01T00:00:00Z",
        validation_start_utc="2021-01-01T00:00:00Z",
        validation_end_utc="2021-06-01T00:00:00Z",
        oos_start_utc="2021-06-01T00:00:00Z",
        oos_end_utc="2022-01-01T00:00:00Z",
        created_at_utc="2020-01-01T00:00:00Z",
        robustness_config=robustness_config,
        screening_opt_in=screening_opt_in,
        **kwargs,
    )


class TestScreeningExecutionFidelityAtCreation:
    def test_omitted_fidelity_pins_canonical_policy(self, conn: sqlite3.Connection) -> None:
        campaign = _create(conn)
        policy = ExecutionFidelityPolicy()
        assert conn.execute(
            "SELECT policy_json, policy_sha256 FROM campaign_execution_fidelity_policies "
            "WHERE campaign_id=?", (campaign.id,)
        ).fetchone() == (policy.canonical_json(), policy.canonical_sha256())

    def test_explicit_null_fidelity_refuses_before_campaign_insert(
        self, conn: sqlite3.Connection
    ) -> None:
        with pytest.raises(ValueError, match="must not be null"):
            _create(conn, execution_fidelity=None)
        assert conn.execute("SELECT COUNT(*) FROM campaigns").fetchone()[0] == 0

    def test_opt_in_omission_pins_canonical_policy(self, conn: sqlite3.Connection) -> None:
        assert _create(conn, screening_opt_in=True).screening_opt_in == 1

    def test_opt_in_pins_policy_in_the_creation_transaction(self, conn: sqlite3.Connection) -> None:
        policy = ExecutionFidelityPolicy()
        campaign = _create(
            conn, screening_opt_in=True, execution_fidelity=policy
        )
        assert conn.execute(
            "SELECT policy_json, policy_sha256, recorded_at_utc "
            "FROM campaign_execution_fidelity_policies WHERE campaign_id=?",
            (campaign.id,),
        ).fetchone() == (
            policy.canonical_json(),
            policy.canonical_sha256(),
            "2020-01-01T00:00:00Z",
        )

    def test_fidelity_pin_normalizes_legacy_campaign_timestamp(
        self, conn: sqlite3.Connection
    ) -> None:
        policy = ExecutionFidelityPolicy()
        campaign = CampaignRepository(conn).create(
            campaign_id="fidelity-normalized-timestamp",
            spec_json="{}",
            limits=_LIMITS,
            train_start_utc="2020-01-01T00:00:00Z",
            train_end_utc="2021-01-01T00:00:00Z",
            validation_start_utc="2021-01-01T00:00:00Z",
            validation_end_utc="2021-06-01T00:00:00Z",
            oos_start_utc="2021-06-01T00:00:00Z",
            oos_end_utc="2022-01-01T00:00:00Z",
            created_at_utc="2020-01-01T00:00:00+00:00",
            execution_fidelity=policy,
        )

        assert campaign.created_at_utc == "2020-01-01T00:00:00+00:00"
        assert conn.execute(
            "SELECT recorded_at_utc FROM campaign_execution_fidelity_policies "
            "WHERE campaign_id=?",
            (campaign.id,),
        ).fetchone() == ("2020-01-01T00:00:00Z",)

    def test_pre_fidelity_schema_keeps_direct_campaign_creation_legacy_compatible(self) -> None:
        conn = sqlite3.connect(":memory:")
        apply_migrations(conn, target_version=57)

        campaign = CampaignRepository(conn).create(
            campaign_id="pre-fidelity",
            spec_json="{}",
            limits=_LIMITS,
            train_start_utc="2020-01-01T00:00:00Z",
            train_end_utc="2021-01-01T00:00:00Z",
            validation_start_utc="2021-01-01T00:00:00Z",
            validation_end_utc="2021-06-01T00:00:00Z",
            oos_start_utc="2021-06-01T00:00:00Z",
            oos_end_utc="2022-01-01T00:00:00Z",
            created_at_utc="2020-01-01T00:00:00Z",
        )

        assert campaign.campaign_id == "pre-fidelity"
        assert conn.execute("SELECT COUNT(*) FROM campaigns").fetchone() == (1,)
        assert conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' "
            "AND name='campaign_execution_fidelity_policies'"
        ).fetchone() is None


class TestCreationTimeBindingIsAtomic:
    """Pins: the campaign row and its declared robustness-config row are
    written in ONE transaction -- both land or neither does. A campaign
    that exists WITHOUT the config it was asked to declare would be worse
    than no feature at all: its next drive's `put_once()` would silently
    bind whatever that drive passed in, which is the exact invisible side
    effect this change exists to remove."""

    def test_both_rows_land_together(self, conn: sqlite3.Connection) -> None:
        campaign = _create(conn, robustness_config=_CONFIG)

        record = CampaignRobustnessConfigRepository(conn).get(campaign.id)
        assert record is not None
        assert record.walk_forward_json == _CONFIG.walk_forward_json
        assert record.sensitivity_json == _CONFIG.sensitivity_json
        assert record.monte_carlo_json == _CONFIG.monte_carlo_json
        assert record.optimization_json == _CONFIG.optimization_json

    def test_config_row_timestamp_is_the_campaigns_own_creation_instant(
        self, conn: sqlite3.Connection
    ) -> None:
        """Pins the single-sourcing of the timestamp: the config row's
        `recorded_at_utc` IS the campaign's `created_at_utc`, not a second
        clock reading. Two independent readings could disagree, and this
        row is immutable, so the disagreement would be permanent."""
        campaign = _create(conn, robustness_config=_CONFIG)

        record = CampaignRobustnessConfigRepository(conn).get(campaign.id)
        assert record is not None
        assert record.recorded_at_utc == campaign.created_at_utc

    def test_a_failure_writing_the_config_row_leaves_no_campaign_row(
        self, conn: sqlite3.Connection
    ) -> None:
        """PROVES the rollback rather than asserting the intent: a
        `NULL` in a `NOT NULL` column makes the SECOND statement of the
        transaction fail while the FIRST (the `campaigns` INSERT) has
        already executed. `CampaignRobustnessConfigInput` is a plain
        dataclass with no runtime type check, so constructing a malformed
        one is the smallest real way to reach that state -- there is no
        monkeypatching here, the database itself rejects the write.

        After the refusal BOTH tables must be empty. A `campaigns` row
        surviving alone would be the half-declared campaign described in
        this class's docstring."""
        malformed = CampaignRobustnessConfigInput(
            walk_forward_json=None,  # type: ignore[arg-type]
            sensitivity_json=_CONFIG.sensitivity_json,
            monte_carlo_json=_CONFIG.monte_carlo_json,
            optimization_json=_CONFIG.optimization_json,
        )

        with pytest.raises(sqlite3.IntegrityError):
            _create(conn, robustness_config=malformed)

        assert conn.execute("SELECT COUNT(*) FROM campaigns").fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM campaign_robustness_configs").fetchone()[0] == 0


class TestDriveTimePutOnceAgainstADeclaredCampaign:
    """Pins how the pre-existing drive-time writer behaves once a campaign
    already declared its config at creation. The whole back-compat claim
    rests on `put_once()` needing NO change: it must find the row, verify
    it, and return -- never insert a second one, and never accept a
    different config just because it arrived through the driver."""

    def test_matching_put_once_is_a_verify_only_no_op(self, conn: sqlite3.Connection) -> None:
        campaign = _create(conn, robustness_config=_CONFIG)
        before = CampaignRobustnessConfigRepository(conn).get(campaign.id)
        assert before is not None

        returned = CampaignRobustnessConfigRepository(conn).put_once(
            campaign.id,
            walk_forward_json=_CONFIG.walk_forward_json,
            sensitivity_json=_CONFIG.sensitivity_json,
            monte_carlo_json=_CONFIG.monte_carlo_json,
            optimization_json=_CONFIG.optimization_json,
            # A LATER timestamp than the campaign's own: if this call were
            # inserting (or overwriting) rather than verifying, the stored
            # `recorded_at_utc` below would move to it.
            recorded_at_utc="2020-06-01T00:00:00Z",
        )

        assert returned == before
        assert returned.recorded_at_utc == "2020-01-01T00:00:00Z"
        assert conn.execute("SELECT COUNT(*) FROM campaign_robustness_configs").fetchone()[0] == 1

    def test_disagreeing_put_once_is_still_refused(self, conn: sqlite3.Connection) -> None:
        """Pins that binding at creation does NOT soften the write-once
        rule: a drive whose config differs from the declaration is refused
        exactly as it is refused against a first-drive-bound row, and the
        error names the disagreeing field."""
        campaign = _create(conn, robustness_config=_CONFIG)

        with pytest.raises(RobustnessConfigMismatchError) as excinfo:
            CampaignRobustnessConfigRepository(conn).put_once(
                campaign.id,
                walk_forward_json='{"n_folds":9}',
                sensitivity_json=_CONFIG.sensitivity_json,
                monte_carlo_json=_CONFIG.monte_carlo_json,
                optimization_json=_CONFIG.optimization_json,
                recorded_at_utc="2020-06-01T00:00:00Z",
            )

        assert "walk_forward_json" in str(excinfo.value)
        stored = CampaignRobustnessConfigRepository(conn).get(campaign.id)
        assert stored is not None
        assert stored.walk_forward_json == _CONFIG.walk_forward_json


class TestBackCompatCampaignCreatedWithoutAConfig:
    """Pins that omitting `robustness_config` keeps TODAY's behaviour
    exactly: no row at creation, and the first drive's `put_once()` binds
    it. Every campaign already persisted in an existing database is on
    this path, so a regression here would strand them."""

    def test_no_config_row_is_written_at_creation(self, conn: sqlite3.Connection) -> None:
        campaign = _create(conn)

        assert CampaignRobustnessConfigRepository(conn).get(campaign.id) is None
        assert conn.execute("SELECT COUNT(*) FROM campaign_robustness_configs").fetchone()[0] == 0

    def test_first_drive_binds_the_config_exactly_as_before(
        self, conn: sqlite3.Connection
    ) -> None:
        campaign = _create(conn)

        inserted = CampaignRobustnessConfigRepository(conn).put_once(
            campaign.id,
            walk_forward_json=_CONFIG.walk_forward_json,
            sensitivity_json=_CONFIG.sensitivity_json,
            monte_carlo_json=_CONFIG.monte_carlo_json,
            optimization_json=_CONFIG.optimization_json,
            recorded_at_utc="2020-06-01T00:00:00Z",
        )

        assert inserted.walk_forward_json == _CONFIG.walk_forward_json
        # The drive's OWN timestamp, not the campaign's -- proving this row
        # really was written by `put_once()` and not by `create()`.
        assert inserted.recorded_at_utc == "2020-06-01T00:00:00Z"

    def test_a_second_drive_with_a_different_config_is_refused(
        self, conn: sqlite3.Connection
    ) -> None:
        """The unchanged first-drive-self-certifies behaviour, pinned
        alongside its consequence: once bound, a different config is
        refused. This is the residual the creation-time declaration makes
        VISIBLE rather than removes."""
        campaign = _create(conn)
        repo = CampaignRobustnessConfigRepository(conn)
        repo.put_once(
            campaign.id,
            walk_forward_json=_CONFIG.walk_forward_json,
            sensitivity_json=_CONFIG.sensitivity_json,
            monte_carlo_json=_CONFIG.monte_carlo_json,
            optimization_json=_CONFIG.optimization_json,
            recorded_at_utc="2020-06-01T00:00:00Z",
        )

        with pytest.raises(RobustnessConfigMismatchError):
            repo.put_once(
                campaign.id,
                walk_forward_json=_CONFIG.walk_forward_json,
                sensitivity_json='{"perturbations":[{"name":"rsi_period"}]}',
                monte_carlo_json=_CONFIG.monte_carlo_json,
                optimization_json=_CONFIG.optimization_json,
                recorded_at_utc="2020-07-01T00:00:00Z",
            )


class TestOOSPromotionPolicyAtCreation:
    def test_repository_default_pins_explicit_none(self, conn: sqlite3.Connection) -> None:
        campaign = _create(conn)
        pin = OOSPromotionPolicyRepository(conn).get(campaign.id)
        assert pin is not None
        assert pin.policy is None
        assert pin.policy_json == '{"name":"none","version":1}'

    def test_repository_professional_pins_exact_v3_bytes(self, conn: sqlite3.Connection) -> None:
        policy = OOSPromotionPolicy.calibrated_defaults()
        campaign = CampaignRepository(conn).create(
            campaign_id="camp_professional", spec_json="{}", limits=_LIMITS,
            train_start_utc="2020-01-01T00:00:00Z", train_end_utc="2021-01-01T00:00:00Z",
            validation_start_utc="2021-01-01T00:00:00Z", validation_end_utc="2021-06-01T00:00:00Z",
            oos_start_utc="2021-06-01T00:00:00Z", oos_end_utc="2022-01-01T00:00:00Z",
            created_at_utc="2020-01-01T00:00:00Z", oos_promotion_policy=policy,
        )
        pin = OOSPromotionPolicyRepository(conn).get(campaign.id)
        assert pin is not None
        assert (pin.policy_json, pin.policy_sha256, pin.policy) == (
            policy.canonical_json(),
            hashlib.sha256(policy.canonical_json().encode()).hexdigest(),
            policy,
        )

    def test_policy_pin_failure_rolls_back_campaign(
        self, conn: sqlite3.Connection, monkeypatch
    ) -> None:
        def fail(*_args, **_kwargs):
            raise RuntimeError("controlled policy pin failure")

        monkeypatch.setattr(OOSPromotionPolicyRepository, "_pin_once", fail)
        with pytest.raises(RuntimeError, match="controlled policy pin failure"):
            _create(conn)
        assert conn.execute("SELECT COUNT(*) FROM campaigns").fetchone() == (0,)
