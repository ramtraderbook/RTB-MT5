# ruff: noqa: E501
from __future__ import annotations

import dataclasses
import hashlib
import sqlite3
from pathlib import Path

import pytest

from rtb.campaign.approval_gate import _professional_evidence_if_required
from rtb.campaign.errors import IncompleteApprovalEvidenceError
from rtb.causality import (
    AuthenticatedCausalityEnvelope,
    CausalDependency,
    CausalityEvidenceRepository,
    CausalityPreconditionError,
    CausalityVerdict,
    CausalObservation,
    CausalRunIdentity,
    StrategyCausalityMetadata,
    validate_causality,
    validate_professional_causality,
)
from rtb.causality.precondition import require_oos_causality_precondition
from rtb.orchestrator.professional import ProfessionalEvidenceCoordinator
from rtb.storage.campaigns import Campaign, Candidate
from rtb.storage.evidence import HmacEvidenceAuthority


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
                available_warmup_bars=100,
            ),
        ),
    }
    values.update(overrides)
    return StrategyCausalityMetadata(**values)


def _identity(**overrides: object) -> CausalRunIdentity:
    values: dict[str, object] = {
        "campaign_id": "campaign-7",
        "campaign_profile_sha256": "0" * 64,
        "profile_sha256": "1" * 64,
        "candidate_id": "candidate-9",
        "design_sha256": "7" * 64,
        "code_sha256": "2" * 64,
        "causal_authority_sha256": "8" * 64,
        "attempt_id": "3" * 64,
        "reservation_sha256": "4" * 64,
        "receipt_sha256": "5" * 64,
        "attempt_outcome_sha256": "9" * 64,
        "report_sha256": "a" * 64,
        "diagnostic_run_sha256": "6" * 64,
        "terminal_id": "research_01", "terminal_build": 6000,
        "dataset_sha256": "b" * 64, "model": 4,
        "parameters_json": '{"period":20}', "period": "H1",
        "window_from_utc": "2026-01-01T00:00:00Z",
        "window_to_utc": "2026-01-02T00:00:00Z",
    }
    values.update(overrides)
    return CausalRunIdentity(**values)


def _manifest() -> tuple[CausalDependency, ...]:
    return (
        CausalDependency("h4-trend", "H4", 50),
        CausalDependency("m15-entry", "M15", 20),
    )


def _professional_metadata() -> StrategyCausalityMetadata:
    return _metadata(
        observations=(
            CausalObservation(
                "h4-trend", "H4", "2026-01-01T08:00:00Z",
                "2026-01-01T12:00:00Z", "2026-01-01T12:00:00Z",
                "2026-01-01T12:00:00Z", 100,
            ),
            CausalObservation(
                "m15-entry", "M15", "2026-01-01T12:00:00Z",
                "2026-01-01T12:15:00Z", "2026-01-01T12:15:00Z",
                "2026-01-01T12:15:00Z", 100,
            ),
        )
    )


@pytest.mark.parametrize(
    "observations",
    [
        _professional_metadata().observations[:1],
        _professional_metadata().observations[:1] * 2,
        tuple(reversed(_professional_metadata().observations)),
        _professional_metadata().observations
        + (
            CausalObservation(
                "extra", "M1", "2026-01-01T12:15:00Z", "2026-01-01T12:16:00Z",
                "2026-01-01T12:16:00Z", "2026-01-01T12:16:00Z",
            ),
        ),
    ],
)
def test_professional_manifest_requires_exact_ordered_coverage(
    observations: tuple[CausalObservation, ...],
) -> None:
    result = validate_professional_causality(
        _metadata(observations=observations), identity=_identity(), manifest=_manifest()
    )
    assert result.verdict is CausalityVerdict.INCONCLUSIVE
    assert "DEPENDENCY_COVERAGE_INVALID" in {issue.rule for issue in result.issues}


