"""Finite post-mint permission creation; never native execution or evidence.

The provider is application-owned live session state, not request input. Every
issuance resolves current publication artifacts again. The original mission is
only a historical subject identity: no reconciliation or budget operation occurs.
Consumption and native claim creation belong to the separate smoke boundary.
"""
from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

from rtb.flow.verification import SmokeEvidenceClaim, SmokeEvidenceObservation, SmokeEvidenceRequest
from rtb.flow.workspace_paths import _check_no_symlink_ancestor, _is_symlink_or_junction
from rtb.storage.campaigns import CampaignRepository, ExecutionProfileRepository
from rtb.storage.post_mint_validation import (
    ClaimLinkState,
    PostMintValidationRepository,
    ReservationState,
    SubjectSnapshot,
    ValidationClaimLink,
    ValidationGrant,
    ValidationReservation,
    _positive_int,
    _seconds,
    _text,
    _utc,
)
from rtb.storage.strategy_library import LibraryDependencyManifest
from rtb.strategy_library.service import StrategyLibraryPublicationService
from rtb.tester.professional_profile import require_professional_profile


@dataclass(frozen=True)
class PostMintValidationContext:
    """Application-owned live binding, never populated from grant tool arguments."""

    campaign_id: str
    symbol: str
    period: str
    from_date: str
    to_date: str
    smoke_minimum: int
    mode: str = "research"


def _build_proof_sha256(receipt: bytes | None, native) -> str:
    """Pin the exact build proof: the receipt bytes, or for a minted LIMIT bake (whose
    authored receipt is removed) the selected generation's seed and code authority."""
    if receipt is not None:
        return hashlib.sha256(receipt).hexdigest()
    if not native.generation_attempt_id:
        raise ValueError("minted LIMIT build has no selected generation authority")
    marker = "|".join(("rtb-limit-selected-build-v1", str(native.generation_attempt_id),
                       native.instrumented_source_sha256, native.ex5_sha256))
    return hashlib.sha256(marker.encode("utf-8")).hexdigest()


def _limit_receipt_state(path: Path, workspace_root: Path, *, limit: bool) -> bytes | None:
    """A minted LIMIT bake removes its authored receipt; only that absence is allowed."""
    if limit and not path.exists() and not _is_symlink_or_junction(path):
        _check_no_symlink_ancestor(path, base=workspace_root, error_type=ValueError)
        return None
    return _receipt_bytes(path, workspace_root)


def _receipt_bytes(path: Path, workspace_root: Path) -> bytes:
    _check_no_symlink_ancestor(path, base=workspace_root, error_type=ValueError)
    if _is_symlink_or_junction(path) or not path.is_file():
        raise ValueError("native compile receipt is missing or redirected")
    with path.open("rb") as stream:
        raw = stream.read(65537)
    if not raw or len(raw) > 65536:
        raise ValueError("native compile receipt exceeds the bounded receipt contract")
    return raw


