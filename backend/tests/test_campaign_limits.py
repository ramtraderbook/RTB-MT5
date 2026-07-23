"""Tests for `rtb.campaign.limits` (PR2, Phase 4 of change
`phase-4-campaign-state-machine`).

Mandatory RED tests (task 4.2, plus the user-mandated
"each of the 6 limits... yields CAMPAIGN_REJECTED + exactly one audit
log row, atomically" requirement): written before
`rtb/campaign/limits.py` existed. At that point every test in this file
failed at collection (`ModuleNotFoundError: No module named
'rtb.campaign.limits'`). They now pass against the implementation.

Covers spec `campaign-limits`, requirement "Exceeding Any Limit
Deterministically Rejects the Campaign".
"""

from __future__ import annotations

import json
import sqlite3

import pytest

from rtb.campaign.errors import CampaignLimitExceededError, MissingLimitsError
from rtb.campaign.limits import (
    CampaignLimits,
    CampaignUsage,
    enforce_campaign_limits,
    first_violated_limit,
)
from rtb.storage import db
from rtb.storage.campaigns import CampaignRepository, TransitionLogRepository

_LIMITS = {
    "max_candidates": 10,
    "max_generations": 5,
    "max_optimization_passes": 3,
    "max_campaign_runtime_seconds": 3600,
    "max_parameter_count": 20,
    "max_strategy_complexity_score": 100.0,
}

_SAFE_USAGE = CampaignUsage(
    candidate_count=1,
    generation=1,
    optimization_passes=1,
    elapsed_runtime_seconds=1.0,
    parameter_count=1,
    complexity_score=1.0,
)


@pytest.fixture
def conn() -> sqlite3.Connection:
    return db.connect(":memory:")


def _make_campaign(conn: sqlite3.Connection, *, campaign_id: str = "camp_l"):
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
    )


class TestCampaignLimitsFromMapping:
    """Task 4.1: `CampaignLimits` frozen dataclass, 6 required fields, no
    defaults."""

    def test_from_mapping_builds_frozen_dataclass(self) -> None:
        limits = CampaignLimits.from_mapping(_LIMITS)
        assert limits.max_candidates == 10
        assert limits.max_optimization_passes == 3
        with pytest.raises(AttributeError):
            limits.max_candidates = 999  # type: ignore[misc]

    @pytest.mark.parametrize("missing_key", sorted(_LIMITS))
    def test_from_mapping_raises_on_missing_key(self, missing_key: str) -> None:
        partial = dict(_LIMITS)
        del partial[missing_key]
        with pytest.raises(MissingLimitsError):
            CampaignLimits.from_mapping(partial)

    @pytest.mark.parametrize("zero_key", sorted(_LIMITS))
    def test_from_mapping_raises_on_non_positive_value(self, zero_key: str) -> None:
        bad = dict(_LIMITS)
        bad[zero_key] = 0
        with pytest.raises(MissingLimitsError):
            CampaignLimits.from_mapping(bad)

    @pytest.mark.parametrize("value", [float("inf"), float("nan")])
    def test_from_mapping_raises_on_non_finite_float_value(self, value: float) -> None:
        bad = dict(_LIMITS)
        bad["max_campaign_runtime_seconds"] = value
        with pytest.raises(MissingLimitsError):
            CampaignLimits.from_mapping(bad)

    def test_from_mapping_raises_on_fractional_integer_limit(self) -> None:
        bad = dict(_LIMITS)
        bad["max_candidates"] = 2.9
        with pytest.raises(MissingLimitsError):
            CampaignLimits.from_mapping(bad)

    def test_from_mapping_accepts_whole_number_float_for_integer_limit(self) -> None:
        good = dict(_LIMITS)
        good["max_candidates"] = 10.0
        limits = CampaignLimits.from_mapping(good)
        assert limits.max_candidates == 10

    def test_from_mapping_accepts_large_whole_number_int_above_2_pow_53(self) -> None:
        """Precision regression (scoped re-judgment R2-2): a genuinely
        integral `int` count limit above `2**53` must NOT be
        false-rejected as "fractional" -- `int` values are integral by
        definition and never go through the `float()` round-trip that
        would lose precision at this magnitude."""
        large = 2**53 + 1
        good = dict(_LIMITS)
        good["max_candidates"] = large
        limits = CampaignLimits.from_mapping(good)
        assert limits.max_candidates == large


class TestFirstViolatedLimitPureFunction:
    """Deterministic, pure boundary check -- no DB access, no clock
    reads, first-violation-wins in the design's fixed order."""

    def test_no_violation_returns_none(self) -> None:
        limits = CampaignLimits.from_mapping(_LIMITS)
        assert first_violated_limit(limits, _SAFE_USAGE) is None

    def test_first_violation_wins_when_multiple_exceeded(self) -> None:
        limits = CampaignLimits.from_mapping(_LIMITS)
        usage = CampaignUsage(
            candidate_count=999,  # violates max_candidates (checked first)
            generation=999,  # also violates max_generations
            optimization_passes=1,
            elapsed_runtime_seconds=1.0,
            parameter_count=1,
            complexity_score=1.0,
        )
        assert first_violated_limit(limits, usage) == "max_candidates"