def test_professional_identity_is_complete_and_exact() -> None:
    absent = validate_professional_causality(
        _professional_metadata(), identity=None, manifest=_manifest()
    )
    mixed = validate_professional_causality(
        _professional_metadata(), identity=_identity(), manifest=_manifest(),
        expected_identity=_identity(candidate_id="other-candidate"),
    )
    assert absent.verdict is CausalityVerdict.INCONCLUSIVE
    assert mixed.verdict is CausalityVerdict.REJECT
    assert "RUN_IDENTITY_MISMATCH" in {issue.rule for issue in mixed.issues}
    with pytest.raises(ValueError, match="identity"):
        _identity(receipt_sha256="").canonical_json()


def test_professional_warmup_is_verified_per_dependency() -> None:
    manifest = (CausalDependency("h4-trend", "H4", 50),
                CausalDependency("m15-entry", "M15", 20))
    observations = tuple(dataclasses.replace(item, available_warmup_bars=value)
                         for item, value in zip(_professional_metadata().observations,
                                                (49, 100), strict=True))
    result = validate_professional_causality(
        _metadata(required_warmup_bars=0, available_warmup_bars=100,
                  observations=observations), identity=_identity(), manifest=manifest,
        expected_identity=_identity(),
    )
    assert result.verdict is CausalityVerdict.REJECT
    assert "DEPENDENCY_WARMUP_INSUFFICIENT" in {issue.rule for issue in result.issues}


def test_professional_identity_requires_independent_comparator() -> None:
    result = validate_professional_causality(
        _professional_metadata(), identity=_identity(), manifest=_manifest()
    )
    assert result.verdict is CausalityVerdict.INCONCLUSIVE
    assert "EXPECTED_RUN_IDENTITY_MISSING" in {issue.rule for issue in result.issues}


def test_professional_window_refuses_synthetic_2099_and_noncanonical_time() -> None:
    future = CausalObservation(
        "h4-trend", "H4", "2099-01-01T08:00:00Z", "2099-01-01T12:00:00Z",
        "2099-01-01T12:00:00Z", "2099-01-01T12:00:00Z",
    )
    result = validate_professional_causality(
        _metadata(observations=(future, _professional_metadata().observations[1])),
        identity=_identity(), manifest=_manifest(),
    )
    assert result.verdict is not CausalityVerdict.PASS
    assert "ATTESTED_WINDOW_VIOLATION" in {issue.rule for issue in result.issues}


def test_professional_8362_weekend_sources_are_valid_in_manifest_order() -> None:
    """#8362: Friday EMA bars inform Monday decisions in a Sunday-started run."""
    manifest = (
        CausalDependency("ATR", "H1", 7213),
        CausalDependency("EMA_FAST", "H1", 7212),
        CausalDependency("EMA_SLOW", "H1", 7212),
    )
    metadata = StrategyCausalityMetadata(
        7213,
        7213,
        (
            CausalObservation(
                "ATR", "H1", "2020-03-01T22:00:00Z", "2020-03-01T23:00:00Z",
                "2020-03-01T23:00:00Z", "2020-03-01T23:00:00Z", 7213,
            ),
            CausalObservation(
                "EMA_FAST", "H1", "2020-02-28T20:00:00Z", "2020-02-28T21:00:00Z",
                "2020-02-28T21:00:00Z", "2020-03-01T22:05:16Z", 7212,
            ),
            CausalObservation(
                "EMA_SLOW", "H1", "2020-02-28T20:00:00Z", "2020-02-28T21:00:00Z",
                "2020-02-28T21:00:00Z", "2020-03-01T22:05:16Z", 7212,
            ),
        ),
    )
    identity = _identity(
        window_from_utc="2020-03-01T00:00:00Z", window_to_utc="2025-03-01T00:00:00Z",
    )

    result = validate_professional_causality(
        metadata, identity=identity, manifest=manifest, expected_identity=identity,
    )

    assert result.verdict is CausalityVerdict.PASS


def test_professional_non_ema_pre_window_source_passes_v3() -> None:
    manifest = (CausalDependency("RSI", "M15", 15),)
    metadata = StrategyCausalityMetadata(15, 60, (
        CausalObservation("RSI", "M15", "2025-12-31T23:45:00Z", "2026-01-01T00:00:00Z", "2026-01-01T00:00:00Z", "2026-01-01T00:05:00Z", 60),
    ))
    result = validate_professional_causality(
        metadata, identity=_identity(), manifest=manifest, expected_identity=_identity(),
    )

    assert result.verdict is CausalityVerdict.PASS


