"""Typed publication contracts for the reusable strategy library (feature
`reusable-strategy-library`, work unit T2).

WHAT THIS MODULE IS. The value types one publication produces and one
projection reads -- and nothing else: no SQL, no filesystem, no terminal, no
clock. `rtb.strategy_library.service` composes them with the storage and
`rtb.flow` authorities; this module is what a caller can hold, compare and
serialize.

THE ONE IDEA BEHIND THE TYPES: a reusable version is identified by a PROVENANCE
CHAIN, not by a file. `NativeAuthorshipProvenance` is the resolved chain -- the
native design/campaign/candidate ownership, the selected generation attempt
when one exists, the exact original authored source, the current instrumented
source and binary, the fresh compile receipt, the kernel dependency set and the
indicator dependency declarations. `NativeAuthorshipProvenance.
provenance_sha256` is the canonical digest of that whole document, and it is
what the library version records and what every later observation is matched
against. Two things that hash to one value are the same thing by construction;
that is the only reason "matching evidence" is checkable at all.

AUTHORS AND INSTRUMENTS ARE DIFFERENT THINGS, and the types keep them apart.
`authored_source` is the original logic a human confirmed. The instrumented
source is what the generation authority compiled; it contains the audited
observer, so publishing it as the reusable original would silently change the
strategy a later market would run. `to_document()` therefore carries the
AUTHORED digest and the INSTRUMENTED digest as separate facts, and the service
refuses a chain where the authored bytes cannot be recovered from the trusted
generation seed.

EVIDENCE IS OBSERVED, NEVER INFERRED. `TechnicalQualification` reports one
state per native check (compile/static/smoke/semantic) drawn from the closed
`LIBRARY_CHECK_STATES` vocabulary. `missing` (not observed yet) and
`unavailable` (not observable for this chain) are distinct on purpose: the
first can still be completed by a later matching run, the second cannot, and a
reader deciding whether a version may be reused needs to know which one they
are looking at. A successful native mint is NOT evidence: `GENERATED` says a
candidate row exists, and this codebase's mint deliberately does not gate on
smoke. Nothing here turns a state into an approval, and
`eligible_for_compatibility_execution` is a TECHNICAL statement only -- it
never means profitable, audited, or approved for trading.

NO PATH IS ACCEPTED ANYWHERE. A contract carries digests and identities. The
managed artifact root is application state (`StrategyLibraryArtifactStore`),
never a caller's argument, so nothing in this module can name a filesystem
location.

DIRECTION IS THE ONE DIMENSION NATIVE EVIDENCE ALONE COULD NOT DECIDE (work unit
T4a), and `DeclaredDirectionAuthority` is why it now can. A `VERIFIED` example
proves a specific signal on matching bars; it never proved universal strategy
behaviour, and `StrategyDesign.market` records only symbol and timeframe -- so
before the declaration existed, a requested direction had NO stored authority to
consult and the reusable library reported `unknown`. The declaration is now an
immutable part of the design, and `declared_direction_authority()` is the ONE
pure rule that answers a question about it: what the design declares, what the
published version's OWN records say it declares, and which of the design's
direction-asserting examples a native semantic run actually VERIFIED. The rule
is pure (no SQL, no filesystem, no clock) and every input it reads is a document
somebody else stored, so the same inputs always yield the same answer and a test
can pin it exactly. Nothing here can manufacture a VERIFIED example: the verdict
vocabulary is read out of the persisted attestation, and an example the
attestation does not mention is evidence for neither side.
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Literal

from rtb.flow.models import Direction, StrategyDesign
from rtb.storage.errors import StorageError
from rtb.storage.strategy_library import (
    LIBRARY_CHECK_KINDS,
    LIBRARY_CHECK_STATES,
    LibraryDependency,
    LibrarySupportedInput,
    sha256_hex,
)

__all__ = [
    "CheckDetail",
    "CheckQualification",
    "DIRECTION_AUTHORITY_SOURCES",
    "DIRECTION_VERDICT_SOURCES",
    "DeclaredDirectionAuthority",
    "EvidenceContext",
    "LIBRARY_DIRECTIONS",
    "NATIVE_VERIFIED_VERDICT",
    "NativeAuthorshipProvenance",
    "NativeSmokeClaim",
    "NativeSmokeObservation",
    "PublicationContractError",
    "PublicationError",
    "PublicationMetadata",
    "PublicationNotFoundError",
    "PublicationResult",
    "ProvenanceError",
    "ProvenanceMismatchError",
    "ProvenanceUnavailableError",
    "SemanticObservation",
    "TechnicalEvidenceObservation",
    "TechnicalQualification",
    "declared_direction_authority",
    "declared_direction_labels",
]


# --- Typed errors --------------------------------------------------------
#
# They derive from the shared `StorageError` so an existing
# `except StorageError` in an MCP adapter keeps working, while
# `PublicationError` gives a caller one root for this library's failures that
# does not also catch unrelated storage ones.


class PublicationError(StorageError):
    """Base class for every typed failure raised by `rtb.strategy_library`."""


class ProvenanceError(PublicationError):
    """The trusted native authorship chain could not be resolved or verified."""


class ProvenanceUnavailableError(ProvenanceError):
    """A piece of the chain does not exist for this native identity.

    A missing design row, a design that never minted, a workspace whose
    authored source or compiled artifact is absent, or a candidate without
    generation authority. `unavailable` is deliberately NOT the same as
    `mismatch`: nothing here was proven wrong, and nothing can be inferred
    from its absence.
    """


class ProvenanceMismatchError(ProvenanceError):
    """Two resolved facts of the chain disagree with each other.

    A design bound to another campaign, a candidate that is not the one this
    design minted, a compile receipt that does not describe the current source
    and binary, a minted code digest that does not match the compiled artifact,
    or a generation seed whose authored source does not hash to its own
    recorded digest. Each one means the "provenance" would be assembled from
    unrelated facts -- refused rather than recorded.
    """


class PublicationContractError(PublicationError):
    """A caller-supplied publication value is malformed or internally inconsistent."""


class PublicationNotFoundError(PublicationError):
    """A requested library version or observation does not exist."""


# --- Declared direction authority (work unit T4a) -------------------------
#
# THE ONE PURE RULE THAT DECIDES DIRECTION SUPPORT, and it lives here rather
# than in the preview because it consumes the FLOW design contract and the
# persisted native verdict -- while the preview deliberately imports neither.
# Everything below takes already-stored documents and returns a value; there is
# no database handle, no path and no clock anywhere in it.

LIBRARY_DIRECTIONS: tuple[str, ...] = tuple(member.name for member in Direction)
"""The closed direction vocabulary the LIBRARY declares and reports in.

DERIVED from `rtb.flow.models.Direction`'s own member names rather than written
out as `("LONG", "SHORT")`, so the flow contract and the library cannot drift
apart and a future member becomes representable instead of silently missing.
"""

_DIRECTION_LABEL_BY_MEMBER: dict[Direction, str] = {
    member: member.name for member in Direction
}
"""One library label per `Direction` member -- total by construction."""

NATIVE_VERIFIED_VERDICT = "VERIFIED"
"""The one native example verdict that proves a direction, as the attestation stores it.

A literal rather than an import of `rtb.flow.semantics.ExampleVerdict`, which
would pull the semantic evaluator into this module's import graph for one
string -- and the persisted attestation already carries verdicts as TEXT
(`SemanticObservation.example_verdicts`), so the comparison is against text
either way. `test_strategy_library_preview.py` PINS this constant equal to
`ExampleVerdict.VERIFIED.value`, which is the drift guard: a renamed member
fails the build instead of silently disabling every verification (the same
convention `rtb.flow.models._RESERVED_DIAGNOSTIC_SENTINEL_KEY` uses).
"""

DIRECTION_AUTHORITY_SOURCES: tuple[str, ...] = (
    "declared",
    "absent",
    "unresolved",
    "unusable",
    "disagreement",
)
"""The closed vocabulary describing WHY the declared directions are what they are.

`declared` is the only member that carries labels; every other member means
"nothing may be concluded about direction", and they are kept apart because the
reader's next action differs:

- `absent`   -- the design declares none and the version's own record records
  none. Historical authorship, and the honest answer stays `unknown` forever
  unless a NEW design declares them (the design is write-once).
