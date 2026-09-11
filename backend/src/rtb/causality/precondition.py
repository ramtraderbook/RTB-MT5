# ruff: noqa: E501
"""Tester-owned decisive OOS admission validation, isolated from storage projections."""

from __future__ import annotations

import hashlib
import json
import sqlite3

from rtb.causality.models import (
    AuthenticatedCausalityEnvelope,
    CausalDependency,
    CausalityPreconditionError,
    CausalRunIdentity,
)
from rtb.causality.storage import CausalityEvidenceRepository, _attempt_outcome_digest
from rtb.storage.campaigns import CandidateCausalAuthorityRepository, ExecutionProfileRepository
from rtb.storage.evidence import EvidenceAuthority, ProfessionalAttemptRepository
from rtb.tester.receipt import TesterExecutionReceipt


def require_oos_causality_precondition(
    conn: sqlite3.Connection,
    *,
    campaign_id: int,
    candidate_id: int,
    candidate_key: str,
    expected_identity: CausalRunIdentity | None = None,
    expected_manifest: tuple[CausalDependency, ...] | None = None,
    expected_code_sha256: str | None = None,
    authority: EvidenceAuthority | None = None,
) -> None:
    """Require the complete tester-owned decisive receipt before spending OOS."""
    persisted = conn.execute(
        "SELECT candidate.campaign_id, campaign.campaign_id, candidate.candidate_id, "
        "profile.id, profile.profile_sha256 FROM candidates AS candidate "
        "JOIN campaigns AS campaign ON campaign.id = candidate.campaign_id "
        "LEFT JOIN campaign_execution_profiles AS binding ON binding.campaign_id = candidate.campaign_id "
        "LEFT JOIN tester_execution_profiles AS profile ON profile.id = binding.profile_id "
        "WHERE candidate.id = ?", (candidate_id,)
    ).fetchone()
    if persisted is None:
        raise CausalityPreconditionError("causal candidate authority is unavailable")
    authoritative_campaign_id, campaign_key, authoritative_candidate_key, profile_id, profile_digest = persisted
    if campaign_id != authoritative_campaign_id or candidate_key != authoritative_candidate_key:
        raise CausalityPreconditionError("causal candidate ownership mismatch")
    if profile_digest is None:
        return
    try:
        projection = ExecutionProfileRepository(conn).runtime_projection(profile_id)
        causal_authority = CandidateCausalAuthorityRepository(conn).require(candidate_id)
    except (AttributeError, KeyError, sqlite3.Error, TypeError, ValueError) as exc:
        raise CausalityPreconditionError("causal authority or runtime profile projection is unavailable") from exc
    if (
        causal_authority.campaign_id != campaign_id
        or causal_authority.candidate_key != authoritative_candidate_key
        or causal_authority.campaign_profile_sha256 != profile_digest
        or causal_authority.campaign_profile_sha256 != projection.campaign_profile_sha256
        or causal_authority.runtime_profile_sha256 != projection.runtime_profile_sha256
        or (expected_code_sha256 is not None and causal_authority.code_sha256 != expected_code_sha256)
    ):
        raise CausalityPreconditionError("causal authority identity mismatch")
    repository = CausalityEvidenceRepository(conn, authority)
    if expected_identity is None or expected_manifest is None:
        try:
            record = repository.get(candidate_id)
            if record is None:
                raise ValueError("missing causal evidence")
            envelope = AuthenticatedCausalityEnvelope.from_json(record.evidence_json)
            repository._validate(envelope)
            if hashlib.sha256(record.evidence_json.encode()).hexdigest() != record.evidence_sha256:
                raise ValueError("stored causal digest mismatch")
        except (KeyError, sqlite3.Error, TypeError, ValueError) as exc:
            raise CausalityPreconditionError("causal coordinator authority is unavailable") from exc
        expected_identity, expected_manifest = envelope.identity, envelope.manifest
    if (
        expected_identity.campaign_id != campaign_key
        or expected_identity.candidate_id != authoritative_candidate_key
        or expected_identity.profile_sha256 != causal_authority.runtime_profile_sha256
        or expected_identity.code_sha256 != causal_authority.code_sha256
    ):
        raise CausalityPreconditionError("causal persisted identity mismatch")
    authority_manifest = tuple((item.indicator, item.timeframe, item.required_warmup_bars) for item in expected_manifest)
    if authority_manifest != causal_authority.manifest:
        raise CausalityPreconditionError("causal authority manifest mismatch")
    if expected_code_sha256 is not None and expected_identity.code_sha256 != expected_code_sha256:
        raise CausalityPreconditionError("causal compiled-code identity mismatch")
    repository.require_pass(candidate_id=candidate_id, candidate_key=candidate_key, expected_identity=expected_identity, expected_manifest=expected_manifest)
    try:
        stage_row = conn.execute("SELECT stage FROM professional_stage_attempts WHERE attempt_id=?", (expected_identity.attempt_id,)).fetchone()
        if stage_row is None or stage_row[0] not in {"causality", "winner-revalidation"}:
            raise ValueError("causal evidence attempt stage is not decisive")
        attempt = ProfessionalAttemptRepository(conn, authority).require_passing_attempt(
            attempt_id=expected_identity.attempt_id, candidate_id=candidate_id, stage=stage_row[0]
        )
        if attempt.receipt_json is None or attempt.receipt_sha256 is None or attempt.outcome_json is None:
            raise ValueError("diagnostic attempt material is incomplete")
        receipt = TesterExecutionReceipt.from_json(attempt.receipt_json)
        if receipt.schema_version != 6:
            raise ValueError("professional causal evidence requires owned receipt schema v6")
        receipt.require_decisive()
        reservation, observed = receipt.reservation_identity, receipt.post_run_evidence
        if reservation is None or observed is None:
            raise ValueError("diagnostic receipt identity is incomplete")
        outcome = json.loads(attempt.outcome_json)
        canonical_outcome = json.dumps(outcome, sort_keys=True, separators=(",", ":"))
        pairs = (
            (attempt.receipt_sha256, expected_identity.receipt_sha256), (receipt.canonical_sha256(), expected_identity.receipt_sha256),
            (receipt.reservation_identity_sha256(), expected_identity.reservation_sha256), (_attempt_outcome_digest(attempt.outcome_json), expected_identity.attempt_outcome_sha256),
            (canonical_outcome, attempt.outcome_json), (expected_identity.campaign_profile_sha256, causal_authority.campaign_profile_sha256),
            (expected_identity.design_sha256, causal_authority.design_sha256), (expected_identity.causal_authority_sha256, causal_authority.authority_sha256),
            (reservation.campaign_id, expected_identity.campaign_id), (reservation.candidate_id, expected_identity.candidate_id),
            (reservation.design_sha256, expected_identity.design_sha256), (reservation.campaign_profile_sha256, expected_identity.campaign_profile_sha256),
            (reservation.requested_profile_sha256, causal_authority.runtime_profile_sha256), (reservation.causal_authority_sha256, expected_identity.causal_authority_sha256),
            (reservation.code_sha256, expected_identity.code_sha256), (reservation.terminal_id, expected_identity.terminal_id),
            (reservation.terminal_build, expected_identity.terminal_build), (reservation.dataset_sha256, expected_identity.dataset_sha256),
            (reservation.model, expected_identity.model), (reservation.requested_parameters_json, expected_identity.parameters_json),
            (reservation.requested_period, expected_identity.period), (reservation.requested_window_from_utc, expected_identity.window_from_utc),
            (reservation.requested_window_to_utc, expected_identity.window_to_utc), (observed.causal_authority_sha256, expected_identity.causal_authority_sha256),
            (observed.terminal_id, expected_identity.terminal_id), (observed.terminal_build, expected_identity.terminal_build),
            (observed.dataset_sha256, expected_identity.dataset_sha256), (observed.model, expected_identity.model),
            (observed.effective_parameters_json, expected_identity.parameters_json), (observed.actual_period, expected_identity.period),
            (observed.actual_window_from_utc, expected_identity.window_from_utc), (observed.actual_window_to_utc, expected_identity.window_to_utc),
            (observed.report_sha256, expected_identity.report_sha256), (outcome.get("attempt_id"), expected_identity.attempt_id),
            (outcome.get("reservation_sha256"), expected_identity.reservation_sha256), (outcome.get("receipt_sha256"), expected_identity.receipt_sha256),
            (outcome.get("report_sha256"), expected_identity.report_sha256), (outcome.get("diagnostic_log_sha256"), expected_identity.diagnostic_run_sha256),
            (outcome.get("causal_authority_sha256"), expected_identity.causal_authority_sha256), (outcome.get("status"), "completed"),
        )
        if any(actual != expected for actual, expected in pairs):
            raise ValueError("diagnostic receipt binding mismatch")
    except (AttributeError, KeyError, sqlite3.Error, TypeError, ValueError) as exc:
        raise CausalityPreconditionError(
            f"candidate {candidate_key!r} lacks an authenticated diagnostic attempt; the locked OOS look was not launched or spent"
        ) from exc
