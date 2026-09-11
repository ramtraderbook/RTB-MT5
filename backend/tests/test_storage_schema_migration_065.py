"""Migration 065 authenticates append-only causal evidence to one committed attempt."""
# ruff: noqa: E501
from __future__ import annotations

import dataclasses
import hashlib
import json
import sqlite3
from dataclasses import dataclass

import pytest

from rtb.causality.models import (
    AuthenticatedCausalityEnvelope,
    CausalDependency,
    CausalObservation,
    CausalRunIdentity,
    StrategyCausalityMetadata,
)
from rtb.causality.storage import AttemptCausalityEvidenceRepository, CausalityEvidenceRepository
from rtb.causality.validator import validate_professional_causality
from rtb.storage.evidence import HmacEvidenceAuthority, ProfessionalAttemptRepository
from rtb.storage.schema import apply_migrations, latest_version
from tests.test_professional_evidence import _DEFAULT_RESERVATION, _receipt

_AUTHORITY = HmacEvidenceAuthority(bytes.fromhex("ab" * 32))


@dataclass(frozen=True)
class _AttemptFixture:
    attempt_id: str
    receipt_json: str
    outcome_json: str
    evidence_json: str
    evidence_sha256: str
    candidate_id: int = 1
    verdict: str = "PASS"


def _json(value: object) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"))


def _insert_campaign_and_candidates(conn: sqlite3.Connection) -> None:
    conn.execute(
        "INSERT INTO campaigns (id,campaign_id,spec_json,limits_json,train_start_utc,"
        "train_end_utc,validation_start_utc,validation_end_utc,oos_start_utc,oos_end_utc,"
        "state,created_at_utc) VALUES (1,'c-1','{}','{\"max_candidates\":2}','a','b','c','d','e','f','ACTIVE','now')"
    )
    for row_id, candidate_id, generation in ((1, "cand-1", 1), (2, "cand-2", 2)):
        conn.execute(
            "INSERT INTO candidates (id,campaign_id,candidate_id,state,params_json,generation,"
            "optimization_passes,parameter_count,complexity_score,created_at_utc) "
            "VALUES (?,?,?,'IDEA','{}',?,0,1,1.0,'now')",
            (row_id, 1, candidate_id, generation),
        )


def _signed_envelope(*, attempt_id: str, receipt, outcome_json: str) -> str:
    identity = CausalRunIdentity(
        campaign_id="c-1",
        campaign_profile_sha256=_DEFAULT_RESERVATION.campaign_profile_sha256,
        profile_sha256=_DEFAULT_RESERVATION.requested_profile_sha256,
        candidate_id="cand-1",
        design_sha256=_DEFAULT_RESERVATION.design_sha256,
        code_sha256=_DEFAULT_RESERVATION.code_sha256,
        causal_authority_sha256=_DEFAULT_RESERVATION.causal_authority_sha256,
        attempt_id=attempt_id,
        reservation_sha256=_DEFAULT_RESERVATION.canonical_sha256(),
        receipt_sha256=receipt.canonical_sha256(),
        attempt_outcome_sha256=hashlib.sha256(outcome_json.encode()).hexdigest(),
        report_sha256=receipt.report_sha256 or "",
        diagnostic_run_sha256="f" * 64,
        terminal_id=_DEFAULT_RESERVATION.terminal_id,
        terminal_build=_DEFAULT_RESERVATION.terminal_build,
        dataset_sha256=_DEFAULT_RESERVATION.dataset_sha256,
        model=_DEFAULT_RESERVATION.model,
        parameters_json=_DEFAULT_RESERVATION.requested_parameters_json,
        period=_DEFAULT_RESERVATION.requested_period,
        window_from_utc=_DEFAULT_RESERVATION.requested_window_from_utc,
        window_to_utc=_DEFAULT_RESERVATION.requested_window_to_utc,
    )
    manifest = (CausalDependency("trend", "H4", 1),)
    metadata = StrategyCausalityMetadata(
        required_warmup_bars=1,
        available_warmup_bars=2,
        observations=(
            CausalObservation(
                rule_id="trend",
                timeframe="H4",
                source_open_utc="2025-01-01T00:00:00Z",
                source_close_utc="2025-01-01T04:00:00Z",
                available_at_utc="2025-01-01T04:00:00Z",
                decision_at_utc="2025-01-01T04:00:00Z",
                available_warmup_bars=2,
            ),
        ),
    )
    result = validate_professional_causality(
        metadata, identity=identity, manifest=manifest, expected_identity=identity
    )
    assert result.verdict.value == "PASS"
    unsigned = AuthenticatedCausalityEnvelope(identity, manifest, metadata, result)
    envelope = dataclasses.replace(
        unsigned, signature=_AUTHORITY.sign(unsigned.payload_json().encode())
    )
    CausalityEvidenceRepository(sqlite3.connect(":memory:"), _AUTHORITY)._validate(envelope)
    return envelope.canonical_json()


