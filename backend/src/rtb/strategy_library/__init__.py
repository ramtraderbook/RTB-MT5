"""Reusable strategy library: publication of an existing native authorship
(feature `reusable-strategy-library`).

Two layers, and the split is the same one this codebase uses everywhere:

- `rtb.storage.strategy_library` owns the append-only rows, the managed
  content-addressed artifact store and every canonical digest rule;
- this package owns the CONTRACTS and the ORCHESTRATION that resolve a trusted
  native identity into an immutable version, records the checks that were
  actually observed, and reports an honest pending state when a human has not
  confirmed the publication metadata yet.

Nothing here is an approval path. A library version is retained source plus
provenance; technical qualification is a separate, per-check projection, and
neither transfers a market result between markets.
"""

from __future__ import annotations

from rtb.strategy_library.models import (
    CheckDetail,
    CheckQualification,
    EvidenceContext,
    NativeAuthorshipProvenance,
    ProvenanceError,
    ProvenanceMismatchError,
    ProvenanceUnavailableError,
    PublicationContractError,
    PublicationError,
    PublicationMetadata,
    PublicationNotFoundError,
    PublicationResult,
    SemanticObservation,
    TechnicalEvidenceObservation,
    TechnicalQualification,
)
from rtb.strategy_library.service import (
    AUTHORING_INPUT_NAMES,
    StrategyLibraryPublicationService,
)

__all__ = [
    "AUTHORING_INPUT_NAMES",
    "CheckDetail",
    "CheckQualification",
    "EvidenceContext",
    "NativeAuthorshipProvenance",
    "PublicationContractError",
    "PublicationError",
    "PublicationMetadata",
    "PublicationNotFoundError",
    "PublicationResult",
    "ProvenanceError",
    "ProvenanceMismatchError",
    "ProvenanceUnavailableError",
    "SemanticObservation",
    "StrategyLibraryPublicationService",
    "TechnicalEvidenceObservation",
    "TechnicalQualification",
]
