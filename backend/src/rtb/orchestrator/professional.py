"""Minimal authority boundary for professional causal evidence."""

from __future__ import annotations

import dataclasses
from dataclasses import dataclass

from rtb.causality.models import (
    AuthenticatedCausalityEnvelope,
    CausalDependency,
    CausalRunIdentity,
    StrategyCausalityMetadata,
)
from rtb.causality.storage import CausalityEvidenceRecord, CausalityEvidenceRepository
from rtb.causality.validator import validate_professional_causality
from rtb.storage.evidence import EvidenceAuthority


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