def _fixture(conn: sqlite3.Connection, *, ordinal: int = 1) -> _AttemptFixture:
    receipt = _receipt()
    if ordinal != 1:
        receipt = dataclasses.replace(receipt, recorded_at_utc="2026-08-14T00:00:01Z")
    receipt.require_decisive()
    attempts = ProfessionalAttemptRepository(conn, _AUTHORITY)
    reserved = attempts.reserve_durable(
        candidate_id=1,
        stage="causality",
        ordinal=ordinal,
        identity=_DEFAULT_RESERVATION,
        dispatched_at_utc="2026-08-14T00:00:00Z",
        shortlist_position=ordinal,
    )
    claim_token = f"{ordinal:x}" * 64
    attempts.claim_execution_durable(
        reserved.attempt_id,
        claim_token=claim_token,
        claimed_at_utc="2026-08-14T00:00:01Z",
    )
    plain_outcome = _json({"causal_verdict": "PASS", "status": "completed"})
    committed = attempts.commit(
        reserved.attempt_id,
        outcome_json=plain_outcome,
        verdict="PASS",
        receipt=receipt,
        committed_at_utc="2026-08-14T00:00:03Z",
        execution_claim_token=claim_token,
    )
    assert attempts.require_passing_attempt(
        attempt_id=committed.attempt_id, candidate_id=1, stage="causality"
    ) == committed
    assert committed.receipt_json == receipt.canonical_json()
    assert committed.outcome_json is not None
    evidence = _signed_envelope(
        attempt_id=committed.attempt_id,
        receipt=receipt,
        outcome_json=plain_outcome,
    )
    parsed = AuthenticatedCausalityEnvelope.from_json(evidence)
    CausalityEvidenceRepository(conn, _AUTHORITY)._validate(parsed)
    return _AttemptFixture(
        attempt_id=committed.attempt_id,
        receipt_json=committed.receipt_json,
        outcome_json=committed.outcome_json,
        evidence_json=evidence,
        evidence_sha256=hashlib.sha256(evidence.encode()).hexdigest(),
    )


def _assert_unrelated_bindings(
    fixture: _AttemptFixture, *, except_field: str | None = None
) -> None:
    envelope = AuthenticatedCausalityEnvelope.from_json(fixture.evidence_json)
    assert _AUTHORITY.verify(envelope.payload_json().encode(), envelope.signature)
    expected = {
        "attempt_id": fixture.attempt_id,
        "candidate_id": "cand-1",
        "receipt_sha256": hashlib.sha256(fixture.receipt_json.encode()).hexdigest(),
        "attempt_outcome_sha256": hashlib.sha256(
            _json({"causal_verdict": "PASS", "status": "completed"}).encode()
        ).hexdigest(),
        "verdict": fixture.verdict,
        "digest": hashlib.sha256(fixture.evidence_json.encode()).hexdigest(),
    }
    actual = {
        "attempt_id": envelope.identity.attempt_id,
        "candidate_id": envelope.identity.candidate_id,
        "receipt_sha256": envelope.identity.receipt_sha256,
        "attempt_outcome_sha256": envelope.identity.attempt_outcome_sha256,
        "verdict": envelope.result.verdict.value,
        "digest": fixture.evidence_sha256,
    }
    for binding, value in expected.items():
        if binding != except_field:
            assert actual[binding] == value