@pytest.mark.parametrize("decision", ["2026-01-01T00:00:00Z", "2026-01-02T00:00:00Z"])
def test_professional_decision_window_boundaries_are_inclusive(decision: str) -> None:
    if decision.startswith("2026-01-01"):
        observations = (
            CausalObservation("h4-trend", "H4", "2025-12-31T20:00:00Z", "2026-01-01T00:00:00Z", "2026-01-01T00:00:00Z", decision, 100),
            CausalObservation("m15-entry", "M15", "2025-12-31T23:45:00Z", "2026-01-01T00:00:00Z", "2026-01-01T00:00:00Z", decision, 100),
        )
    else:
        observations = (
            CausalObservation("h4-trend", "H4", "2026-01-01T20:00:00Z", "2026-01-02T00:00:00Z", "2026-01-02T00:00:00Z", decision, 100),
            CausalObservation("m15-entry", "M15", "2026-01-01T23:45:00Z", "2026-01-02T00:00:00Z", "2026-01-02T00:00:00Z", decision, 100),
        )
    metadata = _metadata(observations=observations)
    result = validate_professional_causality(
        metadata, identity=_identity(), manifest=_manifest(), expected_identity=_identity(),
    )

    assert result.verdict is CausalityVerdict.PASS


def test_professional_complete_evidence_passes() -> None:
    result = validate_professional_causality(
        _professional_metadata(), identity=_identity(), manifest=_manifest(),
        expected_identity=_identity(),
    )
    assert result.verdict is CausalityVerdict.PASS


def test_v2_envelope_replays_the_original_8362_rejection_bytes() -> None:
    fixture = Path("backend/tests/fixtures/causality/legacy_8362_v2_envelope.json")
    literal = fixture.read_bytes()
    authority = HmacEvidenceAuthority(bytes.fromhex("ab" * 32))
    conn = sqlite3.connect(":memory:")

    assert hashlib.sha256(literal).hexdigest() == (
        "ac0d679cfa2c57f7a8a8037e622b8688e78e800aeaa45f15b91d21f118076345"
    )
    parsed = AuthenticatedCausalityEnvelope.from_json(literal.decode())
    assert parsed.schema_version == 2
    assert authority.verify(parsed.payload_json().encode(), parsed.signature)
    before = conn.total_changes
    CausalityEvidenceRepository(conn, authority)._validate(parsed)

    assert conn.total_changes == before
    assert [(issue.rule, issue.detail) for issue in parsed.result.issues] == [
        ("DECISION_ORDER_INVALID", "decision timestamps must be monotonic"),
        ("ATTESTED_WINDOW_VIOLATION", "observation is outside the attested professional run window"),
        ("ATTESTED_WINDOW_VIOLATION", "observation is outside the attested professional run window"),
    ]
    assert parsed.canonical_json().encode() == literal


def test_professional_empty_manifest_with_exact_zero_metadata_passes() -> None:
    authority = HmacEvidenceAuthority(bytes.fromhex("ab" * 32))
    coordinator = ProfessionalEvidenceCoordinator(
        CausalityEvidenceRepository(sqlite3.connect(":memory:"), authority), authority
    )
    envelope = coordinator.envelope(
        metadata=StrategyCausalityMetadata(0, 0, ()),
        identity=_identity(),
        manifest=(),
        expected_identity=_identity(),
    )

    assert envelope.result.verdict is CausalityVerdict.PASS
    assert envelope.result.issues == ()
    assert authority.verify(envelope.payload_json().encode(), envelope.signature)


@pytest.mark.parametrize(
    "metadata",
    [
        StrategyCausalityMetadata(1, 0, ()),
        StrategyCausalityMetadata(0, 1, ()),
        _metadata(required_warmup_bars=0, available_warmup_bars=0),
    ],
)
def test_professional_empty_manifest_requires_exact_zero_metadata(
    metadata: StrategyCausalityMetadata,
) -> None:
    result = validate_professional_causality(
        metadata, identity=_identity(), manifest=(), expected_identity=_identity()
    )

    assert result.verdict is not CausalityVerdict.PASS
    assert "EMPTY_DEPENDENCY_METADATA_INVALID" in {issue.rule for issue in result.issues}


