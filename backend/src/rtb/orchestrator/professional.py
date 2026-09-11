"""Minimal authority boundary for professional causal evidence."""

from __future__ import annotations

import dataclasses
import hashlib
import json
import re
import secrets
from collections.abc import Callable
from dataclasses import dataclass

from rtb.causality.models import (
    AuthenticatedCausalityEnvelope,
    CausalDependency,
    CausalityVerdict,
    CausalObservation,
    CausalRunIdentity,
    StrategyCausalityMetadata,
)
from rtb.causality.storage import CausalityEvidenceRecord, CausalityEvidenceRepository
from rtb.causality.validator import validate_professional_causality
from rtb.operator_jobs.progress import claim_attribution_from_environment
from rtb.storage.campaigns import CandidateCausalAuthority
from rtb.storage.evidence import (
    EvidenceAuthority,
    ProfessionalAttemptRecord,
    ProfessionalAttemptRepository,
    ProfessionalEvidenceValidationError,
)
from rtb.tester.receipt import ReservationIdentity, TesterExecutionReceipt

_PERSISTED_ERROR_MESSAGE_LIMIT = 3072
_PRIVATE_PATH = re.compile(
    r"(?i)(?:\b[a-z]:[\\/]|\\\\[^\\\s]+[\\/]|(?<![\w:])/(?!/))[^\s,;]+"
)
_SECRET_ASSIGNMENT = re.compile(
    r"(?i)\b(password|passwd|token|secret|api[_-]?key|authorization|login|account)\b"
    r"\s*[:=]\s*(?:bearer\s+)?(?:\"[^\"]*\"|'[^']*'|[^\s,;]+)"
)


def _persisted_error_message(exc: Exception) -> str:
    """Return bounded failure evidence without persisting paths or credentials."""
    text = re.sub(r"[\x00-\x1f\x7f]+", " ", str(exc))
    text = _SECRET_ASSIGNMENT.sub(lambda match: f"{match.group(1)}=[redacted]", text)
    text = _PRIVATE_PATH.sub("[path]", text)
    text = " ".join(text.split())
    if len(text) <= _PERSISTED_ERROR_MESSAGE_LIMIT:
        return text
    return text[: _PERSISTED_ERROR_MESSAGE_LIMIT - 3] + "..."


@dataclass(frozen=True, slots=True)
class DiagnosticExecution:
    """Facts returned by the single owned tester spawn."""

    receipt: TesterExecutionReceipt
    diagnostic_log: bytes
    net_profit: float | None = None
    total_trades: int | None = None
    max_drawdown: float | None = None


def _metadata_from_log(
    value: bytes, *, attempt_id: str, reservation: ReservationIdentity,
    receipt: TesterExecutionReceipt,
) -> StrategyCausalityMetadata:
    try:
        text = value.decode("utf-8")
        payload = json.loads(text)
        canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"),
                               allow_nan=False)
        expected = (attempt_id, reservation.canonical_sha256(), receipt.canonical_sha256())
        actual = (payload["attempt_id"], payload["reservation_sha256"],
                  payload["receipt_sha256"])
        metadata_payload = payload["metadata"]
        metadata = StrategyCausalityMetadata(
            metadata_payload["required_warmup_bars"],
            metadata_payload["available_warmup_bars"],
            tuple(CausalObservation(**item) for item in metadata_payload["observations"]),
        )
    except (AttributeError, KeyError, TypeError, UnicodeError, ValueError) as exc:
        raise ValueError("diagnostic log is not a canonical attributed bundle") from exc
    if (canonical != text or payload.get("schema") != "rtb.attested-diagnostic/v1"
            or actual != expected or metadata.canonical_json() != json.dumps(
                metadata_payload, sort_keys=True, separators=(",", ":"), allow_nan=False)):
        raise ValueError("diagnostic log attribution does not match claimed execution")
    return metadata