class PostMintValidationService:
    """Resolve authority from publication/session facts, then issue through U1."""

    def __init__(
        self, *, publication: StrategyLibraryPublicationService,
        context: Callable[[], PostMintValidationContext | None],
        now_utc: Callable[[], datetime],
    ) -> None:
        self.publication = publication
        self.context = context
        self.now_utc = now_utc
        self._conn = publication.connection
        self._grants = PostMintValidationRepository(self._conn)

    def resolve_subject(self, version_id: str) -> SubjectSnapshot:
        """Read one published native chain; never accept a caller's subject pins."""
        _text(version_id)
        bound = self.context()
        if type(bound) is not PostMintValidationContext or bound.mode != "research":
            raise ValueError("a bound research session is required")
        for value in (bound.campaign_id, bound.symbol, bound.period):
            _text(value)
        _positive_int(bound.smoke_minimum)
        start, end = date.fromisoformat(bound.from_date), date.fromisoformat(bound.to_date)
        if (start.isoformat(), end.isoformat()) != (bound.from_date, bound.to_date) or start > end:
            raise ValueError("ordered ISO evidence dates are required")
        try:
            campaign = CampaignRepository(self._conn).get(bound.campaign_id)
        except KeyError as exc:
            raise ValueError("bound campaign is unavailable") from exc
        spec = json.loads(campaign.spec_json)
        if (spec.get("symbol"), spec.get("timeframe") or spec.get("period")) != (
            bound.symbol, bound.period
        ):
            raise ValueError("bound campaign market differs from live session")
        oos_start = datetime.fromisoformat(campaign.oos_start_utc.replace("Z", "+00:00")).date()
        oos_end = datetime.fromisoformat(campaign.oos_end_utc.replace("Z", "+00:00")).date()
        if start <= oos_end and end >= oos_start:
            raise ValueError("evidence window overlaps the closed reserved OOS window")
        version = self.publication.library.repository.get_version(version_id)
        if version is None or version.provenance_sha256 is None:
            raise ValueError("published native version is required")
        # Evidence rows locate native identities, never supply their validity.
        # Recompute the chain through the canonical resolver below.
        identities = self._conn.execute(
            "SELECT DISTINCT design_id,campaign_id,candidate_id "
            "FROM strategy_library_technical_evidence WHERE version_id=? LIMIT 2",
            (version_id,),
        ).fetchall()
        if len(identities) != 1:
            raise ValueError("version has missing or ambiguous native identities")
        design_id, campaign_id, candidate_id = identities[0]
        if campaign_id != bound.campaign_id:
            raise ValueError("published native subject belongs to another campaign")
        receipt = (self.publication.workspace_root / design_id /
                   ".rtb-verification" / "compile-receipt.json")
        from rtb.flow.verification import _load_design, _requires_limit_verification

        limit = _requires_limit_verification(_load_design(self._conn, design_id)[1])
        before_receipt = _limit_receipt_state(
            receipt, self.publication.workspace_root, limit=limit,
        )
        native = self.publication.resolve_provenance(
            design_id=design_id, campaign_id=campaign_id, candidate_id=candidate_id,
        )
        if (native.provenance_sha256 != version.provenance_sha256
                or native.authored_source_sha256 != version.source_sha256
                or (native.symbol, native.timeframe) != (bound.symbol, bound.period)
                or native.campaign_row_id != campaign.id):
            raise ValueError("current native provenance differs from the published version")
        dependencies = LibraryDependencyManifest(
            kernel_version=native.kernel_version, dependencies=native.kernel_files,
        )
        if version.manifest.dependencies != dependencies:
            raise ValueError("published kernel manifest differs from native provenance")
        retained = self.publication.library.recover_version_source(version_id)
        if retained != native.authored_source_bytes:
            raise ValueError("retained authored bytes differ from native provenance")
        if before_receipt != _limit_receipt_state(
            receipt, self.publication.workspace_root, limit=limit,
        ):
            raise ValueError("compile receipt changed during native resolution")
        profiles = ExecutionProfileRepository(self._conn)
        profile = profiles.project_for_campaign(campaign.id)
        if profile.profile_id is None or profile.provenance_status != "CURRENT":
            raise ValueError(
                "bound native execution profile is unavailable or lacks capture authority"
            )
        runtime = profiles.runtime_projection(profile.profile_id).runtime_profile
        # Validate the stored native context, not permission to execute Model4.
        # No window-containment condition is added to the disjoint smoke window.
        require_professional_profile(runtime, symbol=bound.symbol, period=bound.period)
        missions = self._conn.execute(
            "SELECT mission_id FROM unattended_mission_campaign_bindings "
            "WHERE campaign_id=? LIMIT 2",
            (campaign.id,),
        ).fetchall()
        if len(missions) != 1:
            raise ValueError("exact historical mission binding is unavailable")
        if self.context() != bound:
            raise ValueError("live session binding changed during native resolution")
        return SubjectSnapshot(
            version_id=version.version_id, provenance_sha256=native.provenance_sha256,
            mission_id=missions[0][0], campaign_row_id=campaign.id, campaign_id=campaign_id,
            design_id=design_id, candidate_row_id=native.candidate_row_id,
            candidate_id=candidate_id, profile_id=profile.profile_id,
            profile_sha256=profile.profile_sha256, from_date=bound.from_date,
            to_date=bound.to_date, smoke_minimum=bound.smoke_minimum,
            authored_source_sha256=native.authored_source_sha256,
            instrumented_source_sha256=native.instrumented_source_sha256,
            ex5_sha256=native.ex5_sha256,
            compile_receipt_sha256=_build_proof_sha256(before_receipt, native),
            kernel_sha256=version.dependencies_sha256,
            generation_attempt_id=native.generation_attempt_id,
        )

    def prepare_consumption(
        self, grant_id: str, *, design_id: str, campaign_row_id: int, campaign_id: str,
    ) -> ValidationGrant:
        """Resolve an independent permission without touching old mission budgets."""
        _text(grant_id)
        _text(design_id)
        grant = self._grants.get(grant_id)
        if grant is None:
            raise ValueError("unknown post-mint validation authorization")
        if (grant.subject.design_id, grant.subject.campaign_row_id, grant.subject.campaign_id) != (
            design_id, campaign_row_id, campaign_id
        ):
            raise ValueError("validation authorization belongs to another bound design")
        self.check_consumption(grant)
        return grant

    def check_consumption(self, grant: ValidationGrant, *, allow_expired: bool = False) -> None:
        """Re-resolve all19 pins; observation cleanup alone may outlive expiry."""
        if self.resolve_subject(grant.subject.version_id) != grant.subject:
            raise ValueError("post-mint validation subject or live context changed")
        self.check_dispatch_deadline(grant, allow_expired=allow_expired)

    def check_dispatch_deadline(
        self, grant: ValidationGrant, *, allow_expired: bool = False,
    ) -> None:
        """Clock-only boundary guard, after ALL preparation; never resolves files.

        The immutable deadline is capped by both explicit expiry and elapsed wall
        budget. Observation cleanup may outlive it, but no new callback may start
        without the full frozen runtime remaining. Do not put hashing or scope
        preparation after this check at a dispatch boundary.
        """
        now = _utc(self.now_utc())
        if now < grant.issued_at_utc:
            raise ValueError("clock precedes validation issuance")
        deadline = min(grant.deadline_utc, grant.expires_at_utc,
                       grant.issued_at_utc + timedelta(seconds=grant.total_wall_seconds))
        if not allow_expired and (deadline - now).total_seconds() < grant.runtime_seconds:
            raise ValueError("validation expired or insufficient remaining runtime")

    def reserve_consumption(
        self, grant: ValidationGrant, *, execution_intent: dict,
    ) -> ValidationReservation:
        self.check_consumption(grant)
        reservation = self._grants.reserve(
            grant.grant_id, current_verified_subject=grant.subject,
            execution_intent=execution_intent, now_utc=_utc(self.now_utc()),
            runtime_seconds=grant.runtime_seconds, capture_bytes=grant.capture_bytes,
        )
        if reservation.state is not ReservationState.CREATED:
            raise ValueError("validation authorization is already spent; replay cannot dispatch")
        return reservation

    def validate_native_request(
        self, grant: ValidationGrant, request: SmokeEvidenceRequest, *, observation: bool = False,
    ) -> None:
        """Check the available native fields, not imaginary full-hash DTO fields."""
        expected_type = SmokeEvidenceObservation if observation else SmokeEvidenceClaim
        if type(request) is not SmokeEvidenceRequest or type(request.evidence) is not expected_type:
            raise ValueError("unexpected native smoke evidence phase")
        self.check_consumption(grant, allow_expired=observation)
        pins = grant.subject
        if (request.design_id, request.campaign_row_id, request.campaign_id) != (
            pins.design_id, pins.campaign_row_id, pins.campaign_id
        ):
            raise ValueError("native smoke request belongs to another subject")
        native = self.publication.resolve_provenance(
            design_id=pins.design_id, campaign_id=pins.campaign_id, candidate_id=pins.candidate_id,
        )
        evidence = request.evidence
        if (request.strategy_id, evidence.symbol, evidence.timeframe, evidence.kernel_version,
            evidence.subject_source_sha256, evidence.subject_ex5_sha256,
            evidence.receipt_source_sha256, evidence.receipt_ex5_sha256) != (
            native.strategy_id, native.symbol, native.timeframe, native.kernel_version,
            pins.instrumented_source_sha256, pins.ex5_sha256,
            pins.instrumented_source_sha256, pins.ex5_sha256
        ):
            raise ValueError("native smoke claim differs from the frozen artifact context")
        # Same one-directional rule as the canonical native qualifier.
        if (evidence.generation_attempt_id is not None
                and evidence.generation_attempt_id != pins.generation_attempt_id):
            raise ValueError("native smoke generation identity differs from the frozen subject")
        self.check_dispatch_deadline(grant, allow_expired=observation)

    def require_smoke_artifact(self, grant: ValidationGrant, path: Path) -> None:
        pins = grant.subject
        native = self.publication.resolve_provenance(
            design_id=pins.design_id, campaign_id=pins.campaign_id, candidate_id=pins.candidate_id,
        )
        expected = self.publication.workspace_root / pins.design_id / "Experts" / (
            native.strategy_id + ".ex5")
        if Path(path).resolve() != expected.resolve():
            raise ValueError("smoke adapter received a different compiled artifact path")

    def link_native_claim(
        self, reservation: ValidationReservation, request: SmokeEvidenceRequest, payload: object,
    ) -> ValidationClaimLink:
        """Only the actual canonical sink's newly persisted claim may be linked."""
        if (not isinstance(payload, dict) or payload.get("status") != "recorded"
                or payload.get("phase") != "claimed" or payload.get("created") is not True
                or payload.get("run_identity") != request.run_identity):
            raise ValueError("canonical sink did not persist a new exact native claim")
        receipt_id = payload.get("smoke_receipt_id")
        _text(receipt_id)
        linked = self._grants.link_claim(
            reservation.reservation_id, smoke_receipt_id=receipt_id,
            actual_run_identity=request.run_identity,
        )
        if linked.state is not ClaimLinkState.CREATED:
            raise ValueError("native claim link replay cannot dispatch")
        return linked

    def require_claim_link(self, expected: ValidationClaimLink) -> None:
        actual = self._grants.get_claim_link(expected.reservation_id)
        if actual is None or (actual.smoke_receipt_id, actual.run_identity) != (
            expected.smoke_receipt_id, expected.run_identity
        ):
            raise ValueError("exact durable native claim link is missing")

    def require_native_observation(self, request: SmokeEvidenceRequest, payload: object) -> None:
        if (not isinstance(payload, dict) or payload.get("status") != "recorded"
                or payload.get("phase") != "observed"
                or type(payload.get("created")) is not bool
                or payload.get("run_identity") != request.run_identity):
            raise ValueError("canonical sink did not persist the exact native observation")
        receipt_id = payload.get("smoke_receipt_id")
        _text(receipt_id)
        row = self._conn.execute(
            "SELECT run_identity,phase FROM strategy_library_native_smoke_receipts "
            "WHERE smoke_receipt_id=?", (receipt_id,),
        ).fetchone()
        if row != (request.run_identity, "observed"):
            raise ValueError("native observation identity is not persisted")

    def smoke_qualified(self, grant: ValidationGrant) -> bool:
        return self.publication.qualification_for_version(grant.subject.version_id).state_of(
            "smoke") == "passed"

    def issue_grant(
        self, *, version_id: str, actor: str, idempotency_key: str,
        expires_at_utc: datetime, total_wall_seconds: float,
        runtime_seconds: float, capture_bytes: int,
    ) -> ValidationGrant:
        """Create one finite Model1-smoke permission, not execution or a verdict."""
        begin = _utc(self.now_utc())
        _text(actor)
        _text(idempotency_key)
        expiry = _utc(expires_at_utc)
        _seconds(total_wall_seconds)
        _seconds(runtime_seconds, 3600)
        _positive_int(capture_bytes, 134217728)
        if runtime_seconds > total_wall_seconds:
            raise ValueError("wall budget must cover runtime")
        subject = self.resolve_subject(version_id)
        finished = _utc(self.now_utc())
        if finished < begin:
            raise ValueError("clock moved backward during preparation")
        # Replay is historical readback, including expired/spent permission.
        # The repository authenticates equality again inside its own transaction.
        prior = self._conn.execute(
            "SELECT grant_id FROM post_mint_validation_grants WHERE idempotency_key=?",
            (idempotency_key,),
        ).fetchone()
        if prior is None:
            try:
                deadline = min(expiry, begin + timedelta(seconds=total_wall_seconds))
            except OverflowError as exc:
                raise ValueError("wall deadline is unrepresentable") from exc
            if (deadline - finished).total_seconds() < runtime_seconds:
                raise ValueError("preparation leaves insufficient runtime")
        return self._grants.issue(
            subject=subject, actor=actor, idempotency_key=idempotency_key,
            now_utc=begin.astimezone(UTC), expires_at_utc=expiry,
            total_wall_seconds=total_wall_seconds, runtime_seconds=runtime_seconds,
            capture_bytes=capture_bytes,
        )
