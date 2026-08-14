from __future__ import annotations

import sqlite3

import pytest

from rtb.campaign.approval_gate import _professional_evidence_if_required
from rtb.campaign.errors import IncompleteApprovalEvidenceError
from rtb.causality import (
    CausalityEvidenceRepository,
    CausalityPreconditionError,
    CausalityVerdict,
    CausalObservation,
    StrategyCausalityMetadata,
    require_oos_causality_precondition,
    validate_causality,
)
from rtb.storage.campaigns import Campaign, Candidate


def _metadata(**overrides: object) -> StrategyCausalityMetadata:
    values: dict[str, object] = {
        "required_warmup_bars": 50,
        "available_warmup_bars": 100,
        "observations": (
            CausalObservation(
                rule_id="h4-trend",
                timeframe="H4",
                source_open_utc="2026-01-01T08:00:00Z",
                source_close_utc="2026-01-01T12:00:00Z",
                available_at_utc="2026-01-01T12:00:00Z",
                decision_at_utc="2026-01-01T12:00:00Z",
            ),
        ),
    }
    values.update(overrides)
    return StrategyCausalityMetadata(**values)


def test_future_value_read_is_typed_rejection_with_timestamp() -> None:
    result = validate_causality(
        _metadata(
            observations=(
                CausalObservation(
                    rule_id="future-h4-close",
                    timeframe="H4",
                    source_open_utc="2026-01-01T12:00:00Z",
                    source_close_utc="2026-01-01T16:00:00Z",
                    available_at_utc="2026-01-01T16:00:00Z",
                    decision_at_utc="2026-01-01T12:00:00Z",
                ),
            )
        )
    )

    assert result.verdict is CausalityVerdict.REJECT
    assert result.issues[0].rule == "LOOKAHEAD"
    assert result.issues[0].decision_at_utc == "2026-01-01T12:00:00Z"


def test_absent_warmup_metadata_is_inconclusive() -> None:
    result = validate_causality(_metadata(required_warmup_bars=None))
    assert result.verdict is CausalityVerdict.INCONCLUSIVE
    assert {issue.rule for issue in result.issues} == {"WARMUP_METADATA_MISSING"}


def test_empty_observation_evidence_is_inconclusive() -> None:
    result = validate_causality(_metadata(observations=()))
    assert result.verdict is CausalityVerdict.INCONCLUSIVE
    assert {issue.rule for issue in result.issues} == {"OBSERVATIONS_MISSING"}


def test_insufficient_warmup_and_misaligned_timeframe_reject() -> None:
    result = validate_causality(
        _metadata(
            available_warmup_bars=20,
            observations=(
                CausalObservation(
                    rule_id="misaligned-h4",
                    timeframe="H4",
                    source_open_utc="2026-01-01T09:00:00Z",
                    source_close_utc="2026-01-01T13:00:00Z",
                    available_at_utc="2026-01-01T12:00:00Z",
                    decision_at_utc="2026-01-01T14:00:00Z",
                ),
            ),
        )
    )
    assert result.verdict is CausalityVerdict.REJECT
    assert {issue.rule for issue in result.issues} == {"WARMUP_INSUFFICIENT", "TIMEFRAME_ALIGNMENT"}


def test_typed_causality_evidence_is_append_only() -> None:
    conn = sqlite3.connect(":memory:")
    from rtb.storage.schema import apply_migrations

    apply_migrations(conn)
    result = validate_causality(_metadata())
    repo = CausalityEvidenceRepository(conn)
    saved = repo.append(candidate_id=41, result=result, recorded_at_utc="2026-01-02T00:00:00Z")
    assert saved.verdict == "PASS"
    assert repo.get(41) == saved
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            "UPDATE causal_validation_results SET verdict='REJECT' WHERE id=?",
            (saved.id,),
        )


def test_oos_preflight_fails_before_dispatch_without_causal_pass() -> None:
    conn = sqlite3.connect(":memory:")
    conn.executescript(
        "CREATE TABLE campaign_execution_profiles(campaign_id INTEGER);"
        "CREATE TABLE causal_validation_results(candidate_id INTEGER, verdict TEXT);"
        "INSERT INTO campaign_execution_profiles VALUES (7);"
    )
    with pytest.raises(CausalityPreconditionError, match="not launched or spent"):
        require_oos_causality_precondition(
            conn, campaign_id=7, candidate_id=9, candidate_key="cand-9"
        )
    conn.execute("INSERT INTO causal_validation_results VALUES (9, 'PASS')")
    require_oos_causality_precondition(
        conn, campaign_id=7, candidate_id=9, candidate_key="cand-9"
    )


def test_legacy_temporal_stability_cannot_satisfy_professional_freeze() -> None:
    conn = sqlite3.connect(":memory:")
    conn.executescript(
        "CREATE TABLE campaign_execution_profiles(campaign_id INTEGER);"
        "CREATE TABLE causal_validation_results(candidate_id INTEGER, verdict TEXT);"
        "CREATE TABLE true_walk_forward_results(candidate_id INTEGER, verdict TEXT);"
        "CREATE TABLE professional_approval_evidence("
        "id INTEGER, candidate_id INTEGER, policy_json TEXT, lineage_json TEXT,"
        "lineage_sha256 TEXT, tester_profile_status TEXT, statistical_status TEXT,"
        "causality_status TEXT, walk_forward_status TEXT, recorded_at_utc TEXT);"
        "INSERT INTO campaign_execution_profiles VALUES (7);"
        "INSERT INTO causal_validation_results VALUES (9, 'PASS');"
        "INSERT INTO professional_approval_evidence VALUES "
        "(1,9,'{}','{}','digest','PASS','PASS','PASS','PASS','now');"
    )
    campaign = Campaign(
        7, "camp", "{}", "{}", "a", "b", "c", "d", "e", "f", "ACTIVE", "now"
    )
    candidate = Candidate(9, 7, "cand", "MONTE_CARLO_PASSED", "{}", None, 1, 1, 1, 1.0, "now")
    with pytest.raises(IncompleteApprovalEvidenceError, match="temporal-stability/legacy"):
        _professional_evidence_if_required(conn, campaign=campaign, candidate=candidate)