def _identity_from_attempt(
    attempt: ProfessionalAttemptRecord, *, campaign_key: str,
    authority: CandidateCausalAuthority, reservation: ReservationIdentity,
) -> CausalRunIdentity:
    if attempt.receipt_json is None or attempt.outcome_json is None:
        raise ValueError("diagnostic attempt material is incomplete")
    receipt = TesterExecutionReceipt.from_json(attempt.receipt_json)
    receipt.require_decisive()
    outcome = json.loads(attempt.outcome_json)
    observed = receipt.post_run_evidence
    assert observed is not None and receipt.report_sha256 is not None
    expected = {
        "attempt_id": attempt.attempt_id,
        "causal_authority_sha256": authority.authority_sha256,
        "receipt_sha256": receipt.canonical_sha256(),
        "report_sha256": receipt.report_sha256,
        "reservation_sha256": reservation.canonical_sha256(),
        "status": "completed",
    }
    if attempt.identity_json != reservation.canonical_json() or any(
        outcome.get(name) != value for name, value in expected.items()
    ):
        raise ValueError("persisted diagnostic evidence does not match attempt material")
    log_sha256 = outcome.get("diagnostic_log_sha256")
    if not isinstance(log_sha256, str):
        raise ValueError("persisted diagnostic evidence does not match attempt material")
    return CausalRunIdentity(
        campaign_id=campaign_key, campaign_profile_sha256=authority.campaign_profile_sha256,
        profile_sha256=authority.runtime_profile_sha256, candidate_id=authority.candidate_key,
        design_sha256=authority.design_sha256, code_sha256=authority.code_sha256,
        causal_authority_sha256=authority.authority_sha256, attempt_id=attempt.attempt_id,
        reservation_sha256=reservation.canonical_sha256(),
        receipt_sha256=receipt.canonical_sha256(),
        attempt_outcome_sha256=hashlib.sha256(attempt.outcome_json.encode()).hexdigest(),
        report_sha256=receipt.report_sha256, diagnostic_run_sha256=log_sha256,
        terminal_id=observed.terminal_id, terminal_build=observed.terminal_build,
        dataset_sha256=observed.dataset_sha256, model=observed.model,
        parameters_json=observed.effective_parameters_json, period=observed.actual_period,
        window_from_utc=observed.actual_window_from_utc,
        window_to_utc=observed.actual_window_to_utc,
    )


@dataclass(frozen=True, slots=True)
class ProfessionalEvidenceCoordinator:
    """Signs validated evidence; PR4 supplies its sole real diagnostic producer."""

    repository: CausalityEvidenceRepository
    authority: EvidenceAuthority

    def envelope(
        self, *, identity: CausalRunIdentity, expected_identity: CausalRunIdentity,
        manifest: tuple[CausalDependency, ...], metadata: StrategyCausalityMetadata,
    ) -> AuthenticatedCausalityEnvelope:
        result = validate_professional_causality(
            metadata, identity=identity, manifest=manifest,
            expected_identity=expected_identity,
        )
        unsigned = AuthenticatedCausalityEnvelope(identity, manifest, metadata, result)
        return dataclasses.replace(unsigned, signature=self.sign(unsigned))

    def sign(self, envelope: AuthenticatedCausalityEnvelope) -> str:
        return self.authority.sign(envelope.payload_json().encode())

    def append_causality(
        self, *, candidate_id: int, identity: CausalRunIdentity,
        expected_identity: CausalRunIdentity, manifest: tuple[CausalDependency, ...],
        metadata: StrategyCausalityMetadata, recorded_at_utc: str,
    ) -> CausalityEvidenceRecord:
        envelope = self.envelope(
            identity=identity, expected_identity=expected_identity,
            manifest=manifest, metadata=metadata,
        )
        return self.repository.append(
            candidate_id=candidate_id, envelope=envelope,
            recorded_at_utc=recorded_at_utc,
        )