class TestEachLimitRejectsCampaignAtomically:
    """Task 4.2 + 4.3 + user-mandated requirement: each of the 6 limits,
    when hit, yields CAMPAIGN_REJECTED + exactly one audit log row, in
    one transaction, and raises `CampaignLimitExceededError`."""

    @pytest.mark.parametrize(
        "violating_usage,expected_name",
        [
            (
                CampaignUsage(
                    candidate_count=11, generation=1, optimization_passes=1,
                    elapsed_runtime_seconds=1.0, parameter_count=1, complexity_score=1.0,
                ),
                "max_candidates",
            ),
            (
                CampaignUsage(
                    candidate_count=1, generation=6, optimization_passes=1,
                    elapsed_runtime_seconds=1.0, parameter_count=1, complexity_score=1.0,
                ),
                "max_generations",
            ),
            (
                CampaignUsage(
                    candidate_count=1, generation=1, optimization_passes=4,
                    elapsed_runtime_seconds=1.0, parameter_count=1, complexity_score=1.0,
                ),
                "max_optimization_passes",
            ),
            (
                CampaignUsage(
                    candidate_count=1, generation=1, optimization_passes=1,
                    elapsed_runtime_seconds=3600.0, parameter_count=1, complexity_score=1.0,
                ),
                "max_campaign_runtime_seconds",
            ),
            (
                CampaignUsage(
                    candidate_count=1, generation=1, optimization_passes=1,
                    elapsed_runtime_seconds=1.0, parameter_count=21, complexity_score=1.0,
                ),
                "max_parameter_count",
            ),
            (
                CampaignUsage(
                    candidate_count=1, generation=1, optimization_passes=1,
                    elapsed_runtime_seconds=1.0, parameter_count=1, complexity_score=101.0,
                ),
                "max_strategy_complexity_score",
            ),
        ],
        ids=[
            "max_candidates",
            "max_generations",
            "max_optimization_passes",
            "max_campaign_runtime_seconds",
            "max_parameter_count",
            "max_strategy_complexity_score",
        ],
    )
    def test_limit_violation_rejects_campaign_and_logs_once(
        self, conn: sqlite3.Connection, violating_usage: CampaignUsage, expected_name: str
    ) -> None:
        campaign = _make_campaign(conn, campaign_id=f"camp_limit_{expected_name}")

        with pytest.raises(CampaignLimitExceededError):
            enforce_campaign_limits(
                conn, campaign=campaign, usage=violating_usage, now_utc="2020-06-01T00:00:00Z"
            )

        reloaded = CampaignRepository(conn).get(campaign.campaign_id)
        assert reloaded.state == "CAMPAIGN_REJECTED"

        logs = TransitionLogRepository(conn).list_for_campaign(campaign.id)
        assert len(logs) == 1
        assert logs[0].to_state == "CAMPAIGN_REJECTED"
        assert logs[0].reason == f"limit:{expected_name}"

    def test_no_violation_is_a_noop_and_writes_nothing(self, conn: sqlite3.Connection) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_limit_ok")

        enforce_campaign_limits(
            conn, campaign=campaign, usage=_SAFE_USAGE, now_utc="2020-06-01T00:00:00Z"
        )

        reloaded = CampaignRepository(conn).get(campaign.campaign_id)
        assert reloaded.state == "ACTIVE"
        logs = TransitionLogRepository(conn).list_for_campaign(campaign.id)
        assert len(logs) == 0