def _insert(
    conn: sqlite3.Connection,
    fixture: _AttemptFixture,
    *,
    digest: str | None = None,
    candidate_id: int | None = None,
    verdict: str | None = None,
    receipt_json: str | None = None,
    outcome_json: str | None = None,
    rowid: int | None = None,
) -> None:
    columns = "attempt_id,candidate_id,verdict,evidence_json,receipt_json,outcome_json,evidence_sha256,recorded_at_utc"
    values: list[object] = [
        fixture.attempt_id,
        fixture.candidate_id if candidate_id is None else candidate_id,
        fixture.verdict if verdict is None else verdict,
        fixture.evidence_json,
        fixture.receipt_json if receipt_json is None else receipt_json,
        fixture.outcome_json if outcome_json is None else outcome_json,
        fixture.evidence_sha256 if digest is None else digest,
        "nowZ",
    ]
    if rowid is not None:
        columns = "id," + columns
        values.insert(0, rowid)
    conn.execute(
        f"INSERT INTO professional_attempt_causal_evidence ({columns}) "
        f"VALUES ({','.join('?' for _ in values)})",
        values,
    )


def _database() -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:")
    apply_migrations(conn)
    _insert_campaign_and_candidates(conn)
    conn.commit()
    return conn


def test_migration_065_creates_authenticated_append_only_evidence() -> None:
    conn = _database()
    assert latest_version() >= 65
    fixture = _fixture(conn)
    _assert_unrelated_bindings(fixture)
    _insert(conn, fixture)
    with pytest.raises(sqlite3.IntegrityError, match="write-once"):
        conn.execute("UPDATE professional_attempt_causal_evidence SET verdict='REJECT'")
    with pytest.raises(sqlite3.IntegrityError, match="write-once"):
        conn.execute("DELETE FROM professional_attempt_causal_evidence")


@pytest.mark.parametrize("mutation", ("digest", "candidate", "verdict", "snapshot", "outcome"))
def test_migration_065_refuses_one_mismatched_binding_at_a_time(mutation: str) -> None:
    conn = _database()
    fixture = _fixture(conn)
    _assert_unrelated_bindings(fixture, except_field=mutation)
    kwargs: dict[str, object] = {}
    if mutation == "digest":
        kwargs["digest"] = "0" * 64
    elif mutation == "candidate":
        assert conn.execute("SELECT candidate_id FROM candidates WHERE id=2").fetchone() == ("cand-2",)
        kwargs["candidate_id"] = 2
    elif mutation == "verdict":
        kwargs["verdict"] = "REJECT"
    elif mutation == "snapshot":
        alternate_receipt = dataclasses.replace(_receipt(), recorded_at_utc="2026-08-14T00:00:03Z")
        alternate_receipt.require_decisive()
        assert alternate_receipt.canonical_json() != fixture.receipt_json
        kwargs["receipt_json"] = alternate_receipt.canonical_json()
    else:
        alternate_outcome = _json({"causal_verdict": "PASS", "status": "other"})
        assert alternate_outcome != fixture.outcome_json
        kwargs["outcome_json"] = alternate_outcome
    with pytest.raises(sqlite3.IntegrityError):
        _insert(conn, fixture, **kwargs)  # type: ignore[arg-type]