- `unresolved` -- no immutable design is bound to this version's own records at
  all, so there is nothing to read.
- `unusable` -- a document exists and cannot be read (unconstructible design,
  malformed recorded declaration, malformed attestation).
- `disagreement` -- the design's declaration and the version's own recorded
  declaration do not match. Fail closed rather than pick a winner: one of the
  two is not what the published version was built from, and a direction verdict
  taken from either would be a claim about a document nobody can authenticate.
"""

DIRECTION_VERDICT_SOURCES: tuple[str, ...] = (
    "recorded",
    "absent",
    "foreign",
    "unusable",
)
"""The closed vocabulary describing where the native example verdicts came from.

`foreign` is the borrowing guard: the attestation row a version resolves is
keyed by the version's provenance digest and names a design, and a row naming a
DIFFERENT design than the version's own records bind is refused as evidence for
this version -- otherwise a verified example could be carried across an
unrelated authorship whose example ids happen to match.
"""


def declared_direction_labels(directions: object) -> tuple[str, ...] | None:
    """The library labels of a design's declared directions, or `None` when undeclared.

    Total over `StrategyDesign.declared_directions`: `None` in, `None` out (the
    legacy/absent case), and any member without a label fails LOUDLY rather than
    being dropped -- a silently skipped direction would understate what the
    author declared, which is the one error this whole rule exists to prevent.
    """
    if directions is None:
        return None
    if isinstance(directions, (str, bytes)) or not isinstance(directions, Sequence):
        raise PublicationContractError(
            "a design's declared directions must be a sequence of Direction members or None"
        )
    labels: list[str] = []
    for direction in directions:
        label = _DIRECTION_LABEL_BY_MEMBER.get(direction)  # type: ignore[arg-type]
        if label is None:
            raise PublicationContractError(
                f"declared direction {direction!r} has no library label; every Direction "
                "member must map to one"
            )
        labels.append(label)
    if not labels:
        raise PublicationContractError(
            "a design that declares directions must declare at least one"
        )
    return tuple(labels)


@dataclass(frozen=True, slots=True)
class DeclaredDirectionAuthority:
    """What a version's own immutable records say about its supported directions.

    TWO FACTS, DELIBERATELY SEPARATE, because a caller's next step differs:
    `labels` says what may be CONCLUDED (and is `None` unless the declaration and
    the version's own record agree); `examples`/`example_verdicts` say what was
    OBSERVED, so a reader can see that a direction has an assertion with no
    matching verdict rather than only that it is unsupported.

    `verified_examples_for()` is the ONLY thing that may make a direction
    compatible with a proposed evaluation, and it never infers: an example the
    native attestation does not mention, mentions with any other verdict, or
    asserts the OPPOSITE direction (`expected_long_signal=False`) is simply not
    in its result.
    """

    labels: tuple[str, ...] | None
    source: str
    reason: str
    examples: tuple[tuple[str, str], ...] = ()
    """`(direction label, example_id)` for every example this design asserts it on."""
    example_verdicts: tuple[tuple[str, str], ...] = ()
    """`(example_id, verdict)` exactly as the persisted native attestation carries them."""
    native_verdict_source: str = "absent"

    def __post_init__(self) -> None:
        if self.source not in DIRECTION_AUTHORITY_SOURCES:
            raise PublicationContractError(
                f"direction authority source {self.source!r} is not one of "
                + ", ".join(DIRECTION_AUTHORITY_SOURCES)
            )
        if self.native_verdict_source not in DIRECTION_VERDICT_SOURCES:
            raise PublicationContractError(
                f"native verdict source {self.native_verdict_source!r} is not one of "
                + ", ".join(DIRECTION_VERDICT_SOURCES)
            )
        if (self.labels is None) != (self.source != "declared"):
            raise PublicationContractError(
                "only a `declared` authority carries direction labels, and a `declared` "
                "authority must carry at least one"
            )
        if self.labels is not None:
            if not self.labels:
                raise PublicationContractError(
                    "a declared direction authority must carry at least one label"
                )
            unknown = [label for label in self.labels if label not in LIBRARY_DIRECTIONS]
            if unknown:
                raise PublicationContractError(
                    f"declared direction label(s) {unknown!r} are not part of "
                    + ", ".join(LIBRARY_DIRECTIONS)
                )
        if not isinstance(self.reason, str) or not self.reason.strip():
            raise PublicationContractError("a direction authority must state a reason")

    @property
    def declared(self) -> bool:
        """`True` when the version's declaration could be established."""
        return self.labels is not None

    def supports(self, label: str) -> bool:
        """`True` only when `label` is part of an ESTABLISHED declaration.

        Never true for an unestablished one: an empty label set from a missing
        or disagreeing record means "unknown", and answering `True` there would
        turn an absence of authority into authority.
        """
        return self.labels is not None and label in self.labels

    def examples_for(self, label: str) -> tuple[str, ...]:
        """Every example of this design that asserts `label` happens."""
        return tuple(
            example_id for direction, example_id in self.examples if direction == label
        )

    def observed_verdict(self, example_id: str) -> str | None:
        """The native verdict recorded for one example, or `None` when unmentioned."""
        for recorded_id, verdict in self.example_verdicts:
            if recorded_id == example_id:
                return verdict
        return None

    def verified_examples_for(self, label: str) -> tuple[str, ...]:
        """The examples of `label` a native semantic run actually VERIFIED.

        Matching is by example ID on the SAME design: an attestation entry for
        an id this design does not declare cannot verify anything it declares,
        and a VERIFIED verdict for a direction's example the design never
        asserted is not reachable through this method at all.
        """
        return tuple(
            example_id
            for example_id in self.examples_for(label)
            if self.observed_verdict(example_id) == NATIVE_VERIFIED_VERDICT
        )

    def to_document(self) -> dict[str, object]:
        """The JSON-safe projection a preview criterion discloses as evidence."""
        return {
            "declared_directions": None if self.labels is None else list(self.labels),
            "example_assertions": [
                {"direction": direction, "example_id": example_id}
                for direction, example_id in self.examples
            ],
            "example_verdicts": [
                {"example_id": example_id, "verdict": verdict}
                for example_id, verdict in self.example_verdicts
            ],
            "native_verdict_source": self.native_verdict_source,
            "reason": self.reason,
            "source": self.source,
        }


def declared_direction_authority(
    *,
    design_id: str | None,
    design_json: str | None,
    recorded_labels: tuple[str, ...] | None,
    attestation_json: str | None = None,
    attestation_design_id: str | None = None,
) -> DeclaredDirectionAuthority:
    """Decide what one version's immutable records authoritatively declare.

    EVERY ARGUMENT IS A DOCUMENT SOMEBODY ALREADY STORED, and the design is
    reached through the version's OWN evidence rows (the caller resolves
    `design_id` from them), so a version cannot consult another version's design
    or another version's attestation: the attestation is keyed by provenance
    digest and must additionally name the SAME design before any of its verdicts
    are read.

    TWO INDEPENDENT RECORDS MUST AGREE before anything is concluded, and that is
    the tamper rule rather than belt-and-braces: `design_json` is the write-once
    design the version was published from, and `recorded_labels` is what the
    version's own published evidence context recorded at that moment. Either one
    alone could be the stale or altered half, so a mismatch yields NO labels (the
    `disagreement` source) and the caller reports `unknown`.

    ABSENT IS NOT DISAGREEMENT. A design that declares nothing and a record that
    records nothing agree -- both are `None` -- and that is the `absent` source
    every pre-T4a version has, reported as "nothing declares this", never as
    "this version supports no direction".
    """
    if design_id is None:
        return DeclaredDirectionAuthority(
            labels=None,
            source="unresolved",
            reason=(
                "no immutable design is bound to this version's own published records, so "
                "nothing declares which directions it supports"
            ),
        )
    if design_json is None:
        return DeclaredDirectionAuthority(
            labels=None,
            source="unresolved",
            reason=(
                f"the design this version's own published records name ({design_id!r}) is "
                "not registered, so its direction declaration cannot be read"
            ),
        )
    try:
        design = StrategyDesign.model_validate_json(design_json)
    except (ValueError, TypeError) as exc:
        return DeclaredDirectionAuthority(
            labels=None,
            source="unusable",
            reason=(
                "the design this version was published from is not constructible "
                f"({type(exc).__name__}), so its direction declaration cannot be read"
            ),
        )
    try:
        labels = declared_direction_labels(design.declared_directions)
    except PublicationContractError as exc:
        return DeclaredDirectionAuthority(
            labels=None,
            source="unusable",
            reason=f"the design's direction declaration cannot be read: {exc}",
        )
    try:
        recorded = _recorded_direction_labels(recorded_labels)
    except PublicationContractError as exc:
        return DeclaredDirectionAuthority(
            labels=None,
            source="unusable",
            reason=(
                "the direction declaration this version's own published evidence context "
                f"recorded cannot be read: {exc}"
            ),
        )
    if labels is None and recorded is None:
        return DeclaredDirectionAuthority(
            labels=None,
            source="absent",
            reason=(
                "no stored authority declares which directions this version supports: the "
                "immutable design records no direction declaration and the version's own "
                "published evidence context records none, so a declared direction must stay "
                "unknown and no evaluation may be dispatched from it"
            ),
        )
    if labels is None or recorded is None or labels != recorded:
        return DeclaredDirectionAuthority(
            labels=None,
            source="disagreement",
            reason=(
                "the direction declaration this design carries and the declaration the "
                "version's own published evidence context recorded do not agree "
                f"(design {None if labels is None else list(labels)}, recorded "
                f"{None if recorded is None else list(recorded)}); neither is assumed to be "
                "the authentic half, so no direction can be established for this version"
            ),
        )
    verdicts, verdict_source = _native_example_verdicts(
        design_id=design_id,
        attestation_json=attestation_json,
        attestation_design_id=attestation_design_id,
    )
    return DeclaredDirectionAuthority(
        labels=labels,
        source="declared",
        reason=(
            "this version's immutable design declares "
            + ", ".join(labels)
            + " and the version's own published evidence context records the same "
            "declaration"
        ),
        examples=_direction_assertions(design, labels=labels),
        example_verdicts=verdicts,
        native_verdict_source=verdict_source,
    )


def _recorded_direction_labels(recorded: object) -> tuple[str, ...] | None:
    """One version-bound declaration as its own evidence context recorded it.

    REFUSED LOUDLY rather than coerced: a recorded value that is not a non-empty
    sequence of the closed labels means the record is not usable as an authority,
    and treating it as `None` would silently convert a damaged record into the
    `disagreement` source -- a true answer to a different question.
    """
    if recorded is None:
        return None
    if isinstance(recorded, (str, bytes)) or not isinstance(recorded, Sequence):
        raise PublicationContractError(
            "a version's recorded direction declaration must be a sequence of labels or null"
        )
    labels: list[str] = []
    for label in recorded:
        if not isinstance(label, str) or label not in LIBRARY_DIRECTIONS:
            raise PublicationContractError(
                "a version's recorded direction declaration carries "
                f"{label!r}, which is not one of " + ", ".join(LIBRARY_DIRECTIONS)
            )
        labels.append(label)
    if not labels:
        raise PublicationContractError(
            "a version that records a direction declaration must record at least one label"
        )
    return tuple(labels)


def _direction_assertions(
    design: StrategyDesign, *, labels: tuple[str, ...]
) -> tuple[tuple[str, str], ...]:
    """Every `(direction, example_id)` this design's own examples assert.

    `is True` and nothing else: `expected_long_signal=False` asserts that a
    matching bar produces NO long signal, so counting it as an assertion of LONG
    would invert the claim -- and a falsy non-boolean is refused by the shape
    layer before it can reach here.

    Reported only once a declaration is established, deliberately: an example is
    not a declaration, and listing "LONG has an example" beside "no declaration"
    invites exactly the inference (`SO LONG IS SUPPORTED`) this whole rule exists
    to refuse.
    """
    assertions: list[tuple[str, str]] = []
    for example in design.acceptance_examples:
        for label in labels:
            expected = (
                example.expected_long_signal
                if label == "LONG"
                else example.expected_short_signal
            )
            if expected is True:
                assertions.append((label, example.example_id))
    return tuple(assertions)


def _native_example_verdicts(
    *,
    design_id: str,
    attestation_json: object,
    attestation_design_id: object,
) -> tuple[tuple[tuple[str, str], ...], str]:
    """The persisted native example verdicts that belong to THIS design.

    Three refusals, each of which would otherwise let a version inherit evidence
    it was never measured against: no attestation at all (`absent`), an
    attestation that names another design (`foreign`), and a document that does
    not decode into the exact observation shape (`unusable`).
    """
    if attestation_json is None:
        return (), "absent"
    if attestation_design_id != design_id:
        return (), "foreign"
    if not isinstance(attestation_json, str):
        return (), "unusable"
    try:
        observation = SemanticObservation.from_document(json.loads(attestation_json))
    except (ValueError, TypeError, PublicationContractError):
        return (), "unusable"
    return observation.example_verdicts, "recorded"


# --- Publication metadata ------------------------------------------------


_METADATA_FIELDS: tuple[str, ...] = (
    "name",
    "strategy_description",
    "version_description",
    "supported_inputs",
)
"""The user-confirmed fields, in the canonical order every payload reports them.

Canonical order is what makes a pending item's missing set a stable document:
two callers reporting the same gaps produce one digest instead of two.
"""


@dataclass(frozen=True, slots=True)
class PublicationMetadata:
    """The human-confirmed publication metadata for one version.

    EVERY FIELD IS OPTIONAL, and that is the whole point: a machine may resolve
    an authorship without a human having confirmed a name yet, and the honest
    outcome is a durable `registration_pending` item rather than a generated
    name. A field is MISSING when it is `None` or blank; `supported_inputs=()`
    is COMPLETE and means "this version exposes no input" -- which is a
    different statement from "nobody told me which inputs it exposes", and the
    only distinction a caller can make here.

    `name` and `strategy_description` describe the STABLE library strategy (the
    grouping); `version_description` and `supported_inputs` describe THIS
    version and are pinned into its manifest.
    """

    name: str | None = None
    strategy_description: str | None = None
    version_description: str | None = None
    supported_inputs: tuple[LibrarySupportedInput, ...] | None = None

    def missing_fields(self) -> tuple[str, ...]:
        """The canonical tuple of fields still waiting for a human."""
        missing: list[str] = []
        for field in _METADATA_FIELDS:
            value = getattr(self, field)
            if value is None:
                missing.append(field)
            elif field == "supported_inputs":
                if not isinstance(value, tuple):
                    raise PublicationContractError(
                        "supported_inputs must be a tuple of LibrarySupportedInput values"
                    )
            elif isinstance(value, str):
                if not value.strip():
                    missing.append(field)
            else:
                raise PublicationContractError(f"{field} must be a string or None")
        return tuple(missing)

    def is_complete(self) -> bool:
        """`True` when every user-confirmed field is present."""
        return not self.missing_fields()


# --- Observed checks -----------------------------------------------------


@dataclass(frozen=True, slots=True)
class EvidenceContext:
    """The exact build/context an observation belongs to.

    Stored beside every evidence row and canonicalized on write, so a reader
    sees which symbol, timeframe, design, attempt, kernel and artifact digests
    the check ran against WITHOUT having to re-resolve anything.
    """

    design_id: str
    campaign_id: str
    candidate_id: str
    strategy_id: str
    symbol: str
    timeframe: str
    provenance_sha256: str
    kernel_version: str
    instrumented_source_sha256: str
    ex5_sha256: str
    generation_attempt_id: str | None = None
    declared_directions: tuple[str, ...] | None = None
    """The direction declaration this version was PUBLISHED under (work unit T4a).

    Recorded here because this document is the version's OWN, written once
    inside the observation an immutable row pins -- not because anything
    derives a verdict from it. It is the second, independent half of the
    direction rule: `declared_direction_authority()` concludes nothing unless
    the write-once DESIGN and this record agree, so a later alteration of
    either one yields no labels instead of a direction nobody can authenticate.

    OMITTED FROM THE DOCUMENT WHEN `None`, deliberately: every pre-T4a evidence
    row hashed a document without this key, and `None` is exactly the legacy
    state ("nothing declares the directions"), so the stored bytes of an
    existing chain stay the bytes it was recorded with.
    """

    def to_document(self) -> dict[str, object]:
        """The canonical JSON document stored for this context."""
        document: dict[str, object] = {
            "campaign_id": self.campaign_id,
            "candidate_id": self.candidate_id,
            "design_id": self.design_id,
            "ex5_sha256": self.ex5_sha256,
            "generation_attempt_id": self.generation_attempt_id,
            "instrumented_source_sha256": self.instrumented_source_sha256,
            "kernel_version": self.kernel_version,
            "provenance_sha256": self.provenance_sha256,
            "strategy_id": self.strategy_id,
            "symbol": self.symbol,
            "timeframe": self.timeframe,
        }
        if self.declared_directions is not None:
            document["declared_directions"] = list(self.declared_directions)
        return document


@dataclass(frozen=True, slots=True)
class CheckDetail:
    """The typed detail of one observation, canonicalized on write.

    Every field is optional and `None`/empty entries are omitted from the
    document, so a `missing` smoke row carries a reason and nothing else while
    a `passed` semantic row carries its verdict and counts. A free-form mapping
    would let a caller put anything into an immutable row; these fields are the
    only facts an evidence row can ever record.
    """

    reason: str | None = None
    basis: str | None = None
    passed: bool | None = None
    trades: int | None = None
    outcome: str | None = None
    records_observed: int | None = None
    evidence_floor_cleared: bool | None = None
    findings: tuple[tuple[str, str, int | None], ...] = ()
    example_verdicts: tuple[tuple[str, str], ...] = ()
    subject_mismatch: tuple[tuple[str, str, str], ...] = ()
    pending_run_identity: str | None = None
    """The run identity of a smoke run that HAS a durable claim and no result.

    Stated as a distinct field rather than left to the reason's prose, because
    the two ways a smoke check reads `unavailable` are different facts: one has
    no subject-bound observation at all, and this one has an observation whose
    result never became durable. A reader deciding whether the chain can still
    be completed needs to tell them apart without parsing English, and the
    identity is also what makes the outstanding run nameable.
    """

    def to_document(self) -> dict[str, object]:
        """The canonical JSON document stored for this detail."""
        document: dict[str, object] = {}
        for field in (
            "basis",
            "evidence_floor_cleared",
            "outcome",
            "passed",
            "pending_run_identity",
            "reason",
            "records_observed",
            "trades",
        ):
            value = getattr(self, field)
            if value is not None:
                document[field] = value
        if self.findings:
            document["findings"] = [
                {"code": code, "line": line, "severity": severity}
                for code, severity, line in self.findings
            ]
        if self.example_verdicts:
            document["example_verdicts"] = [
                {"example_id": example_id, "verdict": verdict}
                for example_id, verdict in self.example_verdicts
            ]
        if self.subject_mismatch:
            document["subject_mismatch"] = [
                {"expected": expected, "field": field, "observed": observed}
                for field, expected, observed in self.subject_mismatch
            ]
        return document


@dataclass(frozen=True, slots=True)
class SemanticObservation:
    """One semantic (diagnostic-mode backtest) verdict.

    `evidence_floor_cleared` is carried explicitly rather than derived: the
    mint gate and the semantic evaluator apply DIFFERENT predicates (the gate
    additionally requires at least one VERIFIED example resting on two or more
    distinct bars), and a projection that re-derived it would be reporting a
    verdict nobody took.

    THE ONLY PRODUCER IS THE NATIVE MINT BOUNDARY. `freeze_and_mint()` runs the
    semantic evaluation itself and hands this value to the publication sink, so
    every instance either came from that native observation or was replayed
    from the durable attestation it wrote. There is deliberately no surface --
    MCP, HTTP or service argument -- through which a caller can declare one:
    the exact document is persisted before any publication metadata is
    validated, so a later retry REPLAYS the verdict instead of restating it.
    """

    outcome: str
    records_observed: int
    evidence_floor_cleared: bool
    observed_at_utc: str
    example_verdicts: tuple[tuple[str, str], ...] = ()

    def to_document(self) -> dict[str, object]:
        """The canonical JSON document persisted and replayed verbatim."""
        return {
            "evidence_floor_cleared": self.evidence_floor_cleared,
            "example_verdicts": [
                [example_id, verdict] for example_id, verdict in self.example_verdicts
            ],
            "observed_at_utc": self.observed_at_utc,
            "outcome": self.outcome,
            "records_observed": self.records_observed,
        }

    @classmethod
    def from_document(cls, document: object) -> SemanticObservation:
        """Rebuild a stored attestation, refusing anything malformed.

        The persisted row is immutable and digest-bound, so this is a
        reconstruction -- but reading it back through one validator keeps the
        replayed verdict identical to the observed one, rather than trusting a
        field that a future writer might have added or dropped.
        """
        if not isinstance(document, Mapping):
            raise PublicationContractError("a semantic attestation must be a JSON object")
        expected = {
            "evidence_floor_cleared",
            "example_verdicts",
            "observed_at_utc",
            "outcome",
            "records_observed",
        }
        if set(document) != expected:
            raise PublicationContractError(
                "a semantic attestation must carry exactly " + ", ".join(sorted(expected))
            )
        outcome = document["outcome"]
        observed_at = document["observed_at_utc"]
        records = document["records_observed"]
        cleared = document["evidence_floor_cleared"]
        verdicts = document["example_verdicts"]
        if not isinstance(outcome, str) or not outcome.strip():
            raise PublicationContractError("a semantic attestation outcome must be text")
        if not isinstance(observed_at, str) or not observed_at.strip():
            raise PublicationContractError(
                "a semantic attestation observed_at_utc must be text"
            )
        if type(records) is not int:
            raise PublicationContractError(
                "a semantic attestation records_observed must be an integer"
            )
        if not isinstance(cleared, bool):
            raise PublicationContractError(
                "a semantic attestation evidence_floor_cleared must be a boolean"
            )
        if not isinstance(verdicts, list):
            raise PublicationContractError(
                "a semantic attestation example_verdicts must be an array"
            )
        examples: list[tuple[str, str]] = []
        for item in verdicts:
            if (
                not isinstance(item, list)
                or len(item) != 2
                or not isinstance(item[0], str)
                or not isinstance(item[1], str)
            ):
                raise PublicationContractError(
                    "a semantic attestation example_verdicts entry must be a pair of strings"
                )
            examples.append((item[0], item[1]))
        return cls(
            outcome=outcome,
            records_observed=records,
            evidence_floor_cleared=cleared,
            observed_at_utc=observed_at,
            example_verdicts=tuple(examples),
        )

    def to_detail(self) -> CheckDetail:
        return CheckDetail(
            basis="diagnostic-mode backtest observed by the native semantic check",
            evidence_floor_cleared=self.evidence_floor_cleared,
            example_verdicts=self.example_verdicts,
            outcome=self.outcome,
            records_observed=self.records_observed,
        )


@dataclass(frozen=True, slots=True)
class NativeSmokeObservation:
    """One native smoke run's OBSERVED result, bound to its exact subject.

    WHY THIS TYPE EXISTS AT ALL. A smoke verdict is only evidence when it names
    the artifacts it was observed against, and the only authority that can name
    them is the run itself: `rtb.flow.verification.verify_smoke()` hashes the
    authored source, the compiled binary and the fresh compile receipt on both
    sides of its injected smoke seam, refuses a run whose subject changed
    underneath it, and hands the result here. Nothing on any tool surface, HTTP
    body or service argument can supply one.

    WHY THE IDENTITY IS PART OF THE DOCUMENT. The row that pins this document
    (migration 089) binds `$.design_id`, `$.campaign_id`, `$.strategy_id` and
    `$.run_identity` to its own COLUMNS, so the stored bytes and the identity
    are one fact rather than two that could drift. Keeping the four values here
    as well is what makes `from_document()` able to refuse a tampered row
    outright instead of reading columns and a document that disagree.

    `run_identity` names the ACTUAL EXECUTION, not the artifacts and not the
    result. It is minted by the run (`verify_smoke()`), never chosen by a
    caller and never accepted from a tool argument, and it is what keeps two
    runs that share a timestamp AND a verdict as two measurements instead of
    one conflated row. Two phases of one run carry the same identity; a
    different identity is a different measurement.

    `passed` is stored as an actual boolean and re-checked as one on read-back:
    the whole point of this record is that its verdict was OBSERVED, and a
    truthy integer would be exactly the kind of near-miss that turns a failed
    run into a qualifying one. The observation carries NO message text -- that
    prose comes from an injected callable, and an immutable evidence row is the
    wrong place to discover it contained a path.
    """

    design_id: str
    campaign_id: str
    strategy_id: str
    run_identity: str
    passed: bool
    trades: int
    observed_at_utc: str
    subject_source_sha256: str
    subject_ex5_sha256: str
    receipt_source_sha256: str
    receipt_ex5_sha256: str
    symbol: str
    timeframe: str
    kernel_version: str
    generation_attempt_id: str | None = None

    def __post_init__(self) -> None:
        _validate_smoke_subject(self, noun="observation")
        if not isinstance(self.passed, bool):
            raise PublicationContractError("a smoke observation verdict must be a boolean")
        if type(self.trades) is not int or self.trades < 0:
            raise PublicationContractError(
                "a smoke observation must record a non-negative integer trade count"
            )

    def to_document(self) -> dict[str, object]:
        """The canonical JSON document persisted and replayed verbatim."""
        return {
            "campaign_id": self.campaign_id,
            "design_id": self.design_id,
            "generation_attempt_id": self.generation_attempt_id,
            "kernel_version": self.kernel_version,
            "observed_at_utc": self.observed_at_utc,
            "passed": self.passed,
            "receipt_ex5_sha256": self.receipt_ex5_sha256,
            "receipt_source_sha256": self.receipt_source_sha256,
            "run_identity": self.run_identity,
            "strategy_id": self.strategy_id,
            "subject_ex5_sha256": self.subject_ex5_sha256,
            "subject_source_sha256": self.subject_source_sha256,
            "symbol": self.symbol,
            "timeframe": self.timeframe,
            "trades": self.trades,
        }

    @classmethod
    def from_document(cls, document: object) -> NativeSmokeObservation:
        """Rebuild a stored observation, refusing anything malformed.

        EXACT KEYS, and that is the tamper check rather than pedantry: the row
        is immutable and digest-bound, so a document that gained or lost a key
        was not written by this codebase's one writer. Every field is then
        re-validated by `__post_init__`, so a replayed observation is the SAME
        value the run observed -- including the boolean verdict, where a `1`
        read back as `True` would be the difference between a failed smoke run
        and a qualifying one.
        """
        if not isinstance(document, Mapping):
            raise PublicationContractError("a smoke observation must be a JSON object")
        expected = {
            "campaign_id",
            "design_id",
            "generation_attempt_id",
            "kernel_version",
            "observed_at_utc",
            "passed",
            "receipt_ex5_sha256",
            "receipt_source_sha256",
            "run_identity",
            "strategy_id",
            "subject_ex5_sha256",
            "subject_source_sha256",
            "symbol",
            "timeframe",
            "trades",
        }
        if set(document) != expected:
            raise PublicationContractError(
                "a smoke observation must carry exactly " + ", ".join(sorted(expected))
            )
        attempt = document["generation_attempt_id"]
        if attempt is not None and not isinstance(attempt, str):
            raise PublicationContractError(
                "a smoke observation's generation attempt must be text or null"
            )
        return cls(
            design_id=_observation_text(document, "design_id"),
            campaign_id=_observation_text(document, "campaign_id"),
            strategy_id=_observation_text(document, "strategy_id"),
            run_identity=_observation_text(document, "run_identity"),
            passed=_observation_flag(document, "passed"),
            trades=_observation_count(document, "trades"),
            observed_at_utc=_observation_text(document, "observed_at_utc"),
            subject_source_sha256=_observation_text(document, "subject_source_sha256"),
            subject_ex5_sha256=_observation_text(document, "subject_ex5_sha256"),
            receipt_source_sha256=_observation_text(document, "receipt_source_sha256"),
            receipt_ex5_sha256=_observation_text(document, "receipt_ex5_sha256"),
            symbol=_observation_text(document, "symbol"),
            timeframe=_observation_text(document, "timeframe"),
            kernel_version=_observation_text(document, "kernel_version"),
            generation_attempt_id=attempt,
        )

    def to_detail(self) -> CheckDetail:
        """The evidence detail this observation carries, plus its provenance.

        `basis` states WHAT was observed and for which symbol/timeframe, and the
        digest binding itself lives in the evidence row's subject columns -- the
        two are kept apart because one is prose a reader scans and the other is
        the machine-checked tie.
        """
        return CheckDetail(
            basis=(
                "native smoke backtest observed by the authoring smoke check for "
                f"{self.symbol} {self.timeframe} on kernel {self.kernel_version}"
            ),
            passed=self.passed,
            trades=self.trades,
        )


@dataclass(frozen=True, slots=True)
class NativeSmokeClaim:
    """One native smoke run's subject and identity, stated BEFORE it executes.

    WHY A CLAIM IS EVIDENCE AND NOT BOOKKEEPING. A native smoke run whose
    result never reaches durable storage used to leave NO trace, so a later
    reader found the previous verdict still at the head of the history and
    presented it as the current reading: a smoke FAIL whose persistence failed
    was read as the older PASS, and a version qualified on a superseded
    measurement. The claim is written before the run starts, so the newest row
    for an artifact pair is then a claim with no observation -- a fact the
    reader can see and refuse to qualify on.

    IT CARRIES NO VERDICT, AND THAT IS THE POINT. A run that has not returned
    has not failed; storing it as `passed=False` would erase the difference
    between "smoke ran and failed" and "smoke ran and its result is not
    durable", which is exactly the distinction migration 089 exists to
    preserve. `passed` and `trades` are therefore absent from the document and
    NULL in the row.

    The subject fields are the same ones `NativeSmokeObservation` pins, so both
    phases are bindable to one artifact pair by the same comparison -- and the
    `run_identity` shared with the observation is what ties the two phases of
    one run together.
    """

    design_id: str
    campaign_id: str
    strategy_id: str
    run_identity: str
    observed_at_utc: str
    subject_source_sha256: str
    subject_ex5_sha256: str
    receipt_source_sha256: str
    receipt_ex5_sha256: str
    symbol: str
    timeframe: str
    kernel_version: str
    generation_attempt_id: str | None = None

    def __post_init__(self) -> None:
        _validate_smoke_subject(self, noun="claim")

    def to_document(self) -> dict[str, object]:
        """The canonical JSON document persisted and replayed verbatim."""
        return {
            "campaign_id": self.campaign_id,
            "design_id": self.design_id,
            "generation_attempt_id": self.generation_attempt_id,
            "kernel_version": self.kernel_version,
            "observed_at_utc": self.observed_at_utc,
            "receipt_ex5_sha256": self.receipt_ex5_sha256,
            "receipt_source_sha256": self.receipt_source_sha256,
            "run_identity": self.run_identity,
            "strategy_id": self.strategy_id,
            "subject_ex5_sha256": self.subject_ex5_sha256,
            "subject_source_sha256": self.subject_source_sha256,
            "symbol": self.symbol,
            "timeframe": self.timeframe,
        }

    @classmethod
    def from_document(cls, document: object) -> NativeSmokeClaim:
        """Rebuild a stored claim, refusing anything malformed.

        EXACT KEYS, exactly as the observation does: a claim document that
        gained a `passed` or `trades` key was not written by this codebase's
        one writer, and reading it as a claim would silently discard a verdict
        that some other writer put there.
        """
        if not isinstance(document, Mapping):
            raise PublicationContractError("a smoke claim must be a JSON object")
        expected = {
            "campaign_id",
            "design_id",
            "generation_attempt_id",
            "kernel_version",
            "observed_at_utc",
            "receipt_ex5_sha256",
            "receipt_source_sha256",
            "run_identity",
            "strategy_id",
            "subject_ex5_sha256",
            "subject_source_sha256",
            "symbol",
            "timeframe",
        }
        if set(document) != expected:
            raise PublicationContractError(
                "a smoke claim must carry exactly " + ", ".join(sorted(expected))
            )
        attempt = document["generation_attempt_id"]
        if attempt is not None and not isinstance(attempt, str):
            raise PublicationContractError(
                "a smoke claim's generation attempt must be text or null"
            )
        return cls(
            design_id=_observation_text(document, "design_id"),
            campaign_id=_observation_text(document, "campaign_id"),
            strategy_id=_observation_text(document, "strategy_id"),
            run_identity=_observation_text(document, "run_identity"),
            observed_at_utc=_observation_text(document, "observed_at_utc"),
            subject_source_sha256=_observation_text(document, "subject_source_sha256"),
            subject_ex5_sha256=_observation_text(document, "subject_ex5_sha256"),
            receipt_source_sha256=_observation_text(document, "receipt_source_sha256"),
            receipt_ex5_sha256=_observation_text(document, "receipt_ex5_sha256"),
            symbol=_observation_text(document, "symbol"),
            timeframe=_observation_text(document, "timeframe"),
            kernel_version=_observation_text(document, "kernel_version"),
            generation_attempt_id=attempt,
        )


def _validate_smoke_subject(record: object, *, noun: str) -> None:
    """The identity, market, kernel and digest checks BOTH smoke phases share.

    One implementation rather than two, because a claim and an observation are
    the same run's two phases and must be bindable to one artifact pair by the
    SAME comparison. Two copies of this rule would eventually disagree, and the
    phase that drifted would be the one nobody was reading.
    """
    for field in (
        "campaign_id",
        "design_id",
        "run_identity",
        "strategy_id",
        "symbol",
        "timeframe",
    ):
        value = getattr(record, field)
        if not isinstance(value, str) or not value.strip():
            raise PublicationContractError(f"a smoke {noun} must state a {field}")
    kernel_version = record.kernel_version
    if not isinstance(kernel_version, str) or not kernel_version.strip():
        raise PublicationContractError(
            f"a smoke {noun} must record the kernel version it was built against"
        )
    if kernel_version != kernel_version.strip():
        raise PublicationContractError("a kernel version must not carry surrounding space")
    for field in (
        "subject_source_sha256",
        "subject_ex5_sha256",
        "receipt_source_sha256",
        "receipt_ex5_sha256",
    ):
        value = getattr(record, field)
        if not isinstance(value, str) or _SHA256_HEX.fullmatch(value) is None:
            raise PublicationContractError(
                f"a smoke {noun} must pin {field} as a lowercase SHA-256 digest"
            )
    attempt = record.generation_attempt_id
    if attempt is not None and (not isinstance(attempt, str) or not attempt.strip()):
        raise PublicationContractError(
            f"a smoke {noun}'s generation attempt must be a non-empty string or None"
        )


_SHA256_HEX = re.compile(r"^[0-9a-f]{64}$")
"""The one digest shape a native smoke observation may pin.

Local rather than imported from `rtb.storage.strategy_library`, which keeps its
own private pattern: importing a private name across packages is exactly the
kind of coupling that makes a later refactor silently change a contract, and
the shape here is a property of what a digest IS, not of that module.
"""


def _observation_text(document: Mapping[str, object], key: str) -> str:
    value = document.get(key)
    if not isinstance(value, str) or not value.strip():
        raise PublicationContractError(f"a smoke observation {key} must be text")
    return value


def _observation_flag(document: Mapping[str, object], key: str) -> bool:
    value = document.get(key)
    if not isinstance(value, bool):
        raise PublicationContractError(f"a smoke observation {key} must be a boolean")
    return value


def _observation_count(document: Mapping[str, object], key: str) -> int:
    value = document.get(key)
    if type(value) is not int or value < 0:
        raise PublicationContractError(
            f"a smoke observation {key} must be a non-negative integer"
        )
    return value


@dataclass(frozen=True, slots=True)
class TechnicalEvidenceObservation:
    """One native-derived observation for one native check.

    THE SUBJECT IS MANDATORY FOR A VERDICT. `subject_source_sha256` and
    `subject_ex5_sha256` name the exact artifacts the check ran against, and
    the service compares them with the resolved chain: a mismatch is recorded
    as `stale`, never as a matching result. Without that comparison an
    observation resolved from an unrelated build could be read as evidence for
    this version -- which is precisely what "an independently hashed original
    plus unrelated receipt is insufficient" forbids.
    """

    check_kind: str
    state: str
    observed_at_utc: str
    subject_source_sha256: str | None = None
    subject_ex5_sha256: str | None = None
    detail: CheckDetail = CheckDetail()

    def __post_init__(self) -> None:
        if self.check_kind not in LIBRARY_CHECK_KINDS:
            raise PublicationContractError(
                f"check kind {self.check_kind!r} is not one of {', '.join(LIBRARY_CHECK_KINDS)}"
            )
        if self.state not in LIBRARY_CHECK_STATES:
            raise PublicationContractError(
                f"check state {self.state!r} is not one of {', '.join(LIBRARY_CHECK_STATES)}"
            )
        if not isinstance(self.detail, CheckDetail):
            raise PublicationContractError("detail must be a CheckDetail")


@dataclass(frozen=True, slots=True)
class CheckQualification:
    """The CURRENT state of one native check for one version."""

    check_kind: str
    state: str
    recorded: bool
    observed_at_utc: str | None = None
    context: Mapping[str, object] | None = None
    detail: Mapping[str, object] | None = None

    def to_document(self) -> dict[str, object]:
        return {
            "check_kind": self.check_kind,
            "context": dict(self.context) if self.context is not None else None,
            "detail": dict(self.detail) if self.detail is not None else None,
            "observed_at_utc": self.observed_at_utc,
            "recorded": self.recorded,
            "state": self.state,
        }

    @classmethod
    def from_document(cls, check_kind: str, document: object) -> CheckQualification:
        """Rebuild one check from the projection `to_document()` writes.

        `state` is validated against `LIBRARY_CHECK_STATES`: a payload claiming
        a verdict outside the closed vocabulary is refused rather than carried
        into a projection that reports qualification.
        """
        if not isinstance(document, Mapping):
            raise PublicationContractError(f"check {check_kind!r} must be a JSON object")
        state = document.get("state")
        if state not in LIBRARY_CHECK_STATES:
            raise PublicationContractError(
                f"check {check_kind!r} declares state {state!r}, which is not one of "
                + ", ".join(LIBRARY_CHECK_STATES)
            )
        recorded = document.get("recorded")
        if not isinstance(recorded, bool):
            raise PublicationContractError(f"check {check_kind!r} must declare recorded")
        observed_at = document.get("observed_at_utc")
        context = document.get("context")
        detail = document.get("detail")
        return cls(
            check_kind=check_kind,
            state=state,
            recorded=recorded,
            observed_at_utc=None if observed_at is None else str(observed_at),
            context=context if isinstance(context, Mapping) else None,
            detail=detail if isinstance(detail, Mapping) else None,
        )


@dataclass(frozen=True, slots=True)
class TechnicalQualification:
    """The full four-check technical projection of one library version.

    `qualified` is true only when EVERY check reports `passed`. It is a
    technical statement about observed native runs bound to this exact chain
    -- never about profitability, and never an approval. A version whose smoke
    evidence is `missing` stays retained and readable while being
    non-eligible for compatibility execution, which is what makes the
    distinction between "retained" and "reusable" real rather than clerical.
    """

    version_id: str
    provenance_sha256: str
    checks: tuple[CheckQualification, ...]

    @property
    def qualified(self) -> bool:
        """`True` only when all four native checks recorded `passed`."""
        return len(self.checks) == len(LIBRARY_CHECK_KINDS) and all(
            check.state == "passed" for check in self.checks
        )

    @property
    def eligible_for_compatibility_execution(self) -> bool:
        """Whether this version may be used for an execution evaluation at all.

        Deliberately the same predicate as `qualified`, and stated separately
        because it is the question a caller actually asks: an unqualified
        version may be read, listed and prepared from, but no evaluation may be
        dispatched from it until the missing observations arrive.
        """
        return self.qualified

    def state_of(self, check_kind: str) -> str:
        """The current state of one check (`missing` when never recorded)."""
        for check in self.checks:
            if check.check_kind == check_kind:
                return check.state
        raise PublicationContractError(f"unknown check kind {check_kind!r}")

    def to_document(self) -> dict[str, object]:
        return {
            "checks": {check.check_kind: check.to_document() for check in self.checks},
            "eligible_for_compatibility_execution": self.eligible_for_compatibility_execution,
            "provenance_sha256": self.provenance_sha256,
            "qualified": self.qualified,
            "version_id": self.version_id,
        }

    @classmethod
    def from_document(cls, document: object) -> TechnicalQualification:
        """Rebuild the projection from `to_document()`'s JSON-safe form.

        Only checks the document actually carries are rebuilt, and they are
        rebuilt in `LIBRARY_CHECK_KINDS` order -- the canonical order every
        projection walks -- so a round-tripped qualification reports its checks
        exactly where the original did. `qualified` is never read from the
        document: it is derived from the states, so a payload cannot assert a
        verdict its own checks deny.
        """
        if not isinstance(document, Mapping):
            raise PublicationContractError("a technical qualification must be a JSON object")
        checks = document.get("checks")
        if not isinstance(checks, Mapping):
            raise PublicationContractError("a technical qualification must carry checks")
        built = tuple(
            CheckQualification.from_document(kind, checks[kind])
            for kind in LIBRARY_CHECK_KINDS
            if kind in checks
        )
        return cls(
            version_id=_required_payload_text(document, "version_id"),
            provenance_sha256=_required_payload_text(document, "provenance_sha256"),
            checks=built,
        )


# --- Provenance ----------------------------------------------------------


@dataclass(frozen=True, slots=True)
class NativeAuthorshipProvenance:
    """One fully resolved native authorship, and its canonical chain digest.

    Constructed only by `StrategyLibraryPublicationService.resolve_provenance()`,
    which proves every field against native authority before any of them is
    persisted. `authored_source` is the ORIGINAL logic; the instrumented source
    is present only as a digest, because it is an evaluation artifact and
    nothing in this library may treat it as the reusable original.
    """

    design_id: str
    campaign_id: str
    campaign_row_id: int
    candidate_id: str
    candidate_row_id: int
    strategy_id: str
    symbol: str
    timeframe: str
    authored_source: str
    authored_source_sha256: str
    instrumented_source_sha256: str
    ex5_sha256: str
    receipt_source_sha256: str
    receipt_ex5_sha256: str
    kernel_version: str
    kernel_files: tuple[LibraryDependency, ...]
    indicator_dependencies: tuple[tuple[str, str, int], ...] = ()
    generation_attempt_id: str | None = None
    generation_input_sha256: str | None = None
    declared_directions: tuple[str, ...] | None = None
    """The library labels of the direction declaration this chain carries (T4a).

    `None` is the LEGACY and unknown state, exactly as on the design itself, and
    it is `None` for every chain whose design declares nothing. When it holds
    labels they are ALREADY canonical (`declared_direction_labels()` is the only
    producer), and `to_document()` records them -- which is what makes a
    declared authorship a DIFFERENT provenance identity from the same authorship
    without one, while an undeclared chain keeps the exact historical document
    and therefore the exact historical digest.
    """

    def __post_init__(self) -> None:
        if self.declared_directions is not None:
            if not self.declared_directions:
                raise PublicationContractError(
                    "a provenance value must declare at least one direction or none at all"
                )
            unknown = [
                label for label in self.declared_directions if label not in LIBRARY_DIRECTIONS
            ]
            if unknown:
                raise PublicationContractError(
                    f"provenance direction label(s) {unknown!r} are not part of "
                    + ", ".join(LIBRARY_DIRECTIONS)
                )

    @property
    def authored_source_bytes(self) -> bytes:
        """The exact original authored bytes the version will publish."""
        return self.authored_source.encode("utf-8")

    def to_document(self) -> dict[str, object]:
        """The canonical chain document whose digest is the version's identity.

        The AUTHORED digest and the INSTRUMENTED digest are separate keys, so
        a chain document can never be read as claiming the instrumented bytes
        were the original.

        THE DIRECTION DECLARATION IS INSIDE THE HASHED DOCUMENT, and that is the
        whole version-binding: a declaration cannot be added, removed or changed
        without producing a different digest, hence a different
        `provenance_sha256`, hence a different library version. The two keys are
        written TOGETHER and only when a declaration exists, so a chain that has
        none serializes byte-for-byte as it did before this field existed and
        keeps the digest it was published under -- which is what makes the
        declaration additive rather than a rewrite of history.
        """
        document: dict[str, object] = {
            "authored_source_sha256": self.authored_source_sha256,
            "campaign_id": self.campaign_id,
            "campaign_row_id": self.campaign_row_id,
            "candidate_id": self.candidate_id,
            "candidate_row_id": self.candidate_row_id,
            "design_id": self.design_id,
            "ex5_sha256": self.ex5_sha256,
            "generation_attempt_id": self.generation_attempt_id,
            "generation_input_sha256": self.generation_input_sha256,
            "indicator_dependencies": [
                {"indicator": indicator, "timeframe": timeframe, "warmup": warmup}
                for indicator, timeframe, warmup in self.indicator_dependencies
            ],
            "instrumented_source_sha256": self.instrumented_source_sha256,
            "kernel_files": [
                {"path": dependency.path, "sha256": dependency.sha256}
                for dependency in self.kernel_files
            ],
            "kernel_version": self.kernel_version,
            "provenance_schema": 1,
            "receipt_ex5_sha256": self.receipt_ex5_sha256,
            "receipt_source_sha256": self.receipt_source_sha256,
            "strategy_id": self.strategy_id,
            "symbol": self.symbol,
            "timeframe": self.timeframe,
        }
        if self.declared_directions is not None:
            document["declared_directions"] = list(self.declared_directions)
            document["provenance_schema"] = 2
        return document

    @property
    def provenance_sha256(self) -> str:
        """The canonical digest of `to_document()` -- the reusable identity."""
        return sha256_hex(_canonical_document(self.to_document()))

    def evidence_context(self) -> EvidenceContext:
        """The observation context every check on this chain is stored with."""
        return EvidenceContext(
            design_id=self.design_id,
            campaign_id=self.campaign_id,
            candidate_id=self.candidate_id,
            strategy_id=self.strategy_id,
            symbol=self.symbol,
            timeframe=self.timeframe,
            provenance_sha256=self.provenance_sha256,
            kernel_version=self.kernel_version,
            instrumented_source_sha256=self.instrumented_source_sha256,
            ex5_sha256=self.ex5_sha256,
            generation_attempt_id=self.generation_attempt_id,
            declared_directions=self.declared_directions,
        )


def _canonical_document(document: Mapping[str, object]) -> bytes:
    """The one canonical encoder this module hashes through.

    `allow_nan=False` so a non-finite number is an explicit refusal rather than
    a silently coerced `null` -- an immutable identity must never be built from
    a value that lost information on the way in.
    """
    return json.dumps(
        dict(document), sort_keys=True, separators=(",", ":"), allow_nan=False
    ).encode()


# --- Publication outcome -------------------------------------------------


@dataclass(frozen=True, slots=True)
class PublicationResult:
    """What one publication attempt produced, in both terminal states.

    `status` is `published`, `registration_pending`, or `linked`. `linked` is
    specifically the successful native-mint completion of a pre-mint reuse;
    it never means a generic version was published. `created` says whether THIS
    call wrote the row or replayed an
    existing one -- in the pending state it refers to the pending item.
    """

    status: Literal["published", "registration_pending", "linked"]
    reason: str
    design_id: str
    campaign_id: str
    candidate_id: str
    library_strategy_id: str
    provenance_sha256: str
    authored_source_sha256: str
    version_id: str | None
    manifest_sha256: str | None
    created: bool
    subject_source_sha256: str | None = None
    """The exact INSTRUMENTED source digest a later observation must name.

    Reported because a check observation is only recordable when it names the
    source and binary it ran against, and the party completing a registration
    holds a smoke/diagnostic verdict, not these digests -- the mint payload
    carries the compiled digest but never the instrumented source one. Without
    them the completion path would be reachable only by guessing, which is the
    same class of error as guessing a metadata field. Unlike
    `authored_source_sha256` (the reusable ORIGINAL this version publishes),
    this digest describes the compiled evaluation artifact.
    """
    subject_ex5_sha256: str | None = None
    """The exact compiled binary digest a later observation must name."""
    pending_id: str | None = None
    missing_metadata: tuple[str, ...] = ()
    technical_qualification: TechnicalQualification | None = None
    attested_evidence: tuple[str, ...] = ()
    """Check kinds a DURABLE NATIVE ATTESTATION already covers for this chain.

    Stated rather than left implicit: the semantic verdict is observed once, by
    the native mint, and persisted before any publication metadata is
    validated. A caller reading `registration_pending` therefore needs to know
    that the verdict is already recorded -- otherwise the honest reading is
    "this chain has no semantic evidence", which is a different statement from
    "the semantic evidence is stored and will be replayed when you complete the
    registration".
    """
    evaluation_link_id: str | None = None
    """Candidate-bound link appended when a native mint completes a reuse."""

    catalogue_visibility: Literal["indexed", "unavailable"] | None = None
    """Whether this publication's database is reachable from the shared catalogue.

    `indexed` means a durable origin descriptor for THIS database was written (or
    already matched). `unavailable` means the local publication succeeded and the
    shared reference did not, which is a VISIBILITY fault and never a reason to
    undo the publication. Absent (`None`) is the honest reading for a source that
    has no durable origin at all -- an in-memory database -- and it is OMITTED
    from the payload rather than serialized as null, so a payload produced before
    this field existed is byte-identical to the one this codebase produces now.
    """
    catalogue_warning: str | None = None
    """The stable, path-free code naming WHY a catalogue index is unavailable."""

    durable_authority: Literal["retained", "deferred", "unavailable", "pending"] | None = None
    """What the program-owned durable version authority holds after this call (T4b1b).

    `retained`: the committed rows are durably retained. `deferred`: an open
    caller transaction postponed retention (nothing uncommitted is exported).
    `unavailable`: retention failed and nothing durable was protecting an older
    state. `pending`: a signed intent is unresolved, so durable reuse is refused
    until the next ordinary call retains the update. OMITTED when the service has
    no durable authority, so payloads without one are byte-identical.
    """
    durable_authority_code: str | None = None
    """The stable, path-free code naming why durability is not `retained`."""

    @property
    def published(self) -> bool:
        """`True` when an immutable version now exists for this chain."""
        return self.status == "published"

    @classmethod
    def from_payload(cls, document: object) -> PublicationResult:
        """Rebuild the value from `to_payload()`'s JSON-safe projection.

        The projection is what an MCP/HTTP consumer actually holds, so reading
        it back is part of the contract rather than a test convenience: a
        consumer that received `registration_pending` and replays it later has
        exactly these fields. Only the facts `to_payload()` writes are read, so
        an unknown key is ignored rather than invented.
        """
        if not isinstance(document, Mapping):
            raise PublicationContractError("a publication payload must be a JSON object")
        qualification = document.get("technical_qualification")
        status = _required_payload_text(document, "status")
        if status not in {"published", "registration_pending", "linked"}:
            raise PublicationContractError(
                f"publication status {status!r} is not a recognized terminal outcome"
            )
        return cls(
            status=status,
            reason=_required_payload_text(document, "reason"),
            design_id=_required_payload_text(document, "design_id"),
            campaign_id=_required_payload_text(document, "campaign_id"),
            candidate_id=_required_payload_text(document, "candidate_id"),
            library_strategy_id=_required_payload_text(document, "library_strategy_id"),
            provenance_sha256=_required_payload_text(document, "provenance_sha256"),
            authored_source_sha256=_required_payload_text(document, "authored_source_sha256"),
            version_id=_optional_payload_text(document, "version_id"),
            manifest_sha256=_optional_payload_text(document, "manifest_sha256"),
            created=_required_payload_flag(document, "created"),
            subject_source_sha256=_optional_payload_text(document, "subject_source_sha256"),
            subject_ex5_sha256=_optional_payload_text(document, "subject_ex5_sha256"),
            pending_id=_optional_payload_text(document, "pending_id"),
            missing_metadata=_payload_text_sequence(document, "missing_metadata"),
            technical_qualification=(
                None
                if qualification is None
                else TechnicalQualification.from_document(qualification)
            ),
            attested_evidence=_payload_text_sequence(document, "attested_evidence"),
            evaluation_link_id=_optional_payload_text(document, "evaluation_link_id"),
            catalogue_visibility=_optional_catalogue_visibility(document),
            catalogue_warning=_optional_payload_text(document, "catalogue_warning"),
            durable_authority=_optional_durable_status(document),
            durable_authority_code=_optional_payload_text(document, "durable_authority_code"),
        )

    def to_payload(self) -> dict[str, object]:
        """The JSON-safe projection an MCP/HTTP caller receives.

        THE TWO CATALOGUE KEYS ARE ADDED ONLY WHEN THEY APPLY. A source with no
        durable origin carries neither, so the payload such a fixture produced
        before this feature existed is still byte-identical to the one it
        produces now; writing nulls would have changed every existing payload to
        say something this codebase never measured.
        """
        payload: dict[str, object] = {
            "attested_evidence": list(self.attested_evidence),
            "authored_source_sha256": self.authored_source_sha256,
            "evaluation_link_id": self.evaluation_link_id,
            "candidate_id": self.candidate_id,
            "campaign_id": self.campaign_id,
            "created": self.created,
            "design_id": self.design_id,
            "library_strategy_id": self.library_strategy_id,
            "manifest_sha256": self.manifest_sha256,
            "missing_metadata": list(self.missing_metadata),
            "pending_id": self.pending_id,
            "provenance_sha256": self.provenance_sha256,
            "reason": self.reason,
            "status": self.status,
            "subject_ex5_sha256": self.subject_ex5_sha256,
            "subject_source_sha256": self.subject_source_sha256,
            "technical_qualification": (
                self.technical_qualification.to_document()
                if self.technical_qualification is not None
                else None
            ),
            "version_id": self.version_id,
        }
        if self.catalogue_visibility is not None:
            payload["catalogue_visibility"] = self.catalogue_visibility
        if self.catalogue_warning is not None:
            payload["catalogue_warning"] = self.catalogue_warning
        if self.durable_authority is not None:
            payload["durable_authority"] = self.durable_authority
        if self.durable_authority_code is not None:
            payload["durable_authority_code"] = self.durable_authority_code
        return payload


def _required_payload_text(document: Mapping[str, object], key: str) -> str:
    """One mandatory text field of a publication payload.

    A missing or null mandatory field is REFUSED rather than rendered as the
    string `None`: a reconstruction that silently invents an identity would be
    worse than no reconstruction at all, because the caller cannot tell the two
    apart afterwards.
    """
    value = document.get(key)
    if not isinstance(value, str) or not value.strip():
        raise PublicationContractError(
            f"a publication payload must carry {key} as a non-empty string"
        )
    return value


def _required_payload_flag(document: Mapping[str, object], key: str) -> bool:
    """One mandatory boolean field of a publication payload."""
    value = document.get(key)
    if not isinstance(value, bool):
        raise PublicationContractError(f"a publication payload must carry {key} as a boolean")
    return value


def _payload_text_sequence(document: Mapping[str, object], key: str) -> tuple[str, ...]:
    """One mandatory list-of-strings field of a publication payload."""
    value = document.get(key, ())
    if not isinstance(value, (list, tuple)) or any(not isinstance(item, str) for item in value):
        raise PublicationContractError(
            f"a publication payload must carry {key} as a list of strings"
        )
    return tuple(value)


def _optional_payload_text(document: Mapping[str, object], key: str) -> str | None:
    """One nullable text field of a publication payload."""
    value = document.get(key)
    return None if value is None else str(value)


_ORIGIN_VISIBILITIES = ("indexed", "unavailable")
"""The closed set of catalogue-visibility tokens a payload may carry."""


_DURABLE_STATUSES = frozenset({"retained", "deferred", "unavailable", "pending"})


def _optional_durable_status(document: Mapping[str, object]):
    """The optional durable-authority status of a publication payload (a closed set)."""
    value = document.get("durable_authority")
    if value is None:
        return None
    if value not in _DURABLE_STATUSES:
        raise PublicationContractError(
            f"publication durable_authority {value!r} is not a recognized status")
    return value


def _optional_catalogue_visibility(
    document: Mapping[str, object],
) -> Literal["indexed", "unavailable"] | None:
    """The optional catalogue-visibility token of a publication payload.

    A CLOSED SET, refused rather than coerced: an unknown token would otherwise
    reach a typed field and be re-serialized as though it were a fact this
    codebase defines. Absence stays absence.
    """
    value = document.get("catalogue_visibility")
    if value is None:
        return None
    if value not in _ORIGIN_VISIBILITIES:
        raise PublicationContractError(
            "a publication payload's catalogue_visibility must be one of "
            f"{list(_ORIGIN_VISIBILITIES)}"
        )
    return "indexed" if value == "indexed" else "unavailable"