class TestConcurrentDoubleRejectNoDuplicateAuditRow:
    """F-E (change `phase-6-backtests-immutability`): the rejection UPDATE
    carries a `state = 'ACTIVE'` predicate and the audit `transition_log`
    row is appended ONLY when that UPDATE actually changed a row
    (`cursor.rowcount == 1`). A second reject against an already-
    CAMPAIGN_REJECTED campaign is therefore a no-op UPDATE that appends NO
    duplicate audit row (which would otherwise carry a stale `from_state`),
    while still raising `CampaignLimitExceededError`."""

    def test_second_reject_appends_no_duplicate_audit_row(
        self, conn: sqlite3.Connection
    ) -> None:
        campaign = _make_campaign(conn, campaign_id="camp_double_reject")
        violating_usage = CampaignUsage(
            candidate_count=999,  # violates max_candidates
            generation=1,
            optimization_passes=1,
            elapsed_runtime_seconds=1.0,
            parameter_count=1,
            complexity_score=1.0,
        )

        with pytest.raises(CampaignLimitExceededError):
            enforce_campaign_limits(
                conn, campaign=campaign, usage=violating_usage, now_utc="2020-06-01T00:00:00Z"
            )

        reloaded = CampaignRepository(conn).get(campaign.campaign_id)
        assert reloaded.state == "CAMPAIGN_REJECTED"
        logs_after_first = TransitionLogRepository(conn).list_for_campaign(campaign.id)
        assert len(logs_after_first) == 1

        # A second reject reuses the SAME (now stale, still-ACTIVE) campaign
        # snapshot -- a concurrent double-reject. The UPDATE's ACTIVE
        # predicate makes it a no-op, and no second audit row is appended,
        # but the limit error is still raised.
        with pytest.raises(CampaignLimitExceededError):
            enforce_campaign_limits(
                conn, campaign=campaign, usage=violating_usage, now_utc="2020-06-01T00:00:05Z"
            )

        logs_after_second = TransitionLogRepository(conn).list_for_campaign(campaign.id)
        assert len(logs_after_second) == 1
        assert logs_after_second[0].reason == "limit:max_candidates"


class TestReadTimeFailClosedOnLegacyInvalidLimits:
    """Residual A2 (fresh branch `fix/phase-4-jd-residuals`): this is NOT
    a behavioral backfill -- silently accepting an inf/nan/fractional
    persisted limit would reintroduce the exact bug F6/F7/F8 fixed.
    `CampaignLimits.from_mapping()` runs on every READ of a persisted
    campaign's limits (not only at creation) and deliberately fails
    closed, with a typed error, on any structurally-invalid value --
    including one that predates this validation and was never rejected
    at its own creation time."""

    def test_from_mapping_rejects_simulated_legacy_infinite_runtime(self) -> None:
        """Directly simulates a limits mapping shaped like a row
        persisted BEFORE this validation existed (F6): an `inf`
        `max_campaign_runtime_seconds`."""
        legacy = dict(_LIMITS)
        legacy["max_campaign_runtime_seconds"] = float("inf")

        with pytest.raises(MissingLimitsError):
            CampaignLimits.from_mapping(legacy)

    def test_from_mapping_rejects_int_too_large_for_float_as_typed_error(self) -> None:
        """An `int` too large to convert to a float (e.g. `10**400`, which
        the `json` module decodes without bound) must fail closed with the
        typed `MissingLimitsError`, NOT escape as an untyped `OverflowError`
        from `math.isfinite()` -- the validator promises a typed error on
        every structurally-invalid persisted value (scoped re-judgment R3,
        finding A2 residual)."""
        legacy = dict(_LIMITS)
        legacy["max_campaign_runtime_seconds"] = 10**400

        with pytest.raises(MissingLimitsError):
            CampaignLimits.from_mapping(legacy)

    def test_legacy_persisted_campaign_with_infinite_limit_fails_closed_on_read(
        self, conn: sqlite3.Connection
    ) -> None:
        """A raw INSERT bypasses `CampaignRepository.create()`'s own
        creation-time gate entirely -- the only way to get a
        structurally-invalid `limits_json` into the table at all, exactly
        modeling a row that predates this validation. Reading it back via
        `CampaignRepository.get()` and validating its limits must still
        fail closed, typed -- never silently accept the legacy value."""
        legacy_limits = dict(_LIMITS)
        legacy_limits["max_campaign_runtime_seconds"] = float("inf")
        # `json.dumps` emits the (non-standard, but Python-`json`-round-
        # trippable) `Infinity` token for `float("inf")` -- exactly what a
        # pre-F6 write would have persisted.
        legacy_limits_json = json.dumps(legacy_limits, sort_keys=True)
        conn.execute(
            "INSERT INTO campaigns "
            "(campaign_id, spec_json, limits_json, train_start_utc, train_end_utc, "
            "validation_start_utc, validation_end_utc, oos_start_utc, oos_end_utc, "
            "state, created_at_utc) VALUES "
            "('camp_legacy_infinite', '{}', ?, '2020-01-01T00:00:00Z', "
            "'2021-01-01T00:00:00Z', '2021-01-01T00:00:00Z', '2021-06-01T00:00:00Z', "
            "'2021-06-01T00:00:00Z', '2022-01-01T00:00:00Z', 'ACTIVE', "
            "'2020-01-01T00:00:00Z')",
            (legacy_limits_json,),
        )
        conn.commit()

        campaign = CampaignRepository(conn).get("camp_legacy_infinite")
        assert campaign.limits["max_campaign_runtime_seconds"] == float("inf")

        with pytest.raises(MissingLimitsError):
            CampaignLimits.from_mapping(campaign.limits)

        with pytest.raises(MissingLimitsError):
            enforce_campaign_limits(
                conn, campaign=campaign, usage=_SAFE_USAGE, now_utc="2020-06-01T00:00:00Z"
            )