def test_standalone_causality_still_requires_observations() -> None:
    result = validate_causality(StrategyCausalityMetadata(0, 0, ()))

    assert result.verdict is CausalityVerdict.INCONCLUSIVE
    assert {issue.rule for issue in result.issues} == {"OBSERVATIONS_MISSING"}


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


def test_causality_evidence_table_remains_append_only() -> None:
    conn = sqlite3.connect(":memory:")
    from rtb.storage.schema import apply_migrations

    apply_migrations(conn)
    conn.execute(
        "INSERT INTO causal_validation_results "
        "(candidate_id,verdict,evidence_json,evidence_sha256,recorded_at_utc) "
        "VALUES (41,'INCONCLUSIVE','{}',?,?)",
        ("0" * 64, "2026-01-02T00:00:00Z"),
    )
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            "UPDATE causal_validation_results SET verdict='REJECT' WHERE candidate_id=41"
        )


def test_oos_preflight_fails_before_dispatch_without_causal_pass() -> None:
    conn = sqlite3.connect(":memory:")
    conn.executescript(
        "CREATE TABLE campaigns(id INTEGER PRIMARY KEY,campaign_id TEXT);"
        "CREATE TABLE candidates(id INTEGER PRIMARY KEY,campaign_id INTEGER,candidate_id TEXT);"
        "CREATE TABLE tester_execution_profiles(id INTEGER PRIMARY KEY,profile_sha256 TEXT);"
        "CREATE TABLE campaign_execution_profiles(campaign_id INTEGER,profile_id INTEGER);"
        "CREATE TABLE causal_validation_results(candidate_id INTEGER, verdict TEXT);"
        "INSERT INTO campaigns VALUES (7,'campaign-7');"
        "INSERT INTO candidates VALUES (9,7,'cand-9');"
        "INSERT INTO tester_execution_profiles VALUES (1,'" + "1" * 64 + "');"
        "INSERT INTO campaign_execution_profiles VALUES (7,1);"
    )
    with pytest.raises(CausalityPreconditionError, match="authority"):
        require_oos_causality_precondition(
            conn, campaign_id=7, candidate_id=9, candidate_key="cand-9"
        )
    conn.execute("INSERT INTO causal_validation_results VALUES (9, 'PASS')")
    with pytest.raises(CausalityPreconditionError, match="authority"):
        require_oos_causality_precondition(
            conn, campaign_id=7, candidate_id=9, candidate_key="cand-9"
        )


def test_oos_preflight_rejects_cross_campaign_legacy_candidate() -> None:
    conn = sqlite3.connect(":memory:")
    conn.executescript(
        "CREATE TABLE campaigns(id INTEGER PRIMARY KEY,campaign_id TEXT);"
        "CREATE TABLE candidates(id INTEGER PRIMARY KEY,campaign_id INTEGER,candidate_id TEXT);"
        "CREATE TABLE tester_execution_profiles(id INTEGER PRIMARY KEY,profile_sha256 TEXT);"
        "CREATE TABLE campaign_execution_profiles(campaign_id INTEGER,profile_id INTEGER);"
        "CREATE TABLE causal_validation_results(candidate_id INTEGER, verdict TEXT);"
        "INSERT INTO campaigns VALUES (7,'profile-bound');"
        "INSERT INTO campaigns VALUES (8,'legacy');"
        "INSERT INTO candidates VALUES (9,8,'legacy-candidate');"
        "INSERT INTO tester_execution_profiles VALUES (1,'" + "1" * 64 + "');"
        "INSERT INTO campaign_execution_profiles VALUES (7,1);"
    )

    with pytest.raises(CausalityPreconditionError, match="ownership mismatch"):
        require_oos_causality_precondition(
            conn,
            campaign_id=7,
            candidate_id=9,
            candidate_key="legacy-candidate",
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