def run_attested_diagnostic(
    *, attempts: ProfessionalAttemptRepository,
    coordinator: ProfessionalEvidenceCoordinator, candidate_db_id: int,
    campaign_key: str, authority: CandidateCausalAuthority,
    reservation: ReservationIdentity, ordinal: int,
    spawn: Callable[[str, ReservationIdentity], DiagnosticExecution],
    dispatched_at_utc: str, claimed_at_utc: str, committed_at_utc: str,
    recorded_at_utc: str,
    completed_at_fn: Callable[[], str] | None = None,
    shortlist_position: int | None = None,
    retry_ordinal: int | None = None,
    stage: str = "causality",
    accept_fn: Callable[[DiagnosticExecution], bool] | None = None,
) -> CausalityEvidenceRecord | None:
    """Own exactly one diagnostic claim/spawn and persist its signed causal chain."""
    authority_digest = authority.authority_sha256
    expected = {
        "campaign_id": campaign_key, "candidate_id": authority.candidate_key,
        "design_sha256": authority.design_sha256, "code_sha256": authority.code_sha256,
        "campaign_profile_sha256": authority.campaign_profile_sha256,
        "requested_profile_sha256": authority.runtime_profile_sha256,
        "causal_authority_sha256": authority_digest,
    }
    if any(getattr(reservation, name) != value for name, value in expected.items()):
        raise ValueError("diagnostic reservation does not match causal authority")
    manifest = tuple(CausalDependency(*item) for item in authority.manifest)
    attempt = attempts.reserve_durable(
        candidate_id=candidate_db_id, stage=stage, ordinal=ordinal,
        identity=reservation, dispatched_at_utc=dispatched_at_utc,
        shortlist_position=shortlist_position, retry_ordinal=retry_ordinal,
    )
    if attempt.state == "COMMITTED":
        attempt = attempts.require_passing_attempt(
            attempt_id=attempt.attempt_id, candidate_id=candidate_db_id, stage=stage,
        )
        outcome = json.loads(attempt.outcome_json or "{}")
        if outcome.get("accepted") is False:
            return None
        causal_verdict_value = outcome.get("causal_verdict")
        causal_verdict = (
            CausalityVerdict(causal_verdict_value)
            if causal_verdict_value is not None
            else None
        )
        if causal_verdict is not None and causal_verdict is not CausalityVerdict.PASS:
            return None
        saved = coordinator.repository.get(candidate_db_id)
        if saved is None:
            raise ValueError("committed diagnostic lacks causal evidence; refusing redispatch")
        envelope = AuthenticatedCausalityEnvelope.from_json(saved.evidence_json)
        expected_identity = _identity_from_attempt(
            attempt, campaign_key=campaign_key, authority=authority,
            reservation=reservation,
        )
        if envelope.identity != expected_identity:
            raise ValueError("causal replay does not match authenticated attempt material")
        coordinator.repository.require_pass(
            candidate_id=candidate_db_id, candidate_key=authority.candidate_key,
            expected_identity=expected_identity, expected_manifest=manifest,
        )
        return saved
    claim = secrets.token_hex(32)
    job_id, owner_name = claim_attribution_from_environment()
    attempts.claim_execution_durable(
        attempt.attempt_id, claim_token=claim, claimed_at_utc=claimed_at_utc,
        operator_job_id=job_id, owner_name=owner_name,
    )
    completion_time: str | None = None
    try:
        execution = spawn(attempt.attempt_id, reservation)
        completion_time = completed_at_fn() if completed_at_fn is not None else None
        receipt = execution.receipt
        receipt.require_decisive()
        if receipt.reservation_identity != reservation:
            raise ValueError("diagnostic receipt does not match claimed reservation")
        log_sha256 = hashlib.sha256(execution.diagnostic_log).hexdigest()
        metadata = _metadata_from_log(
            execution.diagnostic_log, attempt_id=attempt.attempt_id,
            reservation=reservation, receipt=receipt,
        )
        report_sha256 = receipt.report_sha256
        assert report_sha256 is not None
        outcome = {
            "accepted": accept_fn(execution) if accept_fn is not None else True,
            "attempt_id": attempt.attempt_id,
            "causal_authority_sha256": authority_digest,
            "diagnostic_log_sha256": log_sha256,
            "receipt_sha256": receipt.canonical_sha256(),
            "report_sha256": report_sha256,
            "reservation_sha256": reservation.canonical_sha256(),
            "status": "completed",
        }
        if execution.net_profit is not None:
            outcome["net_profit"] = execution.net_profit
        if execution.total_trades is not None:
            outcome["total_trades"] = execution.total_trades
        if execution.max_drawdown is not None:
            outcome["max_drawdown"] = execution.max_drawdown
        provisional_outcome_json = json.dumps(
            outcome, sort_keys=True, separators=(",", ":")
        )
        provisional_attempt = dataclasses.replace(
            attempt,
            outcome_json=provisional_outcome_json,
            receipt_json=receipt.canonical_json(),
        )
        provisional_identity = _identity_from_attempt(
            provisional_attempt,
            campaign_key=campaign_key,
            authority=authority,
            reservation=reservation,
        )
        causal_verdict = coordinator.envelope(
            identity=provisional_identity,
            expected_identity=provisional_identity,
            manifest=manifest,
            metadata=metadata,
        ).result.verdict
        outcome["causal_verdict"] = causal_verdict.value
        committed = attempts.commit(
            attempt.attempt_id,
            outcome_json=json.dumps(outcome, sort_keys=True, separators=(",", ":")),
            verdict="PASS", receipt=receipt,
            committed_at_utc=completion_time or committed_at_utc,
            execution_claim_token=claim,
        )
        assert committed.outcome_json is not None
        identity = _identity_from_attempt(
            committed, campaign_key=campaign_key, authority=authority,
            reservation=reservation,
        )
        envelope = coordinator.envelope(
            identity=identity,
            expected_identity=identity,
            manifest=manifest,
            metadata=metadata,
        )
        if envelope.result.verdict is not causal_verdict:
            raise ValueError("committed causal verdict differs from deterministic validation")
        if outcome["accepted"] is not True or causal_verdict is not CausalityVerdict.PASS:
            return None
        return coordinator.repository.append(
            candidate_id=candidate_db_id,
            envelope=envelope,
            recorded_at_utc=completion_time or recorded_at_utc,
        )
    except Exception as exc:
        error = {
            "message": _persisted_error_message(exc),
            "type": type(exc).__name__,
        }
        if isinstance(exc, ProfessionalEvidenceValidationError):
            error.update({"code": exc.code.value, "check": exc.check.value})
            if exc.exception is not None:
                error["exception"] = exc.exception.value
        failure = json.dumps(
            {
                "error": error,
                "status": "execution_failed",
            },
            sort_keys=True,
            separators=(",", ":"),
        )
        try:
            failure_time = completion_time or (
                completed_at_fn() if completed_at_fn is not None else committed_at_utc
            )
            attempts.commit(
                attempt.attempt_id, outcome_json=failure, verdict="INCONCLUSIVE",
                receipt=None, committed_at_utc=failure_time,
                execution_claim_token=claim,
            )
        except Exception as commit_exc:
            exc.add_note(f"diagnostic failure could not be committed: {commit_exc}")
        raise