def test_migration_065_refuses_real_noncommitted_attempt() -> None:
    conn = _database()
    fixture = _fixture(conn)
    attempts = ProfessionalAttemptRepository(conn, _AUTHORITY)
    pending = attempts.reserve_durable(
        candidate_id=1,
        stage="causality",
        ordinal=2,
        identity=_DEFAULT_RESERVATION,
        dispatched_at_utc="2026-08-14T00:00:04Z",
        shortlist_position=2,
    )
    assert pending.state == "DISPATCHED"
    assert pending.candidate_id == fixture.candidate_id
    pending_evidence = _signed_envelope(
        attempt_id=pending.attempt_id,
        receipt=_receipt(),
        outcome_json=_json({"causal_verdict": "PASS", "status": "completed"}),
    )
    pending_fixture = dataclasses.replace(
        fixture,
        attempt_id=pending.attempt_id,
        evidence_json=pending_evidence,
        evidence_sha256=hashlib.sha256(pending_evidence.encode()).hexdigest(),
    )
    _assert_unrelated_bindings(pending_fixture)
    assert pending.receipt_json is None and pending.outcome_json is None
    with pytest.raises(sqlite3.IntegrityError, match="must match committed authenticated attempt"):
        _insert(conn, pending_fixture)


@pytest.mark.parametrize("replace", (False, True))
def test_migration_065_refuses_rowid_and_replace_attacks_with_valid_second_attempt(
    replace: bool,
) -> None:
    conn = _database()
    first = _fixture(conn)
    _insert(conn, first)
    conn.commit()
    second = _fixture(conn, ordinal=3)
    _assert_unrelated_bindings(second)
    statement = "INSERT OR REPLACE" if replace else "INSERT"
    with pytest.raises(sqlite3.IntegrityError, match="identity is write-once"):
        conn.execute(
            f"{statement} INTO professional_attempt_causal_evidence "
            "(id,attempt_id,candidate_id,verdict,evidence_json,receipt_json,outcome_json,"
            "evidence_sha256,recorded_at_utc) VALUES (?,?,?,?,?,?,?,?,?)",
            (1, second.attempt_id, second.candidate_id, second.verdict, second.evidence_json,
             second.receipt_json, second.outcome_json, second.evidence_sha256, "nowZ"),
        )
    assert conn.execute("SELECT attempt_id FROM professional_attempt_causal_evidence").fetchone() == (first.attempt_id,)


def test_migration_065_repository_exact_replay_is_idempotent() -> None:
    conn = _database()
    fixture = _fixture(conn)
    envelope = AuthenticatedCausalityEnvelope.from_json(fixture.evidence_json)
    repository = AttemptCausalityEvidenceRepository(conn, _AUTHORITY)
    first = repository.append(
        attempt_id=fixture.attempt_id,
        candidate_id=fixture.candidate_id,
        envelope=envelope,
        receipt_json=fixture.receipt_json,
        outcome_json=fixture.outcome_json,
        recorded_at_utc="nowZ",
    )
    assert repository.append(
        attempt_id=fixture.attempt_id,
        candidate_id=fixture.candidate_id,
        envelope=envelope,
        receipt_json=fixture.receipt_json,
        outcome_json=fixture.outcome_json,
        recorded_at_utc="laterZ",
    ) == first


def test_migration_065_clean_upgrade_schema_and_attestation_match() -> None:
    upgraded, clean = sqlite3.connect(":memory:"), sqlite3.connect(":memory:")
    apply_migrations(upgraded, target_version=64)
    apply_migrations(upgraded)
    apply_migrations(clean)
    assert upgraded.execute("SELECT script_sha256,schema_sha256 FROM schema_migrations WHERE version=65").fetchone() == clean.execute("SELECT script_sha256,schema_sha256 FROM schema_migrations WHERE version=65").fetchone()
    assert upgraded.execute("SELECT type,name,sql FROM sqlite_master WHERE name NOT LIKE 'sqlite_%' ORDER BY type,name").fetchall() == clean.execute("SELECT type,name,sql FROM sqlite_master WHERE name NOT LIKE 'sqlite_%' ORDER BY type,name").fetchall()
